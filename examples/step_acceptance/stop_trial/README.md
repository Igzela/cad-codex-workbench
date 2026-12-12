# Alignment stop integration trial

This integration case combines independent geometry checks.
It has no registration in the structured part families. Independently
review the contract digest before running it. The generator never reads
the contract. The verifier accepts a directory of external STEP files
without running their authors.

## Design

Use 60 × 24 × 12 mm rectangular stock with its low corner at the world
origin. At (12, 12) provide a Ø6 through pilot with a Ø10 recess 4 mm
deep from +Z. At (48, 12) provide a Ø6 flat-bottom locating socket 8 mm
deep from +Z. Require a 15 mm outward approach with 2.5 mm radial
clearance. Check both axes at Z = 6 mm. Center positions have 0.2 mm
tolerance but their 36 mm pitch has the tighter 0.03 mm tolerance.

The nominal stock volume is 17,280 mm³. Subtract disjoint cylinders
of volume 72π, 100π and 72π mm³ centered at (12,12,4), (12,12,10)
and (48,12,8) respectively. Taking first moments gives the independent
centroid target in stop.yaml. The shift case moves the locating hole
0.15 mm along +X. The reverse case opens it from -Z.

## Replay

From the repository root, with the Workbench environment active, use a
fresh folder and separate optional authoring environments. Run
`python -m pytest -q tests/test_stop_trial.py` to replay nine frozen exports
without these authoring tools. They were generated with build123d 0.13.0,
CadQuery 2.7.0 and FreeCAD 1.0.0. SHA256SUMS covers decompressed files.

```bash
trial=examples/step_acceptance/stop_trial
out=$(mktemp -d)
python "$trial/author.py" build123d "$out/models/build123d"
"$CADQUERY_PYTHON" "$trial/author.py" cadquery "$out/models/cadquery"
PYTHONPATH=/usr/lib/freecad/lib /usr/bin/python3 "$trial/author.py" freecad "$out/models/freecad"
python "$trial/replay.py" "$out/models" "$out/reports"
```

Exit zero means that all nine expected verdicts and the comparison
controls were observed. The nominal versions must pass. A shifted
socket must fail pitch alone. A reversed socket fails centroid and
opening side, and pitch stays NOT_TESTED. Comparison against the
nominal build123d export uses a 0.001 mm³ symmetric difference limit.
The two errors preserve volume and outer dimensions.
