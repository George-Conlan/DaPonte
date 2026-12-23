"""A synthetic, self-contained board fixture (spec 10.8.9): an asymmetric L-shaped outline with an internal
cutout, explicit thickness, stable mounting IDs, a top-side connector and a bottom-side chip."""

import hashlib
import json
from pathlib import Path

from daponte.std_pcb import source_sha

SOURCE = """(kicad_pcb (version 20240108) (generator "fixture")
  (general (thickness 1.6))
  (gr_poly (pts (xy 0 0) (xy 80 0) (xy 80 30) (xy 40 30) (xy 40 50) (xy 0 50)) (layer "Edge.Cuts"))
  (gr_rect (start 10 10) (end 20 20) (layer "Edge.Cuts"))
  (footprint "MountingHole:MountingHole_3.2mm" (layer "F.Cu") (uuid "aaaa-0001") (at 5 5)
    (property "Reference" "H1") (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2)))
  (footprint "MountingHole:MountingHole_3.2mm" (layer "F.Cu") (uuid "aaaa-0002") (at 75 5)
    (property "Reference" "H2") (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2)))
  (footprint "MountingHole:MountingHole_3.2mm" (layer "F.Cu") (uuid "aaaa-0003") (at 5 45)
    (property "Reference" "H3") (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2)))
  (footprint "Connector_JST:JST_XH_B3B" (layer "F.Cu") (uuid "bbbb-0001") (at 70 25 90)
    (property "Reference" "J1")
    (pad "1" thru_hole rect (at 0 0) (size 1.7 1.7) (drill 1) (net 1 "VBUS"))
    (pad "2" thru_hole oval (at 0 2.5) (size 1.7 1.7) (drill 1) (net 2 "TX"))
    (pad "3" thru_hole oval (at 0 5) (size 1.7 1.7) (drill 1) (net 3 "GND")))
  (footprint "Package_SO:SOIC-8" (layer "B.Cu") (uuid "cccc-0001") (at 25 40 30)
    (property "Reference" "U2")
    (pad "1" smd rect (at -2.7 -1.9) (size 1.5 0.6) (net 2 "TX"))
    (pad "8" smd rect (at 2.7 -1.9) (size 1.5 0.6) (net 1 "VBUS")))
)
"""


def manifest(model_digest: str, source_digest: str, holes=None, components=None) -> dict:
    return {
        "schema": "daponte.board-snapshot/1",
        "board_id": "ctrl-board",
        "adapter": "daponte-kicad-sexpr/1",
        "variant": "default",
        "source": {"root": "../src", "files": {"ctrl.kicad_pcb": source_digest}},
        "frame": {"units": "mm", "handedness": "right", "origin": "board origin", "top": "+z"},
        "thickness": 1.6,
        "outline": [[0, 0], [80, 0], [80, 30], [40, 30], [40, 50], [0, 50]],
        "cutouts": [[[10, 10], [20, 10], [20, 20], [10, 20]]],
        "mounting": holes if holes is not None else [
            {"id": "H1", "uuid": "aaaa-0001", "x": 5, "y": 5, "diameter": 3.2, "kind": "npth"},
            {"id": "H2", "uuid": "aaaa-0002", "x": 75, "y": 5, "diameter": 3.2, "kind": "npth"},
            {"id": "H3", "uuid": "aaaa-0003", "x": 5, "y": 45, "diameter": 3.2, "kind": "npth"}],
        "components": components if components is not None else [
            {"ref": "J1", "uuid": "bbbb-0001", "x": 70, "y": 25, "rotation": 90, "side": "top",
             "model": "models/j1.step",
             "pads": [{"number": "1", "net": "VBUS"}, {"number": "2", "net": "TX"}, {"number": "3", "net": "GND"}]},
            {"ref": "U2", "uuid": "cccc-0001", "x": 25, "y": 40, "rotation": 30, "side": "bottom", "model": None,
             "pads": [{"number": "1", "net": "TX"}, {"number": "8", "net": "VBUS"}]}],
        "checks": [],
        "assets": {"models/j1.step": model_digest},
    }


def make(root: Path, **kw) -> Path:
    """Write a source folder and a snapshot package under root; returns the manifest path."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    src = root / "src" / "ctrl.kicad_pcb"
    src.write_text(SOURCE, encoding="utf-8")
    snap = root / "snapshot"
    (snap / "models").mkdir(parents=True, exist_ok=True)
    model = snap / "models" / "j1.step"
    model.write_text("ISO-10303-21; (placeholder model for the fixture) END-ISO-10303-21;\n", encoding="utf-8")
    m = manifest(hashlib.sha256(model.read_bytes()).hexdigest(), source_sha(src), **kw)
    path = snap / "snapshot.json"
    path.write_text(json.dumps(m, indent=2), encoding="utf-8")
    return path
