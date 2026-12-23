"""A robot's system diagram (roadmap item 173d): sch.system draws the whole robot on one sheet from its own values
(firmware, remote, power circuit) and refuses to draw a power circuit that disagrees with the firmware's pins."""

import re
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import std_electrical as E
from daponte import system_diagram as SD
from daponte.evaluator import Q
from daponte.firmware import BOARDS, ServoOut

ROOT = Path(__file__).resolve().parents[1]
QUAD = re.sub(r"\n(    ///[^\n]*\n)*    export @electrical module wiring \{.*?\n    \}\n", "\n",
              (ROOT / "examples" / "quadruped_pico.dp").read_text(encoding="utf-8"), flags=re.S)
DEVICE = re.search(r"export @device module (\w+)", QUAD).group(1)
ARM = ROOT / "projects" / "arm" / "src" / "arm.dp"


def with_system(call):
    return QUAD.rstrip()[:-1] + f'''
    export @electrical module overview {{
        import std.schematic as sch;
        export const sheet = {call};
    }}
}}
'''


class Quadruped(unittest.TestCase):
    def test_every_servo_on_its_pin(self):
        v = values(with_system(f'sch.system({DEVICE}.pico, name: "quad_system", title: "Quadruped")'))
        d = v["overview.sheet"]
        self.assertEqual(len(d.actuators), 12)
        self.assertEqual([a.gpio for a in d.actuators], list(range(2, 14)))
        text = SD.svg(d)
        self.assertIn("GPIO2", text)
        self.assertIn("Power: not given", text)  # no circuit given: said, not invented
        self.assertTrue(text.startswith("<svg"))

    def test_the_diagram_command(self):
        import subprocess
        import sys
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "quad.dp"
            src.write_text(with_system(f'sch.system({DEVICE}.pico, name: "quad_system")'), encoding="utf-8")
            run = lambda f: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "daponte", "diagram", str(f), "--no-open", "--out", str(Path(tmp) / "out")],
                capture_output=True, text=True, encoding="utf-8", env={**__import__("os").environ,
                                                                       "PYTHONPATH": str(ROOT / "src")})
            p = run(src)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue((Path(tmp) / "out" / "quad_system.svg").exists())
            plain = Path(tmp) / "plain.dp"
            plain.write_text(QUAD, encoding="utf-8")
            p = run(plain)
            self.assertEqual(p.returncode, 1)
            self.assertIn("sch.system(", p.stderr)  # says what to write

    def test_wrong_arguments(self):
        r = check_text(with_system('sch.system(5 mm, name: "x")'))
        self.assertIn("TYPE_MISMATCH", r.diags.codes())
        r = check_text(with_system(f'sch.system({DEVICE}.pico, name: "x", power: 3 V)'))
        self.assertIn("TYPE_MISMATCH", r.diags.codes())


def _servo(field, gpio):
    return ServoOut(field, gpio, 500.0, 2500.0, -1.5, 1.5, 1, 0.0, 1.0, 50.0)


def _circuit(signal_pins):
    """A supply, a buck converter, a board and one servo per (board pin, servo name)."""
    v = lambda x, d: Q(x, d)  # noqa: E731
    from daponte import units

    V, A = units.dim(M=1, L=2, T=-3, I=-1), units.dim(I=1)
    supply = E.ElecPart("supply", {"out": E.PinDef("out", "power_out", {"voltage": v(12, V), "max_current": v(5, A)}),
                                   "gnd": E.PinDef("gnd", "ground", {})})
    buck = E.ElecPart("buck", {"vin": E.PinDef("vin", "power_in", {"min": v(7, V), "max": v(24, V), "draw": v(0, A)}),
                               "out": E.PinDef("out", "power_out", {"voltage": v(6, V), "max_current": v(5, A)}),
                               "gnd": E.PinDef("gnd", "ground", {})}, 0.9)
    board = E.ElecPart("board", {f"io{g}": E.PinDef(f"io{g}", "signal_out", {"level": v(3.3, V)})
                                 for g, _ in signal_pins} | {"gnd": E.PinDef("gnd", "ground", {})})
    wires = [E.Wire(E.PinRef(supply, "out"), E.PinRef(buck, "vin")), E.Wire(E.PinRef(supply, "gnd"), E.PinRef(buck, "gnd")),
             E.Wire(E.PinRef(buck, "gnd"), E.PinRef(board, "gnd"))]
    parts = [supply, buck, board]
    for g, name in signal_pins:
        s = E.ElecPart(name, {"vplus": E.PinDef("vplus", "power_in", {"min": v(4.8, V), "max": v(6, V), "draw": v(1, A)}),
                              "gnd": E.PinDef("gnd", "ground", {}),
                              "signal": E.PinDef("signal", "signal_in", {"max": v(5.5, V)})})
        parts.append(s)
        wires += [E.Wire(E.PinRef(board, f"io{g}"), E.PinRef(s, "signal")),
                  E.Wire(E.PinRef(buck, "out"), E.PinRef(s, "vplus")), E.Wire(E.PinRef(buck, "gnd"), E.PinRef(s, "gnd"))]
    return E.Circuit(parts, wires)


class Robot:
    def __init__(self, servos, servo_driver=None):
        self.servos, self.board, self.servo_driver = servos, BOARDS["pico"], servo_driver


def _driven(channels, i2c=True):
    """The circuit with a PCA9685 between the board and the servos: the board's I2C to it, its channels out."""
    from daponte import units

    V = units.dim(M=1, L=2, T=-3, I=-1)
    c = _circuit([(ch, name) for ch, name in channels])
    board = next(p for p in c.parts if p.name == "board")
    pca = E.ElecPart("PCA9685 servo driver",
                     {f"ch{k}": E.PinDef(f"ch{k}", "signal_out", {"level": Q(3.3, V)}) for k, _ in channels}
                     | {n: E.PinDef(n, "signal_in", {"max": Q(5.5, V)}) for n in ("sda", "scl")})
    board.pins.update({n: E.PinDef(n, "signal_out", {"level": Q(3.3, V)}) for n in ("sda", "scl")})
    wires = []
    for w in c.wires:  # move each servo's signal from the board to the driver's channel
        if w.a.part is board and w.a.pin.startswith("io"):
            w = E.Wire(E.PinRef(pca, "ch" + w.a.pin[2:]), w.b)
        wires.append(w)
    if i2c:
        wires += [E.Wire(E.PinRef(board, "sda"), E.PinRef(pca, "sda")), E.Wire(E.PinRef(board, "scl"), E.PinRef(pca, "scl"))]
    return E.Circuit(c.parts + [pca], wires)


class CrossChecks(unittest.TestCase):
    def test_agreeing(self):
        d = SD.build(Robot([_servo("a", 2), _servo("b", 3)]), "t", "t", power=_circuit([(2, "servo a"), (3, "servo b")]))
        self.assertEqual([a.part for a in d.actuators], ["servo a", "servo b"])
        self.assertEqual([a.rail for a in d.actuators], ["buck", "buck"])
        self.assertEqual(d.actuators[0].supply, (4.8, 6))
        self.assertIn("2 of 2", d.checks[0])
        self.assertIn("one common ground", d.checks[1])
        self.assertEqual({p.name: p.kind for p in d.power}, {"supply": "source", "buck": "converter"})
        self.assertIn("6 V rail", SD.svg(d))

    def test_a_pin_the_circuit_does_not_wire(self):
        with self.assertRaises(SD.DiagramError) as e:
            SD.build(Robot([_servo("a", 2), _servo("b", 4)]), "t", "t", power=_circuit([(2, "servo a"), (3, "servo b")]))
        self.assertIn("GPIO3", str(e.exception))  # the circuit's wire to a pin the firmware leaves alone

    def test_a_pin_the_firmware_does_not_drive(self):
        with self.assertRaises(SD.DiagramError) as e:
            SD.build(Robot([_servo("a", 2), _servo("b", 3)]), "t", "t", power=_circuit([(2, "servo a")]))
        self.assertIn("b on GPIO3", str(e.exception))


class ServoDriver(unittest.TestCase):
    def test_servos_on_its_channels(self):
        robot = Robot([_servo("a", 0), _servo("b", 1)], servo_driver=(8, 9, 0x40))
        d = SD.build(robot, "t", "t", power=_driven([(0, "servo a"), (1, "servo b")]))
        self.assertEqual([a.part for a in d.actuators], ["servo a", "servo b"])
        self.assertEqual((d.driver_part, d.board_part), ("PCA9685 servo driver", "board"))
        self.assertIn("2 of 2 servo driver channels", d.checks[0])
        sheet = SD.svg(d)
        self.assertIn("I2C 0x40", sheet)
        self.assertIn(">ch1<", sheet)

    def test_a_channel_the_firmware_does_not_drive(self):
        with self.assertRaises(SD.DiagramError) as e:
            SD.build(Robot([_servo("a", 0)], servo_driver=(8, 9, 0x40)), "t", "t",
                     power=_driven([(0, "servo a"), (1, "servo b")]))
        self.assertIn("nothing on channel 1", str(e.exception))

    def test_the_driver_not_wired_to_the_board(self):
        with self.assertRaises(SD.DiagramError) as e:
            SD.build(Robot([_servo("a", 0)], servo_driver=(8, 9, 0x40)), "t", "t",
                     power=_driven([(0, "servo a")], i2c=False))
        self.assertIn("I2C", str(e.exception))


@unittest.skipUnless(ARM.exists(), "the arm project is not in this copy")
class Arm(unittest.TestCase):
    def test_the_arm_and_its_glove(self):
        from daponte.driver import check_file
        from daponte.evaluator import Evaluator

        r = check_file(ARM)
        self.assertTrue(r.ok, [d.render() for d in r.diags.items][:3])
        ev = Evaluator(r.checker)
        d = ev.const(next(s for s in r.checker.symbols if s.qualified == "system.diagram"))
        self.assertEqual([a.gpio for a in d.actuators], [4, 5, 6, 7, 15, 16])
        self.assertEqual(len(d.remote["channels"]), 8)
        shoulder = next(a for a in d.actuators if a.field == "shoulder")
        self.assertEqual(shoulder.ratio, 3)
        self.assertEqual(next(p for p in d.power if p.name == shoulder.rail).vout, 6)  # the servo rail
        self.assertTrue(d.board_rail)
        self.assertTrue(all(c.startswith(("the power", "every ground")) for c in d.checks))
        self.assertIn("ESP-NOW", SD.svg(d))


if __name__ == "__main__":
    unittest.main()
