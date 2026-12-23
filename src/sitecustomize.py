"""Records what a test job reads, for tests/run_all.py's skip cache. Inert unless DAPONTE_TRACE_DIR is set.

Python loads this module at start-up when src/ is on PYTHONPATH (as every test and its child processes have it).
With DAPONTE_TRACE_DIR set, each process writes one line per thing it depends on, to <dir>/<pid>.txt:

    f <path>      a file it opened for reading (a cached .pyc counts as its .py)
    d <path>      a folder it listed (a glob over examples/ sees a new example)
    n <path>      a .dp program it handed to the native compiler, and every module that program imports
    x <reason>    something it cannot vouch for (a child process started without this tracer): never cache
"""
import os
import sys

_DIR = os.environ.get("DAPONTE_TRACE_DIR")

if _DIR:
    import re

    _seen: set = set()
    _busy = [False]
    _out = open(os.path.join(_DIR, f"{os.getpid()}.txt"), "a", encoding="utf-8", buffering=1)
    _IMPORT = re.compile(r"^\s*import\s+(std|self)\.([A-Za-z0-9_.]+)", re.M)
    _STD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "daponte", "stdlib")

    def _note(kind: str, path: str) -> None:
        key = kind + " " + path
        if key not in _seen:
            _seen.add(key)
            _out.write(key + "\n")

    def _native_program(path: str) -> None:
        """A .dp file the native compiler will read, with the modules it imports (read natively, unseen here)."""
        todo = [os.path.abspath(path)]
        while todo:
            p = todo.pop()
            if ("n " + p) in _seen or not os.path.isfile(p):
                continue
            _note("n", p)
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
            except OSError:
                continue
            here = os.path.dirname(p)
            for root, name in _IMPORT.findall(text):
                rel = name.split(".")
                if root == "std":
                    base = os.path.join(_STD, *rel)
                    todo += [base + ".dp", os.path.join(base, "mod.dp")]
                else:
                    todo += [os.path.join(here, *rel) + ".dp"]
            for f in os.listdir(here):  # a package's other files (daponte.toml, siblings) are read by the package loader
                if f.endswith((".dp", ".toml")):
                    _note("f", os.path.join(here, f))

    def _hook(event: str, args) -> None:
        if _busy[0]:
            return
        if event == "open":
            path, mode, flags = args
            if not isinstance(path, str):
                return
            if isinstance(mode, str):
                if any(c in mode for c in "wax+"):
                    return
            elif isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR):
                return
            _busy[0] = True
            try:
                p = os.path.abspath(path)
                if os.sep + "__pycache__" + os.sep in p and p.endswith(".pyc"):
                    folder, name = os.path.split(p)
                    p = os.path.join(os.path.dirname(folder), name.split(".")[0] + ".py")
                _note("f", p)
            finally:
                _busy[0] = False
        elif event in ("os.listdir", "os.scandir"):
            path = args[0] if args else None
            if isinstance(path, (str, os.PathLike)):
                _busy[0] = True
                try:
                    _note("d", os.path.abspath(os.fspath(path)))
                finally:
                    _busy[0] = False
        elif event == "subprocess.Popen":
            executable, argv, _cwd, env = args
            _busy[0] = True
            try:
                parts = [os.fspath(a) for a in (argv if isinstance(argv, (list, tuple)) else [argv or ""])
                         if isinstance(a, (str, os.PathLike))]
                exe = os.path.basename(os.fspath(executable or (parts[0] if parts else ""))).lower()
                if exe.startswith("python"):
                    src = os.path.dirname(os.path.abspath(__file__))
                    paths = [os.path.abspath(p) for p in (env or {}).get("PYTHONPATH", "").split(os.pathsep) if p]
                    if (env is not None and ("DAPONTE_TRACE_DIR" not in env or src not in paths)) or "-I" in parts:
                        _note("x", "python child without the tracer: " + " ".join(parts[:4]))
                else:
                    for a in parts:
                        if a.endswith(".dp"):
                            _native_program(os.path.join(_cwd or os.getcwd(), a) if not os.path.isabs(a) else a)
            except Exception as e:  # never break the program being traced
                _note("x", f"tracer: {e!r}")
            finally:
                _busy[0] = False

    sys.addaudithook(_hook)
