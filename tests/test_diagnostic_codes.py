"""The diagnostic code registry, the source and the spec must agree (spec 17.1)."""

import re
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.diagnostic_codes import CODES, PLANNED

ROOT = Path(__file__).resolve().parents[1]
CODE = r"[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+"
# quoted UPPER_SNAKE names that are not diagnostics: environment variables, a tool's end-of-run marker, cell names
NOT_CODES = {"EDGE_SETS", "DAPONTE_CACHE", "DAPONTE_SLICER", "DAPONTE_HOME", "DAPONTE_DONE", "DAPONTE_EVAL", "DAPONTE_PROFILE", "DAPONTE_RUN", "DAPONTE_NO_GUI", "DAPONTE_HLR_INLINE", "DAPONTE_BACKENDS", "CLKBUF_X2", "CLKBUF_X3",
             "PWR_FLAG"}  # KiCad's power-flag symbol
# Onshape's own option names, query types and key variables, read by onshape.py and onshape_features.py
NOT_CODES |= {"AT_ORIGIN", "CAP_EDGE", "CAP_FACE", "CHAMFER_TYPES", "EQUAL_OFFSETS", "FILLET_TYPES", "OFFSET_ANGLE", "OFFSET_SURFACE", "ONE_DIRECTION", "ONSHAPE_ACCESS_KEY", "ONSHAPE_SECRET_KEY", "ORIGINAL_DEPENDENCY", "SKETCH_ENTITY", "SWEPT_BODY", "SWEPT_EDGE", "SWEPT_FACE", "THROUGH_ALL", "TWO_DIRECTIONS", "TWO_OFFSETS", "UP_TO_FACE", "UP_TO_NEXT", "UP_TO_SURFACE", "UP_TO_VERTEX"}


def codes_in_source() -> set[str]:
    found: set[str] = set()
    for f in (ROOT / "src" / "daponte").glob("*.py"):
        if f.name == "diagnostic_codes.py":
            continue
        found |= set(re.findall(rf'"({CODE})"', f.read_text(encoding="utf-8")))
    for f in (ROOT / "src" / "daponte" / "stdlib").glob("*.dp"):  # the standard library written in Da Ponte
        found |= set(re.findall(rf'code: "({CODE})"', f.read_text(encoding="utf-8")))
    return found - NOT_CODES


def codes_in_spec() -> set[str]:
    text = (ROOT / "DaPonte_Unified_Robotics_Specification.md").read_text(encoding="utf-8")
    return set(re.findall(rf"`({CODE})`", text)) - NOT_CODES


class DiagnosticCodes(unittest.TestCase):
    def test_every_emitted_code_is_registered(self):
        missing = codes_in_source() - set(CODES)
        self.assertEqual(missing, set(), "add these to CODES in diagnostic_codes.py with a meaning")

    def test_every_spec_code_is_registered_or_planned(self):
        missing = codes_in_spec() - set(CODES) - set(PLANNED)
        self.assertEqual(missing, set())

    def test_registered_codes_are_really_emitted(self):
        stale = set(CODES) - codes_in_source()
        self.assertEqual(stale, set(), "these codes are registered but nothing emits them")

    def test_planned_codes_are_not_already_emitted(self):
        done = set(PLANNED) & codes_in_source()
        self.assertEqual(done, set(), "move these from PLANNED to CODES")

    def test_meanings_are_written(self):
        for code, text in CODES.items():
            self.assertTrue(text.endswith(".") and len(text) > 15, code)


if __name__ == "__main__":
    unittest.main()
