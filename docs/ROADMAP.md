# Da Ponte roadmap

Da Ponte is complete against its specification (revision 1.0): every spec test ID and every diagnostic code is
tested, all 21 annotations are supported, and the compiler is written in Da Ponte itself, built natively from a
Python stage 0.

## Done

- The core language: units and dimensions, `Int`, `Option`/`Result` with `match`, generics, text, rotations,
  wrenches and twists, clocks and measurements, `choose` and `daponte resolve`, provenance, doc comments and the
  frozen grammar (spec 5.5).
- Packages, builds and reproducibility: `[targets]`, the build cache, `daponte build`, `daponte explain`, deploy
  bundles and extensions.
- Tooling: the language server, formatter, `daponte view`, `daponte diagram`, and the editor extensions.
- Engineering domains: `@cad` (sketches, features, assemblies, blueprints, SolidWorks export), `@mechanics`,
  `@motion`, `@sim`, analysis and optimisation, fabrication (CNC, printing), `@electrical` and PCB, sensing and
  estimation, `@control`, `@device` drivers, firmware generation, `@teleop`, and whole-robot systems.
- Self-hosting: the compiler, checker, evaluator and back ends written in Da Ponte, compiling to native code and
  calling C libraries directly.
- The post-self-hosting audit: every crash, silent mistake and disagreement it found between the two compilers,
  the native back ends and device code is fixed, or decided and documented.
- Da Ponte on its own: `daponte` is one program written in Da Ponte, with its standard library, runtime and workers
  beside it, and no Python needed to run it; releases for Windows, Linux and macOS, installers, and a VS Code
  extension with Da Ponte inside, released as v0.5.0 (2026-12-14); the extension is on the VS Code Marketplace as Da Ponte (georgeconlan.daponte). On Linux the CAD worker links the system's Open CASCADE, shipped beside it.
- Engines start to finish (2026-12-15): blade shapes from a stage's flow angles (airfoils, blade sections, lofts,
  root fillets); `std.lathe` (facing, drilling, boring, roughing, finishing, grooving, threading, parting off);
  `std.mill3d` (3D roughing, scallop-height finishing, waterline walls, checked by replaying the G-code);
  `std.heat` (recuperators, recuperated cycles, flames at chemical equilibrium); `std.lpbf` (metal powder-bed
  builds: orientation, supports, thin walls, trapped powder); `std.combustor` (sizing, air split, hole layout,
  pattern factor); a 36 kW recuperated microturbine in one file (examples/microturbine.dp).
- Tilted (3+2) and 4-axis rotary milling: indexed faces and a finish wrapped round a bar, checked by replaying the
  G-code (no gouge past the tolerance, the holder kept clear).
- JavaScript target (`daponte compile --target js`): functions, constants and controllers as one ES module for a web
  page or a simulator, written the same by both compilers; Ints stay exact (BigInt); faults are recorded, never
  thrown.
- Lattice and gyroid walls for printed parts and heat exchangers (`std.lattice`), written as watertight STL.
- Flank milling (simultaneous 5-axis): `mill3d.swarf` finishes ruled walls with the side of a flat end mill under
  tool centre point control (G43.5), the tool pushed out where a wall twists; checked by replaying the G-code
  against the part's exact surface.
- Point milling (simultaneous 5-axis): `mill3d.point` finishes curved walls with a ball-nose, level by level, the
  tool leaning out from the wall and back from its travel, and leaning further where its shank or holder would
  strike the part (under an overhang); checked by replaying the G-code against the part's exact surface.
- Blade milling (simultaneous 5-axis): `mill3d.blades` finishes a blisk's blades and the floor between them round
  the part's axis, leaning under the blades' twist.
- Impeller milling (simultaneous 5-axis): `mill3d.impeller` finishes a compressor wheel's passages along their flow
  lines between the hub and shroud curves, the tool turning from along the axis at the inlet to out along the
  radius at the exit.
- Bull-nose end mills (`mill3d.bull_mill`): roughing with a round-cornered tool, every path found for its true
  shape and checked against a brute-force search.
- A benchmark that could prove Da Ponte wrong. It has 70 engineering mistakes (ten are real accidents), 99 real bugs
  from ArduPilot, PX4, ROS packages and other public projects, and 32,162 mistakes planted by a program. Each of the
  first two kinds is also written in Python with the pint units library and has a corrected twin that must pass. What
  Da Ponte misses is listed with the rest ([results](../benchmarks/RESULTS.md),
  [planted mistakes](../benchmarks/MUTATION.md), [ROBUST](../benchmarks/ROBUST.md)).
- Signs on single numbers: `Length<up>`, `LinearSpeed<down>` and the other axis directions cannot be mixed up.
  Angles converted by hand (`* 180 / pi` on an angle) and angles written as a rounded pi (`3.1416 rad`) are
  warnings.
- Planning speed, first steps: std.mill3d's surface queries built in to both compilers (a small 5-axis job went
  from 179 s to 15 s), single-threaded reference counts in the native code (about 11% faster), and test runs that
  skip what has not changed.
- Code and drawing together: **Da Ponte: Edit Model in 3D** (drag a dimension in the 3D view and the number changes
  in the source), **Da Ponte: Sketch Outline** (a 2D sketcher for `cad.outline`), and SolidWorks in the loop
  (`daponte build --format solidworks` writes the dimensions as global variables; change them in SolidWorks and
  `daponte pull` brings them back into the source).
- The whole turbojet in one file (`examples/turbojet.dp`): the combustor sized from the cycle and its liner
  printed in Inconel 718, the shaft turned from bar, the compressor wheel and turbine blisk roughed and finished
  on a 5-axis machine. A wheel whose blades repeat is planned in one sector and turned round for the rest
  (`copies:`), after checking the part is the same in every sector.

## Next

- Planning speed: building the whole turbojet still takes hours, most of it the turbine blisk's 5-axis finish;
  the target is minutes.
- Onshape in the loop, as SolidWorks is (it needs an account's API keys).
- Hardware qualification on real robots: joint direction, units, input-age policy, fault behaviour and timing,
  measured on the chip, with predicted versus measured results recorded in `docs/EVALUATION.md`.

## Parked

- A Java VM back end beyond the current Java class output.
