"""One command for everything that must pass before a commit.

    python tests/run_all.py            # in parallel, one job per test file and per example
    python tests/run_all.py --jobs 1   # one at a time
    python tests/run_all.py -k fea     # only the jobs whose name contains "fea"
    python tests/run_all.py --shard 2/4  # the second of four equal shares (CI runs each on its own machine)

Runs the unit tests, the bug benchmark, the conformance index, and checks every example
(examples/mistakes.dp must fail; everything else, including projects/*, must check and evaluate cleanly).
An example that uses @cad or @sim, or a library that runs an outside tool (std.fea, std.cfd, std.chip,
std.schematic), is skipped, and says so, when that is not installed (tests/needs_tools.py); a test that needs one
is skipped by unittest (helpers.needs_cad, needs_sim).

Each test file runs in its own process, so the jobs share nothing but the disk; they run longest first (the
times of the last run are kept in .test_times.json), on half the machine's cores by default. Test files that
cannot share the machine with others (ones that time themselves) are listed in SERIAL and run alone at the end.

--shard K/N splits the jobs into N shares of about equal time, longest first onto the least loaded share, by the
times in tests/reference_times.json (committed, so every shard computes the same split), and runs share K.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import hashlib
import shutil
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
from needs_tools import missing, said  # noqa: E402

ENV = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
EXPECTED_TO_FAIL = {"mistakes.dp"}
# examples evaluated whole, natively, by a test file that checks their results too (hours each: not twice)
EVALUATED_BY = {"turbojet.dp": "tests/test_turbojet.py"}
TIMES = ROOT / ".test_times.json"
PASSED = ROOT / ".test_passed.json"  # each passed job's reads, for skipping it while they are unchanged (--all: run all)
REFERENCE = ROOT / "tests" / "reference_times.json"  # one full run's times, for --shard
SERIAL: set[str] = set()  # test files (by name) that must not run beside others


class Job:
    def __init__(self, label: str, cmd: list[str], cwd: Path = ROOT, ok_codes=(0,), serial: bool = False,
                 env: dict | None = None):
        self.label, self.cmd, self.cwd, self.ok_codes, self.serial = label, cmd, cwd, ok_codes, serial
        self.env = env or {}
        self.ok = False
        self.output = ""
        self.seconds = 0.0
        self.reads: list[str] | None = None  # what it depended on (src/sitecustomize.py), None if it cannot say

    def run(self, trace: bool = False) -> "Job":
        t = time.time()
        env = dict(ENV, **self.env)
        folder = tempfile.mkdtemp(prefix="daponte-trace-") if trace else None
        if folder:
            env["DAPONTE_TRACE_DIR"] = folder
        proc = subprocess.run(self.cmd, cwd=self.cwd, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        self.seconds = time.time() - t
        self.ok = proc.returncode in self.ok_codes
        self.output = (proc.stdout or "") + (proc.stderr or "")
        if folder:
            self.reads = traced(Path(folder))
            shutil.rmtree(folder, ignore_errors=True)
        return self


# --- the skip cache ------------------------------------------------------------------------------------------------
# A job that passed is skipped while everything it read is unchanged: the files it opened, the folders it listed
# (so a new example is seen), the .dp programs it gave the native compiler and the modules they import, and, when
# it used the native compiler, that compiler's sources and runtime. Python, its packages and g++ count too. A job
# that started a Python process the tracer could not follow is never skipped.

NATIVE_SOURCES = [ROOT / "compiler" / "src", ROOT / "src" / "daponte" / "runtime"]
IGNORED_NAMES = ("__pycache__",)


def traced(folder: Path) -> list[str] | None:
    """The job's reads under the checkout, as sorted "kind relative-path" lines, or None if it cannot vouch."""
    lines: set[str] = set()
    native = False
    for f in folder.glob("*.txt"):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            kind, _, path = line.partition(" ")
            if kind == "x":
                return None
            native |= kind == "n"
            try:
                rel = Path(path).resolve().relative_to(ROOT)
            except (ValueError, OSError):
                continue  # outside the checkout: temporary files, Python itself (versions() covers that)
            if rel.parts and (rel.parts[0].startswith(".") or "__pycache__" in rel.parts):
                continue
            lines.add(("d " if kind == "d" else "f ") + rel.as_posix())
    if native:
        lines |= {"d " + p.relative_to(ROOT).as_posix() for p in NATIVE_SOURCES}
        for top in NATIVE_SOURCES:
            lines |= {"f " + p.relative_to(ROOT).as_posix() for p in top.rglob("*") if p.is_file()
                      and "__pycache__" not in p.parts}
    return sorted(lines)


def versions() -> str:
    """Python, every installed package, and g++: a change to any of them runs everything again."""
    from importlib import metadata
    pkgs = sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata["Name"])
    gpp = ""
    if shutil.which("g++"):
        gpp = subprocess.run(["g++", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    return hashlib.sha1("\n".join([sys.version, gpp] + pkgs).encode()).hexdigest()


def stats() -> dict[str, tuple]:
    """Every file's size and time, at the start: a job whose reads changed while it ran is not cached."""
    out = {}
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in IGNORED_NAMES and d != "node_modules"]
        for f in files:
            try:
                s = os.stat(os.path.join(top, f))
            except OSError:
                continue
            out[Path(top, f).relative_to(ROOT).as_posix()] = (s.st_size, s.st_mtime_ns)
    return out


def still(lines: list[str], before: dict[str, tuple]) -> bool:
    """Whether every file the job read is as it was when the run started."""
    for line in lines:
        kind, rel = line.split(" ", 1)
        if kind == "f":
            try:
                s = os.stat(ROOT / rel)
            except OSError:
                return False
            if before.get(rel) != (s.st_size, s.st_mtime_ns):
                return False
    return True


class Fingerprints:
    def __init__(self):
        self.memo: dict[str, str] = {}

    def of(self, line: str) -> str:
        if line not in self.memo:
            kind, rel = line.split(" ", 1)
            p = ROOT / rel
            if kind == "d":
                names = sorted(n for n in os.listdir(p) if not n.startswith(".") and n not in IGNORED_NAMES
                               and not n.endswith((".pyc", ".log"))) if p.is_dir() else ["<gone>"]
                self.memo[line] = hashlib.sha1("\n".join(names).encode()).hexdigest()
            else:
                self.memo[line] = hashlib.sha1(p.read_bytes()).hexdigest() if p.is_file() else "<gone>"
        return self.memo[line]

    def digest(self, job: Job, lines: list[str], world: str) -> str:
        h = hashlib.sha1(("\0".join(job.cmd) + "\0" + json.dumps(job.env, sort_keys=True) + "\0" + world).encode())
        for line in lines:
            h.update((line + "\0" + self.of(line) + "\n").encode())
        return h.hexdigest()


def missing_backends(example: Path) -> list[str]:
    """Optional backends and outside tools this example (or a file in its package) needs that are not here."""
    files = [example] if example.parent.name == "examples" else sorted(example.parent.glob("*.dp"))
    return missing("\n".join(f.read_text(encoding="utf-8") for f in files))


# test classes that deal their work out over several jobs (DAPONTE_TEST_PART "k/n", read by the test file)
DEALT_OVER = {"tests/test_eval_in_daponte.py::EvaluatorInDaPonte": 12}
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
    skipped = []
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        label = f"tests/{f.name}"
        long = times.get(label, 0.0) > SPLIT_OVER_S or any(k.startswith(label + "::") for k in times)
        names = pieces(f) if long else [f.stem]
        for name in names:
            sub = label if name == f.stem else f"{label}::{name.split('.', 1)[1]}"
            n = DEALT_OVER.get(sub, 1)
            for k in range(1, n + 1):
                part = f"{sub}[{k}/{n}]" if n > 1 else sub
                if n > 1 and part not in times:
                    times[part] = times.get(sub, 60.0 * n) / n  # until it has run: an even share of the whole
                out.append(Job(part, [py, "-m", "unittest", "-q", name], cwd=ROOT / "tests", serial=f.name in SERIAL,
                               env={"DAPONTE_TEST_PART": f"{k}/{n}"} if n > 1 else None))
    out += [Job("bug benchmark", [py, "benchmarks/run_bug_benchmark.py"]),
            Job("conformance index", [py, "tools/conformance.py", "--missing"])]
    examples = sorted((ROOT / "examples").glob("*.dp")) + sorted((ROOT / "examples").glob("*/src/*.dp"))
    # real projects built in Da Ponte (Phase 21): each is a package, evaluated through its entry file
    examples += [toml.parent / tomllib.loads(toml.read_text(encoding="utf-8"))["package"]["entry"]
                 for toml in sorted((ROOT / "projects").glob("*/daponte.toml"))]
    for ex in examples:
        rel = ex.relative_to(ROOT)
        missing = missing_backends(ex)
        if missing:
            print(f"skip {rel} ({said(missing)})")
            skipped.append(rel)
        elif ex.name in EVALUATED_BY and ex.parent.name == "examples":
            continue  # its test file evaluates it (EVALUATED_BY)
        elif ex.name in EXPECTED_TO_FAIL:
            out.append(Job(f"{rel} (must report errors)", [py, "-m", "daponte", "check", str(rel)], ok_codes=(1,)))
        elif ex.parent.parent.parent.name == "projects" and (
                times.get(str(rel), 0.0) > SPLIT_OVER_S or any(k.startswith(f"{rel}::") for k in times)):
            # a large package: each source file's constants as its own job (tests/eval_part.py)
            part = str(ROOT / "tests" / "eval_part.py")
            for f in sorted(ex.parent.glob("*.dp")):
                out.append(Job(f"{rel}::{f.name}", [py, part, str(rel), str(f.relative_to(ROOT))]))
            out.append(Job(f"{rel}::rest", [py, part, str(rel), "--rest"]))
        else:
            out.append(Job(str(rel), [py, "-m", "daponte", "eval", str(rel)]))
    return out, skipped


def shard(todo: list[Job], times: dict, spec: str) -> list[Job]:
    """The jobs of share K of N: each job, longest first, goes to the share with the least time so far."""
    k, n = (int(x) for x in spec.split("/"))
    if not 1 <= k <= n:
        raise SystemExit(f"--shard {spec}: K must be from 1 to N")
    load, mine = [0.0] * n, []
    for j in sorted(todo, key=lambda j: (-times.get(j.label, 60.0), j.label)):
        i = load.index(min(load))
        load[i] += times.get(j.label, 60.0)
        if i == k - 1:
            mine.append(j)
    print(f"shard {k}/{n}: {len(mine)} of {len(todo)} jobs, about {load[k - 1] / 60:.0f} min on the reference "
          f"machine (shares {', '.join(f'{x / 60:.0f}' for x in load)} min)", flush=True)
    return mine


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", "-j", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                    help="how many jobs at once (default: half the cores)")
    ap.add_argument("-k", dest="only", help="run only the jobs whose name contains this")
    ap.add_argument("--shard", help="K/N: run the K-th of N shares of about equal time")
    ap.add_argument("--all", action="store_true", help="run every job, even those whose reads are unchanged since they passed")
    args = ap.parse_args(argv)
    cache = not args.all and not args.shard  # CI (--shard) has no cache to trust: it runs everything

    started = time.time()
    try:
        times = json.loads(TIMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        times = {}
    if args.shard:
        times = json.loads(REFERENCE.read_text(encoding="utf-8"))  # the same on every shard, so the same split
        times.update({k.replace("/", os.sep): v for k, v in list(times.items())})  # examples/x.dp is examples\x.dp
    todo, skipped = jobs(sys.executable, times)
    if args.only:
        todo = [j for j in todo if args.only in j.label]
    if args.shard:
        todo = shard(todo, times, args.shard)
    todo.sort(key=lambda j: -times.get(j.label, 60.0))  # longest first; new jobs count as a minute
    world = versions()
    before = stats() if cache else {}
    prints = Fingerprints()
    try:
        passed = json.loads(PASSED.read_text(encoding="utf-8")) if cache else {}
    except (OSError, ValueError):
        passed = {}
    unchanged = []
    if cache:
        for j in todo:
            was = passed.get(j.label)
            if was and was["digest"] == prints.digest(j, was["reads"], world):
                unchanged.append(j)
        if unchanged:
            print(f"skipping {len(unchanged)} of {len(todo)} jobs whose reads are unchanged since they passed "
                  f"(about {sum(times.get(j.label, 60.0) for j in unchanged) / 60:.0f} min; --all runs them)", flush=True)
        todo = [j for j in todo if j not in unchanged]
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
        for fut in as_completed([pool.submit(j.run, cache) for j in together]):
            report(fut.result())
    for j in alone:
        report(j.run(cache))

    if cache:
        fresh = Fingerprints()  # what the files are now, after the jobs (a job that wrote into what it read reruns)
        for j in done:
            if j.ok and j.reads is not None and still(j.reads, before):
                passed[j.label] = {"reads": j.reads, "digest": fresh.digest(j, j.reads, world)}
            else:
                passed.pop(j.label, None)
        try:
            PASSED.write_text(json.dumps(dict(sorted(passed.items())), indent=0), encoding="utf-8")
        except OSError:
            pass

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
    print(f"\n{len(done) - len(failed)}/{len(done)} passed" + (f", {len(skipped)} skipped" if skipped else "")
          + (f", {len(unchanged)} unchanged since they passed" if unchanged else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
