"""C libraries set up for Da Ponte (roadmap item 178j): the Da Ponte home's c/include and c/lib folders, which both
compilers search for every @native module (as /usr/local is searched), so a standard module names a library by
its name alone (`header: "<gmshc.h>", libraries: ["gmsh"]`) on every computer.

`daponte setup gmsh` fills them from the Gmsh that pip installs (pip install gmsh): its C header, its library, and,
on Windows, the import library MinGW links against (Gmsh ships it, as gmsh.dll.lib).

`daponte setup lapack` fills them with the OpenBLAS numpy ships (its LAPACK and BLAS), and Da Ponte's header for it
(runtime/vy_lapack.h), so the evaluator in Da Ponte's numeric worker makes the calls numpy makes, to the last digit;
on Windows, also an import library for the functions the header names (made by MinGW's dlltool).

`daponte setup mujoco` fills them with the MuJoCo the Python package ships (pip install mujoco): its headers, its
library, Da Ponte's header for it (runtime/vy_mujoco.h), and on Windows an import library made the same way, so the
evaluator in Da Ponte's simulation worker steps the MuJoCo the Python evaluator steps.

`daponte setup occt` places the headers of the Open CASCADE inside Gmsh's library (Gmsh exports it), downloaded for
the version Gmsh reports, in c/include/occt, and Da Ponte's header for it (runtime/vy_occt.h), so the evaluator in
Da Ponte's mesh worker triangulates parts as CadQuery does for the Python evaluator. Needs `daponte setup gmsh` first.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def home() -> Path:
    from .extensions import home as daponte_home

    return daponte_home() / "c"


def include() -> Path:
    return home() / "include"


def lib() -> Path:
    return home() / "lib"


def flags() -> list:
    """What g++ is given for the libraries set up here (nothing when none are)."""
    out = []
    if include().is_dir():
        out.append("-I" + include().as_posix())
    if (include() / "occt").is_dir():
        out.append("-I" + (include() / "occt").as_posix())
    if lib().is_dir():
        out.append("-L" + lib().as_posix())
    return out


def place(src: Path, dst: Path) -> None:
    """A file put in the folder: linked when it can be (Gmsh's library is about 90 MB), else copied."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if dst.stat().st_size == src.stat().st_size:
            return
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def setup_gmsh() -> list:
    """Gmsh's C API put where Da Ponte finds it; what was done, line by line. Raises LookupError when pip's Gmsh is
    not installed."""
    try:
        import gmsh  # noqa: PLC0415  (pip install gmsh)
    except (ImportError, OSError) as e:  # pragma: no cover  (depends on the computer)
        raise LookupError("Gmsh is not installed: pip install gmsh") from e
    version = str(getattr(gmsh, "__version__", ""))
    if version and not version.startswith("4."):
        raise LookupError(f'Gmsh {version} is installed; Da Ponte builds against Gmsh 4 (its C API changed in 5): '
                          f'pip install "gmsh<5"')
    library = Path(gmsh.libpath)
    candidates = [library.parent.parent / "include" / "gmshc.h", Path(sys.prefix) / "include" / "gmshc.h",
                  library.parent / "include" / "gmshc.h"]
    header = next((c for c in candidates if c.is_file()), None)
    if header is None:  # pragma: no cover
        raise LookupError(f"Gmsh's C header (gmshc.h) is not beside its library ({library})")
    place(header, include() / "gmshc.h")
    place(library, lib() / library.name)
    done = [f"gmshc.h -> {include()}", f"{library.name} -> {lib()}"]
    if sys.platform == "win32":
        imp = library.parent / "gmsh.dll.lib"
        if not imp.is_file():  # pragma: no cover
            raise LookupError(f"Gmsh's import library (gmsh.dll.lib) is not beside {library}")
        place(imp, lib() / "libgmsh.dll.a")
        done.append(f"libgmsh.dll.a -> {lib()}")
    elif library.name != "libgmsh.so":
        link = lib() / "libgmsh.so"
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(library.name)
        done.append(f"libgmsh.so -> {library.name}")
    return done


def gmsh_ready() -> bool:
    return (include() / "gmshc.h").is_file() and any(lib().glob("*gmsh*"))


# what vy_lapack.h calls, under the names numpy's OpenBLAS gives them (64-bit integers, a scipy_ prefix)
LAPACK_FUNCTIONS = ("scipy_dgesv_64_", "scipy_cblas_dgemm64_", "scipy_dgeev_64_", "scipy_dgelsd_64_", "scipy_dgesdd_64_",
                    "scipy_dpbsv_64_")


def setup_lapack() -> list:
    """numpy's OpenBLAS and Da Ponte's header for it put where Da Ponte finds them; what was done, line by line. Raises
    LookupError when numpy's OpenBLAS (or, on Windows, MinGW's dlltool) cannot be found."""
    import subprocess  # noqa: PLC0415

    try:
        import numpy  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover  (depends on the computer)
        raise LookupError("numpy is not installed: pip install numpy") from e
    root = Path(numpy.__file__).resolve().parent
    found = sorted([*(root.parent / "numpy.libs").glob("libscipy_openblas64_*"), *(root / ".dylibs").glob("libscipy_openblas64_*")])
    try:  # numpy on macOS uses Apple's Accelerate: there the same OpenBLAS comes from pip install scipy-openblas64
        import scipy_openblas64  # noqa: PLC0415

        found += sorted(Path(scipy_openblas64.get_lib_dir()).glob("libscipy_openblas64_*"))
    except ImportError:
        pass
    library = next((f for f in found if f.suffix in (".dll", ".so", ".dylib") or ".so." in f.name), None)
    if library is None:  # pragma: no cover
        raise LookupError(f"numpy's OpenBLAS (libscipy_openblas64_...) is not beside numpy ({root}); "
                          "on macOS, pip install scipy-openblas64")
    header = include() / "vy_lapack.h"  # always written afresh: Da Ponte's own header changes with Da Ponte
    header.parent.mkdir(parents=True, exist_ok=True)
    header.unlink(missing_ok=True)
    shutil.copy2(Path(__file__).resolve().parent / "runtime" / "vy_lapack.h", header)
    place(library, lib() / library.name)
    done = [f"vy_lapack.h -> {include()}", f"{library.name} -> {lib()}"]
    if sys.platform == "win32":
        dlltool = shutil.which("dlltool")
        if dlltool is None:  # pragma: no cover
            raise LookupError("MinGW's dlltool is not on the PATH (it comes with the g++ Da Ponte builds with)")
        definition = lib() / "vylapack.def"
        definition.write_text(f'LIBRARY "{library.name}"\nEXPORTS\n' + "".join(f + "\n" for f in LAPACK_FUNCTIONS),
                              encoding="utf-8")
        made = subprocess.run([dlltool, "-d", str(definition), "-l", str(lib() / "libvylapack.dll.a")], capture_output=True,
                              text=True)
        definition.unlink(missing_ok=True)
        if made.returncode != 0:  # pragma: no cover
            raise LookupError(f"dlltool could not make the import library: {made.stderr.strip()}")
        done.append(f"libvylapack.dll.a -> {lib()}")
    else:
        link = lib() / ("libvylapack.dylib" if library.suffix == ".dylib" else "libvylapack.so")
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(library.name)
        done.append(f"{link.name} -> {library.name}")
    return done


def current(header: str) -> bool:
    """Whether Da Ponte's own header for a library is placed and is this Da Ponte's (an older one may lack a function the
    worker calls; setting the library up again places it afresh)."""
    placed = include() / header
    ours = Path(__file__).resolve().parent / "runtime" / header
    if not placed.is_file():
        return False
    if placed.read_bytes() != ours.read_bytes():
        # Set up by an older Da Ponte: the header is only Da Ponte's own declarations, so put this Da Ponte's in its place
        # rather than leave the worker unbuilt until `daponte setup` is run again.
        try:
            tmp = placed.with_name(placed.name + f".{os.getpid()}.new")
            shutil.copyfile(ours, tmp)
            os.replace(tmp, placed)
        except OSError:
            return False
    return True


def lapack_ready() -> bool:
    return current("vy_lapack.h") and any(lib().glob("libvylapack*"))


def _import_library(name: str, library: Path, functions: tuple) -> str:
    """On Windows, the import library MinGW links against for these functions of a DLL (made by dlltool); elsewhere
    a link named for Da Ponte to the library itself. What was made."""
    import subprocess  # noqa: PLC0415

    if sys.platform == "win32":
        dlltool = shutil.which("dlltool")
        if dlltool is None:  # pragma: no cover
            raise LookupError("MinGW's dlltool is not on the PATH (it comes with the g++ Da Ponte builds with)")
        definition = lib() / f"{name}.def"
        definition.write_text(f'LIBRARY "{library.name}"\nEXPORTS\n' + "".join(f + "\n" for f in functions), encoding="utf-8")
        made = subprocess.run([dlltool, "-d", str(definition), "-l", str(lib() / f"lib{name}.dll.a")], capture_output=True,
                              text=True)
        definition.unlink(missing_ok=True)
        if made.returncode != 0:  # pragma: no cover
            raise LookupError(f"dlltool could not make the import library: {made.stderr.strip()}")
        return f"lib{name}.dll.a -> {lib()}"
    link = lib() / (f"lib{name}.dylib" if library.suffix == ".dylib" else f"lib{name}.so")
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(library.name)
    return f"{link.name} -> {library.name}"


# what vy_mujoco.h calls
MUJOCO_FUNCTIONS = ("mj_loadXML", "mj_step", "mj_forward", "mj_deleteModel", "mj_makeData", "mj_deleteData", "mj_name2id",
                    "mj_id2name", "mj_versionString", "mj_contactForce")


def setup_mujoco() -> list:
    """The MuJoCo the Python package ships, its headers and Da Ponte's header for it put where Da Ponte finds them; what
    was done, line by line. Raises LookupError when the mujoco package (or, on Windows, MinGW's dlltool) cannot be
    found."""
    try:
        import mujoco  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover  (depends on the computer)
        raise LookupError("MuJoCo is not installed: pip install mujoco") from e
    root = Path(mujoco.__file__).resolve().parent
    found = sorted([*root.glob("mujoco.dll"), *root.glob("libmujoco.so*"), *root.glob("libmujoco*.dylib")])
    library = next(iter(found), None)
    if library is None or not (root / "include" / "mujoco" / "mujoco.h").is_file():  # pragma: no cover
        raise LookupError(f"the mujoco package has no library and headers beside it ({root})")
    headers = include() / "mujoco"
    headers.mkdir(parents=True, exist_ok=True)
    for h in (root / "include" / "mujoco").glob("*.h"):
        place(h, headers / h.name)
    header = include() / "vy_mujoco.h"  # always written afresh: Da Ponte's own header changes with Da Ponte
    header.unlink(missing_ok=True)
    shutil.copy2(Path(__file__).resolve().parent / "runtime" / "vy_mujoco.h", header)
    place(library, lib() / library.name)
    return [f"mujoco/*.h -> {include()}", f"vy_mujoco.h -> {include()}", f"{library.name} -> {lib()}",
            _import_library("vymujoco", lib() / library.name, MUJOCO_FUNCTIONS)]


def mujoco_ready() -> bool:
    return current("vy_mujoco.h") and any(lib().glob("libvymujoco*"))


def occt_version() -> str:
    """The version of the Open CASCADE inside pip's Gmsh, as Gmsh reports it (e.g. 7.8.1)."""
    import re  # noqa: PLC0415

    try:
        import gmsh  # noqa: PLC0415
    except (ImportError, OSError) as e:  # pragma: no cover
        raise LookupError("Gmsh is not installed: pip install gmsh") from e
    started = not gmsh.isInitialized()
    if started:
        gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        info = gmsh.option.getString("General.BuildInfo")
    finally:
        if started:
            gmsh.finalize()
    found = re.search(r"OCC version: (\d+)\.(\d+)\.(\d+)", info)
    if found is None:  # pragma: no cover
        raise LookupError("this Gmsh was built without Open CASCADE")
    return ".".join(found.groups())


def setup_occt() -> list:
    """The headers of the Open CASCADE inside Gmsh's library (downloaded once, for the version Gmsh reports) and
    Da Ponte's header for it put where Da Ponte finds them; what was done, line by line. Raises LookupError when Gmsh is
    not set up or the headers cannot be downloaded."""
    if not gmsh_ready():
        raise LookupError("set up Gmsh first: daponte setup gmsh")
    folder = include() / "occt"
    stamp = folder / ".daponte-occt-version"  # not VERSION: on macOS that is <version>
    done = []
    if sys.platform.startswith("linux"):
        # Gmsh's Linux builds hide the Open CASCADE inside them, so the CAD worker links the system's own
        # (Ubuntu: apt install libocct-modeling-algorithms-dev libocct-data-exchange-dev) and hands shapes to Gmsh
        # as BREP files (vy_occt.h).
        system = Path(OCCT_SYSTEM_HEADERS)
        if not (system / "Standard_Version.hxx").is_file():
            raise LookupError(f"Open CASCADE's headers are not in {system}: on Ubuntu, apt install "
                              "libocct-modeling-algorithms-dev libocct-modeling-data-dev libocct-foundation-dev "
                              "libocct-data-exchange-dev")
        if folder.is_symlink() or folder.is_file():
            folder.unlink()
        else:
            shutil.rmtree(folder, ignore_errors=True)
        folder.symlink_to(system, target_is_directory=True)
        done.append(f"Open CASCADE's headers ({system}) -> {folder}")
    else:
        done += _occt_downloaded(folder, stamp)
    (lib() / "libvyocct.a").unlink(missing_ok=True)
    (lib() / "libvyocct.so").unlink(missing_ok=True)
    lib().mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("linux"):
        (lib() / "libvyocct.so").write_text(OCCT_LINKER_SCRIPT, encoding="utf-8")
        done.append(f"libvyocct.so (the system's Open CASCADE) -> {lib()}")
    else:
        (lib() / "libvyocct.a").write_bytes(b"!<arch>\n")  # nothing to add: Gmsh's library holds Open CASCADE
    header = include() / "vy_occt.h"  # always written afresh: Da Ponte's own header changes with Da Ponte
    header.unlink(missing_ok=True)
    shutil.copy2(Path(__file__).resolve().parent / "runtime" / "vy_occt.h", header)
    return done + [f"vy_occt.h -> {include()}"]


# Where Ubuntu keeps Open CASCADE's headers, and the libraries the CAD worker uses from it, as a GNU linker script
# that `-lvyocct` reads.
OCCT_SYSTEM_HEADERS = "/usr/include/opencascade"
OCCT_LIBRARIES = ["TKernel", "TKMath", "TKG2d", "TKG3d", "TKGeomBase", "TKBRep", "TKGeomAlgo", "TKTopAlgo", "TKPrim",
                  "TKBO", "TKBool", "TKHLR", "TKFillet", "TKOffset", "TKFeat", "TKShHealing", "TKMesh", "TKXSBase",
                  "TKDE", "TKDESTEP", "TKCDF", "TKLCAF", "TKCAF", "TKXCAF"]  # the last four: a STEP file's assembly tree
OCCT_LINKER_SCRIPT = "INPUT(" + " ".join("-l" + n for n in OCCT_LIBRARIES) + ")\n"


def _occt_downloaded(folder: Path, stamp: Path) -> list:
    """The headers of the Open CASCADE inside Gmsh's library, downloaded once for the version Gmsh reports."""
    import tarfile  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    version = occt_version()
    done = []
    if not (stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == version):
        url = f"https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V{version.replace('.', '_')}.tar.gz"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / "occt.tar.gz"
            try:
                urllib.request.urlretrieve(url, archive)
            except OSError as e:  # pragma: no cover  (no network)
                raise LookupError(f"could not download Open CASCADE {version}'s headers ({url}): {e}") from e
            with tarfile.open(archive) as tar:
                for member in tar:
                    name = Path(member.name)
                    if member.isfile() and "src" in name.parts and name.suffix in (".hxx", ".lxx", ".gxx", ".pxx"):
                        source = tar.extractfile(member)
                        (folder / name.name).write_bytes(source.read())
        stamp.write_text(version + "\n", encoding="utf-8")
        done.append(f"Open CASCADE {version}'s headers -> {folder}")
    return done


def occt_ready() -> bool:
    linked = (lib() / ("libvyocct.so" if sys.platform.startswith("linux") else "libvyocct.a")).is_file()
    return current("vy_occt.h") and (include() / "occt" / "Standard_Version.hxx").is_file() and linked and gmsh_ready()


LIBRARIES = {"gmsh": setup_gmsh, "lapack": setup_lapack, "mujoco": setup_mujoco, "occt": setup_occt}
