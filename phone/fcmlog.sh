#!/system/bin/sh
# On-phone FCM connection logger (runs as adb shell uid, survives unplug when started detached).
# usage: sh fcmlog.sh END_EPOCH      stop early: touch /data/local/tmp/fcmlog/stop
D=/data/local/tmp/fcmlog
mkdir -p $D; cd $D || exit 1
echo $$ > pid
END=$1
now() { date +%s; }
ts() { date +%s.%N | cut -c1-14; }
G=com.google.android.gms/.gcm.GcmService
peer=2607:f8b0:4023:3c03::bc   # refreshed from the GcmService dump
GMS_UID=$(cmd package list packages -U com.google.android.gms | grep -m1 -oE 'package:com.google.android.gms uid:[0-9]+' | cut -d: -f3)
[ -n "$GMS_UID" ] || { echo "could not find Google Play services uid" >&2; exit 1; }
refresh_gcm() {
  dumpsys activity service $G > gcm_tmp.txt 2>/dev/null
  p=$(grep -oE 'connected=mtalk.google.com/[0-9a-f:.]+' gcm_tmp.txt | cut -d/ -f2)
  [ -n "$p" ] && peer=$p
  grep -E '^ +[0-9]{2}-[0-9]{2} [0-9:.]+ net=' gcm_tmp.txt | sed 's/^ *//' >> gcm_lines_raw.log
  sed -n '/Hourly Activity/,/High Latency/p' gcm_tmp.txt > gcm_summary_last.txt
}
probe() {
  c6=$(ping6 -c1 -W3 2606:4700:4700::1111 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
  g6=$(ping6 -c1 -W3 $peer 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
  c4=$(ping -c1 -W3 1.1.1.1 2>&1 | grep -oE 'time=[0-9.]+' || echo FAIL)
  t0=$(date +%s%N); echo | toybox nc -6 -w 4 $peer 5228 >/dev/null 2>&1; rc=$?; t1=$(date +%s%N)
  echo "$(ts) $1 peer=$peer cf6=$c6 mtalk6=$g6 cf4=$c4 tcp5228_rc=$rc tcp_ms=$(( (t1-t0)/1000000 ))" >> probes.log
}
echo "$(ts) start pid=$$ end=$END" >> events.log
refresh_gcm
last_sock=""; last_sock_t=0; run=0; burst_until=0; next_probe=0; next_sig=0; next_gcm=$(( $(now) + 600 ))
last_sig=""; last_sig_t=0; last_misc=""; last_loop=$(now)
while [ $(now) -lt $END ] && [ ! -e $D/stop ]; do
  t=$(now)
  # gap = phone was suspended (or loop stalled)
  [ $(( t - last_loop )) -ge 5 ] && echo "$(ts) resumed after ${t}-${last_loop}=$(( t - last_loop ))s" >> wake.log
  last_loop=$t
  # push socket state (GMS_UID = Google Play services, port 5228 = 0x146C)
  s=$(grep -i ':146C ' /proc/net/tcp6 /proc/net/tcp 2>/dev/null | grep " $GMS_UID " | sed 's/^[^:]*: *//')
  if [ "$s" != "$last_sock" ] || [ $(( t - last_sock_t )) -ge 60 ]; then
    echo "$(ts) $s" >> sock.log; last_sock="$s"; last_sock_t=$t
  fi
  est=$(echo "$s" | awk '$4=="01"' | head -1)
  set -- $est
  if [ -n "$est" ] && [ "${5%%:*}" != "00000000" ]; then
    run=$(( run + 1 ))
    if [ $run -eq 3 ]; then
      echo "$(ts) OUTSTANDING tx=${5%%:*} retr=$7 timer=$6 -> burst probes" >> events.log
      burst_until=$(( t + 75 ))
    fi
  else
    [ $run -ge 3 ] && echo "$(ts) CLEARED after ~${run} samples" >> events.log
    run=0
  fi
  # probes: every 3 s while a heartbeat is unanswered, otherwise every 5 min
  if [ $t -lt $burst_until ]; then probe BURST
  elif [ $t -ge $next_probe ]; then probe BASE; next_probe=$(( t + 300 )); fi
  # signal + device state every 30 s, logged on change (or every 10 min)
  if [ $t -ge $next_sig ]; then
    next_sig=$(( t + 30 ))
    sg=$(dumpsys telephony.registry 2>/dev/null | grep -oE 'mLte=CellSignalStrengthLte: rssi=-?[0-9]+ rsrp=-?[0-9]+ rsrq=-?[0-9]+ rssnr=-?[0-9]+|mDataRegState=[0-9]+\([A-Z_]+\)|mChannelNumber=[0-9]+' | head -3 | tr '\n' ' ')
    if [ "$sg" != "$last_sig" ] || [ $(( t - last_sig_t )) -ge 600 ]; then
      echo "$(ts) $sg" >> signal.log; last_sig="$sg"; last_sig_t=$t
    fi
    m="wifi=$(settings get global wifi_on) $(dumpsys power | grep -m1 -oE 'mWakefulness=[A-Za-z]+') $(dumpsys battery | grep -E 'AC powered|USB powered|Wireless powered' | tr -d ' ' | tr '\n' ' ') deep=$(dumpsys deviceidle get deep) light=$(dumpsys deviceidle get light) iface=$(ip -6 route get $peer 2>/dev/null | grep -oE 'dev [a-z0-9]+')"
    [ "$m" != "$last_misc" ] && { echo "$(ts) $m" >> state.log; last_misc="$m"; }
  fi
  if [ $t -ge $next_gcm ]; then refresh_gcm; next_gcm=$(( t + 600 )); fi
  sleep 1
done
refresh_gcm
echo "$(ts) end" >> events.log
rm -f pid
