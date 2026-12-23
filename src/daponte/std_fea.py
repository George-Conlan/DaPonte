"""std.fea: structural finite-element analysis of CAD parts (roadmap item 88; spec 9.5, 14.5).

    @test module bracket_check {
        import std.fea as fea;
        export const load_case = fea.static(part: parts.bracket, supports: ["bottom"],
            loads: [fea.force(on: "bore", force: [0 N, 0 N, -500 N])], mesh: 4 mm);
        export const strong_enough = fea.check(load_case, min_safety: 2);
        export const vibration = fea.modal(part: parts.bracket, supports: ["bottom"], modes: 3, mesh: 4 mm);
    }

Da Ponte owns the model and the claim; the numbers come from established tools: the part goes to STEP, Gmsh
makes a second-order tetrahedral mesh, CalculiX solves it (natively, or through WSL on Windows). Supports and
loads name the part's features ("bore") or its outer faces ("top", "bottom", "+x", "-x", "+y", "-y").
Units inside the solver are mm, N, MPa and tonnes, so seconds and Hz come out directly.

Every study runs at `levels` mesh sizes, each finer by `refine`. A result is converged when it changes by
less than `tolerance` between the two finest meshes. A check passes only on converged numbers: otherwise
it is unknown, and the report names where the stress kept rising (often a sharp re-entrant corner, where
linear elasticity has no finite answer).

Driven to an answer (roadmap item 176): `converge: 6` keeps refining past `levels`, up to 6 meshes (or until the
finest has MAX_ELEMENTS elements), until the result settles. With three meshes or more the last three give an
estimate of where the result is heading (Richardson: when each refinement changes it by a steady fraction of the
last change, the rest of the series adds up): when that estimate is within `tolerance` of the finest mesh, the
study is converged by extrapolation. When instead each refinement raises the peak stress by at least as much as
the one before while the displacement has settled, the stress is singular: the model's peak grows without bound.
At a sharp corner of the part (or a point load) that is an answer too: a check against it fails, naming the place,
since no mesh will give a finite number there until the corner is rounded. Within two element sizes of a support it
is the ideal, perfectly rigid support's singularity instead, which no real fixture has: the check stays unknown and
says to judge the stress away from the support.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import typesys as T
from . import units

PRESSURE = units.dim(M=1, L=-1, T=-2)
FORCE = units.dim(M=1, L=1, T=-2)
EXTREMES = {"top": (2, 1), "bottom": (2, -1), "+x": (0, 1), "-x": (0, -1), "+y": (1, 1), "-y": (1, -1)}
# "+x 15 mm": every face lying wholly within 15 mm of the part's +x end (an end that is a fork or a rounded boss,
# with no one face at the extreme)
_BAND = re.compile(r"(top|bottom|[+-][xyz])\s+(\d+(?:\.\d+)?)\s*mm")



def _apart(x: float, need: float) -> str:
    """x to 3 significant figures, or as many more (up to 6) as it takes not to look like the limit it missed
    (1.497 against 1.5 is "1.497", not "1.5")."""
    for d in (3, 4, 5, 6):
        s = f"{x:.{d}g}"
        if s != f"{need:g}":
            return s
    return f"{x:.6g}"

def _band(selector: str):
    m = _BAND.fullmatch(selector.strip()) if isinstance(selector, str) else None
    return (EXTREMES[m.group(1)], float(m.group(2))) if m and m.group(1) in EXTREMES else None


def selector_ok(selector: str, features) -> bool:
    return selector in EXTREMES or selector in features or _band(selector) is not None
GMSH_TO_CCX_TET10 = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]  # gmsh mid-edge order (01,12,20,03,23,13) -> Abaqus (..,13,23)

T.OPAQUE_MEMBERS["FeaStatic"] = {"singular": T.BOOL, "max_stress": T.QType(PRESSURE), "max_displacement": T.QType(units.dim(L=1)),
                                 "safety": T.SCALAR, "converged": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["FeaThermal"] = {"max_temperature": T.QType(units.dim(Th=1), units.TEMPERATURE),
                                  "min_temperature": T.QType(units.dim(Th=1), units.TEMPERATURE),
                                  "max_stress": T.QType(PRESSURE), "max_displacement": T.QType(units.dim(L=1)),
                                  "safety": T.SCALAR, "converged": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["Topology"] = {"compliance": T.QType(units.dim(M=1, L=2, T=-2)), "volume": T.SCALAR,
                                "converged": T.BOOL, "iterations": T.INT, "report": T.TEXT}
T.OPAQUE_MEMBERS["FeaModal"] = {"first": T.QType(units.dim(T=-1), units.FREQUENCY), "converged": T.BOOL,
                                "report": T.TEXT, "frequencies": T.ArrayType(T.QType(units.dim(T=-1), units.FREQUENCY))}


class FeaError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


# ------------------------------------------------------------------ tools


def _ccx_command() -> list | None:
    if shutil.which("ccx"):
        return ["ccx"]
    if sys.platform == "win32" and shutil.which("wsl"):
        try:
            r = subprocess.run(["wsl", "--", "which", "ccx"], capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return ["wsl", "--", "ccx"]
        except (OSError, subprocess.TimeoutExpired):
            return None
    return None


_CCX: list = []


def ccx() -> list | None:
    if not _CCX:
        _CCX.append(_ccx_command())
    return _CCX[0]


def available() -> tuple[bool, str]:
    from . import std_cad

    if not std_cad.available():
        return False, "CadQuery is not installed (pip install cadquery)"
    try:
        import gmsh  # noqa: F401
    except (ImportError, OSError):
        return False, "Gmsh is not installed (pip install gmsh)"
    if ccx() is None:
        return False, "CalculiX (ccx) was not found (apt install calculix-ccx; on Windows inside WSL)"
    return True, ""


def versions() -> str:
    import gmsh

    return f"gmsh {gmsh.__version__}, CalculiX (ccx via {' '.join(ccx() or ['?'])})"


# ------------------------------------------------------------------ values


@dataclass
class LoadVal:
    on: str
    force: tuple = (0.0, 0.0, 0.0)  # N, (x, y, z): a total force spread as a uniform traction
    pressure: float | None = None  # Pa, pushing into the selected faces
    spin: tuple | None = None  # (rad/s, centre mm (x, y, z), unit axis): a centrifugal body load
    heat: float | None = None  # W generated evenly through the part (thermal studies)
    moment: tuple | None = None  # N m, (x, y, z): a couple spread over the selected faces' nodes
    gravity: tuple | None = None  # m/s^2, (x, y, z): the part's own weight, as a body load

    def daponte_fmt(self) -> str:
        if self.moment is not None:
            return f"Moment(on {self.on}: {tuple(round(m, 6) for m in self.moment)} N m)"
        if self.gravity is not None:
            return f"Gravity({tuple(round(g, 6) for g in self.gravity)} m/s^2 on the part's own mass)"
        if self.heat is not None:
            return f"Heat({self.heat:.6g} W through the part)"
        if self.spin is not None:
            return f"Spin({self.spin[0] * 60 / (2 * math.pi):.6g} rpm about {self.spin[2]} through {self.spin[1]} mm)"
        if self.pressure is not None:
            return f"Pressure(on {self.on}: {self.pressure / 1e6:.6g} MPa)"
        return f"Force(on {self.on}: {tuple(round(f, 6) for f in self.force)} N)"

    def daponte_key(self):
        return (self.on, self.force, self.pressure, self.spin, self.heat, self.moment, self.gravity)


@dataclass
class TempVal:
    on: str
    value: float  # K

    def daponte_fmt(self) -> str:
        return f"Temperature(on {self.on}: {self.value - 273.15:.6g} degC)"

    def daponte_key(self):
        return (self.on, self.value)


@dataclass
class Level:
    size: float  # mm
    nodes: int
    elements: int
    value: float  # the result compared between levels
    extra: dict = field(default_factory=dict)


@dataclass
class StudyVal:
    kind: str  # "static" | "modal"
    part_rev: str
    material: str
    levels: list
    converged: bool
    tolerance: float
    yield_strength: float | None = None  # Pa
    location: tuple | None = None  # mm, where the largest stress is on the finest mesh
    tools: str = ""
    notes: list = field(default_factory=list)
    ultimate: float | None = None  # Pa
    fatigue: float | None = None  # Pa
    # (part, fine mesh, node ids, displacements by id, element von Mises by element, temperatures by id): for
    # fea.displacement / fea.torsion and the heat-map view (fea_view)
    field_data: object = None
    extrapolated: float | None = None  # where the result is heading (Richardson), in the result's units
    singular: bool = False  # the peak stress grows without bound under refinement
    at_support: bool = False  # ... at a support's edge: the ideal support's singularity, not the part's

    @property
    def fine(self) -> Level:
        return self.levels[-1]

    def max_stress(self) -> float:  # Pa
        return self.fine.extra["stress"] * 1e6

    def safety(self) -> float | None:
        return self.yield_strength / self.max_stress() if self.yield_strength and self.max_stress() > 0 else None

    def report(self) -> str:
        sizes = ", ".join(f"{lv.size:.3g} mm ({lv.elements} el)" for lv in self.levels)
        if self.kind in ("static", "thermal"):
            what = ""
            if self.kind == "thermal":
                what = (f"temperature {self.fine.extra['tmin']:.4g}..{self.fine.extra['tmax']:.4g} degC"
                        + (", " if "stress" in self.fine.extra else " (no supports: temperatures only)"))
            if "stress" in self.fine.extra:
                at = f" at ({', '.join(f'{c:.3g}' for c in self.location)}) mm" if self.location else ""
                what += (f"max von Mises {self.fine.extra['stress']:.4g} MPa{at}, "
                         f"max displacement {self.fine.extra['disp']:.4g} mm")
                sf = self.safety()
                if sf is not None:
                    what += f", safety factor {sf:.3g} against yield"
        else:
            what = "frequencies " + ", ".join(f"{f:.4g}" for f in self.fine.extra["freqs"]) + " Hz"
        if self.singular:
            state = "singular at a support" if self.at_support else "singular"
        else:
            state = "converged" if self.converged else "NOT converged"
        return (f"{self.kind} FEA of part rev {self.part_rev} ({self.material}): {what}; meshes {sizes}: {state} "
                f"(tolerance {self.tolerance:.0%})" + (f"; {'; '.join(self.notes)}" if self.notes else "")
                + f"; linear elastic, small strain; {self.tools}")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "max_stress":
            return Q(self.max_stress(), PRESSURE, None, units.parse("MPa"))
        if name == "max_displacement":
            return Q(self.fine.extra["disp"] / 1000, units.dim(L=1), None, units.parse("mm"))
        if name == "safety":
            return Q(self.safety() or 0.0, units.DIMLESS)
        if name == "converged":
            return self.converged
        if name == "singular":
            return self.singular
        if name == "report":
            return self.report()
        if name in ("max_temperature", "min_temperature"):
            t = self.fine.extra["tmax" if name == "max_temperature" else "tmin"] + 273.15
            return Q(t, units.dim(Th=1), units.TEMPERATURE, units.parse("degC"))
        if name in ("first", "frequencies"):
            fs = [Q(f, units.dim(T=-1), units.FREQUENCY, units.parse("Hz")) for f in self.fine.extra["freqs"]]
            return fs[0] if name == "first" else fs
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"FeaStudy({self.report()})"

    def daponte_key(self):
        return (self.kind, self.part_rev, tuple((lv.size, lv.value) for lv in self.levels))


T.OPAQUE_MEMBERS["FeaMap"] = {"max_stress": T.QType(PRESSURE), "min_safety": T.SCALAR, "converged": T.BOOL,
                              "report": T.TEXT}


@dataclass
class MapVal:
    """An assembly with a static study on some of its parts: each study's mesh placed where its instance sits,
    one colour scale across them all (fea_view.map_html); the parts with no study drawn plain."""

    assembly: object
    entries: list  # [(instance id, matrix definition -> assembly, StudyVal)]

    def worst(self):
        return min(self.entries, key=lambda e: e[2].safety() or float("inf"))

    def report(self) -> str:
        rows = [f"{iid}: {s.fine.extra['stress']:.4g} MPa, safety {s.safety() or 0:.3g}"
                + ("" if s.converged else " (not converged)") for iid, _, s in self.entries]
        return f"stress map of {len(self.entries)} parts: " + "; ".join(rows)

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "max_stress":
            return Q(max(s.max_stress() for _, _, s in self.entries), PRESSURE, None, units.parse("MPa"))
        if name == "min_safety":
            return Q(self.worst()[2].safety() or 0.0, units.DIMLESS)
        if name == "converged":
            return all(s.converged for _, _, s in self.entries)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"FeaMap({self.report()})"

    def daponte_key(self):
        return ("feamap", tuple((iid, m, s.daponte_key()) for iid, m, s in self.entries))


def make_map(assembly, names: list, studies: list) -> MapVal:
    from .std_cad import revision

    if len(names) != len(studies):
        raise FeaError("FEA_SELECTION_INVALID", f"{len(names)} parts but {len(studies)} studies")
    by = {i.id: i for i in assembly.instances}
    entries = []
    for iid, s in zip(names, studies):
        inst = by.get(iid)
        if inst is None:
            raise FeaError("FEA_SELECTION_INVALID", f"the assembly has no instance '{iid}'")
        if s.kind != "static" or s.field_data is None:
            raise FeaError("FEA_SELECTION_INVALID", f"the study for '{iid}' is not a static study with its field")
        if revision(inst.definition) != s.part_rev:
            raise FeaError("FEA_SELECTION_INVALID", f"the study for '{iid}' is of another part (revision "
                           f"{s.part_rev}, the instance is {revision(inst.definition)})",
                           help="give each instance the study of its own part, in the same order")
        m = inst.matrix or ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
        entries.append((iid, m, s))
    return MapVal(assembly, entries)


# ------------------------------------------------------------------ meshing and face selection


def _mesh(part, size: float, step: Path) -> dict:
    """Second-order tet mesh of the part: nodes {tag: xyz}, tets [[10 tags]], faces {surface tag: info}.

    When the plain size fails (Gmsh reports overlapping facets where curved faces such as holes are coarse next to
    the element size), the part is meshed again with sizes that also follow curvature, and if that fails too the
    error is a diagnostic naming the size, not a crash."""
    try:
        return _mesh_once(part, size, step, 0)
    except FeaError:
        raise
    except Exception:  # noqa: BLE001 - Gmsh raises plain Exception
        try:
            return _mesh_once(part, size, step, 12)
        except FeaError:
            raise
        except Exception as err:  # noqa: BLE001
            raise FeaError("FEA_SOLVER_FAILED", f"Gmsh could not mesh the part at {size:g} mm: {err}",
                           help="try a smaller mesh: size, or simplify thin or sliver features") from None


def _mesh_once(part, size: float, step: Path, curvature: int) -> dict:
    import gmsh

    gmsh.initialize(["-noenv"], readConfigFiles=False, interruptible=False)  # no signal handler: commands run in a thread
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("part")
        gmsh.model.occ.importShapes(str(step))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size / 4)
        if curvature:
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        # straight-sided quadratic tetrahedra (mid-edge nodes at the midpoints): they cannot invert, so no
        # optimization is needed, and Gmsh's optimizer of curved elements moves nodes differently from one process
        # to the next (the same part gave different stresses run to run), while its elastic smoothing can leave an
        # element inside out
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 0)
        gmsh.model.mesh.generate(3)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        nodes = {int(t): (coords[3 * i], coords[3 * i + 1], coords[3 * i + 2]) for i, t in enumerate(tags)}
        tets = []
        for etype, _, enodes in zip(*gmsh.model.mesh.getElements(3)):
            if etype != 11:  # 10-node tetrahedron
                raise FeaError("FEA_SOLVER_FAILED", f"Gmsh made element type {etype}, expected 10-node tetrahedra")
            tets += [list(map(int, enodes[i:i + 10])) for i in range(0, len(enodes), 10)]
        faces = {}
        for _, s in gmsh.model.getEntities(2):
            tri = []
            for etype, _, enodes in zip(*gmsh.model.mesh.getElements(2, s)):
                if etype == 9:  # 6-node triangle
                    tri += [list(map(int, enodes[i:i + 6])) for i in range(0, len(enodes), 6)]
            faces[s] = {"bbox": gmsh.model.getBoundingBox(2, s), "tris": tri}
        if not tets:
            raise FeaError("FEA_SOLVER_FAILED", "Gmsh produced no volume elements for this part")
        return {"nodes": nodes, "tets": tets, "faces": faces}
    finally:
        gmsh.finalize()


def _select(part, mesh: dict, selector: str) -> list:
    """Surface tags the selector names."""
    nodes, faces = mesh["nodes"], mesh["faces"]
    band = _band(selector)
    if band is not None:
        # the surface triangles within `depth` of that end (a CAD face there may run on past it): kept as one
        # surface of their own, so supports and loads take them like any face
        (axis, sign), depth = band
        key = f"band:{selector.strip()}"
        if key not in faces:
            coord = [p[axis] for p in nodes.values()]
            lo, hi = min(coord), max(coord)
            inside = ((lambda c: c >= hi - depth) if sign > 0 else (lambda c: c <= lo + depth))
            tris = [tri for k, f in faces.items() if not str(k).startswith("band:") for tri in f["tris"]
                    if all(inside(nodes[n][axis]) for n in tri[:3])]
            if not tris:
                return []
            pts = [nodes[n] for tri in tris for n in tri]
            faces[key] = {"tris": tris, "bbox": tuple(min(p[i] for p in pts) for i in range(3))
                          + tuple(max(p[i] for p in pts) for i in range(3))}
        return [key]
    if selector in EXTREMES:
        axis, sign = EXTREMES[selector]
        lo = min(f["bbox"][axis] for f in faces.values())
        hi = max(f["bbox"][axis + 3] for f in faces.values())
        target = hi if sign > 0 else lo
        tol = 1e-6 * max(1.0, hi - lo)
        return [s for s, f in faces.items() if not str(s).startswith("band:")
                and abs(f["bbox"][axis] - target) <= tol and abs(f["bbox"][axis + 3] - target) <= tol]
    feat = part.features.get(selector)
    if feat is None:
        raise FeaError("FEA_SELECTION_INVALID", f"the part has no feature or face '{selector}'",
                       help=f"features: {', '.join(part.features) or 'none'}; faces: {', '.join(EXTREMES)}; "
                            "or the faces near an end, e.g. \"+x 15 mm\"")
    if feat.tool is None:
        raise FeaError("FEA_SELECTION_INVALID", f"feature '{selector}' has no surfaces to load")
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    tool = feat.tool.val().wrapped if hasattr(feat.tool, "val") else getattr(feat.tool, "wrapped", feat.tool)
    picked = []
    for s, f in faces.items():
        if str(s).startswith("band:"):
            continue
        ids = sorted({n for tri in f["tris"] for n in tri})
        if not ids:
            continue
        sample = ids[:: max(1, len(ids) // 24)]
        ok = True
        for n in sample:
            v = BRepBuilderAPI_MakeVertex(gp_Pnt(*nodes[n])).Vertex()
            d = BRepExtrema_DistShapeShape(v, tool)
            if not d.IsDone() or d.Value() > 1e-3:
                ok = False
                break
        if ok:
            picked.append(s)
    return picked


def _outward(mesh: dict) -> dict:
    """For each boundary triangle (sorted corner tags), a point inside the solid next to it."""
    if "inside" not in mesh:
        inside = {}
        for t in mesh["tets"]:
            c = t[:4]
            for i in range(4):
                face = tuple(sorted(c[:i] + c[i + 1:]))
                inside.setdefault(face, c[i])
        mesh["inside"] = inside
    return mesh["inside"]


def _tet_volume(a, b, c, d) -> float:
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    w = [d[i] - a[i] for i in range(3)]
    return abs(u[0] * (v[1] * w[2] - v[2] * w[1]) - u[1] * (v[0] * w[2] - v[2] * w[0])
               + u[2] * (v[0] * w[1] - v[1] * w[0])) / 6


def _tri_area(a, b, c) -> float:
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    x = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    return 0.5 * math.sqrt(sum(t * t for t in x))


# ------------------------------------------------------------------ solving


def _write_inp(path: Path, mesh: dict, ids: dict, fixed: set, cloads: dict, mat: tuple, step: str,
               temps: dict | None = None, thermal: tuple | None = None, spins: list | None = None,
               body_heat: float = 0.0, gravity: list | None = None, solver: str = "direct") -> None:
    e_mpa, nu, rho_t = mat
    out = ["*HEADING", "Da Ponte std.fea (units: mm, N, MPa, t, s)", "*NODE, NSET=Nall"]
    for tag, (x, y, z) in mesh["nodes"].items():
        if tag in ids:
            out.append(f"{ids[tag]}, {x:.9g}, {y:.9g}, {z:.9g}")
    out.append("*ELEMENT, TYPE=C3D10, ELSET=Eall")
    for i, t in enumerate(mesh["tets"], 1):
        out.append(f"{i}, " + ", ".join(str(ids[t[k]]) for k in GMSH_TO_CCX_TET10))
    fx = sorted(ids[n] for n in fixed)
    if fx:
        out.append("*NSET, NSET=FIX")
        out += [", ".join(map(str, fx[i:i + 12])) for i in range(0, len(fx), 12)]
    out += ["*MATERIAL, NAME=M", "*ELASTIC", f"{e_mpa:.9g}, {nu:.6g}", "*DENSITY", f"{rho_t:.9g}"]
    if thermal is not None:
        k, alpha, t_ref = thermal
        out += ["*CONDUCTIVITY", f"{k:.9g}", f"*EXPANSION, ZERO={t_ref:.9g}", f"{alpha:.9g}"]
    out += ["*SOLID SECTION, ELSET=Eall, MATERIAL=M"]
    if thermal is not None:
        out += ["*INITIAL CONDITIONS, TYPE=TEMPERATURE", f"Nall, {thermal[2]:.9g}"]
    if fx:
        out += ["*BOUNDARY", "FIX, 1, 3"]
    out += ["*STEP"]
    if step == "thermal":
        out += ["*COUPLED TEMPERATURE-DISPLACEMENT, STEADY STATE" if fx else "*HEAT TRANSFER, STEADY STATE",
                "1., 1.", "*BOUNDARY"]
        for n, v in sorted((temps or {}).items()):
            out.append(f"{ids[n]}, 11, 11, {v:.9g}")
        if body_heat:  # mW/mm^3 in the mm-N-s-t system (W/(m K) conductivity is mW/(mm K))
            out += ["*DFLUX", f"Eall, BF, {body_heat:.9g}"]
        if fx:
            out.append("*CLOAD")
            for (n, dof), v in sorted(cloads.items()):
                if abs(v) > 0:
                    out.append(f"{ids[n]}, {dof}, {v:.9g}")
            for g in gravity or []:  # the part's weight: CalculiX GRAV, magnitude (mm/s^2) and direction
                gm = math.sqrt(sum(c * c for c in g))
                if gm > 0:
                    out += ["*DLOAD", f"Eall, GRAV, {gm * 1000:.9g}, {g[0] / gm:.9g}, {g[1] / gm:.9g}, {g[2] / gm:.9g}"]
        out += ["*NODE PRINT, NSET=Nall", "U, NT" if fx else "NT"]
        if fx:
            out += ["*EL PRINT, ELSET=Eall", "S"]
    elif step == "static":
        out += ["*STATIC" if solver == "direct" else "*STATIC, SOLVER=ITERATIVE CHOLESKY", "*CLOAD"]
        for (n, dof), v in sorted(cloads.items()):
            if abs(v) > 0:
                out.append(f"{ids[n]}, {dof}, {v:.9g}")
        for w, c, ax in spins or []:  # centrifugal body force rho w^2 r (CalculiX CENTRIF: w^2, point, axis)
            out += ["*DLOAD", f"Eall, CENTRIF, {w * w:.9g}, {c[0]:.9g}, {c[1]:.9g}, {c[2]:.9g}, "
                              f"{ax[0]:.9g}, {ax[1]:.9g}, {ax[2]:.9g}"]
        for g in gravity or []:  # the part's weight: CalculiX GRAV, magnitude (mm/s^2) and direction
            gm = math.sqrt(sum(c * c for c in g))
            if gm > 0:
                out += ["*DLOAD", f"Eall, GRAV, {gm * 1000:.9g}, {g[0] / gm:.9g}, {g[1] / gm:.9g}, {g[2] / gm:.9g}"]
        out += ["*NODE PRINT, NSET=Nall", "U", "*EL PRINT, ELSET=Eall", "S"]
    else:
        out += ["*FREQUENCY", step.split(":")[1]]
    out += ["*END STEP", ""]
    path.write_text("\n".join(out), encoding="ascii")


# CalculiX's direct solver (SPOOLES) is the fastest while the factorised matrix fits in memory; measured on a
# compressor wheel's quadratic tets, it peaks at about 4.4 GB for 93 000 nodes and grows a little faster than the
# node count (15 GB at 290 000). Past what memory holds it swaps and slows many times over, so a model whose estimate
# would take more than half the memory free goes to the iterative Cholesky solver instead: about twice as slow on
# that wheel, at a quarter of the memory, and the same stresses to 0.03%.
SPOOLES_GB_PER_NODE_POWER = (4.4 / 93_000 ** 1.1, 1.1)


def _solver_for(nodes: int, step: str) -> str:
    """"direct" or "iterative" for a model of this many nodes (only a static step can use the iterative solver)."""
    if step != "static":
        return "direct"
    free = _free_memory_gb()
    k, power = SPOOLES_GB_PER_NODE_POWER
    return "iterative" if free is not None and k * nodes ** power > 0.5 * free else "direct"


_FREE: list = []


def _free_memory_gb() -> float | None:
    """Memory free where CalculiX runs (inside WSL when it runs there), in GB; None if it cannot be told."""
    if not _FREE:
        try:
            if (ccx() or [None])[:1] == ["wsl"]:
                text = subprocess.run(["wsl", "--", "cat", "/proc/meminfo"], capture_output=True, text=True,
                                      timeout=30).stdout
            else:
                text = Path("/proc/meminfo").read_text() if Path("/proc/meminfo").is_file() else ""
            kb = next((int(line.split()[1]) for line in text.splitlines() if line.startswith("MemAvailable:")), None)
            _FREE.append(kb / 1e6 if kb else None)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            _FREE.append(None)
    return _FREE[0]


SOLVE_LIMIT_S = 900  # 15 minutes


class SolverLost(FeaError):
    """CalculiX was cut off from outside: WSL stopped under it, or the system killed it for memory."""


def _kill_tree(proc) -> None:
    """Stop a process and every process it started; on Windows, wsl.exe and its helpers with it."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        else:
            proc.kill()
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run(job_dir: Path) -> str:
    """Run CalculiX on job_dir/job.inp and return its job.dat. Its output goes to files, not pipes, so the time
    limit holds whatever happens to it: a process left holding a pipe (WSL's, when WSL goes away) once kept a
    run waiting on its output for eight hours (item 177h)."""
    import uuid

    cmd = ccx() or []
    wsl_dir = None
    if cmd[:1] == ["wsl"]:
        # CalculiX writes and reads its scratch files constantly; on the Windows drive, seen from WSL, that is
        # about three times slower than in WSL's own filesystem. So the job runs in a folder there, and only its
        # results come back. The folder is named here, and CalculiX's process id written in it, so that a run
        # stopped at the time limit can be stopped inside WSL too.
        wsl_dir = f"/tmp/daponte-ccx-{uuid.uuid4().hex}"
        script = (f'd={wsl_dir}; mkdir -p "$d" && cp job.inp "$d"/ && cd "$d" && {{ ccx -i job & p=$!; '
                  'echo $p > pid; wait $p; }; s=$?; cd - >/dev/null; '
                  'cp "$d"/job.dat . 2>/dev/null; rm -rf "$d"; exit $s')
        args = ["wsl", "--cd", str(job_dir), "--exec", "bash", "-c", script]  # --exec: no shell expands it first
    else:
        args = cmd + ["-i", "job"]
    env = dict(os.environ, OMP_NUM_THREADS=str(os.cpu_count() or 1))
    out_path, err_path = job_dir / "ccx.out", job_dir / "ccx.err"
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        proc = subprocess.Popen(args, cwd=job_dir, stdout=out, stderr=err, stdin=subprocess.DEVNULL, env=env)
        try:
            code = proc.wait(timeout=SOLVE_LIMIT_S)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            if wsl_dir is not None:
                try:
                    subprocess.run(["wsl", "--exec", "bash", "-c",
                                    f'kill -9 $(cat {wsl_dir}/pid) 2>/dev/null; rm -rf {wsl_dir}'],
                                   capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
            raise FeaError("FEA_SOLVER_FAILED",
                           f"CalculiX did not finish within {SOLVE_LIMIT_S // 60} minutes and was stopped") from None
    text = out_path.read_text(encoding="utf-8", errors="replace") + err_path.read_text(encoding="utf-8",
                                                                                        errors="replace")
    text = text.replace("\x00", "")  # wsl.exe writes its own messages in UTF-16
    lost = _lost(code, text, wsl_dir is not None)
    if lost:
        raise SolverLost("FEA_SOLVER_FAILED", lost)
    dat = job_dir / "job.dat"
    if code != 0 or not dat.is_file() or "*ERROR" in text:
        tail = " ".join(text.split()[-40:])
        raise FeaError("FEA_SOLVER_FAILED", f"CalculiX failed: {tail}")
    return dat.read_text(encoding="ascii", errors="replace")


def _lost(code: int, text: str, in_wsl: bool) -> str | None:
    """Why CalculiX was cut off from outside, or None: killed by the system (exit 137, SIGKILL, mostly for memory)
    or, under WSL, WSL itself stopping (wsl.exe exits -1 or with its own message)."""
    if code in (137, -9):
        return "CalculiX was killed by the system (most often: it ran out of memory)"
    low = text.lower()
    if in_wsl and (code in (-1, 0xFFFFFFFF) or "has terminated" in low or "wsl/service" in low
                   or "catastrophic failure" in low):
        return ("WSL stopped while CalculiX was solving (most often: the solve needed more memory than WSL has; "
                "raise memory= in %UserProfile%\\.wslconfig, or coarsen the mesh)")
    return None


def _solve(job_dir: Path, write, step: str, solver: str) -> str:
    """Write the job with the solver asked and run it; if a direct static solve is cut off from outside (memory,
    or WSL going away under it), write it again for the iterative solver, about a quarter of the memory, and run
    that."""
    write(solver)
    try:
        return _run(job_dir)
    except SolverLost as err:
        if solver != "direct" or step != "static":
            raise
        write("iterative")
        try:
            return _run(job_dir)
        except SolverLost as again:
            raise FeaError("FEA_SOLVER_FAILED", f"{again} (also with the iterative solver, after: {err})") from None


def _parse_static(dat: str, tet_count: int, temps: list | None = None,
                  udict: dict | None = None, evm: dict | None = None,
                  tdict: dict | None = None) -> tuple[float, float, int]:
    """(max |u| mm, max von Mises MPa, element with that stress); nodal temperatures go into `temps` (and by
    CalculiX node id into `tdict`), nodal displacements (mm) into `udict` by node id, and each element's mean von
    Mises over its integration points (MPa) into `evm` by element number."""
    disp, vm, at = 0.0, 0.0, 0
    sums: dict = {}
    mode = None
    for line in dat.splitlines():
        low = line.strip().lower()
        if low.startswith("displacements"):
            mode = "u"
            continue
        if low.startswith("stresses"):
            mode = "s"
            continue
        if low.startswith("temperatures"):
            mode = "t"
            continue
        parts = line.split()
        if not parts or not parts[0].lstrip("-").isdigit():
            continue
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            continue
        if mode == "t" and len(nums) >= 2 and temps is not None:
            temps.append(nums[1])
            if tdict is not None:
                tdict[int(nums[0])] = nums[1]
        elif mode == "u" and len(nums) >= 4:
            disp = max(disp, math.sqrt(nums[1] ** 2 + nums[2] ** 2 + nums[3] ** 2))
            if udict is not None:
                udict[int(nums[0])] = (nums[1], nums[2], nums[3])
        elif mode == "s" and len(nums) >= 8:
            sx, sy, sz, sxy, sxz, syz = nums[2:8]
            v = math.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * (sxy ** 2 + sxz ** 2 + syz ** 2))
            if v > vm:
                vm, at = v, int(nums[0])
            if evm is not None:
                acc = sums.setdefault(int(nums[0]), [0.0, 0])
                acc[0] += v
                acc[1] += 1
    if evm is not None:
        evm.update({e: a / k for e, (a, k) in sums.items()})
    return disp, vm, at


def _parse_modal(dat: str) -> list:
    freqs, on = [], False
    for line in dat.splitlines():
        if "E I G E N V A L U E   O U T P U T" in line:
            on = True
            continue
        if on:
            parts = line.split()
            if len(parts) >= 4 and parts[0].isdigit():
                freqs.append(float(parts[3]))
            elif freqs and not parts:
                break
    return freqs


_CACHE: dict = {}


def _spread_moment(mesh: dict, nodes: set, moment: tuple, cloads: dict) -> None:
    """A couple M (N m) as nodal forces on the given nodes, with no net force: f_i = w x r_i about their centroid,
    where K w = M and K = sum(|r|^2 I - r r^T) (the nodes' polar 'inertia'), so that sum r_i x f_i = M."""
    pts = {n: mesh["nodes"][n] for n in nodes}
    c = [sum(p[i] for p in pts.values()) / len(pts) for i in range(3)]
    k = [[0.0] * 3 for _ in range(3)]
    rs = {}
    for n, p in pts.items():
        r = [p[i] - c[i] for i in range(3)]
        rs[n] = r
        rr = r[0] * r[0] + r[1] * r[1] + r[2] * r[2]
        for i in range(3):
            for j in range(3):
                k[i][j] += (rr if i == j else 0.0) - r[i] * r[j]
    m = [x * 1000 for x in moment]  # N mm
    w = _solve3(k, m)
    if w is None:
        raise FeaError("FEA_SELECTION_INVALID", "a moment needs a selection that is not a single point or line")
    for n, r in rs.items():
        f = (w[1] * r[2] - w[2] * r[1], w[2] * r[0] - w[0] * r[2], w[0] * r[1] - w[1] * r[0])
        for dof in range(3):
            cloads[(n, dof + 1)] = cloads.get((n, dof + 1), 0.0) + f[dof]


def _solve3(a, b):
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    scale = max(abs(x) for row in a for x in row) or 1.0
    if abs(det) < 1e-12 * scale ** 3:
        return None
    out = []
    for col in range(3):
        m = [row[:] for row in a]
        for i in range(3):
            m[i][col] = b[i]
        out.append((m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                    + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])) / det)
    return out


MAX_ELEMENTS = 400_000  # the finest mesh an adaptive study will go to


def _more(done: list, k: int, levels: int, converge: int, tolerance: float) -> bool:
    """Another mesh? Always up to `levels`; then, when converging, while the result still moves."""
    if k + 1 < levels:
        return True
    if not converge or k + 1 >= converge or done[-1].elements > MAX_ELEMENTS / 3:
        return False  # the next mesh (refine^3 times as many elements) would pass the budget
    if len(done) < 3:
        return True  # three meshes at least, for the extrapolation
    a, b = done[-2], done[-1]
    return abs(b.value - a.value) / max(abs(b.value), 1e-300) >= tolerance


def study(kind: str, part, supports: list, loads: list, size: float, levels: int, refine: float,
          tolerance: float, modes: int = 3, temperatures: list | None = None, reference: float = 293.15,
          converge: int = 0) -> StudyVal:
    from .std_cad import revision

    if not supports and kind != "thermal":
        raise FeaError("FEA_UNDERCONSTRAINED", "a structural study needs at least one support, or the part is free "
                       "to fly away", help='e.g. supports: ["bottom"]')
    ok, why = available()
    if not ok:
        raise FeaError("BACKEND_MISSING", f"structural FEA needs its tools: {why}")
    mat = part.material
    if mat is None:
        raise FeaError("FEA_MATERIAL_INCOMPLETE", "the part has no material", help="mat.assign(part, mat.named(...))")
    if mat.stiffness is None or mat.poisson is None:
        missing = [n for n, v in (("stiffness", mat.stiffness), ("poisson", mat.poisson)) if v is None]
        raise FeaError("FEA_MATERIAL_INCOMPLETE", f"material '{mat.name}' has no {' or '.join(missing)} value",
                       help="describe it: mat.material(..., stiffness: 70 GPa, poisson: 0.33)")
    if kind == "thermal" and (mat.conductivity is None or (supports and mat.expansion is None)):
        raise FeaError("FEA_MATERIAL_INCOMPLETE", f"material '{mat.name}' has no thermal conductivity"
                       + (" or expansion" if supports else "") + " value",
                       help="describe it: mat.material(..., conductivity: 167 [W/m/K], expansion: 23.6e-6 [1/K])")
    key = (kind, revision(part), tuple(supports), tuple(l.daponte_key() for l in loads), size, levels, refine,
           tolerance, modes, mat.stiffness.n, mat.poisson.n, mat.density.n,
           tuple(t.daponte_key() for t in temperatures or []), reference, converge)
    if key in _CACHE:
        return _CACHE[key]
    from .std_cad import export

    result_levels, location, field_data = [], None, None
    with tempfile.TemporaryDirectory(prefix="daponte-fea-", ignore_cleanup_errors=True) as tmp:
        tmpd = Path(tmp)
        stem = tmpd / "part"
        export(part, stem, ("step",))
        k = -1
        while True:
            k += 1
            h = size / refine ** k
            mesh = _mesh(part, h, stem.with_suffix(".step"))
            fixed = set()
            for sel in supports:
                surf = _select(part, mesh, sel)
                if not surf:
                    raise FeaError("FEA_SELECTION_INVALID", f"support '{sel}' matched no face of the part")
                fixed |= {n for s in surf for tri in mesh["faces"][s]["tris"] for n in tri}
            cloads: dict = {}
            for ld in loads:
                if ld.spin is not None or ld.heat is not None or ld.gravity is not None:
                    continue
                surf = _select(part, mesh, ld.on)
                if not surf:
                    raise FeaError("FEA_SELECTION_INVALID", f"load on '{ld.on}' matched no face of the part")
                tris = [tri for s in surf for tri in mesh["faces"][s]["tris"]]
                if ld.moment is not None:
                    _spread_moment(mesh, {n for tri in tris for n in tri}, ld.moment, cloads)
                    continue
                areas = [_tri_area(*(mesh["nodes"][n] for n in tri[:3])) for tri in tris]
                total = sum(areas)
                inside = _outward(mesh) if ld.pressure is not None else {}
                for tri, a in zip(tris, areas):  # uniform traction on a 6-node triangle: 1/3 to each mid-side node
                    if ld.pressure is not None:
                        pa, pb, pc = (mesh["nodes"][n] for n in tri[:3])
                        u = [pb[i] - pa[i] for i in range(3)]
                        w = [pc[i] - pa[i] for i in range(3)]
                        nrm = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]
                        ln = math.sqrt(sum(x * x for x in nrm)) or 1.0
                        q = mesh["nodes"][inside.get(tuple(sorted(tri[:3])), tri[0])]
                        if sum(nrm[i] * (q[i] - pa[i]) for i in range(3)) > 0:
                            nrm = [-x for x in nrm]  # point out of the solid
                        f = [-ld.pressure / 1e6 * a * x / ln for x in nrm]  # MPa * mm^2 = N, pushing inward
                    else:
                        f = [ld.force[d] * a / total for d in range(3)]
                    for n in tri[3:]:
                        for dof in range(3):
                            cloads[(n, dof + 1)] = cloads.get((n, dof + 1), 0.0) + f[dof] / 3
            tnodes: dict = {}
            for tb in temperatures or []:
                surf = _select(part, mesh, tb.on)
                if not surf:
                    raise FeaError("FEA_SELECTION_INVALID", f"temperature on '{tb.on}' matched no face of the part")
                for n in {n for s in surf for tri in mesh["faces"][s]["tris"] for n in tri}:
                    tnodes[n] = tb.value - 273.15
            used = sorted({n for t in mesh["tets"] for n in t})
            ids = {n: i + 1 for i, n in enumerate(used)}
            mat_t = (mat.stiffness.n / 1e6, mat.poisson.n, mat.density.n * 1e-12)
            job = tmpd / f"level{k}"
            job.mkdir()
            thermal = ((mat.conductivity, mat.expansion or 0.0, reference - 273.15) if kind == "thermal" else None)
            step = {"static": "static", "thermal": "thermal"}.get(kind, f"f:{modes}")
            watts = sum(ld.heat for ld in loads if ld.heat is not None)
            volume = sum(_tet_volume(*(mesh["nodes"][n] for n in t[:4])) for t in mesh["tets"]) if watts else 1.0
            dat = _solve(job, lambda solver: _write_inp(
                job / "job.inp", mesh, ids, fixed, cloads, mat_t, step, tnodes, thermal,
                [ld.spin for ld in loads if ld.spin is not None], watts * 1000 / volume,
                [ld.gravity for ld in loads if ld.gravity is not None], solver), step, _solver_for(len(used), step))
            if kind == "thermal":
                temps: list = []
                udict, evm, tdict = {}, {}, {}
                disp, vm, el = _parse_static(dat, len(mesh["tets"]), temps, udict, evm, tdict)
                field_data = (part, mesh, ids, udict, evm, tdict)
                if not temps:
                    raise FeaError("FEA_SOLVER_FAILED", "CalculiX reported no temperatures")
                extra = {"tmax": max(temps), "tmin": min(temps)}
                if fixed:
                    extra.update(stress=vm, disp=disp)
                    if el:
                        corners = [mesh["nodes"][n] for n in mesh["tets"][el - 1][:4]]
                        location = tuple(sum(c[i] for c in corners) / 4 for i in range(3))
                result_levels.append(Level(h, len(used), len(mesh["tets"]), vm if fixed else extra["tmax"], extra))
            elif kind == "static":
                udict, evm = {}, {}
                disp, vm, el = _parse_static(dat, len(mesh["tets"]), None, udict, evm)
                field_data = (part, mesh, ids, udict, evm, {})
                if el:
                    corners = [mesh["nodes"][n] for n in mesh["tets"][el - 1][:4]]
                    location = tuple(sum(c[i] for c in corners) / 4 for i in range(3))
                result_levels.append(Level(h, len(used), len(mesh["tets"]), vm, {"stress": vm, "disp": disp}))
            else:
                freqs = _parse_modal(dat)
                if not freqs:
                    raise FeaError("FEA_SOLVER_FAILED", "CalculiX reported no frequencies")
                result_levels.append(Level(h, len(used), len(mesh["tets"]), freqs[0], {"freqs": freqs[:modes]}))
            if not _more(result_levels, k, levels, converge, tolerance):
                break
    notes = []
    extrapolated, singular, at_support = None, False, False
    if len(result_levels) >= 2:
        a, b = result_levels[-2], result_levels[-1]
        change = abs(b.value - a.value) / max(abs(b.value), 1e-300)
        converged = change < tolerance
        if kind in ("static", "thermal") and "disp" in b.extra:
            dchange = abs(b.extra["disp"] - a.extra["disp"]) / max(b.extra["disp"], 1e-300)
            if not converged and dchange < tolerance:
                notes.append(f"displacement converged but peak stress changed {change:.0%} on refinement: likely a "
                             "stress singularity (sharp corner or point support) at the reported location")
            elif not converged:
                notes.append(f"peak stress changed {change:.0%} on the last refinement")
    else:
        converged = False
        notes.append("one mesh only: convergence was not studied")
    if len(result_levels) >= 3:
        f1, f2, f3 = (lv.value for lv in result_levels[-3:])
        d1, d2 = f2 - f1, f3 - f2
        last, prev = result_levels[-1], result_levels[-2]
        if d1 != 0 and d2 != 0 and d2 / d1 > 0:
            ratio = d2 / d1
            if ratio < 1:  # each refinement moves it by a steady, shrinking fraction: the rest of the series
                extrapolated = f3 + d2 * ratio / (1 - ratio)
                order = -math.log(ratio) / math.log(refine)
                gap = abs(extrapolated - f3) / max(abs(extrapolated), 1e-300)
                notes.append(f"heading for {extrapolated:.4g} (converging at order {order:.2g}; the finest mesh is "
                             f"{gap:.1%} from it)")
                if not converged and gap < tolerance:
                    converged = True
                    notes.append("converged by extrapolation")
            elif kind in ("static", "thermal") and "disp" in last.extra and "stress" in last.extra:
                dchange = abs(last.extra["disp"] - prev.extra["disp"]) / max(last.extra["disp"], 1e-300)
                if dchange < tolerance:
                    singular = True
                    at = f" at ({', '.join(f'{c:.3g}' for c in location)}) mm" if location else ""
                    # at a support's edge the singularity is the ideal, perfectly rigid support's, not the part's
                    near = min((math.dist(location, mesh["nodes"][n]) for n in fixed), default=math.inf) \
                        if location else math.inf
                    at_support = near < 2 * last.size
                    grew = f"each refinement raised it by as much as the last or more ({d1:.3g}, then {d2:.3g} MPa)"
                    if at_support:
                        notes.append(f"the peak stress{at} is at the edge of a support, where a perfectly rigid "
                                     f"support makes it singular ({grew}), as no real fixture does: judge the stress "
                                     "away from the support")
                    else:
                        notes.append(f"the peak stress is singular{at}: {grew} while the displacement settled, so the "
                                     "model has no finite peak there (a sharp corner or a point load): round the "
                                     "corner")
    out = StudyVal(kind, revision(part), mat.name, result_levels, converged, tolerance,
                   mat.strength.n if mat.strength is not None else None, location, versions(), notes,
                   mat.ultimate, mat.fatigue, field_data if kind in ("static", "thermal") else None,
                   extrapolated, singular, at_support)
    _CACHE[key] = out
    return out


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "force": (("on", "text_literal", True), ("force", "any", True)),
    "moment": (("on", "text_literal", True), ("moment", "any", True)),
    "gravity": (("accel", "any", True),),
    "map": (("assembly", "assembly", True), ("parts", "textlist", True), ("studies", "any", True)),
    "pressure": (("on", "text_literal", True), ("pressure", "pressure", True)),
    "temperature": (("on", "text_literal", True), ("value", "any", True)),
    "thermal": (("part", "part", True), ("temperatures", "any", True), ("supports", "textlist", False),
                ("loads", "any", False), ("reference", "any", False), ("mesh", "length", True),
                ("levels", "count", False), ("refine", "scalar", False), ("tolerance", "scalar", False)),
    "point_force": (("at", "any", True), ("force", "any", True)),
    "topology": (("width", "length", True), ("height", "length", True), ("thickness", "length", True),
                 ("material", "material", True), ("supports", "textlist", True), ("loads", "any", True),
                 ("volume_fraction", "scalar", True), ("resolution", "length", True), ("iterations", "count", False),
                 ("penalty", "scalar", False), ("filter", "length", False)),
    "fatigue": (("alternating", "any", True), ("mean", "any", False), ("min_safety", "scalar", True),
                ("criterion", "text_literal", False), ("factor", "scalar", False)),
    "static": (("part", "part", True), ("supports", "textlist", True), ("loads", "any", True),
               ("mesh", "length", True), ("levels", "count", False), ("refine", "scalar", False),
               ("tolerance", "scalar", False), ("converge", "count", False)),
    "modal": (("part", "part", True), ("supports", "textlist", True), ("modes", "count", False),
              ("mesh", "length", True), ("levels", "count", False), ("refine", "scalar", False),
              ("tolerance", "scalar", False), ("converge", "count", False)),
    "check": (("study", "any", True), ("min_safety", "scalar", True)),
    "displacement": (("study", "any", True), ("on", "text_literal", True)),
    "heat": (("power", "any", True),),
    "torsion": (("study", "any", True), ("left", "text_literal", True), ("right", "text_literal", True),
                ("force", "force", True)),
    "spin": (("rpm", "angvel", True), ("axis", "any", False), ("center", "any", False)),
    "creep": (("study", "any", True), ("temperature", "any", True), ("hours", "time", True),
              ("alloy", "text_literal", False), ("min_factor", "scalar", False)),
    "creep_life": (("stress", "pressure", True), ("temperature", "any", True), ("alloy", "text_literal", True)),
    "lcf": (("study", "any", True), ("cycles", "scalar", True), ("alloy", "text_literal", False),
            ("min_factor", "scalar", False)),
}


def _hot_types(ck, fn: str, bound: dict) -> T.Type | None:
    from . import hot

    if fn == "spin":
        for k, eg in (("axis", "[0, 0, 1]"), ("center", "[0 mm, 0 mm, 0 mm]")):
            if k in bound:
                t = bound[k][1]
                want = units.DIMLESS if k == "axis" else units.dim(L=1)
                if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == want):
                    ck.diags.error("TYPE_MISMATCH", f"'{k}' is three values, e.g. {eg}", bound[k][0].span)
                    return T.ERROR
        return T.OpaqueType("FeaLoad")
    t = bound["temperature"][1] if "temperature" in bound else None
    if t is not None and not (isinstance(t, T.QType) and t.dim == units.dim(Th=1) and t.kind != units.TEMP_DIFF):
        ck.diags.error("TYPE_MISMATCH", "temperature is the metal temperature, e.g. 650 degC",
                       bound["temperature"][0].span)
        return T.ERROR
    if "alloy" in bound and bound["alloy"][0].value.value not in hot.ALLOYS:
        ck.diags.error("TYPE_MISMATCH", f"alloy is one of: {', '.join(hot.ALLOYS)}", bound["alloy"][0].span)
        return T.ERROR
    if fn == "creep_life":
        return T.QType(units.dim(T=1))
    st = bound["study"][1]
    if not (isinstance(st, T.OpaqueType) and st.kind in ("FeaStatic", "FeaThermal")):
        ck.diags.error("TYPE_MISMATCH", f"fea.{fn} takes a static study, found {st}", bound["study"][0].span)
        return T.ERROR
    return T.OpaqueType("TestResult")


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("spin", "creep", "creep_life", "lcf"):
        return _hot_types(ck, fn, bound)
    if fn == "heat":
        if getattr(bound["power"][1], "dim", None) != units.dim(M=1, L=2, T=-3):
            ck.diags.error("TYPE_MISMATCH", "power is like 50 W", bound["power"][0].span)
            return T.ERROR
        return T.OpaqueType("FeaLoad")
    if fn in ("displacement", "torsion"):
        st = bound["study"][1]
        if not (isinstance(st, T.OpaqueType) and st.kind == "FeaStatic"):
            ck.diags.error("TYPE_MISMATCH", f"fea.{fn} takes a static study, found {st}", bound["study"][0].span)
            return T.ERROR
        if fn == "displacement":
            return T.ArrayType(T.QType(units.dim(L=1)))
        return T.QType(units.dim(M=1, L=2, T=-2))
    if fn == "force":
        t = bound["force"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == FORCE):
            ck.diags.error("TYPE_MISMATCH", "force is a vector of three forces, e.g. [0 N, 0 N, -500 N]",
                           bound["force"][0].span)
            return T.ERROR
        return T.OpaqueType("FeaLoad")
    if fn == "pressure":
        return T.OpaqueType("FeaLoad")
    if fn in ("moment", "gravity"):
        k = "moment" if fn == "moment" else "accel"
        want = units.dim(M=1, L=2, T=-2) if fn == "moment" else units.dim(L=1, T=-2)
        eg = "[0 [N*m], 0 [N*m], -1.5 [N*m]]" if fn == "moment" else "[0 [m/s^2], -9.81 [m/s^2], 0 [m/s^2]]"
        t = bound[k][1]
        items = getattr(bound[k][0].value, "items", None)
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == want) \
                or (items is not None and len(items) != 3):
            ck.diags.error("TYPE_MISMATCH", f"'{k}' is a vector of three, in the part's own axes, e.g. {eg}",
                           bound[k][0].span)
            return T.ERROR
        return T.OpaqueType("FeaLoad")
    if fn == "map":
        t = bound["studies"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "FeaStatic"):
            ck.diags.error("TYPE_MISMATCH", "studies must be a list of fea.static(...) studies, one per part",
                           bound["studies"][0].span)
            return T.ERROR
        names = getattr(bound["parts"][0].value, "items", None)
        studies = getattr(bound["studies"][0].value, "items", None)
        if names is not None and studies is not None and len(names) != len(studies):
            ck.diags.error("TYPE_MISMATCH", f"{len(names)} parts but {len(studies)} studies: give one study per part, "
                           "in the same order", bound["studies"][0].span)
            return T.ERROR
        at = bound["assembly"][1]
        for item in names or []:
            v = getattr(item, "value", None)
            if isinstance(v, str) and isinstance(at, T.AssemblyType) and at.ids and v not in at.ids:
                ck.diags.error("FEA_SELECTION_INVALID", f"the assembly has no instance '{v}'", item.span)
                return T.ERROR
        return T.OpaqueType("FeaMap")
    if fn == "point_force":
        for k, d, eg in (("at", units.dim(L=1), "[120 mm, 20 mm]"), ("force", FORCE, "[0 N, -500 N]")):
            t = bound[k][1]
            items = getattr(bound[k][0].value, "items", None)
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == d) \
                    or (items is not None and len(items) != 2):
                ck.diags.error("TYPE_MISMATCH", f"'{k}' is two values in the plane, e.g. {eg}", bound[k][0].span)
                return T.ERROR
        return T.OpaqueType("PointForce")
    if fn == "topology":
        from .topopt import EDGES
        t = bound["loads"][1]
        if not (isinstance(t, T.ArrayType) and getattr(t.elem, "kind", "") == "PointForce"):
            ck.diags.error("TYPE_MISMATCH", "loads must be a list of fea.point_force(...)", bound["loads"][0].span)
            return T.ERROR
        for item in getattr(bound["supports"][0].value, "items", []):
            if getattr(item, "value", None) not in EDGES:
                ck.diags.error("FEA_SELECTION_INVALID", f"topology supports are edges: {', '.join(EDGES)}", item.span)
                return T.ERROR
        return T.OpaqueType("Topology")
    if fn == "temperature" or (fn == "thermal" and "reference" in bound):
        k = "value" if fn == "temperature" else "reference"
        t = bound[k][1]
        if not (isinstance(t, T.QType) and t.dim == units.dim(Th=1)):
            ck.diags.error("TYPE_MISMATCH", f"'{k}' is a temperature, e.g. 200 degC", bound[k][0].span)
            return T.ERROR
        if fn == "temperature":
            return T.OpaqueType("FeaTemperature")
    if fn == "fatigue":
        for k in ("alternating", "mean"):
            if k in bound and not (isinstance(bound[k][1], T.OpaqueType) and bound[k][1].kind in ("FeaStatic", "FeaThermal")):
                ck.diags.error("TYPE_MISMATCH", f"'{k}' is a static study (the load case's amplitude or mean)",
                               bound[k][0].span)
                return T.ERROR
        if "criterion" in bound and bound["criterion"][0].value.value not in ("goodman", "gerber"):
            ck.diags.error("TYPE_MISMATCH", 'criterion is "goodman" (conservative) or "gerber"',
                           bound["criterion"][0].span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "thermal":
        t = bound["temperatures"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "FeaTemperature"):
            ck.diags.error("TYPE_MISMATCH", "temperatures must be a list of fea.temperature(...)",
                           bound["temperatures"][0].span)
            return T.ERROR
        if "loads" in bound and not (isinstance(bound["loads"][1], T.ArrayType)
                                     and getattr(bound["loads"][1].elem, "kind", "") == "FeaLoad"):
            ck.diags.error("TYPE_MISMATCH", "loads must be a list of fea.force(...) or fea.pressure(...)",
                           bound["loads"][0].span)
            return T.ERROR
        return T.OpaqueType("FeaThermal")
    if fn in ("static", "modal"):
        pt: T.PartType = bound["part"][1]  # type: ignore[assignment]
        names = list(bound["supports"][0].value.items) if hasattr(bound["supports"][0].value, "items") else []
        if hasattr(bound["supports"][0].value, "items") and not names:
            ck.diags.error("FEA_UNDERCONSTRAINED", "a structural study needs at least one support, or the part is "
                           "free to fly away", bound["supports"][0].span, help='e.g. supports: ["bottom"]')
            return T.ERROR
        for item in names:
            v = getattr(item, "value", None)
            if isinstance(v, str) and not selector_ok(v, pt.features):
                ck.diags.error("FEA_SELECTION_INVALID", f"the part has no feature or face '{v}'", item.span,
                               help=f"features: {', '.join(sorted(pt.features)) or 'none'}; faces: "
                                    f"{', '.join(EXTREMES)}; or the faces near an end, e.g. \"+x 15 mm\"")
                return T.ERROR
        if fn == "static":
            t = bound["loads"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "FeaLoad"):
                ck.diags.error("TYPE_MISMATCH", "loads must be a list of fea.force(...)", bound["loads"][0].span)
                return T.ERROR
            items = getattr(bound["loads"][0].value, "items", [])
            for item in items:
                on = next((a.value.value for a in getattr(item, "args", []) if a.name == "on"), None)
                if isinstance(on, str) and not selector_ok(on, pt.features):
                    ck.diags.error("FEA_SELECTION_INVALID", f"the part has no feature or face '{on}'", item.span,
                                   help=f"features: {', '.join(sorted(pt.features)) or 'none'}")
                    return T.ERROR
            return T.OpaqueType("FeaStatic")
        return T.OpaqueType("FeaModal")
    st = bound["study"][1]
    if not (isinstance(st, T.OpaqueType) and st.kind in ("FeaStatic", "FeaThermal")):
        ck.diags.error("TYPE_MISMATCH", f"fea.check takes a static study, found {st}", bound["study"][0].span)
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn in ("spin", "creep", "creep_life", "lcf"):
            return _hot_call(fn, a, e)
        if fn in ("displacement", "torsion"):
            return _field_call(fn, a)
        if fn == "heat":
            return LoadVal("", heat=a["power"].n)
        if fn == "force":
            return LoadVal(a["on"], tuple(f.n for f in a["force"]))
        if fn == "pressure":
            return LoadVal(a["on"], pressure=a["pressure"].n)
        if fn == "moment":
            return LoadVal(a["on"], moment=tuple(m.n for m in a["moment"]))
        if fn == "gravity":
            return LoadVal("", gravity=tuple(g.n for g in a["accel"]))
        if fn == "map":
            return make_map(a["assembly"], list(a["parts"]), list(a["studies"]))
        if fn == "point_force":
            from .topopt import PointForceVal
            return PointForceVal(tuple(v.n * 1000 for v in a["at"]), tuple(v.n for v in a["force"]))
        if fn == "topology":
            from . import topopt
            mat = a["material"]
            if mat.stiffness is None or mat.poisson is None:
                raise FeaError("FEA_MATERIAL_INCOMPLETE", f"material '{mat.name}' needs stiffness and poisson")
            vf = a["volume_fraction"].n
            if not 0 < vf <= 1:
                raise FeaError("FEA_SOLVER_FAILED", "volume_fraction is the share of the area to keep, in (0, 1]")
            try:
                return topopt.optimize(a["width"].n * 1000, a["height"].n * 1000, a["thickness"].n * 1000,
                                       mat.stiffness.n / 1e6, mat.poisson.n, list(a["supports"]), list(a["loads"]), vf,
                                       a["resolution"].n * 1000, int(a["iterations"].n) if "iterations" in a else 80,
                                       a["penalty"].n if "penalty" in a else 3.0,
                                       a["filter"].n * 1000 if "filter" in a else 1.5 * a["resolution"].n * 1000)
            except topopt.TopoError as err:
                raise FeaError(err.code, str(err)) from None
        if fn == "temperature":
            return TempVal(a["on"], a["value"].n)
        if fn == "thermal":
            levels = int(a["levels"].n) if "levels" in a else 3
            refine = a["refine"].n if "refine" in a else 1.5
            tol = a["tolerance"].n if "tolerance" in a else 0.05
            return study("thermal", a["part"], list(a.get("supports", [])), list(a.get("loads", [])),
                         a["mesh"].n * 1000, levels, refine, tol, temperatures=list(a["temperatures"]),
                         reference=a["reference"].n if "reference" in a else 293.15)
        if fn == "fatigue":
            return fatigue_check(a["alternating"], a.get("mean"), a["min_safety"].n, a.get("criterion", "goodman"),
                                 a["factor"].n if "factor" in a else None)
        if fn in ("static", "modal"):
            levels = int(a["levels"].n) if "levels" in a else 3
            refine = a["refine"].n if "refine" in a else 1.5
            tol = a["tolerance"].n if "tolerance" in a else 0.05
            size = a["mesh"].n * 1000
            if levels < 1 or refine <= 1 or not 0 < tol < 1 or size <= 0:
                raise FeaError("FEA_SOLVER_FAILED", "need levels >= 1, refine > 1, 0 < tolerance < 1 and a positive "
                               "mesh size")
            loads = list(a["loads"]) if fn == "static" else []
            modes = int(a["modes"].n) if "modes" in a else 3
            converge = int(a["converge"].n) if "converge" in a else 0
            if converge and converge < max(levels, 3):
                raise FeaError("FEA_SOLVER_FAILED", f"converge: {converge} allows fewer meshes than it needs: at least "
                               f"{max(levels, 3)} (levels, and three for an extrapolation)")
            return study(fn, a["part"], list(a["supports"]), loads, size, levels, refine, tol, modes,
                         converge=converge)
        from .std_test import TestVal

        s: StudyVal = a["study"]
        need = a["min_safety"].n
        if "stress" not in s.fine.extra:
            return TestVal("unknown", "this study has no supports, so it computed temperatures but no stress")
        sf = s.safety()
        if sf is None:
            return TestVal("unknown", "the material has no yield strength, so no safety factor")
        if s.singular and not s.at_support:
            return TestVal("fail", f"no safety factor exists: {'; '.join(s.notes)}")
        if not s.converged:
            return TestVal("unknown", f"safety factor {sf:.3g} on a mesh that has not converged: " + "; ".join(s.notes))
        if sf >= need:
            return TestVal("pass", f"safety factor {sf:.3g} >= {need:g} (converged; {s.fine.extra['stress']:.4g} MPa)")
        return TestVal("fail", f"safety factor {_apart(sf, need)} < {need:g}: max von Mises {s.fine.extra['stress']:.4g} MPa")
    except FeaError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


def fatigue_check(alt: StudyVal, mean, need: float, criterion: str, factor):
    """High-cycle fatigue against a mean-stress criterion, on converged studies only."""
    from .std_test import TestVal

    for st in (alt, mean):
        if st is not None and not st.converged:
            return TestVal("unknown", f"a load case has not converged: {'; '.join(st.notes)}")
    if alt.fatigue is None or alt.ultimate is None:
        return TestVal("unknown", f"material {alt.material} has no fatigue strength and ultimate strength")
    se = alt.fatigue * (factor if factor is not None else 1.0)
    su = alt.ultimate
    sa = alt.max_stress()
    sm = mean.max_stress() if mean is not None else 0.0
    if sa <= 0:
        return TestVal("pass", "no alternating stress")
    if criterion == "gerber" and sm > 0:
        r = 2 * sm * se / (su * sa)
        n = 0.5 * (su / sm) ** 2 * (sa / se) * (-1 + math.sqrt(1 + r * r))
    else:
        n = 1 / (sa / se + sm / su)
    note = (f"{criterion}: alternating {sa / 1e6:.4g} MPa, mean {sm / 1e6:.4g} MPa, fatigue strength "
            f"{se / 1e6:.4g} MPa, ultimate {su / 1e6:.4g} MPa; von Mises used for amplitude and mean; "
            + ("no surface, size or reliability factors (give factor:)" if factor is None else
               f"Marin factor {factor:g} applied"))
    if n >= need:
        return TestVal("pass", f"fatigue safety factor {n:.3g} >= {need:g} ({note})")
    return TestVal("fail", f"fatigue safety factor {_apart(n, need)} < {need:g} ({note})")


def _alloy(a: dict, s: "StudyVal | None"):
    """The alloy data named by `alloy:` or by the study's material."""
    from . import hot

    name = a.get("alloy") or (s.material if s is not None else None)
    from .std_material import TABLE
    name = next((k for k, row in TABLE.items() if row[4] == name), name)  # studies record the description
    if name not in hot.ALLOYS:
        raise FeaError("FEA_MATERIAL_INCOMPLETE", f"no creep and fatigue data for material '{name}'",
                       help=f"name the alloy: alloy: one of {', '.join(hot.ALLOYS)}")
    return name, hot.ALLOYS[name]


def _hot_call(fn: str, a: dict, e):
    from . import hot
    from .evaluator import Q
    from .std_test import TestVal

    if fn == "spin":
        w = a["rpm"].n
        ax = tuple(v.n for v in a["axis"]) if "axis" in a else (0.0, 0.0, 1.0)
        n = math.sqrt(sum(x * x for x in ax))
        if w <= 0 or n == 0:
            raise FeaError("FEA_SOLVER_FAILED", "spin needs a positive speed and a non-zero axis")
        c = tuple(v.n * 1000 for v in a["center"]) if "center" in a else (0.0, 0.0, 0.0)
        return LoadVal("", spin=(w, c, tuple(x / n for x in ax)))
    if fn == "creep_life":
        name, (curve, _, tmax, _) = _alloy(a, None)
        hours = hot.rupture_hours(curve, a["stress"].n / 1e6, a["temperature"].n)
        return Q(hours * 3600, units.dim(T=1), None, units.parse("h"))
    s: StudyVal = a["study"]
    if "stress" not in s.fine.extra:
        return TestVal("unknown", "this study has no supports, so it computed temperatures but no stress")
    name, (curve, ra, tmax, desc) = _alloy(a, s)
    need = a["min_factor"].n if "min_factor" in a else 1.0
    sig = s.max_stress()
    conv = "" if s.converged else "; the mesh has not converged, so the peak stress is not settled"
    if fn == "creep":
        temp = a["temperature"].n
        want = a["hours"].n / 3600
        life = hot.rupture_hours(curve, sig / 1e6, temp)
        notes = [f"metal temperature {temp:.4g} K is above {tmax:.4g} K, the usual limit for {desc}"] if temp > tmax else []
        msg = (f"creep rupture after about {life:.4g} h at {sig / 1e6:.4g} MPa and {temp:.4g} K (Larson-Miller, "
               f"C = 20; {hot.SOURCE}); needed {want:.4g} h x {need:g}" + "".join("; " + n for n in notes))
    else:
        mat_e, ult = None, s.ultimate
        from .std_material import TABLE
        if name in TABLE:
            mat_e = TABLE[name][2] * 1e9
        if mat_e is None or ult is None:
            raise FeaError("FEA_MATERIAL_INCOMPLETE", f"low-cycle fatigue needs the stiffness and ultimate strength of "
                           f"'{s.material}'")
        life = hot.lcf_cycles(sig / mat_e, ult, mat_e, ra)
        want = a["cycles"].n
        notes = [f"the peak stress {sig / 1e6:.4g} MPa is above yield: local plasticity, which this elastic "
                 "estimate does not model"] if s.yield_strength and sig > s.yield_strength else []
        msg = (f"about {life:.4g} start-stop cycles to crack initiation at a strain range of {sig / mat_e:.4g} "
               f"(Manson universal slopes, reduction in area {ra:g}); needed {want:.4g} x {need:g}"
               + "".join("; " + n for n in notes))
    if not s.converged:
        return TestVal("unknown", msg + conv)
    return TestVal("pass" if life >= want * need else "fail", msg)


def face_motion(s: "StudyVal", selector: str) -> tuple[tuple, tuple]:
    """(mean displacement mm, centroid mm) over the nodes of the faces a selector names, on the finest mesh."""
    if s.field_data is None:
        raise FeaError("FEA_SOLVER_FAILED", "this study kept no displacement field")
    part, mesh, ids, udict = s.field_data[:4]
    surf = _select(part, mesh, selector)
    if not surf:
        raise FeaError("FEA_SELECTION_INVALID", f"'{selector}' matched no face of the part")
    nodes = sorted({n for f in surf for tri in mesh["faces"][f]["tris"] for n in tri})
    us = [udict[ids[n]] for n in nodes if n in ids and ids[n] in udict]
    if not us:
        raise FeaError("FEA_SOLVER_FAILED", f"no displacements were reported on '{selector}'")
    mean = tuple(sum(u[i] for u in us) / len(us) for i in range(3))
    centre = tuple(sum(mesh["nodes"][n][i] for n in nodes) / len(nodes) for i in range(3))
    return mean, centre


def _field_call(fn: str, a: dict):
    from .evaluator import Q

    s: StudyVal = a["study"]
    if fn == "displacement":
        mean, _ = face_motion(s, a["on"])
        return [Q(u / 1000, units.dim(L=1), None, units.parse("mm")) for u in mean]
    (ul, cl), (ur, cr) = face_motion(s, a["left"]), face_motion(s, a["right"])
    arm = math.dist(cl, cr) / 1000  # m between the two loaded faces
    if arm <= 0:
        raise FeaError("FEA_SELECTION_INVALID", "the left and right faces are in the same place")
    # the couple's twist: the two faces' relative motion along the force (vertical, z), over their spacing
    twist = (ul[2] - ur[2]) / 1000 / arm
    if abs(twist) < 1e-15:
        raise FeaError("FEA_SOLVER_FAILED", "the faces did not move apart: no twist to measure")
    torque = a["force"].n * arm
    return Q(abs(torque / twist), units.dim(M=1, L=2, T=-2), None, units.parse("N*m"))
