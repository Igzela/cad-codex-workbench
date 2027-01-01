from pathlib import Path
import json,hashlib
from build123d import import_step
from autocad.scripts import bem800_gbt_drawing as g
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
p=Path('BEM800_V5.step')
model=import_step(p)
parts=list(model.children);d={i.label:i for i in parts}
r=json.load(open('verified.json'))['report']
assert len(d)==len(parts)==672 and set(d)==set(r['components'])
for k,v in d.items():
 b=v.bounding_box();a=r['components'][k]
 for point,key in [(b.min,'bbox_min_mm'),(b.max,'bbox_max_mm')]:
  assert max(abs(x-y) for x,y in zip(point,a[key]))<.001,k
print('STEP labels and positions verified',flush=True)
out=Path('drawings')
views=g.render_bem800_3d_views(parts,d,out)
src=out/'gbt_suite_manifest.json'
m=json.loads(src.read_text());m['renders_3d']=views;m['step_sha256']=sha(p);m['view_sha256']={k:sha(v) for k,v in views.items()}
src.write_text(json.dumps(m,indent=2,ensure_ascii=False))
print(views)
