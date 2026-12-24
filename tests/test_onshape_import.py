"""`daponte import <Onshape Part Studio URL>` (roadmap item 191g): Onshape exports the Part Studio as STEP and lists
its feature tree, and each fillet and chamfer the import writes takes the name it has in Onshape. Checked here
without the network (a handwritten features answer, urllib stood in for); against Onshape itself only when
ONSHAPE_ACCESS_KEY, ONSHAPE_SECRET_KEY and ONSHAPE_TEST_URL are set."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from daponte import onshape
from daponte.onshape import OnshapeError, mm, named_from_tree, parse_url, tree_of

SRC = Path(__file__).resolve().parents[1] / "src"
URL = "https://cad.onshape.com/documents/0123456789abcdef01234567/w/89abcdef0123456789abcdef/e/fedcba9876543210fedcba98"

# The shape of GET /partstudios/.../features: the newer form (fields beside btType) and one feature in the older
# form (fields inside "message"), both of which Onshape has served
FEATURES = {
    "btType": "BTFeatureListResponse-2457",
    "features": [
        {"btType": "BTMFeature-134", "featureType": "newSketch", "name": "Sketch 1", "featureId": "F1",
         "parameters": []},
        {"btType": "BTMFeature-134", "featureType": "extrude", "name": "Extrude 1", "featureId": "F2",
         "parameters": [{"btType": "BTMParameterQuantity-147", "parameterId": "depth", "expression": "12 mm",
                         "value": 0.0, "isInteger": False, "units": ""}]},
        {"btType": "BTMFeature-134", "featureType": "chamfer", "name": "Chamfer 1", "featureId": "F3",
         "parameters": [{"btType": "BTMParameterEnum-145", "parameterId": "chamferType", "enumName": "ChamferType",
                         "value": "EQUAL_OFFSETS"},
                        {"btType": "BTMParameterQuantity-147", "parameterId": "width", "expression": "1 mm"}]},
        {"type": 134, "typeName": "BTMFeature",
         "message": {"featureType": "fillet", "name": "Edge round", "featureId": "F4",
                     "parameters": [{"type": 147, "typeName": "BTMParameterQuantity",
                                     "message": {"parameterId": "radius", "expression": "0.15748031496062992 in"}}]}},
    ],
}

WRITTEN = """        const plain = cad.extrude(cad.rect(60 mm, 40 mm), 12 mm);
        const chamfered_1 = cad.chamfer(plain, edges: "top", size: 1 mm, name: "chamfer_1");
        export const block = cad.fillet(chamfered_1, edges: "vertical", radius: 4 mm, name: "fillet_2");
"""


class Url(unittest.TestCase):
    def test_a_part_studio_url_gives_its_ids(self):
        self.assertEqual(parse_url(URL), ("0123456789abcdef01234567", "w", "89abcdef0123456789abcdef",
                                          "fedcba9876543210fedcba98"))
        self.assertEqual(parse_url(URL.replace("/w/", "/v/") + "?renderMode=0")[1], "v")
        self.assertEqual(parse_url(URL.replace("/w/", "/m/"))[1], "m")
        self.assertTrue(onshape.is_url(URL))
        self.assertFalse(onshape.is_url("part.step"))

    def test_a_url_that_is_not_a_part_studio_is_refused(self):
        with self.assertRaises(OnshapeError):
            parse_url("https://cad.onshape.com/documents/0123/w/4567")
        with self.assertRaises(OnshapeError):
            parse_url("part.step")


class Units(unittest.TestCase):
    def test_lengths_come_out_in_mm(self):
        self.assertEqual(mm("4 mm"), 4.0)
        self.assertEqual(mm("4mm"), 4.0)
        self.assertAlmostEqual(mm("0.25 in"), 6.35)
        self.assertAlmostEqual(mm("0.002 m"), 2.0)
        self.assertAlmostEqual(mm("1.5 cm"), 15.0)
        self.assertAlmostEqual(mm("1 ft"), 304.8)

    def test_a_variable_or_formula_is_no_size(self):
        self.assertIsNone(mm("#radius"))
        self.assertIsNone(mm("2 * 3 mm"))
        self.assertIsNone(mm("30 deg"))


class Features(unittest.TestCase):
    def test_each_feature_with_its_type_and_size(self):
        tree = tree_of(FEATURES, Path("x.step"))
        self.assertEqual([(n, k) for n, k, _ in tree.features],
                         [("Sketch 1", "newSketch"), ("Extrude 1", "extrude"), ("Chamfer 1", "chamfer"),
                          ("Edge round", "fillet")])
        sizes = {n: s for n, _, s in tree.features}
        self.assertEqual(sizes["Chamfer 1"], [1.0])
        self.assertAlmostEqual(sizes["Edge round"][0], 4.0, places=9)
        self.assertEqual(sizes["Extrude 1"], [])  # only fillet and chamfer sizes are read

    def test_each_round_takes_the_onshape_name_of_its_kind_and_size(self):
        text, done = named_from_tree(WRITTEN, tree_of(FEATURES, Path("x.step")))
        # a Da Ponte feature name is a plain name, so the spaces in Onshape's names become underscores
        self.assertEqual(done, [("chamfer_1", "Chamfer_1"), ("fillet_2", "Edge_round")])
        self.assertIn('size: 1 mm, name: "Chamfer_1")', text)
        self.assertIn('radius: 4 mm, name: "Edge_round")', text)

    def test_a_round_no_feature_matches_keeps_its_name(self):
        off = json.loads(json.dumps(FEATURES).replace('"1 mm"', '"1.01 mm"').replace("0.15748031496062992 in",
                                                                                      "4.01 mm"))
        text, done = named_from_tree(WRITTEN, tree_of(off, Path("x.step")))
        self.assertEqual((text, done), (WRITTEN, []))


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Flow(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.polls = 0

    def _open(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url, dict(req.header_items())))
        path = req.full_url.split("/api/v10", 1)[1]
        if path.endswith("/features"):
            return _Answer(json.dumps(FEATURES).encode())
        if path.endswith("/translations") and req.get_method() == "POST":
            self.assertEqual(json.loads(req.data)["formatName"], "STEP")
            return _Answer(json.dumps({"id": "T1", "requestState": "ACTIVE"}).encode())
        if path == "/translations/T1":
            self.polls += 1
            done = self.polls >= 2
            return _Answer(json.dumps({"id": "T1", "requestState": "DONE" if done else "ACTIVE",
                                       "resultExternalDataIds": ["X9"] if done else []}).encode())
        if path.endswith("/externaldata/X9"):
            return _Answer(b"ISO-10303-21;\nEND-ISO-10303-21;\n")
        raise AssertionError(path)

    def test_features_then_step_export_poll_and_download(self):
        client = onshape.Client(access="AK", secret="SK")
        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", self._open), \
                mock.patch("time.sleep"):
            step = Path(d) / "sub" / "part.step"
            tree = onshape.feature_tree(URL, step, client)
            self.assertEqual(step.read_bytes(), b"ISO-10303-21;\nEND-ISO-10303-21;\n")
        self.assertEqual(tree.step, step)
        self.assertEqual(len(tree.features), 4)
        methods = [(m, u.split("/api/v10", 1)[1]) for m, u, _ in self.calls]
        did, wvm, wvmid, eid = parse_url(URL)
        studio = f"/partstudios/d/{did}/{wvm}/{wvmid}/e/{eid}"
        self.assertEqual(methods, [("GET", studio + "/features"), ("POST", studio + "/translations"),
                                   ("GET", "/translations/T1"), ("GET", "/translations/T1"),
                                   ("GET", f"/documents/d/{did}/externaldata/X9")])
        auth = {h.lower(): v for h, v in self.calls[0][2].items()}["authorization"]
        self.assertEqual(auth, "Basic QUs6U0s=")  # base64 of AK:SK

    def test_a_failed_export_says_so(self):
        def failed(req, timeout=None):
            if req.full_url.endswith("/translations"):
                return _Answer(json.dumps({"id": "T1", "requestState": "FAILED", "failureReason": "no parts"}).encode())
            return _Answer(json.dumps(FEATURES).encode())

        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", failed):
            with self.assertRaisesRegex(OnshapeError, "no parts"):
                onshape.feature_tree(URL, Path(d) / "p.step", onshape.Client(access="a", secret="b"))

    def test_refused_keys_are_named_but_not_shown(self):
        def refused(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        with mock.patch("urllib.request.urlopen", refused):
            with self.assertRaises(OnshapeError) as got:
                onshape.Client(access="zq7access", secret="zq7secret").features("a", "w", "b", "c")
        self.assertIn("ONSHAPE_ACCESS_KEY", str(got.exception))
        self.assertNotIn("zq7", str(got.exception))

    def test_no_keys_says_how_to_make_them(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ONSHAPE_")}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(OnshapeError, "My account > Developer > API keys.*ONSHAPE_ACCESS_KEY.*ONSHAPE_SECRET_KEY"):
                onshape.Client()

    def test_the_cli_reports_missing_keys(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ONSHAPE_")}
        env.update(PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8")
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "daponte", "import", URL, "--out", str(Path(d) / "p.dp")],
                               env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("My account > Developer > API keys", r.stderr)


@unittest.skipUnless(os.environ.get("ONSHAPE_ACCESS_KEY") and os.environ.get("ONSHAPE_SECRET_KEY")
                     and os.environ.get("ONSHAPE_TEST_URL"), "needs Onshape API keys and ONSHAPE_TEST_URL")
class ThroughOnshape(unittest.TestCase):
    """ONSHAPE_TEST_URL: a Part Studio with one extruded block and one fillet on it."""

    def test_an_onshape_fillet_arrives_with_its_name(self):
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8", DAPONTE_EVAL="python")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "block.dp"
            r = subprocess.run([sys.executable, "-m", "daponte", "import", os.environ["ONSHAPE_TEST_URL"], "--out",
                                str(out)], env=env, capture_output=True, text=True, timeout=900)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("features in Onshape's tree", r.stdout)
            # written from Onshape's feature list (191i), or else from the shape with the fillet renamed
            self.assertRegex(r.stdout, r"translated from Onshape's feature list|fillet_\d+ is .+ in Onshape")
            self.assertRegex(r.stdout, "the rebuild matches (the file|Onshape's STEP)")


if __name__ == "__main__":
    unittest.main()
