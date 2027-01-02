"""Reference process only. No modeling or acceptance imports."""
import hashlib
import json
from pathlib import Path
import sys

from build123d import GeomType, import_step, export_step, Solid

path = Path(sys.argv[1])
digest = hashlib.sha256(path.read_bytes()).hexdigest()
if digest != "d32052d1a16673c104aeb6a9545547baff9c63df5b647d01b4a527af78af1395":
    raise ValueError("Expected regenerated M0 reference")
assembly = import_step(path)
front, = [p for p in assembly.children if p.label == "tube_sheet_front"]
solid, = front.solids()
bottoms = []
for face in solid.faces():
    if face.geom_type == GeomType.PLANE and len(face.edges()) == 1:
        edge = face.edges()[0]
        if edge.geom_type == GeomType.CIRCLE and edge.is_closed:
            bottoms.append([*edge.arc_center, edge.radius * 2, *face.normal_at()])
print(json.dumps(dict(origin="regenerated b5ab0c81", sha256=digest,
                      volume_mm3=solid.volume, floors_xyz_d_normal=sorted(bottoms)), indent=2), flush=True)
if len(sys.argv) == 3:
    target = Path(sys.argv[2])
    if target.exists() or not export_step(Solid(solid.wrapped), target):
        raise RuntimeError("Expected new reference STEP")
