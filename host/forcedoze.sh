#!/bin/bash
# usage: forcedoze.sh [SECONDS=900]  screen off, fake unplug, force deep idle, watch FCM heartbeats; restores on exit
S=${ANDROID_SERIAL:?set ANDROID_SERIAL}; DUR=${1:-900}; G="dumpsys activity service com.google.android.gms/.gcm.GcmService"
a(){ adb -s $S shell "$@"; }
cleanup(){ a dumpsys deviceidle unforce >/dev/null; a dumpsys battery reset; echo "$(date +%T) restored: unforce + battery reset; idle=$(a dumpsys deviceidle get deep)"; }
trap cleanup EXIT
echo "$(date +%T) wifi_on=$(a settings get global wifi_on)"
a input keyevent SLEEP; sleep 2
a dumpsys battery unplug
echo "$(date +%T) force-idle: $(a dumpsys deviceidle force-idle | tr '\n' ' ')"
start=$(a date +%H:%M:%S); seen=""; end=$(( $(date +%s) + DUR )); day=$(a date +%m-%d)
while [ $(date +%s) -lt $end ]; do
  st="deep=$(a dumpsys deviceidle get deep) light=$(a dumpsys deviceidle get light)"
  out=$(a $G | grep -E "^\s+$day [0-9:.]+ " | awk -v s="$start" '$2>=s' | grep -E "Client HB|Close err|Connecting using|doze")
  while IFS= read -r l; do [ -z "$l" ] && continue; grep -qxF "$l" <<<"$seen" || { echo "$(sed 's/^ *//' <<<"$l" | cut -c1-90)  [$st]"; seen="$seen"$'\n'"$l"; }; done <<<"$out"
  sleep 15
done
echo "$(date +%T) watch done"
