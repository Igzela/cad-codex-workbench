# MCP Roadmap

MCP is a later integration layer. It should not be the first milestone.

## Candidate Uses

- Run controlled CAD commands.
- Inspect open documents and selected entities.
- Export files through installed CAD applications.
- Coordinate repair loops between Codex, validators, and CAD tools.

## Preconditions

- Stable YAML specs.
- Stable script generators.
- Validators with useful failure messages.
- Clear file safety rules.

## Risks

- Tool state may differ from repository state.
- CAD application automation can be fragile.
- MCP output still needs independent validation.
