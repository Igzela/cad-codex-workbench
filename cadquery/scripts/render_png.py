"""Offscreen PNG renders of an enclosure solid.

VTK draws a tessellation of the B-rep with the window forced offscreen, then
the image is supersampled and downscaled. This path does not need the MCP
server. Feature edges are drawn unlit so the plan view shows the wall, the
standoff circles, and the pilot holes.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


SECTION_Y_FRACTION = 0.65
BODY_COLOR = (0.78, 0.81, 0.84)
CUT_COLOR = (0.83, 0.55, 0.38)
EDGE_COLOR = (0.16, 0.18, 0.20)
BACKGROUND = (0.965, 0.97, 0.975)


def render_enclosure_views(part, output_dir: Path, prefix: str) -> dict[str, Path]:
    """Write iso, front, top, and section PNGs. Return the paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "iso": output_dir / f"{prefix}_iso.png",
        "front": output_dir / f"{prefix}_front.png",
        "top": output_dir / f"{prefix}_top.png",
        "section": output_dir / f"{prefix}_section.png",
    }
    poly = _polydata(list(part.faces()))
    shaded = [_surface_actor(poly, BODY_COLOR), _edge_actor(poly)]
    _render(shaded, paths["iso"], "iso", part, (1400, 1050))
    _render(shaded, paths["front"], "front", part, (1400, 720))
    _render(shaded, paths["top"], "top", part, (1400, 1050))

    sectioned, cut_faces, body_faces = _section(part)
    body_poly = _polydata(body_faces)
    cut_poly = _polydata(cut_faces)
    _render(
        [
            _surface_actor(body_poly, BODY_COLOR),
            _surface_actor(cut_poly, CUT_COLOR),
            _edge_actor(body_poly),
            _edge_actor(cut_poly),
        ],
        paths["section"],
        "section",
        sectioned,
        (1400, 900),
    )
    return paths


def render_comparison(
    left_png: Path,
    right_png: Path,
    left_caption: list[str],
    right_caption: list[str],
    output_path: Path,
) -> Path:
    """Place two renders side by side with captions taken from the specs."""
    left = Image.open(left_png).convert("RGB")
    right = Image.open(right_png).convert("RGB")
    height = 780
    left = _fit_height(left, height)
    right = _fit_height(right, height)
    margin = 36
    gap = 28
    caption_height = 176
    width = margin * 2 + left.width + gap + right.width
    canvas = Image.new("RGB", (width, margin + height + caption_height), (246, 247, 248))
    canvas.paste(left, (margin, margin))
    canvas.paste(right, (margin + left.width + gap, margin))
    draw = ImageDraw.Draw(canvas)
    font_title, font_body = _fonts()
    _draw_caption(draw, left_caption, margin, margin + height + 12, font_title, font_body)
    _draw_caption(
        draw,
        right_caption,
        margin + left.width + gap,
        margin + height + 12,
        font_title,
        font_body,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def comparison_caption(spec: dict) -> list[str]:
    """Caption lines that quote the spec. No measured numbers."""
    part = spec["part"]["name"]
    enclosure = spec["enclosure"]
    holes = ", ".join(f"Ø{hole['diameter']:g} {hole['side']}" for hole in spec["cable_gland_holes"])
    standoffs = spec["pcb"]["standoffs"]
    return [
        part,
        (
            f"{enclosure['outer_width']:g} x {enclosure['outer_height']:g} x "
            f"{enclosure['outer_depth']:g} mm"
        ),
        f"wall {enclosure['wall_thickness']:g} mm, corners R{enclosure['corner_radius']:g}",
        f"holes {holes}",
        (
            f"{len(standoffs['positions'])} standoffs OD {standoffs['diameter']:g} / "
            f"hole {standoffs['hole_diameter']:g} x {standoffs['height']:g} mm"
        ),
    ]


def _fit_height(image: Image.Image, height: int) -> Image.Image:
    scale = height / image.height
    return image.resize((max(1, int(image.width * scale)), height), Image.Resampling.LANCZOS)


def _fonts() -> tuple[ImageFont.ImageFont, ImageFont.ImageFont]:
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    if Path(path).exists():
        return ImageFont.truetype(path, 28), ImageFont.truetype(path, 20)
    return ImageFont.load_default(), ImageFont.load_default()


def _draw_caption(draw: ImageDraw.ImageDraw, lines: list[str], x: int, y: int, title, body) -> None:
    draw.text((x, y), lines[0], fill=(28, 32, 36), font=title)
    for index, line in enumerate(lines[1:]):
        draw.text((x, y + 36 + index * 22), line, fill=(55, 62, 70), font=body)


def _section(part):
    from build123d import Box, GeomType, Pos

    bounds = part.bounding_box()
    width = bounds.max.X - bounds.min.X
    height = bounds.max.Y - bounds.min.Y
    depth = bounds.max.Z - bounds.min.Z
    cut_y = bounds.min.Y + SECTION_Y_FRACTION * height
    big = max(width, height, depth) * 4.0
    cutter = Pos(bounds.min.X + width / 2.0, cut_y + big / 2.0, bounds.min.Z + depth / 2.0) * Box(
        big, big, big
    )
    sectioned = part - cutter
    cut_faces = []
    body_faces = []
    for face in sectioned.faces():
        if face.geom_type == GeomType.PLANE:
            normal = face.normal_at()
            center = face.center()
            if abs(abs(normal.Y) - 1.0) < 1e-6 and abs(center.Y - cut_y) < 1e-3:
                cut_faces.append(face)
                continue
        body_faces.append(face)
    if not cut_faces:
        raise RuntimeError(f"section at y={cut_y:.3f} mm did not produce a cut face")
    return sectioned, cut_faces, body_faces


def _polydata(faces, tolerance: float = 0.04, angular_tolerance: float = 0.08):
    import vtk

    points = vtk.vtkPoints()
    cells = vtk.vtkCellArray()
    offset = 0
    for face in faces:
        vertices, triangles = face.tessellate(tolerance, angular_tolerance)
        for vertex in vertices:
            points.InsertNextPoint(float(vertex.X), float(vertex.Y), float(vertex.Z))
        for a, b, c in triangles:
            triangle = vtk.vtkTriangle()
            triangle.GetPointIds().SetId(0, offset + int(a))
            triangle.GetPointIds().SetId(1, offset + int(b))
            triangle.GetPointIds().SetId(2, offset + int(c))
            cells.InsertNextCell(triangle)
        offset += len(vertices)
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(poly)
    normals.ConsistencyOn()
    normals.SplittingOff()
    normals.AutoOrientNormalsOn()
    normals.Update()
    return normals.GetOutput()


def _surface_actor(poly, color: tuple[float, float, float]):
    import vtk

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(poly)
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*color)
    prop.SetAmbient(0.34)
    prop.SetDiffuse(0.62)
    prop.SetSpecular(0.18)
    prop.SetSpecularPower(24)
    prop.SetInterpolationToPhong()
    return actor


def _edge_actor(poly):
    import vtk

    features = vtk.vtkFeatureEdges()
    features.SetInputData(poly)
    features.BoundaryEdgesOn()
    features.FeatureEdgesOn()
    features.ManifoldEdgesOff()
    features.NonManifoldEdgesOff()
    features.SetFeatureAngle(28)
    features.Update()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(features.GetOutputPort())
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*EDGE_COLOR)
    prop.SetLineWidth(2.0)
    prop.LightingOff()
    return actor


def _render(actors, path: Path, view: str, part, size: tuple[int, int]) -> None:
    import vtk

    renderer = vtk.vtkRenderer()
    for actor in actors:
        renderer.AddActor(actor)
    renderer.SetBackground(*BACKGROUND)
    renderer.SetAutomaticLightCreation(False)

    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetMultiSamples(0)
    window.AddRenderer(renderer)
    window.SetSize(*size)

    bounds = part.bounding_box()
    cx = (bounds.min.X + bounds.max.X) / 2.0
    cy = (bounds.min.Y + bounds.max.Y) / 2.0
    cz = (bounds.min.Z + bounds.max.Z) / 2.0
    dx = bounds.max.X - bounds.min.X
    dy = bounds.max.Y - bounds.min.Y
    dz = bounds.max.Z - bounds.min.Z
    dist = 3.0 * max(dx, dy, dz)
    camera = renderer.GetActiveCamera()
    camera.ParallelProjectionOn()
    if view == "top":
        # High oblique: mostly +Z, nudged toward the left and front so the
        # left-wall cable hole and the four standoffs are in view together.
        camera.SetPosition(cx - 0.22 * dist, cy - 0.28 * dist, cz + dist)
        camera.SetFocalPoint(cx, cy, bounds.min.Z + 0.22 * dz)
        camera.SetViewUp(0, 1, 0)
        camera.SetParallelScale(max(dx, dy) * 0.70)
    elif view == "front":
        camera.SetPosition(cx, cy - dist, cz)
        camera.SetFocalPoint(cx, cy, cz)
        camera.SetViewUp(0, 0, 1)
        camera.SetParallelScale(max(dx, dz) * 0.58)
    elif view == "iso":
        camera.SetPosition(cx - 0.95 * dist, cy - 0.62 * dist, cz + 1.35 * dist)
        camera.SetFocalPoint(cx, cy, bounds.min.Z + 0.22 * dz)
        camera.SetViewUp(0, 0, 1)
        camera.SetParallelScale(max(dx, dy, dz) * 0.86)
    elif view == "section":
        camera.SetPosition(cx - 0.25 * dist, cy + dist, cz + 0.72 * dist)
        camera.SetFocalPoint(cx, cy * 0.35, bounds.min.Z + 0.42 * dz)
        camera.SetViewUp(0, 0, 1)
        camera.SetParallelScale(max(dx, dz) * 0.72)
    else:
        raise ValueError(f"unknown view {view!r}")

    key = vtk.vtkLight()
    key.SetLightTypeToSceneLight()
    key.SetPosition(cx - dist, cy - 0.4 * dist, cz + dist)
    key.SetFocalPoint(cx, cy, cz)
    key.SetIntensity(0.85)
    fill = vtk.vtkLight()
    fill.SetLightTypeToHeadlight()
    fill.SetIntensity(0.48)
    rim = vtk.vtkLight()
    rim.SetPosition(cx + dist, cy + dist, cz + 0.2 * dist)
    rim.SetFocalPoint(cx, cy, cz)
    rim.SetIntensity(0.32)
    renderer.AddLight(key)
    renderer.AddLight(fill)
    renderer.AddLight(rim)
    renderer.ResetCameraClippingRange()
    window.Render()

    grab = vtk.vtkWindowToImageFilter()
    grab.SetInput(window)
    grab.SetScale(2)
    grab.SetInputBufferTypeToRGB()
    grab.ReadFrontBufferOff()
    grab.Update()
    writer = vtk.vtkPNGWriter()
    writer.SetWriteToMemory(True)
    writer.SetInputConnection(grab.GetOutputPort())
    writer.Write()
    image = Image.open(io.BytesIO(bytes(memoryview(writer.GetResult()))))
    image = image.resize(size, Image.Resampling.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    window.Finalize()
