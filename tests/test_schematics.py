"""Schematics (roadmap item 173). Nothing here trusts Da Ponte's own reading of KiCad: the symbol pin transform is
measured against KiCad's connectivity, the symbol reader against KiCad's own parts list, and every schematic against
KiCad's netlist of it. Then the mistakes that build boards that do not work: a part on the wrong package, a pin
nobody decided about, an ambiguous pin name, a pin in two nets, power nothing drives; each must be refused, and a
writer that puts pins in the wrong place must be caught by the round trip."""

import math
import random
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import kicad_lib as K
from daponte.pcb_refresh import kicad_cli

HAVE_KICAD = kicad_cli() is not None and K.kicad_share() is not None


def lib():
    return K.Libraries()


def circuit():
    from daponte import schematic as S

    L = lib()

    def part(ref, sym, fp, value):
        return S.Part(ref, L.symbol(sym), fp, value)

    return S.Circuit("tpower", "test", [
        part("J1", "Connector_Generic:Conn_01x02", "Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical", "in"),
        part("U1", "Regulator_Linear:AMS1117-3.3", "Package_TO_SOT_SMD:SOT-223-3_TabPin2", "AMS1117-3.3"),
        part("C1", "Device:C", "Capacitor_SMD:C_0805_2012Metric", "10u"),
        part("U2", "Amplifier_Operational:LM358", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "LM358"),
    ], [S.Net("+5V", ["J1.1", "U1.VI", "U2.V+"], driven=True),
        S.Net("GND", ["J1.2", "U1.GND", "C1.2", "U2.V-"], driven=True),
        S.Net("+3V3", ["U1.VO", "C1.1", "U2.3"]), S.Net("OUT", ["U2.1", "U2.2"])], ["U2.5", "U2.6", "U2.7"]), L


class Units(unittest.TestCase):
    def test_stacked_pin_numbers(self):
        self.assertEqual(K.expand_number("[3,9]"), ["3", "9"])
        self.assertEqual(K.expand_number("[1-4]"), ["1", "2", "3", "4"])
        self.assertEqual(K.expand_number("7"), ["7"])

    def test_s_expressions_round_trip(self):
        text = '(a (b "x y" 1.5) (c "q\\"uote") d)'
        tree = K.parse(text)
        self.assertEqual(K.parse(K.dump(tree)), tree)
        self.assertIsInstance(tree[1][1], K.Str)

    def test_the_measured_transform(self):
        # pin 1 of a resistor (library (0, 3.81), up) at (100, 100): above it on the sheet; turned 90: to the left
        self.assertEqual(K.pin_on_sheet(0, 3.81, 100, 100, 0, None), (100, 96.19))
        self.assertEqual(K.pin_on_sheet(0, 3.81, 100, 100, 90, None), (96.19, 100))
        self.assertEqual(K.pin_on_sheet(-5.08, 2.54, 100, 100, 0, "y"), (105.08, 97.46))


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class AgainstKiCad(unittest.TestCase):
    def test_transform_by_kicads_connectivity(self):
        """Twelve placements of an asymmetric symbol, a label where the transform puts each pin: KiCad must join
        each label to exactly its pin."""
        import subprocess
        import tempfile
        import uuid

        from daponte.schematic import read_netlist

        L = lib()
        sym = L.symbol("Connector_Generic:Conn_01x03")
        sheet = str(uuid.uuid4())
        body, labels = [], []
        orients = [(a, m) for m in (None, "x", "y") for a in (0, 90, 180, 270)]
        for k, (a, m) in enumerate(orients):
            x0, y0, ref = 30.48 + 25.4 * (k % 4), 30.48 + 30.48 * (k // 4), f"J{k + 1}"
            mir = f" (mirror {m})" if m else ""
            pins = "".join(f'(pin "{p.number}" (uuid "{uuid.uuid4()}")) ' for p in sym.pins)
            body.append(f'(symbol (lib_id "{sym.lib_id}") (at {x0} {y0} {a}){mir} (unit 1) (in_bom yes) (on_board yes) '
                        f'(uuid "{uuid.uuid4()}") (property "Reference" "{ref}" (at {x0} {y0} 0) (effects (font (size '
                        f'1.27 1.27)))) (property "Value" "c" (at {x0} {y0} 0) (effects (font (size 1.27 1.27)))) '
                        f'{pins}(instances (project "t" (path "/{sheet}" (reference "{ref}") (unit 1)))))')
            for p in sym.pins:
                x, y = K.pin_on_sheet(p.x, p.y, x0, y0, a, m)
                labels.append(f'(label "{ref}_P{p.number}" (at {x} {y} 0) (effects (font (size 1.27 1.27))) '
                              f'(uuid "{uuid.uuid4()}"))')
        text = (f'(kicad_sch (version 20250114) (generator "daponte") (uuid "{sheet}") (paper "A4") (lib_symbols '
                f'{K.dump(sym.tree)}) {" ".join(labels)} {" ".join(body)} (sheet_instances (path "/" (page "1"))))')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "t.kicad_sch"
            f.write_text(text, encoding="utf-8")
            subprocess.run([kicad_cli(), "sch", "export", "netlist", "--format", "kicadsexpr", "-o",
                            str(Path(tmp) / "t.net"), str(f)], capture_output=True, check=True)
            nets = read_netlist((Path(tmp) / "t.net").read_text(encoding="utf-8"))
        got = {n.split("/")[-1]: nodes for n, nodes in nets.items()}
        for k in range(len(orients)):
            for p in sym.pins:
                self.assertEqual(got.get(f"J{k + 1}_P{p.number}"), [(f"J{k + 1}", p.number)], (k, p.number))

    def test_symbols_read_as_kicad_reads_them(self):
        """Random symbols, derived and multi-unit among them: every pin's number, name and type as KiCad lists it."""
        import re
        import subprocess
        import tempfile
        import uuid

        L = lib()
        names = []
        for f in sorted((L.share / "symbols").glob("*.kicad_sym")):
            names += [f"{f.stem}:{n}" for n in re.findall(r'^\t\(symbol "([^"]+)"', f.read_text(encoding="utf-8"),
                                                          re.M)]
        syms = [L.symbol(n) for n in random.Random(11).sample(names, 120)]
        sheet = str(uuid.uuid4())
        body = []
        for k, s in enumerate(syms):
            pins = "".join(f'(pin "{n}" (uuid "{uuid.uuid4()}")) ' for n in {p.stack or p.number for p in s.pins})
            body.append(f'(symbol (lib_id {K.quote(s.lib_id)}) (at {25.4 * (k % 12)} {25.4 * (k // 12)} 0) (unit 1) '
                        f'(in_bom yes) (on_board yes) (uuid "{uuid.uuid4()}") (property "Reference" "X{k + 1}" (at 0 0 '
                        f'0) (effects (font (size 1.27 1.27)))) {pins}(instances (project "v" (path "/{sheet}" '
                        f'(reference "X{k + 1}") (unit 1)))))')
        text = (f'(kicad_sch (version 20250114) (generator "daponte") (uuid "{sheet}") (paper "A0") (lib_symbols '
                f'{" ".join(K.dump(s.tree) for s in syms)}) {" ".join(body)} (sheet_instances (path "/" (page "1"))))')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "v.kicad_sch"
            f.write_text(text, encoding="utf-8")
            subprocess.run([kicad_cli(), "sch", "export", "netlist", "--format", "kicadsexpr", "-o",
                            str(Path(tmp) / "v.net"), str(f)], capture_output=True, check=True)
            tree = K.parse((Path(tmp) / "v.net").read_text(encoding="utf-8"))
        theirs = {}
        for lp in K.kids(K.kid(tree, "libparts"), "libpart"):
            pins = K.kid(lp, "pins")
            theirs[f"{K.kid(lp, 'lib')[1]}:{K.kid(lp, 'part')[1]}"] = sorted(
                (str(K.kid(q, "num")[1]), str(K.kid(q, "name")[1]), str(K.kid(q, "type")[1]))
                for q in (K.kids(pins, "pin") if pins else []))
        for s in syms:
            self.assertEqual(sorted({(p.number, p.name, p.type) for p in s.pins}), theirs[s.lib_id], s.lib_id)

    def test_a_board_kicad_reads_back_exactly(self):
        from daponte import schematic as S

        c, L = circuit()
        self.assertTrue(S.check(c, L)[0])
        st, lines = S.prove(c, None, L)
        self.assertEqual(st, "pass", "\n".join(lines))
        self.assertIn("exactly the 4 declared nets", lines[0])
        self.assertIn("no errors (0 warnings)", lines[1])
        self.assertEqual(S.write(c, L), S.write(c, L))  # the same circuit, the same file

    def test_a_wrong_writer_is_caught(self):
        from daponte import schematic as S

        c, L = circuit()
        orig, odir = K.pin_on_sheet, K.pin_direction_on_sheet
        try:
            K.pin_direction_on_sheet = lambda al, a, m: tuple(round(v) for v in orig(
                math.cos(math.radians(al)), math.sin(math.radians(al)), 0, 0, a, m))
            K.pin_on_sheet = lambda px, py, ax, ay, a, m: orig(-px, py, ax, ay, a, m)  # a mirrored transform
            st, lines = S.prove(c, None, L)
            self.assertEqual(st, "fail")
            self.assertIn("KiCad leaves out", "\n".join(lines))
            K.pin_on_sheet = lambda px, py, ax, ay, a, m: tuple(v + 1.27 for v in orig(px, py, ax, ay, a, m))
            self.assertEqual(S.prove(c, None, L)[0], "fail")  # every wire one grid step off its pin
        finally:
            K.pin_on_sheet, K.pin_direction_on_sheet = orig, odir


@unittest.skipUnless(HAVE_KICAD, "needs KiCad's libraries")
class Mistakes(unittest.TestCase):
    def failed(self, c):
        from daponte import schematic as S

        ok, lines = S.check(c, lib())
        self.assertFalse(ok)
        return "\n".join(ln for ln in lines if ln.startswith("✗"))

    def test_the_wrong_package(self):
        from daponte import schematic as S

        L = lib()
        c = S.Circuit("m", "m", [S.Part("U3", L.symbol("Regulator_Linear:AP2112K-3.3"), "Package_TO_SOT_SMD:SOT-23",
                                        "AP2112K")],
                      [S.Net("IN", ["U3.VIN", "U3.EN"], driven=True), S.Net("G", ["U3.GND"], driven=True),
                       S.Net("O", ["U3.VOUT"])], ["U3.NC"])
        self.assertIn("pins 4, 5 have no pad: the footprint does not fit the symbol", self.failed(c))

    def test_every_pin_decided(self):
        from daponte import schematic as S

        c, L = circuit()
        c.unused = ["U2.5", "U2.6"]
        self.assertIn("U2.7", self.failed(c))

    def test_ambiguous_and_double(self):
        from daponte import schematic as S

        L = lib()
        mcu = S.Part("U1", L.symbol("MCU_Microchip_ATmega:ATmega328P-A"), "Package_QFP:TQFP-32_7x7mm_P0.8mm", "m")
        c = S.Circuit("m", "m", [mcu], [S.Net("GND", ["U1.GND"])], [])
        with self.assertRaises(S.SchematicError) as e:
            S.connectivity(c)
        self.assertIn("3 pins named GND", str(e.exception))
        self.assertIn("U1.GND*", e.exception.help)
        c = S.Circuit("m", "m", [mcu], [S.Net("GND", ["U1.GND*"])], [])
        self.assertEqual(len(S.connectivity(c)[0]["GND"]), 3)  # all three, as asked
        c, L = circuit()
        c.nets[1].pins.append("J1.1")
        self.assertIn("is in two nets, +5V and GND", self.failed(c))

    def test_undriven_power(self):
        c, L = circuit()
        c.nets[0].driven = False
        self.assertIn("net +5V feeds power inputs but nothing drives it", self.failed(c))


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class Language(unittest.TestCase):
    BODY = """export @electrical module m {
    import std.schematic as sch;
    export const b = sch.schematic(name: "tb", parts: [
        sch.part("J1", "Connector_Generic:Conn_01x02", footprint: "Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical"),
        sch.part("R1", "Device:R", footprint: "Resistor_SMD:R_0805_2012Metric", value: "10k")],
        nets: [sch.net("A", ["J1.1", "R1.1"]), sch.net("B", ["J1.2", "R1.2"])]);
    export const rules = sch.check(b);
    export const kicad = sch.erc(b);
    EXTRA
}"""

    def test_in_daponte(self):
        v = values(wrap(self.BODY.replace("EXTRA", "")))
        self.assertEqual((v["m.rules"].status, v["m.kicad"].status), ("pass", "pass"), v["m.kicad"].message)

    def test_refusals(self):
        def codes(extra, body=None):
            r = check_text(wrap((body or self.BODY).replace("EXTRA", extra)))
            if r.ok:
                evaluate(r)
            return r.diags.codes()

        self.assertIn("SCHEMATIC_INVALID", codes('export const x = sch.part("R9", "Device:Rezistor");'))
        self.assertIn("SCHEMATIC_INVALID", codes("", self.BODY.replace('"R1.2"', '"R1.3"')))   # no such pin
        self.assertIn("SCHEMATIC_INVALID", codes("", self.BODY.replace('sch.net("B"', 'sch.net("A"')))  # twice
        self.assertIn("SCHEMATIC_INVALID", codes('export const x = sch.part("R 9", "Device:R");'))

    def test_build_writes_a_project_kicad_agrees_with(self):
        import tempfile

        from daponte.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "s.dp"
            src.write_text(wrap(self.BODY.replace("EXTRA", "")), encoding="utf-8")
            self.assertEqual(main(["build", str(src), "--out", str(Path(tmp) / "out")]), 0)
            self.assertTrue((Path(tmp) / "out" / "tb" / "tb.kicad_sch").is_file())


if __name__ == "__main__":
    unittest.main()
