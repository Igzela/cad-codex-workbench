import math
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from cadquery.scripts.kerosene_cooler import build_components, parameters, thermal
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
    assert report["header_flow_regions"]["front_count"] == 2
    assert report["header_flow_regions"]["rear_count"] == 1
    assert report["header_flow_regions"]["front_ports_separated"]
    assert report["header_flow_regions"]["rear_ports_connected"]
    assert report["interference_candidate_pairs"] > 0
    assert validate_cooler_dxf(path, path.with_suffix(".dxf")) == []
    assert validate_pdf(path.with_suffix(".pdf")) == []


def test_thermal_inputs_are_not_a_compliance_verdict():
    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler.yaml")
    result = thermal(spec)
    assert result["water_duty_kw_assumed_cp"] == pytest.approx(1510.791, abs=0.05)
    assert result["hot_duty_kw_supplied_cp"] == pytest.approx(1541.6568, abs=0.05)
    assert result["relative_heat_imbalance"] == pytest.approx(0.02043, abs=0.001)
    assert result["counterflow_lmtd_k"] == pytest.approx(90 / math.log(10))
    assert result["one_shell_two_pass_F"] == pytest.approx(0.8299357226)
    assert result["exposed_tube_area_m2"] == pytest.approx(math.pi * 0.025 * 4.40 * 392)
    assert "待工程复核" in result["engineering_status"]
    assert "calculated from supplied cp" in result["hot_side_balance_status"]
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
        ("tube_passes", 3, "2 or 4"),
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
    import hashlib
    import json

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


def test_r_equal_one_and_zero_celsius_are_supported():
    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler_small.yaml")
    t = spec["kerosene_cooler"]["process"]
    t.update(kerosene_in_c=100, kerosene_out_c=80, water_in_c=0, water_out_c=20)
    exact = thermal(spec)
    assert exact["counterflow_lmtd_k"] == pytest.approx(80)
    assert exact["one_shell_two_pass_F"] is not None
    t["kerosene_out_c"] += 0.0002
    assert thermal(spec)["one_shell_two_pass_F"] == pytest.approx(
        exact["one_shell_two_pass_F"], abs=1e-6
    )


def test_supplied_hot_cp_reports_independent_imbalance_without_approval():
    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler_small.yaml")
    process = spec["kerosene_cooler"]["process"]
    process["kerosene_cp_kj_kg_k"] = 2
    with pytest.raises(ValueError, match="kerosene_cp_source"):
        thermal(spec)
    process["kerosene_cp_source"] = (
        "deliberately assumed value for unit test, not a validated property"
    )
    result = thermal(spec)
    assert result["hot_duty_kw_supplied_cp"] == pytest.approx(1388.88)
    assert result["relative_heat_imbalance"] < 0
    assert all(r["status"] != "PASS" for r in result["engineering_reviews"])


def test_real_sections_and_bom_are_measured_against_step(generated, tmp_path):
    import json
    import shutil

    import ezdxf

    spec = generated / "kerosene_cooler_small.yaml"
    data = json.loads(spec.with_suffix(".drawing.json").read_text())
    assert len(data["views"]) == 21
    assert {
        "tube_id",
        "nozzle_id",
        "nozzle_length",
        "flange_thickness",
        "support_width",
        "baffle_thickness",
        "cover_thickness",
    }.issubset({d["field"] for d in data["dimensions"]})
    assert sum(row["quantity"] for row in data["bom"]) == 33
    assert next(r for r in data["bom"] if r["key"] == "shell")["quantity"] == 1
    assert next(r for r in data["bom"] if r["key"] == "oil_port")["quantity"] == 2
    for source in generated.glob("kerosene_cooler_small.*"):
        if source.suffix != ".yaml":
            shutil.copy2(source, tmp_path / source.name)
    dxf = tmp_path / "kerosene_cooler_small.dxf"
    doc = ezdxf.readfile(dxf)
    section = doc.layouts.get("01-assembly")
    section.delete_entity(
        next(e for e in section.query("HATCH") if e.has_xdata("CAD_WORKBENCH"))
    )
    dim = next(iter(section.query("DIMENSION")))
    dim.dxf.text = "9999"
    doc.saveas(dxf)
    errors = validate_cooler_dxf(spec, dxf)
    assert any("section" in e for e in errors)
    assert any("text overrides" in e for e in errors)


def test_bolt_circle_shared_by_sheets_and_all_flanges(tmp_path):
    req = yaml.safe_load(SMALL.read_text())
    req["construction"]["mechanical"].update(
        flange_bolt_count=12, flange_bolt_circle=204, flange_bolt_hole=6
    )
    path = tmp_path / "bolt-spec.yaml"
    path.write_text(yaml.safe_dump(req))
    assert run_requirement(path, tmp_path / "out") == []
    spec = tmp_path / "out/kerosene_cooler_small.yaml"
    report = measure_cooler(spec, spec.with_suffix(".step"))
    assert report["model_version"] == "kerosene-cooler-v2"
    assert len(report["flange_bolt_holes"]) == 6
    assert set(report["flange_bolt_holes"].values()) == {12}


@pytest.mark.parametrize(
    "updates",
    [
        dict(flange_bolt_count=12),
        dict(flange_bolt_count=12.5, flange_bolt_circle=204, flange_bolt_hole=6),
        dict(flange_bolt_count=12, flange_bolt_circle=188, flange_bolt_hole=6),
        dict(flange_bolt_count=100, flange_bolt_circle=204, flange_bolt_hole=10),
    ],
)
def test_invalid_bolt_layout_is_rejected_before_kernel(updates):
    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler_small.yaml")
    spec["kerosene_cooler"]["mechanical"].update(updates)
    with pytest.raises(ValueError):
        parameters(spec)


def test_chord_ended_divider_fluid_pockets_are_detected():
    from build123d import Plane, Solid

    from validators.kerosene_cooler import header_flow_regions

    spec = load_spec(ROOT / "specs/assemblies/kerosene_cooler_small.yaml")
    p = parameters(spec)
    parts = build_components(spec)
    ri = p["shell_id"] / 2
    thick = p["divider_thickness"]
    length = p["channel_length"]
    width = 2 * math.sqrt(ri * ri - (thick / 2) ** 2)
    old = Solid.make_box(
        width, thick, length, Plane(origin=(-width / 2, -thick / 2, -length))
    )
    old.label = "pass_divider"
    parts = [old if part.label == "pass_divider" else part for part in parts]
    assert header_flow_regions(parts, p)["front_count"] == 4


def test_package_real_validated_cad_without_claiming_native_execution(
    generated, tmp_path
):
    import json
    import zipfile

    from scripts.package_cooler import package

    archive = package(generated, tmp_path / "package", names=("kerosene_cooler_small",))
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.testzip() is None
        assert any(n.endswith(".step") for n in zipped.namelist())
        assert not any(
            n.lower().endswith((".sldprt", ".sldasm", ".slddrw"))
            for n in zipped.namelist()
        )
    assert (
        "no engineering release"
        in json.loads((archive.parent / "manifest.json").read_text())["scope"]
    )
    with pytest.raises(ValueError, match="already exists"):
        package(generated, archive.parent, names=("kerosene_cooler_small",))


def test_package_refuses_changed_artifact_after_validation(generated, tmp_path):
    import shutil

    from scripts.package_cooler import package

    source = tmp_path / "changed"
    shutil.copytree(generated, source)
    with (source / "kerosene_cooler_small.holes.csv").open("a") as handle:
        handle.write("bad row\n")
    with pytest.raises(ValueError, match="artifact SHA mismatch"):
        package(source, tmp_path / "package", names=("kerosene_cooler_small",))
    assert not (tmp_path / "package").exists()


@pytest.mark.parametrize("change, message", [
    ("remove", "required dimension(s) for nozzle_id"),
    ("move", "nozzle_id: dimension is outside the declared sheet or layer"),
    ("duplicate", "duplicate dimension handle"),
    ("nonfinite", "nozzle_id dimension: measured nan"),
])
def test_drawing_requires_actual_dimensions_on_their_sheets(generated, tmp_path, change, message):
    import json
    import shutil

    import ezdxf

    spec = generated / "kerosene_cooler_small.yaml"
    for source in generated.glob("kerosene_cooler_small.*"):
        if source.suffix != ".yaml":
            shutil.copy2(source, tmp_path / source.name)
    dxf = tmp_path / "kerosene_cooler_small.dxf"
    evidence_path = dxf.with_suffix(".drawing.json")
    evidence = json.loads(evidence_path.read_text())
    dim = next(row for row in evidence["dimensions"] if row["field"] == "nozzle_id")
    doc = ezdxf.readfile(dxf)
    entity = doc.entitydb[dim["handle"]]
    if change == "remove":
        entity.get_layout().delete_entity(entity)
        evidence["dimensions"].remove(dim)
    elif change == "move":
        entity.get_layout().move_to_layout(entity, doc.layouts.get("02-bundle"))
    elif change == "duplicate":
        evidence["dimensions"].append(dim.copy())
    else:
        point = entity.dxf.defpoint2
        entity.dxf.defpoint2 = (math.nan, point.y, point.z)
    doc.saveas(dxf)
    evidence_path.write_text(json.dumps(evidence))
    errors = validate_cooler_dxf(spec, dxf)
    assert any(message in error for error in errors), errors


def test_section_area_alone_cannot_hide_a_moved_hatch(generated, tmp_path):
    import shutil

    import ezdxf

    spec = generated / "kerosene_cooler_small.yaml"
    for source in generated.glob("kerosene_cooler_small.*"):
        if source.suffix != ".yaml":
            shutil.copy2(source, tmp_path / source.name)
    dxf = tmp_path / "kerosene_cooler_small.dxf"
    doc = ezdxf.readfile(dxf)
    section = doc.layouts.get("01-assembly")
    hatch = next(entity for entity in section.query("HATCH") if entity.has_xdata("CAD_WORKBENCH"))
    hatch.translate(18, 7, 0)
    doc.saveas(dxf)
    errors = validate_cooler_dxf(spec, dxf)
    assert any("section hatch placement" in error for error in errors), errors
    assert all("section area" not in error for error in errors), errors


@pytest.mark.parametrize("change, message", [
    ("remove", "expected two DXF circle contours"),
    ("shift", "inner contour offset x"),
    ("resize", "inner radius"),
])
def test_tube_end_round_contours_match_the_step_projection(generated, tmp_path, change, message):
    import shutil

    import ezdxf

    spec = generated / "kerosene_cooler_small.yaml"
    for source in generated.glob("kerosene_cooler_small.*"):
        if source.suffix != ".yaml":
            shutil.copy2(source, tmp_path / source.name)
    dxf = tmp_path / "kerosene_cooler_small.dxf"
    doc = ezdxf.readfile(dxf)
    bundle = doc.layouts.get("02-bundle")
    inner = min(bundle.query('CIRCLE[layer=="TUBE_END_VISIBLE"]'), key=lambda entity: entity.dxf.radius)
    if change == "remove":
        bundle.delete_entity(inner)
    elif change == "shift":
        inner.translate(3, 0, 0)
    else:
        inner.dxf.radius -= 1
    doc.saveas(dxf)
    errors = validate_cooler_dxf(spec, dxf)
    assert any(message in error for error in errors), errors
    assert all("TUBE_END paper extent" not in error for error in errors), errors


@pytest.mark.parametrize("operators", [
    b"q\nQ\n",
    b"0 0 m\n20 20 l\nn\nS\n",
    b"0 0 m\nS\n20 20 l\nS\n",
])
def test_pdf_with_only_padded_nonmarking_content_fails(tmp_path, operators):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    writer = PdfWriter()
    for _ in range(3):
        page = writer.add_blank_page(width=1189 * 72 / 25.4, height=841 * 72 / 25.4)
        contents = DecodedStreamObject()
        contents.set_data(operators * 400)
        page[NameObject("/Contents")] = writer._add_object(contents)
    path = tmp_path / "blank.pdf"
    with path.open("wb") as output:
        writer.write(output)
    errors = validate_pdf(path)
    assert errors == [f"PDF page {index} has no marking instructions" for index in (1, 2, 3)]


@pytest.mark.parametrize("field, value", [("/UserUnit", 2), ("/Rotate", 90)])
def test_pdf_grades_effective_paper_dimensions(generated, tmp_path, field, value):
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, NumberObject

    writer = PdfWriter(clone_from=generated / "kerosene_cooler_small.pdf")
    writer.pages[0][NameObject(field)] = NumberObject(value)
    path = tmp_path / "altered.pdf"
    with path.open("wb") as output:
        writer.write(output)
    errors = validate_pdf(path)
    assert any("PDF page 1 width mm" in issue for issue in errors)
    assert any("PDF page 1 height mm" in issue for issue in errors)


@pytest.mark.parametrize("crop, expected_dimensions", [
    ((400, 200, 0, 0), {"width", "height"}),
    ((400, 0, 400, 0), {"width"}),
    ((-400, -200, 400, 200), set()),
])
def test_pdf_grades_viewport_intersection_with_an_unchanged_media_box(generated, tmp_path, crop, expected_dimensions):
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject

    writer = PdfWriter(clone_from=generated / "kerosene_cooler_small.pdf")
    page = writer.pages[0]
    page.cropbox = RectangleObject(tuple(float(value) + offset for value, offset in zip(page.mediabox, crop)))
    path = tmp_path / "cropped.pdf"
    with path.open("wb") as output:
        writer.write(output)
    errors = validate_pdf(path)
    assert len(errors) == len(expected_dimensions), errors
    for dim in expected_dimensions:
        assert any(issue.startswith(f"PDF page 1 visible {dim} mm") for issue in errors), errors
