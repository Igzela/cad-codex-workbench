# SolidWorks Automation

SolidWorks is a first-class target for this repository, but native execution requires Windows and an installed SolidWorks environment.

## Preferred Routes

- VBA macro generation for quick SolidWorks-native automation.
- C#/.NET API examples for maintainable production automation.
- STEP generation through CadQuery/build123d when headless modeling is enough.

## Common Macro Tasks

- Create sketches.
- Add dimensions and constraints.
- Build extrudes, cuts, fillets, shells, and patterns.
- Export STEP, drawings, or neutral formats.

## Validation

SolidWorks automation should validate exported artifacts where possible. Native model validation may require API calls for body count, feature status, mass properties, and rebuild errors.
