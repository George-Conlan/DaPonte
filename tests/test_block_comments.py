"""Block comments (roadmap item 169): `/* ... */` nests, so code that already has a block comment in it can be
switched off with another; an unclosed one is an error that says why; `///` documentation survives a block comment
between it and what it documents; and the formatter keeps block comments, formatting twice changes nothing."""

import unittest

from helpers import check_text, values, wrap

from daponte.fmt import format_source


class BlockComments(unittest.TestCase):
    def test_switched_off(self):
        v = values(wrap("""    export const a = 1 /* m */ + 2;
    /* const b = 3; /* nested */ const c = 4; */
    export const d = 5;"""))
        self.assertEqual(v["a"].n, 3)
        self.assertEqual(v["d"].n, 5)
        self.assertNotIn("b", v)
        self.assertNotIn("c", v)

    def test_unclosed(self):
        r = check_text(wrap("    /* off /* inner */ still off\n    export const d = 5;"))
        self.assertEqual(r.diags.codes(), ["SYNTAX_ERROR"])
        self.assertIn("never closed", r.diags.items[0].message)

    def test_doc_survives(self):
        r = check_text(wrap("    /// The answer.\n    /* a note */\n    export const d = 5;"))
        self.assertTrue(r.ok)
        d = next(s for s in r.checker.symbols if s.qualified == "d")
        self.assertEqual(getattr(d.node, "doc", None), "The answer.")

    def test_formatter(self):
        src = ("module t {\n"
               "    /* switched off:\n"
               "       const b = 3; /* nested */\n"
               "    */\n"
               "    export const a = 1;  /* after code */\n"
               "\n"
               "    /* one line */\n"
               "    export const d = 5;\n"
               "}\n")
        once = format_source(src)
        self.assertEqual(once, src)  # already in the canonical layout
        self.assertEqual(format_source(once), once)
        messy = src.replace("    export const d", "        export const d").replace("    /* one", "  /* one")
        self.assertEqual(format_source(messy), src)


if __name__ == "__main__":
    unittest.main()
