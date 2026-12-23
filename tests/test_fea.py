"""std.fea (roadmap item 88): structural FEA through Gmsh and CalculiX, validated against beam theory,
with loads on named features, mesh-convergence evidence, and checks that refuse to pass unconverged numbers.
Skipped when CadQuery, Gmsh or CalculiX is missing."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap, needs_cad

from daponte import std_fea

OK, WHY = std_fea.available()

E, L, B, H, P = 68.9e9, 0.100, 0.010, 0.010, 100.0  # 6061-T6 cantilever, 100 N tip load
I = B * H ** 3 / 12


def model(study: str, part: str = 'mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, 10 mm]), x: 50 mm), '
                                  'mat.named("6061-t6"))') -> str:
    return wrap(f"""export @cad module parts {{
    import std.cad as cad;
    import std.material as mat;
    export const bar = {part};
    const plate = cad.extrude(cad.rect(80 mm, 30 mm), 6 mm);
    export const lug = mat.assign(cad.hole(plate, x: 25 mm, y: 0 mm, diameter: 10 mm, name: "pin"),
                                  mat.named("6061-t6"));
}}
export @test module check {{
    import std.fea as fea;
    {study}
}}""")


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


CANT = ('export const beam = fea.static(part: parts.bar, supports: ["-x"], '
        'loads: [fea.force(on: "+x", force: [0 N, 0 N, -100 N])], mesh: 5 mm, levels: 3);')


class Statics(unittest.TestCase):
    @needs_cad
    def test_static_checks_without_tools(self):
        self.assertEqual(check_text(model(CANT.replace('["-x"]', '[]'))).diags.codes(), ["TYPE_INVALID"])
        self.assertEqual(check_text(model(CANT.replace('on: "+x"', 'on: "handle"'))).diags.codes(),
                         ["FEA_SELECTION_INVALID"])
        self.assertEqual(check_text(model(CANT.replace('force: [0 N, 0 N, -100 N]', 'force: [0 mm, 0 mm, 1 mm]')))
                         .diags.codes(), ["TYPE_MISMATCH"])


@unittest.skipUnless(OK, WHY)
class Validation(unittest.TestCase):
    def test_cantilever_deflection_matches_beam_theory(self):
        v = values(model(CANT + " export const ok = fea.check(beam, min_safety: 2);"))
        expect = P * L ** 3 / (3 * E * I)
        self.assertAlmostEqual(v["check.beam"].daponte_member("max_displacement").n, expect, delta=0.01 * expect)
        # the clamped corners are a stress singularity: the check refuses to pass on that number
        self.assertEqual(v["check.ok"].status, "unknown")
        self.assertIn("stress singularity", v["check.ok"].message)
        self.assertIn("meshes 5 mm", v["check.beam"].report())

    def test_first_bending_frequency(self):
        v = values(model('export const m = fea.modal(part: parts.bar, supports: ["-x"], modes: 1, mesh: 5 mm, '
                         'levels: 2);'))
        rho_a = 2700 * B * H
        expect = 1.875104 ** 2 / (2 * math.pi) * math.sqrt(E * I / (rho_a * L ** 4))
        self.assertAlmostEqual(v["check.m"].daponte_member("first").n, expect, delta=0.02 * expect)
        self.assertTrue(v["check.m"].converged)

    def test_load_on_a_named_feature(self):
        v = values(model('export const s = fea.static(part: parts.lug, supports: ["-x"], '
                         'loads: [fea.force(on: "pin", force: [2000 N, 0 N, 0 N])], mesh: 4 mm, levels: 2, '
                         'tolerance: 0.5);\n    export const ok = fea.check(s, min_safety: 1.5);'))
        s = v["check.s"]
        self.assertGreater(s.max_stress(), 5e6)  # the pin load reaches the part through the bore
        self.assertLess(s.max_stress(), 276e6)
        self.assertIn(v["check.ok"].status, ("pass", "unknown"))

    def test_material_needs_elastic_constants(self):
        part = ('mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, 10 mm]), x: 50 mm), '
                'mat.material(name: "mystery", density: 2 [g/cm^3]))')
        self.assertEqual(codes(model(CANT, part=part)), ["FEA_MATERIAL_INCOMPLETE"])



@unittest.skipUnless(OK, WHY)
class PressureThermalFatigue(unittest.TestCase):
    BAR = 'part: parts.bar, supports: ["-x"], mesh: 5 mm, levels: 2, tolerance: 0.3'

    def test_pressure_pushes_into_the_face(self):
        v = values(model(f'export const p = fea.static({self.BAR}, loads: [fea.pressure(on: "+x", pressure: 1 MPa)]);\n'
                         f'    export const f = fea.static({self.BAR}, loads: [fea.force(on: "+x", '
                         'force: [-100 N, 0 N, 0 N])]);'))
        p, f = v["check.p"], v["check.f"]  # 1 MPa on 100 mm^2 = 100 N pushing in -x
        self.assertAlmostEqual(p.fine.extra["disp"], f.fine.extra["disp"], delta=1e-6)
        self.assertAlmostEqual(p.fine.extra["disp"], 100 * 100 / (68900 * 100), delta=0.03 * 0.00145)

    def test_temperatures_and_thermal_growth(self):
        v = values(model('export const t = fea.thermal(part: parts.bar, temperatures: [fea.temperature(on: "-x", '
                         'value: 20 degC), fea.temperature(on: "+x", value: 120 degC)], mesh: 5 mm, levels: 2);\n'
                         '    export const g = fea.thermal(part: parts.bar, supports: ["-x"], reference: 20 degC, '
                         'temperatures: [fea.temperature(on: "-x", value: 120 degC), fea.temperature(on: "+x", '
                         'value: 120 degC)], mesh: 5 mm, levels: 2, tolerance: 0.5);\n'
                         '    export const hot = t.max_temperature;'))
        self.assertAlmostEqual(v["check.hot"].n, 393.15, places=3)
        self.assertIn("temperatures only", v["check.t"].report())
        free = 23.6e-6 * 100 * 100  # alpha * dT * L, mm
        self.assertAlmostEqual(v["check.g"].fine.extra["disp"], free, delta=0.03 * free)

    def test_fatigue_on_converged_load_cases(self):
        v = values(model('export const pull = fea.static(part: parts.bar, supports: ["-x"], loads: [fea.force(on: "+x", '
                         'force: [3000 N, 0 N, 0 N])], mesh: 5 mm, levels: 3, tolerance: 0.15);\n'
                         '    export const life = fea.fatigue(alternating: pull, min_safety: 2);\n'
                         '    export const harsh = fea.fatigue(alternating: pull, mean: pull, min_safety: 2, '
                         'criterion: "goodman", factor: 0.7);'))
        self.assertEqual(v["check.life"].status, "pass")
        self.assertIn("goodman", v["check.life"].message)
        self.assertEqual(v["check.harsh"].status, "fail")
        self.assertIn("Marin factor 0.7", v["check.harsh"].message)
        bad = values(model(CANT + ' export const f = fea.fatigue(alternating: beam, min_safety: 2);'))
        self.assertEqual(bad["check.f"].status, "unknown")  # not converged: no verdict


class SolverChoice(unittest.TestCase):
    """CalculiX's direct solver is the fastest while its factorised matrix fits in memory; a model that would take
    more than half the memory free is solved iteratively instead (about twice as slow on the compressor wheel it was
    measured on, at a quarter of the memory, the same stresses to 0.03%)."""

    def with_free(self, gb):
        saved = list(std_fea._FREE)
        std_fea._FREE[:] = [gb]
        self.addCleanup(lambda: std_fea._FREE.__setitem__(slice(None), saved))

    def test_small_models_are_solved_directly(self):
        self.with_free(15.0)
        self.assertEqual(std_fea._solver_for(93_000, "static"), "direct")   # about 4.4 GB
        self.assertEqual(std_fea._solver_for(5_000, "static"), "direct")

    def test_a_model_past_half_the_memory_goes_iterative(self):
        self.with_free(15.0)
        self.assertEqual(std_fea._solver_for(290_000, "static"), "iterative")  # about 15 GB directly
        self.with_free(64.0)
        self.assertEqual(std_fea._solver_for(290_000, "static"), "direct")

    def test_only_a_static_step_can(self):
        self.with_free(1.0)
        self.assertEqual(std_fea._solver_for(290_000, "f:3"), "direct")
        self.assertEqual(std_fea._solver_for(290_000, "thermal"), "direct")

    def test_unknown_memory_keeps_the_direct_solver(self):
        self.with_free(None)
        self.assertEqual(std_fea._solver_for(10_000_000, "static"), "direct")

    def test_the_input_names_the_solver(self):
        import tempfile
        from pathlib import Path

        mesh = {"nodes": {k: (float(k), 0.0, 0.0) for k in range(1, 11)}, "tets": [list(range(1, 11))]}
        ids = {k: k for k in range(1, 11)}
        with tempfile.TemporaryDirectory() as tmp:
            for solver, line in (("direct", "*STATIC"), ("iterative", "*STATIC, SOLVER=ITERATIVE CHOLESKY")):
                f = Path(tmp) / f"{solver}.inp"
                std_fea._write_inp(f, mesh, ids, {1}, {}, (70000.0, 0.33, 2.7e-9), "static", solver=solver)
                self.assertIn(line, f.read_text(encoding="ascii").split(chr(10)))

    @unittest.skipUnless(OK, WHY)
    def test_an_iterative_solve_gives_the_direct_answer(self):
        self.with_free(0.001)  # so little memory that every static study is solved iteratively
        std_fea._CACHE.clear()
        self.addCleanup(std_fea._CACHE.clear)
        v = values(model(CANT))
        fine = v["check.beam"].fine
        self.assertAlmostEqual(fine.extra["disp"], 100 * 100 ** 3 / (3 * 68900 * (10 * 10 ** 3 / 12)), delta=0.03 * 0.58)


if __name__ == "__main__":
    unittest.main()


class SolverCutOff(unittest.TestCase):
    """The solver's time limit and a solver cut off from outside (item 177h): no CalculiX needed."""

    def test_the_time_limit_holds_when_a_child_keeps_the_output_open(self):
        # the solver starts a child that outlives it holding stdout, as WSL's processes did when WSL went away
        # under CalculiX (subprocess.run's timeout then waited on the pipe for eight hours)
        import sys
        import tempfile
        import time
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # the orphan holds ccx.err a while
            fake = Path(tmp) / "fake_ccx.py"
            fake.write_text("import subprocess, sys, time\n"
                            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                            "time.sleep(120)\n", encoding="utf-8")
            job = Path(tmp) / "job"
            job.mkdir()
            with mock.patch.object(std_fea, "ccx", lambda: [sys.executable, str(fake)]), \
                    mock.patch.object(std_fea, "SOLVE_LIMIT_S", 2):
                t = time.time()
                with self.assertRaises(std_fea.FeaError) as e:
                    std_fea._run(job)
                self.assertLess(time.time() - t, 60)
            self.assertIn("did not finish within", str(e.exception))

    def test_what_counts_as_cut_off(self):
        self.assertIn("out of memory", std_fea._lost(137, "", False))
        self.assertIn("WSL stopped", std_fea._lost(0xFFFFFFFF, "", True))
        self.assertIn("WSL stopped", std_fea._lost(1, "The Windows Subsystem for Linux instance has terminated.", True))
        self.assertIsNone(std_fea._lost(1, "*ERROR in ccx: no elements", True))  # CalculiX's own failure
        self.assertIsNone(std_fea._lost(0xFFFFFFFF, "", False))  # not under WSL

    def test_a_direct_solve_cut_off_is_tried_again_iteratively(self):
        from pathlib import Path
        from unittest import mock

        asked, runs = [], []

        def run(job):
            runs.append(asked[-1])
            if len(runs) == 1:
                raise std_fea.SolverLost("FEA_SOLVER_FAILED", "WSL stopped while CalculiX was solving")
            return "dat"

        with mock.patch.object(std_fea, "_run", run):
            self.assertEqual(std_fea._solve(Path("."), asked.append, "static", "direct"), "dat")
            self.assertEqual(asked, ["direct", "iterative"])
            asked.clear(), runs.clear()
            with self.assertRaises(std_fea.SolverLost):  # a frequency step has no iterative solver
                std_fea._solve(Path("."), asked.append, "f:6", "direct")
