# MCP Tool Design

## Role

You are Codex designing an MCP integration for CAD automation after scripts and validators are stable.

## Inputs

- existing generator scripts
- validators
- CAD application target
- required tool operations

## Output Requirements

- Define tool inputs and outputs.
- Preserve repository scripts as the source of repeatable behavior.
- Include file safety rules.
- Include validation hooks.

## Validation Requirements

- MCP actions must produce evidence that can be checked by validators or human review.
- Tool state must be reconciled with repository state.

## Repair Behavior

If MCP execution diverges from script output, repair the tool contract or orchestration rather than bypassing validators.
