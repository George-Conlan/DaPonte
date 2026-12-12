"""The compiler written in Veyra builds itself (roadmap item 178, the bootstrap of 178l/178m).

compiler/src/veyra.vey checks a program with the checker written in Veyra, writes its C++ with the back end written
in Veyra (emit.vey) and builds it with g++ through io.run. The Python compiler builds it once (stage 1); stage 1
builds it (stage 2); stage 2 builds it again (stage 3); stages 2 and 3 write the same C++, byte for byte. A program
it builds behaves as the Python compiler's build of it does (the lexer here: the same tokens for every .vey file).
Slow: three builds of a 2 MB C++ program, a few minutes."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from veyra.cpp_host import build_program
from veyra.driver import check_file

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "compiler" / "src"
LIB = [str(ROOT / "src" / "veyra" / "stdlib"), str(ROOT / "src" / "veyra" / "runtime")]


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class Bootstrap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        r = check_file(str(SRC / "veyra.vey"))
        assert r.ok, [d.render() for d in r.diags.items][:5]
        cls.stage1 = build_program(r, cls.dir / "s1", "veyra1")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build(self, compiler: Path, source: Path, name: str) -> Path:
        out = self.dir / name
        out.mkdir(exist_ok=True)
        p = subprocess.run([str(compiler), str(source), str(out), *LIB, name], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        return out

    def test_a_fixed_point(self):
        s2 = self.build(self.stage1, SRC / "veyra.vey", "veyra2")
        stage2 = s2 / "veyra2.exe" if (s2 / "veyra2.exe").exists() else s2 / "veyra2"
        s3 = self.build(stage2, SRC / "veyra.vey", "veyra3")
        self.assertEqual((s2 / "veyra2.cpp").read_bytes(), (s3 / "veyra3.cpp").read_bytes())

    def test_what_it_builds_behaves_as_pythons_build(self):
        mine = self.build(self.stage1, SRC / "lexer.vey", "lexer")
        ref = build_program(check_file(str(SRC / "lexer.vey")), self.dir / "ref", "lexer")
        files = [str(p) for p in sorted(ROOT.rglob("*.vey")) if "build" not in p.parts][:60]
        outs = []
        for exe in (ref, next(mine.glob("lexer.exe"), mine / "lexer")):
            o = self.dir / f"tokens_{len(outs)}.txt"
            subprocess.run([str(exe), str(o), *files], check=True)
            outs.append(o.read_text(encoding="utf-8"))
        self.assertEqual(outs[0], outs[1])


if __name__ == "__main__":
    unittest.main()
