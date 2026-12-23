"""Text for a compiler (roadmap item 178b): characters and their codes, slices, search, prefixes, splitting and
joining, trimming, numbers read from text and written back exactly. Host only."""

import unittest

from helpers import check_text, codes, evaluate


def run(body: str) -> dict:
    r = check_text("module t {\n" + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags.items]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


def plain(v):
    """A value as Python sees it: numbers, text, lists, Options as (present, value)."""
    from daponte.evaluator import OptVal, Q

    if isinstance(v, Q):
        return v.n
    if isinstance(v, OptVal):
        return (True, plain(v.value)) if v.present else (False, None)
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


def run_failure(body: str) -> list[str]:
    r = check_text("module t {\n" + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    evaluate(r)
    return r.diags.codes()


class Characters(unittest.TestCase):
    def test_index_code_and_char(self):
        v = run('''
    export const word = "Da Ponte ±";
    export const first = word[0];
    export const last = word[6];
    export const n = code("A");
    export const pm = code(last);
    export const back = char(65) + char(177);
    export const count = len(word);
''')
        self.assertEqual([plain(v[k]) for k in ("first", "last", "n", "pm", "back", "count")],
                         ["V", "±", 65, 177, "A±", 7])  # positions count characters, not bytes

    def test_a_lexer_loop(self):
        # the shape a lexer takes: walk the characters, classify each by its code
        v = run('''
    fn is_digit(c: Text) -> Bool = code(c) >= code("0") && code(c) <= code("9");
    export fn digits(t: Text) -> Int {
        var n = 0;
        for i in 0..len(t) {
            if is_digit(t[i]) { n = n + 1; }
        }
        return n;
    }
    export const d = digits("x = 12.5 mm");
''')
        self.assertEqual(plain(v["d"]), 3)

    def test_mistakes(self):
        self.assertIn("TEXT_INVALID", run_failure('export const n = code("AB");'))
        self.assertIn("TEXT_INVALID", run_failure("export const c = char(55296);"))  # a lone surrogate
        self.assertIn("INDEX_OUT_OF_RANGE", run_failure('export const c = "abc"[3];'))
        self.assertIn("TYPE_MISMATCH", codes('module t { export const n = code(65); }'))
        self.assertIn("ARGUMENT_COUNT", codes('module t { export const n = code("A", "B"); }'))
        self.assertIn("ARGUMENT_COUNT", codes('module t { export const n = code(c: "A"); }'))


class Pieces(unittest.TestCase):
    def test_slice_find_prefixes(self):
        v = run('''
    export const t = "import std.cad as cad;";
    export const word = slice(t, 7, 14);
    export const at = find(t, "as");
    export const again = find(t, "cad", 12);
    export const missing = find(t, "zzz");
    export const imp = starts_with(t, "import");
    export const semi = ends_with(t, ";");
    export const empty = slice(t, 3, 3);
''')
        self.assertEqual([plain(v[k]) for k in ("word", "at", "again", "missing", "imp", "semi", "empty")],
                         ["std.cad", (True, 15), (True, 18), (False, None), True, True, ""])

    def test_split_join_trim(self):
        v = run('''
    export const parts = split("a, b,c", ",");
    export const trimmed = [trim(parts[0]), trim(parts[1]), trim(parts[2])];
    export const joined = join(trimmed, " | ");
    const nothing: Array<Text> = [];
    export const none_ = join(nothing, "-");
    export const spaced = trim("  \\t x y \\n");
''')
        self.assertEqual(plain(v["parts"]), ["a", " b", "c"])
        self.assertEqual(plain(v["joined"]), "a | b | c")
        self.assertEqual(plain(v["none_"]), "")
        self.assertEqual(plain(v["spaced"]), "x y")

    def test_mistakes(self):
        self.assertIn("INDEX_OUT_OF_RANGE", run_failure('export const s = slice("abc", 2, 1);'))
        self.assertIn("INDEX_OUT_OF_RANGE", run_failure('export const s = slice("abc", 0, 4);'))
        self.assertIn("TEXT_INVALID", run_failure('export const s = split("abc", "");'))
        self.assertIn("TYPE_MISMATCH", codes('module t { export const s = join(["a"], 1); }'))
        self.assertIn("TYPE_MISMATCH", codes('module t { export const s = join([1, 2], ","); }'))


class Numbers(unittest.TestCase):
    def test_parse(self):
        v = run('''
    export const a = parse_int("-42");
    export const b = parse_int("4.2");
    export const c = parse_int("99999999999999999999");
    export const d = parse_number("2.5e-3");
    export const e = parse_number(".5");
    export const f = parse_number("1e999");
    export const g = parse_number("12 mm");
''')
        self.assertEqual([plain(v[k]) for k in "abcdefg"],
                         [(True, -42), (False, None), (False, None), (True, 0.0025), (True, 0.5), (False, None),
                          (False, None)])

    def test_exact_text_reads_back_the_same_number(self):
        v = run('''
    export const third = 1.0 / 3.0;
    export const written = text(third, exact: true);
    export const back = parse_number(written);
    export const n = text(12, exact: true);
    export const tiny = text(1e-300, exact: true);
''')
        self.assertEqual(plain(v["written"]), repr(1.0 / 3.0))
        self.assertEqual(plain(v["back"]), (True, 1.0 / 3.0))
        self.assertEqual(plain(v["n"]), "12")
        self.assertEqual(plain(v["tiny"]), "1e-300")
        self.assertIn("TYPE_MISMATCH", codes("module t { export const s = text(3 mm, exact: true); }"))
        self.assertIn("ARGUMENT_COUNT", codes("module t { export const s = text(3, exact: false); }"))


class HostOnly(unittest.TestCase):
    def test_left_out_of_device_code(self):
        from daponte import ir

        r = check_text('module t { export fn n(i: Int) -> Int = code(char(i)); '
                       'export fn twice(i: Int) -> Int = i * 2; }')
        assert r.ok, [d.render() for d in r.diags.items]
        prog = ir.lower(r.checker, r.checker.symbols)
        self.assertIn("twice", prog.functions)
        self.assertIn("only on the host", prog.skipped["n"][0])

    def test_a_users_own_function_of_the_same_name_wins(self):
        v = run('''
    fn split(x: Int) -> Int = x + 1;
    export const s = split(1);
''')
        self.assertEqual(plain(v["s"]), 2)


if __name__ == "__main__":
    unittest.main()
