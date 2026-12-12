"""std.sensor: sensor interfaces with explicit dropout, staleness and saturation (spec 9.7; roadmap item 64).

Inside a `@sensor` module:

    clock board;
    @sensor module imu {
        import std.sensor as sensor;
        export const pitch = sensor.define(name: "wrist IMU pitch", range: [-90 deg, 90 deg], clock: board,
                                           rate: 100 Hz, latency: 4 ms, sigma: 0.2 deg, calibration: "imu-cal-3");
        export const log = sensor.recording(pitch, file: "runs/bench_imu.csv", column: "pitch_rad");
        export const now = sensor.at(log, timestamp(1.25 s, clock: board), max_age: 20 ms);
        //  ok(measurement) or err("stale: ..." / "dropout: ..." / "saturated: ...")
        export const health = sensor.health(log);
    }

A recording is a CSV with `t_s` (seconds on the sensor's clock) and one column of values in SI units
(radians for angles). A sample taken at t becomes available at t + latency. `sensor.at` returns the
newest available sample as a `Measurement` (value, timestamp on the sensor's clock, sensor name,
calibration, sigma), or an error that names the state: nothing available yet (dropout), the newest
sample older than `max_age` (stale), or a value at the edge of the sensor's range (saturated).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from pathlib import Path

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "define": (("name", "text", True), ("range", "range2", True), ("clock", "clock", True), ("rate", "frequency", True),
               ("latency", "time", False), ("sigma", "quantity", False), ("calibration", "text", True)),
    "recording": (("sensor", "sensor", True), ("file", "text_literal", True), ("column", "text_literal", True)),
    "at": (("stream", "sensor_stream", True), ("t", "timestamp", True), ("max_age", "time", True)),
    "health": (("stream", "sensor_stream", True),),
}


@dataclass
class SensorVal:
    name: str
    lo: object  # Q
    hi: object  # Q
    clock: object  # clock Symbol
    rate: float  # Hz
    latency: float  # s
    sigma: object  # Q or None
    calibration: str


@dataclass
class StreamVal:
    sensor: SensorVal
    times: list = field(default_factory=list)  # s on the sensor's clock
    values: list = field(default_factory=list)  # SI
    source: str = ""


def read_stream(sensor: SensorVal, path: Path, column: str) -> StreamVal:
    from .std_mechanics import MechError

    header, times, values = None, [], []
    for k, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if not line.strip() or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split(",")]
        if header is None:
            header = cells
            missing = [c for c in ("t_s", column) if c not in header]
            if missing:
                raise MechError("REPLAY_STREAM_MISSING", f"{path.name} has no column(s) {', '.join(missing)}")
            ti, vi = header.index("t_s"), header.index(column)
            continue
        try:
            t = float(cells[ti])
        except (ValueError, IndexError):
            raise MechError("REPLAY_INVALID", f"{path.name} line {k + 1}: time is not a number")
        if times and t <= times[-1]:
            raise MechError("REPLAY_INVALID", f"{path.name} line {k + 1}: time {t:g} s does not increase")
        cell = cells[vi] if vi < len(cells) else ""
        times.append(t)
        values.append(None if cell in ("", "nan", "NaN", "missing") else float(cell))  # recorded as missing
    return StreamVal(sensor, times, values, path.name)


def _saturated(s: SensorVal, v: float) -> bool:
    span = s.hi.n - s.lo.n
    return v <= s.lo.n + 1e-9 * abs(span) or v >= s.hi.n - 1e-9 * abs(span)


def at(stream: StreamVal, t: float, max_age: float):
    """(ok, Measurement or reason)."""
    from .evaluator import Q
    from .timing import MeasVal, TimeVal

    s = stream.sensor
    usable = bisect.bisect_right(stream.times, t - s.latency)  # samples available by time t
    while usable > 0 and stream.values[usable - 1] is None:
        usable -= 1  # a missing value is not a reading
    if usable == 0:
        return False, (f"dropout: no reading from {s.name} is available at {t:g} s"
                       + (f" (its latency is {s.latency * 1000:g} ms)" if s.latency else ""))
    ts, v = stream.times[usable - 1], stream.values[usable - 1]
    age = t - ts
    if age > max_age + 1e-12:
        return False, (f"stale: the newest reading from {s.name} was taken at {ts:g} s, {age * 1000:.4g} ms before "
                       f"{t:g} s, older than max_age {max_age * 1000:g} ms")
    if _saturated(s, v):
        return False, f"saturated: {s.name} read {v:g} at {ts:g} s, the edge of its range, so the true value is unknown"
    value = Q(v, s.lo.dim, s.lo.kind, s.lo.unit)
    return True, MeasVal(value, TimeVal(s.clock, Q(ts, units.dim(T=1), None, units.lookup("s"))), s.name,
                         s.calibration, s.sigma, None)


def health(stream: StreamVal):
    from .std_test import TestVal

    s = stream.sensor
    n = len(stream.times)
    if n < 2:
        return TestVal("unknown", f"{s.name}: {n} sample(s) in {stream.source}, too few to judge its rate")
    span = stream.times[-1] - stream.times[0]
    observed = (n - 1) / span if span > 0 else float("inf")
    gaps = [(a, b) for a, b in zip(stream.times, stream.times[1:]) if b - a > 2.0 / s.rate]
    missing = sum(1 for v in stream.values if v is None)
    sat = sum(1 for v in stream.values if v is not None and _saturated(s, v))
    lines = [f"{n} samples over {span:g} s: {observed:.4g} Hz observed, {s.rate:g} Hz nominal"]
    if gaps:
        lines.append(f"{len(gaps)} dropout(s), longest {max(b - a for a, b in gaps) * 1000:.4g} ms "
                     f"(first at {gaps[0][0]:g} s)")
    if missing:
        lines.append(f"{missing} sample(s) recorded as missing")
    if sat:
        lines.append(f"{sat} saturated sample(s)")
    bad = gaps or abs(observed - s.rate) > 0.1 * s.rate
    status = "fail" if bad else ("unknown" if (missing or sat) else "pass")
    return TestVal(status, f"{s.name} ({stream.source}): " + "; ".join(lines))


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .std_replay import resolve

    if fn == "define":
        lo_t = bound["range"][1].elem
        if "sigma" in bound and bound["sigma"][1].dim != lo_t.dim:  # type: ignore[attr-defined]
            ck.diags.error("TYPE_UNIT_MISMATCH", f"sigma must be in the sensor's unit kind ({lo_t}), found "
                           f"{bound['sigma'][1]}", bound["sigma"][0].span)
            return T.ERROR
        return T.SensorType(T.QType(lo_t.dim, lo_t.kind), bound["clock"][1].sym)  # type: ignore[attr-defined]
    if fn == "recording":
        p = resolve(ck, e, bound["file"][0].value.value)
        if p is None:
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:
            ck.file_inputs.setdefault(owner, set()).add(str(p))
        ck.replay_files[id(e)] = p
        return T.SensorStreamType(bound["sensor"][1])
    stream_t: T.SensorStreamType = bound["stream"][1]  # type: ignore[assignment]
    if fn == "at":
        tt = bound["t"][1]
        if tt.clock is not stream_t.sensor.clock:  # type: ignore[attr-defined]
            ck.diags.error("CLOCK_MISMATCH", f"the sensor runs on clock '{stream_t.sensor.clock.name}', but this time "  # type: ignore[attr-defined]
                           f"is on '{tt.clock.name}'", bound["t"][0].span,  # type: ignore[attr-defined]
                           help="map it with a clock_map first")
            return T.ERROR
        return T.ResultType(T.MeasurementType(stream_t.sensor.elem, stream_t.sensor.clock), T.TEXT)
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import ResVal, _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "define":
            lo, hi = a["range"]
            if lo.n >= hi.n or a["rate"].n <= 0:
                raise MechError("SENSOR_INVALID", "a sensor needs range low < high and a positive rate")
            lat = a["latency"].n if "latency" in a else 0.0
            if lat < 0:
                raise MechError("SENSOR_INVALID", "latency cannot be negative")
            return SensorVal(a["name"], lo, hi, a["clock"], a["rate"].n, lat, a.get("sigma"), a["calibration"])
        if fn == "recording":
            return read_stream(a["sensor"], ev.ck.replay_files[id(e)], a["column"])
        if fn == "at":
            ok, out = at(a["stream"], a["t"].t.n, a["max_age"].n)
            return ResVal(ok, out)
        return health(a["stream"])
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
