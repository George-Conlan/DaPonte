"""std.schematic: schematics written in Da Ponte, from KiCad's own symbol and footprint libraries (roadmap item 173).

    import std.schematic as sch;
    export const power = sch.schematic(name: "power_board", title: "5 V to 3.3 V",
        parts: [sch.part("J1", "Connector_Generic:Conn_01x02",
                         footprint: "Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical", value: "5V in"),
                sch.part("U1", "Regulator_Linear:AMS1117-3.3", footprint: "Package_TO_SOT_SMD:SOT-223-3_TabPin2"),
                sch.part("C1", "Device:C", footprint: "Capacitor_SMD:C_0805_2012Metric", value: "10u")],
        nets: [sch.net("+5V", ["J1.1", "U1.VI", "C1.1"], driven: true),
               sch.net("GND", ["J1.2", "U1.GND", "C1.2"], driven: true),
               sch.net("+3V3", ["U1.VO"])]);
    export const rules = sch.check(power);   // Da Ponte's own rules
    export const kicad = sch.erc(power);     // KiCad's rule check and its netlist, read back

Parts are KiCad symbols by library and name ("Device:R"), with a footprint ("Resistor_SMD:R_0805_2012Metric"); the
value and the footprint default to the symbol's own. A net lists its pins as PART.PIN, by number ("U1.3") or by name
("U1.VI"); a name several pins share is an error unless written "U1.GND*" (all of them). Every pin is in exactly one
net or listed in `unused` (KiCad no-connect flags). A net that power enters from outside (a connector, a battery)
says `driven: true`, and gets KiCad's power flag there.

sch.check is Da Ponte's: every pin accounted for, every symbol pin a pad of its footprint (the classic wrong-package
mistake), every net with power inputs driven, no two outputs fighting. sch.erc is KiCad's: the schematic Da Ponte
writes is checked by KiCad's ERC, and KiCad's own netlist of it must be exactly the declared nets, pin for pin; a
difference fails. `daponte build` writes the KiCad project and refuses to finish if the two disagree.

The symbols and footprints are KiCad's installed libraries: KiCad must be installed (or DAPONTE_KICAD_SHARE set).
"""

from __future__ import annotations

import json
from pathlib import Path

from . import typesys as T

for _k in ("SchPart", "SchNet", "SchRating", "SchLogic"):
    T.OPAQUE_MEMBERS[_k] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["Schematic"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["SystemDiagram"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"SchPart", "SchNet", "Schematic", "SystemDiagram", "SchRating", "SchLogic"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "part": (("ref", "text", True), ("symbol", "text", True), ("footprint", "text", False), ("value", "text", False)),
    "net": (("name", "text", True), ("pins", "textlist", True), ("driven", "bool", False),
            ("voltage", "voltage", False)),
    # electrical sense (roadmap item 173c): a pin's absolute maximum, a signal pin's logic family
    "rating": (("pin", "text", True), ("max", "voltage", True)),
    "logic": (("pin", "text", True), ("family", "text_literal", True), ("direction", "text_literal", True)),
    "schematic": (("name", "text_literal", True), ("parts", "any", True), ("nets", "any", True),
                  ("unused", "textlist", False), ("title", "text", False), ("ratings", "any", False),
                  ("logic", "any", False)),
    "robot": (("body", "any", True), ("name", "text_literal", True), ("title", "text", False), ("power", "any", False)),
    "system": (("robot", "any", True), ("name", "text_literal", True), ("title", "text", False),
               ("remote", "any", False), ("power", "any", False)),
    "check": (("schematic", "any", True),),
    "erc": (("schematic", "any", True),),
}

_LIBS = None


def libs():
    global _LIBS
    from . import kicad_lib as K

    if _LIBS is None:
        _LIBS = K.Libraries()
    return _LIBS


class SchError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "SCHEMATIC_INVALID", help


class PartVal:
    def __init__(self, part):
        self.part = part

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        p = self.part
        return f"SchPart({p.ref}: {p.symbol.lib_id} {p.value}, {len(p.symbol.pins)} pins, on {p.footprint})"

    def daponte_key(self):
        p = self.part
        return ("schpart", p.ref, p.symbol.lib_id, p.footprint, p.value)


class NetVal:
    def __init__(self, net):
        self.net = net

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        v = self.net.voltage
        at = f", {v[0]:.3g} to {v[1]:.3g} V" if v else ""
        return f"SchNet({self.net.name}: {', '.join(self.net.pins)}{', driven' if self.net.driven else ''}{at})"

    def daponte_key(self):
        return ("schnet", self.net.name, tuple(self.net.pins), self.net.driven, self.net.voltage)


class ElecVal:
    """A pin rating or a logic level declaration (roadmap item 173c)."""

    def __init__(self, item):
        self.item = item

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        i = self.item
        if hasattr(i, "max"):
            return f"SchRating({i.pin}: {i.max:g} V at most)"
        return f"SchLogic({i.pin}: {i.family} {i.direction})"

    def daponte_key(self):
        i = self.item
        return ("rating", i.pin, i.max) if hasattr(i, "max") else ("logic", i.pin, i.family, i.direction)


class SchematicVal:
    def __init__(self, circuit):
        self.circuit = circuit

    @property
    def name(self) -> str:
        return self.circuit.name

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        c = self.circuit
        pins = sum(len(p.symbol.pins) for p in c.parts)
        return f"Schematic({c.name}: {len(c.parts)} parts, {pins} pins, {len(c.nets)} nets, {len(c.unused)} unused)"

    def daponte_key(self):
        c = self.circuit
        return ("schematic", c.name, c.title, tuple((p.ref, p.symbol.lib_id, p.footprint, p.value) for p in c.parts),
                tuple((n.name, tuple(n.pins), n.driven, n.voltage) for n in c.nets), tuple(c.unused),
                tuple((r.pin, r.max) for r in c.ratings), tuple((g.pin, g.family, g.direction) for g in c.logic))


def build(v: SchematicVal, folder: Path) -> list:
    """Write the KiCad project; KiCad's netlist of it must equal the declared nets, or the build fails."""
    from . import schematic as S
    from .diagnostics import Diagnostic, Severity, DaPonteError

    folder.mkdir(parents=True, exist_ok=True)
    c = v.circuit
    st, lines = S.prove(c, folder, libs())
    if st == "fail":
        raise DaPonteError(Diagnostic("SCHEMATIC_INVALID", Severity.ERROR, f"{c.name}: KiCad does not read the "
                                    "schematic as declared:\n  " + "\n  ".join(lines), None))
    for extra in (f"{c.name}.net", f"{c.name}.erc.json"):
        (folder / extra).unlink(missing_ok=True)
    return [folder / f for f in S.write_files(c, libs())] + [folder / f"{c.name}.kicad_pro"]


# ---------------------------------------------------------------- checker and evaluator

def _is_list_of(t, kind) -> bool:
    if not isinstance(t, T.ArrayType):
        return False
    el = t.elem
    if isinstance(el, T.OpaqueType):
        return el.kind == kind
    return not isinstance(el, (T.QType, T.TextType, T.ArrayType))


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "part":
        return T.OpaqueType("SchPart")
    if fn == "net":
        return T.OpaqueType("SchNet")
    if fn == "rating":
        return T.OpaqueType("SchRating")
    if fn == "logic":
        from .schematic import LOGIC_FAMILIES

        for key, allowed in (("family", tuple(LOGIC_FAMILIES)), ("direction", ("output", "input"))):
            v = bound[key][0].value.value
            if v not in allowed:
                ck.diags.error("TYPE_MISMATCH", f"{key} is one of {', '.join(repr(x) for x in allowed)}, not {v!r}",
                               bound[key][0].span)
                return T.ERROR
        return T.OpaqueType("SchLogic")
    if fn == "robot":
        arg, t = bound["body"]
        if not (isinstance(t, T.OpaqueType) and t.kind in ("BodyFirmware", "ArmFirmware")):
            ck.diags.error("TYPE_MISMATCH", "std.schematic: 'body' must be a robot's board from fw.body(...) or "
                           f"fw.arm(...), found {t}", arg.span)
            return T.ERROR
        if "power" in bound and not (isinstance(bound["power"][1], T.OpaqueType) and bound["power"][1].kind == "Circuit"):
            ck.diags.error("TYPE_MISMATCH", f"std.schematic: 'power' must be from elec.circuit(...), found "
                           f"{bound['power'][1]}", bound["power"][0].span)
            return T.ERROR
        return T.OpaqueType("Schematic")
    if fn == "system":
        for key, kinds, what in (("robot", ("BodyFirmware", "ArmFirmware"), "fw.body(...) or fw.arm(...)"),
                                 ("remote", ("GloveFirmware",), "fw.glove(...)"),
                                 ("power", ("Circuit",), "elec.circuit(...)")):
            if key not in bound:
                continue
            arg, t = bound[key]
            if not (isinstance(t, T.OpaqueType) and t.kind in kinds):
                ck.diags.error("TYPE_MISMATCH", f"std.schematic: '{key}' must be from {what}, found {t}", arg.span)
                return T.ERROR
        return T.OpaqueType("SystemDiagram")
    if fn == "schematic":
        for key, kind, maker in (("parts", "SchPart", "part"), ("nets", "SchNet", "net"),
                                 ("ratings", "SchRating", "rating"), ("logic", "SchLogic", "logic")):
            if key not in bound:
                continue
            if not _is_list_of(bound[key][1], kind):
                ck.diags.error("TYPE_MISMATCH", f"std.schematic: '{key}' must be a list of sch.{maker}(...)",
                               bound[key][0].span)
                return T.ERROR
        return T.OpaqueType("Schematic")
    arg, t = bound["schematic"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "Schematic"):
        ck.diags.error("TYPE_MISMATCH", f"std.schematic: 'schematic' must be sch.schematic(...), found {t}", arg.span)
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from . import kicad_lib as K
    from . import schematic as S
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "part":
            ref = a["ref"]
            if not ref or not ref[0].isalpha() or any(ch in ref for ch in " .,:;\"'"):
                raise SchError(f"'{ref}' is not a reference: a letter, then letters and digits (R1, U2, J10)")
            try:
                sym = libs().symbol(a["symbol"])
            except K.LibraryError as err:
                raise SchError(str(err)) from None
            fp = a.get("footprint") or sym.properties.get("Footprint", "")
            if not fp:
                raise SchError(f"{ref}: {sym.lib_id} has no footprint of its own; give one, e.g. footprint: "
                               "\"Resistor_SMD:R_0805_2012Metric\"")
            return PartVal(S.Part(ref, sym, fp, a.get("value") or sym.properties.get("Value", sym.lib_id)))
        if fn == "net":
            if not a["name"] or any(ch in a["name"] for ch in " \"\\"):
                raise SchError(f"'{a['name']}' is not a net name: no spaces or quotes")
            if not a["pins"]:
                raise SchError(f"net {a['name']} has no pins")
            voltage = None
            if "voltage" in a:
                from . import tolerance as tl

                q = a["voltage"]
                lo = hi = q.n
                if getattr(q, "c", None):
                    r = tl.analyze(q.n, q.c)
                    lo, hi = q.n + r.wc_lower, q.n + r.wc_upper
                voltage = (lo, hi)
            return NetVal(S.Net(a["name"], list(a["pins"]), bool(a.get("driven", False)), voltage))
        if fn == "rating":
            if a["max"].n <= 0:
                raise SchError(f"{a['pin']}: a rating is a positive voltage")
            return ElecVal(S.Rating(a["pin"], a["max"].n))
        if fn == "logic":
            return ElecVal(S.Logic(a["pin"], a["family"], a["direction"]))
        if fn == "schematic":
            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise SchError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            names = [n.net.name for n in a["nets"]]
            if len(set(names)) != len(names):
                dup = sorted({n for n in names if names.count(n) > 1})
                raise SchError(f"each net is declared once; {', '.join(dup)} is declared twice",
                               help="put all of a net's pins in one sch.net(...)")
            c = S.Circuit(name, a.get("title", name), [p.part for p in a["parts"]], [n.net for n in a["nets"]],
                          list(a.get("unused", [])), [r.item for r in a.get("ratings", [])],
                          [g.item for g in a.get("logic", [])])
            try:
                S.connectivity(c)  # every pin reference resolves: a typo is an error here, not a floating pin
            except S.SchematicError as err:
                raise SchError(str(err), help=err.help) from None
            return SchematicVal(c)
        if fn == "robot":
            from .schematic_robot import robot_circuit

            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise SchError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            try:
                c = robot_circuit(a["body"], name, a.get("title", f"{name}: wiring"), libs(), a.get("power"))
                S.connectivity(c)
            except (S.SchematicError, K.LibraryError) as err:
                raise SchError(str(err), help=getattr(err, "help", None)) from None
            except Exception as err:  # the power circuit's analysis (system_diagram.DiagramError)
                if type(err).__name__ != "DiagramError":
                    raise
                raise SchError(str(err), help=getattr(err, "help", None)) from None
            return SchematicVal(c)
        if fn == "system":
            from . import system_diagram as SD

            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise SchError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            try:
                return SD.build(a["robot"], name, a.get("title", name), a.get("remote"), a.get("power"))
            except SD.DiagramError as err:
                raise SchError(str(err), help=err.help) from None
        sv: SchematicVal = a["schematic"]
        if fn == "check":
            ok, lines = S.check(sv.circuit, libs())
            st = "pass" if ok else "fail"
            return TestVal(st, "\n".join([f"{sv.name}: {st} (Da Ponte's schematic rules)"] + ["  " + x for x in lines]))
        st, lines = S.prove(sv.circuit, None, libs())
        return TestVal(st, "\n".join([f"{sv.name}: {st} (KiCad's ERC and netlist, read back)"]
                                     + ["  " + x for x in lines]))
    except SchError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
