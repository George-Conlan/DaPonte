# Veyra roadmap

Veyra is complete against its specification (revision 1.0): every spec test ID and every diagnostic code is
tested, all 21 annotations are supported, and the compiler is written in Veyra itself, built natively from a
Python stage 0.

## Done

- The core language: units and dimensions, `Int`, `Option`/`Result` with `match`, generics, text, rotations,
  wrenches and twists, clocks and measurements, `choose` and `veyra resolve`, provenance, doc comments and the
  frozen grammar (spec 5.5).
- Packages, builds and reproducibility: `[targets]`, the build cache, `veyra build`, `veyra explain`, deploy
  bundles and extensions.
- Tooling: the language server, formatter, `veyra view`, `veyra diagram`, and the editor extensions.
- Engineering domains: `@cad` (sketches, features, assemblies, blueprints, SolidWorks export), `@mechanics`,
  `@motion`, `@sim`, analysis and optimisation, fabrication (CNC, printing), `@electrical` and PCB, sensing and
  estimation, `@control`, `@device` drivers, firmware generation, `@teleop`, and whole-robot systems.
- Self-hosting: the compiler, checker, evaluator and back ends written in Veyra, compiling to native code and
  calling C libraries directly.
- The post-self-hosting audit: every crash, silent mistake and disagreement it found between the two compilers,
  the native back ends and device code is fixed, or decided and documented.
- Veyra on its own: `veyra` is one program written in Veyra, with its standard library, runtime and workers
  beside it, and no Python needed to run it; releases for Windows, Linux and macOS, installers, and a VS Code
  extension with Veyra inside, released as v0.5.0 (2026-12-14); the extension is on the VS Code Marketplace as Veyra Language (georgeconlan.veyra-lang). On Linux the CAD worker links the system's Open CASCADE, shipped beside it.
- Engines start to finish (2026-12-15): blade shapes from a stage's flow angles (airfoils, blade sections, lofts,
  root fillets); `std.lathe` (facing, drilling, boring, roughing, finishing, grooving, threading, parting off);
  `std.mill3d` (3D roughing, scallop-height finishing, waterline walls, checked by replaying the G-code);
  `std.heat` (recuperators, recuperated cycles, flames at chemical equilibrium); `std.lpbf` (metal powder-bed
  builds: orientation, supports, thin walls, trapped powder); `std.combustor` (sizing, air split, hole layout,
  pattern factor); a 36 kW recuperated microturbine in one file (examples/microturbine.vey).
- Tilted (3+2) and 4-axis rotary milling: indexed faces and a finish wrapped round a bar, checked by replaying the
  G-code (no gouge past the tolerance, the holder kept clear).
- JavaScript target (`veyra compile --target js`): functions, constants and controllers as one ES module for a web
  page or a simulator, written the same by both compilers; Ints stay exact (BigInt); faults are recorded, never
  thrown.
- Lattice and gyroid walls for printed parts and heat exchangers (`std.lattice`), written as watertight STL.
- Flank milling (simultaneous 5-axis): `mill3d.swarf` finishes ruled walls with the side of a flat end mill under
  tool centre point control (G43.5), the tool pushed out where a wall twists; checked by replaying the G-code
  against the part's exact surface.
- Point milling (simultaneous 5-axis): `mill3d.point` finishes curved walls with a ball-nose, level by level, the
  tool leaning out from the wall and back from its travel, and leaning further where its shank or holder would
  strike the part (under an overhang); checked by replaying the G-code against the part's exact surface.

## Next

- Point milling across a surface for blade and impeller passages (flow lines between two curves), and bull-nose
  tools.
- Hardware qualification on real robots: joint direction, units, input-age policy, fault behaviour and timing
  measured on the chip, with predicted versus measured results recorded in `docs/EVALUATION.md`.

## Parked

- A Java VM back end beyond the current Java class output.
