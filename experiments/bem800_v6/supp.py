from build123d import Plane
from autocad.scripts import bem800_gbt_drawing as g
from validators.common.dxf_diff_lint import lint_dxf
from validators.common.dxf_sheet_qa import audit_dxf_sheets
from pathlib import Path
import json
s=g.GbtSheet("A1",binding=True,lineweight_group=5);g._set_cjk_font(s)
s.add_title_block(g.TitleBlockData(drawing_title="密封与拉杆装配详图",drawing_number="KJ-F01",scale_label="1:5",material="见总图",mass_kg="—",sheet_index=1,sheet_total=1,designer="",reviewer="",organization="",standard_note="设计评审用"))
g._clean_text_insert_for_lint(s)
parts={p.label:p for p in g.build_components(g.load_spec(g.DEFAULT_SPEC))}
seen=set()
def note(t,x,y,h=3.6):g._add_label(s,t,x,y,h,center=True)
for x,k,t in [(163,'gasket_front','前垫片   T 形'),(420,'gasket_rear','后垫片   一字形'),(686,'tube_sheet_rear','后管板   密封面')]:
 z=1 if k!='gasket_rear' else -1
 box=g._place_projection_view(s,parts[k],(0.,0.,z),(0.,1.,0.),(x,449),.2,seen)
 g._draw_centerline_cross(s,x,449,98,98,ext=2)
 g._draw_linear_dim_manual(s,(box[0],449),(box[2],449),561,'φ940' if x>500 else 'φ856 / 内径 φ798',horizontal=True,text_h=3.5)
 note(t,x,337,4.5)
 note('δ75，环槽 φ796/860，分程槽 12×5，槽底共面' if x>500 else '装配厚度 4，筋宽 10，筋中心对正分程槽',x,324)
pl=Plane(origin=(380,0,0),x_dir=(0,0,1),z_dir=(-1,0,0))
for center,window,keys,text,desc in [((174,224),(40,120,-23,23),['tube_sheet_front','tie_rod_0','spacer_0_00'],'前端旋入   2:1','M16 旋入 22，盲孔深 25，首段定距管 144'),((442,224),(4943,5021,-21,21),['tie_rod_0','spacer_0_29','baffle_29','locknut_0_0','locknut_0_1'],'尾端锁紧   2:1','板厚 6，末板外伸 35，双螺母 2×14.8，余 5.4')]:
 g._place_section_view(s,[parts[k] for k in keys],pl,center,2,seen,window=window,rear_hlr=False,hatch_scale=2.4)
 note(text,center[0],147,4.5);note(desc,center[0],132)
pl=Plane(origin=(0,0,0),x_dir=(0,0,1),z_dir=(-1,0,0))
g._place_section_view(s,[parts[k] for k in ('main_flange_0','channel_front','tube_sheet_front','gasket_front')],pl,(689,224),2,seen,window=(-23,23,385,445),rear_hlr=False,hatch_scale=2.2)
note('前端环槽局部剖面   2:1',689,147,4.5);note('法兰凸台高 5，进入环槽 1，垫厚 4',689,132)
for i,t in enumerate(['定位与装配说明    /    配合尺寸单位 mm','1. 前垫片与后管板按壳侧观察，后垫片按管箱侧观察。两环垫各 1 件，按装配态绘制。','2. 管孔及螺栓孔与前管板同轴，后板不开拉杆盲孔。换热管孔坐标见 tube_map.csv。','3. 六根拉杆位于 R380，角度自 +x 计为 0°、±26°、±154°、180°。杆长 4963，末端螺纹长 60。','4. 螺纹用名义轮廓表示。垫片压缩量、螺纹退刀、槽底圆角与预紧载荷须在制造设计前核定。']):
 g._add_label(s,t,56,93-i*13,4.5 if not i else 3.5)
g._mirror_model_to_paperspace(s,'KJ-F01')
f=s.save_dxf_atomic(Path('detail/KJ-F01_A1_密封与拉杆装配详图.dxf'));g._export_pdf_and_png(f,841.,594.,dpi=180)
q=audit_dxf_sheets(f,profile='gbt');r=lint_dxf(f)
Path('proof/detail.json').write_text(json.dumps([q,r.to_dict()],default=str,ensure_ascii=False))
print(q['error_count'],q['warning_count'],r.error_count,r.warning_count,r.conforms)
