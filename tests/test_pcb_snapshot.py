"""Board snapshots, consumer side (roadmap item 63a; spec 10.8.3, 10.8.8; PCB03, PCB06, PCB08, PCB11, PCB13,
PCB15, PCB20)."""

import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import evaluate

import pcb_fixture
from daponte import std_cad
from daponte.driver import check_file


class Snapshot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = pcb_fixture.make(self.root)

    def run_src(self, body: str, pinned: str = ""):
        f = self.root / "robot.dp"
        f.write_text("module robot {\n@electrical module board {\nimport std.pcb as pcb;\n"
                     f"export const ctrl = pcb.load_snapshot(file: \"snapshot/snapshot.json\"{pinned});\n"
                     "export const cur = ctrl.currency;\n}\n" + body + "\n}\n", encoding="utf-8")
        r = check_file(str(f))
        ev = evaluate(r) if r.ok else None
        return r, ev, ({s.qualified: v for s, v in ev.values} if ev and ev.ok else {})

    def test_PCB11_loads_without_any_pcb_tool(self):
        with mock.patch.object(shutil, "which", side_effect=AssertionError("no tool discovery allowed")):
            r, ev, v = self.run_src("")
        self.assertTrue(ev.ok, r.diags.codes())
        self.assertEqual(v["board.cur"], "current")
        self.assertEqual(v["board.ctrl"].board_id, "ctrl-board")

    def test_PCB08_reference_arm_needs_no_pcb_tool(self):
        from daponte.driver import check_file as cf

        def no_kicad(name, *a, **k):
            if "kicad" in str(name).lower():
                raise AssertionError("the arm build looked for KiCad")
            return None
        with mock.patch.object(shutil, "which", side_effect=no_kicad):
            r = cf(str(Path(__file__).resolve().parents[1] / "examples" / "arm_reach.dp"))
            self.assertTrue(r.ok, r.diags.codes())
            self.assertTrue(evaluate(r).ok)

    def test_PCB13_tampered_asset_fails_before_use(self):
        (self.root / "snapshot" / "models" / "j1.step").write_text("changed", encoding="utf-8")
        r, ev, _ = self.run_src("")
        self.assertEqual(r.diags.codes(), ["PCB_SNAPSHOT_INVALID"])
        self.assertIn("does not match its recorded SHA-256", r.diags.items[0].message)

    def test_PCB13_asset_outside_the_package(self):
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        m["assets"]["../src/ctrl.kicad_pcb"] = "0" * 64
        self.manifest.write_text(json.dumps(m), encoding="utf-8")
        r, _, _ = self.run_src("")
        self.assertEqual(r.diags.codes(), ["PCB_SNAPSHOT_INVALID"])
        self.assertIn("outside its own folder", r.diags.items[0].message)

    def test_PCB06_stale_snapshot_is_rejected_and_pinning_is_labelled(self):
        src = self.root / "src" / "ctrl.kicad_pcb"
        src.write_text(src.read_text(encoding="utf-8").replace("(at 75 5)", "(at 74 5)"), encoding="utf-8")
        r, _, _ = self.run_src("")
        self.assertEqual(r.diags.codes(), ["PCB_SNAPSHOT_STALE"])
        self.assertIn("ctrl.kicad_pcb changed", r.diags.items[0].message)
        r, ev, v = self.run_src("", pinned=", pinned: true")
        self.assertTrue(ev.ok, r.diags.codes())
        self.assertEqual(v["board.cur"], "historical (pinned)")

    def test_without_sources_currency_is_unverified(self):
        shutil.rmtree(self.root / "src")
        _, ev, v = self.run_src("")
        self.assertEqual(v["board.cur"], "unverified")

    def test_schema_is_checked_statically(self):
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        m["schema"] = "something/9"
        self.manifest.write_text(json.dumps(m), encoding="utf-8")
        r, _, _ = self.run_src("")
        self.assertEqual(r.diags.codes(), ["PCB_SNAPSHOT_INVALID"])

    def test_PCB03_component_poses_in_the_board_frame(self):
        _, _, v = self.run_src("")
        snap = v["board.ctrl"]
        self.assertEqual(snap.component_pose("J1"), (70.0, 25.0, 1.6, 90.0, "top"))
        self.assertEqual(snap.component_pose("U2"), (25.0, 40.0, 0.0, 30.0, "bottom"))


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class BoardGeometry(Snapshot):
    CAD = """export @cad module case {
    import std.cad as cad;
    import std.assembly as asm;
    export const pcb = cad.board(board.ctrl);
    export const h2x = pcb.features.H2.x;
    export const vol = cad.volume(pcb);
    REST
}"""

    def cad(self, rest: str = ""):
        return self.run_src(self.CAD.replace("REST", rest))

    def test_PCB03_board_geometry_matches_independent_coordinates(self):
        r, ev, v = self.cad()
        self.assertTrue(ev.ok, r.diags.codes())
        self.assertAlmostEqual(v["case.h2x"].n, 0.075)
        area = 80 * 30 + 40 * 20 - 10 * 10 - 3 * math.pi * 1.6 ** 2  # L-shape minus cutout minus 3 holes
        self.assertAlmostEqual(v["case.vol"].n * 1e9, area * 1.6, places=1)
        x, y, z = v["case.pcb"].bbox_mm()
        self.assertEqual((round(x, 6), round(y, 6), round(z, 6)), (80.0, 50.0, 1.6))

    def test_removed_hole_is_a_compile_time_error(self):
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        m["mounting"] = [h for h in m["mounting"] if h["id"] != "H2"]
        self.manifest.write_text(json.dumps(m), encoding="utf-8")
        r, _, _ = self.cad()
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])

    def test_PCB20_rotated_assembly_moves_features_once(self):
        r, ev, v = self.cad("export const placed = asm.place(pcb, id: \"ctrl\", at: [100 mm, 0 mm, 0 mm], "
                            "rotate: 90 deg);\nexport const px = placed.features.H2.x;\n"
                            "export const py = placed.features.H2.y;")
        self.assertTrue(ev.ok, r.diags.codes())
        # H2 at (75, 5) turned 90° about Z is (-5, 75), then moved by (100, 0): (95, 75)
        self.assertAlmostEqual(v["case.px"].n, 0.095)
        self.assertAlmostEqual(v["case.py"].n, 0.075)

    def test_PCB15_two_instances_share_one_definition(self):
        r, ev, v = self.cad("export const a = asm.place(pcb, id: \"left\", at: [0 mm, 0 mm, 0 mm]);\n"
                            "export const b = asm.place(pcb, id: \"right\", at: [150 mm, 0 mm, 0 mm]);\n"
                            "export const both = asm.assembly([a, b]);")
        self.assertTrue(ev.ok, r.diags.codes())
        a, b = v["case.a"], v["case.b"]
        self.assertIs(a.definition, b.definition)
        self.assertNotEqual(a.id, b.id)
        self.assertAlmostEqual(b.placed.features["H1"].x.n - a.placed.features["H1"].x.n, 0.150)
        self.assertTrue(v["case.both"].instances and not v["case.both"].overlaps)


if __name__ == "__main__":
    unittest.main()
