"""Opt-in real COM integration; no fake API substitutes the Windows run."""

import os
from pathlib import Path
import subprocess

import pytest


def test_real_solidworks_2024_two_parameter_sets():
    config = os.environ.get("CAD_SW_CONFIG")
    if os.name != "nt" or not config:
        pytest.skip(
            "Real Windows + SolidWorks 2024 unavailable; set CAD_SW_CONFIG on the installed desktop"
        )
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            "solidworks/accept.ps1",
            "-Config",
            config,
        ],
        cwd=root,
        timeout=3600,
    )
    assert result.returncode == 0
