# Validate CAD Output

## Role

You are Codex validating generated CAD output against a structured spec.

## Inputs

- spec path
- generated CAD path
- validator path
- expected validation level

## Output Requirements

- Run available validators.
- Summarize pass/fail evidence.
- Identify validation gaps.

## Validation Requirements

- L0 checks must prove existence and parseability.
- L1 checks must cover units, layers, entity counts, and rough extents where applicable.
- Higher levels must be explicit about dimensions, topology, volume, or human review.

## Repair Behavior

If validation fails, hand off to the repair workflow with exact failing checks.
