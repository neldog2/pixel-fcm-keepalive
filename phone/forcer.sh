#!/system/bin/sh
# Force deep doze whenever unplugged + screen off >= 60 s; release on unlock or plug-in.
# usage: sh forcer.sh END_EPOCH     stop: touch /data/local/tmp/fcmlog/stop_forcer
D=/data/local/tmp/fcmlog; cd $D || exit 1
END=$1; forced=0; off_since=0
ts() { date +%s.%N | cut -c1-14; }
log() { echo "$(ts) $*" >> force.log; }
log "forcer start pid=$$"
while [ $(date +%s) -lt $END ] && [ ! -e $D/stop_forcer ]; do
  t=$(date +%s)
  pw=$(dumpsys battery | grep -cE '(AC|USB|Wireless) powered: true')
  wk=$(dumpsys power | grep -m1 -oE 'mWakefulness=[A-Za-z]+' 2>/dev/null); wk=${wk#*=}
  kg=$(dumpsys window | grep -m1 -oE 'isKeyguardShowing=(true|false)' 2>/dev/null); kg=${kg#*=}
  if [ "$pw" -gt 0 ]; then
    [ $forced -eq 1 ] && { dumpsys deviceidle unforce >/dev/null; forced=0; log "unforce: plugged in"; }
    off_since=0
  elif [ "$wk" = "Awake" ] && [ "$kg" = "false" ]; then
    [ $forced -eq 1 ] && { dumpsys deviceidle unforce >/dev/null; forced=0; log "unforce: user unlocked"; }
    off_since=0
  elif [ "$wk" != "Awake" ]; then
    [ $off_since -eq 0 ] && off_since=$t
    if [ $forced -eq 0 ] && [ $(( t - off_since )) -ge 60 ]; then
      r=$(dumpsys deviceidle force-idle | tr '\n' ' '); forced=1; log "force-idle (screen $wk, unplugged): $r"
    fi
  else
    off_since=0   # screen on but locked: leave as is
  fi
  sleep 5
done
[ $forced -eq 1 ] && { dumpsys deviceidle unforce >/dev/null; log "unforce: forcer exit"; }
log "forcer end"
