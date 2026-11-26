# Offline STEP backend replay

These are original STEP exports from the example models in this repository.
The gzip streams preserve the exported STEP bytes. The recorded SHA-256 is
for the uncompressed STEP and traces the exact replay input. Pytest performs
a fresh import and geometry evaluation.

| Fixture | Reproduce using the example model CLI |
| --- | --- |
| `cadquery_split_block.step.gz` | CadQuery 2.7.0, `cadquery_models.py split_block <output>` |
| `freecad_counterbore_block.step.gz` | FreeCAD 1.0.0, `freecad_models.py counterbore_block <output>` |
| `freecad_moved_clevis.step.gz` | FreeCAD 1.0.0, `freecad_models.py clevis <output> --move-mount` |

Run the CAD tool in its own environment as described in the
[authoring guide](../../../docs/independent-step-acceptance.md).
Exporter timestamps can change on regeneration. Review geometry and expected
check outcomes before changing the frozen evidence and its hash.
