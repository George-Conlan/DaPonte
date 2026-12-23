"""What a Da Ponte source needs that a computer may not have: the optional backends (@cad, @sim) and the outside tools
some standard libraries run (PrusaSlicer for std.print3d, MuJoCo for kin.walk, Gmsh and CalculiX for std.fea, OpenFOAM for std.cfd, the chip
tools for std.chip, KiCad's libraries for std.schematic). The test runner skips an example that needs one this computer lacks, and the
tests skip such a source, saying which."""

from __future__ import annotations

import re


def _fea() -> bool:
    from daponte import std_fea

    return std_fea.available()[0]


def _cfd() -> bool:
    from daponte import std_cfd

    return std_cfd.available()[0]


def _chip() -> bool:
    from daponte.std_tool import found

    return all(found(t, True) for t in ("yosys", "iverilog", "vvp", "sta", "verilator"))


def _kicad() -> bool:
    from daponte import kicad_lib

    return kicad_lib.kicad_share() is not None


def _board_symbols_missing(text: str) -> list[str]:
    """The boards a wiring schematic (sch.robot) of this source may draw whose KiCad symbol is not installed (some,
    such as the Pico's, are in vendor libraries)."""
    from daponte import kicad_lib
    from daponte.schematic_robot import BOARDS

    libs = kicad_lib.Libraries()
    out = []
    for key, (symbol, _footprint) in BOARDS.items():
        if re.search(r"\b" + re.escape(key) + r"\b", text):
            try:
                libs.symbol(symbol)
            except kicad_lib.LibraryError:
                out.append(key)
    return out


def _slicer() -> bool:
    from daponte import std_print3d

    return std_print3d.slicer_path() is not None


LIBRARIES = {"std.print3d": _slicer, "std.fea": _fea, "std.cfd": _cfd, "std.chip": _chip, "std.schematic": _kicad}


def missing(text: str) -> list[str]:
    """What this source (all its files' text) needs that is not here: "cad", "sim" or a library's name."""
    from daponte.annotations import NEEDS_BACKEND, is_supported

    used = set(re.findall(r"@(\w+)", text))
    out = sorted(name for name in NEEDS_BACKEND if name in used and not is_supported(name))
    for lib, here in LIBRARIES.items():
        if re.search(r"import\s+" + re.escape(lib) + r"\b", text) and not here():
            out.append(lib)
    if "std.schematic" not in out and re.search(r"\.robot\(", text):
        out += [f"KiCad's {key} symbol" for key in _board_symbols_missing(text)]
    if re.search(r"\.walk\(", text) and "sim" not in out and not is_supported("sim"):
        out.append("sim")  # kin.walk simulates the gait in MuJoCo, outside any @sim module
    return out


def said(names: list[str]) -> str:
    return "needs " + ", ".join(n if n.startswith("std.") else "@" + n for n in names)
