import pytest
from build123d import Box, Cylinder, Plane, Pos
from shapely.geometry import Polygon

from cadquery.scripts.drawing_geometry import rear_section, section_loops
from validators.common.leader_clearance import audit_leaders


@pytest.mark.parametrize("plane", [Plane.XY, Plane(origin=(5, -2, 1), x_dir=(0, 1, 0),
                                                    z_dir=(1, 0, 0))])
def test_rear_view_common_origin(plane):
    source = [Pos(3, 2, 0) * (Box(8, 6, 4) - Cylinder(1, 10)),
              Pos(20, 2, -4) * Box(2, 2, 2), Pos(-20, 2, 4) * Box(2, 2, 2)]
    parts = [s.moved(plane.location) for s in source]
    parts[0].label = "body"
    sections, visible, hidden = rear_section(parts, plane)
    (label, face), = sections
    assert label == "body" and hidden
    outer, hole = section_loops(face)
    section = Polygon(outer, [hole])
    assert section.area == pytest.approx(48 - 3.14159265, rel=.001)
    assert section.bounds == pytest.approx((-1, -1, 7, 5))
    assert min(e.bounding_box().min.X for e in visible) == pytest.approx(-1, abs=1e-5)
    assert max(e.bounding_box().max.X for e in visible) == pytest.approx(21, abs=1e-5)
    with pytest.raises(ValueError, match="area tolerance"):
        section_loops(face, relative_error=1e-9, iterations=1)


def test_missed_cut():
    with pytest.raises(ValueError, match="misses"):
        rear_section([Pos(0, 0, -3) * Box(1, 1, 1)], Plane.XY)


def test_leader_attachment_crossing_and_tangent():
    balloons = {"a": (0, 0, 1), "b": (5, 0, 1)}
    lines = {"a": [(0, 1), (0, 4)], "b": [(5, 1), (5, 4)]}
    assert not audit_leaders(balloons, lines)
    assert ("leader_balloon", "a", "b") in audit_leaders(
        balloons, {**lines, "a": [(0, -1), (6, -1)]})
    assert ("attachment", "a") in audit_leaders(
        balloons, {**lines, "a": [(1, 0), (-3, 0)]})
    assert ("leaders", "a", "b") in audit_leaders(
        balloons, {**lines, "b": [(5, 1), (-1, 3)]})
    with pytest.raises(ValueError):
        audit_leaders(balloons, {"a": lines["a"]})
