"""Packages, manifests and multi-file imports (spec Section 12)."""

import tempfile
import textwrap
import unittest
from pathlib import Path

import helpers  # noqa: F401  (adds src to sys.path)

from veyra.driver import check_file, evaluate

ROOT = Path(__file__).resolve().parents[1]


class Project:
    """Build a throwaway project tree: Project({"src/a.vey": "...", "veyra.toml": "..."})."""

    def __init__(self, files: dict[str, str]):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel, text in files.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(text), encoding="utf-8")

    def check(self, rel: str):
        return check_file(self.root / rel)

    def close(self):
        self.tmp.cleanup()


MANIFEST = """
[package]
name = "demo"
version = "0.1.0"
edition = "robotics-1"
entry = "src/main.vey"
"""


class Imports(unittest.TestCase):
    def run_project(self, files, rel="src/main.vey"):
        proj = Project(files)
        self.addCleanup(proj.close)
        return proj.check(rel)

    def test_self_import(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.geo as geo; export const twice = geo.len * 2; }",
            "src/geo.vey": "module geo { export const len = 3 m; }",
        })
        self.assertEqual(r.diags.codes(), [])
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertAlmostEqual(v["twice"].n, 6.0)
        self.assertAlmostEqual(v["geo.len"].n, 3.0)

    def test_nested_path_maps_to_folders(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.parts.arm as arm; export const l = arm.len; }",
            "src/parts/arm.vey": "module arm { export const len = 1 m; }",
        })
        self.assertEqual(r.diags.codes(), [])

    def test_private_across_files(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.geo as geo; const x = geo.secret; }",
            "src/geo.vey": "module geo { const secret = 3 m; }",
        })
        self.assertEqual(r.diags.codes(), ["PRIVATE_SYMBOL"])

    def test_units_checked_across_files(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.geo as geo; const x = geo.len + 2 s; }",
            "src/geo.vey": "module geo { export const len = 3 m; }",
        })
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])

    def test_missing_file(self):
        r = self.run_project({"veyra.toml": MANIFEST, "src/main.vey": "module main { import self.nope as n; }"})
        self.assertEqual(r.diags.codes(), ["MODULE_NOT_FOUND"])

    def test_cycle(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.a as a; }",
            "src/a.vey": "module a { import self.b as b; }",
            "src/b.vey": "module b { import self.a as a; }",
        })
        self.assertEqual(r.diags.codes(), ["PACKAGE_CYCLE"])
        self.assertIn("a.vey → b.vey → a.vey", r.diags.items[0].message)

    def test_reexport(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.lib as lib; export const x = lib.geo.len; }",
            "src/lib.vey": "module lib { export import self.geo as geo; }",
            "src/geo.vey": "module geo { export const len = 3 m; }",
        })
        self.assertEqual(r.diags.codes(), [])

    def test_import_not_reexported(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": "module main { import self.lib as lib; export const x = lib.geo.len; }",
            "src/lib.vey": "module lib { import self.geo as geo; }",
            "src/geo.vey": "module geo { export const len = 3 m; }",
        })
        self.assertEqual(r.diags.codes(), ["PRIVATE_SYMBOL"])

    def test_record_type_from_other_file(self):
        r = self.run_project({
            "veyra.toml": MANIFEST,
            "src/main.vey": """
                module main {
                    import self.parts as parts;
                    fn len(l: parts.Link) -> Length = l.length;
                    export const x = len(parts.Link(length: 2 m));
                }""",
            "src/parts.vey": "module parts { export record Link { length: Length; } }",
        })
        self.assertEqual(r.diags.codes(), [])

    def test_no_manifest_uses_file_directory(self):
        r = self.run_project({
            "main.vey": "module main { import self.geo as geo; export const x = geo.len; }",
            "geo.vey": "module geo { export const len = 3 m; }",
        }, rel="main.vey")
        self.assertEqual(r.diags.codes(), [])


class Dependencies(unittest.TestCase):
    def test_dependency_and_submodule(self):
        proj = Project({
            "app/veyra.toml": MANIFEST + '\n[dependencies]\nkit = { path = "../kit" }\n',
            "app/src/main.vey": """
                module main {
                    import kit as kit;
                    import kit.geometry as geom;
                    export const a = kit.double(2 m);
                    export const b = geom.len;
                }""",
            "kit/veyra.toml": '[package]\nname = "kit"\nentry = "src/lib.vey"\n',
            "kit/src/lib.vey": """
                @library module kit {
                    export import self.geometry as geometry;
                    export fn double(x: Length) -> Length = x * 2;
                    fn hidden(x: Length) -> Length = x;
                }""",
            "kit/src/geometry.vey": "module geometry { export const len = 5 m; }",
        })
        self.addCleanup(proj.close)
        r = proj.check("app/src/main.vey")
        self.assertEqual(r.diags.codes(), [])
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertAlmostEqual(v["a"].n, 4.0)
        self.assertAlmostEqual(v["b"].n, 5.0)

    def test_unknown_package(self):
        proj = Project({"veyra.toml": MANIFEST, "src/main.vey": "module main { import nothere as n; }"})
        self.addCleanup(proj.close)
        self.assertEqual(proj.check("src/main.vey").diags.codes(), ["PACKAGE_UNKNOWN"])

    def test_manifest_unknown_field(self):
        proj = Project({"veyra.toml": MANIFEST + 'colour = "blue"\n', "src/main.vey": "module main {}"})
        self.addCleanup(proj.close)
        self.assertEqual(proj.check("src/main.vey").diags.codes(), ["MANIFEST_INVALID"])

    def test_example_arm_project(self):
        r = check_file(ROOT / "examples/arm_project/src/project.vey")
        self.assertEqual(r.diags.codes(), [])
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertIs(v["servo_ok"], True)
        self.assertAlmostEqual(v["shoulder_torque"].n, 0.466956, places=5)


if __name__ == "__main__":
    unittest.main()
