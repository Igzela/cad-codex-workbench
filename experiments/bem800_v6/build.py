from cadquery.scripts.kerosene_cooler import build_kerosene_cooler
from cadquery.scripts.drawing_geometry import verify_step_brep_integrity
from validators.common.spec_loader import load_spec
from validators.kerosene_cooler import measure_cooler
from build123d import export_step,import_step
import json
from pathlib import Path
s=Path(__file__).resolve().parents[2] / "specs/assemblies/kerosene_cooler.yaml"
f=Path('BEM800_V6.step')
model=build_kerosene_cooler(load_spec(s));model.label='BEM800_V6_ACADEMIC'
print(len(model.solids()),flush=True)
export_step(model,f)
obj=import_step(f)
v=verify_step_brep_integrity(f,shape=obj)
print(v['passed'],v['solids_count'],flush=True)
r=measure_cooler(s,f,shape=obj)
print(r['errors'][:8],r.get('clashes',[])[:8],r.get('interference_volume_mm3'),r.get('steel_mass_kg'))
Path('verified.json').write_text(json.dumps(dict(brep=v,report=r),ensure_ascii=False,default=str))
