import os
import sys
from pathlib import Path

# `veyra eval` works constants out with the evaluator written in Veyra by default, and `veyra run` builds the program
# with the native compiler; the tests compare against the Python evaluator (and capture what it prints), and
# tests/test_eval_in_veyra.py and tests/test_programs.py check the defaults.
os.environ.setdefault("VEYRA_EVAL", "python")
os.environ.setdefault("VEYRA_RUN", "python")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from veyra.driver import check_text, evaluate  # noqa: E402
from veyra.evaluator import Q  # noqa: E402


import importlib.util  # noqa: E402
import unittest  # noqa: E402

# a test of source inside @cad or @sim needs its backend: without it the checker stops at the annotation
needs_cad = unittest.skipUnless(importlib.util.find_spec("cadquery") is not None, "CadQuery is not installed")
needs_sim = unittest.skipUnless(importlib.util.find_spec("mujoco") is not None, "MuJoCo is not installed")
needs_yaml = unittest.skipUnless(importlib.util.find_spec("yaml") is not None, "PyYAML is not installed")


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
