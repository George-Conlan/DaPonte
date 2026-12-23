"""The device back end written in Da Ponte (compiler/src/device.dp; roadmap item 178l, its device half).

`daponte compile` writes a source's device code with the compiler written in Da Ponte: the header, the runtime it
includes and the messages, the same as the Python back end (ir.py + cpp.py) writes them, byte for byte. What it
cannot compile yet is refused by name (NOT_COMPILED), and `daponte compile` then uses the Python back end: a
constant only the host can work out (the evaluator in Da Ponte is still to come), a generic function, a function that
declares local functions."""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]

# every form of device code: records, enums, options, results, matches (in and out of functions), loops over
# ranges and lists, branches, Int arithmetic, powers, bit tools, messages, a record built from another
EVERYTHING = """module features {
    export enum Mode { idle, run, fault }
    export record Pose { x: Length; y: Length; heading: Angle; }
    export record Step { state: Pose; mode: Mode; note: Text; }

    const origin = Pose(x: 0 m, y: 0 m, heading: 0 deg);
    const gains = [0.5, 1.5, 2];
    const limit: Option<Length> = some(2 m);
    const nothing_yet: Option<Length> = none;
    const reading: Result<Length, Int> = ok(3 mm);
    const broken: Result<Length, Int> = err(7);
    const counts = [1, 2, 3];
    const total = 2 ^ 10;
    const area = (3 m) ^ 2;
    const tilt = -5 deg;
    const temp = 20 degC;
    const flags = bit_and(12, 10) + bit_or(1, 4) + shift_left(1, 3) - shift_right(64, 2);

    /// The smaller of a length and an optional limit.
    fn clamp(v: Length, hi: Option<Length>) -> Length = match hi {
        some(h) => if v > h { h } else { v },
        none => v,
    };

    fn moved(p: Pose, by: Length) -> Pose = Pose(p, x: p.x + by);

    fn mode_word(m: Mode) -> Text = match m {
        Mode.idle => "idle",
        Mode.run => "running \\"fast\\"",
        _ => "stopped",
    };

    fn score(xs: Array<Scalar>, n: Int) -> Scalar {
        var s = 0.0;
        for x in xs { s = s + x; }
        for i in 0..n {
            if i % 2 == 0 { s = s + 1.0; } else { s = s - 0.5; }
        }
        const k = n * 3 - 1;
        if k > 4 { s = s * 2.0; }
        return s + sqrt(abs(-4.0)) + (k / 2) + radians(atan2(1.0, 1.0));
    }

    fn value_of(r: Result<Length, Int>) -> Length = match r {
        ok(v) => v,
        err(code) => code * 1 mm,
    };

    fn step(s: Pose, m: Mode) -> Step = Step(state: moved(s, 1 cm), mode: m, note: mode_word(m));

    const first_step = step(origin, Mode.run);
    const clamped = clamp(5 m, 2 m);
    const read = value_of(reading) + value_of(broken);
    const chosen = match nothing_yet { some(v) => v, none => 1 m };
    const scored = score([1.0, 2.0], 3);
    const words = "joined " + "on the host";
}
"""

CONTROLLER = """module c {
    record State { n: Int; }
    record Input { x: Scalar; age: Time; }
    record Step { state: State; out: Scalar; }

    @control(rate: 200 Hz, max_input_age: 20 ms) module loop {
        export const initial = State(n: 0);
        export fn tick(state: State, input: Input) -> Step = Step(state: State(n: state.n + 1), out: input.x * 2.0);
        export fn on_stale(state: State) -> Step = Step(state: state, out: 0.0);
    }
}
"""

HOST_VALUE = """module t {
    export @mechanics module m {
        import std.balance as bal;
        export const bot = bal.wheeled(body: 1.2 kg, height: 80 mm, wheel: 40 mm, wheels: 0.1 kg, max_torque: 0.6 [N*m]);
        export const k = bal.lqr(bot, rate: 200 Hz, position: 200 mm, speed: 0.5 [m/s], tilt: 5 deg, tilt_rate: 60 [deg/s]);
    }
    export module drive {
        const kx = m.k.position;
        export fn torque(x: Length) -> Torque = -(kx * x);
    }
}
"""


def compiled(f: Path, out: Path, *flags) -> tuple[int, str, dict]:
    """`daponte compile` of a source file: exit code, what it wrote out, and the files (line ends as the platform's)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = main(["compile", str(f), "--out", str(out), *flags])
    files = {p.name: p.read_bytes().replace(b"\r\n", b"\n") for p in out.iterdir()} if out.is_dir() else {}
    return rc, buf.getvalue(), files


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class NativeDevice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from daponte import native

        try:
            native.compiler()
        except native.NativeUnavailable as why:
            raise unittest.SkipTest(str(why))

    def assert_same(self, src: str):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text(src, encoding="utf-8")
            rc, said, mine = compiled(f, Path(tmp) / "native")
            prc, psaid, theirs = compiled(f, Path(tmp) / "python", "--python")
        self.assertEqual((rc, prc), (0, 0), said + psaid)
        self.assertEqual(sorted(mine), sorted(theirs))
        for name in theirs:
            self.assertEqual(mine[name].decode("utf-8"), theirs[name].decode("utf-8"), name)
        # the same report, but for where each file is
        self.assertEqual([x for x in said.splitlines() if not x.startswith("wrote ")],
                         [x for x in psaid.splitlines() if not x.startswith("wrote ")])
        return mine

    def test_every_form_the_same_as_python(self):
        files = self.assert_same(EVERYTHING)
        header = files["prog.hpp"].decode("utf-8")
        self.assertIn("daponte_match", header)  # a match outside a function: a named helper
        self.assertIn("// not compiled (host only): words:", header)
        self.assertIn('"running \\"fast\\""', files["prog.messages.json"].decode("utf-8"))

    def test_a_controller_the_same_as_python(self):
        files = self.assert_same(CONTROLLER)
        self.assertIn("struct loop_controller {", files["prog.hpp"].decode("utf-8"))

    def test_examples_the_same_as_python(self):
        for name in ("controller_math.dp", "quadcopter.dp", "scara_uno.dp", "cobot_cell.dp"):
            with self.subTest(name):
                self.assert_same((ROOT / "examples" / name).read_text(encoding="utf-8"))

    def test_a_value_only_the_host_works_out(self):
        """A constant the device code reads but only the host can work out (a balancing robot's LQR gain): the
        evaluator written in Da Ponte works it out and the header is Python's, to the character."""
        files = self.assert_same(HOST_VALUE)
        self.assertIn("static const double drive__kx", files["prog.hpp"].decode("utf-8"))

if __name__ == "__main__":
    unittest.main()
