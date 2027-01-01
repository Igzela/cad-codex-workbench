from build123d import import_step,Plane,Solid
import math,sys,json,csv
from pathlib import Path
from validators.common.step_faces import cylindrical_faces
fn=sys.argv[1]
trial='trial' in fn
obj=import_step(fn);parts={a.label:a for a in obj.children}
assert len(parts)==700
ports=[('shell_nozzle_N1',0,225,1,49.5,630),('shell_nozzle_N2',0,5055,-1,49.5,630),('water_nozzle_N3',110,-300,-1,74.5,600),('water_nozzle_N4',110,-300,1,74.5,600),('vent_nozzle_N5',0,2640,1,20.5,550),('drain_nozzle_N6',0,2640,-1,20.5,550)]
for name,x,z,sign,r,tip in ports:
 parent='channel_front' if x else 'shell'
 probe=Solid.make_cylinder(r-.05,tip-300+1,Plane(origin=(x,300*sign,z),z_dir=(0,sign,0)))
 for piece in (name,parent):
  common=parts[piece].intersect(probe)
  vol=sum(v.volume for v in common.solids()) if common else 0
  print(name,piece,'obstruction mm3',vol,flush=True);assert vol<1e-4
def strip(w):
 r=398
 return 2*(w*math.sqrt(r*r-w*w)+r*r*math.asin(w/r))
for end in ['front','rear']:
 sheet=parts['tube_sheet_'+end];div=parts['pass_divider_'+end]
 A=math.pi*(470**2-392*12.7**2-24*11**2)
 cut=strip(6)*(1.5 if end=='front' else 1)-(72 if end=='front' else 0)
 V=A*75-5*(cut+math.pi*(430**2-398**2))-(6*math.pi*64*25 if end=="front" else 0)
 print(end,'plate',V,sheet.volume,'delta',sheet.volume-V,flush=True)
 assert abs(sheet.volume-V)<.1
 for x,y in ([(0,95),(95,0)] if end=='front' else [(95,0)]):
  for depth in (.5,2.5,5.2):
   point=(x,y,depth if end=='front' else 5280-depth)
   assert bool(parts["gasket_"+end].is_inside(point))==(1<depth<5)
   assert bool(sheet.is_inside(point))==(depth>5) and bool(div.is_inside(point))==(depth<1)
for i in range(30):
 b=parts[f'baffle_{i:02}'];bb=b.bounding_box()
 assert abs((bb.min.Z+bb.max.Z)/2-320-i*160)<.001
 bores=cylindrical_faces(b)
 rods=[f for f in bores if abs(f['radius']-8.3)<.001]
 assert len(rods)==6
 for j in range(6):
  rb=parts[f'tie_rod_{j}'].bounding_box().center()
  assert min(math.hypot(r['position'][0]-rb.X,r['position'][1]-rb.Y) for r in rods)<.001
  sp=parts[f'spacer_{j}_{i:02}'].bounding_box()
  assert abs(sp.max.Z-bb.min.Z)<.001
  assert abs(sp.min.Z-(75 if not i else 323+(i-1)*160))<.001
print('30 baffles, 180 tie rod holes and 180 spacers verified',flush=True)
for name in ('gasket_front','gasket_rear'):
 b=parts[name].bounding_box();print(name,b,flush=True)
for name in ('channel_front','channel_rear','tie_rod_0','bolt_front_00','bolt_rear_00','main_flange_0','main_flange_1'):
 print(name,parts[name].bounding_box())
