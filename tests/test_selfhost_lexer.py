"""The lexer written in Da Ponte (roadmap item 178e, compiler/lexer.dp) against the Python lexer: on every .dp file
in the repository and on hand-made edge cases, the same tokens (kind, text, place, value, documentation) or the
same error. The Da Ponte lexer runs natively, built by the host C++ backend (item 178d); a small file also runs on
the Python evaluator, so all three agree."""

import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main
from daponte.cpp_host import build_program
from daponte.diagnostics import DaPonteError
from daponte.driver import check_file
from daponte.lexer import tokenize
from daponte.source import SourceFile

ROOT = Path(__file__).resolve().parents[1]
LEXER = ROOT / "compiler" / "src" / "lexer.dp"
HAVE_GXX = shutil.which("g++") is not None

EDGE_CASES = {
    "numbers.dp": "const a = 1_000 + 2.5e-3 + 7E+2 + 3.x + 1.e5 + 0012 + 12345678901234567890123 + 2.;\n",
    "texts.dp": 'const s = "tab\\there \\"quoted\\" back\\\\slash \\q odd ± µ°";\nconst e = "";\n',
    "comments.dp": "/* outer /* inner */ still */ const a = 1; // line\n# hash\n//// not docs\n"
                    "/// one\n///two\n///  three\r\nconst b = 2;\n/// trailing\n",
    "punct.dp": "a+/-b ±c -> => == != <= >= && || .. . @x !y %^[]{}();:,<>\n",
    "unclosed_block.dp": "const a = 1; /* never /* closed */\n",
    "unclosed_text.dp": 'const a = "no end\nconst b = 2;\n',
    "odd_char.dp": "const a = 1 $ 2;\n",
    "crlf.dp": "module m {\r\n    const a = 1;\r\n}\r\n",
    "bom.dp": "\ufeffmodule m { }\n",
}


def shown(t: str) -> str:
    return t.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")


def reference(path: Path) -> list[str]:
    """The Python lexer's tokens of a file, in the Da Ponte lexer's line format."""
    text = path.read_text(encoding="utf-8")  # universal newlines, as the compiler reads a file
    out = [f"FILE\t{path}"]
    try:
        tokens = tokenize(SourceFile(str(path), text))
    except DaPonteError as err:
        d = err.diagnostic
        return out + [f"ERROR\t{d.span.start}\t{d.span.end}\t{shown(d.message)}"]
    for k in tokens:
        if k.kind == "NUMBER":
            value = f"int:{k.value}" if isinstance(k.value, int) else f"float:{k.value!r}"
        elif k.kind == "STRING":
            value = shown(k.value)
        else:
            value = "-"
        doc = shown(k.doc) if k.doc is not None else "-"
        out.append(f"{k.kind}\t{k.span.start}\t{k.span.end}\t{shown(k.text)}\t{value}\t{doc}")
    return out


def all_vey_files() -> list[Path]:
    skip = {"build", ".git", "node_modules"}
    return sorted(p for p in ROOT.rglob("*.dp") if not (set(p.relative_to(ROOT).parts) & skip))


@unittest.skipUnless(HAVE_GXX, "needs g++")
class LexerInDaPonte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        r = check_file(str(LEXER))
        assert r.ok, [d.render() for d in r.diags.items]
        cls.exe = build_program(r, Path(cls.tmp) / "build", "lexer")
        cls.edge = []
        for name, text in EDGE_CASES.items():
            p = Path(cls.tmp) / name
            p.write_bytes(text.encode("utf-8"))
            cls.edge.append(p)

    def native(self, files: list[Path]) -> list[str]:
        out = Path(self.tmp) / "tokens.txt"
        got = []
        for k in range(0, len(files), 200):  # a batch at a time: Windows caps a command line at 32767 characters
            subprocess.run([str(self.exe), str(out), *map(str, files[k:k + 200])], check=True)
            got += out.read_text(encoding="utf-8").splitlines()
        return got

    def assert_same(self, files: list[Path]):
        want = [line for f in files for line in reference(f)]
        got = self.native(files)
        for k, (a, b) in enumerate(zip(want, got)):
            if a != b:
                self.fail(f"line {k}: Python {a!r}\n        Da Ponte  {b!r}")
        self.assertEqual(len(got), len(want))

    def test_edge_cases(self):
        self.assert_same(self.edge)

    def test_every_vey_file_in_the_repository(self):
        files = all_vey_files()
        self.assertGreater(len(files), 50)
        self.assert_same(files)

    def test_the_lexer_reads_itself_on_the_python_evaluator_too(self):
        out = Path(self.tmp) / "py_tokens.txt"
        small = self.edge[0]
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["run", str(LEXER), str(out), str(small)])
        self.assertEqual(rc, 0)
        self.assertEqual(out.read_text(encoding="utf-8").splitlines(), reference(small))


if __name__ == "__main__":
    unittest.main()
