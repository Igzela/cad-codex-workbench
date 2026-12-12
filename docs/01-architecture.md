# Architecture

The structured part-family pipeline is

requirement -> structured YAML spec -> generator -> CAD output -> validator -> repair loop.

## Independent STEP acceptance

```mermaid
flowchart LR
  intent["Engineering requirements"] --> contract["Reviewed YAML acceptance contract"]
  intent --> agent["Agent and CAD authoring tool"]
  agent --> step["Exported STEP"]
  contract --> verify["verify_step.py"]
  step --> verify
  verify --> report["Measurements and status per check"]
  report --> agent
  report --> review["Human acceptance review"]
```

`scripts/verify_step.py` accepts a contract and a STEP file. The contract parser
has no CAD dependency. The verifier transfers the supplied STEP bytes with
OCCT, normalizes lengths to millimetres, checks B-rep integrity, then runs the
declared checks against imported geometry. Existing vector helpers support bore
axis calculations. No part registry, construction spec, or generator runs in
this path. The report identifies both exact inputs by SHA-256 and records the
measurement engine versions. The implementation lives in `step_acceptance/`.
Its modules are outside the structured pipeline's source fingerprint, so
changes to the independent verifier preserve the provenance of existing
family runs.

Checks run independently where geometry permits. Artifact integrity and every
required check must pass. Unsupported geometry, ambiguous features and
execution failures remain visible in the per-check evidence. The feedback index
points to checks that passed and those that need attention.

The neutral interface is the STEP file in its authored world frame. OCP is the
measurement implementation. Assembly interference, drawings and native-file
checks remain in their existing workflows. See the
[contract reference](independent-step-acceptance.md) and
[upstream research](step-acceptance-research.md).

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
