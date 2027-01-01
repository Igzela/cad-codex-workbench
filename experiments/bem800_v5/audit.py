import json,math,csv,itertools
from math import *
s=json.load(open("verified.json"));r=s['report'];b=s['brep']
assert b['passed'] and b['all_valid'] and b['closed_shells'] and b['solids_count']==672
assert not r['errors'] and not r['clashes'] and r['interference_volume_mm3']==0
a=list(csv.DictReader(open("tube_map.csv")))
assert [sum(t['pass_group']==str(i) for t in a) for i in range(1,5)]==[98]*4
pts=[]
for t in a:
 q=r['components'][t['STEP']];p=[(x+y)/2 for x,y in zip(q['bbox_min_mm'],q['bbox_max_mm'])]
 assert dist(p[:2],list(map(float,[t['x_mm'],t['y_mm']])))<.001
 pts.append(p[:2])
print('min pitch / groove / outer groove / rods to tube / dummy to tube')
print(min(dist(x,y) for x,y in itertools.combinations(pts,2)),min(min(map(abs,p)) for p in pts)-18.7,398-max(hypot(*p) for p in pts)-12.7,min(dist(p,(380*cos(radians(a)),380*sin(radians(a)))) for a in (0,26,-26,180,154,-154) for p in pts)-25,min(dist(p,(0,y)) for y in [-144,0,144] for p in pts)-28.5)
print('max span',max(max(b-a for a,b in itertools.pairwise([50]+[225+i*162 for i in range(26) if (-1)**i*p[1]>=-200+12.7]+[4450])) for p in pts))
print(r['nozzle_baffle_clearance_mm'],r['header_flow_regions'])
m=6.9444;Q=m*2220*100
for w,rho,d,core in [(m,825,.099,3.18067),(36.23,994,.149,33.45718)]:
 v=w/(rho*pi*d*d/4);print('v, rho*v2, Δp total',v,rho*v*v,core+1.5*rho*v*v/2000)
for tw in [40,30+Q/(36230*4.17)]:
 p=(tw-30)/110;R=100/(tw-30);z=hypot(R,1)
 dt=(130-tw)/log((140-tw)/10)*z/(R-1)*log((1-p)/(1-R*p))/log((2-p*(1+R-z))/(2-p*(1+R+z)))
 print(tw,dt,409.31636*135.465475*dt/Q-1)
print('water at 40',Q/41700)
print('wall temperature',35+Q/135.4655*(1.25*(.000176+1/5509.608)+.0125/90*log(1.25)))
for temp in (46.79,40.44):
 As=pi*7.7*807.7;At=392*pi*(25**2-20**2)/4;F=195000*12e-6*(90-temp)/(1/As+1/At)
 print(F,F/As,F/At,F/392)
print('hydro',7352.3*9.81/2000)
