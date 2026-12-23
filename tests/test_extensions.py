"""Extension packages and backends (roadmap item 72; spec 14): the sample tendon-routing package (its plugin written
in Da Ponte, and the legacy Python form), explicit
activation pinned to the plugin's content, reserved names, descriptor checks, and backend lowering that
never leaves a partial artifact. Each test works on a fresh copy of examples/tendon_routing."""

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src/ on the path)
from daponte.cli import main
from daponte.driver import check_file, evaluate

SIDES = (["--python"], []) if not os.environ.get("DAPONTE_PYTHON_ONLY") else (["--python"],)
SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tendon_routing"


class Extensions(unittest.TestCase):
    """The sample package, whose plugin is written in Da Ponte (plugin/routing.dp)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pkg = self.tmp / "tendon"
        shutil.copytree(SAMPLE, self.pkg)
        self.hand = self.pkg / "tests" / "hand" / "src" / "hand.dp"
        self.plugin = self.pkg / "plugin" / "routing.dp"
        self.old_home = os.environ.get("DAPONTE_HOME")
        os.environ["DAPONTE_HOME"] = str(self.tmp / "home")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("DAPONTE_HOME", None)
        else:
            os.environ["DAPONTE_HOME"] = self.old_home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(list(args))
        return rc, out.getvalue()

    def activate(self):
        rc, text = self.cli("extension", "activate", "tendon", str(self.hand.parent.parent), "--python")
        self.assertEqual(rc, 0, text)

    def codes(self, src: str | None = None) -> list:
        if src is not None:
            self.hand.write_text(src, encoding="utf-8")
        r = check_file(self.hand)
        if r.ok:
            evaluate(r)
        return r.diags.codes()

    def edit(self, path: Path, old: str, new: str):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    # ---------------------------------------------------------------- activation (14.4)

    def test_a_dependency_alone_never_runs_the_plugin(self):
        self.assertEqual(self.codes(), ["EXTENSION_NOT_ACTIVATED"])
        rc, text = self.cli("extension", "list", str(self.hand.parent.parent), "--python")
        self.assertIn("tendon 0.1.0: not activated", text)
        self.assertIn("writes build artifacts", text)

    def test_activated_extension_checks_and_evaluates(self):
        self.activate()
        r = check_file(self.hand)
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        ev = evaluate(r)
        vals = {s.qualified: v for s, v in ev.values}
        self.assertAlmostEqual(vals["finger.length"].n, 0.0710983, places=6)
        self.assertAlmostEqual(vals["finger.stretch"].n, vals["finger.length"].n * 20 / 1800)
        g = vals["finger.flexor"].fields["guides"]
        self.assertEqual(getattr(g, "n", g), 1)

    def test_a_build_names_the_plugin_it_ran_even_once_the_file_is_gone(self):
        from daponte import extensions

        self.activate()
        self.assertTrue(check_file(self.hand).ok)  # loads the plugin
        before = extensions.backend_ids()
        self.assertIn("tendon-0.1.0-", before)
        self.plugin.unlink()  # the file goes; the code that ran is still the code it was
        self.assertEqual(extensions.backend_ids(), before)

    def test_a_mistake_in_the_plugin_is_reported_in_the_plugin(self):
        self.edit(self.plugin, "return route.length * tension / stiffness;", "return route.length * tension;")
        self.activate()
        r = check_file(self.hand)
        self.assertFalse(r.ok)
        d = [d for d in r.diags if d.severity.name == "ERROR"][0]
        self.assertIn("routing.dp", d.render())

    def test_a_changed_plugin_needs_activating_again(self):
        self.activate()
        self.edit(self.plugin, "; profile ", "; for profile ")
        r = check_file(self.hand)
        self.assertEqual(r.diags.codes(), ["EXTENSION_NOT_ACTIVATED"])
        self.assertIn("changed since it was activated", r.diags.items[0].message)
        self.activate()
        self.assertEqual(self.codes(), [])
        rc, text = self.cli("extension", "deactivate", "tendon", str(self.hand.parent.parent), "--python")
        self.assertIn("deactivated", text)
        self.assertEqual(self.codes(), ["EXTENSION_NOT_ACTIVATED"])

    # ---------------------------------------------------------------- the domain keeps core checks (14.1)

    def test_domain_rules_and_core_rules_both_apply(self):
        self.activate()
        src = self.hand.read_text(encoding="utf-8")
        self.assertEqual(self.codes(src.replace("export @mechanics module finger", "export @motion module finger")),
                         ["DOMAIN_CAPABILITY_REQUIRED"])
        self.assertEqual(self.codes(src.replace("max_bend: 30 deg", "max_bend: 5 deg")), ["REQUIREMENT_FAILED"])
        self.assertEqual(self.codes(src.replace("tr.stretch(flexor", "tr.stretch(3 mm")), ["GENERIC_MISMATCH"])

    def test_units_are_the_languages_own(self):
        self.activate()
        src = self.hand.read_text(encoding="utf-8")
        codes = self.codes(src.replace("tension: 20 N", "tension: 20 mm"))
        self.assertEqual(len(codes), 1)
        self.assertIn(codes[0], ("TYPE_MISMATCH", "TYPE_UNIT_MISMATCH"))

    # ---------------------------------------------------------------- descriptor and names (14.1-14.2)

    def test_names_cannot_escape_the_package(self):
        manifest = self.pkg / "daponte.toml"
        self.edit(manifest, 'annotation = "mechanics"', 'annotation = "tendon"')
        self.assertIn("MANIFEST_INVALID", self.codes())
        self.edit(manifest, 'annotation = "tendon"', 'annotation = "mechanics"')
        self.edit(manifest, 'namespaces = ["routing"]', 'namespaces = ["std.cad"]')
        self.assertIn("MANIFEST_INVALID", self.codes())

    def test_descriptor_is_checked(self):
        self.edit(self.plugin, "export @mechanics module routing", "export @motion module routing")
        self.activate()
        r = check_file(self.hand)
        self.assertEqual(r.diags.codes(), ["EXTENSION_DESCRIPTOR_INVALID"])
        self.assertIn("must be @mechanics", r.diags.items[0].message)
        self.edit(self.plugin, "export @motion module routing", "export @mechanics module paths")
        self.activate()
        r = check_file(self.hand)
        self.assertEqual(r.diags.codes(), ["EXTENSION_DESCRIPTOR_INVALID"])
        self.assertIn("no exported module 'routing'", r.diags.items[0].message)

    def test_language_versions_are_checked(self):
        self.edit(self.pkg / "daponte.toml", 'language = ">=0.5, <1.0"', 'language = ">=9.0"')
        self.activate()
        self.assertEqual(self.codes(), ["EXTENSION_INCOMPATIBLE"])

    # ---------------------------------------------------------------- backend (14.3)

    def test_B11_backend_lowers_and_a_failure_keeps_the_last_good_artifact(self):
        for side in SIDES:  # the compiler written in Da Ponte lowers it as Python does
            self.activate()
            out = self.tmp / ("build" + "".join(side))
            rc, text = self.cli("build", str(self.hand), "--out", str(out), *side)
            self.assertEqual(rc, 0, text)
            self.assertIn("finger.flexor: tendon.routing.Route via extension backend tendon.routing", text)
            csv = out / "finger_flexor.tendon.csv"
            good = csv.read_text(encoding="utf-8")
            self.assertIn("0,70,10", good)
            meta = (out / "finger_flexor.meta.json").read_text(encoding="utf-8")
            self.assertIn("tendon-0.1.0-", meta)
            self.edit(self.plugin, 'return [".tendon.csv"', 'require(profile == "none", "disk full");\n            return [".tendon.csv"')
            self.activate()
            rc, text = self.cli("build", str(self.hand), "--out", str(out), *side)
            self.assertEqual(rc, 1)
            self.assertIn("EXTENSION_BACKEND_FAILED", text)
            self.assertIn("disk full", text)
            self.assertEqual(csv.read_text(encoding="utf-8"), good)
            self.assertEqual(list(out.glob("*.tmp")), [])
            self.edit(self.plugin, 'require(profile == "none", "disk full");\n            ', "")

    def test_L11_no_device_activation_during_import_or_check(self):
        self.edit(self.pkg / "daponte.toml", 'effects = ["geometry", "file-output"]', 'effects = ["device-access"]')
        rc, text = self.cli("check", str(self.hand))
        self.assertEqual(rc, 1)
        self.assertIn("talks to physical devices", text)  # the effect is shown before anything runs
        self.activate()
        rc, text = self.cli("check", str(self.hand))
        self.assertEqual(rc, 0, text)


class LegacyPythonPlugin(unittest.TestCase):
    """A plugin written in Python (tests/tendon_routing_legacy.py): run by the Python compiler only."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pkg = self.tmp / "tendon"
        shutil.copytree(SAMPLE, self.pkg)
        (self.pkg / "plugin" / "routing.dp").unlink()
        self.plugin = self.pkg / "plugin" / "tendon_routing.py"
        shutil.copy(Path(__file__).resolve().parent / "tendon_routing_legacy.py", self.plugin)
        manifest = self.pkg / "daponte.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("plugin/routing.dp", "plugin/tendon_routing.py"),
                            encoding="utf-8")
        self.hand = self.pkg / "tests" / "hand" / "src" / "hand.dp"
        self.old_home = os.environ.get("DAPONTE_HOME")
        os.environ["DAPONTE_HOME"] = str(self.tmp / "home")

    tearDown = Extensions.tearDown
    cli = Extensions.cli
    activate = Extensions.activate
    codes = Extensions.codes
    edit = Extensions.edit

    def test_a_dependency_alone_never_runs_the_plugin(self):
        marker = self.tmp / "ran"
        self.edit(self.plugin, "import math\n", f"import math\nopen({str(marker)!r}, 'w').close()\n")
        self.assertEqual(self.codes(), ["EXTENSION_NOT_ACTIVATED"])
        self.assertFalse(marker.exists())

    def test_activated_extension_checks_and_evaluates(self):
        self.activate()
        r = check_file(self.hand)
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        vals = {s.qualified: v for s, v in evaluate(r).values}
        self.assertAlmostEqual(vals["finger.length"].n, 0.0710983, places=6)
        src = self.hand.read_text(encoding="utf-8")
        self.assertEqual(self.codes(src.replace("max_bend: 30 deg", "max_bend: 5 deg")), ["TENDON_BEND_TOO_SHARP"])

    def test_a_plugin_bug_is_a_diagnostic_naming_the_plugin(self):
        self.edit(self.plugin, "r = RouteVal(pts[0].frame.name,", "r = RouteVal(pts[0].frame.nam,")  # a typo in it
        self.activate()
        r = check_file(self.hand)
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        evaluate(r)  # no traceback: the plugin's AttributeError is reported
        self.assertEqual(r.diags.codes(), ["EXTENSION_PLUGIN_FAILED"])
        d = r.diags.items[0]
        self.assertIn("tendon_routing.py raised AttributeError in routing.route", d.message)
        self.assertIn("the fault is in the plugin", d.help)

    def test_descriptor_is_checked(self):
        self.edit(self.plugin, 'ROUTE = "tendon.Route"', 'ROUTE = "Route"')
        self.activate()
        r = check_file(self.hand)
        self.assertEqual(r.diags.codes(), ["EXTENSION_DESCRIPTOR_INVALID"])
        self.assertIn("qualified by the package", r.diags.items[0].message)

    def test_backend_lowers_and_a_cancelled_job_publishes_nothing(self):
        self.activate()
        out = self.tmp / "build"
        rc, text = self.cli("build", str(self.hand), "--out", str(out))
        self.assertEqual(rc, 0, text)
        csv = out / "finger_flexor.tendon.csv"
        good = csv.read_text(encoding="utf-8")
        self.assertIn("0,70,10", good)
        self.assertIn("tendon-csv-0.1.0", (out / "finger_flexor.meta.json").read_text(encoding="utf-8"))
        self.edit(self.plugin, "        rows += [", "        raise RuntimeError('disk full')\n        rows += [")
        self.activate()
        rc, text = self.cli("build", str(self.hand), "--out", str(out))
        self.assertEqual(rc, 1)
        self.assertIn("EXTENSION_BACKEND_FAILED", text)
        self.assertEqual(csv.read_text(encoding="utf-8"), good)
        self.edit(self.plugin, "raise RuntimeError('disk full')", "raise KeyboardInterrupt")
        self.activate()
        with self.assertRaises(KeyboardInterrupt):
            self.cli("build", str(self.hand), "--out", str(out))
        self.assertEqual(csv.read_text(encoding="utf-8"), good)
        self.assertEqual(list(out.glob("*.tmp")), [])


class BackendRole(unittest.TestCase):
    def test_backend_modules_implement_interfaces(self):
        from helpers import check_text, wrap

        r = check_text(wrap("""@interface module api { export fn go(x: Length) -> Bool; }
@backend(implements: api) module bench { export fn go(x: Length) -> Bool = x < 1 m; }"""))
        self.assertTrue(r.ok, [d.render() for d in r.diags])


if __name__ == "__main__":
    unittest.main()
