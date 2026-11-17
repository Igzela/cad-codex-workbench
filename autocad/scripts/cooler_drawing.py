"""Three A0 review sheets in DXF/PDF, without an AutoCAD installation."""

from pathlib import Path
import math

import ezdxf

from cadquery.scripts.kerosene_cooler import parameters, tube_positions, thermal


def write_cooler_dxf(spec: dict, path: Path) -> Path:
    p = parameters(spec)
    calc = thermal(spec)
    points = tube_positions(p)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    for name, color in (
        ("TUBE_HOLES", 1),
        ("PROFILE", 7),
        ("SECTION", 3),
        ("DIMENSIONS", 2),
        ("NOTES", 7),
    ):
        doc.layers.new(name, dxfattribs={"color": color})
    model = doc.modelspace()
    model.add_circle((0, 0), p["flange_od"] / 2, dxfattribs={"layer": "PROFILE"})
    for x, y in points:
        model.add_circle(
            (x, y),
            (p["tube_od"] + p["hole_clearance"]) / 2,
            dxfattribs={"layer": "TUBE_HOLES"},
        )

    def text(layout, value, x, y, h=5):
        layout.add_text(
            str(value), dxfattribs={"height": h, "insert": (x, y), "layer": "NOTES"}
        )

    def line(layout, a, b, layer="PROFILE"):
        layout.add_line(a, b, dxfattribs={"layer": layer})

    def rect(layout, x, y, w, h, layer="PROFILE"):
        layout.add_lwpolyline(
            [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
            close=True,
            dxfattribs={"layer": layer},
        )

    def dim(layout, a, b, base, value):
        layout.add_linear_dim(
            base=base,
            p1=a,
            p2=b,
            text=str(value),
            dimstyle="EZDXF",
            override={"dimtxt": 4, "dimasz": 3, "dimexo": 2},
            dxfattribs={"layer": "DIMENSIONS"},
        ).render()

    def sheet(name, title):
        layout = doc.layouts.new(name)
        layout.page_setup(size=(1189, 841), margins=(0, 0, 0, 0), units="mm")
        rect(layout, 10, 10, 1169, 821)
        rect(layout, 780, 10, 399, 55)
        text(layout, title, 790, 46, 7)
        text(layout, f"{spec['part']['name']} | {name} | mm | A0", 790, 31)
        text(layout, "GEOMETRY REVIEW - NOT FOR FABRICATION", 790, 17, 4)
        return layout

    # Remove unused default paperspace: exactly three printable sheets.
    a = sheet("01-assembly", "ASSEMBLY AND LONGITUDINAL SECTION A-A")
    doc.layouts.delete("Layout1")
    scale = min(1, 850 / (p["tube_length"] + 2 * p["channel_length"]))
    x0 = 120
    y0 = 620
    L = p["tube_length"] * scale
    R = (p["shell_id"] / 2 + p["shell_wall"]) * scale
    ch = p["channel_length"] * scale
    st = p["tube_sheet_thickness"] * scale
    for yy in (y0, 380):
        rect(a, x0, yy - R, L, 2 * R)
        for z in (0, L - st):
            rect(
                a,
                x0 + z,
                yy - p["flange_od"] / 2 * scale,
                st,
                p["flange_od"] * scale,
                "SECTION",
            )
        rect(a, x0 - ch, yy - R, ch, 2 * R)
        rect(a, x0 + L, yy - R, ch, 2 * R)
        for z in (-ch, L + ch):
            line(a, (x0 + z, yy - R), (x0 + z, yy + R))
        for z in (0.15 * L, 0.85 * L):
            rect(
                a,
                x0 + z - p["nozzle_od"] * scale / 2,
                yy + R,
                p["nozzle_od"] * scale,
                p["nozzle_length"] * scale,
            )
        for z in (0.3 * L, 0.7 * L):
            rect(
                a,
                x0 + z - p["support_width"] * scale / 2,
                yy - R - p["support_height"] * scale,
                p["support_width"] * scale,
                p["support_height"] * scale,
            )
    for i in range(p["baffle_count"]):
        z = st + (L - 2 * st) * (i + 1) / (p["baffle_count"] + 1)
        line(a, (x0 + z, 380 - R), (x0 + z, 380 + R), "SECTION")
    line(
        a,
        (x0, 380 - R + p["shell_wall"] * scale),
        (x0 + L, 380 - R + p["shell_wall"] * scale),
        "SECTION",
    )
    line(
        a,
        (x0, 380 + R - p["shell_wall"] * scale),
        (x0 + L, 380 + R - p["shell_wall"] * scale),
        "SECTION",
    )
    line(a, (x0 - ch, 380), (x0, 380), "SECTION")
    dim(a, (x0, y0 - R), (x0 + L, y0 - R), (x0, y0 - R - 30), p["tube_length"])
    text(
        a,
        f"AXIAL ELEVATION scale {scale:g}:1; section through pass-divider lane",
        80,
        715,
    )
    text(
        a,
        "A-A: shell walls, tube sheets, baffles and front pass divider; tubes lie off section plane",
        80,
        470,
    )
    for i, s in enumerate(
        (
            f"Tubes: {p['tube_count']}, OD {p['tube_od']}, wall {p['tube_wall']}, length {p['tube_length']}",
            f"Shell ID {p['shell_id']}; wall {p['shell_wall']}; two tube passes, one shell pass",
            f"Water duty (assumed cp): {calc['water_duty_kw_assumed_cp']:.3f} kW; exposed area: {calc['exposed_tube_area_m2']:.3f} m2",
            "BOM: 1 shell; 2 tube sheets; 2 channels; 2 flat heads; 1 divider; 4 main flanges; 4 nozzles; 2 saddles",
            f"Baffles: {p['baffle_count']}; tube instances: {p['tube_count']}; no thread/weld detail",
            "Flat heads, thicknesses, supports and expansion provision require engineering approval",
        )
    ):
        text(a, s, 80, 240 - i * 20)
    b = sheet("02-bundle", "TUBE SHEET / BAFFLE / PASS ARRANGEMENT")
    sc = min(0.6, 460 / p["flange_od"])
    for cx, title, rad in (
        (300, "TUBE SHEET", p["flange_od"] / 2),
        (850, "SEGMENTAL BAFFLE", p["shell_id"] / 2 - p["baffle_clearance"]),
    ):
        cy = 470
        cut = round(0.55 * rad / p["tube_pitch"]) * p["tube_pitch"]
        if title == "SEGMENTAL BAFFLE":
            angle = math.degrees(math.asin(cut / rad))
            b.add_arc((cx, cy), rad * sc, 180 - angle, 360 + angle)
        else:
            b.add_circle((cx, cy), rad * sc)
        for x, y in points:
            if title == "SEGMENTAL BAFFLE" and y > cut:
                continue
            b.add_circle(
                (cx + x * sc, cy + y * sc),
                (p["tube_od"] + p["hole_clearance"]) / 2 * sc,
            )
        if title == "SEGMENTAL BAFFLE":
            half = math.sqrt(max(0, rad * rad - cut * cut)) * sc
            line(b, (cx - half, cy + cut * sc), (cx + half, cy + cut * sc), "SECTION")
        else:
            rect(
                b,
                cx - rad * sc,
                cy - p["divider_thickness"] * sc / 2,
                2 * rad * sc,
                p["divider_thickness"] * sc,
                "SECTION",
            )
        text(b, title, cx - 130, 740, 7)
        dim(
            b,
            (cx - rad * sc, cy),
            (cx + rad * sc, cy),
            (cx - rad * sc, cy - rad * sc - 30),
            2 * rad,
        )
    for i, s in enumerate(
        (
            f"{len(points)} holes DIA {p['tube_od'] + p['hole_clearance']}; square pitch {p['tube_pitch']}; sheet thickness {p['tube_sheet_thickness']}",
            f"Upper/lower groups: {len(points) // 2} tubes per pass; divider thickness {p['divider_thickness']}",
            f"Baffle thickness {p['baffle_thickness']}; radial shell clearance {p['baffle_clearance']}; alternate cuts 180 degrees",
            "Hole locations: full-scale modelspace TUBE_HOLES layer; axes parallel to Z",
            "Tube/hole radial clearance = half diametral clearance; welded/sealed tube ends not detailed",
        )
    ):
        text(b, s, 70, 180 - i * 20)
    c = sheet("03-parts", "PRINCIPAL PARTS AND DIMENSIONS")
    items = [
        ("TUBE", p["tube_od"], p["tube_length"], p["tube_wall"]),
        (
            "SHELL",
            p["shell_id"] + 2 * p["shell_wall"],
            p["tube_length"] - 2 * p["tube_sheet_thickness"],
            p["shell_wall"],
        ),
        (
            "CHANNEL",
            p["shell_id"] + 2 * p["shell_wall"],
            p["channel_length"],
            p["shell_wall"],
        ),
        ("NOZZLE", p["nozzle_od"], p["nozzle_length"], p["nozzle_wall"]),
        ("MAIN FLANGE", p["flange_od"], p["flange_thickness"], None),
        ("FLAT HEAD", p["shell_id"] + 2 * p["shell_wall"], p["cover_thickness"], None),
    ]
    for i, (name, diam, depth, wall) in enumerate(items):
        cx = 200 + (i % 3) * 380
        cy = 600 - (i // 3) * 330
        sc = min(0.2, 190 / diam)
        c.add_circle((cx, cy), diam * sc / 2)
        if wall:
            c.add_circle((cx, cy), (diam / 2 - wall) * sc)
        text(c, name, cx - 80, cy + 110, 7)
        text(c, f"DIA {diam:g}; axial length {depth:g}", cx - 130, cy - 110)
        text(
            c,
            f"wall {wall:g}" if wall else "See engineering review for sizing",
            cx - 130,
            cy - 130,
            4,
        )
        dim(
            c,
            (cx - diam * sc / 2, cy),
            (cx + diam * sc / 2, cy),
            (cx - diam * sc / 2, cy - 80),
            diam,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(path)
    write_pdf(doc, path.with_suffix(".pdf"))
    return path


def write_pdf(doc, path):
    import matplotlib

    matplotlib.use("Agg")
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
