# AutoCAD Automation

The initial AutoCAD path uses Python and `ezdxf` for headless DXF generation.

## Current DXF Route

- Read `specs/examples/housing_v1.yaml`.
- Generate `outputs/housing_v1.dxf`.
- Validate millimetre units, closed bulge loops, wall inset, PCB size, and hole and standoff circles at ±0.05 mm.

## AutoLISP Route

AutoLISP templates can automate interactive AutoCAD tasks that are not practical in headless DXF generation. Keep AutoLISP scripts parameterized and document expected command context.

## Later MCP Route

AutoCAD MCP integration may eventually launch commands, inspect state, or coordinate scripted operations. It should build on the script and validator layer.
