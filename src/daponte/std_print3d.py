"""std.print3d: 3D printing through a pinned slicer (spec 10.7; roadmap item 59).

Inside `@fabricate(process: print3d)`:

    import std.print3d as p3;
    const mk4 = p3.printer(name: "bench printer", bed: [250 mm, 210 mm, 220 mm], nozzle: 0.4 mm);
    const petg = p3.settings(material: "PETG", layer: 0.2 mm, walls: 3, infill: 0.25);
    export const bracket = p3.job(part: parts.bracket, printer: mk4, settings: petg);

Evaluation checks printability on the design itself: the part must fit the build volume as oriented
(PRINT_TOO_LARGE otherwise), and faces steeper than `max_overhang` (default 45° from vertical) that do
not sit on the bed are measured as unsupported overhang. `daponte build` writes the part's STL, a slicer
config generated from these settings, and the G-code from PrusaSlicer's command line. The slicer and
its version are part of the build's cache key (spec 10.7: slicer, version and settings contribute to
the job revision). Without PrusaSlicer, evaluation still works and the build says what is missing.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "printer": (("name", "text", True), ("bed", "length3", True), ("nozzle", "length", False)),
    "settings": (("material", "print_material", True), ("layer", "length", False), ("walls", "count", False),
                 ("infill", "scalar", False), ("supports", "bool", False)),
    "job": (("part", "part", True), ("printer", "printer", True), ("settings", "print_settings", True),
            ("max_overhang", "angle", False)),
    # a build worked out in Da Ponte (std.lpbf, or your own): the part as it stands on the plate, written as 3MF, and
    # its build sheet
    "build": (("part", "part", True), ("sheet", "text", True), ("hours", "time", True)),
}

# temperatures (°C nozzle, bed) and density (g/cm³): typical starting values, recorded in the config
MATERIALS = {"PLA": (210, 60, 1.24), "PETG": (240, 80, 1.27), "ABS": (250, 100, 1.05), "ASA": (255, 100, 1.07),
             "PA12": (260, 90, 1.01), "TPU": (230, 50, 1.21)}


@dataclass
class PrinterVal:
    name: str
    bed: tuple  # mm x, y, z
    nozzle: float  # mm


@dataclass
class SettingsVal:
    material: str
    layer: float  # mm
    walls: int
    infill: float  # 0..1
    supports: bool


@dataclass
class PrintJobVal:
    part: object  # PartVal
    printer: PrinterVal
    settings: SettingsVal
    max_overhang_deg: float
    size: tuple  # mm
    overhang_mm2: float
    report: str

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "overhang_area":
            return Q(self.overhang_mm2 / 1e6, units.dim(L=2), None, units.parse("mm^2"))
        if name == "fits":
            return True
        if name == "report":
            return self.report
        raise AttributeError(name)


@dataclass
class PrintBuildVal:
    """p3.build(part:, sheet:, hours:): a build planned by Da Ponte code, written as the part's 3MF and its sheet."""

    part: object  # PartVal, as it stands on the plate
    sheet: str
    hours: float

    @property
    def report(self) -> str:
        return f"powder-bed build, about {self.hours:.1f} h"

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "hours":
            return Q(self.hours * 3600.0, units.dim(T=1), None, units.parse("h"))
        if name == "sheet":
            return self.sheet
        raise AttributeError(name)

    def __str__(self) -> str:
        return f"PrintBuild({self.report})"


def _register_members() -> None:
    T.OPAQUE_MEMBERS["PrintJob"] = {"overhang_area": T.QType(units.dim(L=2)), "fits": T.BOOL, "report": T.TEXT}
    T.OPAQUE_MEMBERS["PrintBuild"] = {"hours": T.QType(units.dim(T=1)), "sheet": T.TEXT}
    T.NAMEABLE_OPAQUE.add("PrintBuild")  # so a library written in Da Ponte (std.lpbf) can return one


_register_members()


def slicer_path() -> str | None:
    env = os.environ.get("DAPONTE_SLICER")
    if env:
        return env if Path(env).exists() else None
    for cand in ("prusa-slicer-console", "prusa-slicer", "PrusaSlicer"):
        found = shutil.which(cand)
        if found:
            return found
    for p in (r"C:\Program Files\Prusa3D\PrusaSlicer\prusa-slicer-console.exe",
              "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"):
        if Path(p).exists():
            return p
    return None


def slicer_version() -> str | None:
    exe = slicer_path()
    if exe is None:
        return None
    try:
        out = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = out.strip().splitlines()[0] if out.strip() else "unknown"
    return first.split(" ")[0]  # e.g. "PrusaSlicer-2.9.7"


def overhang_area(part, max_overhang_deg: float) -> float:
    """mm² of downward faces steeper than allowed that do not rest on the bed (the part's lowest plane)."""
    verts, tris = part.shape.val().copy().tessellate(0.05, 0.2)
    zmin = min(v.z for v in verts)
    limit = math.cos(math.radians(max_overhang_deg))  # normal within this of straight down
    total = 0.0
    for a, b, c in tris:
        p, q, r = verts[a], verts[b], verts[c]
        u, w = q - p, r - p
        n = u.cross(w)
        area = n.Length / 2
        if area < 1e-12:
            continue
        nz = n.z / n.Length
        on_bed = max(p.z, q.z, r.z) < zmin + 1e-3
        if nz < -limit and not on_bed:
            total += area
    return total


def make_job(part, printer: PrinterVal, settings: SettingsVal, max_overhang: float) -> PrintJobVal:
    from .std_mechanics import MechError

    x, y, z = part.bbox_mm()
    bx, by, bz = printer.bed
    if x > bx + 1e-6 or y > by + 1e-6 or z > bz + 1e-6:
        raise MechError("PRINT_TOO_LARGE", f"the part ({x:.4g} × {y:.4g} × {z:.4g} mm) does not fit "
                        f"{printer.name}'s build volume ({bx:.4g} × {by:.4g} × {bz:.4g} mm) as oriented",
                        help="rotate or split the part, or use a larger printer")
    over = overhang_area(part, max_overhang)
    lines = [f"{x:.4g} × {y:.4g} × {z:.4g} mm on {printer.name} ({bx:.4g} × {by:.4g} × {bz:.4g} mm)",
             f"{settings.material}, {settings.layer:g} mm layers, {settings.walls} walls, "
             f"{settings.infill * 100:.3g}% infill, supports {'on' if settings.supports else 'off'}"]
    if over > 0.5:
        lines.append(f"warning: {over:.4g} mm² of overhang steeper than {max_overhang:g}° from vertical"
                     + ("" if settings.supports else " and supports are off: those faces will sag or fail"))
    else:
        lines.append(f"no overhang steeper than {max_overhang:g}° from vertical")
    return PrintJobVal(part, printer, settings, max_overhang, (x, y, z), over, "; ".join(lines))


def config_ini(job: PrintJobVal) -> str:
    p, s = job.printer, job.settings
    nozzle_t, bed_t, density = MATERIALS[s.material]
    bx, by, bz = p.bed
    return "\n".join([
        "# generated by Da Ponte from the print job's settings; the slicer reads only this file",
        f"bed_shape = 0x0,{bx:g}x0,{bx:g}x{by:g},0x{by:g}",
        f"max_print_height = {bz:g}",
        f"nozzle_diameter = {p.nozzle:g}",
        f"layer_height = {s.layer:g}",
        f"first_layer_height = {s.layer:g}",
        f"perimeters = {s.walls}",
        f"fill_density = {s.infill * 100:g}%",
        f"filament_type = {s.material}",
        f"filament_density = {density:g}",
        f"temperature = {nozzle_t}",
        f"first_layer_temperature = {nozzle_t}",
        f"bed_temperature = {bed_t}",
        f"first_layer_bed_temperature = {bed_t}",
        f"support_material = {1 if s.supports else 0}",
        "gcode_flavor = marlin2",
    ]) + "\n"


def slice_job(job: PrintJobVal, stem: Path) -> tuple[list, str]:
    """Write STL, config and G-code. Returns (files, summary). Raises MechError when the slicer is missing."""
    from .std_cad import export
    from .std_mechanics import MechError

    exe = slicer_path()
    if exe is None:
        raise MechError("BACKEND_MISSING", "PrusaSlicer is not installed, so this print job cannot be sliced",
                        help="install PrusaSlicer, or set DAPONTE_SLICER to its command-line executable")
    stl = export(job.part, stem, ("stl",))[0]
    ini = stem.with_suffix(".slicer.ini")
    ini.write_text(config_ini(job), encoding="utf-8", newline="\n")  # the same bytes on every system
    gcode = stem.with_suffix(".gcode")
    proc = subprocess.run([exe, "--export-gcode", "--load", str(ini), "--output", str(gcode), str(stl)],
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0 or not gcode.exists():
        raise MechError("BACKEND_FAILED", "the slicer failed: " + (proc.stderr or proc.stdout).strip()[-400:])
    text = gcode.read_text(encoding="utf-8", errors="replace")
    time = next((ln.split("=", 1)[1].strip() for ln in text.splitlines()
                 if ln.startswith("; estimated printing time (normal mode)")), "unknown")
    grams = next((ln.split("=", 1)[1].strip() for ln in text.splitlines()
                  if ln.startswith("; total filament used [g]")), "unknown")
    return [stl, ini, gcode], f"about {time}, {grams} g of {job.settings.material} ({slicer_version()})"


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    return {"printer": T.OpaqueType("Printer"), "settings": T.OpaqueType("PrintSettings"),
            "job": T.OpaqueType("PrintJob"), "build": T.OpaqueType("PrintBuild")}[fn]


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "printer":
            bed = tuple(v.n * 1000 for v in a["bed"])
            nozzle = a["nozzle"].n * 1000 if "nozzle" in a else 0.4
            if min(bed) <= 0 or nozzle <= 0:
                raise MechError("PRINT_SETUP_INVALID", "the build volume and nozzle must be positive")
            return PrinterVal(a["name"], bed, nozzle)
        if fn == "settings":
            layer = a["layer"].n * 1000 if "layer" in a else 0.2
            walls = int(a["walls"].n) if "walls" in a else 3
            infill = a["infill"].n if "infill" in a else 0.2
            if not 0.04 <= layer <= 1.0 or walls < 1 or not 0 <= infill <= 1:
                raise MechError("PRINT_SETUP_INVALID", "layer must be 0.04 to 1 mm, walls at least 1, and infill a "
                                "fraction from 0 to 1 (0.2 is 20%)")
            return SettingsVal(a["material"], layer, walls, infill, bool(a.get("supports", False)))
        if fn == "build":
            hours = a["hours"].n / 3600.0
            if hours < 0:
                raise MechError("PRINT_SETUP_INVALID", "a build's time cannot be negative")
            return PrintBuildVal(a["part"], a["sheet"], hours)
        part = a["part"]
        if a["settings"].layer > a["printer"].nozzle * 0.8:
            raise MechError("PRINT_SETUP_INVALID", f"{a['settings'].layer:g} mm layers are too thick for a "
                            f"{a['printer'].nozzle:g} mm nozzle (at most 80% of the nozzle)")
        overhang = math.degrees(a["max_overhang"].n) if "max_overhang" in a else 45.0
        return make_job(part, a["printer"], a["settings"], overhang)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
