"""std.io: files and the console, for programs (roadmap item 178c).

    import std.io as io;

    export fn main(args: Array<Text>) -> Int {
        const text = match io.read_text(args[0]) { ok(t) => t, err(why) => "" };
        io.print("read " + text(len(text)) + " characters");
        return 0;
    }

`daponte run prog.dp a b` runs `main` with ["a", "b"] and exits with what it returns. Reading, writing and listing
give a Result, so a missing file is an `err` the program handles, never a crash. Everything else in Da Ponte is
worked out once and may be cached; these calls act on the world, so they run only inside a program: written in
a constant they are `IO_OUTSIDE_PROGRAM` when checked, and reached any other way (a build, `daponte eval`, a test)
they are `IO_OUTSIDE_PROGRAM` when they run. Paths are relative to where the program is run, as for any command.
Text is read and written as UTF-8, with the line breaks as they are in the file.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys

from . import typesys as T


def rmtree(path) -> None:
    """shutil.rmtree, read-only files too (git writes its objects read-only, and Windows will not delete those)."""
    def writable(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:
        shutil.rmtree(path, onerror=writable)


def _cleared(folder) -> None:
    """A folder of a run's files removed. A file another process still holds for a moment (a virus scanner reading
    what was just written) is waited for, up to a few seconds; then the folder is left to the temporary folder."""
    import time

    for _ in range(60):
        try:
            shutil.rmtree(folder)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.05)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "read_text": (("path", "text", True),),
    "write_text": (("path", "text", True), ("contents", "text", True)),
    "write_bytes": (("path", "text", True), ("bytes", "any", True)),  # each an Int from 0 to 255
    "read_bytes": (("path", "text", True),),  # each an Int from 0 to 255
    "list": (("path", "text", True),),
    "exists": (("path", "text", True),),
    "make_dir": (("path", "text", True),),
    "remove": (("path", "text", True),),  # a file; one not there is fine
    "rename": (("path", "text", True), ("to", "text", True)),  # a file or folder moved (a file there is replaced)
    "remove_tree": (("path", "text", True),),  # a folder and all it holds; one not there is fine
    "copy": (("path", "text", True), ("to", "text", True)),  # a file copied (a file there is replaced)
    "link": (("path", "text", True), ("to", "text", True)),  # a second name for a file (a hard link), err when not possible
    "size": (("path", "text", True),),  # a file's size in bytes
    # a function of a library built for Da Ponte, char* f(const char* in, size_t* n), called with a text: what it gives
    # (the evaluator in Da Ponte calls C functions through it, item 178j); the folders are searched for what it loads
    "call_library": (("library", "text", True), ("function", "text", True), ("input", "text", True),
                     ("folders", "any", True)),
    "utc_now": (),  # the time now in UTC, ISO 8601 to the second: 2026-12-10T18:04:05+00:00
    "working_folder": (),  # the folder the program was started in, as a whole path
    "program_folder": (),  # the folder the running program is in (its source's, under the Python evaluator)
    "env": (("name", "text", True),),  # an environment variable, "" when it is not set
    "read_line": (),  # a line of the standard input, without its line end; err at its end
    "read_input": (("count", "count", True),),  # that many bytes of the standard input, as UTF-8 text
    "write": (("text", "text", True),),  # text on the standard output as it is: no line end added, none changed
    "watch_process": (("id", "count", True),),  # the program ends (exit 0) when that process does
    "sleep": (("time", "time", True),),  # the program waits that long (a loop that checks something now and then)
    "print": (("line", "text", True),),
    "print_error": (("line", "text", True),),
    # another program (item 178i): its arguments, what it reads on its input, and how long it may take
    "run": (("program", "text", True), ("args", "any", False), ("input", "text", False), ("limit", "time", False),
            ("folder", "text", False)),  # the folder it runs in (its working directory)
    # one program run once for each list of arguments, at most `jobs` at a time (1 if left out): what each gives, in
    # the lists' order, as io.run gives it
    "run_each": (("program", "text", True), ("runs", "any", True), ("limit", "time", False), ("jobs", "count", False)),
    # another program run with this one's input, output and errors (a command-line tool starting a program): its
    # exit status, when it ends; no time limit
    "run_attached": (("program", "text", True), ("args", "any", False), ("folder", "text", False)),
}
DEFAULT_LIMIT_S = 60.0
PROGRAM_FOLDER = ""  # set by `daponte run --python` to the source's folder
T.OPAQUE_MEMBERS["ProgramRun"] = {"status": T.INT, "output": T.TEXT, "errors": T.TEXT}
T.NAMEABLE_OPAQUE.add("ProgramRun")


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    owner = getattr(ck, "std_owner", None)
    if owner is not None and getattr(owner, "kind", "") == "const":
        ck.diags.error("IO_OUTSIDE_PROGRAM", f"io.{fn} acts on the world, so it runs only inside a program; a "
                       "constant is worked out once and may be cached", e.span,
                       help="call it from a function that `main` calls, and run the program with `daponte run`")
        return T.ERROR
    if fn in ("run", "run_attached") and "args" in bound:
        arg, at = bound["args"]
        if not (isinstance(at, T.ArrayType) and (at.elem is None or isinstance(at.elem, T.TextType))):
            ck.diags.error("TYPE_MISMATCH", f"io.{fn}: 'args' must be a list of Text, found {at}", arg.span)
            return T.ERROR
    if fn == "run_each":
        arg, rt = bound["runs"]
        if not (isinstance(rt, T.ArrayType) and (rt.elem is None or (isinstance(rt.elem, T.ArrayType)
                                                                      and (rt.elem.elem is None or isinstance(rt.elem.elem, T.TextType))))):
            ck.diags.error("TYPE_MISMATCH", f"io.run_each: 'runs' must be a list of lists of Text, found {rt}", arg.span)
            return T.ERROR
        return T.ArrayType(T.ResultType(T.OpaqueType("ProgramRun"), T.TEXT))
    if fn == "write_bytes":
        arg, bt = bound["bytes"]
        if not (isinstance(bt, T.ArrayType) and (bt.elem is None or (isinstance(bt.elem, T.QType) and bt.elem.integer))):
            ck.diags.error("TYPE_MISMATCH", f"io.write_bytes: 'bytes' must be a list of Int, found {bt}", arg.span)
            return T.ERROR
        return T.ResultType(T.INT, T.TEXT)
    if fn == "run":
        return T.ResultType(T.OpaqueType("ProgramRun"), T.TEXT)
    if fn == "run_attached":
        return T.ResultType(T.INT, T.TEXT)
    return {
        "read_text": T.ResultType(T.TEXT, T.TEXT),
        "read_bytes": T.ResultType(T.ArrayType(T.INT), T.TEXT),
        "write_text": T.ResultType(T.INT, T.TEXT),
        "list": T.ResultType(T.ArrayType(T.TEXT), T.TEXT),
        "exists": T.BOOL,
        "make_dir": T.ResultType(T.INT, T.TEXT),
        "remove": T.ResultType(T.INT, T.TEXT),
        "rename": T.ResultType(T.INT, T.TEXT),
        "remove_tree": T.ResultType(T.INT, T.TEXT),
        "copy": T.ResultType(T.INT, T.TEXT),
        "link": T.ResultType(T.INT, T.TEXT),
        "size": T.ResultType(T.INT, T.TEXT),
        "call_library": T.ResultType(T.TEXT, T.TEXT),
        "utc_now": T.TEXT,
        "working_folder": T.TEXT,
        "program_folder": T.TEXT,
        "env": T.TEXT,
        "read_line": T.ResultType(T.TEXT, T.TEXT),
        "read_input": T.ResultType(T.TEXT, T.TEXT),
        "write": T.INT,
        "watch_process": T.INT,
        "sleep": T.INT,
        "print": T.INT,
        "print_error": T.INT,
    }[fn]


class ProgramRun:
    """What a program run gave: its exit status, and what it wrote on its output and its errors (UTF-8 text, a byte
    that is not UTF-8 read as U+FFFD)."""

    def __init__(self, status: int, output: str, errors: str):
        self.status, self.output, self.errors = status, output, errors

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import Q

        return Q(self.status, units.DIMLESS) if name == "status" else getattr(self, name)

    def daponte_fmt(self) -> str:
        return f"ProgramRun(status: {self.status})"

    def daponte_key(self):
        return ("run", self.status, self.output, self.errors)


def _run(program: str, args: list, input_text: str, limit: float, folder: str = ""):
    """Run a program to its end, or stop it (and everything it started) at the limit. Its input, output and errors
    go through files, not pipes, so nothing waits on a pipe left open. The messages are the native backend's too."""
    import subprocess
    import tempfile

    from .evaluator import ResVal

    if not limit > 0:
        return ResVal(False, f"{program}: the time limit must be longer than nothing")
    d = tempfile.mkdtemp()
    try:
        paths = [os.path.join(d, n) for n in ("in", "out", "err")]
        with open(paths[0], "wb") as f:
            f.write(input_text.encode("utf-8"))
        with open(paths[0], "rb") as fin, open(paths[1], "wb") as fout, open(paths[2], "wb") as ferr:
            try:
                extra = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
                         else {"start_new_session": True})
                proc = subprocess.Popen([program, *args], stdin=fin, stdout=fout, stderr=ferr, cwd=folder or None,
                                        **extra)
            except OSError:
                return ResVal(False, f"{program}: cannot be started")
            job = _job_for(proc)
            try:
                status = proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                _stop_tree(proc, job)
                return ResVal(False, f"{program}: did not finish within its time limit, and was stopped")
            finally:
                _close_job(job)
        with open(paths[1], "rb") as f:
            out = f.read().decode("utf-8", errors="replace")
        with open(paths[2], "rb") as f:
            err = f.read().decode("utf-8", errors="replace")
    finally:
        _cleared(d)
    return ResVal(True, ProgramRun(status, out, err))


_LIBRARIES: dict = {}  # path -> the loaded library


def _call_library(library: str, function: str, given: str, folders: list):
    """io.call_library: a function of a library built for Da Ponte, `char* f(const char* in, size_t* n)`, called with a
    text (UTF-8); what it gives, released by the library's vy_ffi_release. A library is loaded once; PATH, which a
    library may change (Gmsh shortens it), is put back after. The messages are the native runtime's too."""
    import ctypes

    from .evaluator import ResVal
    from .native_ffi import _process_path, _set_process_path

    lib = _LIBRARIES.get(library)
    if lib is None:
        if sys.platform == "win32":
            for d in folders:
                if os.path.isdir(d):
                    os.add_dll_directory(d)
        try:
            lib = ctypes.CDLL(library)
        except OSError as e:
            return ResVal(False, f"{library}: cannot be loaded ({e})")
        _LIBRARIES[library] = lib
    f = getattr(lib, function, None)
    if f is None:
        return ResVal(False, f"{library} has no {function}")
    f.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_size_t)]
    f.restype = ctypes.c_void_p
    release = getattr(lib, "vy_ffi_release", None)
    n = ctypes.c_size_t(0)
    path = _process_path()
    p = f(given.encode("utf-8"), ctypes.byref(n))
    if _process_path() != path:
        _set_process_path(path)
    got = ctypes.string_at(p, n.value) if p else b""
    if p and release is not None:
        release.argtypes = [ctypes.c_void_p]
        release(ctypes.c_void_p(p))
    return ResVal(True, got.decode("utf-8", errors="replace"))


def _job_for(proc):
    """On Windows, a job object holding the program, so that what it starts is stopped with it (as the native
    runtime holds it); None elsewhere, or when one cannot be made."""
    if sys.platform != "win32":
        return None
    import ctypes

    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.OpenProcess.restype = ctypes.c_void_p
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    handle = k.OpenProcess(0x0001 | 0x0100, False, proc.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
    held = bool(handle) and k.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(handle))
    if handle:
        k.CloseHandle(ctypes.c_void_p(handle))
    if not held:
        k.CloseHandle(ctypes.c_void_p(job))
        return None
    return job


def _close_job(job) -> None:
    if job:
        import ctypes

        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(job))


def _stop_tree(proc, job=None) -> None:
    import signal
    import subprocess
    import time

    try:
        if job:  # every process in the job stopped, and waited for until none is left (each lets go of its files)
            import ctypes

            k = ctypes.windll.kernel32
            k.TerminateJobObject(ctypes.c_void_p(job), 1)
            info = (ctypes.c_ulonglong * 6)()  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: ActiveProcesses is info[5]
            end = time.monotonic() + 30
            while time.monotonic() < end:
                if not k.QueryInformationJobObject(ctypes.c_void_p(job), 1, info, ctypes.sizeof(info), None):
                    break
                if ctypes.cast(info, ctypes.POINTER(ctypes.c_uint32))[10] == 0:  # ActiveProcesses
                    break
                time.sleep(0.02)
        elif sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass


def alive(pid: int) -> bool:
    """Whether process `pid` is still running."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(handle, ctypes.byref(code))
        k.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _watch(pid: int, every: float = 3.0) -> None:
    """io.watch_process: end the program when process `pid` ends (an editor that started a language server)."""
    import threading
    import time

    def run():
        while alive(pid):
            time.sleep(every)
        sys.stdout.flush()
        os._exit(0)
    threading.Thread(target=run, daemon=True).start()


def call(ev, fn: str, e, env, owner):
    from . import units
    from .evaluator import Q, ResVal, _fail

    if not getattr(ev, "io_allowed", False):
        raise _fail("IO_OUTSIDE_PROGRAM", f"io.{fn} acts on the world, so it runs only inside a program run by "
                    "`daponte run`, not while a design is checked, built or tested", e.span)
    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    path = a.get("path")

    def failed(err: OSError) -> ResVal:
        return ResVal(False, f"{path}: {err.strerror or err}")

    if fn == "read_text":
        try:
            with open(path, encoding="utf-8", newline="") as f:
                return ResVal(True, f.read())
        except OSError as err:
            return failed(err)
        except UnicodeDecodeError:
            return ResVal(False, f"{path}: not UTF-8 text")
    if fn == "read_bytes":
        try:
            with open(path, "rb") as f:
                return ResVal(True, [Q(b, units.DIMLESS) for b in f.read()])
        except OSError as err:
            return failed(err)
    if fn == "write_text":
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(a["contents"])
            return ResVal(True, Q(len(a["contents"]), units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "remove":
        try:
            if os.path.isdir(path):
                return ResVal(False, f"{path}: a folder, not a file")
            if os.path.exists(path):
                os.remove(path)
            return ResVal(True, Q(0, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "rename":
        try:
            os.replace(path, a["to"])
            return ResVal(True, Q(0, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "copy":
        try:
            if os.path.isdir(path):
                return ResVal(False, f"{path}: a folder, not a file")
            shutil.copyfile(path, a["to"])
            return ResVal(True, Q(0, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "link":
        try:
            os.link(path, a["to"])
            return ResVal(True, Q(0, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "size":
        try:
            if os.path.isdir(path):
                return ResVal(False, f"{path}: a folder, not a file")
            return ResVal(True, Q(os.path.getsize(path), units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "read_line":
        line = sys.stdin.buffer.readline()
        if not line:
            return ResVal(False, "the end of the input")
        return ResVal(True, line.rstrip(b"\n").rstrip(b"\r").decode("utf-8", "replace"))
    if fn == "read_input":
        want = int(a["count"].n)
        got = sys.stdin.buffer.read(want) if want > 0 else b""
        if len(got) < want:
            return ResVal(False, "the end of the input")
        return ResVal(True, got.decode("utf-8", "replace"))
    if fn == "write":
        data = a["text"].encode("utf-8")
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return Q(len(a["text"]), units.DIMLESS)
    if fn == "sleep":
        import time

        s = float(a["time"].n)
        if not s >= 0:
            raise _fail("IO_FAILED", f"io.sleep needs a time of zero or more, not {s:g} s", e.span)
        time.sleep(s)
        return Q(0, units.DIMLESS)
    if fn == "watch_process":
        _watch(int(a["id"].n))
        return Q(0, units.DIMLESS)
    if fn == "env":
        return os.environ.get(a["name"], "")
    if fn == "working_folder":
        return os.getcwd()
    if fn == "program_folder":
        return PROGRAM_FOLDER or os.getcwd()
    if fn == "utc_now":
        import datetime

        return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    if fn == "call_library":
        return _call_library(a["library"], a["function"], a["input"], [str(x) for x in a["folders"]])
    if fn == "remove_tree":
        try:
            if os.path.exists(path) and not os.path.isdir(path):
                return ResVal(False, f"{path}: a file, not a folder")
            if os.path.exists(path):
                rmtree(path)
            return ResVal(True, Q(0, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "write_bytes":
        data = [int(x.n) for x in a["bytes"]]
        bad = next((x for x in data if not 0 <= x <= 255), None)
        if bad is not None:
            return ResVal(False, f"{path}: {bad} is not a byte (0 to 255)")
        try:
            with open(path, "wb") as f:
                f.write(bytes(data))
            return ResVal(True, Q(len(data), units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "list":
        try:
            return ResVal(True, sorted(os.listdir(path)))
        except OSError as err:
            return failed(err)
    if fn == "exists":
        return os.path.exists(path)
    if fn == "make_dir":  # the folder and any missing parents; 1 when this call made it, 0 when it was there
        try:
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
            try:
                os.mkdir(path)
                made = 1
            except FileExistsError:
                if not os.path.isdir(path):
                    raise
                made = 0
            return ResVal(True, Q(made, units.DIMLESS))
        except OSError as err:
            return failed(err)
    if fn == "run_attached":
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            done = subprocess.run([a["program"]] + [str(x) for x in (a.get("args") or [])], cwd=a.get("folder") or None)
        except OSError:
            return ResVal(False, f"{a['program']}: cannot be started")
        return ResVal(True, Q(done.returncode, units.DIMLESS))
    if fn == "run":
        limit = a["limit"].n if "limit" in a else DEFAULT_LIMIT_S
        return _run(a["program"], list(a.get("args") or []), a.get("input") or "", limit, a.get("folder") or "")
    if fn == "run_each":
        limit = a["limit"].n if "limit" in a else DEFAULT_LIMIT_S
        jobs = max(1, int(a["jobs"].n)) if "jobs" in a else 1
        runs = [list(r) for r in (a.get("runs") or [])]
        if jobs == 1 or len(runs) <= 1:
            return [_run(a["program"], r, "", limit) for r in runs]
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=min(jobs, len(runs))) as pool:
            return list(pool.map(lambda r: _run(a["program"], r, "", limit), runs))
    out = sys.stdout if fn == "print" else sys.stderr
    out.write(a["line"] + "\n")
    out.flush()
    return Q(len(a["line"]), units.DIMLESS)
