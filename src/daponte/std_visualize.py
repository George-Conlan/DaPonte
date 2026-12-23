"""std.visualize: plots that say what they show (spec 9.10; roadmap item 68).

No annotation: any module may `import std.visualize as viz;`.

    export const reach = viz.plot(title: "shoulder during the reach", unit: "deg", series: [
        viz.joint(mo.reach, "shoulder", kind: "commanded"),
        viz.joint(sim_run_path, "shoulder", kind: "simulated"),
        viz.stream(imu.log),                          // measured: a recorded sensor stream
        viz.log(bench, "q_shoulder")                  // the kind comes from the log's header
    ]);

Every series must share the plot's unit kind (checked before anything runs). `daponte build` writes an SVG
whose axes carry their units, whose legend marks each series' kind by line style (solid measured,
dashed commanded, dotted simulated, dash-dot estimated), and whose footer lists the revision each series
came from (robot revision, calibration, log revisions). A plot of a planned motion is not evidence that
the motion can be executed; the footer says so whenever a planned trajectory is drawn.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "plot": (("title", "text", True), ("unit", "text_literal", True), ("series", "series_list", True)),
    "joint": (("path", "trajectory", True), ("joint", "text_literal", True), ("kind", "series_kind", True)),
    "stream": (("stream", "sensor_stream", True),),
    "log": (("log", "runlog", True), ("stream", "text_literal", True)),
}
STYLES = {"measured": "", "commanded": "6 3", "simulated": "1.5 3", "estimated": "6 3 1.5 3"}
COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b"]


@dataclass
class SeriesVal:
    label: str
    kind: str
    times: list
    values: list  # SI
    revision: str
    planned: bool = False


@dataclass
class PlotVal:
    title: str
    unit: str
    series: list = field(default_factory=list)


def joint(path, name: str, kind: str) -> SeriesVal:
    from .std_cad import revision
    from .std_mechanics import MechError

    robot = path.robot
    if name not in robot.names:
        raise MechError("MEMBER_UNDEFINED", f"the robot has no joint {name}; joints: {', '.join(robot.names)}")
    i = robot.names.index(name)
    n = 200
    times = [path.duration * k / n for k in range(n + 1)]
    values = [path.q_at(t)[i] for t in times]
    return SeriesVal(f"{name} ({kind})", kind, times, values, f"robot rev {revision(robot)}",
                     planned=(kind == "commanded"))


def stream(st) -> SeriesVal:
    s = st.sensor
    pts = [(t, v) for t, v in zip(st.times, st.values) if v is not None]
    return SeriesVal(f"{s.name} (measured)", "measured", [p[0] for p in pts], [p[1] for p in pts],
                     f"{s.name} calibration {s.calibration}")


def log_series(lg, name: str) -> SeriesVal:
    from .std_mechanics import MechError

    s = lg.streams.get(name)
    if s is None:
        raise MechError("REPLAY_STREAM_MISSING", f"{lg.path.name} has no stream {name}")
    pts = [(t, float(v)) for t, v in zip(s.times, s.values)]
    rev = ", ".join(f"{k} {v}" for k, v in lg.revisions.items())
    return SeriesVal(f"{name} ({s.kind}, {lg.path.name})", s.kind, [p[0] for p in pts], [p[1] for p in pts], rev)


def svg(p: PlotVal) -> str:
    """A self-contained SVG line chart with labelled axes, a kind-marking legend and a revision footer."""
    u = units.parse(p.unit)
    W, H, L, Rm, Tm, Bm = 720, 420, 70, 20, 40, 120
    pts = [(t, u and (v / u.scale) or v) for s in p.series for t, v in zip(s.times, s.values)]
    tmin, tmax = min(t for t, _ in pts), max(t for t, _ in pts)
    vmin, vmax = min(v for _, v in pts), max(v for _, v in pts)
    if tmax == tmin:
        tmax = tmin + 1
    if vmax == vmin:
        vmin, vmax = vmin - 1, vmax + 1

    def X(t):
        return L + (t - tmin) / (tmax - tmin) * (W - L - Rm)

    def Y(v):
        return Tm + (1 - (v - vmin) / (vmax - vmin)) * (H - Tm - Bm)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           'font-family="sans-serif" font-size="12">',
           f'<rect width="{W}" height="{H}" fill="white"/>',
           f'<text x="{W / 2}" y="22" text-anchor="middle" font-size="15">{_esc(p.title)}</text>',
           f'<line x1="{L}" y1="{H - Bm}" x2="{W - Rm}" y2="{H - Bm}" stroke="black"/>',
           f'<line x1="{L}" y1="{Tm}" x2="{L}" y2="{H - Bm}" stroke="black"/>',
           f'<text x="{(L + W - Rm) / 2}" y="{H - Bm + 32}" text-anchor="middle">time (s)</text>',
           f'<text x="18" y="{(Tm + H - Bm) / 2}" text-anchor="middle" '
           f'transform="rotate(-90 18 {(Tm + H - Bm) / 2})">value ({_esc(p.unit)})</text>']
    for k in range(5):
        tv, vv = tmin + (tmax - tmin) * k / 4, vmin + (vmax - vmin) * k / 4
        out.append(f'<text x="{X(tv)}" y="{H - Bm + 16}" text-anchor="middle">{tv:.3g}</text>')
        out.append(f'<text x="{L - 6}" y="{Y(vv) + 4}" text-anchor="end">{vv:.3g}</text>')
    for i, s in enumerate(p.series):
        color = COLORS[i % len(COLORS)]
        d = " ".join(f"{X(t):.2f},{Y(u and v / u.scale or v):.2f}" for t, v in zip(s.times, s.values))
        dash = f' stroke-dasharray="{STYLES[s.kind]}"' if STYLES[s.kind] else ""
        out.append(f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash}>'
                   f'<title>{_esc(s.label)}</title></polyline>')
        ly = H - Bm + 50 + 14 * i
        out.append(f'<line x1="{L}" y1="{ly - 4}" x2="{L + 30}" y2="{ly - 4}" stroke="{color}" stroke-width="1.6"{dash}/>')
        out.append(f'<text x="{L + 36}" y="{ly}">{_esc(s.label)} [{s.kind}] — {_esc(s.revision)}</text>')
    if any(s.planned for s in p.series):
        out.append(f'<text x="{W - Rm}" y="{H - 6}" text-anchor="end" font-size="10">a drawn plan is not evidence '
                   "that the motion can be executed</text>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import ArrayLit

    if fn == "joint":
        return T.SeriesType(T.ANGLE)
    if fn == "stream":
        return T.SeriesType(bound["stream"][1].sensor.elem)  # type: ignore[attr-defined]
    if fn == "log":
        name = bound["stream"][0].value.value
        log_t = bound["log"][1]
        if name not in log_t.streams:  # type: ignore[attr-defined]
            ck.diags.error("REPLAY_STREAM_MISSING", f"the log has no stream {name}", bound["stream"][0].span,
                           notes=[f"streams: {', '.join(sorted(log_t.streams))}"])  # type: ignore[attr-defined]
            return T.ERROR
        return T.SeriesType(None)  # a log's unit is data; checked when the plot is drawn
    unit_txt = bound["unit"][0].value.value
    u = units.parse(unit_txt)
    if u is None:
        ck.diags.error("UNIT_UNKNOWN", f"'{unit_txt}' is not a unit", bound["unit"][0].span)
        return T.ERROR
    arg = bound["series"][0]
    if isinstance(arg.value, ArrayLit):
        for item in arg.value.items:
            st = ck.node_types.get(id(item))
            if isinstance(st, T.SeriesType) and st.elem is not None and st.elem.dim != u.dim:
                ck.diags.error("TYPE_UNIT_MISMATCH", f"this series is {st.elem}, but the plot is in {unit_txt}",
                               item.span, help="plot quantities of one kind together; make a second plot for others")
                return T.ERROR
    return T.OpaqueType("Plot")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "joint":
            return joint(a["path"], a["joint"], a["kind"])
        if fn == "stream":
            return stream(a["stream"])
        if fn == "log":
            return log_series(a["log"], a["stream"])
        series = list(a["series"])
        u = units.parse(a["unit"])
        for s in series:
            if s.kind not in STYLES:
                raise MechError("PLOT_INVALID", f"series {s.label} has kind {s.kind!r}")
        if not any(s.times for s in series):
            raise MechError("PLOT_INVALID", "the plot has no data")
        if u is None:
            raise MechError("PLOT_INVALID", f"unknown unit {a['unit']}")
        return PlotVal(a["title"], a["unit"], series)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
