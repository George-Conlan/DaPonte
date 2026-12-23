"""A real C library from Da Ponte (roadmap item 178j): Gmsh's C API (gmshc.h, OpenCascade underneath) declared in an
@native module and called with arrays, outputs through pointers and the library's own free function, by the
evaluator (a constant) and by a native program, which give the same lines."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte.driver import check_file, evaluate

try:
    import gmsh as _gmsh

    LIB = Path(_gmsh.libpath).parent
    INCLUDE = LIB.parent / "include"
    NAME = Path(_gmsh.libpath).name
    DLL = Path(NAME).stem if NAME.endswith(".dll") else NAME.split(".")[0].removeprefix("lib")  # gmsh-4.15, or gmsh
    HAVE_GMSH = (INCLUDE / "gmshc.h").is_file()
except Exception:  # noqa: BLE001  (not installed, or no library in the wheel)
    HAVE_GMSH = False

SOURCE = """module meshed {
    import std.io as io;

    @native(header: "<gmshc.h>", include: ["INCLUDE"], library_paths: ["LIB"], libraries: ["DLL"], free: "gmshFree")
    module gmsh {
        export record Started { argv: Text; ierr: Int; }
        export record Tagged { tag: Int; ierr: Int; }
        export record Weighed { mass: Scalar; ierr: Int; }
        export record Nodes { tags: Array<Int>; coord: Array<Scalar>; parametric: Array<Scalar>; ierr: Int; }
        export fn gmshInitialize(argc: Int, read_config: Int, run: Int) -> Started;
        export fn gmshOptionSetNumber(name: Text, value: Scalar) -> Int;
        export fn gmshModelAdd(name: Text) -> Int;
        export fn gmshModelOccAddBox(x: Scalar, y: Scalar, z: Scalar, dx: Scalar, dy: Scalar, dz: Scalar, tag: Int) -> Tagged;
        export fn gmshModelOccSynchronize() -> Int;
        export fn gmshModelOccGetMass(dim: Int, tag: Int) -> Weighed;
        export fn gmshModelMeshGenerate(dim: Int) -> Int;
        export fn gmshModelMeshGetNodes(dim: Int, tag: Int, boundary: Int, parametric: Int) -> Nodes;
        export fn gmshFinalize() -> Int;
    }

    /// A 10 x 20 x 30 box from OpenCascade: its volume, and the nodes of its mesh.
    fn box_facts(size: Scalar) -> Array<Text> {
        const started = gmsh.gmshInitialize(0, 0, 0).ierr;
        const quiet = gmsh.gmshOptionSetNumber("General.Terminal", 0.0);
        const named = gmsh.gmshModelAdd("box");
        const box = gmsh.gmshModelOccAddBox(0.0, 0.0, 0.0, 10.0, 20.0, 30.0, -1);
        const synced = gmsh.gmshModelOccSynchronize();
        const sized = gmsh.gmshOptionSetNumber("Mesh.MeshSizeMax", size);
        const mass = gmsh.gmshModelOccGetMass(3, box.tag);
        const meshed = gmsh.gmshModelMeshGenerate(3);
        const nodes = gmsh.gmshModelMeshGetNodes(-1, -1, 0, 0);
        const done = gmsh.gmshFinalize();
        const errors = started + quiet + named + box.ierr + synced + sized + mass.ierr + meshed + nodes.ierr + done;
        return ["volume " + text(mass.mass), "nodes " + text(len(nodes.tags)) + " " + text(len(nodes.coord) == 3 * len(nodes.tags)),
                "errors " + text(errors)];
    }

    export const facts = box_facts(8.0);

    export fn main(args: Array<Text>) -> Int {
        for line in box_facts(8.0) { io.print(line); }
        return 0;
    }
}
"""


def source_in(tmp: str) -> Path:
    text = (SOURCE.replace("INCLUDE", INCLUDE.as_posix()).replace('["LIB"]', f'["{LIB.as_posix()}"]')
            .replace('["DLL"]', f'["{DLL}"]'))
    src = Path(tmp) / "meshed.dp"
    src.write_text(text, encoding="utf-8")
    return src


@unittest.skipUnless(HAVE_GMSH and shutil.which("g++"), "needs Gmsh's C API (pip install gmsh) and g++")
class Gmsh(unittest.TestCase):
    def test_the_evaluator_and_a_program_agree(self):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            r = check_file(source_in(tmp))
            self.assertTrue(r.ok, [d.render() for d in r.diags])
            values = {s.name: v for s, v in evaluate(r).values}
            self.assertFalse(r.diags.has_errors, [d.render() for d in r.diags])
            exe = native.build(source_in(tmp), Path(tmp) / "out", "meshed")
            env = dict(os.environ, PATH=str(LIB) + os.pathsep + os.environ.get("PATH", ""))
            run = subprocess.run([str(exe)], capture_output=True, timeout=300, env=env)
        self.assertEqual(values["facts"][0], "volume 6000")
        self.assertEqual(values["facts"][2], "errors 0")
        self.assertRegex(values["facts"][1], r"^nodes [1-9]\d* true$")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.decode("utf-8").splitlines(), values["facts"])


if __name__ == "__main__":
    unittest.main()
