"""Roadmap item 191i in the compiler written in Da Ponte: the Onshape feature translator people download
(compiler/src/osregions.dp, osquery.dp and osfeatures.dp) must write the same source as the Python reference
(onshape_features.py) to the byte, and stop at the same feature for the same reason. Both run here on recorded
Onshape answers (the sketches' regions, then the whole translation checked against Onshape's STEP) and on every
feature list test_onshape_features.py writes in Onshape's form. The recorded answers are not in every checkout,
so the tests that need them are skipped where they are missing."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import needs_cad

from daponte import native
from daponte import onshape_features as of

try:
    import cadquery as cq
except ImportError:
    cq = None

ROOT = Path(__file__).resolve().parents[1]
STDLIB = ROOT / "src" / "daponte" / "stdlib"
FIX = ROOT / "tests" / "fixtures" / "onshape"
MORE = Path.home() / ".veyra-work" / "osrec"  # more recorded public Part Studios, where they were recorded


# Parts where the native CAD kernel cannot build a feature the translation writes, which Open CASCADE through
# CadQuery can: the native import stops there instead, and reads the part from its shape as Python does further on.
KERNEL_GAPS: dict = {}


def recorded() -> list:
    """(tag, features, sketches, configuration or None, STEP or None) of each recorded Part Studio here."""
    out, seen = [], set()
    for folder in (FIX, MORE):
        for f in sorted(folder.glob("*_features.json")) if folder.is_dir() else []:
            tag = f.name[: -len("_features.json")]
            sk = folder / f"{tag}_sketches.json"
            if tag in seen or not sk.exists():
                continue
            seen.add(tag)
            cfg = folder / f"{tag}_configuration.json"
            step = folder / f"{tag}.step"
            out.append((tag, f, sk, cfg if cfg.exists() else None, step if step.exists() else None))
    return out


def py_regions(features: dict, sketches: dict) -> list:
    """The regions of each sketch as osfeatures.sketch_regions_text writes them."""
    def loop(lp):
        if isinstance(lp, of.Curve):
            return f"circle {of._num(lp.a[0])} {of._num(lp.a[1])} {of._num(lp.r)} {lp.id}"
        return lp.sketch() + " " + ",".join(lp.ids)

    out = []
    for _fid, sk in of.sketches_of(sketches, features).items():
        out.append("sketch " + sk.name)
        try:
            regs = of.regions(sk, True)
        except of.Stop as e:
            out.append("stop " + str(e))
            continue
        for r in regs:
            out.append("outer " + loop(r.outer))
            out += ["hole " + loop(h) for h in r.holes]
    return "\n".join(out).splitlines()


def py_said(r: tuple) -> str:
    """What translate gave, as the native --os-translate prints it."""
    src, _c, done = r
    return (src + "\nDONE " + done if src is not None else "WHY " + done) + "\n"


@needs_cad
@unittest.skipUnless(shutil.which("g++") and cq is not None, "needs g++ and CadQuery")
class NativeOnshapeTranslator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = native.compiler()
        cls.worker = native.cad_worker()
        if cls.worker is None:
            raise unittest.SkipTest("the native CAD worker is not built here")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def native(self, mode, features, sketches, config=None, step=None, module="onshape_part", part="part", derived=None):
        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        more = []
        if derived is not None:
            d = self.tmp / "derived.json"
            d.write_text(json.dumps(derived), encoding="utf-8")
            more = ["--derived", str(d)]
        r = subprocess.run([str(self.exe), "--os-translate", mode, str(features), str(sketches), str(config or "-"), str(step or "-"),
                            str(STDLIB), "--cad", str(self.worker), "--work", str(work), "--module", module, "--part", part, *more],
                           capture_output=True, text=True, encoding="utf-8", timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.replace("\r\n", "\n")

    def test_recorded_sketches_make_the_same_regions(self):
        tags = recorded()
        if not tags:
            self.skipTest("no recorded Onshape answers here")
        for tag, f, sk, _cfg, _step in tags:
            with self.subTest(tag):
                feats = json.loads(f.read_text(encoding="utf-8"))
                sks = json.loads(sk.read_text(encoding="utf-8"))
                self.assertEqual(self.native("regions", f, sk).splitlines(), py_regions(feats, sks))

    def test_recorded_part_studios_translate_the_same(self):
        tags = [t for t in recorded() if t[4] is not None]
        if not tags:
            self.skipTest("no recorded Onshape answers here")
        for tag, f, sk, cfg, step in tags:
            with self.subTest(tag):
                studio = of.Studio(json.loads(f.read_text(encoding="utf-8")), json.loads(sk.read_text(encoding="utf-8")),
                                   json.loads(cfg.read_text(encoding="utf-8")) if cfg else None)
                want = py_said(of.translate(studio, step, "onshape_part", "part"))
                said = self.native("translate", f, sk, cfg, step)
                if tag in KERNEL_GAPS:
                    self.assertTrue(want.startswith("WHY ") and said.startswith("WHY " + KERNEL_GAPS[tag]), said)
                else:
                    self.assertEqual(said, want)

    def test_every_feature_list_in_onshape_s_form_translates_the_same(self):
        import test_onshape_features as tof

        if not FIX.is_dir():
            self.skipTest("no recorded Onshape answers here")
        seen, differ = [], []
        reference = of.translate

        def both(studio, step, module, part, title=""):
            r = reference(studio, step, module, part, title)
            if title:
                return r
            k = len(seen)
            fj, sj, cj = self.tmp / f"f{k}.json", self.tmp / f"s{k}.json", self.tmp / f"c{k}.json"
            fj.write_text(json.dumps(studio.features), encoding="utf-8")
            sj.write_text(json.dumps(studio.sketches), encoding="utf-8")
            if studio.configuration is not None:
                cj.write_text(json.dumps(studio.configuration), encoding="utf-8")
            derived = None
            if studio.derived or studio.derived_sketches:
                derived = {"derived": {fid: (None if d is None else {"path": d[0], "step": Path(d[1]).as_posix()})
                                       for fid, d in studio.derived.items()},
                           "derived_sketches": studio.derived_sketches}
            said = self.native("translate", fj, sj, cj if studio.configuration is not None else None, step, module, part, derived)
            seen.append(module)
            if said != py_said(r):
                differ.append(f"{module}:\n  Python: {py_said(r)[-300:]}\n  native: {said[-300:]}")
            return r

        with mock.patch.object(of, "translate", both):
            result = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromModule(tof).run(result)
        self.assertGreater(len(seen), 20)
        self.assertEqual(differ, [], f"{len(differ)} of {len(seen)} differ:\n" + "\n".join(differ))


URL = "https://cad.onshape.com/documents/0123456789abcdef01234567/w/89abcdef0123456789abcdef/e/fedcba9876543210fedcba98"


@needs_cad
@unittest.skipUnless(shutil.which("g++") and cq is not None and FIX.is_dir(), "needs g++, CadQuery and the recorded answers")
class NativeOnshapeImport(unittest.TestCase):
    """`daponte import <URL>` in both compilers, with Onshape's recorded answers served in place of the network:
    to Python through a stand-in for urlopen, to the native compiler through a stand-in for curl (DAPONTE_CURL)."""

    @classmethod
    def setUpClass(cls):
        cls.exe = native.compiler()
        cls.worker = native.cad_worker()
        if cls.worker is None:
            raise unittest.SkipTest("the native CAD worker is not built here")
        cls.bin = Path(tempfile.mkdtemp())
        cls.curl = native.build(ROOT / "tests" / "fixtures" / "fakecurl" / "curl.dp", cls.bin, "curl")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.bin, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def recorded_as(self, tag, features):
        """The recorded answers of `tag`, its features as given, in a folder of their own: FOLDER/TAG."""
        base = self.tmp / "answers" / tag
        base.parent.mkdir()
        (base.parent / f"{tag}_features.json").write_text(json.dumps(features), encoding="utf-8")
        for end in ("_sketches.json", "_configuration.json", ".step"):
            if (FIX / f"{tag}{end}").exists():
                shutil.copy(FIX / f"{tag}{end}", base.parent / f"{tag}{end}")
        return base

    def python_import(self, base, out):
        import contextlib
        import io

        from daponte.cli import main

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def answer(req, timeout=None):
            path = req.full_url.split("/api/v10", 1)[1]
            if path.endswith("/features"):
                return Answer(Path(f"{base}_features.json").read_bytes())
            if "/sketches" in path:
                return Answer(Path(f"{base}_sketches.json").read_bytes())
            if path.endswith("/configuration"):
                return Answer(Path(f"{base}_configuration.json").read_bytes())
            if "/translations" in path:
                return Answer(json.dumps({"id": "T1", "requestState": "DONE", "resultExternalDataIds": ["X1"]}).encode())
            if "/externaldata/" in path:
                return Answer(Path(f"{base}.step").read_bytes())
            raise AssertionError(path)

        buf = io.StringIO()
        env = {"ONSHAPE_ACCESS_KEY": "a", "ONSHAPE_SECRET_KEY": "b"}
        with mock.patch("urllib.request.urlopen", answer), mock.patch.dict("os.environ", env), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = main(["import", URL, "--out", str(out)])
        return rc, buf.getvalue()

    def native_import(self, base, out):
        import os

        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        log = self.tmp / "calls.txt"
        env = dict(os.environ, DAPONTE_CURL=str(self.curl), ONSHAPE_ACCESS_KEY="a", ONSHAPE_SECRET_KEY="b",
                   FAKE_ONSHAPE=str(base), FAKE_ONSHAPE_LOG=str(log))
        r = subprocess.run([str(self.exe), "--import", URL, str(STDLIB), "--out", str(out), "--cad", str(self.worker),
                            "--work", str(work)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=1800)
        return r.returncode, r.stdout + r.stderr, log.read_text(encoding="utf-8").split("\n")[:-1]

    def both(self, tag, features):
        base = self.recorded_as(tag, features)
        out = self.tmp / "out" / "bar.dp"
        out.parent.mkdir()
        rc, said = self.python_import(base, out)
        text = out.read_text(encoding="utf-8")
        shutil.rmtree(out.parent)
        out.parent.mkdir()
        nrc, nsaid, calls = self.native_import(base, out)
        self.assertEqual((nrc, nsaid.replace("\r\n", "\n")), (rc, said))
        self.assertEqual(out.read_text(encoding="utf-8"), text)
        return said, calls

    def test_the_bar_is_written_from_its_features(self):
        said, calls = self.both("cnc_table_a", json.loads((FIX / "cnc_table_a_features.json").read_text(encoding="utf-8")))
        self.assertIn("translated from Onshape's feature list (2 features); the rebuild matches Onshape's STEP", said)
        self.assertEqual([c.split(" ")[0] for c in calls], ["GET", "GET", "GET", "POST", "GET"])  # features, sketches, config
        self.assertTrue(calls[1].endswith("/sketches?includeGeometry=true") and calls[2].endswith("/configuration"), calls)

    def test_a_feature_it_cannot_write_falls_back_to_the_shape(self):
        feats = json.loads((FIX / "cnc_table_a_features.json").read_text(encoding="utf-8"))
        feats["features"].append({"btType": "BTMFeature-134", "featureType": "wrap", "name": "Wrap 1",
                                  "featureId": "L1", "parameters": []})
        said, _ = self.both("cnc_table_a", feats)
        self.assertIn("stopped at Wrap 1 (a wrap isn't translated yet); converted from the shape instead: converted", said)


if __name__ == "__main__":
    unittest.main()
