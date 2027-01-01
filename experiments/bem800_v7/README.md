# BEM800 V7 academic experiment

The default two-pass model and the 4500 mm CX fixture remain unchanged. This entry point uses 392 tubes in four passes, 5280 mm tube length, 75 mm tubesheets, 30 baffles and 56 relocated tube holes. The YAML belongs to this dedicated builder, outside the generic requirement schema.

From the repository root with its Python dependencies and CJK fonts available, run the following in an empty output directory.

```bash
set -e
export PYTHONPATH="$PWD"
exp="$PWD/experiments/bem800_v7"
mkdir -p outputs/bem800_v7/{drawings,detail,proof}
cd outputs/bem800_v7
cp "$exp"/*.csv .
python "$exp/build.py"
python "$exp/closed.py" >ratings.txt
python "$exp/tolerance.py"
for script in audit mass cross sweep extra; do python "$exp/$script.py"; done
python "$exp/direct.py" BEM800_V7.step
python -c "from autocad.scripts import bem800_gbt_drawing as g;g.generate_bem800_gbt_suite(out_dir=g.Path('drawings'),render_3d=False)"
for script in qa balloons supp sync; do python "$exp/$script.py" drawings; done
```

The STEP tool check samples two 70 mm socket envelopes and one 143 mm bare stud withdrawal stroke per location. It excludes field piping and the swing of a wrench. The thermal grid tests a simplified rating model at 4050 discrete points. The 140 K metal temperature difference sensitivity exceeds the provisional allowable stress. The pressure screen and grade checks do not establish code compliance or approval for construction.
