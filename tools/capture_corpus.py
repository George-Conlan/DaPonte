"""Capture every Da Ponte source the test suite checks, with the Python checker's diagnostics, as a corpus for the
compiler written in Da Ponte (roadmap item 178g): the Da Ponte checker must give the same diagnostics on each one.

    python -m pytest tests -p tools.capture_corpus --corpus build/corpus

Each source checked through `check_text` (single files, the bulk of the tests) is written once, named by its
hash, as NAME.dp with NAME.diags beside it: one line per diagnostic, `CODE START END MESSAGE`. Sources that import
other files of a package are left out here; the .dp files of the repository cover those.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

_out: Path | None = None


def pytest_addoption(parser):
    parser.addoption("--corpus", default="build/corpus", help="where to write the captured sources")


def pytest_configure(config):
    global _out
    _out = Path(config.getoption("--corpus")).resolve()  # absolute: tests change the working folder
    _out.mkdir(parents=True, exist_ok=True)
    from daponte import driver

    original = driver.check_text

    def capturing(text, *args, **kwargs):
        result = original(text, *args, **kwargs)
        try:
            _save(text, result)
        except Exception:  # noqa: BLE001 - capturing must never change a test's outcome
            pass
        return result

    driver.check_text = capturing
    import daponte.cli as cli
    cli.check_text = capturing
    for name in ("helpers",):
        mod = __import__("sys").modules.get(name)
        if mod is not None and hasattr(mod, "check_text"):
            mod.check_text = capturing


def _save(text: str, result) -> None:
    if "import self." in text:
        return
    name = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    src = _out / f"{name}.dp"
    if src.exists():
        return
    src.write_text(text, encoding="utf-8", newline="")
    lines = [f"{d.code} {d.span.start} {d.span.end} {d.message.replace(chr(10), ' ')}"
             for d in result.diags.items]
    (_out / f"{name}.diags").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8", newline="")
