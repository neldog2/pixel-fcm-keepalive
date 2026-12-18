# Pixel push-notification keepalive on cellular

Tools and notes from tracking down late push notifications (RCS, Signal, and other apps that use Google's push
service, FCM) on a Pixel phone on **US Mobile "Dark Star" (AT&T network)**. The fix is a small Tasker profile.
The scripts here show the problem, check the fix, and collect evidence.

## What's going on

- Google Play services keeps one long-lived TCP connection to `mtalk.google.com:5228` for all push messages.
  On this carrier it runs over IPv6 (AT&T `2600:38x::/…` addresses, data APN `ereseller`), so there's no NAT on the phone side.
- AT&T's network **silently drops that connection after ~305 s with no traffic** (measured 305.0–306.1 s with
  `host/natprobe.py`). Neither end is told.
- On mobile data, Google Play services sends a heartbeat only every **840 s (14 min)**, and in practice 16–28 min
  apart once deep sleep delays it. Its adaptive heartbeat (which would learn a shorter interval) is **off for mobile**:
  `Adaptive Heartbeat type 0: false` in the GcmService dump (type 1, Wi-Fi, is true).
- So for most of each interval the phone believes it's connected but isn't. Messages sent then are lost until the
  next heartbeat goes unanswered (60 s timeout, `Close ... err:6`) and the phone reconnects: notifications 5–20+ min late.
- A second, smaller issue: on weak signal the heartbeat packet is sometimes lost, and the kernel can't retransmit it
  while the CPU is suspended. Holding a 7 s wakelock after each heartbeat fixed that.

## The fix (Tasker)

See [`tasker/README.md`](tasker/README.md); import `tasker/FCM_Keepalive.prf.xml` from Tasker's PROFILES tab. In short: every 3 minutes, when not on home Wi-Fi, broadcast
`com.google.android.intent.action.MCS_HEARTBEAT` (makes Google Play services send a heartbeat now) and hold a
7 s partial wakelock. Tasker → Preferences → Monitor → **Reliable Alarms = Never**.
Also set Signal (and any app that fetches after a push) to battery **Unrestricted**: a high-priority push only
grants ~20 s of background network access, and Signal's fetch was sometimes cut off.

Results after the fix: 428/428 heartbeats answered over ~2 days (RSRP down to −123 dBm), high-priority pushes
arriving in 2–4 s, and no measurable battery cost (~41–44 mAh/h screen off, same as before).

## Requirements

- `adb` with USB debugging on, Python 3 on the PC. No root needed.
- `export ANDROID_SERIAL=<serial from adb devices>`. Every script uses it, which matters when several devices are attached.
- For cellular tests turn Wi-Fi **off** (the logger's IPv6 probes and socket parsing assume the cellular IPv6 connection).

## Layout

| Path | Runs on | What |
|---|---|---|
| `tasker/` | phone | Tasker profile export (`FCM_Keepalive.prf.xml`, import this), full backup, setup notes |
| `phone/fcmlog.sh` | phone (adb shell, detached) | Long-running logger that keeps going unplugged: push-socket state, probes, signal, power/doze state, GMS event log |
| `phone/forcer.sh` | phone | Optional: force deep doze whenever unplugged + screen off ≥60 s |
| `host/natprobe.py` | PC, cabled | Bisect the carrier's idle timeout |
| `host/sockwatch.py` | PC, cabled | Per-second socket watcher under forced deep sleep, with probes |
| `host/sockreport.py` | PC | Builds `report.md` from a `sockwatch.py` run |
| `host/forcedoze.sh` | PC, cabled | Quick forced-doze test: watch heartbeats/closes for N seconds |
| `analysis/analyze_fcmlog.py` | PC | Summarize a pulled `fcmlog` run |

## Quick health check

```sh
adb shell dumpsys activity service com.google.android.gms/.gcm.GcmService
```

Look at the event log near the bottom (times are local):
- `Sent Client HB` / `Received Client HB Ack` pairs every ~3 min while on cellular = keepalive working.
- `Close ... err:6` = a heartbeat went unanswered (connection was dead).
- `Received <package>` lines carry a message id `0:<13-digit ms epoch>%...`; that epoch is when Google's server
  accepted it, so arrival − epoch = delivery delay.
- The hourly table (UTC) has Drops / MaxLat columns.
Also: `Adaptive Heartbeat type 0/1`, and `MSG_DELAYED BLOCKED_BY_DOZE` for normal-priority messages held until the
next doze maintenance window (expected, not a fault).

## Repeating the tests

### 1. Measure the carrier idle timeout (cabled, ~1–2 h)

The phone stays on USB (awake, no doze). The script turns Wi-Fi off and back on at the end.
Disable the Tasker profile first, or its heartbeats will reset the idle timer.

```sh
python3 host/natprobe.py natprobe.log 180 900 300    # LO HI [first trial], seconds
```

Each trial idles the push connection T s (measured from the phone's own log), forces a heartbeat and checks
for the ack; it bisects between LO (alive) and HI (dead). Don't run it across midnight.

### 2. Forced deep sleep, socket-level (cabled, e.g. 90 min)

```sh
python3 host/sockwatch.py runs/$(date +%F_%H%M)_sockwatch 5400
python3 host/sockreport.py runs/<that dir>          # writes report.md there
```

Turns the screen off, reports the battery as unplugged and forces deep idle, then logs the push socket every
second (`/proc/net/tcp6`: unacked bytes, retransmit timer/count), probes every minute (every 3 s while a heartbeat
is unanswered) and signal. Restores everything on exit (including Ctrl-C).
Note: forced deep idle has no maintenance windows, so normal-priority pushes wait until you unlock.

Shorter variant: `host/forcedoze.sh 900` prints heartbeat/close lines with the doze state for 15 min.

### 3. Real-world run on battery (uncabled, hours or overnight)

```sh
adb push phone/fcmlog.sh /data/local/tmp/
END=$(( $(date +%s) + 8*3600 ))                       # or: date -d 'tomorrow 07:00' +%s
adb shell "cd /data/local/tmp && mkdir -p fcmlog && setsid nohup sh fcmlog.sh $END > fcmlog/nohup.out 2>&1 < /dev/null &"
# unplug and use the phone normally
```

- Check it's running: `adb shell 'ps -p $(cat /data/local/tmp/fcmlog/pid)'` (it shows up as `sh`, so grepping for
  `fcmlog` misses it).
- Stop early: `adb shell touch /data/local/tmp/fcmlog/stop`
- It only samples while the CPU is awake (no root, so no wakelock). Gaps in `wake.log` are suspend periods, which is the point.
- Optional: `phone/forcer.sh END` (same launch method) forces deep idle whenever unplugged and screen off ≥60 s.
  Stop with `touch /data/local/tmp/fcmlog/stop_forcer`, then `adb shell dumpsys deviceidle unforce`.

Pull and analyze:

```sh
D=runs/$(date +%F)_phonelog; mkdir -p $D
adb pull /data/local/tmp/fcmlog/. $D
adb shell dumpsys activity service com.google.android.gms/.gcm.GcmService > $D/gcm_end.txt
adb shell dumpsys battery > $D/battery_end.txt
python3 analysis/analyze_fcmlog.py $D "2026-12-17 07:46"     # start time of the run, local
adb shell rm -rf /data/local/tmp/fcmlog /data/local/tmp/fcmlog.sh /data/local/tmp/forcer.sh
```

The analysis prints plug/unplug transitions, time in deep IDLE, heartbeat ack latency and gaps (>200 s is
suspicious with a 3-min keepalive), close/reconnect lines, and per-message delivery delay by app.

### Logger files (`fcmlog/`)

| File | Contents |
|---|---|
| `sock.log` | Push socket line from `/proc/net/tcp6` on change or every 60 s (state, tx/rx queue, timer, retransmits) |
| `probes.log` | `BASE` every 5 min, `BURST` every 3 s while the socket has unacked data: ping6 Cloudflare, ping6 the mtalk peer, ping4 Cloudflare, fresh TCP connect to peer:5228 |
| `signal.log` | LTE RSSI/RSRP/RSRQ/SNR, data registration, channel; on change or every 10 min |
| `state.log` | Wi-Fi, screen, power source, deep/light doze state, route interface |
| `wake.log` | Loop gaps ≥5 s (= the phone was suspended) |
| `gcm_lines_raw.log` | GcmService event-log lines, appended every 10 min (duplicates are normal; the analyzer dedupes) |
| `events.log` | start/end, OUTSTANDING/CLEARED socket events |

## Privacy

Battery history (`dumpsys batterystats --history`, written as `bh_end.txt` by `sockwatch.py`) lists every app's
activity. Keep `runs/` out of git (see `.gitignore`) and don't share those files.
