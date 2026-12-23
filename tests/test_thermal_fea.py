"""std.thermal's motor network (roadmap item 196c) against answers it did not make: the exact radial solution of a
motor section (a rotor on a shaft, an air gap, a winding, a stator yoke, a contact film and a housing, each a
cylindrical layer, the heat spread evenly through the rotor, winding and yoke, a film outside), and a 3D steady
heat FEA of the same section solved by CalculiX on a Gmsh mesh of 20-node hexahedra, once with only the outside
cooled (where it must give the exact solution) and once with the housing's ends cooled too (where the heat runs
along the housing as well, which no radial formula covers).

The network is what a user writes: th.layer for each heated part, so its node is the part's mean temperature;
th.shell for the gap; th.contact for the joint and the outside film. The FEA's mean temperatures are the
integrals of its own field over each part. A planted fault, the winding's conductivity off by 10%, must fail the
same comparison.

The FEA runs where Gmsh, NumPy and CalculiX are installed: `ccx` on the PATH, the program named by the CCX
environment variable, or (on Windows) `ccx` inside WSL; elsewhere those tests are skipped."""

import importlib.util
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import values, wrap

LENGTH = 0.06  # m
AIR = 298.15  # K
FILM = 25.0  # W/m^2/K outside
# name, inner radius, outer radius (m), conductivity (W/m/K), heat (W), kind: "layer" (a part with a mean
# temperature), "shell" (an air gap: conduction only), "contact" (a joint, k / thickness = h)
PARTS = [("rotor", 0.010, 0.024, 30.0, 3.0, "layer"),
         ("gap", 0.024, 0.025, 0.07, 0.0, "shell"),
         ("winding", 0.025, 0.032, 1.2, 30.0, "layer"),
         ("stator", 0.032, 0.045, 28.0, 10.0, "layer"),
         ("joint", 0.045, 0.0455, 1.5, 0.0, "contact"),
         ("housing", 0.0455, 0.050, 160.0, 0.0, "layer")]
COMPARED = ["rotor", "winding", "stator", "housing", "winding inside"]
TOLERANCE = 1e-3  # of each temperature's rise above the air


# ------------------------------------------------------------------------------------------ the network, in Da Ponte

def network(parts=PARTS, ends: float = 0.0) -> dict:
    """std.thermal's temperatures (K) of each part's mean and of the winding's inside face."""
    face = [f"face{i}" for i in range(len(parts) + 1)]
    links = []
    for i, (name, a, b, k, q, kind) in enumerate(parts):
        mm = (f"{a * 1000!r} mm", f"{b * 1000!r} mm")
        if kind == "layer":
            links.append(f'th.layer("{name}", inside: "{face[i]}", outside: "{face[i + 1]}", k: {k!r} [W/m/K], '
                         f"inner: {mm[0]}, outer: {mm[1]}, length: len)")
        elif kind == "shell":
            links.append(f'[th.link("{face[i]}", "{face[i + 1]}", th.shell({k!r} [W/m/K], {mm[0]}, {mm[1]}, len))]')
        else:
            h = k / (b - a)
            links.append(f'[th.link("{face[i]}", "{face[i + 1]}", th.contact({h!r} [W/m^2/K], '
                         f"2 * pi * {(a + b) / 2 * 1000!r} mm * len))]")
    out = parts[-1][2] * 1000
    links.append(f'[th.link("{face[-1]}", "air", th.contact({FILM!r} [W/m^2/K], 2 * pi * {out!r} mm * len))]')
    if ends > 0:
        inner = parts[-1][1] * 1000
        links.append(f'[th.link("{parts[-1][0]}", "air", th.contact({ends!r} [W/m^2/K], '
                     f"2 * pi * (({out!r} mm)^2 - ({inner!r} mm)^2)))]")
    heats = ", ".join(f'th.heat("{name}", {q!r} W)' for name, a, b, k, q, kind in parts if q > 0)
    winding = [p[0] for p in parts].index("winding")
    src = (f"    import std.thermal as th;\n    const len = {LENGTH * 1000!r} mm;\n"
           f"    const links = {' + '.join(links)};\n"
           f"    export const net = th.solve(links, [{heats}], [th.fixed(\"air\", {AIR - 273.15!r} degC)]);\n"
           f'    export const inside = th.temperature(net, "{face[winding]}");\n')
    net = values(wrap(src))
    n = net["net"].fields
    temps = dict(zip(n["nodes"], [t.n for t in n["temperatures"]]))
    out = {p[0]: temps[p[0]] for p in parts if p[5] == "layer"}
    out["winding inside"] = net["inside"].n
    return out


# ------------------------------------------------------------------------------------------ the exact radial solution

def exact(parts=PARTS) -> dict:
    """T(r) = T(b) + q (b^2 - r^2) / 4k + c ln(b / r) in each part, the shaft bore letting no heat through and the
    outside losing all of it through the film; each part's mean by Simpson's rule on r dr."""
    total = sum(p[4] for p in parts)
    t_out = AIR + total / (FILM * 2 * math.pi * parts[-1][2] * LENGTH)
    through = [sum(p[4] for p in parts[:i]) for i in range(len(parts))]  # heat entering each part's inside face
    out = {}
    for (name, a, b, k, q, kind), q_in in reversed(list(zip(parts, through))):
        qv = q / (math.pi * (b * b - a * a) * LENGTH)
        c = (q_in - qv * math.pi * a * a * LENGTH) / (2 * math.pi * LENGTH * k)

        def t(r, t_out=t_out, qv=qv, k=k, b=b, c=c):
            return t_out + qv / (4 * k) * (b * b - r * r) + c * math.log(b / r)

        n = 2000
        s = sum((1 if i in (0, n) else 4 if i % 2 else 2) * t(a + (b - a) * i / n) * (a + (b - a) * i / n)
                for i in range(n + 1)) * (b - a) / n / 3
        out[name] = s * 2 / (b * b - a * a)
        if name == "winding":
            out["winding inside"] = t(a)
        t_out = t(a)
    return out


def worst(got: dict, want: dict) -> tuple:
    """The largest difference of a rise above the air, as a fraction of the rise, and where it is."""
    return max((abs((got[x] - AIR) - (want[x] - AIR)) / (want[x] - AIR), x) for x in COMPARED)


def with_winding_k(factor: float):
    return [(n, a, b, k * factor if n == "winding" else k, q, kind) for n, a, b, k, q, kind in PARTS]


class Exact(unittest.TestCase):
    """Always run: the network against the exact radial solution, and the fault it must catch."""

    def test_network_is_exact_for_a_radial_section(self):
        e, n = exact(), network()
        bad, where = worst(n, e)
        self.assertLess(bad, 1e-7, where)
        # and the shell formula on its own: ln(r2/r1) / (2 pi k L) for the gap
        v = values(wrap("    import std.thermal as th;\n    export const g = th.shell(0.07 [W/m/K], 24 mm, 25 mm, 60 mm);"))
        self.assertAlmostEqual(1 / v["g"].n, math.log(25 / 24) / (2 * math.pi * 0.07 * 0.06), places=9)

    def test_a_planted_fault_fails(self):
        """The network with the winding's conductivity 10% off is caught by the same comparison."""
        e = exact()
        for factor in (0.9, 1.1):
            bad, where = worst(network(with_winding_k(factor)), e)
            self.assertGreater(bad, TOLERANCE, factor)
            self.assertEqual(where, "winding inside")

    def test_heat_behind_a_whole_shell_overstates_the_winding(self):
        """What th.layer is for: the winding's heat put at a node behind the winding's whole shell resistance (the
        way a plain network is often drawn) puts the winding's mean rise above its outside face at Q ln(b/a) / 2 pi
        k L, here 16.4 K against the true 4.8 K; th.layer's is exact."""
        src = """    import std.thermal as th;
    const len = 60 mm;
    const out = [th.link("slot", "air", 10 [W/K])];
    const plain = th.solve([th.link("winding", "slot", th.shell(1.2 [W/m/K], 25 mm, 32 mm, len))] + out,
                           [th.heat("winding", 30 W)], [th.fixed("air", 25 degC)]);
    const layered = th.solve(th.layer("winding", inside: "bore", outside: "slot", k: 1.2 [W/m/K], inner: 25 mm,
                                      outer: 32 mm, length: len) + out, [th.heat("winding", 30 W)], [th.fixed("air", 25 degC)]);
    export const p = th.temperature(plain, "winding") - th.temperature(plain, "slot");
    export const m = th.temperature(layered, "winding") - th.temperature(layered, "slot");"""
        v = values(wrap(src))
        a, b, k = 0.025, 0.032, 1.2
        r2 = ((b * b - a * a) - 2 * a * a * math.log(b / a)) / (4 * math.pi * k * LENGTH * (b * b - a * a))
        r3 = (a ** 4 - b ** 4 + 4 * a * a * b * b * math.log(b / a)) / (8 * math.pi * k * LENGTH * (b * b - a * a) ** 2)
        self.assertAlmostEqual(v["p"].n, 30 * math.log(b / a) / (2 * math.pi * k * LENGTH), delta=1e-6)
        self.assertAlmostEqual(v["m"].n, 30 * (r2 + r3), delta=1e-6)
        # the exact mean of the winding with all its heat leaving outward, by Simpson's rule on its profile
        self.assertAlmostEqual(v["m"].n, exact_mean_rise(a, b, k, 30.0), delta=1e-6)
        self.assertGreater(v["p"].n / v["m"].n, 3.3)


def exact_mean_rise(a, b, k, q, n=2000):
    """A heated annulus with its inside face shut: its mean temperature above its outside face."""
    qv = q / (math.pi * (b * b - a * a) * LENGTH)
    c = -qv * a * a / (2 * k)

    def t(r):
        return qv / (4 * k) * (b * b - r * r) + c * math.log(b / r)

    s = sum((1 if i in (0, n) else 4 if i % 2 else 2) * t(a + (b - a) * i / n) * (a + (b - a) * i / n)
            for i in range(n + 1)) * (b - a) / n / 3
    return s * 2 / (b * b - a * a)


# ------------------------------------------------------------------------------------------ CalculiX

def ccx_command() -> tuple:
    """(command, environment, in_wsl) to run CalculiX, or (None, None, False)."""
    named = os.environ.get("CCX")
    exe = named if named and Path(named).is_file() else shutil.which("ccx")
    if exe:
        here = Path(exe).resolve().parent
        extra = [str(d) for d in (here, here.parent / "mingw-w64" / "bin") if d.is_dir()]  # conda-forge's DLLs
        return [exe], dict(os.environ, PATH=os.pathsep.join(extra + [os.environ.get("PATH", "")])), False
    if sys.platform == "win32" and shutil.which("wsl"):
        try:
            r = subprocess.run(["wsl", "--exec", "sh", "-c", "command -v ccx"], capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return ["wsl", "--exec", "ccx"], None, True
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None, None, False


HAVE = (importlib.util.find_spec("gmsh") is not None and importlib.util.find_spec("numpy") is not None
        and ccx_command()[0] is not None)

# Gmsh's 20-node hexahedron in CalculiX's order: the corners agree, the mid-edge nodes are numbered differently.
# Gmsh's edges 8..19: (0,1) (0,3) (0,4) (1,2) (1,5) (2,3) (2,6) (3,7) (4,5) (4,7) (5,6) (6,7);
# CalculiX's:         (0,1) (1,2) (2,3) (3,0) (4,5) (5,6) (6,7) (7,4) (0,4) (1,5) (2,6) (3,7).
GMSH_TO_CCX = list(range(8)) + [8, 11, 13, 9, 16, 18, 19, 17, 10, 12, 14, 15]
CORNERS = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
EDGES = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
FACES = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]  # CalculiX's F1..F6


def mesh(parts, size: float, layers_along: int):
    """Each part's annulus meshed in quads and swept along the axis into 20-node hexahedra: ({tag: xyz},
    {part: elements in CalculiX's node order})."""
    import gmsh
    import numpy as np

    gmsh.initialize(["-nt", "1"])
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("section")
        occ = gmsh.model.occ
        rings = []
        for _, a, b, *_ in parts:
            ring, _ = occ.cut([(2, occ.addDisk(0, 0, 0, b, b))], [(2, occ.addDisk(0, 0, 0, a, a))])
            rings.append(ring[0][1])
        occ.fragment([(2, rings[0])], [(2, r) for r in rings[1:]])
        occ.synchronize()

        def part_of(tag):
            outer = gmsh.model.getBoundingBox(2, tag)[3]
            return min(range(len(parts)), key=lambda i: abs(parts[i][2] - outer))

        faces = {part_of(t): t for _, t in gmsh.model.getEntities(2)}
        assert len(faces) == len(parts)
        around = max(24, 4 * math.ceil(2 * math.pi * parts[-1][2] / size / 4))
        for _, c in gmsh.model.getEntities(1):
            gmsh.model.mesh.setTransfiniteCurve(c, around + 1)  # the same nodes around every circle
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.Algorithm", 8)
        gmsh.option.setNumber("Mesh.RecombinationAlgorithm", 2)
        gmsh.option.setNumber("Mesh.RecombineAll", 1)
        swept = occ.extrude([(2, faces[i]) for i in range(len(parts))], 0, 0, LENGTH, numElements=[layers_along],
                            recombine=True)
        occ.synchronize()
        volumes = [t for d, t in swept if d == 3]
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.SecondOrderIncomplete", 1)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        nodes = {int(t): tuple(xyz[3 * k:3 * k + 3]) for k, t in enumerate(tags)}
        elements = {}
        for i, v in enumerate(volumes):
            types, _, conn = gmsh.model.mesh.getElements(3, v)
            assert list(types) == [17], f"not all hexahedra: {types}"
            elements[parts[i][0]] = np.array(conn[0], dtype=np.int64).reshape(-1, 20)[:, GMSH_TO_CCX]
    finally:
        gmsh.finalize()
    # the reordering checked: every mid-edge node sits halfway along its edge (straight along the axis, and on the
    # arc around, within the arc's sag)
    for conn in elements.values():
        for e in conn[:50]:
            for m, (p, q) in enumerate(EDGES):
                mid = [(x + y) / 2 for x, y in zip(nodes[int(e[p])], nodes[int(e[q])])]
                assert math.dist(mid, nodes[int(e[8 + m])]) < 0.2 * math.dist(nodes[int(e[p])], nodes[int(e[q])])
    return nodes, elements


def weights(nodes, conn):
    """Each node's share of the integral over the elements (3x3x3 Gauss points on the 20-node serendipity shapes):
    the sum over nodes of weight times temperature is the integral of the FEA's temperature over the volume."""
    import numpy as np

    nat = np.array(CORNERS + [tuple((np.array(CORNERS[p]) + np.array(CORNERS[q])) / 2) for p, q in EDGES], float)
    g, w = [-math.sqrt(0.6), 0.0, math.sqrt(0.6)], [5 / 9, 8 / 9, 5 / 9]
    points = []
    for x, wx in zip(g, w):
        for y, wy in zip(g, w):
            for z, wz in zip(g, w):
                n, d = np.empty(20), np.empty((20, 3))
                for i, (a, b, c) in enumerate(nat):
                    if i < 8:
                        fa, fb, fc = 1 + a * x, 1 + b * y, 1 + c * z
                        s = a * x + b * y + c * z - 2
                        n[i] = fa * fb * fc * s / 8
                        d[i] = [a * fb * fc * (s + fa) / 8, b * fa * fc * (s + fb) / 8, c * fa * fb * (s + fc) / 8]
                    else:
                        ga, gb, gc = (1 - x * x if a == 0 else 1 + a * x), (1 - y * y if b == 0 else 1 + b * y), \
                                     (1 - z * z if c == 0 else 1 + c * z)
                        da, db, dc = (-2 * x if a == 0 else a), (-2 * y if b == 0 else b), (-2 * z if c == 0 else c)
                        n[i] = ga * gb * gc / 4
                        d[i] = [da * gb * gc / 4, ga * db * gc / 4, ga * gb * dc / 4]
                points.append((n, d, wx * wy * wz))
    out = {}
    for e in conn:
        x = np.array([nodes[int(t)] for t in e])
        share = sum(n * abs(np.linalg.det(d.T @ x)) * wt for n, d, wt in points)
        for t, v in zip(e, share):
            out[int(t)] = out.get(int(t), 0.0) + float(v)
    return out


def deck(parts, nodes, elements, ends: float) -> str:
    """The CalculiX input: SI units, each part its own conductivity, heat per volume (BF) in the heated parts, a
    film on the outside (and on the housing's two ends when `ends` is above zero)."""
    out_r = parts[-1][2]
    lines = ["*HEADING", "concentric motor section, std.thermal check (m, W, K)", "*NODE, NSET=NALL"]
    lines += [f"{t}, {x:.12g}, {y:.12g}, {z:.12g}" for t, (x, y, z) in nodes.items()]
    films, eid = [], 0
    for name, a, b, k, q, kind in parts:
        lines.append(f"*ELEMENT, TYPE=DC3D20, ELSET={name.upper()}")
        for e in elements[name]:
            eid += 1
            lines.append(f"{eid}, " + ", ".join(str(int(t)) for t in e[:15]) + ",")
            lines.append(", ".join(str(int(t)) for t in e[15:]))
            for f, corners in enumerate(FACES):
                pts = [nodes[int(e[c])] for c in corners]
                if all(abs(math.hypot(p[0], p[1]) - out_r) < 1e-7 for p in pts):
                    films.append(f"{eid}, F{f + 1}, {AIR:.12g}, {FILM:.12g}")
                elif ends > 0 and name == parts[-1][0] and any(all(abs(p[2] - z) < 1e-9 for p in pts) for z in (0, LENGTH)):
                    films.append(f"{eid}, F{f + 1}, {AIR:.12g}, {ends:.12g}")
    lines.append("*PHYSICAL CONSTANTS, ABSOLUTE ZERO=0.")
    for name, a, b, k, q, kind in parts:
        lines += [f"*MATERIAL, NAME=M_{name.upper()}", "*CONDUCTIVITY", f"{k:.12g}",
                  f"*SOLID SECTION, ELSET={name.upper()}, MATERIAL=M_{name.upper()}"]
    lines += ["*INITIAL CONDITIONS, TYPE=TEMPERATURE", f"NALL, {AIR:.12g}", "*STEP", "*HEAT TRANSFER, STEADY STATE", "*DFLUX"]
    lines += [f"{name.upper()}, BF, {q / (math.pi * (b * b - a * a) * LENGTH):.12g}" for name, a, b, k, q, kind in parts if q > 0]
    lines += ["*FILM"] + films + ["*NODE PRINT, NSET=NALL", "NT", "*END STEP", ""]
    return "\n".join(lines)


def fea(parts=PARTS, ends: float = 0.0, size: float = 0.004, layers_along: int = 1) -> dict:
    """CalculiX's mean temperature (K) of each part, and the winding's inside face's mean."""
    nodes, elements = mesh(parts, size, layers_along)
    cmd, env, _ = ccx_command()
    with tempfile.TemporaryDirectory(prefix="daponte-ccx-", ignore_cleanup_errors=True) as tmp:
        (Path(tmp) / "job.inp").write_text(deck(parts, nodes, elements, ends), encoding="utf-8", newline="\n")
        run = (cmd[:1] + ["--cd", tmp] + cmd[1:]) if cmd[0] == "wsl" else cmd
        r = subprocess.run(run + ["-i", "job"], cwd=tmp, env=env, capture_output=True, text=True, timeout=900)
        dat = Path(tmp) / "job.dat"
        if not dat.is_file():
            raise AssertionError(f"CalculiX failed ({r.returncode}): {(r.stdout + r.stderr)[-600:]}")
        text = dat.read_text(encoding="utf-8", errors="replace")
    temps, reading = {}, False
    for line in text.splitlines():
        w = line.split()
        if line.strip().startswith("temperatures"):
            reading = True
        elif reading and len(w) == 2:
            temps[int(w[0])] = float(w[1])
    assert len(temps) == len(nodes), (len(temps), len(nodes))
    out = {}
    for name, a, b, k, q, kind in parts:
        share = weights(nodes, elements[name])
        if kind == "layer":
            out[name] = sum(temps[t] * s for t, s in share.items()) / sum(share.values())
        if name == "winding":
            face = [temps[t] for t in share if abs(math.hypot(*nodes[t][:2]) - a) < 1e-7]
            out["winding inside"] = sum(face) / len(face)
    return out


@unittest.skipUnless(HAVE, "needs Gmsh and NumPy (pip install gmsh numpy) and CalculiX (ccx on the PATH, CCX=<ccx>, "
                           "or ccx in WSL on Windows)")
class CalculiX(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.radial = fea()  # only the outside cooled: the field is radial
        cls.ended = fea(ends=FILM, layers_along=4)  # the housing's ends cooled too: heat runs along it as well

    def test_fea_matches_the_exact_solution(self):
        bad, where = worst(self.radial, exact())
        self.assertLess(bad, 1e-4, where)

    def test_network_matches_the_fea(self):
        for got, want in ((network(), self.radial), (network(ends=FILM), self.ended)):
            bad, where = worst(got, want)
            self.assertLess(bad, TOLERANCE, where)

    def test_a_planted_fault_fails_against_the_fea(self):
        for factor in (0.9, 1.1):
            bad, where = worst(network(with_winding_k(factor), ends=FILM), self.ended)
            self.assertGreater(bad, TOLERANCE, factor)


if __name__ == "__main__":
    unittest.main()
