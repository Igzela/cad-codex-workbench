# Architecture

The full pipeline is:

natural language requirement -> structured YAML spec -> generator -> CAD output -> validator -> repair loop.

## Natural Language Requirement

The user describes the part, assembly, drawing, or automation task. Codex should convert ambiguous requirements into explicit dimensions, units, features, and validation expectations before generating CAD code.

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
3. Read failures.
4. Fix the spec or generator.
5. Repeat until validation passes or a higher-level design issue is found.
