"""Snapshot refresh, producer side (roadmap item 63b; spec 10.8.4, 10.8.8; PCB01, PCB03, PCB07, PCB12)."""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

import pcb_fixture
from daponte import std_cad
from daponte.cli import main
from daponte.pcb_refresh import parse, refresh
from daponte.std_pcb import PcbError


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


class Refresh(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        pcb_fixture.make(self.root)
        self.src = self.root / "src" / "ctrl.kicad_pcb"
        self.out = self.root / "fresh"

    def run_cli(self, *args) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(["pcb", "refresh", str(self.src), "--out", str(self.out), "--board-id", "ctrl-board", *args])

    def test_PCB03_refreshed_coordinates_follow_the_stated_conversion(self):
        self.assertEqual(self.run_cli(), 0)
        m = json.loads((self.out / "snapshot.json").read_text(encoding="utf-8"))
        holes = {h["id"]: (h["x"], h["y"]) for h in m["mounting"]}
        self.assertEqual(holes, {"H1": (5.0, -5.0), "H2": (75.0, -5.0), "H3": (5.0, -45.0)})  # KiCad y is down
        comps = {c["ref"]: c for c in m["components"]}
        self.assertEqual((comps["J1"]["side"], comps["J1"]["rotation"]), ("top", 90.0))
        self.assertEqual((comps["U2"]["side"], comps["U2"]["rotation"]), ("bottom", 30.0))
        self.assertEqual([p["net"] for p in comps["J1"]["pads"]], ["VBUS", "TX", "GND"])
        self.assertEqual(m["cutouts"], [[[10.0, -10.0], [20.0, -10.0], [20.0, -20.0], [10.0, -20.0]]])
        self.assertIn("y -> -y (KiCad's Y points down)", m["derivation"]["conversions"])
        from daponte.pcb_refresh import kicad_cli
        drc = m["checks"][0]
        if kicad_cli() is None:
            self.assertEqual(drc["outcome"], "not_run")
        else:  # the fixture is a clean board: KiCad's own rule check passes it
            self.assertEqual(drc["outcome"], "pass", drc["violations"])
            self.assertTrue(drc["tool"].startswith("kicad-cli "))

    def test_PCB07_source_is_only_read(self):
        before_src = tree(self.root / "src")
        before_snapshot = tree(self.root / "snapshot")
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(tree(self.root / "src"), before_src)
        self.assertEqual(tree(self.root / "snapshot"), before_snapshot)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["fresh", "snapshot", "src"])

    def test_PCB12_failed_refresh_keeps_the_last_snapshot(self):
        self.assertEqual(self.run_cli(), 0)
        published = tree(self.out)
        with self.assertRaises(PcbError):
            refresh(self.src, self.out, "ctrl-board", fail_after_write=True)
        self.assertEqual(tree(self.out), published)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["fresh", "snapshot", "src"])  # no temp left

    def test_broken_source_publishes_nothing(self):
        self.src.write_text("(kicad_pcb (general (thickness 1.6))", encoding="utf-8")
        self.assertEqual(self.run_cli(), 1)
        self.assertFalse(self.out.exists())

    def test_parser_handles_quotes_and_nesting(self):
        node = parse('(a "b c" (d 1 2) (e "x\\"y"))')
        self.assertEqual(node, ["a", "b c", ["d", "1", "2"], ["e", 'x"y']])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class MovedHole(Refresh):
    PROGRAM = """module robot {
@electrical module board {
    import std.pcb as pcb;
    export const ctrl = pcb.load_snapshot(file: "fresh/snapshot.json");
}
export @cad module case {
    import std.cad as cad;
    export const pcb = cad.board(board.ctrl);
    export const post = cad.translate(cad.cylinder(radius: 3 mm, height: 6 mm),
                                      x: pcb.features.H2.x, y: pcb.features.H2.y, z: -3 mm);
}
}
"""

    def build(self, out: str, *extra) -> int:
        f = self.root / "robot.dp"
        f.write_text(self.PROGRAM, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(["build", str(f), "--out", str(self.root / out), "--format", "step", *extra])

    def test_PCB01_moved_hole_updates_dependents_and_incremental_matches_clean(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.build("inc"), 0)
        self.src.write_text(self.src.read_text(encoding="utf-8").replace("(at 75 5)", "(at 70 8)"), encoding="utf-8")
        f = self.root / "robot.dp"
        from daponte.driver import check_file
        r = check_file(str(f))
        self.assertEqual(r.diags.codes(), [])  # the manifest still names H2: the check passes ...
        from helpers import evaluate
        ev = evaluate(r)
        self.assertFalse(ev.ok)  # ... but the snapshot is now stale and is refused until refreshed
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.build("inc"), 0)  # incremental rebuild after the refresh
        self.assertEqual(self.build("clean", "--clean"), 0)
        inc = {k: v for k, v in tree(self.root / "inc").items() if k.endswith((".step",))}
        clean = {k: v for k, v in tree(self.root / "clean").items() if k.endswith((".step",))}
        self.assertEqual(inc.keys(), clean.keys())
        ev = evaluate(check_file(str(f)))
        post = {s.qualified: v for s, v in ev.values}["case.post"]
        bb = post.shape.val().BoundingBox()
        self.assertAlmostEqual((bb.xmin + bb.xmax) / 2, 70.0, places=6)
        self.assertAlmostEqual((bb.ymin + bb.ymax) / 2, -8.0, places=6)


if __name__ == "__main__":
    unittest.main()
