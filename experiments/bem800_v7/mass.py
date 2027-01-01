from build123d import import_step,CenterOf
from math import *
import json
from pathlib import Path
obj=import_step('BEM800_V7.step')
d={v.label:v for v in obj.children}
assert len(d)==700
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
mass,moment=0.,0.
for x in d.values():
 props=GProp_GProps()
 BRepGProp.VolumeProperties_s(x.wrapped,props,1e-7)
 dm=props.Mass()*7850e-9
 mass+=dm
 moment+=dm*props.CentreOfMass().Z()
cg=moment/mass
assert abs(mass-5709.16)<.01,mass
print('steel equivalent',mass,'CG',cg,flush=True)
p=[d['saddle_'+str(i)].bounding_box().center().Z for i in range(2)]
R=mass*9.81/1000
print('supports',p,'dry reactions',R*(p[1]-cg)/(p[1]-p[0]),R*(cg-p[0])/(p[1]-p[0]),flush=True)
for i in range(6):
 rod=d[f'tie_rod_{i}'].bounding_box()
 nuts=[d[f'locknut_{i}_{j}'].bounding_box() for j in range(2)]
 assert abs(rod.size.Z-4945)<.001 and abs(rod.max.Z-nuts[-1].max.Z-5.4)<.001
 assert all(abs(n.size.Z-14.8)<.001 for n in nuts)
for n,x in d.items():
 if n.startswith('bolt_'):
  expected=pi*100*165+2*(sqrt(3)*450-pi*100)*18
  assert abs(x.volume-expected)<.01
  faces=[f.bounding_box() for f in x.faces() if f.bounding_box().size.Z<.001]
  z=sorted(set(round(f.min.Z,2) for f in faces))
  assert [round(b-a,2) for a,b in zip(z,z[1:])]==[5,18,119,18,5],z
print('M16 + M20 dimensions PASS')
