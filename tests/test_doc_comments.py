"""`///` doc comments (roadmap item 21): attached to declarations, fields and variants; never lost silently."""

import unittest

from helpers import check_text

from daponte import cpp, ir

SRC = """/// The arm's limits.
module m {
    /// Joint limits for one joint.
    export record Limits {
        /// Lowest allowed angle.
        lower: Angle;
        upper: Angle;
    }
    /// What the controller is doing.
    export enum Mode {
        /// Holding position.
        hold,
        track
    }
    /// Keep a command inside the limits.
    ///
    ///   Returns the nearest allowed angle.
    // an ordinary comment between the doc and the declaration is fine
    export fn clamp(a: Angle, lim: Limits) -> Angle =
        if a < lim.lower { lim.lower } else if a > lim.upper { lim.upper } else { a };
    /// The shoulder's limits.
    export const shoulder = Limits(lower: -90 deg, upper: 90 deg);
    //// four slashes are an ordinary comment
    const plain = 1;
}
"""


class DocComments(unittest.TestCase):
    def setUp(self):
        self.r = check_text(SRC)
        self.decls = {d.name: d for d in self.r.module.decls}

    def test_attached_where_written(self):
        self.assertEqual(self.r.diags.codes(), [])
        self.assertEqual(self.r.module.doc, "The arm's limits.")
        self.assertEqual(self.decls["Limits"].doc, "Joint limits for one joint.")
        self.assertEqual([f.doc for f in self.decls["Limits"].fields], ["Lowest allowed angle.", ""])
        self.assertEqual([v.doc for v in self.decls["Mode"].variants], ["Holding position.", ""])
        self.assertEqual(self.decls["clamp"].doc, "Keep a command inside the limits.\n\n  Returns the nearest allowed angle.")
        self.assertEqual(self.decls["shoulder"].doc, "The shoulder's limits.")
        self.assertEqual(self.decls["plain"].doc, "")

    def test_symbols_reach_their_docs(self):
        sym = next(s for s in self.r.checker.symbols if s.qualified == "clamp")
        self.assertTrue(sym.node.doc.startswith("Keep a command"))

    def test_carried_into_ir_and_cpp(self):
        prog = ir.lower(self.r.checker, [s for s in self.r.checker.symbols if s.kind == "fn"])
        self.assertIn("; Keep a command inside the limits.", ir.dump(prog))
        self.assertIn("/// Keep a command inside the limits.", cpp.generate(prog, "m.hpp"))

    def test_detached_doc_is_a_warning(self):
        for src in ("module m {\n  const a = 1;\n  /// documents nothing\n}\n",
                    "module m {\n  fn f() -> Int {\n    /// not on a statement\n    const x = 1;\n    return x;\n  }\n}\n",
                    "module m {\n  const a = 1;\n}\n/// after the module\n"):
            r = check_text(src)
            self.assertEqual(r.diags.codes(), ["DOC_COMMENT_DETACHED"], src)
            self.assertTrue(r.ok)  # a warning, not an error


if __name__ == "__main__":
    unittest.main()
