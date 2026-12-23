"""The checker written in Da Ponte (roadmap item 178g, compiler/src/checker.dp) against the Python checker, on every
source the test suite checks (captured by tools/capture_corpus.py into tests/fixtures/checker_corpus.txt.gz) and on
mutants of those sources (tests/checker_mutants.py): wrong programs, where a checker's rules show.

The Da Ponte checker is built in layers. What a layer does not know yet it leaves unreported, so the rules are:
it never reports a diagnostic the Python checker does not (code, place and message), every source the Python
checker finds clean it finds clean, and the share of sources where the two agree exactly never falls below the
level reached so far (raised as each layer lands)."""

import gzip
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from helpers import needs_cad
from checker_mutants import mutants

from daponte.cpp_host import build_program
from daponte.driver import check_file, check_text

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "compiler" / "src" / "checker.dp"
CORPUS = ROOT / "tests" / "fixtures" / "checker_corpus.txt.gz"
SEP = "\n␞␞␞ source ␞␞␞\n"
HAVE_GXX = shutil.which("g++") is not None
# where the Python checker reads the files a pathless source names: its folder, as Path.resolve() writes it
FOLDER = str(Path("<input>").resolve().parent)
STDLIB = str(ROOT / "src" / "daponte" / "stdlib")  # the standard modules written in Da Ponte

AGREEMENT_FLOOR = 0.999  # 2386 of 2388; raise it as each module lands
# on mutants: what is left is a control tick that cannot be compiled for a device, which needs the IR (item 178l)
MUTANT_FLOOR = 0.98
MUTANTS = 1500
MUTANT_SEED = 1


def python_diags(src: str) -> list[str]:
    """As the checker in Da Ponte writes them: CODE START END MESSAGE, with @FILE first for one in an imported file
    (a standard module's @cad without CadQuery)."""
    r = check_text(src)
    return [("" if d.span.source.name == "<input>" else f"@{d.span.source.name} ")
            + f"{d.code} {d.span.start} {d.span.end} {d.message.replace(chr(10), ' ')}" for d in r.diags.items]


@unittest.skipUnless(HAVE_GXX, "needs g++")
class CheckerInDaPonte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import cadquery  # noqa: F401
            cls.backends = ["cad"]
        except ImportError:
            cls.backends = []
        try:
            import mujoco  # noqa: F401
            cls.backends.append("sim")
        except ImportError:
            pass
        cls.sources = gzip.decompress(CORPUS.read_bytes()).decode("utf-8").split(SEP)
        cls.tmp = tempfile.TemporaryDirectory()
        r = check_file(str(CHECKER))
        assert r.ok, [d.render() for d in r.diags.items]
        cls.exe = build_program(r, Path(cls.tmp.name) / "build", "checker")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def daponte_diags(self, sources: list, name: str) -> list:
        """What the checker written in Da Ponte says of each source, in order."""
        folder = Path(self.tmp.name) / name
        folder.mkdir()
        files = []
        for k, s in enumerate(sources):
            f = folder / f"s{k}.dp"
            f.write_bytes(s.encode("utf-8"))
            files.append(f)
        got: dict = {}
        for i in range(0, len(files), 150):
            out = folder / f"out{i}.txt"
            subprocess.run([str(self.exe), str(out), ",".join(self.backends) or "-", FOLDER, STDLIB,
                            *map(str, files[i:i + 150])], check=True, cwd=folder)
            current = None
            for line in out.read_text(encoding="utf-8").split("\n"):
                if line.startswith("FILE "):
                    current = line[5:]
                    got[current] = []
                elif line and current is not None:
                    got[current].append(line)
        return [got.get(str(f), []) for f in files]

    def compare(self, sources: list, name: str):
        """(sources agreed on, what only the Da Ponte checker said, sources only it found fault with)."""
        same = 0
        wrong, unclean = [], []
        for k, (s, have) in enumerate(zip(sources, self.daponte_diags(sources, name))):
            want = python_diags(s)
            same += want == have
            wrong += [(k, x) for x in have if x not in want]
            if not want and have:
                unclean.append(k)
        return same, wrong, unclean

    def test_against_the_python_checker(self):
        same, wrong, unclean = self.compare(self.sources, "corpus")
        self.assertEqual(wrong, [], "the Da Ponte checker reported what the Python checker does not")
        self.assertEqual(unclean, [])
        self.assertGreaterEqual(same / len(self.sources), AGREEMENT_FLOOR, f"agree on {same} of {len(self.sources)}")

    @needs_cad
    def test_a_package_of_files(self):
        # files checked as themselves ("@"): a constant named like another file's module (`parts`), a part made in
        # an `if` keeping its material, and a choose recorded in the package's daponte.choices
        import contextlib
        import io

        from daponte.cli import main

        root = Path(self.tmp.name) / "pkg"
        (root / "src").mkdir(parents=True)
        (root / "daponte.toml").write_text('[package]\nname = "pkg"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                                         'entry = "src/main.dp"\n', encoding="utf-8")
        (root / "src" / "parts.dp").write_text(
            "module parts {\n    export @cad module p {\n        import std.cad as cad;\n"
            "        import std.material as mat;\n"
            '        const pla = mat.material(name: "pla", density: 1.24 [g/cm^3]);\n'
            "        fn block(k: Int) -> Part = mat.assign(if k == 2 { cad.box([4 mm, 4 mm, 4 mm]) }\n"
            "                                              else { cad.box([2 mm, 2 mm, 2 mm]) }, pla);\n"
            "        export const blocks = [block(1), block(2)];\n"
            "        export const heavy = mat.mass(blocks[1]);\n    }\n}\n", encoding="utf-8")
        main_src = root / "src" / "main.dp"
        main_text = ("module main {\n    import self.parts as pp;\n    export const parts = 3;\n"
                     "    export const twice = parts * 2;\n    const weight = 2;\n"
                     "    fn cost(x: Length) -> Scalar = x / 1 mm * weight + pp.p.heavy / 1 g;\n"
                     "    export const side = choose in [10 mm, 20 mm, 30 mm] minimizing cost(side);\n}\n")
        main_src.write_text(main_text, encoding="utf-8")
        quiet = (contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()))
        with quiet[0], quiet[1]:
            self.assertEqual(main(["resolve", str(main_src)]), 0)
        self.assertTrue((root / "daponte.choices").is_file())
        out = root / "out.txt"

        def both(f):
            subprocess.run([str(self.exe), str(out), ",".join(self.backends) or "-", "@", STDLIB, str(f)], check=True,
                           cwd=f.parent)
            have = [x for x in out.read_text(encoding="utf-8").split("\n")[1:] if x]
            want = [f"{d.code} {d.span.start} {d.span.end} {d.message}" for d in check_file(str(f)).diags.items]
            return have, want

        for f in (main_src, root / "src" / "parts.dp"):
            have, want = both(f)
            self.assertEqual(want, [], f.name)
            self.assertEqual(have, want, f.name)
        # a declaration the objective reaches changes: the recorded choice is stale, an error naming it
        main_src.write_text(main_text.replace("weight = 2", "weight = 3"), encoding="utf-8")
        have, want = both(main_src)
        self.assertEqual([w.split()[0] for w in want], ["CHOICE_STALE"])
        self.assertIn("weight changed since it was resolved", want[0])
        self.assertEqual(have, want)
        # kept under the exploratory policy: the same, as a warning
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            main(["resolve", str(main_src), "--keep-stale"])
        have, want = both(main_src)
        self.assertIn("(kept under the exploratory policy)", want[0])
        self.assertEqual(have, want)
        # the choose itself changes
        main_src.write_text(main_text.replace("30 mm]", "40 mm]"), encoding="utf-8")
        have, want = both(main_src)
        self.assertIn("the choose expression itself", want[0])
        self.assertEqual(have, want)

    def test_a_path_dependency(self):
        # a package that depends on another by path: calls into it are judged, a module in it can be imported, and
        # its own `self` imports are followed; an alias the manifest does not name is an unknown package
        root = Path(self.tmp.name) / "deps"
        lib, app = root / "geo", root / "app"
        (lib / "src").mkdir(parents=True)
        (app / "src").mkdir(parents=True)
        (lib / "daponte.toml").write_text('[package]\nname = "geo"\nversion = "0.2.0"\nedition = "robotics-1"\n'
                                        'kind = "library"\nentry = "src/lib.dp"\nlicense = "UNLICENSED"\n', encoding="utf-8")
        (lib / "src" / "units.dp").write_text("module units {\n    export const step = 5 mm;\n}\n", encoding="utf-8")
        (lib / "src" / "lib.dp").write_text(
            "@library module geo {\n    import self.units as u;\n"
            "    export fn twice(x: Length) -> Length = 2 * x + u.step;\n"
            "    export module inner {\n        export fn half(x: Length) -> Length = x / 2;\n    }\n}\n", encoding="utf-8")
        (app / "daponte.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                                        'entry = "src/main.dp"\n\n[dependencies]\ng = { path = "../geo" }\n',
                                        encoding="utf-8")
        out = root / "out.txt"
        for body, codes_wanted in [
                ("    import g as geo;\n    import g.inner as gi;\n"
                 "    export const a = geo.twice(10 mm);\n    export const b = gi.half(a);\n", []),
                ("    import g as geo;\n    export const a = geo.twice(3 s);\n", ["TYPE_UNIT_MISMATCH"]),
                ("    import nothing;\n    export const a = 1;\n", ["PACKAGE_UNKNOWN"])]:
            f = app / "src" / "main.dp"
            f.write_text("module main {\n" + body + "}\n", encoding="utf-8")
            subprocess.run([str(self.exe), str(out), ",".join(self.backends) or "-", "@", STDLIB, str(f)], check=True,
                           cwd=f.parent)
            have = [x for x in out.read_text(encoding="utf-8").split("\n")[1:] if x]
            want = [f"{d.code} {d.span.start} {d.span.end} {d.message}" for d in check_file(str(f)).diags.items]
            self.assertEqual([w.split()[0] for w in want], codes_wanted, want)
            self.assertEqual(have, want, body)

    @needs_cad
    def test_files_that_give_types(self):
        # a run log gives the streams its header declares, a board snapshot its components and mounting holes: the
        # Da Ponte checker reads both files (JSON) and judges what rests on them as the Python checker does
        import pcb_fixture

        from daponte import runlog

        root = Path(self.tmp.name) / "files"
        root.mkdir()
        header = {"run_id": "b1", "revisions": {"model": "m1", "controller": "c1", "device": "d1", "calibration": "k1"},
                  "clocks": ["board"], "streams": [{"name": "q_shoulder", "kind": "measured", "unit": "rad", "clock": "board"}]}
        runlog.write(root / "bench.vlog", header, [{"s": "q_shoulder", "seq": k, "t": 0.1 * k, "v": 0.1 * k} for k in range(5)])
        pcb_fixture.make(root / "board")
        head = ("module robot {\nframe base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
                "    export const arm = mech.chain(base: base, joints: [\n"
                '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),\n'
                '        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)\n'
                "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n")
        cases = [
            ('@record module rec {\n    import std.record as rlog;\n    export const bench = rlog.load(file: "bench.vlog");\n'
             "    export const d = bench.duration;\n    export const who = bench.model_revision;\n}\n", []),
            ('@record module rec {\n    import std.record as rlog;\n    export const bench = rlog.load(file: "bench.vlog");\n'
             "    export const t = rlog.trajectory(bench, m.arm);\n}\n", ["REPLAY_STREAM_MISSING"]),
            ('@record module rec {\n    import std.record as rlog;\n    export const bench = rlog.load(file: "bench.vlog");\n'
             "    export const x = bench.nope;\n}\n", ["MEMBER_UNDEFINED"]),
            ('@electrical module e {\n    import std.pcb as pcb;\n'
             '    export const snap = pcb.load_snapshot(file: "board/snapshot/snapshot.json");\n}\n'
             '@cad module c {\n    import std.cad as cad;\n    const snap = e.snap;\n'
             "    export const plate = cad.board(snap);\n    export const h = plate.features.H2;\n"
             '    export const open = cad.opening(snap, component: "J1", facing: "+x", width: 8 mm, height: 6 mm, depth: 3 mm);\n'
             "    export const t = snap.thickness;\n}\n", []),
            ('@electrical module e {\n    import std.pcb as pcb;\n'
             '    export const snap = pcb.load_snapshot(file: "board/snapshot/snapshot.json");\n}\n'
             '@cad module c {\n    import std.cad as cad;\n    const snap = e.snap;\n'
             '    export const open = cad.opening(snap, component: "J9", facing: "+x", width: 8 mm, height: 6 mm, depth: 3 mm);\n}\n',
             ["PCB_FEATURE_REFERENCE_INVALID"]),
            ('@electrical module e {\n    import std.pcb as pcb;\n'
             '    export const snap = pcb.load_snapshot(file: "board/snapshot/snapshot.json");\n}\n'
             '@cad module c {\n    import std.cad as cad;\n    const snap = e.snap;\n'
             "    export const h = cad.board(snap).features.H7;\n}\n", None),
        ]
        out = root / "out.txt"
        f = root / "main.dp"
        for body, codes_wanted in cases:
            f.write_text(head + body + "}\n", encoding="utf-8")
            subprocess.run([str(self.exe), str(out), ",".join(self.backends) or "-", "@", STDLIB, str(f)], check=True,
                           cwd=f.parent)
            have = [x for x in out.read_text(encoding="utf-8").split("\n")[1:] if x]
            want = [f"{d.code} {d.span.start} {d.span.end} {d.message}" for d in check_file(str(f)).diags.items]
            if codes_wanted is not None:
                self.assertEqual([w.split()[0] for w in want], codes_wanted, want)
            else:
                self.assertTrue(want, body)  # a hole the board does not have
            self.assertEqual(have, want, body)

    def test_urdf(self):
        # a URDF read by the Da Ponte checker (its own XML reader): the robot's moving joints, the notes the import
        # makes as warnings, and the files it refuses, as the Python checker gives them
        def urdf(axis="0 0 1", joint2="", limit='<limit lower="-3" upper="3"/>', rpy="0 0 0"):
            return ('<?xml version="1.0"?>\n<!-- a pan unit -->\n<robot name="pan">\n  <link name="base"/>\n'
                    '  <link name="l1"><inertial><mass value="0.2"/><origin xyz="0 0 0.05"/>'
                    '<inertia ixx="1e-4" ixy="0" ixz="0" iyy="1e-4" iyz="0" izz="1e-4"/></inertial></link>\n'
                    '  <link name="tool0"/>\n'
                    f'  <joint name="yaw" type="revolute"><parent link="base"/><child link="l1"/><origin xyz="0 0 0.1" rpy="{rpy}"/>\n'
                    f'    <axis xyz="{axis}"/>{limit}</joint>\n'
                    '  <joint name="flange" type="fixed"><parent link="l1"/><child link="tool0"/><origin xyz="0.2 0 0"/></joint>\n'
                    f"{joint2}</robot>\n")

        root = Path(self.tmp.name) / "urdf"
        root.mkdir()
        f, out, u = root / "main.dp", root / "out.txt", root / "pan.urdf"
        branch = ('  <link name="cam"/>\n  <joint name="mount" type="fixed"><parent link="base"/><child link="cam"/>'
                  '</joint>\n')
        cases = [(urdf(), 'tip: "tool0"', ["JOINT_COUNT_MISMATCH"]),          # a 1-joint robot given two angles
                 (urdf(axis="0 0 -1"), 'tip: "tool0"', ["URDF_AXIS_FLIPPED", "JOINT_COUNT_MISMATCH"]),
                 (urdf(limit=""), "", ["URDF_AXIS_FLIPPED", "JOINT_COUNT_MISMATCH"]),
                 (urdf(rpy="1.5707963267948966 0 0", axis="0 1 0"), "", ["JOINT_COUNT_MISMATCH"]),  # y turned to z
                 (urdf(joint2=branch), "", ["URDF_INVALID"]),                   # two tips, none named
                 (urdf(), 'tip: "nowhere"', ["URDF_INVALID"]),
                 (urdf().replace('type="revolute"', 'type="floating"'), "", ["URDF_INVALID"]),
                 (urdf().replace('type="revolute"', 'type="fixed"'), "", ["URDF_INVALID"])]  # nothing moves
        for text_, tip, codes_wanted in cases:
            u.write_text(text_, encoding="utf-8")
            f.write_text("module main {\nframe world;\n@mechanics module m {\n    import std.mechanics as mech;\n"
                         f'    export const robot = mech.from_urdf(file: "pan.urdf", base: world{", " + tip if tip else ""});\n'
                         "    export const at = mech.fk(robot, [0 deg, 10 deg]);\n}\n}\n", encoding="utf-8")
            subprocess.run([str(self.exe), str(out), ",".join(self.backends) or "-", "@", STDLIB, str(f)], check=True,
                           cwd=f.parent)
            have = [x for x in out.read_text(encoding="utf-8").split("\n")[1:] if x]
            want = [f"{d.code} {d.span.start} {d.span.end} {d.message}" for d in check_file(str(f)).diags.items]
            self.assertEqual([w.split()[0] for w in want], codes_wanted, (text_, want))
            self.assertEqual(have, want, text_)

    def test_running_programs(self):
        # io.run (item 178i): its result's members, its arguments, an empty list of them, and only in programs
        import test_io_run

        head = "module t { import std.io as io;\n    export fn main(args: Array<Text>) -> Int {\n"
        sources = [test_io_run.PROGRAM,
                   'module t { import std.io as io; export const r = io.run("x"); }',
                   head + '        const r = io.run("x", args: [1, 2]);\n        return 0;\n    }\n}',
                   head + '        const n = match io.run("x", args: []) { ok(r) => r.code, err(_) => 0 };\n        return n;\n    }\n}',
                   head + '        const n = match io.run("x", args: [], input: "a", limit: 2 s) { ok(r) => r.status, err(_) => 0 };\n'
                          "        return n;\n    }\n}"]
        same, wrong, unclean = self.compare(sources, "run")
        self.assertEqual((wrong, unclean), ([], []))
        self.assertEqual(same, len(sources))

    def test_on_mutants_of_the_corpus(self):
        changed = mutants(self.sources, MUTANT_SEED, MUTANTS)
        self.assertEqual(len(changed), MUTANTS)
        same, wrong, unclean = self.compare(changed, "mutants")
        self.assertEqual(wrong, [], "the Da Ponte checker reported what the Python checker does not")
        self.assertEqual(unclean, [])
        self.assertGreaterEqual(same / len(changed), MUTANT_FLOOR, f"agree on {same} of {len(changed)}")


if __name__ == "__main__":
    unittest.main()
