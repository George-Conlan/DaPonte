"""A robot's system diagram (roadmap item 173d): one sheet showing how the whole robot fits together, drawn from the
robot's own values, never typed in.

    import std.schematic as sch;
    export const system = sch.system(firmware.arm, name: "arm_system", title: "Robot arm",
        remote: firmware.glove, power: arm_power.arm);

From the firmware (`fw.arm` or `fw.body`): the controller board, the controller and its rate, the fault policy, and
each actuator on its GPIO (or on its channel of a PCA9685 servo driver) with its pulse range, travel and reduction to
its joint. From the remote (`fw.glove`): its
board and each channel's sensor. From the power circuit (`elec.circuit`): the supply, each converter and what it
feeds, each load's running current. The circuit and the firmware are cross-checked as the diagram is drawn: every
GPIO (or driver channel) the firmware drives must be wired in the circuit to a part, and every signal the circuit
wires from the board (or the driver) must be one the firmware drives; a difference is an error, so the picture cannot disagree with the robot.

`daponte build` writes it as an SVG sheet.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from html import escape


class DiagramError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.help = help


@dataclass
class Actuator:
    field: str
    gpio: int
    driver: str
    pulse: tuple  # us
    travel: tuple  # deg, the actuator's range
    ratio: float  # actuator turns per joint turn
    rate: float  # Hz
    source: str  # "joint", or the glove channel that drives it directly
    scale: float = 1.0
    offset: float = 0.0  # deg
    part: str = ""  # its part in the power circuit
    supply: tuple | None = None  # V (min, max)
    draw: float | None = None  # A, running
    rail: str = ""  # the power part that feeds it
    bus_id: int = 0
    pins: dict = field(default_factory=dict)  # a stepper's or DC motor's GPIOs by role


@dataclass
class PowerNode:
    name: str
    kind: str  # "source" or "converter"
    vout: float
    imax: float
    load: float | None
    efficiency: float | None
    feeds: list = field(default_factory=list)  # part names
    fed_by: str = ""


@dataclass
class SystemDiagram:
    name: str
    title: str
    board: str
    controller: list  # text lines
    actuators: list
    remote: dict | None = None  # label, rate, link, channels [(name, source text)], note
    power: list = field(default_factory=list)  # [PowerNode]
    board_part: str = ""
    board_rail: str = ""
    checks: list = field(default_factory=list)  # text lines
    driver: tuple | None = None  # (SDA, SCL, address) of the PCA9685 the PWM servos are on
    driver_part: str = ""  # its part in the power circuit

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        bits = [self.board, f"{len(self.actuators)} actuators"]
        if self.remote:
            bits.append(f"remote {self.remote['label']}")
        if self.power:
            bits.append(f"{len(self.power)} power parts")
        return f"SystemDiagram({self.name}: " + ", ".join(bits) + ")"

    def daponte_key(self):
        return ("system", self.name, self.title, self.board, tuple(self.controller),
                tuple(tuple(sorted(vars(a).items())) for a in self.actuators),
                tuple(sorted((self.remote or {}).items(), key=lambda kv: kv[0])) if self.remote else None,
                tuple(tuple(sorted(vars(p).items())) for p in self.power), self.board_part, self.board_rail,
                self.driver, self.driver_part)


def _gpio_of(pin_name: str) -> int | None:
    m = re.fullmatch(r"(?:io|gpio|gp|d)(\d+)", pin_name.lower())
    return int(m.group(1)) if m else None


def _chan_of(pin_name: str) -> int | None:
    m = re.fullmatch(r"(?:ch|led|pwm)(\d+)", pin_name.lower())
    return int(m.group(1)) if m else None


def _where(d: "SystemDiagram", n: int) -> str:
    return f"channel {n}" if d.driver else f"GPIO{n}"


def _n(q):
    return None if q is None else getattr(q, "n", q)


def build(robot, name: str, title: str, remote=None, power=None) -> SystemDiagram:
    servos = robot.servos  # every actuator: a body's bus servos as well as those on its own pins
    acts = []
    for s in servos:
        acts.append(Actuator(s.field, s.gpio, s.driver, (s.pulse_lo, s.pulse_hi),
                             (math.degrees(s.act_lo), math.degrees(s.act_hi)), s.ratio or 1.0, s.rate, s.source,
                             s.scale, math.degrees(s.offset), bus_id=s.bus_id, pins=dict(s.pins or {})))
    ctl = getattr(robot, "controller", None)
    lines = []
    if ctl is not None and hasattr(ctl, "module"):
        lines.append(f"controller {ctl.module} at {ctl.rate:g} Hz")
        if getattr(ctl, "max_age", None) is not None:
            lines.append(f"input older than {ctl.max_age * 1000:g} ms: stale")
    policy = getattr(robot, "policy", None) or {}
    words = {"disconnected": "remote lost", "stale": "stale input", "rejected": "target refused",
             "driver_error": "driver fault"}
    for ev, resp in policy.items():
        when = words.get(ev, ev)
        if ev == "disconnected" and getattr(robot, "disconnect_s", None):
            when += f" > {robot.disconnect_s:g} s"
        lines.append(f"{when}: {resp}")
    estop = getattr(robot, "estop_pin", None)
    if estop is not None:
        lines.append(f"e-stop on GPIO{estop}")
    d = SystemDiagram(name, title, robot.board.label, lines, acts)
    d.driver = getattr(robot, "servo_driver", None)

    if remote is not None:
        chans = []
        imus = {i[0]: i for i in (getattr(remote, "imus", None) or [])}
        for ch, src in zip(remote.glove.channels, remote.sources):
            if src[0] == "imu" and "." in src[1]:
                sensor, what = src[1].split(".", 1)
                _, addr, bus, sda, scl = imus[sensor]
                sda, scl = (remote.i2c[0], remote.i2c[1]) if bus == 0 else (sda, scl)
                text = f"IMU {sensor} {what} at 0x{addr:02X}, I2C {sda}/{scl}"
            elif src[0] == "imu":
                text = f"IMU {src[1]} (I2C SDA {remote.i2c[0]}, SCL {remote.i2c[1]})"
            else:
                text = f"GPIO{src[1]} (ADC)"
            chans.append((ch.name, text))
        d.remote = {"label": remote.board.label, "rate": remote.rate, "link": "ESP-NOW broadcast",
                    "channels": chans, "note": f"each reading the mean of {remote.samples}"}

    if power is not None:
        _power(d, power)
    return d


def _power(d: SystemDiagram, c) -> None:
    ends = [(w.a, w.b) for w in c.wires] + [(w.b, w.a) for w in c.wires]
    by_gpio = {a.gpio: a for a in d.actuators}
    number = _chan_of if d.driver else _gpio_of
    source = None  # the part whose signal pins drive the actuators: the board, or the servo driver
    matched = set()
    for x, y in ends:
        g = number(x.pin)
        if g is None or x.d.kind != "signal_out":
            continue
        if source is None:
            source = x.part
        elif x.part is not source:
            raise DiagramError(f"the power circuit drives servo signals from two parts, {source.name} and "
                               f"{x.part.name}; the diagram drives them from one")
        act = by_gpio.get(g)
        if act is None:
            raise DiagramError(f"the power circuit wires {x.part.name}.{x.pin} to {y.part.name}, but the firmware "
                               f"drives nothing on {_where(d, g)}",
                               help="wire the circuit to the pins the firmware uses, or add the actuator to it")
        act.part = y.part.name
        matched.add(g)
    missing = [a for a in d.actuators if a.driver == "pwm" and a.gpio not in matched]
    if missing:
        raise DiagramError("the firmware drives " + ", ".join(f"{a.field} on {_where(d, a.gpio)}" for a in missing)
                           + ", which the power circuit does not wire to any part",
                           help="add a wire from the " + ("driver's channel" if d.driver else "board's pin")
                           + " to the actuator's signal pin")
    board = source
    if d.driver and source is not None:
        d.driver_part = source.name
        feeding = {x.part.name: x.part for x, y in ends if y.part is source and x.d.kind == "signal_out"
                   and y.d.kind == "signal_in"}
        if len(feeding) != 1:
            raise DiagramError(f"the firmware drives its servos through a PCA9685, so the circuit must wire its I2C "
                               f"inputs from the board; {source.name}'s inputs are wired from "
                               + (", ".join(sorted(feeding)) or "nothing"),
                               help="wire the board's SDA and SCL pins to the driver's")
        board = next(iter(feeding.values()))
    fed = {}  # part name -> (feeding part name, its power_in pin)
    for x, y in ends:
        if x.d.kind == "power_in" and y.d.kind == "power_out":
            fed[x.part.name] = (y.part.name, x.d)
    for a in d.actuators:
        if a.part in fed:
            a.rail, pin = fed[a.part]
            a.supply = (_n(pin.values.get("min")), _n(pin.values.get("max")))
            a.draw = _n(pin.values.get("draw"))
    if board is not None:
        d.board_part = board.name
        d.board_rail = fed.get(board.name, ("",))[0]
    for p in c.parts:
        outs = [q for q in p.pins.values() if q.kind == "power_out"]
        ins = [q for q in p.pins.values() if q.kind == "power_in"]
        if not outs:
            continue
        if p.efficiency is None and ins:
            continue  # a board with a regulator of its own: not a power part here
        o = outs[0]
        load = c.loads.get(id(o)) if hasattr(c, "loads") else None
        d.power.append(PowerNode(p.name, "converter" if p.efficiency is not None else "source", _n(o.values["voltage"]),
                                 _n(o.values["max_current"]), load, p.efficiency,
                                 [n for n, (f, _) in fed.items() if f == p.name], fed.get(p.name, ("",))[0]))
    d.checks.append(f"the power circuit's signal wiring matches the firmware: {len(matched)} of "
                    f"{len(d.actuators)} " + ("servo driver channels" if d.driver else "GPIOs")
                    + ", each to its actuator")
    grounded = {x.part.name for x, _ in ends if x.d.kind == "ground"}
    loose = [p.name for p in c.parts if any(q.kind == "ground" for q in p.pins.values()) and p.name not in grounded]
    d.checks.append("every ground is wired: one common ground" if not loose
                    else "ground not wired on " + ", ".join(loose))


# ---------------------------------------------------------------- the sheet

C = {"signal": "#1f6fd1", "power": "#c62828", "radio": "#7b3fb5", "mech": "#444", "ink": "#1d1d1f",
     "muted": "#5f6368", "board": "#fff6d5", "servo": "#e8f0fe", "joint": "#e6f4ea", "psu": "#fce8e6",
     "remote": "#f3e8fd", "line": "#9aa0a6", "driver": "#fdf0e0"}


def _t(x, y, s, size=13, weight="normal", anchor="start", fill=None):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" '
            f'fill="{fill or C["ink"]}">{escape(s)}</text>')


def _box(x, y, w, h, fill, stroke="#5f6368"):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="{fill}" stroke="{stroke}"/>'


def _line(pts, color, width=1.6, dash=None, arrow=False):
    d = " ".join(f"{'M' if k == 0 else 'L'}{x:.1f},{y:.1f}" for k, (x, y) in enumerate(pts))
    extra = (f' stroke-dasharray="{dash}"' if dash else "") + (f' marker-end="url(#a{color[1:]})"' if arrow else "")
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{extra}/>'


def _deg(lo, hi):
    if abs(lo + hi) < 0.5:
        return f"±{hi:.0f}°"
    return f"{lo:.0f}° to {hi:.0f}°"


def _pin_text(a: Actuator) -> str:
    if a.driver == "pwm":
        return f"GPIO{a.gpio}"
    if a.driver == "bus":
        return f"bus ID {a.bus_id}"
    if a.pins:
        return " ".join(f"{k} {v}" for k, v in a.pins.items())
    return f"GPIO{a.gpio}"


def svg(d: SystemDiagram) -> str:
    N = len(d.actuators)
    ROW, top = 84, 120
    GX, GW, BX, BW, SX, SW, JX, JW = 30, 270, 390, 280, 870, 250, 1210, 230
    RX = SX - 26  # the actuator supply rail
    W = JX + JW + 30
    out = []
    board_lines = [d.board] + d.controller
    board_h = max(N * ROW, 40 + 18 * len(board_lines))
    rows = [top + 14 + k * ROW for k in range(N)]
    # remote
    if d.remote:
        ch = d.remote["channels"]
        gh = 66 + 18 * len(ch)
        gy = top
        out.append(_box(GX, gy, GW, gh, C["remote"]))
        out.append(_t(GX + 12, gy + 22, d.remote["label"], 14, "bold"))
        out.append(_t(GX + 12, gy + 40, f"sends {len(ch)} channels at {d.remote['rate']:g} Hz", 12, fill=C["muted"]))
        for k, (n, s) in enumerate(ch):
            out.append(_t(GX + 12, gy + 62 + 18 * k, n, 12, "bold"))
            out.append(_t(GX + 78, gy + 62 + 18 * k, s, 12))
        out.append(_t(GX + 12, gy + gh - 8, d.remote["note"], 11, fill=C["muted"]))
        my = gy + gh / 2
        out.append(_line([(GX + GW, my), (BX - 4, my)], C["radio"], 2, "7 5", True))
        out.append(_t((GX + GW + BX) / 2, my - 8, "ESP-NOW", 12, "bold", "middle", C["radio"]))
        out.append(_t((GX + GW + BX) / 2, my + 18, f"{d.remote['rate']:g} Hz", 11, anchor="middle", fill=C["radio"]))
    # board
    out.append(_box(BX, top, BW, board_h, C["board"]))
    out.append(_t(BX + 12, top + 24, board_lines[0], 14, "bold"))
    for k, s in enumerate(board_lines[1:]):
        out.append(_t(BX + 12, top + 46 + 18 * k, s, 12, fill=C["muted"] if k else C["ink"]))
    DX, DW = BX + BW + 40, 120  # the servo driver, when there is one
    if d.driver:
        sda, scl, addr = d.driver
        pwm = [a for a in d.actuators if a.driver == "pwm"]
        out.append(_box(DX, top, DW, board_h, C["driver"]))
        out.append(_t(DX + 10, top + 24, d.driver_part.split(" ")[0] if d.driver_part else "PCA9685", 14, "bold"))
        out.append(_t(DX + 10, top + 42, f"I2C 0x{addr:02X}", 12))
        if pwm:
            out.append(_t(DX + 10, top + 60, f"PWM {pwm[0].rate:g} Hz", 11, fill=C["muted"]))
            if len({a.pulse for a in pwm}) == 1:
                out.append(_t(DX + 10, top + 76, f"{pwm[0].pulse[0]:g}–{pwm[0].pulse[1]:g} µs", 11, fill=C["muted"]))
        iy = top + 46 + 18 * len(board_lines)  # below the board's own lines
        out.append(_line([(BX + BW, iy), (DX - 4, iy)], C["signal"], 2.2, arrow=True))
        out.append(_t(BX + BW - 10, iy + 4, f"SDA {sda}, SCL {scl}", 12, "bold", "end", C["signal"]))
        out.append(_t((BX + BW + DX) / 2, iy - 8, "I2C", 11, "bold", "middle", C["signal"]))
    for a, y in zip(d.actuators, rows):
        cy = y + 30
        sy = cy - 10
        if d.driver and a.driver == "pwm":
            out.append(_t(DX + DW - 10, sy + 4, f"ch{a.gpio}", 12, "bold", "end", C["signal"]))
            out.append(_line([(DX + DW, sy), (SX - 4, sy)], C["signal"], 1.8, arrow=True))
        else:
            out.append(_t(BX + BW - 10, sy + 4, _pin_text(a), 12, "bold", "end", C["signal"]))
            out.append(_line([(BX + BW, sy), (SX - 4, sy)], C["signal"], 1.8, arrow=True))
            label = (f"PWM {a.rate:g} Hz, {a.pulse[0]:g}–{a.pulse[1]:g} µs" if a.driver == "pwm"
                     else "serial servo bus" if a.driver == "bus" else f"{a.driver} driver")
            out.append(_t(BX + BW + 10, sy - 6, label, 11, fill=C["signal"]))
        # actuator
        out.append(_box(SX, y, SW, 62, C["servo"]))
        out.append(_t(SX + 12, y + 20, a.part or f"{a.field} servo", 13, "bold"))
        out.append(_t(SX + 12, y + 37, f"travel {_deg(*a.travel)}", 12))
        if a.supply and a.supply[0] is not None:
            run = f", ~{a.draw:.2g} A running" if a.draw else ""
            out.append(_t(SX + 12, y + 53, f"{a.supply[0]:g}–{a.supply[1]:g} V{run}", 11, fill=C["muted"]))
        # to the joint
        r = a.ratio
        out.append(_line([(SX + SW, cy), (JX - 4, cy)], C["mech"], 3, arrow=True))
        out.append(_t((SX + SW + JX) / 2, cy - 8, "direct" if abs(r - 1) < 1e-9 else f"{r:g} : 1", 11, "bold",
                      "middle", C["mech"]))
        out.append(_box(JX, y, JW, 62, C["joint"]))
        if a.source == "joint":
            out.append(_t(JX + 12, y + 20, f"{a.field} joint", 13, "bold"))
            out.append(_t(JX + 12, y + 37, f"range {_deg(a.travel[0] / r, a.travel[1] / r)}", 12))
            out.append(_t(JX + 12, y + 53, "target from the teleop map", 11, fill=C["muted"]))
        else:
            out.append(_t(JX + 12, y + 20, a.field, 13, "bold"))
            out.append(_t(JX + 12, y + 37, f"follows glove channel {a.source}", 12))
            out.append(_t(JX + 12, y + 53, f"scale {a.scale:g}, offset {a.offset:g}°", 11, fill=C["muted"]))
    # power
    py = top + board_h + 70
    height = py + 40
    if d.power:
        out.append(_t(GX, py - 22, "Power", 15, "bold"))
        srcs = [p for p in d.power if p.kind == "source"]
        convs = [p for p in d.power if p.kind == "converter"]
        convs.sort(key=lambda p: 0 if d.board_part in p.feeds else 1)
        PW, PH = 250, 66
        place = {}
        for k, p in enumerate(srcs):
            place[p.name] = (GX, py + k * (PH + 24))
        for k, p in enumerate(convs):
            x = BX + 15 if d.board_part in p.feeds else RX - 24
            place[p.name] = (x, py + k * (PH + 24))
        busx = GX + GW + 50
        for p in d.power:
            x, y = place[p.name]
            out.append(_box(x, y, PW, PH, C["psu"]))
            out.append(_t(x + 12, y + 20, p.name, 13, "bold"))
            out.append(_t(x + 12, y + 37, f"{p.vout:g} V out, {p.imax:g} A max", 12))
            sub = []
            if p.efficiency is not None:
                sub.append(f"{p.efficiency * 100:.0f}% efficient")
            if p.load:
                sub.append(f"load {p.load:.2g} A")
            if sub:
                out.append(_t(x + 12, y + 53, ", ".join(sub), 11, fill=C["muted"]))
            height = max(height, y + PH + 30)
            if p.fed_by and p.fed_by in place:
                fx, fy = place[p.fed_by]
                out.append(_line([(fx + PW, fy + PH / 2), (busx, fy + PH / 2), (busx, y + PH / 2), (x - 4, y + PH / 2)],
                                 C["power"], 2, arrow=True))
            if d.board_part in p.feeds:
                out.append(_line([(x + PW / 2, y), (x + PW / 2, top + board_h + 4)], C["power"], 2, arrow=True))
                out.append(_t(x + PW / 2 + 8, y - 12, f"{p.vout:g} V", 11, "bold", fill=C["power"]))
            fed_rows = [yy for a, yy in zip(d.actuators, rows) if a.rail == p.name]
            if fed_rows:
                out.append(_line([(RX, y), (RX, fed_rows[0] + 44)], C["power"], 2.4))
                for yy in fed_rows:
                    out.append(_line([(RX, yy + 44), (SX - 4, yy + 44)], C["power"], 1.6, arrow=True))
                    out.append(f'<circle cx="{RX}" cy="{yy + 44}" r="3" fill="{C["power"]}"/>')
                out.append(_t(RX - 6, y - 12, f"{p.vout:g} V rail", 11, "bold", "end", C["power"]))
    else:
        out.append(_t(GX, py - 22, "Power: not given (pass power: an elec.circuit(...) to draw it)", 12,
                      fill=C["muted"]))
    # checks and legend
    y = height + 10
    for s in d.checks:
        out.append(_t(GX, y, "✓ " + s, 12))
        y += 18
    leg = [("signal", C["signal"], None), ("power", C["power"], None), ("radio", C["radio"], "7 5"),
           ("mechanical drive", C["mech"], None)]
    lx = GX
    y += 12
    for n, col, dash in leg:
        out.append(_line([(lx, y - 4), (lx + 36, y - 4)], col, 2.4, dash))
        out.append(_t(lx + 44, y, n, 12))
        lx += 60 + 8 * len(n)
    out.append(_t(W - 30, y, f"Generated by Da Ponte from the robot's own values: {d.name}", 11, anchor="end",
                  fill=C["muted"]))
    H = y + 26
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H:.0f}" viewBox="0 0 {W} {H:.0f}" '
            'font-family="Segoe UI, Helvetica, Arial, sans-serif">', '<defs>']
    for col in (C["signal"], C["power"], C["radio"], C["mech"]):  # in this order: a set's order changes from run to run
        head.append(f'<marker id="a{col[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                    f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{col}"/></marker>')
    head.append("</defs>")
    head.append(f'<rect width="{W}" height="{H:.0f}" fill="#ffffff"/>')
    head.append(_t(GX, 44, d.title, 22, "bold"))
    head.append(_t(GX, 70, "System diagram: what drives what, on which pin, from which supply", 13, fill=C["muted"]))
    return "\n".join(head + out + ["</svg>"]) + "\n"


__all__ = ["SystemDiagram", "DiagramError", "build", "svg"]
