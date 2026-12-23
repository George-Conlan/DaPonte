"""Whole assemblies from other CAD programs (roadmap item 191j): `daponte import robot.step` on a file that holds more
than one part writes one Da Ponte file per distinct part, in a folder beside it, and an assembly file that places every
instance where the CAD file has it, under the names the CAD program gave them.

People who already draw in CAD draw assemblies, not lone parts, and what they want from Da Ponte is to connect that
model to the rest of the machine: its machining, wiring, FEA and firmware. So the import keeps their structure: a
part used four times is one file placed four times, each instance's id is the name it had in the CAD program's tree
("bracket-1" becomes `bracket_1`), and the assembly can be checked for overlaps, given joints and exported like one
written by hand.

Each distinct part goes through the part converter (cad_import), so it is written as features when it can be and kept
as its STEP solid when it cannot; either way it is placed, machined and meshed the same. A placement is written as a
move and a turn (`rot_x(a).then(rot_y(b)).then(rot_z(c))`), and checked: the assembly file is built and every
instance's transform compared with the CAD file's, to a millionth of a millimetre over the part's size. An instance
the file mirrors (a left-hand copy of a right-hand part) cannot be a turn, so it is written as a part of its own,
already where it belongs."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .cad_import import _ident, _num


class NotAssembly(Exception):
    """The file holds one part: the part converter handles it."""


@dataclass
class Prototype:
    """A distinct part: its name in the CAD file and its solid in its own coordinates."""

    name: str
    shape: object
    ident: str = ""


@dataclass
class Instance:
    """One placed copy of a prototype: its name, the CAD tree's path to it, and its 4x4 transform (mm)."""

    name: str
    proto: int
    matrix: list  # 3 rows of [r0, r1, r2, t] (part -> assembly, mm)
    path: list = field(default_factory=list)
    ident: str = ""


def _label_name(label) -> str:
    from OCP.TDataStd import TDataStd_Name

    n = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), n):
        return n.Get().ToExtString().strip()
    return ""


def _part_name(name: str) -> str:
    """A part's name without the instance number CAD programs add to it: "bracket-1" (SolidWorks), "bracket <1>"
    (Onshape), "bracket:1" (Fusion), "bracket (1)"."""
    return re.sub(r"(\s*<\d+>|[-:]\d+|\s+\(\d+\))$", "", name).strip() or name


def _trsf_rows(t) -> list:
    return [[t.Value(i, 1), t.Value(i, 2), t.Value(i, 3), t.Value(i, 4)] for i in (1, 2, 3)]


def read(step: Path) -> tuple[list[Prototype], list[Instance]]:
    """The file's distinct parts and every placed instance, from its product tree (the names and placements a CAD
    program writes); a file with no tree but several solids gives each solid as a part where it lies."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.gp import gp_Trsf
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
    from OCP.TopLoc import TopLoc_Location
    import cadquery as cq

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(str(step)) != IFSelect_RetDone or not r.Transfer(doc):
        raise ValueError(f"{step.name} could not be read as STEP")
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    tops = TDF_LabelSequence()
    tool.GetFreeShapes(tops)

    protos: list[Prototype] = []
    seen: dict[str, list[int]] = {}
    insts: list[Instance] = []

    def entry(label) -> str:
        s = TCollection_AsciiString()
        TDF_Tool.Entry_s(label, s)
        return s.ToCString()

    def solids(shape) -> list:
        out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
        while ex.More():
            out.append(ex.Current())
            ex.Next()
        return out

    def leaf(label, trsf, name, path):
        key = entry(label)
        if key not in seen:
            shape = XCAFDoc_ShapeTool.GetShape_s(label)
            # the part's own coordinates: a shape label may carry a location of its own
            shape = shape.Located(TopLoc_Location())
            own = XCAFDoc_ShapeTool.GetShape_s(label).Location().Transformation()
            body = solids(shape)
            base = _part_name(_label_name(label) or name or "part")
            idx = []
            for k, s in enumerate(body):
                protos.append(Prototype(base if len(body) == 1 else f"{base} body {k + 1}", cq.Shape.cast(s)))
                idx.append(len(protos) - 1)
            seen[key] = idx
            seen[key + "#own"] = own  # type: ignore[assignment]
        own = seen[key + "#own"]
        full = trsf.Multiplied(own)  # type: ignore[arg-type]
        for k, p in enumerate(seen[key]):
            nm = name or protos[p].name
            insts.append(Instance(nm if len(seen[key]) == 1 else f"{nm} body {k + 1}", p, _trsf_rows(full), path))

    def walk(label, trsf, name, path):
        if XCAFDoc_ShapeTool.IsAssembly_s(label):
            comps = TDF_LabelSequence()
            XCAFDoc_ShapeTool.GetComponents_s(label, comps, False)
            for i in range(1, comps.Length() + 1):
                comp = comps.Value(i)
                ref = TDF_Label()
                XCAFDoc_ShapeTool.GetReferredShape_s(comp, ref)
                t = trsf.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(comp).Transformation())
                cname = _label_name(comp) or _label_name(ref)
                walk(ref, t, cname, path + [cname])
        else:
            leaf(label, trsf, name, path)

    for i in range(1, tops.Length() + 1):
        top = tops.Value(i)
        walk(top, gp_Trsf(), "" if XCAFDoc_ShapeTool.IsAssembly_s(top) else _label_name(top), [])
    if not insts:
        raise ValueError(f"{step.name} holds no solid")
    return protos, insts


def _unique(names: list[str], taken: set | None = None) -> list[str]:
    out, used = [], set(taken or ())
    for n in names:
        base = _ident(n)
        s, k = base, 2
        while s in used:
            s, k = f"{base}_{k}", k + 1
        used.add(s)
        out.append(s)
    return out


def _euler(R) -> tuple[float, float, float] | None:
    """Angles (deg) a, b, c with R = Rz(c) Ry(b) Rx(a); None for a mirror (determinant -1)."""
    det = (R[0][0] * (R[1][1] * R[2][2] - R[1][2] * R[2][1]) - R[0][1] * (R[1][0] * R[2][2] - R[1][2] * R[2][0])
           + R[0][2] * (R[1][0] * R[2][1] - R[1][1] * R[2][0]))
    if det < 0:
        return None
    sb = max(-1.0, min(1.0, -R[2][0]))
    b = math.asin(sb)
    if abs(math.cos(b)) > 1e-9:
        a = math.atan2(R[2][1], R[2][2])
        c = math.atan2(R[1][0], R[0][0])
    else:  # gimbal: only a - c (or a + c) is fixed; put it all in c
        a = 0.0
        c = math.atan2(-R[0][1], R[1][1])
    return tuple(math.degrees(x) for x in (a, b, c))  # type: ignore[return-value]


def _deg(x: float) -> str:
    v = round(x, 9)
    if abs(v - round(v)) < 1e-9:
        v = float(round(v))
    s = f"{v:.9f}".rstrip("0").rstrip(".")
    return ("0" if s in ("-0", "") else s) + " deg"


def _orientation(R) -> str | None:
    """The written turn for rotation matrix R ("" for none), or None when R is a mirror."""
    e = _euler(R)
    if e is None:
        return None
    parts = [f"rot_{ax}({_deg(v)})" for ax, v in zip("xyz", e) if abs(round(v, 9)) % 360 > 1e-9]
    if not parts:
        return ""
    return parts[0] + "".join(f".then({p})" for p in parts[1:])


def _rot_of(text: str):
    """The rotation matrix the written turn means (for checking what was written, not what was meant)."""
    R = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    for ax, v in re.findall(r"rot_([xyz])\((-?[0-9.]+) deg\)", text):
        t = math.radians(float(v))
        c, s = math.cos(t), math.sin(t)
        M = {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
             "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[ax]
        R = [[sum(M[i][k] * R[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return R


@dataclass
class Result:
    files: list  # every file written
    parts: int
    converted: int
    instances: int
    said: str


def convert_assembly(step: Path, out: Path | None = None, budget: float = 120.0, force: bool = False,
                     log=print, cnc: bool = False) -> Result:
    """Write the assembly: `<name>_parts/<part>.dp` per distinct part and `<name>.dp` placing every instance."""
    import os

    import cadquery as cq

    from . import cad_sync

    step = Path(step)
    out = Path(out) if out else step.with_suffix(".dp")
    protos, insts = read(step)
    if len(insts) == 1 and len(protos) == 1:
        raise NotAssembly(step.name)
    if out.exists() and not force and cad_sync.load_snapshot(out) is None and "daponte import" not in out.read_text(
            encoding="utf-8", errors="ignore")[:400]:
        raise FileExistsError(f"{out} exists and was not written by daponte import (give --force, or --out another file)")
    module = _ident(out.stem)
    folder = out.parent / f"{module}_parts"
    folder.mkdir(parents=True, exist_ok=True)
    for p, ident in zip(protos, _unique([p.name for p in protos], {module, "asm", "cad"})):
        p.ident = ident
    for i, ident in zip(insts, _unique([i.name for i in insts])):
        i.ident = ident

    # a mirrored instance is a part of its own, written where it lies
    extra: list[Prototype] = []
    for i in insts:
        R = [row[:3] for row in i.matrix]
        if _orientation(R) is None:
            t = cq.Matrix([[*row] for row in i.matrix] + [[0, 0, 0, 1]])
            shape = protos[i.proto].shape.transformGeometry(t)
            extra.append(Prototype(f"{i.ident} mirrored", shape, _unique([f"{i.ident}_mirrored"],
                                                                     {p.ident for p in protos + extra})[0]))
            i.proto = len(protos) + len(extra) - 1
            i.matrix = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
    protos = protos + extra

    files, converted = [], 0
    used = sorted({i.proto for i in insts})
    for n, k in enumerate(used, 1):
        p = protos[k]
        pstep = folder / f"{p.ident}.step"
        pvey = folder / f"{p.ident}.dp"
        cq.exporters.export(cq.Workplane().add(p.shape), str(pstep))
        log(f"[{n}/{len(used)}] {p.name}")
        rc, said = cad_sync.imported(pstep, pvey, module=p.ident, part=p.ident, force=force, budget=budget)
        if rc:
            raise RuntimeError(said)
        if "kept as" not in said:
            converted += 1
        log("    " + said.split(": ", 1)[-1])
        files += [pstep, pvey]
        if cnc:
            from .cad_connect import write_cnc

            f, new = write_cnc(pvey, p.ident, p.ident, p.shape)
            files.append(f)
            log(f"    {'wrote' if new else 'kept your'} {f.name}")

    rel = Path(os.path.relpath(folder, out.parent)).as_posix().replace("/", ".")
    lines = [f"// {out.stem}, read from {step.name} by `daponte import` (roadmap item 191j): {len(used)} distinct "
             f"part(s), {len(insts)} placed, under the names the CAD file gives them.",
             "// Each part is its own file in " + folder.name + "/; edit a part there, or re-run `daponte import` after "
             "changing the CAD model.",
             f"module {module} {{", "    export @cad module assembly {", "        import std.assembly as asm;"]
    for k in used:
        lines.append(f"        import self.{rel}.{protos[k].ident} as {protos[k].ident};")
    lines += ["", f"        export const {module} = asm.assembly(["]
    for i in insts:
        R = [row[:3] for row in i.matrix]
        at = ", ".join(_num(row[3]) + " mm" for row in i.matrix)
        o = _orientation(R)
        tail = f", orientation: {o}" if o else ""
        name = protos[i.proto].ident
        lines.append(f"            asm.place({name}.parts.{name}, id: \"{i.ident}\", at: [{at}]{tail}),")
    lines += ["        ]);", "    }", "}", ""]
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    files.append(out)
    check(out, protos, insts, module)
    kept = len(used) - converted
    said = (f"{out}: {len(insts)} instance(s) of {len(used)} part(s) placed as in {step.name}, every placement "
            f"checked; {converted} part(s) written as features" + (f", {kept} kept as their STEP solids (still "
            "placed, machined and meshed)" if kept else ""))
    return Result(files, len(used), converted, len(insts), said)


def check(out: Path, protos, insts, module: str) -> None:
    """Build the written assembly and compare each instance's transform with the CAD file's: corners of the part's
    box must land within a millionth of a millimetre per millimetre of size (a wrong angle or sign shows at once)."""
    from .driver import check_file, evaluate

    r = check_file(str(out))
    if not r.ok:
        raise RuntimeError("the written assembly does not check: " + r.diags.items[0].render())
    ev = evaluate(r)
    if not ev.ok:
        raise RuntimeError("the written assembly does not build: " + "; ".join(d.render() for d in r.diags.items[:1]))
    got = {s.qualified: v for s, v in ev.values}
    a = next((v for q, v in got.items() if q.endswith("assembly." + module)), None)
    if a is None:
        raise RuntimeError("the written assembly did not make the assembly")
    placed = {x.id: x for x in a.instances}
    for i in insts:
        x = placed.get(i.ident)
        if x is None:
            raise RuntimeError(f"instance {i.ident} is missing from the written assembly")
        bb = protos[i.proto].shape.BoundingBox()
        size = max(bb.xlen, bb.ylen, bb.zlen, 1.0)
        for cx in (bb.xmin, bb.xmax):
            for cy in (bb.ymin, bb.ymax):
                for cz in (bb.zmin, bb.zmax):
                    want = [sum(i.matrix[r][k] * v for k, v in enumerate((cx, cy, cz))) + i.matrix[r][3]
                            for r in range(3)]
                    have = [sum(x.matrix[r][k] * v for k, v in enumerate((cx, cy, cz))) + x.matrix[r][3]
                            for r in range(3)]
                    off = math.dist(want, have)
                    if off > 1e-6 * size + 2e-6:
                        raise RuntimeError(f"instance {i.ident} is placed {off:.3g} mm from where the CAD file has it")
