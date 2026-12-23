"""std.cfd: steady incompressible flow around CAD parts through OpenFOAM (roadmap item 91; spec 14.5).

    @test module aero {
        import std.cfd as cfd;
        export const body = cfd.external(part: parts.shell, speed: 20 [m/s], fluid: "air", mesh: 4 mm);
        export const drag = body.drag;          // N, along +x (the flow direction)
        export const cd = body.cd;              // against `area` (default: the part's frontal area)
    }

The flow comes from -x and moves along +x; lift is along +z. Orient the part in CAD accordingly. Da Ponte writes
the case (the part tessellated to metres, a free-stream box sized from the part, snappyHexMesh refinement on the
surface and in a wake box, k-omega SST with wall functions), runs OpenFOAM (inside WSL on Windows), and reads the
forces, coefficients, y+ and residuals back. A result is converged when the coefficient no longer drifts over the
last fifth of the iterations and, with two or more meshes, changes by less than `tolerance` on refinement.
Reports state y+ so the wall-function assumption can be judged; RANS on separated flow is an engineering
estimate, and the report says so.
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

FORCE = units.dim(M=1, L=1, T=-2)
FLUIDS = {"air": (1.204, 1.516e-5), "water": (998.2, 1.004e-6)}  # density kg/m^3, kinematic viscosity m^2/s, 20 degC

T.OPAQUE_MEMBERS["CfdExternal"] = {"drag": T.QType(FORCE), "lift": T.QType(FORCE), "cd": T.SCALAR, "cl": T.SCALAR,
                                   "area": T.QType(units.dim(L=2)), "converged": T.BOOL, "report": T.TEXT,
                                   "reynolds": T.SCALAR}


class CfdError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


# ------------------------------------------------------------------ tools

_FOAM: list = []


def _find_foam() -> tuple[list, str] | None:
    """(command prefix to run a bash line, path of OpenFOAM's bashrc) or None."""
    probe = "ls -d /opt/openfoam*/etc/bashrc 2>/dev/null | sort -V | tail -1"
    if sys.platform == "win32":
        if not shutil.which("wsl"):
            return None
        try:
            r = subprocess.run(["wsl", "--", "bash", "-c", probe], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        # wsl with no Linux installed says so on stdout (in UTF-16) and fails: that is not a path
        rc = r.stdout.strip()
        return (["wsl", "--", "bash", "-c"], rc) if r.returncode == 0 and rc.endswith("/etc/bashrc") else None
    r = subprocess.run(["bash", "-c", probe], capture_output=True, text=True)
    rc = r.stdout.strip()
    return (["bash", "-c"], rc) if r.returncode == 0 and rc.endswith("/etc/bashrc") else None


def foam():
    if not _FOAM:
        _FOAM.append(_find_foam())
    return _FOAM[0]


def available() -> tuple[bool, str]:
    from . import std_cad

    if not std_cad.available():
        return False, "CadQuery is not installed (pip install cadquery)"
    if foam() is None:
        return False, "OpenFOAM was not found (openfoam.org packages; on Windows install them inside WSL)"
    return True, ""


def _wsl_path(p: Path) -> str:
    if sys.platform != "win32":
        return str(p)
    s = str(p.resolve()).replace("\\", "/")
    return f"/mnt/{s[0].lower()}{s[2:]}"


# ------------------------------------------------------------------ geometry


def _tessellate(part, tol_mm: float):
    verts, tris = part.shape.val().tessellate(tol_mm, 0.2)
    return [(v.x / 1000, v.y / 1000, v.z / 1000) for v in verts], [tuple(t) for t in tris]


def _write_stl(path: Path, verts, tris) -> None:
    out = ["solid body"]
    for a, b, c in tris:
        p, q, r = verts[a], verts[b], verts[c]
        u = [q[i] - p[i] for i in range(3)]
        w = [r[i] - p[i] for i in range(3)]
        n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]
        ln = math.sqrt(sum(x * x for x in n)) or 1.0
        out.append(f"facet normal {n[0] / ln:.6e} {n[1] / ln:.6e} {n[2] / ln:.6e}")
        out.append("outer loop")
        out += [f"vertex {v[0]:.9e} {v[1]:.9e} {v[2]:.9e}" for v in (p, q, r)]
        out += ["endloop", "endfacet"]
    out.append("endsolid body")
    path.write_text("\n".join(out) + "\n", encoding="ascii")


def frontal_area(verts, tris, n: int = 600) -> float:
    """Area of the part's silhouette seen along x (m^2), by rasterizing the projected triangles."""
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    y0, y1, z0, z1 = min(ys), max(ys), min(zs), max(zs)
    if y1 <= y0 or z1 <= z0:
        return 0.0
    dy, dz = (y1 - y0) / n, (z1 - z0) / n
    hit = bytearray(n * n)
    for a, b, c in tris:
        pa, pb, pc = ((verts[k][1], verts[k][2]) for k in (a, b, c))
        det = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pc[0] - pa[0]) * (pb[1] - pa[1])
        if abs(det) < 1e-30:
            continue
        i0 = max(0, int((min(pa[0], pb[0], pc[0]) - y0) / dy))
        i1 = min(n - 1, int((max(pa[0], pb[0], pc[0]) - y0) / dy))
        j0 = max(0, int((min(pa[1], pb[1], pc[1]) - z0) / dz))
        j1 = min(n - 1, int((max(pa[1], pb[1], pc[1]) - z0) / dz))
        for i in range(i0, i1 + 1):
            y = y0 + (i + 0.5) * dy
            for j in range(j0, j1 + 1):
                if hit[i * n + j]:
                    continue
                z = z0 + (j + 0.5) * dz
                l1 = ((pb[0] - y) * (pc[1] - z) - (pc[0] - y) * (pb[1] - z)) / det
                l2 = ((pc[0] - y) * (pa[1] - z) - (pa[0] - y) * (pc[1] - z)) / det
                if l1 >= -1e-12 and l2 >= -1e-12 and l1 + l2 <= 1 + 1e-12:
                    hit[i * n + j] = 1
    return sum(hit) * dy * dz


# ------------------------------------------------------------------ the case

HEADER = """FoamFile
{{
    format      ascii;
    class       {cls};
    object      {obj};
}}
"""


def _dict(cls: str, obj: str, body: str) -> str:
    return HEADER.format(cls=cls, obj=obj) + body


def _case(root: Path, bbox, cell: float, speed: float, nu: float, rho: float, area: float, iterations: int,
          procs: int) -> int:
    """Write the case; returns the number of processes to use (fewer for small meshes)."""
    (xmin, ymin, zmin), (xmax, ymax, zmax) = bbox
    size = max(xmax - xmin, ymax - ymin, zmax - zmin)
    lo = (xmin - 3 * size, ymin - 3 * size, zmin - 3 * size)
    hi = (xmax + 8 * size, ymax + 3 * size, zmax + 3 * size)
    bg = cell * 8  # surface level 3 -> `cell` at the part
    n = [max(4, round((hi[i] - lo[i]) / bg)) for i in range(3)]
    procs = max(1, min(procs, (n[0] * n[1] * n[2]) // 400))  # every process needs a share of the background mesh
    for d in ("0", "constant/geometry", "system"):
        (root / d).mkdir(parents=True, exist_ok=True)
    v = [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]),
         (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]), (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])]
    (root / "system/blockMeshDict").write_text(_dict("dictionary", "blockMeshDict", f"""
vertices ( {' '.join(f'({a:.9g} {b:.9g} {c:.9g})' for a, b, c in v)} );
blocks ( hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1) );
boundary
(
    inlet {{ type patch; faces ((0 4 7 3)); }}
    outlet {{ type patch; faces ((2 6 5 1)); }}
    sides {{ type patch; faces ((3 7 6 2) (1 5 4 0) (0 3 2 1) (4 5 6 7)); }}
);
"""))
    wake_lo = (xmin - 0.5 * size, ymin - 0.6 * size, zmin - 0.6 * size)
    wake_hi = (xmax + 3 * size, ymax + 0.6 * size, zmax + 0.6 * size)
    (root / "system/surfaceFeaturesDict").write_text(_dict("dictionary", "surfaceFeaturesDict", """
surfaces ("body.stl");
includedAngle 150;
subsetFeatures { nonManifoldEdges no; openEdges yes; }
"""))
    inside = (lo[0] + 0.37 * bg, lo[1] + 0.41 * bg, lo[2] + 0.43 * bg)
    (root / "system/snappyHexMeshDict").write_text(_dict("dictionary", "snappyHexMeshDict", f"""
castellatedMesh true;
snap true;
addLayers false;
geometry
{{
    body {{ type triSurface; file "body.stl"; }}
    wake {{ type box; min ({wake_lo[0]:.9g} {wake_lo[1]:.9g} {wake_lo[2]:.9g}); max ({wake_hi[0]:.9g} {wake_hi[1]:.9g} {wake_hi[2]:.9g}); }}
}};
castellatedMeshControls
{{
    maxLocalCells 2000000; maxGlobalCells 8000000; minRefinementCells 10; maxLoadUnbalance 0.10;
    nCellsBetweenLevels 3;
    features ( {{ file "body.eMesh"; level 3; }} );
    refinementSurfaces {{ body {{ level (3 3); patchInfo {{ type wall; }} }} }}
    resolveFeatureAngle 30;
    refinementRegions {{ wake {{ mode inside; level 2; }} }}
    insidePoint ({inside[0]:.9g} {inside[1]:.9g} {inside[2]:.9g});
    allowFreeStandingZoneFaces true;
}}
snapControls
{{
    nSmoothPatch 3; tolerance 2.0; nSolveIter 30; nRelaxIter 5;
    nFeatureSnapIter 10; implicitFeatureSnap false; explicitFeatureSnap true; multiRegionFeatureSnap false;
}}
addLayersControls
{{
    relativeSizes true; layers {{ }}; expansionRatio 1.0; finalLayerThickness 0.3; minThickness 0.1;
    nGrow 0; featureAngle 60; nRelaxIter 3; nSmoothSurfaceNormals 1; nSmoothNormals 3; nSmoothThickness 10;
    maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedianAxisAngle 90; nBufferCellsNoExtrude 0;
    nLayerIter 50;
}}
meshQualityControls {{ #includeEtc "caseDicts/mesh/generation/meshQualityDict" }}
mergeTolerance 1e-6;
"""))
    (root / "system/decomposeParDict").write_text(_dict("dictionary", "decomposeParDict", f"""
numberOfSubdomains {procs};
decomposer scotch;
distributor ptscotch;
"""))
    centre = ((xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2)
    (root / "system/controlDict").write_text(_dict("dictionary", "controlDict", f"""
solver incompressibleFluid;
startFrom startTime; startTime 0; stopAt endTime; endTime {iterations}; deltaT 1;
writeControl timeStep; writeInterval {iterations}; purgeWrite 0; writeFormat ascii; writePrecision 8;
writeCompression off; timeFormat general; timePrecision 6; runTimeModifiable false;
functions
{{
    coeffs
    {{
        type forceCoeffs; libs ("libforces.so"); writeControl timeStep; writeInterval 1; log no;
        patches (body); rho rhoInf; rhoInf {rho:.9g};
        liftDir (0 0 1); dragDir (1 0 0); pitchAxis (0 1 0);
        CofR ({centre[0]:.9g} {centre[1]:.9g} {centre[2]:.9g});
        magUInf {speed:.9g}; lRef {size:.9g}; Aref {area:.9g};
    }}
    yPlus {{ type yPlus; libs ("libfieldFunctionObjects.so"); writeControl writeTime; }}
    residuals {{ type residuals; libs ("libutilityFunctionObjects.so"); fields (p U); writeControl timeStep; writeInterval 1; }}
}}
"""))
    (root / "system/fvSchemes").write_text(_dict("dictionary", "fvSchemes", """
ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; grad(U) cellLimited Gauss linear 1; }
divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwindV grad(U);
    div(phi,k) bounded Gauss upwind;
    div(phi,omega) bounded Gauss upwind;
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear limited corrected 0.33; }
interpolationSchemes { default linear; }
snGradSchemes { default limited corrected 0.33; }
wallDist { method meshWave; }
"""))
    (root / "system/fvSolution").write_text(_dict("dictionary", "fvSolution", """
solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.01; }
    "(U|k|omega)" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-8; relTol 0.1; nSweeps 1; }
}
SIMPLE { nNonOrthogonalCorrectors 1; consistent yes; }
relaxationFactors { equations { U 0.7; k 0.5; omega 0.5; } fields { p 0.3; } }
"""))
    (root / "constant/momentumTransport").write_text(_dict("dictionary", "momentumTransport", """
simulationType RAS;
RAS { model kOmegaSST; turbulence on; }
"""))
    (root / "constant/physicalProperties").write_text(_dict("dictionary", "physicalProperties", f"""
viscosityModel constant;
nu {nu:.9g};
"""))
    intensity, lscale = 0.01, 0.1 * size
    k = 1.5 * (intensity * speed) ** 2
    omega = math.sqrt(k) / (0.09 ** 0.25 * lscale)
    common = "inlet {{ type fixedValue; value $internalField; }}\n    outlet {{ type inletOutlet; inletValue $internalField; value $internalField; }}\n    sides {{ type slip; }}"
    fields = {
        "U": ("volVectorField", "[velocity]", f"uniform ({speed:.9g} 0 0)",
              "inlet { type fixedValue; value $internalField; }\n    outlet { type inletOutlet; inletValue uniform (0 0 0); value $internalField; }\n    sides { type slip; }\n    body { type noSlip; }"),
        "p": ("volScalarField", "[kinematicPressure]", "uniform 0",
              "inlet { type zeroGradient; }\n    outlet { type fixedValue; value $internalField; }\n    sides { type slip; }\n    body { type zeroGradient; }"),
        "k": ("volScalarField", "[turbulentKineticEnergy]", f"uniform {k:.9g}",
              common.replace("{{", "{").replace("}}", "}") + "\n    body { type kqRWallFunction; value $internalField; }"),
        "omega": ("volScalarField", "[turbulentOmega]", f"uniform {omega:.9g}",
                  common.replace("{{", "{").replace("}}", "}") + "\n    body { type omegaWallFunction; value $internalField; }"),
        "nut": ("volScalarField", "[turbulentViscosity]", "uniform 0",
                "inlet { type calculated; value uniform 0; }\n    outlet { type calculated; value uniform 0; }\n    sides { type calculated; value uniform 0; }\n    body { type nutkWallFunction; value uniform 0; }"),
    }
    for name, (cls, dims, internal, bcs) in fields.items():
        (root / "0" / name).write_text(_dict(cls, name, f"""
dimensions {dims};
internalField {internal};
boundaryField
{{
    #includeEtc "caseDicts/setConstraintTypes"
    {bcs}
}}
"""))
    return procs


def _run_case(case: Path, procs: int, timeout: float) -> str:
    """Run the case inside a Linux temp folder (fast file I/O), copy logs and results back."""
    found = foam()
    if found is None:
        raise CfdError("BACKEND_MISSING", "OpenFOAM was not found")
    prefix, bashrc = found
    src = _wsl_path(case)
    if procs > 1:
        steps = [("surfaceFeatures", "surfaceFeatures"), ("blockMesh", "blockMesh"),
                 ("decomposePar", "decomposePar -force -copyZero"),
                 ("snappyHexMesh", f"mpirun -np {procs} snappyHexMesh -parallel -overwrite"),
                 ("foamRun", f"mpirun -np {procs} foamRun -parallel")]
    else:
        steps = [("surfaceFeatures", "surfaceFeatures"), ("blockMesh", "blockMesh"),
                 ("snappyHexMesh", "snappyHexMesh -overwrite"), ("foamRun", "foamRun")]
    chain = " && ".join(f"{cmd} > log.{name} 2>&1" for name, cmd in steps)
    script = "\n".join([
        "work=$(mktemp -d /tmp/daponte-cfd-XXXXXX)",
        f'cp -r "{src}/." "$work/"',
        'cd "$work"',
        f"source {bashrc} >/dev/null 2>&1",
        "status=0",
        f"{chain} || status=1",
        f'cp -r postProcessing log.* "{src}/" 2>/dev/null',
        'cd /; rm -rf "$work"',
        "exit $status",
    ]) + "\n"
    (case / "run.sh").write_text(script, encoding="ascii", newline="\n")
    try:
        r = subprocess.run(prefix + [f'bash "{_wsl_path(case / "run.sh")}"'], capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CfdError("CFD_SOLVER_FAILED", f"OpenFOAM did not finish within {timeout / 60:g} minutes") from None
    if r.returncode != 0:
        done = [name for name, _ in steps if (case / f"log.{name}").exists()]
        last = case / f"log.{done[-1]}" if done else None
        text = last.read_text(errors="replace") if last else r.stdout + r.stderr
        at = text.find("FOAM FATAL")  # OpenFOAM's own message, not the MPI noise after it
        tail = text[at:at + 1200].splitlines()[:12] if at >= 0 else text.strip().splitlines()[-12:]
        raise CfdError("CFD_SOLVER_FAILED", f"OpenFOAM failed in {done[-1] if done else 'setup'}: "
                       + " | ".join(t.strip() for t in tail if t.strip())[-600:])
    log = case / "log.foamRun"
    return log.read_text(errors="replace") if log.exists() else ""


def _read_table(path: Path) -> tuple[list, list]:
    head, rows = [], []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("#"):
            parts = line[1:].split()
            if parts and parts[0].lower() == "time":
                head = parts
            continue
        vals = line.replace("(", " ").replace(")", " ").split()
        try:
            rows.append([float(x) for x in vals])
        except ValueError:
            continue
    return head, rows


@dataclass
class Level:
    cell: float  # mm at the part
    cells: int
    cd: float
    cl: float
    drift: float  # relative change of cd over the last fifth
    yplus: tuple  # (min, max, average) on the body
    residual: float  # final initial residual of p


@dataclass
class ExternalVal:
    speed: float
    rho: float
    nu: float
    area: float  # m^2
    length: float  # m (largest dimension)
    levels: list
    converged: bool
    tolerance: float
    notes: list = field(default_factory=list)
    tools: str = ""

    @property
    def fine(self) -> Level:
        return self.levels[-1]

    def q_area(self) -> float:
        return 0.5 * self.rho * self.speed ** 2 * self.area

    def report(self) -> str:
        f = self.fine
        meshes = ", ".join(f"{lv.cell:.3g} mm ({lv.cells} cells, Cd {lv.cd:.4g})" for lv in self.levels)
        state = "converged" if self.converged else "NOT converged"
        return (f"external flow at {self.speed:g} m/s (Re {self.speed * self.length / self.nu:.3g} on "
                f"{self.length * 1000:.4g} mm): Cd {f.cd:.4g}, Cl {f.cl:.4g} on {self.area * 1e4:.4g} cm^2, drag "
                f"{f.cd * self.q_area():.4g} N; y+ {f.yplus[0]:.3g}..{f.yplus[1]:.3g} (mean {f.yplus[2]:.3g}); "
                f"meshes {meshes}: {state} (tolerance {self.tolerance:.0%})"
                + (f"; {'; '.join(self.notes)}" if self.notes else "")
                + f"; steady RANS k-omega SST with wall functions, an engineering estimate; {self.tools}")

    def daponte_member(self, name: str):
        from .evaluator import Q

        f = self.fine
        if name == "drag":
            return Q(f.cd * self.q_area(), FORCE, None, units.parse("N"))
        if name == "lift":
            return Q(f.cl * self.q_area(), FORCE, None, units.parse("N"))
        if name == "cd":
            return Q(f.cd, units.DIMLESS)
        if name == "cl":
            return Q(f.cl, units.DIMLESS)
        if name == "area":
            return Q(self.area, units.dim(L=2), None, units.parse("cm^2"))
        if name == "reynolds":
            return Q(self.speed * self.length / self.nu, units.DIMLESS)
        if name == "converged":
            return self.converged
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"ExternalFlow({self.report()})"

    def daponte_key(self):
        return (self.speed, self.area, tuple((lv.cell, round(lv.cd, 9)) for lv in self.levels))


_CACHE: dict = {}


def external(part, speed: float, fluid: tuple, cell_mm: float, levels: int, refine: float, tolerance: float,
             iterations: int, area: float | None) -> ExternalVal:
    from .std_cad import revision

    ok, why = available()
    if not ok:
        raise CfdError("BACKEND_MISSING", f"CFD needs its tools: {why}")
    rho, nu = fluid
    key = (revision(part), speed, fluid, cell_mm, levels, refine, tolerance, iterations, area)
    if key in _CACHE:
        return _CACHE[key]
    procs = max(1, min(8, (os.cpu_count() or 2) // 2))
    verts, tris = _tessellate(part, max(cell_mm / 10, 0.05))
    a = area if area is not None else frontal_area(verts, tris)
    if a <= 0:
        raise CfdError("CFD_SOLVER_FAILED", "the part has no frontal area seen along x")
    bbox = (tuple(min(v[i] for v in verts) for i in range(3)), tuple(max(v[i] for v in verts) for i in range(3)))
    size = max(bbox[1][i] - bbox[0][i] for i in range(3))
    out_levels = []
    with tempfile.TemporaryDirectory(prefix="daponte-cfd-", ignore_cleanup_errors=True) as tmp:
        for k in range(levels):
            cell = cell_mm / refine ** k
            case = Path(tmp) / f"level{k}"
            case.mkdir()
            used = _case(case, bbox, cell / 1000, speed, nu, rho, a, iterations, procs)
            _write_stl(case / "constant/geometry/body.stl", verts, tris)
            log = _run_case(case, used, timeout=3600)
            coeffs = sorted(case.glob("postProcessing/coeffs/*/*.dat"))
            if not coeffs:
                raise CfdError("CFD_SOLVER_FAILED", "OpenFOAM wrote no force coefficients")
            head, rows = _read_table(coeffs[-1])
            cols = {h.lower(): i for i, h in enumerate(head)}
            icd = cols.get("cd", 2)
            icl = cols.get("cl", 3)
            tail = rows[-max(5, len(rows) // 5):]
            cd = sum(r[icd] for r in tail) / len(tail)
            cl = sum(r[icl] for r in tail) / len(tail)
            drift = (max(r[icd] for r in tail) - min(r[icd] for r in tail)) / max(abs(cd), 1e-12)
            yp = (0.0, 0.0, 0.0)
            ypf = sorted(case.glob("postProcessing/yPlus/*/yPlus.dat"))
            if ypf:  # rows: time, patch name, min, max, average
                rows_y = [ln.split() for ln in ypf[-1].read_text(errors="replace").splitlines()
                          if ln.strip() and not ln.startswith("#")]
                if rows_y and len(rows_y[-1]) >= 5:
                    yp = tuple(float(x) for x in rows_y[-1][-3:])
            m = re.findall(r"Solving for p, Initial residual = ([0-9.eE+-]+)", log)
            res = float(m[-1]) if m else float("nan")
            cells = 0
            mesh_log = case / "log.snappyHexMesh"
            if mesh_log.exists():
                mm = re.findall(r"cells:(\d+)", mesh_log.read_text(errors="replace"))
                cells = int(mm[-1]) if mm else 0
            out_levels.append(Level(cell, cells, cd, cl, drift, yp, res))
    notes = []
    converged = out_levels[-1].drift < tolerance
    if not converged:
        notes.append(f"Cd still varies by {out_levels[-1].drift:.0%} over the last fifth of the iterations")
    if len(out_levels) >= 2:
        a1, b1 = out_levels[-2].cd, out_levels[-1].cd
        change = abs(b1 - a1) / max(abs(b1), 1e-12)
        if change >= tolerance:
            converged = False
            notes.append(f"Cd changed {change:.0%} on the last mesh refinement")
    else:
        converged = False
        notes.append("one mesh only: mesh convergence was not studied")
    yp = out_levels[-1].yplus
    if yp[2] and not 30 <= yp[2] <= 300:
        notes.append(f"mean y+ {yp[2]:.3g} is outside 30..300, where wall functions are meant to be used")
    found = foam()
    version = Path(found[1]).parts[2] if found else "OpenFOAM"
    out = ExternalVal(speed, rho, nu, a, size, out_levels, converged, tolerance, notes, version)
    _CACHE[key] = out
    return out


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "external": (("part", "part", True), ("speed", "speed", True), ("fluid", "text_literal", False),
                 ("mesh", "length", True), ("levels", "count", False), ("refine", "scalar", False),
                 ("tolerance", "scalar", False), ("iterations", "count", False), ("area", "quantity", False)),
    "block": (("center", "length3", True), ("size", "length3", True)),
    "enclosure": (("size", "length3", True), ("flow", "any", True), ("blocks", "any", False), ("mesh", "length", True),
                  ("iterations", "count", False)),
    "nozzle": (("inlet", "length", True), ("throat", "length", True), ("exit", "length", True),
               ("converging", "length", True), ("diverging", "length", True), ("supply", "pressure", True),
               ("supply_temp", "any", True), ("back", "pressure", True), ("cells", "count", False),
               ("flow_times", "scalar", False)),
}
_MM = T.OptionType(T.QType(units.dim(L=1)))
T.OPAQUE_MEMBERS["CfdEnclosure"] = {"pressure_drop": T.QType(units.dim(M=1, L=-1, T=-2)),
                                    "resistance": T.QType(units.dim(M=1, L=-7)), "reynolds": T.SCALAR,
                                    "converged": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["CfdNozzle"] = {"shock_at": _MM, "theory_shock_at": _MM, "exit_mach": T.SCALAR,
                                 "theory_exit_mach": T.SCALAR, "mach_error": T.SCALAR, "regime": T.TEXT,
                                 "converged": T.BOOL, "report": T.TEXT}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "block":
        return T.OpaqueType("CfdBlock")
    if fn == "enclosure":
        if getattr(bound["flow"][1], "dim", None) != units.dim(L=3, T=-1):
            ck.diags.error("TYPE_MISMATCH", "flow is a volume flow, e.g. 3.5 [L/s]", bound["flow"][0].span)
            return T.ERROR
        t = bound["blocks"][1] if "blocks" in bound else None
        if t is not None and not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "CfdBlock"):
            ck.diags.error("TYPE_MISMATCH", "blocks is a list of cfd.block(center:, size:)", bound["blocks"][0].span)
            return T.ERROR
        return T.OpaqueType("CfdEnclosure")
    if fn == "nozzle":
        st = bound["supply_temp"][1]
        if getattr(st, "dim", None) != units.dim(Th=1) or getattr(st, "kind", None) == units.TEMP_DIFF:
            ck.diags.error("TYPE_MISMATCH", "supply_temp is an absolute temperature, e.g. 300 K",
                           bound["supply_temp"][0].span)
            return T.ERROR
        return T.OpaqueType("CfdNozzle")
    if "fluid" in bound and bound["fluid"][0].value.value not in FLUIDS:
        ck.diags.error("TYPE_MISMATCH", f"fluid is one of: {', '.join(FLUIDS)}", bound["fluid"][0].span)
        return T.ERROR
    if "area" in bound and getattr(bound["area"][1], "dim", None) != units.dim(L=2):
        ck.diags.error("TYPE_MISMATCH", "area is a reference area, e.g. 25 [cm^2]", bound["area"][0].span)
        return T.ERROR
    return T.OpaqueType("CfdExternal")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "nozzle":
        return _nozzle(a, e)
    if fn in ("block", "enclosure"):
        return _enclosure(fn, a, e)
    try:
        levels = int(a["levels"].n) if "levels" in a else 2
        refine = a["refine"].n if "refine" in a else 1.5
        tol = a["tolerance"].n if "tolerance" in a else 0.05
        iters = int(a["iterations"].n) if "iterations" in a else 400
        if levels < 1 or refine <= 1 or not 0 < tol < 1 or iters < 20 or a["speed"].n <= 0 or a["mesh"].n <= 0:
            raise CfdError("CFD_SOLVER_FAILED", "need levels >= 1, refine > 1, 0 < tolerance < 1, iterations >= 20, "
                           "and a positive speed and mesh size")
        return external(a["part"], a["speed"].n, FLUIDS[a.get("fluid", "air")], a["mesh"].n * 1000, levels, refine,
                        tol, iters, a["area"].n if "area" in a else None)
    except CfdError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


def _nozzle(a, e):
    from . import cfd_nozzle
    from .evaluator import _fail

    hi, ht, he = a["inlet"].n / 2, a["throat"].n / 2, a["exit"].n / 2
    try:
        if not (hi > ht > 0 and he >= ht and a["converging"].n > 0 and a["diverging"].n > 0):
            raise CfdError("CFD_SOLVER_FAILED", "a nozzle narrows to its throat: inlet > throat > 0, exit >= throat, "
                           "and positive lengths")
        cells = int(a["cells"].n) if "cells" in a else 150
        times = a["flow_times"].n if "flow_times" in a else 15
        if cells < 40 or times < 3:
            raise CfdError("CFD_SOLVER_FAILED", "use at least 40 cells along the nozzle and 3 flow times")
        geo = cfd_nozzle.Geometry(hi, ht, he, a["converging"].n, a["diverging"].n)
        return cfd_nozzle.run(geo, a["supply"].n, a["supply_temp"].n, a["back"].n, cells, times)
    except CfdError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


class BlockVal:
    def __init__(self, c, s):
        self.c, self.s = c, s

    def daponte_fmt(self) -> str:
        return f"Block(at {tuple(round(v * 1000, 3) for v in self.c)} mm, {tuple(round(v * 1000, 3) for v in self.s)} mm)"

    def daponte_key(self):
        return ("block", self.c, self.s)


class EnclosureVal:
    def __init__(self, r):
        self.r = r

    def daponte_member(self, name: str):
        from .evaluator import Q

        r = self.r
        if name == "pressure_drop":
            return Q(r.drop, units.dim(M=1, L=-1, T=-2), None, units.parse("Pa"))
        if name == "resistance":
            return Q(r.resistance, units.dim(M=1, L=-7), None, None)
        if name == "reynolds":
            return Q(r.e.reynolds, units.DIMLESS)
        if name == "converged":
            return r.converged
        if name == "report":
            return r.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"CfdEnclosure({self.r.report()})"

    def daponte_key(self):
        return ("enclosure", self.r.e)


def _enclosure(fn, a, e):
    from . import cfd_enclosure as CE
    from .evaluator import _fail

    try:
        if fn == "block":
            c, s = tuple(v.n for v in a["center"]), tuple(v.n for v in a["size"])
            if min(s) <= 0:
                raise CfdError("CFD_SOLVER_FAILED", "a block has a positive size")
            return BlockVal(c, s)
        size = tuple(v.n for v in a["size"])
        blocks = tuple((b.c, b.s) for b in a.get("blocks", []))
        cell = a["mesh"].n
        its = int(a["iterations"].n) if "iterations" in a else 600
        if min(size) <= 0 or a["flow"].n <= 0 or cell <= 0 or its < 50:
            raise CfdError("CFD_SOLVER_FAILED", "positive enclosure size, flow and mesh; at least 50 iterations")
        if any(v / cell > 400 for v in size) or (size[0] / cell) * (size[1] / cell) * (size[2] / cell) > 3e6:
            raise CfdError("CFD_SOLVER_FAILED", "the mesh is too fine for this enclosure (over 3 million cells)")
        for c, s in blocks:
            if any(c[i] - s[i] / 2 < 0 or c[i] + s[i] / 2 > size[i] for i in range(3)):
                raise CfdError("CFD_SOLVER_FAILED", "a block sticks out of the enclosure (coordinates run from its "
                               "-x, -y, -z corner)")
        return EnclosureVal(CE.run(CE.Enclosure(size, blocks, a["flow"].n, cell, its)))
    except CfdError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
