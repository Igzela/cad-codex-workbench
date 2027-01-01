from pathlib import Path
from validators.common.dxf_diff_lint import lint_dxf
from validators.common.dxf_sheet_qa import audit_dxf_sheets
from pypdf import PdfReader
import ezdxf,json,sys
folder=Path(sys.argv[1])
files=sorted(folder.glob('KJ*.dxf'));assert len(files)==4
for i,f in enumerate(files):
 m=ezdxf.readfile(f).modelspace()
 t='\n'.join(e.dxf.text for e in m.query('TEXT MTEXT'))
 for txt in [('M20×140','25×162'),('763.08','δ=50','16Mn II级'),('φ16.6','156 件'),('后隔板定位',)][i]:assert txt in t,(i,txt)
 assert 'φ772' not in t
 page=PdfReader(f.with_suffix('.pdf')).pages[0]
 print(i,round(float(page.mediabox.width)*25.4/72,2),round(float(page.mediabox.height)*25.4/72,2))
 if not i:
  from math import hypot
  ring=0
  for h in m.query('HATCH'):
   for p in h.paths:
    pts=getattr(p,'vertices',[])
    if len(pts)==4 and all(39.99<=hypot(x-315,y-742)<=41.01 for x,y,*_ in pts):ring+=1
  print('CC annular sectors',ring);assert ring==96
 qa=audit_dxf_sheets(f,profile='gbt');lint=lint_dxf(f)
 print(f.name,qa['error_count'],qa['warning_count'],lint.error_count,lint.warning_count,lint.conforms,flush=True)
 assert not any((qa['error_count'],qa['warning_count'],lint.error_count,lint.warning_count)) and lint.conforms
 Path('proof/'+f.stem+'.json').write_text(json.dumps([qa,lint.to_dict()],ensure_ascii=False,default=str))
