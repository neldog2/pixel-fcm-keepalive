# Tasker setup

Two exports of the same setup (Tasker 6.7.9). Both have the home Wi-Fi names replaced with
`YOUR-HOME-SSID/YOUR-HOME-SSID-2.4G`: put your own SSIDs in (separated by `/`) before importing, or fix the Wi-Fi
context in Tasker afterwards.

- **`FCM_Keepalive.prf.xml`** (use this one): the profile with its task. Importing **adds** it to your existing
  Tasker setup: copy the file to the phone, then in Tasker long-press the **PROFILES** tab → **Import Profile** → pick the file.
  Tasker shows a "review imported items" warning; the profile arrives switched on.
- `fcm-keepalive.xml`: a full Tasker data backup (⋮ → Data → Restore). Restore **replaces your whole Tasker
  configuration**, so only use it on a phone with nothing else in Tasker.

Or build it by hand from the steps below.

## Profile "FCM Keepalive"
- **Time**: Repeat every 3 minutes (no From/To).
- **State → Net → Wifi Connected**: SSID = your home network(s), separated by `/`, **Invert** checked.
  The keepalive is only needed off your own Wi-Fi: home routers don't drop idle connections, and Google Play
  services learns a long interval there by itself. Other Wi-Fi networks get the keepalive too.

## Task "FCM Heartbeat"
1. **Send Intent**: Action `com.google.android.intent.action.MCS_HEARTBEAT`, Target `Broadcast Receiver`.
2. **Java Code**:
   ```java
   pm=context.getSystemService("power");wl=pm.newWakeLock(1,"tasker:fcmhb");wl.acquire(7000L);
   ```
   A 7 s partial wakelock, so the CPU stays up long enough to retransmit the heartbeat or receive its ack.
   Tasker's **Wait** action does NOT hold a wakelock (it just schedules an alarm), so don't use it for this.

## Tasker settings
- Preferences → Monitor → **Reliable Alarms: Never**. "Always" uses wake-from-idle alarms that keep the phone out of
  deep doze entirely. "Never" uses allow-while-idle alarms, which may slip up to ~60 s (hence 3 min, not 4, against a ~300 s cutoff).
- Battery: Tasker **Unrestricted**.
- Don't use the Tick event for shorter intervals: it holds a permanent wakelock.

## Checking it works
`adb shell dumpsys power | grep tasker:fcmhb` shows the wakelock taken and released every 3 min.
The GcmService dump (see the top-level README) should show a `Sent Client HB` / `Received Client HB Ack` pair at the same times.

## Importing or exporting with adb (no root)
Tasker needs storage access plus the photo, video and audio read permissions to import or export these files
(on the phone it prompts for each; tested 2026-12-18 with Tasker 6.7.9 on Android 17). Revoking a
permission kills Tasker, so back out of Tasker (BACK until another app is in front) before revoking; it restarts
its monitor by itself.
```sh
P=net.dinglisch.android.taskerm
adb push FCM_Keepalive.prf.xml /sdcard/Download/
adb shell appops set $P MANAGE_EXTERNAL_STORAGE allow
for m in IMAGES VIDEO AUDIO; do adb shell pm grant $P android.permission.READ_MEDIA_$m; done
# Tasker: long-press PROFILES tab → Import Profile → Download/FCM_Keepalive.prf.xml ; then BACK out of Tasker
adb shell appops set $P MANAGE_EXTERNAL_STORAGE default
for m in IMAGES VIDEO AUDIO; do adb shell pm revoke $P android.permission.READ_MEDIA_$m; done
adb shell rm /sdcard/Download/FCM_Keepalive.prf.xml
```
To export the profile: same grants, long-press the
profile → ⋮ → Export → XML to Storage (it lands in /sdcard/Tasker/profiles/ and opens a share sheet: press BACK),
pull the file, then revoke (`pm revoke ...`, `appops ... default`) and delete it.
Full backup: ⋮ → Data → Backup (say No to Google Drive) → /sdcard/Tasker/configs/user/backup.xml.
Files in /sdcard are readable by other apps, so don't leave them there.
