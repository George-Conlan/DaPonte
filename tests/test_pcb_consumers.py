"""Board consumers (roadmap item 63c; spec 10.8.7, 10.8.8): explicit electrical mapping, device bindings,
rule-check policy, clearance coverage, connector openings and invalidation (PCB02, PCB04, PCB05, PCB09,
PCB10, PCB14, PCB16, PCB17, PCB18, PCB19)."""

import contextlib
import copy
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

import pcb_fixture
from daponte import std_cad
from daponte.cli import main
from daponte.driver import check_file

J1 = {"ref": "J1", "uuid": "bbbb-0001", "x": 70, "y": 25, "rotation": 90, "side": "top", "model": "models/j1.step",
      "envelope": {"size": [6, 10, 7]},
      "pads": [{"number": "1", "net": "VBUS"}, {"number": "2", "net": "TX"}, {"number": "3", "net": "GND"}]}
U2 = {"ref": "U2", "uuid": "cccc-0001", "x": 25, "y": 40, "rotation": 30, "side": "bottom", "model": None,
      "pads": [{"number": "1", "net": "TX"}, {"number": "8", "net": "VBUS"}]}

ELEC = """    const view = pcb.electrical_view(ctrl, ports: [pcb.port("vbus", component: "J1", pads: ["1"]),
                                                  pcb.port("uart_tx", component: "J1", pads: ["2"])],
                                     revision: "mapping-2026-11-20");
    export const net_tx = view.revision;"""


class Consumers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = pcb_fixture.make(self.root, components=[copy.deepcopy(J1), copy.deepcopy(U2)])

    def edit(self, fn):
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        fn(m)
        self.manifest.write_text(json.dumps(m), encoding="utf-8")

    def run_src(self, elec: str, cad: str = ""):
        f = self.root / "robot.dp"
        f.write_text("module robot {\n@electrical module board {\nimport std.pcb as pcb;\n"
                     "export const ctrl = pcb.load_snapshot(file: \"snapshot/snapshot.json\");\n" + elec + "\n}\n"
                     + cad + "\n}\n", encoding="utf-8")
        r = check_file(str(f))
        ev = evaluate(r) if r.ok else None
        return r, ({s.qualified: v for s, v in ev.values} if ev and ev.ok else {})

    def code_and_message(self, elec: str, cad: str = ""):
        r, _ = self.run_src(elec, cad)
        return r.diags.codes(), (r.diags.items[0].message if r.diags.items else "")

    # ---- electrical mapping

    def test_mapping_resolves_nets(self):
        r, v = self.run_src(ELEC + "\n    export const v2 = view;")
        self.assertEqual(r.diags.codes(), [])
        self.assertEqual(v["board.v2"].ports["uart_tx"]["net"], "TX")
        self.assertEqual(v["board.v2"].revision, "mapping-2026-11-20")

    def test_PCB05_renumbered_pad_fails_until_mapped(self):
        self.edit(lambda m: m["components"][0]["pads"][1].update(number="4"))
        codes, msg = self.code_and_message(ELEC)
        self.assertEqual(codes, ["PCB_PIN_MAPPING_INVALID"])
        self.assertIn("J1 has no pad 2 (pads: 1, 3, 4)", msg)

    def test_PCB05_ambiguous_connector_identity(self):
        self.edit(lambda m: m["components"].append(dict(m["components"][0], uuid="bbbb-0009", x=10)))
        codes, msg = self.code_and_message(ELEC)
        self.assertEqual(codes, ["PCB_FEATURE_REFERENCE_INVALID"])
        self.assertIn("has 2 components named J1", msg)

    def test_unknown_component_is_static(self):
        codes, _ = self.code_and_message(ELEC.replace('component: "J1", pads: ["2"]', 'component: "J9", pads: ["2"]'))
        self.assertEqual(codes, ["PCB_FEATURE_REFERENCE_INVALID"])

    def test_PCB10_geometry_only_component_is_not_mapped(self):
        self.edit(lambda m: m["components"][0].update(pads=[]))
        codes, msg = self.code_and_message(ELEC)
        self.assertEqual(codes, ["PCB_PIN_MAPPING_INVALID"])
        self.assertIn("never inferred from a 3D model", msg)

    def test_PCB17_many_pad_terminal_and_unsupported_relationship(self):
        self.edit(lambda m: m["components"][0]["pads"].append({"number": "3", "net": "GND"}))  # shield tab
        r, _ = self.run_src(ELEC.replace('pcb.port("vbus", component: "J1", pads: ["1"])',
                                         'pcb.port("gnd", component: "J1", pads: ["3"])'))
        self.assertEqual(r.diags.codes(), [])
        codes, msg = self.code_and_message(ELEC.replace('pads: ["1"]', 'pads: ["1", "2"]'))
        self.assertEqual(codes, ["PCB_PIN_MAPPING_INVALID"])
        self.assertIn("this version does not support", msg)

    def test_PCB14_moved_mcu_pad_invalidates_the_binding(self):
        bind = ELEC + "\n    export const b = pcb.binding(view, port: \"uart_tx\", mcu: \"U2\", pad: \"1\", signal: \"GPIO17\");"
        r, _ = self.run_src(bind)
        self.assertEqual(r.diags.codes(), [])

        def swap(m):  # the connector labels and nets stay; the MCU's TX moves from pad 1 to pad 2
            m["components"][1]["pads"] = [{"number": "1", "net": "VBUS"}, {"number": "2", "net": "TX"}]
        self.edit(swap)
        codes, msg = self.code_and_message(bind)
        self.assertEqual(codes, ["PCB_PIN_MAPPING_INVALID"])
        self.assertIn("the net now reaches U2 pad(s) 2", msg)

    # ---- rule checks

    def test_PCB09_completed_check_with_violations_is_a_failure(self):
        self.edit(lambda m: m.update(checks=[{"kind": "drc", "tool": "kicad-cli 8.0.4", "outcome": "fail",
                                              "violations": [{"severity": "error", "description": "clearance 0.1 mm"}],
                                              "exclusions": []}]))
        _, v = self.run_src("export const c = pcb.require_checks(ctrl, [\"drc\"], policy: \"required\");")
        self.assertEqual(v["board.c"].status, "fail")
        self.assertIn("error: clearance 0.1 mm", v["board.c"].message)

    def test_PCB18_not_run_never_satisfies_a_required_check(self):
        _, v = self.run_src("export const c = pcb.require_checks(ctrl, [\"drc\"], policy: \"required\");\n"
                            "export const x = pcb.require_checks(ctrl, [\"drc\"], policy: \"exploratory\");")
        self.assertEqual(v["board.c"].status, "fail")
        self.assertIn("not_run", v["board.c"].message)
        self.assertEqual(v["board.x"].status, "unknown")
        self.assertIn("stays labelled unverified", v["board.x"].message)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Mechanical(Consumers):
    def lid(self, z: str) -> str:
        return f"""export @cad module case {{
    import std.cad as cad;
    export const lid = cad.translate(cad.box(size: [100 mm, 70 mm, 2 mm]), x: 40 mm, y: 25 mm, z: {z});
    export const hole = cad.opening(board.ctrl, "J1", facing: "+x", width: 10 mm, height: 7 mm, depth: 5 mm);
}}"""

    def test_PCB16_collision_and_missing_data_are_both_reported(self):
        _, v = self.run_src("export const c = pcb.clearance(ctrl, case_lid);\nconst case_lid = case.lid;",
                            self.lid("6 mm"))
        c = v["board.c"]
        self.assertEqual(c.status, "fail")
        self.assertIn("collision: J1 overlaps the enclosure", c.message)
        self.assertIn("incomplete coverage: no clearance data for U2", c.message)

    def test_PCB04_missing_clearance_data_is_never_a_pass(self):
        _, v = self.run_src("export const c = pcb.clearance(ctrl, case.lid);", self.lid("30 mm"))
        self.assertEqual(v["board.c"].status, "unknown")

    def test_PCB02_opening_follows_the_connector(self):
        _, v = self.run_src("", self.lid("30 mm"))
        bb = v["case.hole"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.xmin, 70.0)
        self.assertAlmostEqual((bb.ymin + bb.ymax) / 2, 25.0)
        self.edit(lambda m: m["components"][0].update(x=60))
        _, v = self.run_src("", self.lid("30 mm"))
        self.assertAlmostEqual(v["case.hole"].shape.val().BoundingBox().xmin, 60.0)
        self.edit(lambda m: m["components"][0].update(ref="J7"))
        r, _ = self.run_src("", self.lid("30 mm"))
        self.assertEqual(r.diags.codes(), ["PCB_FEATURE_REFERENCE_INVALID"])

    def test_PCB19_mapping_change_rebuilds_electrical_and_mechanical_matches_clean(self):
        cad = """export @cad module case {
    import std.cad as cad;
    export const pcb = cad.board(board.ctrl);
}"""
        elec = ELEC + "\n    export const v2 = view;"
        f = self.root / "robot.dp"

        def build(out, *extra):
            f.write_text("module robot {\n@electrical module board {\nimport std.pcb as pcb;\n"
                         "export const ctrl = pcb.load_snapshot(file: \"snapshot/snapshot.json\");\n" + elec + "\n}\n"
                         + cad + "\n}\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return main(["build", str(f), "--out", str(self.root / out), "--format", "stl", *extra])

        self.assertEqual(build("inc"), 0)
        self.edit(lambda m: m["components"][0]["pads"][1].update(net="UART_TX"))  # mapping metadata only
        _, v = self.run_src(elec, cad)
        self.assertEqual(v["board.v2"].ports["uart_tx"]["net"], "UART_TX")  # electrical consumer sees it
        self.assertEqual(build("inc"), 0)
        self.assertEqual(build("clean", "--clean"), 0)

        def digest(d):
            return hashlib.sha256((self.root / d / "case_pcb.stl").read_bytes()).hexdigest()
        self.assertEqual(digest("inc"), digest("clean"))


if __name__ == "__main__":
    unittest.main()
