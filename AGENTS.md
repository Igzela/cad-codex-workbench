# AGENTS.md

Rules for Codex and other coding agents working in this repository.

## Project Intent

Build maintainable CAD automation workflows. Do not optimize for an LLM directly drawing CAD. Optimize for:

natural language requirement -> structured YAML spec -> executable generator -> CAD output -> validator -> repair loop.

For externally authored models, use an independent acceptance contract and
`python scripts/verify_step.py <contract.yaml> <artifact.step>`. Keep the contract
separate from the modeling code. Record the reason and review for any change
to acceptance criteria and preserve the original evidence in the repair history.

## Required Defaults

- Default unit is `mm`.
- Prefer `ezdxf` for AutoCAD/DXF generation.
- Prefer VBA macros or the C#/.NET API for SolidWorks-native automation.
- Prefer CadQuery or build123d for headless STEP generation.
- Generated CAD output must always have a validation path.
- Never claim generated CAD is production-ready until validation passes.
- Do not make destructive changes to existing CAD files.

## Operating Rules

- When asked to create CAD output, generate executable code, not only an explanation.
- Inspect the relevant YAML spec before editing a generator.
- Make the smallest implementation that satisfies the current spec and validator.
- Run the generator before running the validator.
- Fix only what failed unless the user asks for a broader refactor.
- Record relevant outputs, validation results, and known limitations in docs or workflow notes.
- Keep SolidWorks work first-class even when execution requires Windows and SolidWorks.
- Treat MCP as a later integration layer, not a substitute for scripts and validators.

## Safety Rules

- Do not overwrite source CAD files unless explicitly instructed.
- Write generated artifacts to `outputs/` by default.
- Keep validation failures explicit and actionable.
- When dependencies are missing, document the intended command and API shape rather than hiding the gap.
- Use dimensions from the structured spec as source of truth.

## Single-part drawings

For professional part drawings, use the V4 MCP workflow in
[the drawing guide](docs/three_view.md) and [.agents/skills/cx-part-drawing/SKILL.md](.agents/skills/cx-part-drawing/SKILL.md).
Use scripts/three_view.py with one CX job YAML or STEP. Inspect design evidence and
actual preview images before selecting views. Keep assembly drawings and BOMs on
their dedicated workflows. Never present fixed-view drafts as machining drawings.
After edits, regenerate and check the current source against the new report.
