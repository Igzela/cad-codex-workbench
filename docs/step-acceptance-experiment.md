# Paired agent experiment for STEP acceptance

The local non-interactive Codex CLI returned HTTP 401 during the model-access
probe on 2026-11-26. No agent trials ran. The geometry tests and two-backend
replays verify measurement behavior and provide fixtures for the experiment.

## Trial setup

- Use the clevis and relieved sensor block as two tasks. Write each prompt from
  the [contract reference](independent-step-acceptance.md) and the two example
  contracts. Supply the same dimensions, tolerances and datum definitions in
  both arms. Include the clevis construction and the block's relief dimensions.
  Use fresh workspaces that omit the example generators and one fixed,
  explicitly versioned model, effort setting, build123d version and Python
  environment. Run at least three repetitions per task and randomize the arm
  order within each pair.
- Ask the agent to save its first exported STEP at a fixed path before any
  repair, then preserve each subsequent export and its final verdict. Apply the
  same wall-clock, tool, turn and token budgets. Give both arms the same CAD
  API, Python and documentation access.
- Baseline uses normal build123d self-checks and may re-import its own STEP.
  Experimental additionally receives the reviewed contract and access to
  `verify_step.py` for structured feedback. Keep the grader's copy of the
  contract and reference fixtures outside both editable workspaces.
- Grade first and final artifacts for both arms with the same pinned verifier
  and reviewed contract. A missing, malformed, unsupported or inconclusive
  required result does not count as a pass. Before the trials, calibrate the
  grader with the checked-in nominal and seeded-defect cases. Have a reviewer
  resolve questionable grading evidence against the original design intent.
- Consider a separate seeded-repair task using the same starting generator
  with one known defect in both arms. The position-only variant isolates
  feature localization from total volume. Count discoveries against its
  known defect and verify that initially passing features remain correct.

### Geometry supplied to both arms

- **Clevis.** World-frame base `[0, 0, 0]` to `[60, 36, 8]` mm. Ears occupy
  x = 10…50, z = 8…30 and y = 0…8 or 28…36 mm. A Ø10 pin passage along Y
  is centered at x = 30, z = 20 mm through both ears. A Ø6 base mounting
  bore along Z is centered at x = 5, y = 18 mm.
- **Sensor block.** World-frame body `[0, 0, 0]` to `[44, 30, 20]` mm
  with relief from `[0, 22, 12]` to `[10, 30, 20]` mm. The front
  Ø7 flat-bottom socket runs along +Y from y = 0 to y = 12 mm, centered
  at x = 20, z = 10 mm. The Ø5 fixture bore runs along Z at x = 34,
  y = 19 mm. A reviewer can separately audit the socket depth if that
  constraint is included, since the v1 contract grades kind and diameter.

## Record per trial

Store the task and arm, repetition, model version, elapsed wall time, first and
last report, repair count, verdict, per-attempt tool output, and provider usage
if available. Save raw artifacts and the contract hash. Report the counts
and denominators behind these metrics.

| Metric | Computation |
| --- | --- |
| Final and first-export pass rates | Grader passes divided by all assigned trials, with infrastructure failures also reported separately. |
| Repairs | Count new candidate exports after the first snapshot. |
| Defect discovery | Seeded defects explicitly identified divided by all seeded defects. |
| False acceptance | Agent-declared passes whose final artifact fails independent grading, divided by agent-declared passes. Also record false passes from the grader against calibrated fixtures. |
| Time and tokens | Report elapsed time and provider-recorded input/output tokens per trial. Mark absent usage as unavailable. |
| Unintended changes | Record checks that pass on the first snapshot and fail after repair. Use STEP boolean comparison in the unchanged regions when a reviewed region mask is available. |

Report paired results by task and overall counts. Two tasks can reveal
failure modes and instrument the workflow. Broader conclusions need more
tasks and repetitions.

## Grade saved pairs

Record the reviewed contract SHA-256 before assigning the task. Keep one
copy of the contract outside both editable workspaces. List the planned
artifact paths from the first attempt to the final attempt for each arm.
Retain a path if an expected export is missing. Use one distinct path for
each saved snapshot. The grader rechecks the contract digest for every
measurement.

```bash
python scripts/grade_step_pair.py reviewed/clevis.yaml \
  --contract-sha256 "$REVIEWED_CLEVIS_SHA256" --pair-id clevis-r1 \
  --baseline trials/clevis-r1/baseline/first.step trials/clevis-r1/baseline/final.step \
  --assisted trials/clevis-r1/assisted/first.step trials/clevis-r1/assisted/final.step \
  --baseline-declaration PASS > clevis-r1.json
```

Supply a declaration only when the Agent actually made one. `GRADED`
indicates that both assigned arms were evaluated. Individual attempt
status determines pass counts. An absent or corrupt candidate stays in
its arm as `EXECUTION_ERROR` with untested required checks. The report
records exports saved after the first attempt and any initially passing
required checks that later become nonpassing, including their final
status. Separate measured failures from unavailable evidence when
computing collateral changes or reviewing false acceptance.

Replay `python -m pytest -q tests/test_step_trial_grading.py` to calibrate
the grader. The local calibration uses generated nominal and displaced
hole STEP files plus missing and corrupt control artifacts. Agent
decisions, time, provider token usage and independently adjudicated
defect discoveries are recorded by the trial operator.

Each arm also reports `measured_regressions` in chronological order.
An event records a required check, its last passing attempt (`passed_at`)
and the first subsequent measured failure (`failed_at`). Numbers start at
one. A continued failure counts once until a new pass. Missing exports
and unresolved measurements remain in the attempt history. They neither
count as failures here nor reset the last observed pass. The two indices
bound the change, which may have occurred during an unmeasured attempt.
Events remain visible after recovery. Inspect the affected geometry before
attributing a change to an unintended edit.
