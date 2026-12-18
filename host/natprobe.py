#!/usr/bin/env python3
"""Bisect carrier idle-timeout on the FCM (mtalk) connection over cellular.

Each trial: let the cellular MCS connection sit idle for T seconds (measured from
the last traffic line in the GcmService event log), force a client heartbeat via
MCS_HEARTBEAT broadcast, and see whether the ack comes back. Ack -> alive at T
(lo); Close err after ~60 s -> dead at T (hi). Idle values use the phone's own
timestamps from the log, not our sleep timing.

usage: ANDROID_SERIAL=... natprobe.py LOGFILE LO_S HI_S [FIRST_TRIAL_S]
  e.g. natprobe.py natprobe.log 180 900 300   (turns Wi-Fi off during the run, back on at the end)
Don't run across midnight (event times are compared as seconds-of-day).
"""
import os, re, subprocess, sys, time, datetime

S = os.environ.get("ANDROID_SERIAL") or sys.exit("set ANDROID_SERIAL to the phone's adb serial")
LO, HI = float(sys.argv[2]), float(sys.argv[3])
FIRST = float(sys.argv[4]) if len(sys.argv) > 4 else None
DEADLINE = time.time() + 2 * 3600
LOG = sys.argv[1]
EV = re.compile(r"^\s+" + subprocess.run(["adb", "-s", S, "shell", "date", "+%m-%d"], capture_output=True, text=True).stdout.strip() + r" (\d\d):(\d\d):(\d\d\.\d+) net=(\d+): (.*)$")
TRAFFIC = ("Received", "Sent", "Connected", "Acked")

def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f: f.write(line + "\n")

def adb(*a, check=True):
    return subprocess.run(["adb", "-s", S, "shell", *a], capture_output=True, text=True, check=check).stdout

def events():
    out = adb("dumpsys", "activity", "service", "com.google.android.gms/.gcm.GcmService")
    evs = []
    for l in out.splitlines():
        m = EV.match(l)
        if m:
            h, mi, s, net, txt = m.groups()
            evs.append((int(h) * 3600 + int(mi) * 60 + float(s), int(net), txt))
    return out, evs

def phone_now():
    t = adb("date", "+%H:%M:%S.%N").strip()
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def last_traffic(evs):
    tr = [e for e in evs if e[2].startswith(TRAFFIC)]
    return tr[-1] if tr else None

def on_cell(out):
    return "In-use by client: GcmNetwork{" in out and "Cell(" in out.split("In-use by client:")[1].splitlines()[0]

def wait_cell():
    for _ in range(60):
        out, evs = events()
        if on_cell(out) and "Is client connected: true" in out:
            return
        time.sleep(5)
    raise RuntimeError("FCM never came up on cellular")

def trial(T):
    """Returns (alive: bool, actual_idle: float)."""
    wait_cell()
    while True:
        out, evs = events()
        lt = last_traffic(evs)
        now = phone_now()
        remaining = lt[0] + T - now
        if remaining <= 0.3:
            break
        time.sleep(min(remaining - 0.2, 20) if remaining > 1 else max(remaining - 0.25, 0))
    adb("am", "broadcast", "-a", "com.google.android.intent.action.MCS_HEARTBEAT")
    # find our HB line and its result
    t0 = time.time()
    sent = None
    while time.time() - t0 < 90:
        time.sleep(2)
        out, evs = events()
        if sent is None:
            hb = [e for e in evs if e[0] >= lt[0] and e[2].startswith("Sent Client HB")]
            if hb:
                sent = hb[0]
                # traffic strictly before our HB defines actual idle
                prior = [e for e in evs if e[0] < sent[0] and e[2].startswith(TRAFFIC)]
                idle = sent[0] - prior[-1][0]
            continue
        after = [e for e in evs if e[0] > sent[0]]
        for e in after:
            if e[2].startswith("Received Client HB Ack"):
                return True, idle, e[0] - sent[0]
            if e[2].startswith("Close err"):
                return False, idle, e[0] - sent[0]
        # an unrelated message arriving means the link is alive too
        for e in after:
            if e[2].startswith("Received ") and "HB" not in e[2]:
                return True, idle, e[0] - sent[0]
    raise RuntimeError("no HB result within 90 s")

def main():
    global LO, HI, FIRST
    log(f"start: lo={LO} hi={HI}")
    adb("svc", "wifi", "disable")
    time.sleep(15)
    wait_cell()
    log("FCM on cellular")
    n = 0
    while HI - LO > 1.0 and time.time() < DEADLINE:
        T = FIRST if FIRST else round((LO + HI) / 2); FIRST = None
        n += 1
        alive, idle, dt = trial(T)
        if alive: LO = max(LO, idle)
        else: HI = min(HI, idle)
        log(f"trial {n}: target {T}s actual idle {idle:.1f}s -> {'ALIVE' if alive else 'DEAD'} "
            f"(result after {dt:.1f}s)  bracket [{LO:.1f}, {HI:.1f}]")
        if not alive:
            time.sleep(5); wait_cell()
    log(f"done: survived {LO:.1f}s idle, died at {HI:.1f}s idle")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"ERROR: {e!r}")
    finally:
        try:
            adb("svc", "wifi", "enable", check=False)
            log("wifi re-enabled")
        except Exception as e:
            log(f"wifi re-enable FAILED: {e!r}")
