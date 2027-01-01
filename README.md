# CAD Codex Workbench

CAD Codex Workbench runs headless CAD generation and verifies delivered geometry.
It supports two workflows.

- **External STEP acceptance.** Supply an independently reviewed YAML contract and a STEP exported by your CAD tool. The verifier re-imports the file and reports measured geometry, failed dimensions and unresolved checks as JSON.
- **Structured part families.** Compile a requirement into a family-specific spec, generate the CAD and drawings, validate the outputs and use the repair note for the next edit. The enclosure images below come from `housing_v1.yaml` and `housing_v2.yaml`.

`python scripts/run_requirement.py requirements/examples/housing_v1.yaml` compiles that requirement into the housing spec and runs the loop. The same command runs for every requirement file under `requirements/`, including the benchmark parts and the assemblies. Each file compiles to a spec that already exists. GitHub Actions fails the job if any of those commands fails. pytest still runs. A pass is a geometry check, not a shop release.

A failed run writes `outputs/<spec>-repair.md`. `python scripts/next_edit.py outputs/<spec>-repair.md` reads that note and prints the spec path, the failed checks, and the allowed next edit. The allowed next edit is the spec or the generator. The command refuses a missing note and a note that does not name a spec. It does not edit the CAD or the spec. Both the requirement and loop commands refuse to retry until the spec or generator source is strictly newer than the note, and point to `next_edit.py`. Recompiling an unchanged requirement preserves the spec timestamp. After editing the spec or generator, retry; a validation pass deletes the note, while another failure refreshes it.

This repository runs on Linux with free tools (`ezdxf`, build123d, VTK, pytest). It is a portfolio of that loop. The geometry checks passed. A human manufacturing review has not been done, so the enclosure is not a production part.

## Verify an external STEP

```bash
python -m pip install -r requirements.txt
python examples/step_acceptance/build123d_models.py clevis outputs/clevis.step
python scripts/verify_step.py examples/step_acceptance/clevis.yaml outputs/clevis.step > outputs/clevis.report.json
```

Pass your own STEP and contract to use the same CLI for a different design or
authoring tool. The verifier checks solid integrity and supports composable
checks for solid count, world-coordinate bounds, volume, and plain through or
blind bores. A required inconclusive or unsupported check blocks acceptance.
See the [contract reference and reproduction commands](docs/independent-step-acceptance.md),
[architecture](docs/01-architecture.md), [agent workflow](docs/03-agent-operations.md), and
[research status](docs/step-acceptance-status.md).
For flush assembly seats, see [planar contact](docs/independent-step-acceptance.md#opposed-planar-seats).

Use the [STEP repair comparison](docs/step-repair-regression.md) to grade material
added or removed outside a reviewed repair box.

## STEP part drawings with V4

Set `CAD_V4_HOME` to the installed toolkit and run `python scripts/three_view.py examples/cx_flange.yaml` to build, re-import and draft a CX part. See [CX jobs and freshness checks](docs/three_view.md) for professional MCP use and `--check`.

Use the [V4 installation and MCP guide](docs/three_view.md) for the pinned 1.5.15 professional preview. Run `python scripts/three_view.py portfolio/housing_v1.step --toolkit ../cad-v4` for an editable first-angle A3 draft with overall dimensions and review evidence. Select `--mode preview` explicitly for the standalone Workbench preview without V4.

## Views

Isometric, open top. The left wall has the Ø12 hole and the far wall has the Ø10 hole. Four standoffs stand on the floor.

![housing_v1 isometric](portfolio/housing_v1_iso.png)

Top oblique of the same solid. Both cable holes and the four pilot holes are visible.

![housing_v1 top](portfolio/housing_v1_top.png)

Front elevation, looking along -Y. The outline is 120 mm wide and 35 mm tall. The cable holes are on the left and right walls, so this elevation shows the front wall and the corner fillets turning away at each end.

![housing_v1 front](portfolio/housing_v1_front.png)

Section at 65% of `outer_height` (52 mm on this part, because 0.65 × 80 = 52). The cut face is the darker band. It shows the wall, the floor, both cable holes, and the two standoffs on the kept side of the cut.

![housing_v1 section](portfolio/housing_v1_section.png)

`housing_v2` changes the size, wall, corner radius, and hole pattern. Captions under the image are the spec values.

![housing_v1 and housing_v2](portfolio/comparison_v1_v2.png)

## Quickstart

On a clean Linux machine, with Python 3.12:

```bash
sudo apt-get install -y libgl1 libglib2.0-0 libegl1 libxrender1
python -m pip install -r requirements.txt
python scripts/generate_all.py
python scripts/run_requirement.py requirements/examples/housing_v1.yaml
python -m pytest -q
```

`python scripts/generate_all.py` reads both example specs and writes:

- `outputs/housing_v1.dxf` and `outputs/housing_v2.dxf`
- `outputs/housing_v1.step` and `outputs/housing_v2.step`
- `outputs/housing_v1.stl` and `outputs/housing_v2.stl`
- `outputs/housing_v1_iso.png`, `housing_v1_front.png`, `housing_v1_top.png`, `housing_v1_section.png`
- `outputs/housing_v2_iso.png` (and the other v2 views)
- `outputs/comparison_v1_v2.png`
- `outputs/measurements.json`

It also copies the gallery into `portfolio/`. The committed STEP, DXF, PNG, and measurement files are that snapshot.

The original single-target commands still run:

```bash
python autocad/scripts/generate_dxf.py
python autocad/validators/check_dxf.py
python cadquery/scripts/generate_step.py
python validators/step/check_step.py
```

## Structured part-family architecture

```mermaid
flowchart LR
  yaml["YAML spec"] --> dxf["ezdxf generator"]
  yaml --> solid["build123d generator"]
  dxf --> dxfFile["DXF"]
  solid --> step["STEP and STL"]
  dxfFile --> dxfCheck["DXF validator"]
  step --> stepCheck["Dimension validator"]
  step --> png["VTK offscreen renders"]
  step --> mcp["build123d-mcp measure and render"]
  stepCheck --> repair["Repair the spec or the generator"]
  mcp --> repair
```

| Path | Role |
| --- | --- |
| `specs/examples/` | Dimensions. The generators read these files. |
| `autocad/scripts/generate_dxf.py` | Plan drawing with `ezdxf`. |
| `cadquery/scripts/enclosure.py` | Shelled solid in build123d. |
| `cadquery/scripts/generate_step.py` | Writes STEP and, when asked, STL. |
| `cadquery/scripts/render_png.py` | Offscreen PNG views. Does not need the MCP server. |
| `validators/step/check_step.py` | Hole, wall, volume, bbox, and standoff checks. |
| `scripts/generate_all.py` | The one command above. |
| `scripts/exercise_mcp.py` | Talks to build123d-mcp over stdio. |
| `portfolio/` | Committed STEP, DXF, PNG, and the measurement record. |

The structured generators use build123d on the OpenCascade kernel. The optional [build123d-mcp](https://github.com/pzfreo/build123d-mcp) server executes build123d and can import the STEP this repo writes. `cadquery/scripts/generate_step.py` is still the STEP entry point. It used to emit a plain box. It now builds the enclosure and still writes `outputs/housing_v1.step`.

## Spec

Units are millimetres. The plan origin is the outer minimum corner. X is `outer_width`, Y is `outer_height`, Z is up from the outer bottom face. The DXF uses the same XY frame.

`specs/examples/housing_v1.yaml`:

| Field | Value |
| --- | --- |
| Outer size | 120 × 80 × 35 mm |
| Wall thickness | 3 mm |
| Corner radius | 6 mm |
| Left hole | Ø12 at (0, 40), axis height z = 17.5 mm |
| Right hole | Ø10 at (120, 40), axis height z = 17.5 mm |
| PCB | 96 × 56 mm, origin (12, 12) |
| Standoffs | OD 5 mm, pilot Ø2.6 mm, height 8 mm, hole depth 9.5 mm |
| Standoff positions | (20, 20), (100, 20), (100, 60), (20, 60) |

`z`, `height`, and `hole_depth` are in the spec so the solid is fully determined. The DXF generator does not read them. `z` = 17.5 mm is half of `outer_depth`. `hole_depth` = 9.5 mm is the 8 mm boss plus 1.5 mm into the 3 mm floor, which leaves 1.5 mm of floor under the pilot.

`housing_v2` is the comparison part: 150 × 100 × 40 mm, wall 2.5 mm, corners R8, holes Ø16 (left) and two Ø8 (right), standoffs OD 6 / pilot Ø3.2 / height 10 mm.

Sides may be `left`, `right`, `front`, or `back`. A hole has to sit on that wall and clear the corner fillets. The builder raises a specific error when it does not.

## Measured geometry

These numbers are from `portfolio/measurements.json`, produced by `validators/step/check_step.py` on the generated STEP. The run used build123d 0.13.0 and VTK 9.7.2.

Tolerances in the tests: 0.02 mm on positions and wall thickness, including the front and back faces, 0.02 mm on diameters, 0.5 mm³ on volume. The STL mesh is written at linear tolerance 0.05 mm and angular tolerance 0.2. A vertex may sit at most 0.2 mm outside the STEP box. Mesh volume is not compared.

### housing_v1

| Check | Result |
| --- | --- |
| Bounding box | 120.000 x 80.000 x 35.000 mm |
| Volume | 65065.282 mm³, same as the analytical volume from the spec |
| Left, right, front, back, floor | 3.0 mm each |
| Left hole | measured diameter 12.0 mm, axis through y = 40.0 mm, z = 17.5 mm |
| Right hole | measured diameter 10.0 mm, axis through y = 40.0 mm, z = 17.5 mm |
| Standoff tops | z = 11.0 mm, which is the 3.0 mm floor plus the 8.0 mm height |
| Pilot bottoms | z = 1.5 mm |
| Solids | 1, valid |

The analytical volume treats the part as a filleted rectangular shell, minus cylinders through the wall thickness, plus the standoff cylinders, minus the pilot cylinders. `expected_volume_mm3` in `cadquery/scripts/enclosure.py` is that calculation. The imported STEP matches it inside the 0.5 mm³ band.

### housing_v2

| Check | Result |
| --- | --- |
| Bounding box | 150.000 x 100.000 x 40.000 mm |
| Volume | 82228.813 mm³, same as the analytical volume |
| Left, right, front, back, floor | 2.5 mm each |

## Validation

`pytest` generates a fresh STEP in a temp directory and checks it, and it also checks the committed `portfolio/` STEP so the gallery cannot drift away from the spec. The enclosure DXF tests check millimetre units, one closed bulge polyline each for the outline and the wall, the wall inset, the PCB rectangle, and hole and standoff centres and diameters at ±0.05 mm. A hole moved by 1 mm, or corner arcs drawn as separate `ARC` entities, fails that check.

GitHub Actions (`.github/workflows/cad.yml`) generates the enclosure portfolio, runs every existing requirement and runs pytest, including the independent STEP checks. It also builds the Linux-compatible SolidWorks input client, checks its input contract and packages the geometry-validated cooler outputs.

## MCP

The feedback loop uses the existing server [pzfreo/build123d-mcp](https://github.com/pzfreo/build123d-mcp), version 0.3.91. This repo does not vendor a CAD server. A client config is in `mcp/client.mcp.json`:

```json
{
  "mcpServers": {
    "build123d-mcp": {
      "command": "uv",
      "args": ["tool", "run", "--python", "3.12", "build123d-mcp@latest"]
    }
  }
}
```

On a machine that already has the package installed:

```bash
python scripts/generate_all.py
python scripts/exercise_mcp.py
```

The exercise script starts `build123d-mcp` on stdio, imports `outputs/housing_v1.step`, and calls `health_check`, `measure`, `validate`, `render_view`, and `execute` (`find_holes` / `find_bosses`). It writes `outputs/mcp_feedback.json` and copies `portfolio/mcp_summary.json` plus `portfolio/mcp_housing_v1_iso.png`.

That run completed on this project. Server `build123d-mcp` 0.3.91, protocol `2024-11-05`. `health_check` reported `render_png`, `render_svg`, `export_step`, and `export_stl` ok. `validate` returned PASS for one watertight solid.

MCP `measure` on the imported STEP:

| Field | Value |
| --- | --- |
| Volume | 65065.2821 mm³ |
| Bounding box | 120.0 × 80.0 × 35.0 mm |
| Center of mass | (60.0932, 40.0, 11.2158) mm |

MCP `find_holes` reported 6 holes: four pilots of diameter 2.6 mm and depth 9.5 mm at the standoff positions, plus a through hole of diameter 12.0 mm and depth 3.0 mm at y = 40.0, z = 17.5, and a through hole of diameter 10.0 mm and depth 3.0 mm at y = 40.0, z = 17.5. `find_bosses` reported 4 bosses of diameter 5.0 mm and height 8.0 mm.

The server's own render, with `direction=iso`, `azimuth=-40`, `elevation=55`:

![build123d-mcp render of housing_v1](portfolio/mcp_housing_v1_iso.png)

The gallery views further up are drawn by `cadquery/scripts/render_png.py` with VTK offscreen. CI uses that path and does not install the MCP server. Details are in `mcp/README.md`.

## Kerosene cooler and SolidWorks 2024

Current continuation: [v2 workflow and drawing improvements](docs/cooler-v2-workflow.md).
The cooler now uses B-rep projections/sections, a shared flange bolt pattern,
measured dimensions, a model-counted BOM and hole-coordinate CSV. Run receipts
bind artifacts to the spec and source code, and failed edits preserve previous CAD.
See [v2 acceptance](docs/cooler-v2-acceptance.md) for the current artifacts;
the earlier portfolio remains a v1 snapshot.

The independent `kerosene_cooler` family adds a 12-tube smoke model and a
220-tube, 9 m, two-pass geometry example. Both use the existing requirement,
spec, generator, validator and repair gate. Existing families are preserved.

```bash
python scripts/run_requirement.py requirements/assemblies/kerosene_cooler_small.yaml
python scripts/run_requirement.py requirements/assemblies/kerosene_cooler.yaml
python scripts/accept_linux.py
python scripts/prepare_solidworks.py specs/assemblies/kerosene_cooler.yaml
```

Outputs include STEP with repeated components, DXF and three A0 PDF review
sheets, measurements, thermal diagnostics, and checked native-build inputs.
STEP is actually re-imported to check solids, hole axes, dimensions, volumes,
placements and clashes; DXF/PDF are parsed again. See
[the engineering assumptions and usage](docs/kerosene-cooler.md),
[technical selection](docs/cad-technology-selection.md) and
[acceptance evidence](docs/kerosene-cooler-acceptance.md).

The standalone [C# program](solidworks/csharp/Program.cs) creates editable
extrusions/cuts, reuses one tube master, places an assembly, creates model and
section drawing views plus dimensions/BOM, and exports native files/PDF/DWG/DXF.
Six curved auxiliary items are explicitly imported solids. **Windows + SW 2024
execution is 未实测**, not a passed integration. The program has compiled and
its input contract has run on Linux. Run [the Windows acceptance](solidworks/README.md)
on an installed SW 2024 desktop to build and reopen both original and changed
parameters. No SLDPRT/SLDASM/SLDDRW is claimed from this Linux environment.

The sheets support the 2.5 A0 workload goal; formal drawing compliance, material,
strength, pressure drop, heat-transfer performance and expansion remain subject
to engineering review. Water cp is an assumption, and kerosene cp is back-calculated.

## Remaining roadmap

These are Windows-only and are not implemented. The directories are notes for later work:

- AutoCAD COM automation (`docs/06-autocad-automation.md`)
- AutoLISP (`autocad/lisp/`)

For the enclosure, remaining work includes a lid, tapped holes, dimensioned drawings and a human manufacturing review.

## Limitations

- The part is an open-top base. There is no lid.
- Pilots are plain holes. They are not threads.
- Each boss is sunk 0.2 mm into the floor so the union is one solid. That overlap is already floor material. The volume formula leaves it out, and the measured volume matches the formula.
- Each cable-hole cutter sticks out 1 mm past the wall. The extra length is outside the solid, so the removed volume is the hole area times the wall thickness.
- Fillets are the vertical corners only, which is what the DXF plan draws.
- The section PNG is a viewing cut. It is not a feature in the STEP file.
- Passing these checks is a geometry check against the spec. It is not a shop release.

## Repository map

- `specs/` — YAML requirements.
- `autocad/` — DXF generator, DXF validator, and AutoLISP notes.
- `cadquery/` — build123d enclosure, STEP export, and PNG renders.
- `solidworks/` — notes for VBA and C# on Windows.
- `validators/` — shared spec loader and the STEP checker.
- `mcp/` — client config for build123d-mcp.
- `portfolio/` — committed STEP, DXF, PNG, and measurement files.
- `docs/` — architecture, validation levels, and the Windows roadmap.
- `workflows/` — the day-1 DXF loop and the longer roadmap.
