"""Airflow through an enclosure (roadmap item 130): pressure drop and the system resistance a fan works against.

The enclosure's interior is a box with air entering through its whole -x face and leaving through its whole +x
face (vents spanning those walls); the other four faces are walls. Components are boxes cut out of the mesh
(OpenFOAM's topoSet and subsetMesh), so their surfaces become walls too. OpenFOAM's incompressibleFluid solver runs
the steady flow at the stated volume flow: laminar below a duct Reynolds number of 2000, k-omega SST with wall
functions above. The pressure drop is the difference of area-averaged pressures over the inlet and the outlet; the
system resistance k = dP / Q^2 is what std.electronics' fan model uses (it is exact for fully turbulent flow and a
local value otherwise, so run it near the fan's operating flow). Converged when the drop stops changing over the
last fifth of the iterations.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

NU, RHO = 1.516e-5, 1.204  # air at 20 degC


def _d(cls, obj, body):
    return f"FoamFile\n{{\n    format ascii;\n    class {cls};\n    object {obj};\n}}\n" + body


@dataclass(frozen=True)
class Enclosure:
    size: tuple  # interior x, y, z (m); flow along x
    blocks: tuple  # ((centre xyz), (size xyz)) in the enclosure's frame, origin at its -x, -y, -z corner
    flow: float  # m^3/s
    cell: float  # m
    iterations: int = 600
    slip_sides: bool = False  # y faces slip (a channel of infinite width): used to check against plates

    @property
    def area(self) -> float:
        return self.size[1] * self.size[2]

    @property
    def hydraulic_diameter(self) -> float:
        y, z = self.size[1], self.size[2]
        return 2 * z if self.slip_sides else 4 * y * z / (2 * (y + z))

    @property
    def reynolds(self) -> float:
        return self.flow / self.area * self.hydraulic_diameter / NU


def write_case(root: Path, e: Enclosure) -> int:
    for d in ("0", "constant", "system"):
        (root / d).mkdir(parents=True, exist_ok=True)
    lx, ly, lz = e.size
    n = [max(2, round(v / e.cell)) for v in e.size]
    turbulent = e.reynolds >= 2000
    u = e.flow / e.area
    v = [(0, 0, 0), (lx, 0, 0), (lx, ly, 0), (0, ly, 0), (0, 0, lz), (lx, 0, lz), (lx, ly, lz), (0, ly, lz)]
    side_type = "patch" if e.slip_sides else "wall"
    files = {"system/blockMeshDict": _d("dictionary", "blockMeshDict", f"""
vertices ( {' '.join(f'({a:.9g} {b:.9g} {c:.9g})' for a, b, c in v)} );
blocks ( hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1) );
boundary
(
    inlet {{ type patch; faces ((0 4 7 3)); }}
    outlet {{ type patch; faces ((2 6 5 1)); }}
    sides {{ type {side_type}; faces ((3 7 6 2) (1 5 4 0)); }}
    walls {{ type wall; faces ((0 3 2 1) (4 5 6 7)); }}
    blocks {{ type wall; faces (); }}
);
""")}
    actions = []
    for k, (c, s) in enumerate(e.blocks):
        lo = [c[i] - s[i] / 2 for i in range(3)]
        hi = [c[i] + s[i] / 2 for i in range(3)]
        actions.append(f"    {{ name solid; type cellSet; action {'new' if k == 0 else 'add'}; source boxToCell; "
                       f"box ({lo[0]:.9g} {lo[1]:.9g} {lo[2]:.9g}) ({hi[0]:.9g} {hi[1]:.9g} {hi[2]:.9g}); }}")
    if actions:
        actions.append("    { name fluid; type cellSet; action new; source cellToCell; set solid; }")
        actions.append("    { name fluid; type cellSet; action invert; }")
        files["system/topoSetDict"] = _d("dictionary", "topoSetDict", "actions\n(\n" + "\n".join(actions) + "\n);\n")
    files["system/controlDict"] = _d("dictionary", "controlDict", f"""
solver incompressibleFluid;
startFrom startTime; startTime 0; stopAt endTime; endTime {e.iterations}; deltaT 1;
writeControl timeStep; writeInterval {e.iterations}; purgeWrite 0; writeFormat ascii; writePrecision 8;
writeCompression off; timeFormat general; timePrecision 6; runTimeModifiable false;
functions
{{
    pin {{ type surfaceFieldValue; libs ("libfieldFunctionObjects.so"); writeControl timeStep; writeInterval 1;
           log no; writeFields no; select patch; patch inlet; operation areaAverage; fields (p); }}
    pout {{ type surfaceFieldValue; libs ("libfieldFunctionObjects.so"); writeControl timeStep; writeInterval 1;
            log no; writeFields no; select patch; patch outlet; operation areaAverage; fields (p); }}
}}
""")
    files["system/fvSchemes"] = _d("dictionary", "fvSchemes", """
ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwind grad(U);
    div(phi,k) bounded Gauss upwind;
    div(phi,omega) bounded Gauss upwind;
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }
""")
    files["system/fvSolution"] = _d("dictionary", "fvSolution", """
solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-8; relTol 0.01; }
    "(U|k|omega)" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-9; relTol 0.1; nSweeps 1; }
}
SIMPLE { nNonOrthogonalCorrectors 0; consistent yes; }
relaxationFactors { equations { U 0.8; k 0.6; omega 0.6; } fields { p 0.5; } }
""")
    files["constant/momentumTransport"] = _d("dictionary", "momentumTransport",
                                             "simulationType RAS;\nRAS { model kOmegaSST; turbulence on; }\n"
                                             if turbulent else "simulationType laminar;\n")
    files["constant/physicalProperties"] = _d("dictionary", "physicalProperties",
                                              f"viscosityModel constant;\nnu {NU:.9g};\n")
    side_u = "type slip;" if e.slip_sides else "type noSlip;"
    walls_u = "walls { type noSlip; }\n    blocks { type noSlip; }"
    fields = {
        "U": ("volVectorField", "[velocity]", f"uniform ({u:.9g} 0 0)",
              f"inlet {{ type fixedValue; value uniform ({u:.9g} 0 0); }}\n    outlet {{ type zeroGradient; }}\n"
              f"    sides {{ {side_u} }}\n    {walls_u}"),
        "p": ("volScalarField", "[kinematicPressure]", "uniform 0",
              "inlet { type zeroGradient; }\n    outlet { type fixedValue; value uniform 0; }\n"
              "    sides { type zeroGradient; }\n    walls { type zeroGradient; }\n    blocks { type zeroGradient; }"),
    }
    if turbulent:
        k = 1.5 * (0.05 * u) ** 2
        om = math.sqrt(k) / (0.09 ** 0.25 * 0.07 * e.hydraulic_diameter)
        wall_k = "{ type kqRWallFunction; value $internalField; }"
        wall_o = "{ type omegaWallFunction; value $internalField; }"
        side_k = "{ type zeroGradient; }" if e.slip_sides else wall_k
        side_o = "{ type zeroGradient; }" if e.slip_sides else wall_o
        fields["k"] = ("volScalarField", "[turbulentKineticEnergy]", f"uniform {k:.9g}",
                       f"inlet {{ type fixedValue; value $internalField; }}\n    outlet {{ type zeroGradient; }}\n"
                       f"    sides {side_k}\n    walls {wall_k}\n    blocks {wall_k}")
        fields["omega"] = ("volScalarField", "[turbulentOmega]", f"uniform {om:.9g}",
                           f"inlet {{ type fixedValue; value $internalField; }}\n    outlet {{ type zeroGradient; }}\n"
                           f"    sides {side_o}\n    walls {wall_o}\n    blocks {wall_o}")
        nut_w = "{ type nutkWallFunction; value uniform 0; }"
        fields["nut"] = ("volScalarField", "[turbulentViscosity]", "uniform 0",
                         "inlet { type calculated; value uniform 0; }\n    outlet { type calculated; value uniform 0; }\n"
                         f"    sides {'{ type calculated; value uniform 0; }' if e.slip_sides else nut_w}\n"
                         f"    walls {nut_w}\n    blocks {nut_w}")
    for name, (cls, dims, internal, bcs) in fields.items():
        files[f"0/{name}"] = _d(cls, name, f"""
dimensions {dims};
internalField {internal};
boundaryField
{{
    {bcs}
}}
""")
    for name, text in files.items():
        (root / name).write_text(text, encoding="ascii", newline="\n")
    return n[0] * n[1] * n[2]


def _series(path: Path) -> list:
    vals = []
    for ln in path.read_text(errors="replace").splitlines():
        if ln.startswith("#") or not ln.strip():
            continue
        parts = ln.split()
        try:
            vals.append(float(parts[-1]))
        except ValueError:
            continue
    return vals


@dataclass
class EnclosureResult:
    e: Enclosure
    drop: float  # Pa
    history: list  # Pa per iteration
    cells: int
    turbulent: bool
    version: str

    @property
    def resistance(self) -> float:
        return self.drop / self.e.flow ** 2

    @property
    def converged(self) -> bool:
        tail = self.history[int(len(self.history) * 0.8):]
        return bool(tail) and (max(tail) - min(tail)) <= 0.01 * abs(self.drop)

    def report(self) -> str:
        model = "k-omega SST with wall functions" if self.turbulent else "laminar"
        return (f"{self.e.flow * 1000:.4g} L/s through a {'x'.join(f'{v * 1000:g}' for v in self.e.size)} mm enclosure "
                f"with {len(self.e.blocks)} component blocks: pressure drop {self.drop:.4g} Pa, system resistance "
                f"{self.resistance:.4g} Pa s^2/m^6, duct Reynolds number {self.e.reynolds:.4g} ({model}); "
                f"{self.cells} cells, {'converged' if self.converged else 'NOT converged'}; {self.version} "
                "incompressibleFluid, steady, isothermal (heat transfer not solved)")


_CACHE: dict = {}


def run(e: Enclosure, timeout: float = 1800) -> EnclosureResult:
    from .std_cfd import CfdError, _wsl_path, foam

    if e in _CACHE:
        return _CACHE[e]
    found = foam()
    if found is None:
        raise CfdError("BACKEND_MISSING", "OpenFOAM was not found")
    prefix, bashrc = found
    with tempfile.TemporaryDirectory(prefix="daponte-enclosure-", ignore_cleanup_errors=True) as tmp:
        case = Path(tmp)
        cells = write_case(case, e)
        src = _wsl_path(case)
        steps = ["blockMesh > log.blockMesh 2>&1"]
        if e.blocks:
            steps += ["topoSet > log.topoSet 2>&1", "subsetMesh -cellSet fluid -patch blocks > log.subsetMesh 2>&1"]
        steps += ["foamRun > log.foamRun 2>&1"]
        script = "\n".join([
            "work=$(mktemp -d /tmp/daponte-enc-XXXXXX)", f'cp -r "{src}/." "$work/"', 'cd "$work"',
            f"source {bashrc} >/dev/null 2>&1", "status=0", "(" + " && ".join(steps) + ") || status=1",
            f'cp -r postProcessing log.* "{src}/" 2>/dev/null', 'cd /; rm -rf "$work"', "exit $status"]) + "\n"
        (case / "run.sh").write_text(script, encoding="ascii", newline="\n")
        try:
            r = subprocess.run(prefix + [f'bash "{_wsl_path(case / "run.sh")}"'], capture_output=True, text=True,
                               timeout=timeout)
        except subprocess.TimeoutExpired:
            raise CfdError("CFD_SOLVER_FAILED", f"OpenFOAM did not finish within {timeout / 60:g} minutes") from None
        if r.returncode != 0:
            logs = sorted(case.glob("log.*"), key=lambda q: q.stat().st_mtime)
            text = logs[-1].read_text(errors="replace") if logs else r.stdout + r.stderr
            at = text.find("FOAM FATAL")
            tail = text[at:at + 1200].splitlines()[:12] if at >= 0 else text.strip().splitlines()[-12:]
            raise CfdError("CFD_SOLVER_FAILED", "OpenFOAM failed: " + " | ".join(t.strip() for t in tail if t.strip())[-600:])
        pin = next(case.glob("postProcessing/pin/*/surfaceFieldValue.dat"))
        pout = next(case.glob("postProcessing/pout/*/surfaceFieldValue.dat"))
        a, b = _series(pin), _series(pout)
        hist = [(x - y) * RHO for x, y in zip(a, b)]  # kinematic pressure x density
        log = (case / "log.subsetMesh").read_text(errors="replace") if e.blocks else ""
        m = re.search(r"nCells:\s*(\d+)", log)
        cells = int(m.group(1)) if m else cells
    out = EnclosureResult(e, hist[-1], hist, cells, e.reynolds >= 2000, Path(bashrc).parts[2])
    _CACHE[e] = out
    return out
