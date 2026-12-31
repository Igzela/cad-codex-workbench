"""Three dimensioned A0 sheets from B-rep projections and real section faces."""

from pathlib import Path
import csv
import json
from collections import Counter

import ezdxf
from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.math import Matrix44

from cadquery.scripts.kerosene_cooler import (
    parameters,
    tube_positions,
    tube_pass_assignments,
    overall_axial_length,
    thermal,
    build_components,
    bolt_positions,
    model_version,
)
from cadquery.scripts.drawing_geometry import (
    project,
    edge_document,
    exact_surface_area,
    section_faces,
    section_rear_hlr,
    deduplicate_axial_tubes,
    wire_points,
    wire_points_adaptive,
)


BOM_GROUPS = (
    ("shell", "Shell", "shell"),
    ("tube", "Heat-transfer tube", "tube_"),
    ("sheet", "Tube sheet", "tube_sheet_"),
    ("baffle", "Segmental baffle", "baffle_"),
    ("tie_rod", "Tie rod", "tie_rod_"),
    ("spacer", "Baffle spacer tube", "spacer_"),
    ("front", "Front channel", "channel_front"),
    ("rear", "Rear channel", "channel_rear"),
    ("head", "Flat cover", "flat_head_"),
    ("elliptical_head", "Elliptical head EHA", "elliptical_head_"),
    ("divider", "Pass divider", "pass_divider"),
    ("gasket", "Flange gasket", "gasket_"),
    ("flange", "Main flange", "main_flange_"),
    ("bolt", "Stud bolt + hex nuts", "bolt_"),
    ("oil_port", "Shell nozzle", "shell_nozzle_"),
    ("water_port", "Water nozzle", "water_nozzle_"),
    ("vent_port", "Vent nozzle", "vent_nozzle_"),
    ("drain_port", "Drain nozzle", "drain_nozzle_"),
    ("saddle", "Saddle", "saddle_"),
)


def fit_scale(limit):
    return next(
        (
            s
            for s in (10, 5, 2, 1, 0.5, 0.25, 0.2, 0.1, 0.05, 0.025, 0.02, 0.01, 0.005)
            if s <= limit
        ),
        limit,
    )


def scale_label(scale):
    return f"1:{1 / scale:g}" if scale <= 1 else f"{scale:g}:1"


def bill_of_materials(parts, p):
    rows = []
    assigned = set()
    for key, title, prefix in BOM_GROUPS:
        names = [
            s.label
            for s in parts
            if s.label.startswith(prefix) and s.label not in assigned
        ]
        if key == "shell":
            names = [n for n in names if n == "shell"]
        # The tube prefix must not absorb tube sheets.
        if key == "tube":
            names = [n for n in names if n.removeprefix("tube_").isdigit()]
        if not names:
            continue
        assigned.update(names)
        details = {
            "shell": f"ID {p['shell_id']:g} x {p['shell_wall']:g}; L {p['tube_length'] - 2 * p['tube_sheet_thickness']:g}",
            "tube": f"OD {p['tube_od']:g} x {p['tube_wall']:g}; L {p['tube_length']:g}",
            "sheet": f"OD {p['flange_od']:g}; t {p['tube_sheet_thickness']:g}",
            "baffle": f"OD {p['shell_id'] - 2 * p['baffle_clearance']:g}; t {p['baffle_thickness']:g}",
            "tie_rod": f"DIA {p.get('tie_rod_diameter', 12):g}; L {p['tube_length'] - 2 * p['tube_sheet_thickness']:g}",
            "spacer": "OD 18 x 2.5; baffle spacing sleeve",
            "front": f"ID {p['shell_id']:g}; L {p['channel_length']:g}; 2 ports",
            "rear": f"ID {p['shell_id']:g}; L {p.get('rear_channel_length', p['channel_length']):g}",
            "head": f"OD {p['shell_id'] + 2 * p['shell_wall']:g}; t {p['cover_thickness']:g}",
            "elliptical_head": f"EHA{p['shell_id']:g}x{p['cover_thickness']:g}; h0 {p.get('head_straight_flange', 25):g}",
            "divider": f"t {p['divider_thickness']:g}; {p['tube_passes']}-pass",
            "gasket": f"DN{p['shell_id']:g} spiral-wound t=4",
            "flange": f"OD {p['flange_od']:g}; t {p['flange_thickness']:g}",
            "bolt": "M20x125 stud + 2x M20 hex nuts",
            "oil_port": f"OD {p['nozzle_od']:g} x {p['nozzle_wall']:g}; reach {p['nozzle_length']:g}",
            "water_port": f"OD {p.get('tube_nozzle_od', p['nozzle_od']):g} x {p.get('tube_nozzle_wall', p['nozzle_wall']):g}; reach {p.get('tube_nozzle_length', p['nozzle_length']):g}",
            "vent_port": f"OD {p.get('vent_nozzle_od') or 48:g} x {p.get('vent_nozzle_wall') or 3.5:g}; reach {p.get('vent_nozzle_length') or 140:g}",
            "drain_port": f"OD {p.get('vent_nozzle_od') or 48:g} x {p.get('vent_nozzle_wall') or 3.5:g}; reach {p.get('vent_nozzle_length') or 140:g}",
            "saddle": f"width {p['support_width']:g}; drop {p['support_height']:g}",
        }
        rows.append(
            dict(
                item=len(rows) + 1,
                key=key,
                name=title,
                quantity=len(names),
                components=names,
                detail=details[key],
                material="Q345R" if key in {"shell", "front", "rear", "elliptical_head"} else (
                    "20#" if key in {"tube", "tie_rod", "spacer", "oil_port", "water_port", "vent_port", "drain_port"} else (
                        "16Mn II" if key in {"sheet", "flange"} else (
                            "304+Graphite" if key == "gasket" else (
                                "35CrMoA" if key == "bolt" else ("Q235B" if key in {"baffle", "divider", "saddle"} else "TBD")
                            )
                        )
                    )
                ) if p.get("head_type") == "elliptical_eha" else "TBD",
                native="imported auxiliary"
                if key in {"oil_port", "water_port", "vent_port", "drain_port", "saddle", "gasket", "bolt", "spacer"}
                else "editable target",
            )
        )
    if assigned != {s.label for s in parts}:
        raise ValueError(f"BOM does not account for every model component: {sorted({s.label for s in parts} - assigned)}")
    return rows


class SheetWriter:
    def __init__(self, doc):
        self.doc = doc
        self.views = []
        self.dimensions = []
        self.doc.appids.new("CAD_WORKBENCH")
        for name, weight in (
            ("OUTLINE", 35),
            ("HIDDEN", 15),
            ("HATCH", 13),
            ("DIMENSIONS", 18),
            ("NOTES", 18),
            ("CENTER", 13),
            ("BALLOONS", 25),
        ):
            self.doc.layers.new(name, dxfattribs={"lineweight": weight})

    def text(self, layout, value, x, y, h=4):
        return layout.add_text(
            str(value), dxfattribs={"height": h, "insert": (x, y), "layer": "NOTES"}
        )

    def line(self, layout, a, b, layer="OUTLINE"):
        return layout.add_line(a, b, dxfattribs={"layer": layer})

    def box(self, layout, x, y, w, h):
        layout.add_lwpolyline(
            [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
            close=True,
            dxfattribs={"layer": "OUTLINE"},
        )

    def sheet(self, name, title, spec, version):
        layout = self.doc.layouts.new(name)
        layout.page_setup(size=(1189, 841), margins=(0, 0, 0, 0), units="mm")
        self.box(layout, 20, 10, 1159, 821)
        self.box(layout, 779, 10, 400, 64)
        for y in (28, 48):
            self.line(layout, (779, y), (1179, y))
        self.line(layout, (1030, 10), (1030, 48))
        self.text(layout, title, 789, 57, 5)
        self.text(layout, f"{spec['part']['name']} | {name}", 789, 35, 4)
        self.text(layout, version + " | mm | A0", 789, 16, 3.5)
        self.text(layout, "DESIGN REVIEW", 1040, 35, 4)
        self.text(layout, "Material / tolerances: TBD", 1040, 16, 3.2)
        return layout

    def _edges(self, layout, edges, layer, scale, offset):
        if not edges:
            return 0
        source = edge_document(edges)
        before = len(layout)
        importer = Importer(source, self.doc)
        importer.import_entities(list(source.modelspace()), layout)
        importer.finalize()
        transform = Matrix44.chain(
            Matrix44.scale(scale), Matrix44.translate(*offset, 0)
        )
        entities = list(layout)[before:]
        for e in entities:
            e.dxf.layer = layer
            e.transform(transform)
        return len(entities)

    def projection(
        self,
        layout,
        identifier,
        shape,
        components,
        center,
        scale,
        direction,
        up,
        title,
        hidden=False,
    ):
        visible, obscured = project(shape, direction, up)
        source = edge_document(visible)
        bounds = bbox.extents(source.modelspace())
        if not bounds.has_data:
            raise ValueError(f"projection {identifier} has no visible geometry")
        ox = center[0] - scale * (bounds.extmin.x + bounds.extmax.x) / 2
        oy = center[1] - scale * (bounds.extmin.y + bounds.extmax.y) / 2
        layer = identifier + "_VISIBLE"
        self.doc.layers.new(layer, dxfattribs={"lineweight": 35})
        count = self._edges(layout, visible, layer, scale, (ox, oy))
        if hidden:
            h_layer = identifier + "_HIDDEN"
            self.doc.layers.new(h_layer, dxfattribs={"lineweight": 13})
            self._edges(layout, obscured, h_layer, scale, (ox, oy))
        box = [
            ox + scale * bounds.extmin.x,
            oy + scale * bounds.extmin.y,
            ox + scale * bounds.extmax.x,
            oy + scale * bounds.extmax.y,
        ]
        # ezdxf bounds for trimmed arcs use a curve approximation whose error
        # changes with scale. Record the actual placed entities, not a scaled
        # approximation of the source's bounding box.
        placed = bbox.extents(e for e in layout if e.dxf.layer == layer)
        box = [placed.extmin.x, placed.extmin.y, placed.extmax.x, placed.extmax.y]
        self.views.append(
            dict(
                id=identifier,
                sheet=layout.name,
                kind="occt_projection",
                components=components,
                scale=scale,
                bounds_mm=box,
                layer=layer,
                entities=count,
                direction=direction,
                up=up,
            )
        )
        self.text(
            layout, f"{title}   SCALE {scale_label(scale)}", box[0], box[3] + 12, 4
        )
        return box

    def section(
        self, layout, identifier, parts, plane, center, scale, title, window=None, *, rear_hlr=False
    ):
        faces = section_faces(parts, plane, window)
        if not faces:
            raise ValueError(f"section {identifier} is empty")
        bb = [f.bounding_box() for _, f in faces]
        limits = [
            min(b.min.X for b in bb),
            min(b.min.Y for b in bb),
            max(b.max.X for b in bb),
            max(b.max.Y for b in bb),
        ]
        offset = (
            center[0] - scale * (limits[0] + limits[2]) / 2,
            center[1] - scale * (limits[1] + limits[3]) / 2,
        )
        areas = Counter()
        anchors = {}
        layer = identifier + "_CUT"
        self.doc.layers.new(layer, dxfattribs={"lineweight": 35})
        component_order = {p.label: i for i, p in enumerate(parts)}
        cut_edges_all = []
        for index, (name, face) in enumerate(faces):
            f_edges = list(face.edges())
            cut_edges_all.extend(f_edges)
            self._edges(layout, f_edges, layer, scale, offset)
            hatch = layout.add_hatch(dxfattribs={"layer": "HATCH"})
            hatch.set_pattern_fill(
                "ANSI31", scale=2.5, angle=0 if component_order[name] % 2 == 0 else 90
            )
            f_area = exact_surface_area(face)
            for wire_index, wire in enumerate([face.outer_wire(), *face.inner_wires()]):
                expected_a = f_area if (wire_index == 0 and not face.inner_wires()) else None
                pts_raw = wire_points_adaptive(wire, expected_area=expected_a)
                points = [
                    (offset[0] + scale * x, offset[1] + scale * y)
                    for x, y in pts_raw
                ]
                hatch.paths.add_polyline_path(
                    points, is_closed=True, flags=1 if wire_index == 0 else 0
                )
            hatch.set_xdata("CAD_WORKBENCH", [(1000, identifier), (1000, name)])
            areas[name] += f_area
            point = face.outer_wire().edges()[0].position_at(0.5)
            anchors.setdefault(
                name, (offset[0] + scale * point.X, offset[1] + scale * point.Y)
            )
        if rear_hlr:
            rear_vis, _ = section_rear_hlr(parts, plane, window=window, cut_edges=cut_edges_all)
            if rear_vis:
                r_layer = identifier + "_REAR"
                if r_layer not in self.doc.layers:
                    self.doc.layers.new(r_layer, dxfattribs={"lineweight": 18})
                self._edges(layout, rear_vis, r_layer, scale, offset)
        box = [
            offset[0] + scale * limits[0],
            offset[1] + scale * limits[1],
            offset[0] + scale * limits[2],
            offset[1] + scale * limits[3],
        ]
        self.views.append(
            dict(
                id=identifier,
                sheet=layout.name,
                kind="brep_section",
                components=[p.label for p in parts],
                scale=scale,
                bounds_mm=box,
                layer=layer,
                plane_origin=list(plane.origin),
                plane_x=list(plane.x_dir),
                plane_normal=list(plane.z_dir),
                window=window,
                component_areas_mm2=dict(areas),
                face_count=len(faces),
            )
        )
        self.text(
            layout,
            f"{title}   SCALE {scale_label(scale)}",
            box[0],
            box[3] + (70 if identifier == "LONG_SECTION" else 12),
            4,
        )
        return box, anchors

    def dimension(
        self, layout, p1, p2, base, scale, field, value, angle=0, diameter=False
    ):
        dim = layout.add_linear_dim(
            base=base,
            p1=p1,
            p2=p2,
            angle=angle,
            text="%%c<>" if diameter else "<>",
            dimstyle="EZDXF",
            override={
                "dimtxt": 3.5,
                "dimasz": 2.5,
                "dimexo": 2,
                "dimlfac": 1 / scale,
                "dimdec": 2,
            },
            dxfattribs={"layer": "DIMENSIONS"},
        )
        dim.render()
        self.dimensions.append(
            dict(
                sheet=layout.name,
                handle=dim.dimension.dxf.handle,
                field=field,
                value_mm=value,
                scale=scale,
            )
        )

    def balloon(self, layout, item, anchor, position):
        self.line(layout, anchor, position, "BALLOONS")
        layout.add_circle(position, 5, dxfattribs={"layer": "BALLOONS"})
        self.text(layout, str(item), position[0] - 2, position[1] - 1.5, 3.5)


def write_cooler_dxf(spec: dict, path: Path) -> Path:
    from build123d import Compound, Plane

    p = parameters(spec)
    calc = thermal(spec)
    parts = build_components(spec)
    bodies = {part.label: part for part in parts}
    rows = bill_of_materials(parts, p)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    writer = SheetWriter(doc)
    doc.layers.new("TUBE_HOLES")
    doc.layers.new("PROFILE")
    doc.layers.new("BOLT_HOLES")
    model = doc.modelspace()
    model.add_circle((0, 0), p["flange_od"] / 2, dxfattribs={"layer": "PROFILE"})
    for layer, points, radius in (
        ("TUBE_HOLES", tube_positions(p), (p["tube_od"] + p["hole_clearance"]) / 2),
        ("BOLT_HOLES", bolt_positions(p), p.get("flange_bolt_hole", 0) / 2),
    ):
        for x, y in points:
            model.add_circle((x, y), radius, dxfattribs={"layer": layer})
    a = writer.sheet(
        "01-assembly", "GENERAL ARRANGEMENT / SECTIONS / BOM", spec, model_version(p)
    )
    doc.layouts.delete("Layout1")
    exterior = [b for b in parts if not b.label.startswith(("tube_", "baffle_", "tie_rod_", "spacer_", "bolt_"))]
    whole = Compound(children=exterior)
    is_bem = p.get("head_type") == "elliptical_eha"
    length = overall_axial_length(p)
    scale = fit_scale(
        min(
            1,
            1040 / length,
            125 / (whole.bounding_box().max.X - whole.bounding_box().min.X),
        )
    )
    box = writer.projection(
        a,
        "ASSEMBLY",
        whole,
        [b.label for b in exterior],
        (594, 687),
        scale,
        (0, 1, 0),
        (1, 0, 0),
        "EXTERNAL ELEVATION",
    )
    writer.dimension(
        a,
        (box[0], box[1]),
        (box[2], box[1]),
        (box[0], box[1] - 20),
        scale,
        "overall_length",
        length,
    )
    cut_y = min(abs(y) for _, y in tube_positions(p))
    plane = Plane(origin=(0, cut_y, 0), x_dir=(0, 0, 1), z_dir=(0, 1, 0))
    cut, anchors = writer.section(
        a,
        "LONG_SECTION",
        parts,
        plane,
        (594, 475),
        scale,
        f"A-A  y={cut_y:g} mm (tube-centre row)",
        rear_hlr=is_bem,
    )
    first_row_x = min(
        x for x, y in tube_positions(p) if abs(y - cut_y) < 1e-3
    )
    front_head_ext = (
        p["head_straight_flange"] + p["head_crown_height"] + p["cover_thickness"]
        if is_bem
        else p["cover_thickness"]
    )
    tube_y = 475 + scale * (first_row_x - p["tube_od"] / 2)
    tube_x = cut[0] + scale * (p["channel_length"] + front_head_ext)
    writer.dimension(
        a,
        (tube_x, tube_y),
        (tube_x + scale * p["tube_length"], tube_y),
        (tube_x, cut[1] - 22),
        scale,
        "tube_length",
        p["tube_length"],
    )
    item_by_name = {n: row["item"] for row in rows for n in row["components"]}
    seen = set()
    for name, anchor in sorted(anchors.items(), key=lambda pair: pair[1][0]):
        item = item_by_name[name]
        if item in seen:
            continue
        seen.add(item)
        span = max(320, cut[2] - cut[0])
        writer.balloon(
            a,
            item,
            anchor,
            (594 - span / 2 + (len(seen) - 0.5) * span / max(10, len(rows)), cut[3] + 38),
        )
    y = 367
    x = 35
    widths = [16, 122, 24, 230, 67, 135]
    headings = [
        "ITEM",
        "COMPONENT",
        "QTY",
        "NOMINAL DIMENSIONS / mm",
        "MATERIAL",
        "SW MODEL TYPE",
    ]
    row_height = 14 if len(rows) > 12 else 18
    for index, row in enumerate([None, *rows]):
        yy = y - index * row_height
        values = (
            headings
            if row is None
            else [
                row["item"],
                row["name"],
                row["quantity"],
                row["detail"],
                row["material"],
                row["native"],
            ]
        )
        xx = x
        for width, value in zip(widths, values):
            writer.box(a, xx, yy - row_height, width, row_height)
            writer.text(a, value, xx + 2, yy - 12, 3.3)
            xx += width
    writer.text(
        a,
        f"TOTAL {len(parts)} COMPONENTS | Materials, fasteners and joint strength require approval",
        35,
        110,
        3.7,
    )
    front_plane = Plane(origin=(0, 0, -p["channel_length"] / 2))
    front, _ = writer.section(
        a,
        "HEADER_SECTION",
        parts,
        front_plane,
        (840, 240),
        fit_scale(min(1, 200 / p["flange_od"])),
        f"C-C  FRONT CHANNEL / {p['tube_passes']} PASSES",
    )
    writer.text(
        a,
        "3 chambers (T-divider); rear 2 chambers"
        if p["tube_passes"] == 4
        else "Separate water ports; rear channel connects both passes",
        735,
        126,
        3.5,
    )
    if bolt_positions(p):
        y_bolt = bolt_positions(p)[0][1]
        joint_plane = Plane(origin=(0, y_bolt, 0), x_dir=(0, 0, 1), z_dir=(0, 1, 0))
    else:
        joint_plane = Plane(origin=(0, 0, 0), x_dir=(0, 0, 1), z_dir=(0, 1, 0))
    window = [
        -p["flange_thickness"] - 5,
        p["tube_sheet_thickness"] + p["flange_thickness"] + 5,
        p["shell_id"] / 2 - 10,
        p["flange_od"] / 2 + 10,
    ]
    detail, _ = writer.section(
        a,
        "JOINT_DETAIL",
        parts,
        joint_plane,
        (1065, 240),
        fit_scale(min(2, 170 / (window[3] - window[2]))),
        "B  FLANGE / SHEET JOINT",
        window,
    )
    writer.text(a, "Gasket, bolt grade and weld details: review pending", 956, 131, 3.3)
    writer.text(
        a,
        f"Working pressures: shell {float(spec['kerosene_cooler']['process']['shell_pressure_mpa']):g} MPa / tube {float(spec['kerosene_cooler']['process']['tube_pressure_mpa']):g} MPa; these are not design pressure ratings.",
        35,
        88,
        3.7,
    )
    writer.text(
        a,
        f"Water-side duty {calc['water_duty_kw_assumed_cp']:.3f} kW; exposed area {calc['exposed_tube_area_m2']:.3f} m2; thermal review pending.",
        35,
        72,
        3.7,
    )
    writer.text(
        a,
        "Dimensions are nominal model values. Do not infer fabrication tolerances or code approval.",
        35,
        56,
        3.7,
    )

    b = writer.sheet(
        "02-bundle", "TUBE SHEET / BAFFLE / TUBE DETAILS", spec, model_version(p)
    )
    sheet = bodies["tube_sheet_front"]
    s = min(0.5, 500 / p["flange_od"])
    plate = writer.projection(
        b,
        "SHEET_FRONT",
        sheet,
        [sheet.label],
        (280, 475),
        s,
        (0, 0, 1),
        (0, 1, 0),
        "TUBE SHEET - END VIEW",
    )
    writer.dimension(
        b,
        (plate[0], 475),
        (plate[2], 475),
        (plate[0], plate[1] - 22),
        s,
        "flange_od",
        p["flange_od"],
        diameter=True,
    )
    if bolt_positions(p):
        r = p["flange_bolt_circle"] / 2 * s
        b.add_circle((280, 475), r, dxfattribs={"layer": "CENTER"})
        writer.dimension(
            b,
            (280, 475 - r),
            (280, 475 + r),
            (plate[2] + 20, 475 - r),
            s,
            "flange_bolt_circle",
            p["flange_bolt_circle"],
            angle=90,
            diameter=True,
        )
        x, y = bolt_positions(p)[0]
        cx = 280 + x * s
        cy = 475 + y * s
        hr = p["flange_bolt_hole"] / 2 * s
        writer.dimension(
            b,
            (cx, cy - hr),
            (cx, cy + hr),
            (plate[2] + 43, cy - hr),
            s,
            "flange_bolt_hole",
            p["flange_bolt_hole"],
            angle=90,
            diameter=True,
        )
    plate_cut, _ = writer.section(
        b, "SHEET_SECTION", [sheet], plane, (600, 475), s, "D-D  TUBE SHEET SECTION"
    )
    writer.dimension(
        b,
        (plate_cut[0], plate_cut[3]),
        (plate_cut[2], plate_cut[3]),
        (plate_cut[0], plate_cut[3] + 30),
        s,
        "tube_sheet_thickness",
        p["tube_sheet_thickness"],
    )
    # The end-view section line is in the same XY frame as the actual section.
    yy = 475 + s * cut_y
    writer.line(b, (plate[0] - 8, yy), (plate[2] + 8, yy), "CENTER")
    writer.text(b, "D", plate[0] - 15, yy + 5)
    writer.text(b, "D", plate[2] + 10, yy + 5)
    bf = bodies["baffle_00"]
    bs = fit_scale(min(1, 450 / p["shell_id"]))
    bf_box = writer.projection(
        b,
        "BAFFLE_FRONT",
        bf,
        [bf.label],
        (905, 510),
        bs,
        (0, 0, 1),
        (0, 1, 0),
        "BAFFLE - TRUE SEGMENTAL OUTLINE",
    )
    baffle_diameter = p["shell_id"] - 2 * p["baffle_clearance"]
    baffle_side = writer.projection(
        b, "BAFFLE_SIDE", bf, [bf.label], (1130, 510), bs, (0, 1, 0), (1, 0, 0), "SIDE"
    )
    writer.dimension(
        b,
        (baffle_side[0], baffle_side[3]),
        (baffle_side[2], baffle_side[3]),
        (baffle_side[0], baffle_side[3] + 24),
        bs,
        "baffle_thickness",
        p["baffle_thickness"],
    )
    writer.dimension(
        b,
        (905 - baffle_diameter * bs / 2, 510),
        (905 + baffle_diameter * bs / 2, 510),
        (bf_box[0], bf_box[1] - 20),
        bs,
        "baffle_od",
        baffle_diameter,
        diameter=True,
    )
    tube = bodies["tube_000"]
    ts = fit_scale(min(5, 150 / p["tube_od"]))
    tube_box = writer.projection(
        b,
        "TUBE_END",
        tube,
        [tube.label],
        (870, 165),
        ts,
        (0, 0, 1),
        (0, 1, 0),
        "TUBE END",
    )
    writer.dimension(
        b,
        (tube_box[0], 165),
        (tube_box[2], 165),
        (tube_box[0], tube_box[1] - 15),
        ts,
        "tube_od",
        p["tube_od"],
        diameter=True,
    )
    tube_id = p["tube_od"] - 2 * p["tube_wall"]
    writer.dimension(
        b,
        (870, 165 - tube_id * ts / 2),
        (870, 165 + tube_id * ts / 2),
        (tube_box[2] + 18, 165 - tube_id * ts / 2),
        ts,
        "tube_id",
        tube_id,
        angle=90,
        diameter=True,
    )
    writer.text(
        b,
        f"Bore DIA {p['tube_od'] - 2 * p['tube_wall']:g}; wall {p['tube_wall']:g}; full length {p['tube_length']:g}",
        740,
        80,
        3.7,
    )
    layout_label = "30-deg triangular pitch" if p.get("tube_layout") == "triangular_30" else "square pitch"
    texts = [
        f"{p['tube_count']} tube holes DIA {p['tube_od'] + p['hole_clearance']:g}; {layout_label} {p['tube_pitch']:g}; {p['tube_passes']} passes of {p['tube_count'] // p['tube_passes']}.",
        f"Tube/hole radial clearance {p['hole_clearance'] / 2:g}; shell/baffle radial clearance {p['baffle_clearance']:g}.",
        f"Baffle thickness {p['baffle_thickness']:g}; alternate windows rotated 180 degrees.",
        f"Bolt pattern: {p.get('flange_bolt_count', 0)} holes"
        + (
            f" DIA {p['flange_bolt_hole']:g} on PCD {p['flange_bolt_circle']:g}; shared by all 4 flanges and both tube sheets."
            if bolt_positions(p)
            else "; not specified in this legacy/small model."
        ),
        "Tube-hole coordinates and pass groups: accompanying .holes.csv; DXF modelspace is 1:1.",
        "Tube joints, face finish and tolerances require a reviewed manufacturing specification.",
    ]
    for i, text in enumerate(texts):
        writer.text(b, text, 40, 185 - 18 * i, 3.8)

    c = writer.sheet(
        "03-parts", "PRINCIPAL PART VIEWS / NOMINAL DIMENSIONS", spec, model_version(p)
    )
    shell = bodies["shell"]
    ss = fit_scale(
        min(
            0.5,
            460 / (p["tube_length"] - 2 * p["tube_sheet_thickness"]),
            100 / (p["shell_id"] + 2 * p["shell_wall"]),
        )
    )
    shell_side = writer.projection(
        c,
        "SHELL_SIDE",
        shell,
        ["shell"],
        (350, 650),
        ss,
        (0, 1, 0),
        (1, 0, 0),
        "SHELL - SIDE",
    )
    writer.dimension(
        c,
        (shell_side[0], shell_side[1]),
        (shell_side[2], shell_side[1]),
        (shell_side[0], shell_side[1] - 20),
        ss,
        "shell_length",
        p["tube_length"] - 2 * p["tube_sheet_thickness"],
    )
    writer.projection(
        c, "SHELL_END", shell, ["shell"], (80, 650), 0.1, (0, 0, 1), (0, 1, 0), "END"
    )
    channel = bodies["channel_front"]
    writer.projection(
        c,
        "CHANNEL_END",
        channel,
        [channel.label],
        (740, 650),
        min(0.15, 140 / p["shell_id"]),
        (0, 0, 1),
        (0, 1, 0),
        "FRONT CHANNEL",
    )
    channel_box = writer.projection(
        c,
        "CHANNEL_SIDE",
        channel,
        [channel.label],
        (1000, 650),
        0.15,
        (0, 1, 0),
        (1, 0, 0),
        "SIDE",
    )
    writer.dimension(
        c,
        (channel_box[0], channel_box[1]),
        (channel_box[2], channel_box[1]),
        (channel_box[0], channel_box[1] - 20),
        0.15,
        "channel_length",
        p["channel_length"],
    )
    flange = bodies["main_flange_0"]
    fs = fit_scale(min(1, 215 / p["flange_od"]))
    flange_box = writer.projection(
        c,
        "FLANGE_END",
        flange,
        [flange.label],
        (205, 405),
        fs,
        (0, 0, 1),
        (0, 1, 0),
        "MAIN FLANGE",
    )
    writer.dimension(
        c,
        (flange_box[0], 405),
        (flange_box[2], 405),
        (flange_box[0], flange_box[1] - 18),
        fs,
        "flange_od",
        p["flange_od"],
        diameter=True,
    )
    flange_side = writer.projection(
        c,
        "FLANGE_SIDE",
        flange,
        [flange.label],
        (440, 405),
        fs,
        (0, 1, 0),
        (1, 0, 0),
        "SIDE",
    )
    writer.dimension(
        c,
        (flange_side[0], 405),
        (flange_side[2], 405),
        (flange_side[0], flange_side[1] - 18),
        fs,
        "flange_thickness",
        p["flange_thickness"],
    )
    bore = p["shell_id"] + 2 * p["shell_wall"]
    writer.dimension(
        c,
        (205, 405 - bore * fs / 2),
        (205, 405 + bore * fs / 2),
        (flange_box[2] + 20, 405 - bore * fs / 2),
        fs,
        "shell_od",
        bore,
        angle=90,
        diameter=True,
    )
    nozzle = bodies.get("shell_nozzle_N1") or bodies["shell_nozzle_0"]
    is_bem_nozzle = "shell_nozzle_N1" in bodies
    ns = fit_scale(min(2, 250 / (p["nozzle_length"] + p["nozzle_od"] + (120 if is_bem_nozzle else 0))))
    nozzle_side = writer.projection(
        c,
        "NOZZLE_SIDE",
        nozzle,
        [nozzle.label],
        (850, 410),
        ns,
        (1, 0, 0) if is_bem_nozzle else (0, 0, 1),
        (0, 0, 1) if is_bem_nozzle else (0, 1, 0),
        "NOZZLE - CURVED SHELL INTERFACE",
    )
    nozzle_end = writer.projection(
        c,
        "NOZZLE_END",
        nozzle,
        [nozzle.label],
        (1070, 410),
        ns,
        (0, 1, 0) if is_bem_nozzle else (1, 0, 0),
        (1, 0, 0) if is_bem_nozzle else (0, 1, 0),
        "END",
    )
    nozzle_dim_od_val = p["nozzle_od"]
    if is_bem_nozzle:
        writer.dimension(
            c,
            (1070 - nozzle_dim_od_val * ns / 2, 410),
            (1070 + nozzle_dim_od_val * ns / 2, 410),
            (nozzle_end[0], nozzle_end[1] - 20),
            ns,
            "nozzle_od",
            nozzle_dim_od_val,
            diameter=True,
        )
    else:
        writer.dimension(
            c,
            (nozzle_end[0], 410),
            (nozzle_end[2], 410),
            (nozzle_end[0], nozzle_end[1] - 20),
            ns,
            "nozzle_od",
            nozzle_dim_od_val,
            diameter=True,
        )
    nozzle_id = p["nozzle_od"] - 2 * p["nozzle_wall"]
    writer.dimension(
        c,
        (1070, 410 - nozzle_id * ns / 2),
        (1070, 410 + nozzle_id * ns / 2),
        (nozzle_end[2] + 20, 410 - nozzle_id * ns / 2),
        ns,
        "nozzle_id",
        nozzle_id,
        angle=90,
        diameter=True,
    )
    tangent = nozzle_side[2] - p["nozzle_length"] * ns
    writer.line(c, (tangent, nozzle_side[1]), (tangent, nozzle_side[3]), "CENTER")
    writer.dimension(
        c,
        (tangent, 410),
        (nozzle_side[2], 410),
        (tangent, nozzle_side[1] - 25),
        ns,
        "nozzle_length",
        p["nozzle_length"],
    )
    writer.text(
        c,
        f"OD {p['nozzle_od']:g}; bore {p['nozzle_od'] - 2 * p['nozzle_wall']:g}; straight reach {p['nozzle_length']:g}",
        735,
        305,
        3.8,
    )
    head = bodies.get("elliptical_head_front") or bodies["flat_head_front"]
    is_eha = "elliptical_head_front" in bodies
    hs = fit_scale(min(1, 180 / (p["shell_id"] + 2 * p["shell_wall"])))
    head_box = writer.projection(
        c,
        "HEAD_END",
        head,
        [head.label],
        (205, 175),
        hs,
        (0, 0, 1),
        (0, 1, 0),
        "ELLIPTICAL HEAD EHA800x10" if is_eha else "FLAT COVER - UNAPPROVED THICKNESS",
    )
    head_side = writer.projection(
        c, "HEAD_SIDE", head, [head.label], (440, 175), hs, (0, 1, 0), (1, 0, 0), "SIDE"
    )
    if is_eha:
        head_h = p["head_straight_flange"] + p["head_crown_height"] + p["cover_thickness"]
        writer.dimension(
            c,
            (head_side[0], 175),
            (head_side[2], 175),
            (head_side[0], head_side[1] - 18),
            hs,
            "head_total_height",
            head_h,
        )
    else:
        writer.dimension(
            c,
            (head_side[0], 175),
            (head_side[2], 175),
            (head_side[0], head_side[1] - 18),
            hs,
            "cover_thickness",
            p["cover_thickness"],
        )
    writer.dimension(
        c,
        (head_box[0], 175),
        (head_box[2], 175),
        (head_box[0], head_box[1] - 15),
        hs,
        "shell_od",
        p["shell_id"] + 2 * p["shell_wall"],
        diameter=True,
    )
    saddle = bodies["saddle_0"]
    saddle_end = writer.projection(
        c,
        "SADDLE_END",
        saddle,
        [saddle.label],
        (660, 175),
        0.5 if not is_bem else 0.25,
        (1, 0, 0),
        (0, 1, 0),
        "SADDLE - AXIAL WIDTH",
    )
    saddle_scale = 0.5 if not is_bem else 0.25
    saddle_sw_span = p.get("saddle_wear_pad_width", p["support_width"]) if is_bem and p.get("saddle_type") == "heavy_120_5rib" else p["support_width"]
    writer.dimension(
        c,
        (saddle_end[0], 175),
        (saddle_end[2], 175),
        (saddle_end[0], saddle_end[1] - 18),
        saddle_scale,
        "support_width",
        saddle_sw_span,
    )
    writer.projection(
        c,
        "SADDLE_ISO",
        saddle,
        [saddle.label],
        (930, 175),
        min(0.25, 360 / (1.2 * p["shell_id"])),
        (1, -1, 1),
        (0, 1, 0),
        "SADDLE - ISOMETRIC",
    )
    writer.text(
        c,
        "Flange bolt selection, cover sizing, nozzle welds and sliding-support arrangement require engineering review.",
        35,
        780,
        4,
    )
    writer.text(
        c,
        "Orthographic edges: OCCT hidden-line projection. Hatched areas: actual B-rep intersections.",
        35,
        762,
        4,
    )
    writer.text(
        c,
        f"Shell wall {p['shell_wall']:g}; flange thickness {p['flange_thickness']:g}; cover thickness {p['cover_thickness']:g}; saddle axial width {p['support_width']:g}.",
        35,
        744,
        3.8,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(path)
    write_pdf(doc, path.with_suffix(".pdf"))
    report = dict(
        schema=2,
        model_version=model_version(p),
        views=writer.views,
        dimensions=writer.dimensions,
        bom=rows,
        component_count=len(parts),
        engineering_status="REVIEW REQUIRED; no fabrication approval",
    )
    path.with_suffix(".drawing.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    with path.with_suffix(".holes.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        output = csv.writer(handle)
        output.writerow(["tube", "x_mm", "y_mm", "pass_group"])
        for i, (x, y, pg) in enumerate(tube_pass_assignments(p)):
            output.writerow([f"tube_{i:03}", x, y, pg])
    return path


def write_pdf(doc, path):
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, ColorPolicy, BackgroundPolicy

    with PdfPages(path) as pdf:
        for layout in doc.layouts:
            if layout.name == "Model":
                continue
            fig = plt.figure(figsize=(1189 / 25.4, 841 / 25.4))
            ax = fig.add_axes((0, 0, 1, 1))
            config = Configuration(
                color_policy=ColorPolicy.BLACK, background_policy=BackgroundPolicy.WHITE
            )
            Frontend(
                RenderContext(doc),
                MatplotlibBackend(ax, adjust_figure=False),
                config=config,
            ).draw_layout(layout, finalize=True)
            ax.set_xlim(0, 1189)
            ax.set_ylim(0, 841)
            ax.set_aspect("equal", adjustable="box")
            ax.axis("off")
            pdf.savefig(fig)
            plt.close(fig)
