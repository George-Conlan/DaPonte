"""The link between a robot's brain (a computer running Python) and its body controller (roadmap item 144).

Over a serial line, both ways, frames of: 0xA5 0x5A, payload length (2 bytes), payload, CRC-16/CCITT-FALSE of the
length and payload (2 bytes). All multi-byte fields are little-endian; angles are float32 radians in joint space (the
robot's convention, not the servos').

    command   'C', version, mode (0 drive, 1 torque off, 2 emergency stop, 3 reach), seq (u32), count (u8),
              target[count] (f32: joint angles; for reach, x, y, z in metres per IK chain, in the base frame)
    telemetry 'T', version, flags (u8), seq of the last command accepted (u32), count (u8),
              position[count] (f32, NaN until read), load[count] (i16, servo units, + one way), temperature[count] (u8)

Telemetry flags: 1 torque on, 2 stale (commands too old: holding), 4 faulted, 8 emergency stop latched (cleared by a
torque-off command), 16 the last command was refused (a target outside its joint's limits), 32 link lost (torque off).

This module is the reference: it generates the C++ header for the body and the Python client for the brain, and the
tests check the three agree byte for byte.
"""

from __future__ import annotations

from pathlib import Path

import math
import struct

SYNC = b"\xa5\x5a"
VERSION = 1
MODES = {"drive": 0, "torque_off": 1, "emergency_stop": 2, "reach": 3}
FLAGS = {"torque_on": 1, "stale": 2, "faulted": 4, "estop": 8, "refused": 16, "link_lost": 32}


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def frame(payload: bytes) -> bytes:
    head = struct.pack("<H", len(payload))
    return SYNC + head + payload + struct.pack("<H", crc16(head + payload))


def command(targets: list[float], mode: str = "drive", seq: int = 0) -> bytes:
    return frame(struct.pack("<cBBIB", b"C", VERSION, MODES[mode], seq, len(targets))
                 + struct.pack(f"<{len(targets)}f", *targets))


def telemetry(flags: int, seq: int, positions: list[float], loads: list[int], temps: list[int]) -> bytes:
    n = len(positions)
    return frame(struct.pack("<cBBIB", b"T", VERSION, flags, seq, n) + struct.pack(f"<{n}f", *positions)
                 + struct.pack(f"<{n}h", *loads) + struct.pack(f"<{n}B", *temps))


# ------------------------------------------------------------------ C++ (the body side)

HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_link.hpp").read_text(encoding="utf-8")  # one file, read by both compilers


# ------------------------------------------------------------------ Python (the brain side)


def client(module: str, joints: list[str], limits: list[tuple[float, float]], rate: float, max_age: float,
           disconnect: float, baud: int = 921600, reach: tuple = ()) -> str:
    """The Python client for the brain: commands checked against each joint's limits before they are sent."""
    rows = "\n".join(f"    ({n!r}, {lo!r}, {hi!r})," for n, (lo, hi) in zip(joints, limits))
    text = (Path(__file__).resolve().parent / "runtime" / "daponte_brain_link.py.in").read_text(encoding="utf-8")
    for mark, value in (("@MODULE@", module), ("@RATE@", f"{rate:g}"), ("@MAX_AGE_MS@", f"{max_age * 1000:g}"),
                        ("@DISCONNECT_MS@", f"{disconnect * 1000:g}"), ("@BAUD@", str(baud)), ("@REACH@", repr(tuple(reach))),
                        ("@ROWS@", rows)):
        text = text.replace(mark, value)
    return text


__all__ = ["HEADER", "client", "command", "telemetry", "crc16", "frame", "MODES", "FLAGS", "math"]
