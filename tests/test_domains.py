"""Domain registry (roadmap Phase 1; spec 14.1)."""

import re
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte import domains

SRC = Path(__file__).resolve().parents[1] / "src" / "daponte"


class Registry(unittest.TestCase):
    def test_every_domain_provides_the_hooks(self):
        for ns, d in domains.REGISTRY.items():
            with self.subTest(domain=ns):
                self.assertTrue(callable(d.module.ret_type))
                self.assertTrue(callable(d.module.call))
                self.assertIsInstance(d.signatures, dict)

    def test_a_domain_cannot_be_replaced_silently(self):
        with self.assertRaises(ValueError):
            domains.register("std.cad", "cad", domains.REGISTRY["std.cad"].module)

    def test_checker_and_evaluator_do_not_name_domains(self):
        for name in ("checker.py", "evaluator.py"):
            text = (SRC / name).read_text(encoding="utf-8")
            hits = re.findall(r"\bstd_(?:cad|mechanics|motion|sim|cnc|electrical)\.\w+\(", text)
            self.assertEqual(hits, [], f"{name} calls domain code directly: {hits}")


if __name__ == "__main__":
    unittest.main()
