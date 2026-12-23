"""Provenance (spec 7.7): marking where numbers come from, tracking it, refusing synthetic release builds."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, values, wrap

from daponte import provenance, std_cad
from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]


def sources(src: str, name: str) -> list:
    r = check_text(src)
    assert r.ok, [d.render() for d in r.diags]
    sym = next(s for s in r.checker.symbols if s.qualified == name)
    return provenance.sources_of(r.checker, sym)


class Provenance(unittest.TestCase):
    def test_values_pass_through_unchanged(self):
        v = values(wrap('export const m = synthetic(84 g);\n'
                        'export const t = catalog(1.2 [N*m], source: "MG996R datasheet");\n'
                        'export const l = measured(180.4 mm, source: "calipers");'))
        self.assertAlmostEqual(v["m"].n, 0.084)
        self.assertAlmostEqual(v["t"].n, 1.2)
        self.assertAlmostEqual(v["l"].n, 0.1804)

    def test_sources_follow_dependencies(self):
        src = wrap('const mass = synthetic(84 g);\nconst stall = catalog(1.2 [N*m], source: "datasheet");\n'
                   "fn load(m: Mass) -> Torque = torque(m * 9.81 [m/s^2] * 0.2 m);\n"
                   "export const margin = stall - load(mass);\nexport const unrelated = 3 m;")
        kinds = sorted((s.kind, s.label) for s in sources(src, "margin"))
        self.assertEqual(kinds, [("catalog", "datasheet"), ("synthetic", "mass")])
        self.assertEqual(sources(src, "unrelated"), [])

    def test_source_text_is_required(self):
        self.assertEqual(codes(wrap("const t = catalog(1.2 [N*m]);")), ["PROVENANCE_SOURCE_MISSING"])
        self.assertEqual(codes(wrap('const t = measured(1 m, source: "");')), ["PROVENANCE_SOURCE_MISSING"])

    def test_units_still_checked(self):
        self.assertEqual(codes(wrap("const mass: Mass = synthetic(3 m);")), ["TYPE_UNIT_MISMATCH"])

    def test_eval_shows_data_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.dp"
            f.write_text(wrap('export const m = synthetic(84 g);\nexport const twice = m * 2;'), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["eval", str(f)])
        self.assertIn("data: synthetic: m", out.getvalue())

    def test_compiles_to_plain_value(self):
        from daponte import ir
        r = check_text(wrap('export const t = catalog(1.2 [N*m], source: "datasheet");'))
        p = ir.lower(r.checker, [s for s in r.checker.symbols if s.kind == "const"])
        self.assertAlmostEqual(p.constants["t"].value.value, 1.2)

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    # covers: N08 (a target depending on Synthetic data is refused, with the dependency chain)
    def test_release_build_refuses_synthetic_artifacts(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = main(["build", str(ROOT / "examples/forearm/src/arm.dp"), "--release", "--out", tmp])
            written = list(Path(tmp).iterdir())
        self.assertEqual(rc, 1)
        self.assertEqual(written, [])
        self.assertIn("PROVENANCE_POLICY_VIOLATION", err.getvalue())
        self.assertIn("synthetic(0.150 kg)", err.getvalue())

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    def test_release_build_allows_real_data(self):
        # The forearm part alone uses only authored dimensions and a catalog density.
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            rc = main(["build", str(ROOT / "examples/forearm/src/forearm.dp"), "--release", "--out", tmp,
                       "--format", "stl"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
