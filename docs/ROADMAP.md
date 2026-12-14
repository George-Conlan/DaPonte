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
  extension with Veyra inside.

## Next

- The first release (v0.5.0) and the VS Code Marketplace.
- CAD on Linux without Python: Gmsh's Linux builds hide the Open CASCADE the CAD worker links, so the Linux
  release leaves that worker out for now.
- Hardware qualification on real robots: joint direction, units, input-age policy, fault behaviour and timing
  measured on the chip, with predicted versus measured results recorded in `docs/EVALUATION.md`.

## Parked

- A Java VM back end beyond the current Java class output.
