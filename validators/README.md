# Validators

Validators turn CAD output into actionable evidence. They should fail loudly with clear messages and map failures back to the spec or generator when possible.

Current helpers:

- `common/spec_loader.py` loads YAML specs, enforces `mm`, and rejects an unknown `part.family` before a kernel call. The error names that family.
- `step/check_step.py` checks an enclosure STEP file against its spec, including the front and back faces at the wall thickness. Failures name the feature, the expected value, and the measured value. The same entry point dispatches `circular_plate`, `rectangular_plate`, `coaxial_shaft`, `inside_corner_bracket`, and an assembly. A rectangular plate with thickness must also match each hole cylinder and the four corner fillets. An assembly is measured by `assembly_checks.py` (poses, named frames, overlap, instance count, fastener stack). The DN 50 closure also runs `flange_joint.py`.
- `step/check_stl.py` rejects an STL vertex that lies outside the re-imported STEP box by more than four times the STL linear tolerance. It does not repair the mesh or compare mesh volume.
- The enclosure DXF checker and the family checkers print the checks that ran, the tolerance, and the spec path. A pass is a geometry match, not a production release. The enclosure report also lists self-intersection as not run.

`python scripts/run_requirement.py <requirement>` compiles a requirement into a spec, then calls `run_loop` in `scripts/run_loop.py`. An unknown family, a missing field, or an extra field is rejected before a generator runs. `python scripts/run_loop.py <spec>` runs the matching generator, then the matching validator. `python scripts/next_edit.py <repair-note>` reads a failed run's note and prints the spec path, the failed checks, and the allowed next edit. `python validators/step/check_step.py` still checks a STEP file that already exists.

Validation levels are documented in `docs/04-validation-strategy.md`.
