"""Dependency versions, git sources, veyra.lock, and package identity (spec 12.7, 12.8; L07, L13, L14)."""

import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

import helpers  # noqa: F401

from veyra import buildcache, deps
from veyra.cli import main
from veyra.driver import check_file


def manifest(name: str, version: str = "0.1.0", deps_toml: str = "") -> str:
    return textwrap.dedent(f"""
    [package]
    name = "{name}"
    version = "{version}"
    edition = "robotics-1"
    entry = "src/lib.vey"
    """) + (("\n[dependencies]\n" + deps_toml) if deps_toml else "")


class Tree:
    """Packages in one temporary folder: Tree({"app/veyra.toml": ..., "app/src/lib.vey": ...})."""

    def __init__(self, files: dict[str, str]):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel, text in files.items():
            self.write(rel, text)

    def write(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def codes(self, rel: str = "app/src/lib.vey") -> list[str]:
        return check_file(self.root / rel).diags.codes()


def tree(test, files) -> Tree:
    t = Tree(files)
    test.addCleanup(t.tmp.cleanup)
    return t


LIB = "module lib {\n    export const answer = 42;\n}\n"


class Versions(unittest.TestCase):
    def test_requirements(self):
        cases = [("1.2.3", "^1.2", True), ("1.9.0", "^1.2", True), ("2.0.0", "^1.2", False),
                 ("0.2.5", "^0.2", True), ("0.3.0", "^0.2", False), ("0.0.3", "^0.0.3", True),
                 ("0.0.4", "^0.0.3", False), ("1.2.9", "~1.2.3", True), ("1.3.0", "~1.2.3", False),
                 ("1.0.0", "=1.0.0", True), ("1.0.1", "=1.0.0", False), ("1.5.0", ">=1.0, <2.0", True),
                 ("2.0.0", ">=1.0, <2.0", False), ("1.2.0", "1.2", True)]
        for version, req, want in cases:
            self.assertEqual(deps.satisfies(version, req), want, (version, req))
        self.assertIsNone(deps.parse_requirement("latest"))

    def test_requirement_checked_against_the_dependency(self):
        files = {"app/veyra.toml": manifest("app", deps_toml='m = { path = "../m", version = "^1.0" }\n'),
                 "app/src/lib.vey": "module app {\n    import m;\n    const a = m.answer;\n}\n",
                 "m/veyra.toml": manifest("m", "0.4.0"), "m/src/lib.vey": LIB}
        t = tree(self, files)
        self.assertIn("DEPENDENCY_VERSION_MISMATCH", t.codes())
        t.write("m/veyra.toml", manifest("m", "1.3.0"))
        self.assertEqual(t.codes(), [])

    def test_malformed_dependencies(self):
        for spec in ('m = { path = "../m", git = "x" }', 'm = { url = "../m" }', 'm = { path = "../m", rev = "abc" }',
                     'm = { path = "../m", version = "latest" }'):
            t = tree(self, {"app/veyra.toml": manifest("app", deps_toml=spec + "\n"),
                            "app/src/lib.vey": "module app { }\n"})
            self.assertIn("MANIFEST_INVALID", t.codes(), spec)


@unittest.skipUnless(shutil.which("git"), "needs git")
class Git(unittest.TestCase):
    def setUp(self):
        self.t = tree(self, {"geo/veyra.toml": manifest("geo", "0.2.0"), "geo/src/lib.vey": LIB})
        repo = self.t.root / "geo"
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "geo 0.2.0"]):
            subprocess.run(cmd, cwd=repo, check=True, capture_output=True, env=env)
        self.rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        self.url = repo.as_uri()
        cache = self.t.root / "cache"
        old = os.environ.get("VEYRA_CACHE")
        os.environ["VEYRA_CACHE"] = str(cache)
        self.addCleanup(lambda: os.environ.pop("VEYRA_CACHE") if old is None else os.environ.update(VEYRA_CACHE=old))

    def app(self, spec: str) -> None:
        self.t.write("app/veyra.toml", manifest("app", deps_toml=f"geo = {spec}\n"))
        self.t.write("app/src/lib.vey", "module app {\n    import geo;\n    export const a = geo.answer;\n}\n")

    def test_exact_commit_is_fetched(self):
        self.app(f'{{ git = "{self.url}", rev = "{self.rev}", version = "^0.2" }}')
        self.assertEqual(self.t.codes(), [])

    def test_branch_names_are_refused(self):
        self.app(f'{{ git = "{self.url}", rev = "main" }}')
        self.assertIn("DEPENDENCY_SOURCE_INVALID", self.t.codes())
        self.app(f'{{ git = "{self.url}", rev = "{"0" * 40}" }}')
        self.assertIn("DEPENDENCY_FETCH_FAILED", self.t.codes())

    def test_lock_records_and_verifies_git_content(self):
        self.app(f'{{ git = "{self.url}", rev = "{self.rev}" }}')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["lock", str(self.t.root / "app")]), 0)
        lock = (self.t.root / "app/veyra.lock").read_text(encoding="utf-8")
        self.assertIn(f'source = "git+{self.url}@{self.rev}"', lock)
        self.assertIn("development = false", lock)
        self.assertEqual(self.t.codes(), [])
        checkout = next((self.t.root / "cache/git").rglob("src/lib.vey"))
        checkout.write_text(LIB.replace("42", "43"), encoding="utf-8")  # someone edits the fetched copy
        self.assertIn("LOCK_MISMATCH", self.t.codes())


class Identity(unittest.TestCase):
    def test_L07_one_identity_through_two_paths(self):
        files = {
            "app/veyra.toml": manifest("app", deps_toml='a = { path = "../a" }\nb = { path = "../b" }\n'),
            "app/src/lib.vey": "module app {\n    import a;\n    import b;\n"
                               "    export const same = a.c_point == b.c_point;\n}\n",
            "a/veyra.toml": manifest("a", deps_toml='c = { path = "../c" }\n'),
            "a/src/lib.vey": "module a {\n    import c;\n    export const c_point = c.Side.left;\n}\n",
            "b/veyra.toml": manifest("b", deps_toml='c = { path = "../c" }\n'),
            "b/src/lib.vey": "module b {\n    import c;\n    export const c_point = c.Side.left;\n}\n",
            "c/veyra.toml": manifest("c"),
            "c/src/lib.vey": "module c {\n    export enum Side { left, right }\n}\n",
        }
        t = tree(self, files)
        r = check_file(t.root / "app/src/lib.vey")
        self.assertEqual(r.diags.codes(), [])  # one enum type, so == across the two paths checks
        c_units = [u for u in r.program.units if u.package.name == "c"]
        self.assertEqual(len(c_units), 1)  # loaded (and initialized) once

    def test_L13_changed_local_dependency_changes_cache_keys(self):
        files = {"app/veyra.toml": manifest("app", deps_toml='m = { path = "../m" }\n'),
                 "app/src/lib.vey": "module app {\n    import m;\n    export const a = m.answer + 1;\n}\n",
                 "m/veyra.toml": manifest("m"), "m/src/lib.vey": LIB}
        t = tree(self, files)

        def key():
            r = check_file(t.root / "app/src/lib.vey")
            sym = next(s for s in r.checker.symbols if s.qualified == "a")
            return buildcache.key(r.checker, [sym], "firmware", {})[0]

        before = key()
        t.write("m/src/lib.vey", LIB.replace("42", "41"))  # same version string
        self.assertNotEqual(key(), before)

    def test_L14_types_from_two_versions_need_an_adapter(self):
        pose = "module lib {\n    export record Pose { x: Length; }\n    export const origin = Pose(x: 0 mm);\n}\n"
        files = {
            "app/veyra.toml": manifest("app", deps_toml='old = { path = "../geo1" }\nnew = { path = "../geo2" }\n'),
            "app/src/lib.vey": "module app {\n    import old;\n    import new;\n"
                               "    const p: new.Pose = old.origin;\n}\n",
            "geo1/veyra.toml": manifest("geo", "0.1.0"), "geo1/src/lib.vey": pose,
            "geo2/veyra.toml": manifest("geo", "0.2.0"), "geo2/src/lib.vey": pose,
        }
        t = tree(self, files)
        r = check_file(t.root / "app/src/lib.vey")
        self.assertEqual(r.diags.codes(), ["PACKAGE_TYPE_INCOMPATIBLE"])
        self.assertIn("expected Pose from geo 0.2.0, found Pose from geo 0.1.0: these are different types",
                      r.diags.items[0].message)
        self.assertIn("adapter", r.diags.items[0].help)
        t.write("app/src/lib.vey", "module app {\n    import old;\n    import new;\n"
                                   "    fn upgrade(p: old.Pose) -> new.Pose = new.Pose(x: p.x);\n"
                                   "    const p: new.Pose = upgrade(old.origin);\n}\n")
        self.assertEqual(t.codes(), [])


class LockCommand(unittest.TestCase):
    def test_path_dependencies_are_development_resolutions(self):
        files = {"app/veyra.toml": manifest("app", deps_toml='m = { path = "../m" }\n'),
                 "app/src/lib.vey": "module app {\n    import m;\n    const a = m.answer;\n}\n",
                 "m/veyra.toml": manifest("m"), "m/src/lib.vey": LIB}
        t = tree(self, files)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            main(["lock", str(t.root / "app")])
            t.write("m/src/lib.vey", LIB.replace("42", "7"))
            rc = main(["lock", str(t.root / "app"), "--check"])
        self.assertEqual(rc, 0)
        self.assertIn("development resolution", out.getvalue())
        self.assertEqual(t.codes(), [])  # editable path dependencies do not fail checking


if __name__ == "__main__":
    unittest.main()
