"""What an imported part connects to, written for the person who drew it (roadmap item 191j): `daponte import
part.step --cnc` writes `part_cnc.dp` beside the part's file, a 3-axis milling job for it that plans from the part's
own surface (std.mill3d), so it works for a part written as features and for one kept as its STEP solid alike.

It is a start to edit, not a finished program: the stock is the part's box with room round it and below for the
vise, the tools are sized to the part, and the material is 6061-T6 until changed. The setup sheet `daponte build` writes
says what the job leaves (an underside, an overhang) and where."""
from __future__ import annotations

import math
from pathlib import Path

from .cad_import import _num

FLATS = (2, 3, 4, 6, 8, 10, 12)
BALLS = (1, 1.5, 2, 3, 4, 6)
MATERIALS = ("6061-t6, 7075-t6, c360, 1018, 304, ti-6al-4v, inconel-718, pom, pa12, hdpe, abs, petg, pla, "
             "tooling-board")


def _pick(choices, at_most: float) -> float:
    fit = [d for d in choices if d <= at_most]
    return fit[-1] if fit else choices[0]


def cnc_starter(part_file: Path, module: str, part: str, shape) -> str:
    """The text of `<part>_cnc.dp`: a milling job for `part` of `part_file` (module `module`)."""
    bb = shape.BoundingBox()
    x, y, z = bb.xlen, bb.ylen, bb.zlen
    reach = float(math.ceil(z + 1 + 3))  # the part's height under the stock's top, and 3 mm to spare
    # tools at most 6 diameters long are stiff enough to cut with: the largest that fits the part and reaches
    rough = max(_pick(FLATS, min(x, y) / 3), _pick(FLATS, 1e9) if reach > 6 * FLATS[-1] else
                min(d for d in FLATS if 6 * d >= reach))
    rough = min(rough, max(_pick(FLATS, min(x, y) / 2), FLATS[0]))
    ball = max(_pick(BALLS, rough / 2), min((d for d in BALLS if 6 * d >= reach), default=BALLS[-1]))
    room = max(3.0, rough / 2)
    stock = [x + 2 * room, y + 2 * room, z + 1 + 10]
    travel = [max(400.0, round(v + 100, -1)) for v in (x, y)] + [max(250.0, round(z + 150, -1))]
    mm = lambda v: _num(v) + " mm"  # noqa: E731
    return f"""// A 3-axis milling job for {part} ({part_file.name}), written by `daponte import --cnc` as a start to edit.
// The stock is the part's box with {_num(room)} mm round it, 1 mm over its top and 10 mm under it for the vise.
// Materials it has cutting data for: {MATERIALS}.
// `daponte build {part_file.stem}_cnc.dp` writes the G-code and a setup sheet listing anything this leaves (an
// underside, an overhang): add mill3d.tilted steps on a 5-axis machine, or a second job for the other side.
module {module}_cnc {{
    export @fabricate(process: cnc) module make {{
        import std.mill3d as mill3d;
        import self.{part_file.stem} as drawn;

        const mill = mill3d.machine(name: "3-axis mill", travel: [{", ".join(mm(v) for v in travel)}],
                                    max_spindle: 12000 rpm, max_feed: 5000 [mm/min], power: 5 kW);
        // each tool reaches {_num(reach)} mm out of its holder, enough for the part's height
        const rougher = mill3d.flat_mill(number: 1, diameter: {mm(rough)}, reach: {mm(reach)});
        const finisher = mill3d.ball_mill(number: 2, diameter: {mm(ball)}, reach: {mm(reach)});
        export const job = mill3d.job(part: drawn.parts.{part},
            stock: mill3d.block(size: [{", ".join(mm(v) for v in stock)}], material: "6061-t6"), machine: mill,
            steps: [mill3d.rough(tool: rougher),
                    mill3d.finish(tool: finisher, scallop: 0.02 mm),
                    mill3d.walls(tool: finisher, scallop: 0.02 mm)]);
    }}
}}
"""


def write_cnc(part_file: Path, module: str, part: str, shape) -> tuple[Path, bool]:
    """Write the starter beside the part's file unless one is there (it may hold the person's edits)."""
    out = part_file.with_name(f"{part_file.stem}_cnc.dp")
    if out.exists():
        return out, False
    out.write_text(cnc_starter(part_file, module, part, shape), encoding="utf-8", newline="\n")
    return out, True
