"""One command for everything that must pass before a commit.

    python tests/run_all.py            # in parallel, one job per test file and per example
    python tests/run_all.py --jobs 1   # one at a time
    python tests/run_all.py -k fea     # only the jobs whose name contains "fea"

Runs the unit tests, the bug benchmark, the conformance index, and checks every example
(examples/mistakes.vey must fail; everything else, including projects/*, must check and evaluate cleanly).
An example that uses @cad or @sim is skipped, and says so, when CadQuery or MuJoCo is not installed.

Each test file runs in its own process, so the jobs share nothing but the disk; they run longest first (the
times of the last run are kept in .test_times.json), on half the machine's cores by default. Test files that
cannot share the machine with others (ones that time themselves) are listed in SERIAL and run alone at the end.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
ENV = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
EXPECTED_TO_FAIL = {"mistakes.vey"}
TIMES = ROOT / ".test_times.json"
SERIAL: set[str] = set()  # test files (by name) that must not run beside others


class Job:
    def __init__(self, label: str, cmd: list[str], cwd: Path = ROOT, ok_codes=(0,), serial: bool = False):
        self.label, self.cmd, self.cwd, self.ok_codes, self.serial = label, cmd, cwd, ok_codes, serial
        self.ok = False
        self.output = ""
        self.seconds = 0.0

    def run(self) -> "Job":
        t = time.time()
        proc = subprocess.run(self.cmd, cwd=self.cwd, env=ENV, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        self.seconds = time.time() - t
        self.ok = proc.returncode in self.ok_codes
        self.output = (proc.stdout or "") + (proc.stderr or "")
        return self


def missing_backends(example: Path) -> list[str]:
    """Optional backends this example (or a file in its package) needs that are not installed."""
    import re

    from veyra.annotations import NEEDS_BACKEND, is_supported

    files = [example] if example.parent.name == "examples" else sorted(example.parent.glob("*.vey"))
    text = "\n".join(f.read_text(encoding="utf-8") for f in files)
    used = set(re.findall(r"@(\w+)", text))
    missing = sorted(name for name in NEEDS_BACKEND if name in used and not is_supported(name))
    # analysis libraries backed by external solvers (Gmsh + CalculiX, OpenFOAM)
    for lib, module in (("std.fea", "std_fea"), ("std.cfd", "std_cfd")):
        if re.search(r"import\s+" + re.escape(lib) + r"\b", text):
            ok, _ = __import__("veyra." + module, fromlist=["available"]).available()
            if not ok:
                missing.append(lib)
    if re.search(r"import\s+std\.chip\b", text):  # the chip flow (std.chip, written in Veyra) and its Linux tools
        from veyra.std_tool import found

        if not all(found(t, True) for t in ("yosys", "iverilog", "vvp", "sta", "verilator")):
            missing.append("std.chip")
    return missing


SPLIT_OVER_S = 120.0  # a test file that took longer than this last time runs as several jobs


def pieces(f: Path) -> list[str]:
    """A long test file's parts, as unittest names: each test method, or each class when classes set up shared
    state (setUpClass / setUpModule), so that work is not repeated."""
    import ast

    tree = ast.parse(f.read_text(encoding="utf-8"))
    shared_module = any(isinstance(n, ast.FunctionDef) and n.name == "setUpModule" for n in tree.body)
    out = []
    for c in tree.body:
        if not isinstance(c, ast.ClassDef):
            continue
        methods = [m.name for m in c.body if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]
        if not methods:
            continue
        if shared_module or any(isinstance(m, ast.FunctionDef) and m.name == "setUpClass" for m in c.body):
            out.append(f"{f.stem}.{c.name}")
        else:
            out += [f"{f.stem}.{c.name}.{m}" for m in methods]
    return out if shared_module is False else [f.stem]


def jobs(py: str, times: dict) -> tuple[list[Job], list[Path]]:
    out = []
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        label = f"tests/{f.name}"
        long = times.get(label, 0.0) > SPLIT_OVER_S or any(k.startswith(label + "::") for k in times)
        names = pieces(f) if long else [f.stem]
        for name in names:
            sub = label if name == f.stem else f"{label}::{name.split('.', 1)[1]}"
            out.append(Job(sub, [py, "-m", "unittest", "-q", name], cwd=ROOT / "tests", serial=f.name in SERIAL))
    out += [Job("bug benchmark", [py, "benchmarks/run_bug_benchmark.py"]),
            Job("conformance index", [py, "tools/conformance.py", "--missing"])]
    skipped = []
    examples = sorted((ROOT / "examples").glob("*.vey")) + sorted((ROOT / "examples").glob("*/src/*.vey"))
    # real projects built in Veyra (Phase 21): each is a package, evaluated through its entry file
    examples += [toml.parent / tomllib.loads(toml.read_text(encoding="utf-8"))["package"]["entry"]
                 for toml in sorted((ROOT / "projects").glob("*/veyra.toml"))]
    for ex in examples:
        rel = ex.relative_to(ROOT)
        missing = missing_backends(ex)
        if missing:
            print(f"skip {rel} (needs " + ", ".join(m if m.startswith("std.") else "@" + m for m in missing) + ")")
            skipped.append(rel)
        elif ex.name in EXPECTED_TO_FAIL:
            out.append(Job(f"{rel} (must report errors)", [py, "-m", "veyra", "check", str(rel)], ok_codes=(1,)))
        elif ex.parent.parent.parent.name == "projects" and (
                times.get(str(rel), 0.0) > SPLIT_OVER_S or any(k.startswith(f"{rel}::") for k in times)):
            # a large package: each source file's constants as its own job (tests/eval_part.py)
            part = str(ROOT / "tests" / "eval_part.py")
            for f in sorted(ex.parent.glob("*.vey")):
                out.append(Job(f"{rel}::{f.name}", [py, part, str(rel), str(f.relative_to(ROOT))]))
            out.append(Job(f"{rel}::rest", [py, part, str(rel), "--rest"]))
        else:
            out.append(Job(str(rel), [py, "-m", "veyra", "eval", str(rel)]))
    return out, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", "-j", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                    help="how many jobs at once (default: half the cores)")
    ap.add_argument("-k", dest="only", help="run only the jobs whose name contains this")
    args = ap.parse_args(argv)

    started = time.time()
    try:
        times = json.loads(TIMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        times = {}
    todo, skipped = jobs(sys.executable, times)
    if args.only:
        todo = [j for j in todo if args.only in j.label]
    todo.sort(key=lambda j: -times.get(j.label, 60.0))  # longest first; new jobs count as a minute
    together = [j for j in todo if not j.serial]
    alone = [j for j in todo if j.serial]

    lock = threading.Lock()
    done: list[Job] = []

    def report(j: Job) -> None:
        with lock:
            done.append(j)
            print(f"{'ok  ' if j.ok else 'FAIL'} {j.label}  ({j.seconds:.0f} s)", flush=True)
            if not j.ok:
                print(j.output[-3000:], flush=True)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for fut in as_completed([pool.submit(j.run) for j in together]):
            report(fut.result())
    for j in alone:
        report(j.run())

    times.update({j.label: round(j.seconds, 1) for j in done})
    try:
        TIMES.write_text(json.dumps(dict(sorted(times.items())), indent=1), encoding="utf-8")
    except OSError:
        pass
    failed = [j for j in done if not j.ok]
    slow = sorted(done, key=lambda j: -j.seconds)[:5]
    print("\nslowest: " + ", ".join(f"{j.label} {j.seconds:.0f} s" for j in slow))
    print(f"wall time {time.time() - started:.0f} s on {args.jobs} job(s)")
    if failed:
        print("failed: " + ", ".join(j.label for j in failed))
    print(f"\n{len(done) - len(failed)}/{len(done)} passed" + (f", {len(skipped)} skipped" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
