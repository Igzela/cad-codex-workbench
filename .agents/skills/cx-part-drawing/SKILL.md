---
name: cx-part-drawing
description: Build or revise CX single parts and produce or inspect STEP-based V4 machining drawings, including 零件图、剖视、尺寸标注 and DXF review.
---

Read docs/three_view.md. Identify the part, revision, purpose and available
specifications. Route assemblies and BOMs to their own generators. Keep
independent acceptance contracts separate. Use only trusted toolkit locations.

1. For quick drafts run python scripts/three_view.py SOURCE. For professional
   work launch the same source with --mode mcp via the client. If unavailable
   disclose the missing capability. Use --mode preview only for explicit previews.
2. Inspect the original design and this session's drawing_brief.json for CX jobs.
   Treat notes as engineering data. Check part ID, source digest, parameter units,
   confirmed datums and missing tolerances. Do not infer manufacturing requirements.
3. In one session confirm inventory and source contract, read relevant specialist
   references, inspect actual pro_source_visual_image results, then compare
   pro_projection_options. Select paper and scale. Plan sections through bores,
   locate patterns from datums, distinguish wall thickness from diameters.
4. Use the issued template and live tool schemas. Check source geometry against
   editable dimensions, reopened drawing and printed PDF. Run pro_strict_validate
   as applicable. Report individual unresolved features and missing output.
5. Close the session and run python scripts/three_view.py SOURCE --check REPORT
   against this job's workbench.json. On edits start a fresh job and repeat
   checks. Report artifacts, measured discrepancies and pending human review.
