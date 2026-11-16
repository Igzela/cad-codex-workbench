# Architecture

The full pipeline is:

requirement -> structured YAML spec -> generator -> CAD output -> validator -> repair loop.

## Requirement

A requirement file names one existing family and the construction fields that family already accepts. `python scripts/run_requirement.py <requirement>` compiles that file into the YAML spec, then calls `run_loop` in `scripts/run_loop.py`. An unknown family, a missing field, or an extra field is rejected before a generator runs. The compiler does not invent dimensions.

## Structured YAML Spec

The YAML spec is the source of truth for dimensions and feature intent. It should include units, part identity, key dimensions, construction parameters, and expected features.

## Generator

The generator is executable code. For DXF it is Python with `ezdxf`; for SolidWorks it is VBA or C#/.NET; for STEP it can be CadQuery or build123d. The generator should be deterministic and should write outputs to `outputs/`.

## CAD Output

The output can be DXF, STEP, SolidWorks documents, or intermediate artifacts. A generated file alone is not proof of correctness.

## Validator

The validator checks file existence, parseability, expected entities, dimensions, topology, or other properties appropriate to the output. Validators should return actionable failures.

## Repair Loop

Codex should use validator failures to make targeted changes. The loop is:

1. Run generator.
2. Run validator.
3. Read the repair note with `python scripts/next_edit.py outputs/<spec>-repair.md`.
4. Fix the spec or generator. The command does not edit either one.
5. Run `python scripts/run_requirement.py` or `python scripts/run_loop.py` again. That run clears the failure.
