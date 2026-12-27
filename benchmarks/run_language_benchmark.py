"""The same missing and wrong units in other languages.

run_mutation_benchmark.py plants a missing unit, or a unit of the wrong dimension, at every quantity in the
examples. Here each of those mistakes is written the way it is in a language whose numbers carry no units: the
unit is in the parameter's name and in a comment beside the number, as careful code has it.

    set_length_mm(120)   // mm        right
    set_length_mm(120)   // kg        the wrong unit
    set_length_mm(120)                the unit left off

Every mistake is one call in a program, and the program goes through the language's own checker with its warnings
on, then it is run. A mistake counts as caught if the checker says anything about its line or the call fails.

The result is known before it runs: the compiler sees the number 120 each time. It is run all the same so that the
0 is a measurement, and each checker was first shown to report a text given where the number goes. A units library is another matter. Python with pint, C++ with mp-units or Boost.Units and F#
with its units of measure can catch these, in the code where every value and every parameter has been given a unit.

    python benchmarks/run_language_benchmark.py --mypy PYTHON_WITH_MYPY --tsc PATH_TO_TSC [--write]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import run_mutation_benchmark as mb  # noqa: E402

PART = 2000  # calls in one file


def planted() -> list[tuple[str, str, str]]:
    """(the number, the unit it should have, the unit written or "") for every missing or wrong unit."""
    out = []
    for path in sorted((ROOT / "examples").glob("*.dp")):
        text = path.read_text(encoding="utf-8")
        if mb.errors(path, text):
            continue
        for kind, _, _, old, new in mb.mutants(path, text):
            if kind in ("drop", "swap"):
                number = re.match(r"[0-9][0-9_]*(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", old).group(0)
                out.append((number.replace("_", ""), old[len(number):].strip(), new[len(number):].strip()))
    return out


def name(unit: str) -> str:
    return "set_" + (re.sub(r"[^A-Za-z0-9]+", "_", unit.replace("^", "").replace("/", "_per_")).strip("_") or "value")


def programs(rows: list, lang: str) -> list[tuple[str, dict[int, int]]]:
    """The files for one language, each with the mistake on each of its lines."""
    note = "#" if lang == "py" else "//"
    out = []
    for k in range(0, len(rows), PART):
        part = rows[k:k + PART]
        names = sorted({name(u) for _, u, _ in part})
        lines, at = [], {}
        if lang == "java":
            lines.append(f"public class Part{k // PART} {{")
        if lang == "cpp":
            lines.append("static double total = 0;")
        if lang == "py":
            lines += ["total = 0.0", ""]
        if lang == "ts":
            lines.append("let total = 0;")
        if lang == "java":
            lines.append("static double total = 0;")
        for n in names:
            lines.append({"py": f"def {n}(value: float) -> None:\n    global total\n    total += value\n",
                          "ts": f"function {n}(value: number): void {{ total += value; }}",
                          "java": f"static void {n}(double value) {{ total += value; }}",
                          "cpp": f"static void {n}(double value) {{ total += value; }}"}[lang])
        body = "\n".join(lines).split("\n")
        for i, (number, unit, wrote) in enumerate(part):
            if lang == "java" and i % 500 == 0:
                body += ["}"] * (i > 0) + [f"static void run{i // 500}() {{"]
            if lang == "cpp" and i == 0:
                body.append("int main() {")
            body.append(f"{name(unit)}({number});" .replace(";", "" if lang == "py" else ";") + (f"  {note} {wrote}" if wrote else ""))
            at[len(body)] = k + i
        if lang == "java":
            runs = " ".join(f"run{j}();" for j in range((len(part) + 499) // 500))
            body += ["}", f"public static void main(String[] a) {{ {runs} System.out.println({len(part)}); }}", "}"]
        elif lang == "cpp":
            body += [f"return total > 0 ? 0 : 1;", "}"]
        elif lang == "py":
            body.append(f"print({len(part)})")
        else:
            body.append(f"console.log({len(part)});")
        out.append(("\n".join(body) + "\n", at))
    return out


def said(output: str, at: dict[int, int]) -> set[int]:
    """The mistakes whose lines a checker's output names."""
    return {at[int(n)] for n in re.findall(r"[:(](\d+)[:,)]", output) if int(n) in at}


LANGUAGES = [("py", "Python, checked by mypy --strict"), ("ts", "TypeScript, tsc --strict"),
             ("java", "Java, javac -Xlint:all"), ("cpp", "C++, g++ -Wall -Wextra -Wconversion")]


def one(rows: list, args, lang: str, label: str) -> tuple[str, int]:
    caught: set[int] = set()
    with tempfile.TemporaryDirectory() as t:
        for i, (text, at) in enumerate(programs(rows, lang)):
            f = Path(t) / f"{'Part' if lang == 'java' else 'part'}{i}.{lang}"
            f.write_text(text, encoding="utf-8")
            exe = str(f.with_suffix(".exe"))
            check = {"py": [args.mypy, "-m", "mypy", "--strict", str(f)],
                     "ts": ["node", args.tsc, "--strict", "--target", "es2022", "--moduleDetection", "force", str(f)],
                     "java": ["javac", "-Xlint:all", str(f)],
                     "cpp": ["g++", "-Wall", "-Wextra", "-Wconversion", "-o", exe, str(f)]}[lang]
            r = subprocess.run(check, capture_output=True, text=True, cwd=t)
            caught |= said(r.stdout + r.stderr, at)
            if r.returncode and not said(r.stdout + r.stderr, at):
                raise SystemExit(f"{label}: the program itself is wrong\n{(r.stdout + r.stderr)[:800]}")
            go = {"py": [sys.executable, str(f)], "ts": ["node", str(f.with_suffix(".js"))],
                  "java": ["java", "-cp", t, f.stem], "cpp": [exe]}[lang]
            r = subprocess.run(go, capture_output=True, text=True, cwd=t)
            if r.returncode:
                raise SystemExit(f"{label}: stopped while running\n{r.stderr[:800]}")
    print(f"{label}: {len(caught)} of {len(rows)}", flush=True)
    return label, len(caught)


def measure(rows: list, args) -> list[tuple[str, int]]:
    with ThreadPoolExecutor(len(LANGUAGES)) as pool:
        return list(pool.map(lambda x: one(rows, args, *x), LANGUAGES))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--mypy", default=sys.executable)
    p.add_argument("--tsc", required=True)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    rows = planted()
    results = measure(rows, args)
    if args.write:
        table = "\n".join(f"| {label} | {n:,} of {len(rows):,} |" for label, n in results)
        doc = __doc__.split("    python benchmarks")[0].split("\n\n", 1)[1].rstrip()
        (ROOT / "benchmarks" / "LANGUAGES.md").write_text(
            "# Missing and wrong units in other languages\n\nGenerated by `python benchmarks/run_language_benchmark.py "
            "--write`.\n\n" + doc + f"\n\n| Language and checker | Caught |\n|---|---|\n{table}\n\nDa Ponte's result on "
            "the same mistakes is in [MUTATION.md](MUTATION.md).\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
