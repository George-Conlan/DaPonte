"""Bug-detection benchmark: Da Ponte, plain Python and Python with pint on the same mistakes.

Each fixture in bugs/ is a realistic engineering mistake, written four ways:
  NN_name.dp         the mistake in Da Ponte; its header says what Da Ponte does about it:
                       // expect: CODE      it reports that diagnostic
                       // expect: correct   the mistake cannot happen: with the units written down the answer is
                                            right, and the exported `ok` constant must be true ("prevented")
                       // expect: missed    it says nothing and the answer is wrong; `// why:` gives the reason
  NN_name.fixed.dp   the mistake corrected: Da Ponte must accept it without a word (anything it says here is a
                     false alarm and counts against it)
  NN_name.py         the same mistake in plain Python, units in comments
  NN_name.pint.py    the same mistake in Python with the pint units library, written carefully
                     (quantities with units, @ureg.check on functions where Da Ponte has types)
Each Python file prints WRONG when it gives a wrong answer without complaint. A `// source:` line names the report
of an accident that happened.

field/ holds mistakes reported and fixed in public projects, in the same form; field/RULE.txt says which go in.

Run from the repository root:

    python benchmarks/run_bug_benchmark.py            # prints the tables
    python benchmarks/run_bug_benchmark.py --write    # also writes benchmarks/RESULTS.md

The exit code is 1 if a fixture does not do what its header says, or a corrected twin raises a false alarm. A miss
the header owns up to is not a failure of the run; it is counted as a miss in the results.

bugs/ is a constructed benchmark. It shows which kinds of mistake each approach catches. It does not measure how
often these mistakes happen in real projects.
"""

from __future__ import annotations

import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from daponte.driver import check_file, evaluate  # noqa: E402
from daponte.evaluator import EnumVal  # noqa: E402,F401

BUGS = Path(__file__).resolve().parent / "bugs"
FIELD = Path(__file__).resolve().parent / "field"   # bugs fixed in real open-source robotics projects


def header(path: Path, key: str, default: str | None = None) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"// {key}:"):
            return line.split(":", 1)[1].strip()
    if default is not None:
        return default
    raise ValueError(f"{path.name}: missing '// {key}:' header")


def run_daponte(path: Path) -> tuple[str, str]:
    expect = header(path, "expect")
    result = check_file(path)
    ev = evaluate(result)
    found = result.diags.codes()
    if expect in ("correct", "missed"):
        ok = ev.ok and any(s.name == "ok" and v is True for s, v in ev.values)
        if ok:
            return "prevented", "correct result (units converted)"
        if found:
            return "caught", ", ".join(found)
        return ("missed" if expect == "missed" else "FAILED"), header(path, "why", "wrong result, no diagnostic")
    if expect in found:
        return "caught", expect
    return "MISSED", ", ".join(found) or "no diagnostic"


def run_fixed(path: Path) -> str:
    """The corrected twin must pass with nothing said about it: 'clean', or 'FALSE ALARM' and the codes. A warning
    counts too, since a warning counts as a catch on the mistake itself; so does an `ok` that comes out false."""
    if not path.exists():
        return "n/a"
    result = check_file(path)
    ev = evaluate(result)
    codes = result.diags.codes() or ([] if ev.ok else ["evaluation failed"])
    if not codes and any(s.name == "ok" and v is not True for s, v in ev.values):
        codes = ["ok is false"]
    return "clean" if not codes else "FALSE ALARM " + ", ".join(codes)


def run_python(path: Path) -> tuple[str, str]:
    proc = subprocess.run([sys.executable, "-I", str(path)], capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        last = (proc.stderr.strip().splitlines() or ["error"])[-1]
        return "caught at run time", last.split(":")[0].split(".")[-1]
    if proc.stdout.startswith("WRONG"):
        return "silently wrong", proc.stdout.strip().split("\n")[0][:60]
    return "correct", proc.stdout.strip()[:60]


def have_pint() -> bool:
    try:
        import pint  # noqa: F401
        return True
    except ImportError:
        return False


def caught(s: str) -> bool:
    return s in ("caught", "prevented", "caught at run time", "correct")


# what each fixture of bugs/ is about, by number
AREAS = {
    "accidents that happened": [15, 16, 17, *range(19, 26)],
    "units, types and names": [1, 2, 4, 5, 8, 9, 10, 11, 18],
    "mechanics and motion": [3, 6, *range(26, 37)],
    "CAD": [37, 38, 39],
    "tolerances": [7, 40, 41],
    "machining, printing and cutting": range(42, 48),
    "electronics": [14, *range(48, 56)],
    "control and signals": range(56, 62),
    "heat, pressure and energy": [12, 62, 63, 64],
    "firmware": [65, 66, 67],
    "coordinate frames": [13, 68, 69, 70],
}
LEFT_OUT = [
    ("the fix changed no result: a rewrite, a comment, a log label or a parameter's description",
     "ArduPilot 8638, 19273, 23331, 30391, 33504, 35225; PX4 10071, 12328, 20372; INAV 4170; MAVROS 1742"),
    ("the mistake was in an integer's type or its bits", "ArduPilot 16453, 25109, 29688; PX4 19296; MAVROS 2316"),
    ("a new feature or a changed convention, not a mistake",
     "ArduPilot 19703, 21338, 32398; Marlin 2167; Betaflight 5765, 15355"),
    ("a parameter's value, a table or a simulator's setup", "ArduPilot 9700, 18363, 32428; PX4 27774, 28877"),
    ("another kind of mistake (logic, a wrong variable, a wrong letter)",
     "ArduPilot 24068; PX4 29832; Marlin 2180; Drake 25017"),
    ("it cannot be seen without the code around it", "PX4 27793"),
    ("the fix was itself taken back: the first sign was right", "PX4 27376, undone by 27392"),
    ("the same mistake as one already here, so it would count twice", "PX4 26067 (f69); MAVROS 2428 (f87)"),
]


def measure(folder: Path, pattern: str, pint_ok: bool) -> list[dict]:
    """What each checker does with every fixture in a folder. The Python files run three at a time."""
    files = [p for p in sorted(folder.glob(pattern)) if not p.name.endswith(".fixed.dp")]
    beside = lambda p, end: p.with_name(p.stem + end)  # noqa: E731
    with ThreadPoolExecutor(3) as pool:
        plain = [pool.submit(run_python, beside(p, ".py")) for p in files]
        pint = [pool.submit(run_python, beside(p, ".pint.py")) if pint_ok and beside(p, ".pint.py").exists() else None
                for p in files]
        rows = []
        for p, a, b in zip(files, plain, pint):
            status, detail = run_daponte(p)
            rows.append({"name": p.stem, "bug": header(p, "bug"), "source": header(p, "source", ""), "dp": status,
                         "detail": detail, "how": header(p, "how", ""), "twin": run_fixed(beside(p, ".fixed.dp")),
                         "py": a.result()[0], "pint": b.result()[0] if b else "not run"})
    return rows


def score(rows: list[dict]) -> dict:
    n = len(rows)
    late = sum(r["pint"] == "caught at run time" for r in rows)
    twins = [r["twin"] for r in rows if r["twin"] != "n/a"]
    return {"n": n, "dp": sum(caught(r["dp"]) for r in rows), "caught": sum(r["dp"] == "caught" for r in rows),
            "prevented": sum(r["dp"] == "prevented" for r in rows), "pint": sum(caught(r["pint"]) for r in rows),
            "late": late, "pint_wrong": sum(r["pint"] == "silently wrong" for r in rows),
            "py": sum(caught(r["py"]) for r in rows), "py_wrong": sum(r["py"] == "silently wrong" for r in rows),
            "twins": len(twins), "alarms": sum(t != "clean" for t in twins)}


def verdict(r: dict) -> str:
    if r["dp"] == "prevented":
        return "prevented"
    if r["dp"] == "caught":
        return f"caught (`{r['detail']}`)" + (f"; {r['how']}" if r["how"] else "")
    return f"**missed**: {r['detail']}"


def table(rows: list[dict], link: bool) -> list[str]:
    out = ["| Fixture | Mistake | Da Ponte | Corrected | Python | Python + pint |", "|---|---|---|---|---|---|"]
    for r in rows:
        name = f"[`{r['name']}`]({r['source']})" if link else f"`{r['name']}`"
        bug = r["bug"] + (f" *(source: {r['source']})*" if r["source"] and not link else "")
        twin = "" if r["twin"] == "n/a" else r["twin"]
        out.append(f"| {name} | {bug} | {verdict(r)} | {twin} | {r['py']} | {r['pint']} |")
    return out


def bugs_section(rows: list[dict]) -> list[str]:
    s = score(rows)
    out = [
        "## Written fixtures", "",
        f"**Da Ponte caught or prevented {s['dp']} of {s['n']} before the program ran, and missed {s['n'] - s['dp']}. "
        f"It raised {s['alarms']} false alarms on the {s['twins']} corrected versions. Python with the pint units "
        f"library caught or prevented {s['pint']} of {s['n']} ({s['late']} of them only when the faulty line ran) and "
        f"was silently wrong in {s['pint_wrong']}. Plain Python caught or got right {s['py']} of {s['n']} and was "
        f"silently wrong in {s['py_wrong']}.**", "",
        f"Caught means a diagnostic ({s['caught']}). Prevented means the mistake cannot happen once the units are "
        f"written down, so the answer is right ({s['prevented']}).", "",
        "Fixtures 01-14 were written first. 18 was found by the mutation benchmark ([MUTATION.md](MUTATION.md)) in Da "
        "Ponte itself, and fixed. 19-70 were added on 2026-12-27. The list of mistakes was drawn up before any of them "
        "was run, and every one that Da Ponte misses was kept. Many of 31-69 were found by going through the checks "
        "Da Ponte has, so it was likely to catch those. Two did not go as we expected. 34 was meant to be caught, "
        "and is missed. 31 is caught, but with a vaguer message than we expected.", "",
        "| Area | Mistakes | Da Ponte | Python + pint | Python |", "|---|---|---|---|---|"]
    for area, numbers in AREAS.items():
        g = score([r for r in rows if int(r["name"][:2]) in numbers])
        out.append(f"| {area} | {g['n']} | {g['dp']} | {g['pint']} | {g['py']} |")
    out += [
        "", "How each is run: the Da Ponte file is checked and evaluated (`daponte eval`), and a diagnostic with the "
        "expected code counts as caught. The corrected version (`.fixed.dp`) must then pass without a word, warnings "
        "included, so a checker that flagged everything would score badly. The Python files are run. They count as "
        "caught if they stop with an error, and as silently wrong if they print a wrong answer. The pint versions are "
        "written as a careful engineer would: every quantity carries its unit, and functions take `@ureg.check` where "
        "the Da Ponte version has typed parameters.", "",
        "**Limits.** The people who wrote these fixtures also wrote Da Ponte, and they know what it catches. So the score "
        "is not a rate to expect in real work. Look at which kinds are caught and which are missed. For the rules "
        "that are not about units (wiring, CAD, machining, channels), the Python files show what Python gives with no "
        "extra library. A project could write such a check by hand; the point is that somebody has to. Mistakes that "
        "share units (03 torque and energy, 06 rev/s and rad/s) are where Da Ponte and pint differ most as units "
        "checkers. Pint gets a bare number added to an angle (10) right, and Da Ponte refuses it.", "",
        "The accidents (15-17 and 19-25) show that these mistakes matter. They do not show that Da Ponte would have "
        "stopped them. Several were made in a drawing, in the wiring or on a keypad, where no program looked. We left "
        "out some well-known stories because we could not find the official report: the Laufenburg bridge, Varig 254 "
        "and the Space Mountain axle at Tokyo Disneyland. Ariane 501 was left out because Da Ponte has no 16-bit "
        "integer to write its overflow with.", ""]
    return out + table(rows, link=False)


def field_section(rows: list[dict]) -> list[str]:
    s = score(rows)
    old, new = score(rows[:15]), score(rows[15:])
    repos = Counter("/".join(r["source"].split("/")[3:5]) for r in rows if "github.com" in r["source"])
    where = ", ".join(f"{k} {v}" for k, v in repos.most_common())
    out = [
        "", "## Bugs from real projects", "",
        f"**Da Ponte caught or prevented {s['dp']} of {s['n']}; Python with pint {s['pint']}; plain Python {s['py']}.** "
        f"{s['alarms']} false alarms on the {s['twins']} corrected versions. Caught with a diagnostic: {s['caught']}. "
        f"Prevented, because the unit is written and no factor is typed by hand: {s['prevented']}. Missed: "
        f"{s['n'] - s['dp']}, each with its reason in the table.", "",
        "These are unit, sign, frame, angle and time mistakes that were reported and fixed in public projects. Each is "
        "written as a fixture without changing the mistake to suit Da Ponte, and the link is the report or the fix. "
        "[field/RULE.txt](field/RULE.txt) says which bugs go in. It was written before any fixture from f16 on was "
        "written or tested, and a miss stays in.", "",
        f"The rate fell as the set grew: {old['dp']} of {old['n']} on f01-f15, and {new['dp']} of {new['n']} on "
        f"f16-f{s['n']}. The second figure is the fairer one. The first fifteen were chosen without a written rule, and "
        f"parts of Da Ponte were added because of them.", "",
        "**What is missed.** Most of the misses are signs. A sign is checked only when each value is declared with the "
        "direction it is measured along (`Length<up>`, `LinearSpeed<down>`), and an angle, an angular velocity or a "
        "plain number has no direction to declare. The rest are values with the right unit and the wrong meaning: a "
        "scale from a datasheet, one height reference in place of another, two arguments of the same type swapped.", "",
        f"Where they come from: {where}.", "",
        "f10-f15 are every bug of the published ROBUST dataset of ROS bugs that a checker could catch from the program "
        "alone. [ROBUST.md](ROBUST.md) lists all 35 of its physics and geometry bugs and why the other 29 are out of "
        "reach.", "",
        "Read and left out, with the reason:", ""]
    out += [f"- {why}: {which}." for why, which in LEFT_OUT]
    return out + [""] + table(rows, link=True)


def main() -> int:
    pint_ok = have_pint()
    bugs = measure(BUGS, "[0-9][0-9]_*.dp", pint_ok)
    field = measure(FIELD, "f[0-9][0-9]_*.dp", pint_ok)
    lines = ["# Bug benchmark results", "",
             "Generated by `python benchmarks/run_bug_benchmark.py --write`.", ""]
    text = "\n".join(lines + bugs_section(bugs) + field_section(field)) + "\n"
    print(text)
    if "--write" in sys.argv:
        (Path(__file__).resolve().parent / "RESULTS.md").write_text(text, encoding="utf-8", newline="\n")
    broken = [r for r in bugs + field if r["dp"] not in ("caught", "prevented", "missed") or r["twin"][:5] == "FALSE"]
    for r in broken:
        print(f"NOT AS ITS HEADER SAYS: {r['name']}: {r['dp']} {r['detail']}; corrected: {r['twin']}", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
