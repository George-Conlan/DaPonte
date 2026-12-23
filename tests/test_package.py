"""daponte init, daponte package check, daponte package pack (spec 12.10)."""

import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = main(list(args))
    return rc, out.getvalue()


class Init(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_library_template_passes_its_own_check(self):
        rc, text = run("init", "arm-kit", "--library", "--dir", str(self.base / "arm-kit"))
        self.assertEqual(rc, 0, text)
        root = self.base / "arm-kit"
        for f in ("daponte.toml", "src/lib.dp", "README.md", ".gitignore"):
            self.assertTrue((root / f).is_file(), f)
        self.assertIn('kind = "library"', (root / "daponte.toml").read_text(encoding="utf-8"))
        self.assertIn("module arm_kit {", (root / "src/lib.dp").read_text(encoding="utf-8"))
        rc, text = run("package", "check", str(root))
        self.assertEqual(rc, 0, text)
        self.assertIn("package check passed (library arm-kit 0.1.0)", text)

    def test_application_template(self):
        rc, _ = run("init", "bench", "--dir", str(self.base / "bench"))
        self.assertEqual(rc, 0)
        rc, text = run("eval", str(self.base / "bench/src/main.dp"))
        self.assertIn("example_length = 100 mm", text)

    def test_never_replaces_a_project(self):
        run("init", "a", "--dir", str(self.base / "a"))
        manifest = (self.base / "a/daponte.toml").read_text(encoding="utf-8")
        rc, text = run("init", "a", "--library", "--dir", str(self.base / "a"))
        self.assertEqual(rc, 1)
        self.assertIn("never replaces an existing project", text)
        self.assertEqual((self.base / "a/daponte.toml").read_text(encoding="utf-8"), manifest)
        rc, text = run("init", "Bad Name", "--dir", str(self.base / "b"))
        self.assertEqual(rc, 1)


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "kit"
        run("init", "kit", "--library", "--dir", str(self.root))

    def write(self, rel: str, text: str) -> None:
        (self.root / rel).write_text(text, encoding="utf-8")

    def test_library_requirements(self):
        (self.root / "README.md").unlink()
        manifest = (self.root / "daponte.toml").read_text(encoding="utf-8")
        self.write("daponte.toml", "\n".join(l for l in manifest.splitlines() if not l.startswith("license")) + "\n")
        self.write("src/lib.dp", "module kit {\n    const hidden = 1;\n}\n")
        rc, text = run("package", "check", str(self.root))
        self.assertEqual(rc, 1)
        for need in ("needs a license", "needs a README", "exports nothing"):
            self.assertIn(need, text)

    def test_undocumented_exports_warn(self):
        self.write("src/lib.dp", "module kit {\n    export const plain = 1;\n}\n")
        rc, text = run("package", "check", str(self.root))
        self.assertEqual(rc, 0)
        self.assertIn("PACKAGE_UNDOCUMENTED", text)
        self.assertIn("1 warning(s)", text)

    def test_every_source_file_must_check(self):
        self.write("src/extra.dp", "module extra {\n    const a: Length = 3 s;\n}\n")
        rc, text = run("package", "check", str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("TYPE_UNIT_MISMATCH", text)

    def test_targets_must_resolve(self):
        with open(self.root / "daponte.toml", "a", encoding="utf-8") as f:
            f.write('\n[targets.fw]\nkind = "firmware"\nexport = "nowhere"\n')
        rc, text = run("package", "check", str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("TARGET_EXPORT_INVALID", text)

    def test_manifest_names_and_versions(self):
        manifest = (self.root / "daponte.toml").read_text(encoding="utf-8")
        self.write("daponte.toml", manifest.replace('version = "0.1.0"', 'version = "one"'))
        rc, text = run("package", "check", str(self.root))
        self.assertIn("MAJOR.MINOR.PATCH", text)
        self.write("daponte.toml", manifest.replace('kind = "library"', 'kind = "plugin"'))
        rc, text = run("package", "check", str(self.root))
        self.assertIn('kind is "application" or "library"', text)


class Pack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "kit"
        run("init", "kit", "--library", "--dir", str(self.root))
        (self.root / "build").mkdir()
        (self.root / "build/junk.stl").write_text("x", encoding="utf-8")

    def test_archive_is_deterministic_and_complete(self):
        rc, first = run("package", "pack", str(self.root))
        self.assertEqual(rc, 0, first)
        rc, second = run("package", "pack", str(self.root))
        sha = [line.split()[-1] for line in first.splitlines() if "sha256" in line]
        self.assertTrue(sha and sha[0] in second)
        self.assertIn("nothing was published", first)
        with zipfile.ZipFile(self.root / "dist/kit-0.1.0.zip") as z:
            names = z.namelist()
            self.assertTrue(all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist()))
        self.assertEqual(names, ["kit-0.1.0/README.md", "kit-0.1.0/daponte.toml", "kit-0.1.0/src/lib.dp"])

    def test_a_failing_package_is_not_packed(self):
        (self.root / "src/lib.dp").write_text("module kit {\n    export const a: Length = 1 s;\n}\n", encoding="utf-8")
        rc, text = run("package", "pack", str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("nothing was packed", text)
        self.assertFalse((self.root / "dist").exists())


if __name__ == "__main__":
    unittest.main()
