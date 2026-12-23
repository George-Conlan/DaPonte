"""A robot's schematic from the robot itself (roadmap item 173d): its controller board, every actuator's connector on
the pin its firmware drives, the actuators themselves (off the board, so the wiring is documented), each serial
servo bus through a half-duplex adapter (an open-drain buffer onto the data line for TX, a 680 R pull-up to 5 V,
a 5 V-tolerant buffer back to RX: the board hears its own packets, as its firmware expects) with its servos
daisy-chained on the line, PWM servos on a PCA9685 servo driver's channels (the driver off the board on an
I2C connector, its address pins tied for the firmware's address), each stepper through a Pololu-style A4988 or DRV8825 carrier (its microstep pins tied
for the firmware's count), each DC motor through a DRV8838 (PWM on EN, direction on PH) with its encoder on a
connector, the servo and motor supplies with their bulk capacitors (with the robot's power circuit, each labelled
with the rail that feeds it, and the board fed from its own rail), and the emergency stop. The same proof applies as to any schematic: every pin
accounted for, and KiCad's netlist of it exactly the nets Da Ponte meant.

What it generates comes from `fw.body` (or `fw.arm`): the board (`board:`), each joint's output and GPIO (`pins:`, `outputs:`),
and the e-stop pin. It refuses what it cannot draw truthfully (a board with no KiCad symbol, an actuator kind it does
not yet wire), naming it, rather than leaving it out.
"""

from __future__ import annotations

import os

from . import kicad_lib as K
from .schematic import Circuit, Net, Part, SchematicError

# controller boards: (symbol, footprint), and how a GPIO number is named on the symbol
BOARDS = {
    "pico": ("MCU_Module:RaspberryPi_Pico", "Module:RaspberryPi_Pico_Common_THT"),
    "uno": ("MCU_Module:Arduino_UNO_R3", "Module:Arduino_UNO_R3"),
    "nano": ("MCU_Module:Arduino_Nano_v3.x", "Module:Arduino_Nano"),
    # Espressif's own library (github.com/espressif/kicad-libraries), installed as a vendor library: its symbol
    # checked pin for pin against the ESP32-S3-DevKitC-1 v1.1 user guide's header tables (tests/test_robot_schematics)
    "esp32-s3-devkitc-1": ("Espressif:ESP32-S3-DevKitC", "PCM_Espressif:ESP32-S3-DevKitC"),
}
HEADER3 = ("Connector_Generic:Conn_01x03", "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical")
HEADER2 = ("Connector_Generic:Conn_01x02", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")
TERMINAL = ("Connector:Screw_Terminal_01x02",
            "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal")
BULK = ("Device:C_Polarized", "Capacitor_THT:CP_Radial_D10.0mm_P5.00mm")
# a serial servo bus's half-duplex adapter (a common, proven circuit): an open-drain buffer for TX, a
# 5 V-tolerant buffer for RX, both at the board's logic level, and a 680 R pull-up to 5 V on the data line
BUS_TX = ("74xGxx:74LVC1G07", "Package_TO_SOT_SMD:SOT-23-5")
BUS_RX = ("74xGxx:74LVC1G34", "Package_TO_SOT_SMD:SOT-23-5")
PULLUP = ("Device:R", "Resistor_SMD:R_0805_2012Metric")
HEADER4 = ("Connector_Generic:Conn_01x04", "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical")
# steppers through Pololu-style carriers: which carrier for a microstep count, and its MS pins (high or low) for it
STEPPER_DRIVERS = {"A4988": "Driver_Motor:Pololu_Breakout_A4988", "DRV8825": "Driver_Motor:Pololu_Breakout_DRV8825"}
STEPPER_FP = "Module:Pololu_Breakout-16_15.2x20.3mm"
MS_PINS = {"A4988": ("MS1", "MS2", "MS3"), "DRV8825": ("M0", "M1", "M2")}
COILS = {"A4988": ("1A", "1B", "2A", "2B"), "DRV8825": ("A1", "A2", "B1", "B2")}
MICROSTEPS = {1: ("A4988", (0, 0, 0)), 2: ("A4988", (1, 0, 0)), 4: ("A4988", (0, 1, 0)), 8: ("A4988", (1, 1, 0)),
              16: ("A4988", (1, 1, 1)), 32: ("DRV8825", (1, 0, 1))}  # the carriers' microstep tables
# DC motors: a phase/enable H-bridge, and its supplies' decoupling
DC_DRIVER = ("Driver_Motor:DRV8838", "Package_SON:Texas_DSG0008A_WSON-8-1EP_2x2mm_P0.5mm_EP0.9x1.6mm")
DECOUPLE = ("Device:C", "Capacitor_SMD:C_0603_1608Metric")
# the supply pin a board takes a rail on, by the rail's voltage: (lowest V, highest V, pin name)
BOARD_FEED = {"esp32-s3-devkitc-1": ((4.5, 5.5, "5V"),), "pico": ((1.8, 5.5, "VSYS"),),
              "uno": ((4.75, 5.25, "+5V"), (7.0, 12.0, "VIN")), "nano": ((4.75, 5.25, "+5V"), (7.0, 12.0, "VIN"))}
# a PCA9685 16-channel PWM servo driver, drawn off the board as the module it comes on
PCA9685 = "Driver_LED:PCA9685PW"
# each board's logic supply and 5 V pins (by name on its symbol), for the bus adapter
LOGIC = {"pico": ("3V3", "VBUS"), "uno": ("+5V", "+5V"), "nano": ("+5V", "+5V"), "esp32-s3-devkitc-1": ("3V3", "5V")}


def gpio_pin(board: str, sym: K.Symbol, gpio: int) -> str:
    """The symbol pin text for a GPIO number: "U1.GPIO7" on a Pico, "U1.D7" or "U1.A0" on an Arduino."""
    names = {p.name for p in sym.pins}
    if board == "pico":
        cands = [n for n in names if n == f"GPIO{gpio}" or n.startswith(f"GPIO{gpio}_")]
    elif board.startswith("esp32"):
        cands = [n for n in names if n == f"GPIO{gpio}" or n.startswith(f"GPIO{gpio}/")]
    else:
        cands = [n for n in names if n == f"D{gpio}" or n.startswith(f"D{gpio}/")]
        if gpio >= 14:  # A0..A5 are 14..19 on an Uno and Nano
            a = gpio - 14
            cands += [n for n in names if n == f"A{a}" or n.endswith(f"/A{a}")]
    if not cands:
        raise SchematicError(f"the {board}'s symbol has no pin for GPIO {gpio}")
    name = sorted(cands)[0]
    many = sum(1 for p in sym.pins if p.name == name) > 1
    return f"U1.{name}*" if many else f"U1.{name}"  # a signal brought out twice (an Uno's SDA/A4) is one net


def gpio_power(sym: K.Symbol, name: str) -> str:
    """A board's supply pin by name: "U1.3V3", or "U1.3V3*" when the symbol brings it out more than once."""
    many = sum(1 for p in sym.pins if p.name == name)
    if not many:
        raise SchematicError(f"the board's symbol has no {name} pin for the bus adapter's supply")
    return f"U1.{name}*" if many > 1 else f"U1.{name}"


def _net_name(field: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in field).upper()


def robot_circuit(body, name: str, title: str, libs: K.Libraries, power=None) -> Circuit:
    board = body.board.key if hasattr(body.board, "key") else str(body.board.name)
    key = next((k for k in BOARDS if k == board or board.startswith(k)), None)
    if key is not None:
        try:
            libs.symbol(BOARDS[key][0])
        except K.LibraryError:
            raise SchematicError(f"the {key} board's symbol is in a vendor library that is not installed "
                                 f"({BOARDS[key][0]})", help="install it under " + ("%LOCALAPPDATA%" if os.name == "nt" else "~/.local/share") + "/daponte/kicad-libs/") from None
    if key is None:
        raise SchematicError(f"KiCad's libraries have no symbol for the {body.board.label if hasattr(body.board, 'label') else board} "
                             f"board, so its schematic is not drawn (boards with one: {', '.join(BOARDS)})")
    sym_id, fp = BOARDS[key]
    mcu = Part("U1", libs.symbol(sym_id), fp, sym_id.split(":")[1].replace("_", " "))
    mcu.sheet = "board"
    parts, nets, used = [mcu], {}, set()
    section = ["board"]  # the subsystem whose sheet the parts being added go on

    def add(part: Part) -> None:
        part.sheet = section[0]
        parts.append(part)
    extra_unused: list = []  # the bus adapters' unconnected pins

    def join(net, *pins):
        nets.setdefault(net, []).extend(pins)

    unsupported = []
    counts = {"J": 0, "M": 0, "U": 1, "R": 0, "C": 1}  # U1 is the board, C1 the servo supply's bulk capacitor

    def ref(letter: str) -> str:
        counts[letter] += 1
        return f"{letter}{counts[letter]}"

    def gpio(n: int) -> str:
        pin = gpio_pin(key, mcu.symbol, n)
        used.add(pin.split(".")[1].rstrip("*"))
        return pin

    def off_board(r: str, symbol: str, value: str) -> None:
        part = Part(r, libs.symbol(symbol), "", value)
        part.on_board = False  # wired to the board, not on it: documented, with no footprint
        add(part)

    servos = body.local if hasattr(body, "local") else [s for s in body.servos if s.driver != "bus"]  # fw.body, fw.arm
    motors = False  # steppers or DC motors: they need the motor supply and the board's logic supply
    # a PCA9685 servo driver (fw.arm's servo_driver): its PWM servos are on its channels, not on the board's GPIOs.
    # The board reaches it over I2C through a connector; the driver module (off the board, its logic from the board's
    # supply) has its address pins tied for the firmware's address, ~OE and EXTCLK low, and a servo on each channel
    pca_ref = None
    section[0] = "servos"
    driver = getattr(body, "servo_driver", None)
    if driver is not None and any(s.driver == "pwm" for s in servos):
        sda, scl, address = driver
        if not 0x40 <= address <= 0x7F:
            unsupported.append(f"a PCA9685 at 0x{address:02X} (its addresses run 0x40 to 0x7F)")
        else:
            pca_ref, ji = ref("U"), ref("J")
            off_board(pca_ref, PCA9685, f"PCA9685 servo driver (0x{address:02X})")
            section[0] = "board"
            add(Part(ji, libs.symbol(HEADER4[0]), HEADER4[1], "I2C to the servo driver"))
            section[0] = "servos"
            pca_pins = {p.name: p.number for p in libs.symbol(PCA9685).pins}
            join("SDA", gpio(sda), f"{ji}.1", f"{pca_ref}.{pca_pins['SDA']}")
            join("SCL", gpio(scl), f"{ji}.2", f"{pca_ref}.{pca_pins['SCL']}")
            join("+LOGIC", f"{ji}.3", f"{pca_ref}.{pca_pins['VDD']}")
            join("GND", f"{ji}.4", f"{pca_ref}.{pca_pins['VSS']}", f"{pca_ref}.{pca_pins['~{OE}']}",
                 f"{pca_ref}.{pca_pins['EXTCLK']}")
            for bit in range(6):
                high = (address - 0x40) >> bit & 1
                join("+LOGIC" if high else "GND", f"{pca_ref}.{pca_pins[f'A{bit}']}")
            channels = {s.gpio for s in servos if s.driver == "pwm"}
            extra_unused.extend(f"{pca_ref}.{pca_pins[f'LED{c}']}" for c in range(16) if c not in channels)
    for s in servos:
        section[0] = "servos" if s.driver == "pwm" else "motors"
        if s.driver == "pwm" and pca_ref is not None:
            sig, m = _net_name(s.field), ref("M")
            off_board(m, "Motor:Motor_Servo", f"{s.field} (channel {s.gpio})")
            join(sig, f"{pca_ref}.{pca_pins[f'LED{s.gpio}']}", f"{m}.PWM")
            join("VSERVO", f"{m}.+")
            join("GND", f"{m}.-")
        elif s.driver == "pwm":
            sig = _net_name(s.field)
            j, m = ref("J"), ref("M")
            add(Part(j, libs.symbol(HEADER3[0]), HEADER3[1], s.field))
            off_board(m, "Motor:Motor_Servo", s.field)
            join(sig, gpio(s.gpio), f"{j}.1", f"{m}.PWM")
            join("VSERVO", f"{j}.2", f"{m}.+")
            join("GND", f"{j}.3", f"{m}.-")
        elif s.driver == "stepper":
            # a Pololu-style carrier: STEP and DIR from the board, ~ENABLE from it too (active low, as the firmware
            # drives it) or tied low, the microstep pins tied to match the firmware's count, RESET and SLEEP held high
            micro = getattr(s, "microsteps", 0)
            if micro not in MICROSTEPS:
                unsupported.append(f"{s.field} (a stepper at {micro} microsteps: the carriers here do "
                                   f"{', '.join(str(k) for k in MICROSTEPS)})")
                continue
            motors = True
            carrier, levels = MICROSTEPS[micro]
            u, j, m = ref("U"), ref("J"), ref("M")
            drv = libs.symbol(STEPPER_DRIVERS[carrier])
            add(Part(u, drv, STEPPER_FP, f"{carrier} ({s.field}, 1/{micro} step)"))
            pin_of = {p.name: p.number for p in drv.pins}
            sig = _net_name(s.field)
            join(f"{sig}_STEP", gpio(s.pins["step"]), f"{u}.{pin_of['STEP']}")
            join(f"{sig}_DIR", gpio(s.pins["dir"]), f"{u}.{pin_of['DIR']}")
            enable = next(n for n in pin_of if "EN" in n)
            if "enable" in s.pins:
                join(f"{sig}_EN", gpio(s.pins["enable"]), f"{u}.{pin_of[enable]}")
            else:
                join("GND", f"{u}.{pin_of[enable]}")  # always enabled
            for ms, high in zip(MS_PINS[carrier], levels):
                join("+LOGIC" if high else "GND", f"{u}.{pin_of[ms]}")
            for held in [n for n in pin_of if any(k in n for k in ("RESET", "RST", "SLEEP", "SLP"))]:
                join("+LOGIC", f"{u}.{pin_of[held]}")
            if "VDD" in pin_of:
                join("+LOGIC", f"{u}.{pin_of['VDD']}")
            join("VMOTOR", f"{u}.{pin_of['VMOT']}")
            join("GND", *(f"{u}.{p.number}" for p in drv.pins if p.name == "GND"))
            extra_unused.extend(f"{u}.{p.number}" for p in drv.pins if p.name == "~{FLT}")
            # its motor, through a four-pin connector: coil A on motor pins 1-2, coil B on 3-4
            add(Part(j, libs.symbol(HEADER4[0]), HEADER4[1], f"{s.field} motor"))
            off_board(m, "Motor:Stepper_Motor_bipolar", s.field)
            for k, out in enumerate(COILS[carrier], start=1):
                join(f"{sig}_{out}", f"{u}.{pin_of[out]}", f"{j}.{k}", f"{m}.{k}")
        elif s.driver == "dc":
            # an H-bridge with a phase/enable interface (DRV8838): EN takes the PWM, PH the direction, as the firmware
            # drives it; 100 nF on each supply (its datasheet), and the motor's quadrature encoder on two GPIOs
            motors = True
            u, cm, cv, j, je, m = ref("U"), ref("C"), ref("C"), ref("J"), ref("J"), ref("M")
            drv = libs.symbol(DC_DRIVER[0])
            add(Part(u, drv, DC_DRIVER[1], f"DRV8838 ({s.field})"))
            add(Part(cm, libs.symbol(DECOUPLE[0]), DECOUPLE[1], "100n"))
            add(Part(cv, libs.symbol(DECOUPLE[0]), DECOUPLE[1], "100n"))
            pin_of = {p.name: p.number for p in drv.pins}
            sig = _net_name(s.field)
            join(f"{sig}_PWM", gpio(s.pins["pwm"]), f"{u}.{pin_of['EN']}")
            join(f"{sig}_DIR", gpio(s.pins["dir"]), f"{u}.{pin_of['PH']}")
            join("+LOGIC", f"{u}.{pin_of['VCC']}", f"{u}.{pin_of['~{SLEEP}']}", f"{cv}.1")
            join("VMOTOR", f"{u}.{pin_of['VM']}", f"{cm}.1")
            join("GND", *(f"{u}.{p.number}" for p in drv.pins if p.name == "GND"), f"{cm}.2", f"{cv}.2")
            add(Part(j, libs.symbol(HEADER2[0]), HEADER2[1], f"{s.field} motor"))
            off_board(m, "Motor:Motor_DC", s.field)
            join(f"{sig}_OUT1", f"{u}.{pin_of['OUT1']}", f"{j}.1", f"{m}.1")
            join(f"{sig}_OUT2", f"{u}.{pin_of['OUT2']}", f"{j}.2", f"{m}.2")
            add(Part(je, libs.symbol(HEADER4[0]), HEADER4[1], f"{s.field} encoder"))
            join(f"{sig}_ENC_A", gpio(s.pins["a"]), f"{je}.1")
            join(f"{sig}_ENC_B", gpio(s.pins["b"]), f"{je}.2")
            join("+LOGIC", f"{je}.3")
            join("GND", f"{je}.4")
        else:
            unsupported.append(f"{s.field} ({s.driver})")
    # serial servo buses (fw.body's buses; fw.arm's one bus): (tx, rx, the servos on it)
    if getattr(body, "buses", None):
        buses = [(b.tx, b.rx, b.servos) for b in body.buses]
    elif getattr(body, "bus", None):
        buses = [(body.bus[0], body.bus[1], [s for s in body.servos if s.driver == "bus"])]
    else:
        buses = []
    logic, pullup = LOGIC.get(key, ("3V3", "5V"))
    if buses or motors or pca_ref is not None:
        nets.setdefault("+LOGIC", []).append(gpio_power(mcu.symbol, logic))
    if buses:
        nets.setdefault("+5V", []).append(gpio_power(mcu.symbol, pullup))
    for i, (tx, rx, on_bus) in enumerate(buses, start=1):
        section[0] = f"bus {i}"
        # the half-duplex adapter: an open-drain buffer pulls the data line low for TX, a 680 R pull-up to 5 V lifts
        # it, and a 5 V-tolerant buffer at the board's logic level brings it back to RX. The board hears its own
        # packets echoed, as the firmware expects (an echoing bus).
        line, tx_net, rx_net = f"BUS{i}", f"BUS{i}_TX", f"BUS{i}_RX"
        drv, rcv, r = ref("U"), ref("U"), ref("R")
        add(Part(drv, libs.symbol(BUS_TX[0]), BUS_TX[1], f"bus {i} TX (open drain)"))
        add(Part(rcv, libs.symbol(BUS_RX[0]), BUS_RX[1], f"bus {i} RX"))
        add(Part(r, libs.symbol(PULLUP[0]), PULLUP[1], "680"))
        join(tx_net, gpio(tx), f"{drv}.2")
        join(line, f"{drv}.4", f"{rcv}.2", f"{r}.1")
        join(rx_net, f"{rcv}.4", gpio(rx))
        join("+5V", f"{r}.2")
        join("+LOGIC", f"{drv}.5", f"{rcv}.5")
        join("GND", f"{drv}.3", f"{rcv}.3")
        extra_unused.extend([f"{drv}.1", f"{rcv}.1"])
        # the bus connector on the board (data, servo supply, ground) and the servos daisy-chained off it
        jb = ref("J")
        add(Part(jb, libs.symbol(HEADER3[0]), HEADER3[1], f"servo bus {i}"))
        join(line, f"{jb}.1")
        join("VSERVO", f"{jb}.2")
        join("GND", f"{jb}.3")
        for s in on_bus:
            m = ref("M")
            off_board(m, "Motor:Motor_Servo", f"{s.field} (id {s.bus_id}, {s.protocol})")
            join(line, f"{m}.PWM")  # the servo's one signal wire: the bus's data line
            join("VSERVO", f"{m}.+")
            join("GND", f"{m}.-")
    if unsupported:
        raise SchematicError("not drawn yet, so the robot's schematic would be incomplete: " + ", ".join(unsupported),
                             help="the schematic covers PWM servos, steppers through Pololu-style carriers, DC motors "
                                  "through a DRV8838 and serial servo buses in this version")
    # the power tree (sch.robot(..., power: circuit)): which rail feeds the servos, the motors and the board, from
    # the same analysis as sch.system (which also checks the circuit's signal wiring against the firmware)
    servo_label, motor_label, board_feed = "servo supply", "motor supply", None
    if power is not None:
        from . import system_diagram as SD

        d = SD.build(body, name, title, None, power)
        node = {p.name: p for p in d.power}

        def rail_text(rail: str) -> str:
            n = node.get(rail)
            return f"{rail}, {n.vout:g} V" if n is not None and n.vout is not None else rail

        for kinds, what in ((("pwm", "bus"), "servo"), (("stepper", "dc"), "motor")):
            rails = sorted({a.rail for a in d.actuators if a.driver in kinds and a.rail})
            if len(rails) > 1:
                unsupported.append(f"{what}s fed from {len(rails)} rails ({', '.join(rails)}): one supply terminal "
                                   "each is not drawn yet")
            elif rails and what == "servo":
                servo_label = "servo supply: " + rail_text(rails[0])
            elif rails:
                motor_label = "motor supply: " + rail_text(rails[0])
        if d.board_rail:
            v = node[d.board_rail].vout if d.board_rail in node else None
            pin = next((name_ for lo, hi, name_ in BOARD_FEED.get(key, ()) if v is not None and lo <= v <= hi), None)
            if pin is None:
                unsupported.append(f"the board fed at {v:g} V from {d.board_rail}: none of its supply pins takes that")
            else:
                board_feed = (pin, "board supply: " + rail_text(d.board_rail))
    if unsupported:
        raise SchematicError("not drawn yet, so the robot's schematic would be incomplete: " + ", ".join(unsupported),
                             help="the schematic covers PWM servos, steppers through Pololu-style carriers, DC motors "
                                  "through a DRV8838 and serial servo buses in this version")
    # the servo supply: a screw terminal, a bulk capacitor across it, ground shared with the board
    section[0] = "power"
    add(Part("J0", libs.symbol(TERMINAL[0]), TERMINAL[1], servo_label))
    add(Part("C1", libs.symbol(BULK[0]), BULK[1], "470u"))
    join("VSERVO", "J0.1", "C1.1")
    join("GND", "J0.2", "C1.2", "U1.GND*")
    if motors:  # the motors' own supply, with its bulk capacitor (100 uF across the drivers' VMOT, as Pololu advises)
        jm, cb = ref("J"), ref("C")
        add(Part(jm, libs.symbol(TERMINAL[0]), TERMINAL[1], motor_label))
        add(Part(cb, libs.symbol(BULK[0]), BULK[1], "100u"))
        join("VMOTOR", f"{jm}.1", f"{cb}.1")
        join("GND", f"{jm}.2", f"{cb}.2")
    section[0] = "board"
    if board_feed is not None:  # the board from its rail, through a terminal to the supply pin that takes it
        pin, label = board_feed
        jb = ref("J")
        add(Part(jb, libs.symbol(TERMINAL[0]), TERMINAL[1], label))
        rail = "+5V" if pin == LOGIC.get(key, ("", ""))[1] else "VBOARD"
        nets.setdefault(rail, [])
        if gpio_power(mcu.symbol, pin) not in nets[rail]:
            nets[rail].append(gpio_power(mcu.symbol, pin))
        join(rail, f"{jb}.1")
        join("GND", f"{jb}.2")
    estop = getattr(body, "estop_pin", None)
    if estop is not None:
        pin = gpio_pin(key, mcu.symbol, estop)
        used.add(pin.split(".")[1].rstrip("*"))
        add(Part("SW1", libs.symbol(HEADER2[0]), HEADER2[1], "e-stop (normally closed)"))
        join("ESTOP", pin, "SW1.1")
        join("GND", "SW1.2")
    circuit_nets = [Net(n, pins, driven=(n in ("VSERVO", "GND", "+LOGIC", "+5V", "VMOTOR", "VBOARD")))
                    for n, pins in nets.items()]
    # every board pin the robot does not use is declared unused (without a power circuit, the board powers itself
    # from its USB)
    taken = {p.number for n in circuit_nets for t in n.pins if t.startswith("U1.")
             for p in _pins_of(mcu, t)}
    unused = [f"U1.{p.number}" for p in mcu.symbol.pins if p.number not in taken and p.type != "no_connect"]
    return Circuit(name, title, parts, circuit_nets, unused + extra_unused)


def _pins_of(part, text):
    pin = text.split(".", 1)[1]
    every = pin.endswith("*")
    key = pin.rstrip("*")
    by_num = [p for p in part.symbol.pins if p.number == key]
    return by_num if by_num and not every else [p for p in part.symbol.pins if p.name == key]
