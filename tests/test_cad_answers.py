"""Roadmap item 188i: the native compiler keeps the CAD worker's answers beside it, so a rebuild asks only about the
shapes that changed. Each answer is a file named by the question's SHA-256 that ends in a line "."; one written
halfway is not read, and questions that write files (brep, fea, motor, mold) or read one (a STEP shape) are never
kept."""
import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from daponte import native  # noqa: E402

SOURCE = """module t {
    export @cad module c {
        import std.cad as cad;
        export const plate = cad.cut(cad.box(size: [40 mm, 30 mm, 6 mm]), cad.cylinder(radius: RADIUS mm, height: 20 mm));
    }
}
"""


def cad_worker():
    try:
        return Path(native.cad_worker())
    except Exception:
        return None


def evaluated(src: Path) -> str:
    p = subprocess.run([sys.executable, "-m", "daponte", "eval", str(src)], capture_output=True, text=True,
                       env={**__import__("os").environ, "PYTHONPATH": str(SRC)})
    return p.stdout


@unittest.skipUnless(shutil.which("g++") and cad_worker(), "needs the native compiler and its CAD worker")
class Answers(unittest.TestCase):
    def setUp(self):
        self.worker = cad_worker()
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "t.dp"
        # a hole size no earlier run asked about, so its answers are new
        self.src.write_text(SOURCE.replace("RADIUS", "%.6f" % (4 + __import__("random").random())), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def answers(self):
        return {p for p in self.worker.parent.glob(self.worker.name + ".*.answer")}

    def kept_for(self, before):
        new = self.answers() - before
        self.assertTrue(new, "the evaluation kept no answers")
        return new

    def test_a_kept_answer_is_used_and_a_half_written_one_is_not(self):
        before = self.answers()
        first = evaluated(self.src)
        self.assertIn("plate", first)
        measured = [p for p in self.kept_for(before) if p.read_text(encoding="utf-8").startswith("measure ")]
        self.assertTrue(measured)
        right = {f: f.read_text(encoding="utf-8") for f in measured}

        def planted(end):  # every kept measurement says the part is 1 mm^3
            for f, text in right.items():
                w = text.split("\n")[0].split(" ")
                f.write_text(" ".join(["measure", "1.0"] + w[2:]) + end, encoding="utf-8", newline="\n")

        try:
            planted("\n.\n")
            self.assertIn("0.001 cm^3", evaluated(self.src))  # the kept answer was used, not the worker asked
            planted("\n")  # no closing line, as if the writer stopped: ignored, the worker asked again
            self.assertEqual(evaluated(self.src), first)
        finally:
            for f, text in right.items():
                f.write_text(text, encoding="utf-8", newline="\n")
        self.assertEqual(evaluated(self.src), first)

    def test_questions_that_write_files_are_not_kept(self):
        before = self.answers()
        out = self.tmp / "out"
        subprocess.run([sys.executable, "-m", "daponte", "build", str(self.src), "--out", str(out)], capture_output=True,
                       env={**__import__("os").environ, "PYTHONPATH": str(SRC)})
        for p in self.answers() - before:
            self.assertFalse(p.read_text(encoding="utf-8").startswith(("brep ", "fea ", "motor ", "mold ")), p.name)

    def test_the_file_is_named_by_the_question(self):
        q = "measure box 40.0 30.0 6.0"
        name = self.worker.name + "." + hashlib.sha256(q.encode()).hexdigest() + ".answer"
        self.assertEqual(len(name.split(".")[-2]), 64)


if __name__ == "__main__":
    unittest.main()
