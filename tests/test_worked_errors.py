"""Worked errors (roadmap item 177): every example's broken program reports exactly its code, the fixed one reports
nothing, and `veyra explain CODE` shows both. An example that needs a project (a manifest, a dependency) is a set
of files, checked from src/main.vey."""

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate

from veyra import choices
from veyra.cli import main
from veyra.diagnostic_codes import CODES
from veyra.driver import check_file
from veyra.explain import explain_code
from veyra.worked_errors import COMMANDS, EXAMPLES, RESOLVED, EARLIER, source


def resolved_codes(body, earlier=None) -> list:
    """Codes as a user meets them after `veyra resolve`: the search's own, then the check's with its picks.
    With `earlier`, the picks were resolved for that earlier version of the source, which has since changed."""
    r = check_text(source(earlier or body), resolving=True)
    if not r.ok:
        return r.diags.codes()
    recorded, outcomes = choices.resolve(r)
    found = [o.diagnostic.code for o in outcomes if o.diagnostic is not None]
    if found:
        return found
    r = check_text(source(body), choices=recorded)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def write(root: Path, files: dict) -> None:
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")  # as written: a snapshot hashes its files


def command_codes(files: dict, command: str) -> tuple[int, list]:
    """`veyra <command>` run in the project's folder (steps joined by &&, with a VEYRA_HOME of its own): the worst
    exit status and the codes printed (each once, in order)."""
    tmp = tempfile.mkdtemp()
    write(Path(tmp), files)
    out, here, home = io.StringIO(), os.getcwd(), os.environ.get("VEYRA_HOME")
    os.environ["VEYRA_HOME"] = str(Path(tmp) / ".veyra-home")
    os.chdir(tmp)
    rc = 0
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            for step in command.split(" && "):
                rc = max(rc, main(step.split()))
    finally:
        os.chdir(here)
        if home is None:
            os.environ.pop("VEYRA_HOME", None)
        else:
            os.environ["VEYRA_HOME"] = home
        shutil.rmtree(tmp, ignore_errors=True)  # a plugin module loaded from it may hold it open on Windows
    found = [c for c in re.findall(r"\[([A-Z][A-Z0-9_]+)\]", out.getvalue()) if c in CODES]
    return rc, list(dict.fromkeys(found))


def codes(body) -> list:
    if isinstance(body, dict):  # a project, checked from src/main.vey
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), body)
            r = check_file(Path(tmp) / "src" / "main.vey")
            if r.ok:
                evaluate(r)
            return r.diags.codes()
    r = check_text(source(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def _needs() -> dict:
    """The examples whose fixed program runs an outside tool: the tool's check (ok, why), so a machine without it
    skips that example instead of failing it."""
    from veyra import kicad_lib, std_cfd, std_fea

    return {"FEA_SOLVER_FAILED": std_fea.available, "CFD_SOLVER_FAILED": std_cfd.available,
            "SCHEMATIC_INVALID": lambda: (kicad_lib.kicad_share() is not None, "KiCad's libraries are not installed")}


NEEDS = _needs()


class WorkedErrors(unittest.TestCase):
    def test_codes_are_real(self):
        self.assertEqual([c for c in EXAMPLES if c not in CODES], [])

    def test_broken_and_fixed(self):
        for code, (fix, broken, fixed) in EXAMPLES.items():
            with self.subTest(code=code):
                ok, why = NEEDS[code]() if code in NEEDS else (True, "")
                if not ok:
                    self.skipTest(why)
                if code in COMMANDS:
                    finds, fixes = COMMANDS[code] if isinstance(COMMANDS[code], tuple) else (COMMANDS[code],) * 2
                    self.assertEqual(command_codes(broken, finds)[1], [code], finds)
                    self.assertEqual(command_codes(fixed, fixes), (0, []), fixes)
                elif code in RESOLVED:
                    self.assertEqual(resolved_codes(broken, EARLIER.get(code)), [code], broken)
                    self.assertEqual(resolved_codes(fixed), [], fixed)
                else:
                    self.assertEqual(codes(broken), [code], broken)
                    self.assertEqual(codes(fixed), [], fixed)
                self.assertTrue(fix and fix[0].islower(), "the fix reads as a phrase after 'Fixed ('")

    def test_explain_shows_them(self):
        lines = explain_code("NAME_UNDEFINED")
        text = "\n".join(lines)
        self.assertIn("Broken:", text)
        self.assertIn("widht", text)
        self.assertIn("Fixed (", text)

    def test_a_choose_example_says_it_is_resolved(self):
        self.assertEqual([c for c in RESOLVED if c not in EXAMPLES], [])
        self.assertIn("after `veyra resolve`", "\n".join(explain_code("CHOICE_PLACEMENT")))

    def test_a_project_example_shows_its_files(self):
        projects = [c for c, (_, b, _) in EXAMPLES.items() if isinstance(b, dict)]
        self.assertTrue(projects)
        text = "\n".join(explain_code(projects[0]))
        self.assertIn("-- veyra.toml", text)
        self.assertIn("-- src/main.vey", text)


if __name__ == "__main__":
    unittest.main()
