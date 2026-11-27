# Independent STEP acceptance results

Measured on headless Linux with Python 3.12.14. The Workbench environment
used build123d 0.13.0 and OCP 8.0.1.1.0. CadQuery 2.7.0 ran separately with
OCP 7.8.1.1.post1. Both authoring backends use OpenCascade. Each example
was exported by both backends and graded using the same contract for that
part. The JSON evidence lists input hashes, CLI exit codes and per-check
statuses. Follow the reproduction commands to regenerate the STEP files.
[Machine evidence](acceptance-evidence/independent-step.json) ·
[Reproduction](independent-step-acceptance.md)

| Part | build123d | CadQuery | Cross-backend symmetric difference |
| --- | --- | --- | --- |
| Clevis | 7/7 checks passed | 7/7 checks passed | 5.09 × 10⁻¹¹ mm³ |
| Relieved sensor block | 6/6 checks passed | 6/6 checks passed | 0 mm³ |

All four STEP files passed the required solid integrity gate.
The clevis checks measured two Ø10 pin bores along Y and a Ø6 mounting
bore along Z. Both sensor block exports measured a Ø7 flat-bottom blind
socket, with a measured cylinder length of 12 mm, and a separate Ø5
through bore.

## Negative and inconclusive cases

| Input | Key check | Overall |
| --- | --- | --- |
| Ø5 instead of Ø6 mounting bore | `FAIL`, −1 mm diameter deviation with 0.05 mm tolerance | `FAIL` |
| Mounting bore center at Y19 instead of Y18 | `FAIL`, +1 mm Y deviation with 0.05 mm tolerance. Volume passed. | `FAIL` |
| Base 61 instead of 60 mm wide | `FAIL`, +1 mm maximum X deviation | `FAIL` |
| Mounting bore omitted | `FAIL`, no bore in the search region | `FAIL` |
| Two possible mounting bores | `UNKNOWN`, two candidates | `FAIL` with full contract, `UNKNOWN` with only the required bore check |
| Chamfer at mounting bore mouth | `UNKNOWN`, unresolved bore topology | `FAIL` with full contract, `UNKNOWN` with only the required bore check |
| Required yield-strength check | `UNSUPPORTED` | `UNSUPPORTED` |
| Truncated STEP | All checks `NOT_TESTED` | `EXECUTION_ERROR` |

The existing STEP comparator found 95.553685 mm³ of symmetric difference in
the equal-volume hole-position case. The reports identified passing
constraints alongside failures. Focused pytest also covered a counterbore,
convex cylinder, enclosed void, oblique mouth, blind/through mismatch,
rotated and tilted axis cases, inch conversion, multi-solid input,
surface-only STEP, duplicate YAML keys, and invalid STEP references.
`python -m pytest -q tests/test_step_acceptance.py` ran **30 passed**.
[Tests](../tests/test_step_acceptance.py)

## Existing workflows

The isolated `main` comparison run was **14/14 requirements passed** and
**190 pytest passed, 1 skipped**. The structured pipeline fingerprint is
`8eb41c0e99da7520318fcfb290c38ad1ed9974ae8d9e077bf7322a3dd5b1f319`
on both branches. The updated branch successfully packaged the baseline
cooler outputs directly from their existing receipts using
`python scripts/package_cooler.py <baseline-output> <package-output>`.
The updated branch ran all 14 requirements successfully again. Full
`python -m pytest -q` reported **220 passed, 1 skipped**.
The existing comparator checked all 13 legacy STEP outputs and their 316
solids against the isolated baseline. All comparisons passed, with a
maximum symmetric difference of 3.73 × 10⁻⁹ mm³. The prior
Windows/SolidWorks execution skip still applies on Linux.

## Open evidence

The two authoring backends and the seeded geometry cases establish the
behavior of the verifier on these fixtures. FreeCAD and native SolidWorks
exports were not exercised with the new contract. The local paired-agent
experiment stopped at the Codex CLI authentication probe. This run has no
agent pass-rate, repair, timing or token observations.
[Paired experiment](step-acceptance-experiment.md)
