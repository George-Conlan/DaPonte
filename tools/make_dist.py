"""Lay out Da Ponte on its own, for a release (roadmap item 180): the native compiler, its standard library and runtime,
and the workers with the libraries they load, in one folder that runs with no Python.

    python tools/make_dist.py OUT_FOLDER [--zip] [--complete]

--complete fails when a worker is left out, so a release never ships without its CAD (Linux's did from 0.7.0 to 0.8.1).

This is stage 0: Python builds the compiler written in Da Ponte (which then builds itself and the workers), on the
machine making the release. Set up Gmsh, LAPACK, MuJoCo and Open CASCADE's headers first (daponte setup gmsh|lapack|
mujoco|occt) so the workers are built. Gmsh itself is not shipped (it is GPL): `daponte setup gmsh` fetches it from
gmsh.info and places the CAD and mesh workers beside it. LAPACK (OpenBLAS) and MuJoCo are shipped beside the workers.

    daponte(.exe)   stdlib/   runtime/   workers/   LICENSE   README.txt
"""

from __future__ import annotations

import platform
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from daponte import __version__, clibs, native  # noqa: E402

WORKERS = (("numwork", native.num_worker), ("simwork", native.sim_worker), ("cadwork", native.cad_worker),
           ("meshwork", native.mesh_worker))


def shared(p: Path) -> bool:
    n = p.name
    return p.is_file() and (n.endswith(".dll") or ".so" in n or n.endswith(".dylib")) and "gmsh" not in n and "vyocct" not in n


def linked_occt(exe: Path) -> list[Path]:
    """On Linux, the system's Open CASCADE libraries a CAD worker loads (ldd), and the TBB they load, to ship beside
    it: Gmsh's Linux builds hide their own Open CASCADE, so the worker links the system's (daponte setup occt)."""
    if not sys.platform.startswith("linux"):
        return []
    import subprocess  # noqa: PLC0415

    out = subprocess.run(["ldd", str(exe)], capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        parts = line.split("=>")
        name = parts[0].strip()
        if len(parts) == 2 and (name.startswith("libTK") or name.startswith("libtbb")):
            where = parts[1].split("(")[0].strip()
            if where and Path(where).is_file():
                found.append(Path(where))
    return found


def system() -> str:
    s = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    m = platform.machine().lower()
    return f"{s}-{'arm64' if m in ('arm64', 'aarch64') else 'x64'}"


def main(argv: list[str]) -> int:
    out = Path(argv[0]).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    compiler = native.compiler(log)
    shutil.copy2(compiler, out / compiler.name)
    shutil.copytree(native.STDLIB, out / "stdlib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(native.RUNTIME, out / "runtime", ignore=shutil.ignore_patterns("__pycache__", "*.py"))
    workers = out / "workers"
    workers.mkdir()
    left_out = []
    for name, make in WORKERS:
        try:
            exe = make(log)
        except Exception as e:  # noqa: BLE001  (a worker that does not build here is left out, and said)
            left_out.append(name)
            said = [l for l in str(e).splitlines() if "error" in l.lower()][:12] or str(e).splitlines()[-1:]
            print(f"note: {name} does not build here, so it is left out:", *("  " + l[:400] for l in said), sep="\n", file=sys.stderr)
            continue
        if exe is None:
            print(f"note: {name} is not built here (its library is not set up), so it is left out", file=sys.stderr)
            left_out.append(name)
            continue
        shutil.copy2(exe, workers / exe.name)
        for f in linked_occt(exe):
            if not (workers / f.name).exists():
                shutil.copy2(f.resolve(), workers / f.name)
    # the libraries the workers load (not Gmsh): beside the compiler on Windows, in the Da Ponte home's c/lib elsewhere
    for folder in (compiler.parent, clibs.lib()):
        for f in folder.iterdir() if folder.is_dir() else ():
            if shared(f) and not (workers / f.name).exists():
                shutil.copy2(f.resolve(), workers / f.name)
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE")
    (out / "README.txt").write_text(
        f"Da Ponte {__version__}\n\n"
        "Put this folder anywhere and add it to your PATH, then:\n\n"
        "    daponte eval my_robot.dp\n"
        "    daponte --help\n\n"
        "CAD (@cad, std.cad) needs Gmsh, fetched once with:  daponte setup gmsh\n"
        "Building programs (daponte run, daponte compile --program) needs a C++ compiler: g++ or clang.\n\n"
        "Documentation and examples: https://github.com/George-Conlan/DaPonte\n", encoding="utf-8", newline="\n")
    print(out)
    if "--zip" in argv:
        archive = out.parent / f"daponte-{__version__}-{system()}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    info = zipfile.ZipInfo.from_file(f, f"daponte/{f.relative_to(out).as_posix()}")
                    info.compress_type = zipfile.ZIP_DEFLATED
                    z.writestr(info, f.read_bytes())  # from_file keeps the mode, so the programs stay executable
        print(archive)
    if left_out and "--complete" in argv:
        print(f"error: a release needs every worker, and this one lacks {', '.join(left_out)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
