#!/usr/bin/env python3
"""Build report.md from a sockwatch run dir."""
import sys, os, re, json, datetime, statistics as st

D = sys.argv[1]
def rd(n):
    p = os.path.join(D, n)
    return open(p).read().splitlines() if os.path.exists(p) else []

ev = rd("events.log")
start = float(ev[0].split()[0])
m = re.search(r"phone_epoch=([\d.]+) host_epoch=([\d.]+)", ev[0])
offset = float(m.group(1)) - float(m.group(2))  # phone - host
end = float(ev[-1].split()[0]) if "run end" in ev[-1] else None
day = datetime.date.fromtimestamp(start)

def phone_ts(s):  # "12-16 09:03:00.671" -> host epoch
    t = datetime.datetime.strptime(f"{day.year}-{s}", "%Y-%m-%d %H:%M:%S.%f").timestamp()
    return t - offset

def hms(e): return datetime.datetime.fromtimestamp(e).strftime("%H:%M:%S")

# GCM events in window
gl = []
for l in rd("gcm_lines.log"):
    m = re.match(r"(\d\d-\d\d \d\d:\d\d:\d\d\.\d+) net=\d+: (.*)", l)
    if m:
        t = phone_ts(m.group(1))
        if start <= t <= (end or 1e12) + 5:
            gl.append((t, m.group(2)))
gl.sort()

sock = []
for l in rd("sock.log"):
    m = re.match(r"([\d.]+) \S+ st=(\w+) tx=(\d+) timer=(\S+) retr=(\d+) peer=(\S+)", l)
    if m: sock.append((float(m.group(1)), m.group(2), int(m.group(3)), m.group(4), int(m.group(5)), m.group(6), l))
sig = []
for l in rd("signal.log"):
    p = l.split(" ", 2); sig.append((float(p[0]), json.loads(p[2])))
probes = []
for l in rd("probes.log"):
    p = l.split(" ", 3); probes.append((float(p[0]), p[2], p[3]))
doze = [(float(l.split()[0]), l.split(" ", 2)[2]) for l in rd("doze.log")]

def sig_at(t):
    best = min(sig, key=lambda s: abs(s[0] - t)) if sig else None
    if not best: return "-"
    s = best[1]
    return f"RSRP {s.get('lte_rsrp')} RSRQ {s.get('lte_rsrq')} SNR {s.get('lte_rssnr')} {s.get('data_reg','')}"

def probe_ok(text):
    return all(k not in text for k in ("FAIL", "TIMEOUT")) and "tcp5228_rc=0" in text

# heartbeats
hbs = []
for i, (t, msg) in enumerate(gl):
    if msg.startswith("Sent Client HB"):
        ack = next((t2 for t2, m2 in gl if t2 > t and t2 < t + 120 and "Received Client HB Ack" in m2), None)
        close = next(((t2, m2) for t2, m2 in gl if t2 > t and t2 < t + 120 and ("Close" in m2 or "err" in m2)), None)
        if ack and close and close[0] < ack: ack = None
        prev = hbs[-1]["t"] if hbs else None
        hbs.append(dict(t=t, ack=ack, close=close, gap=(t - prev) if prev else None))

lines = []
P = lines.append
P(f"# Pixel FCM connection test, forced deep sleep on cellular ({day})\n")
P(f"Run: {hms(start)} to {hms(end) if end else '(not finished)'} local time (CST). Phone clock was {offset:+.2f} s against the PC; all times below are PC time.\n")
P("## Setup\n")
P("- Phone on cellular with Wi-Fi off, Google push connection over IPv6 to `mtalk.google.com` port 5228.")
P("- Phone forced into deep sleep (`deviceidle force-idle`) with charging reported as unplugged. Its USB cable stayed connected to the PC to collect logs.")
P("- Tasker sends a Google push heartbeat every 3 minutes; each must be answered within 60 s or Google Play services drops and rebuilds the connection.")
P("- Recorded at the same time:")
P("  - The push socket's kernel state once a second (`/proc/net/tcp6`): unacknowledged bytes, retransmit timer, retransmit count.")
P("  - Separate connectivity probes from the phone over the same cellular link, once a minute and every 3 s while a heartbeat is unanswered:")
P("    - ICMP ping to Cloudflare (IPv6 and IPv4).")
P("    - ICMP ping to the same Google server the push socket uses.")
P("    - A brand-new TCP connection to that server on port 5228.")
P("  - LTE signal (RSRP/RSRQ/SNR, registration state) every 5 s.")
P("  - Google Play services' own connection log.")
mw = rd("manual_window.txt")
if mw:
    P("- Screen-on periods (user handling the phone; forced deep sleep stayed on):")
    for l in mw: P(f"  - {l}")
P("- Not available: packet capture. The phone isn't rooted, and capture apps would sit in the connection path.\n")

ok = [h for h in hbs if h["ack"]]; bad = [h for h in hbs if not h["ack"]]
P("## Result summary\n")
P(f"- Heartbeats sent: **{len(hbs)}**, answered: **{len(ok)}**, failed: **{len(bad)}**.")
if ok:
    lat = [h["ack"] - h["t"] for h in ok]
    P(f"- Reply time for answered heartbeats: median {st.median(lat)*1000:.0f} ms, max {max(lat)*1000:.0f} ms.")
gaps = [h["gap"] for h in hbs if h["gap"]]
if gaps: P(f"- Idle time before each heartbeat: {min(gaps):.0f}–{max(gaps):.0f} s.")
base = [p for p in probes if p[1] == "BASE"]; burst = [p for p in probes if p[1] == "BURST"]
P(f"- Routine probes: {sum(probe_ok(p[2]) for p in base)}/{len(base)} fully successful. Probes during an unanswered heartbeat: {sum(probe_ok(p[2]) for p in burst)}/{len(burst)} fully successful.")
if sig:
    r = [int(s[1]["lte_rsrp"]) for s in sig if s[1].get("lte_rsrp") and abs(int(s[1]["lte_rsrp"])) < 200]
    q = [int(s[1]["lte_rsrq"]) for s in sig if s[1].get("lte_rsrq") and abs(int(s[1]["lte_rsrq"])) < 200]
    oos = [s for s in sig if s[1].get("data_reg") and "IN_SERVICE" not in s[1]["data_reg"]]
    P(f"- LTE signal: RSRP {min(r)} to {max(r)} dBm (median {st.median(r):.0f}), RSRQ {min(q)} to {max(q)} dB. Samples not in service: {len(oos)} of {len(sig)}.")
if doze:
    P(f"- Deep-sleep state samples: " + ", ".join(sorted(set(d[1] for d in doze))))
P("")

P("## Every heartbeat\n")
P("| Sent | Idle before (s) | Result | Socket during wait | Signal at send | Probes during wait |")
P("|---|---|---|---|---|---|")
for h in hbs:
    w0, w1 = h["t"] - 1, (h["ack"] or h["t"] + 65) + 1
    ss = [s for s in sock if w0 <= s[0] <= w1 and s[1] == "01"]
    maxtx = max((s[2] for s in ss), default=0); maxr = max((s[4] for s in ss), default=0)
    stuck = sum(1 for s in ss if s[2] > 0)
    sockd = f"max {maxtx} B unacked for {stuck} s, {maxr} retransmits" if maxtx else "acked within 1 s"
    pr = [p for p in probes if w0 <= p[0] <= w1]
    prd = f"{sum(probe_ok(p[2]) for p in pr)}/{len(pr)} ok" if pr else "-"
    res = f"ack {(h['ack']-h['t'])*1000:.0f} ms" if h["ack"] else f"**FAILED** ({h['close'][1] if h['close'] else 'no ack'})"
    P(f"| {hms(h['t'])} | {h['gap']:.0f} | {res} | {sockd} | {sig_at(h['t'])} | {prd} |" if h["gap"] else
      f"| {hms(h['t'])} | - | {res} | {sockd} | {sig_at(h['t'])} | {prd} |")
P("")

for h in bad:
    P(f"## Failure at {hms(h['t'])}: detail\n")
    w0, w1 = h["t"] - 30, h["t"] + 130
    P("Google Play services log:\n```")
    for t, m in gl:
        if w0 <= t <= w1: P(f"{hms(t)}  {m}")
    P("```\nPush socket (changes only):\n```")
    last = None
    for s in sock:
        if w0 <= s[0] <= w1:
            key = (s[1], s[2], s[3][:2], s[4], s[5])
            if key != last: P(f"{hms(s[0])}  state={s[1]} unacked={s[2]}B timer={s[3]} retransmits={s[4]} peer={s[5]}")
            last = key
    P("```\nIndependent probes:\n```")
    for p in probes:
        if w0 <= p[0] <= w1: P(f"{hms(p[0])}  {p[1]:5} {p[2]}")
    P("```\nSignal:\n```")
    lastk = None
    for s in sig:
        if w0 <= s[0] <= w1:
            k = (s[1].get("lte_rsrp"), s[1].get("lte_rsrq"), s[1].get("lte_rssnr"), s[1].get("data_reg"), s[1].get("earfcn"))
            if k != lastk: P(f"{hms(s[0])}  RSRP {k[0]} RSRQ {k[1]} SNR {k[2]} {k[3]} EARFCN {k[4]}")
            lastk = k
    P("```\n")

P("## Probe failures (any time)\n")
pf = [p for p in probes if not probe_ok(p[2])]
P("```"); [P(f"{hms(p[0])}  {p[1]:5} {p[2]}") for p in pf] or P("none"); P("```\n")
P("## Files\n\nRaw logs: `events.log`, `gcm_lines.log` (Google Play services), `sock.log` (kernel socket table each second), `probes.log`, `signal.log`, `doze.log`, `gcm_end.txt`, `bh_end.txt` (Android battery history incl. radio state).")
open(os.path.join(D, "report.md"), "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
