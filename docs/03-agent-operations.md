# Agent Operations

Codex should work in this repository as an engineering automation agent.

## Verify externally authored STEP

1. Agree on the world datum, required features and tolerances. Write the
   [acceptance contract](independent-step-acceptance.md) from those requirements
   and record its reviewed revision.
2. Use any suitable CAD authoring tool. Export the candidate as a fresh STEP
   under `outputs/` in the agreed coordinate frame. Keep the modeling program
   and the contract separate.
3. Run `python scripts/verify_step.py contract.yaml outputs/candidate.step > outputs/candidate.report.json`.
   Inspect `feedback.attention` and the corresponding check rows. Keep
   `feedback.passed` as a list of constraints to preserve during repair.
4. For a measured mismatch, use the reported datum, actual value and deviation
   to target the edit. For `UNKNOWN`, inspect the candidate evidence or ask
   for a clearer datum or an approved measurement method. For
   `UNSUPPORTED`, record the check for a separate engineering review.
   For an import error, inspect the export and the CLI diagnostics.
5. Re-export and verify against the same contract. Keep the before/after
   reports. Change an acceptance condition only for an independently reviewed
   change in intent or measurement method, and record the old requirement,
   new requirement, reason and approval in the change record.

Keep required checks required throughout repair. The final report covers its
declared geometry. Release decisions also need the applicable engineering
reviews.

## Structured part-family workflow

1. Inspect the requirement and the spec it compiles to.
2. Generate the minimal implementation needed for that spec.
3. Run `python scripts/run_requirement.py` with the requirement. For a spec that already exists, run `python scripts/run_loop.py` with that spec.
4. On a failure, run `python scripts/next_edit.py` on `outputs/<spec>-repair.md`. Change the spec or the generator. Run `python scripts/run_requirement.py` or `python scripts/run_loop.py` again. That run clears the failure.
5. Fix only what failed.
6. Record the result in a workflow note, README, or final response.

## Editing Guidance

- Prefer small, deterministic scripts.
- Use shared loaders for structured specs.
- Keep generator outputs out of source directories.
- Add tests when behavior is reusable or risky.
- Do not broaden the scope during a repair unless the validator shows a systemic issue.

## Reporting Guidance

Report generated files, validation commands, failures, and known limitations. Do not describe CAD output as production-ready until the relevant validation level has passed.
