#!/usr/bin/env python3
"""Forced-doze FCM socket watcher with independent connectivity probes and signal logging.
usage: sockwatch.py OUTDIR DURATION_S"""
import subprocess, threading, time, sys, os, re, json, signal

S = os.environ.get("ANDROID_SERIAL") or sys.exit("set ANDROID_SERIAL to the phone's adb serial")
OUT, DUR = sys.argv[1], int(sys.argv[2])
os.makedirs(OUT, exist_ok=True)
stop = threading.Event()
state = {"outstanding_since": None, "peer": None}
lock = threading.Lock()

def a(cmd, timeout=30):
    try:
        return subprocess.run(["adb", "-s", S, "shell", cmd], capture_output=True, text=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        return "TIMEOUT"

_m = re.search(r"package:com\.google\.android\.gms uid:(\d+)", a("cmd package list packages -U com.google.android.gms"))
GMS_UID = _m.group(1) if _m else sys.exit("could not find Google Play services uid")

def ts():
    return time.strftime("%H:%M:%S", time.localtime()) + ".%03d" % (int(time.time() * 1000) % 1000)

def log(name, line):
    with lock, open(os.path.join(OUT, name), "a") as f:
        f.write(f"{time.time():.3f} {ts()} {line}\n")

def hex6(h):
    b = bytes.fromhex(h)
    words = [b[i:i + 4][::-1] for i in range(0, 16, 4)]
    raw = b"".join(words)
    return ":".join(raw[i:i + 2].hex() for i in range(0, 16, 2))

def sock_thread():
    p = subprocess.Popen(["adb", "-s", S, "shell",
                          'while :; do echo T; grep -i ":146C " /proc/net/tcp6 /proc/net/tcp 2>/dev/null; sleep 1; done'],
                         stdout=subprocess.PIPE, text=True)
    run = 0
    for line in p.stdout:
        if stop.is_set():
            break
        line = line.strip()
        if line == "T":
            continue
        f = line.split()
        # sl local rem st tx:rx tr:when retrnsmt uid timeout inode ...
        try:
            fi = f
            while fi and fi[0].endswith(":"):
                fi = fi[1:]
            loc, rem, st, txrx, trw, retr, uid = fi[0], fi[1], fi[2], fi[3], fi[4], fi[5], fi[6]
        except IndexError:
            continue
        if uid != GMS_UID:
            continue
        tx = int(txrx.split(":")[0], 16)
        peer = hex6(rem.split(":")[0]) if len(rem.split(":")[0]) == 32 else rem
        state["peer"] = peer
        log("sock.log", f"st={st} tx={tx} timer={trw} retr={int(retr,16)} peer={peer} raw={' '.join(fi)}")
        if st == "01" and tx > 0:
            run += 1
            if run >= 3 and state["outstanding_since"] is None:
                state["outstanding_since"] = time.time()
                log("events.log", f"GMS socket has {tx} unacked bytes for >=3 s (retr={int(retr,16)}) -> burst probing")
        else:
            if state["outstanding_since"] is not None:
                log("events.log", f"GMS socket outstanding cleared after {time.time()-state['outstanding_since']:.0f} s (st={st})")
            run = 0
            state["outstanding_since"] = None
    p.kill()

def probe(tag):
    peer = state["peer"] or "2607:f8b0:4023:3c03::bc"
    peer = re.sub(r"(^|:)0{1,3}", r"\1", peer)
    out = a(f"""
c6=$(ping6 -c1 -W3 2606:4700:4700::1111 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
g6=$(ping6 -c1 -W3 {peer} 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
c4=$(ping -c1 -W3 1.1.1.1 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
t0=$(date +%s%N 2>/dev/null); echo | toybox nc -6 -w 4 {peer} 5228 >/dev/null 2>&1; rc=$?; t1=$(date +%s%N 2>/dev/null)
echo "cf6=$c6 mtalk6=$g6 cf4=$c4 tcp5228_rc=$rc tcp_ms=$(( (t1-t0)/1000000 ))"
""", timeout=25).strip()
    log("probes.log", f"{tag} peer={peer} {out}")

def probe_thread():
    last = 0
    while not stop.is_set():
        if state["outstanding_since"] is not None and time.time() - state["outstanding_since"] < 75:
            probe("BURST")
            stop.wait(3)
            continue
        if time.time() - last >= 60:
            last = time.time()
            probe("BASE")
        stop.wait(1)

NUM = r"-?\d+"
def signal_thread():
    while not stop.is_set():
        r = a("dumpsys telephony.registry")
        m = {}
        lte = re.search(r"mLte=CellSignalStrengthLte: (.*?) parametersUseForLevel", r)
        if lte:
            for k in ("rssi", "rsrp", "rsrq", "rssnr", "level"):
                x = re.search(rf"\b{k}=({NUM})", lte.group(1)); m["lte_" + k] = x.group(1) if x else None
        nr = re.search(r"mNr=CellSignalStrengthNr:\{(.*?)\}", r)
        if nr:
            for k in ("ssRsrp", "ssRsrq", "ssSinr", "level"):
                x = re.search(rf"\b{k}\s*=\s*({NUM})", nr.group(1)); m["nr_" + k] = x.group(1) if x else None
        for k, pat in (("data_reg", r"mDataRegState=(\d+\(\w+\))"), ("voice_reg", r"mVoiceRegState=(\d+\(\w+\))"),
                       ("earfcn", r"mChannelNumber=(\d+)"), ("nr_state", r"nrState=(\w+)"),
                       ("data_state", r"mDataConnectionState=(-?\d+)"), ("bw", r"mCellBandwidths=\[([^\]]*)\]")):
            x = re.search(pat, r); m[k] = x.group(1) if x else None
        log("signal.log", json.dumps(m))
        stop.wait(5)

def gcm_thread():
    seen = set()
    while not stop.is_set():
        r = a("dumpsys activity service com.google.android.gms/.gcm.GcmService")
        with open(os.path.join(OUT, "gcm_latest.txt"), "w") as f:
            f.write(r)
        for l in r.splitlines():
            l = l.strip()
            if re.match(r"12-\d\d \d\d:\d\d:\d\d\.\d+ net=", l) and l not in seen:
                seen.add(l)
                with lock, open(os.path.join(OUT, "gcm_lines.log"), "a") as f:
                    f.write(l + "\n")
        stop.wait(60)

def doze_thread():
    while not stop.is_set():
        log("doze.log", f"deep={a('dumpsys deviceidle get deep').strip()} light={a('dumpsys deviceidle get light').strip()}")
        stop.wait(30)

def cleanup(*_):
    stop.set()
    a("dumpsys deviceidle unforce"); a("dumpsys battery reset")
    log("events.log", "restored: deviceidle unforce + battery reset")
    with open(os.path.join(OUT, "gcm_end.txt"), "w") as f:
        f.write(a("dumpsys activity service com.google.android.gms/.gcm.GcmService"))
    with open(os.path.join(OUT, "bh_end.txt"), "w") as f:
        f.write(a("dumpsys batterystats --history", timeout=120))
    log("events.log", "run end")
    os._exit(0)

signal.signal(signal.SIGTERM, cleanup); signal.signal(signal.SIGINT, cleanup)
log("events.log", f"start dur={DUR}s phone_epoch={a('date +%s.%N').strip()} host_epoch={time.time():.3f} wifi_on={a('settings get global wifi_on').strip()}")
a("input keyevent SLEEP"); time.sleep(2)
a("dumpsys battery unplug")
log("events.log", "force-idle: " + a("dumpsys deviceidle force-idle").strip().replace("\n", " "))
for fn in (sock_thread, probe_thread, signal_thread, gcm_thread, doze_thread):
    threading.Thread(target=fn, daemon=True).start()
try:
    time.sleep(DUR)
finally:
    cleanup()
