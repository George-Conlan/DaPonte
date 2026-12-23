"""Item 193b: a module is not a value. `const p = parts;` was accepted by the Python checker and refused by the
native one with a confusing message about members; both now report MODULE_NOT_A_VALUE at the constant, once, with
the fix, and nothing after it."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from daponte import native
from daponte.cli import main as cli_main
from daponte.driver import check_text

CODE = "MODULE_NOT_A_VALUE"

SOURCES = (
    # a module-level constant
    """module r {
    export module parts {
        export const length = 30 mm;
    }
    export module use {
        const p = parts;
        export const twice = 2 * 30 mm;
    }
}
""",
    # a local constant in a function
    """module r {
    export module parts {
        export const length = 30 mm;
    }
    export module use {
        fn twice() -> Length {
            const p = parts;
            return 2 * parts.length;
        }
    }
}
""",
)

# a standard operation named without being called (the Python evaluator crashed on it; the native compiler left
# it to Python)
OPS = (
    """module r {
    import std.motor as m;
    export const e = m.pmsm;
}
""",
    """module r {
    import std.motor as m;
    fn f() -> Scalar {
        const e = m.envelope;
        return 1;
    }
}
""",
)

FINE = """module r {
    export module parts {
        export const length = 30 mm;
    }
    export module use {
        const l = parts.length;
        export const twice = 2 * l;
    }
}
"""


class ModuleNotAValue(unittest.TestCase):
    def test_reported_once_with_the_fix(self):
        for src in SOURCES:
            with self.subTest(src=src[:80]):
                r = check_text(src, "r.dp")
                self.assertFalse(r.ok)
                self.assertEqual(r.diags.codes(), [CODE])
                d = r.diags[0] if hasattr(r.diags, "__getitem__") else list(r.diags)[0]
                self.assertIn("'parts' is a module", d.message)
                self.assertIn("parts.", d.help)

    def test_an_uncalled_operation(self):
        for src in OPS:
            with self.subTest(src=src[:80]):
                r = check_text(src, "r.dp")
                self.assertEqual(r.diags.codes(), [CODE])
                d = list(r.diags)[0]
                self.assertIn("is an operation, not a value", d.message)
                self.assertIn("(...)", d.help)

    def test_members_are_fine(self):
        self.assertTrue(check_text(FINE, "r.dp").ok)


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class BothCompilers(unittest.TestCase):
    def test_the_same_report(self):
        native.compiler()
        with tempfile.TemporaryDirectory() as d:
            for k, src in enumerate(SOURCES + OPS + (FINE,)):
                f = Path(d) / f"r{k}.dp"
                f.write_text(src, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        rc = cli_main(["check", "--python", str(f)])
                    except SystemExit as e:
                        rc = e.code
                got = native.check(f, str(f))
                with self.subTest(k=k):
                    self.assertEqual((got.code, got.out, got.errors), (rc, out.getvalue(), err.getvalue()))


if __name__ == "__main__":
    unittest.main()
