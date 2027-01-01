# CX-INTEGRATION-V1 Migration & Compatibility Guide

## Zero-Regression Compatibility with `origin/main` (`df259c6`)
1. **No Existing Files Modified**: All new capabilities live in `cx_integration/`, `scripts/verify_cx_integration.py`, `tests/test_cx_integration_all.py`, and `docs/cx_integration/`.
2. **Legacy 220-Tube 2-Pass Preserved**: `specs/assemblies/kerosene_cooler.yaml` and `experiments/bem_four_pass/candidate.yaml` remain completely untouched; `cx_integration` reads them directly for Benchmark C, CASE 01, and CASE 04.
3. **Kernel Runtime Boundary**:
   - **FreeCAD 0.20.2 / OpenCASCADE (`freecad_occt`)**: Fully verified live (`CAD_RUNTIME_TESTED`) for all 10 modules, STEP/STL/DXF I/O, Boolean symmetric difference, and Benchmarks A/B/C.
   - **`build123d` / `OCP` Adapter**: Not installed in the current Linux sandbox (`PENDING_RUNTIME`). Existing repo `tests/test_step_*.py` tests that import `build123d` remain intact for execution in external `build123d`-enabled environments (e.g., Codex/AGY review runner).

## Running Verification
```bash
# 1. Unified CX-INTEGRATION-V1 CLI verifier
python3 scripts/verify_cx_integration.py --output-json verify_report.json

# 2. Full CX-INTEGRATION-V1 pytest suite
python3 -m pytest tests/test_cx_integration_all.py -v

# 3. Existing non-build123d baseline tests (zero-regression check)
python3 -m pytest tests/test_bem_four_pass.py -k "not round_trip" -v
```
