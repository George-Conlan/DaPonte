"""Every diagnostic code has a test that triggers it (roadmap item 84, Phase 15 audit).

Most codes are triggered from Da Ponte source, the way a user meets them. Codes that only arise when an external tool
fails or is missing (Gmsh, OpenFOAM, the chip tools, MuJoCo) or deep inside a command (package checks, run-log
reading) are triggered at the Python level: the tool's runner is replaced by one that fails, which exercises the
exact branch that names the code. The last test keeps the property: every registered code appears in some test."""

import math
import os
import re
import shutil
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

from helpers import check_text, evaluate, wrap, needs_cad

from daponte.diagnostic_codes import CODES

ROOT = Path(__file__).resolve().parents[1]


def codes(src: str) -> list:
    """Check, then evaluate if the check passed: every code reported along the way."""
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def raised(fn, *args, **kw) -> str:
    """The code of the error a Python-level call raises."""
    try:
        fn(*args, **kw)
    except Exception as err:  # noqa: BLE001 - each module has its own error class; all carry .code
        code = getattr(err, "code", None) or getattr(getattr(err, "diagnostic", None), "code", None)
        if code is None:
            raise
        return code
    raise AssertionError(f"{fn.__name__} did not raise")


ARM = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.dynamics as dyn;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 40 mm], lower: -120 deg, upper: 120 deg,
                      mass: MASS),
        mech.revolute("elbow", axis: "y", offset: [180 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg,
                      mass: MASS)
    ], tool: [140 mm, 0 mm, 0 mm]);
    export const q = [20 deg, 60 deg];
"""


def arm(body: str, mass: str = "0.3 kg") -> str:
    return wrap(ARM.replace("MASS", mass) + "    " + body + "\n}")


class Language(unittest.TestCase):
    """Check-time codes: the source itself is wrong."""

    def test_annotation_arguments(self):
        self.assertIn("ANNOTATION_ARG_DUPLICATE", codes("@fabricate(process: cnc, process: cnc) module t {\n}\n"))
        self.assertIn("ANNOTATION_ARG_UNKNOWN", codes("@fabricate(color: red) module t {\n}\n"))

    def test_arguments_and_calls(self):
        self.assertEqual(codes(wrap("    fn f(a: Length) -> Length { return a; }\n    const v = f(a: 1 mm, a: 2 mm);")),
                         ["ARGUMENT_DUPLICATE"])
        self.assertEqual(codes(wrap("    record P { x: Length; }\n    const p = P(x: 1 mm, x: 2 mm);")),
                         ["ARGUMENT_DUPLICATE"])
        self.assertEqual(codes(wrap("    const a = 1;\n    const b = a(2);")), ["NOT_CALLABLE"])
        self.assertEqual(codes(wrap("    const r = rot_z(90 deg);\n    const q = r.inverse;")), ["METHOD_NOT_CALLED"])

    def test_expressions(self):
        self.assertEqual(codes(wrap("    const n = 2;\n    const d = 3 m;\n    const v = d ^ n;")), ["EXPONENT_NOT_CONSTANT"])
        self.assertEqual(codes(wrap("    const a = (1 mm ± 0.1 mm) ± 0.1 mm;")), ["TOLERANCE_NESTED"])
        self.assertEqual(codes(wrap("    const a = 1 mm ± (0.1 mm ± 0.01 mm);")), ["TOLERANCE_NESTED"])
        self.assertEqual(codes(wrap("    const a = mm;")), ["UNIT_WITHOUT_VALUE"])
        self.assertEqual(codes(wrap("    const a: Nonsense = 1;")), ["TYPE_UNKNOWN"])
        self.assertEqual(codes(wrap("    const xs = [1 mm, 2 mm];\n    export const k = 5;\n    export const y = xs[k];")),
                         ["INDEX_OUT_OF_RANGE"])

    def test_imports(self):
        self.assertEqual(codes(wrap("    import std.nonsense as x;")), ["MODULE_UNKNOWN"])
        self.assertEqual(codes(wrap("    import self;")), ["IMPORT_INVALID"])


class Domains(unittest.TestCase):
    """Run-time codes from the standard library: legal source, impossible values."""

    def test_dynamics(self):
        self.assertEqual(codes(arm("export const j = dyn.jacobian(arm, q, length_scale: 0 mm);")), ["DYNAMICS_INVALID"])
        self.assertEqual(codes(arm("export const a = dyn.forward(arm, q, qd: [0 [rad/s], 0 [rad/s]], "
                                   "efforts: [0 [N*m], 0 [N*m]]);", mass="0 kg")), ["DYNAMICS_SINGULAR"])

    def test_aerial_and_engine(self):
        self.assertEqual(codes(wrap("    import std.aerial as air;\n    const p = air.rotor(diameter: 0 mm, ct: 0.11, "
                                    "cp: 0.045, max_speed: 18000 rpm);")), ["AERIAL_INVALID"])
        self.assertEqual(codes(wrap('''    import std.engine as eng;
    const motor = eng.engine(name: "x", bore: 80 mm, stroke: 80 mm, rod: 30 mm, reciprocating: 500 g, banks: [0 deg],
                             spacing: 100 mm, cylinders: [eng.cylinder(1, bank: 0, pin: 0 deg)]);''')), ["ENGINE_INVALID"])

    def test_electrical(self):
        import test_electrical as te
        self.assertIn("ELEC_PART_MISSING", codes(te.circuit().replace("parts: [supply, mcu, motor]", "parts: [supply, mcu]")))
        self.assertIn("ELEC_SHORT", codes(te.circuit(te.GOOD_WIRES.replace(
            "elec.wire(from: supply.pins.gnd, to: mcu.pins.gnd)", "elec.wire(from: supply.pins.gnd, to: mcu.pins.io2)"))))

    def test_sensing(self):
        self.assertEqual(codes(wrap('''clock board;
@sensor module s {
    import std.sensor as sensor;
    export const bad = sensor.define(name: "b", range: [10 rad, -10 rad], clock: board, rate: 100 Hz, sigma: 0.01 rad,
                                     calibration: "x");
}''')), ["SENSOR_INVALID"])
        import test_vision as tv
        self.assertEqual(codes(tv.model("").replace("width: 640", "width: 0")), ["VISION_CAMERA_INVALID"])

    def test_estimate_needs_weights(self):
        import test_estimate as te
        from daponte.driver import check_file
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            te.write_log(d / "enc.csv", 0.01, 1)
            (d / "e.dp").write_text('''module robot {
clock board;
@sensor module joint {
    import std.sensor as sensor;
    import std.estimate as est;
    const enc = sensor.define(name: "encoder", range: [-10 rad, 10 rad], clock: board, rate: 100 Hz,
                              calibration: "enc-1");
    const e_log = sensor.recording(enc, file: "enc.csv", column: "angle_rad");
    export const k = est.kalman(streams: [e_log], model: "constant", process_noise: 0.1 [rad/s]);
}
}
''', encoding="utf-8")
            r = check_file(str(d / "e.dp"))
            self.assertTrue(r.ok, r.diags.codes())
            evaluate(r)
            self.assertEqual(r.diags.codes(), ["ESTIMATE_INVALID"])  # a sensor with no sigma cannot be weighted

    @needs_cad
    def test_motion_task_scenario_teleop(self):
        self.assertEqual(codes(wrap('''frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}
@motion module mo {
    import std.motion as motion;
    export const p = motion.joint_waypoints(robot: m.arm, waypoints: [[0 deg], [10 deg]], times: [0 s, 1 s, 2 s]);
}''')), ["MOTION_WAYPOINTS_INVALID"])
        import test_task
        self.assertEqual(codes(test_task.model('const bad = task.step("w", wait: -1 s, on_fail: "abort");')),
                         ["TASK_INVALID"])
        import test_scenario_replay as sr
        self.assertEqual(codes(sr.sweep_model("export const d = scn.uniform(5 g, 1 g);")), ["SCENARIO_INVALID"])
        import test_teleop as tt
        self.assertEqual(codes(tt.model().replace("raw: [100, 900]", "raw: [500, 500]")),
                         ["TELEOP_CALIBRATION_INVALID"])

    @needs_cad
    def test_laser(self):
        import test_laser as tl
        self.assertEqual(codes(tl.model("parts.square").replace("kerf: 0.2 mm", "kerf: 5 mm")), ["LASER_SETUP_INVALID"])

    def test_plot_needs_known_kinds_and_data(self):
        from daponte import std_visualize as viz
        from daponte.std_visualize import SeriesVal
        e = types.SimpleNamespace(span=None)

        def plot(series):
            ev = types.SimpleNamespace(_bind_std=lambda *a: {"title": "x", "unit": "deg", "series": series})
            return viz.call(ev, "plot", e, {}, None)
        self.assertEqual(raised(plot, [SeriesVal("q", "guessed", [0.0], [0.0], "r")]), "PLOT_INVALID")
        self.assertEqual(raised(plot, [SeriesVal("q", "measured", [], [], "r")]), "PLOT_INVALID")

    def test_deploy_mismatches(self):
        from daponte import std_deploy
        drv = types.SimpleNamespace
        bundle = drv(name="b", robot_revision="r1", calibration="bench-1",
                     drivers=[drv(kind="pwm", version="^1.2")])
        target = drv(name="t", robot_revision="r1", calibration="bench-0",
                     drivers=[drv(kind="pwm", version="2.0.0")])
        found = [c for c, _ in std_deploy.problems(bundle, target)]
        self.assertEqual(found, ["DEPLOY_CALIBRATION_MISMATCH", "DEPLOY_DRIVER_INCOMPATIBLE"])


class Tools(unittest.TestCase):
    """Codes that name an external tool's absence or failure: the tool's runner is made to fail."""

    def test_backend_missing(self):
        with mock.patch("daponte.std_cad.available", return_value=False):
            self.assertEqual(codes(wrap('''    import std.aircraft as ac;
    const w = ac.surface(name: "w", airfoil: ac.naca("0012"), span: 2 m, root_chord: 0.3 m, tip_chord: 0.3 m,
                         at: [0 m, 0 m, 0 m]);
    export const p = ac.part(w);''')), ["BACKEND_MISSING"])
        from daponte import cfd_nozzle
        geo = cfd_nozzle.Geometry(0.02, 0.01, 0.02, 0.04, 0.08)
        with mock.patch("daponte.std_cfd.foam", return_value=None):
            self.assertEqual(raised(cfd_nozzle.run, geo, 1e5, 300, 0.7e5, 60, 5), "BACKEND_MISSING")

    def test_cfd_solver_failed(self):
        from daponte import cfd_nozzle
        geo = cfd_nozzle.Geometry(0.02, 0.01, 0.02, 0.04, 0.08)
        with mock.patch("daponte.std_cfd.foam", return_value=(["true"], "/opt/openfoam/etc/bashrc")):
            # a back pressure above the supply: nothing can flow, and the run refuses before calling OpenFOAM
            self.assertEqual(raised(cfd_nozzle.run, geo, 1e5, 300, 2e5, 60, 5), "CFD_SOLVER_FAILED")

    def test_fea_codes(self):
        from daponte import std_fea
        self.assertEqual(raised(std_fea.study, "static", None, [], [], 5.0, 1, 1.5, 0.05), "FEA_UNDERCONSTRAINED")
        with mock.patch.object(std_fea, "_mesh_once", side_effect=Exception("Invalid boundary mesh")):
            self.assertEqual(raised(std_fea._mesh, None, 5.0, Path("part.step")), "FEA_SOLVER_FAILED")

    def test_chip_codes(self):
        """std.chip is written in Da Ponte (item 178i): one LEF file where two are needed, and a source Yosys cannot
        read."""
        from daponte.driver import check_file, evaluate
        from daponte.std_tool import found

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "m.dp"
            (Path(tmp) / "tech.lef").write_text("VERSION 5.8 ;\n", encoding="utf-8")
            (Path(tmp) / "x.v").write_text("module x(input a, output b); assign b = a; endmodule\n", encoding="utf-8")
            src.write_text('module m {\n    import std.chip as chip;\n    export const c = chip.design(name: "x", '
                           'sources: ["x.v"], top: "x", period: 1 ns, lefs: ["tech.lef"]);\n}\n', encoding="utf-8")
            r = check_file(src)
            self.assertTrue(r.ok, [d.render() for d in r.diags])
            evaluate(r)
            self.assertIn("CHIP_INVALID", r.diags.codes())
            if not all(found(t, True) for t in ("yosys", "iverilog", "vvp", "sta", "verilator")):
                return
            (Path(tmp) / "top.v").write_text("module top(input a, output b); assign b = a endmodule\n", encoding="utf-8")
            src.write_text('module m {\n    import std.chip as chip;\n    export const c = chip.implement(chip.design('
                           'name: "top", sources: ["top.v"], top: "top", period: 1 ns));\n}\n', encoding="utf-8")
            r = check_file(src)
            evaluate(r)
            self.assertIn("CHIP_TOOL_FAILED", r.diags.codes())

    def test_slicer_failure(self):
        from daponte import std_print3d
        failed = types.SimpleNamespace(returncode=1, stdout="", stderr="Objects could not fit on the bed")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(std_print3d, "slicer_path", return_value="prusa-slicer"), \
                mock.patch("daponte.std_cad.export", return_value=[Path(tmp) / "part.stl"]), \
                mock.patch.object(std_print3d, "config_ini", return_value=""), \
                mock.patch.object(std_print3d.subprocess, "run", return_value=failed):
            job = types.SimpleNamespace(part=None)
            self.assertEqual(raised(std_print3d.slice_job, job, Path(tmp) / "part"), "BACKEND_FAILED")

    def test_sim_codes(self):
        from daponte import std_sim
        if not std_sim.available():
            self.skipTest("MuJoCo is not installed")
        self.assertEqual(raised(std_sim._load, "<mujoco><bad/></mujoco>"), "SIM_EXPORT_INVALID")
        import mujoco
        import test_sim as ts

        def blow_up(m, d):
            d.qpos[0] = math.nan
        with mock.patch.object(mujoco, "mj_step", side_effect=blow_up):
            self.assertEqual(codes(ts.sim("export const x = sim.hold(m.arm, [90 deg, 0 deg], duration: 0.05 s, "
                                          "kp: 200 [N*m/rad]);")), ["SIM_UNSTABLE"])


class Commands(unittest.TestCase):
    """Codes from packages, extensions, PCB refresh, teaching and tests."""

    def test_package_codes(self):
        from daponte import package
        from daponte.driver import check_file
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lib").mkdir()
            (root / "lib" / "daponte.toml").write_text('[package]\nname = "lib"\nversion = "0.1.0"\n'
                                                     'edition = "robotics-1"\n', encoding="utf-8")
            problems, _ = package.check(root / "lib")
            self.assertIn("PACKAGE_INCOMPLETE", [p.code for p in problems])  # no entry file
            app = root / "app"
            (app / "src").mkdir(parents=True)
            (app / "daponte.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                                            'entry = "src/main.dp"\n\n[dependencies]\nm = { path = "../missing" }\n',
                                            encoding="utf-8")
            (app / "src" / "main.dp").write_text("module main {\n    import m;\n}\n", encoding="utf-8")
            self.assertIn("PACKAGE_NOT_FOUND", check_file(app / "src" / "main.dp").diags.codes())

    def test_extension_conflict(self):
        from daponte.driver import check_file
        sample = ROOT / "examples" / "tendon_routing"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("one", "two"):  # two copies of one extension package, both named tendon
                shutil.copytree(sample, root / name, ignore=shutil.ignore_patterns("tests"))
            app = root / "app"
            (app / "src").mkdir(parents=True)
            (app / "daponte.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                                            'entry = "src/main.dp"\n\n[dependencies]\na = { path = "../one" }\n'
                                            'b = { path = "../two" }\n', encoding="utf-8")
            (app / "src" / "main.dp").write_text(textwrap.dedent("""\
                module main {
                    @mechanics module x {
                        import a.routing as ra;
                        import b.routing as rb;
                    }
                }
                """), encoding="utf-8")
            old = os.environ.get("DAPONTE_HOME")
            os.environ["DAPONTE_HOME"] = str(root / "home")
            try:
                from daponte import extensions
                from daponte.loader import Loader
                # activation pins the plugin's content, which the two copies share: both are now active
                extensions.activate(Loader().read_manifest(root / "one").extension)
                self.assertIn("EXTENSION_CONFLICT", check_file(app / "src" / "main.dp").diags.codes())
            finally:
                if old is None:
                    os.environ.pop("DAPONTE_HOME", None)
                else:
                    os.environ["DAPONTE_HOME"] = old

    def test_pcb_refresh_codes(self):
        import pcb_fixture
        from daponte.pcb_refresh import extract, refresh
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pcb_fixture.make(root)
            src = next(root.rglob("*.kicad_pcb"))
            self.assertEqual(raised(refresh, src, root / "snapshot", "board", fail_after_write=True),
                             "PCB_ADAPTER_UNAVAILABLE")
            bare = root / "bare.kicad_pcb"
            bare.write_text("(kicad_pcb (general))", encoding="utf-8")
            self.assertEqual(raised(extract, bare, root / "models"), "PCB_COVERAGE_INCOMPLETE")

    def test_teach_needs_joint_streams(self):
        from daponte import teach
        log = types.SimpleNamespace(streams={"t": []}, path=Path("bench.vlog"))
        self.assertEqual(raised(teach.joint_streams, log, ["shoulder", "elbow"]), "TEACH_INPUT_INVALID")

    def test_dependency_failed(self):
        from daponte import testing
        from daponte.evaluator import DependencyFailed, Evaluator
        r = check_text(wrap('    import std.test as t;\n    export const ok = t.expect(1 mm < 2 mm, "fine");')
                       .replace("module t {", "@test module t {"))
        self.assertTrue(r.ok, r.diags.codes())

        def fail(self, sym):  # a dependency failed without leaving its own diagnostic behind
            raise DependencyFailed(sym)
        with mock.patch.object(Evaluator, "const", fail):
            outcomes = testing.run(r)
        self.assertTrue(outcomes and all(o.message.startswith("INTERNAL_ERROR") and o.status == "unknown"
                                         for o in outcomes), outcomes)


class Registry(unittest.TestCase):
    def test_every_registered_code_appears_in_a_test(self):
        text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("*.py"))
        text += "".join(p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "benchmarks").rglob("*")
                        if p.is_file() and p.suffix in (".py", ".dp", ".json", ".txt", ".md"))
        text += (ROOT / "examples" / "mistakes.dp").read_text(encoding="utf-8")
        untested = sorted(c for c in CODES if not re.search(rf"\b{c}\b", text))
        self.assertEqual(untested, [], "add a test that triggers each of these codes")


if __name__ == "__main__":
    unittest.main()
