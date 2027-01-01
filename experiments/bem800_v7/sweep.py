from build123d import import_step,Plane,Solid
obj=import_step('BEM800_V7.step')
parts={a.label:a for a in obj.children}
obs={n:(p,p.bounding_box()) for n,p in parts.items() if not n.startswith("bolt_")}
count=0
for n,b in parts.items():
 if not n.startswith("bolt_"):continue
 x,y,z=b.bounding_box().center()
 for r,a,d in [(21,75,145),(21,-114,-44),(10,-210,98)]:
  if 'rear' in n:a,d=5280-d,5280-a
  tool=Solid.make_cylinder(r,d-a,Plane(origin=(x,y,a)))
  for k,(p,t) in obs.items():
   if t.max.Z<=a+.0001 or t.min.Z>=d-.0001 or t.min.X>=x+r or t.max.X<=x-r or t.min.Y>=y+r or t.max.Y<=y-r:continue
   common=p.intersect(tool)
   v=sum(s.volume for s in common.solids()) if common else 0
   assert v<.0001,(n,k,r,a,d,v)
  count+=1
assert count==144
print(count,'PASS socket OD42 depth70 both sides and bare stud OD20 stroke143 toward channel')
