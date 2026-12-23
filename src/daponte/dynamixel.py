"""Dynamixel protocol 2.0 servos (roadmap item 148): a Python reference and the C++ header generated into firmware,
with the same function shapes as daponte_feetech so the bus code is shared. Tests compile the header with the host's
g++ and compare it byte for byte with this file, and check both against packets from the protocol's documentation.

Packet: FF FF FD 00, id, length (2 bytes, low first: the stuffed instruction and parameters + 2), instruction,
parameters..., CRC-16 (polynomial 0x8005, initial 0, low byte first) over everything before it. Wherever the
instruction and parameters contain FF FF FD, an extra FD follows ("byte stuffing"), so a header never appears inside
a packet. Registers (the X series: XL430, XM430, XH430 and others): 64 torque enable (1 byte), 116 goal position
(4 bytes), and 126..146 present load, velocity, position, then voltage and temperature (21 bytes from 126).
"""

from __future__ import annotations

from pathlib import Path

PROTOCOL = "dynamixel2"
BROADCAST = 0xFE
READ, WRITE, SYNC_WRITE, STATUS = 0x02, 0x03, 0x83, 0x55
TORQUE_ENABLE, GOAL_POSITION, STATUS_FROM, STATUS_BYTES = 64, 116, 126, 21


def crc16(data: bytes | list[int]) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def stuff(body: list[int]) -> list[int]:
    out = []
    for i, b in enumerate(body):
        out.append(b)
        if i >= 2 and body[i - 2] == 0xFF and body[i - 1] == 0xFF and b == 0xFD:
            out.append(0xFD)
    return out


def unstuff(body: list[int]) -> list[int]:
    out, i = [], 0
    while i < len(body):
        out.append(body[i])
        if len(out) >= 3 and out[-3:] == [0xFF, 0xFF, 0xFD] and i + 1 < len(body) and body[i + 1] == 0xFD:
            i += 1  # the stuffed FD
        i += 1
    return out


def packet(sid: int, body: list[int]) -> bytes:
    """body = instruction (or 0x55 and an error byte, for a status) and parameters, unstuffed."""
    s = stuff(body)
    n = len(s) + 2
    head = [0xFF, 0xFF, 0xFD, 0x00, sid, n & 0xFF, n >> 8] + s
    c = crc16(head)
    return bytes(head + [c & 0xFF, c >> 8])


def u16(v: int) -> list[int]:
    return [v & 0xFF, (v >> 8) & 0xFF]


def u32(v: int) -> list[int]:
    return [(v >> s) & 0xFF for s in (0, 8, 16, 24)]


def sync_positions(ids: list[int], positions: list[int]) -> bytes:
    body = [SYNC_WRITE] + u16(GOAL_POSITION) + u16(4)
    for i, p in zip(ids, positions):
        body += [i] + u32(p)
    return packet(BROADCAST, body)


def sync_torque(ids: list[int], on: bool) -> bytes:
    body = [SYNC_WRITE] + u16(TORQUE_ENABLE) + u16(1)
    for i in ids:
        body += [i, 1 if on else 0]
    return packet(BROADCAST, body)


def read_status(sid: int) -> bytes:
    return packet(sid, [READ] + u16(STATUS_FROM) + u16(STATUS_BYTES))


def status_reply(sid: int, position: int, load: int = 0, velocity: int = 0, voltage: int = 120, temperature: int = 30,
                 error: int = 0) -> bytes:
    """What a servo answers to read_status (for tests): load, velocity, position, two trajectory words, voltage,
    temperature."""
    data = u16(load & 0xFFFF) + u32(velocity & 0xFFFFFFFF) + u32(position & 0xFFFFFFFF) + u32(0) + u32(0) + \
        u16(voltage) + [temperature]
    assert len(data) == STATUS_BYTES
    return packet(sid, [STATUS, error] + data)


HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_dxl.hpp").read_text(encoding="utf-8")  # one file, read by both compilers
