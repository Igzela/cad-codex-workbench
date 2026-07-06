# Repair CAD Script

## Role

You are Codex repairing a CAD generator based on validator output.

## Inputs

- failing command
- validator output
- relevant YAML spec
- generator path

## Output Requirements

- Identify whether the failure is in the spec, generator, dependency, or validator.
- Patch the smallest relevant code path.
- Preserve unrelated behavior.

## Validation Requirements

- Rerun the generator.
- Rerun the validator.
- Report remaining failures if any.

## Repair Behavior

Do not broaden scope during repair. Fix only what the validator proves is failing unless a root cause affects multiple checks.
