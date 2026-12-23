import os
import sys
from pathlib import Path

# `daponte eval` works constants out with the evaluator written in Da Ponte by default, and `daponte run` builds the program
# with the native compiler; the tests compare against the Python evaluator (and capture what it prints), and
# tests/test_eval_in_daponte.py and tests/test_programs.py check the defaults.
os.environ.setdefault("DAPONTE_EVAL", "python")
os.environ.setdefault("DAPONTE_RUN", "python")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from daponte.driver import check_text, evaluate  # noqa: E402
from daponte.evaluator import Q  # noqa: E402


import importlib.util  # noqa: E402
import unittest  # noqa: E402

# a test of source inside @cad or @sim needs its backend: without it the checker stops at the annotation
needs_cad = unittest.skipUnless(importlib.util.find_spec("cadquery") is not None, "CadQuery is not installed")
needs_sim = unittest.skipUnless(importlib.util.find_spec("mujoco") is not None, "MuJoCo is not installed")
needs_yaml = unittest.skipUnless(importlib.util.find_spec("yaml") is not None, "PyYAML is not installed")



def native_occt() -> tuple:
    """The Open CASCADE version Da Ponte's CAD worker is built against ((7, 8, 1)), or () when it is not set up: the
    headers `daponte setup occt` placed (on Linux the system's own, Ubuntu 24.04's 7.6; elsewhere the one inside
    Gmsh)."""
    import re

    from daponte import clibs

    f = clibs.include() / "occt" / "Standard_Version.hxx"
    if not f.is_file():
        return ()
    m = re.search(r'#define\s+OCC_VERSION_COMPLETE\s+"(\d+)\.(\d+)\.(\d+)"', f.read_text(encoding="utf-8", errors="replace"))
    return tuple(int(x) for x in m.groups()) if m else ()


def meshes_alike() -> str:
    """Why the two compilers' meshes of a curved face may differ here ("" when they should not): the native
    compiler meshes with its own Open CASCADE, Python with CadQuery's. 7.8 and 7.9 split every face of the tests'
    parts the same way (checked on Windows: 7.8.1 against CadQuery's 7.9.3); Ubuntu's 7.6 splits a twisted ruled
    loft differently, so a toolpath that follows the mesh, or an STL's bytes, rightly differ there."""
    v = native_occt()
    if v and v[:2] < (7, 8):
        return (f"the native compiler meshes with Open CASCADE {'.'.join(map(str, v))}, older than CadQuery's, "
                "whose mesher splits some faces differently")
    return ""


def codes(src: str) -> list[str]:
    return check_text(src).diags.codes()


def values(src: str) -> dict:
    result = check_text(src)
    assert result.ok, "\n\n".join(d.render() for d in result.diags)
    ev = evaluate(result)
    assert ev.ok, "\n\n".join(d.render() for d in result.diags)
    return {s.qualified: v for s, v in ev.values}


def wrap(body: str) -> str:
    return "module t {\n" + body + "\n}\n"


__all__ = ["codes", "values", "wrap", "Q", "check_text", "evaluate"]
