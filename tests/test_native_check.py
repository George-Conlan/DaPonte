"""`daponte check` by the compiler written in Da Ponte (roadmap item 178m): the native compiler is what `daponte check`
runs, and it must write what the Python checker writes, to the character, with the same exit code.

Compared on sources of the test suite and mutants of them (wrong programs, where a checker's rules show), on
packages with manifests (every mistake a daponte.toml can have, dependencies, daponte.lock), and on functions declared
inside functions. What only Python can do (an extension's Python plugin) the native compiler hands back with exit
code 3, and `daponte check` then checks with Python."""

import re
import contextlib
import gzip
import io
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import helpers  # noqa: F401
from helpers import needs_cad
from needs_tools import missing
from checker_mutants import mutants

from daponte import deps, native
from daponte.cli import main as cli_main

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "fixtures" / "checker_corpus.txt.gz"
SEP = "\n␞␞␞ source ␞␞␞\n"
SOURCES = 300  # the first sources of the corpus, and as many mutants of them

MAIN = "module main {\n    import self.geo as geo;\n    export const r = geo.k * 2;\n}\n"
GEO = "module geo {\n    export const k = 3;\n}\n"
LIB = "module lib {\n    export const v = 7;\n}\n"
USE_LIB = "module main {\n    import lib as lib;\n    export const r = lib.v + 1;\n}\n"


def toml(name="demo", extra="", pkg_extra="", entry='entry = "src/main.dp"\n'):
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n{entry}{pkg_extra}\n{extra}'


SHA = "0123456789abcdef0123456789abcdef01234567"

CASES = {
    "ok": {"daponte.toml": toml(), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "toml_error": {"daponte.toml": '[package]\nname = "demo"\nversion = \n', "src/main.dp": MAIN, "src/geo.dp": GEO},
    "toml_error2": {"daponte.toml": '[package]\nname = "demo"\n[package]\n', "src/main.dp": MAIN, "src/geo.dp": GEO},
    "unknown": {"daponte.toml": toml(pkg_extra='colour = "red"\nauthors = ["x"]\n', extra="[tools]\nx = 1\n[badge]\n"), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "no_name": {"daponte.toml": '[package]\nversion = "0.1.0"\nentry = "src/main.dp"\n', "src/main.dp": MAIN, "src/geo.dp": GEO},
    "bad_name": {"daponte.toml": toml(name="Bad Name"), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "bad_version": {"daponte.toml": '[package]\nname = "demo"\nversion = "1.0"\nkind = "tool"\nedition = "robotics-2"\nentry = "src/nope.dp"\n', "src/main.dp": MAIN, "src/geo.dp": GEO},
    "int_version": {"daponte.toml": '[package]\nname = "demo"\nversion = 1\nkind = 3\n', "src/main.dp": MAIN, "src/geo.dp": GEO},
    "deps_bad": {"daponte.toml": toml(extra='[dependencies]\na = "1.0"\nb = { path = "../b", git = "x" }\nself = { path = "../s" }\nc = { path = "../c", version = "^x" }\nd = { git = "https://e.org/d.git", rev = "main" }\ne = { git = "https://e.org/e.git" }\nf = { rev = "abc" }\ng = { path = "../g", extra = 1 }\nh = { path = "../h", version = "" }\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "dep_ok": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_dep_ok" }\n'), "src/main.dp": USE_LIB,
               "../lib_dep_ok/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_dep_ok/src/lib.dp": LIB},
    "dep_version": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_dep_version", version = "^0.1" }\n'),
                    "src/main.dp": "module main {\n    import lib as lib;\n    import lib as lib2;\n    export const r = lib.v + 1;\n}\n",
                    "../lib_dep_version/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_dep_version/src/lib.dp": LIB},
    "dep_version_ok": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_dep_version_ok", version = ">=0.1, <0.3" }\n'), "src/main.dp": USE_LIB,
                       "../lib_dep_version_ok/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_dep_version_ok/src/lib.dp": LIB},
    "dep_tilde": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_dep_tilde", version = "~0.1.4" }\n'), "src/main.dp": USE_LIB,
                  "../lib_dep_tilde/daponte.toml": '[package]\nname = "lib"\nversion = "0.1.9"\nentry = "src/lib.dp"\n', "../lib_dep_tilde/src/lib.dp": LIB},
    "dep_missing": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../nowhere_at_all" }\n'), "src/main.dp": USE_LIB},
    "dep_no_entry": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_no_entry" }\n'), "src/main.dp": USE_LIB,
                     "../lib_no_entry/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\n'},
    "dep_broken": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_broken" }\n'), "src/main.dp": USE_LIB,
                   "../lib_broken/daponte.toml": '[package]\nname = "Lib"\nversion = "0.2"\nentry = "src/lib.dp"\n[limits]\nloop_steps = 0\n', "../lib_broken/src/lib.dp": LIB},
    "unknown_pkg": {"daponte.toml": toml(), "src/main.dp": "module main {\n    import robot_math as rm;\n}\n"},
    "provenance": {"daponte.toml": toml(extra='''[provenance.release]
forbid = ["synthetic", "guessed"]
colour = 1
[[provenance.release.require]]
values = ["a"]
allowed = ["measured", "dreamt"]
[[provenance.release.require]]
values = ["b"]
[[provenance.release.waiver]]
value = "m.x"
allow = "fitted"
reason = "  "
[[provenance.release.waiver]]
value = "m.y"
allow = "made-up"
reason = "ok"
[[provenance.release.waiver]]
value = "m.z"
[provenance.ok]
forbid = ["synthetic"]
'''), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "provenance_flat": {"daponte.toml": toml(extra='provenance = 3\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "targets": {"daponte.toml": toml(extra='''[provenance.strict]
forbid = ["synthetic"]
[targets.a]
kind = "cad"
export = "geo.k"
formats = ["stl", "obj"]
[targets.b]
kind = "rocket"
export = "  "
colour = 1
[targets.c]
kind = "simulation"
export = "x.y"
formats = ["stl"]
entry = "src/none.dp"
provenance = "loose"
[targets.d]
kind = "cad"
export = "geo.k"
formats = []
provenance = "strict"
[targets.e]
kind = "firmware"
export = "x"
entry = "../outside_entry.dp"
[targets.f]
kind = "manufacturing"
export = "x"
provenance = "release"
'''), "src/main.dp": MAIN, "src/geo.dp": GEO, "../outside_entry.dp": GEO},
    "targets_no_entry": {"daponte.toml": toml(entry="", extra='[targets.a]\nkind = "cad"\nexport = "geo.k"\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "assets": {"daponte.toml": toml(extra='[assets]\nroots = ["assets", "missing", "../outside_assets", "."]\n'), "src/main.dp": MAIN, "src/geo.dp": GEO,
               "assets/a.txt": "x", "../outside_assets/b.txt": "y"},
    "assets_bad": {"daponte.toml": toml(extra='[assets]\nroots = "assets"\nother = 1\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "limits": {"daponte.toml": toml(extra='[limits]\nloop_steps = 0\ncall_depth = 100001\nchoose_budget = 2.5\nspeed = 3\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "limits_ok": {"daponte.toml": toml(extra='[limits]\nloop_steps = 1_000\ncall_depth = true\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "extension_missing": {"daponte.toml": toml(extra='[extension]\nplugin = "p.py"\nwhatever = 1\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "extension_bad": {"daponte.toml": toml(extra='[extension]\nplugin = "p.txt"\nnamespaces = ["std.x", "a.1b"]\nannotation = "units"\nlanguage = "soon"\neffects = ["teleport"]\n'), "src/main.dp": MAIN, "src/geo.dp": GEO},
    "extension_ok": {"daponte.toml": toml(extra='[extension]\nplugin = "p.py"\nnamespaces = ["routing"]\nannotation = "*"\nlanguage = ">=0.5"\neffects = ["geometry"]\n'), "src/main.dp": MAIN, "src/geo.dp": GEO, "p.py": "x = 1\n"},
    "module_missing": {"daponte.toml": toml(), "src/main.dp": "module main {\n    import self.parts.arm as arm;\n}\n"},
    "cycle": {"daponte.toml": toml(), "src/main.dp": "module main {\n    import self.a as a;\n}\n", "src/a.dp": "module a {\n    import self.b as b;\n}\n", "src/b.dp": "module b {\n    import self.a as a;\n}\n"},
    "source_root": {"daponte.toml": toml(pkg_extra='source_root = "code"\n', entry='entry = "code/main.dp"\n'), "code/main.dp": MAIN, "code/geo.dp": GEO, "src/main.dp": MAIN},
    "lock_missing": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_lock_missing" }\n'), "src/main.dp": USE_LIB,
                     "../lib_lock_missing/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_lock_missing/src/lib.dp": LIB,
                     "daponte.lock": 'version = 1\n\n[[package]]\nname = "other"\nversion = "1.0.0"\n'},
    "lock_changed": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_lock_changed" }\n'), "src/main.dp": USE_LIB,
                     "../lib_lock_changed/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_lock_changed/src/lib.dp": LIB,
                     "daponte.lock": 'version = 1\n\n[[package]]\nname = "lib"\nversion = "0.2.0"\ndigest = "sha256:00"\ndevelopment = false\n'},
    "lock_dev": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_lock_dev" }\n'), "src/main.dp": USE_LIB,
                 "../lib_lock_dev/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_lock_dev/src/lib.dp": LIB,
                 "daponte.lock": 'version = 1\n\n[[package]]\nname = "lib"\nversion = "0.2.0"\ndigest = "sha256:00"\ndevelopment = true\n'},
    "lock_good": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_lock_good" }\n'), "src/main.dp": USE_LIB,
                  "../lib_lock_good/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n', "../lib_lock_good/src/lib.dp": LIB,
                  "../lib_lock_good/src/more/x.dp": GEO, "../lib_lock_good/build/y.dp": GEO, "../lib_lock_good/notes.txt": "n",
                  "daponte.lock": "@LOCK lib_lock_good"},
    "dep_cycle_import": {"daponte.toml": toml(extra='[dependencies]\nlib = { path = "../lib_member" }\n'),
                         "src/main.dp": "module main {\n    import lib.inner as inner;\n    export const r = inner.w;\n}\n",
                         "../lib_member/daponte.toml": '[package]\nname = "lib"\nversion = "0.2.0"\nentry = "src/lib.dp"\n',
                         "../lib_member/src/lib.dp": "module lib {\n    export module inner {\n        export const w = 4;\n    }\n}\n"},
    "git_dep": {"daponte.toml": toml(extra=f'[dependencies]\ngeo2 = {{ git = "https://example.org/geo.git", rev = "{SHA}" }}\n'), "src/main.dp": "module main {\n    import geo2 as g;\n}\n"},
}

DEFERRED: set = set()  # nothing here is left to Python now (a git dependency is fetched in Da Ponte too)

LOCAL_FNS = 'module demo {\n    import std.io as io;\n    export fn scaled(xs: Array<Length>, k: Scalar) -> Length {\n        const base = 2 mm;\n        fn one(x: Length) -> Length = x * k + base;\n        fn two(x: Length) -> Length = one(x) + one(x);\n        var total = 0 mm;\n        for x in xs { total = total + two(x); }\n        return total;\n    }\n\n    export const r = scaled([1 mm, 2 mm], 3);\n\n    export fn main() -> Int {\n        io.print(text(r));\n        return 0;\n    }\n}\n'
LOCAL_FN_MISTAKES = 'module demo {\n    export fn bad(n: Int) -> Int {\n        var acc = 0;\n        fn add<T>(x: T) -> T = x;\n        fn peek(x: Int) -> Int = x + acc;\n        fn n(x: Int) -> Int = x;\n        return acc + peek(1);\n    }\n}\n'


def python_check(path: Path) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli_main(["check", "--python", str(path)])
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def same_hint(got: tuple) -> tuple:
    """How to install a missing back end is said differently by each compiler, rightly: pip for Python's, daponte
    setup for Da Ponte's own (CI's core run has neither back end)."""
    return tuple(re.sub(r"(once its backend is installed: ).*", r"\1...", x) if isinstance(x, str) else x for x in got)


def native_check(path: Path) -> tuple:
    got = native.check(path, str(path))
    return got.code, got.out, got.errors


def write_package(root: Path, name: str, files: dict) -> Path:
    for rel, text in files.items():
        p = (root / rel).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        if not text.startswith("@LOCK "):
            p.write_text(text, encoding="utf-8")
    for rel, text in files.items():
        if text.startswith("@LOCK "):
            dep = (root / ".." / text.split()[1]).resolve()
            (root / rel).write_text(f'version = 1\n\n[[package]]\nname = "lib"\nversion = "0.2.0"\n'
                                    f'digest = "{deps.digest(dep)}"\ndevelopment = false\n', encoding="utf-8")
    return (root / ("code/main.dp" if name == "source_root" else "src/main.dp")).resolve()


# an FEA study, a thermal one with no supports and one with supports, and a map of two turned instances with a
# third drawn plain (`daponte view` on each)
STUDIES = (
    "module bar {\n    export @cad module parts {\n        import std.cad as cad;\n        import std.material as mat;\n        import std.assembly as asm;\n"
    "        export const bar = mat.assign(cad.translate(cad.box(size: [60 mm, 10 mm, 10 mm]), x: 30 mm), mat.named(\"6061-t6\"));\n"
    "        export const pair = asm.assembly([asm.place(bar, id: \"a\"), asm.place(bar, id: \"b\", at: [0 mm, 40 mm, 0 mm], rotate: 90 deg),\n"
    "                                          asm.place(bar, id: \"c\", at: [0 mm, -40 mm, 0 mm])]);\n    }\n"
    "    export @test module check {\n        import std.fea as fea;\n"
    "        export const s = fea.static(part: parts.bar, supports: [\"-x\"], loads: [fea.force(on: \"+x\", force: [0 N, 0 N, -50 N])], mesh: 6 mm, levels: 2);\n"
    "        export const t = fea.thermal(part: parts.bar, temperatures: [fea.temperature(on: \"-x\", value: 20 degC), "
    "fea.temperature(on: \"+x\", value: 120 degC)], mesh: 6 mm, levels: 2);\n"
    "        export const g = fea.thermal(part: parts.bar, supports: [\"-x\"], reference: 20 degC, temperatures: "
    "[fea.temperature(on: \"-x\", value: 120 degC), fea.temperature(on: \"+x\", value: 120 degC)], mesh: 6 mm, levels: 2, tolerance: 0.5);\n"
    "        export const both = fea.map(parts.pair, parts: [\"a\", \"b\"], studies: [s, s]);\n"
    "    }\n}\n")


@unittest.skipUnless(shutil.which("g++"), "needs g++")

def _same_advice(text: str) -> str:
    """Output with each compiler's install hint for a missing CAD back end as one: Da Ponte builds CAD with Gmsh
    (`daponte setup gmsh`), the Python evaluator with CadQuery (`pip install cadquery`), so where neither is set up
    (CI's core run) they rightly advise different installs."""
    return (text.replace("daponte setup gmsh", "<set up CAD>").replace("pip install cadquery", "<set up CAD>")
            .replace("daponte setup mujoco", "<set up MuJoCo>").replace("pip install mujoco", "<set up MuJoCo>"))

class NativeCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os

        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name).resolve()
        native.compiler()
        # helpers makes Python the default for the other tests; here each command runs as a user runs it (the
        # compiler written in Da Ponte) and again with --python, so that the two are compared
        cls.old_eval = os.environ.get("DAPONTE_EVAL")
        os.environ["DAPONTE_EVAL"] = ""

    @classmethod
    def tearDownClass(cls):
        import os

        if cls.old_eval is None:
            os.environ.pop("DAPONTE_EVAL", None)
        else:
            os.environ["DAPONTE_EVAL"] = cls.old_eval
        cls.tmp.cleanup()

    def test_sources_and_mutants(self):
        sources = gzip.decompress(CORPUS.read_bytes()).decode("utf-8").split(SEP)
        picked = sources[:SOURCES] + mutants(sources, 1, SOURCES)
        folder = self.dir / "corpus"
        folder.mkdir()
        wrong = []
        # where only one compiler has a back end (CI's core run: Da Ponte's Gmsh worker but no CadQuery for Python),
        # each rightly answers @cad (or @sim) differently, so those sources are compared only where both have it
        from daponte import std_cad, std_sim
        differ = [a for a, py, nat in (("@cad", std_cad.available(), native.cad_worker() is not None),
                                       ("@sim", std_sim.available(), native.sim_worker() is not None)) if py != nat]
        for k, src in enumerate(picked):
            if any(a in src for a in differ):
                continue
            f = folder / f"s{k}.dp"
            f.write_bytes(src.encode("utf-8"))
            if same_hint(python_check(f)) != same_hint(native_check(f)):
                wrong.append(f"s{k}")
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(picked)} differ")

    def test_packages(self):
        for name, files in CASES.items():
            with self.subTest(package=name):
                entry = write_package(self.dir / "pk" / name / "pkg", name, files)
                got = native_check(entry)
                if name in DEFERRED:
                    self.assertEqual(got[0], 3, got)
                    continue
                self.assertEqual(got, python_check(entry))

    def test_git_dependencies_fetched_as_python_fetches_them(self):
        """A dependency from git in Da Ponte (deps.fetch_git): checked out at its commit into $DAPONTE_CACHE, checked
        and locked from there; a commit the repository lacks refused with git's own words. Each side has its own
        cache, so each fetches for itself."""
        import os
        import subprocess

        from test_deps import LIB, manifest

        if shutil.which("git") is None:
            self.skipTest("needs git")
        base = self.dir / "gitdeps"
        repo = base / "geo"
        (repo / "src").mkdir(parents=True)
        (repo / "daponte.toml").write_text(manifest("geo", "0.2.0"), encoding="utf-8")
        (repo / "src" / "lib.dp").write_text(LIB, encoding="utf-8")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "geo 0.2.0"]):
            subprocess.run(cmd, cwd=repo, check=True, capture_output=True, env=env)
        rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        old = os.environ.get("DAPONTE_CACHE")
        try:
            for name, commit in (("fetched", rev), ("missing", "0" * 40)):
                shown = []
                for side in ("native", "python"):
                    os.environ["DAPONTE_CACHE"] = str(base / ("cache-" + side + "-" + name))
                    app = base / side / name
                    (app / "src").mkdir(parents=True)
                    (app / "daponte.toml").write_text(manifest("app", deps_toml=f'geo = {{ git = "{repo.as_uri()}", rev = "{commit}", version = "^0.2" }}\n'), encoding="utf-8")
                    (app / "src" / "lib.dp").write_text("module app {\n    import geo;\n    export const a = geo.answer + 1;\n    const bad: Int = \"x\";\n}\n", encoding="utf-8")
                    checked = native_check(app / "src" / "lib.dp") if side == "native" else python_check(app / "src" / "lib.dp")
                    if side == "native":
                        self.assertNotEqual(checked[0], 3, checked)
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(["lock", str(app)] + (["--python"] if side == "python" else []))
                    lock = (app / "daponte.lock").read_text(encoding="utf-8") if (app / "daponte.lock").exists() else None
                    shown.append([tuple(str(x).replace(str(app), "APP") for x in checked), (code, o.getvalue().replace(str(app), "APP"), e.getvalue().replace(str(app), "APP")), lock])
                self.assertEqual(shown[0], shown[1], name)
                if name == "fetched":
                    self.assertTrue(any((base / "cache-native-fetched" / "git").rglob(".daponte-checkout")))
        finally:
            if old is None:
                os.environ.pop("DAPONTE_CACHE", None)
            else:
                os.environ["DAPONTE_CACHE"] = old

    def test_right_units_for_the_wrong_thing(self):
        f = ROOT / "tests" / "fixtures" / "wrong_kinds.dp"
        self.assertEqual(native_check(f), python_check(f))

    def test_functions_inside_functions(self):
        for name, text in (("local.dp", LOCAL_FNS), ("local_mistakes.dp", LOCAL_FN_MISTAKES)):
            with self.subTest(source=name):
                f = self.dir / name
                f.write_text(text, encoding="utf-8")
                self.assertEqual(native_check(f), python_check(f))
        got = native.evaluate(self.dir / "local.dp")
        self.assertEqual(got.code, 0, got.errors)
        self.assertIn("r = 26 mm", got.out)

    def test_lock_writes_and_compares_as_python_does(self):
        """`daponte lock` resolves with manifest.dp: the same daponte.lock (dependencies depth first, sources as
        written, digests of the manifest and sources), and the same `--check` reports."""
        def pkg(root, name, version, deps=""):
            (root / "src").mkdir(parents=True, exist_ok=True)
            (root / "daponte.toml").write_text(f'[package]\nname = "{name}"\nversion = "{version}"\nentry = "src/main.dp"\n'
                                             + (f"\n[dependencies]\n{deps}" if deps else ""), encoding="utf-8")
            (root / "src" / "main.dp").write_text(f"module {name} {{\n    export const v = 1;\n}}\n", encoding="utf-8")

        top = self.dir / "lock"
        pkg(top / "base", "base", "1.2.3")
        pkg(top / "mid", "mid", "0.3.0", 'base = { path = "../base" }\n')
        pkg(top / "zed", "zed", "2.0.0", 'base = { path = "../base" }\n')
        pkg(top / "app", "app", "0.1.0", 'zed = { path = "../zed" }\nmid = { path = "../mid", version = "^0.3" }\n')
        lock = top / "app" / "daponte.lock"

        def both(check=False):
            shown = []
            for argv in (["lock", str(top / "app")], ["lock", "--python", str(top / "app")]):
                if not check:
                    lock.unlink(missing_ok=True)
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(argv + (["--check"] if check else []))
                shown.append((code, out.getvalue(), err.getvalue(), lock.read_text(encoding="utf-8") if lock.exists() else None))
            self.assertEqual(shown[0], shown[1])
            return shown[0]

        self.assertEqual(both()[0], 0)
        self.assertEqual(both(check=True)[0], 0)
        (top / "base" / "src" / "main.dp").write_text("module base {\n    export const v = 2;\n}\n", encoding="utf-8")
        self.assertIn("note:", both(check=True)[1])

    def test_a_kindless_temperature_is_not_taken_for_an_absolute_one(self):
        # power times thermal resistance is a rise: declared Temperature it read as 20 K, shown as -253.15 degC
        bad = ("module heat {\n    export fn rise(p: Power, r: [K/W]) -> Temperature = p * r;\n"
               "    export const t = rise(10 W, 2 [K/W]);\n}\n")
        good = ("module heat {\n    export fn rise(p: Power, r: [K/W]) -> TemperatureDifference = p * r;\n"
                "    export const ambient = 25 degC;\n    export const t = ambient + rise(10 W, 2 [K/W]);\n}\n")
        for name, text in (("bad_rise.dp", bad), ("good_rise.dp", good)):
            with self.subTest(source=name):
                f = self.dir / name
                f.write_text(text, encoding="utf-8", newline="\n")
                got = python_check(f)
                self.assertEqual(native_check(f), got)
                if name == "bad_rise.dp":
                    self.assertEqual(got[0], 1)
                    self.assertIn("TYPE_KIND_MISMATCH", got[1] + got[2])
                    self.assertIn("declare it TemperatureDifference", got[1] + got[2])
                else:
                    self.assertEqual(got[0], 0, got)
        got = native.evaluate(self.dir / "good_rise.dp")
        self.assertEqual(got.code, 0, got.errors)
        self.assertIn("t       = 45 degC", got.out)

    def test_a_constant_is_shown_in_its_declared_unit_and_pi_is_built_in(self):
        src = ("module shown {\n    export const spring: [N/mm] = 2 [kN/m];\n"
               "    export const density: [N*m/kg] = 1.2 [N*m] / 0.05 kg;\n"
               "    export const loop = 2 * pi * 3 mm;\n    export const turn = tau * 1 rad;\n}\n")
        f = self.dir / "shown.dp"
        f.write_text(src, encoding="utf-8", newline="\n")
        self.assertEqual(native_check(f), python_check(f))
        got = native.evaluate(f)
        self.assertEqual(got.code, 0, got.errors)
        for line in ("2 N/mm", "24 N·m/kg", "18.8496 mm"):
            self.assertIn(line, got.out)

    def worked_out(self, source: Path) -> None:
        """The evaluator in Da Ponte works the source out itself: `daponte eval` hands an error to Python for its message,
        so a comparison alone would not see a CAD worker that fails where Python succeeds."""
        got = native.evaluate(source)
        self.assertEqual(got.code, 0, got.errors)

    def run_both(self, argv: list[str]) -> list[tuple]:
        """What `daponte ARGV` and `daponte ARGV --python` write and exit with."""
        shown = []
        for extra in ([], ["--python"]):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli_main(argv + extra)
            shown.append((code, _same_advice(out.getvalue()), _same_advice(err.getvalue())))
        return shown

    def test_targets_and_annotations_listed_as_python_lists_them(self):
        """`daponte targets` (each package case, with its manifest's mistakes) and `daponte annotations` run in Da Ponte."""
        a, b = self.run_both(["annotations"])
        self.assertEqual(a, b)
        for name, files in CASES.items():
            with self.subTest(name):
                a, b = self.run_both(["targets", str(write_package(self.dir / "targets" / name / "pkg", name, files))])
                self.assertEqual(a, b)

    def test_package_check_and_pack_as_python_does_them(self):
        """`daponte package check` and `pack` in Da Ponte: the same problems (every source, a library's license, README
        and docs, the targets, the tests, daponte.lock), the same summary, and the same archive, byte for byte."""
        lib = "module kit {\n    /// Twice the length.\n    export fn double(x: Length) -> Length = x * 2;\n}\n"
        manifest = ('[package]\nname = "kit"\nversion = "0.1.0"\nedition = "robotics-1"\nkind = "library"\n'
                    'entry = "src/lib.dp"\nlicense = "MIT"\n')
        tests = ('module kit {\n    /// Twice the length.\n    export fn double(x: Length) -> Length = x * 2;\n\n    @test\n'
                 '    module checks {\n        import std.test as t;\n        const doubles = t.check(double(2 mm) == 4 mm, "doubles");\n'
                 '        const wrong = t.check(double(2 mm) == 5 mm, "wrong on purpose");\n    }\n}\n')
        robot = ('module kit {\n    /// A value.\n    export const plate = 3;\n    const hidden = 2;\n    /// Inner.\n'
                 '    export module inner {\n        /// A value.\n        export const v = 1;\n    }\n}\n')
        cases = {
            "ok": {"daponte.toml": manifest, "src/lib.dp": lib, "README.md": "# kit\n"},
            "incomplete": {"daponte.toml": manifest.replace('license = "MIT"\n', ""), "src/lib.dp": "module kit {\n    const hidden = 1;\n}\n"},
            "undocumented": {"daponte.toml": manifest, "README.md": "x",
                             "src/lib.dp": "module kit {\n    export const plain = 1;\n    export fn f(x: Int) -> Int = x;\n}\n"},
            "bad_source": {"daponte.toml": manifest, "src/lib.dp": lib, "src/extra.dp": "module extra {\n    const a: Length = 3 s;\n}\n",
                           "README.md": "x"},
            "targets": {"daponte.toml": manifest + '\n[targets.fw]\nkind = "firmware"\nexport = "nowhere"\n[targets.h]\nkind = "cad"\n'
                        'export = "hidden"\n[targets.m]\nkind = "firmware"\nexport = "inner"\n[targets.n]\nkind = "cad"\nexport = "inner.v"\n'
                        '[targets.x]\nkind = "cad"\nexport = "plate.q"\n', "src/lib.dp": robot, "README.md": "x"},
            "tests": {"daponte.toml": manifest, "src/lib.dp": tests, "README.md": "x", "tests/more.dp": tests.replace("wrong on", "again on")},
            "assets": {"daponte.toml": manifest + '\n[assets]\nroots = ["assets"]\n', "src/lib.dp": lib, "README.md": "x", "LICENSE": "MIT\n",
                       "assets/sub/b.txt": "b", "src/Zeta.dp": "module zeta {\n}\n", "src/sub/alpha.dp": "module alpha {\n}\n"},
        }
        cases.update({name: CASES[name] for name in ("lock_good", "lock_changed", "bad_version", "dep_ok")})
        for name, files in cases.items():
            root = write_package(self.dir / "package" / name / "pkg", name, files).parents[1]
            if name == "assets":
                (root / "assets" / "a.bin").write_bytes(bytes(range(256)))
            for action in ("check", "pack"):
                with self.subTest(name=name, action=action):
                    shown = []
                    for extra in ([], ["--python"]):
                        out, err = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = cli_main(["package", action, str(root)] + extra)
                        archives = {p.name: p.read_bytes() for p in (root / "dist").glob("*.zip")}
                        shutil.rmtree(root / "dist", ignore_errors=True)
                        shown.append((code, out.getvalue(), err.getvalue(), archives))
                    self.assertEqual(shown[0], shown[1])

    def test_docs_written_as_python_writes_them(self):
        """`daponte docs` in Da Ponte (docs.dp): the same pages, Markdown and HTML, for single files and packages, each
        declaration's signature, doc, types with units, data and stage as docs.py writes them."""
        examples = ROOT / "examples"
        for path, fmt in (("turret", "md"), ("forearm", "html"), ("robot_math", "md"), ("balancer.dp", "md"),
                          ("frames.dp", "html"), ("circuit_boards.dp", "md")):
            with self.subTest(path=path, format=fmt):
                src = examples / path
                if missing("".join(f.read_text(encoding="utf-8") for f in ([src] if src.is_file() else src.rglob("*.dp")))):
                    continue
                shown = []
                for side, extra in (("native", []), ("python", ["--python"])):
                    out_dir = self.dir / "docs" / f"{path}-{fmt}-{side}"
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = cli_main(["docs", str(examples / path), "--out", str(out_dir), "--format", fmt] + extra)
                    pages = {p.name: p.read_text(encoding="utf-8") for p in sorted(out_dir.iterdir())} if out_dir.is_dir() else {}
                    shown.append((code, out.getvalue().replace(str(out_dir), "OUT"), err.getvalue(), pages))
                self.assertEqual(shown[0], shown[1])
                self.assertIn("index." + fmt, shown[0][3])

    def test_inspect_as_python_does(self):
        """`daponte inspect` in Da Ponte: an artifact's metadata, each file matching, edited or missing, a policy's
        waivers, and an artifact with no metadata."""
        import hashlib
        import json

        folder = self.dir / "inspect"
        folder.mkdir()
        (folder / "part.step").write_bytes(b"ISO-10303-21;\n")
        (folder / "part.stl").write_bytes(b"solid x\n")
        meta = {"artifact_id": "kit:part@0123456789abcdef", "artifact_type": "cad.step", "schema_version": 1,
                "producer": {"daponte": "0.6.0", "backend": "cadquery"},
                "source": {"declaration": "parts.part", "file": "src/main.dp", "line": 12},
                "inputs": {"package": {"name": "kit"}, "declarations": {"parts.part": "ab", "parts.w": "cd"}},
                "created": "2026-12-10T10:00:00+00:00",
                "reproducibility": {"class": "content", "meaning": "the same inputs give identical bytes"},
                "provenance": {"sources": "synthetic: w", "policy": {"name": "release", "waivers_used": [{"value": "w"}]}},
                "content": {"part.step": hashlib.sha256(b"ISO-10303-21;\n").hexdigest(), "part.stl": "0" * 64,
                            "part.3mf": "1" * 64}}
        (folder / "part.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        for target in ("part.step", "part.meta.json", "part.stl", "other.obj"):
            with self.subTest(target):
                a, b = self.run_both(["inspect", str(folder / target)])
                self.assertEqual(a, b)

    def test_diff_as_python_does(self):
        """`daponte diff` in Da Ponte (trace.dp): a model trace against a recording, each joint's lag, offset and largest
        error, revisions that differ, a joint the recording lacks, a gap, and logs that are not valid."""
        import json

        from test_teach import demo, write_log

        def gap(t):
            lines = t.split("\n")
            lines.insert(5, json.dumps({"s": "q_elbow", "missing_from": 1.25, "missing_to": 1.5, "reason": "dropout"}))
            return "\n".join(lines)

        def header(change):
            def edit(t):
                lines = t.split("\n")
                h = json.loads(lines[0])
                change(h)
                lines[0] = json.dumps(h)
                return "\n".join(lines)
            return edit

        cases = [
            ("lag", {}, ["--tolerance-deg", "5"]),
            ("tight", {}, ["--tolerance-deg", "0.5"]),
            ("default_tol", {"delay": 0.0}, []),
            ("revisions", {"rec_rev": "rev-b"}, []),
            ("cross", {"rec_rev": "rev-b"}, ["--cross-revision", "--tolerance-deg", "5"]),
            ("missing", {"drop_elbow": True}, ["--tolerance-deg", "5"]),
            ("offset", {"offset": 2.0, "delay": 0.1}, ["--tolerance-deg", "1.5"]),
            ("gap", {"edit": gap}, ["--tolerance-deg", "5"]),
            ("schema", {"edit": header(lambda h: h.update(schema="other/2"))}, []),
            ("kind", {"edit": header(lambda h: h["streams"][0].update(kind="guessed"))}, []),
            ("norev", {"edit": header(lambda h: h.pop("revisions"))}, []),
            ("truncated", {"edit": lambda t: t.rstrip("\n") + '\n{"s": "q_elbow", "seq": 9'}, ["--tolerance-deg", "5"]),
            ("garbage", {"edit": lambda t: t.replace("\n", "\nnot json\n", 2)}, []),
            ("backwards", {"edit": lambda t: t.rstrip("\n") + '\n{"s": "q_elbow", "seq": 3, "t": 9, "v": 0}\n'}, []),
        ]
        for name, kw, extra in cases:
            with self.subTest(name):
                d = self.dir / "diff" / name
                d.mkdir(parents=True)
                ts, sh, el = demo()
                write_log(d / "sim.vlog", "rev-a", {"shoulder": (ts, sh), "elbow": (ts, el)})
                ts2, sh2, el2 = demo(delay=kw.get("delay", 0.03), offset_deg=kw.get("offset", 0.0))
                rec = {"shoulder": (ts2, sh2)} if kw.get("drop_elbow") else {"shoulder": (ts2, sh2), "elbow": (ts2, el2)}
                write_log(d / "rec.vlog", kw.get("rec_rev", "rev-a"), rec, kind="measured")
                if "edit" in kw:
                    p = d / "rec.vlog"
                    p.write_text(kw["edit"](p.read_text(encoding="utf-8")), encoding="utf-8", newline="")
                a, b = self.run_both(["diff", str(d / "sim.vlog"), str(d / "rec.vlog"), *extra])
                self.assertEqual(a, b)

    def test_names_explained_as_python_explains_them(self):
        """`daponte explain NAME` in Da Ponte: each declaration of a file and of a package (where it is, its doc, type and
        uses, the parameters it rests on, its data and value), a name that is not declared, and a source that does
        not check."""
        from daponte.driver import check_file

        bad = self.dir / "explain" / "bad.dp"
        bad.parent.mkdir(parents=True)
        bad.write_text("module m {\n    const x = 1 mm + 2 s;\n}\n", encoding="utf-8")
        cases = [("x", bad), ("nope_name", ROOT / "examples" / "frames.dp")]
        for path in (ROOT / "examples" / "frames.dp", ROOT / "examples" / "robot_math"):
            entry = path if path.is_file() else path / "src" / "lib.dp"
            names = [s.qualified for s in check_file(entry).checker.symbols]
            cases += [(n if k % 2 else n.split(".")[-1], path) for k, n in enumerate(names)]
        for what, path in cases:
            with self.subTest(f"{path.name} {what}"):
                a, b = self.run_both(["explain", what, str(path)])
                self.assertEqual(a, b)

    def test_impact_as_python_works_it_out(self):
        """`daponte impact` in Da Ponte: what depends on a constant or function, and with --to what a new value changes:
        constants that now fail (each one that was being worked out when it failed), those not worked out because
        something they need fails, the checks that flip, the JSON report, and a new value that does not check or is
        not an expression."""
        chain = self.dir / "impact" / "chain.dp"
        chain.parent.mkdir(parents=True)
        chain.write_text("module m {\n    const a = 10 mm;\n    const b = a * 2;\n    const ok = b < 30 mm;\n"
                         "    const fine = b > 1 mm;\n    fn f(x: Length) -> Length = x + 1 mm;\n    const c = f(a);\n"
                         "    const late = d + 1;\n    const big = sqrt(a / 1 mm - 5);\n    const d = big * 2;\n"
                         "    const e = d + 1;\n    const picks = [1, 2, 3][floor(a / 1 mm) - 8];\n"
                         "    const later = picks + 1;\n}\n", encoding="utf-8")
        cases = [["a"], ["a", "--to", "1 mm"], ["a", "--to", "20 mm"], ["a", "--to", "-3 mm"],
                 ["a", "--to", "1 mm", "--format", "json"], ["a", "--to", "9 mm"], ["f"], ["m.f", "--to", "1 mm"],
                 ["no_such_name"], ["a", "--to", "3 s"], ["a", "--to", '"x"'], ["a", "--to", "nope + 1 mm"], ["a", "--to", "3 +"],
                 ["a", "--to", "1 mm)"], ["a", "--to", '"abc'], ["a", "--to", "1 mm 2"]]
        for extra in cases:
            with self.subTest(" ".join(extra)):
                a, b = self.run_both(["impact", str(chain)] + extra)
                self.assertEqual(a, b)
        for extra in (["width"], ["nope"]):  # a package: its entry
            with self.subTest("forearm " + " ".join(extra)):
                a, b = self.run_both(["impact", str(ROOT / "examples" / "forearm")] + extra)
                self.assertEqual(a, b)
        frames = ROOT / "examples" / "frames.dp"
        for extra in (["upper_arm_length"], ["elbow_angle", "--format", "json"], ["elbow_angle", "--to", "100 deg"], ["upper_arm_length", "--to", "900 mm", "--format", "json"]):
            with self.subTest("frames " + " ".join(extra)):
                a, b = self.run_both(["impact", str(frames)] + extra)
                self.assertEqual(a, b)

    def test_impact_shows_a_changed_record_by_field_as_python_does(self):
        """`daponte impact --to` in Da Ponte: a record that changes is shown field by field (nested records followed,
        unchanged fields left out), in the text and in the JSON."""
        from test_impact_json import RECORDS

        sail = self.dir / "impact_records" / "sail.dp"
        sail.parent.mkdir(parents=True)
        sail.write_text(RECORDS, encoding="utf-8")
        shown = []
        for extra in (["density", "--to", "0.8"], ["density", "--to", "0.8", "--format", "json"], ["density", "--to", "0.7"]):
            with self.subTest(" ".join(extra)):
                a, b = self.run_both(["impact", str(sail)] + extra)
                self.assertEqual(a, b)
                shown.append(a[1])
        self.assertIn("    sail.inner.area            7 m^2 → 8 m^2\n", shown[0])
        self.assertIn('"name": "inner.area"', shown[1])
        placed = self.dir / "impact_records" / "placed.dp"
        placed.write_text("module m {\n    export @cad module parts {\n        import std.cad as cad;\n        import std.assembly as asm;\n"
                          "        export const w = 10 mm;\n        export const plate = cad.extrude(cad.rect(w, w), 2 mm);\n"
                          "        export const one = asm.place(plate, \"p1\", at: [20 mm, 0 mm, 0 mm]);\n"
                          "        export const both = asm.assembly([one, asm.place(plate, \"p2\")]);\n    }\n}\n", encoding="utf-8")
        a, b = self.run_both(["impact", str(placed), "w", "--to", "12 mm"])  # a placed part that changed shape changed
        self.assertEqual(a, b)
        self.assertIn("changed (3)", a[1])
        from test_impact_json import UNRELATED_FAILURE

        sail.write_text(UNRELATED_FAILURE, encoding="utf-8")
        for extra in (["a"], ["a", "--format", "json"], ["a", "--to", "1 mm"]):  # without --to, `broken` is not needed
            with self.subTest("unrelated " + " ".join(extra)):
                a, b = self.run_both(["impact", str(sail)] + extra)
                self.assertEqual(a, b)

    def test_syntax_mistakes_get_the_help_python_gives(self):
        """A common syntax mistake (def, let, struct, a for loop in parentheses, a record built with braces, +=,
        elif...) is reported with the right syntax in its help line, natively as in Python."""
        mistakes = {
            "def": "module m {\n    def f(x: Int) -> Int = x;\n}\n",
            "let": "module m {\n    let a = 3;\n}\n",
            "struct": "module m {\n    struct P { x: Length; }\n}\n",
            "assert": "module m {\n    @test module checks {\n        assert 1 < 2;\n    }\n}\n",
            "for_at_top": "module m {\n    for i in 0..3 { }\n}\n",
            "no_arrow": "module m {\n    fn f(x: Int): Int = x;\n}\n",
            "no_type": "module m {\n    fn f(x) -> Int = 1;\n}\n",
            "for_parens": "module m {\n    fn f(n: Int) -> Int {\n        var s = 0;\n        for (i in 0..n) { s = s + i; }\n        return s;\n    }\n}\n",
            "for_equals": "module m {\n    fn f(n: Int) -> Int {\n        var s = 0;\n        for i = 0..n { s = s + i; }\n        return s;\n    }\n}\n",
            "loop_list": "module m {\n    const xs = [for i in 0..3 { i }];\n}\n",
            "comma_fields": "module m {\n    record P { x: Length, y: Length }\n}\n",
            "brace_record": "module m {\n    record P { x: Length; }\n    const p = P { x: 1 mm };\n}\n",
            "equals_arg": "module m {\n    record P { x: Length; }\n    const p = P(x = 1 mm);\n}\n",
            "plus_equals": "module m {\n    fn f() -> Int {\n        var y = 0;\n        y += 2;\n        return y;\n    }\n}\n",
            "elif": "module m {\n    fn f(x: Int) -> Int {\n        var y = 0;\n        if x > 0 { y = 1; } elif x < 0 { y = 2; }\n        return y;\n    }\n}\n",
            "no_return": "module m {\n    fn f(x: Int) -> Int { x + 1 }\n}\n",
            "import_file": "module m {\n    import \"geo.dp\";\n}\n",
            "mega": "module m {\n    const w = 40 mm;\n    const a = 12 Mm;\n    const b = 12 [Mm/s];\n}\n",
            "stars": "module m {\n    const a = 2 ** 3;\n}\n",
            "pow": "module m {\n    const a = pow(2, 3);\n}\n",
            "no_import": "module m {\n    @test module checks {\n        export const a = test.expect(1 < 2, \"x\");\n    }\n}\n",
        }
        for name, src in mistakes.items():
            with self.subTest(name):
                f = self.dir / "mistakes" / (name + ".dp")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(src, encoding="utf-8")
                a, b = self.run_both(["check", str(f)])
                self.assertEqual(a, b)
                self.assertIn("= help: ", a[2])

    def test_ros_messages_converted_as_python_converts_them(self):
        """`daponte ros-msg` in Da Ponte (rosmsg.dp): fields, lists fixed and unbounded, constants of every type, the
        built-in messages they reach, dependencies first, and each mistake (an unknown type, a line that is not a
        field, a message that holds itself), a file that cannot be read and one that cannot be written."""
        from test_ros_msg import ARM_STATUS, JOINT_STATE

        cases = {
            "both": {"JointState.msg": JOINT_STATE, "ArmStatus.msg": ARM_STATUS},
            "unknown": {"A.msg": "my_pkg/Unknown thing\n"},
            "noname": {"B.msg": "float64\n"},
            "loop": {"Loop.msg": "Loop next\n"},
            "consts": {"K.msg": "# Constants of every kind.\nstring NAME='arm \"one\"'\nbool ON=True\nbool OFF=0\n"
                                "float64 PI=3\nfloat32 E=1e3\nint32 N = -4\nfloat64 x 0.5\nstring<=10 label\n"
                                "int8[4] four # four\nTwist t\nWrench w # a wrench\nHeader h\nstring[] names\n"},
            "crlf": {"E.msg": "float64 a\r\nfloat64 b\r\n"},
        }
        for name, files in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "ros" / name
                    paths = []
                    for rel, text in files.items():
                        p = d / rel
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(text.encode("utf-8"))
                        paths.append(str(p))
                    out = d / "msgs.dp"
                    if out.exists():
                        out.unlink()
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(["ros-msg"] + paths + ["--out", str(out), "--module", "robot_msgs"]
                                        + (["--python"] if side == "python" else []))
                    shown.append((code, o.getvalue(), e.getvalue(), out.read_bytes() if out.exists() else None))
                self.assertEqual(shown[0], shown[1])
        d = self.dir / "ros" / "unread"
        d.mkdir(parents=True)
        (d / "A.msg").write_text("float64 a\n", encoding="utf-8")
        (d / "out").mkdir()
        for name, files, out in (("missing", [d / "A.msg", d / "Gone.msg"], d / "m.dp"), ("unwritable", [d / "A.msg"], d / "out")):
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(["ros-msg"] + [str(f) for f in files] + ["--out", str(out), "--module", "m"]
                                        + (["--python"] if side == "python" else []))
                    shown.append((code, o.getvalue(), e.getvalue()))
                self.assertEqual(shown[0], shown[1])
                self.assertEqual(shown[0][0], 1)

    def test_ir_as_python_prints_it(self):
        """`daponte ir` in Da Ponte: the typed IR device.dp lowers (records, enums, constants, functions and their bodies,
        and what stays on the host and why, generic functions with their type parameters and each call's type
        arguments) printed as ir.dump prints it."""
        from test_generics import FNS

        for name in ("balancer.dp", "joint_controller.dp", "can_arm.dp", "frames.dp", "arm_model.dp"):
            with self.subTest(name):
                a, b = self.run_both(["ir", str(ROOT / "examples" / name)])
                self.assertEqual(a, b)
        generic = self.dir / "ir_generic.dp"
        generic.write_text("module m {\n" + FNS + "export const a = last([1 mm, 2 mm], 2);\nexport const b = mean([10 deg, 20 deg], 2);\n"
                           "export const p = swap(Pair(a: 1, b: 2));\nexport fn f(x: Length, y: Length) -> Length = biggest(Pair(a: x, b: y)) + last([x, y], 1);\n"
                           "export fn g(o: Option<Int>) -> Int = or_else(o, 3);\n}\n", encoding="utf-8")
        a, b = self.run_both(["ir", str(generic)])
        self.assertEqual(a, b)

    def test_choices_resolved_as_python_resolves_them(self):
        """`daponte resolve` in Da Ponte (choices.dp): each search method, a stale record re-resolved or kept under the
        exploratory policy, a choice no candidate satisfies, daponte.choices as written, and `daponte eval` reading it."""
        from test_choose import ARM
        from test_optimize import SRC

        opt = lambda m, c="length >= 100 mm": SRC.replace("METHOD", m).replace("CONSTRAINT", c)
        cases = {
            "arm": [(ARM.replace("REACH", "330 mm"), [])],
            "arm_all": [(ARM.replace("REACH", "330 mm"), []), (ARM.replace("REACH", "330 mm"), ["--all"])],
            "arm_stale": [(ARM.replace("REACH", "330 mm"), []), (ARM.replace("REACH", "360 mm"), [])],
            "arm_keep": [(ARM.replace("REACH", "330 mm"), []), (ARM.replace("REACH", "360 mm"), ["--keep-stale"])],
            "arm_infeasible": [(ARM.replace("REACH", "600 mm"), [])],
            "golden": [(opt("golden(tolerance: 0.5 mm)"), [])],
            "random": [(opt("random(samples: 40, seed: 7)"), [])],
            "grid": [(opt("grid(step: 7 mm)"), [])],
            "ints": [("module m {\n    export const a = choose in 1 .. 10 minimizing (a - 4) * (a - 4);\n"
                      "    export const b = a + 1;\n}\n", [])],
            "none": [("module m {\n    export const a = 1;\n}\n", [])],
            "option_fails": [("module m {\n    const z = 5;\n    export const a = choose in [1, [1, 2][z]] minimizing a;\n}\n", [])],
            "range_fails": [("module m {\n    const z = 5;\n    export const a = choose in 1 .. [1, 2][z] minimizing a;\n}\n", [])],
        }
        for name, steps in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "resolve" / name / side
                    d.mkdir(parents=True, exist_ok=True)
                    f = d / "src.dp"
                    said = []
                    for text, extra in steps:
                        f.write_text(text, encoding="utf-8")
                        for argv in (["resolve", str(f)] + extra, ["eval", str(f)]):
                            o, e = io.StringIO(), io.StringIO()
                            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                                code = cli_main(argv + (["--python"] if side == "python" else []))
                            said.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D")))
                        ch = d / "daponte.choices"
                        said.append(ch.read_text(encoding="utf-8") if ch.exists() else None)
                    shown.append(said)
                self.assertEqual(shown[0], shown[1])

    def test_monte_carlo_as_python_samples_it(self):
        """`daponte eval --monte-carlo` in Da Ponte (spec 6.8): each source drawn from its band as montecarlo.py draws it
        (uniform, and normal with ±3σ = the band), a source used twice drawn once per sample, samples that fail
        counted with the first error, records and vectors row by row, and other seeds."""
        arm = ("module m {\n    const l1 = 160 mm ± 0.1 mm;\n    const l2 = 180 mm ± 0.15 mm;\n    const q = 30 deg ± 0.3 deg;\n"
               "    export const x = l1 * cos(q) + l2 * cos(q + 45 deg);\n    export const twice = l1 + l1;\n"
               "    export const pt = point(l1, l2, 0 mm, frame: base);\n    frame base;\n}\n")
        cases = {
            "uniform": (arm, ["--monte-carlo", "40", "--seed", "5"]),
            "normal": (arm, ["--monte-carlo", "30", "--distribution", "normal"]),
            "band": ("module m {\n    export const a = 10 mm + 0.3 mm - 0.1 mm tol;\n    export const b = a * 2;\n}\n", ["--monte-carlo", "25", "--distribution", "normal", "--seed", "9"]),
            "fails": ("module m {\n    const x = 1 ± 2;\n    export const y = sqrt(x) * 1 mm;\n}\n", ["--monte-carlo", "50", "--seed", "2"]),
            "record": ("module m {\n    record P { a: Length; b: Length; }\n    const l = 10 mm ± 1 mm;\n    export const p = P(a: l * 2, b: l + 1 mm);\n}\n", ["--monte-carlo", "20"]),
            "negative_seed": (arm, ["--monte-carlo", "10", "--seed", "-3"]),  # random.seed takes its size
        }
        for name, (src, extra) in cases.items():
            with self.subTest(name):
                f = self.dir / "carlo" / (name + ".dp")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(src, encoding="utf-8")
                a, b = self.run_both(["eval", str(f)] + extra)
                self.assertEqual(a, b)
                self.assertIn("monte_carlo", a[1])
        for got in self.run_both(["eval", str(self.dir / "carlo" / "uniform.dp"), "--monte-carlo", "-4"]):
            self.assertEqual(got[0], 1)  # no sample: refused (Python stopped with a ValueError)
            self.assertIn("error: --monte-carlo needs at least one sample", got[2])

    def test_pins_shown_as_python_shows_them(self):
        """A pin, a part's pins and a reference to one in Da Ponte, as Python shows them (it had printed its own
        dataclasses, every quantity's internals and all)."""
        f = self.dir / "pins.dp"
        f.write_text("module t { export @electrical module e {\n    import std.electrical as elec;\n"
                     "    export const p = elec.pin(name: \"vplus\", kind: \"power_in\", min: 4.8 V, max: 6.6 V, draw: 1.5 A);\n"
                     "    export const g = elec.pin(name: \"gnd\", kind: \"ground\");\n"
                     "    export const servo = elec.part(name: \"servo\", pins: [p, g]);\n"
                     "    export const r = servo.pins.vplus;\n    export const all = servo.pins;\n} }\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertIn("e.p     = Pin(vplus: power_in, min 4.8 V, max 6.6 V, draw 1.5 A)\n", a[1])
        self.assertIn("e.r     = PinRef(servo.vplus: power_in)\n", a[1])
        self.assertIn("e.all   = Pins(servo: vplus, gnd)\n", a[1])

    def test_motor_sections_analysed_as_python_analyses_them(self):
        """std.motor.analyze in Da Ponte (magnetics.py: the section meshed by the CAD worker's Gmsh, the field by the
        numeric worker's LAPACK): what `daponte eval` prints, the machine from_fea makes of it, and an analysis with no
        current, which has no inductances."""
        import importlib.util

        if native.cad_worker() is None or native.num_worker() is None or importlib.util.find_spec("gmsh") is None:
            self.skipTest("needs Gmsh, Open CASCADE and LAPACK set up for Da Ponte, and gmsh for Python")
        section = ("    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,\n"
                   "        slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm);\n")
        cases = {
            "loaded": ("    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);\n"
                       "    export const m = mot.from_fea(fea, name: \"fea motor\", resistance: 50 mohm, max_current: 15 A);\n"
                       "    export const flux = fea.flux;\n    export const ld = fea.ld;\n    export const ripple = fea.ripple;\n"
                       "    export const gap = fea.gap_flux;\n"),
            "unloaded": ("    export const fea = mot.analyze(sec, current: 0 A, positions: 4, mesh: 6 mm);\n"
                         "    export const m = mot.from_fea(fea, name: \"fea motor\", resistance: 50 mohm, max_current: 15 A);\n"),
        }
        loaded = cases["loaded"]
        # two solves side by side (io.run_each in Da Ponte, a process pool in Python): the same numbers
        cases["jobs"] = loaded.replace("mesh: 6 mm);", "mesh: 6 mm, jobs: 2);", 1)
        # the whole section meshed again at each rotor angle, as before the moving band
        cases["remesh"] = loaded.replace("mesh: 6 mm);", "mesh: 6 mm, remesh: true);", 1)
        # an outer rotor, and slots with tooth tips: other sections, the same questions
        others = {
            "outer": ("    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 40 mm, bore: 10 mm, slot_depth: 10 mm,\n"
                      "        slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm,\n"
                      "        outer_rotor: true, back_iron: 4 mm);\n"),
            "tips": section.replace("length: 50 mm);", "length: 50 mm,\n        slot_opening: 1.5 mm, tip_depth: 1.5 mm);"),
            "teeth": section.replace("slot_width: 4 mm", "tooth_width: 4.5 mm"),
        }
        for name, body in list(cases.items()) + [(k, None) for k in others]:
            if body is None:
                body = loaded
            sec_text = others.get(name, section)
            with self.subTest(name):
                f = self.dir / f"motor_{name}.dp"
                f.write_text("module t {\n    import std.motor as mot;\n" + sec_text + body + "}\n", encoding="utf-8")
                a, b = self.run_both(["eval", str(f)])
                self.assertEqual(a, b)
                self.assertIn("2D magnetostatic FEA" if name != "unloaded" else "the analysis has no inductances", a[1] + a[2])
                if name == "remesh":
                    self.assertIn("meshed again at each rotor angle", a[1])

    def test_magnet_loss_as_python_finds_it(self):
        """std.motor.magnet_loss in Da Ponte: the sweep over one period of the machine with the q current on, pole 0's
        magnet sampled by the numeric worker, each piece's loss as a plate (cut along and across); an outer rotor
        too; and the refusals alike."""
        import importlib.util

        if native.cad_worker() is None or native.num_worker() is None or importlib.util.find_spec("gmsh") is None:
            self.skipTest("needs Gmsh, Open CASCADE and LAPACK set up for Da Ponte, and gmsh for Python")
        sections = {
            "inner": "outer: 60 mm, bore: 35 mm, slot_depth: 12 mm, slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm",
            "outer": "outer: 40 mm, bore: 10 mm, slot_depth: 10 mm, slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm, outer_rotor: true, back_iron: 4 mm",
        }
        for name, sec in sections.items():
            with self.subTest(name):
                f = self.dir / f"magnet_loss_{name}.dp"
                f.write_text("module t {\n    import std.motor as mot;\n"
                             f"    export const sec = mot.section(pole_pairs: 4, slots: 24, {sec});\n"
                             "    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);\n"
                             "    export const p = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 4, segments: 3);\n"
                             "    export const q = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 4, across: 2);\n}\n",
                             encoding="utf-8")
                a, b = self.run_both(["eval", str(f)])
                self.assertEqual(a, b)
                self.assertRegex(a[1], r"(?m)^p +=")
        f = self.dir / "magnet_loss_bad.dp"
        f.write_text("module t {\n    import std.motor as mot;\n"
                     f"    export const sec = mot.section(pole_pairs: 4, slots: 24, {sections['inner']});\n"
                     "    export const fea = mot.analyze(sec, current: 0 A, positions: 4, mesh: 6 mm);\n"
                     "    export const p = mot.magnet_loss(fea, speed: 3000 rpm);\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertIn("needs the analysis's current", a[1] + a[2])

    def test_motor_waveforms_skew_and_demag_as_python_finds_them(self):
        """std.motor.analyze's torque and cogging waveforms (cogging over its own period), a step skew and the
        magnets' worst field in Da Ponte, mot.demag, the refusals; and a 24-slot, 28-pole joint motor's section at a 2 mm mesh, which
        failed in the native compiler with a division by zero (roadmap 196h)."""
        import importlib.util

        if native.cad_worker() is None or native.num_worker() is None or importlib.util.find_spec("gmsh") is None:
            self.skipTest("needs Gmsh, Open CASCADE and LAPACK set up for Da Ponte, and gmsh for Python")
        inner = ("outer: 60 mm, bore: 35 mm, slot_depth: 12 mm, slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, "
                 "remanence: 1.2 T, turns: 20, length: 50 mm")
        f = self.dir / "motor_waves.dp"
        f.write_text("module t {\n    import std.motor as mot;\n"
                     f"    export const sec = mot.section(pole_pairs: 4, slots: 24, {inner});\n"
                     "    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);\n"
                     "    export const sk = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, skew: 15 deg, skew_steps: 2);\n"
                     "    export const waves = fea.torque_wave;\n    export const cogs = sk.cogging_wave;\n"
                     "    export const worst = fea.min_h;\n"
                     "    export const d = mot.demag(fea, hcj: 955 [kA/m], temperature: 100 degC);\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertRegex(a[1], r"(?m)^d +=")
        self.assertIn("2-step skew over 15 deg", a[1])
        for body, why in (("mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, skew_steps: 3)", "skew_steps needs the skew"),
                          ("mot.demag(mot.analyze(sec, current: 0 A, positions: 4, mesh: 6 mm), hcj: 955 [kA/m], temperature: 20 degC)",
                           "needs the analysis's current")):
            with self.subTest(why):
                g = self.dir / "motor_waves_bad.dp"
                g.write_text("module t {\n    import std.motor as mot;\n"
                             f"    export const sec = mot.section(pole_pairs: 4, slots: 24, {inner});\n"
                             f"    export const x = {body};\n}}\n", encoding="utf-8")
                a, b = self.run_both(["eval", str(g)])
                self.assertEqual(a, b)
                self.assertIn(why, a[1] + a[2])
        h = self.dir / "joint_fine.dp"
        h.write_text("module t {\n    import std.motor as mot;\n"
                     "    export const sec = mot.section(pole_pairs: 14, slots: 24, outer: 46 mm, bore: 36 mm, slot_depth: 7.5 mm, "
                     "slot_width: 6.03 mm, airgap: 0.5 mm, magnet: 2.5 mm, magnet_arc: 0.85, remanence: 1.37 T, turns: 11, length: 15 mm);\n"
                     "    export const fea = mot.analyze(sec, current: 15 A, positions: 6, mesh: 2 mm);\n"
                     "    export const torque = fea.torque;\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(h)])
        self.assertEqual(a, b)
        self.assertNotIn("NUMERIC_DIVISION_BY_ZERO", a[1] + a[2])
        self.assertRegex(a[1], r"(?m)^torque +=")

    def test_keepouts_of_placed_parts_as_python_makes_them(self):
        """motion.keepout_of in Da Ponte around a part and around an assembly's placed parts (the box of the shape
        where it stands, turned or not, measured by the CAD worker)."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "keepouts.dp"
        f.write_text("module t {\nframe base;\nexport @cad module parts {\n    import std.cad as cad;\n    import std.assembly as asm;\n"
                     "    export const block = cad.translate(cad.box(size: [60 mm, 40 mm, 20 mm]), x: 200 mm, y: 150 mm);\n"
                     "    export const pin = cad.extrude(cad.circle(4 mm), 20 mm);\n"
                     "    export const placed = asm.place(block, id: \"b1\", at: [10 mm, -30 mm, 5 mm], rotate: 30 deg);\n"
                     "    export const p2 = asm.place(pin, id: \"p2\", at: [0 mm, 50 mm, 0 mm]);\n}\n"
                     "export @motion module mo {\n    import std.motion as motion;\n"
                     "    export const z = motion.keepout_of(parts.block, frame: base, margin: 5 mm);\n"
                     "    export const zi = motion.keepout_of(parts.placed, frame: base, margin: 5 mm);\n"
                     "    export const zp = motion.keepout_of(parts.p2, frame: base);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("81.96 × 74.64 × 30 mm box incl. margin", a[1])

    def test_tangent_arcs_after_splines_made_as_python_makes_them(self):
        """An outline's tangent arc after a spline (and another after that) in Da Ponte: the CAD worker takes the
        spline's end tangent, as CadQuery's tangentArcPoint does."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "tangents.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                     "        cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), cad.tangent([30 mm, 25 mm]), cad.tangent([10 mm, 30 mm]),\n"
                     "        cad.line([0 mm, 20 mm])]), 5 mm);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("volume 6.03698 cm^3", a[1])

    def test_arc_corners_and_worker_offsets_made_as_python_makes_them(self):
        """Corners where an arc meets rounded in Da Ponte (the fillet tangent to a line and an arc, or two arcs, as Open
        CASCADE's 2-D fillet makes it), and offsets the evaluator does not work out itself (a spline, corner arcs the
        offset closes, an offset of an offset) made by the CAD worker through Open CASCADE's own 2-D offset."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "arcs.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const d = cad.extrude(cad.round_corners(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([30 mm, 0 mm]),\n"
                     "        cad.arc([30 mm, 20 mm], through: [40 mm, 10 mm]), cad.line([0 mm, 20 mm])]), 3 mm), 5 mm);\n"
                     "    export const e = cad.extrude(cad.round_corners(cad.outline(start: [0 mm, 0 mm], segments: [cad.arc([20 mm, 0 mm], through: [10 mm, -6 mm]),\n"
                     "        cad.arc([0 mm, 0 mm], through: [10 mm, 8 mm])]), 2 mm), 4 mm);\n"
                     "    export const f = cad.extrude(cad.round_corners(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([30 mm, 0 mm]),\n"
                     "        cad.arc([30 mm, 20 mm], through: [20 mm, 10 mm]), cad.line([0 mm, 20 mm])]), 2 mm), 5 mm);\n"
                     "    export const g = cad.extrude(cad.offset(cad.rounded_rect(width: 30 mm, height: 20 mm, radius: 3 mm), -4 mm), 5 mm);\n"
                     "    export const h = cad.extrude(cad.offset(cad.offset(cad.rect(30 mm, 20 mm), -3 mm), 5 mm), 5 mm);\n"
                     "    export const i = cad.extrude(cad.offset(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                     "        cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), cad.line([0 mm, 20 mm])]), 1.5 mm), 5 mm);\n"
                     "    export const j = cad.extrude(cad.offset(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([30 mm, 0 mm]),\n"
                     "        cad.arc([30 mm, 20 mm], through: [20 mm, 10 mm]), cad.line([0 mm, 20 mm])]), 2 mm), 5 mm);\n"
                     "}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 3.76608 cm^3", "volume 0.818303 cm^3", "volume 2.20602 cm^3", "volume 1.32 cm^3",
                     "volume 3.9727 cm^3", "volume 5.24638 cm^3", "volume 3.39159 cm^3"):
            self.assertIn(want, a[1])
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const p = cad.extrude(cad.offset(cad.circle(10 mm), -12 mm), 5 mm);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertIn("an inset of 12 mm closes this outline up. It can be inset by less than 10 mm", a[2])

    def test_drafts_of_concave_and_rounded_outlines_made_as_python_makes_them(self):
        """Extrudes with draft in Da Ponte of outlines with corners turned inward (where Open CASCADE's draft prism rounds
        the far end with a cone from the corner) and of arcs tangent to lines (drafted to cones)."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "drafts.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const l = cad.extrude(cad.polygon([[0 mm, 0 mm], [30 mm, 0 mm], [30 mm, 10 mm], [10 mm, 10 mm], [10 mm, 25 mm], [0 mm, 25 mm]]), 6 mm, draft: 5 deg);\n"
                     "    export const r = cad.extrude(cad.rounded_rect(width: 30 mm, height: 20 mm, radius: 4 mm), 8 mm, draft: 3 deg);\n"
                     "    export const u = cad.extrude(cad.polygon([[0 mm, 0 mm], [40 mm, 0 mm], [40 mm, 30 mm], [28 mm, 30 mm], [28 mm, 12 mm], [12 mm, 12 mm],\n"
                     "        [12 mm, 30 mm], [0 mm, 30 mm]]), 10 mm, draft: 4 deg);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 2.5291 cm^3", "volume 4.53541 cm^3", "volume 8.51186 cm^3"):
            self.assertIn(want, a[1])
        # drafted until the outline vanishes: a pyramid, a roof with a ridge, a cone
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const a = cad.extrude(cad.rect(10 mm, 10 mm), 20 mm, draft: 30 deg, closes: true);\n"
                     "    export const b = cad.extrude(cad.rect(10 mm, 6 mm), 20 mm, draft: 30 deg, closes: true);\n"
                     "    export const c = cad.extrude(cad.circle(5 mm), 20 mm, draft: 30 deg, closes: true);\n"
                     "    export const d = cad.extrude(cad.polygon([[0 mm, 0 mm], [10 mm, 0 mm], [5 mm, 8 mm]]), 20 mm, draft: 30 deg, closes: true);\n}\n}\n",
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 0.288675 cm^3", "volume 0.124708 cm^3", "volume 0.226725 cm^3", "volume 0.063999 cm^3"):
            self.assertIn(want, a[1])

    def test_lofts_between_different_edge_counts_made_as_python_makes_them(self):
        """A loft between outlines of different numbers of edges in Da Ponte: lofted by Open CASCADE's ThruSections with
        its own check of the wires' compatibility, as CadQuery's makeLoft lofts it (Gmsh's leaves that out)."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "lofts.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const a = cad.loft([cad.rect(30 mm, 20 mm), cad.on(cad.circle(8 mm), plane: \"xy\", at: 25 mm)]);\n"
                     "    export const b = cad.loft([cad.rect(30 mm, 30 mm), cad.on(cad.polygon([[10 mm, 0 mm], [5 mm, 8.66 mm], [-5 mm, 8.66 mm], [-10 mm, 0 mm],\n"
                     "        [-5 mm, -8.66 mm], [5 mm, -8.66 mm]]), plane: \"xy\", at: 20 mm)], ruled: true);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 9.62657 cm^3", "volume 10.9999 cm^3"):
            self.assertIn(want, a[1])

    def test_shells_hollowed_by_offset_as_python_hollows_them(self):
        """A shell Open CASCADE's thick solid cannot make (a loft with its edges filleted), hollowed in Da Ponte as
        cad_shapes._hollow hollows it: the part less its simple inward offset, carried out through the open side;
        and one whose cut comes back in pieces refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "shells.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    const loft = cad.loft([cad.rounded_rect(60 mm, 40 mm, 12 mm), cad.on(cad.rounded_rect(40 mm, 30 mm, 10 mm), plane: \"xy\", at: 120 mm)]);\n"
                     "    export const cast = cad.shell(cad.fillet(loft, edges: \"+z\", radius: 6 mm), thickness: 3 mm, open: \"-z\");\n}\n}\n",
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("volume 37.2724 cm^3", a[1])

    def test_imported_parts_bores_and_caps_made_as_python_makes_them(self):
        """cad.import_step, cad.bore (the part's cylinders read by Open CASCADE: which are holes, where their axes
        pass, the nearest one named) and cad.sphere_cap in Da Ponte, and a point near no hole refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        import test_step_import as steps

        steps._plate(self.dir / "link.step")
        steps._plate(self.dir / "cross.step", sideways=True)
        f = self.dir / "bores.dp"
        f.write_text(steps.SRC.replace("FILE", "link.step").replace("NEAR", "[200 mm, 3 mm, 0 mm]")
                     .replace("    }\n}\n", "        export const reach = l.to_next;\n    }\n"
                              "    export @cad module more {\n        import std.cad as cad;\n"
                              "        export const p = cad.bore(cad.import_step(\"cross.step\"), near: [100 mm, 0 mm, 1 mm], name: \"pin\");\n"
                              "        export const d = p.features.pin.diameter;\n"
                              "        export const cap = cad.sphere_cap(radius: 20 mm, height: 5 mm);\n    }\n}\n"),
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 77.3573 cm^3", "volume 76.3395 cm^3", "= 6 mm", "volume 1.4399 cm^3"):
            self.assertIn(want, a[1])
        miss = self.dir / "miss.dp"
        miss.write_text(steps.SRC.replace("FILE", "link.step").replace("NEAR", "[100 mm, 0 mm, 0 mm]"), encoding="utf-8")
        a, b = self.run_both(["eval", str(miss)])
        self.assertEqual(a, b)
        self.assertIn("holes in this part: diameter 22 mm through (0, 0, 0)", a[1] + a[2])

    def test_gears_drawn_as_python_draws_them(self):
        """cad.spur_gear (with a pressure angle, a shift and a helix) and cad.ring_gear in Da Ponte: the involute flanks as
        splines, the tip and root arcs; and pointed teeth and a thin ring refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "gears.dp"
        f.write_text("module t {\nexport @cad module c {\n    import std.cad as cad;\n"
                     "    export const a = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm, bore: 8 mm);\n"
                     "    export const b = cad.spur_gear(gear_module: 2 mm, teeth: 12, width: 10 mm, shift: 0.4, pressure_angle: 25 deg);\n"
                     "    export const r = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 72 mm);\n"
                     "    export const s = cad.ring_gear(gear_module: 1 mm, teeth: 24, width: 8 mm, outer: 34 mm);\n"
                     "    export const h = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 16 mm, helix: 20 deg, bore: 8 mm);\n"
                     "    export const hr = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 72 mm, helix: 20 deg);\n}\n}\n",
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        for want in ("volume 4.98621 cm^3", "volume 9.88418 cm^3", "volume 3.63223 cm^3", "volume 21.5016 cm^3", "volume 6.87695 cm^3"):
            self.assertIn(want, a[1])
        for body, why in (("cad.spur_gear(gear_module: 1 mm, teeth: 8, width: 5 mm, shift: 1.2)", "come to a point"),
                          ("cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 5 mm, outer: 62 mm)", "beyond its tooth roots"),
                          ("cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm, helix: 50 deg)", "under 45 deg"),
                          ("cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 67 mm, helix: 20 deg)", "tooth roots (66.3")):
            g = self.dir / "gear_bad.dp"
            g.write_text("module t { export @cad module c {\n import std.cad as cad;\n"
                         f"export const k = {body};\n}} }}\n", encoding="utf-8")
            a, b = self.run_both(["eval", str(g)])
            self.assertEqual(a, b)
            self.assertIn(why, a[1] + a[2])

    def test_a_sweep_runs_as_python_runs_it(self):
        """std.sweep in a program built by the compiler written in Da Ponte, its cases run the same way (each a
        `daponte run`), against the Python evaluator running both: the same table, the same failed case, the same
        best; and the sweep the same as each case worked out one at a time in the program."""
        import sys

        from test_sweep import PROGRAM

        prog = self.dir / "magnets.dp"
        prog.write_text(PROGRAM, encoding="utf-8")
        runner = self.dir / "sweep_case.py"
        runner.write_text("import sys\nsys.path.insert(0, %r)\nfrom daponte.cli import main\n"
                          "sys.exit(main(['run', sys.argv[1]] + (['--python'] if sys.argv[2] == 'python' else []) + ['--'] + sys.argv[3:]))\n"
                          % str(ROOT / "src"), encoding="utf-8")
        shown = []
        for side in ("native", "python"):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli_main(["run", str(prog)] + (["--python"] if side == "python" else [])
                                + ["--", sys.executable, str(runner), str(prog), side])
            shown.append((code, out.getvalue().replace("\r\n", "\n"), err.getvalue()))
        self.assertEqual(shown[0], shown[1])
        for want in ("same as worked out here: true", "same one at a time: true", "exact: 18 of 18", "in order: true"):
            self.assertIn(want, shown[0][1])
        self.assertIn("did not finish: exit status 1: error[NUMERIC_DIVISION_BY_ZERO]", shown[0][1])

    def test_cycloid_discs_drawn_as_python_draws_them(self):
        """cad.cycloid_disc in Da Ponte: one spline a lobe through the same points, the bore, and cusps, undercut and
        too large a bore refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "cycloid.dp"
        f.write_text("module t {\nexport @cad module c {\n    import std.cad as cad;\n"
                     "    export const d = cad.cycloid_disc(pins: 21, pin_circle: 80 mm, pin: 6 mm, eccentricity: 1.5 mm, "
                     "width: 8 mm, bore: 20 mm);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("volume 32.1225 cm^3", a[1])
        for body, why in (("pins: 21, pin_circle: 80 mm, pin: 6 mm, eccentricity: 2 mm", "cusps"),
                          ("pins: 21, pin_circle: 80 mm, pin: 14 mm, eccentricity: 1.5 mm", "undercut"),
                          ("pins: 21, pin_circle: 80 mm, pin: 6 mm, eccentricity: 1.5 mm, bore: 75 mm", "bore is larger")):
            g = self.dir / "cycloid_bad.dp"
            g.write_text("module t { export @cad module c {\n import std.cad as cad;\n"
                         f"export const k = cad.cycloid_disc({body}, width: 8 mm);\n}} }}\n", encoding="utf-8")
            a, b = self.run_both(["eval", str(g)])
            self.assertEqual(a, b)
            self.assertIn(why, a[1] + a[2])

    def test_edges_chosen_by_points_as_python_chooses_them(self):
        """cad.edges_at in Da Ponte: fillets and a chamfer of three sizes on edges picked by a point on each (as daponte
        import writes them), and a point on no edge, and one on two, refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "edges_at.dp"
        f.write_text("module t {\nexport @cad module c {\n    import std.cad as cad;\n"
                     "    const plain = cad.box(size: [60 mm, 40 mm, 15 mm]);\n"
                     "    const a = cad.fillet(plain, edges: cad.edges_at(points: [[0 mm, 20 mm, 7.5 mm]]), radius: 3 mm);\n"
                     "    const b = cad.fillet(a, edges: cad.edges_at(points: [[0 mm, -20 mm, -7.5 mm], [30 mm, 0 mm, -7.5 mm]]), radius: 1.5 mm);\n"
                     "    export const c = cad.chamfer(b, edges: cad.edges_at(points: [[0 mm, 20 mm, -7.5 mm]]), size: 1 mm);\n"
                     "    export const shown = cad.edges_at(points: [[0 mm, 20 mm, 7.5 mm]]);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("Edges(at 1 point)", a[1])
        for point, want in (("[0 mm, 19 mm, 7.5 mm]", "the point [0, 19, 7.5] mm is on no edge of the part"),
                            ("[30 mm, 20 mm, 7.5 mm]", "the point [30, 20, 7.5] mm is on 3 edges of the part, not one")):
            g = self.dir / "edges_off.dp"
            g.write_text("module t { export @cad module c {\n import std.cad as cad;\nconst plain = cad.box(size: [60 mm, 40 mm, 15 mm]);\n"
                         f"export const k = cad.fillet(plain, edges: cad.edges_at(points: [{point}]), radius: 1 mm);\n}} }}\n", encoding="utf-8")
            a, b = self.run_both(["eval", str(g)])
            self.assertEqual(a, b)
            self.assertIn(want, a[1] + a[2])

    def test_sides_found_after_a_fillet_along_a_spline(self):
        """Rounding one face of a part whose outline has splines, then the other: the "+z" / "-z" sides are found
        at the part's exact extent, as std_cad finds them (Gmsh's box bounds the spline fillet by its control
        points, so the CAD worker once found no edges on the second side: the arm's yoke cheek)."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "spline_sides.dp"
        f.write_text("module t {\nexport @cad module c {\n    import std.cad as cad;\n"
                     "    const side = cad.outline(start: [-44 mm, 0 mm], segments: [\n"
                     "        cad.line([44 mm, 0 mm]), cad.spline([28 mm, 61 mm], through: [[30 mm, 27.45 mm]]),\n"
                     "        cad.arc([-28 mm, 61 mm], through: [0 mm, 89 mm]),\n"
                     "        cad.spline([-44 mm, 0 mm], through: [[-30 mm, 27.45 mm]])]);\n"
                     "    const plate = cad.extrude(side, 12 mm, symmetric: true);\n"
                     "    export const up = cad.bounds(cad.fillet(cad.fillet(plate, edges: \"+z\", radius: 4 mm), edges: \"-z\", radius: 4 mm))[1];\n"
                     "    export const down = cad.volume(cad.fillet(cad.fillet(plate, edges: \"-z\", radius: 4 mm), edges: \"+z\", radius: 4 mm));\n}\n}\n",
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertNotIn("no edges found", a[1] + a[2])
        self.assertIn("58.7938 cm^3", a[1])

    def test_root_fillets_built_as_python_builds_them(self):
        """cad.root_fillet in Da Ponte: each wall's root filleted by a swept rolling-ball section (BRepFill_PipeShell's
        sweep, run by the CAD worker since Gmsh's library leaves that class out), on a flat plate and a curved hub;
        a post and a wall clear of the base refused alike."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "roots.dp"
        f.write_text("module t {\nexport @cad module c {\n    import std.cad as cad;\n"
                     "    const plate = cad.box(size: [60 mm, 40 mm, 4 mm]);\n"
                     "    export const rib = cad.root_fillet(base: plate, walls: cad.translate(cad.box(size: [40 mm, 2 mm, 10 mm]), z: 6.5 mm), radius: 1.5 mm);\n"
                     "    const hub = cad.revolve(cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [30 mm, 0 mm]),\n"
                     "        cad.line(to: [30 mm, 2 mm]), cad.spline(to: [10 mm, 20 mm], through: [[22 mm, 4 mm], [14 mm, 10 mm]]),\n"
                     "        cad.line(to: [0 mm, 20 mm])]));\n"
                     "    const blade = cad.extrude(cad.on(cad.polygon([[11 mm, 0.5 mm], [29 mm, 0.5 mm], [29 mm, 8 mm], [11 mm, 22 mm]]), plane: \"xz\"),\n"
                     "        1.2 mm, symmetric: true);\n"
                     "    export const blades = cad.root_fillet(base: hub, walls: cad.circular(blade, count: 8, axis: \"z\"), radius: 1.5 mm);\n}\n}\n",
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("volume 10.3986 cm^3", a[1])
        for wall in ("cad.translate(cad.cylinder(radius: 3 mm, height: 10 mm), z: 6 mm)", "cad.translate(cad.box(size: [10 mm, 2 mm, 5 mm]), z: 20 mm)"):
            g = self.dir / "refused.dp"
            g.write_text("module t { export @cad module c {\n import std.cad as cad;\nconst plate = cad.box(size: [60 mm, 40 mm, 4 mm]);\n"
                         f"export const k = cad.root_fillet(base: plate, walls: {wall}, radius: 1 mm);\n}} }}\n", encoding="utf-8")
            a, b = self.run_both(["eval", str(g)])
            self.assertEqual(a, b)
            self.assertIn("root_fillet: wall 1", a[1] + a[2])

    def test_urdfs_cycles_calibrations_and_settling_as_python_works_them_out(self):
        """mech.from_urdf, veh.cycle_file, meas.fit_offsets and meas.apply (a joint's zero offset), and kin.settle
        (MuJoCo, through the simulation worker) in Da Ponte."""
        import test_cycles as cycles
        import test_measure as measure
        import test_urdf_import as urdfs
        from helpers import wrap

        (self.dir / "arm.urdf").write_text(urdfs.ARM, encoding="utf-8")
        (self.dir / "cal.csv").write_text(measure.dataset(noise=0.0), encoding="utf-8")
        (self.dir / "sprint.csv").write_text("time,speed\n0,0\n5,100\n10,100\n15,0\n", encoding="utf-8")
        files = {
            "urdf.dp": "module arm {\n    frame world;\n    export @mechanics module m {\n        import std.mechanics as mech;\n"
                        "        export const robot = mech.from_urdf(file: \"arm.urdf\", base: world, tip: \"tool0\");\n"
                        "        export const reach = mech.max_reach(robot);\n"
                        "        export const tip = mech.fk(robot, [0.3 rad, -0.4 rad, 0.5 rad]);\n    }\n}\n",
            "cal.dp": wrap(measure.ARM + "export @measure module cal {\nimport std.measure as meas;\n"
                            "export const c = meas.fit_offsets(m.arm, data: \"cal.csv\", joints: [\"shoulder\", \"elbow\"]);\n"
                            "export const better = meas.apply(m.arm, c);\nexport const rep = c.report;\n}\n"
                            "export @mechanics module after {\nimport std.mechanics as mech;\n"
                            "export const tip = mech.fk(cal.better, [0.3 rad, 0.2 rad]);\n}"),
            "cycle.dp": cycles.model("export const sprint = veh.cycle_file(name: \"sprint\", file: \"sprint.csv\", speed_unit: \"km/h\");\n"
                                      "    export const d = veh.drive(car, sprint, kind: \"electric\");", p="40 kW"),
        }
        if native.sim_worker() is not None:
            gait = (ROOT / "tests" / "fixtures" / "eval_std" / "gait.dp").read_text(encoding="utf-8")
            files["settle.dp"] = gait[:gait.index("        export const stand")] + (
                "        export const stand = [0 deg, 30 deg, -60 deg, 0 deg, 30 deg, -60 deg, 0 deg, 30 deg, -60 deg,\n"
                "            0 deg, -30 deg, 60 deg, 0 deg, -30 deg, 60 deg, 0 deg, -30 deg, 60 deg];\n"
                "        export const st = kin.settle(robot, q: stand, duration: 1 s);\n        export const fell = st.fell;\n    }\n}\n")
        shown = {}
        for name, text in files.items():
            f = self.dir / name
            f.write_text(text, encoding="utf-8")
            a, b = self.run_both(["eval", str(f)])
            self.assertEqual(a, b, name)
            self.worked_out(f)
            shown[name] = a[1]
        self.assertIn("Robot<world>(4 joints", shown["urdf.dp"])
        self.assertIn("RMS residual", shown["cal.dp"])
        self.assertIn("cycle sprint: 0.2778 km in 15 s", shown["cycle.dp"])
        if "settle.dp" in shown:
            self.assertIn("stood after 1 s", shown["settle.dp"])
        g = self.dir / "pieces.dp"
        g.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    const body = cad.fillet(cad.loft([cad.rect(30 mm, 20 mm), cad.on(cad.rect(12 mm, 8 mm), plane: \"xy\", at: 20 mm)]), radius: 2 mm, edges: \"top\");\n"
                     "    export const closed = cad.shell(body, thickness: 1.5 mm);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(g)])
        self.assertEqual(a, b)
        from daponte import std_cad

        if std_cad.available():  # without CadQuery both stop at @cad, which the line above compares
            self.assertIn("volume 2.73271 cm^3", a[1])  # a filleted loft, which neither could hollow out before 0.8.2

    def test_laser_cuts_along_splines_measured_as_python_measures_them(self):
        """A laser job with a part whose top has a spline edge: in Da Ponte its cut is measured along the paths the mesh
        worker traces (the kerf offset, arc joins where sharp corners do not close the outline), as std_laser does."""
        if native.cad_worker() is None or native.mesh_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "leaf.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const leaf = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                     "        cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), cad.line([0 mm, 20 mm])]), 3 mm);\n}\n"
                     "export @fabricate(process: laser) module cut {\n    import std.laser as laser;\n"
                     "    const k40 = laser.cutter(name: \"test laser\", bed: [400 mm, 300 mm], kerf: 0.2 mm);\n"
                     "    const ply = laser.sheet(size: [200 mm, 150 mm], thickness: 3 mm, material: \"birch plywood\");\n"
                     "    export const job = laser.job(parts: [parts.leaf], sheet: ply, cutter: k40);\n}\n}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.worked_out(f)
        self.assertIn("0.131 m of cut", a[1])

    def test_profiles_round_splines_and_circles_cut_as_python_cuts_them(self):
        """cnc.profile in Da Ponte round an outline with a spline and round a whole circle: the CAD worker offsets the
        bottom face's outline with arc joins through Open CASCADE, and the edges are chained and chorded as
        std_cnc._outline chains them, so the G-code is Python's."""
        if native.cad_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        f = self.dir / "mill.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const leaf = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                     "        cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), cad.line([0 mm, 20 mm])]), 4 mm);\n"
                     "    export const disc = cad.extrude(cad.circle(15 mm), 4 mm);\n}\n"
                     "export @fabricate(process: cnc) module mill {\n    import std.cnc as cnc;\n"
                     "    const router = cnc.machine(name: \"test router\", travel: [300 mm, 300 mm, 60 mm], max_spindle: 24000 rpm, max_feed: 3000 [mm/min]);\n"
                     "    const em3 = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2, spindle: 20000 rpm, feed: 500 [mm/min]);\n"
                     "    export const leafy = cnc.job(part: parts.leaf, stock: cnc.stock(size: [60 mm, 30 mm, 4 mm], material: \"aluminium\"), machine: router,\n"
                     "                                 steps: [cnc.profile(tool: em3, depth_per_pass: 1 mm, tabs: 2)]);\n"
                     "    export const round = cnc.job(part: parts.disc, stock: cnc.stock(size: [40 mm, 40 mm, 4 mm], material: \"aluminium\"), machine: router,\n"
                     "                                 steps: [cnc.profile(tool: em3, depth_per_pass: 2 mm)]);\n}\n}\n", encoding="utf-8")
        files = []
        for side in ("native", "python"):
            out = self.dir / ("mill-" + side)
            o, e = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                code = cli_main(["build", str(f), "--out", str(out)] + (["--python"] if side == "python" else []))
            self.assertEqual(code, 0, e.getvalue())
            files.append({p.name: p.read_text(encoding="utf-8") for p in sorted(out.iterdir()) if p.name.startswith("mill_") and p.suffix in (".nc", ".md")})
        self.assertEqual(files[0], files[1])
        self.assertEqual(len(files[0]), 4)

    def test_real_gas_turbojets_run_as_python_runs_them(self):
        """A turbojet with gas: "real" in Da Ponte (realgas.py, with Cantera's ideal-gas properties worked out from the
        same GRI-Mech 3.0 polynomials): choked and not, in flight, a convergent-divergent nozzle, and one whose turbine
        leaves too little pressure."""
        import importlib.util

        if importlib.util.find_spec("cantera") is None:
            self.skipTest("needs Cantera for Python")
        f = self.dir / "realgas.dp"
        f.write_text("module t {\n    import std.jet as jet;\n"
                     "    export const e = jet.turbojet(name: \"rc\", mass_flow: 0.25 [kg/s], pressure_ratio: 3.5, turbine_inlet: 1100 K,\n"
                     "        eta_compressor: 0.75, eta_turbine: 0.8, gas: \"real\");\n"
                     "    export const big = jet.turbojet(name: \"big\", mass_flow: 1 [kg/s], pressure_ratio: 8, turbine_inlet: 1200 K,\n"
                     "        eta_compressor: 0.87, eta_turbine: 0.9, eta_intake: 0.93, eta_burner: 0.98, burner_loss: 0.05, gas: \"real\");\n"
                     "    export const cd = jet.turbojet(name: \"cd\", mass_flow: 1 [kg/s], pressure_ratio: 8, turbine_inlet: 1200 K, nozzle: \"cd\", gas: \"real\");\n"
                     "    export const weak = jet.turbojet(name: \"weak\", mass_flow: 1 [kg/s], pressure_ratio: 1.5, turbine_inlet: 900 K,\n"
                     "        eta_compressor: 0.6, eta_turbine: 0.6, gas: \"real\");\n"
                     "    export const r = jet.run(e, mach: 0, altitude: 0 m);\n"
                     "    export const thrust = r.thrust;\n"
                     "    export const cruise = jet.run(big, mach: 0.8, altitude: 10000 m);\n"
                     "    export const open = jet.run(cd, mach: 0.5, altitude: 3000 m);\n"
                     "}\n", encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertIn("real gas (Cantera GRI-Mech 3.0 properties", a[1])
        f.write_text(f.read_text(encoding="utf-8").replace("}\n", "    export const stalled = jet.run(weak, mach: 0, altitude: 0 m);\n}\n"),
                     encoding="utf-8")
        a, b = self.run_both(["eval", str(f)])
        self.assertEqual(a, b)
        self.assertIn("no jet thrust", a[2])

    def test_package_limits_kept_as_python_keeps_them(self):
        """A package's [limits] (spec 20.4) in Da Ponte: loop_steps and call_depth for `daponte eval`, choose_budget for
        `daponte resolve`, each within its limit and past it."""
        toml = '[package]\nname = "lim"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/main.dp"\n[limits]\n'
        src = ("module main {\n    fn count(n: Int) -> Int {\n        var c = 0;\n        for i in 0..n { c = c + 1; }\n        return c;\n    }\n"
               "    fn deep(n: Int) -> Int = if n <= 0 { 0 } else { 1 + deep(n - 1) };\n"
               "    export const x = count(LOOP);\n    export const y = deep(DEPTH);\n}\n")
        chooser = "module main {\n    export const a = choose in 1 .. 10 minimizing (a - 4) * (a - 4);\n}\n"
        cases = {
            "within": (toml + "loop_steps = 1000\ncall_depth = 50\n", src.replace("LOOP", "500").replace("DEPTH", "20"), "eval"),
            "loops": (toml + "loop_steps = 100\n", src.replace("LOOP", "500").replace("DEPTH", "2"), "eval"),
            "depth": (toml + "call_depth = 5\n", src.replace("LOOP", "5").replace("DEPTH", "20"), "eval"),
            "budget": (toml + "choose_budget = 3\n", chooser, "resolve"),
            "budget_ok": (toml + "choose_budget = 30\n", chooser, "resolve"),
        }
        for name, (manifest, text, command) in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "limits" / name / side
                    (d / "src").mkdir(parents=True, exist_ok=True)
                    (d / "daponte.toml").write_text(manifest, encoding="utf-8")
                    f = d / "src" / "main.dp"
                    f.write_text(text, encoding="utf-8")
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main([command, str(f)] + (["--python"] if side == "python" else []))
                    ch = d / "daponte.choices"
                    shown.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D"),
                                  ch.read_text(encoding="utf-8") if ch.exists() else None))
                self.assertEqual(shown[0], shown[1])

    def test_targets_run_as_python_runs_them(self):
        """`daponte run --target` in Da Ponte: a target's export worked out and reported with the data it rests on; a
        firmware target, an unknown one, an export that is missing, private or of the wrong kind, and warnings."""
        from test_targets import MAIN, MANIFEST, TARGETS

        def make(name, extra, text=MAIN):
            root = self.dir / "run_target" / name
            (root / "src").mkdir(parents=True, exist_ok=True)
            (root / "daponte.toml").write_text(MANIFEST + extra, encoding="utf-8")
            (root / "src/main.dp").write_text(text, encoding="utf-8")
            return root

        t = make("targets", TARGETS)
        cases = [(t, tg) for tg in ("model", "firmware", "flight", "modle")] + [(t / "src/main.dp", "model"), (make("none", ""), "x")]
        for i, (export, kind) in enumerate((("robot.hidden", "simulation"), ("robot.nope", "simulation"), ("link_mass.x", "simulation"),
                                            ("robot.arm", "cad"), ("control", "simulation"))):
            cases.append((make(f"bad{i}", f'[targets.t]\nkind = "{kind}"\nexport = "{export}"\n'), "t"))
        cases.append((make("warned", TARGETS, MAIN.replace("    frame base;", "    frame base;\n    /// detached\n\n    const unused_x = 2;")), "model"))
        cases += [(ROOT / "examples/forearm", tg) for tg in ("forearm", "arm_model", "milling")]
        for path, target in cases:
            with self.subTest(str(path) + " " + target):
                a, b = self.run_both(["run", str(path), "--target", target])
                self.assertEqual(a, b)

    def test_demonstrations_taught_as_python_teaches_them(self):
        """`daponte teach` in Da Ponte (teach.dp): segments, fit and deviations, the joint limits (stopped, or a draft),
        another model revision (refused, or labelled), a missing stream, an unknown robot, an existing file, and
        the module named from the new file."""
        from test_teach import ROBOT, demo, write_log
        from helpers import values
        from daponte.std_cad import revision

        rev = revision(values(ROBOT)["m.arm"])
        cases = {
            "plain": ({}, {"tol": "1"}),
            "q": ({"prefix": "q_"}, {}),
            "limits": ({"elbow_peak_deg": -95}, {}),
            "limits_draft": ({"elbow_peak_deg": -95}, {"flags": ["--draft"]}),
            "old_rev": ({"rev": "0123456789ab"}, {}),
            "cross": ({"rev": "0123456789ab"}, {"flags": ["--cross-revision"]}),
            "missing": ({"drop": True}, {}),
            "dwell": ({"rate": 20.0}, {"dwell": "2", "tol": "0.5"}),
            "no_robot": ({}, {"robot": "m.nope"}),
            "exists": ({}, {"exists": True}),
            "into": ({}, {"into": "out/1st-file.v2.dp"}),
        }
        for name, (made, asked) in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "teach" / name / side
                    d.mkdir(parents=True, exist_ok=True)
                    (d / "arm.dp").write_text(ROBOT, encoding="utf-8")
                    ts, sh, el = demo(**{k: v for k, v in made.items() if k in ("elbow_peak_deg", "rate")})
                    streams = {"shoulder": (ts, sh)} if made.get("drop") else {"shoulder": (ts, sh), "elbow": (ts, el)}
                    write_log(d / "demo.vlog", made.get("rev", rev), streams, prefix=made.get("prefix", "target_"), kind="commanded")
                    into = d / asked.get("into", "taught.dp")
                    if asked.get("exists"):
                        into.write_text("// mine\n", encoding="utf-8")
                    argv = ["teach", str(d / "arm.dp"), "--input", str(d / "demo.vlog"), "--robot", asked.get("robot", "m.arm"),
                            "--into", str(into), "--tolerance-deg", asked.get("tol", "2"), "--dwell-s", asked.get("dwell", "0.5")]
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(argv + asked.get("flags", []) + (["--python"] if side == "python" else []))
                    shown.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D"),
                                  into.read_text(encoding="utf-8") if into.exists() else None))
                self.assertEqual(shown[0], shown[1])

    def test_boards_refreshed_as_python_refreshes_them(self):
        """`daponte pcb refresh` in Da Ponte (pcbsnap.dp): the snapshot (outline, cutouts, holes, components, models,
        KiCad's rule check when kicad-cli is there) byte for byte, a refresh over an old snapshot, and each mistake
        (an open or circular outline, a repeated hole, a broken or missing board), with nothing half-written left."""
        import pcb_fixture

        src = pcb_fixture.SOURCE
        rect = '(gr_rect (start 10 10) (end 20 20) (layer "Edge.Cuts"))'
        cases = {
            "fixture": (src, False),
            "model": (src.replace('(property "Reference" "J1")', '(property "Reference" "J1") (model "${KIPRJMOD}/3d/J1.STEP")'), True),
            "lines": (src.replace(rect, " ".join(f'(gr_line (start {a}) (end {b}) (layer "Edge.Cuts"))' for a, b in
                                                 (("10 10", "20 10"), ("20 20", "20 10"), ("20 20", "10 20"), ("10 10", "10 20")))), False),
            "open": (src.replace(rect, '(gr_line (start 10 10) (end 20 10) (layer "Edge.Cuts"))'), False),
            "circle": (src.replace(rect, '(gr_circle (center 10 10) (end 12 10) (layer "Edge.Cuts"))'), False),
            "repeated": (src.replace('(property "Reference" "H2")', '(property "Reference" "H1")'), False),
            "broken": ("(kicad_pcb (general (thickness 1.6))", False),
            "not_board": ("(kicad_sch (version 1))", False),
            "missing": (None, False),
        }

        def tree(root):
            return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

        for name, (text, model) in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "pcb" / name / side
                    (d / "src" / "3d").mkdir(parents=True, exist_ok=True)
                    board = d / "src" / "ctrl.kicad_pcb"
                    if text is not None:
                        board.write_text(text, encoding="utf-8")
                    if model:
                        (d / "src" / "3d" / "J1.STEP").write_bytes(b"ISO-10303-21; a stand-in\n")
                    said = []
                    for k in range(2 if name == "fixture" else 1):
                        o, e = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                            code = cli_main(["pcb", "refresh", str(board), "--out", str(d / "fresh"), "--board-id", "ctrl-board"]
                                            + (["--python"] if side == "python" else []))
                        said.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D")))
                    shown.append((said, tree(d), sorted(p.name for p in d.iterdir())))
                self.assertEqual(shown[0][0], shown[1][0])
                self.assertEqual({k: v for k, v in shown[0][1].items()}, {k: v for k, v in shown[1][1].items()})
                self.assertEqual(shown[0][2], shown[1][2])

    def test_bundles_deployed_as_python_deploys_them(self):
        """`daponte deploy` in Da Ponte: bundle.json, install and activate as separate steps, each mismatch between a
        bundle and its target, constants of the wrong kind, the package's build folder, and the hardware policy
        (a waiver used, a requirement met, one that is not met)."""
        from test_deploy import program, robot_rev

        rev = robot_rev()
        toml = '[package]\nname = "arm"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/arm.dp"\n'
        waiver = toml + ('\n[provenance.hardware]\nforbid = ["synthetic"]\n\n[[provenance.hardware.waiver]]\n'
                         'value = "behavior.max_speed"\nallow = "synthetic"\nreason = "bench tune, to be measured"\n')
        b, t = "deployment.bench", "deployment.desk"
        cases = {
            "install": (program(rev), None, [(True, False, False, b, t), (True, True, False, b, t), (True, True, True, b, t)]),
            "activate_alone": (program(rev), None, [(True, False, True, b, t)]),
            "mismatches": (program("0000aaaa1111", calib="bench-2", pwm="1.1.0"), None, [(True, False, False, b, t)]),
            "missing_driver": (program(rev, extra_driver=', deploy.driver("dynamixel", version: "^2.0")'), None, [(True, False, False, b, t)]),
            "synthetic": (program(rev, gain="synthetic(120 [deg/s])"), None, [(True, False, False, b, t)]),
            "wrong_kinds": (program(rev), None, [(True, False, False, t, t), (True, False, False, b, "m.robot")]),
            "package": (program(rev), toml, [(False, False, False, b, t)]),
            "waiver": (program(rev, gain="synthetic(120 [deg/s])"), waiver, [(True, False, False, b, t)]),
            "waiver_expired": (program(rev, gain="synthetic(120 [deg/s])"), waiver + 'expires = "2020-01-01"\n', [(True, False, False, b, t)]),
            "policy_unmet": (program(rev, gain="synthetic(120 [deg/s])"), toml + '\n[provenance.hardware]\nforbid = ["synthetic"]\n', [(True, False, False, b, t)]),
            # a toleranced robot: its revision fingerprints each tolerance source too
            "toleranced": (program(rev).replace("tool: [150 mm, 0 mm, 0 mm]", "tool: [150 mm ± 0.2 mm, 0 mm, 0 mm ± 0.05 mm]"), None, [(True, False, False, b, t)]),
            # a branching robot: its revision is the tree's fingerprint
            "tree": (program(rev).replace("    export const robot = mech.chain(base: base, joints: [",
                                          "    import std.kinematics as kin;\n    export const robot = kin.tree(base: base, branches: [kin.branch(name: \"arm\", "
                                          "mount: [0 mm, 20 mm, 5 mm], tool: [150 mm, 0 mm, 0 mm], joints: [")
                     .replace("    ], tool: [150 mm, 0 mm, 0 mm]);", "    ])]);")
                     .replace("joint: \"shoulder\", actuator", "joint: \"arm.shoulder\", actuator"), None, [(True, False, False, b, t)]),
        }
        for name, (src, manifest, steps) in cases.items():
            with self.subTest(name):
                shown = []
                for side in ("native", "python"):
                    d = self.dir / "deploy" / name / side
                    (d / "src").mkdir(parents=True, exist_ok=True)
                    if manifest is not None:
                        (d / "daponte.toml").write_text(manifest, encoding="utf-8")
                    f = d / "src" / "arm.dp"
                    f.write_text(src, encoding="utf-8")
                    said = []
                    for out, install, activate, bundle, target in steps:
                        o, e = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                            code = cli_main(["deploy", str(f), "--bundle", bundle, "--target", target]
                                            + (["--out", str(d / "bundle")] if out else []) + (["--install", str(d / "device")] if install else [])
                                            + (["--activate"] if activate else []) + (["--python"] if side == "python" else []))
                        said.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D")))
                    shown.append((said, {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}))
                self.assertEqual(shown[0], shown[1])

    def test_extensions_listed_and_activated_as_python_does(self):
        """`daponte extension list|activate|deactivate` in Da Ponte: the sample extension seen from its package and from
        a package that depends on it, activation recorded by the plugin's SHA-256 (and lost when the plugin
        changes), deactivation, and a name that is not an extension package."""
        import os

        steps = [("list", None, "pkg"), ("list", None, "hand"), ("list", None, "empty"), ("activate", "tendon", "hand"),
                 ("list", None, "pkg"), ("edit",), ("list", None, "hand"), ("activate", "tendon", "pkg"), ("activate", "nope", "hand"),
                 ("deactivate", "tendon", "hand"), ("deactivate", "tendon", "pkg")]
        native.compiler()  # built first, so its one-time note is not taken for the command's output
        old_home = os.environ.get("DAPONTE_HOME")
        shown = []
        kept = native.home()  # the compiler stays where it was built while DAPONTE_HOME points at a test home
        pinned = mock.patch.object(native, "home", lambda: kept)
        pinned.start()
        try:
            for side in ("native", "python"):
                d = self.dir / "extension" / side
                pkg = d / "tendon"
                shutil.copytree(ROOT / "examples" / "tendon_routing", pkg)
                (d / "empty").mkdir()
                home = d / "home"
                os.environ["DAPONTE_HOME"] = str(home)
                where = {"pkg": pkg, "hand": pkg / "tests" / "hand", "empty": d / "empty"}
                said = []
                for st in steps:
                    if st[0] == "edit":
                        plugin = pkg / "plugin" / "routing.dp"
                        plugin.write_text(plugin.read_text(encoding="utf-8") + "\n// changed\n", encoding="utf-8")
                        continue
                    verb, name, at = st
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(["extension", verb] + ([name] if name else []) + [str(where[at])]
                                        + (["--python"] if side == "python" else []))
                    rec = home / "extensions.json"
                    said.append((code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D"),
                                 rec.read_text(encoding="utf-8").replace(str(d).replace("\\", "\\\\"), "D") if rec.exists() else None))
                shown.append(said)
        finally:
            if old_home is None:
                os.environ.pop("DAPONTE_HOME", None)
            else:
                os.environ["DAPONTE_HOME"] = old_home
            pinned.stop()
        for a, b in zip(shown[0], shown[1]):
            self.assertEqual(a, b)

    def test_plugins_written_in_daponte_as_python_runs_them(self):
        """An extension whose plugin is written in Da Ponte, checked, evaluated and built by the compiler in Da Ponte as
        Python does it: not yet activated, activated, a turn sharper than max_bend, a namespace used outside its
        annotation, a descriptor the plugin does not meet, and the backend lowering a route to CSV."""
        import os

        native.compiler()
        old_home = os.environ.get("DAPONTE_HOME")
        kept = native.home()
        pinned = mock.patch.object(native, "home", lambda: kept)
        pinned.start()
        cases = [("plain", None), ("sharp", ("max_bend: 30 deg", "max_bend: 5 deg")),
                 ("outside", ("export @mechanics module finger", "export @motion module finger"))]
        shown = []
        try:
            for side in ("native", "python"):
                d = self.dir / "plugin" / side
                from daponte import extensions  # plugins earlier tests loaded in this process are not this build's
                extensions.BACKENDS.clear()
                extensions.DAPONTE_LOADED.clear()
                pkg = d / "tendon"
                shutil.copytree(ROOT / "examples" / "tendon_routing", pkg)
                os.environ["DAPONTE_HOME"] = str(d / "home")
                hand = pkg / "tests" / "hand" / "src" / "hand.dp"
                plugin = pkg / "plugin" / "routing.dp"
                said = []

                def run(args):
                    o, e = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(args + (["--python"] if side == "python" else []))
                    said.append((args[0], code, o.getvalue().replace(str(d), "D"), e.getvalue().replace(str(d), "D")))

                run(["eval", str(hand)])  # not activated
                run(["extension", "activate", "tendon", str(hand.parent.parent)])
                original = hand.read_text(encoding="utf-8")
                for _, change in cases:
                    hand.write_text(original if change is None else original.replace(*change), encoding="utf-8")
                    run(["eval", str(hand)])
                    run(["check", str(hand)])
                hand.write_text(original, encoding="utf-8")
                run(["build", str(hand), "--out", str(d / "out")])
                run(["build", str(hand), "--out", str(d / "out")])  # up to date
                plugin.write_text(plugin.read_text(encoding="utf-8").replace("export @mechanics module routing",
                                                                             "export @motion module routing"), encoding="utf-8")
                run(["extension", "activate", "tendon", str(hand.parent.parent)])
                run(["check", str(hand)])
                files = {p.relative_to(d / "out").as_posix(): p.read_text(encoding="utf-8").replace(str(d).replace("\\", "\\\\"), "D")
                         for p in sorted((d / "out").rglob("*")) if p.is_file()}
                shown.append((said, files))
        finally:
            if old_home is None:
                os.environ.pop("DAPONTE_HOME", None)
            else:
                os.environ["DAPONTE_HOME"] = old_home
            pinned.stop()
        for a, b in zip(shown[0][0], shown[1][0]):
            self.assertEqual(a, b)
        import re

        def steady(files):  # when it was built (and so the hash of the file that says it) may fall in another second
            out = {}
            for name, text in files.items():
                text = re.sub(r'"created": "[^"]*"', '"created": "T"', text)
                out[name] = re.sub(r'("[^"]*\.meta\.json": )"[0-9a-f]{64}"', r'\1"H"', text)
            return out

        self.assertEqual(steady(shown[0][1]), steady(shown[1][1]))

    def test_failed_artifacts_said_as_python_says_them(self):
        """`daponte build` in Da Ponte: an artifact whose value fails is said, the rest are still built and recorded, and
        the build fails (exit 1) naming those that failed."""
        import os
        import textwrap
        from unittest import mock

        arm = textwrap.dedent("""
            module arm {
                frame base;
                const masses = [0.1 kg, 0.2 kg];
                const which = 5;
                export @mechanics module m {
                    import std.mechanics as mech;
                    export const good = mech.chain(base: base, joints: [
                        mech.revolute(name: "a", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg, mass: masses[0])
                    ], tool: [0 mm, 0 mm, 100 mm]);
                    export const bad = mech.chain(base: base, joints: [
                        mech.revolute(name: "b", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg, mass: masses[which])
                    ], tool: [0 mm, 0 mm, 100 mm]);
                }
            }
            """)
        said, trees = [], []
        for side in ("native", "python"):
            root = self.dir / "build_failed" / side
            (root / "src").mkdir(parents=True)
            (root / "daponte.toml").write_text('[package]\nname = "bot"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/arm.dp"\n', encoding="utf-8")
            (root / "src" / "arm.dp").write_text(arm, encoding="utf-8")
            o, e = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "", "DAPONTE_RUN": ""}), contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                code = cli_main(["build", str(root)] + (["--python"] if side == "python" else []))
            said.append((code, o.getvalue().replace(str(root), "R"), e.getvalue().replace(str(root), "R")))
            trees.append(sorted(p.relative_to(root).as_posix() for p in (root / "build").rglob("*") if p.is_file()))
        self.assertEqual(said[0], said[1])
        self.assertEqual(trees[0], trees[1])
        self.assertEqual(said[0][0], 1)
        self.assertIn("failed: m.bad; the others were built", said[0][2])

    def test_builds_made_as_python_makes_them(self):
        """`daponte build` in Da Ponte (item 178m): a package's robot built under a release policy with a scoped waiver,
        its metadata (but the time it was made), provenance record and cache as Python writes them; a build each
        compiler finds up to date after the other's; the reasons an edit gives; a policy that is not met (a forbidden
        kind, a waiver that has expired, a requirement not met, a value the policy names that is not declared) and a
        format that is not one."""
        import json
        import os
        import textwrap
        from unittest import mock

        manifest = ('[package]\nname = "bot"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/arm.dp"\n\n'
                    '[provenance.release]\nforbid = ["synthetic"]\n\n[[provenance.release.require]]\nvalues = ["kp"]\n'
                    'allowed = ["fitted:bench", "fitted:hardware"]\n')
        waiver = ('\n[[provenance.release.waiver]]\nvalue = "link_mass"\nallow = "synthetic"\n'
                  'reason = "link not built yet; weigh it before deployment"\n')
        arm = textwrap.dedent("""
            module arm {
                frame base;
                export const link_mass = synthetic(0.15 kg);
                export const kp = fitted(0.4, from: "bench", source: "tuning 11-20");
                export @mechanics module m {
                    import std.mechanics as mech;
                    export const robot = mech.chain(base: base, joints: [
                        mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg,
                                      upper: 90 deg, mass: link_mass)
                    ], tool: [0 mm, 0 mm, 100 mm]);
                }
            }
            """)

        def build(side, argv):
            o, e = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "", "DAPONTE_RUN": ""}), contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                code = cli_main(["build"] + (["--python"] if side == "python" else []) + argv)
            return code, o.getvalue(), e.getvalue()

        def kept(folder: Path) -> dict:
            out = {}
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    data = json.loads(f.read_text(encoding="utf-8")) if f.suffix == ".json" else f.read_text(encoding="utf-8")
                    if f.name.endswith(".meta.json"):
                        data["created"] = "-"
                    if f.name == ".daponte-cache.json":
                        for r in data["artifacts"].values():
                            r["source"] = "-"
                            r["outputs"] = {k: v for k, v in r["outputs"].items() if not k.endswith(".meta.json")}
                    out[f.relative_to(folder).as_posix()] = data
            return out

        said, trees = [], []
        for side in ("native", "python"):
            root = self.dir / "make" / side / "bot"
            (root / "src").mkdir(parents=True)
            (root / "daponte.toml").write_text(manifest + waiver, encoding="utf-8")
            (root / "src" / "arm.dp").write_text(arm, encoding="utf-8")
            other = "python" if side == "native" else "native"
            steps = [build(side, [str(root), "--release"]),
                     build(other, [str(root), "--release"])]  # the other compiler finds it up to date
            trees.append(kept(root / "build"))
            (root / "src" / "arm.dp").write_text(arm.replace("0.15 kg", "0.2 kg"), encoding="utf-8")
            steps.append(build(side, [str(root), "--release"]))
            (root / "daponte.toml").write_text(manifest, encoding="utf-8")
            steps.append(build(side, [str(root / "src" / "arm.dp"), "--release", "--out", str(root / "refused")]))
            (root / "daponte.toml").write_text(manifest + waiver + 'expires = "2020-01-01"\n', encoding="utf-8")
            steps.append(build(side, [str(root / "src" / "arm.dp"), "--release", "--out", str(root / "expired")]))
            (root / "daponte.toml").write_text(manifest.replace('"fitted:bench", "fitted:hardware"', '"measured"') + waiver
                                             + '\n[[provenance.release.require]]\nvalues = ["nowhere"]\nallowed = ["measured"]\n', encoding="utf-8")
            (root / "src" / "arm.dp").write_text(arm.replace('fitted(0.4, from: "bench", source: "tuning 11-20")', "0.4"), encoding="utf-8")
            steps.append(build(side, [str(root / "src" / "arm.dp"), "--release", "--out", str(root / "required")]))
            (root / "daponte.toml").write_text(manifest, encoding="utf-8")
            steps.append(build(side, [str(root), "--format", "obj"]))
            said.append([(c, o.replace(str(root), "R"), e.replace(str(root), "R")) for c, o, e in steps])
        self.assertEqual(said[0], said[1])
        self.assertEqual(trees[0], trees[1])
        self.assertIn("waiver used (release): link_mass may be synthetic", said[0][0][1])
        self.assertTrue(said[0][1][1].endswith("m.robot: up to date\neverything is up to date\n"), said[0][1][1])
        self.assertIn("rebuilt because: link_mass changed", said[0][2][1])
        self.assertEqual([s[0] for s in said[0]], [0, 0, 0, 1, 1, 1, 2])
        self.assertIn("a waiver for link_mass expired on 2020-01-01", said[0][4][2])
        self.assertIn("rests only on authored values", said[0][5][2])

    @needs_cad
    def test_artifacts_explained_as_python_explains_them(self):
        """`daponte explain ARTIFACT` in Da Ponte (item 178m): why a built part and CNC job were last built and whether
        they would be built again now (up to date, after an edit, a declaration gone, a source that does not check,
        no build record), and a file with no metadata."""
        import os
        from unittest import mock

        d = self.dir / "explained"
        d.mkdir()
        src = (ROOT / "examples" / "plate_with_hole.dp").read_text(encoding="utf-8")
        (d / "plate.dp").write_text(src, encoding="utf-8")
        (d / "lone.txt").write_text("x", encoding="utf-8")
        built = d / "build"

        def explained(target):
            said = []
            for side in ("native", "python"):
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["explain"] + (["--python"] if side == "python" else []) + [str(target)])
                said.append((code, o.getvalue(), e.getvalue()))
            self.assertEqual(said[0], said[1], target)
            return said[0]

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli_main(["build", "--python", str(d / "plate.dp")]), 0)
        self.assertIn("up to date with the current sources", explained(built / "parts_plate.stl")[1])
        explained(built / "parts_plate.meta.json")
        (d / "plate.dp").write_text(src.replace("diameter: 1 inch", "diameter: 0.75 inch"), encoding="utf-8")
        self.assertIn("would rebuild now because: parts.plate changed", explained(built / "milling_plate_job.nc")[1])
        (d / "plate.dp").write_text(src.replace("0.25 inch);", "0.25 inch) +;"), encoding="utf-8")
        self.assertEqual(explained(built / "parts_plate.stl")[0], 1)
        (d / "plate.dp").write_text(src, encoding="utf-8")
        (built / ".daponte-cache.json").unlink()
        self.assertIn("cannot tell", explained(built / "parts_plate.stl")[1])
        self.assertEqual(explained(d / "lone.txt")[0], 1)
        # a firmware module: its inputs are every function and constant within it
        from test_targets import MAIN, MANIFEST, TARGETS

        fw = d / "fw"
        (fw / "src").mkdir(parents=True)
        (fw / "daponte.toml").write_text(MANIFEST + TARGETS, encoding="utf-8")
        (fw / "src" / "main.dp").write_text(MAIN, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli_main(["build", "--python", str(fw), "--target", "firmware"]), 0)
        header = fw / "build" / "firmware" / "firmware.hpp"
        self.assertIn("up to date with the current sources", explained(header)[1])
        (fw / "src" / "main.dp").write_text(MAIN.replace("90 deg { 90 deg }", "80 deg { 80 deg }"), encoding="utf-8")
        self.assertIn("would rebuild now because: control.clamp changed", explained(header)[1])

    def test_codes_explained_as_python_explains_them(self):
        """`daponte explain CODE` reads compiler/src/codes.dp: every registered and planned code (its meaning and
        worked error) written as diagnostic_codes.py and worked_errors.py give it, and a code that is not one refused."""
        from daponte.diagnostic_codes import CODES, PLANNED

        for code in list(CODES) + list(PLANNED) + ["NOT_A_CODE"]:
            with self.subTest(code):
                a, b = self.run_both(["explain", code])
                self.assertEqual(a, b)

    def test_init_writes_what_python_writes(self):
        """`daponte init` in Da Ponte: the same files, messages and refusals (a bad name, a folder that is not empty)."""
        trees = []
        for side in ("native", "python"):
            top = self.dir / "init" / side
            (top / "busy").mkdir(parents=True)
            (top / "busy" / "x").write_text("", encoding="utf-8")
            said = []
            for args in (["arm-kit"], ["lib_2", "--library"], ["Bad"], ["busy"]):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["init"] + args + ["--dir", str(top / args[0])] + (["--python"] if side == "python" else []))
                said.append((code, out.getvalue().replace(str(top), "TOP"), err.getvalue().replace(str(top), "TOP")))
            files = {p.relative_to(top).as_posix(): p.read_bytes() for p in sorted(top.rglob("*")) if p.is_file()}
            trees.append((said, files))
        self.assertEqual(trees[0], trees[1])
        self.assertIn(".gitignore", "".join(trees[0][1]))

    def test_fmt_lays_out_as_python_does(self):
        """`daponte fmt` runs the formatter written in Da Ponte (compiler/src/fmt.dp): every example and compiler source
        laid out to the character as fmt.py lays it out, and a file that does not parse refused with the same error."""
        from daponte.fmt import format_source

        out = self.dir / "laid_out.dp"
        files = sorted((ROOT / "examples").glob("*.dp")) + sorted((ROOT / "compiler" / "src").glob("*.dp"))[:20]
        for f in files:
            with self.subTest(source=f.name):
                got = native.fmt(f, str(f), out)
                self.assertEqual(got.code, 0, got.errors)
                self.assertEqual(out.read_text(encoding="utf-8"), format_source(f.read_text(encoding="utf-8"), str(f)))
        messy = self.dir / "messy.dp"
        messy.write_text("module m{\n\texport const a=[1,2 ,3];   // c\n\n\n  fn f(x:Int)->Int=-x+ 1;\n"
                         "  fn g(n: Int) -> Int {\n    for i in(n - 1) .. (n+2) { }\n    for k in [1,2] { }\n"
                         "    for j in xs[0] .. n { }\n    return n ^ 2 + (n+1) ^ -1;\n  }\n"
                         "  const q = choose in [1 mm,2 mm] minimizing -q;\n  const area = 3 cm ^ 2;\n}\n", encoding="utf-8")
        self.assertEqual(native.fmt(messy, "messy.dp", out).code, 0)
        self.assertEqual(out.read_text(encoding="utf-8"), format_source(messy.read_text(encoding="utf-8")))
        broken = self.dir / "broken_syntax.dp"
        broken.write_text("module m {\n    export const = 3;\n}\n", encoding="utf-8")
        got = native.fmt(broken, str(broken), out)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli_main(["fmt", "--python", str(broken)])
        self.assertEqual((got.code, got.errors), (code, err.getvalue()))

    def test_eval_test_and_run_check_natively(self):
        """`daponte eval`, `daponte test` and `daponte run` check with the checker written in Da Ponte: a source that does not
        check, or a program with no main, is reported as `--python` reports it, and warnings are written alike."""
        import os
        from unittest import mock

        sources = {
            "broken.dp": "module broken {\n    export const a: Length = 3 s;\n}\n",
            "warned.dp": "module warned {\n    const mm = 2;\n    export const a = 3 mm;\n}\n",
            "no_main.dp": "module no_main {\n    export const a = 1;\n}\n",
            "bad_main.dp": "module bad_main {\n    export fn main(n: Int) -> Int = n;\n}\n",
        }
        for name, text in sources.items():
            (self.dir / name).write_text(text, encoding="utf-8")

        def run(argv):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "", "DAPONTE_RUN": ""}), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli_main(argv)
            return code, out.getvalue(), err.getvalue()

        for command, names in (("eval", ["broken.dp", "warned.dp"]), ("test", ["broken.dp"]),
                               ("run", ["broken.dp", "no_main.dp", "bad_main.dp"])):
            for name in names:
                with self.subTest(command=command, source=name):
                    f = str(self.dir / name)
                    self.assertEqual(run([command, f]), run([command, "--python", f]))
        program = self.dir / "program.dp"
        program.write_text(LOCAL_FNS.replace("fn main() -> Int", "fn main(args: Array<Text>) -> Int"), encoding="utf-8")
        got = native.prepare(program, "program.dp")
        self.assertEqual(got.code, 0, got.errors)


    def test_target_builds_made_as_python_makes_them(self):
        """`daponte build --target` in Da Ponte (item 178m): a firmware target's header, runtime, messages and metadata
        as Python writes them, again when up to date, and with --clean; a target that exports something else, one
        that is not a module and one not declared, with Python's errors and exit codes."""
        import json
        import os
        from unittest import mock

        manifest = ('[package]\nname = "bot"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/main.dp"\n\n'
                    '[targets.fw]\nkind = "firmware"\nexport = "control"\n\n[targets.wrong]\nkind = "cad"\n'
                    'export = "control.gains"\n\n[targets.hidden]\nkind = "firmware"\nexport = "secret"\n')
        main = ("module main {\n    export module control {\n"
                "        record Gains { kp: Scalar; kd: Scalar; }\n"
                "        export const gains = Gains(kp: 2.0, kd: 0.1);\n"
                "        export const limit = 1.5 N;\n"
                "        export fn torque(err: Scalar, rate: Scalar) -> Scalar = gains.kp * err - gains.kd * rate;\n"
                '        export fn status(ok: Bool) -> Text = if ok { "ready" } else { "fault: over current" };\n'
                "    }\n    module secret { }\n}\n")

        def build(side, argv):
            o, e = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "", "DAPONTE_RUN": ""}), contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                code = cli_main(["build"] + (["--python"] if side == "python" else []) + argv)
            return code, o.getvalue(), e.getvalue()

        def kept(folder: Path) -> dict:
            out = {}
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    data = json.loads(f.read_text(encoding="utf-8")) if f.suffix == ".json" else f.read_text(encoding="utf-8")
                    if f.name.endswith(".meta.json"):
                        data["created"] = "-"
                    if f.name == ".daponte-cache.json":
                        for r in data["artifacts"].values():
                            r["source"] = "-"
                            r["outputs"] = {k: v for k, v in r["outputs"].items() if not k.endswith(".meta.json")}
                    out[f.relative_to(folder).as_posix()] = data
            return out

        said, trees = [], []
        for side in ("native", "python"):
            root = self.dir / "target" / side / "bot"
            (root / "src").mkdir(parents=True)
            (root / "daponte.toml").write_text(manifest, encoding="utf-8")
            (root / "src" / "main.dp").write_text(main, encoding="utf-8")
            steps = [build(side, [str(root), "--target", t] + extra) for t, extra in
                     (("fw", []), ("fw", []), ("fw", ["--clean"]), ("wrong", []), ("hidden", []), ("nope", []))]
            said.append([(c, o.replace(str(root), "R"), e.replace(str(root), "R")) for c, o, e in steps])
            trees.append(kept(root / "build"))
        for k, (vy, py) in enumerate(zip(*said)):
            self.assertEqual(vy, py, k)
        self.assertEqual([s[0] for s in said[0]], [0, 0, 0, 1, 1, 1])
        self.assertEqual(trees[0], trees[1])
        self.assertIn("fw/fw.hpp", trees[0])

    def test_java_written_as_python_writes_it(self):
        """`daponte compile --target java` in Da Ponte (items 121 and 178): the class Python writes, to the character, for
        records, enums, loops, lists, controllers, bits, a package line, what is not translated (a generic function
        and record, Option, match), records left on the host and a balancing robot's gains worked out on the host."""
        import os
        from unittest import mock

        sources = {
            "prog": "module p {\nexport enum Mode { hold, track, stop }\nexport record Limits { lower: Angle; upper: Angle; }\n"
                    "const lim = Limits(lower: -90 deg, upper: 90 deg);\n/// Clamp an angle.\n/// Second line.\n"
                    "fn clamp(a: Angle, l: Limits) -> Angle = if a < l.lower { l.lower } else if a > l.upper { l.upper } else { a };\n"
                    "fn total(xs: Array<Scalar>) -> Scalar { var s = 0.0; for x in xs { s = s + x; } return s; }\n"
                    "fn squares(n: Int) -> Int { var acc = 0; for i in 0..n { acc = acc + i * i; } if acc > 3 { acc = acc - 1; } else { acc = -acc; } return acc; }\n"
                    "fn bits(a: Int) -> Int = bit_xor(bit_and(a, 3), bit_or(shift_left(a, 2), shift_right(a, 1)));\n"
                    "export const a = clamp(120 deg, lim);\nexport const b = total([1.5, 2, 3.25]);\nexport const c = squares(10);\n"
                    "export const d = Mode.track;\nexport const e = 7 / 2;\nexport const f = round(2.5) + floor(-1.5) + ceil(0.2);\n"
                    "export const g = [10 mm, 20 mm, 30 mm][2];\nexport const k = [1.0, 2, 3];\nexport const m = 7 % 3 + abs(-2);\n"
                    "export const n = !(1.0 > 2.0) && true;\nexport const q = \"hello\";\n}",
            "not-translated_yet": "module p {\nfn pick<T>(a: T, b: T, first: Bool) -> T = if first { a } else { b };\n"
                                  "export const x = pick(1.0, 2.0, true);\nfn maybe(v: Scalar) -> Option<Scalar> = if v > 0.0 { some(v) } else { none };\n"
                                  "fn safe(v: Scalar) -> Scalar = match maybe(v) { some(z) => z, none => 0.0 };\n"
                                  "record Pair<T> { a: T; b: T; }\nexport const w = Pair(a: 1.0, b: 2.0);\n"
                                  "fn first(p: Pair<Scalar>) -> Scalar = p.a;\n}",
        }
        cases = [(ROOT / "examples" / f"{n}.dp", []) for n in ("joint_controller", "ftc_robot", "gantry_machines", "balancer")]
        folder = self.dir / "javasrc"
        folder.mkdir()
        for name, text in sources.items():
            (folder / f"{name}.dp").write_text(text, encoding="utf-8")
            cases.append((folder / f"{name}.dp", []))
        cases.append((folder / "prog.dp", ["--package", "org.firstinspires.ftc.teamcode"]))
        calls, real = [], native.java

        def spy(*a, **k):
            calls.append(real(*a, **k))
            return calls[-1]

        for src, extra in cases:
            said = []
            for side in ("native", "python"):
                out = self.dir / "java" / side / (src.stem + str(len(extra)))
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "java", spy), \
                        contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["compile", str(src), "--target", "java", "--out", str(out)] + extra
                                    + (["--python"] if side == "python" else []))
                said.append((code, o.getvalue().replace(str(out), "OUT"), e.getvalue(),
                             {p.name: p.read_bytes() for p in sorted(out.iterdir())}))
            self.assertEqual(said[0], said[1], src.name)
        self.assertEqual(calls, [0] * len(cases))  # each written by the compiler written in Da Ponte

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "needs javac and java")
    def test_device_code_checked_as_python_checks_it(self):
        """`daponte compile --check` in Da Ponte (item 178): the C++ header and the Java class compiled with a program
        that prints each constant, compared with the evaluator written in Da Ponte, reported as Python reports them
        (Options and Results in C++ only)."""
        import os
        from unittest import mock

        source = ("module p {\nexport enum Mode { hold, track, stop }\nexport record Limits { lower: Angle; upper: Angle; }\n"
                  "const lim = Limits(lower: -90 deg, upper: 90 deg);\n"
                  "fn clamp(a: Angle, l: Limits) -> Angle = if a < l.lower { l.lower } else if a > l.upper { l.upper } else { a };\n"
                  "fn squares(n: Int) -> Int { var acc = 0; for i in 0..n { acc = acc + i * i; } return acc; }\n"
                  "fn maybe(v: Scalar) -> Option<Scalar> = if v > 0.0 { some(v) } else { none };\n"
                  "fn safe(v: Scalar) -> Result<Scalar, Int> = if v > 0.0 { ok(v * 2.0) } else { err(3) };\n"
                  "export const a = clamp(120 deg, lim);\nexport const c = squares(10);\nexport const d = Mode.track;\n"
                  "export const tiny = 0.00001;\nexport const big = 12345678901234;\nexport const yes = 1.0 < 2.0;\n"
                  "export const x = maybe(2.0);\nexport const y = maybe(-1.0);\nexport const z = safe(4.0);\nexport const w = safe(-4.0);\n}")
        folder = self.dir / "checksrc"
        folder.mkdir()
        (folder / "prog.dp").write_text(source, encoding="utf-8")
        cases = [(folder / "prog.dp", []), (folder / "prog.dp", ["--target", "java"]),
                 (folder / "prog.dp", ["--target", "java", "--package", "org.firstinspires.ftc.teamcode"]),
                 (ROOT / "examples" / "joint_controller.dp", []), (ROOT / "examples" / "joint_controller.dp", ["--target", "java"]),
                 (ROOT / "examples" / "balancer.dp", [])]
        codes, real = [], native.evaluate

        def spy(*a, **k):
            got = real(*a, **k)
            if k.get("mode", "").endswith("-check"):
                codes.append(got.code)
            return got

        for src, extra in cases:
            said = []
            for side in ("native", "python"):
                out = self.dir / "checked" / side / (src.stem + str(len(extra)))
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "evaluate", spy), \
                        contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["compile", str(src), "--check", "--out", str(out)] + extra + (["--python"] if side == "python" else []))
                said.append((code, o.getvalue().replace(str(out), "OUT"), e.getvalue(), {p.name: p.read_bytes() for p in sorted(out.iterdir())}))
            self.assertEqual(said[0], said[1], (src.name, extra))
            self.assertIn("values match Da Ponte", said[0][1])
        self.assertEqual(codes, [0] * len(cases))

    def test_models_viewed_as_python_views_them(self):
        """`daponte view` in Da Ponte (item 178): what it says and the page it writes, as Python's, for a package's part,
        a file's first assembly (the others named), tapped holes blind and through, a jointed assembly of coloured
        and table materials, and a name that is not there. The mesh worker links Gmsh's Open CASCADE, so a face
        may be triangulated otherwise: each part's mesh has as many triangles, edges and thread values, its box,
        look, material and mass are the same, and the page around the data is the same to the character."""
        import base64
        import json
        import os
        import re
        from unittest import mock

        if native.mesh_worker() is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte")
        folder = self.dir / "viewsrc"
        folder.mkdir()
        (folder / "holes.dp").write_text(
            "module t { export @cad module c {\n    import std.cad as cad;\n"
            "    const plate = cad.translate(cad.box([40 mm, 30 mm, 10 mm]), z: 5 mm);\n"
            "    export const tapped = cad.hole(plate, x: 10 mm, y: 5 mm, thread: \"M3\", depth: 6 mm, name: \"t\");\n"
            "    export const thru = cad.hole(plate, x: -10 mm, y: 0 mm, thread: \"M4\", name: \"t1\");\n} }\n", encoding="utf-8")
        (folder / "arm.dp").write_text(
            "module t { export @cad module c {\n    import std.cad as cad;\n    import std.assembly as asm;\n    import std.material as mat;\n"
            "    const navy = mat.material(name: \"painted navy\", density: 1050 [kg/m^3], colour: \"#08225a\", finish: \"gloss\");\n"
            "    const bar = mat.assign(cad.translate(cad.box(size: [40 mm, 10 mm, 10 mm]), x: 20 mm), navy);\n"
            "    const pin = mat.assign(cad.cylinder(radius: 5 mm, height: 30 mm), mat.named(\"6061-t6\"));\n"
            "    const parts = asm.assembly([asm.place(bar, id: \"a\"), asm.place(bar, id: \"b\", at: [45 mm, 0 mm, 0 mm]),\n"
            "                                asm.place(pin, id: \"pin\", at: [0 mm, 30 mm, 0 mm])]);\n"
            "    export const arm = asm.posable(parts, joints: [\n"
            "        asm.joint(name: \"base\", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 2], parts: [\"a\"], range: [-90 deg, 90 deg]),\n"
            "        asm.joint(name: \"elbow\", at: [45 mm, 0 mm, 0 mm], axis: [0, 1, 0], parts: [\"b\"], parent: \"base\", slider: \"bend\", ratio: 0.5)]);\n"
            "    export const lone = bar;\n} }\n", encoding="utf-8")
        cases = [[str(ROOT / "examples" / "forearm"), "--export", "parts.forearm"], [str(folder / "holes.dp"), "--export", "tapped"],
                 [str(folder / "holes.dp"), "--export", "thru"], [str(folder / "arm.dp")],
                 [str(ROOT / "examples" / "forearm"), "--export", "nothing_here"]]
        codes, real = [], native.evaluate

        def spy(*a, **k):
            got = real(*a, **k)
            codes.append(got.code)
            return got

        def floats(t):
            return len(base64.b64decode(t)) // 4

        def close(a, b):
            if isinstance(a, float) or isinstance(b, float):
                return abs(a - b) <= 1e-9 * max(1.0, abs(a))
            if isinstance(a, list) and isinstance(b, list):
                return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
            if isinstance(a, dict) and isinstance(b, dict):
                return list(a) == list(b) and all(close(a[k], b[k]) for k in a)
            return a == b

        data = re.compile(r'(\{"parts": .*\})')
        for n, args in enumerate(cases):
            said, pages = [], []
            for side in ("native", "python"):
                out = self.dir / "view" / side / str(n)
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "evaluate", spy), \
                        contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["view", *args, "--no-open", "--out", str(out)] + (["--python"] if side == "python" else []))
                said.append((code, o.getvalue().replace(str(out), "OUT"), e.getvalue()))
                pages.append({p.name: p.read_text(encoding="utf-8") for p in sorted(out.glob("*.html"))} if out.exists() else {})
            self.assertEqual(said[0], said[1], args)
            self.assertEqual(list(pages[0]), list(pages[1]))
            for name, page in pages[0].items():
                d0, d1 = data.search(page).group(1), data.search(pages[1][name]).group(1)
                self.assertEqual(page.replace(d0, "DATA"), pages[1][name].replace(d1, "DATA"))
                j0, j1 = json.loads(d0), json.loads(d1)
                self.assertTrue(close({k: v for k, v in j0.items() if k != "parts"}, {k: v for k, v in j1.items() if k != "parts"}), name)
                self.assertEqual(len(j0["parts"]), len(j1["parts"]))
                for a, b in zip(j0["parts"], j1["parts"]):
                    mesh = ("pos", "nor", "edges", "thread")
                    self.assertTrue(close({k: v for k, v in a.items() if k not in mesh}, {k: v for k, v in b.items() if k not in mesh}), a["name"])
                    self.assertEqual([floats(a[k]) for k in mesh], [floats(b[k]) for k in mesh], a["name"])
        self.assertEqual(codes, [0] * (len(cases) - 1) + [1])  # each viewed by the compiler written in Da Ponte

    def test_fea_bands_for_solidworks_as_python_makes_them(self):
        """`daponte view --solidworks` in Da Ponte (item 178): a map's surface cut into colour bands along the
        iso-lines, each band an STL named for its range, the plain part grey, and SolidWorks asked to make the
        assembly of them; the same legend and files as Python's, each band's corners the same within float32's
        round-off of the solver's numbers. A study with no stress field is refused as Python refuses it."""
        import os
        import struct
        from unittest import mock

        from daponte import std_fea

        ok, why = std_fea.available()
        if not ok or not std_fea.ccx() or native.mesh_worker() is None:
            self.skipTest(why if not ok else "needs CalculiX and Gmsh set up for Da Ponte")
        src = self.dir / "banded.dp"
        src.write_text(STUDIES, encoding="utf-8")

        codes, real = [], native.evaluate

        def spy(*a, **k):
            got = real(*a, **k)
            codes.append(got.code)
            return got

        def triangles(path):
            data = path.read_bytes()
            n = struct.unpack("<I", data[80:84])[0]
            return [struct.unpack("<12f", data[84 + 50 * k:132 + 50 * k]) for k in range(n)]

        for name in ("check.t", "check.both"):
            said, stls = [], []
            for side in ("native", "python"):
                out = self.dir / "bands" / side / name
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "evaluate", spy),                         contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["view", str(src), "--export", name, "--solidworks", "--bands", "4", "--no-open", "--out", str(out)]
                                    + (["--python"] if side == "python" else []))
                said.append((code, o.getvalue().replace(str(out), "OUT").replace("\\", "/"), e.getvalue()))
                folder = out / (name.replace(".", "_") + "_solidworks")
                stls.append({p.name: triangles(p) for p in sorted(folder.glob("*.stl"))} if folder.exists() else {})
            self.assertEqual(said[0], said[1], name)
            if name == "check.t":
                self.assertIn("error: the study of part has no stress field", said[0][2])
                continue
            self.assertEqual(list(stls[0]), list(stls[1]), name)
            self.assertIn("c.stl", list(stls[0]))  # the plain part
            for f in stls[0]:
                a, b = stls[0][f], stls[1][f]
                self.assertEqual(len(a), len(b), f)
                for s0, s1 in zip(a, b):
                    for x, y in zip(s0, s1):
                        self.assertLessEqual(abs(x - y), 1e-4 * max(1.0, abs(y)), f)
        self.assertEqual(codes, [1, 0])  # each made by the compiler written in Da Ponte (the first refused, as in Python)

    def test_studies_viewed_as_python_views_them(self):
        """`daponte view` on an FEA study in Da Ponte (item 178): a static study, a thermal one with no supports and one
        with supports, each as a heat map on its finest mesh, and an fea.map of two turned instances with a third
        drawn plain. What it says and the page around the data are the same
        to the character; the data's numbers, packed as float32, are the same within float32's round-off, and its
        indices exactly."""
        import base64
        import json
        import os
        import re
        import struct
        from unittest import mock

        from daponte import std_fea

        ok, why = std_fea.available()
        if not ok or not std_fea.ccx() or native.mesh_worker() is None:
            self.skipTest(why if not ok else "needs CalculiX and Gmsh set up for Da Ponte")
        src = self.dir / "studies.dp"
        src.write_text(STUDIES, encoding="utf-8")
        codes, real = [], native.evaluate

        def spy(*a, **k):
            got = real(*a, **k)
            codes.append(got.code)
            return got

        def unpacked(key, t):
            raw = base64.b64decode(t)
            return list(struct.unpack(f"<{len(raw) // 4}{'I' if key in ('tris', 'tets', 'part_of') else 'f'}", raw))

        def close(a, b):
            if isinstance(a, float) or isinstance(b, float):
                return abs(a - b) <= 1e-5 * max(1.0, abs(a))
            if isinstance(a, list) and isinstance(b, list):
                return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
            if isinstance(a, dict) and isinstance(b, dict):
                return list(a) == list(b) and all(close(a[k], b[k]) for k in a)
            return a == b

        def opened(j):
            out = {k: unpacked(k, v) if k in ("nodes", "disp", "tris", "tets", "vols", "el_stress", "part_of") else v for k, v in j.items()}
            out["fields"] = {k: dict(f, values=unpacked(k, f["values"])) for k, f in j["fields"].items()}
            return out

        data = re.compile(r'const D = (\{"nodes": .*\});')
        for name in ("check.s", "check.t", "check.g", "check.both"):
            said, pages = [], []
            for side in ("native", "python"):
                out = self.dir / "fview" / side / name
                o, e = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "evaluate", spy), \
                        contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                    code = cli_main(["view", str(src), "--export", name, "--no-open", "--out", str(out)] + (["--python"] if side == "python" else []))
                said.append((code, o.getvalue().replace(str(out), "OUT"), e.getvalue()))
                pages.append({p.name: p.read_text(encoding="utf-8") for p in sorted(out.glob("*.html"))} if out.exists() else {})
            self.assertEqual(said[0], said[1], name)
            self.assertEqual(list(pages[0]), list(pages[1]))
            for page_name, page in pages[0].items():
                d0, d1 = data.search(page).group(1), data.search(pages[1][page_name]).group(1)
                self.assertEqual(page.replace(d0, "DATA"), pages[1][page_name].replace(d1, "DATA"))
                j0, j1 = opened(json.loads(d0)), opened(json.loads(d1))
                for k in ("tris", "tets", "part_of"):
                    self.assertEqual(j0[k], j1[k], (name, k))
                # the plain parts around a map: meshed by Open CASCADE 7.8 here and CadQuery's 7.9 there, as many
                # triangles (a box's are the same either way)
                self.assertEqual([len(base64.b64decode(j[k])) for j in (j0, j1) for k in ("ctx_pos", "ctx_nor")][:2],
                                 [len(base64.b64decode(j[k])) for j in (j0, j1) for k in ("ctx_pos", "ctx_nor")][2:], name)
                self.assertTrue(close({k: v for k, v in j0.items() if not k.startswith("ctx_")}, {k: v for k, v in j1.items() if not k.startswith("ctx_")}), name)
        self.assertEqual(codes, [0, 0, 0, 0])  # each viewed by the compiler written in Da Ponte


    def test_setup_as_python_does_it(self):
        """`daponte setup` in Da Ponte (item 178): each C library pip installed put in a fresh Da Ponte home's c/ folder as
        clibs.py puts it (the package's files, Da Ponte's own header, the import library dlltool makes), the same
        lines said and the same files there; Open CASCADE's headers wait for Gmsh. The compiler runs with that home
        (DAPONTE_HOME) from where it was built, so it is not built again there."""
        import os
        import subprocess
        import sys
        from unittest import mock

        exe = native.compiler()
        runtime = Path(native.__file__).resolve().parent / "runtime"
        for lib in ("occt", "gmsh", "lapack", "mujoco"):
            got = []
            for side in ("native", "python"):
                h = self.dir / "setup" / side
                if side == "native":
                    p = subprocess.run([str(exe), "--setup", lib, sys.executable, str(runtime)], capture_output=True,
                                       env=dict(os.environ, DAPONTE_HOME=str(h)), timeout=600)
                    code, out, err = p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
                else:
                    o, e = io.StringIO(), io.StringIO()
                    with mock.patch.dict(os.environ, {"DAPONTE_HOME": str(h)}), contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = cli_main(["setup", lib, "--python"])
                    out, err = o.getvalue(), e.getvalue()
                files = sorted((f.relative_to(h).as_posix(), f.stat().st_size) for f in h.rglob("*") if f.is_file()) if h.exists() else []
                got.append((code, out.replace(str(h), "HOME").replace(chr(13), ""), err.replace(str(h), "HOME").replace(chr(13), ""), files))
            self.assertEqual(got[0], got[1], lib)

if __name__ == "__main__":
    unittest.main()
