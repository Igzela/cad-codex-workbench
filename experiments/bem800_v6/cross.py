from math import *
import csv,ast,collections,json,re
from pathlib import Path as P
import zipfile
pts=list(csv.DictReader(open('tube_map.csv')))
moved=list(csv.DictReader(open('moved56.csv')))
ids={a['old_id']:a for a in pts}
assert len(ids)==392 and len({t['tube'] for t in moved})==56
for t in moved:
 row=ids[t['tube']]
 assert all(abs(float(t['new_'+v+'_mm'])-float(row[v+'_mm']))<.001 for v in 'xy')
 assert row['pass_group']==t['pass_group']
print('56 relocation records matched, 392 unique original IDs')
r=json.load(open('verified.json'))['report'];c=r['components']
for k,ct in [('dummy_',3),('spacer_',180),('locknut_',12),('tie_rod_',6),('sealstrip_',8),('gasket_',2),('bolt_',48),('baffle_',30)]:
 assert len([n for n in c if n.startswith(k)])==ct
print('hardware counts OK')
for k,d in c.items():
 lo,hi=d['bbox_min_mm'],d['bbox_max_mm']
 if k.startswith('sealstrip_'):
  y,x=max(abs(lo[1]),abs(hi[1])),max(abs(lo[0]),abs(hi[0]))
  gap=400-hypot(y,x)
  print(k,round(gap,3));assert 0<gap<7
 if k.startswith('dummy_'):assert round(lo[2])==199 and round(hi[2])==5001
 if k.startswith('tie_rod_'):assert round(lo[2])==53 and round(hi[2])==5016
 if k.startswith('bolt_'):assert round(hi[2]-lo[2])==165
with open('support.csv','w') as f:
 w=csv.writer(f);w.writerow(['tube','full_holes','cut_edge_openings','max_full_support_span_mm'])
 for t in pts:
  y=float(t['y_mm']);support=[75];n=0
  for i in range(30):
   b=c['baffle_%02d'%i]
   dist=min(b['bbox_max_mm'][1]-y,y-b['bbox_min_mm'][1])
   if dist>12.7:support.append(round(b['bbox_min_mm'][2]+3))
   elif dist>-12.7:n+=1
  support.append(5125);span=max(z-x for x,z in zip(support,support[1:]))
  assert span<=328
  w.writerow([t['STEP'],len(support)-2,n,span])
print('support counts (excluding cut holes)',collections.Counter((a['full_holes'],a['cut_edge_openings']) for a in csv.DictReader(open('support.csv'))))
for line in open('ratings.txt').read().splitlines()[7:]:
 t=list(map(float,line.split()))
 assert abs(100*(t[12]*155.477420426*32.4392854/1541656.8-1)-t[14])<.0001
 assert abs(sum(t[15:18])-t[-1])<.0001
print('thermal index validation OK')
