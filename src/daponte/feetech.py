"""Feetech serial-bus servos (roadmap item 141): the SCS and STS protocols, as a Python reference and as the C++
header generated into firmware. The two must agree byte for byte (tests compile the header with the host's g++).

Packet: 0xFF 0xFF, id, length (parameters + 2), instruction, parameters..., checksum = ~(id + length + instruction
+ parameters) & 0xFF. Registers used: 40 torque enable (1 byte), 42 goal position (2 bytes), 56 present position,
then speed, load, voltage and temperature (8 bytes from 56). STS servos store two-byte values low byte first; SCS
servos high byte first, which is the difference that silently scrambles positions when it is wrong.
"""

from __future__ import annotations

from pathlib import Path

PROTOCOLS = {"feetech_sts": False, "feetech_scs": True}  # name -> big endian
BROADCAST = 0xFE
READ, WRITE, SYNC_WRITE = 0x02, 0x03, 0x83
TORQUE_ENABLE, GOAL_POSITION, PRESENT_POSITION = 40, 42, 56
STATUS_BYTES = 8  # position 2, speed 2, load 2, voltage 1, temperature 1


def checksum(body: list[int]) -> int:
    return ~sum(body) & 0xFF


def packet(sid: int, instruction: int, params: list[int]) -> bytes:
    body = [sid, len(params) + 2, instruction] + params
    return bytes([0xFF, 0xFF] + body + [checksum(body)])


def word(v: int, big_endian: bool) -> list[int]:
    return [(v >> 8) & 0xFF, v & 0xFF] if big_endian else [v & 0xFF, (v >> 8) & 0xFF]


def sync_positions(ids: list[int], positions: list[int], big_endian: bool) -> bytes:
    params = [GOAL_POSITION, 2]
    for i, p in zip(ids, positions):
        params += [i] + word(p, big_endian)
    return packet(BROADCAST, SYNC_WRITE, params)


def sync_positions_each(ids: list[int], positions: list[int], big_endian: list[bool]) -> bytes:
    """One SYNC_WRITE for a bus carrying both protocols: each servo's value in its own byte order."""
    params = [GOAL_POSITION, 2]
    for i, p, be in zip(ids, positions, big_endian):
        params += [i] + word(p, be)
    return packet(BROADCAST, SYNC_WRITE, params)


def sync_torque(ids: list[int], on: bool) -> bytes:
    params = [TORQUE_ENABLE, 1]
    for i in ids:
        params += [i, 1 if on else 0]
    return packet(BROADCAST, SYNC_WRITE, params)


def read_status(sid: int) -> bytes:
    return packet(sid, READ, [PRESENT_POSITION, STATUS_BYTES])


HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_feetech.hpp").read_text(encoding="utf-8")  # one file, read by both compilers
