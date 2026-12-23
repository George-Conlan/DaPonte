"""CAN bus motor protocols (roadmap item 157): a Python reference and the C++ header generated into firmware, kept
byte for byte the same (tests compile the header with the host's g++).

ODrive CANSimple. 11-bit identifier = node << 5 | command; little-endian payloads. Set_Axis_State (0x07): uint32
state (8 closed-loop control, 1 idle). Set_Input_Pos (0x0C): float position in turns, int16 velocity feed-forward in
0.001 turn/s, int16 torque feed-forward in 0.001 N m. Get_Encoder_Estimates (0x09, sent by the drive): float
position (turns), float velocity (turn/s).

CubeMars / MIT "motor mode" (AK-series quasi-direct-drive actuators). Identifier = motor id. Enter, exit and zero
are FF FF FF FF FF FF FF FC / FD / FE. A command packs position (16 bits over -p_max..p_max), velocity (12 bits over
-v_max..v_max), kp (12 bits over 0..500), kd (12 bits over 0..5) and torque (12 bits over -t_max..t_max), big-endian
bit fields; the reply (identifier 0, first byte the motor id) packs position 16, velocity 12, torque 12. The ranges
differ by model: give the datasheet's.

CANopen, device profile CiA 402 (industrial servo drives). NMT start: identifier 0, [0x01, node]. Expedited SDO
download: 0x600 + node, [cs, index low, index high, subindex, data...] with cs 0x2F, 0x2B, 0x23 for 1, 2, 4 bytes.
Setup: cyclic synchronous position (0x6060 = 8), RPDO1 remapped to target position (0x607A, 32 bits), TPDO1 to
position actual value (0x6064) on each SYNC, then the state machine Shutdown (controlword 0x06), Switch on (0x07),
Enable operation (0x0F); each cycle a SYNC (identifier 0x80) follows the RPDO1 (0x200 + node) carrying the target.
"""

from __future__ import annotations

from pathlib import Path

import math
import struct

PROTOCOLS = ("odrive", "cubemars_mit", "cia402")


# ------------------------------------------------------------------ ODrive


def odrive_id(node: int, cmd: int) -> int:
    return (node << 5) | cmd


def odrive_set_state(node: int, state: int) -> tuple[int, bytes]:
    return odrive_id(node, 0x07), struct.pack("<I", state)


def lround(x: float) -> int:
    """C's lround: halves away from zero (Python's round() goes to even)."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def odrive_set_pos(node: int, turns: float, vel_ff: float = 0.0, torque_ff: float = 0.0) -> tuple[int, bytes]:
    return odrive_id(node, 0x0C), struct.pack("<fhh", turns, lround(vel_ff * 1000), lround(torque_ff * 1000))


def odrive_parse_estimates(ident: int, data: bytes, node: int):
    if ident != odrive_id(node, 0x09) or len(data) != 8:
        return None
    return struct.unpack("<ff", data)


# ------------------------------------------------------------------ CubeMars MIT mode

MIT_ENTER, MIT_EXIT, MIT_ZERO = bytes([0xFF] * 7 + [0xFC]), bytes([0xFF] * 7 + [0xFD]), bytes([0xFF] * 7 + [0xFE])
KP_MAX, KD_MAX = 500.0, 5.0


def float_to_uint(x: float, lo: float, hi: float, bits: int) -> int:
    x = min(max(x, lo), hi)
    return int((x - lo) * ((1 << bits) - 1) / (hi - lo))


def uint_to_float(u: int, lo: float, hi: float, bits: int) -> float:
    return u * (hi - lo) / ((1 << bits) - 1) + lo


def mit_command(p: float, v: float, kp: float, kd: float, t: float, p_max: float, v_max: float, t_max: float) -> bytes:
    pi = float_to_uint(p, -p_max, p_max, 16)
    vi = float_to_uint(v, -v_max, v_max, 12)
    kpi = float_to_uint(kp, 0.0, KP_MAX, 12)
    kdi = float_to_uint(kd, 0.0, KD_MAX, 12)
    ti = float_to_uint(t, -t_max, t_max, 12)
    return bytes([pi >> 8, pi & 0xFF, vi >> 4, ((vi & 0xF) << 4) | (kpi >> 8), kpi & 0xFF, kdi >> 4,
                  ((kdi & 0xF) << 4) | (ti >> 8), ti & 0xFF])


def mit_parse(data: bytes, motor: int, p_max: float, v_max: float, t_max: float):
    if len(data) < 6 or data[0] != motor:
        return None
    pi = data[1] << 8 | data[2]
    vi = data[3] << 4 | data[4] >> 4
    ti = (data[4] & 0xF) << 8 | data[5]
    return (uint_to_float(pi, -p_max, p_max, 16), uint_to_float(vi, -v_max, v_max, 12),
            uint_to_float(ti, -t_max, t_max, 12))


# ------------------------------------------------------------------ CANopen CiA 402


def nmt_start(node: int) -> tuple[int, bytes]:
    return 0x000, bytes([0x01, node])


def sdo_write(node: int, index: int, sub: int, value: int, size: int) -> tuple[int, bytes]:
    cs = {1: 0x2F, 2: 0x2B, 4: 0x23}[size]
    data = bytes([cs, index & 0xFF, index >> 8, sub]) + (value & (2 ** (8 * size) - 1)).to_bytes(size, "little")
    return 0x600 + node, data + bytes(8 - len(data))


def cia402_setup(node: int) -> list[tuple[int, bytes]]:
    """The frames that put a drive into cyclic synchronous position with RPDO1 = target, TPDO1 = actual position."""
    f = [sdo_write(node, 0x6060, 0, 8, 1),  # modes of operation: cyclic synchronous position
          sdo_write(node, 0x1400, 1, 0x80000200 + node, 4),  # RPDO1 off while it is remapped
          sdo_write(node, 0x1600, 0, 0, 1),
          sdo_write(node, 0x1600, 1, 0x607A0020, 4),  # target position, 32 bits
          sdo_write(node, 0x1600, 0, 1, 1),
          sdo_write(node, 0x1400, 2, 1, 1),  # act on each SYNC
          sdo_write(node, 0x1400, 1, 0x200 + node, 4),
          sdo_write(node, 0x1800, 1, 0x80000180 + node, 4),  # TPDO1 off while it is remapped
          sdo_write(node, 0x1A00, 0, 0, 1),
          sdo_write(node, 0x1A00, 1, 0x60640020, 4),  # position actual value, 32 bits
          sdo_write(node, 0x1A00, 0, 1, 1),
          sdo_write(node, 0x1800, 2, 1, 1),  # sent on each SYNC
          sdo_write(node, 0x1800, 1, 0x180 + node, 4),
          nmt_start(node),
          sdo_write(node, 0x6040, 0, 0x06, 2),  # shutdown
          sdo_write(node, 0x6040, 0, 0x07, 2),  # switch on
          sdo_write(node, 0x6040, 0, 0x0F, 2)]  # enable operation
    return f


def cia402_disable(node: int) -> tuple[int, bytes]:
    return sdo_write(node, 0x6040, 0, 0x06, 2)  # back to "ready to switch on": no torque


def cia402_target(node: int, counts: int) -> tuple[int, bytes]:
    return 0x200 + node, struct.pack("<i", counts)


SYNC = (0x080, b"")


def cia402_parse_actual(ident: int, data: bytes, node: int):
    if ident != 0x180 + node or len(data) < 4:
        return None
    return struct.unpack("<i", data[:4])[0]


HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_can.hpp").read_text(encoding="utf-8")  # one file, read by both compilers
