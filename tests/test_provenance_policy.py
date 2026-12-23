"""Provenance completion (spec 7.7): fitted/inferred sources, wrapper types, unwrapping, policies and waivers."""

import contextlib
import io
import json
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import check_text, codes, wrap

from daponte import provenance as pv
from daponte.cli import main
from daponte.driver import check_file


def sources(src: str, name: str) -> str:
    r = check_text(wrap(src))
    assert r.ok, [d.render() for d in r.diags]
    sym = next(s for s in r.checker.symbols if s.qualified == name)
    return pv.summary(pv.sources_of(r.checker, sym))


class Markers(unittest.TestCase):
    def test_fitted_inferred_and_conditions(self):
        self.assertEqual(sources('const kp = fitted(0.42, from: "bench", source: "step response 11-20");', "kp"),
                         "fitted (bench): step response 11-20")
        self.assertEqual(sources('const mu = inferred(0.3, rule: "default PLA friction");', "mu"),
                         "inferred: default PLA friction")
        self.assertEqual(sources('const s = catalog(1.2 [N*m], source: "datasheet rev C", at: 7.4 V);', "s"),
                         "catalog: datasheet rev C (at 7.4 V)")

    def test_kinds_sit_side_by_side_never_ranked(self):
        src = ('const a = synthetic(50 g);\nconst b = measured(84 g, source: "scale");\n'
               'const k = fitted(2, from: "sim", source: "sim run");\nconst total = (a + b) * k;')
        self.assertEqual(sources(src, "total"), "synthetic: a · measured: scale · fitted (sim): sim run")

    def test_marker_mistakes(self):
        self.assertEqual(codes(wrap('const k = fitted(1, from: "moon", source: "x");')), ["PROVENANCE_SOURCE_MISSING"])
        self.assertEqual(codes(wrap('const k = fitted(1, source: "x");')), ["PROVENANCE_SOURCE_MISSING"])
        self.assertEqual(codes(wrap("const m = inferred(1);")), ["PROVENANCE_SOURCE_MISSING"])
        self.assertEqual(codes(wrap('const s = catalog(1 V, source: "d", at: "hot");')), ["TYPE_MISMATCH"])


class Wrappers(unittest.TestCase):
    BASE = ('const stall: Catalog<Torque> = catalog(1.2 [N*m], source: "datasheet");\n'
            'const mass: Measured<Mass> = measured(84 g, source: "scale");\n'
            'const kp: Fitted<Scalar, from: bench> = fitted(0.4, from: "bench", source: "tuning");\n'
            "const len: Authored<Length> = 3 mm;\nconst guess = synthetic(50 g);\n")

    def test_matching_wrappers(self):
        self.assertEqual(codes(wrap(self.BASE)), [])
        self.assertEqual(sources(self.BASE + "const t: Torque = stall;", "t"), "catalog: datasheet")

    def test_mismatches_name_what_the_value_rests_on(self):
        r = check_text(wrap(self.BASE + "const bad: Measured<Mass> = guess;"))
        self.assertEqual(r.diags.codes(), ["PROVENANCE_MISMATCH"])
        self.assertIn("rests on synthetic: guess", r.diags.items[0].message)
        self.assertEqual(codes(wrap(self.BASE + "const b: Fitted<Scalar, from: hardware> = kp;")), ["PROVENANCE_MISMATCH"])
        self.assertEqual(codes(wrap(self.BASE + "const b: Authored<Mass> = mass;")), ["PROVENANCE_MISMATCH"])
        self.assertEqual(codes(wrap(self.BASE + "const b: Catalog<Mass> = stall;")), ["TYPE_UNIT_MISMATCH"])

    def test_wrapper_forms(self):
        self.assertEqual(codes(wrap("fn f(x: Catalog<Torque>) -> Torque = x;")), ["TYPE_INVALID"])
        self.assertEqual(codes(wrap('const k: Fitted<Scalar, from: moon> = 1;')), ["TYPE_INVALID"])
        self.assertEqual(codes(wrap('const k: Catalog<Scalar, from: sim> = 1;')), ["TYPE_INVALID"])


class Unwrap(unittest.TestCase):
    def test_unwrap_cuts_the_chain_and_records_why(self):
        src = ('const guess = synthetic(50 g);\nconst total = guess + 10 g;\n'
               'const clean = unwrap_provenance(total, reason: "placeholder reviewed by hand");\n'
               "const later = clean * 2;")
        self.assertEqual(sources(src, "later"), "inferred: unwrapped: placeholder reviewed by hand")
        self.assertEqual(codes(wrap("const a = synthetic(1 g);\nconst c = unwrap_provenance(a);")),
                         ["PROVENANCE_SOURCE_MISSING"])


MANIFEST = """
[package]
name = "bot"
version = "0.1.0"
edition = "robotics-1"
entry = "src/arm.dp"
"""

ARM = """
module arm {
    frame base;
    export const link_mass = synthetic(0.15 kg);
    export const kp = KP;
    export @mechanics module m {
        import std.mechanics as mech;
        export const robot = mech.chain(base: base, joints: [
            mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg,
                          upper: 90 deg, mass: link_mass)
        ], tool: [0 mm, 0 mm, 100 mm]);
    }
}
"""


class Policies(unittest.TestCase):
    def project(self, policy: str, kp: str = 'fitted(0.4, from: "bench", source: "tuning 11-20")'):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "src").mkdir()
        (root / "daponte.toml").write_text(MANIFEST + textwrap.dedent(policy), encoding="utf-8")
        (root / "src/arm.dp").write_text(ARM.replace("KP", kp), encoding="utf-8")
        return root

    def build(self, root: Path, *flags: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["build", str(root / "src/arm.dp"), "--out", str(root / "build"), *flags])
        return rc, out.getvalue()

    POLICY = """
    [provenance.release]
    forbid = ["synthetic"]

    [[provenance.release.require]]
    values = ["kp"]
    allowed = ["fitted:bench", "fitted:hardware"]
    """
    WAIVER = """
    [[provenance.release.waiver]]
    value = "link_mass"
    allow = "synthetic"
    reason = "link not built yet; weigh it before deployment"
    expires = EXPIRES
    """

    def test_forbid_without_waiver(self):
        rc, text = self.build(self.project(self.POLICY), "--release")
        self.assertEqual(rc, 1)
        self.assertIn("PROVENANCE_POLICY_VIOLATION", text)
        self.assertIn("link_mass", text)
        self.assertFalse((self.project(self.POLICY) / "build").exists())

    def test_scoped_waiver_is_used_and_recorded(self):
        root = self.project(self.POLICY + self.WAIVER.replace("EXPIRES", "2099-01-01"))
        rc, text = self.build(root, "--release")
        self.assertEqual(rc, 0, text)
        self.assertIn("waiver used (release): link_mass may be synthetic", text)
        record = json.loads((root / "build/provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(record["policy"], "release")
        self.assertEqual(record["waivers_used"][0]["reason"], "link not built yet; weigh it before deployment")
        self.assertEqual(record["waivers_used"][0]["applied_to"], ["m.robot"])

    def test_expired_waiver_no_longer_applies(self):
        root = self.project(self.POLICY + self.WAIVER.replace("EXPIRES", "2001-01-01"))
        rc, text = self.build(root, "--release")
        self.assertEqual(rc, 1)
        self.assertIn("expired on 2001-01-01", text)

    def test_required_fitting_source(self):
        root = self.project(self.POLICY + self.WAIVER.replace("EXPIRES", "2099-01-01"),
                            kp='fitted(0.4, from: "sim", source: "sim sweep")')
        rc, text = self.build(root, "--release")
        self.assertEqual(rc, 1)
        self.assertIn("'kp' rests on fitted (sim): sim sweep; policy 'release' allows only fitted (bench), "
                      "fitted (hardware)", text)
        root = self.project(self.POLICY + self.WAIVER.replace("EXPIRES", "2099-01-01"), kp="0.4")
        rc, text = self.build(root, "--release")
        self.assertIn("rests only on authored values", text)

    def test_named_policy_and_malformed_policies(self):
        root = self.project('[provenance.bench]\nforbid = ["synthetic", "fitted:sim"]\n')
        rc, text = self.build(root, "--policy", "bench")
        self.assertEqual(rc, 1)
        self.assertIn("policy 'bench' forbids synthetic", text)
        rc, text = self.build(root, "--policy", "flight")
        self.assertIn("declares no [provenance.flight] policy", text)
        bad = self.project('[provenance.release]\nforbid = ["made_up"]\n')
        self.assertIn("PROVENANCE_POLICY_INVALID", check_file(bad / "src/arm.dp").diags.codes())
        bad = self.project('[[provenance.release.waiver]]\nvalue = "link_mass"\nallow = "synthetic"\n')
        self.assertIn("PROVENANCE_POLICY_INVALID", check_file(bad / "src/arm.dp").diags.codes())


if __name__ == "__main__":
    unittest.main()
