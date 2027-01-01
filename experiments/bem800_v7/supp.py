from build123d import Plane
from autocad.scripts import bem800_gbt_drawing as g
from validators.common.dxf_diff_lint import lint_dxf
from validators.common.dxf_sheet_qa import audit_dxf_sheets
from pathlib import Path
import json
import math


def _sec_origin(part_list, plane, center, scale, window):
    fs = g.section_faces(part_list, plane, window=window)
    bbs = [fc.bounding_box() for _, fc in fs]
    lim = (
        min(float(b.min.X) for b in bbs),
        min(float(b.min.Y) for b in bbs),
        max(float(b.max.X) for b in bbs),
        max(float(b.max.Y) for b in bbs),
    )
    ox = center[0] - scale * 0.5 * (lim[0] + lim[2])
    oy = center[1] - scale * 0.5 * (lim[1] + lim[3])
    box = (
        ox + scale * lim[0],
        oy + scale * lim[1],
        ox + scale * lim[2],
        oy + scale * lim[3],
    )
    return ox, oy, box, fs


def _all_wire_pts(face):
    pts = []
    for w in [face.outer_wire(), *list(face.inner_wires())]:
        pts.extend(g.wire_points_adaptive(w))
    return pts


s = g.GbtSheet("A1", binding=True, lineweight_group=5)
g._set_cjk_font(s)
s.add_title_block(
    g.TitleBlockData(
        drawing_title="密封与拉杆装配详图",
        drawing_number="KJ-F01",
        scale_label="1:5 / 2:1",
        material="见总图",
        mass_kg="—",
        sheet_index=1,
        sheet_total=1,
        designer="",
        reviewer="",
        organization="",
        standard_note="设计评审用",
    )
)
g._clean_text_insert_for_lint(s)

parts = {p.label: p for p in g.build_components(g.load_spec(g.DEFAULT_SPEC))}
seen = set()


def note(t, x, y, h=3.6):
    g._add_label(s, t, x, y, h, center=True)


# Top row (1:5): front/rear gaskets & rear tubesheet sealing face
for x, k, t in [
    (163, "gasket_front", "前垫片   T 形"),
    (420, "gasket_rear", "后垫片   一字形"),
    (686, "tube_sheet_rear", "后管板   密封面"),
]:
    z = 1 if k != "gasket_rear" else -1
    box = g._place_projection_view(s, parts[k], (0.0, 0.0, z), (0.0, 1.0, 0.0), (x, 449), 0.2, seen)
    g._draw_centerline_cross(s, x, 449, 98, 98, ext=2)
    g._draw_linear_dim_manual(
        s,
        (box[0], 449),
        (box[2], 449),
        561,
        "φ940" if x > 500 else "φ856 / 内径 φ798",
        horizontal=True,
        text_h=3.5,
        text_above=True,
    )
    note(t, x, 337, 4.5)
    note("δ75，环槽 φ796/860，分程槽 12×5，槽底共面" if x > 500 else "装配厚度 4，筋宽 10，筋中心对正分程槽", x, 324)

# Dynamic tie-rod / baffle / spacer / locknut geometry
tsf_bb = parts["tube_sheet_front"].bounding_box()
ts_in_z = float(tsf_bb.max.Z)
tr0_bb = parts["tie_rod_0"].bounding_box()
tr_x0 = 0.5 * (float(tr0_bb.min.X) + float(tr0_bb.max.X))
tr_y0 = 0.5 * (float(tr0_bb.min.Y) + float(tr0_bb.max.Y))
tr_r = math.hypot(tr_x0, tr_y0)
tr_od = float(tr0_bb.max.Y - tr0_bb.min.Y)
tr_front_z = float(tr0_bb.min.Z)
tr_rear_z = float(tr0_bb.max.Z)
tr_len = tr_rear_z - tr_front_z
engage_len = ts_in_z - tr_front_z

sp0_bb = parts["spacer_0_00"].bounding_box()
sp0_len = float(sp0_bb.max.Z - sp0_bb.min.Z)
sp0_od = float(sp0_bb.max.Y - sp0_bb.min.Y)

last_baf_key = sorted(k for k in parts if k.startswith("baffle_"))[-1]
last_sp_key = sorted(k for k in parts if k.startswith("spacer_0_"))[-1]
b_last_bb = parts[last_baf_key].bounding_box()
b_front, b_rear = float(b_last_bb.min.Z), float(b_last_bb.max.Z)
b_thk = b_rear - b_front
ln0_bb = parts["locknut_0_0"].bounding_box()
ln1_bb = parts["locknut_0_1"].bounding_box()
ln_h = float(ln0_bb.max.Z - ln0_bb.min.Z)
ln0_min, ln0_max = float(ln0_bb.min.Z), float(ln0_bb.max.Z)
ln1_max = float(ln1_bb.max.Z)
ext_len = tr_rear_z - b_rear
rem_len = tr_rear_z - ln1_max

# Detail 1 (2:1): Front tie-rod screw-in
pl_tr = Plane(origin=(tr_x0, 0, 0), x_dir=(0, 0, 1), z_dir=(-1, 0, 0))
c1 = (174.0, 224.0)
w1 = (tr_front_z - 13.0, ts_in_z + 45.0, -23.0, 23.0)
p1_list = [parts["tube_sheet_front"], parts["tie_rod_0"], parts["spacer_0_00"]]
ox1, oy1, box1, fs1 = _sec_origin(p1_list, pl_tr, c1, 2.0, w1)
g._place_section_view(s, p1_list, pl_tr, c1, 2.0, seen, window=w1, rear_hlr=False, hatch_scale=2.4)
g._add_centerline_clipped(s, (box1[0] - 5.0, oy1), (box1[2] + 5.0, oy1))

blind_cands = []
for nm, fc in fs1:
    if nm == "tube_sheet_front":
        for x_pt, y_pt in _all_wire_pts(fc):
            if tr_front_z - 10.0 <= x_pt < ts_in_z - 1.0 and abs(y_pt) <= 12.0:
                blind_cands.append(float(x_pt))
blind_min_z = min(blind_cands) if blind_cands else ts_in_z - 25.0
blind_depth = ts_in_z - blind_min_z

x_blind = ox1 + blind_min_z * 2.0
x_tr_f = ox1 + tr_front_z * 2.0
x_ts_in = ox1 + ts_in_z * 2.0
g._draw_linear_dim_manual(
    s,
    (x_tr_f, oy1 + tr_od),
    (x_ts_in, box1[3]),
    box1[3] + 11.0,
    f"旋入 {round(engage_len)}",
    horizontal=True,
    text_h=2.6,
    arrow_len=2.0,
    arrow_w=0.6,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_blind, oy1 + tr_od),
    (x_ts_in, box1[3] + 11.7),
    box1[3] + 25.0,
    f"盲孔深 {round(blind_depth)}",
    horizontal=True,
    text_h=2.6,
    arrow_len=2.0,
    arrow_w=0.6,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_ts_in, box1[1]),
    (box1[2], oy1 - sp0_od),
    box1[1] - 16.0,
    f"定距管长 {round(sp0_len)} (图示截断)",
    horizontal=True,
    text_h=2.6,
    arrow_len=2.0,
    arrow_w=0.6,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_tr_f, oy1 - tr_od),
    (x_tr_f, oy1 + tr_od),
    box1[0] - 15.0,
    f"φ{round(tr_od)}",
    horizontal=False,
    text_h=2.6,
)
g._draw_linear_dim_manual(
    s,
    (box1[2], oy1 - sp0_od),
    (box1[2], oy1 + sp0_od),
    box1[2] + 15.0,
    f"φ{round(sp0_od)}",
    horizontal=False,
    text_h=2.6,
)
note("前端旋入   2:1", c1[0], 144.0, 4.5)
note(f"M16 旋入 {round(engage_len)}，盲孔深 {round(blind_depth)}，首段定距管 {round(sp0_len)}", c1[0], 130.0)

# Detail 2 (2:1): Rear tie-rod dual locknuts
c2 = (442.0, 224.0)
w2 = (b_front - 14.0, tr_rear_z + 23.0, -21.0, 21.0)
p2_list = [parts["tie_rod_0"], parts[last_sp_key], parts[last_baf_key], parts["locknut_0_0"], parts["locknut_0_1"]]
ox2, oy2, box2, _ = _sec_origin(p2_list, pl_tr, c2, 2.0, w2)
g._place_section_view(s, p2_list, pl_tr, c2, 2.0, seen, window=w2, rear_hlr=False, hatch_scale=2.4)
g._add_centerline_clipped(s, (box2[0] - 5.0, oy2), (box2[2] + 5.0, oy2))

x_bf = ox2 + b_front * 2.0
x_br = ox2 + b_rear * 2.0
x_ln0_min = ox2 + ln0_min * 2.0
x_ln0_max = ox2 + ln0_max * 2.0
x_ln1_max = ox2 + ln1_max * 2.0
x_tr_r = ox2 + tr_rear_z * 2.0
g._draw_linear_dim_manual(
    s,
    (x_bf, box2[3]),
    (x_br, box2[3]),
    box2[3] + 11.0,
    f"板厚 {round(b_thk)}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
    text_dx=-4.0,
)
g._draw_linear_dim_manual(
    s,
    (x_br, box2[3]),
    (x_ln1_max, oy2 + 24.0),
    box2[3] + 11.0,
    f"2×{ln_h:.1f}={2.0 * ln_h:.1f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
    draw_ext1=False,
)
g._draw_linear_dim_manual(
    s,
    (x_ln1_max, oy2 + 24.0),
    (x_tr_r, oy2 + tr_od),
    box2[3] + 11.0,
    f"余 {rem_len:.1f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
    draw_ext1=False,
    text_dx=12.5,
)
g._draw_linear_dim_manual(
    s,
    (x_br, box2[3] + 11.7),
    (x_tr_r, box2[3] + 11.7),
    box2[3] + 25.0,
    f"末板外伸 {round(ext_len)}",
    horizontal=True,
    text_h=2.6,
    arrow_len=2.0,
    arrow_w=0.6,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_ln0_min, oy2 - 24.0),
    (x_ln0_max, oy2 - 24.0),
    box2[1] - 16.0,
    f"{ln_h:.1f}",
    horizontal=True,
    text_h=2.6,
    arrow_len=2.0,
    arrow_w=0.6,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (box2[0], oy2 - sp0_od),
    (box2[0], oy2 + sp0_od),
    box2[0] - 15.0,
    f"φ{round(sp0_od)}",
    horizontal=False,
    text_h=2.6,
)
g._draw_linear_dim_manual(
    s,
    (x_tr_r, oy2 - tr_od),
    (x_tr_r, oy2 + tr_od),
    box2[2] + 15.0,
    f"φ{round(tr_od)}",
    horizontal=False,
    text_h=2.6,
)
note("尾端锁紧   2:1", c2[0], 144.0, 4.5)
note(f"板厚 {round(b_thk)}，末板外伸 {round(ext_len)}，双螺母 2×{ln_h:.1f}，余 {rem_len:.1f}", c2[0], 130.0)

# Detail 3 (2:1): Front ring-groove local section
pl3 = Plane(origin=(0, 0, 0), x_dir=(0, 0, 1), z_dir=(-1, 0, 0))
c3 = (689.0, 224.0)
w3 = (-20.0, 20.0, 390.0, 440.0)
p3_list = [parts["main_flange_0"], parts["channel_front"], parts["tube_sheet_front"], parts["gasket_front"]]
ox3, oy3, box3, fs3 = _sec_origin(p3_list, pl3, c3, 2.0, w3)
g._place_section_view(s, p3_list, pl3, c3, 2.0, seen, window=w3, rear_hlr=False, hatch_scale=2.2)

gsk_bbs = [fc.bounding_box() for nm, fc in fs3 if nm == "gasket_front"]
gsk_z0 = min(float(b.min.X) for b in gsk_bbs)
gsk_z1 = max(float(b.max.X) for b in gsk_bbs)
gsk_r0 = min(float(b.min.Y) for b in gsk_bbs)
gsk_r1 = max(float(b.max.Y) for b in gsk_bbs)
g_thk = gsk_z1 - gsk_z0

fl_bbs = [fc.bounding_box() for nm, fc in fs3 if nm == "main_flange_0"]
fl_boss_z = max(float(b.max.X) for b in fl_bbs)
fl_pts = [pt for nm, fc in fs3 if nm == "main_flange_0" for pt in _all_wire_pts(fc)]
fl_face_cands = [float(x_pt) for x_pt, y_pt in fl_pts if float(y_pt) >= gsk_r1 + 3.0 and float(x_pt) < fl_boss_z - 0.5]
fl_face_z = max(fl_face_cands) if fl_face_cands else fl_boss_z - 5.0

ts_pts = [pt for nm, fc in fs3 if nm == "tube_sheet_front" for pt in _all_wire_pts(fc)]
ts_face_cands = [float(x_pt) for x_pt, y_pt in ts_pts if float(y_pt) >= gsk_r1 + 3.0]
ts_face_z = min(ts_face_cands) if ts_face_cands else 0.0
grv_bot_z = gsk_z1
bot_ys = sorted(float(y_pt) for x_pt, y_pt in ts_pts if abs(float(x_pt) - grv_bot_z) < 0.2 and gsk_r0 - 8.0 < float(y_pt) < gsk_r1 + 8.0)
grv_r0 = bot_ys[0] if len(bot_ys) >= 2 else gsk_r0 - 1.0
grv_r1 = bot_ys[-1] if len(bot_ys) >= 2 else gsk_r1 + 2.0

boss_h = fl_boss_z - fl_face_z
enter_d = fl_boss_z - ts_face_z
grv_d = grv_bot_z - ts_face_z

x_fl_face = ox3 + fl_face_z * 2.0
x_ts_face = ox3 + ts_face_z * 2.0
x_boss = ox3 + fl_boss_z * 2.0
x_gsk_z0 = ox3 + gsk_z0 * 2.0
x_gsk_z1 = ox3 + gsk_z1 * 2.0
g._draw_linear_dim_manual(
    s,
    (x_fl_face, box3[3]),
    (x_boss, box3[3]),
    box3[3] + 11.0,
    f"凸台 {boss_h:.0f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
    text_dx=-6.0,
)
g._draw_linear_dim_manual(
    s,
    (x_gsk_z0, box3[3]),
    (x_gsk_z1, box3[3]),
    box3[3] + 11.0,
    f"垫厚 {g_thk:.0f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
    draw_ext1=abs(x_gsk_z0 - x_boss) > 0.2,
    text_dx=12.5,
)
g._draw_linear_dim_manual(
    s,
    (x_ts_face, box3[3]),
    (x_gsk_z1, box3[3] + 11.7),
    box3[3] + 25.0,
    f"槽深 {grv_d:.0f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_ts_face, box3[1]),
    (x_boss, box3[1]),
    box3[1] - 12.0,
    f"入槽 {enter_d:.0f}",
    horizontal=True,
    text_h=2.5,
    arrow_len=1.8,
    arrow_w=0.55,
    text_above=True,
)
g._draw_linear_dim_manual(
    s,
    (x_gsk_z0, oy3 + gsk_r0 * 2.0),
    (x_gsk_z0, oy3 + gsk_r1 * 2.0),
    box3[0] - 15.0,
    f"垫宽 {gsk_r1 - gsk_r0:.0f}",
    horizontal=False,
    text_h=2.6,
)
g._draw_linear_dim_manual(
    s,
    (x_gsk_z1, oy3 + grv_r0 * 2.0),
    (x_gsk_z1, oy3 + grv_r1 * 2.0),
    box3[2] + 15.0,
    f"槽宽 {grv_r1 - grv_r0:.0f}",
    horizontal=False,
    text_h=2.6,
)
note("前端环槽局部剖面   2:1", c3[0], 144.0, 4.5)
note(f"法兰凸台高 {boss_h:.0f}，进入环槽 {enter_d:.0f}，槽深 {grv_d:.0f}，垫厚 {g_thk:.0f}", c3[0], 130.0)

for i, t in enumerate([
    "定位与装配说明    /    配合尺寸单位 mm",
    "1. 前垫片与后管板按壳侧观察，后垫片按管箱侧观察。两环垫各 1 件，按装配态绘制。",
    "2. 管孔及螺栓孔与前管板同轴，后板不开拉杆盲孔。换热管孔坐标见配套管孔坐标表 / 说明书附表。",
    f"3. 六根拉杆位于 R{tr_r:.0f}，角度自 +x 计为 0°、±26°、±154°、180°。杆长 {tr_len:.0f}，末端螺纹长 60。",
    "4. 螺纹用名义轮廓表示。垫片压缩量、螺纹退刀、槽底圆角与预紧载荷须在制造设计前核定。",
]):
    g._add_label(s, t, 56, 93 - i * 13, 4.5 if not i else 3.5)

g._mirror_model_to_paperspace(s, "KJ-F01")
Path("detail").mkdir(parents=True, exist_ok=True)
Path("proof").mkdir(parents=True, exist_ok=True)
f = s.save_dxf_atomic(Path("detail/KJ-F01_A1_密封与拉杆装配详图.dxf"))
g._export_pdf_and_png(f, 841.0, 594.0, dpi=180)
q = audit_dxf_sheets(f, profile="gbt")
r = lint_dxf(f)
Path("proof/detail.json").write_text(json.dumps([q, r.to_dict()], default=str, ensure_ascii=False))
print(q["error_count"], q["warning_count"], r.error_count, r.warning_count, r.conforms)
