"""The native Da Ponte compiler (roadmap item 178): the compiler written in Da Ponte (compiler/src/daponte.dp), built for
this computer and used by `daponte compile` for device code and by `daponte compile --program` (with `--python` the
Python back end is used instead).

It is built once and kept in the Da Ponte home ($DAPONTE_HOME, default ~/.daponte) under native/<key>, the key a hash of
the compiler's sources, the host runtime and the standard modules written in Da Ponte, so a change to any of them
builds it again. The Python compiler builds it once (stage 1) and that builds it again (stage 2): the compiler
kept is one Da Ponte built.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import sys
import time
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
RUNTIME = PACKAGE / "runtime"
STDLIB = PACKAGE / "stdlib"
SOURCES = PACKAGE.parents[1] / "compiler" / "src"  # beside the package in a checkout


class NativeUnavailable(Exception):
    """The native compiler cannot be built here (no g++, or no compiler sources)."""


class NotCompiled(Exception):
    """The program has errors, or uses what the native back end does not compile yet; the lines say which."""

    def __init__(self, lines: list):
        super().__init__("\n".join(lines))
        self.lines = lines


def _tell_backends() -> None:
    """The compiler written in Da Ponte checks @cad and @sim as this Python would: it reads which backends are
    installed from DAPONTE_BACKENDS, which every compiler started from here inherits."""
    from . import annotations as ann

    os.environ["DAPONTE_BACKENDS"] = ",".join(b for b in ("cad", "sim") if ann.is_supported(b)) or "-"


_tell_backends()


def _exe(folder: Path, name: str) -> Path:
    return folder / (name + (".exe" if sys.platform == "win32" else ""))


def key() -> str:
    """The native compiler's build: its sources, the runtime, and the standard modules those sources import (the
    rest of the standard library is read when a program is evaluated, so editing it does not rebuild the compiler)."""
    h = hashlib.sha256()
    for folder in (SOURCES, RUNTIME):
        for f in sorted(folder.glob("*.*")):
            if f.suffix in (".dp", ".hpp", ".h"):
                h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    for f in compiled_std():
        h.update(b"std/" + f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def compiled_std() -> list[Path]:
    """The standard-library files built into the compiler: those its sources import, and theirs."""
    import re

    pattern = re.compile(r"^\s*import\s+std\.([A-Za-z0-9_.]+)", re.M)
    seen: dict[Path, None] = {}
    todo = [f for f in sorted(SOURCES.glob("*.dp"))]
    while todo:
        f = todo.pop(0)
        for name in pattern.findall(f.read_text(encoding="utf-8")):
            base = STDLIB.joinpath(*name.split("."))
            for g in (base.with_suffix(".dp"), base / "mod.dp"):
                if g.is_file() and g not in seen:
                    seen[g] = None
                    todo.append(g)
    return sorted(seen)


def home() -> Path:
    from .extensions import home as daponte_home

    return daponte_home() / "native"



def _alive(pid: int) -> bool:
    """Whether a process is still running (a lock's builder: one stopped part-way leaves its lock behind)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return k.GetLastError() == 5  # access denied: it exists
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _take(lock: Path) -> bool:
    """Make the lock, with this process's id in it; False if another holds it. A lock whose builder has gone (a
    build stopped part-way) is taken over at once."""
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            pid = int(lock.read_text(encoding="ascii").strip() or "0")
            old = time.time() - lock.stat().st_mtime
        except (OSError, ValueError):
            return False  # being written or removed
        if (pid and not _alive(pid)) or (not pid and old > 60):  # no id after a minute: an older Da Ponte's lock
            try:
                lock.unlink()
            except OSError:
                pass
        return False
    os.write(fd, str(os.getpid()).encode("ascii"))
    os.close(fd)
    return True


def _release(lock: Path) -> None:
    """Remove the lock when done. Windows refuses while a waiter has it open to read the builder's id: try again
    for a few seconds, then leave it (its builder has gone, so the next waiter takes it over)."""
    for _ in range(20):
        try:
            lock.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.25)
        except OSError:
            return


def compiler(log=None) -> Path:
    """The native compiler, built the first time it is wanted (a few minutes)."""
    if not (SOURCES / "daponte.dp").is_file():
        raise NativeUnavailable("the compiler's sources (compiler/src) are not here")
    if not shutil.which("g++"):
        raise NativeUnavailable("g++ is not installed")
    folder = home() / key()
    exe = _exe(folder, "daponte")
    if exe.is_file():
        return exe
    # Several processes may want it at once (the test suite runs in parallel): one builds, in a folder of its own
    # renamed into place when done, while the others wait for it.
    folder.parent.mkdir(parents=True, exist_ok=True)
    lock = folder.parent / (folder.name + ".lock")
    while True:
        try:
            if _take(lock):
                break
        except PermissionError:  # Windows: the lock is still being deleted by another waiter
            pass
        if exe.is_file():
            return exe
        time.sleep(2)
    try:
        if exe.is_file():
            return exe
        _build_compiler(folder, log)
    finally:
        _release(lock)
    return exe


def _build_compiler(folder: Path, log=None) -> None:
    from .cpp_host import build_program
    from .driver import check_file

    if log:
        log("building the native Da Ponte compiler (once, a few minutes)...")
    r = check_file(str(SOURCES / "daponte.dp"))
    if not r.ok:
        raise NativeUnavailable("the compiler's sources have errors: " + "; ".join(d.render() for d in r.diags.items[:3]))
    work = folder.parent / f"{folder.name}.building-{os.getpid()}"
    shutil.rmtree(work, ignore_errors=True)
    stage1 = build_program(r, work / "stage1", "daponte1")
    _build(stage1, SOURCES / "daponte.dp", work, "daponte")  # stage 2: the compiler kept is one Da Ponte built
    shutil.rmtree(work / "stage1", ignore_errors=True)
    shutil.rmtree(folder, ignore_errors=True)  # a partial folder an older build left
    os.replace(work, folder)


def _build(compiler_exe: Path, source: Path, out: Path, name: str) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    from . import clibs

    p = subprocess.run([str(compiler_exe), str(source), str(out), str(STDLIB), str(RUNTIME), name, str(clibs.home())],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise NotCompiled([x for x in p.stderr.splitlines() if x.strip()] or [f"exit {p.returncode}"])
    if sys.platform == "win32" and clibs.lib().is_dir():
        # a program that calls C finds the DLLs set up for Da Ponte beside it (linked there, not copied, when it can)
        cpp = out / f"{name}.cpp"
        if cpp.is_file() and '#include "vy_ffi.hpp"' in cpp.read_text(encoding="utf-8", errors="replace"):
            for dll in clibs.lib().glob("*.dll"):
                clibs.place(dll, out / dll.name)
    return _exe(out, name)


def worker_args(log=None) -> list:
    """The workers the evaluator written in Da Ponte is given (--cad, --num, --sim, --mesh), those built here."""
    out = []
    for flag, make in (("--cad", cad_worker), ("--num", num_worker), ("--sim", sim_worker), ("--mesh", mesh_worker)):
        try:
            exe = make(log)
        except NotCompiled:
            exe = None
        if exe:
            out += [flag, str(exe)]
    return out


def device(source: Path, out: Path, log=None, shown: str | None = None) -> list:
    """The device code of a source (the header, its runtime and its messages), written by the native compiler into
    `out`: what it reports, line by line."""
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([str(compiler(log)), "--device", str(Path(source).resolve()), str(out), str(STDLIB), str(RUNTIME),
                        str(source) if shown is None else shown] + worker_args(log),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise NotCompiled([x for x in p.stderr.splitlines() if x.strip()] or [f"exit {p.returncode}"])
    return p.stdout.splitlines()


def java(source: Path, out: str, package: str, shown: str, log=None) -> int:
    """The Java class of a source, written by the Java back end written in Da Ponte into the folder `out` (a path
    ending in its separator), as `daponte compile --target java` writes it; what it reports is printed. Its exit
    code: 3 when the source is left to the Python back end, nothing written."""
    p = subprocess.run([str(compiler(log)), "--java", str(Path(source).resolve()), out, str(STDLIB), package, shown] + worker_args(log),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 3:
        print(p.stdout, end="")
        print(p.stderr, end="", file=sys.stderr)
    return p.returncode


def js(source: Path, out: str, shown: str, log=None) -> int:
    """The JavaScript module of a source, written by the JavaScript back end written in Da Ponte into the folder `out`
    (a path ending in its separator), as `daponte compile --target js` writes it; what it reports is printed. Its exit
    code: 3 when the source is left to the Python back end, nothing written."""
    p = subprocess.run([str(compiler(log)), "--js", str(Path(source).resolve()), out, str(STDLIB), shown] + worker_args(log),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 3:
        print(p.stdout, end="")
        print(p.stderr, end="", file=sys.stderr)
    return p.returncode


def build(source: Path, out: Path, name: str, log=None) -> Path:
    """A program built by the native compiler: its executable."""
    return _build(compiler(log), Path(source).resolve(), Path(out).resolve(), name)


class Evaluated:
    """What the evaluator written in Da Ponte made of a source: its exit code (0 worked out, 1 an error, 3 something it
    does not work out yet), what it printed (as `daponte eval` prints) and what it reported."""

    def __init__(self, code: int, out: str, errors: str):
        self.code, self.out, self.errors = code, out, errors


def cad_worker(log=None) -> Path | None:
    """The CAD worker of the evaluator written in Da Ponte (compiler/src/cadwork.dp): std.cad's shapes worked out by
    OpenCascade through Gmsh's C API, a program of its own so the compiler does not link Gmsh; its boxes are Open
    CASCADE's optimal ones, as CadQuery's, through runtime/vy_occt.h. Built once beside the compiler; None when Gmsh
    and the Open CASCADE headers are not set up for Da Ponte (`daponte setup gmsh`, `daponte setup occt`)."""
    from . import clibs

    return _worker("cadwork", clibs.occt_ready(), log)


def num_worker(log=None) -> Path | None:
    """The numeric worker of the evaluator written in Da Ponte (compiler/src/numwork.dp): the linear algebra numpy does
    for the Python evaluator (std.rotor's eigenproblems, std.motor's magnetic field), with the LAPACK numpy uses, a program of its own so the
    compiler links no numeric library. Built once beside the compiler; None when LAPACK is not set up for Da Ponte
    (`daponte setup lapack`)."""
    from . import clibs

    return _worker("numwork", clibs.lapack_ready(), log)


def sim_worker(log=None) -> Path | None:
    """The simulation worker of the evaluator written in Da Ponte (compiler/src/simwork.dp): std.sim's runs stepped by
    the MuJoCo the Python evaluator steps. Built once beside the compiler; None when MuJoCo is not set up for Da Ponte
    (`daponte setup mujoco`)."""
    from . import clibs

    return _worker("simwork", clibs.mujoco_ready(), log)


def mesh_worker(log=None) -> Path | None:
    """The mesh worker of the evaluator written in Da Ponte (compiler/src/meshwork.dp): a part's triangles as CadQuery
    makes them, by the Open CASCADE inside Gmsh. Built once beside the compiler; None when its headers are not set up
    (`daponte setup occt`)."""
    from . import clibs

    return _worker("meshwork", clibs.occt_ready(), log)


def _worker(name: str, ready: bool, log=None) -> Path | None:
    """A worker program (compiler/src/NAME.dp) built once beside the compiler, with the C libraries it links placed
    beside it; None when what it links is not set up."""
    if not ready:
        return None
    folder = compiler(log).parent
    exe = _exe(folder, name)
    if exe.is_file():
        return exe
    lock = folder / f"{name}.lock"
    while True:
        try:
            if _take(lock):
                break
        except PermissionError:  # Windows: the lock is still being deleted by another waiter
            pass
        if exe.is_file():
            return exe
        time.sleep(2)
    try:
        if not exe.is_file():
            work = folder / f"{name}.building-{os.getpid()}"
            shutil.rmtree(work, ignore_errors=True)
            built = _build(compiler(log), SOURCES / f"{name}.dp", work, name)
            for f in work.iterdir():  # the worker and the libraries placed beside it
                if f.suffix in (".exe", ".dll", "") and f.is_file() and not (folder / f.name).exists():
                    os.replace(f, folder / f.name)
            shutil.rmtree(work, ignore_errors=True)
            assert built.name == exe.name
    finally:
        _release(lock)
    return exe if exe.is_file() else None


def kicad_args(work: Path) -> list:
    """What the evaluator needs for std.schematic: kicad-cli, the library roots (KiCad's own first, then vendor
    libraries) and a work folder with erc/, netlist/, board/ and boardnet/ in it, where KiCad's checks are run."""
    from . import kicad_lib, pcb_refresh
    out = []
    cli = pcb_refresh.kicad_cli()
    if cli:
        out += ["--kicad", cli]
    for root in kicad_lib.Libraries().roots():
        out += ["--kicad-lib", str(root)]
    for sub in ("erc", "netlist", "board", "boardnet"):
        (work / sub).mkdir()
    return out + ["--work", str(work)]


def tests(source: Path, log=None, name: str | None = None) -> Evaluated:
    """The test constants of a source's @test modules, each worked out on its own by the evaluator written in Da Ponte:
    what it printed is "@@test STATUS NAME", the message, "@@end" for each (exit 3: something not worked out yet;
    5: the source does not check, its diagnostics written as `daponte check` writes them, named `name`)."""
    return evaluate(source, log=log, mode="--test", name=name)


def artifact(source: Path, name: str, out: Path, formats, log=None) -> Evaluated:
    """The constant `name` built into the folder `out` by the evaluator written in Da Ponte, as `daponte build` builds it:
    what it printed is what it says of the artifact, then "@@wrote PATH" for each file (exit 3: something it does not
    build yet; 1: an error, which the Python evaluator reports with its source lines)."""
    Path(out).mkdir(parents=True, exist_ok=True)
    return evaluate(source, log=log, mode="--build",
                    middle=[name, str(Path(out).resolve()), ",".join(formats)])


def slicer_args() -> list:
    """PrusaSlicer for print jobs, found as std_print3d finds it (DAPONTE_SLICER, the PATH, its usual folders)."""
    from .std_print3d import slicer_path

    exe = slicer_path()
    return ["--slicer", exe] if exe else []


def prepare(source: Path, name: str, log=None) -> Evaluated:
    """A program checked for `daponte run` by the checker written in Da Ponte: its diagnostics on stderr as `daponte run`
    writes them, named `name`; exit 5 when it cannot run (an error, or no `export fn main(args: Array<Text>) -> Int`),
    3 when the Python loader must read it; otherwise "@@unit FILE" on stdout for each file it loads."""
    p = subprocess.run([str(compiler(log)), "--prepare", str(Path(source).resolve()), str(STDLIB), name], capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def fmt(source: Path, name: str, out: Path, log=None) -> Evaluated:
    """A source in its canonical layout by the formatter written in Da Ponte, written to `out`; exit 1 when the source
    does not parse, its syntax error on stderr as `daponte fmt` writes it, named `name`."""
    p = subprocess.run([str(compiler(log)), "--fmt", str(Path(source).resolve()), name, str(Path(out).resolve())],
                       capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def lock(folder: Path, check: bool = False, log=None) -> Evaluated:
    """daponte.lock written by the compiler written in Da Ponte for the package `folder` is in (or with `check`, compared
    with what it resolves to now), saying what `daponte lock` says; exit 3 when a git dependency needs the Python
    loader."""
    p = subprocess.run([str(compiler(log)), "--lock", str(Path(folder).resolve())] + (["--check"] if check else []),
                       capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def command(args: list[str], log=None) -> Evaluated:
    """A command of the compiler written in Da Ponte (--annotations, --init, --targets) run with `args`, what it writes
    on stdout and stderr given back as it writes them."""
    p = subprocess.run([str(compiler(log))] + args, capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def check(source: Path, name: str, log=None) -> Evaluated:
    """A source checked by the checker written in Da Ponte, its diagnostics rendered as `daponte check` writes them
    (on stderr; "ok: NAME" on stdout when there is no error)."""
    p = subprocess.run([str(compiler(log)), "--check", str(Path(source).resolve()), str(STDLIB), name], capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def lsp(log=None) -> int:
    """`daponte lsp` served by the compiler written in Da Ponte (--lsp) on this process's standard input and output,
    given the workers the evaluator uses and the optional backends installed (as `daponte annotations` names them).
    The server is only run once it is built: an editor is not kept waiting minutes for a build (any other daponte
    command builds it), and until then Python serves; a worker not built yet is left out (what it would work out
    is then left unshown)."""
    from . import annotations as ann

    if not (SOURCES / "daponte.dp").is_file():
        raise NativeUnavailable("the compiler's sources (compiler/src) are not here")
    folder = home() / key()
    exe = _exe(folder, "daponte")
    if not exe.is_file():
        raise NotCompiled("the compiler written in Da Ponte is not built yet")
    workers = []
    for flag, name in (("--cad", "cadwork"), ("--num", "numwork"), ("--sim", "simwork"), ("--mesh", "meshwork")):
        if _exe(folder, name).is_file():
            workers += [flag, str(_exe(folder, name))]
    backends = [b for b in ("cad", "sim") if ann.is_supported(b)]
    sys.stdout.flush()
    with tempfile.TemporaryDirectory() as work:
        return subprocess.call([str(exe), "--lsp", str(STDLIB), ",".join(backends) or "-"] + workers
                               + kicad_args(Path(work)))


def debug(log=None) -> int:
    """`daponte debug` served by the compiler written in Da Ponte (--debug) on this process's standard input and output,
    the Debug Adapter Protocol as debugger.py speaks it, with the workers the evaluator uses. As for `daponte lsp`, it
    is only run once it is built (until then Python serves), and a worker not built yet is left out."""
    if not (SOURCES / "daponte.dp").is_file():
        raise NativeUnavailable("the compiler's sources (compiler/src) are not here")
    folder = home() / key()
    exe = _exe(folder, "daponte")
    if not exe.is_file():
        raise NotCompiled("the compiler written in Da Ponte is not built yet")
    workers = []
    for flag, name in (("--cad", "cadwork"), ("--num", "numwork"), ("--sim", "simwork"), ("--mesh", "meshwork")):
        if _exe(folder, name).is_file():
            workers += [flag, str(_exe(folder, name))]
    sys.stdout.flush()
    with tempfile.TemporaryDirectory() as work:
        return subprocess.call([str(exe), "--debug", str(STDLIB)] + workers + kicad_args(Path(work)))


def evaluate(source: Path, all_consts: bool = False, log=None, mode: str = "--eval", middle=(),
             name: str | None = None) -> Evaluated:
    """The constants of a source worked out by the evaluator written in Da Ponte (roadmap item 178k), given the CAD
    worker when Gmsh is set up, the numeric worker when LAPACK is, the simulation worker when MuJoCo is and the mesh
    worker when Open CASCADE's headers are. The source is checked first: its warnings are written on stderr as
    `daponte check` writes them, named `name` (the source's path when None); a source that does not check exits 5,
    its diagnostics written the same way."""
    workers = []
    for flag, make in (("--cad", cad_worker), ("--num", num_worker), ("--sim", sim_worker), ("--mesh", mesh_worker)):
        try:
            exe = make(log)
        except NotCompiled:
            exe = None
        if exe:
            workers += [flag, str(exe)]
    with tempfile.TemporaryDirectory() as work:
        p = subprocess.run([str(compiler(log)), mode, str(Path(source).resolve()), str(STDLIB)] + list(middle)
                           + (["--all"] if all_consts else []) + workers + kicad_args(Path(work))
                           + ["--runtime", str(Path(__file__).resolve().parent / "runtime")] + slicer_args()
                           + (["--name", name] if name is not None else []), capture_output=True)
    return Evaluated(p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                     p.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))
