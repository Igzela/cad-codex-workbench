"""Clean-room pure-ezdxf GB/T 14689 / 10609.1-2 / HG/T 20668 sheet template engine.

Generates monochrome engineering drawing frames and standard tables in paper
millimetres (R2018 DXF, ``$MEASUREMENT=1``, ``units=MM``) with zero OCCT or
CAD-GUI dependency:

- **GB/T 14689-2008**: A0–A4 sheet borders, binding/non-binding margins, and
  5 mm inward centering marks.
- **GB/T 14665-2012**: Monochrome ACI color 7 layers with strict 2:1 lineweight
  groups (Group 4: ``0.70 / 0.35 mm``; Group 5: ``0.50 / 0.25 mm``).
- **GB/T 10609.1-2008**: Bottom-right ``180 × 56 mm`` title block.
- **GB/T 10609.2-2008**: Bottom-up BOM (明细栏) stacked flush above the title
  block (header row at bottom, item rows growing upward).
- **HG/T 20668**: Top-right Equipment Technical Characteristic Table (技术特性表)
  and Nozzle Schedule Table (管口表) for chemical/pressure-vessel equipment.
- **Borderless Technical Requirements (无外框技术要求)**: Cleanly positioned
  text block without an enclosing box border.
- **GB/T 14690-1993**: Standard reduction/enlargement scale selector (bans
  non-standard ratios).
- **Programmatic Exclusion Zones**: ``get_exclusions()`` returns exact
  ``(xmin, ymin, xmax, ymax)`` paper-mm bounding boxes for downstream collision
  avoidance (``label_placer.py``) and QA gates (``dxf_sheet_qa.py``).
- **Atomic DXF Save & Headless Monochrome SVG Export**: Temp-file ``fsync`` +
  atomic replace for DXF output, plus optional headless monochrome SVG export
  via ``ezdxf.addons.drawing.SVGBackend``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import os
from pathlib import Path
import tempfile
from typing import Any, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment

# GB/T 14689-2008 standard paper sizes (width, height) in mm (landscape)
PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A0": (1189.0, 841.0),
    "A1": (841.0, 594.0),
    "A2": (594.0, 420.0),
    "A3": (420.0, 297.0),
    "A4": (297.0, 210.0),
}

# GB/T 14689-2008 margins: (e_non_binding, c_binding_other, a_binding_left)
_MARGINS_MM: dict[str, tuple[float, float, float]] = {
    "A0": (20.0, 10.0, 25.0),
    "A1": (20.0, 10.0, 25.0),
    "A2": (10.0, 10.0, 25.0),
    "A3": (10.0, 5.0, 25.0),
    "A4": (10.0, 5.0, 25.0),
}

# GB/T 14665-2012 lineweight groups (thick_hundredths_mm, thin_hundredths_mm)
LINEWEIGHT_GROUPS: dict[int, tuple[int, int]] = {
    4: (70, 35),  # 0.70 mm / 0.35 mm
    5: (50, 25),  # 0.50 mm / 0.25 mm
}

# GB/T 14690-1993 standard scales (sorted descending: largest drawing -> smallest)
PREFERRED_SCALES: tuple[tuple[str, float], ...] = (
    ("5:1", 5.0),
    ("2:1", 2.0),
    ("1:1", 1.0),
    ("1:2", 0.5),
    ("1:5", 0.2),
    ("1:10", 0.1),
    ("1:20", 0.05),
    ("1:50", 0.02),
    ("1:100", 0.01),
    ("1:200", 0.005),
)

ALLOWED_SCALES: tuple[tuple[str, float], ...] = (
    ("4:1", 4.0),
    ("2.5:1", 2.5),
    ("1:1.5", 1.0 / 1.5),
    ("1:2.5", 0.4),
    ("1:3", 1.0 / 3.0),
    ("1:4", 0.25),
    ("1:6", 1.0 / 6.0),
    ("1:15", 1.0 / 15.0),
    ("1:25", 0.04),
    ("1:30", 1.0 / 30.0),
    ("1:40", 0.025),
    ("1:60", 1.0 / 60.0),
)

TITLE_BLOCK_WIDTH_MM = 180.0
TITLE_BLOCK_HEIGHT_MM = 56.0
CENTER_MARK_INWARD_MM = 5.0


@dataclass(frozen=True)
class SheetRect:
    """Axis-aligned rectangle in paper millimetres."""

    name: str
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    @property
    def width(self) -> float:
        return self.xmax - self.xmin

    @property
    def height(self) -> float:
        return self.ymax - self.ymin

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.xmin, self.ymin, self.xmax, self.ymax)


@dataclass(frozen=True)
class TitleBlockData:
    """GB/T 10609.1-2008 title block metadata."""

    drawing_title: str
    drawing_number: str
    scale_label: str = "1:1"
    material: str = ""
    mass_kg: str = ""
    sheet_index: int = 1
    sheet_total: int = 1
    designer: str = ""
    reviewer: str = ""
    organization: str = "cad-codex-workbench"
    standard_note: str = "GB/T 10609.1"


@dataclass(frozen=True)
class BomItem:
    """Single row of a GB/T 10609.2 bottom-up BOM table."""

    item_no: int
    code_or_std: str
    name: str
    qty: int
    material: str = ""
    mass_kg: str = ""
    remark: str = ""


@dataclass(frozen=True)
class NozzleRow:
    """Single row of an HG/T 20668 nozzle schedule table (管口表)."""

    mark: str
    dn: str
    pn: str
    standard: str
    service: str


def select_standard_scale(
    model_width_mm: float,
    model_height_mm: float,
    avail_width_mm: float,
    avail_height_mm: float,
    *,
    fill_ratio: float = 0.85,
    allow_secondary: bool = True,
) -> tuple[str, float]:
    """Select the largest GB/T 14690-1993 standard scale that fits the target box."""
    if model_width_mm <= 0 or model_height_mm <= 0:
        raise ValueError("Model dimensions must be strictly positive.")
    if avail_width_mm <= 0 or avail_height_mm <= 0:
        raise ValueError("Available view area must be strictly positive.")

    target_w = avail_width_mm * fill_ratio
    target_h = avail_height_mm * fill_ratio
    max_ratio = min(target_w / model_width_mm, target_h / model_height_mm)

    pool = list(PREFERRED_SCALES)
    if allow_secondary:
        pool.extend(ALLOWED_SCALES)
    pool.sort(key=lambda item: item[1], reverse=True)

    for label, ratio in pool:
        if ratio <= max_ratio + 1e-12:
            return label, ratio
    return PREFERRED_SCALES[-1]


class GbtSheet:
    """Pure-ezdxf monochrome GB/T 14689 + 10609.1/2 + HG/T 20668 sheet builder."""

    def __init__(
        self,
        size: str = "A3",
        *,
        binding: bool = True,
        lineweight_group: int = 4,
        portrait: bool = False,
        dxf_version: str = "R2018",
    ) -> None:
        key = size.upper()
        if key not in PAPER_SIZES_MM:
            raise ValueError(f"Unsupported GB/T 14689 sheet size {size!r}; expected {tuple(PAPER_SIZES_MM)}.")
        if lineweight_group not in LINEWEIGHT_GROUPS:
            raise ValueError(f"Unsupported GB/T 14665 lineweight group {lineweight_group!r}; expected 4 or 5.")

        w, h = PAPER_SIZES_MM[key]
        if portrait:
            w, h = h, w
        self.size = key
        self.width_mm = w
        self.height_mm = h
        self.binding = binding
        self.lineweight_group = lineweight_group

        e_mm, c_mm, a_mm = _MARGINS_MM[key]
        if binding:
            self.margin_left = a_mm
            self.margin_right = c_mm
            self.margin_top = c_mm
            self.margin_bottom = c_mm
        else:
            self.margin_left = e_mm
            self.margin_right = e_mm
            self.margin_top = e_mm
            self.margin_bottom = e_mm

        self.inner_frame = SheetRect(
            name="inner_frame",
            xmin=self.margin_left,
            ymin=self.margin_bottom,
            xmax=self.width_mm - self.margin_right,
            ymax=self.height_mm - self.margin_top,
        )

        self.doc = ezdxf.new(dxf_version)
        self.doc.units = ezdxf.units.MM
        self.doc.header["$MEASUREMENT"] = 1
        self.msp = self.doc.modelspace()

        thick_lw, thin_lw = LINEWEIGHT_GROUPS[lineweight_group]
        self._thick_lw = thick_lw
        self._thin_lw = thin_lw
        self._setup_layers()
        self._exclusions: list[SheetRect] = []
        self._draw_border_and_centering_marks()

    def _setup_layers(self) -> None:
        layer_specs = {
            "BORDER_OUTER": (7, self._thin_lw, "Continuous"),
            "BORDER_INNER": (7, self._thick_lw, "Continuous"),
            "TITLE_BLOCK": (7, self._thick_lw, "Continuous"),
            "TABLE_GRID": (7, self._thin_lw, "Continuous"),
            "TEXT_NOTES": (7, self._thin_lw, "Continuous"),
            "OUTLINE": (7, self._thick_lw, "Continuous"),
            "DIM": (7, self._thin_lw, "Continuous"),
            "CENTER": (7, self._thin_lw, "CENTER"),
            "HIDDEN": (7, self._thin_lw, "DASHED"),
            "HATCH": (7, self._thin_lw, "Continuous"),
            "CALLOUTS": (7, self._thin_lw, "Continuous"),
        }
        for ltype, pattern in (
            ("DASHED", [0.6, 0.4, -0.2]),
            ("CENTER", [1.2, 0.8, -0.15, 0.1, -0.15]),
        ):
            if ltype not in self.doc.linetypes:
                self.doc.linetypes.add(ltype, pattern=pattern)
        for name, (color, lw, ltype) in layer_specs.items():
            if name not in self.doc.layers:
                self.doc.layers.add(name, color=color, lineweight=lw, linetype=ltype)

    def _rect(self, x0: float, y0: float, x1: float, y1: float, layer: str) -> None:
        self.msp.add_lwpolyline(
            [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
            close=True,
            dxfattribs={"layer": layer},
        )

    def _line(self, p1: tuple[float, float], p2: tuple[float, float], layer: str) -> None:
        self.msp.add_line(p1, p2, dxfattribs={"layer": layer})

    def _text(
        self,
        text: str,
        pos: tuple[float, float],
        height: float,
        layer: str = "TEXT_NOTES",
        align: TextEntityAlignment = TextEntityAlignment.MIDDLE_CENTER,
    ) -> None:
        ent = self.msp.add_text(text, dxfattribs={"layer": layer, "height": height})
        ent.set_placement(pos, align=align)

    def _draw_border_and_centering_marks(self) -> None:
        # Outer paper edge (thin) & inner GB/T 14689 frame (thick)
        self._rect(0.0, 0.0, self.width_mm, self.height_mm, "BORDER_OUTER")
        f = self.inner_frame
        self._rect(f.xmin, f.ymin, f.xmax, f.ymax, "BORDER_INNER")

        # GB/T 14689-2008 centering marks: extend 5 mm inward from inner border
        mx = self.width_mm / 2.0
        my = self.height_mm / 2.0
        m = CENTER_MARK_INWARD_MM
        self._line((mx, 0.0), (mx, f.ymin + m), "BORDER_INNER")
        self._line((mx, self.height_mm), (mx, f.ymax - m), "BORDER_INNER")
        self._line((0.0, my), (f.xmin + m, my), "BORDER_INNER")
        self._line((self.width_mm, my), (f.xmax - m, my), "BORDER_INNER")

    # ------------------------------------------------------------------
    # GB/T 10609.1-2008 Title Block (180 x 56 mm, bottom-right)
    # ------------------------------------------------------------------

    def add_title_block(self, data: TitleBlockData) -> SheetRect:
        f = self.inner_frame
        x1 = f.xmax
        y0 = f.ymin
        x0 = x1 - TITLE_BLOCK_WIDTH_MM
        y1 = y0 + TITLE_BLOCK_HEIGHT_MM
        if x0 < f.xmin:
            raise ValueError(f"Sheet {self.size} inner width ({f.width} mm) too narrow for 180 mm title block.")

        self._rect(x0, y0, x1, y1, "TITLE_BLOCK")
        # Horizontal dividers (rows at +16, +32, +44 mm from bottom)
        for dy in (16.0, 32.0, 44.0):
            self._line((x0, y0 + dy), (x1, y0 + dy), "TABLE_GRID")
        # Vertical dividers
        self._line((x0 + 50.0, y0), (x0 + 50.0, y1), "TABLE_GRID")
        self._line((x0 + 130.0, y0), (x0 + 130.0, y1), "TABLE_GRID")
        self._line((x0 + 155.0, y0 + 16.0), (x0 + 155.0, y0 + 44.0), "TABLE_GRID")

        th_title = 5.0 if self.size in ("A0", "A1") else 3.5
        th_small = 3.5 if self.size in ("A0", "A1") else 2.5

        # Left column: signature & org
        self._text(f"设计: {data.designer or '-'}", (x0 + 25.0, y0 + 50.0), th_small)
        self._text(f"校核: {data.reviewer or '-'}", (x0 + 25.0, y0 + 38.0), th_small)
        self._text(data.standard_note, (x0 + 25.0, y0 + 24.0), th_small)
        self._text(data.organization, (x0 + 25.0, y0 + 8.0), th_small)

        # Center column: title, drawing number, material
        self._text(data.drawing_title, (x0 + 90.0, y0 + 44.0 + 6.0), th_title)
        self._text(data.drawing_number, (x0 + 90.0, y0 + 38.0), th_small)
        self._text(f"材料: {data.material or '-'}", (x0 + 90.0, y0 + 24.0), th_small)
        self._text(f"图幅 {self.size}", (x0 + 90.0, y0 + 8.0), th_small)

        # Right column: scale, mass, sheet index
        self._text("比例", (x0 + 142.5, y0 + 38.0), th_small)
        self._text(data.scale_label, (x0 + 167.5, y0 + 38.0), th_small)
        self._text("质量(kg)", (x0 + 142.5, y0 + 24.0), th_small)
        self._text(data.mass_kg or "-", (x0 + 167.5, y0 + 24.0), th_small)
        self._text(f"共 {data.sheet_total} 张  第 {data.sheet_index} 张", (x0 + 155.0, y0 + 8.0), th_small)
        self._text("第一角投影", (x0 + 155.0, y0 + 50.0), th_small)

        rect = SheetRect("title_block", x0, y0, x1, y1)
        self._exclusions.append(rect)
        return rect

    # ------------------------------------------------------------------
    # GB/T 10609.2-2008 Bottom-Up BOM (flush above title block)
    # ------------------------------------------------------------------

    def add_bottom_up_bom(self, items: Sequence[BomItem], *, row_height_mm: float = 7.0) -> SheetRect:
        f = self.inner_frame
        x1 = f.xmax
        x0 = x1 - TITLE_BLOCK_WIDTH_MM
        y0 = f.ymin + TITLE_BLOCK_HEIGHT_MM  # flush on top of 180x56 title block
        total_rows = 1 + len(items)  # bottom header row + N item rows growing upward
        y1 = y0 + total_rows * row_height_mm
        if y1 > f.ymax:
            raise ValueError(f"Bottom-up BOM height ({y1 - y0} mm) exceeds inner sheet height.")

        self._rect(x0, y0, x1, y1, "TITLE_BLOCK")
        # Column widths summing to 180 mm: [12, 36, 48, 12, 28, 18, 26]
        col_widths = (12.0, 36.0, 48.0, 12.0, 28.0, 18.0, 26.0)
        headers = ("序号", "代号/标准", "名称", "数量", "材料", "单重", "备注")
        col_xs = [x0]
        for w in col_widths:
            col_xs.append(col_xs[-1] + w)
        for xv in col_xs[1:-1]:
            self._line((xv, y0), (xv, y1), "TABLE_GRID")

        th = 3.0 if row_height_mm >= 7.0 else 2.5
        # Row 0 (bottom-most): column headers
        self._line((x0, y0 + row_height_mm), (x1, y0 + row_height_mm), "TITLE_BLOCK")
        for idx, hdr in enumerate(headers):
            cx = (col_xs[idx] + col_xs[idx + 1]) / 2.0
            self._text(hdr, (cx, y0 + row_height_mm / 2.0), th)

        # Rows 1..N growing bottom-up
        for r_idx, item in enumerate(items, start=1):
            ry0 = y0 + r_idx * row_height_mm
            if r_idx > 1:
                self._line((x0, ry0), (x1, ry0), "TABLE_GRID")
            vals = (
                str(item.item_no),
                item.code_or_std,
                item.name,
                str(item.qty),
                item.material,
                item.mass_kg,
                item.remark,
            )
            yc = ry0 + row_height_mm / 2.0
            for c_idx, val in enumerate(vals):
                cx = (col_xs[c_idx] + col_xs[c_idx + 1]) / 2.0
                self._text(val, (cx, yc), th)

        rect = SheetRect("bom_table", x0, y0, x1, y1)
        self._exclusions.append(rect)
        return rect

    # ------------------------------------------------------------------
    # HG/T 20668 Top-Right Spec Table & Nozzle Schedule Table
    # ------------------------------------------------------------------

    def add_hgt20668_spec_table(
        self,
        rows: Sequence[tuple[str, str]],
        *,
        title: str = "设计特性表",
        table_width_mm: float = 130.0,
        row_height_mm: float = 7.0,
    ) -> SheetRect:
        """Top-right HG/T 20668 equipment characteristic table (flush top-right)."""
        f = self.inner_frame
        x1 = f.xmax
        x0 = x1 - table_width_mm
        y1 = f.ymax
        y0 = y1 - (1 + len(rows)) * row_height_mm

        self._rect(x0, y0, x1, y1, "TITLE_BLOCK")
        split_x = x0 + table_width_mm * 0.45
        self._line((split_x, y0), (split_x, y1 - row_height_mm), "TABLE_GRID")

        th = 3.0 if row_height_mm >= 7.0 else 2.5
        self._line((x0, y1 - row_height_mm), (x1, y1 - row_height_mm), "TITLE_BLOCK")
        self._text(title, ((x0 + x1) / 2.0, y1 - row_height_mm / 2.0), th)

        for idx, (k, v) in enumerate(rows):
            ry_top = y1 - (idx + 1) * row_height_mm
            ry_bot = ry_top - row_height_mm
            if idx > 0:
                self._line((x0, ry_top), (x1, ry_top), "TABLE_GRID")
            yc = (ry_top + ry_bot) / 2.0
            self._text(k, ((x0 + split_x) / 2.0, yc), th)
            self._text(v, ((split_x + x1) / 2.0, yc), th)

        rect = SheetRect("hgt20668_spec_table", x0, y0, x1, y1)
        self._exclusions.append(rect)
        return rect

    def add_hgt20668_nozzle_table(
        self,
        nozzles: Sequence[NozzleRow],
        *,
        below_y: float | None = None,
        table_width_mm: float = 130.0,
        row_height_mm: float = 7.0,
    ) -> SheetRect:
        """Top-right HG/T 20668 nozzle schedule table (管口表), stacked below spec table."""
        f = self.inner_frame
        x1 = f.xmax
        x0 = x1 - table_width_mm
        y1 = below_y if below_y is not None else f.ymax
        y0 = y1 - (2 + len(nozzles)) * row_height_mm  # title + headers + rows

        self._rect(x0, y0, x1, y1, "TITLE_BLOCK")
        th = 2.8 if row_height_mm >= 7.0 else 2.4
        self._line((x0, y1 - row_height_mm), (x1, y1 - row_height_mm), "TITLE_BLOCK")
        self._text("管 口 表", ((x0 + x1) / 2.0, y1 - row_height_mm / 2.0), th)

        # Column ratios summing to 1.0: [0.12, 0.14, 0.14, 0.32, 0.28]
        ratios = (0.12, 0.14, 0.14, 0.32, 0.28)
        headers = ("符号", "公称尺寸", "压力等级", "连接标准", "用途")
        col_xs = [x0]
        for r in ratios:
            col_xs.append(col_xs[-1] + table_width_mm * r)
        for xv in col_xs[1:-1]:
            self._line((xv, y0), (xv, y1 - row_height_mm), "TABLE_GRID")

        hdr_bot = y1 - 2.0 * row_height_mm
        self._line((x0, hdr_bot), (x1, hdr_bot), "TABLE_GRID")
        for idx, hdr in enumerate(headers):
            self._text(hdr, ((col_xs[idx] + col_xs[idx + 1]) / 2.0, hdr_bot + row_height_mm / 2.0), th)

        for idx, nz in enumerate(nozzles):
            ry_top = hdr_bot - idx * row_height_mm
            ry_bot = ry_top - row_height_mm
            if idx > 0:
                self._line((x0, ry_top), (x1, ry_top), "TABLE_GRID")
            yc = (ry_top + ry_bot) / 2.0
            vals = (nz.mark, nz.dn, nz.pn, nz.standard, nz.service)
            for c_idx, val in enumerate(vals):
                self._text(val, ((col_xs[c_idx] + col_xs[c_idx + 1]) / 2.0, yc), th)

        rect = SheetRect("hgt20668_nozzle_table", x0, y0, x1, y1)
        self._exclusions.append(rect)
        return rect

    # ------------------------------------------------------------------
    # Borderless Technical Requirements (无外框技术要求)
    # ------------------------------------------------------------------

    def add_technical_requirements(
        self,
        notes: Sequence[str],
        *,
        origin: tuple[float, float] | None = None,
        text_height_mm: float = 3.5,
        line_spacing_mm: float = 6.0,
    ) -> SheetRect:
        """Emit borderless GB/T technical requirements text (strictly no enclosing box)."""
        f = self.inner_frame
        x0 = origin[0] if origin is not None else (f.xmin + 8.0)
        total_h = (len(notes) + 1) * line_spacing_mm
        y_top = origin[1] if origin is not None else (f.ymin + total_h + 6.0)

        self._text(
            "技术要求：",
            (x0, y_top),
            text_height_mm * 1.15,
            layer="TEXT_NOTES",
            align=TextEntityAlignment.TOP_LEFT,
        )
        max_chars = 6
        for idx, line in enumerate(notes, start=1):
            txt = f"{idx}. {line}"
            max_chars = max(max_chars, len(txt))
            self._text(
                txt,
                (x0, y_top - idx * line_spacing_mm),
                text_height_mm,
                layer="TEXT_NOTES",
                align=TextEntityAlignment.TOP_LEFT,
            )

        est_w = max_chars * text_height_mm * 0.9
        rect = SheetRect("technical_requirements", x0, y_top - total_h, x0 + est_w, y_top + 2.0)
        self._exclusions.append(rect)
        return rect

    def get_exclusions(self) -> list[SheetRect]:
        """Return exact exclusion zones for downstream label_placer & QA gates."""
        return list(self._exclusions)

    def get_working_zone(self) -> SheetRect:
        """Return the primary open view zone left of the title block/BOM column."""
        f = self.inner_frame
        return SheetRect(
            name="working_zone",
            xmin=f.xmin + 6.0,
            ymin=f.ymin + 6.0,
            xmax=f.xmax - TITLE_BLOCK_WIDTH_MM - 8.0,
            ymax=f.ymax - 6.0,
        )

    # ------------------------------------------------------------------
    # Atomic DXF Save & Headless Monochrome SVG Preview Export
    # ------------------------------------------------------------------

    def save_dxf_atomic(self, output_path: str | Path) -> Path:
        """Write DXF to a sibling temp file, fsync, and atomically rename."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".dxf", dir=target.parent)
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            self.doc.saveas(tmp_path)
            with tmp_path.open("rb") as fh:
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return target

    def export_monochrome_svg(self, output_path: str | Path) -> Path:
        """Export headless monochrome black-on-white SVG via ezdxf.addons.drawing."""
        from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, svg

        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        ctx = RenderContext(self.doc)
        backend = svg.SVGBackend()
        cfg = config.Configuration(
            background_policy=config.BackgroundPolicy.WHITE,
            color_policy=config.ColorPolicy.BLACK,
        )
        Frontend(ctx, backend, config=cfg).draw_layout(self.msp)
        page = layout.Page(
            self.width_mm,
            self.height_mm,
            layout.Units.mm,
            margins=layout.Margins.all(0),
        )
        svg_str = backend.get_string(page, settings=layout.Settings(scale=1.0, fit_page=False))
        target.write_text(svg_str, encoding="utf-8")
        return target

    def to_metadata(self) -> dict[str, Any]:
        return {
            "size": self.size,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "binding": self.binding,
            "lineweight_group": self.lineweight_group,
            "inner_frame": asdict(self.inner_frame),
            "exclusions": [asdict(r) for r in self._exclusions],
        }
