"""Record update (found writing the checker in Da Ponte, item 178g): `R(r, field: v)` is r with those fields changed, the
rest as they were. The state of a program that keeps state in a record is passed from step to step this way,
without writing every field out."""

import unittest

from helpers import check_text, codes, evaluate


def run(body: str) -> dict:
    r = check_text("module t {\n" + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags.items]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


BODY = '''
    export record State { count: Int; names: Array<Text>; last: Text; reach: Length; }
    export const start = State(count: 0, names: [], last: "", reach: 1 m);
    fn add(s: State, name: Text) -> State = State(s, count: s.count + 1, names: s.names + [name], last: name);
    export const after = add(add(start, "a"), "b");
    export const moved = State(after, reach: 2.5 m);
'''


class RecordUpdate(unittest.TestCase):
    def test_the_fields_not_given_are_kept(self):
        v = run(BODY)
        a, m = v["after"].fields, v["moved"].fields
        self.assertEqual((a["count"].n, [x for x in a["names"]], a["last"], a["reach"].n), (2, ["a", "b"], "b", 1.0))
        self.assertEqual((m["count"].n, m["last"], m["reach"].n), (2, "b", 2.5))
        self.assertEqual(v["start"].fields["count"].n, 0)  # the original is unchanged

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes('''module t {
    record A { x: Int; } record B { x: Int; }
    const a = A(x: 1);
    const b = B(a, x: 2);
}'''))
        self.assertIn("ARGUMENT_UNKNOWN", codes("module t { record A { x: Int; } const a = A(x: 1); const b = A(a, y: 2); }"))
        self.assertIn("ARGUMENT_UNNAMED", codes("module t { record A { x: Int; } const b = A(1); }"))
        self.assertIn("TYPE_UNIT_MISMATCH", codes("module t { record A { x: Length; } const a = A(x: 1 m); "
                                                   "const b = A(a, x: 2 s); }"))

    def test_native(self):
        import shutil
        if shutil.which("g++") is None:
            self.skipTest("needs g++")
        from test_host_cpp import both

        src = "module p {\n    import std.io as io;\n" + BODY + '''
    export fn main(args: Array<Text>) -> Int {
        const s = State(moved, last: "z");
        io.print(text(s.count) + " " + join(s.names, ",") + " " + s.last + " " + text(s.reach / 1 m));
        return 0;
    }
}'''
        py, native = both(src)
        self.assertEqual(native, py)
        self.assertEqual(py[1], "2 a,b z 2.5\n")


if __name__ == "__main__":
    unittest.main()
