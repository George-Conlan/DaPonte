"""std.replay: turn a recorded run into a trajectory for analysis or simulation (spec 9.10; item 54).

    import std.replay as replay;
    export const bench = replay.load(m.arm, file: "runs/bench.csv");

The file is a CSV with a `t_s` column and one `q_<joint>_rad` column per joint (the format `daponte build`
writes for simulation traces; `#` lines are comments). The trajectory starts at the first recorded time;
recorded timestamps are kept as the recording's own clock, shifted to start at 0 for replay. Every joint
must have a column: a missing stream is an error that names it, never filled in. Replay is analysis or
simulation, not exact physical reproduction.

The file is read relative to the source file. Inside a package it must lie in a declared `[assets]` root
(spec 12.3). Its contents are an input of whatever uses it, so changing the file rebuilds dependents.
"""

from __future__ import annotations

from pathlib import Path

from . import typesys as T

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "load": (("robot", "robot", True), ("file", "text_literal", True)),
}
MAX_ROWS = 200_000


def resolve(ck, e, rel: str) -> Path | None:
    """The file a literal path names, or None after reporting why it cannot be used."""
    src = e.span.source
    unit = next((u for u in ck.program.units if u.source is src), None)
    base = Path(src.name).resolve().parent
    p = (base / rel).resolve()
    roots = list(getattr(unit.package, "asset_roots", []) or []) if unit is not None else []
    allowed = roots or [base]
    if not any(p == r or r in p.parents for r in allowed):
        where = ", ".join(str(r) for r in allowed)
        ck.diags.error("ASSET_OUTSIDE_ROOTS", f"'{rel}' is outside the allowed asset folders ({where})", e.span,
                       help="declare the folder in daponte.toml: [assets] roots = [\"runs\"]" if roots else
                            "keep recordings next to (or below) the source file")
        return None
    if not p.is_file():
        ck.diags.error("ASSET_NOT_FOUND", f"no file '{rel}' (looked for {p})", e.span)
        return None
    return p


def load(robot, path: Path):
    from .std_mechanics import MechError
    from .std_motion import TrajVal

    names = robot.names
    header, rows = None, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split(",")]
        if header is None:
            header = cells
            continue
        rows.append(cells)
        if len(rows) > MAX_ROWS:
            raise MechError("EVAL_BUDGET_EXCEEDED", f"{path.name} has more than {MAX_ROWS} rows")
    if header is None or "t_s" not in header:
        raise MechError("REPLAY_STREAM_MISSING", f"{path.name} has no t_s column (recorded time in seconds)")
    missing = [n for n in names if f"q_{n}_rad" not in header]
    if missing:
        raise MechError("REPLAY_STREAM_MISSING", f"{path.name} has no recorded stream for joint(s) "
                        f"{', '.join(missing)}", help="replay needs every joint; a missing stream is not filled in")
    ti = header.index("t_s")
    cols = [header.index(f"q_{n}_rad") for n in names]
    times, qs = [], []
    for k, r in enumerate(rows):
        try:
            t = float(r[ti])
            q = [float(r[c]) for c in cols]
        except (ValueError, IndexError):
            raise MechError("REPLAY_INVALID", f"{path.name}, data row {k + 1}: not a number where one is expected")
        if times and t <= times[-1]:
            raise MechError("REPLAY_INVALID", f"{path.name}, data row {k + 1}: time {t:g} s does not increase")
        times.append(t)
        qs.append(q)
    if len(times) < 2:
        raise MechError("REPLAY_INVALID", f"{path.name} needs at least two samples")
    t0 = times[0]
    rel = [t - t0 for t in times]
    return TrajVal(robot, qs[0], qs[-1], rel[-1], qs, "replay", "recorded", rel)


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    robot: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
    p = resolve(ck, e, bound["file"][0].value.value)
    if p is None:
        return T.ERROR
    owner = getattr(ck, "std_owner", None)
    if owner is not None:  # the file is an input of the declaration (incremental builds hash it)
        ck.file_inputs.setdefault(owner, set()).add(str(p))
    ck.replay_files[id(e)] = p
    return T.TrajectoryType(robot.base, robot.joints)


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        return load(a["robot"], ev.ck.replay_files[id(e)])
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
