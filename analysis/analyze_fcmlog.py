import re,sys,time,datetime as dt,collections
"""Analyze an on-phone fcmlog pull.
usage: eve.py LOGDIR "YYYY-MM-DD HH:MM"   (LOGDIR holds state.log/gcm_lines_raw.log, or LOGDIR/fcmlog/ does)
Reports power transitions, deep-IDLE time, heartbeat ack latency/gaps, close/connect lines,
and per-message delivery latency (FCM id prefix = server send time in ms)."""
import os
D=sys.argv[1]; F=D+'/fcmlog/' if os.path.isdir(D+'/fcmlog') else D+'/'
T0=dt.datetime.strptime(sys.argv[2],'%Y-%m-%d %H:%M').timestamp()
lt=lambda t: time.strftime('%H:%M:%S',time.localtime(t))
# power periods
print('== power/screen transitions')
prev=None
for l in open(F+'state.log'):
    p=l.split(); t=float(p[0])
    if t<T0-600: continue
    pw='plug' if ('ACpowered:true' in l or 'USBpowered:true' in l) else 'batt'
    if pw!=prev: print(lt(t),pw); prev=pw
# deep idle time
st=[(float(l.split()[0]),re.search(r'deep=(\w+)',l).group(1)) for l in open(F+'state.log')]
st=[x for x in st if x[0]>=T0]
idle=sum(b[0]-a[0] for a,b in zip(st,st[1:]) if a[1]=='IDLE')
print('deep IDLE time since start: %.0f min of %.0f'%(idle/60,(st[-1][0]-T0)/60))
# GCM lines (UTC? check) -- lines have local date
seen=set(); ev=[]
for l in open(F+'gcm_lines_raw.log'):
    m=re.match(r'(\d\d-\d\d \d\d:\d\d:\d\d\.\d+) net=\S+ (.*)',l.strip())
    if not m or m.group(0) in seen: continue
    seen.add(m.group(0))
    t=dt.datetime.strptime(time.strftime('%Y',time.localtime(T0))+'-'+m.group(1),'%Y-%m-%d %H:%M:%S.%f').timestamp()
    if t>=T0: ev.append((t,m.group(2)))
ev.sort()
hb=[];last=None
for t,s in ev:
    if s.startswith('Sent Client HB'): last=t
    elif s.startswith('Received Client HB Ack') and last: hb.append((last,t-last)); last=None
print('== heartbeats since start: %d acked'%len(hb))
lat=sorted(x[1] for x in hb); 
if lat: print(' ack latency median %.2fs max %.2fs'%(lat[len(lat)//2],lat[-1]))
for a,l in hb:
    if l>2: print(' slow ack',lt(a),'%.1fs'%l)
gaps=[b[0]-a[0] for a,b in zip(hb,hb[1:])]
if gaps: print(' HB gaps: max %.0fs, >200s: %d'%(max(gaps),sum(g>200 for g in gaps)))
for a,b in zip(hb,hb[1:]):
    if b[0]-a[0]>200: print('  gap',lt(a[0]),'->',lt(b[0]),'%.0fs'%(b[0]-a[0]))
print('== close/connect')
for t,s in ev:
    if re.search(r'[Cc]lose|[Cc]onnect|err',s) and 'HB' not in s: print(' ',lt(t),s[:110])
print('== messages (latency from id prefix)')
for t,s in ev:
    m=re.match(r'Received (\S+) 0:(\d{13})',s)
    if m:
        lat=t-int(m.group(2))/1000
        pr=''
        print(' %s %-40s lat %6.1fs'%(lt(t),m.group(1),lat))
