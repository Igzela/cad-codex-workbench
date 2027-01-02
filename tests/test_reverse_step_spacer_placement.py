"""Independent STEP fixtures for the vertical annulus placement contract."""

import math

from build123d import Cylinder, Pos, Rot, export_step, import_step
import pytest

from cx_integration.core import Build123dOCPBackend
from cx_integration import geometry_selector
from cx_integration.reverse_engineering import recognize_step_part


def _annulus_step(path, *, bottom=(3.0, -2.0, 1.0), tilt_deg=0.0, blind=False):
    # Direct kernel construction, not the candidate feature builder or a
    # reconstruction from candidate output. Cylinder is centered about Z=0.
    bore = Pos(0, 0, 2.5) * Cylinder(2.0, 6.0) if blind else Cylinder(2.0, 11.0)
    body = Cylinder(6.0, 7.0) - bore
    x, y, z = bottom
    body = Pos(x, y, z + 3.5) * Rot(0, tilt_deg, 0) * body
    export_step(body, str(path))
    return path


@pytest.mark.parametrize("bottom", [(3.0, -2.0, 1.0), (-8.125, 2.375, -4.25)])
def test_translated_spacer_preserves_world_placement(tmp_path, monkeypatch, bottom):
    path = _annulus_step(tmp_path / "shifted.step", bottom=bottom)
    x, y, z = bottom
    measured = import_step(str(path))
    assert measured.volume == pytest.approx(math.pi * (36.0 - 4.0) * 7.0)
    bb = measured.bounding_box()
    assert (bb.min.X, bb.min.Y, bb.min.Z) == pytest.approx((x - 6.0, y - 6.0, z))
    assert (bb.max.X, bb.max.Y, bb.max.Z) == pytest.approx((x + 6.0, y + 6.0, z + 7.0))

    # Auto-selected extraction is a bug when two kernels are installed. Even
    # on a one-kernel CI machine ensure the explicit backend is always used.
    def no_backend_auto_selection():
        pytest.fail("recognizer ignored the explicitly supplied backend")

    monkeypatch.setattr(geometry_selector, "get_live_backend", no_backend_auto_selection)
    result = recognize_step_part(Build123dOCPBackend(), path)
    assert result.status == "VERIFIED_EXACT"
    assert result.part_family == "coaxial_spacer"
    spec = result.reconstructed_spec
    assert spec is not None
    assert spec["outer_radius_mm"] == pytest.approx(6.0)
    assert spec["inner_radius_mm"] == pytest.approx(2.0)
    assert spec["length_mm"] == pytest.approx(7.0)
    assert spec["center_xy_mm"] == pytest.approx([x, y])
    assert spec["z_min_mm"] == pytest.approx(z)
    assert result.residuals is not None
    assert result.residuals.vol_symdiff_mm3 == pytest.approx(0.0, abs=1e-4)
    assert result.residuals.iou_3d == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("tilt_deg,blind,reason", [
    (0.1, False, "UNSUPPORTED_SPACER_AXIS"),
    (0.0, True, "UNSUPPORTED_SPACER_TOPOLOGY"),
])
def test_unsupported_spacer_has_no_editable_spec(tmp_path, tilt_deg, blind, reason):
    path = _annulus_step(tmp_path / "unsupported.step", tilt_deg=tilt_deg, blind=blind)
    result = recognize_step_part(Build123dOCPBackend(), path)
    assert result.status == "PARTIAL_UNSUPPORTED"
    assert result.part_family is None
    assert result.reconstructed_spec is None
    assert result.residuals is None
    assert reason in (result.rejection_reason or "")
