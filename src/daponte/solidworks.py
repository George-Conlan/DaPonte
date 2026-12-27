"""SolidWorks, when it is installed: Da Ponte's STEP opened in SolidWorks itself and saved as native files.

`daponte build --format sldasm` (or sldprt for a part) writes the STEP as usual, then has SolidWorks import it and
save the assembly and each part as .SLDASM and .SLDPRT next to it, and reports what SolidWorks found: import errors,
the components, the parts each is an instance of. Nothing is guessed about SolidWorks' file format: SolidWorks
writes its own files.

An assembly with joints (asm.posable) gets mates, so it moves in SolidWorks as it does in `daponte view`: each joint
is a 3D sketch in the main part of each of its two links (a construction line along the axis, a point on it at the
joint), and in the assembly the two lines and the two points are mated coincident, which leaves the one rotation;
the other parts of a link are lock-mated to its main part; the base (every part on no joint) stays fixed. A
joint's range becomes a limit-angle mate: SolidWorks measures the angle between two lines unsigned, so the parent's
reference line (square to the axis) is turned to the middle of the range and the child's is not, and the angle
between them is held to half the range: exactly the range, either side of its middle.

It starts its own SolidWorks, hidden, and closes it when done. When yours is already running, Windows hands
Da Ponte that one instead: then Da Ponte works beside your documents, leaves the window as it is, closes only the
documents it opened, and never exits; if you have one of the files it is about to write open, it stops and says so.
Windows only (SolidWorks' automation is COM); elsewhere, or without SolidWorks, it says so and the STEP stands.
"""

from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .source import named


class SolidWorksError(Exception):
    pass


def _running() -> set:
    """Process ids of the SolidWorks already running."""
    import subprocess

    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq SLDWORKS.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids = set()
    for line in out.splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) > 1 and cells[1].isdigit():
            pids.add(int(cells[1]))
    return pids


MUTEX = "Local\\DaPonteSolidWorks"  # also taken by runtime/daponte_solidworks.cs
_HELD: list = []


def _one_at_a_time() -> None:
    """Wait (up to 30 minutes) until no other Da Ponte command is driving SolidWorks, then hold it until the last
    close_ours(): two at once close each other's documents."""
    import win32event

    m = win32event.CreateMutex(None, False, MUTEX)
    if win32event.WaitForSingleObject(m, 30 * 60 * 1000) == win32event.WAIT_TIMEOUT:
        m.Close()
        raise SolidWorksError("another Da Ponte command has been using SolidWorks for 30 minutes; try again when it is done")
    _HELD.append(m)  # WAIT_ABANDONED (a command that ended without letting go) is ours too


def _let_go() -> None:
    import win32event

    while _HELD:
        m = _HELD.pop()
        try:
            win32event.ReleaseMutex(m)
        finally:
            m.Close()


def start(pythoncom, win32com, writes: list) -> tuple:
    """(SolidWorks, shared): its own hidden instance, or the user's when theirs is running (shared). In a shared
    one, a document the user has open at a path Da Ponte will write is an error, never closed under them. Only one
    Da Ponte command drives SolidWorks at a time: the next waits until close_ours() ends this one's turn."""
    _one_at_a_time()
    try:
        return _started(pythoncom, win32com, writes)
    except BaseException:
        _let_go()
        raise


def _started(pythoncom, win32com, writes: list) -> tuple:
    before = _running()
    pythoncom.CoInitialize()
    sw = win32com.client.DispatchEx("SldWorks.Application")
    try:
        shared = sw.GetProcessID in before
    except Exception:  # an old SolidWorks without the property: assume the worst
        shared = bool(before)
    if shared and not sw.Visible and not sw.UserControl:
        # hidden and not the user's: one an earlier Da Ponte command started and left (no other Da Ponte command is
        # using it, as this one has the turn). Such a one can be stuck, taking nothing, so it is ended and a
        # fresh one started
        _gone(sw.GetProcessID, wait=0)
        sw = win32com.client.DispatchEx("SldWorks.Application")
        shared = False
    if shared:
        targets = [Path(w).resolve() for w in writes]
        for doc in _documents(sw):
            try:
                path = doc.GetPathName
            except AttributeError:  # a document still opening (or closing) in the shared SolidWorks: no path yet
                path = ""
            if path and any(Path(path).resolve() == t or t in Path(path).resolve().parents for t in targets):
                raise SolidWorksError(f"{Path(path).name} is open in your SolidWorks, and Da Ponte is about to write "
                                      "it: close it there (your SolidWorks itself can stay open)")
    else:
        sw.Visible = False
        sw.UserControl = False
    return sw, shared


def _documents(sw) -> list:
    docs = []
    d = sw.GetFirstDocument
    while d is not None:
        docs.append(d)
        d = d.GetNext
    return docs


def close_ours(sw, shared: bool, writes: list, last: bool = True) -> None:
    """Close what Da Ponte opened: in a shared SolidWorks only its own documents (those under the paths it writes, or
    the files it imported), in its own instance everything, and that instance too. The last time, another Da Ponte
    command may then have SolidWorks."""
    try:
        _closed(sw, shared, writes)
    finally:
        if last:
            _let_go()


def _closed(sw, shared: bool, writes: list) -> None:
    try:
        if not shared:
            pid = sw.GetProcessID
            sw.CloseAllDocuments(True)
            sw.ExitApp()
            _gone(pid, wait=60)  # the next command must not find it still going and take it for the user's
            return
        targets = [Path(w).resolve() for w in writes]
        for doc in _documents(sw):
            try:
                path = doc.GetPathName
            except AttributeError:  # a document still opening (or closing) in the shared SolidWorks: no path yet
                path = ""
            if path and any(Path(path).resolve() == t or t in Path(path).resolve().parents for t in targets):
                sw.CloseDoc(doc.GetTitle)
    except Exception:  # SolidWorks may already be gone
        pass


def _gone(pid: int, wait: int) -> None:
    """Da Ponte's own hidden SolidWorks ended: given `wait` seconds to exit by itself, then stopped."""
    try:
        import win32api
        import win32event

        h = win32api.OpenProcess(0x00100000 | 0x0001, False, pid)  # SYNCHRONIZE, TERMINATE
    except Exception:  # already gone
        return
    try:
        if win32event.WaitForSingleObject(h, wait * 1000) == win32event.WAIT_TIMEOUT:
            win32api.TerminateProcess(h, 1)
            win32event.WaitForSingleObject(h, 30 * 1000)
    finally:
        win32api.CloseHandle(h)


def _is(model, doc: Path) -> None:
    """SolidWorks holds one document of a name: when one named like doc is open from another folder, it hands
    that one back. An error rather than the wrong document."""
    try:
        path = model.GetPathName
    except Exception:
        return
    if path and os.path.normcase(str(Path(path).resolve())) != os.path.normcase(str(Path(doc).resolve())):
        raise SolidWorksError(f"SolidWorks already has a document named {Path(path).name} open, from "
                              f"{Path(path).parent}: close it there, then try again")


def available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "SldWorks.Application"))
        import win32com.client  # noqa: F401
    except (OSError, ImportError):
        return False
    return True


@dataclass
class Report:
    kind: str  # "assembly" or "part"
    errors: int
    warnings: int
    components: list = field(default_factory=list)  # instance names
    parts: dict = field(default_factory=dict)  # part name -> number of instances
    written: list = field(default_factory=list)
    revision: str = ""
    mates: int = 0  # mates added from the assembly's joints
    mate_errors: list = field(default_factory=list)
    globals: int = 0  # the source's dimensions written as global variables (pull.py)
    renamed: list = field(default_factory=list)  # names SolidWorks keeps for itself, given a "_" (pull.py)

    def lines(self) -> list:
        out = [f"SolidWorks {self.revision} opened it with {self.errors} errors and {self.warnings} warnings"]
        if self.kind == "assembly":
            out.append(f"{len(self.components)} components, {len(self.parts)} distinct parts: "
                       + ", ".join(f"{n} x{c}" if c > 1 else n for n, c in sorted(self.parts.items())))
        if self.mates or self.mate_errors:
            out.append(f"{self.mates} mates from the joints, so it moves in SolidWorks"
                       + (f"; not mated: {'; '.join(self.mate_errors[:5])}" if self.mate_errors else ""))
        if self.globals:
            out.append(f"{self.globals} dimensions as global variables: change them in Tools > Equations, save, "
                       f"then daponte pull brings them back into the source")
        for n in self.renamed:
            out.append(f'SolidWorks keeps "{n}" for itself, so it is "{n}_" there')
        return out


def document_name(stem: str, source: Path | None) -> str:
    """An assembly's SolidWorks file name (eval.dp's document_name): its own, with its package's before it unless it
    starts with that already. SolidWorks can't have two open documents of one name, and many projects have a `model`."""
    import tomllib

    for folder in Path(source).resolve().parents if source is not None else ():
        manifest = folder / named(folder, "daponte.toml")
        if manifest.is_file():
            try:
                name = tomllib.loads(manifest.read_text(encoding="utf-8")).get("package", {}).get("name", "")
            except (OSError, ValueError):
                name = ""
            return stem if not name or stem.startswith(name) else f"{name}_{stem}"
    return stem


def z_up(model) -> None:
    """The document's standard views set for a model whose Z is up, as Da Ponte's are: SolidWorks takes Y as up, so the
    model opened lying on its side. What SolidWorks calls the bottom view looks along +Y with Z up: that becomes the
    front, and the others follow it. The geometry isn't touched."""
    try:
        model.ShowNamedView2("*Bottom", 6)
        model.Extension.UpdateStandardViews("*Front", 1)
        model.ShowNamedView2("*Isometric", 7)
        model.ViewZoomtofit2()
    except Exception:  # noqa: BLE001 — a view SolidWorks would not set leaves the document as it imported it
        pass


def convert(step: Path, out_dir: Path, assembly=None, source: Path | None = None) -> Report:
    """Import a STEP into a new, hidden SolidWorks and save it natively in out_dir: the assembly (or part) and,
    for an assembly, each part it uses. With `source`, the file built: its dimensions become the document's global
    variables and its "Da Ponte source" property names it, for `daponte pull`."""
    if not available():
        raise SolidWorksError("SolidWorks is not installed here (or pywin32 is missing): the STEP is written, "
                              "open it in SolidWorks yourself")
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    out_dir.mkdir(parents=True, exist_ok=True)
    ours = [out_dir, step]
    sw, shared = start(pythoncom, win32com, ours)
    try:
        err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        imp = sw.GetImportFileData(str(step))
        model = sw.LoadFile4(str(step), "r", imp, err)
        if model is None:
            raise SolidWorksError(f"SolidWorks could not open {step.name} (error {err.value})")
        is_asm = model.GetType == 2
        rep = Report("assembly" if is_asm else "part", err.value, 0, revision=str(sw.RevisionNumber))
        if is_asm:
            saved = {}
            for comp in model.GetComponents(False) or []:
                rep.components.append(comp.Name2)
                doc = comp.GetModelDoc2
                if doc is None:
                    continue
                name = Path(doc.GetPathName).stem or comp.Name2.rsplit("-", 1)[0]
                if name.startswith("Open CASCADE STEP translator"):  # a STEP written elsewhere: its bodies named
                    from .std_cad import step_product_name  # by the file, so two files' parts never share a name

                    name = step_product_name(name, step.stem)
                rep.parts[name] = rep.parts.get(name, 0) + 1
                if name not in saved:
                    z_up(doc)
                    target = out_dir / f"{name}.SLDPRT"
                    _save(doc, target, VARIANT, pythoncom)
                    saved[name] = target
                    rep.written.append(target)
            target = out_dir / f"{document_name(step.stem, source)}.SLDASM"
        else:
            target = out_dir / f"{step.stem}.SLDPRT"
        comps = [(c.Name2, list(c.Transform2.ArrayData)) for c in (model.GetComponents(True) or [])] if is_asm else []
        z_up(model)
        _save(model, target, VARIANT, pythoncom)
        _is(model, target)
        if source is not None:  # SolidWorks takes global variables only once the imported document is saved
            rep.globals, rep.renamed = _tag(model, source)
            errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            if not model.Save3(1, errs, warns):  # silent
                raise SolidWorksError(f"SolidWorks could not save {target.name} (error {errs.value})")
        rep.written.append(target)
        if is_asm and assembly is not None and getattr(assembly, "joints", None):
            close_ours(sw, True, ours, last=False)  # only Da Ponte's own documents, before the mates reopen the assembly
            from . import std_assembly

            _mate(sw, target, out_dir, std_assembly.exported(assembly), comps, rep, VARIANT, pythoncom)
        return rep
    finally:
        close_ours(sw, shared, ours)
        pythoncom.CoUninitialize()


def _component_of(inst, comps, names) -> str:
    """The SolidWorks component that is this instance: of the instance's part, placed where the instance is."""
    part = names.get(id(inst), "")
    m = inst.matrix
    best, gap = "", float("inf")
    for name, data in comps:
        if name.rsplit("-", 1)[0] != part:
            continue
        d = sum((data[9 + k] * 1000 - m[k][3]) ** 2 for k in range(3))
        if d < gap:
            best, gap = name, d
    return best


def _square(axis) -> list:
    """A unit direction square to the axis."""
    ref = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)
    v = [axis[1] * ref[2] - axis[2] * ref[1], axis[2] * ref[0] - axis[0] * ref[2], axis[0] * ref[1] - axis[1] * ref[0]]
    n = math.sqrt(sum(c * c for c in v))
    return [c / n for c in v]


def _turn(v, axis, angle: float) -> list:
    """v turned by angle about the (unit) axis (Rodrigues)."""
    c, s_ = math.cos(angle), math.sin(angle)
    k = axis
    cross = [k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0]]
    dot = sum(k[i] * v[i] for i in range(3))
    return [v[i] * c + cross[i] * s_ + k[i] * dot * (1 - c) for i in range(3)]


def _local(inst, p):
    """A point of the assembly (mm) in the instance's part's own frame (mm): R^T (p - t)."""
    m = inst.matrix
    d = [p[k] - m[k][3] for k in range(3)]
    return [sum(m[r][c] * d[r] for r in range(3)) for c in range(3)]


def _local_dir(inst, v):
    m = inst.matrix
    return [sum(m[r][c] * v[r] for r in range(3)) for c in range(3)]


def _mate(sw, asm_path: Path, out_dir: Path, assembly, comps, rep, VARIANT, pythoncom) -> None:
    from . import std_assembly

    V = lambda: VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)  # noqa: E731
    NO = VARIANT(pythoncom.VT_DISPATCH, None)
    keyed = std_assembly.part_names(assembly)
    names = {id(i): keyed[std_assembly._definition_key(i.definition)] for i in assembly.instances}
    by_id = {i.id: i for i in assembly.instances}
    on_joint = {pid for j in assembly.joints for pid in j.parts}
    fixed = [i for i in assembly.instances if i.id not in on_joint]

    def root(j):
        """A first joint rides on the fixed part nearest it (each arm's own base, when there are two)."""
        return min(fixed, key=lambda i: sum((i.matrix[k][3] - j.at[k]) ** 2 for k in range(3)))
    primary = {j.name: by_id[j.parts[0]] for j in assembly.joints}
    tag = lambda n: "joint_" + "".join(ch if ch.isalnum() else "_" for ch in n)  # noqa: E731

    # 1. each joint's sketch in the main part of its parent link and of its own link: the axis, and a reference
    # line square to it (the parent's turned to the middle of the joint's range)
    sketches: dict = {}
    for j in assembly.joints:
        parent = primary[j.parent] if j.parent else root(j)
        square = _square(j.axis)
        mid = (j.lo + j.hi) / 2
        for inst, ref in ((parent, _turn(square, j.axis, mid)), (primary[j.name], square)):
            sketches.setdefault(names[id(inst)], []).append((tag(j.name), _local(inst, j.at), _local_dir(inst, j.axis),
                                                             _local_dir(inst, ref)))
    e, w = V(), V()
    for part, items in sketches.items():
        doc = sw.OpenDoc6(str(out_dir / f"{part}.SLDPRT"), 1, 0, "", e, w)
        if doc is None:
            rep.mate_errors.append(f"could not open {part}")
            continue
        for name, o, a, r in items:
            doc.ClearSelection2(True)  # else the last sketch, still selected, is reopened instead of a new one
            sm = doc.SketchManager
            sm.Insert3DSketch(True)
            x, y, z = (c / 1000 for c in o)
            ax, ay, az = (c * 0.01 for c in a)  # a 20 mm line along the axis, centred on the joint
            line = sm.CreateLine(x - ax, y - ay, z - az, x + ax, y + ay, z + az)
            line.ConstructionGeometry = True
            rx, ry, rz = (c * 0.012 for c in r)  # the reference line, 12 mm from the joint, square to the axis
            ref = sm.CreateLine(x, y, z, x + rx, y + ry, z + rz)
            ref.ConstructionGeometry = True
            sm.Insert3DSketch(True)
            doc.FeatureByPositionReverse(0).Name = name
        doc.Save3(1, e, w)
        sw.CloseDoc(doc.GetTitle)

    # 2. the assembly: free the jointed parts, mate each joint's two lines and their end points, lock the rest
    m = sw.OpenDoc6(str(asm_path), 2, 0, "", e, w)
    m.ForceRebuild3(False)
    ext = m.Extension
    top = asm_path.stem
    comp = {i.id: _component_of(i, comps, names) for i in assembly.instances}

    def select(items) -> bool:
        m.ClearSelection2(True)
        ok = True
        for k, (name, kind) in enumerate(items):
            ok = ext.SelectByID2(name, kind, 0, 0, 0, k > 0, 1 if kind != "COMPONENT" else 0, NO, 0) and ok
        return ok

    def mate(kind: int, angle: float = 0.0, lo: float = 0.0, hi: float = 0.0) -> bool:
        err = V()
        made = m.AddMate5(kind, 2, False, 0, 0, 0, 0, 0, angle, hi, lo, False, False, 0, err)
        return made is not None

    for pid in sorted(on_joint):
        if select([(f"{comp[pid]}@{top}", "COMPONENT")]):
            m.UnFixComponent()
    for j in assembly.joints:
        parent = primary[j.parent] if j.parent else root(j)
        a, b = comp[parent.id], comp[primary[j.name].id]
        t = tag(j.name)
        ok = (select([(f"Line1@{t}@{a}@{top}", "EXTSKETCHSEGMENT"), (f"Line1@{t}@{b}@{top}", "EXTSKETCHSEGMENT")])
              and mate(0))
        ok = ok and select([(f"Point1@{t}@{a}@{top}", "EXTSKETCHPOINT"), (f"Point1@{t}@{b}@{top}", "EXTSKETCHPOINT")]) \
            and mate(0)
        if ok:
            rep.mates += 2
        else:
            rep.mate_errors.append(j.name)
        half = (j.hi - j.lo) / 2
        if half < math.pi - 1e-6:  # a limited joint: the angle between the reference lines within half its range
            mid = abs((j.lo + j.hi) / 2)
            if select([(f"Line2@{t}@{a}@{top}", "EXTSKETCHSEGMENT"), (f"Line2@{t}@{b}@{top}", "EXTSKETCHSEGMENT")]) \
                    and mate(6, mid, 0.0, half):
                rep.mates += 1
            else:
                rep.mate_errors.append(f"{j.name} range")
        for pid in j.parts[1:]:  # the rest of the link moves with its main part
            if select([(f"{b}@{top}", "COMPONENT"), (f"{comp[pid]}@{top}", "COMPONENT")]) and mate(16):
                rep.mates += 1
            else:
                rep.mate_errors.append(f"{pid} to {j.name}")
    m.ForceRebuild3(False)
    # every mate SolidWorks could satisfy, or the ones it could not, by name
    f = m.FirstFeature
    while f is not None:
        if f.GetTypeName2 == "MateGroup":
            sub = f.GetFirstSubFeature
            while sub is not None:
                code = sub.GetErrorCode2(VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False))
                if code:
                    rep.mate_errors.append(f"{sub.Name} (SolidWorks error {code})")
                sub = sub.GetNextSubFeature
        f = f.GetNextFeature
    m.Save3(1, e, w)


@dataclass
class DrawingReport:
    sheets: list  # (name, width mm, height mm, notes)
    written: list = field(default_factory=list)
    revision: str = ""

    def lines(self) -> list:
        notes = sum(s[3] for s in self.sheets)
        return [f"SolidWorks {self.revision} read back {len(self.sheets)} sheet{'s' if len(self.sheets) != 1 else ''}"
                f" ({', '.join(f'{n} {w:g}x{h:g}' for n, w, h, _ in self.sheets)}) and {notes} notes, each "
                "where Da Ponte drew it"]


def _put(obj, dispid: int, *args) -> None:
    """Set a property that takes an argument (IImportDxfDwgData's, by DISPID), which late binding cannot."""
    import pythoncom

    obj._oleobj_.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYPUT, 0, *args)


def drawing(sheets: list, dxf: Path, target: Path) -> DrawingReport:
    """A drawing as a native SolidWorks .SLDDRW, made by SolidWorks from the sheets Da Ponte drew ([(name, Sheet)]):
    they are written to `dxf`, one paper-space layout per sheet (`blueprint.write_dxf_sheets`), which SolidWorks
    imports as the drawing's sheets, and saved.

    Each sheet takes its drawing's scale (1:2 on the sheet is 1:2 in SolidWorks) with its sketch at the part's own
    size, so what is measured on the sheet in SolidWorks is the part's size. SolidWorks' import puts a sheet at a
    scale of its own (1:100) with the sketch scaled to match and the notes not, so the lines are written
    pre-scaled for it; the scale it took is read from each import, and should it be another, the DXF is written
    again for that one. Before saving, every sheet is read back from SolidWorks: its name, size and scale, the
    extent of its lines at that scale, and each note's words with the point Da Ponte placed the text at inside the
    note; anything else is an error."""
    if not available():
        raise SolidWorksError("SolidWorks is not installed here (or pywin32 is missing): the DXF is written, "
                              "open it in SolidWorks yourself")
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    from . import blueprint

    target.parent.mkdir(parents=True, exist_ok=True)
    ours = [target, dxf]
    names, pages = [s[0] for s in sheets], [s[1] for s in sheets]
    sw, shared = start(pythoncom, win32com, ours)
    try:
        imported = _IMPORT_SCALE
        for attempt in range(2):
            blueprint.write_dxf_sheets(dxf, pages, names, [(p.scale[1] / p.scale[0]) / imported for p in pages])
            imp = sw.GetImportFileData(str(dxf))
            if imp is None:
                raise SolidWorksError(f"SolidWorks cannot import {dxf.name}")
            _put(imp, 1, "Model", 0)  # ImportMethod: model space (empty) not imported
            for name in names:
                _put(imp, 1, name, 1)  # ImportMethod: each layout a sheet of a new drawing
            err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            doc = sw.LoadFile4(str(dxf), "r", imp, err)
            if doc is None or doc.GetType != 3:
                raise SolidWorksError(f"SolidWorks could not open {dxf.name} as a drawing (error {err.value})")
            got = list(doc.GetSheetNames or [])
            if got != names:
                raise SolidWorksError(f"SolidWorks made the sheets {got}, not {names}")
            props = list(doc.GetCurrentSheet.GetProperties2)
            took = props[3] / props[2]
            if abs(took - imported) < 1e-9:
                break
            sw.CloseDoc(doc.GetTitle)  # this SolidWorks imports at another scale: write the DXF for that one
            imported = took
        else:
            raise SolidWorksError(f"SolidWorks imports {dxf.name} at a scale that keeps changing")
        rep = DrawingReport([], revision=str(sw.RevisionNumber))
        for name, page in sheets:
            rep.sheets.append(_take_sheet(doc, name, page))
        doc.ActivateSheet(names[0])
        _save(doc, target, VARIANT, pythoncom)
        rep.written.append(target)
        return rep
    finally:
        close_ours(sw, shared, ours)
        pythoncom.CoUninitialize()


_IMPORT_SCALE = 100.0  # the 1:100 at which SolidWorks 2026 imports a DXF sheet (read back from each import)


def _take_sheet(doc, name: str, page) -> tuple:
    """Set one imported sheet to its drawing's scale and check it against what Da Ponte drew: (name, w, h, notes)."""
    doc.ActivateSheet(name)
    sheet = doc.GetCurrentSheet
    props = list(sheet.GetProperties2)
    w, h = props[5] * 1000, props[6] * 1000
    if abs(w - page.W) > 0.5 or abs(h - page.H) > 0.5:
        raise SolidWorksError(f"sheet {name}: SolidWorks made it {w:g} x {h:g} mm, not {page.W:g} x {page.H:g}")
    a, c = page.scale
    sheet.SetScale(float(a), float(c), True, False)
    props = list(sheet.GetProperties2)
    if (props[2], props[3]) != (a, c):
        raise SolidWorksError(f"sheet {name}: SolidWorks kept the scale {props[2]:g}:{props[3]:g}, not {a}:{c}")
    view = doc.GetFirstView  # the sheet itself
    got = list(view.GetSketch.GetLines2(1) or [])  # 12 numbers a line: an id, ..., its ends at 6..11 (metres)
    lines = [got[k:k + 12] for k in range(0, len(got), 12) if got[k] != 0]  # unused records are all zero
    xs = [v * 1000 * a / c for r in lines for v in (r[6], r[9])]
    ys = [v * 1000 * a / c for r in lines for v in (r[7], r[10])]
    want = page.dxf_extent()
    have = (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)
    if max(abs(u - v) for u, v in zip(have, want)) > _NEAR:
        raise SolidWorksError(f"sheet {name}: its lines span {_box(have)} mm at {a}:{c}, drawn at {_box(want)}")
    notes = _notes(view)
    texts = page.dxf_texts()
    missing = _unmatched(texts, notes)
    if missing or len(notes) != len(texts):
        raise SolidWorksError(f"sheet {name}: {len(notes)} notes in SolidWorks for {len(texts)} texts"
                              + (f"; not found where drawn: {', '.join(repr(m[0]) for m in missing[:5])}"
                                 if missing else ""))
    return (name, round(w, 1), round(h, 1), len(notes))


def _box(b) -> str:
    return f"({b[0]:.1f}, {b[1]:.1f})-({b[2]:.1f}, {b[3]:.1f})"


def _notes(view) -> list:
    """(text, (xmin, ymin, xmax, ymax) in mm) of each note on a sheet: notes sit on the paper, at no scale."""
    out = []
    note = view.GetFirstNote
    while note is not None:
        e = list(note.GetExtent or [0] * 6)
        out.append((note.GetText, (e[0] * 1000, e[1] * 1000, e[3] * 1000, e[4] * 1000)))
        note = note.GetNext
    return out


def _unmatched(texts: list, notes: list) -> list:
    """The texts with no note of the same words round the point they were placed at."""
    left = list(notes)
    missing = []
    for s, x, y in texts:
        words = _plain(s)

        def off(n):
            x0, y0, x1, y1 = n[1]
            return math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))

        best = min((n for n in left if _plain(n[0]) == words), key=off, default=None)
        if best is None or off(best) > _NEAR:
            missing.append((s, x, y))
        else:
            left.remove(best)
    return missing


_NEAR = 0.5  # mm


def _plain(s: str) -> str:
    """Words as compared: DXF's %%c %%p %%d and SolidWorks' own symbols for ⌀ ± ° read alike."""
    for a, b in (("%%c", "⌀"), ("%%p", "±"), ("%%d", "°"), ("<MOD-DIAM>", "⌀"), ("<MOD-PM>", "±"),
                 ("<MOD-DEG>", "°"), ("Ø", "⌀"), ("ø", "⌀")):
        s = s.replace(a, b)
    return " ".join(s.split())


def _save(doc, target: Path, VARIANT, pythoncom) -> None:
    errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    target.unlink(missing_ok=True)
    nothing = VARIANT(pythoncom.VT_DISPATCH, None)
    ok = doc.Extension.SaveAs(str(target), 0, 1, nothing, errs, warns)  # current version, silent
    if not ok or not target.exists():
        raise SolidWorksError(f"SolidWorks could not save {target.name} (error {errs.value})")


@dataclass
class Tree:
    """A SolidWorks part's feature tree, as SolidWorks lists it: each feature's name, its type and its dimensions
    (lengths in mm), in tree order."""

    step: Path
    features: list = field(default_factory=list)  # (name, type, [sizes])


# The feature types (IFeature.GetTypeName2) that are fillets, chamfers and holes on a part's edges and faces
FILLET_TYPES = ("Fillet", "VarFillet", "FullRoundFillet", "FaceFillet")
CHAMFER_TYPES = ("Chamfer",)


def feature_tree(doc: Path, step: Path) -> Tree:
    """Open a SolidWorks part, save its body as STEP at `step` (SolidWorks writes it) and list its feature tree, so
    `daponte import PART.SLDPRT` can give each fillet and chamfer it writes the name it has in SolidWorks (roadmap
    item 191g)."""
    if not available():
        raise SolidWorksError("SolidWorks is not installed here (or pywin32 is missing)")
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    step.parent.mkdir(parents=True, exist_ok=True)
    ours = [doc, step]
    sw, shared = start(pythoncom, win32com, ours)
    try:
        err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        warn = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        model = sw.OpenDoc6(str(doc), 1, 1, "", err, warn)  # a part, silent
        if model is None:
            raise SolidWorksError(f"SolidWorks could not open {doc.name} (error {err.value})")
        _is(model, doc)
        feats = []
        f = model.FirstFeature
        while f is not None:
            kind = str(f.GetTypeName2)
            sizes = []
            d = f.GetFirstDisplayDimension
            while d is not None:
                dim = d.GetDimension2(0)
                sizes.append(float(dim.SystemValue) * 1000)  # metres to mm (an angle's radians come out x1000: unused)
                d = f.GetNextDisplayDimension(d)
            feats.append((str(f.Name), kind, sizes))
            f = f.GetNextFeature
        step.unlink(missing_ok=True)
        _save(model, step, VARIANT, pythoncom)
        return Tree(step, feats)
    finally:
        close_ours(sw, shared, ours)
        pythoncom.CoUninitialize()


def named_from_tree(text: str, tree: Tree, fillets: tuple = FILLET_TYPES, chamfers: tuple = CHAMFER_TYPES
                    ) -> tuple[str, list]:
    """The source `daponte import` wrote, with each fillet and chamfer it named (fillet_1, chamfer_2, round_1) renamed
    to the CAD program's feature of the same kind and size; a round no feature matches keeps its name. `fillets` and
    `chamfers` are the program's feature types for each kind (SolidWorks' by default; Onshape passes its own).
    Returns the text and the (old, new) renames."""
    import re

    pool = {"fillet": [f for f in tree.features if f[1] in fillets],
            "chamfer": [f for f in tree.features if f[1] in chamfers]}
    taken: set = set()
    renames = []

    def sized(m):
        return float(m.group(1)) if m else None

    for line in text.splitlines():
        m = re.search(r'cad\.(fillet|chamfer)\(.*?(?:radius|size): ([-0-9.e]+) mm, name: "((?:fillet|chamfer|round)_\d+)"\)', line)
        if not m:
            continue
        kind, size, old = m.group(1), float(m.group(2)), m.group(3)
        for name, _, sizes in pool[kind]:
            if name not in taken and sizes and abs(sizes[0] - size) < 1e-6:
                taken.add(name)
                renames.append((old, name))
                break
    for old, new in renames:
        text = text.replace(f'name: "{old}")', f'name: "{new}")', 1)
    return text, renames


__all__ = ["available", "convert", "drawing", "DrawingReport", "Report", "SolidWorksError", "feature_tree",
           "named_from_tree", "Tree"]


SOURCE_PROPERTY = "Da Ponte source"


def _tag(model, source: Path) -> tuple:
    """The source's dimensions as the document's global variables, and its path as the "Da Ponte source" property:
    how many were written, and the names SolidWorks keeps for itself (written with a "_" after them)."""
    from . import pull

    dims = pull.dimensions(source.read_text(encoding="utf-8"), str(source))
    eq = model.GetEquationMgr
    added, renamed = 0, []
    for d in dims:
        if eq.Add2(-1, pull.sw_equation(d), True) >= 0:
            added += 1
        elif eq.Add2(-1, pull.sw_equation(d, "_"), True) >= 0:  # e.g. "thickness", which sheet metal keeps
            added += 1
            renamed.append(d.name)
        else:
            raise SolidWorksError(f"SolidWorks took {pull.sw_equation(d)} as no global variable (Tools > Equations "
                                  "refused it): close SolidWorks and build again")
    model.Extension.CustomPropertyManager("").Add3(SOURCE_PROPERTY, 30, str(source), 2)  # text, replace the value
    return added, renamed


@dataclass
class Read:
    source: str  # the "Da Ponte source" property ("" when there is none)
    length_unit: int  # the document's swLengthUnit_e
    equations: list  # the global variables' equations, as SolidWorks shows them


def read(doc: Path) -> Read:
    """A SolidWorks document's global variables, its length unit and the source it was built from."""
    if not available():
        raise SolidWorksError("SolidWorks is not installed here (or pywin32 is missing)")
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    ours = [doc]
    sw, shared = start(pythoncom, win32com, ours)
    try:
        err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        warn = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        kind = 2 if doc.suffix.lower() == ".sldasm" else 1
        model = sw.OpenDoc6(str(doc), kind, 1, "", err, warn)  # silent
        if model is None:
            raise SolidWorksError(f"SolidWorks could not open {doc.name} (error {err.value})")
        _is(model, doc)
        eq = model.GetEquationMgr
        equations = [eq.Equation(i) for i in range(eq.GetCount) if eq.GlobalVariable(i)]
        source = model.Extension.CustomPropertyManager("").Get(SOURCE_PROPERTY) or ""
        return Read(str(source), int(model.LengthUnit), equations)
    finally:
        close_ours(sw, shared, ours)
        pythoncom.CoUninitialize()
