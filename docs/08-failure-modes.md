# Failure Modes

Common CAD automation failures:

- mm/inch mismatch.
- Wrong coordinate origin.
- Unclosed sketch.
- SolidWorks COM selection failure.
- Invalid boolean operation.
- Exported file exists but geometry is wrong.
- Validator too weak.
- Layer names do not match downstream conventions.
- Hole features created at the wrong radius or diameter.
- File is generated in the wrong directory.
- Repair changes the wrong source because the spec was not inspected.

## Response Pattern

When a failure appears, reproduce it, identify the validator level that caught it or missed it, make a targeted repair, and rerun the generator plus validator.
