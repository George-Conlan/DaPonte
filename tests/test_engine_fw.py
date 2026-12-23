"""Engine ECU firmware (item 177h). The generated crank decoder and event planner match their Python twins event for
event (compiled with the host's g++); at a steady speed every spark, dwell and injection falls where the crank's
geometry says it must, sequential with a cam pulse and every revolution without one; the checks refuse what the board
cannot do; and, with PlatformIO installed, the project builds for the ESP32-S3."""

import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import engine_fw as E
from test_firmware import _platformio_ready

FIRING = [1, 3, 7, 8, 6, 2, 4, 5]  # an LS V8
TDC = [FIRING.index(c + 1) * 90.0 for c in range(8)]

ECU = """export @control(rate: 200 Hz, max_input_age: 20 ms) module ecu {
    import std.control as control;
    export record Input { speed: AngularVelocity; map: Pressure; clt: Temperature; tps: Scalar; lambda: Scalar;
                          age: Time; }
    export record Command { pulse: Time; advance: Angle; COMMAND_EXTRA }
    export record State { trim: Scalar; }
    export record Step { state: State; command: Command; stale: Bool; }
    export const initial = State(trim: 0.0);
    export fn tick(state: State, input: Input) -> Step {
        const load = input.map / 100 kPa;
        const warm = if input.clt < 333.15 K { 1.2 } else { 1.0 };
        const trim = state.trim + 0.01 * (input.lambda - 1.0);
        return Step(state: State(trim: trim), stale: false,
                    command: Command(pulse: 2 ms + 6 ms * load * warm * (1.0 + trim), advance: 10 deg + 20 deg * (1.0 - load)
                                     COMMAND_FILL));
    }
    export fn on_stale(state: State) -> Step =
        Step(state: state, stale: true, command: Command(pulse: 0 ms, advance: 10 deg STALE_FILL));
    export const artifact = control.controller();
}
export @device module board {
    import std.firmware as fw;
    export const ecu_fw = fw.engine(name: "v8_ecu", board: "esp32-s3-devkitc-1", controller: ecu.artifact,
        crank: fw.crank(pin: 40, teeth: 36, missing: 1, tdc: 90 deg) CAM,
        firing: FIRING_ORDER, injectors: [4, 5, 6, 7, 15, 16, 17, 18], coils: [11, 12, 13, 14, 42, 48, 47, 21],
        pump: 41, sensors: SENSORS);
}"""

SENSORS = ('[fw.linear(field: "map", pin: 8, v_lo: 0.5 V, v_hi: 4.5 V, lo: 20 kPa, hi: 250 kPa, divider: 0.6), '
           'fw.thermistor(field: "clt", pin: 3, pullup: 2.49 kohm, r25: 2.8 kohm, beta: 3450), '
           'fw.linear(field: "tps", pin: 10, v_lo: 0.5 V, v_hi: 4.5 V, lo: 0, hi: 1, divider: 0.6), '
           'fw.linear(field: "lambda", pin: 1, v_lo: 0 V, v_hi: 5 V, lo: 0.68, hi: 1.36, divider: 0.6), '
           'fw.linear(field: "lambda", pin: 2, v_lo: 0 V, v_hi: 5 V, lo: 0.68, hi: 1.36, divider: 0.6)]')


def src(cam=", cam: 39", firing="[1, 3, 7, 8, 6, 2, 4, 5]", sensors=SENSORS, command="", fill="", stale_fill="") -> str:
    return wrap(ECU.replace("CAM", cam).replace("FIRING_ORDER", firing).replace("SENSORS", sensors)
                .replace("COMMAND_EXTRA", command).replace("COMMAND_FILL", fill).replace("STALE_FILL", stale_fill))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


# ------------------------------------------------------------------ a wheel turning


def wheel_edges(rpm: float, revs: int, teeth=36, missing=1, cam=True, start_rev=-3, jitter=None):
    """[(kind, time us)] for a crank at `rpm`: 'E' for each tooth, 'C' for the cam pulse half way round each
    revolution before an even one (the even revolutions are the ones whose cylinder 1 TDC is on compression).
    Crank angle 0 is the first tooth after the gap of revolution 0."""
    us_per_deg = 60e6 / rpm / 360.0
    out = []
    for r in range(start_rev, start_rev + revs):
        for k in range(teeth - missing):
            a = 360.0 * r + 360.0 / teeth * k
            out.append(("E", a))
        if cam and r % 2 != 0:
            out.append(("C", 360.0 * r + 180.0))
    out.sort(key=lambda e: e[1])
    t0 = out[0][1]
    res = []
    for kind, a in out:
        t = (a - t0) * us_per_deg + (jitter() if jitter and kind == "E" else 0.0)
        res.append((kind, int(round(t)), a))
    return res, t0, us_per_deg


def twin_trace(edges, cam, cmd, n_cyl=8, tdc_of=TDC, tdc=90.0, inject_end=360.0, dwell_us=3000.0):
    """The Python twin's output for the same lines the C++ driver prints."""
    d = E.Decoder(36, 1, tdc, cam)
    lines = []
    for kind, t, _ in edges:
        if kind == "C":
            d.cam_seen = True
            continue
        pulse, adv, fuel = cmd(t)
        s = d.edge(t)
        lines.append(f"S {int(s)} {format(d.angle(), '.17g')} {format(d.us_per_deg(), '.17g')} "
                     f"{format(d.window(), '.17g')} {format(d.speed(), '.17g')}")
        if s:
            for at, o, lv in E.plan(tdc_of, d.cycle, inject_end, dwell_us, d.angle(), d.us_per_deg(), d.window(), t,
                                    pulse, adv, fuel):
                lines.append(f"V {at} {o} {lv}")
    return lines


DRIVER = r"""#include "daponte_engine.hpp"
#include <cstdio>
int main() {
    daponte_engine::Decoder w;
    int teeth, missing, cam, n;
    double tdc, inject_end, dwell, T[12];
    if (scanf("%d %d %lf %d %d %lf %lf", &teeth, &missing, &tdc, &cam, &n, &inject_end, &dwell) != 7) return 1;
    for (int i = 0; i < n; i++) if (scanf("%lf", &T[i]) != 1) return 1;
    w.init(teeth, missing, tdc, cam != 0);
    char c;
    while (scanf(" %c", &c) == 1) {
        if (c == 'C') { w.cam_seen = true; continue; }
        unsigned now; double pulse, adv; int fuel;
        if (scanf("%u %lf %lf %d", &now, &pulse, &adv, &fuel) != 4) return 1;
        bool s = w.edge(now);
        printf("S %d %.17g %.17g %.17g %.17g\n", (int)s, w.angle(), w.us_per_deg(), w.window(), w.speed());
        if (s) {
            daponte_engine::Event ev[48];
            int k = daponte_engine::plan(T, n, w.cycle, inject_end, dwell, w.angle(), w.us_per_deg(), w.window(), now,
                                       pulse, adv, fuel != 0, ev);
            for (int i = 0; i < k; i++) printf("V %u %d %d\n", ev[i].at, (int)ev[i].out, (int)ev[i].level);
        }
    }
    return 0;
}
"""


def off_by(a, cycle=720.0):
    """How far an angle in [0, cycle) is from 0, round the cycle."""
    return min(a, cycle - a)


def cmd_steady(t):
    return 6000.0, 25.0, True


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class TwinMatchesTheBoard(unittest.TestCase):
    """The header the board runs against its Python twin, line for line."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "daponte_engine.hpp").write_text(E.HEADER, encoding="utf-8")
        (d / "main.cpp").write_text(DRIVER, encoding="utf-8")
        cls.exe = d / "drive.exe"
        cxx = shutil.which("g++") or shutil.which("clang++")
        subprocess.run([cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(d), str(d / "main.cpp"),
                        "-o", str(cls.exe)], check=True, capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_board(self, edges, cam, cmd):
        lines = [f"36 1 90 {int(cam)} 8 360 3000", " ".join(repr(x) for x in TDC)]
        for kind, t, _ in edges:
            if kind == "C":
                lines.append("C")
            else:
                p, a, f = cmd(t)
                lines.append(f"E {t} {p!r} {a!r} {int(f)}")
        done = subprocess.run([str(self.exe)], input="\n".join(lines) + "\n", capture_output=True, text=True, check=True)
        return done.stdout.splitlines()

    def test_steady_with_a_cam(self):
        edges, _, _ = wheel_edges(3000, 12)
        self.assertEqual(self.run_board(edges, True, cmd_steady), twin_trace(edges, True, cmd_steady))

    def test_accelerating_with_a_changing_command_and_no_cam(self):
        random.seed(17)
        edges, _, _ = wheel_edges(1200, 30, cam=False, jitter=lambda: random.uniform(-3, 3))
        cmd = lambda t: (2000.0 + t % 7000, 5.0 + (t % 3000) / 100.0, t % 5 != 0)  # noqa: E731
        board = self.run_board(edges, False, cmd)
        self.assertEqual(board, twin_trace(edges, False, cmd))
        self.assertTrue(any(line.startswith("V") for line in board))


class WhereTheEventsFall(unittest.TestCase):
    """At a steady speed, each event lands at the crank angle the geometry gives it."""

    def events(self, cam, rpm=3000.0, pulse=6000.0, adv=25.0):
        edges, t0, usd = wheel_edges(rpm, 16, cam=cam)
        d = E.Decoder(36, 1, 90.0, cam)
        ev = []
        for kind, t, _ in edges:
            if kind == "C":
                d.cam_seen = True
            elif d.edge(t):
                ev += E.plan(TDC, d.cycle, 360.0, 3000.0, d.angle(), d.us_per_deg(), d.window(), t, pulse, adv, True)
        return sorted(ev), t0, usd

    def crank_at(self, t, t0, usd):
        return t / usd + t0  # crank degrees (0: the first tooth of revolution 0)

    def test_sequential_spark_and_fuel(self):
        ev, t0, usd = self.events(cam=True)
        for i in range(8):
            coil, inj = [e for e in ev if e[1] == 8 + i], [e for e in ev if e[1] == i]
            sparks = []
            for k, (t, _, lv) in enumerate(coil):
                if lv == 1:
                    off = next(e for e in coil[k + 1:] if e[2] == 0)  # the spark, before the backstop
                    self.assertAlmostEqual(off[0] - t, 3000.0, delta=5)  # dwell
                    sparks.append(off[0])
            self.assertGreaterEqual(len(sparks), 4)
            for s in sparks:  # 25 deg before this cylinder's compression TDC (90 deg after the wheel's first tooth)
                a = self.crank_at(s, t0, usd)
                self.assertLess(off_by((a - 90.0 - TDC[i] + 25.0) % 720.0), 0.05, f"cylinder {i + 1}")
            gaps = [b - a for a, b in zip(sparks, sparks[1:])]
            self.assertTrue(all(abs(g - 720 * usd) < 3 for g in gaps), gaps)  # once a cycle
            ons = [e for e in inj if e[2] == 1]
            offs = [e for e in inj if e[2] == 0]
            for on, off in zip(ons, offs):
                self.assertEqual(off[0] - on[0], 6000)  # the pulse
                end = self.crank_at(off[0], t0, usd)  # injection ends 360 deg before compression TDC
                self.assertLess(off_by((end - 90.0 - TDC[i] + 360.0) % 720.0), 0.5)  # timed over ~100 deg

    def test_firing_order(self):
        ev, _, _ = self.events(cam=True)
        sparks = []
        for i in range(8):
            coil = [e for e in ev if e[1] == 8 + i]
            sparks += [(next(e for e in coil[k + 1:] if e[2] == 0)[0], i + 1) for k, e in enumerate(coil) if e[2] == 1]
        order = [c for _, c in sorted(sparks)]
        first = order.index(1)
        self.assertEqual(order[first:first + 8], FIRING)

    def test_wasted_spark_without_a_cam(self):
        ev, _, usd = self.events(cam=False)
        for i in range(8):
            ons = [e[0] for e in ev if e[1] == 8 + i and e[2] == 1]
            self.assertTrue(all(abs((b - a) - 360 * usd) < 3 for a, b in zip(ons, ons[1:])))  # every revolution
            inj = [e for e in ev if e[1] == i]
            self.assertTrue(all(off[0] - on[0] == 3000 for on, off in zip(inj[0::2], inj[1::2])))  # half the pulse

    def test_a_long_pulse_is_held_to_its_window(self):
        ev, _, usd = self.events(cam=True, rpm=6000, pulse=30000.0)  # 30 ms at 6000 rpm: more than a cycle
        inj = [e for e in ev if e[1] == 0]
        # (the decoder measures a tooth in whole microseconds: 278 us for 277.8)
        self.assertAlmostEqual(inj[1][0] - inj[0][0], E.MAX_DUTY * 720 * usd, delta=E.MAX_DUTY * 720 * 0.05)

    def test_noise_loses_the_wheel_until_it_is_found_again(self):
        d = E.Decoder(36, 1, 90.0, False)
        edges, _, _ = wheel_edges(3000, 4, cam=False)
        times = [t for k, t, _ in edges if k == "E"]
        for t in times:
            d.edge(t)
        self.assertTrue(d.synced)
        mid = (times[-1] + times[-2]) // 2
        d.edge(mid)  # a spurious edge between two teeth: too many teeth before the gap
        last = times[-1]
        for k in range(40):
            d.edge(last + 333 * (k + 1))
        self.assertFalse(d.synced)


class Checks(unittest.TestCase):
    def test_a_v8_ecu(self):
        fw = values(src())["board.ecu_fw"]
        self.assertEqual((fw.firing, fw.cam, fw.pump, fw.crank.teeth), (FIRING, 39, 41, 36))
        self.assertEqual(fw.tdc_degs(), TDC)
        files = E.engine_project(fw, fw.ck)
        main = files["src/main.cpp"]
        self.assertIn("input.lambda = (linear(1, 0.0, 5.0, 0.68, 1.36, 0.6) + linear(2, 0.0, 5.0, 0.68, 1.36, 0.6)) / 2.0;",
                      main)  # the two banks' O2 sensors, averaged
        self.assertIn("input.clt = thermistor(3, 2490.0, 2800.0, 3450.0);", main)
        self.assertIn("firing order 1-3-7-8-6-2-4-5", main)
        self.assertIn("include/daponte_engine.hpp", files)

    def test_wasted_spark(self):
        fw = values(src(cam=""))["board.ecu_fw"]
        self.assertIsNone(fw.cam)
        self.assertIn("wasted spark", E.engine_project(fw, fw.ck)["src/main.cpp"])

    def test_refusals(self):
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(src(firing="[1, 3, 7, 8, 6, 2, 4, 4]")))  # 5 missing
        self.assertIn("FIRMWARE_MISMATCH", codes(src(firing="[1, 3, 7, 8, 6, 2, 4, 5, 9]")))  # 9 for 8 pins
        self.assertIn("FIRMWARE_PIN_INVALID", codes(src(cam=", cam: 41")))  # the pump's pin
        no_tps = SENSORS.replace('fw.linear(field: "tps", pin: 10, v_lo: 0.5 V, v_hi: 4.5 V, lo: 0, hi: 1, divider: 0.6), ',
                                 "")
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(src(sensors=no_tps)))  # nothing gives Input.tps
        hot = SENSORS.replace("lo: 20 kPa, hi: 250 kPa, divider: 0.6", "lo: 20 kPa, hi: 250 kPa")
        self.assertIn("FIRMWARE_PIN_INVALID", codes(src(sensors=hot)))  # 4.5 V on a 3.3 V pin
        wrong = SENSORS.replace("lo: 20 kPa, hi: 250 kPa", "lo: 20 mm, hi: 250 mm")
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(src(sensors=wrong)))  # MAP in mm
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(src(command="horn: Bool;", fill=", horn: false",
                                                              stale_fill=", horn: false")))  # nothing takes it
        self.assertEqual(codes(src(command="fuel_cut: Bool; pump: Bool;", fill=", fuel_cut: false, pump: true",
                                   stale_fill=", fuel_cut: true, pump: false")), [])

    def test_a_wheel_that_cannot_be(self):
        bad = src().replace("teeth: 36, missing: 1", "teeth: 36, missing: 12")
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(bad))


@unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
class BuildsOnTheToolchain(unittest.TestCase):
    def test_esp32_s3(self):
        r = check_text(src(command="fuel_cut: Bool; pump: Bool;", fill=", fuel_cut: false, pump: true",
                           stale_fill=", fuel_cut: true, pump: false"))
        fw = {s.qualified: x for s, x in evaluate(r).values}["board.ecu_fw"]
        with tempfile.TemporaryDirectory() as d:
            for rel, text in E.engine_project(fw, r.checker).items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1800)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
