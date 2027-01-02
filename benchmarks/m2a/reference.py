"""Read only the M0 regenerated assembly, in a separate reference process."""
import hashlib
import json
from pathlib import Path
import sys

from build123d import GeomType, import_step


def extract(path):
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha != "d32052d1a16673c104aeb6a9545547baff9c63df5b647d01b4a527af78af1395":
        raise ValueError("Expected the pinned M0 regenerated assembly")
    assembly = import_step(path)
    part, = [p for p in assembly.children if p.label == "tube_sheet_front"]
    floor, = [f for f in part.faces() if f.geom_type == GeomType.PLANE
              and abs(f.center().Z - 5) < 1e-6 and abs(f.normal_at().Z + 1) < 1e-6]
    edges = []
    for e in floor.edges():
        row = dict(kind=e.geom_type.name, start=list(e.start_point()), end=list(e.end_point()))
        if e.geom_type == GeomType.CIRCLE:
            row.update(radius=e.radius, center=list(e.arc_center))
        edges.append(row)
    box = part.bounding_box()
    return dict(source="b5ab0c81 regenerated, includes six back-side blind envelopes",
                sha256=sha, part=part.label, bounds=[list(box.min), list(box.max)],
                volume_with_envelopes_mm3=part.volume, floor_area_mm2=floor.area,
                islands=len(floor.inner_wires()), edges=edges)


if __name__ == "__main__":
    print(json.dumps(extract(Path(sys.argv[1])), indent=2))
