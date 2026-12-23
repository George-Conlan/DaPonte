"""Conformance index: which spec test IDs (§18) have a test?

A test covers an ID if its name contains the ID (`def test_L01_...`) or a comment in the
test file says `# covers: B05` (several IDs may be listed: `# covers: B05, N14`).

    python tools/conformance.py            # table + summary
    python tools/conformance.py --missing  # only the gaps
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "DaPonte_Unified_Robotics_Specification.md"
TESTS = ROOT / "tests"
ID = r"(?:L|P|B|N|PCB)\d+"


def spec_ids() -> dict[str, str]:
    """ID -> the test description from the spec table, in spec order."""
    out: dict[str, str] = {}
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        m = re.match(rf"^\| ({ID}) \| (.+?) \|", line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2).strip()
    return out


def covered() -> dict[str, list[str]]:
    """ID -> tests that cover it."""
    out: dict[str, list[str]] = {}
    for f in sorted(TESTS.glob("test_*.py")):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(rf"def (test_({ID})_\w+)", text):
            out.setdefault(m.group(2), []).append(f"{f.stem}.{m.group(1)}")
        for m in re.finditer(r"#\s*covers:\s*([A-Z0-9 ,]+)", text):
            for ident in re.findall(ID, m.group(1)):
                out.setdefault(ident, []).append(f"{f.stem} (covers comment)")
    return out


def report(only_missing: bool = False) -> tuple[int, int]:
    ids, cov = spec_ids(), covered()
    have = 0
    for ident, desc in ids.items():
        tests = cov.get(ident, [])
        have += bool(tests)
        if only_missing and tests:
            continue
        status = "ok     " if tests else "MISSING"
        print(f"{status} {ident:<6} {desc[:70]}" + (f"  ← {tests[0]}" if tests else ""))
    print(f"\n{have}/{len(ids)} spec test IDs covered, {len(ids) - have} missing")
    return have, len(ids)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")  # arrows in the report; Windows pipes default to cp1252
    report("--missing" in sys.argv)
