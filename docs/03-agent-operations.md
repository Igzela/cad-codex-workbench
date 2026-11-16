# Agent Operations

Codex should work in this repository as an engineering automation agent.

## Standard Operating Sequence

1. Inspect the requirement and the spec it compiles to.
2. Generate the minimal implementation needed for that spec.
3. Run `python scripts/run_requirement.py` with the requirement. For a spec that already exists, run `python scripts/run_loop.py` with that spec.
4. On a failure, read the repair note under `outputs/`. Change the spec or the generator, and run the command again.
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
