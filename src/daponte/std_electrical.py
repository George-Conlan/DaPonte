"""std.electrical: declared pins, wires, and the checks that keep hobby robots from frying (spec 9.9).

Each part lists its pins with a kind and the limits that matter:

    power_out   voltage, max_current      (a battery, regulator, BEC, board 5 V pin)
    power_in    min, max, draw            (what a device accepts and its worst-case current)
    signal_out  level                     (logic-high voltage it drives)
    signal_in   max, min_high (optional)  (highest safe voltage; lowest voltage read as "high")
    ground

`circuit(parts:, wires:)` checks every wire and every net and reports all problems at once.
This is a check of declared values (spec 9.9): it does not simulate the circuit.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PIN_KINDS = ("power_out", "power_in", "signal_out", "signal_in", "ground")
PIN_FIELDS = {  # which numeric fields each kind takes: name -> required?
    "power_out": {"voltage": True, "max_current": True},
    "power_in": {"min": True, "max": True, "draw": True},
    "signal_out": {"level": True},
    "signal_in": {"max": True, "min_high": False},
    "ground": {},
}

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "pin": (("name", "pinname", True), ("kind", "pinkind", True), ("voltage", "voltage", False),
            ("max_current", "current", False), ("min", "voltage", False), ("max", "voltage", False),
            ("draw", "current", False), ("level", "voltage", False), ("min_high", "voltage", False)),
    "part": (("name", "text", True), ("pins", "pindefs", True)),
    "converter": (("name", "text", True), ("input_min", "voltage", True), ("input_max", "voltage", True),
                  ("output", "voltage", True), ("max_current", "current", True), ("efficiency", "scalar", False)),
    "wire": (("from", "pinref", True), ("to", "pinref", True)),
    "circuit": (("parts", "elecparts", True), ("wires", "wires", True), ("mates", "mates", False),
                ("cables", "cables", False)),
    # connectors and cables (spec 10.8.7): an explicit chain of identities, never matching labels
    "connector": (("name", "text", True), ("family", "text", True), ("gender", "gender", True),
                  ("contacts", "count", True), ("rating", "current", True)),
    "mate": (("a", "connector", True), ("b", "connector", True)),
    "cable": (("name", "text", True), ("from", "connector", True), ("to", "connector", True),
              ("map", "contactmap", True), ("rating", "current", True)),
    "contact": (("connector", "connector", True), ("number", "count", True)),
    "link": (("from", "pinref", True), ("to", "pinref", True), ("enter", "contact", True), ("exit", "contact", True)),
    "load": (("circuit", "circuit", True), ("source", "pinref", True)),
    # power budgets (spec 9.9): a battery's capacity, duty-cycle phases, and the budget over a cycle
    "battery": (("name", "text", True), ("voltage", "voltage", True), ("capacity", "charge", True),
                ("max_current", "current", True), ("usable", "scalar", False)),
    "phase": (("name", "text", True), ("duration", "time", True), ("active", "elecparts", True),
              ("others", "scalar", False)),
    "budget": (("circuit", "circuit", True), ("source", "pinref", True), ("phases", "phases", True)),
}


from . import typesys as _T  # noqa: E402

_T.NAMEABLE_OPAQUE.update({"Connector", "Mate", "Cable", "Contact"})


class ElecError(Exception):
    def __init__(self, code: str, message: str, notes: list[str] | None = None, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.notes = notes or []
        self.help = help


@dataclass
class PinDef:
    name: str
    kind: str
    values: dict  # field -> Q


@dataclass
class ElecPart:
    name: str
    pins: dict  # name -> PinDef
    efficiency: float | None = None  # set for converters (regulators, BECs): pins vin, out, gnd
    capacity_ah: float | None = None  # set for batteries: rated capacity
    usable: float = 0.8  # batteries: fraction of the rated capacity the budget may use


@dataclass
class PhaseVal:
    name: str
    duration: float  # s
    active: list  # ElecParts drawing their rated current in this phase
    others: float  # fraction of rated current every other load draws


@dataclass
class BudgetVal:
    source: str
    voltage: float  # V
    rows: list  # (phase name, duration s, current A)
    capacity_ah: float | None
    usable: float
    max_current: float

    @property
    def cycle(self) -> float:
        return sum(d for _, d, _ in self.rows)

    @property
    def average(self) -> float:
        return sum(d * i for _, d, i in self.rows) / self.cycle

    @property
    def peak(self) -> float:
        return max(i for _, _, i in self.rows)

    def runtime(self) -> float | None:
        if self.capacity_ah is None or self.average <= 0:
            return None
        return self.capacity_ah * self.usable * 3600 / self.average

    def report(self) -> str:
        lines = [f"{self.source} at {self.voltage:g} V over a {self.cycle:g} s cycle: average {self.average:.4g} A, "
                 f"peak {self.peak:.4g} A (limit {self.max_current:g} A)"]
        lines += [f"  {n}: {d:g} s at {i:.4g} A" for n, d, i in self.rows]
        rt = self.runtime()
        if rt is not None:
            lines.append(f"  runtime about {rt / 3600:.3g} h from {self.capacity_ah * self.usable:.3g} Ah usable "
                         f"({self.usable * 100:g}% of {self.capacity_ah:g} Ah); assumes constant-current discharge, "
                         "no voltage sag, temperature or ageing effects")
        return "\n".join(lines)

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import OptVal, Q

        amps = units.lookup("A")
        if name == "peak":
            return Q(self.peak, units.dim(I=1), None, amps)
        if name == "average":
            return Q(self.average, units.dim(I=1), None, amps)
        if name == "cycle":
            return Q(self.cycle, units.dim(T=1), None, units.lookup("s"))
        if name == "energy":
            return Q(self.voltage * self.average * self.cycle, units.dim(M=1, L=2, T=-2), units.ENERGY,
                     units.parse("W*h"))
        if name == "runtime":
            rt = self.runtime()
            return OptVal(rt is not None, Q(rt, units.dim(T=1), None, units.lookup("h")) if rt is not None else None)
        if name == "report":
            return self.report()
        raise AttributeError(name)


@dataclass
class PinRef:
    part: ElecPart
    pin: str

    @property
    def d(self) -> PinDef:
        return self.part.pins[self.pin]

    def label(self) -> str:
        return f"{self.part.name}.{self.pin}"


@dataclass
class Wire:
    a: PinRef
    b: PinRef
    enter: object = None  # ContactVal: a link enters the harness here ...
    exit: object = None  # ... and must come out here


@dataclass
class ConnectorVal:
    name: str
    family: str
    gender: str
    contacts: int
    rating: float  # A per contact


@dataclass
class MateVal:
    a: ConnectorVal
    b: ConnectorVal


@dataclass
class CableVal:
    name: str
    end_a: ConnectorVal
    end_b: ConnectorVal
    pairs: list  # (contact at end_a, contact at end_b)
    rating: float  # A per conductor


@dataclass
class ContactVal:
    connector: ConnectorVal
    number: int

    def label(self) -> str:
        return f"{self.connector.name} contact {self.number}"


def trace(start: ContactVal, mates: list, cables: list, limit: int = 64):
    """Follow a contact through mates and cables: [(element description, rating A)], and where it ends."""
    path = [(start.label(), start.connector.rating)]
    conn, n = start.connector, start.number
    used: set = set()
    for _ in range(limit):
        step = None
        for k, m in enumerate(mates):
            if ("m", k) in used:
                continue
            if m.a is conn or m.b is conn:
                other = m.b if m.a is conn else m.a
                step = (("m", k), other, n, f"mated to {other.name} contact {n}", other.rating)
                break
        if step is None:
            for k, c in enumerate(cables):
                if ("c", k) in used:
                    continue
                if c.end_a is conn or c.end_b is conn:
                    a_side = c.end_a is conn
                    to = [j if a_side else i for i, j in c.pairs if (i if a_side else j) == n]
                    if not to:
                        raise ElecError("ELEC_MAPPING_MISMATCH", f"{conn.name} contact {n} has no conductor in cable "
                                        f"'{c.name}'", help="add it to the cable's map: [[from contact, to contact], ...]")
                    if len(to) > 1:
                        raise ElecError("ELEC_MAPPING_MISMATCH", f"{conn.name} contact {n} fans out to contacts "
                                        f"{', '.join(map(str, to))} through cable '{c.name}'; a link needs one path")
                    other = c.end_b if a_side else c.end_a
                    step = (("c", k), other, to[0], f"cable '{c.name}' conductor to {other.name} contact {to[0]}",
                            min(c.rating, other.rating))
                    break
        if step is None:
            return path, conn, n
        used.add(step[0])
        conn, n = step[1], step[2]
        path.append((step[3], step[4]))
    raise ElecError("ELEC_MAPPING_MISMATCH", f"the harness from {start.label()} loops")


def check_links(c: "Circuit", mates: list, cables: list) -> None:
    """Each link must come out where it is declared to, and its current must fit every contact and conductor."""
    problems = []
    for m in mates:
        a, b = m.a, m.b
        if a.family != b.family or a.gender == b.gender or a.contacts != b.contacts:
            why = ("different families" if a.family != b.family else
                   "two of the same gender" if a.gender == b.gender else "different contact counts")
            problems.append(("ELEC_CONNECTOR_MISMATCH", f"{a.name} ({a.family} {a.gender}, {a.contacts} contacts) cannot "
                             f"mate with {b.name} ({b.family} {b.gender}, {b.contacts} contacts): {why}"))
    for cb in cables:
        for i, j in cb.pairs:
            if not (1 <= i <= cb.end_a.contacts and 1 <= j <= cb.end_b.contacts):
                problems.append(("ELEC_MAPPING_MISMATCH", f"cable '{cb.name}' maps contact {i} to {j}, outside "
                                 f"{cb.end_a.name} (1-{cb.end_a.contacts}) or {cb.end_b.name} (1-{cb.end_b.contacts})"))
    if problems:
        _raise(problems)
    for w in c.wires:
        if w.enter is None:
            continue
        path, conn, n = trace(w.enter, mates, cables)
        if conn is not w.exit.connector or n != w.exit.number:
            problems.append(("ELEC_MAPPING_MISMATCH", f"the link {w.a.label()} → {w.b.label()} enters at "
                             f"{w.enter.label()} and arrives at {conn.name} contact {n}, not {w.exit.label()}"))
            continue
        current = 0.0
        for end in (w.a, w.b):
            if end.d.kind == "power_in":
                current += _v(end.d.values["draw"])
        weakest = min(path, key=lambda p: p[1])
        if current > weakest[1] + 1e-9:
            problems.append(("ELEC_OVERCURRENT", f"the link {w.a.label()} → {w.b.label()} carries {current:g} A, but "
                             f"{weakest[0]} is rated {weakest[1]:g} A"))
    if problems:
        _raise(problems)


@dataclass
class Circuit:
    parts: list
    wires: list
    loads: dict = field(default_factory=dict)  # id(PinDef) of power_out -> total draw (A)
    derived: dict = field(default_factory=dict)  # id(PinDef) of a converter's vin -> computed draw (A)


def _v(q) -> float:
    return q.n


def make_pin(a: dict) -> PinDef:
    kind = a["kind"]
    allowed = PIN_FIELDS[kind]
    given = {k: v for k, v in a.items() if k not in ("name", "kind")}
    extra = [k for k in given if k not in allowed]
    if extra:
        raise ElecError("ELEC_PIN_INVALID", f"pin '{a['name']}' is {kind}, which has no {', '.join(extra)}",
                        help=f"{kind} pins take: {', '.join(allowed) or 'nothing'}")
    missing = [k for k, req in allowed.items() if req and k not in given]
    if missing:
        raise ElecError("ELEC_PIN_INVALID", f"{kind} pin '{a['name']}' needs {', '.join(missing)}")
    if kind == "power_in" and _v(given["min"]) > _v(given["max"]):
        raise ElecError("ELEC_PIN_INVALID", f"pin '{a['name']}': min is above max")
    return PinDef(a["name"], kind, given)


def check(c: Circuit) -> Circuit:
    problems: list[tuple[str, str]] = []
    in_circuit = {id(p) for p in c.parts}
    for w in c.wires:
        for end in (w.a, w.b):
            if id(end.part) not in in_circuit:
                problems.append(("ELEC_PART_MISSING", f"wire uses {end.label()}, but '{end.part.name}' is not in "
                                 "the circuit's parts list"))
    if problems:
        _raise(problems)

    # Nets: pins joined by wires (union-find over pin identities).
    parent: dict[int, int] = {}
    pins: dict[int, PinRef] = {}

    def find(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for w in c.wires:
        ka, kb = id(w.a.d), id(w.b.d)
        pins[ka], pins[kb] = w.a, w.b
        parent[find(ka)] = find(kb)
    nets: dict[int, list[PinRef]] = {}
    for k, ref in pins.items():
        nets.setdefault(find(k), []).append(ref)

    # Converters: input current follows from what the output feeds, P_in = P_out / efficiency.
    # Repeat until stable so chains (battery -> 12 V -> 5 V) resolve; a loop never settles.
    net_of = {id(r.d): net for net in nets.values() for r in net}

    def draw_of(d: PinDef) -> float:
        return c.derived[id(d)] if id(d) in c.derived else _v(d.values["draw"])

    converters = [p for p in c.parts if p.efficiency is not None]
    for _ in range(len(converters) + 2):
        changed = False
        for conv in converters:
            vin, out = conv.pins["vin"], conv.pins["out"]
            load = sum(draw_of(r.d) for r in net_of.get(id(out), []) if r.d.kind == "power_in")
            supply = [r for r in net_of.get(id(vin), []) if r.d.kind == "power_out"]
            new = (load * _v(out.values["voltage"]) / (conv.efficiency * _v(supply[0].d.values["voltage"]))
                   if supply else 0.0)
            if abs(new - c.derived.get(id(vin), -1.0)) > 1e-12:
                c.derived[id(vin)] = new
                changed = True
        if not changed:
            break
    else:
        if converters:
            problems.append(("ELEC_CONVERTER_LOOP", "converters feed each other in a loop, so their currents "
                             "cannot be worked out: " + ", ".join(p.name for p in converters)))

    for net in nets.values():
        kinds = {r.d.kind for r in net}
        names = ", ".join(r.label() for r in net)
        sources = [r for r in net if r.d.kind in ("power_out", "signal_out")]
        if "ground" in kinds and kinds != {"ground"}:
            problems.append(("ELEC_SHORT", f"ground is wired to a non-ground pin: {names}"))
            continue
        if len(sources) > 1:
            problems.append(("ELEC_DIRECTION", f"two outputs drive the same wire: "
                             f"{', '.join(r.label() for r in sources)}"))
        power = [r for r in net if r.d.kind == "power_out"]
        sig = [r for r in net if r.d.kind == "signal_out"]
        for r in net:
            k = r.d.kind
            if k == "power_in":
                if sig and not power:
                    problems.append(("ELEC_DIRECTION", f"{r.label()} is a power input but is wired to a signal "
                                     f"output ({sig[0].label()})"))
                for p in power:
                    v = _v(p.d.values["voltage"])
                    lo, hi = _v(r.d.values["min"]), _v(r.d.values["max"])
                    if not lo - 1e-9 <= v <= hi + 1e-9:
                        problems.append(("ELEC_VOLTAGE_MISMATCH",
                                         f"{p.label()} supplies {v:g} V but {r.label()} accepts {lo:g}–{hi:g} V"))
            elif k == "signal_in":
                for p in power:
                    problems.append(("ELEC_DIRECTION", f"{r.label()} is a signal input wired to a power output "
                                     f"({p.label()})"))
                for s in sig:
                    level = _v(s.d.values["level"])
                    if level > _v(r.d.values["max"]) + 1e-9:
                        problems.append(("ELEC_VOLTAGE_MISMATCH",
                                         f"{s.label()} drives {level:g} V but {r.label()} tolerates at most "
                                         f"{_v(r.d.values['max']):g} V"))
                    elif "min_high" in r.d.values and level < _v(r.d.values["min_high"]) - 1e-9:
                        problems.append(("ELEC_SIGNAL_TOO_WEAK",
                                         f"{s.label()} drives {level:g} V but {r.label()} needs at least "
                                         f"{_v(r.d.values['min_high']):g} V to read a high"))
        # Current budget for each supply on this net.
        for p in power:
            draw = sum(draw_of(r.d) for r in net if r.d.kind == "power_in")
            c.loads[id(p.d)] = draw
            limit = _v(p.d.values["max_current"])
            if draw > limit + 1e-9:
                users = [r.label() for r in net if r.d.kind == "power_in"]
                problems.append(("ELEC_OVERCURRENT",
                                 f"{p.label()} can supply {limit:g} A, but {len(users)} device(s) on it can draw "
                                 f"{draw:g} A together ({', '.join(users)})"))

    # Every power input must be powered.
    for part in c.parts:
        for d in part.pins.values():
            if d.kind == "power_in":
                net = next((n for n in nets.values() if any(r.d is d for r in n)), [])
                if not any(r.d.kind == "power_out" for r in net):
                    problems.append(("ELEC_UNPOWERED", f"{part.name}.{d.name} is not connected to any supply"))

    # Parts that exchange signals must share a ground.
    ground_net = {}
    for k, net in nets.items():
        for r in net:
            if r.d.kind == "ground":
                ground_net.setdefault(id(r.part), set()).add(k)
    for net in nets.values():
        drivers = [r for r in net if r.d.kind == "signal_out"]
        for d in drivers:
            for r in net:
                if r.d.kind != "signal_in" or r.part is d.part:
                    continue
                a, b = ground_net.get(id(d.part), set()), ground_net.get(id(r.part), set())
                if not (a & b):
                    problems.append(("ELEC_NO_COMMON_GROUND",
                                     f"{d.label()} drives {r.label()}, but {d.part.name} and {r.part.name} share no "
                                     "ground wire, so the signal has no reference"))
    if problems:
        _raise(problems)
    c.nets = list(nets.values())  # type: ignore[attr-defined]
    return c


def source_current(c: Circuit, source: "PinRef", scale: dict) -> float:
    """Current out of `source` when each part's loads draw `scale[id(part)]` x their rated current
    (converters pass their output load back to their input through their efficiency)."""
    nets = getattr(c, "nets", [])
    net_of = {id(r.d): net for net in nets for r in net}
    derived: dict = {}

    def draw_of(r) -> float:
        if id(r.d) in derived:
            return derived[id(r.d)]
        return _v(r.d.values["draw"]) * scale.get(id(r.part), 1.0)

    converters = [p for p in c.parts if p.efficiency is not None]
    for _ in range(len(converters) + 2):
        for conv in converters:
            vin, out = conv.pins["vin"], conv.pins["out"]
            load = sum(draw_of(r) for r in net_of.get(id(out), []) if r.d.kind == "power_in")
            supply = [r for r in net_of.get(id(vin), []) if r.d.kind == "power_out"]
            derived[id(vin)] = (load * _v(out.values["voltage"]) / (conv.efficiency * _v(supply[0].d.values["voltage"]))
                                if supply else 0.0)
    return sum(draw_of(r) for r in net_of.get(id(source.d), []) if r.d.kind == "power_in")


def budget(c: Circuit, source: "PinRef", phases: list) -> BudgetVal:
    if source.d.kind != "power_out":
        raise ElecError("ELEC_PIN_INVALID", f"elec.budget needs a power_out pin; {source.label()} is {source.d.kind}")
    if not phases:
        raise ElecError("POWER_BUDGET_INVALID", "a budget needs at least one phase")
    in_circuit = {id(p) for p in c.parts}
    rows = []
    for ph in phases:
        if ph.duration <= 0 or not 0 <= ph.others <= 1:
            raise ElecError("POWER_BUDGET_INVALID", f"phase '{ph.name}': duration must be positive and others: a "
                            "fraction from 0 to 1")
        missing = [p.name for p in ph.active if id(p) not in in_circuit]
        if missing:
            raise ElecError("ELEC_PART_MISSING", f"phase '{ph.name}' makes {', '.join(missing)} active, but it is not "
                            "in the circuit")
        active = {id(p) for p in ph.active}
        scale = {id(p): (1.0 if id(p) in active else ph.others) for p in c.parts if p.efficiency is None}
        rows.append((ph.name, ph.duration, source_current(c, source, scale)))
    b = BudgetVal(source.label(), _v(source.d.values["voltage"]), rows, source.part.capacity_ah,
                  source.part.usable, _v(source.d.values["max_current"]))
    if b.peak > b.max_current + 1e-9:
        worst = max(rows, key=lambda r: r[2])
        raise ElecError("ELEC_OVERCURRENT", f"in phase '{worst[0]}' {source.label()} must supply {worst[2]:.4g} A but "
                        f"can supply {b.max_current:g} A")
    return b


def _register_members() -> None:
    from . import units as u
    T.OPAQUE_MEMBERS["PowerBudget"] = {
        "peak": T.QType(u.dim(I=1)), "average": T.QType(u.dim(I=1)), "cycle": T.QType(u.dim(T=1)),
        "energy": T.QType(u.dim(M=1, L=2, T=-2), u.ENERGY), "runtime": T.OptionType(T.QType(u.dim(T=1))),
        "report": T.TEXT,
    }


def _raise(problems: list[tuple[str, str]]) -> None:
    code, first = problems[0]
    rest = [f"{c}: {m}" for c, m in problems[1:]]
    raise ElecError(code, first + (f" (and {len(rest)} more problem{'s' if len(rest) != 1 else ''})" if rest else ""),
                    notes=rest, help="this checks declared values only; it is not a circuit simulation (spec 9.9)")


# ------------------------------------------------------------------ checker and evaluator hooks
# (registered in domains.py; the checker and evaluator dispatch here)

from . import typesys as T
from . import units as _units
from .syntax import ArrayLit


_register_members()


def ret_type(ck, fn: str, bound: dict, e):
    if fn == "battery":
        return T.ElecPartType(frozenset({"out", "gnd"}))
    if fn == "phase":
        return T.OpaqueType("PowerPhase")
    if fn == "budget":
        return T.OpaqueType("PowerBudget")
    if fn == "pin":
        return T.OpaqueType("PinDef", bound["name"][0].value.value)  # type: ignore[attr-defined]
    if fn == "part":
        arg = bound["pins"][0]
        names: list[str] = []
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                pt = ck.node_types.get(id(item))
                n = pt.detail if isinstance(pt, T.OpaqueType) else ""
                if n in names:
                    ck.diags.error("ELEC_PIN_INVALID", f"two pins are named '{n}'", item.span)
                    return T.ERROR
                names.append(n)
        return T.ElecPartType(frozenset(names))
    if fn == "converter":
        return T.ElecPartType(frozenset({"vin", "out", "gnd"}))
    if fn in ("wire", "link"):
        return T.OpaqueType("Wire")
    if fn in ("connector", "mate", "cable", "contact"):
        return T.OpaqueType({"connector": "Connector", "mate": "Mate", "cable": "Cable", "contact": "Contact"}[fn])
    if fn == "circuit":
        return T.OpaqueType("Circuit")
    return T.QType(_units.dim(I=1))  # load


def call(ev, fn: str, e, env, owner):
    from .evaluator import (MECH_OPS, Q, Vec3, _fail, qadd, qmul)  # noqa: F401
    from dataclasses import replace  # noqa: F401
    from . import units  # noqa: F401
    from . import std_electrical as el

    a = ev._bind_std(el.SIGNATURES[fn], e, env, owner)
    try:
        if fn == "pin":
            return el.make_pin(a)
        if fn == "part":
            return el.ElecPart(a["name"], {p.name: p for p in a["pins"]})  # type: ignore[union-attr]
        if fn == "converter":
            eff = a["efficiency"].n if "efficiency" in a else 0.85  # type: ignore[union-attr]
            if not 0 < eff <= 1:
                raise el.ElecError("ELEC_PIN_INVALID", f"converter '{a['name']}': efficiency must be between 0 and 1 "
                                   f"(e.g. 0.9 for 90%), not {eff:g}")
            if a["output"].n <= 0:  # type: ignore[union-attr]
                raise el.ElecError("ELEC_PIN_INVALID", f"converter '{a['name']}': its output voltage must be positive")
            pins = {
                "vin": el.PinDef("vin", "power_in", {"min": a["input_min"], "max": a["input_max"],
                                                     "draw": Q(0.0, units.dim(I=1))}),
                "out": el.PinDef("out", "power_out", {"voltage": a["output"], "max_current": a["max_current"]}),
                "gnd": el.PinDef("gnd", "ground", {}),
            }
            return el.ElecPart(a["name"], pins, eff)  # type: ignore[arg-type]
        if fn == "battery":
            cap = a["capacity"].n / 3600  # type: ignore[union-attr]
            usable = a["usable"].n if "usable" in a else 0.8  # type: ignore[union-attr]
            if cap <= 0 or not 0 < usable <= 1:
                raise el.ElecError("POWER_BUDGET_INVALID", "battery capacity must be positive and usable a fraction "
                                   "above 0 and at most 1")
            pins = {"out": el.PinDef("out", "power_out", {"voltage": a["voltage"], "max_current": a["max_current"]}),
                    "gnd": el.PinDef("gnd", "ground", {})}
            return el.ElecPart(a["name"], pins, None, cap, usable)  # type: ignore[arg-type]
        if fn == "phase":
            return el.PhaseVal(a["name"], a["duration"].n, list(a["active"]),  # type: ignore[arg-type,union-attr]
                               a["others"].n if "others" in a else 0.1)  # type: ignore[union-attr]
        if fn == "budget":
            return el.budget(a["circuit"], a["source"], list(a["phases"]))  # type: ignore[arg-type]
        if fn == "wire":
            return el.Wire(a["from"], a["to"])  # type: ignore[arg-type]
        if fn == "connector":
            n = int(a["contacts"].n)  # type: ignore[union-attr]
            if n < 1 or a["rating"].n <= 0:  # type: ignore[union-attr]
                raise el.ElecError("ELEC_PIN_INVALID", "a connector needs at least one contact and a positive rating")
            return el.ConnectorVal(a["name"], a["family"], a["gender"], n, a["rating"].n)  # type: ignore[arg-type,union-attr]
        if fn == "mate":
            return el.MateVal(a["a"], a["b"])  # type: ignore[arg-type]
        if fn == "cable":
            pairs = [(int(p[0].n), int(p[1].n)) for p in a["map"]]  # type: ignore[union-attr]
            return el.CableVal(a["name"], a["from"], a["to"], pairs, a["rating"].n)  # type: ignore[arg-type,union-attr]
        if fn == "contact":
            k = int(a["number"].n)  # type: ignore[union-attr]
            if not 1 <= k <= a["connector"].contacts:  # type: ignore[union-attr]
                raise el.ElecError("ELEC_MAPPING_MISMATCH", f"{a['connector'].name} has contacts 1-"  # type: ignore[union-attr]
                                   f"{a['connector'].contacts}, not {k}")  # type: ignore[union-attr]
            return el.ContactVal(a["connector"], k)  # type: ignore[arg-type]
        if fn == "link":
            return el.Wire(a["from"], a["to"], a["enter"], a["exit"])  # type: ignore[arg-type]
        if fn == "circuit":
            c = el.check(el.Circuit(list(a["parts"]), list(a["wires"])))  # type: ignore[arg-type]
            el.check_links(c, list(a.get("mates") or []), list(a.get("cables") or []))  # type: ignore[arg-type]
            return c
        src: el.PinRef = a["source"]  # type: ignore[assignment]
        if src.d.kind != "power_out":
            raise el.ElecError("ELEC_PIN_INVALID", f"elec.load needs a power_out pin; {src.label()} is "
                               f"{src.d.kind}")
        draw = a["circuit"].loads.get(id(src.d), 0.0)  # type: ignore[union-attr]
        return Q(draw, units.dim(I=1), None, units.lookup("A"))
    except el.ElecError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
