from validators.common.step_static_lint import lint_step_file
from validators.common.tolerance_stackup import ToleranceContributor as C,analyze_stackup
import json,dataclasses
for key,v in [('R09',analyze_stackup([C('baffle bore',25.4,.2,0),C('tube',25,.05,.05,-1)],lsl=.35,usl=.65,require_positive_clearance=True)),('R08',lint_step_file('BEM800_V7.step',expected_solid_count=700,forbid_open_shells=True))]:
 d=v.to_dict() if hasattr(v,'to_dict') else dataclasses.asdict(v)
 json.dump(d,open('proof/'+key+'.json','w'),ensure_ascii=False,default=str)
 print(key,str(d)[:400],flush=True)
