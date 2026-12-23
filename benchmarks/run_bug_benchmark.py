"""Bug-detection benchmark: Da Ponte vs. plain Python.

Each fixture in bugs/ is a realistic engineering mistake, written four ways:
  NN_name.dp        the mistake in Da Ponte; header says `// expect: CODE` (Da Ponte should report
                     that diagnostic) or `// expect: correct` (Da Ponte's units make the mistake
                     harmless, and the exported `ok` constant must be true)
  NN_name.fixed.dp  the mistake corrected: Da Ponte must accept it with no error (a false alarm
                     here would count against Da Ponte)
  NN_name.py         the same mistake in plain Python, units in comments
  NN_name.pint.py    the same mistake in Python with the pint units library, written carefully
                     (quantities with units, @ureg.check on functions where Da Ponte has types)
Each Python file prints WRONG when it gives a wrong answer without complaint.
Fixtures 15-17 are accidents that happened; their `// source:` line names the report.

Run from the repository root:

    python benchmarks/run_bug_benchmark.py            # prints a table
    python benchmarks/run_bug_benchmark.py --write    # also writes benchmarks/RESULTS.md

This is a constructed benchmark. It shows which classes of mistakes each approach
catches. It does not measure how often these mistakes happen in real projects.
"""

from __future__ import annotations

import subprocess
import sys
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
    """The corrected twin must pass with no error: 'clean', or 'FALSE ALARM' and the codes."""
    if not path.exists():
        return "n/a"
    result = check_file(path)
    ev = evaluate(result)
    errors = [d.code for d in result.diags if getattr(getattr(d, "severity", None), "value", "error") == "error"]
    return "clean" if ev.ok and not errors else "FALSE ALARM " + ", ".join(errors or ["evaluation failed"])


def run_python(path: Path) -> tuple[str, str]:
    proc = subprocess.run([sys.executable, "-I", str(path)], capture_output=True, text=True, timeout=60)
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


def field_section(pint_ok: bool) -> list[str]:
    rows = []
    twins = []
    for vey in sorted(FIELD.glob("f[0-9][0-9]_*.dp")):
        if vey.name.endswith(".fixed.dp"):
            continue
        base = vey.with_suffix("")
        fixed = base.with_name(base.name + ".fixed.dp")
        if fixed.exists():
            twins.append(run_fixed(fixed))
        vs, vd = run_daponte(vey)
        ps = run_python(base.with_suffix(".py"))[0]
        q = base.with_name(base.name + ".pint.py")
        qs = run_python(q)[0] if (pint_ok and q.exists()) else "not run"
        rows.append((vey.stem, header(vey, "bug"), header(vey, "source"), vs, vd, ps, qs))
    n = len(rows)
    v = sum(caught(r[3]) for r in rows)
    q = sum(caught(r[6]) for r in rows)
    p = sum(caught(r[5]) for r in rows)
    out = [
        "",
        "## Bugs from real projects",
        "",
        f"Unit, sign, frame and time mistakes that were reported and fixed in open-source flight-control and robot code, each "
        f"rewritten as a fixture without changing the mistake to suit Da Ponte (the link is the original report or fix). f10-f15 "
        f"are every bug of the published ROBUST dataset of ROS bugs that a checker could catch from the program alone; "
        f"[ROBUST.md](ROBUST.md) lists all 35 of its physics and geometry bugs and why the other 29 are out of reach. "
        f"**Da Ponte caught or prevented {v}/{n}; Python with pint {q}/{n}; plain Python {p}/{n}.** "
        f"{sum(x != 'clean' for x in twins)} false alarms on the {len(twins)} corrected versions. The misses are kept, "
        f"with the reason: a checker cannot know a datasheet the author misread. A sign convention is checked once "
        f"each value is declared the way its source measures it (`Length<up>`, `LinearSpeed<down>`, item 192a).",
        "",
        "| Fixture | Mistake | Da Ponte | Python | Python + pint |",
        "|---|---|---|---|---|",
    ]
    for name, bug, src, vs, vd, ps, qs in rows:
        out.append(f"| [`{name}`]({src}) | {bug} | {vs}{'' if vs == 'prevented' else f' ({vd})'} | {ps} | {qs} |")
    return out


def main() -> int:
    pint_ok = have_pint()
    rows = []
    for vey in sorted(BUGS.glob("[0-9][0-9]_*.dp")):
        if vey.name.endswith(".fixed.dp"):
            continue
        base = vey.with_suffix("")
        v_status, v_detail = run_daponte(vey)
        fixed = run_fixed(base.with_name(base.name + ".fixed.dp"))
        p_status, _ = run_python(base.with_suffix(".py"))
        q = base.with_name(base.name + ".pint.py")
        q_status = run_python(q)[0] if (pint_ok and q.exists()) else "not run"
        rows.append((vey.stem, header(vey, "bug"), v_status, v_detail, fixed, p_status, q_status, header(vey, "source", "")))

    n = len(rows)
    v_ok = sum(caught(r[2]) for r in rows)
    alarms = sum(r[4].startswith("FALSE") for r in rows)
    twins = sum(r[4] != "n/a" for r in rows)
    p_ok = sum(caught(r[5]) for r in rows)
    p_silent = sum(r[5] == "silently wrong" for r in rows)
    q_ok = sum(caught(r[6]) for r in rows)
    q_silent = sum(r[6] == "silently wrong" for r in rows)
    q_late = sum(r[6] == "caught at run time" for r in rows)

    lines = [
        "# Bug benchmark results",
        "",
        "Generated by `python benchmarks/run_bug_benchmark.py --write`. Fixtures 01-14 are constructed, 18 was found "
        "by the mutation benchmark (MUTATION.md) in Da Ponte itself and fixed, and 15-17 are "
        "accidents that happened, each with its source.",
        "",
        f"**Da Ponte caught or prevented {v_ok}/{n}, before the program ran, with {alarms} false alarms on the {twins} "
        f"corrected versions. Python with the pint units library caught or prevented {q_ok}/{n} "
        f"({q_late} of them only when the faulty line ran) and was silently wrong in {q_silent}/{n}. Plain Python "
        f"caught {p_ok}/{n} and was silently wrong in {p_silent}/{n}.**",
        "",
        "How each is run: the Da Ponte file is checked and evaluated (`daponte eval`); a diagnostic with the expected code "
        "counts as caught. Each corrected twin (`.fixed.dp`) must then pass with no error, so a checker that flagged "
        "everything would score badly. The Python files are run, and count as caught if they stop with an error, or "
        "as silently wrong if they print a wrong answer. The pint versions are written as a careful engineer would: "
        "every quantity carries its unit, and functions take `@ureg.check` where the Da Ponte version has typed "
        "parameters.",
        "",
        "**Limits.** The fixtures were written by the Da Ponte authors, who know what Da Ponte catches; the accidents "
        "(15-17) show the class of mistake matters in practice, and both units systems prevent them once the units "
        "are written down. A `.py` file with no check (14: electrical rules; 13: coordinate frames) shows what "
        "Python offers with no extra library, not the best a Python project could do. Kind mismatches that share "
        "units (03 torque and energy, 06 rev/s and rad/s) and tolerances (07) are where Da Ponte and pint differ most; "
        "pint handles a bare number added to an angle (10) correctly, which Da Ponte refuses. The mutation benchmark "
        "(MUTATION.md) measures detection on mistakes nobody chose.",
        "",
        "| Fixture | Mistake | Da Ponte | Corrected | Python | Python + pint |",
        "|---|---|---|---|---|---|",
    ]
    for name, bug, vs, vd, fx, ps, qs, src in rows:
        mistake = bug + (f" *(source: {src})*" if src else "")
        lines.append(f"| `{name}` | {mistake} | {vs} (`{vd}`) | {fx} | {ps} | {qs} |")
    lines += field_section(pint_ok)
    text = "\n".join(lines) + "\n"
    print(text)
    if "--write" in sys.argv:
        (Path(__file__).resolve().parent / "RESULTS.md").write_text(text, encoding="utf-8", newline="\n")
    return 0 if v_ok == n and alarms == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
