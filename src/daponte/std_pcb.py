"""std.pcb: board snapshots from a PCB tool (spec 10.8; roadmap item 63).

The PCB application owns the schematic, layout and rule checks. Da Ponte consumes a *board snapshot*: a
versioned, immutable package (a JSON manifest plus content-addressed assets) made by an explicit offline
refresh job. Building a robot never runs the PCB tool (PCB08, PCB11).

    @electrical module board {
        import std.pcb as pcb;
        export const ctrl = pcb.load_snapshot(file: "boards/ctrl/snapshot.json");
    }
    @cad module case {
        import std.cad as cad;
        export const ctrl_board = cad.board(board.ctrl);   // a Part; mounting holes are named features
        export const post = cad.translate(cad.cylinder(radius: 3 mm, height: 6 mm),
                                          x: ctrl_board.features.H2.x, y: ctrl_board.features.H2.y);
    }

Loading checks, before anything is consumed (10.8.8):
- integrity: every listed asset exists inside the snapshot folder and matches its SHA-256 (PCB_SNAPSHOT_INVALID);
- currency: when the declared source files are present, their hashes must match (PCB_SNAPSHOT_STALE);
  `pinned: true` accepts a historical snapshot and labels it so; without the sources it is "unverified";
- the snapshot's mounting-hole IDs, components and connectors are read when the program is checked, so a
  reference to a hole the board no longer has is a compile-time FEATURE_REFERENCE_INVALID.

Frame (10.8.3): millimetres, right-handed, board-local origin as recorded, +Z out of the top copper side.
Bottom-side parts sit at z = 0 facing -Z; top-side parts at z = thickness. Rotation is counter-clockwise
seen from the top, applied before the side flip.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import typesys as T
from . import units

SCHEMA = "daponte.board-snapshot/1"

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "load_snapshot": (("file", "text_literal", True), ("pinned", "bool", False)),
    # electrical view: an authored mapping from exposed ports to component pads (10.8.7)
    "port": (("name", "name", True), ("component", "text_literal", True), ("pads", "textlist", True)),
    "electrical_view": (("snapshot", "snapshot", True), ("ports", "ports", True), ("revision", "text", True)),
    "binding": (("view", "board_view", True), ("port", "text_literal", True), ("mcu", "text_literal", True),
                ("pad", "text_literal", True), ("signal", "text", True)),
    # rule-check reports under a policy (10.8.8)
    "require_checks": (("snapshot", "snapshot", True), ("checks", "textlist", True), ("policy", "check_policy", True)),
    # mechanical clearance of the board's components inside an enclosure (10.8.3)
    "clearance": (("snapshot", "snapshot", True), ("enclosure", "part", True)),
}


class PcbError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class SnapshotVal:
    path: Path  # the manifest
    manifest: dict
    currency: str  # "current" | "stale" | "unverified" | "historical (pinned)"
    revision: str  # content hash of the manifest

    @property
    def board_id(self) -> str:
        return self.manifest["board_id"]

    @property
    def thickness(self) -> float:
        return float(self.manifest["thickness"])

    def mounting(self) -> list[dict]:
        return list(self.manifest.get("mounting", []))

    def components(self) -> list[dict]:
        return list(self.manifest.get("components", []))

    def component(self, ref: str) -> dict:
        found = [c for c in self.components() if c["ref"] == ref]
        if len(found) != 1:
            raise PcbError("PCB_FEATURE_REFERENCE_INVALID", f"board {self.board_id} has {len(found)} components named {ref}"
                           + ("" if found else "; it may have been renamed or removed"))
        return found[0]

    def component_pose(self, ref: str) -> tuple[float, float, float, float, str]:
        """(x, y, z, rotation deg, side) of a component in the board frame (mm)."""
        c = self.component(ref)
        z = self.thickness if c["side"] == "top" else 0.0
        return float(c["x"]), float(c["y"]), z, float(c.get("rotation", 0.0)), c["side"]

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "thickness":
            return Q(self.thickness / 1000, units.dim(L=1), None, units.lookup("mm"))
        if name in ("currency", "revision", "board_id"):
            return getattr(self, name)
        raise AttributeError(name)


@dataclass
class PortVal:
    name: str
    component: str
    pads: list


@dataclass
class ViewVal:
    board_id: str
    revision: str  # the mapping's own revision identity (authored)
    snapshot_revision: str
    ports: dict  # port name -> {"component", "pads", "net"}
    snapshot: object = None

    def daponte_member(self, name: str):
        if name == "revision":
            return self.revision
        raise AttributeError(name)


def electrical_view(snap: "SnapshotVal", ports: list, revision: str) -> ViewVal:
    out = {}
    for p in ports:
        if p.name in out:
            raise PcbError("PCB_PIN_MAPPING_INVALID", f"port {p.name} is mapped twice")
        comp = snap.component(p.component)
        pads = comp.get("pads")
        if not pads:
            raise PcbError("PCB_PIN_MAPPING_INVALID", f"{p.component} has geometry only (no pad or net data), so "
                           f"port {p.name} cannot be mapped; electrical mapping is never inferred from a 3D model",
                           help="refresh the snapshot from the PCB source, or describe the part's pins explicitly")
        nets = set()
        for number in p.pads:
            matching = [q for q in pads if str(q["number"]) == str(number)]
            if not matching:
                have = ", ".join(sorted({str(q['number']) for q in pads}))
                raise PcbError("PCB_PIN_MAPPING_INVALID", f"port {p.name}: {p.component} has no pad {number} "
                               f"(pads: {have}); it may have been renumbered",
                               help="update the mapping explicitly; nothing is re-attached automatically")
            nets |= {q["net"] for q in matching}  # several pads with one number: one logical terminal
        if len(nets) != 1 or None in nets:
            raise PcbError("PCB_PIN_MAPPING_INVALID", f"port {p.name} maps to pads on {len(nets)} different nets "
                           f"({', '.join(sorted(str(n) for n in nets))}); one port spanning several nets is a mapping "
                           "relationship this version does not support")
        out[p.name] = {"component": p.component, "pads": list(p.pads), "net": nets.pop()}
    return ViewVal(snap.board_id, revision, snap.revision, out, snap)


@dataclass
class BindingVal:
    port: str
    mcu: str
    pad: str
    signal: str
    net: str
    view_revision: str


def binding(view: ViewVal, port: str, mcu: str, pad: str, signal: str) -> BindingVal:
    """A device binding: firmware signal `signal` is MCU `mcu` pad `pad`, which must carry the port's net."""
    if port not in view.ports:
        raise PcbError("PCB_PIN_MAPPING_INVALID", f"the electrical view has no port {port}")
    net = view.ports[port]["net"]
    comp = view.snapshot.component(mcu)
    on_pad = {q["net"] for q in comp.get("pads", []) if str(q["number"]) == str(pad)}
    if net not in on_pad:
        moved = sorted(str(q["number"]) for q in comp.get("pads", []) if q["net"] == net)
        raise PcbError("PCB_PIN_MAPPING_INVALID", f"binding {signal}: port {port} carries net {net}, but {mcu} pad "
                       f"{pad} is on {', '.join(sorted(str(n) for n in on_pad)) or 'no net'}"
                       + (f"; the net now reaches {mcu} pad(s) {', '.join(moved)}" if moved else ""),
                       help="the device binding is invalidated: update it explicitly; firmware pins are never "
                            "reassigned automatically")
    return BindingVal(port, mcu, pad, signal, net, view.revision)


def require_checks(snap: "SnapshotVal", wanted: list, policy: str):
    from .std_test import TestVal

    reports = {c["kind"]: c for c in snap.manifest.get("checks", [])}
    lines, statuses = [], []
    for kind in wanted:
        c = reports.get(kind)
        outcome = c["outcome"] if c else "not_run"
        why = (c or {}).get("reason") or ("no report in the snapshot" if c is None else "")
        tool = (c or {}).get("tool") or "no tool"
        if outcome == "fail":
            vs = c.get("violations", [])
            lines.append(f"✗ {kind} ({tool}): {len(vs)} violation(s): "
                         + "; ".join(f"{v.get('severity')}: {v.get('description')}" for v in vs[:5]))
            statuses.append("fail")
        elif outcome == "pass":
            excl = c.get("exclusions", [])
            lines.append(f"✓ {kind} ({tool})" + (f", {len(excl)} exclusion(s) recorded" if excl else ""))
            statuses.append("pass")
        else:
            lines.append(f"? {kind}: {outcome}" + (f" ({why})" if why else ""))
            statuses.append(outcome)
    if "fail" in statuses:
        status = "fail"
    elif all(s == "pass" for s in statuses):
        status = "pass"
    elif policy == "required":
        status = "fail"
        lines.append("required checks are satisfied only by pass; unknown or not_run does not satisfy them")
    else:
        status = "unknown"
        lines.append("exploratory policy: the missing results are allowed for now, and this stays labelled "
                     "unverified")
    return TestVal(status, f"board {snap.board_id} rule checks ({policy}): " + "; ".join(lines))


def clearance(snap: "SnapshotVal", enclosure):
    """Each component's clearance envelope (authored box, in the board frame) against the enclosure part.
    Collisions and missing data are reported separately; missing data is never a pass (PCB04, PCB16)."""
    import cadquery as cq

    from .std_test import TestVal

    t = snap.thickness
    hits, missing, checked = [], [], 0
    solid = enclosure.shape.val()
    for c in snap.components():
        env = c.get("envelope")
        if not env:
            missing.append(c["ref"])
            continue
        sx, sy, sz = (float(v) for v in env["size"])
        z0 = t if c["side"] == "top" else -sz
        box = cq.Solid.makeBox(sx, sy, sz, cq.Vector(-sx / 2, -sy / 2, 0))
        box = box.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), float(c.get("rotation", 0.0)))
        box = box.translate(cq.Vector(float(c["x"]), float(c["y"]), z0))
        checked += 1
        vol = solid.intersect(box).Volume()
        if vol > 1e-6:
            hits.append(f"{c['ref']} overlaps the enclosure by {vol:.3g} mm³")
    parts = []
    if hits:
        parts.append("collision: " + "; ".join(hits))
    if missing:
        parts.append(f"incomplete coverage: no clearance data for {', '.join(missing)}")
    parts.append(f"{checked} component envelope(s) checked")
    status = "fail" if hits else ("unknown" if missing else "pass")
    return TestVal(status, f"board {snap.board_id} clearance: " + "; ".join(parts))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_sha(path: Path) -> str:
    """A board file's digest with its line endings made LF, so a checkout with CRLF is not stale."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _inside(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise PcbError("PCB_SNAPSHOT_INVALID", f"the snapshot refers to '{rel}', outside its own folder",
                       help="snapshot assets must live inside the snapshot package (spec 10.8.8)")
    return p


def read_manifest(path: Path) -> dict:
    """Parse and validate a snapshot manifest's shape (no file reads beyond the manifest)."""
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise PcbError("PCB_SNAPSHOT_INVALID", f"{path.name} is not a readable snapshot manifest ({err})")
    if m.get("schema") != SCHEMA:
        raise PcbError("PCB_SNAPSHOT_INVALID", f"{path.name} has schema {m.get('schema')!r}; this build reads "
                       f"{SCHEMA}")
    for key in ("board_id", "thickness", "outline", "frame"):
        if key not in m:
            raise PcbError("PCB_SNAPSHOT_INVALID", f"{path.name} lacks '{key}'")
    if m["frame"].get("units") != "mm" or m["frame"].get("handedness", "right") != "right":
        raise PcbError("PCB_SNAPSHOT_INVALID", f"{path.name}: the frame must be right-handed millimetres")
    ids = [h["id"] for h in m.get("mounting", [])]
    if len(set(ids)) != len(ids):
        raise PcbError("PCB_FEATURE_REFERENCE_INVALID", f"{path.name} repeats a mounting-feature ID")
    return m


def load(path: Path, pinned: bool) -> SnapshotVal:
    m = read_manifest(path)
    root = path.parent.resolve()
    for rel, digest in sorted(m.get("assets", {}).items()):  # integrity before anything is consumed
        p = _inside(root, rel)
        if not p.is_file():
            raise PcbError("PCB_SNAPSHOT_INVALID", f"asset '{rel}' listed by the snapshot is missing")
        if _sha(p) != digest:
            raise PcbError("PCB_SNAPSHOT_INVALID", f"asset '{rel}' does not match its recorded SHA-256: it was changed "
                           "after the snapshot was made", help="refresh the snapshot, or restore the asset")
    src = m.get("source", {})
    currency = "unverified"
    files = src.get("files", {})
    if files and src.get("root"):
        src_root = (root / src["root"]).resolve()
        present = {rel: src_root / rel for rel in files}
        if all(p.is_file() for p in present.values()):
            changed = [rel for rel, p in present.items() if source_sha(p) != files[rel]]
            currency = "stale" if changed else "current"
            if changed and not pinned:
                raise PcbError("PCB_SNAPSHOT_STALE", f"snapshot {m['board_id']} is stale: {', '.join(changed)} "
                               "changed since it was made",
                               help="run the refresh job, or load it with pinned: true to use this historical "
                                    "revision deliberately")
    if pinned and currency != "current":
        currency = "historical (pinned)"
    revision = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:12]
    return SnapshotVal(path, m, currency, revision)


# ------------------------------------------------------------------ board geometry for @cad


def board_part(snap: SnapshotVal):
    """The bare board as a CAD part: outline and cutouts extruded to its thickness, with every mounting hole
    cut and named by its stable ID (so enclosure features can reference board.features.H1)."""
    import cadquery as cq

    from .evaluator import Q
    from .std_cad import FeatureVal, PartVal

    t = snap.thickness
    outline = [tuple(map(float, p)) for p in snap.manifest["outline"]]
    wp = cq.Workplane("XY").polyline(outline).close().extrude(t)
    for loop in snap.manifest.get("cutouts", []):
        wp = wp.cut(cq.Workplane("XY").polyline([tuple(map(float, p)) for p in loop]).close().extrude(t))
    feats = {}
    L, mm = units.dim(L=1), units.lookup("mm")
    for h in snap.mounting():
        x, y, d = float(h["x"]), float(h["y"]), float(h["diameter"])
        tool = cq.Solid.makeCylinder(d / 2, t + 2, cq.Vector(x, y, -1))
        wp = wp.cut(cq.Workplane("XY").newObject([tool]))
        feats[h["id"]] = FeatureVal(h["id"], "bore", Q(x / 1000, L, None, mm), Q(y / 1000, L, None, mm),
                                    Q(d / 1000, L, None, mm), tool=tool)
    return PartVal(wp, feats)


# ------------------------------------------------------------------ checker and evaluator hooks


def _register_members() -> None:
    T.OPAQUE_MEMBERS["BoardView"] = {"revision": T.TEXT}
    T.OPAQUE_MEMBERS["BoardSnapshot"] = {"thickness": T.QType(units.dim(L=1)), "currency": T.TEXT,
                                         "revision": T.TEXT, "board_id": T.TEXT}


_register_members()


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .std_replay import resolve

    if fn == "port":
        return T.OpaqueType("BoardPort", bound["name"][0].value.value)
    if fn == "electrical_view":
        snap_t = bound["snapshot"][1]
        from .syntax import ArrayLit
        arg = bound["ports"][0]
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                args = getattr(item, "args", [])
                carg = next((x for x in args if x.name == "component"),
                            args[1] if len(args) > 1 and args[1].name is None else None)
                comp = getattr(carg.value, "value", None) if carg is not None else None
                if isinstance(comp, str) and comp not in snap_t.components:  # type: ignore[attr-defined]
                    ck.diags.error("PCB_FEATURE_REFERENCE_INVALID", f"board {snap_t.board} has no component "  # type: ignore[attr-defined]
                                   f"{comp}", item.span, notes=["it may have been renamed or removed; a renamed part "
                                                                "never attaches to a different signal silently"])
                    return T.ERROR
        return T.OpaqueType("BoardView")
    if fn == "binding":
        return T.OpaqueType("DeviceBinding")
    if fn in ("require_checks", "clearance"):
        return T.OpaqueType("TestResult")

    p = resolve(ck, e, bound["file"][0].value.value)
    if p is None:
        return T.ERROR
    try:
        m = read_manifest(p)
    except PcbError as err:
        ck.diags.error(err.code, str(err), e.span, help=err.help)
        return T.ERROR
    owner = getattr(ck, "std_owner", None)
    if owner is not None:  # the manifest and every asset are inputs of whatever uses the board
        ck.file_inputs.setdefault(owner, set()).add(str(p))
        root = p.parent.resolve()
        for rel in m.get("assets", {}):
            q = (root / rel).resolve()
            if root in q.parents:
                ck.file_inputs[owner].add(str(q))
    ck.replay_files[id(e)] = p
    return T.SnapshotType(m["board_id"], frozenset(h["id"] for h in m.get("mounting", [])),
                          frozenset(c["ref"] for c in m.get("components", [])))


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "port":
            return PortVal(a["name"], a["component"], list(a["pads"]))
        if fn == "electrical_view":
            return electrical_view(a["snapshot"], list(a["ports"]), a["revision"])
        if fn == "binding":
            return binding(a["view"], a["port"], a["mcu"], a["pad"], a["signal"])
        if fn == "require_checks":
            return require_checks(a["snapshot"], list(a["checks"]), a["policy"])
        if fn == "clearance":
            return clearance(a["snapshot"], a["enclosure"])
        return load(ev.ck.replay_files[id(e)], bool(a.get("pinned", False)))
    except PcbError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
