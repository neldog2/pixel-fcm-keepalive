# Tasker setup

`fcm-keepalive.xml` is a Tasker data backup (Tasker 6.7.9) containing one profile and one task.
The home Wi-Fi names are replaced with `YOUR-HOME-SSID/YOUR-HOME-SSID-2.4G`: edit that before importing, or fix the
Wi-Fi context in Tasker afterwards. (Tasker's "Restore" replaces your whole configuration. On an existing setup,
build it by hand from the steps below.)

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
   (The export has spaces after the dots, which the keyboard added. Harmless.)

## Tasker settings
- Preferences → Monitor → **Reliable Alarms: Never**. "Always" uses wake-from-idle alarms that keep the phone out of
  deep doze entirely. "Never" uses allow-while-idle alarms, which may slip up to ~60 s (hence 3 min, not 4, against a ~300 s cutoff).
- Battery: Tasker **Unrestricted**.
- Don't use the Tick event for shorter intervals: it holds a permanent wakelock.

## Checking it works
`adb shell dumpsys power | grep tasker:fcmhb` shows the wakelock taken and released every 3 min.
The GcmService dump (see the top-level README) should show a `Sent Client HB` / `Received Client HB Ack` pair at the same times.

## Importing with adb (no root)
Tasker needs storage access to read or write the backup, and revoking a permission kills Tasker. So back out of
Tasker (BACK until another app is in front) before revoking.
```sh
P=net.dinglisch.android.taskerm
adb push fcm-keepalive.xml /sdcard/Tasker/configs/user/backup.xml
adb shell appops set $P MANAGE_EXTERNAL_STORAGE allow
# Tasker: ⋮ → Data → Restore → pick backup.xml ; then BACK out of Tasker
adb shell appops set $P MANAGE_EXTERNAL_STORAGE default
adb shell rm /sdcard/Tasker/configs/user/backup.xml
```
To export: same grant, then ⋮ → Data → Backup (say No to Google Drive), pull the file, revoke, delete it.
The backup in /sdcard is readable by other apps, so don't leave it there.
