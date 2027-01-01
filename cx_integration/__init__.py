"""CX-INTEGRATION-V1 unified parametric CAD & verification subsystem."""

from .core import (
    CheckStatus,
    Frame3D,
    FreeCADOCCTBackend,
    GeometryMetrics,
    MM_UNIT,
    MaturityStage,
    ParameterProvenance,
    canonical_float,
    canonical_json,
    detect_kernels,
    get_live_backend,
    sha256_canonical,
    sha256_file,
)

__all__ = [
    "CheckStatus",
    "Frame3D",
    "FreeCADOCCTBackend",
    "GeometryMetrics",
    "MM_UNIT",
    "MaturityStage",
    "ParameterProvenance",
    "canonical_float",
    "canonical_json",
    "detect_kernels",
    "get_live_backend",
    "sha256_canonical",
    "sha256_file",
]
