"""std.tool: outside tools run from a constant, for drivers written in Da Ponte (roadmap item 178i).

    import std.tool as tool;

    fn lint(top: Text, sources: Array<File>) -> Bool {
        const r = tool.run("verilator", args: ["--lint-only", "--top-module", top] + names(sources),
                           files: sources, linux: true);
        return match r { ok(run) => run.status == 0, err(why) => false };
    }

A `File` is a file the source names: a text literal given where a `File` is expected (a parameter, or a list of
them) is the file at that path next to the source that wrote it, checked when the source is checked
(ASSET_NOT_FOUND, ASSET_OUTSIDE_ROOTS) and hashed by builds, like a recording or a STEP file. Only a literal
becomes a File, so a build always knows every file a constant reads.

`tool.run` runs a program in a new, empty folder holding the given files (by their names), and the `write:` texts
written as files there; when it ends, the files named in `read:` are read back (`.files`, a Map from name to text;
one the program did not write is absent). It is worked out from those inputs alone, so unlike `std.io` it may be
called from a constant: the same inputs give the same run, and a run is not repeated within one evaluation. With
`linux: true` the program runs on Linux: under WSL on Windows (`wsl --cd <folder> --exec <program> ...`), directly
on Linux. Its arguments reach it as written (no shell). The result is a Result: an `err` when the program cannot be
started, or runs past its `limit:` (10 minutes when none is given) and is stopped with everything it started.

`tool.found(program, linux:)` says whether the program is there to run; `tool.read(file)` is a File's text.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import typesys as T

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "run": (("program", "text", True), ("args", "any", False), ("files", "any", False), ("write", "any", False),
            ("read", "any", False), ("limit", "time", False), ("linux", "bool", False)),
    "found": (("program", "text", True), ("linux", "bool", False)),
    "read": (("file", "any", True),),
}
DEFAULT_LIMIT_S = 600.0
T.OPAQUE_MEMBERS["ToolRun"] = {"status": T.INT, "output": T.TEXT, "errors": T.TEXT,
                               "files": T.DictType(T.TEXT, T.TEXT)}
T.OPAQUE_MEMBERS["File"] = {"name": T.TEXT}
T.NAMEABLE_OPAQUE.update({"ToolRun", "File"})
FILE = T.OpaqueType("File")


def is_file_type(t) -> bool:
    return isinstance(t, T.OpaqueType) and t.kind == "File"


class FileVal:
    """A file a source names: where it is, and a digest of what it holds (what builds and caches key on)."""

    def __init__(self, path: str):
        self.path = path
        self.name = os.path.basename(path)
        with open(path, "rb") as f:
            self.digest = hashlib.sha256(f.read()).hexdigest()

    def daponte_member(self, name: str):
        if name == "name":
            return self.name
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"File({self.name})"

    def daponte_key(self):
        return ("file", self.name, self.digest)

    def __eq__(self, other):
        return isinstance(other, FileVal) and self.name == other.name and self.digest == other.digest

    def __hash__(self):
        return hash((self.name, self.digest))


class ToolRun:
    def __init__(self, status: int, output: str, errors: str, files: dict):
        self.status, self.output, self.errors, self.files = status, output, errors, files

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import MapVal, Q

        if name == "status":
            return Q(self.status, units.DIMLESS)
        if name == "files":
            return MapVal({("text", k): (k, v) for k, v in self.files.items()})
        return getattr(self, name)

    def daponte_fmt(self) -> str:
        return f"ToolRun(status: {self.status})"

    def daponte_key(self):
        return ("toolrun", self.status, self.output, self.errors, tuple(sorted(self.files.items())))


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def want(key, ok, what):
        if key in bound and not ok(bound[key][1]):
            ck.diags.error("TYPE_MISMATCH", f"tool.{fn}: '{key}' must be {what}, found {bound[key][1]}",
                           bound[key][0].span)
            return False
        return True

    def texts(t):
        return isinstance(t, T.ArrayType) and (t.elem is None or isinstance(t.elem, T.TextType))

    if fn == "read":
        return T.TEXT if want("file", is_file_type, "a File") else T.ERROR
    if fn == "found":
        return T.BOOL
    ok = (want("args", texts, "a list of Text")
          and want("files", lambda t: isinstance(t, T.ArrayType) and (t.elem is None or is_file_type(t.elem)),
                   "a list of File")
          and want("write", lambda t: isinstance(t, T.DictType) and isinstance(t.key, T.TextType)
                   and isinstance(t.value, T.TextType), "a Map<Text, Text> of file names and contents")
          and want("read", texts, "a list of file names"))
    return T.ResultType(T.OpaqueType("ToolRun"), T.TEXT) if ok else T.ERROR


def _linux_prefix() -> list | None:
    if sys.platform == "win32":
        return ["wsl"] if shutil.which("wsl") else None
    return []


_FOUND: dict = {}
_RUNS: dict = {}


def found(program: str, linux: bool) -> bool:
    key = (program, linux)
    if key not in _FOUND:
        if not linux or sys.platform != "win32":
            _FOUND[key] = shutil.which(program) is not None
        else:
            pre = _linux_prefix()
            try:
                r = subprocess.run(pre + ["--exec", "sh", "-c", 'command -v "$1"', "sh", program],
                                   capture_output=True, text=True, timeout=60) if pre is not None else None
                _FOUND[key] = r is not None and r.returncode == 0 and r.stdout.strip() != ""
            except (OSError, subprocess.TimeoutExpired):
                _FOUND[key] = False
    return _FOUND[key]


def run(program: str, args: list, files: list, write: dict, read: list, limit: float, linux: bool):
    """(True, ToolRun) or (False, why): the program run in a new folder, as the module's docstring says."""
    from .std_io import _stop_tree

    if not limit > 0:
        return False, f"{program}: the time limit must be longer than nothing"
    names = [f.name for f in files] + list(write)
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        return False, f"{program}: two of its files are named '{twice[0]}'"
    bad = [n for n in names + list(read) if not n or "/" in n or "\\" in n or n in (".", "..")]
    if bad:
        return False, f"{program}: '{bad[0]}' is not a file name (a name, without folders)"
    key = (program, tuple(args), tuple(f.daponte_key() for f in files), tuple(write.items()), tuple(read), linux)
    if key in _RUNS:
        return _RUNS[key]
    with tempfile.TemporaryDirectory(prefix="daponte-tool-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        for f in files:
            shutil.copyfile(f.path, work / f.name)
        for name, text in write.items():
            (work / name).write_bytes(text.encode("utf-8"))
        streams = work.parent / (work.name + ".streams")
        streams.mkdir()
        try:
            if linux:
                pre = _linux_prefix()
                if pre is None:
                    return False, f"{program}: Linux programs need WSL on Windows, and it is not installed"
                cmd = pre + ["--cd", str(work), "--exec", program, *args] if pre else [program, *args]
            else:
                cmd = [program, *args]
            (streams / "in").write_bytes(b"")
            with open(streams / "in", "rb") as fin, open(streams / "out", "wb") as fout, \
                    open(streams / "err", "wb") as ferr:
                extra = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
                         else {"start_new_session": True})
                try:
                    proc = subprocess.Popen(cmd, stdin=fin, stdout=fout, stderr=ferr, cwd=work, **extra)
                except OSError:
                    return False, f"{program}: cannot be started"
                try:
                    status = proc.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    _stop_tree(proc)
                    return False, f"{program}: did not finish within its time limit, and was stopped"
            out = (streams / "out").read_bytes().decode("utf-8", errors="replace")
            err = (streams / "err").read_bytes().decode("utf-8", errors="replace")
        finally:
            shutil.rmtree(streams, ignore_errors=True)
        got = {}
        for name in read:
            p = work / name
            if p.is_file():
                got[name] = p.read_bytes().decode("utf-8", errors="replace")
    if linux and sys.platform == "win32" and status == 1 and not out and "--exec" in cmd and \
            ("No such file" in err or "not found" in err.lower()) and not found(program, True):
        result = (False, f"{program}: cannot be started")
    else:
        result = (True, ToolRun(status, out, err, got))
    _RUNS[key] = result
    return result


def call(ev, fn: str, e, env, owner):
    from .evaluator import MapVal, ResVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "read":
        with open(a["file"].path, "rb") as f:
            return f.read().decode("utf-8", errors="replace")
    linux = bool(a.get("linux", False))
    if fn == "found":
        return found(a["program"], linux)
    write = a.get("write")
    write = {k: v for k, v in write.entries.values()} if isinstance(write, MapVal) else {}
    limit = a["limit"].n if "limit" in a else DEFAULT_LIMIT_S
    ok, value = run(a["program"], list(a.get("args") or []), list(a.get("files") or []), write,
                    list(a.get("read") or []), limit, linux)
    return ResVal(ok, value)
