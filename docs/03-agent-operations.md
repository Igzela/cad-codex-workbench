# Agent Operations

Codex should work in this repository as an engineering automation agent.

## Standard Operating Sequence

1. Inspect the relevant spec.
2. Generate the minimal implementation needed for that spec.
3. Run the generator script.
4. Run the validator.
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
