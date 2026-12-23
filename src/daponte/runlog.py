"""The Da Ponte run-log format, `daponte.run-log/1` (spec 9.10; roadmap item 67).

A run log is JSON Lines, so it can be appended to while a run is in progress and read incrementally:

    line 1   header: {"schema": "daponte.run-log/1", "run_id": ..., "revisions": {"model", "controller",
             "device", "calibration"}, "clocks": [names], "streams": [{"name", "kind", "unit", "clock",
             "frame"?}], "initial_state": {...}}
    then     {"s": stream, "seq": n, "t": seconds on the stream's clock, "v": value}
             {"s": stream, "missing_from": t0, "missing_to": t1, "reason": "..."}   (an explicit gap)

`kind` says what the values are: measured, commanded, estimated or simulated. Values are in the stream's
stated SI unit. Sequence numbers count per stream from 0; a jump means records were lost and is counted,
never silently ignored. A partial last line (an interrupted writer) is tolerated and reported.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "daponte.run-log/1"
KINDS = ("measured", "commanded", "estimated", "simulated")


class LogError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Stream:
    name: str
    kind: str
    unit: str
    clock: str
    frame: str | None = None
    times: list = field(default_factory=list)
    values: list = field(default_factory=list)
    missing: list = field(default_factory=list)  # (t0, t1, reason)
    lost: int = 0  # records lost, from sequence gaps
    last_seq: int = -1


@dataclass
class RunLog:
    path: Path
    header: dict
    streams: dict  # name -> Stream
    truncated: bool = False

    @property
    def revisions(self) -> dict:
        return self.header.get("revisions", {})

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import Q

        if name == "model_revision":
            return str(self.revisions.get("model", "unknown"))
        if name == "controller_revision":
            return str(self.revisions.get("controller", "unknown"))
        if name == "calibration":
            return str(self.revisions.get("calibration", "unknown"))
        if name == "duration":
            return Q(self.duration(), units.dim(T=1), None, units.lookup("s"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def duration(self) -> float:
        ts = [t for s in self.streams.values() for t in s.times]
        return (max(ts) - min(ts)) if ts else 0.0

    def report(self) -> str:
        lines = [f"run {self.header.get('run_id', '?')}: " + ", ".join(f"{k} {v}" for k, v in self.revisions.items())]
        for s in self.streams.values():
            extra = []
            if s.missing:
                extra.append(f"{len(s.missing)} missing interval(s)")
            if s.lost:
                extra.append(f"{s.lost} lost record(s)")
            lines.append(f"  {s.name} ({s.kind}, {s.unit}, clock {s.clock}): {len(s.times)} records"
                         + (f"; {'; '.join(extra)}" if extra else ""))
        if self.truncated:
            lines.append("  the last line was incomplete (the writer was interrupted); it was ignored")
        return "\n".join(lines)


def read_header(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as f:
            first = f.readline()
        header = json.loads(first)
    except (OSError, ValueError) as err:
        raise LogError("RECORD_INVALID", f"{path.name} does not start with a run-log header ({err})")
    if header.get("schema") != SCHEMA:
        raise LogError("RECORD_INVALID", f"{path.name} has schema {header.get('schema')!r}; this build reads {SCHEMA}")
    for s in header.get("streams", []):
        if s.get("kind") not in KINDS:
            raise LogError("RECORD_INVALID", f"stream {s.get('name')}: kind must be one of {', '.join(KINDS)}")
        if s.get("clock") not in header.get("clocks", []):
            raise LogError("RECORD_INVALID", f"stream {s.get('name')} uses clock {s.get('clock')!r}, which the log "
                           "does not declare")
    if "revisions" not in header:
        raise LogError("RECORD_INVALID", f"{path.name} does not record the revisions it ran with")
    return header


def read(path: Path) -> RunLog:
    """Read a whole log, one line at a time."""
    header = read_header(path)
    streams = {s["name"]: Stream(s["name"], s["kind"], s["unit"], s["clock"], s.get("frame"))
               for s in header["streams"]}
    log = RunLog(path, header, streams)
    with path.open(encoding="utf-8") as f:
        f.readline()
        lines = f.readlines()
    for k, line in enumerate(lines, start=2):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            if k == len(lines) + 1 and not line.endswith("\n"):
                log.truncated = True
                break
            raise LogError("RECORD_INVALID", f"{path.name} line {k} is not a JSON record")
        s = streams.get(rec.get("s"))
        if s is None:
            raise LogError("RECORD_INVALID", f"{path.name} line {k}: stream {rec.get('s')!r} is not in the header")
        if "missing_from" in rec:
            s.missing.append((float(rec["missing_from"]), float(rec["missing_to"]), rec.get("reason", "")))
            continue
        seq = int(rec["seq"])
        if seq <= s.last_seq:
            raise LogError("RECORD_INVALID", f"{path.name} line {k}: {s.name} sequence {seq} goes backwards")
        s.lost += seq - s.last_seq - 1
        s.last_seq = seq
        s.times.append(float(rec["t"]))
        s.values.append(rec["v"])
    return log


def write(path: Path, header: dict, records: list) -> None:
    """Write a complete log (header first, then records in order)."""
    header = dict(header, schema=SCHEMA)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            f.write(json.dumps(r) + "\n")
