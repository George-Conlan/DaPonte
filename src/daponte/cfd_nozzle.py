"""Compressible flow through a convergent-divergent nozzle with OpenFOAM (roadmap item 96).

    cfd.nozzle(inlet: 40 mm, throat: 20 mm, exit: 40 mm, converging: 40 mm, diverging: 80 mm,
               supply: 1 bar, supply_temp: 300 K, back: 0.75 bar)

A planar two-dimensional nozzle (heights, not diameters; half of it is modelled about the centre line) with
cosine-blended walls that are smooth at the throat. OpenFOAM's density-based `shockFluid` solver (Kurganov-Tadmor
fluxes, the successor of rhoCentralFoam) runs the inviscid flow in time until it settles: total pressure and
temperature at the inlet, the back pressure at a subsonic outlet (or extrapolation when 1D theory says the exit is
supersonic), slip walls. Da Ponte reads every column of cells back, averages Mach number and pressure across the
height, locates a normal shock where the averaged Mach falls through 1, and compares all of it with the
quasi-one-dimensional theory in `nozzle.py`. The flow is settled when the shock and exit Mach number no longer move
between the last two writes. Viscous effects (boundary layers, shock-induced separation) are not modelled, and the
report says so.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import nozzle as theory

HEADER = """FoamFile
{{
    format      ascii;
    class       {cls};
    object      {obj};
}}
"""
G, R = 1.4, 287.0


def _d(cls, obj, body):
    return HEADER.format(cls=cls, obj=obj) + body


@dataclass(frozen=True)
class Geometry:
    hi: float  # half-heights, m
    ht: float
    he: float
    lc: float  # converging and diverging lengths, m
    ld: float

    def wall(self, x: float) -> float:
        if x <= self.lc:
            return self.ht + (self.hi - self.ht) * 0.5 * (1 + math.cos(math.pi * x / self.lc))
        s = min(1.0, (x - self.lc) / self.ld)
        return self.ht + (self.he - self.ht) * 0.5 * (1 - math.cos(math.pi * s))

    def x_of_height(self, h: float) -> float:
        """Position in the divergent part where the half-height is h."""
        lo, hi = self.lc, self.lc + self.ld
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if self.wall(mid) < h else (lo, mid)
        return 0.5 * (lo + hi)


def write_case(root: Path, geo: Geometry, p0: float, t0: float, pb: float, nx: int, ny: int, end: float,
               supersonic_exit: bool) -> tuple[int, int]:
    for d in ("0", "constant", "system"):
        (root / d).mkdir(parents=True, exist_ok=True)
    length = geo.lc + geo.ld
    nxc = max(4, round(nx * geo.lc / length))
    nxd = max(4, nx - nxc)
    dz = 0.1 * geo.ht
    verts = [(0, 0), (geo.lc, 0), (length, 0), (length, geo.he), (geo.lc, geo.ht), (0, geo.hi)]
    vtxt = "\n".join(f"    ({x:.9g} {y:.9g} {z:.9g})" for z in (0, dz) for x, y in verts)
    edges = []
    for a, b, x0, x1 in ((5, 4, 0.0, geo.lc), (4, 3, geo.lc, length)):
        for off, z in ((0, 0.0), (6, dz)):
            pts = " ".join(f"({x0 + (x1 - x0) * k / 40:.9g} {geo.wall(x0 + (x1 - x0) * k / 40):.9g} {z:.9g})"
                           for k in range(1, 40))
            edges.append(f"    polyLine {a + off} {b + off} ({pts})")
    nl = "\n"
    bm = f"""convertToMeters 1;
vertices
(
{vtxt}
);
blocks
(
    hex (0 1 4 5 6 7 10 11) ({nxc} {ny} 1) simpleGrading (1 1 1)
    hex (1 2 3 4 7 8 9 10) ({nxd} {ny} 1) simpleGrading (1 1 1)
);
edges
(
{nl.join(edges)}
);
boundary
(
    inlet {{ type patch; faces ((0 6 11 5)); }}
    outlet {{ type patch; faces ((2 3 9 8)); }}
    axis {{ type symmetryPlane; faces ((0 1 7 6) (1 2 8 7)); }}
    walls {{ type wall; faces ((5 11 10 4) (4 10 9 3)); }}
    frontAndBack {{ type empty; faces ((0 5 4 1) (1 4 3 2) (6 7 10 11) (7 8 9 10)); }}
);
"""
    files = {
        "system/blockMeshDict": _d("dictionary", "blockMeshDict", bm),
        "system/controlDict": _d("dictionary", "controlDict", f"""solver shockFluid;
startFrom startTime; startTime 0; stopAt endTime; endTime {end:.6g}; deltaT 1e-9;
writeControl adjustableRunTime; writeInterval {end / 4:.6g}; purgeWrite 2; writeFormat ascii; writePrecision 8;
writeCompression off; timeFormat general; timePrecision 8; runTimeModifiable false;
adjustTimeStep yes; maxCo 0.4; maxDeltaT 1;
"""),
        "system/fvSchemes": _d("dictionary", "fvSchemes", """fluxScheme Kurganov;
ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; reconstruct(rho) vanLeer; reconstruct(U) vanLeerV; reconstruct(T) vanLeer; }
snGradSchemes { default corrected; }
"""),
        "system/fvSolution": _d("dictionary", "fvSolution", """solvers
{
    "(rho|rhoU|rhoE).*" { solver diagonal; }
    "U.*" { solver smoothSolver; smoother GaussSeidel; nSweeps 2; tolerance 1e-09; relTol 0.01; }
    "e.*" { $U; tolerance 1e-10; relTol 0; }
}
PIMPLE {}
"""),
        "constant/physicalProperties": _d("dictionary", "physicalProperties", f"""thermoType
{{ type hePsiThermo; mixture pureMixture; transport const; thermo hConst; equationOfState perfectGas;
  specie specie; energy sensibleInternalEnergy; }}
mixture
{{ specie {{ molWeight {8314.47 / R:.6g}; }} thermodynamics {{ Cp {G * R / (G - 1):.6g}; hf 0; }}
  transport {{ mu 0; Pr 0.71; }} }}
"""),
        "constant/momentumTransport": _d("dictionary", "momentumTransport", "simulationType laminar;\n"),
    }
    sides = "    axis { type symmetryPlane; }\n    walls { type %s; }\n    frontAndBack { type empty; }\n"
    out_p = ("    outlet { type zeroGradient; }\n" if supersonic_exit
             else f"    outlet {{ type fixedValue; value uniform {pb:.9g}; }}\n")
    files["0/p"] = _d("volScalarField", "p", f"""dimensions [pressure];
internalField uniform {min(pb, 0.99 * p0):.9g};
boundaryField
{{
    inlet {{ type totalPressure; psi psi; gamma {G}; p0 uniform {p0:.9g}; value uniform {p0:.9g}; }}
{out_p}{sides % "zeroGradient"}}}
""")
    files["0/T"] = _d("volScalarField", "T", f"""dimensions [temperature];
internalField uniform {t0:.9g};
boundaryField
{{
    inlet {{ type totalTemperature; gamma {G}; T0 uniform {t0:.9g}; value uniform {t0:.9g}; }}
    outlet {{ type inletOutlet; inletValue uniform {t0:.9g}; value uniform {t0:.9g}; }}
{sides % "zeroGradient"}}}
""")
    files["0/U"] = _d("volVectorField", "U", f"""dimensions [velocity];
internalField uniform (0 0 0);
boundaryField
{{
    inlet {{ type pressureInletOutletVelocity; value uniform (0 0 0); }}
    outlet {{ type zeroGradient; }}
{sides % "slip"}}}
""")
    for name, text in files.items():
        (root / name).write_text(text, encoding="ascii", newline="\n")
    return nxc, nxd


def read_field(path: Path) -> list:
    """internalField values of an ascii OpenFOAM field (scalars or vectors)."""
    text = path.read_text(errors="replace")
    i = text.index("internalField")
    seg = text[i:text.index("boundaryField", i)]
    if re.match(r"internalField\s+uniform", seg):
        raise ValueError(f"{path.name} is uniform")
    m = re.search(r"\n(\d+)\s*\n\(", seg)
    n = int(m.group(1))
    body = seg[m.end():]
    if body.lstrip().startswith("("):
        return [tuple(float(t) for t in v.split()) for v in re.findall(r"\(([^()]*)\)", body)[:n]]
    return [float(t) for t in body.split(")")[0].split()][:n]


@dataclass
class Snapshot:
    x: list  # column centres, m
    mach: list
    p: list

    def shock(self, lc: float) -> float | None:
        for k in range(1, len(self.x)):
            if self.x[k] > lc and self.mach[k - 1] > 1 > self.mach[k]:
                # linear interpolation of the Mach = 1 crossing between the two columns
                m0, m1 = self.mach[k - 1], self.mach[k]
                return self.x[k - 1] + (self.x[k] - self.x[k - 1]) * (m0 - 1) / (m0 - m1)
        return None


def columns(d: Path, nxc: int, nxd: int, ny: int) -> Snapshot:
    p, u, t = read_field(d / "p"), read_field(d / "U"), read_field(d / "T")
    c, v = read_field(d / "C"), read_field(d / "Vc")
    xs, ms, ps = [], [], []
    for off, nx in ((0, nxc), (nxc * ny, nxd)):
        for i in range(nx):
            ids = [off + j * nx + i for j in range(ny)]
            vol = sum(v[k] for k in ids)
            xs.append(sum(c[k][0] * v[k] for k in ids) / vol)
            ps.append(sum(p[k] * v[k] for k in ids) / vol)
            ms.append(sum(math.hypot(u[k][0], u[k][1]) / math.sqrt(G * R * t[k]) * v[k] for k in ids) / vol)
    return Snapshot(xs, ms, ps)


@dataclass
class NozzleCfdVal:
    geo: Geometry
    p0: float
    t0: float
    pb: float
    flow: theory.NozzleFlow
    final: Snapshot
    before: Snapshot
    ideal: list  # (Mach, p) from 1D theory at each column
    cells: tuple
    version: str

    @property
    def shock_at(self) -> float | None:
        return self.final.shock(self.geo.lc)

    @property
    def theory_shock_at(self) -> float | None:
        return None if self.flow.shock_area is None else self.geo.x_of_height(self.flow.shock_area)

    @property
    def cell(self) -> float:
        return (self.geo.lc + self.geo.ld) / len(self.final.x)

    def mach_error(self) -> float:
        """Largest |Mach(CFD) - Mach(1D)| away from the shock (two cells either side are skipped)."""
        skip = [self.shock_at, self.theory_shock_at]
        err = 0.0
        for x, m, (mt, _) in zip(self.final.x, self.final.mach, self.ideal):
            if any(s is not None and abs(x - s) < 2.5 * self.cell for s in skip):
                continue
            err = max(err, abs(m - mt))
        return err

    @property
    def converged(self) -> bool:
        s0, s1 = self.before.shock(self.geo.lc), self.shock_at
        if (s0 is None) != (s1 is None):
            return False
        moved = 0.0 if s0 is None else abs(s1 - s0)
        drift = sum(abs(a - b) for a, b in zip(self.before.mach, self.final.mach)) / len(self.final.mach)
        return moved <= self.cell and drift <= 0.02  # the shock within a cell, Mach on average within 0.02

    def report(self) -> str:
        s, st = self.shock_at, self.theory_shock_at
        shock = ("no normal shock inside" if s is None else f"normal shock at {s * 1000:.4g} mm from the inlet")
        thy = ("theory: none" if st is None else f"theory: {st * 1000:.4g} mm")
        notes = [] if self.converged else ["NOT settled: the shock moved more than a cell, or Mach numbers more than "
                                           "0.02 on average, between the last two writes; run longer (`flow_times:`)"]
        return (f"{self.flow.regime} (1D theory, back pressure {self.pb / 1e5:.4g} bar of {self.p0 / 1e5:.4g} bar); "
                f"{shock} ({thy}); exit Mach {self.final.mach[-1]:.3f} (theory {self.flow.exit_mach:.3f}); largest "
                f"Mach difference from 1D theory away from the shock {self.mach_error():.3f}; "
                f"{self.cells[0]} x {self.cells[1]} cells, {self.version} shockFluid, inviscid (slip walls: no "
                "boundary layer or shock-induced separation), planar 2D" + "".join("; " + n for n in notes))

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import OptVal, Q

        def opt(v):
            return OptVal(False) if v is None else OptVal(True, Q(v, units.dim(L=1), None, units.parse("mm")))
        if name == "shock_at":
            return opt(self.shock_at)
        if name == "theory_shock_at":
            return opt(self.theory_shock_at)
        if name == "exit_mach":
            return Q(self.final.mach[-1], units.DIMLESS)
        if name == "theory_exit_mach":
            return Q(self.flow.exit_mach, units.DIMLESS)
        if name == "mach_error":
            return Q(self.mach_error(), units.DIMLESS)
        if name == "regime":
            return self.flow.regime
        if name == "converged":
            return self.converged
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"CfdNozzle({self.report()})"

    def daponte_key(self):
        return (self.geo, self.p0, self.t0, self.pb, self.cells)


_CACHE: dict = {}


def run(geo: Geometry, p0: float, t0: float, pb: float, nx: int, flow_times: float, timeout: float = 1800):
    from .std_cfd import CfdError, _wsl_path, foam

    key = (geo, p0, t0, pb, nx, flow_times)
    if key in _CACHE:
        return _CACHE[key]
    found = foam()
    if found is None:
        raise CfdError("BACKEND_MISSING", "OpenFOAM was not found")
    try:
        flow = theory.solve(p0, t0, pb, geo.ht, geo.he)
    except ValueError as err:
        raise CfdError("CFD_SOLVER_FAILED", str(err)) from None
    ny = max(8, round(nx * max(geo.hi, geo.he) / (geo.lc + geo.ld) * 2))
    length = geo.lc + geo.ld
    end = flow_times * length / math.sqrt(G * R * t0)
    # the exit is supersonic when the back pressure is below the shock-at-the-exit pressure
    supersonic = flow.regime in ("over-expanded", "design", "under-expanded")
    prefix, bashrc = found
    with tempfile.TemporaryDirectory(prefix="daponte-nozzle-", ignore_cleanup_errors=True) as tmp:
        case = Path(tmp)
        nxc, nxd = write_case(case, geo, p0, t0, pb, nx, ny, end, supersonic)
        src = _wsl_path(case)
        script = "\n".join([
            "work=$(mktemp -d /tmp/daponte-nozzle-XXXXXX)", f'cp -r "{src}/." "$work/"', 'cd "$work"',
            f"source {bashrc} >/dev/null 2>&1", "status=0",
            "(blockMesh > log.blockMesh 2>&1 && foamRun > log.foamRun 2>&1 && "
            "foamPostProcess -func writeCellCentres > log.post 2>&1 && "
            "foamPostProcess -func writeCellVolumes >> log.post 2>&1) || status=1",
            'for d in $(ls -d [0-9]* | sort -g | tail -2); do mkdir -p "' + src + '/out/$d"; '
            'cp $d/p $d/U $d/T $d/C $d/Vc "' + src + '/out/$d/" 2>/dev/null; done',
            f'cp log.* "{src}/" 2>/dev/null', 'cd /; rm -rf "$work"', "exit $status"]) + "\n"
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
        times = sorted((case / "out").iterdir(), key=lambda q: float(q.name))
        if len(times) < 2:
            raise CfdError("CFD_SOLVER_FAILED", "OpenFOAM wrote fewer than two times; nothing to compare")
        before = columns(times[-2], nxc, nxd, ny)
        final = columns(times[-1], nxc, nxd, ny)
    ideal = flow.profile([geo.wall(x) for x in final.x], [x < geo.lc for x in final.x])
    out = NozzleCfdVal(geo, p0, t0, pb, flow, final, before, ideal, (nxc + nxd, ny), Path(bashrc).parts[2])
    _CACHE[key] = out
    return out
