from pathlib import Path

import pytest
import yaml

from cadquery.scripts.industrial_features import build, generate
from validators.industrial_features import inspect
from validators.common.spec_loader import load_spec

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "specs/examples/housing_v1.yaml"
FEATURES = ROOT / "examples/enclosure/features.yaml"


def test_readback_and_wrong_position(tmp_path):
    path = tmp_path / "test.step"
    report = generate(BASE, FEATURES, path)
    assert not report["issues"] and not report["ip_verified"]
    with pytest.raises(FileExistsError):
        generate(BASE, FEATURES, path)
    options = yaml.safe_load(FEATURES.read_text())
    options["panel_cutout"]["center_x"] -= 30
    wrong = inspect(load_spec(BASE), options, path)
    assert "panel" in wrong["issues"] and "volume" not in wrong["issues"]


@pytest.mark.parametrize("feature, key, value", [
    ("gasket_groove", "width", 3),
    ("heatsink_fins", "pitch", 1),
    ("heatsink_fins", "count", 1.5),
    ("heatsink_fins", "count", 99),
    ("panel_cutout", "width", 200),
    ("terminal_cover", "overhang", 90),
    ("wall_mount_brackets", "bore", 14),
    ("wall_mount_brackets", "span", float("nan")),
])
def test_rejected_features(feature, key, value):
    options = yaml.safe_load(FEATURES.read_text())
    options[feature][key] = value
    with pytest.raises(ValueError):
        build(load_spec(BASE), options)
