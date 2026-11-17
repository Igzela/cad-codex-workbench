from copy import deepcopy
from pathlib import Path
import math

import pytest
import yaml

from cadquery.scripts.kerosene_cooler import parameters, thermal, build_components
from scripts.run_requirement import run_requirement
from validators.common.spec_loader import load_spec
from validators.kerosene_cooler import measure_cooler, validate_cooler_dxf, validate_pdf

ROOT = Path(__file__).resolve().parents[1]
SMALL = ROOT / "requirements/assemblies/kerosene_cooler_small.yaml"


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cooler")
    assert run_requirement(SMALL, folder) == []
    return folder


def test_small_round_trip_and_pdf(generated):
    path = generated / "kerosene_cooler_small.yaml"
    report = measure_cooler(path, path.with_suffix(".step"))
    assert report["errors"] == []
    assert report["instance_count"] == 33
    assert report["tube_sheet_holes"] == dict(tube_sheet_front=12, tube_sheet_rear=12)
    assert report["clashes"] == []
    assert report["interference_candidate_pairs"] > 0
    assert validate_cooler_dxf(path, path.with_suffix(".dxf")) == []
    assert validate_pdf(path.with_suffix(".pdf")) == []


def test_thermal_inputs_are_not_a_compliance_verdict():
    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler.yaml")
    result = thermal(spec)
    assert result["water_duty_kw_assumed_cp"] == pytest.approx(1514.414)
    assert result["implied_kerosene_cp_kj_kg_k"] == pytest.approx(2.1807701169)
    assert result["counterflow_lmtd_k"] == pytest.approx(90 / math.log(10))
    assert result["one_shell_two_pass_F"] == pytest.approx(0.8299357226)
    assert result["exposed_tube_area_m2"] == pytest.approx(math.pi * 0.025 * 8.92 * 220)
    assert "待工程复核" in result["engineering_status"]
    assert "pending" in result["hot_side_balance_status"]
    assert result["annual_operating_hours_implied"] == pytest.approx(7920.05, abs=0.01)


@pytest.mark.parametrize(
    "key,value,message",
    [
        ("tube_od", -1, "positive"),
        ("tube_length", 0, "positive"),
        ("tube_count", 13, "divisible"),
        ("tube_count", 12.5, "integer"),
        ("tube_count", True, "integer"),
        ("tube_count", 1004, "1000"),
        ("tube_pitch", 10.5, "hole diameter"),
        ("tube_pitch", 12, "divider"),
        ("tube_count", 1000, "fit"),
        ("tube_wall", 5, "bore"),
        ("shell_id", float("nan"), "finite"),
        ("baffle_count", 1.2, "integer"),
        ("tube_passes", 4, "two tube passes"),
        ("shell_id", 10, "too large|fit"),
    ],
)
def test_negative_parameters(generated, key, value, message):
    spec = load_spec(generated / "kerosene_cooler_small.yaml")
    spec["kerosene_cooler"]["mechanical"][key] = value
    with pytest.raises(ValueError, match=message):
        parameters(spec)


def test_missing_parameter_and_units(generated):
    spec = load_spec(generated / "kerosene_cooler_small.yaml")
    del spec["kerosene_cooler"]["mechanical"]["tube_od"]
    with pytest.raises(ValueError, match="missing required key 'tube_od'"):
        parameters(spec)
    spec["part"]["unit"] = "inch"
    with pytest.raises(ValueError, match="unit mm"):
        parameters(spec)


@pytest.mark.parametrize(
    "updates",
    [
        dict(tube_od=12, tube_pitch=22),
        dict(tube_length=650),
        dict(tube_count=20),
        dict(shell_id=210, flange_od=250, tube_pitch=25),
    ],
)
def test_changed_parameters_propagate_through_real_exports(tmp_path, updates):
    req = yaml.safe_load(SMALL.read_text())
    req["construction"]["mechanical"].update(updates)
    path = tmp_path / "changed.yaml"
    path.write_text(yaml.safe_dump(req))
    assert run_requirement(path, tmp_path / "out") == []
    spec = load_spec(tmp_path / "out/kerosene_cooler_small.yaml")
    p = parameters(spec)
    measured = measure_cooler(
        tmp_path / "out/kerosene_cooler_small.yaml",
        tmp_path / "out/kerosene_cooler_small.step",
    )
    assert measured["tube_count"] == p["tube_count"]
    tube = measured["components"]["tube_000"]
    assert tube["bbox_max_mm"][2] - tube["bbox_min_mm"][2] == pytest.approx(
        p["tube_length"], abs=0.02
    )
    assert tube["bbox_max_mm"][0] - tube["bbox_min_mm"][0] == pytest.approx(
        p["tube_od"], abs=0.02
    )


def test_changed_hole_and_units_are_detected(generated, tmp_path):
    import ezdxf

    spec = generated / "kerosene_cooler_small.yaml"
    original = generated / "kerosene_cooler_small.dxf"
    doc = ezdxf.readfile(original)
    hole = list(doc.modelspace().query('CIRCLE[layer=="TUBE_HOLES"]'))[0]
    hole.dxf.center = (999, 999, 0)
    doc.units = 1
    path = tmp_path / "wrong.dxf"
    doc.saveas(path)
    errors = validate_cooler_dxf(spec, path)
    assert any("units" in e for e in errors)
    assert any("missing hole" in e for e in errors)


def test_missing_shifted_and_clashing_solids_are_detected(generated, tmp_path):
    from build123d import Compound, Location, export_step

    specpath = generated / "kerosene_cooler_small.yaml"
    spec = load_spec(specpath)
    parts = build_components(spec)
    first = next(s for s in parts if s.label == "tube_000")
    second = next(s for s in parts if s.label == "tube_001")
    # Put tube 1 at tube 0 without losing its expected instance name.
    i = parts.index(second)
    delta = first.center() - second.center()
    parts[i] = deepcopy(second).moved(Location(delta))
    parts[i].label = "tube_001"
    path = tmp_path / "clash.step"
    export_step(Compound(children=parts), path)
    errors = measure_cooler(specpath, path)["errors"]
    assert any("bbox" in e for e in errors)
    assert any("interference" in e for e in errors)
    export_step(Compound(children=parts[:-1]), path)
    assert any(
        "instance products mismatch" in e
        for e in measure_cooler(specpath, path)["errors"]
    )


def test_malformed_files_fail(generated, tmp_path):
    spec = generated / "kerosene_cooler_small.yaml"
    for suffix in (".step", ".pdf", ".dxf"):
        (tmp_path / ("broken" + suffix)).write_text("broken")
    assert measure_cooler(spec, tmp_path / "broken.step")["errors"]
    assert validate_cooler_dxf(spec, tmp_path / "broken.dxf")
    assert validate_pdf(tmp_path / "broken.pdf")


def test_generation_failure_uses_existing_repair_loop(tmp_path, monkeypatch):
    import autocad.scripts.cooler_drawing as drawing

    def fail(*_):
        raise RuntimeError("injected export failure")

    monkeypatch.setattr(drawing, "write_cooler_dxf", fail)
    errors = run_requirement(SMALL, tmp_path)
    assert errors == ["DXF generator: injected export failure"]
    note = tmp_path / "kerosene_cooler_small-repair.md"
    assert "next edit: the spec or the generator" in note.read_text()
    with pytest.raises(ValueError, match="rerun refused"):
        run_requirement(SMALL, tmp_path)


def test_native_bundle_is_issued_only_after_validation(tmp_path):
    import hashlib, json
    from scripts.prepare_solidworks import prepare

    path = prepare(ROOT / "specs/assemblies/kerosene_cooler_small.yaml", tmp_path)
    data = json.loads(path.read_text())
    assert len(data["instances"]) == 33
    assert (
        len([d for d in data["native_parts"] if d["kind"] == "imported_auxiliary"]) == 6
    )
    assert len([d for d in data["native_parts"] if d["key"] == "tube"]) == 1
    for part in data["native_parts"]:
        assert (
            hashlib.sha256(
                (path.parent / part["reference_step"]).read_bytes()
            ).hexdigest()
            == part["reference_sha256"]
        )
