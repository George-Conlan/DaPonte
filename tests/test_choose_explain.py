"""What `choose` tried and why (roadmap item 175): after `daponte resolve`, `daponte explain` on a chosen constant lists
every candidate with its objective and the constraints it met or missed, and marks the pick."""

import unittest

from test_choose import Project


class ChooseExplain(unittest.TestCase):
    def setUp(self):
        self.p = Project()

    def tearDown(self):
        self.p.close()

    def test_the_search_is_shown(self):
        rc, text = self.p.run("resolve")
        self.assertEqual(rc, 0, text)
        rc, text = self.p.run("explain", "forearm")
        self.assertEqual(rc, 0, text)
        self.assertIn("chosen by daponte resolve: 170 mm (grid, 11 candidates", text)
        self.assertIn("[1] upper + forearm >= reach_needed", text)
        self.assertIn("150 mm", text)
        self.assertIn("[1] ✗ off by", text)  # too short to reach: by how much
        self.assertIn("<- the pick", text)
        pick = next(line for line in text.splitlines() if "<- the pick" in line)
        self.assertIn("170 mm", pick)
        self.assertIn("[1] ✓", pick)


if __name__ == "__main__":
    unittest.main()
