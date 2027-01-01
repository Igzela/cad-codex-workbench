import json,glob,ezdxf,re
from validators.common.iso_fits_and_balloons import BomItem,BalloonMarker,reconcile_bom_balloons
from pathlib import Path
m=ezdxf.readfile(glob.glob('drawings/*00_*dxf')[0]).modelspace()
txt=list(m.query('TEXT'))
b=[];a=[];weights=[]
for e in txt:
 x,y,_=e.dxf.insert;t=e.dxf.text
 if e.dxf.layer=='CALLOUTS' and t.isdecimal():a.append(BalloonMarker(int(t),x,y))
 if e.dxf.layer=='TEXT_NOTES' and 1000<x<1006 and 73<y<215 and t.isdecimal():
  row=sorted([(v.dxf.insert.x,v.dxf.text) for v in txt if v.dxf.insert.x>1008 and abs(v.dxf.insert.y-y)<.3])
  b.append(BomItem(int(t),row[1][1],int(re.match(r'\d+',row[2][1])[0])))
  weights.append(float(row[-1][1]))
r=reconcile_bom_balloons(b,a).to_dict()
Path('proof/R10.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
print(len(a),len(b),sum(weights),str(r)[:150])
assert r['passed'] and len(a)==len(b)==22 and abs(sum(weights)-5708.9)<.01
