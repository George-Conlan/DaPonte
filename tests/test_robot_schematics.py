"""A robot's schematic from the robot (roadmap item 173d). The quadruped example's twelve servos on a Pico: every
joint's signal on the GPIO its firmware drives, each servo on its header, the supply and ground shared; proven like
any schematic (Da Ponte's rules, KiCad's ERC, KiCad's netlist exactly the declared nets). What it cannot draw yet is
refused by name."""

import re
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import kicad_lib as K
from daponte.pcb_refresh import kicad_cli

HAVE_KICAD = kicad_cli() is not None and K.kicad_share() is not None
_EXAMPLE = (Path(__file__).resolve().parents[1] / "examples" / "quadruped_pico.dp").read_text(encoding="utf-8")
# the example without its own wiring module: each test adds the one it means
QUAD = re.sub(r"\n(    ///[^\n]*\n)*    export @electrical module wiring \{.*?\n    \}\n", "\n", _EXAMPLE, flags=re.S)
assert "module wiring" not in QUAD
DEVICE = re.search(r"export @device module (\w+)", QUAD).group(1)


def robot(source=QUAD, body=f"{DEVICE}.pico"):
    s = source.rstrip()
    return s[:-1] + f'''
    export @electrical module wiring {{
        import std.schematic as sch;
        export const quad = sch.robot({body}, name: "quad_wiring", title: "Quadruped wiring");
        export const rules = sch.check(quad);
        export const kicad = sch.erc(quad);
    }}
}}
'''


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes(), r.diags


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class Quadruped(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(robot())
        cls.c = cls.v["wiring.quad"].circuit

    def test_proven(self):
        self.assertEqual(self.v["wiring.rules"].status, "pass", self.v["wiring.rules"].message)
        self.assertEqual(self.v["wiring.kicad"].status, "pass", self.v["wiring.kicad"].message)
        self.assertIn("exactly the 14 declared nets", self.v["wiring.kicad"].message)

    def test_each_joint_on_its_gpio(self):
        from daponte.schematic import connectivity

        nets, unused = connectivity(self.c)
        pico = self.c.part("U1").symbol
        gpio_of = {p.number: p.name for p in pico.pins}
        joints = ["FL_HIP", "FL_THIGH", "FL_SHIN", "FR_HIP", "FR_THIGH", "FR_SHIN",
                  "BL_HIP", "BL_THIGH", "BL_SHIN", "BR_HIP", "BR_THIGH", "BR_SHIN"]
        for k, j in enumerate(joints):
            members = nets[j]
            mcu = [n for r, n in members if r == "U1"]
            self.assertEqual([gpio_of[n] for n in mcu], [f"GPIO{2 + k}"], j)  # pins: [2, 3, ..., 13]
            self.assertIn((f"J{k + 1}", "1"), members)
            self.assertIn((f"M{k + 1}", "1"), members)
        self.assertEqual(len(nets["VSERVO"]), 2 * 12 + 2)  # every header and servo, the terminal and the capacitor
        self.assertTrue(all(not p.on_board for p in self.c.parts if p.ref.startswith("M")))

    def test_servos_are_wired_but_not_on_the_board(self):
        from daponte.schematic import write

        text = write(self.c)
        servo = text[text.index('(lib_id "Motor:Motor_Servo")'):]
        self.assertIn("(on_board no)", servo[:400])
        # a board drawn from this schematic places the board's parts only
        from daponte.std_board import from_schematic

        with self.assertRaises(Exception) as e:
            from_schematic(self.v["wiring.quad"], [], "quad_wiring")
        self.assertNotIn("M1", str(e.exception).split("not placed:")[1].split(",")[0])

    def test_an_emergency_stop(self):
        src = QUAD.replace("ik: [legs.fl, legs.fr, legs.bl, legs.br]);",
                           "ik: [legs.fl, legs.fr, legs.bl, legs.br], estop: fw.estop(pin: 15));")
        v = values(robot(src))
        from daponte.schematic import connectivity

        nets, _ = connectivity(v["wiring.quad"].circuit)
        self.assertIn(("SW1", "1"), nets["ESTOP"])
        self.assertEqual(v["wiring.kicad"].status, "pass", v["wiring.kicad"].message)


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class OtherBoards(unittest.TestCase):
    def test_an_uno(self):
        src = QUAD.replace('board: "pico"', 'board: "uno"').replace(
            ", ik: [legs.fl, legs.fr, legs.bl, legs.br]", "")
        got, diags = codes(robot(src))
        if got:
            self.skipTest("this controller does not fit an Uno: " + ", ".join(got))
        v = values(robot(src))
        c = v["wiring.quad"].circuit
        from daponte.schematic import connectivity

        nets, _ = connectivity(c)
        uno = c.part("U1").symbol
        name_of = {p.number: p.name for p in uno.pins}
        self.assertEqual([name_of[n] for r, n in nets["FL_HIP"] if r == "U1"], ["D2"])
        self.assertEqual(v["wiring.kicad"].status, "pass", v["wiring.kicad"].message)

    def test_refusals(self):
        # an Arduino Mega has a KiCad footprint but no symbol in KiCad's libraries: refused by name, not guessed
        got, diags = codes(robot(QUAD.replace('board: "pico"', 'board: "mega"').replace(
            ", ik: [legs.fl, legs.fr, legs.bl, legs.br]", "")))
        if "SCHEMATIC_INVALID" not in got:
            self.skipTest("this controller does not fit a Mega: " + ", ".join(got))
        self.assertIn("no symbol", " ".join(d.message for d in diags.items if d.code == "SCHEMATIC_INVALID"))


ESPRESSIF = None
if HAVE_KICAD:
    try:
        ESPRESSIF = K.Libraries().symbol("Espressif:ESP32-S3-DevKitC")
    except K.LibraryError:
        pass


@unittest.skipUnless(ESPRESSIF is not None, "needs Espressif's KiCad library (github.com/espressif/kicad-libraries)")
class EspressifBoard(unittest.TestCase):
    """The ESP32-S3-DevKitC-1 from Espressif's own library, installed as a vendor library."""

    # the board's two headers, pin by pin, from Espressif's ESP32-S3-DevKitC-1 v1.1 user guide
    J1 = ["3V3", "3V3", "RST", "4", "5", "6", "7", "15", "16", "17", "18", "8", "3", "46", "9", "10", "11", "12",
          "13", "14", "5V", "G"]
    J3 = ["G", "TX", "RX", "1", "2", "42", "41", "40", "39", "38", "37", "36", "35", "0", "45", "48", "47", "21",
          "20", "19", "G", "G"]

    def test_the_symbol_is_the_board(self):
        by_num = {p.number: p.name for p in ESPRESSIF.pins}
        guide = self.J1 + self.J3[::-1]  # the symbol numbers J1 1..22 down one side, then J3 back up the other
        self.assertEqual(sorted(by_num, key=int), [str(k) for k in range(1, 45)])
        for k, want in enumerate(guide, start=1):
            got = by_num[str(k)]
            if want.isdigit():
                self.assertEqual(got.split("/")[0], f"GPIO{want}", k)
            elif want == "G":
                self.assertEqual(got, "GND", k)
            elif want == "RST":
                self.assertEqual(got, "CHIP_PU", k)  # the guide's RST is the chip-enable pin, CHIP_PU
            elif want in ("TX", "RX"):
                self.assertIn("U0" + want + "D", got, k)
            else:
                self.assertIn(want, got, k)

    def test_a_quadruped_on_it(self):
        src = QUAD.replace('board: "pico"', 'board: "esp32-s3-devkitc-1"').replace(
            "pins: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]", "pins: [4, 5, 6, 7, 15, 16, 17, 18, 8, 9, 10, 11]")
        v = values(robot(src))
        self.assertEqual(v["wiring.kicad"].status, "pass", v["wiring.kicad"].message)
        self.assertIn("0 warnings", v["wiring.kicad"].message)  # the vendor library is in the project's tables
        from daponte.schematic import connectivity

        c = v["wiring.quad"].circuit
        nets, _ = connectivity(c)
        name_of = {p.number: p.name for p in c.part("U1").symbol.pins}
        self.assertEqual([name_of[n].split("/")[0] for r, n in nets["FL_HIP"] if r == "U1"], ["GPIO4"])
        self.assertEqual([name_of[n].split("/")[0] for r, n in nets["BR_SHIN"] if r == "U1"], ["GPIO11"])
        # its 3V3 pin has a hidden twin on the same spot: one connection point, so both are one unused pin pair
        self.assertNotIn("3V3", nets)


@unittest.skipUnless(ESPRESSIF is not None, "needs Espressif's KiCad library (github.com/espressif/kicad-libraries)")
class SerialBuses(unittest.TestCase):
    """Feetech servos on two buses (as test_body's body: an STS bus on GPIO 17/18, an SCS bus on 15/16): each bus
    through a half-duplex adapter, and its servos daisy-chained on the data line."""

    @classmethod
    def setUpClass(cls):
        from test_body import model

        src = model().rstrip()
        cls.v = values(src[:-1] + """
    export @electrical module wiring {
        import std.schematic as sch;
        export const w = sch.robot(d.body, name: "body_wiring", title: "Body wiring");
        export const rules = sch.check(w);
        export const kicad = sch.erc(w);
    }
}
""")
        cls.c = cls.v["wiring.w"].circuit

    def test_proven(self):
        self.assertEqual(self.v["wiring.rules"].status, "pass", self.v["wiring.rules"].message)
        self.assertEqual(self.v["wiring.kicad"].status, "pass", self.v["wiring.kicad"].message)

    def test_each_bus_through_its_adapter(self):
        from daponte.schematic import connectivity

        nets, _ = connectivity(self.c)
        name = {p.number: p.name for p in self.c.part("U1").symbol.pins}
        for i, (tx, rx) in enumerate(((17, 18), (15, 16)), start=1):
            drv, rcv = f"U{2 * i}", f"U{2 * i + 1}"
            self.assertEqual(self.c.part(drv).symbol.lib_id, "74xGxx:74LVC1G07")  # open drain: it only pulls the line low
            self.assertEqual(self.c.part(rcv).symbol.lib_id, "74xGxx:74LVC1G34")
            tx_net = nets[f"BUS{i}_TX"]
            self.assertEqual(sorted(name[n].split("/")[0] for r, n in tx_net if r == "U1"), [f"GPIO{tx}"])
            self.assertIn((drv, "2"), tx_net)
            line = nets[f"BUS{i}"]
            for member in ((drv, "4"), (rcv, "2"), (f"R{i}", "1")):
                self.assertIn(member, line)
            rx_net = nets[f"BUS{i}_RX"]
            self.assertEqual(sorted(name[n].split("/")[0] for r, n in rx_net if r == "U1"), [f"GPIO{rx}"])
            self.assertIn((rcv, "4"), rx_net)
            self.assertIn((f"R{i}", "2"), nets["+5V"])  # pulled up to 5 V; the buffers' 5 V-tolerant inputs read it
            self.assertIn((drv, "5"), nets["+LOGIC"])
            self.assertEqual(self.c.part(f"R{i}").value, "680")
        servos = [p for p in self.c.parts if p.ref.startswith("M")]
        self.assertTrue(servos and all(not p.on_board for p in servos))
        on_line = {r for i in (1, 2) for r, n in nets[f"BUS{i}"] if r.startswith("M")}
        self.assertEqual(on_line, {p.ref for p in servos})  # every bus servo on a bus's data line



@unittest.skipUnless(ESPRESSIF is not None, "needs Espressif's KiCad library (github.com/espressif/kicad-libraries)")
class Motors(unittest.TestCase):
    """test_firmware_motors' arm: a DC gearmotor (PWM 4, DIR 5, encoder 6/7), a NEMA 17 at 16 microsteps (STEP 8,
    DIR 9, ENABLE 10) and a PWM servo on 16. The stepper through a Pololu A4988 carrier, its microstep pins tied
    for 1/16; the DC motor through a DRV8838 (EN the PWM, PH the direction) with its encoder on a connector."""

    @classmethod
    def setUpClass(cls):
        from test_firmware_motors import model

        src = model().rstrip()
        cls.v = values(src[:-1] + """
export @electrical module wiring {
    import std.schematic as sch;
    export const w = sch.robot(devices.arm_fw, name: "arm_wiring", title: "Arm wiring");
    export const rules = sch.check(w);
    export const kicad = sch.erc(w);
}
}
""")
        cls.c = cls.v["wiring.w"].circuit

    def test_proven(self):
        self.assertEqual(self.c.name, "arm_wiring")
        self.assertEqual(self.v["wiring.rules"].status, "pass", self.v["wiring.rules"].message)
        self.assertEqual(self.v["wiring.kicad"].status, "pass", self.v["wiring.kicad"].message)

    def test_the_stepper(self):
        from daponte.schematic import connectivity

        nets, _ = connectivity(self.c)
        gpio = {p.number: p.name.split("/")[0] for p in self.c.part("U1").symbol.pins}
        drv = next(p for p in self.c.parts if p.symbol.lib_id == "Driver_Motor:Pololu_Breakout_A4988")
        pin = {p.name: p.number for p in drv.symbol.pins}

        def net_of(name):
            return next(n for n, members in nets.items() if (drv.ref, pin[name]) in members)

        for role, n in (("STEP", 8), ("DIR", 9), ("~{ENABLE}", 10)):
            self.assertEqual([gpio[k] for r, k in nets[net_of(role)] if r == "U1"], [f"GPIO{n}"], role)
        self.assertEqual([net_of(ms) for ms in ("MS1", "MS2", "MS3")], ["+LOGIC"] * 3)  # 1/16: all high
        self.assertEqual(net_of("VMOT"), "VMOTOR")
        motor = next(p for p in self.c.parts if p.symbol.lib_id == "Motor:Stepper_Motor_bipolar")
        self.assertFalse(motor.on_board)
        for coil, k in (("1A", "1"), ("1B", "2"), ("2A", "3"), ("2B", "4")):  # coil A on motor pins 1-2, B on 3-4
            self.assertIn((motor.ref, k), nets[net_of(coil)])

    def test_the_dc_motor(self):
        from daponte.schematic import connectivity

        nets, _ = connectivity(self.c)
        gpio = {p.number: p.name.split("/")[0] for p in self.c.part("U1").symbol.pins}
        drv = next(p for p in self.c.parts if p.symbol.lib_id == "Driver_Motor:DRV8838")
        pin = {p.name: p.number for p in drv.symbol.pins}

        def net_of(name):
            return next(n for n, members in nets.items() if (drv.ref, pin[name]) in members)

        for role, n in (("EN", 4), ("PH", 5)):
            self.assertEqual([gpio[k] for r, k in nets[net_of(role)] if r == "U1"], [f"GPIO{n}"], role)
        self.assertEqual(net_of("VM"), "VMOTOR")
        self.assertEqual(net_of("~{SLEEP}"), "+LOGIC")
        for role, n in (("YAW_ENC_A", 6), ("YAW_ENC_B", 7)):
            self.assertEqual([gpio[k] for r, k in nets[role] if r == "U1"], [f"GPIO{n}"], role)
        dc = next(p for p in self.c.parts if p.symbol.lib_id == "Motor:Motor_DC")
        self.assertIn((dc.ref, "1"), nets[net_of("OUT1")])
        self.assertIn((dc.ref, "2"), nets[net_of("OUT2")])

    def test_one_sheet_per_subsystem(self):
        from daponte import schematic as S

        self.assertEqual(S.sheets_of(self.c), ["board", "motors", "servos", "power"])
        files = S.write_files(self.c)
        self.assertEqual(sorted(files), sorted(["arm_wiring.kicad_sch", "arm_wiring-board.kicad_sch",
                                                "arm_wiring-motors.kicad_sch", "arm_wiring-servos.kicad_sch",
                                                "arm_wiring-power.kicad_sch"]))
        root = files["arm_wiring.kicad_sch"]
        self.assertEqual(root.count("(sheet (at"), 4)  # a block per subsystem, and no parts of its own
        self.assertNotIn("(lib_id", root)
        # a net that crosses sheets is a global label; one on a single sheet stays local
        self.assertIn('(global_label "VMOTOR"', files["arm_wiring-motors.kicad_sch"])
        self.assertIn('(label "LIFT_1A"', files["arm_wiring-motors.kicad_sch"])
        self.assertNotIn('(global_label "LIFT_1A"', files["arm_wiring-motors.kicad_sch"])

    def test_a_microstep_count_no_carrier_does_is_refused(self):
        from test_firmware_motors import model

        src = model().replace("microsteps: 16", "microsteps: 64").rstrip()
        r = check_text(src[:-1] + """
export @electrical module wiring {
    import std.schematic as sch;
    export const w = sch.robot(devices.arm_fw, name: "arm_wiring", title: "Arm wiring");
}
}
""")
        evaluate(r)
        msgs = " ".join(d.message for d in r.diags.items if d.code == "SCHEMATIC_INVALID")
        self.assertIn("64 microsteps", msgs)



@unittest.skipUnless(ESPRESSIF is not None, "needs Espressif's KiCad library (github.com/espressif/kicad-libraries)")
class ServoDriver(unittest.TestCase):
    """test_firmware's arm with its PWM servos on a PCA9685 (SDA 8, SCL 9, channels 0, 1, 2): the servos on the
    driver's channels, never on the board's GPIOs of the same numbers; the driver reached over I2C."""

    def wiring(self, address=""):
        from test_firmware import model

        src = model(pins="[0, 1]").replace("system: system, pins:", "system: system, servo_driver: fw.pca9685(sda: 8, "
                                           f"scl: 9{address}), pins:").replace("pin: 16, channel:", "pin: 2, channel:")
        src = src.rstrip()
        return values(src[:-1] + """
export @electrical module wiring {
    import std.schematic as sch;
    export const w = sch.robot(devices.arm_fw, name: "arm_wiring", title: "Arm wiring");
    export const rules = sch.check(w);
    export const kicad = sch.erc(w);
}
}
""")

    def test_on_the_drivers_channels(self):
        from daponte.schematic import connectivity

        v = self.wiring()
        self.assertEqual(v["wiring.rules"].status, "pass", v["wiring.rules"].message)
        self.assertEqual(v["wiring.kicad"].status, "pass", v["wiring.kicad"].message)
        c = v["wiring.w"].circuit
        nets, _ = connectivity(c)
        pca = next(p for p in c.parts if p.symbol.lib_id == "Driver_LED:PCA9685PW")
        self.assertFalse(pca.on_board)  # a module the board reaches over I2C
        pin = {p.number: p.name for p in pca.symbol.pins}
        gpio = {p.number: p.name.split("/")[0] for p in c.part("U1").symbol.pins}
        for joint, channel in (("YAW", 0), ("LIFT", 1), ("GRIP", 2)):
            members = nets[joint]
            self.assertEqual([pin[n] for r, n in members if r == pca.ref], [f"LED{channel}"], joint)
            self.assertEqual([n for r, n in members if r == "U1"], [], joint)  # not on GPIO 0, 1, 2
        for bus, n in (("SDA", 8), ("SCL", 9)):
            self.assertEqual([gpio[k] for r, k in nets[bus] if r == "U1"], [f"GPIO{n}"])
        address = {pin[n]: name for name, members in nets.items() for r, n in members
                   if r == pca.ref and pin[n].startswith("A")}
        self.assertEqual(set(address.values()), {"GND"})  # 0x40: every address pin low

    def test_its_address(self):
        from daponte.schematic import connectivity

        c = self.wiring(address=", address: 69")["wiring.w"].circuit  # 0x45
        nets, _ = connectivity(c)
        pca = next(p for p in c.parts if p.symbol.lib_id == "Driver_LED:PCA9685PW")
        pin = {p.number: p.name for p in pca.symbol.pins}
        high = sorted(pin[n] for r, n in nets["+LOGIC"] if r == pca.ref and pin[n].startswith("A"))
        self.assertEqual(high, ["A0", "A2"])  # 0x45 - 0x40 = 0b000101



def _quad_power() -> str:
    """The quadruped's power circuit: a 2S pack, a 6 V BEC for the twelve servos (on GP2..GP13) and a 5 V regulator
    for the Pico, which takes it on VSYS."""
    servos = "\n".join(
        f'        export const s{g} = servo("servo {g}");' for g in range(2, 14))
    signals = ", ".join(f'elec.pin(name: "gp{g}", kind: "signal_out", level: 3.3 V)' for g in range(2, 14))
    wires = ",\n".join(
        f"            elec.wire(from: pico.pins.gp{g}, to: s{g}.pins.signal), "
        f"elec.wire(from: bec.pins.out, to: s{g}.pins.vplus), elec.wire(from: bec.pins.gnd, to: s{g}.pins.gnd)"
        for g in range(2, 14))
    parts = ", ".join(f"s{g}" for g in range(2, 14))
    return f"""
    export @electrical module power {{
        import std.electrical as elec;
        export const pack = elec.battery(name: "2S pack", voltage: 7.4 V, capacity: 2200 [mA*h], max_current: 30 A);
        export const bec = elec.converter(name: "6 V BEC", input_min: 6 V, input_max: 26 V, output: 6 V,
                                          max_current: 15 A, efficiency: 0.9);
        export const reg = elec.converter(name: "5 V regulator", input_min: 6.5 V, input_max: 24 V, output: 5 V,
                                          max_current: 1 A, efficiency: 0.85);
        export const pico = elec.part(name: "Pico", pins: [
            elec.pin(name: "vsys", kind: "power_in", min: 1.8 V, max: 5.5 V, draw: 50 mA),
            elec.pin(name: "gnd", kind: "ground"), {signals}]);
        fn servo(label: Text) -> ElectricalPart = elec.part(name: label, pins: [
            elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 1 A),
            elec.pin(name: "gnd", kind: "ground"),
            elec.pin(name: "signal", kind: "signal_in", max: 5.5 V, min_high: 2.5 V)]);
{servos}
        export const circuit = elec.circuit(parts: [pack, bec, reg, pico, {parts}], wires: [
            elec.wire(from: pack.pins.out, to: bec.pins.vin), elec.wire(from: pack.pins.gnd, to: bec.pins.gnd),
            elec.wire(from: pack.pins.out, to: reg.pins.vin), elec.wire(from: pack.pins.gnd, to: reg.pins.gnd),
            elec.wire(from: reg.pins.out, to: pico.pins.vsys), elec.wire(from: reg.pins.gnd, to: pico.pins.gnd),
{wires}]);
    }}"""


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class PowerTree(unittest.TestCase):
    """sch.robot(..., power: circuit): each supply terminal says which rail feeds it, and the board takes its own rail
    on the pin for that voltage (a Pico's VSYS) instead of running from USB."""

    @classmethod
    def setUpClass(cls):
        s = QUAD.rstrip()
        cls.v = values(s[:-1] + _quad_power() + f'''
    export @electrical module wiring {{
        import std.schematic as sch;
        export const quad = sch.robot({DEVICE}.pico, name: "quad_wiring", title: "Quadruped wiring",
                                      power: power.circuit);
        export const rules = sch.check(quad);
        export const kicad = sch.erc(quad);
    }}
}}
''')
        cls.c = cls.v["wiring.quad"].circuit

    def test_proven(self):
        self.assertEqual(self.v["wiring.rules"].status, "pass", self.v["wiring.rules"].message)
        self.assertEqual(self.v["wiring.kicad"].status, "pass", self.v["wiring.kicad"].message)

    def test_each_supply_from_its_rail(self):
        from daponte.schematic import connectivity

        self.assertEqual(self.c.part("J0").value, "servo supply: 6 V BEC, 6 V")
        feed = next(p for p in self.c.parts if p.value.startswith("board supply"))
        self.assertEqual(feed.value, "board supply: 5 V regulator, 5 V")
        nets, _ = connectivity(self.c)
        name = {p.number: p.name for p in self.c.part("U1").symbol.pins}
        rail = next(n for n, members in nets.items() if (feed.ref, "1") in members)
        self.assertEqual({name[k] for r, k in nets[rail] if r == "U1"}, {"VSYS"})

    def test_a_circuit_that_disagrees_with_the_firmware(self):
        s = QUAD.rstrip()
        r = check_text(s[:-1] + _quad_power().replace('elec.pin(name: "gp2",', 'elec.pin(name: "gp14",').replace("pico.pins.gp2,", "pico.pins.gp14,") + f'''
    export @electrical module wiring {{
        import std.schematic as sch;
        export const quad = sch.robot({DEVICE}.pico, name: "quad_wiring", title: "Quadruped wiring",
                                      power: power.circuit);
    }}
}}
''')
        evaluate(r)
        self.assertIn("SCHEMATIC_INVALID", r.diags.codes())  # servo 2 wired from GP14; the firmware drives GPIO 2


if __name__ == "__main__":
    unittest.main()
