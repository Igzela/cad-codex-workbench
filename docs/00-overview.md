# Overview

This workbench organizes CAD automation around repeatable engineering loops. Codex should translate requirements into structured specs and executable generators, then use validators to detect errors and guide repairs.

The first practical target is an electronics housing DXF. The same pattern will later support SolidWorks macros, SolidWorks C# API code, CadQuery/build123d STEP generation, and optional MCP-driven tool access.

## Current Milestone

The current milestone is the day-1 minimum loop:

spec YAML -> DXF generator -> DXF output -> DXF validator -> repair.

## Design Boundaries

- Keep generators small and spec-driven.
- Keep generated files in `outputs/`.
- Add validators before claiming output quality.
- Document platform-specific limits, especially SolidWorks automation.
