"""std.mill3d's per-station kernel compiled into the native compiler (roadmap item 188h, compiler/src/millk.dp).

The evaluator written in Da Ponte runs these functions compiled, in place of interpreting std.mill3d's own; the Python
evaluator interprets std.mill3d. Both give the same G-code to the byte only while the compiled functions are
std.mill3d's, letter for letter: checked here, each function by its whole text, and the check shown catching a
change in either copy. (That the two compilers then write the same G-code is checked by
tests/test_eval_in_daponte.py's build of tests/fixtures/eval_std/mill3d.dp.)
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MILL3D = ROOT / "src" / "daponte" / "stdlib" / "mill3d.dp"
KERNEL = ROOT / "compiler" / "src" / "millk.dp"
EVAL = ROOT / "compiler" / "src" / "eval.dp"

# the boundary's own helpers in millk.dp (not std.mill3d's)
BOUNDARY = {"is_kernel", "arg", "num", "whole", "nums", "vec", "vecs", "vecs3", "field", "fnum", "cloud_of", "plan_of", "tool_of",
            "n1", "s1", "s2", "s3", "call", "on_cloud"}


def functions(text: str) -> dict:
    """Each function of a module (declared at the module's own level) by name: its whole text, from `fn` to the
    `}` that closes its block, or to the `;` that ends its expression."""
    lines = text.split("\n")
    out = {}
    i = 0
    while i < len(lines):
        m = re.match(r"    (?:export )?fn ([A-Za-z0-9_]+)\(", lines[i])
        if not m:
            i += 1
            continue
        j = i
        if lines[i].rstrip().endswith("{"):
            while lines[j] != "    }":
                j += 1
        else:
            while not lines[j].rstrip().endswith(";"):
                j += 1
        out[m.group(1)] = "\n".join(lines[i:j + 1])
        i = j + 1
    return out


def differing(mill3d: str, kernel: str) -> list:
    """The kernel's functions whose text is not std.mill3d's (or that std.mill3d does not have)."""
    ours, theirs = functions(mill3d), functions(kernel)
    return sorted(n for n, t in theirs.items() if n not in BOUNDARY and ours.get(n) != t)


def run_here(kernel: str) -> list:
    """The names in millk.dp's `kernel` table: the functions the evaluator runs compiled."""
    table = re.search(r"const kernel: Map<Text, Bool> = \[(.*?)\];", kernel, re.S).group(1)
    return re.findall(r'"([a-z_0-9]+)": true', table)


class Mill3dKernel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mill3d = MILL3D.read_text(encoding="utf-8")
        cls.kernel = KERNEL.read_text(encoding="utf-8")

    def test_the_compiled_functions_are_std_mill3ds_own_text(self):
        self.assertEqual(differing(self.mill3d, self.kernel), [])
        compiled = set(functions(self.kernel)) - BOUNDARY
        # the whole per-station kernel, and what it calls
        for name in ("station_axis", "axis_for", "point_why", "shank_why", "shank_depth", "ball_at", "gap_within", "gap", "chord_fill"):
            self.assertIn(name, compiled)
        self.assertGreaterEqual(len(compiled), 20)

    def test_each_function_run_compiled_is_one_of_them_and_is_called_by_its_parameters(self):
        names = run_here(self.kernel)
        compiled = functions(self.kernel)
        self.assertGreaterEqual(len(names), 15)
        for name in names:
            self.assertIn(name, compiled)
            self.assertNotIn(name, BOUNDARY)
            # the boundary hands it its arguments, each read by its parameter's name in std.mill3d
            boundary = self.kernel.split("// ---------------------------------------------------------------- the boundary")[1]
            calls = [line for line in boundary.split("\n") if re.search(r"\b" + name + r"\((c|vec|vecs|vecs3|plan_of)\b", line)]
            self.assertEqual(len(calls), 1, name)
            call = calls[0]
            params = re.findall(r"(\w+): ", compiled[name].split("->")[0].split("(", 1)[1])
            for p in params:
                if p in ("c",):
                    continue  # the surface, matched before
                self.assertIn(f'"{p}")', call, (name, p))

    def test_the_evaluator_runs_them_in_place_of_the_interpreted_ones(self):
        text = EVAL.read_text(encoding="utf-8")
        self.assertIn("import self.millk as millk;", text)
        self.assertIn("millk.is_kernel(q) && !debugging(ev)", text)

    def test_a_changed_function_in_either_copy_is_caught(self):
        # planted: an operation changed in std.mill3d, then in the compiled copy, then a comment
        for planted in (self.mill3d.replace("s > off / 50.0", "s > off / 40.0"),
                        self.mill3d.replace("worst = [r - g[0], g[2], g[3], g[4]]", "worst = [r - g[0], g[2], g[3], g[3]]")):
            self.assertNotEqual(planted, self.mill3d)
            self.assertNotEqual(differing(planted, self.kernel), [])
        planted = self.kernel.replace("const l = lean * w * (3.0 - 2.0 * w) * w;", "const l = lean * w * (3.0 - 2.0 * w);")
        self.assertNotEqual(planted, self.kernel)
        self.assertEqual(differing(self.mill3d, planted), ["axis_for"])
        planted = self.kernel.replace("// ctr is off from a point", "// ctr is off a point")
        self.assertEqual(differing(self.mill3d, planted), ["ball_at"])


if __name__ == "__main__":
    unittest.main()
