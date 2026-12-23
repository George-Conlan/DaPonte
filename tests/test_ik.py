"""Inverse kinematics on the robot (roadmap item 150). The solver's answers put the tool where it was asked (checked
with the robot's own forward kinematics, not the solver's); the generated C++ takes the same steps as the Python
twin (compiled with the host's g++); ik.check measures convergence; and a body board built with ik: solves reach
commands, with a client that sends them, building on the ESP32 and Uno toolchains when they are installed."""

import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import body_link, ik_code
from daponte.body_firmware import body_project
from daponte.std_kinematics import TreeVal
from test_boards import UNO, _platform, model as body_model


def tree_src(body: str) -> str:
    return wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.kinematics as kin;
    import std.ik as ik;
    fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [60 mm, y, 0 mm], rotate: rot_z(30 deg),
        tool: [80 mm, 0 mm, 0 mm],
        joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -45 deg, upper: 45 deg),
                 mech.revolute("thigh", axis: "y", offset: [30 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg),
                 mech.revolute("shin", axis: "y", offset: [60 mm, 0 mm, 0 mm], lower: -140 deg, upper: 15 deg)]);
    export const robot = kin.tree(base: base, body_mass: 1 kg, branches: [leg("a", 40 mm), leg("b", -40 mm)]);
    export const foot = ik.solver(robot, branch: "a");
    BODY
}""".replace("BODY", body))


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Solver(unittest.TestCase):
    def setUp(self):
        self.v = values(tree_src(""))
        self.s = self.v["m.foot"]

    def test_answers_put_the_foot_there(self):
        tree: TreeVal = self.v["m.robot"]
        random.seed(5)
        mov = self.s.chain.movable
        for _ in range(100):
            q = [random.uniform(j.lo, j.hi) for j in mov]
            p = ik_code.forward(self.s.chain, q)[0]
            seed = [min(max(x + random.uniform(-0.3, 0.3), j.lo), j.hi) for x, j in zip(q, mov)]
            got, _, ok, _ = ik_code.solve(self.s.chain, p, seed)
            self.assertTrue(ok)
            tip = tree.frames(got + [0.0, 0.0, 0.0])["a"][3]  # the tree's own forward kinematics
            self.assertLess(math.dist(tip, p), 0.0005 + 1e-12)

    def test_language_level(self):
        v = values(tree_src("""export const there = ik.solve(foot, target: [174.8 mm, 136.4 mm, 20.5 mm], seed: [0 deg, 20 deg, -60 deg]);
    export const reached = there.reached;
    export const far = ik.solve(foot, target: [900 mm, 0 mm, 0 mm]);
    export const ok = ik.check(foot, samples: 300);
    export const hurried = ik.check(foot, samples: 300, spread: 60 deg);
    export const rushed = ik.solver(robot, branch: "b", iterations: 2);
    export const too_few = ik.check(rushed, samples: 100);
    export const n = foot.joints;"""))
        self.assertTrue(v["m.reached"])
        self.assertLess(math.dist([c.n for c in v["m.there"].daponte_member("point")], (0.1748, 0.1364, 0.0205)), 0.0005)
        self.assertFalse(v["m.far"].reached)
        self.assertEqual(v["m.ok"].status, "pass")
        self.assertEqual(v["m.too_few"].status, "fail")
        self.assertEqual(v["m.n"].n, 3)
        self.assertIn("from the joints' midpoints", v["m.hurried"].daponte_fmt() if hasattr(v["m.hurried"], "daponte_fmt")
                      else str(v["m.hurried"].message))

    def test_refusals(self):
        self.assertIn("IK_INVALID", codes(tree_src("export const all = ik.solver(robot);")))
        self.assertIn("IK_INVALID", codes(tree_src("export const nope = ik.solver(robot, branch: \"c\");")))
        self.assertIn("IK_INVALID", codes(tree_src("export const q = ik.solve(foot, target: [0 mm, 0 mm, 0 mm], "
                                                   "seed: [0 deg]);")))
        self.assertIn("TYPE_MISMATCH", codes(tree_src("export const q = ik.solve(robot, target: [0 mm, 0 mm, 0 mm]);")))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class SameStepsInCpp(unittest.TestCase):
    def test_generated_solver_matches_the_twin(self):
        s = values(tree_src(""))["m.foot"]
        ch = s.chain
        random.seed(9)
        cases = []
        for _ in range(40):
            q = [random.uniform(j.lo, j.hi) for j in ch.movable]
            p = ik_code.forward(ch, q)[0]
            seed = [random.uniform(j.lo, j.hi) for j in ch.movable]
            cases.append((p, seed))
        cases.append(((0.9, 0.0, 0.0), [0.0, 0.0, 0.0]))  # out of reach
        rows = ",\n".join("{{%r, %r, %r}, {%r, %r, %r}}" % (*p, *sd) for p, sd in cases)
        harness = """#include <stdio.h>
#include "daponte_ik_a.hpp"
struct Case { double p[3], seed[3]; };
static const Case CASES[] = {
%s
};
int main() {
    for (unsigned k = 0; k < sizeof CASES / sizeof CASES[0]; k++) {
        double q[3], err; int it;
        bool ok = daponte_ik_a::solve(CASES[k].p, CASES[k].seed, q, &it, &err);
        printf("%%d %%d %%.17g %%.17g %%.17g %%.17g\\n", ok, it, q[0], q[1], q[2], err);
    }
}
""" % rows
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_ik_a.hpp").write_text(ik_code.header(ch, "daponte_ik_a"), encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-O0", "-ffp-contract=off", "-o", str(Path(d, "h")),
                            str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(len(out), len(cases))
        for (p, seed), line in zip(cases, out):
            f = line.split()
            q, it, ok, err = ik_code.solve(ch, p, seed)
            self.assertEqual((int(f[0]), int(f[1])), (int(ok), it))
            for a, b in zip(q + [err], f[2:]):
                self.assertAlmostEqual(a, float(b), places=10)


def body_with_ik(**kw) -> str:
    src = body_model(**kw)
    src = src.replace("    import std.kinematics as kin;\n", "    import std.kinematics as kin;\n    import std.ik as ik;\n", 1)
    src = src.replace("branches: [leg(\"a\", 40 mm), leg(\"b\", -40 mm)]);",
                      "branches: [leg(\"a\", 40 mm), leg(\"b\", -40 mm)]);\n"
                      "    export const foot_a = ik.solver(robot, branch: \"a\");\n"
                      "    export const foot_b = ik.solver(robot, branch: \"b\");")
    return src.replace("system: system,", "system: system, ik: [m.foot_a, m.foot_b],")


class OnTheBody(unittest.TestCase):
    def build(self, **kw):
        r = check_text(body_with_ik(**kw))
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["d.body"]
        return fw, body_project(fw, r.checker)

    def test_reach_is_generated(self):
        fw, files = self.build()
        main = files["src/main.cpp"]
        self.assertIn("daponte_ik_a::solve(goal, seed, q, 0, 0)", main)
        self.assertIn("REACH_COUNT = 6", main)
        self.assertIn("include/daponte_ik_b.hpp", files)

    def test_the_client_sends_reach(self):
        _, files = self.build()
        with tempfile.TemporaryDirectory() as d:
            sys.path.insert(0, d)
            try:
                Path(d, "toy_link.py").write_text(files["brain/toy_link.py"], encoding="utf-8")
                import importlib
                mod = importlib.import_module("toy_link")
                importlib.reload(mod)
                body = mod.Body()
                pts = {"a": (0.1, 0.05, -0.02), "b": (0.1, -0.05, -0.02)}
                self.assertEqual(body.reach(pts), body_link.command([0.1, 0.05, -0.02, 0.1, -0.05, -0.02], "reach",
                                                                    seq=1))
                with self.assertRaises(mod.MissingJoint):
                    body.reach({"a": (0.1, 0.0, 0.0)})
            finally:
                sys.path.remove(d)
                sys.modules.pop("toy_link", None)

    def test_a_solver_from_another_robot(self):
        src = body_with_ik().replace('kin.branch(name, mount', 'kin.branch(name + "x", mount', 1)
        src = src.replace('ik.solver(robot, branch: "a")', 'ik.solver(robot, branch: "ax")').replace(
            'ik.solver(robot, branch: "b")', 'ik.solver(robot, branch: "bx")')
        self.assertTrue(codes(src))  # the system's bindings no longer match either: some error

    def test_one_joint_two_chains(self):
        src = body_with_ik().replace("ik: [m.foot_a, m.foot_b]", "ik: [m.foot_a, m.foot_a]")
        self.assertIn("FIRMWARE_MISMATCH", codes(src))

    @unittest.skipUnless(_platform("espressif32"), "PlatformIO's espressif32 platform is not installed")
    def test_builds_on_an_esp32(self):
        self.compile(board="esp32-s3-devkitc-1", pins="[4]",
                     outputs="[fw.stepper_out(channel: 0, step: 5, dir: 6), fw.dc_out(channel: 0, pwm: 7, dir: 15, "
                             "a: 16, b: 21)]", buses='[fw.bus(tx: 17, rx: 18, protocol: "feetech_sts")]')

    @unittest.skipUnless(_platform("atmelavr"), "PlatformIO's atmelavr platform is not installed")
    def test_builds_on_an_uno(self):
        self.compile(**UNO)

    def compile(self, **kw):
        _, files = self.build(**kw)
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1800)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
