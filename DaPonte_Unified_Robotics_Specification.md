# Da Ponte Unified Robotics Language

Implementation specification · Revision 1.0

Owner: George Conlan  
Prepared: 24 November 2026 (revision 0.5: 22 November 2026; revision 0.4: 19 November 2026)  
Deliverable: language and platform specification for the implementing team  
Status: the implemented contract of the reference implementation in this repository; limits are stated where they apply  
Working language name: Da Ponte; naming and availability remain separate decisions

> Describe a robot once. Use that description to design its parts, plan manufacturing, define its mechanics, simulate behavior, and program its movement. Every stage retains the identity, units, coordinate frames, assumptions, and revision of the physical objects it uses.

Revision 1.0 is the contract the reference implementation in this repository (`src/daponte`, Python 3.11 or later) meets. Every section has an implementation, described in its **Implementation** notes. Each note states what is built, how it was checked, and what it does not do. Where a note and older text disagree, the note is the contract. The conformance index (`tools/conformance.py`) maps every test ID in Section 18 to a passing test, and the diagnostic registry (`src/daponte/diagnostic_codes.py`) lists every code with its meaning. The remaining open work is physical: running the reference arm on chosen hardware (Section 2, M5). That work waits on hardware choices, not on the language.

The examples are programs that check and run. The repository's `examples/` folder holds complete reference projects across the scope:
- robots: an arm, a spider, an FTC robot, bipeds, drones and an underwater vehicle;
- engines: a V8 engine and a hobby turbojet;
- vehicles: an electric car and a small electric aircraft;
- products and electronics: a water bottle, a RISC-V chip and a single-board computer;
- a Dyson swarm study.

Package names and component models in specification examples remain illustrative unless they are identified as existing software.

### Revision 1.0 scope

Revision 1.0 keeps the revision 0.5 language and its 20 annotations, and records what implementation added; implementation added one annotation, the role `@native` (C functions for native programs), making 21.

- **Robots of any kind** (Phase 18): kinematic trees, legged gaits, biped walking, drivetrains, grippers, whole-robot systems, ROS 2 packages, a Java backend for FTC, drones, underwater vehicles and mobile manipulators.
- **Engineering analysis** (Phases 16, 16b): FEA and CFD through established solvers (Gmsh with CalculiX, OpenFOAM), topology optimization, piston engines and gas turbines, rotordynamics, and hot-section life.
- **Vehicles and aircraft** (Phase 17): vehicle dynamics, drive cycles, suspension, batteries, motors, high-voltage systems, combustion powertrains, aircraft aerodynamics, stability, structures and composites, and propellers.
- **Products, chips, computers and space** (Phase 19).

Each `std` namespace is listed in Section 9 with its contract. In every domain Da Ponte owns the model, units, provenance and pass, fail or unknown verdicts; mature tools do the numerics.

### Revision 0.5 scope

Revision 0.5 consolidates the annotation catalog from 38 annotations to 20 (16 domain, 4 role) without removing capability: merged domains keep their contracts as library namespaces or annotation arguments (Section 4). It names a six-annotation first edition. It also adds eight core-language features that work across every domain rather than adding new domains:

| Feature | Section | Summary |
|---|---|---|
| Toleranced quantities | [6.8](#68-toleranced-quantities) | `220 mm ± 0.15 mm` is a value; tolerances propagate and report their contributors |
| Provenance types | [7.7](#77-provenance-in-the-type-system) | `Measured<T>`, `Catalog<T>`, `Synthetic<T>` and others; deployment policies check them |
| Rate-typed signals | [6.9](#69-rate-typed-signals-and-latency-budgets) | `Signal<Angle, 500 Hz>`; rate mismatches and latency budgets are checked |
| Impact analysis | [16.6](#166-impact-analysis-daponte-impact) | `daponte impact` lists what a change invalidates and which checks newly fail |
| `choose` expressions | [9.11](#911-choose-expressions) | Leave a bounded design value open; a recorded search job resolves it |
| Keep-out zones | [9.12](#912-keep-out-zones) | Declared forbidden regions are checked against plans and teleoperation targets |
| Demonstration to source | [11.7](#117-demonstration-to-source-daponte-teach) | `daponte teach` turns a glove demonstration into reviewable `@motion` source |
| Model-versus-recording diff | [16.7](#167-model-versus-recording-diff-daponte-diff) | `daponte diff` compares simulated and recorded runs with units and alignment |

Revision 0.4 completed the optional PCB integration contract and aligns it with shared identity, electrical interfaces, deployment, packaging, diagnostics, and acceptance testing. It preserves the full robotics-language scope and the existing implementation milestones. PCB support is a separately qualified integration path, not a prerequisite for the reference arm.

The PCB application remains the source of truth for circuit design and board layout. Da Ponte reuses a pinned board snapshot to connect mechanical geometry, system wiring, and explicitly declared device bindings. No feature in this document should be interpreted as already implemented unless implementation evidence is supplied separately.

### Reading map

1. [Product contract and decisions](#1-product-contract-and-decisions)
2. [Reference robot and defining demonstration](#2-reference-robot-and-defining-demonstration)
3. [Language structure and annotation semantics](#3-language-structure-and-annotation-semantics)
4. [The 21 annotations](#4-the-21-annotations)
5. [Core language and type system](#5-core-language-and-type-system)
6. [Units, geometry, frames, and time](#6-units-geometry-frames-and-time)
7. [Shared robot model and revision identity](#7-shared-robot-model-and-revision-identity)
8. [Compiler architecture and intermediate representations](#8-compiler-architecture-and-intermediate-representations)
9. [Domain contracts](#9-domain-contracts)
10. [Manufacturing, CNC, and PCB integration](#10-manufacturing-cnc-and-pcb-integration)
11. [Runtime, controllers, and physical devices](#11-runtime-controllers-and-physical-devices)
12. [Libraries and package system](#12-libraries-and-package-system)
13. [Physical component libraries](#13-physical-component-libraries)
14. [Custom domains and backend extensions](#14-custom-domains-and-backend-extensions)
15. [Complete illustrative project](#15-complete-illustrative-project)
16. [Build system, CLI, and artifacts](#16-build-system-cli-and-artifacts)
17. [Diagnostics and developer experience](#17-diagnostics-and-developer-experience)
18. [Testing and acceptance criteria](#18-testing-and-acceptance-criteria)
19. [Implementation sequence and ownership](#19-implementation-sequence-and-ownership)
20. [Performance, optimization, and reproducibility](#20-performance-optimization-and-reproducibility)
21. [Decisions and explicit limits](#21-decisions-and-explicit-limits)
22. [Prior art and technical references](#22-prior-art-and-technical-references)
23. [Handoff checklist and glossary](#23-handoff-checklist-and-glossary)

## 1. Product contract and decisions

### 1.1 The problem being solved

The practical complaint behind Da Ponte is that prototyping takes too long: CAD, manufacturing, assembly, programming, simulation, and tuning often require separate representations and repeated manual updates. The language should allow useful work on these stages to overlap and make changes traceable across them.

The first useful customer is a builder working on a small robotic arm and a wearable glove controller. The first external audience would be builders of similar small robots. Broad adoption and performance advantages are hypotheses to evaluate through use.

### 1.2 Normative language

MUST identifies a requirement for an implementation claiming support for the applicable feature. SHOULD identifies a preferred behavior whose deviation must be documented. MAY identifies an optional capability. These words describe this project's contract; they are not external certification claims.

Every feature has a release stage. A future feature is not a requirement for an earlier milestone. An unsupported feature MUST produce an explicit diagnostic; accepting syntax while silently dropping its meaning is nonconforming.

### 1.3 Decisions fixed by this specification

| Topic | Decision |
|---|---|
| Overall architecture | One core language, domain modules, a shared physical model, and multiple backends |
| Annotation purpose | `@` selects domain semantics or a module role; it does not itself execute hardware |
| Unannotated modules | Shared core: values, types, pure functions, and composition |
| Source format | UTF-8 `.dp` files; each file contains one root module |
| Library identity | Package identity, version, resolved content identity, and explicit public API |
| Visibility | Private by default; `export` is required for access from another module |
| Units | SI-normalized quantities with dimensional and semantic-kind checks |
| Frames | Named, typed coordinate frames and explicit transforms |
| Cross-domain connection | Shared typed objects and defined transformations, with approximation metadata |
| Hardware execution | Separate from parsing, importing, checking, and artifact generation |
| Initial geometry scope | Parametric rigid parts and named features |
| Initial robot scope | A fixed-base, tree-structured rigid arm; five revolute joints in the reference project |
| Initial manufacturing scope | A bounded set of 2.5D milling operations for one declared machine/postprocessor profile |
| Initial simulation scope | One supported rigid-body engine and explicit actuator/contact assumptions |
| PCB integration | Optional adapters sharing board geometry and explicit electrical interfaces with existing PCB tools; include only when they reduce duplicated work |
| First proof | A forearm-length revision propagates through manufacturing, simulation, and motion checks |

### 1.4 What counts as success

The language succeeds when a user can make a meaningful robot revision with fewer duplicated edits, catch a consequential inconsistency before fabrication or deployment, and understand the source of a failed check. Measure these against a documented workflow using separate tools or scripts.

A broad feature list, attractive syntax, or generated files alone does not establish success. Neither does a simulation establish that the manufactured robot will behave identically.

### 1.5 Scope boundaries

The platform covers the robotics workflow and, since revision 1.0, the wider engineering work robots and machines depend on: structures, fluids, engines, vehicles, aircraft, products, electronics and chips. Each domain is bounded by what its models can honestly claim, and its Implementation notes say so: rigid-body dynamics, linear elastic FEA, RANS or inviscid CFD, meanline turbomachinery, a vortex lattice, single-zone engine cycles, and so on.

Still outside the contract:
- arbitrary closed-loop mechanisms beyond the provided drivetrains and suspensions;
- general five-axis machining;
- universal motor drivers;
- explicit-dynamics impact;
- large-eddy combustion simulation;
- sign-off for chips (power grids, extraction from the routed layout, DRC and LVS);
- claims of global optimality from `choose` and `@optimize`.

The team owns the language's semantics, shared representations, checks and interfaces, and reuses mature numerical and geometry tools. Da Ponte has no CAD kernel or physics solver of its own: it drives Open CASCADE (through CadQuery), MuJoCo, Gmsh, CalculiX, OpenFOAM, PrusaSlicer, Yosys, Icarus Verilog, Verilator and OpenSTA. A missing tool is reported, never silently skipped.

## 2. Reference robot and defining demonstration

### 2.1 Reference system

Use a real five-axis robotic arm, with its actual mechanical dimensions and actuators supplied as project data. Do not invent motor ratings, transmission efficiencies, tool capabilities, or calibration values. The glove is an input device supplying operator intent; the robot's mechanics and controller determine the feasible motion.

Until actual hardware data is available, the reference project MUST label its dimensions and motor profiles as synthetic. An illustrative model is suitable for compiler and integration tests, but does not establish the real arm's performance.

### 2.2 The signature revision

Change a declared forearm length from 180 mm to 220 mm in a synthetic reference project. Keep the same high-level reach task.

Expected behavior:

1. The link's design geometry changes.
2. Named datums and features are preserved where their authored meaning remains valid.
3. Mass properties are recomputed under the declared material assumptions.
4. Mechanical joint transforms and affected kinematic calculations update.
5. Manufacturing operations reference the revised features.
6. Tool, machine, stock, and fixture checks run again where affected.
7. The reach task is solved again; the prior joint trajectory is not assumed valid.
8. Selected dynamics and simulation checks rerun.
9. Every output identifies its input model revision.
10. If the new design fails a constraint, the user sees a concrete explanation and source reference.

Manufacturing, assembly, and calibration follow artifact generation. Software cannot change the length of the existing physical link. The installed robot revision must be updated explicitly after the physical change.

### 2.3 Five-axis motion constraint

A general tool pose has three translational and three rotational coordinates. A five-joint arm generally cannot independently satisfy arbitrary values for all six. The reference task SHOULD specify tool position plus tool-axis direction, leaving roll free where the mechanism permits it. This still requires reachability and singularity checks; five constraints do not guarantee a solution.

### 2.4 Demonstrations after the first revision works

- Glove operation: map calibrated glove input to feasible arm targets and rehearse the mapping in simulation.
- Teaching by demonstration: record a glove-guided motion and generate reviewable `@motion` source from it (Section 11.7).
- Tolerance budget: report the tool-position error that the declared part tolerances and joint backlash allow, with each contributor's share (Section 6.8).
- Design search: compare a bounded family of link dimensions and catalog motors under explicit reach, torque, mass, and manufacturing constraints.
- Failure investigation: replay recorded observations in analysis or simulation while showing the model and controller revision used.
- Inspection feedback: compare manufactured feature measurements with nominal geometry and introduce a separate measured model.

These demonstrations should reuse the same language objects. They should not become disconnected example applications with separately maintained robot definitions.

## 3. Language structure and annotation semantics

### 3.1 One language with domain modules

The core syntax, import system, visibility rules, units, types, and diagnostic conventions are shared. A domain contributes typed operations, rules, and transformations. Users do not switch to a different parser or unrelated embedded language inside every module.

Canonical form:

```dp
@cad module geometry {
    import std.cad as cad;
    export const plate = cad.box(size: [120 mm, 40 mm, 8 mm]);
}
```

An annotation MUST precede the module it qualifies. An annotation is not a global mode that accidentally affects later files. Its scope ends with the module's closing brace.

### 3.2 Root and nested modules

Each source file has one root module. It may contain imports, declarations, and nested modules. The package manifest identifies its entry file; a package import binds the entry module's public members to the requested alias. The root module's source name is descriptive and need not equal the local import alias.

```dp
module project {
    const link_length = 180 mm;

    export @cad module parts {
        import std.cad as cad;
        export const link = cad.box(size: [link_length, 30 mm, 8 mm]);
    }
}
```

Nested modules have lexical access to ancestor declarations. Sibling module references require visibility through the ancestor namespace. Domain-specific capabilities are not inherited merely through lexical nesting; each module's allowed operations come from its own domain and explicit dependencies.

### 3.3 Annotation categories

- Domain annotations: CAD, mechanics, motion, simulation, fabrication, sensing, and related computation or job domains.
- Role annotations: `@library`, `@component`, `@interface`, and `@backend` describe the public contract or implementation role of a module.

A module MAY have one domain annotation and one role annotation. Multiple domain annotations on the same module are rejected; compose separate modules instead. No domain annotation means the shared core. Role annotations alone retain core semantics and can contain explicitly annotated child modules.

There are 16 domain annotations and four role annotations in the catalog. Availability is separately gated by the supported feature set; an annotation's presence in the specification does not force every project to depend on its backend.

```dp
@library module arm_math {
    export fn average_speed(distance: Length, duration: Time) -> LinearSpeed =
        distance / duration;
}
```

`@library` does not export everything automatically. The `export` keyword still controls visibility.

### 3.4 Annotation arguments

Arguments use named fields and compile-time values:

```dp
@control(rate: 500 Hz) module tracking {
    // Controller declarations go here.
}
```

Each annotation has a schema. Unknown arguments, duplicates, invalid dimensions, and nonconstant values are errors. A target may reject a requested rate it cannot support. Parsing the rate does not establish a runtime timing guarantee.

### 3.5 Imports and operation names

Annotations do not implicitly introduce arbitrary function names. Standard operations come from explicit imports, such as `import std.cad as cad;`. The compiler can provide a small core prelude of scalar types, quantity types, and unit symbols. Domain functions remain visibly qualified in reference examples.

### 3.6 Three execution stages

| Stage | Purpose | Examples | Physical device effects |
|---|---|---|---|
| Elaboration | Resolve and construct program/model/artifact descriptions | Constants, CAD construction, robot graph construction, controller IR | None |
| Evaluation | Run an explicitly selected host job | Simulation, analysis, optimization, recorded-data replay | None unless the selected job is explicitly a hardware calibration/inspection job |
| Device runtime | Execute an explicitly deployed behavior on bound devices | Control ticks, sensor sampling, task execution | Declared device capabilities only |

An `@sim` module declares a simulation job during elaboration; it does not automatically run it during import. A `@control` module describes a controller and its functions; its periodic loop starts only through a selected runtime target.

Function signatures and domain-operation schemas carry stage and effect information. A runtime control callback cannot call a host CAD kernel. Pure numerical functions may be instantiated for both host and supported device execution.

## 4. The 21 annotations

The catalog defines the intended vocabulary. Implementation milestones in Section 19 determine when each becomes supported. Every row is planned; the existing numerical scaffold does not implement these annotations.

Revision 0.5 reduces the catalog from 38 to 20 annotations. Where revision 0.4 separated closely related work into separate annotations, revision 0.5 uses one domain annotation with standard library namespaces (for example `std.kinematics` inside `@mechanics`) or a required annotation argument (for example `@fabricate(process: cnc)`). Every contract that revision 0.4 assigned to a removed annotation still applies to the namespace or argument that replaces it.

### 4.1 Domain annotations

| Annotation | Owns | Standard namespaces | Primary shared outputs | Required check example |
|---|---|---|---|---|
| `@cad` | Parametric sketches, solids, features, part placement, material assignment | `std.cad`, `std.assembly`, `std.material` | Parts, datums, named features, assembly graph, material profiles | Invalid solid, unresolved feature, ambiguous mounting frame, missing density for a mass calculation |
| `@mechanics` | Links, joints, transmissions, forward/inverse kinematics, Jacobians, equations of motion | `std.mechanics`, `std.kinematics`, `std.dynamics` | Mechanical model, kinematic solutions, dynamic predictions | Invalid joint axis, unsatisfied pose constraint, missing inertia or actuator model |
| `@electrical` | Wiring, pin roles, voltage domains, supplies and load scenarios, optional PCB snapshots | `std.electrical`, `std.power`, `std.pcb` | Connection graph, power budgets, board views | Pin or voltage incompatibility, load beyond declared capability, stale board revision |
| `@motion` | Paths, trajectories, timing, motion constraints, keep-out zones | `std.motion` | Motion plans | Unreachable segment, joint-limit failure, keep-out violation |
| `@task` | Sequences, state machines, completion/failure transitions | `std.task` | Task graph | Missing failure transition for a required operation |
| `@control` | Feedback loops, controller state, scheduling constraints | `std.control` | Controller IR | Unsupported runtime operation or rate |
| `@teleop` | Operator-input mappings, retargeting, demonstration capture | `std.teleop` | Intent streams, demonstrations | Missing calibration or frame conversion |
| `@sensor` | Measurements, sampling, cameras, visual measurement, state estimation | `std.sensor`, `std.vision`, `std.estimate` | Sensor interfaces, detections, estimated state with uncertainty | Wrong units, missing timestamps, missing camera intrinsics, incompatible clocks |
| `@navigate` | Maps, localization and route behavior for mobile robots | `std.map`, `std.navigate` | Versioned environment models, navigation plans | Missing localization, unsupported scale/frame |
| `@sim` | Physical scenes, engine execution, initial conditions and variations, recorded-input playback | `std.sim`, `std.scenario`, `std.replay` | Simulation jobs/traces, scenario sets, replay traces | Silently missing physics, unspecified randomness, missing replay initial state |
| `@test` | Assertions, tolerances, engineering questions and margins | `std.test`, `std.analysis` | Test results, analysis reports | Claim stronger than the check performed, unsuitable model fidelity |
| `@optimize` | Objectives, design variables, constraints, `choose` resolution | `std.optimize` | Candidate designs and evidence | Infeasible candidate or unsupported variable |
| `@measure` | Calibration procedures, parameter fitting, inspection plans and tolerance comparison | `std.calibrate`, `std.inspect` | Calibration records, inspection reports | Unidentifiable fit, inadequate measurement capability |
| `@fabricate(process: …)` | Turning part geometry into a physical part: CNC, 3D printing, laser cutting | `std.cnc`, `std.print3d`, `std.laser` | Manufacturing plan/toolpath/program, print job, sheet job | Missing setup, unsupported operation, missing process profile, nonplanar laser feature |
| `@device` | Installed device identity, protocol drivers, deployment bundles | `std.device`, `std.driver`, `std.deploy` | Device bindings, runtime adapters, deployment bundles | Device revision mismatch, incompatible protocol, incompatible controller/model/device set |
| `@record` | Timestamped input/output and provenance capture | `std.record` | Run logs | Missing clock mapping or required stream |

**Implementation (`@task`).** Inside `@task` modules, `std.task` builds sequences out of steps. `task.step("reach", path:, wait:, check:, timeout:, on_fail:)`: a step takes a trajectory's duration plus any wait, and fails when its `check:` is anything but a pass (unknown is not a pass), when it takes longer than its `timeout:`, or when a simulation injects a failure. Every step must say what happens on failure: `"abort"`, `"retry"` with `retries:`, or another step to run as recovery. A step without one is `TASK_FAILURE_UNHANDLED` before anything runs. `task.sequence("pick", [steps])` runs steps in order, and repeating a step is refused. `task.simulate(task, failing: ["grip"], fail_times: 1)` runs it deterministically and reports `.outcome` (`completed`, `recovered` when a recovery step ran, `aborted`), `.duration`, `.steps_done` and a timed `.log` of every transition. A recovery leaves the robot safe and ends the task; it does not resume it. General state machines with arbitrary transitions, parallel branches and events from sensors are not in this slice; running on a real robot needs `@device` (Phase 14).

Visualization is the standard library `std.visualize`. It has no annotation, because plots and views are function calls that any domain can make. Section 9.10's visualization rules still apply to it.

`@fabricate` requires a `process` argument whose value is one of the processes supported by installed backends (`cnc`, `print3d` and `laser` in this catalog). A module fabricates using one process; a part that needs several processes uses several modules. Process-specific contracts remain as specified in Section 10.

### 4.2 Role annotations

| Annotation | Owns | Primary shared outputs | Required check example |
|---|---|---|---|
| `@library` | Reusable source-module API | Export table and package contract | Unexported symbol access |
| `@component` | Coordinated views of a physical component | Component definition | Inconsistent view identity or reference frame |
| `@interface` | Required/provided operations and ports | Typed capability contract | Missing implementation member |
| `@backend` | Target-specific implementation | Backend descriptor and lowering hooks | Unsupported IR operation or schema version |
| `@native` | C and C++ functions Da Ponte calls (item 178j) | C declarations, sources and libraries | A C function whose type has no C form; C code that cannot be built |

**Implementation (`@native`, item 178j).** `@native(header:, sources:, libraries:, include:, library_paths:, free:)` marks a module whose body-less functions are C functions, each called by its Da Ponte name; functions with bodies beside them are ordinary Da Ponte. A C function takes and gives `Scalar` (a C `double`), `Int` (`int64_t`), `Bool` (`bool`) and `Text` (UTF-8, as a `const char*`; a returned one is copied, and stays the library's); any other type, or a generic function, is `NATIVE_TYPE_UNSUPPORTED`. `header:` is `"<cmath>"` (the compiler's own header) or a file beside the source: a `.h` file is a C header and is included with C linkage, a `.hpp` a C++ one; without a header each C function the program calls gets a C prototype written from its Da Ponte types. `sources:` are compiled with the program (a `.c` file as C, others as C++), `libraries:` are linked (`-lNAME`), and `include:` and `library_paths:` are folders for the compiler and linker. The arguments are written in the source (`NATIVE_ARG_INVALID`), and a header or source beside the source must be there (`ASSET_NOT_FOUND`). `daponte compile --program` builds a program that calls them, by the native compiler. The evaluator calls them too, in a constant or `daponte run`: it builds the module once into a shared library (its header or prototypes, an exported wrapper per C function, its sources and libraries, kept under `native/ffi` in the Da Ponte home and built again when any of them changes) and gives the same values; C code that cannot be built is `NATIVE_BUILD_FAILED`. With a C header (a `.h` file, beside the source or `"<lib.h>"`), the C function's own types are read from it by the C++ compiler (`runtime/vy_ffi.hpp`, used by both compilers), so it may also take an `Array<Scalar>` or `Array<Int>` (a `const T*` and a count) and give an array or a record: what it writes through a non-const pointer is an output (`T**` and a `size_t*` an array, `char**` a text, released by the function `free:` names, or `free()`), any other pointer is a handle that crosses as an `Int`, and its results (its value, if any, then its outputs in order) are one value or the fields of a record in order. Arrays and records without a C header are `NATIVE_TYPE_UNSUPPORTED`. `daponte setup gmsh` puts a C library's header and library in the Da Ponte home's `c/include` and `c/lib` folders, which both compilers search for every `@native` module; `std.solid`, solids on OpenCascade through Gmsh's C API, is written in Da Ponte this way. The Python back end and device code refuse a C function by name. Both checkers give the same diagnostics (`tests/test_native_ffi.py`).

### 4.3 Revision 0.4 migration map

Source written against revision 0.4 MUST produce a diagnostic naming the replacement, not a generic unknown-annotation error.

| Revision 0.4 annotation | Revision 0.5 replacement |
|---|---|
| `@assembly`, `@material` | `@cad` with `std.assembly`, `std.material` |
| `@kinematics`, `@dynamics` | `@mechanics` with `std.kinematics`, `std.dynamics` |
| `@power`, `@pcb` | `@electrical` with `std.power`, `std.pcb` |
| `@vision`, `@estimate` | `@sensor` with `std.vision`, `std.estimate` |
| `@map` | `@navigate` with `std.map` |
| `@scenario`, `@replay` | `@sim` with `std.scenario`, `std.replay` |
| `@analysis` | `@test` with `std.analysis` |
| `@calibrate`, `@inspect` | `@measure` with `std.calibrate`, `std.inspect` |
| `@cnc`, `@print3d`, `@laser` | `@fabricate(process: cnc / print3d / laser)` |
| `@driver`, `@deploy` | `@device` with `std.driver`, `std.deploy` |
| `@visualize` | No annotation; import `std.visualize` |

### 4.4 The first edition

The first complete arm/glove demonstration requires six domain annotations, plus `@library` for reuse:

| Annotation | Role in the first demonstration |
|---|---|
| `@cad` | Forearm and link geometry with named features; mesh export for 3D printing |
| `@mechanics` | Five-joint rigid tree, forward/inverse kinematics, gravity torque |
| `@motion` | Tool-axis reach task, trajectory, keep-out zones |
| `@sim` | One rigid-body engine running the reach task |
| `@teleop` | Calibrated glove mapping and demonstration capture |
| `@device` | One servo bus configuration used in position-command mode |

In the first edition, the servos' internal position control stands in for a Da Ponte `@control` loop, and printed parts are produced from `@cad` mesh exports rather than a `@fabricate(process: print3d)` slicer job. Both are documented limitations, not hidden substitutions. All other annotations are reserved: the parser accepts them and the checker MUST report `ANNOTATION_NOT_YET_SUPPORTED` with the planned milestone, as required by Section 1.2.

### 4.5 Avoiding overlapping ownership

`@cad` places objects; `@mechanics` defines their movable relationships and computes kinematics and dynamics from them. `@motion` produces movement plans; `@mechanics` answers geometric and dynamic queries for those plans. `@test` with `std.analysis` asks an engineering question using a suitable model. `@device` identifies installed equipment, implements its protocol, and assembles deployment bundles; building, installing and activating a bundle remain separate operations (Section 11.6). `@task` expresses behavior across time; `@control` implements feedback at its declared rate.

`std.pcb` adapts an existing board design into declared shared views. `std.electrical` connects component ports into the robot's electrical system. `@cad` uses a board's mechanical view to construct its mounting/enclosure geometry. Owning a view does not confer ownership of the PCB source design.

Merging annotations does not merge contracts. Within one domain, each standard namespace keeps its own operation descriptors (Section 9.1), stage restrictions and failure classes. For example, a `@mechanics` module that calls `std.dynamics` still requires an actuator model for a torque-feasibility claim.

A user should not need a separate module for every small operation. Library APIs can compose the appropriate lower-level operations while preserving their typed contracts and provenance.

## 5. Core language and type system

### 5.1 Core values

The target core includes Boolean values, signed integers, finite floating-point values, text, quantities, fixed-size vectors/matrices, arrays, records, enums, optional values, results, function references, and opaque domain handles. Opaque handles include parts, frames, robot models, jobs, devices, and typed artifacts.

Numerical calculations default to binary64 floating point. A device backend may provide a separately selected numeric profile; it must not silently replace binary64 with a different precision. Integer overflow is checked by default. Division by zero and nonfinite results produce errors unless a separately documented numerical operation explicitly permits them.

**Implementation (integers).** `Int` is a signed 64-bit integer.

- **Literals.** A number written without a decimal point or an exponent (`3`, `1_000`) is an `Int`. `3.0` and `1e3` are `Scalar`, and a number with a unit is a quantity. A real literal must fit a double: one past about 1.8e308, or one other than 0 that would round to 0 (`1e-400`), is an error where it is written.
- **Arithmetic.** `+`, `-`, `*` and `^` with a non-negative literal exponent keep two `Int` operands an `Int`, and the result is exact. A literal or result outside the 64-bit range is `INT_OVERFLOW`; it never wraps. `/` always produces a `Scalar`, so `7 / 2` is `3.5` and nothing is truncated silently. Mixing an `Int` with a `Scalar` gives a `Scalar`, and `Int × Length` is a `Length`.
- **Conversions.** An `Int` is accepted wherever a `Scalar` is. The reverse needs an explicit `round(x)`, `floor(x)` or `ceil(x)`, all of which return `Int`. `round` rounds halves away from zero. These functions take a plain number (divide a quantity by a unit first: `round(len / 1 mm)`), and they reject a toleranced value unless it is written `nominal(x)`.
- **Where `Int` is required.** Range-loop bounds (`LOOP_BOUND_INVALID`), list indexes, and counts in domain calls such as tool numbers, flute counts and tab counts. A range-loop variable is an `Int`. A toleranced number is never an `Int`.
- **C++ backend.** `Int` becomes `int64_t`, and `+`, `-`, `*`, negation and powers call overflow-checked helpers that report through `daponte::fault`.

**Implementation (text).** Text exists for labels, setup sheets and messages; it is deliberately not a general string library.

- **Operations.** `"a" + "b"` joins two texts, and `==` / `!=` compare them. Other operators, and `+` between text and a number, are errors whose help says to write the value out first.
- **`text(value)`** writes out a number, quantity, Bool or enum value. A quantity appears in its display unit, with its tolerance: `"180 mm ± 0.15 mm"`. An enum value appears as its variant name.
- **`text(value, unit: "cm", digits: 1)`** chooses the unit and the number of decimals. The unit is written as text with the same rules as `[ ]` in source (`"deg/s"`, `"N*m"`, `"m/s^2"`), and it must have the value's dimension (`TYPE_UNIT_MISMATCH`). `digits` is a whole number from 0 to 12 written in the code.
- **Text tools** (item 178b, for programs that read text, such as a compiler). Positions count characters (Unicode code points) from 0. `t[i]` is the character at `i`, a one-character text; `len(t)` counts characters. `code(c)` is a one-character text's number and `char(n)` the reverse (`TEXT_INVALID` for more or less than one character, or a number that is no character). `slice(t, start, end)` takes the characters from `start` up to, not including, `end`; `find(t, part)` and `find(t, part, start)` give where `part` first appears as an `Option<Int>`; `starts_with(t, p)` and `ends_with(t, s)` are Bool; `split(t, separator)` gives the pieces between separators (`TEXT_INVALID` for an empty one) and `join(pieces, separator)` puts them back; `trim(t)` drops spaces, tabs and line breaks at both ends. An index or slice outside the text is `INDEX_OUT_OF_RANGE`. `parse_int(t)` and `parse_number(t)` read a number written as Da Ponte writes one (`-42`; `1.5`, `.5`, `2e-3`; nothing else, not even spaces), or give `none`, also for an `Int` beyond 64 bits or a number beyond the largest double. `text(x, exact: true)` writes a plain number so that `parse_number` reads back exactly the same number: an `Int`'s digits, otherwise the shortest decimal that rounds to it. A function of one's own with one of these names is used instead of the tool.
- **Bits of an Int** (item 178g, for hashing in a compiler and for device registers). `bit_and(a, b)`, `bit_or(a, b)` and `bit_xor(a, b)` act on the 64 bits of two's complement. `shift_left(a, n)` is `a` times 2^n, checked like all Int arithmetic (`INT_OVERFLOW` when a bit is shifted out of range); `shift_right(a, n)` is `a` divided by 2^n rounded down (the sign kept). The count `n` is 0 to 63 (`INDEX_OUT_OF_RANGE` otherwise). They run on the host and on a device.
- **Device code.** Text stays on the host. A `Result<T, Text>` therefore gives readable failures on the host (`err("target is " + text(d, unit: "mm", digits: 0) + " away")`), and device code uses an enum error type instead.

Values are immutable by default. Local `var` bindings permit mutation inside function bodies. Module-level mutable globals and mutable closure captures are excluded from the first robotics edition. State that persists between controller ticks is explicit in the controller's state record.

### 5.2 Names and visibility

- Identifiers use ASCII letters, digits and underscores initially, beginning with a letter or underscore.
- Keywords cannot be rebound. Unit symbols (`m`, `s`, `g`, `A`, …) are ordinary names, except that an identifier immediately after a numeric literal is always read as a unit: `2 m` is two metres even when a name `m` is in scope. In that case the checker warns (`UNIT_SHADOWS_NAME`) and suggests `2 * m` for multiplication. (Revised in 0.5; earlier revisions reserved unit symbols.)
- Package aliases, modules, values and functions participate in a declared namespace policy; same-scope conflicting declarations are errors.
- Parameters may shadow ordinary values, but should not shadow module aliases or function names in the first edition.
- Cross-module access requires `export` at each relevant boundary.
- A library import does not re-export its dependencies automatically.
- Source order does not determine function visibility: collect signatures before checking bodies.
- Constant initialization follows its dependency graph; a constant cycle is an error.
- Package/module dependency cycles are rejected in the first edition.

### 5.3 Functions

Functions have parameter and return types at public boundaries. Local type inference is allowed where it yields one unambiguous type. Function bodies may be expressions or blocks with explicit return statements.

```dp
@library module motion_math {
    export fn average_speed(distance: Length, duration: Time) -> LinearSpeed =
        distance / duration;
}
```

Arguments evaluate once, left to right. Named arguments follow the signature and cannot be duplicated. A positional argument cannot follow a named argument. Default arguments must be pure, typed expressions whose dependencies are explicit.

All function bodies are type-checked even when unused. Host computation may support recursion with an execution budget; the first real-time profile rejects recursive call graphs. First-class function references require a statically resolvable target for the initial device backend.

### 5.4 Control flow

Host functions support `if`, finite collection iteration, and tagged-result handling. Real-time functions require statically bounded loops and supported operations. The initial parser need not expose an unrestricted `while` construct; task state machines and bounded iteration cover the reference project.

**Statements.** A function body is a list of statements, and every path through it ends in `return expr;`:

- `const x = e;` and `var x = e;` declare locals.
- `x = e;` assigns, and is allowed only for a `var`. Assigning to a `const`, a parameter or a module constant is `ASSIGN_TO_CONST`.
- `if cond { … } else if … { … } else { … }` chooses between blocks.
- `for i in a..b { … }` loops over whole numbers from `a` up to but not including `b`, and `for x in list { … }` loops over a list.
- `while cond { ... }` repeats while a `Bool` holds. `break;` leaves the innermost loop and `continue;` starts its next turn; outside a loop either is `LOOP_CONTROL_OUTSIDE_LOOP`.
- `return e;` may come anywhere, inside an `if` or a loop. The checker follows every path: one that reaches the end of the body without a return is `RETURN_MISSING`, and a statement after an unconditional `return`, `break` or `continue` is `STATEMENT_UNREACHABLE`. An `if` with an `else` returns when both branches do; a `while true` with no `break` of its own never falls through.

A `while` run by the evaluator counts against the same step budget as a `for` (`EVAL_BUDGET_EXCEEDED`). A control tick may not use one at all (`CONTROL_LOOP_UNBOUNDED`): real-time code loops over constant ranges and breaks out. Locals cannot be redeclared or shadowed within a function, and names declared in a nested block end with that block. `var` is rejected at module level (`VAR_NOT_ALLOWED`). A `var` may later hold a toleranced value; the checker accounts for this before checking comparisons.

**Functions as values.** `fn(A, B) -> R` is the type of a function taking an `A` and a `B` and giving an `R`. A parameter, local constant, record field or result of that type holds a named function (`twice(doubled, 3 mm)`), and is called with its arguments in order, without names. The parameter types and the result must match exactly. A generic function, a local function that reads enclosing values, and a C function of an `@native` module cannot be held (`FUNCTION_VALUE_UNSUPPORTED`). There are no anonymous functions. Function values exist on the host only: device code that would hold one is left on the host with the reason given.

Failures use `Result<T, E>` or explicit runtime error reporting. A solver timeout is not represented as an empty successful solution. A missing value uses `Option<T>`, not a NaN sentinel.

**Implementation (Option, Result, match).**

- **Constructors.** `some(x)` and the keyword `none` make an `Option<T>`; `ok(x)` and `err(e)` make a `Result<T, E>`. Any type can be the error type: `Text` on the host, or an enum such as `Fault` in device code. A bare `none`, `ok(x)` or `err(e)` takes its missing type from where it is used: a declared constant or local, a parameter, a record field, a function's return type, or the other branch of an `if`, `match` or list.
- **Comparison.** Option and Result values are not compared with `==`; you look inside with `match`.
- **`match`.**

  ```dp
  match subject {
      some(x) => …, none => …,     // or ok(x) / err(e), or Enum.variant, or _
  }
  ```

  It is an expression: its arms are joined to one type in the same way as `if` branches. It works on Option, Result and enum values.
- **Exhaustive.** A missing case is `MATCH_NOT_EXHAUSTIVE`, and the message names every missing case. An arm that earlier arms already cover, including any arm after `_`, is `MATCH_ARM_UNREACHABLE`.
- **Bound names.** A name bound by `some(x)`, `ok(x)` or `err(e)` exists only in its own arm and cannot shadow a local. `_` binds nothing.
- **Nested patterns** (since item 170). Inside `some(…)`, `ok(…)` and `err(…)` goes any pattern: a name, `_`, `none`, another `some`/`ok`/`err`, or `Enum.variant` (`some(some(x))`, `ok(none)`, `err(Fault.jam)`). Coverage is checked through every level: an arm that earlier arms already cover is `MATCH_ARM_UNREACHABLE`, and a match that misses a value is `MATCH_NOT_EXHAUSTIVE`, naming one it misses (`some(none)`). Device code takes one level for now.
- **`mech.try_ik(...)`** takes the same arguments as `mech.ik` and returns `Result<Array<Angle>, Text>`. A solver outcome (`IK_UNREACHABLE`, `SOLVER_INCONCLUSIVE`) becomes `err("CODE: message")`, so the program can fall back. Mistakes in the call itself are still errors.
- **C++ backend.** Option and Result become `daponte::Option<T>` and `daponte::Result<T, E>` structs. A `match` becomes one `if` per arm: an immediately-called lambda inside functions, or a named helper for module constants.

### 5.5 Declaration grammar

This is the target grammar for the main declaration forms. Domain constructors are library operations, not additional ad hoc parsers.

```ebnf
file          = module_decl ;
module_decl   = [ "export" ], { annotation }, "module", identifier,
                "{", { declaration }, "}" ;
annotation    = "@", word_path, [ "(", [ named_arguments ], ")" ] ;
declaration   = import_decl | module_decl | const_decl | function_decl
              | record_decl | enum_decl ;
import_decl   = [ "export" ], "import", word_path,
                [ "as", identifier ], ";" ;
const_decl    = [ "export" ], "const", identifier, [ ":", type ],
                "=", expression, ";" ;
function_decl = [ "export" ], "fn", identifier, [ generic_parameters ],
                "(", [ parameters ], ")", "->", type,
                ( "=", expression, ";" | function_block ) ;
record_decl   = [ "export" ], "record", identifier, [ generic_parameters ],
                "{", { identifier, ":", type, ";" }, "}" ;
enum_decl     = [ "export" ], "enum", identifier,
                "{", variant, { ",", variant }, [ "," ], "}" ;
parameters    = parameter, { ",", parameter }, [ "," ] ;
parameter     = identifier, ":", type, [ "=", expression ] ;
type          = qualified_name, [ "<", type_argument,
                { ",", type_argument }, ">" ] ;
qualified_name = identifier, { ".", identifier } ;
```

The parser implementation must finish and publish the expression/block grammar before its release gate. Required expression forms are literals, qualified names, calls, member access, indexing, record/array construction, unary operators, arithmetic, comparisons, Boolean operators, and parenthesized expressions. Expressions use conventional precedence: postfix; unary; multiplication/division; addition/subtraction; comparisons; equality; Boolean AND; Boolean OR. Assignment is a statement, not an expression. Chained comparisons are rejected initially.

**Complete grammar (frozen for edition `robotics-1`).** This is the grammar the reference parser accepts. `tests/test_grammar.py` checks the grammar and the parser against each other: every keyword and punctuation token appears here, every rule has parsing examples, and the precedence matches. Changing the grammar needs a new edition (Section 12.2).

```ebnf
(* daponte-grammar: robotics-1 *)
(* ---- lexical ---- *)
comment        = ( "//" | "#" ), { ? any character except newline ? }
               | block_comment ;
block_comment  = "/*", { block_comment | ? any character, up to the "*/" that closes it ? }, "*/" ;
                                                                     (* block comments nest *)
doc_comment    = "///", { ? any character except newline ? } ;      (* documents what follows *)
identifier     = ident_start, { ident_start | digit } ;   (* not a keyword; a contextual word is an identifier *)
ident_start    = ? ASCII letter ? | "_" | "µ" | "°" ;
keyword        = "module" | "import" | "export" | "const" | "fn" | "record" | "enum" | "as"
               | "return" | "true" | "false" | "choose" | "var" | "if" | "else" | "for"
               | "while" | "break" | "continue" | "match" | "none" ;
contextual     = "frame" | "clock" | "quantity" | "in" | "tol" | "to" | "minimizing"
               | "maximizing" | "subject" | "with" ;               (* identifiers with a meaning in place *)
int_literal    = digit, { digit | "_" } ;                            (* an Int *)
real_literal   = digit, { digit | "_" }, ( fraction, [ exponent ] | exponent ) ;
fraction       = ".", digit, { digit | "_" } ;
exponent       = ( "e" | "E" ), [ "+" | "-" ], digit, { digit } ;
text_literal   = '"', { ? character except '"', backslash or newline ? | escape }, '"' ;
escape         = "\n" | "\t" | "\r" | '\"' | "\\" | "\u{", hex_digit, [ hex_digit ], [ hex_digit ], [ hex_digit ], [ hex_digit ], [ hex_digit ], "}" ;
                 (* any other escape is an error; \u{...} names a character that is not a surrogate (item 179d) *)
hex_digit      = digit | "a" | "b" | "c" | "d" | "e" | "f" | "A" | "B" | "C" | "D" | "E" | "F" ;
(* "+/-" is read as "±"; "////" and longer start an ordinary comment *)

(* ---- files and declarations ---- *)
file           = module_decl ;
module_decl    = { doc_comment }, [ "export" ], { annotation }, "module", identifier,
                 "{", { declaration }, "}" ;
annotation     = "@", word_path, [ "(", [ named_args ], ")" ] ;
declaration    = module_decl
               | { doc_comment }, [ "export" ],
                 ( import_decl | const_decl | function_decl | record_decl | enum_decl | frame_decl ) ;
import_decl    = "import", word_path, [ "as", identifier ], ";" ;
const_decl     = "const", identifier, [ ":", type ], "=", expression, ";" ;
frame_decl     = ( "frame" | "clock" ), identifier, ";" ;
function_decl  = "fn", identifier, [ generic_params ], "(", [ parameters ], ")", "->", type,
                 ( "=", expression, ";" | block | ";" ) ;   (* ";" alone: an @interface operation *)
record_decl    = "record", identifier, [ generic_params ], "{", { field }, "}" ;
field          = { doc_comment }, identifier, ":", type, ";" ;
enum_decl      = "enum", identifier, "{", variant, { ",", variant }, [ "," ], "}" ;
variant        = { doc_comment }, identifier, [ "(", variant_field, { ",", variant_field }, [ "," ], ")" ] ;
variant_field  = identifier, ":", type ;
generic_params = "<", generic_param, { ",", generic_param }, [ "," ], ">" ;
generic_param  = identifier, [ ":", ( "quantity" | "frame" ) ] ;
parameters     = parameter, { ",", parameter }, [ "," ] ;
parameter      = identifier, ":", type, [ "=", expression ] ;
type           = qualified_name, [ "<", type_arg, { ",", type_arg }, ">" ]
               | fn_type ;
fn_type        = "fn", "(", [ type, { ",", type } ], ")", "->", type ;   (* a function passed as a value *)
type_arg       = identifier, ":", identifier                        (* Fitted<Scalar, from: bench> *)
               | type | additive ;
qualified_name = identifier, { ".", identifier } ;
word_path      = word, { ".", word } ;      (* annotation names and import paths: @record, std.record *)
word           = identifier | keyword ;      (* a reserved word is unambiguous here; an import whose path
                                                ends in one needs "as", since the word cannot name a value *)

(* ---- function bodies ---- *)
block          = "{", { statement }, "}" ;   (* every path through it returns *)
nested_block   = "{", { statement }, "}" ;
statement      = local_decl | local_fn | assignment | if_stmt | for_stmt | while_stmt | return_stmt
               | loop_control | call_stmt ;
local_fn       = function_decl ;   (* not generic; sees the enclosing function's parameters and the
                                       constants declared before it, never its vars *)
local_decl     = ( "const" | "var" ), identifier, [ ":", type ], "=", expression, ";" ;
assignment     = identifier, "=", expression, ";" ;
call_stmt      = postfix, ";" ;   (* a call, made for what it does; its value is dropped *)
if_stmt        = "if", expression, nested_block, [ "else", ( if_stmt | nested_block ) ] ;
for_stmt       = "for", identifier, "in", additive, [ "..", additive ], nested_block ;
while_stmt     = "while", expression, nested_block ;
return_stmt    = "return", expression, ";" ;
loop_control   = ( "break" | "continue" ), ";" ;   (* inside a for or a while *)

(* ---- expressions, loosest binding first ---- *)
expression     = or_expr ;
or_expr        = and_expr, { "||", and_expr } ;
and_expr       = equality, { "&&", equality } ;
equality       = comparison, { ( "==" | "!=" ), comparison } ;
comparison     = toleranced, [ ( "<" | "<=" | ">" | ">=" ), toleranced ] ;   (* never chained *)
toleranced     = additive, [ "±", additive ]
               | additive, "tol" ;               (* additive of the form nominal + upper - lower *)
additive       = multiplicative, { ( "+" | "-" ), multiplicative } ;
multiplicative = unary, { ( "*" | "/" | "%" ), unary } ;   (* % is the floored remainder *)
unary          = ( "-" | "!" ), unary | power ;
power          = postfix, [ "^", unary ] ;       (* right-associative; -2 ^ 2 is -(2 ^ 2) *)
postfix        = primary, { ".", identifier | "(", [ arguments ], ")" | "[", expression, "]" } ;
arguments      = argument, { ",", argument }, [ "," ] ;    (* positional arguments come first *)
argument       = [ identifier, ":" ], expression ;
named_args     = identifier, ":", expression, { ",", identifier, ":", expression }, [ "," ] ;
primary        = number | text_literal | "true" | "false" | "none" | identifier
               | "(", expression, ")" | list_literal | if_expr | match_expr | choose_expr ;
list_literal   = "[", [ expression, { ",", expression }, [ "," ] ], "]"
               | "[", expression, comp_for, { comp_for }, "]" ;   (* the first for is outermost *)
comp_for       = "for", identifier, "in", additive, [ "..", additive ], [ "if", expression ] ;
number         = ( int_literal | real_literal ), [ unit ] ;
unit           = identifier                       (* a unit symbol: 180 mm *)
               | "[", unit_factor, { ( "*" | "/" ), unit_factor }, "]" ;    (* 9.81 [m/s^2] *)
unit_factor    = identifier, [ "^", [ "-" ], int_literal ] ;
if_expr        = "if", expression, "{", expression, "}",
                 "else", ( if_expr | "{", expression, "}" ) ;
match_expr     = "match", expression, "{", arm, { ",", arm }, [ "," ], "}" ;
arm            = pattern, "=>", expression ;
pattern        = "none" | "_" | ( "some" | "ok" | "err" ), "(", ( identifier | pattern ), ")"
               | qualified_name, [ "(", [ field_pattern, { ",", field_pattern }, [ "," ] ], ")" ] ;
field_pattern  = identifier, [ ":", ( identifier | pattern ) ] ;
choose_expr    = "choose", "in", ( additive, "..", additive | list_literal ),
                 [ ( "minimizing" | "maximizing" ), expression ],
                 [ "subject", "to", "[", [ expression, { ",", expression }, [ "," ] ], "]" ],
                 [ "with", "(", named_args, ")" ] ;
```

**Remainder.** `a % b` is the floored remainder: it takes the divisor's sign, so `-10 deg % 360 deg` is `350 deg` (angles wrap into one turn) and `-7 % 2` is `1`. `Int % Int` is an exact `Int`; quantities need the same unit and keep it (`2.5 s % 1.6 s` is `0.9 s`). A zero divisor is `NUMERIC_DIVISION_BY_ZERO`, a temperature is `TYPE_KIND_MISMATCH`, and a toleranced operand is `TOLERANCE_PROPAGATION_UNSUPPORTED`: the remainder jumps where the value crosses a multiple of the divisor, so take `nominal()` first. The C++ and Java backends use floored remainders too, unlike those languages' own `%`.

Rules the grammar alone does not capture, all enforced by the parser:

- An identifier directly after a number must be a unit symbol (`UNIT_UNKNOWN`). A contextual word such as `tol` is the only exception.
- The asymmetric `tol` form must be written exactly as `nominal + upper - lower tol`.
- A second `±` in one expression needs parentheses.
- Every path through a function's block body ends in `return` (checked by the checker, `RETURN_MISSING`).
- Statements and their bodies must be complete before the closing brace.

**Records and enums.** A record is constructed with call syntax and named fields. Every field is required, in any order; positional fields are rejected so that adding a field never silently shifts meaning:

```dp
export record Link { length: Length; mass: Mass; data: Source; }
export enum Source { synthetic, catalog, measured }

const forearm = Link(length: 180 mm ± 0.15 mm, mass: 84 g, data: Source.synthetic);
const reach   = forearm.length * 2;
const real    = forearm.data == Source.measured;
```

Fields are accessed with `.`. Record fields are tolerance-transparent in the same way as function parameters (Section 6.8): a `Length` field holds a toleranced length and keeps its contributions. A field declared `Torque` gives a kindless `[N*m]` literal its kind, as a declared constant does. Enum variants are written `Enum.variant` and support `==` and `!=`.

**Maps that grow** (item 178c). `put(m, key, value)` gives a map with the entry set (added at the end, or replaced where it is) and `remove(m, key)` one without it; the map they are given is unchanged. `xs = xs + [x]`, `m = put(m, k, v)` and `m = remove(m, k)` on a variable grow the value where it is when nothing else holds it, so a list or map built up in a loop costs time in proportion to its size. That is an implementation matter only: whatever else holds the value (another variable, a record, a constant, a caller) keeps seeing it as it was.

**Record update** (item 178g). `R(r, field: v, ...)`, with a record `r` of type `R` first and unnamed, is `r` with the fields named changed and the rest as they were: the way a program passes a record of state from step to step without writing every field. Each field named is checked as in construction; a base of another type is `TYPE_MISMATCH`. (Generic records are built in full.)

**Enums with data** (item 178a). A variant may carry fields, declared as a record's are: `enum Expr { number(value: Scalar), negate(inner: Expr), binary(op: Text, left: Expr, right: Expr), empty }`. It is built with every field, by name, as a record is: `Expr.binary(op: "+", left: a, right: b)`; a variant with data named without its fields is `ARGUMENT_MISSING`, and one without data called with parentheses is `ARGUMENT_COUNT`. A variant holds its fields by reference, so an enum may contain itself, directly or through lists, Options, records and other enums: a syntax tree is a value. It must still be possible to build one: an enum every variant of which needs the enum itself is `ENUM_NO_BASE` (a list or an Option of it can be empty, so it does not count). Values with data are taken apart only by `match`: `Expr.binary(op, left: l)` binds the field `op` to `op` and `left` to `l`, a field may hold any pattern (`Expr.negate(inner: Expr.number)`), fields left out match anything (so adding a field breaks no match), and `Expr.binary` without parentheses matches any binary. Coverage is checked through the fields, and a missing case is named with them (`Expr.negate(inner: Expr.negate)`). They are not compared with `==` (`TYPE_MISMATCH`: use match) and are not map keys. They exist only on the host: a board has no heap, so device code that uses one is left on the host with the reason given, and an enum without data still goes to the board. `text()` of one is its variant's name; the evaluator shows it whole, `Expr.number(value: 1)`. Records of one type compare with `==` and `!=` field by field, exactly, when every field is a quantity, `Bool`, `Text`, an enum without data or such a record; any other field (a list, an Option, a map, a function, a tolerance) is an error that names it, and the fields are compared by hand. A record that contains itself, directly or through other records, is rejected. Exporting a record or enum exports its type, its constructor and its variants.

Revision 0.5 adds two expression forms:

```ebnf
toleranced    = quantity_expr, ( "±" | "+/-" ), quantity_expr
              | quantity_expr, "+", quantity_expr, "-", quantity_expr, "tol" ;
choose_expr   = "choose", "in", range_expr,
                [ ( "minimizing" | "maximizing" ), expression ],
                [ "subject", "to", "[", expression, { ",", expression }, "]" ],
                [ "with", "(", named_arguments, ")" ] ;
range_expr    = expression, "..", expression
              | "[", expression, { ",", expression }, "]" ;
```

`±` binds looser than arithmetic and tighter than comparison, so `a + b ± c` is `(a + b) ± c`. The asymmetric form ends with the `tol` keyword to separate it from ordinary addition and subtraction: `8 mm + 0.1 mm - 0 mm tol`. Their semantics are in Sections 6.8 and 9.11.

`#` and `//` both introduce line comments for compatibility and readability. Block comments are excluded initially.

**Doc comments.**

- **Placement.** Lines starting with `///` document the declaration, record field or enum variant that follows. Several consecutive lines join into one text. One leading space is dropped. Ordinary `//` comments may sit between the doc and the declaration.
- **Detached docs.** A `///` that is followed by anything else (a statement, the end of a module, or the end of the file) documents nothing. It is the warning `DOC_COMMENT_DETACHED`, so a doc is never lost silently.
- **Plain comments.** `////` (four or more slashes) is an ordinary comment.
- **Where docs go.** Docs are kept on the syntax tree for `daponte docs` and editor hover. They also appear in the typed IR dump and above generated C++ functions. Statements end with semicolons; module/function blocks do not require a trailing semicolon.

This grammar is a specified target, not a retroactive description of the existing version-0.1 parser.

### 5.6 Generic and nominal types

Generics must preserve physical meaning: `Point<Frame>`, `Transform<From, To>`, `JointVector<Robot, Position>`, and `Measurement<T>` are examples. The first compiler may implement a bounded set of built-in generic families before unrestricted user generics.

**Implementation (user generics).** Functions and records take generic parameters after their name: `fn last<T>(xs: Array<T>, n: Int) -> T`, `fn total<Q: quantity>(xs: Array<Q>) -> Q`, `fn midpoint<F: frame>(a: Point<F>, b: Point<F>) -> Point<F>`, `record Pair<T> { a: T; b: T; }`.

- **Bounds.** A plain parameter (`T`) is any type and supports no arithmetic or `==`.
  - `Q: quantity` is any quantity. It supports `+`, `-` and comparisons with another `Q`, scaling by a plain number, `Q / Q` giving a `Scalar`, unary minus, `abs`, `nominal`, `upper` and `lower`.
  - `Q * Q` is rejected, because its unit would depend on what `Q` is.
  - `F: frame` is a coordinate frame, used inside `Point<F>`, `Vector<F>`, `Direction<F>` and `Transform<F, G>`.
- **Checking.** A generic body is checked once, against the parameters themselves, so it is valid for every type the bounds allow. At each call, or each record construction, the parameters are inferred from the arguments.
  - Conflicting arguments are `GENERIC_MISMATCH`, for example "Q is Length in one place but Time in another" or "frame F is 'base' in one place but 'other' in another". This means frames are never erased by a generic function.
  - Every parameter must appear in a parameter's type (or in a record's field), so it can always be inferred. Otherwise the declaration is `GENERIC_PARAM_UNUSED`.
- **Arguments.** Tolerances pass through: the result of a generic call is toleranced when an argument is, even inside a list, option or record. An `Int` argument for a `quantity` parameter widens to `Scalar`.
- **Record types.** A generic record type is written `Pair<Length>`. `Pair<Length>` and `Pair<Time>` are different types.
- **C++ backend.** Generic functions and records become C++ templates, called with explicit template arguments. A frame-generic function stays on the host, as frames do.

Shape compatibility, physical dimensions, semantic quantity kind, coordinate frame, object identity, stage, and capabilities are separate checks. Matching one does not imply matching the others.

Static checking covers facts represented in the source and imported metadata. Dynamic calibration, sensor validity and installed-device identity require the specified runtime or deployment checks. Compile-time type correctness does not establish the truth of a physical measurement or model assumption.

## 6. Units, geometry, frames, and time

### 6.1 Quantity representation

Use a canonical physical dimension vector based on SI base dimensions: length, mass, time, electric current, temperature, amount of substance, and luminous intensity. A quantity additionally has a semantic kind where needed. Store normalized values and retain the authored unit for diagnostics and formatting.

The baseline prototype treats angle as an additional dimension. The full target instead treats angle as a nominal kind of physically dimensionless quantity. This is a deliberate breaking representation change requiring a new language edition and migration tests; do not silently reinterpret legacy IR.

Examples of distinct semantic kinds sharing physical dimensions include angle/scalar, torque/energy, and frequency/angular velocity. Context-specific operations determine the kind. Do not silently accept a torque where an energy is required merely because both use dimensions M L² T⁻².

### 6.2 Unit syntax and conversions

Simple unit literals use `180 mm`, `2 s`, `0.5 kg`, or `90 deg`. Composite units use brackets to avoid parsing ambiguity: `50 [mm/s]`, `9.81 [m/s^2]`, `0.5 [N*m]`.

Composite literals initially carry their dimensional type; semantic context or an explicit constructor supplies a stricter nominal kind. For instance, `torque(0.5 [N*m])` establishes a torque value after dimensional validation. A `torque` constructor is not a license to convert energy to torque silently.

Automatic conversions are limited to compatible units and kinds, such as millimeters to meters or degrees to radians. Angle-to-scalar conversion is explicit (`radians(angle)`); trigonometric functions accept angles. Absolute temperatures and temperature differences are separate types; offset conversions must not be handled as simple scale multiplication.

**Implementation (temperatures).**

- **Two types.** `Temperature` and `TemperatureDifference` share a dimension and are different kinds.
- **Units.** `K`, `mK`, `degC` and `degF` write absolute temperatures. They are stored in kelvin with offsets, so `0 degC` is 273.15 K, not 0. `delta_K`, `delta_degC` and `delta_degF` write differences, which have no offset.
- **Arithmetic.**
  - Absolute − absolute is a difference.
  - Absolute ± difference is absolute.
  - Difference ± difference is a difference.
  - Absolute + absolute, difference − absolute, negating an absolute temperature, and comparing an absolute with a difference are `TYPE_KIND_MISMATCH`. The help says what to write, including `a + (b - a) / 2` for an average.
  - A minus sign written directly on a temperature literal is part of the literal: `-20 degC` is 253.15 K and `-40 degF` is 233.15 K. Only negating a temperature *value* (`-t`) is rejected.
- **Tolerances.** A tolerance band on a temperature must be a difference (`20 degC ± 0.5 delta_degC`), so a band written in `degC` cannot silently become 273.65 K.
- **Display.** A temperature displays in the unit it was written in. A difference displays in K (or `delta_degF` for Fahrenheit differences). `text(t, unit: "degF")` converts with the offset.
- **C++.** Device code computes in kelvin.

### 6.3 Coordinate conventions

The internal default is right-handed frames and SI-normalized data. For robot body frames, use x forward, y left, z up unless a component declares an explicit alternative. Optical frames may use their documented camera convention but require explicit transforms at boundaries. These defaults are consistent with the relevant ROS convention; external inputs still require declared interpretation. [ROS REP 103](https://raw.githubusercontent.com/ros-infrastructure/rep/master/rep-0103.rst)

`Point<F>` represents a location. `Vector<F>` represents a displacement or direction. Point minus point yields a vector; point plus vector yields a point; adding two points is invalid without an explicitly defined operation.

### 6.4 Transform direction

`Transform<From, To>` maps coordinates from the first frame into the second:

```text
p_To = R_To_From * p_From + t_To_From
```

Composition is expressed as `T_A_B.then(T_B_C)`, yielding `T_A_C`. Reject incompatible intermediate frames. The inverse maps in the opposite direction.

Rotation matrices and quaternions are explicit types. Serialized quaternions use `[w, x, y, z]`; adapters must translate other conventions. A typed rotation must be validated. Quaternion construction may normalize explicitly, must reject a near-zero norm, and must document its tolerance. No implicit Euler-angle order is permitted: use a named convention when constructing Euler rotations.

**First-edition syntax.** Frames are declared with `frame name;` and follow the same export rules as other declarations. Frame-typed values are constructed and used as follows:

```dp
frame base;
frame tool;

const T_tool_base = transform(
    from: tool, to: base,
    rotation: rot_z(30 deg),                                 // also rot_x, rot_y; Rotation.then(...)
    translation: vector(100 mm, 0 mm, 0 mm, frame: base)     // t is expressed in the destination frame
);
const tip  = T_tool_base.apply(point(0 mm, 0 mm, 0 mm, frame: tool));   // Point<base>
const back = T_tool_base.inverse();                                      // Transform<base, tool>
const gap  = distance(tip, point(250 mm, 150 mm, 0 mm, frame: base));   // Length
const axis = direction(0, 0, -1, frame: base);                          // unit Direction<base>
const reach = axis * 50 mm;                                              // Vector<base>
```

`.apply` rotates and translates a point, but only rotates a vector or direction. Point − point gives a vector, point ± vector gives a point, and point + point is rejected (`GEOMETRY_INVALID`). Mixing frames reports `FRAME_TRANSFORM_REQUIRED`. Chaining transforms whose middle frames differ, or applying a transform to a value in the wrong frame, reports `FRAME_MISMATCH`. Components `.x`, `.y` and `.z` are available. Tolerances on lengths and angles propagate through rotations, so a chain of joint transforms yields the tool position's tolerance stack-up directly.

**Implementation (quaternions and Euler conventions).**

- **Quaternions.** `quaternion(w, x, y, z)` takes its components in the serialized `[w, x, y, z]` order, positionally or by name, and builds a `Quaternion`.
  - The norm must be 1 within 1e-6 (`QUATERNION_NOT_UNIT`), unless the call says `normalize: true`.
  - A norm below 1e-9 is always rejected (`QUATERNION_INVALID`).
  - `q.to_rotation()` and `R.to_quaternion()` convert explicitly. `to_quaternion` uses Shepperd's method and returns `w ≥ 0`.
  - `.w`, `.x`, `.y` and `.z` read the components.
- **Rotations.** `R.inverse()` is the transpose.
- **Euler angles.** `euler(convention: "zyx-intrinsic", angles: [a, b, c])` needs a named convention. The axes are three of x/y/z with no axis repeated back to back (Tait-Bryan or proper Euler), followed by `-intrinsic` (rotating axes) or `-extrinsic` (fixed axes). A missing or unknown convention is an error that lists the form (`EULER_CONVENTION_INVALID`); there is no default order.
- **Tolerances.** Tolerances propagate through all of these.

### 6.5 Joint and spatial quantities

Joint vectors carry robot identity, ordered joint identities, and quantity role. Revolute positions are angles; prismatic positions are lengths. A mixed-joint vector is a typed heterogeneous quantity structure even if a backend ultimately stores normalized numbers in a dense array.

Wrenches carry both an expression frame and the point about which moments are computed. Twists similarly identify their frame and reference point. Their canonical serialized component order is angular then linear; conversions must state any alternative ordering.

Jacobian inputs/outputs must agree with these definitions. Conditioning metrics on mixed angular/linear coordinates require declared normalization or task-space weights, rather than an unexplained norm over unlike quantities.

**Implementation (wrenches, twists, joint vectors).**

- **Wrenches.** `wrench(force: [Fx, Fy, Fz], moment: [Mx, My, Mz], about: point(…, frame: F))` builds a `Wrench<F>`. Its frame is the frame of the `about` point.
- **Twists.** `twist(angular: [ωx, ωy, ωz], linear: [vx, vy, vz], about: …)` builds a `Twist<F>` the same way.
- **Component types.** Components are checked by kind: force; torque (so an energy is rejected); angular velocity; linear speed.
- **Reference points.**
  - `.moved_to(p)` re-expresses a value about another point of the same frame: M' = M + (p_old − p_new) × F for a wrench, and v' = v + ω × (p_new − p_old) for a twist.
  - `+` adds two wrenches or two twists in one frame (otherwise `FRAME_TRANSFORM_REQUIRED`). If they are about different points, the result is `REFERENCE_POINT_MISMATCH`, never a silently wrong sum.
- **Transforms.** `T.apply(w)` rotates both parts and moves the reference point into the destination frame.
- **Members and order.** `.force`/`.moment`, `.angular`/`.linear` and `.about` read the parts. Values print angular part first, then linear.
- **Joint vectors.** When a robot's joints are named in the source, `mech.ik`, `mech.try_ik` and `mech.aim` return `JointAngles<base>(shoulder, elbow, …)`, which carries the robot's base frame and ordered joint names.
  - `q.elbow` reads a joint by name, and an unknown name lists the real ones.
  - `q[0]`, `for` loops, and `Array<Angle>` parameters still work.
  - Giving the angles to a robot with other joints (`fk`, `ik` seeds, `joint_path` and so on) is `JOINT_VECTOR_MISMATCH`.
- **Later work.** Prismatic and mixed joint vectors come with the joint types in roadmap item 42.

### 6.6 Time and measurements

Time duration, timestamp, and clock identity are distinct. A duration can be added to a timestamp; timestamps from unrelated clocks cannot be subtracted without a clock mapping.

`Measurement<T>` includes value, timestamp, clock, sensor identity, calibration revision, and uncertainty representation. Distinguish a statistical covariance from a guaranteed interval. Missing or stale measurements are typed conditions, not zero values. A transform depending on time must be sampled/interpolated under an explicit policy.

**Implementation.**

- **Clocks.** Clocks are declared like frames: `clock board;`. An undeclared clock name is `CLOCK_UNKNOWN`.
- **Timestamps.** `timestamp(12.5 s, clock: board)` is a `Timestamp<board>`, counted from that clock's own zero, and `.time` reads the count.
  - Two timestamps on one clock subtract to a `Time` and compare. A `Time` can be added to or subtracted from a timestamp.
  - Adding two timestamps is an error.
  - Combining timestamps on different clocks is `CLOCK_MISMATCH`, and the help shows the mapping to write.
- **Clock mappings.** `clock_map(from: board, to: laptop, offset: 3.2 s, drift: 0.00002)` is a `ClockMap<board, laptop>` meaning t_laptop = t_board · (1 + drift) + offset. `.apply(t)` converts a timestamp, checking its clock, and `.inverse()` maps back.
- **Measurements.** `measurement(value:, at:, sensor:, calibration:, sigma: | bound:)` builds a `Measurement<T>`.
  - It needs exactly one uncertainty: `sigma` (one standard deviation, a statistical statement) or `bound` (a guaranteed ± interval). Otherwise it is `MEASUREMENT_UNCERTAINTY_INVALID`. The uncertainty has the value's unit.
  - A design-toleranced value is rejected as a measured value, since the two are different things (spec 6.7).
  - Parts are read explicitly: `.value`, `.at`, `.sensor`, `.calibration`, and `.sigma` / `.bound` as `Option`s. A measurement is never used as a plain number.
  - `.age(now)` is the clock-checked time since the measurement was taken.
  - A missing measurement is an `Option<Measurement<T>>`.
- **Later work.** Stale-input policies on signals (`max_age`, `INPUT_STALE`) come with rate-typed signals (roadmap item 74). Time-dependent transforms come with recordings and replay (Phase 12).

### 6.7 Numerical tolerance policy

Each geometry, solver, sensor, and test operation declares its applicable tolerances. Avoid a single global epsilon used for every physical quantity. Numeric solver residual tolerance, CAD kernel tolerance, manufacturing tolerance, and measurement uncertainty have different meanings and must remain separately named.

### 6.8 Toleranced quantities

A design tolerance is part of a value, not a comment beside it:

```dp
const forearm_length = 220 mm ± 0.15 mm;
const bore           = 12 mm + 0.018 mm - 0 mm tol;
const shoulder_play  = 0 deg ± 0.3 deg;
```

The type of `220 mm ± 0.15 mm` is `Toleranced<Length>`. It stores the nominal value, the lower and upper deviations, and an identity for the tolerance source (the declaration's qualified name). Deviations must have the same dimension and kind as the nominal value. A negative deviation magnitude, or a tolerance band that excludes the nominal value, is an error.

A design tolerance is the permitted variation of a manufactured or assembled quantity. It is not measurement uncertainty (`Measurement<T>`, Section 6.6), not a CAD kernel tolerance, and not a solver residual. These remain distinct types, as Section 6.7 requires.

**Arithmetic.** Arithmetic on toleranced values produces toleranced values. Each result keeps a contribution record that maps every source tolerance identity to its effect on the result. Contributions are linear sensitivities (the partial derivative of the result with respect to the source, times the source's deviation) computed by forward-mode differentiation through supported pure operations. An operation that is not differentiable at the nominal point, or lacks a derivative rule, produces a `TOLERANCE_PROPAGATION_UNSUPPORTED` diagnostic rather than dropping the tolerance.

**Analysis methods.** A tolerance result is reported under an explicitly selected method:

| Method | Meaning | Claim it supports |
|---|---|---|
| `worst_case_linear` | Sum of absolute linearized contributions | Worst case of the linearized model only; not a bound on the nonlinear result |
| `rss` | Root sum of squares of contributions, assuming independent sources | Statistical spread under the independence and distribution assumptions stated |
| `interval` | Interval arithmetic over the supported operations | A conservative enclosure of the exact result, possibly much wider than reality |
| `monte_carlo(samples, seed, distribution)` | Sampling the sources and evaluating the full model | Empirical distribution for the sampled cases, with the seed recorded |

There is no default method for a reported claim: a `@test` or report that states a tolerance result names its method. The contribution breakdown, such as "64% of the RSS tool-position spread comes from `shoulder_play`", is reported with the method and assumptions that produced it.

**Use by other domains.** A domain operation declares whether it accepts toleranced inputs. CAD construction uses the nominal value and attaches the tolerance to the resulting feature as manufacturing metadata, so `@fabricate` and `@measure` can read it. Passing a toleranced value to an operation that does not accept tolerances requires an explicit `nominal(x)`; it is an error to silently discard the tolerance. `nominal`, `upper(x)` and `lower(x)` are core functions.

Pure user-defined functions built only from operations that propagate tolerances are tolerance-transparent. A parameter declared `Length` accepts a `Toleranced<Length>` argument, and the result carries the propagated contributions. A constant with an explicit type annotation is not transparent: `const x: Length = 1 m ± 1 mm;` is an error, and the annotation must be `Toleranced<Length>`. Comparisons (`<`, `==` and the others) do not accept toleranced operands, because "is this toleranced length below 200 mm?" has no single answer. Compare `nominal(x)`, `upper(x)` or `lower(x)` explicitly.

**Kinematic stack-up.** `std.kinematics.tolerance_stack(robot, configuration, frame, method)` propagates link-length, joint-offset and joint-play tolerances to a frame's pose at a stated configuration. It returns the position and orientation deviations, each with its contributors. A result at one configuration does not establish the result across the workspace; a workspace claim requires a declared sampling of configurations and reports its coverage.

**Implementation.** `daponte eval` reports each toleranced result under every method it has computed, and each report line is named by its method.

- `worst_case_linear` and `rss` use the contribution record, with the RSS share of each source.
- `interval` uses an enclosure carried beside the contributions. Toleranced literals start it, and `+`, `-`, `*`, `/`, powers, `sqrt`, `sin`, `cos` and `abs` have interval rules. Mechanics and geometry use the same arithmetic, so the enclosure covers forward kinematics too. If an operation has no rule, or a divisor's band reaches zero, the report says "not available"; it never drops the interval silently. The enclosure is kept even where the linear contributions vanish, for example `cos(0 deg ± 10 deg)`, and the report then says that the linear methods see no spread there.
- `monte_carlo` runs with `daponte eval --monte-carlo N [--seed S] [--distribution uniform|normal]`. It re-evaluates only the target and what it depends on, with each source set to one sampled value; a source used in several places takes the same value everywhere in that sample. The report gives the mean, the standard deviation, the observed range, the sample count, the seed and the distribution. `normal` puts ±3σ at the band and clips to the band. A sample that fails to evaluate is counted and its first error shown; it is not left out quietly.

Choosing a method inside a `@test` claim waits for `@test` (roadmap item 28).

### 6.9 Rate-typed signals and latency budgets

A time-varying value exchanged between runtime components has the type `Signal<T, rate>`, for example `Signal<Angle, 500 Hz>` or `Signal<GloveFrame, 120 Hz>`. The rate is a compile-time constant and part of the type.

- Connecting signals with different rates is a `SIGNAL_RATE_MISMATCH` error. The conversion must be written explicitly with `resample(signal, to: rate, policy: …)`, where the policy is one of `hold_last`, `linear`, `decimate` or a declared filter. Each policy states whether it introduces delay.
- An aperiodic stream uses `Event<T>`. Converting between events and periodic signals is explicit.
- A signal may declare `max_age`, the oldest input age a consumer accepts. This connects to the `INPUT_STALE` runtime diagnostic in Section 17.

**Latency budgets.** A path through runtime components can declare a deadline:

```dp
@device module arm_bus {
    import std.device as device;
    export const glove_to_motor = device.latency_budget(
        from: glove.raw, to: servos.command, deadline: 25 ms
    );
}
```

The checker sums the declared latencies of each component, resampling stage and transport along the path and compares the total with the deadline. This is a check of declared values only. A passing budget MUST be labeled `declared`. Measured latency comes from `@record` data and is labeled `measured`. Neither is a formal worst-case bound unless an analysis that supports that claim was performed (Section 11.2).

**Implementation (`std.signal`).** `Signal<T, rate>` and `Event<T>` are types; the rate must be a literal frequency (`SIGNAL_RATE_NOT_CONSTANT` otherwise), and `0.5 kHz` and `500 Hz` are the same type. Passing, returning or declaring a signal of another rate is `SIGNAL_RATE_MISMATCH`, whose help shows the resample to write; a Signal where an Event is expected, or the reverse, is a type error. The operations live in `std.signal`, which any module may import (runtime streams cross domains): `sig.source(name, sample:, rate:, latency:, max_age:)`, `sig.event(...)`, `sig.stage(input, name:, latency:, output:)`, `sig.resample(input, to:, policy:)` with `"hold_last"` and `"linear"` (each adds one input period) and `"decimate"` (adds none, needs a whole-number ratio, else `SIGNAL_RESAMPLE_INVALID`), `sig.sample(event, rate:)` (adds one output period) and `sig.events(signal)`. `sig.latency_budget(from:, to:, deadline:)` walks the stages from `from` to `to` (`LATENCY_PATH_INVALID` if `to` was not built from `from`) and adds their declared latencies; over the deadline is `LATENCY_BUDGET_EXCEEDED` listing each stage, and a passing budget has `label` `"declared"`. Budgets are evaluated with the other constants of a build rather than by the type checker alone. A source's own latency is upstream of it and not counted. `max_age` is recorded on signals for the runtime `INPUT_STALE` check that comes with `@control`; a declared filter policy and measured latency from `@record` logs are not yet implemented.

## 7. Shared robot model and revision identity

### 7.1 Core entity schema

| Entity | Required information |
|---|---|
| `PartDefinition` | Definition ID, parameters, design geometry, named features/datums, material assignment |
| `PartInstance` | Instance ID, definition revision, assembly transform, selected overrides |
| `Feature` | Stable authored ID, semantic kind, parent part, geometry reference, validity state |
| `Link` | Link ID, referenced instances, body frame, mass/inertia model and provenance |
| `Joint` | Joint ID, parent/child links, type, local frames/axis, limits and reference configuration |
| `Transmission` | Joint/actuator relationship, sign, ratio/function, efficiency/loss assumptions |
| `Actuator` | Interface, units, operating limits, model profiles and calibration references |
| `Sensor` | Interface, observed quantity, frame, clock, timing and uncertainty |
| `RobotModel` | Identity, configuration revision, graph, bindings and model assumptions |
| `ManufacturingSetup` | Part revision, stock, machine, workpiece transform, fixtures, tool inventory |
| `BoardSnapshot` | Source identity/revision, selected assembly variant, board-local frame, available geometry/mechanical/electrical views, external-tool provenance, integrity and coverage status |
| `BoardMechanicalView` | Snapshot revision, outline/thickness, stable mounting and connector references, model completeness and clearance metadata |
| `BoardElectricalView` | Snapshot revision, stable source identities, explicit exposed ports and pin mappings, declared electrical constraints and mapping revision |
| `MotionPlan` | Robot revision, task specification, environment revision, solver/configuration, trajectory |
| `ResultArtifact` | Artifact type, input identities, toolchain/backend versions, status, evidence and diagnostics |

### 7.2 Definition identity versus instance identity

Two bearings can use the same component definition but must have different installed instance identities. Identity must not be based solely on identical geometry. A source-line number is not a persistent physical identity.

Use stable authored feature/instance names or explicit IDs within a qualified package/definition namespace. Renaming an identity is a deliberate migration. Derived geometry hashes track content changes; they do not replace semantic identity.

**Implementation (`std.assembly`, inside `@cad`).** `asm.place(part, id: "pin_left", at:, rotate:, orientation:)` makes a `PartInstance`: the id is a text literal written in the source, and the instance keeps a link to its part definition, so two identical pins are two instances of one definition. `at:` is `[x, y, z]` or a feature of an instance already placed (`base.features.left`): the part's origin goes on that feature's axis at the top face it was cut from. `orientation:` (a `Rotation`, such as `rot_x(90 deg)`) turns the part about its own origin first: a part drawn flat, the way it prints, stands up in the assembly. `rotate:` then turns it about Z, and then it moves. The instance's features move and turn with it, including the direction each was cut from, so a bore stood on its side faces along Y. Placing onto a feature that no longer faces up is `CAD_INVALID`: it has no top face, so the position is given as a point. `asm.assembly([...])` rejects repeated ids (`ASSEMBLY_ID_DUPLICATE`, before evaluation when the list is written out) and measures every pairwise overlap; `asm.clear(a)` is true when no instances overlap, and `asm.overlap(a)` gives the total overlapping volume. Assemblies never create joints. `daponte build` writes an assembly as STEP, with one solid named after each instance id, plus a merged STL. Mounting by frames, where a feature's frame meets another's, is not implemented.

**Implementation (counts from domain values).** A member that counts something, such as a rehearsal's `held` or a laser job's `parts`, is an `Int` like any other: `run.held == 2` compares and `run.sent * 2` is exact. `Resistance` and `Charge` (a battery's capacity in `[mA*h]`) are quantity types alongside `Voltage` and `Current`. `Connector`, `Cable`, `Mate`, `Contact` and `Actuator` can be named in a signature, so a helper can make each header, plug or servo. A type the program declares wins over a domain type of the same name.

**Implementation (bills of materials, `std.bom`, any module).** `bom.item(name, count:, each:, source:, note:)` is a line to buy; `bom.printed(name, job:, count:, per_kg: 25)` prices a print job's part by its solid mass (an upper bound); `bom.list(name:, items:)` totals them (`.total`, `.lines`) and refuses a line listed twice (`BOM_INVALID`). `daponte build` writes it as CSV and Markdown. In `@test` modules, `t.pending("what to measure")` is a test not yet run: unknown, never a pass, so a bench test over an `Option` measurement reads `match m { some(x) => t.at_most(x, limit), none => t.pending("...") }`.

**Implementation (drivable, `bom.drivable`).** A bill-of-materials line may name its `driver:`: a board key `std.firmware` knows, `pwm_servo`, `feetech_sts`, `feetech_scs`, `analog`, `bno085`, `esp-now`, or `none` for a passive part. `bom.drivable(list)` passes when every line names a driver this build has, fails when one names a driver it lacks, and is unknown while any line names none: "the whole project is in Da Ponte" becomes a check.

**Implementation (a body co-processor, `fw.body`).** `fw.body(name:, board:, controller:, system:, buses: [fw.bus(tx:, rx:, protocol:), ...], disconnect: 0.5 s)` is a board between a robot's brain (a computer running Python) and its serial-bus servos, one bus per protocol. The controller's records name every joint (`l1.femur` as `l1_femur`). The brain sends frames (`A5 5A`, length, payload, CRC-16/CCITT-FALSE) with a mode (drive, torque off, emergency stop), a sequence number and a float32 target per joint in radians; the board refuses a target outside its joint's limits (the `rejected` response), latches an emergency stop until a torque-off command, holds on stale commands and turns torque off when they stop, and reports positions, loads, temperatures and flags. `daponte build` writes the firmware and `brain/<name>_link.py`, a standard-library Python client that refuses an out-of-range target before sending it. A body may also drive joints on its own pins: PWM servos (`pins:`, through the Servo library), steppers and DC motors (`outputs: [fw.stepper_out(...), fw.dc_out(...)]`; the DC motor's encoder is counted in pin-change interrupts, so it runs on every board). These have no position sensor the board can ask at power-on, so each starts at its binding's zero; PWM servos then report what they were last told. Boards: the ESP32 family, the Raspberry Pi Pico (`board: "pico"`, Arduino mbed core; one bus UART on GP0/GP1), and the Arduino Uno, Nano and Mega (`"uno"`, `"nano"`, `"mega"`; the Mega's three bus UARTs are on fixed pins, the Uno and Nano have none beside the USB link, which runs at 115200 baud). The checks know each board's UART, interrupt and PWM pins, and that the Servo library takes the timer of some PWM pins (9 and 10 on an Uno). The link is sized to the robot's joints. Arm and glove firmware stay on the ESP32: they talk by ESP-NOW (FIRMWARE_BOARD_UNKNOWN otherwise).

**Implementation (firmware, `std.firmware`, in `@device` modules).** `fw.arm(name:, board:, controller:, mapping:, system:, pins:, extra:, disconnect:)` and `fw.glove(name:, board:, glove:, sources:, rate:, samples:)` are built by `daponte build` as PlatformIO projects. The arm's controller is a `@control` module whose `Input` has `target` (a record with one field per joint and extra servo) and `age`, and whose `Step` has `command` (the same fields): the generated loop fills `target` from the `@teleop` map, generated as C++ with `tp.rehearse`'s rules, and drives each servo from `command` through its device binding (direction, `ratio:`, zero, pulse range). The glove sends its channels by ESP-NOW broadcast in a versioned packet; the arm drops malformed packets, holds on stale data through `on_stale`, and turns its outputs off after `disconnect` (default 0.5 s) when the fault policy says `stop`. Boards are the ESP32 family on a pinned Arduino platform; a board, pin, source or controller this build cannot generate is a FIRMWARE_* error at check time. `device.bind(ratio: n)` drives a joint through an n:1 transmission: the actuator turns n times as far, and the limit check uses that. Feetech serial-bus servos (`drv.bus_servo(protocol: "feetech_sts" | "feetech_scs")`, the binding's channel being the servo's id) share a UART given by `bus: fw.bus(tx:, rx:, baud: 1000000)` through a half-duplex adapter: one SYNC_WRITE of goal positions per tick, torque off as the outputs-off response, a status read of one servo per tick, and five unanswered reads a `driver_error`. SCS and STS store two-byte values in opposite orders, so one bus carries one protocol; `pins:` lists only the PWM channels. A robot whose buses are split another way (by side, each carrying both protocols) names them: `fw.bus(name: "left", ...)` and `device.bind(..., bus: "left")`, and each servo's values go in its own byte order within one SYNC_WRITE. Status replies are found anywhere in the received bytes, so a bus that echoes what is sent works. A body's controller keeps its joints in `State.at`; whenever torque comes on, the firmware seeds `State.at` from the measured joint angles (and waits until every servo has reported), so a move never starts from a stale state. Targets within 1e-5 rad of a limit (float32 round-off) are clamped in; further out they are refused. Steppers and DC motors drive joints too. `drv.stepper(..., max_speed:, accel:)` runs through AccelStepper (step and direction, acceleration-limited, run on every pass of the loop), with its pins from `fw.stepper_out(channel:, step:, dir:, enable:)`. `drv.dc_motor(name:, counts_per_rev:, ratio:, range:, rate:, kp:, ki:, kd:, max_duty:)` is a geared motor with a quadrature encoder, held at the commanded angle by a position PID at the control rate (gains in duty per radian; the integral is capped so it cannot wind up past full duty), with its pins from `fw.dc_out(channel:, pwm:, dir:, a:, b:)` (a PWM-and-direction H-bridge at 20 kHz). Both count from power-on, so the joint must be at its binding's zero when the board starts. Outputs off disables a stepper's driver through `enable` (or stops it where it is) and sets DC duty to zero. A motor with no output, an output with no motor, or two outputs on one GPIO is FIRMWARE_PIN_INVALID. Dynamixel X-series servos (`drv.bus_servo(protocol: "dynamixel2", resolution: 4096, ...)`) use protocol 2.0: FF FF FD 00 headers, byte stuffing and a CRC-16, with goal positions by SYNC_WRITE to register 116, torque on 64, and status (load, position, voltage, temperature) read from 126. They go on `fw.arm`'s bus or a body's buses like Feetech servos, but the two families never share a bus (FIRMWARE_DRIVER_UNSUPPORTED). Positions are limited to 0..65535 ticks, so extended-position (multi-turn) mode is not used. A glove can carry several BNO085 IMUs: `fw.glove(..., imus: [fw.bno085("upper", address: 74, bus: 0), fw.bno085("hand", address: 74, bus: 1, sda:, scl:)])` (0x4A or 0x4B, two per bus; bus 1 is a second I2C on its own pins), and `fw.imu(angle, sensor:)` sends one's yaw, pitch or roll (0.01 deg) or its orientation's quaternion components `qw`, `qx`, `qy`, `qz` (x 16384). `tp.arm_imus(upper:, forearm:, hand:, joints: [7 names])` in a retarget map gives seven arm joints from three IMUs (each sending <name>_qw.._qz): engaging the clutch calibrates, the arm held straight out palm down with each IMU's x along its limb and z up; the shoulder is the upper arm's turn since then split yaw, pitch, roll (Z-Y-X), the elbow and forearm roll the forearm's turn relative to the upper arm split pitch then roll, the wrist the hand's relative to the forearm split pitch then yaw (Y-Z-X); the firmware's C++ does the same arithmetic as `tp.rehearse`. When a board runs out of PWM, `fw.arm(..., servo_driver: fw.pca9685(sda:, scl:, address: 64))` puts the PWM servos on a PCA9685 over I2C: `pins:` (and an extra servo's `pin:`) are then the driver's channels 0..15, driven through Adafruit's PCA9685 library (version pinned) at one frame rate for all of them, and outputs off is the channel fully off. A channel out of range or used twice, the driver's I2C pins unusable on the board, an address outside 0x40..0x7F, or servos on it at different rates is FIRMWARE_PIN_INVALID.

**Implementation (parallel robots, `std.parallel`, in `@mechanics`).** `par.delta(base:, effector:, upper:, lower:, limits:, motor:, ratio:)` is a three-arm delta (arms 120 degrees apart, the first along +x, z up): `par.delta_ik` gives the motor angles for a point in closed form (elbow out; `PARALLEL_UNREACHABLE` or `PARALLEL_LIMIT` when it cannot), `par.delta_fk` the point for three angles (three spheres, the lower solution), `par.delta_workspace` samples a required cylinder, and `par.delta_torques` / `par.delta_check` give and judge the motor torques that hold a payload (static, by virtual work; the arms' own weight left out). `par.stewart(base:, platform:, base_gap:, platform_gap:, legs: [shortest, longest], joint_max:)` is a 6-UPS platform: `par.stewart_ik` gives the six leg lengths for a pose (position, roll, pitch, yaw about fixed x, y, z) and whether each is within its stroke and joint angle, `par.stewart_fk` solves the pose for six lengths by Newton's method (`SOLVER_INCONCLUSIVE` if it does not converge, never "impossible"), `par.stewart_workspace` samples a travel box at a tilt, and `par.stewart_forces` balances a load exactly (tension positive; `PARALLEL_SINGULAR` at a singular pose).

**Implementation (the standard library in Da Ponte).** `import std.x` resolves to `src/daponte/stdlib/x.dp`, an ordinary Da Ponte module shipped with the compiler, when no built-in domain provides `std.x`; its exports are used like any imported module's, and it may be imported in any module. A function states what it accepts with `require(condition, "reason");` or `require(condition, "reason", code: "SOME_CODE");` (a statement, and a registered diagnostic code); when the condition fails, evaluation stops with that code (or `REQUIREMENT_FAILED`) at the caller's line outside the library. `verdict(passed, "reason")` is a `TestResult` from any module, and `TestResult` may be written as a type. The numeric functions `tan` (of an angle), `asin`, `acos`, `atan` (of a plain number, giving an angle), `atan2(y, x)` (two quantities of one dimension, giving an angle), `exp` and `ln` (of plain numbers) propagate tolerances through their derivatives, have interval rules where they are monotone, fail with `NUMERIC_DOMAIN` outside their domain, and compile to C++ and Java. A plain value passed for a parameter declared `Option<T>` is `some(value)`. `std.naval` is the first module written this way; its housings, tethers and boats are records whose computed values are fields. Lists grow on the host: `xs + ys` joins two lists of one element type, `len(xs)` is a list's (or a text's) length, and an empty `[]` (or map `[:]`) takes its type from where it is written, as a bare `none` does: a declared constant or local, a parameter, a record or variant field, a function's result, an assignment to a typed variable, or the other branch of an `if` or `match` (a list literal only a list type, a map literal only a map type; where nothing says, or the parameter is generic, it is still `TYPE_INVALID`); device code keeps arrays of a fixed size, so joining and `len` are host-only there. `std.linkage` is written in Da Ponte too: its four-bars, poses, sweeps and slider-cranks are records, and so is `std.grip`. `text(x, unit:, significant: n)` writes n significant figures (where `digits:` writes decimals), and the quantity types include `VolumeFlow`, `MassFlow`, `Momentum` (also an impulse), `AngularMomentum` and `MomentOfInertia`. `verdict` also takes an `Option<Bool>`, whose `none` is an unknown result; a plain number may be raised to a computed plain exponent (a dimensioned base still needs a literal exponent, which fixes its units), and a toleranced computed exponent is `TOLERANCE_PROPAGATION_UNSUPPORTED`; a `Motor` tells its `continuous` torque and, as Options, its `peak` and `max_speed`. `std.ground` is Da Ponte source too: one `GroundRobot` record for Ackermann cars, skid-steer and tracked robots, its soil names and robot kinds checked when it runs (`GROUND_INVALID`). A record may declare computed members, `fn name(self) -> T` (an expression or a block) inside its braces: read as `r.name`, each is worked out from the record when it is read, may `require` (so a member some records cannot give refuses only when it is asked for), appears in `daponte docs` among the record's fields marked computed, and runs on the host only (device code reads fields). A computed member cannot share a field's name, takes no parameter but `self`, and a generic record has none yet. `std.gantry` is Da Ponte source: its belt and screw axes are one `LinearAxis` record whose critical speed, buckling load, natural frequency, thrust and top speed are computed members, each refusing with `GANTRY_UNKNOWN` where the axis has no answer. A serial robot's type is written `Robot<F>` with its base frame, generic over a frame parameter as `Point<F>` is, so a library function can take a robot. `std.safety` is Da Ponte source: its body regions are a record, checked when it runs (`SAFETY_INVALID`), and `move_check` takes the tool's speed as the central difference of `mech.fk` along the joints' motion.

**Implementation (collection tools, since item 171).** `[f(x) for x in xs if cond]` and `[f(i) for i in lo..hi]` build a new list on the host; the loop variable is in scope for the element and the condition only, may not reuse a name in scope, and counts against the loop budget. `sum(xs)` adds with `+`'s rules (tolerances stack; zero in the list's unit when it is empty); `min` and `max` take a list or several values of one dimension and fail with `EMPTY_LIST` on an empty list; `any` and `all` take a list of Bool; `first(xs)` and `get(xs, i)` are Options, so an empty list or an index past the end is handled with `match`. `Map<K, V>` maps Text, Int or enum keys to values: `[key: value, ...]` (the keys agreeing, the values agreeing, none written twice), `[:]` empty with its types declared; `get(m, k)` is an Option, `has(m, k)` a Bool, `keys(m)` and `values(m)` lists in the order written, `len(m)` the count. Device code has none of these yet.

**Implementation (importing a URDF, `mech.from_urdf`, since item 174).** `mech.from_urdf(file:, base:, tip:, tool:)` reads the chain from the URDF's root link to `tip` (its one leaf when there is one) at check time, so the robot's joint names and kinds are part of its type. Revolute and continuous joints become revolute, prismatic prismatic, fixed fixed; floating and planar joints are `URDF_INVALID`. The URDF's fixed rotations between links are pushed down the chain (with C their product so far, a joint's offset becomes C·xyz and its axis C·axis, and each link's centre of mass and inertia turn with it), which is the same robot expressed in the base's axes; each turned axis must lie along ±x, ±y or ±z, and a negative one turns positive with its value negated (`URDF_AXIS_FLIPPED`, a warning). Masses come from `<inertial>`. The file is an input of the build.

**Implementation (closed-loop stability, `control.stability`, since item 176).** In a `@control` module, `control.stability(plant:, around:, measured:, command:, min_gain_margin: 2, min_phase_margin: 30 deg)` linearises the tick by finite differences from its initial state at the input `around` (the measured field nudged, the others held), discretises the plant exactly at the declared rate (zero-order hold: `control.inertia(inertia:, damping:)`, a joint driven by torque, or `control.lag(tau:, gain:)`, a servo that follows its command), and judges the closed loop: pass when every pole is inside the unit circle and the loop (broken at the command) has the required gain and phase margins, fail when a pole is outside or a margin is short, unknown when a pole is on the circle. It is a statement about small motions near `around`.

**Implementation (FEA driven to an answer, since item 176).** `fea.static(..., converge: n)` and `fea.modal` refine past `levels` until the result changes by less than `tolerance`, up to n meshes or about 400,000 elements. From three meshes on, when each refinement changes the result by a steady, shrinking fraction of the last, the rest of the series is added up (Richardson) and reported; a study within `tolerance` of that estimate is converged by extrapolation. When instead each refinement raises the peak stress by as much as the last or more while the displacement has settled, the stress is singular (`singular`, true): the model has no finite peak there. At a sharp corner of the part or a point load, `fea.check` against it fails, naming the place; within two element sizes of a support it is the ideal rigid support's singularity, which no real fixture has, so the check stays unknown and says to judge the stress away from the support.

**Implementation (worked errors, since item 177).** `daponte explain CODE` shows, after the code's meaning, a short program that raises it and the same program fixed, with what the fix does (`src/daponte/worked_errors.py`). A test holds each pair to its word: the broken program reports exactly that code and the fixed one nothing. The core language's codes have theirs; the domain codes are being added.

**Implementation (FRC robots, `std.frc`, in any module).** `frc.motor(name)` is WPILib's DCMotor model with WPILib's numbers: R = 12 V / I_stall, Kv = w_free / (12 V - R I_free), Kt = T_stall / I_stall. `frc.arm(motor, count:, ratio:, efficiency:, current_limit:, mass:, com:, inertia:)` and `frc.elevator(motor, ..., drum:, mass:)` give WPILib's feedforward gains from the motor model: an arm's kG = R m g r / (G e n Kt), kV = G / Kv, kA = R J / (G e n Kt); an elevator's kG = R m g d / (G e n Kt), kV = G / (Kv d), kA = R m d / (G e n Kt). kS cannot be computed and is written as 0, to be measured. `frc.drivetrain(motor, ..., wheel:, mass:, friction:)` has a top speed (Kv 12 V w / G) and a maximum acceleration (the lesser of the motors' limited torque and traction); `frc.sprint_check(drive, distance:, within:, battery:, battery_resistance:, brownout:)` integrates the DC motor model from rest, every motor at full output through its current limit and traction, with the bus sagging through the battery's resistance (12.5 V and 20 mohm by default), and fails when the bus falls to the roboRIO's brownout (6.8 V) or the distance takes too long. `frc.constants(name:, arms:, elevators:, drives:)` builds to a Java class of public static final doubles, in SI units. Limits: no drag or rolling resistance, an ideal current limit, and game rules (frame perimeter, height, weight) are not encoded, since they change each season.

**Implementation (humanoids, `std.humanoid`, in `@mechanics`).** `hum.humanoid(base:, height:, mass:)` is a kinematic tree (std.kinematics) with the trunk as its base and twenty joints: per leg hip yaw, roll and pitch, knee, ankle pitch and roll; per arm shoulder pitch and roll and elbow; neck yaw and pitch. Segment lengths, masses, centres of mass and radii of gyration are Winter's shares of height and mass, so the masses sum to the body's; the trunk is a uniform box and the head a sphere. `hum.centroidal(robot, q, rates:, base_velocity:, base_rate:)` gives the centre of mass and its velocity, the linear momentum, the angular momentum about the centre of mass (orbital and spin terms of every link) and the average angular velocity I_G^-1 k (Orin and Goswami); link velocities are central differences of the exact link poses. `hum.capture_check(robot, q, stance:, com_velocity:, margin:)` and `hum.push_check(robot, q, stance:, impulse:, direction:)` place the linear inverted pendulum's capture point c + c'/w, w = sqrt(g / z), against the convex hull of the stance soles: inside by the margin, the robot can stop without stepping; outside, the report gives the least step. A tree's MJCF now writes each link's own inertia (fullinertia) when it has one. Limits: the pendulum holds the height constant and ignores angular momentum about the centre of mass, so it is conservative for a robot that also bends at the hips; no contact forces or joint torques in motion (std.kinematics' stance_torques covers standing still).

**Implementation (fleets of mobile robots, `std.fleet`, in `@navigate`).** `fleet.robot(base:, battery:, drive_power:, idle_power:, charge_power:, reserve:, charge_to:)` is a robot type; `fleet.dock(name, at:, chargers:)` and `fleet.station(name, at:)` are places on an occupancy map; `fleet.job(name, from:, to:, ready:, due:, handling:)` is a delivery; `fleet.unit(name, robot, at:, charge:)` is one robot in the fleet. `fleet.plan(map, places:, units:, jobs:, method:)` drives every unit along A* routes at its base's top speed (no acceleration or turning time), drawing drive power while moving and idle power while stopped, queueing, or waiting. A unit takes its next job only if it can still reach a dock above its reserve afterwards; otherwise it first charges, at the dock that finishes soonest, first come first served on its chargers. Charging is constant power to 80 %, then the exponential approach (0.2 C / P) ln((1 - s) / (1 - s')). Units left without work return to a dock and top up. Jobs are assigned greedily (earliest due first, to the unit that finishes it soonest) or, for up to seven jobs and three units, exactly: every assignment and order, the least total lateness and then the earliest last delivery. `fleet.check(plan)` fails a late job, a unit below its reserve at any moment (waiting for a busy charger included), or a dock with more units charging than chargers. `fleet.size(map, robot, dock:, from:, to:, rate:, handling:)` gives the smallest number of units for which one job plus its share of charging (the charge from the reserve, and the detour through the dock) fits in each unit's period; the planner's simulation agrees on both sides of the answer. Limits: no traffic between robots (paths may cross), no battery ageing, and greedy plans are not optimal.

**Implementation (drawings with GD&T, `std.drawing`, in `@cad`).** `drw.drawing(part, name:, title:, material:, general:, datums:, controls:)` draws a part for the shop. Datums are on faces (`drw.datum("A", face: "bottom")`) or features of size; controls are `drw.flatness`, `drw.straightness`, `drw.perpendicularity`, `drw.parallelism` and `drw.position`, with `at: "mmc" | "lmc" | "rfs"`. `daponte build` writes an SVG: top, front and right views in third-angle projection from OpenCascade's hidden-line removal (hidden edges dashed), at the largest standard scale that fits A4, or A3 when A4 would shrink the part; overall dimensions; datum feature symbols; a hole table giving each feature's basic location from the left and front faces, its size with its limits, and its feature control frames drawn as boxed compartments; and a title block. `drw.check` applies Y14.5-2018: datum letters are single capitals other than I, O and Q, used once; form controls take no datum, orientation and position controls need one, each declared and named once, and no feature is its own datum; MMC and LMC apply only to features of size; a feature located by position has a basic location (no ± as well); and an orientation tolerance refining a position tolerance is smaller. It also reports each MMC position's bonus tolerance and virtual condition. `drw.fastener_check(drawing, feature, fastener:, mount:)` applies Y14.5's formulas: floating T = H - F, fixed T = (H - F) / 2 with equal shares, H the hole's MMC. Limits: no profile, runout or composite frames, no section views, and dimensions are the overall sizes and the hole table rather than placed dimension lines.

**Implementation (blueprints, `drw.blueprint`, since item 177e).** `drw.blueprint(part, name:, title:, material:, general:, sheet:)` draws a part fully from its own geometry, with no annotation written by hand: top, front, right and isometric views; a full section A-A through the middle of the part, its cut faces hatched and its cutting plane marked in the top view; overall dimensions; each bore and outside diameter (a cylindrical face that goes all the way round, a bore when there is no material just inside it) called out on a leader from the view where it is seen as a circle, with its count, THRU or depth, and a bolt circle when three or more are spaced equally round a centre, stacked a line per element as a hole callout is (the hole, its counterbore or countersink, the bolt circle; the table lists each on one line), its leader from the copy nearest the callout and passing through no other hole and across no other leader where any clear place allows, and located from the view's left and bottom edges; a hole seen from its side has a chain centre line through it, counterbore and countersink included, 2 mm past each end (in the section where the cut runs through its axis, and in the front and right views where its outline overlaps no other hole's); a counterbore is a coaxial bore at most 3 times the hole's diameter meeting it at one end (a wider cavity is called out on its own), and a bore is THRU only when its whole diameter runs clear out of the part, not just its axis; the views' extents come from the part's exact bounding box, so a centred hole is located at the same distance from both sides; across the section, at the places with the thinnest wall, the narrowest gap and the widest gap, every wall and gap as a chained dimension; the radii of the rounded edges in the notes; and a title block (the part's material when it has one). Every label and dimension goes in the first place clear of everything already on the sheet and of the views themselves, so none collide. The sheet is the smallest of A4, A3 and A2 that holds the part at a standard scale of 1:1 or larger, else the largest scale that fits. Members: `report`, `scale`, `sheet`, `thinnest_wall` and `narrowest_gap` (lengths, for checks such as a printable wall). `drw.drawing_set([blueprints], name:, title:)` is one PDF with a page per blueprint; `daponte build` writes each blueprint's SVG and PDF and the set's PDF. The views are drawn from a copy of the part with no mesh on it, so an STL exported first does not change the drawing. Limits: sizes are to the model (no tolerances but the general one, no GD&T: `drw.drawing` does that); one section, through the middle; walls are measured straight across (along the view's up), so a sloping wall reads a little thick; oblique bores are listed, not dimensioned. When the smallest bore draws under 6 mm across, detail B shows it again at 2, 5 or 10 times the sheet's scale (circled and lettered on its view, its diameter given), in the first free space on the sheet; every sheet is also written as DXF. `style: "blue"` (on a blueprint or a set) draws white lines on blueprint blue.

**Implementation (SolidWorks drawings, since item 177e).** `daponte build --format solidworks` on a blueprint, an assembly drawing or a drawing set also writes `<name>.SLDDRW`, made by SolidWorks itself where it is installed: the sheets go to it as one DXF with a paper-space layout per sheet (named after its drawing; an assembly drawing's second is `<name> exploded`), which SolidWorks imports as the drawing's sheets. Each sheet takes its drawing's scale, with its sketch at the part's own size, so a length measured on the sheet in SolidWorks is the part's. SolidWorks' import puts a sheet at 1:100 with the sketch scaled to match and the notes left at paper size, so the lines are written pre-scaled for it and the texts are not; the scale it took is read from each import, and if it is another the DXF is written again for that one. Before the drawing is saved, every sheet is read back from SolidWorks: its name, size and scale, the extent of its lines at that scale, and each note's words with the point Da Ponte placed that text at inside the note, or the build says what differs. The texts are notes and the lines sketch lines on the sheet, not SolidWorks model views or dimensions: the drawing is the one Da Ponte drew, not one SolidWorks derives from the model.

**Implementation (assembly drawings, `drw.assembly_drawing`, since item 177e).** `drw.assembly_drawing(assembly, name:, title:, explode:, sheet:, style:)` is two sheets. The first shows the assembly in isometric with a numbered balloon for each item: instances of one part (the same content revision) are one item, counted, numbered in the order the assembly places them, named by the part's own name or what their instance ids share. Each balloon's leader starts at its item's first instance; the balloons sit on a ring round the view in the order of their directions from its centre, spread so no two touch (neighbours closer than a balloon's width are merged into a cluster centred on where they would be). A parts list (item, part, quantity, material) runs down the right. The second sheet is the assembly exploded: each part moved away from the centre by `explode` (default 1) times its distance from it, ballooned the same way. `drw.drawing_set(sheets:, assemblies:)` puts the assembly drawings first. Members: `report`, `items`, `parts`. Limits: a leader points at the part's centre, which another part may hide; the explosion is radial, not along the assembly's own axes.

**Implementation (SDFormat export).** `daponte build` writes a robot as SDFormat 1.9 (`<name>.sdf`) for Gazebo beside its MJCF and URDF, and a kinematic tree (`std.kinematics`) beside its MJCF. Frames are explicit: each joint is posed relative to its parent link (or a branch's mount frame), each child link sits on its joint, tool points are `<frame>`s, and a branch mount's rotation is written as roll, pitch, yaw (R = Rz Ry Rx). The base link is fixed to the world; inertia and limits are as in the URDF, and an effort or velocity limit with no motor model behind it is left out (SDF's default, no limit) rather than written as 0.

**Implementation (schematics, `std.schematic`, in `@electrical`).** `sch.part(ref, "Library:Symbol", footprint:, value:)` takes a symbol from KiCad's installed libraries (derived symbols flattened, every unit of a multi-unit part, stacked pins as their numbers); `sch.net(name, ["U1.3", "U1.VI", "U2.GND*"], driven:)` joins pins by number or name (a name several pins share must be written with `*`); `sch.schematic(name:, title:, parts:, nets:, unused:)` is the circuit. `sch.check` is Da Ponte's: every pin is in exactly one net or declared unused, every symbol pin is a pad of its footprint, a net feeding power inputs is driven (by a power output, or `driven: true` where power enters from outside, written as KiCad's power flag), and no two outputs drive one net. `sch.erc` is KiCad's: the schematic Da Ponte writes is checked by `kicad-cli sch erc`, and `kicad-cli sch export netlist` must give back exactly the declared nets, pin for pin; `daponte build` writes the KiCad project only when it does. Every pin gets a short wire and a net label; parts sit in rows on the smallest sheet from A4 to A0 that holds them. Symbol coordinates are y-up and the sheet is y-down: a library pin (x, y) of a symbol at (X, Y), turned a, lands at (X, Y) + mirror(rotate(-a)(x, -y)), as measured against KiCad's own connectivity.

**Implementation (a robot's schematic).** `sch.robot(body, name:, title:)` builds a schematic from a robot's `fw.body`: its board's KiCad symbol and footprint (Raspberry Pi Pico, Arduino Uno or Nano from KiCad's libraries, the ESP32-S3-DevKitC-1 from Espressif's, checked pin for pin against its user guide; GPIO n is the symbol pin GPIOn on a Pico or an ESP32, Dn or An on an Arduino), a 3-pin header per PWM servo (signal on the joint's GPIO, servo supply, ground) with the servo itself wired to it but not on the board (`on_board no`), a screw terminal and a 470 uF capacitor for the servo supply, a header for the e-stop, and every other board pin declared unused. Parts off the board are left out of KiCad's netlist, so the netlist is proven on a copy with every part on it, and a board drawn from the schematic places only the parts on it. A power flag goes only where power enters a net nothing else drives. Pins drawn on one spot of a symbol (a vendor's hidden twin of a power pin) are one connection point, as KiCad joins them. A vendor library (a folder of `symbols/` and `footprints/` under %LOCALAPPDATA%/daponte/kicad-libs/ or on $DAPONTE_KICAD_LIBS; `PCM_` is the add-on manager's prefix for it) is written into the project's library tables so KiCad finds it too. A board with no KiCad symbol, or an actuator it does not draw yet, is refused by name. An arm's firmware (`fw.arm`) is drawn the same way. A serial servo bus goes through a half-duplex adapter (a 74LVC1G07 open-drain onto the data line for TX, a 680 R pull-up to the board's 5 V, a 74LVC1G34 back to RX, both at the board's logic level, so the board hears its own packets as its firmware expects), with a connector and its servos daisy-chained on the line. A stepper goes through a Pololu A4988 carrier (a DRV8825 at 1/32), STEP, DIR and ~ENABLE on the firmware's GPIOs, its microstep pins tied for the firmware's count (another count is refused); a DC motor through a DRV8838 (PWM on EN, direction on PH) with 100 nF on each supply and its encoder on a connector; motors get their own supply terminal and 100 uF. PWM servos on a PCA9685 (`servo_driver:`) are on its channels: the driver is drawn off the board on an I2C connector, its address pins tied for the firmware's address, ~OE and EXTCLK low. `sch.robot(..., power: circuit)` takes the robot's `elec.circuit` through the same analysis as `sch.system` (so its signal wiring must agree with the firmware): each supply terminal is labelled with the rail that feeds it, and a board fed from a rail rather than USB gets a terminal to the pin for that voltage (5 V on an ESP32-S3-DevKitC-1, VSYS on a Pico, +5V or VIN on an Arduino). A robot's schematic has one sheet per subsystem (board, servos, motors, each bus, power): the root sheet holds a sheet block for each, a net that crosses sheets is a global label and one within a sheet a local label, and each power flag sits on the first sheet its net is on. A circuit whose parts name no sheets is one sheet, as before.

**Implementation (a robot's system diagram).** `sch.system(robot, name:, title:, remote:, power:)` draws the whole robot on one sheet, written as SVG by `daponte build`: from the firmware (`fw.body` or `fw.arm`) the board, the controller and its rate, the fault policy and each actuator on its pin (a PWM servo's frame rate and pulse range, a bus servo's ID, a stepper's or DC motor's pins), its travel, its reduction and the joint it drives (or the remote channel it follows); from the remote (`fw.glove`) its board and each channel's sensor and pin; from the power circuit (`elec.circuit`) each source and converter, what it feeds and its load, and each actuator's supply range and running current. The circuit is matched to the firmware by the board's signal pins (`io`n, `gpio`n, `gp`n or `d`n): every GPIO the firmware drives with PWM must be wired to a part, and every signal the board drives in the circuit must be one the firmware uses; a difference is `SCHEMATIC_INVALID`, so the diagram never disagrees with the robot. Without a power circuit the sheet says power was not given. `daponte diagram [path] [--out DIR] [--no-open]` evaluates only a package's system diagrams, writes each as `build/<name>.svg` and opens it; with none, it says what to write.

**Implementation (a board from its schematic).** `brd.board(name:, schematic:, places: [brd.at(ref, [x, y], rotation:)], outline:, nets:, tracks:, vias:, holes:)` takes its parts and nets from a `std.schematic` value: every part must be placed once, each gets KiCad's real footprint (its pads, rotated pads and drawn courtyard enter Da Ponte's own checks), and each pad the net of its pin. `nets:` may add currents to the schematic's nets. A track may run `from: "J1.1", to: "U1.3", via: [[x, y], ...]`; its ends are the pads' centres (of pads sharing a number, the one nearest the next point), and both pads must be on the track's net. Pads of one number are joined inside the part only when the footprint says so (`duplicate_pad_numbers_are_jumpers`), as KiCad has it. The KiCad board embeds each footprint with its fields and its link to the schematic symbol, with net names taken from KiCad's own netlist of the schematic, beside the schematic in one project; `brd.drc` adds `--schematic-parity`, and any parity issue fails it.

**Implementation (circuit boards Da Ponte writes, `std.board`, in `@electrical`).** Where `std.pcb` reads a board designed in KiCad, `std.board` designs one: `brd.board(name:, outline:, nets:, parts:, tracks:, vias:, holes:)` with nets from `brd.net(name, current:)`, parts from `brd.place(ref, footprint, at:, rotation:, nets:)` (a footprint is `brd.header`, `brd.jst_xh`, `brd.terminal`, `brd.soic`, `brd.chip("0402" to "1206")` or `brd.footprint(name, pads: [brd.pad(...)])`), `brd.track(net, points:, width:, layer:, current:)`, `brd.via(net, at:)` and `brd.hole(at:, diameter:)`. The board is in a y-up frame in millimetres; the KiCad file has y negated, and Gerber and drill files are y-up again. `brd.check(board)` is Da Ponte's own rule check: copper is modelled as points, segments and polygons grown by a radius, so gaps are exact and match KiCad's; it checks clearance between nets (0.2 mm; 0.25 mm to a hole), each track's width against IPC-2221 for its net's current or the current given for that branch (external layers, 10 K rise), every net's pads joined, copper and holes inside the outline by 0.3 mm, courtyards (pads plus 0.25 mm) apart and clear of holes, and annular rings of 0.15 mm. Via barrels are not sized by IPC-2221, so a via carrying more than 1 A is listed, not passed. `brd.drc(board)` writes the board with these rules into a KiCad project and runs `kicad-cli pcb drc`: errors or unconnected items fail it, and without KiCad it is `unknown`. `daponte build` writes `<name>.kicad_pcb` and `<name>.kicad_pro`, and with KiCad the Gerber layers, plated and unplated Excellon drill files, the Gerber job file and a zip, with KiCad's creation dates removed so the same board gives the same bytes. `layers:` gives 2, 4, 6 or 8 copper layers (`top`, `in1` ... `bottom`; inner tracks sized with IPC-2221's internal k), `brd.via(..., from:, to:)` a blind or buried via, `pours: [brd.pour(net:, layer:, outline:, clearance:, thermal:)]` KiCad zones that KiCad fills (Da Ponte's check joins the pour's net pads and vias whose centres it covers on its layer; islands are KiCad's check alone), and `brd.place(..., side: "bottom")` a part flipped as KiCad flips it. Limits: no autorouter, and Da Ponte does not compute a pour's fill.

**Implementation (medical mechanisms, `std.medical`, in `@mechanics`).** `med.through_port(robot, port:, tip:, seed:)` solves the joints that put the tool tip on `tip` with the tool axis on the line from the port to the tip (a remote centre of motion, done in software rather than by a parallelogram linkage). `med.port_check(robot, poses:, port:, tolerance:)` measures how far the shaft's line passes from the port at each pose and between poses (every 1 deg or less), since a straight joint-space move does not keep a port. `med.port_path(robot, port:, tips:, step:)` moves the tip along straight lines in 2 mm steps, each pose solved from the one before and only from it; a step that would need a joint jump (a limit, a wrist flip) abandons that start, and with no continuous start left the result is `MEDICAL_INVALID`, never a path with a jump in it. `med.limb(base:, kind:, height:, mass:)` is a leg or an arm from Winter's anthropometric table (segment lengths, masses and centres of mass as shares of height and body mass), a chain like any other; `med.assist_check(limb, q, share:, motor:, ratio:)` checks that a joint motor through its gearing supplies the given share of the static holding torque. These are engineering checks of mechanisms, not medical-device certification (IEC 60601, ISO 13482 are out of scope).

**Implementation (water: housings, tethers and boats, `std.naval`, in `@mechanics`).** `nav.housing(radius:, wall:, length:, material:, cap:, safety:)` is a tube under external pressure (aluminium, steel, titanium, acrylic or POM): it yields at sigma_y (b^2 - a^2) / 2 b^2 (Lame, the inner hoop stress), buckles at 2.42 E (t / D)^2.5 / ((1 - nu^2)^0.75 (L / D - 0.45 (t / D)^0.5)) (Windenburg and Trilling, a finite tube between stiff caps), and its flat caps bend at sigma_y 4 t_cap^2 / 3 a^2 (clamped plates). `.rated_depth` is the depth of the weakest, after its safety factor (1.5; buckling 2). `nav.depth_check(housing, depth:, water:)` lists each; geometry is perfect, so a dented or oval tube buckles sooner. `nav.tether(diameter:, length:, cd:)` and `nav.tether_check(tether, current:, thrust:)` bound a tether's drag across a current. `nav.boat(length:, beam:, mass:, cg_height:, cb:, cw:)` is a box-like hull: `.draft` from its displacement and `.gm` = KB + BM - KG; `nav.stability_check(boat, heel_moment:, max_heel:, min_gm:)` checks GM and the heel a moment causes (small angles, calm water).

**Implementation (continuum and snake robots, `std.continuum`, in `@mechanics`).** `cont.segment(length:, backbone:, modulus:, strain:, tendons:, count:)` is a tendon-driven segment of constant curvature: `.max_bend` is the bend at which the backbone (a solid rod of radius `backbone:`) reaches its strain limit. `cont.robot(segments:)` chains them. `cont.tip(robot, bends: [[bend, direction], ...])` is the forward kinematics (a bend theta toward phi puts the tip at r (1 - cos theta) along phi and r sin theta up, r = L / theta, turned by Rz(phi) Ry(theta) Rz(-phi)); CONTINUUM_LIMIT past a segment's strain. `cont.tendons(robot, bends:)` lists each tendon's length change, -d theta cos(phi - psi_i). `cont.ik(robot, target:)` searches bends and directions (damped least squares from several directions, within the strain limits). `cont.tension_check(robot, bends:, load:, max_tension:)` gives each segment's tendon tensions for the backbone's elastic moment E I theta / L and the load's moment about the segment's base, shared by the two tendons either side of the needed direction (they only pull); the shape is held as commanded (the load's sag on it is not modelled). `cont.serpenoid(joints:, amplitude:, phase:, frequency:, offset:, limit:, max_speed:)` checks a snake's serpenoid gait against its joints' limits and speed and reports the waves along the body.

**Implementation (cable-driven parallel robots, `std.cable`, in `@mechanics`).** `cab.robot(anchors:, attachments:, mass:, tension: [least, most], drum:)` is a robot held by cables from fixed anchors: to its centre (a point, at least four cables) or to attachment points on a platform (six DOF, at least seven). `cab.lengths(robot, at:, roll:, pitch:, yaw:)` is the inverse kinematics. `cab.tensions(robot, at:, load:, accel:, ...)` balances gravity, the load and the platform's inertia with tensions in range: the tensions are the least-norm balance plus the null space (cables minus degrees of freedom), cut by the limits to a polytope whose vertices are enumerated exactly; the answer is their centroid, and an empty polytope is a proof that the pose cannot be held (CABLE_SINGULAR where the cables cannot act in every direction at all). `cab.workspace(robot, from:, to:, samples:, load:)` samples a box statically; `cab.winch_check(robot, at:, motor:, ratio:)` sizes the busiest winch. Cables are taut and stiff (no sag or stretch).

**Implementation (collaborative-robot safety, `std.safety`, and `fw.estop`).** Body regions (skull, face, neck, back, chest, abdomen, pelvis, upper_arm, lower_arm, hand, thigh, lower_leg) carry ISO/TS 15066 Annex A's quasi-static force limit, effective spring constant and effective mass. `safe.speed_limit(region:, robot_mass:, payload:)` is the highest relative speed for a transient contact, F / sqrt(mu k) with F twice the quasi-static limit, mu the reduced mass of the region and the robot's effective mass (half its moving mass plus the payload). `safe.contact_check(region:, speed:, ...)` and `safe.clamp_check(region:, force:)` judge a contact; `safe.move_check(robot, poses:, time:, region:, robot_mass:, payload:)` finds the tool's highest speed along a move (quintic legs, through the Jacobian) and, when it is too fast, the time that would keep within the limit. These are engineering checks that help a risk assessment; they certify nothing, and contact pressure is not checked. `fw.body(..., estop: fw.estop(pin:))` reads a normally-closed button to ground (pulled up: pressed or a cut wire reads high) at the top of every loop; it turns every output off at once and latches, and a torque-off command clears it only once the button is closed again.

**Implementation (end effectors, `std.grip`, in `@mechanics`).** `grip.suction(diameter:, count:, vacuum:, friction:, leak:)` is a set of cups holding dp x area each (`.holding`). `grip.suction_check(cups, mass:, accel:, load:, safety:)` takes the vacuum makers' load cases: "flat" (m (g + a) S, S 1.5), "sideways" (m (g + a / mu) S) and "vertical" (held by friction on a wall, m (g + a) S / mu, S 2). `grip.evacuation(cups, flow:, volume:)` is the time to pull the vacuum, (V / Q) ln(p0 / (p0 - dp)). `grip.jaw_check(mass:, friction:, force:, accel:, safety:)` needs m (g + a) S / 2 mu from each jaw. `grip.changer(payload:, moment:)` and `grip.changer_check(changer, tool:, part:, offset:, accel:)` check the coupling's load and its moment m (g + a) d. `grip.finger(links:, pulleys:)` is a planar tendon finger; `grip.finger_force(finger, q:, tension:, wrap:, friction:)` gives the tension left after the capstan loss e^(-mu theta), each joint's torque (tension x pulley radius) and the force the tip presses with, the least-squares solution of J^T f = tau (GRIP_INVALID for a straight, singular finger).

**Implementation (CAN bus drives).** `drv.can_servo(name:, protocol:, range:, rate:, ...)` is a drive that closes its own position loop: `"odrive"` (ODrive CANSimple: identifier node << 5 | command; Set_Input_Pos in turns; estimates read back), `"cubemars_mit"` (MIT motor mode: position, velocity, kp, kd and torque packed into 16- and 12-bit fields over the ranges `p_max:`, `v_max:`, `t_max:` the motor model sets, which must be given) and `"cia402"` (a CANopen servo drive: `counts_per_rev:`; at power-on SDO writes set cyclic synchronous position, map RPDO1 to target position and TPDO1 to position actual value, both on SYNC; torque on runs the state machine shutdown, switch on, enable operation; each tick an RPDO1 then a SYNC). A binding's channel is the drive's node id. `fw.body(..., can: fw.can(tx:, rx:, bitrate:))` puts them on the ESP32's TWAI controller (125k to 1M; other boards are FIRMWARE_DRIVER_UNSUPPORTED). Until torque is on the drives are only asked where they are, so the body knows each joint before it moves; outputs off idles an ODrive, takes a CubeMars out of motor mode and shuts a CiA 402 drive down. The frames are generated as a header checked byte for byte against a Python reference.

**Implementation (drones end to end: `std.aerial` motors and controllers, `fw.flight`).** `air.motor(kv:, resistance:, no_load:, max_current:)` and `air.esc(max_current:)` are a brushless motor and its ESC. `air.power_check(craft, motor:, esc:, voltage:)` solves the motor's balance V = I R + omega / kv, I = Q kv + I0 against the propeller's torque Q = Cp rho n^2 D^5 / 2 pi at full throttle and at hover: the propeller's speed (a fail past its rated speed), thrust-to-weight, current against the motor's and the ESC's ratings, and the hover throttle. A Multirotor's `hover_share` is each rotor's share of full thrust in a hover. `air.fly_with(craft, controller:, climb:, duration:, disturb:)` flies a @control module's tick in the 6-DOF simulation at the controller's rate (the evaluator computes each tick, as `control.run` does): Input fields roll, pitch, yaw, their rates, altitude, climb_rate, the targets, throttle (a simulated pilot holding the target altitude) and age are filled from the simulated craft; Step.command is a record of one Scalar per rotor, its share of full thrust. `fw.flight(name:, board:, controller:, radio:, sticks: [fw.stick(field, channel:)], arm:, escs:, imu: fw.mpu6050(sda:, scl:), disconnect:)` generates the flight board's firmware for an ESP32: an MPU-6050 read over I2C (gyro bias measured at power-on), a complementary filter for roll and pitch, the controller ticked at its rate, and the ESCs driven at 400 Hz (1000 to 2000 us, the pulse the square root of the thrust share). The radio is a `tp.glove(...)` of stick channels, its transmitter built with `fw.glove`. Safety is generated: the motors arm only when the arm switch turns on with the throttle low, the radio live and the IMU working, and disarm on the switch, a radio silent for `disconnect`, or a tilt past 60 deg; disarmed ESCs get the minimum pulse, as they do for three seconds at power-on. The filter, pulse and arming rule are generated as a header with no Arduino calls and checked against a Python twin. Input fields the board cannot supply (altitude: it has no altimeter) are FIRMWARE_CONTROLLER_SHAPE. The C++ runtime's fault handler is now declared at file scope, so firmware whose controller can fault (any division) links.

**Implementation (Cartesian gantries, `std.gantry`, in `@mechanics`).** `gan.belt_axis(travel:, pulley_teeth:, pitch:, moving_mass:, motor:, tension:, stiffness:, steps_per_rev:, microsteps:, vertical:)` and `gan.screw_axis(travel:, lead:, diameter:, root:, length:, supports:, efficiency:, rating:, ...)` are linear axes; members `resolution`, `travel_per_rev`, `max_speed`, `thrust`, and `critical_speed` and `buckling` (screws) or `natural_frequency` (belts, from the belt's stiffness per unit strain, at mid travel). `gan.axis_check(axis, speed:, accel:, force:, hours:)` checks the motor's steady torque against its continuous rating and its accelerating torque, with the moving mass's inertia reflected through the drive (and the screw's own), against its peak; its speed; for a screw, the critical speed (lambda d_root / L^2 x 10^7 rpm x 0.8, lambda by end support), d n at most 70,000, buckling (eta d_root^4 / L^2 x 10^4 N x 0.5) and rated life ((C_a / 1.2 F)^3 x 10^6 revolutions); for a belt, the allowable tension. A belt's tension and stiffness, and a screw's rating, come from datasheets: without them those parts are unknown, not passed. A vertical axis lifts its moving mass. `gan.beam(length:, width:, height:, wall:, material:)` is a rectangular tube; `gan.beam_check(beam, load:, max_deflection:)` adds a mid-span load's sag to its own weight's (simply supported, bending only). A domain error raised while reading a member (GANTRY_UNKNOWN, for a value an axis has no data for) is reported at the member.

**Implementation (steered and skid-steered ground robots, `std.ground`, in `@mechanics`).** `gnd.ackermann(wheelbase:, track:, wheel:, mass:, cg_height:, max_steer:, drive:, motor:, ...)` is a car-like robot; `.min_radius` is the rear axle centre's tightest turn. `gnd.steer_angles(car, radius:)` gives the ideal inner and outer angles (cot outer - cot inner = track / wheelbase; GROUND_TOO_TIGHT beyond full lock). `gnd.ackermann_check(car, arm:, angle:, max_error:)` solves a trapezoid steering linkage exactly at every inner angle to full lock, reports the worst error in the outer wheel's angle, and searches 0 to 45 deg for the arm angle with the least error (GROUND_LINKAGE_LOCKS where the tie rod cannot reach). `gnd.corner_check(car, speed:, radius:)` and `gnd.max_corner_speed` limit cornering by sliding (mu g) or tipping (g track / 2 cg_height), steady state and rigid. `gnd.skid_steer(...)` and `gnd.tracked(...)` turn against a scrub moment (mu_lat W wheelbase / 2 for four wheels, mu_lat W L / 4 for tracks); `gnd.turn_check(robot, radius:)` gives each side's force and checks traction and motor torque, warning when L / B exceeds 1.5. `gnd.straight_check(robot, accel:, speed:, grade:)` checks traction on the driven wheels, motor torque and top speed. `gnd.terrain(tracked, soil:)` applies Bekker's pressure-sinkage law and Mohr-Coulomb shear with Wong's values for dry sand, sandy loam, clayey soil and snow: sinkage, compaction resistance, soil thrust, drawbar pull and the steepest grade (the soil carrying W cos(grade) on a slope), capped at the soil's friction angle, beyond which a loose slope does not stand; `gnd.terrain_check(tracked, soil:, grade:)` judges a slope.

**Implementation (industrial arms, `std.arm`, in `@mechanics`).** `arm.harmonic`, `arm.cycloidal` and `arm.planetary(ratio:, rated:, peak:, efficiency:, stiffness:, backlash:)` are gearboxes; each is a transmission, so `mech.revolute(transmission:)` and `mech.torque_check` use its ratio and efficiency. Values not given take typical catalogue values, and the gearbox's report says which. `arm.gearbox_check(robot, q, payload:, duty:)` compares each joint's static output torque with its rated (continuous) or peak torque (unknown when no joint has a gearbox). `arm.deflection(robot, q, payload:)` gives the tool's movement from gearbox stiffness (torque / stiffness at each joint, through the Jacobian) and its worst-case play in backlash; links are rigid. `arm.ik(robot, target:, orientation:, seed:)` solves position (and orientation) by Levenberg-Marquardt from several starts; on an arm with spare joints it then moves, in the Jacobian's null space, away from the nearest joint limit while the task still holds, and reports `limit_margin` and `manipulability`. `arm.self_motion(robot, q, step:, max_steps:)` walks that null space both ways with the tool held (each step re-solved), reporting each joint's swing and the tool's largest drift; an arm with no spare joint is ARM_NOT_REDUNDANT. `arm.clearance(tree, q, a:, b:)` is the smallest gap between two branches' links as capsules (joint `radius:`), and `arm.clearance_check(tree, poses:, a:, b:, min:)` checks it at each pose of a move and between poses, along straight joint-space moves sampled every 1 deg or less. Units `arcmin` and `arcsec` are angles. A gearbox may give `life:` and `rated_speed:` (its rated life at the rated torque and speed; typical values otherwise: strain-wave 7,000 h at 2,000 rpm input, cycloidal 6,000 h at 15 rpm output, planetary 20,000 h at 3,000 rpm input). `arm.move_loads(robot, poses:, time:, payload:, rate:)` moves through the poses in equal legs, each a quintic that starts and ends at rest, and computes every joint's torque by recursive Newton-Euler at each sample (the arm's inertia, gravity and the payload; no friction): members `peak`, `rms`, `cube_mean` (revolution-weighted, as gearbox catalogues rate life) and `max_speed`. `arm.drive_check(loads, hours:)` checks, joint by joint, the gearbox's peak rating, its life L = L_rated (T_rated / T_avg)^3 (n_rated / n_avg) against the hours asked for, and the motor's RMS torque against its continuous rating (heating), its peak torque and its speed.

**Implementation (balancing robots, `std.balance`, in `@mechanics`).** `bal.wheeled(body:, height:, wheel:, wheels:, body_inertia:, wheel_inertia:, max_torque:)` is a two-wheeled inverted pendulum (state: wheel travel, its speed, tilt from upright and its rate; input: the total wheel torque), and `.tip_time` is the time constant of its fall. `bal.lqr(model, rate:, position:, speed:, tilt:, tilt_rate:, torque:)` designs a discrete LQR at the control rate (zero-order hold, the Riccati equation iterated to its fixed point; no dependency): each argument is how far that state may stray (Bryson's rule), so the weights carry units. A rate below ten times the fall's rate is BALANCE_UNSTABLE: a slower design balances only a perfect model. The gain's members (`position`, `speed`, `tilt`, `tilt_rate`) are numbers with units, and torque = -(k.position x + k.speed v + k.tilt tilt + k.tilt_rate rate). `bal.simulate(k, tilt:, duration:)` integrates the nonlinear equations (no slip, friction or motor dynamics), holding each torque for a tick and clipping it at max_torque; `bal.check` passes when the robot is back within 1 deg and still. A constant computed on the host from a number (a gain, a member of a design) may be used in device code: `daponte build` and `daponte compile` lower it as its value, so `const kt = m.k.tilt;` in a @control module compiles to the gain itself.

**Implementation (inverse kinematics on the robot, `std.ik`, in `@mechanics`).** `ik.solver(robot, branch:, iterations: 30, tolerance: 0.5 mm, damping: 10 mm)` fixes a position solver for a chain, or for one branch of a tree mounted on the base: damped least squares, at most `iterations` steps (each joint moving at most 0.5 rad a step, clamped to its limits), stopping within `tolerance`. Its cost is fixed, so it fits a control tick. `ik.solve(solver, target:, seed:)` runs it on the host, step for step as the generated C++ does (tests compare the two), and reports `q`, `reached`, `error`, `iterations` and the `point` reached. `ik.check(solver, samples: 500, spread: 20 deg)` samples joint space, starts each solve up to `spread` from the answer (as a robot tracking a moving target starts from its last), and passes when every target is reached; it also reports how many are reached from the joints' midpoints. Whether a target is reached depends on the seed: this is a measured property, not a promise. `fw.body(..., ik: [solver, ...])` generates the solvers into the body's firmware: the brain's client gains `reach({chain: (x, y, z)})` (link mode 3, metres in the base frame), and the board solves every chain from the joints' current targets, refusing the whole command (the `rejected` response) when any point is out of reach. Revolute joints, position only (IK_INVALID otherwise).

**Implementation (planar linkages, `std.linkage`, in `@mechanics`).** `lk.fourbar(ground:, input:, coupler:, output:, point:)` is a four-bar with its input pivot at the origin and output pivot at (ground, 0); `.kind` is its Grashof type (crank-rocker, double-crank, double-rocker, rocker-crank, change-point or triple-rocker) and `.full_rotation` says whether the input can turn fully. `lk.fourbar_at(fb, input:, branch: "open" | "crossed")` closes the loop at an input angle (output, coupler and transmission angles, the coupler point, d(output)/d(input)); an angle where it cannot close is `LINKAGE_CANNOT_ASSEMBLE`. `lk.fourbar_sweep` samples a range (output swing, worst transmission angle, the coupler curve) and `lk.transmission_check(sweep, min: 40 deg)` judges it. `lk.fourbar_torque(fb, input:, load:)` is the input torque for an output load by virtual work (rigid, frictionless). `lk.slider_crank(crank:, rod:, offset:)` with `lk.slider_at` (position, travel per radian, transmission angle) and `lk.slider_torque(sc, crank:, force:)` covers presses, pumps and pistons.

**Implementation (legs carrying the body, `std.kinematics`).** `kin.stance_torques(tree, q, stance: [...], dynamic: 1.3)` gives each movable joint's torque with the listed feet carrying the robot: the weight is shared among the stance feet by force and moment balance (the least-squares share, since more than three feet are statically indeterminate), scaled by `dynamic` for stepping, and each foot's reaction is carried through its leg, with the links' own weight added. `kin.stance_check(..., duty: "continuous" | "peak")` compares them with each joint's motor through its transmission and names the tightest joint. Fewer than three feet, feet in a line, or a centre of mass outside them is `KIN_STANCE_INVALID`. `kin.joint_keepout(tree, joint:, other:, rule: [[bound, limit], ...], q: | gait:, when: "below" | "above", keep: "at_least" | "at_most")` checks a coupled limit between two joints of every leg that has both (a tibia that must stay open while the femur is low, so it clears the body), at one pose or at every sample of a gait; the strictest applicable row decides.

**Implementation (imported geometry).** `cad.import_step("link.step")` reads a solid from a STEP file next to the source (or under the package's declared asset roots; `ASSET_NOT_FOUND`, `ASSET_OUTSIDE_ROOTS`, and `CAD_IMPORT_FAILED` for a file that holds no readable solid). It has no named features: `cad.bore(part, near: [x, y, z], name: "elbow")` names the cylindrical hole whose axis passes nearest the point (a surface with material on its axis is a boss, not a hole), recording the point on the axis, the diameter and the axis direction. No hole near the point is `FEATURE_INVALID`, listing the holes there are. The file's content is an input of every declaration that imports it, so editing it in another tool rebuilds them.

**Implementation (parts from functions).** A function declared `-> Part` gives its callers the part its body makes, features and material included, as if the body were written out at the call. So a helper `fn link(pitch: Length) -> Part` that cuts `near_bore` and `far_bore` gives every link it makes those features, and `mech.link_from(...)` and `asm.place(at:)` can name them. A feature the body does not make is still `FEATURE_REFERENCE_INVALID`. Features of a `Part` parameter are not known inside the function.

### 7.3 Persistent feature references

Downstream modules should reference `forearm.features.bearing_axis`, not face number 17. Operations must preserve explicit feature lineage where possible. If an edit removes a feature, splits it into multiple candidates, or changes its meaning ambiguously, invalidate the reference and diagnose it. Never silently pick a nearby face as a replacement.

Geometry-kernel topological naming aids may support the implementation, but the public contract remains semantic and explicit. A dedicated edit-sequence test suite is required.

**Implementation.** Every named feature records the volume its operation cut (a bore's cylinder, a pocket's or slot's prism), which moves with the part. After each operation that changes geometry (`cut`, `union`, `hole`, `pocket`, `slot`, `fillet`, `chamfer`, `fillet_edges`), each existing feature is re-found as the part's faces lying on that recorded surface. If none remain, the operation fails with `FEATURE_REMOVED`; if they now form more separate pieces than before, it fails with `FEATURE_SPLIT`. Both errors point at the edit, and no other face is ever substituted. A feature that is only partly cut (a slot nicking a bore wall) or has its edges rounded keeps its meaning. Deleting or renaming a feature in the source is caught before evaluation (`FEATURE_REFERENCE_INVALID`, listing the features that exist). The edit-sequence suite is `tests/test_feature_lineage.py`.

### 7.4 Model views

Maintain distinct views of one component: authored design geometry, machining geometry, rendering geometry, collision approximation, dynamic model, and measured/as-built model. Each view records its derivation and approximation limits.

A simplified collision mesh cannot silently replace design geometry used for manufacturing or mass calculations. A measured bore offset produces a measured model revision; it must not overwrite the designer's nominal CAD without an explicit edit.

**Implementation.** Views are their own types (`CollisionView`, `MeasuredView`). Anything that needs the design part (mass, volume, machining, further CAD operations) rejects them with `TYPE_MISMATCH`, which says which view was passed and cites this section. `cad.collision(part, method: "mesh", tolerance: 0.5 mm)` tessellates a copy of the part with at most that chordal deviation (`.error_bound` is `some(0.5 mm)`); `method: "box"` gives the containing axis-aligned box, whose `.error_bound` is `none` because it has no distance bound. Every view records `.source_revision`, the content revision of the design part it came from (a geometry hash, not an identity, per 7.2), its own `.revision`, and `.approximation` in words; `daponte build` writes a collision view as STL plus `<name>.view.json` with the same record (P06). `cad.as_built(part, feature: part.features.bore, x:, y:, diameter: ..., source: "CMM report 7")` gives a measured view: the named feature's dimensions are replaced by the measured ones (usually `measured(...)` values with their own provenance and tolerance), and the nominal part is unchanged. Measured views chain, so later measurements add to earlier ones and the sources accumulate. A different measurement is a different revision (P08). Rendering geometry and machining geometry views are not separate yet; rendering uses the STL export, and machining uses the design part.

### 7.5 Provenance

Parameter provenance should distinguish authored values, catalog values, measurements, fitted values, and inferred values. A record includes source, units, applicable conditions, timestamp where relevant, calibration/model revision, and uncertainty where available.

Every result must state which assumptions it used. A simulation result with ideal transmissions must not be presented as a validated prediction including backlash and friction.

### 7.6 Revision and dependency rules

A model revision is derived from canonical semantic inputs, dependency content identities, and relevant configuration. Artifact cache keys additionally include compiler, backend, solver, numeric profile, and approximation settings. Do not assume a language version alone identifies all numerical behavior.

Track dependencies at the entity/property level where practical. Changing density should invalidate mass/inertia and dependent dynamics, while an unrelated visualization color need not invalidate a toolpath. Any optimization of invalidation rules must be backed by tests against a complete rebuild.

Mutable installed-hardware state is separate from an immutable model revision. A deployment must name both the intended model and the actual configured devices/calibration set.

### 7.7 Provenance in the type system

Section 7.5's provenance categories become type wrappers that the checker tracks:

| Wrapper | Meaning |
|---|---|
| `Authored<T>` | A design intent chosen by the author, such as a nominal link length |
| `Synthetic<T>` | A placeholder standing in for unknown real data (Section 2.1) |
| `Catalog<T>` | A manufacturer or datasheet value, with its stated operating conditions |
| `Measured<T>` | Obtained from a recorded measurement on a physical object |
| `Fitted<T, from: source>` | Estimated by a calibration or tuning job; `source` is `sim`, `bench` or `hardware` |
| `Inferred<T>` | Derived by a rule or default that the author did not state directly |

```dp
const servo_stall: Catalog<Torque> = catalog(1.2 [N*m], source: "servo datasheet rev C", at: 7.4 V);
const forearm_mass: Measured<Mass> = measured(84 g, record: records.scale_2026_11_20);
const kp: Fitted<Scalar, from: sim> = tuning.result.kp;
```

An unwrapped literal in source is `Authored`. A constructor such as `catalog(…)` or `measured(…)` requires the source information listed in Section 7.5; it does not certify that information.

**Propagation.** A derived value carries the set of provenance kinds of everything it depends on, so the torque required at the shoulder computed from a `Synthetic` mass is tagged `{Authored, Synthetic}`. This is a dependency taint, not a quality score. The checker MUST NOT rank provenance kinds or merge them into one confidence number.

**Policies.** Projects and targets declare provenance policies, and the checker enforces them before a target is built or deployed:

```dp
@device module deployment {
    import std.deploy as deploy;
    export const policy = deploy.provenance_policy(
        forbid: [Synthetic],
        rules: [
            deploy.require(
                values: behavior.gains,
                allowed: [Fitted(from: bench), Fitted(from: hardware), Authored]
            )
        ]
    );
}
```

A violation produces `PROVENANCE_POLICY_VIOLATION`, naming the offending value and the dependency chain that carried the forbidden provenance. Typical policies forbid `Synthetic` values in a hardware deployment, and require controller gains used on hardware to be fitted on the bench or hardware rather than in simulation alone. An explicit, scoped waiver is allowed; it is recorded in the deployment bundle and remains visible in reports.

**Implementation.** In the reference implementation, sources are marked where a number is written: `synthetic(x)`, `catalog(x, source: "...")` and `measured(x, source: "...")`. The source text is required (`PROVENANCE_SOURCE_MISSING`), and unmarked literals are authored. The value and its type pass through unchanged. Provenance is tracked statically through the dependency graph, so it covers every kind of value, including parts, robots and CNC jobs. `daponte eval` prints a `data:` line naming the sources behind each result. `daponte build --release` refuses, with `PROVENANCE_POLICY_VIOLATION` and the dependency chain, to write any artifact that depends on synthetic data.

- **More sources.**
  - `fitted(x, from: "sim" | "bench" | "hardware", source: "…")` marks a fitted value.
  - `inferred(x, rule: "…")` marks a value derived by an unstated rule.
  - `catalog(…, at: 7.4 V)` records stated operating conditions.
  - Summaries list each kind side by side, for example `synthetic: a · measured: scale · fitted (sim): sim run`; kinds are never ranked.
- **Wrapper types.** On module constants, `const s: Catalog<Torque> = …` (and `Synthetic`, `Measured`, `Fitted<T, from: bench>`, `Inferred`, `Authored`) checks the value as the inner type. After checking, it verifies that the value rests on that kind of data; `Authored` means no marked sources at all. A mismatch is `PROVENANCE_MISMATCH`, naming what the value actually rests on. Elsewhere, write the plain type.
- **`unwrap_provenance(x, reason: "…")`** checks `x` under its own dependency owner, so its sources stop at this point, and records an `inferred: unwrapped: …` source instead.
- **Policies.** Policies live in `daponte.toml` as `[provenance.<name>]`:
  - `forbid = ["synthetic", "fitted:sim", …]` applies to built artifacts.
  - `[[…require]]` takes `values` (names as `daponte eval` prints them) and `allowed` kinds. Without `"authored"` in the list, a purely authored value fails.
  - `[[…waiver]]` needs `value`, `allow` and a required `reason`, with an optional `expires`. A waiver is scoped to one declaration, which is the declaring constant or the artifact. An expired waiver no longer applies, and the violation says so.
  - `--release` uses `[provenance.release]`, defaulting to forbidding synthetic data. `--policy NAME` uses any other policy.
  - A malformed policy is `PROVENANCE_POLICY_INVALID`.
  - Waivers that were used are printed and written to `build/provenance.json` with the artifacts.
  - Per-target policies attach to targets when `[targets]` arrives (roadmap item 23).

Wrapping preserves the underlying type's units, kind and frame. Arithmetic is defined on the underlying values; wrappers only add tracking. Removing a wrapper requires `unwrap_provenance(x, reason: "…")`, which is recorded as an `Inferred` step.

## 8. Compiler architecture and intermediate representations

### 8.1 Pipeline

```mermaid
flowchart TD
    A[Package manifests and source] --> B[Parse modules and resolve names]
    B --> C[Check types, units, frames, stages and capabilities]
    C --> D[Elaborate shared robot and task model]
    D --> E[Geometry and manufacturing IR]
    D --> F[Kinematics and dynamics IR]
    D --> G[Controller and task IR]
    E --> H[CAD, mesh and machine backends]
    F --> I[Analysis and simulation backends]
    G --> I
    G --> J[Supported device runtime]
    H --> K[Versioned artifacts and diagnostics]
    I --> K
    J --> K
```

### 8.2 Required layers

1. Source layer: spans, comments/docs, module declarations, manifests, imports.
2. Typed language IR: resolved symbols, quantity kinds, frames, stage/effect information and explicit control flow.
3. Shared physical IR: parts, instances, mechanical/electrical graphs, material profiles and identity/provenance.
4. Domain IRs: geometry operations, manufacturing operations, motion constraints, controller/task graphs, simulation scenes and analysis jobs.
5. Lowered target IR/artifacts: backend-supported representations and executable/program outputs.

One common model does not require one enormous flat data structure. Shared identities and typed references connect specialized representations.

### 8.3 Frontend requirements

The frontend must collect module/function signatures, resolve imports, detect dependency cycles, check bodies, and build a typed dependency graph before target execution. Diagnostics retain original source spans through imports and generated transformations.

Unknown domain annotations fail early with a suggested available domain or required extension. Unknown operations within a known domain fail with the operation's namespace and expected capability.

### 8.4 Elaboration requirements

Elaboration evaluates bounded pure host computations and constructs domain descriptions. Asset reads are explicit dependencies and contribute to cache keys. Host plugins, network access, or device operations must not be hidden in ordinary source-package imports.

Elaboration failure must leave previously successful artifacts intact. Resource limits and cancellation are part of the interface; a nonterminating generator should produce an actionable budget diagnostic.

### 8.5 Optimization contract

Each pass declares which properties it preserves, which metadata it changes, and which analyses it invalidates. Preserve source mapping and observable error behavior. Fast-math reassociation is opt-in under a separately documented numeric profile.

Examples: constant folding preserves dimensions and semantic kinds; mesh simplification records a geometric error bound or approximation status; motion resampling preserves only the constraints it actually checks; geometric simplification must preserve required feature identities or explicitly invalidate them.

### 8.6 IR schema evolution

Every serialized IR has a schema version and feature requirements. Backends reject incompatible versions or unsupported operations. Migrations are explicit and tested. A consumer must not treat missing required fields as physically meaningful defaults.

MLIR provides an existing framework for extensible operations, types and staged lowering. It is a candidate implementation substrate rather than a required dependency of the first frontend. A typed reference IR can precede that decision. [MLIR language reference](https://mlir.llvm.org/docs/LangRef/)

### 8.7 Repository boundaries for the implementing team

Suggested ownership boundaries are frontend, semantic types, package resolver, shared model, domain libraries, backend adapters, runtime, diagnostics/editor integration, and conformance tests. This is a suggested future layout; no corresponding implementation is delivered by this document.

```text
language/       grammar, parser, source model, resolution
semantics/      types, units, frames, stages, capabilities
packages/       manifests, dependency resolution, locks
model/          physical entities, identity, provenance
ir/             language/shared/domain schemas and passes
domains/        standard domain operations and libraries
backends/       CAD, simulation, manufacturing, runtime adapters
runtime/        scheduling, device bindings, logging, faults
tooling/        CLI, formatting, editor, visualization
conformance/    reference fixtures and backend contract tests
examples/       reference arm, glove and manufacturing projects
```

## 9. Domain contracts

### 9.1 Contract required for every operation

An operation descriptor MUST define its qualified name; argument/result types; units and semantic kinds; applicable coordinate frames and object revisions; execution stage; effects/capabilities; preconditions; supported failures; approximation status; determinism expectations; and backend requirements.

Operations that create jobs return `Job<T>`. Their output references have type `ArtifactRef<T>` and identify a dependency, not an already computed value. A downstream job can consume such a reference; ordinary pure arithmetic cannot. Evaluation resolves the dependency graph, and a failed prerequisite blocks dependents with an explicit diagnostic.

Synchronous pure computations return ordinary values or `Result<T,E>`. Expensive or externally scheduled work should use a job. The implementation must not inconsistently switch an operation between these forms without changing its API contract.

### 9.2 CAD, material, assembly, mechanics (`@cad`, `@mechanics`)

CAD operations accept typed dimensions, explicit local frames, and declared construction tolerances. Returned parts contain valid or explicitly invalid boundary representations, named feature lineage, and material assignments. A numerical B-rep is not infinitely precise; its tolerance is part of the model.

Material properties carry units and applicability. A density may be a constant for an initial homogeneous part; temperature-dependent, anisotropic, or spatially varying properties require a supported model. Missing data must not silently become a typical material value.

Assembly operations create separate instances and placements. Assembly graph connections must not silently create mechanical joints. Mechanics explicitly supplies fixed/revolute/prismatic relationships and their reference configurations. Initial support is a rigid tree; later closed chains require a constraint representation and a supporting solver.

Mass properties must distinguish a body's center of mass, the coordinate frame in which inertia is expressed, and the point about which it is computed. For uniform density, mass is density times volume. For assemblies, rotate each component inertia into the chosen frame and apply the parallel-axis theorem:

```text
I_about_O = R * I_about_COM * transpose(R)
            + mass * (dot(d, d) * identity3 - outer(d, d))
```

Here `d` is the center-of-mass displacement from O expressed in the output frame. Imported or computed inertia must satisfy physical consistency checks appropriate to the model, including symmetry and admissible principal moments. Do not repair invalid values silently.

**Implementation (M2 slice).** `std.cad` is available only inside `@cad` modules and is backed by CadQuery/Open CASCADE. Operations: `box(size: [x, y, z])`, `cylinder(radius:, height:)`, `translate(part, x:, y:, z:)`, `union(a, b)`, `cut(a, b)`, `fillet_edges(part, radius:)` (vertical edges), `hole(part, x:, y:, diameter:, name: "…")`, `volume(part)` and `mass(part, density:)`. Feature names must be text literals, so the checker tracks each part's feature set through every operation. A reference to a missing feature is `FEATURE_REFERENCE_INVALID` before anything is built, and a reused name is `FEATURE_DUPLICATE`. Geometry is built from nominal values, while feature dimensions keep their tolerances for downstream checks. A hole that does not cut the part (`FEATURE_INVALID`) and a kernel failure such as an impossible fillet (`CAD_OPERATION_FAILED`) are reported at the offending call. `daponte build` exports each public part of the entry file as STL and STEP into `<package>/build/`, writing each file to a temporary name first and then renaming it.

**Implementation (sketches and features).** Sketches are closed outlines on the XY plane: `cad.rect(width, height, x:, y:)`, `cad.circle(radius, x:, y:)` and `cad.polygon([[x, y], ...])` (it closes itself; repeated or collinear points are `CAD_INVALID`). `cad.extrude(sketch, height)` makes a part; `cad.revolve(sketch, angle: 360 deg)` spins it around the Z axis, with sketch x as the radius and y as the height, and rejects a profile that crosses the axis. Named cut features go down from the part's top face: `cad.pocket(part, sketch, name:, depth:)` and `cad.slot(part, x:, y:, length:, width:, name:, depth:, angle:)`; without `depth` they cut through. The checker tracks each feature's kind, so `p.features.tray.depth` is a Length and `slot.diameter` is `MEMBER_UNDEFINED` before anything runs; bores have x, y, diameter, while pockets and slots have x, y, width, length, depth, all keeping their tolerances. `cad.fillet(part, edges:, radius:)` and `cad.chamfer(part, edges:, size:)` take their edges by name: a feature of that part (`edges: p.features.bore`, the edges lying on that feature's cut surface, which follow the feature through later moves) or `"top"`, `"bottom"`, `"vertical"`, `"all"`. Anything else is `EDGE_SELECTION_INVALID`, and a feature of another part is `FEATURE_REFERENCE_INVALID`. `cnc.drill` and `cnc.helical_bore` accept only bores. Feature lineage across source edits (renames, splits) is item 36.

**Implementation (`std.material`).** `mat.named("6061-t6")` takes a material from a small built-in table (PLA, PETG, ABS, PA12, POM, HDPE, 6061-T6, 7075-T6, 1018, 304, C360) of *typical* values: density with a band, Young's modulus (`mat.stiffness`) and yield strength (`mat.strength`). Using one records catalog provenance "Da Ponte material table (typical)" on the constant, so every mass or part built from it says it rests on handbook figures. Plastic strengths are bulk figures, not printed-part strengths. `mat.material(name:, density:, stiffness:, strength:, colour:, finish:)` describes anything else, and its values may be `measured(...)`; `colour` (`"#RRGGBB"`) and `finish` (`gloss`, `satin`, `matte`, `metal`, `brushed`, `anodised`, a tinted metal, `cast`, with a casting's grain, or `painted`, metallic paint: a fine flake under a glossy clear coat) are how `daponte view` draws it. `mat.assign(part, material)` gives a part its material, which survives later edits (a union keeps it only when both parts share one). `mat.mass(part)` is volume × density with the density band carried through; a part with no material is `MATERIAL_MISSING` before evaluation. Unknown names are `MATERIAL_UNKNOWN` with the closest match, and asking for a property the material lacks is `MATERIAL_PROPERTY_MISSING`.

**Implementation (mass properties).** `mat.properties(part)` integrates the part's volume in the geometry kernel and multiplies by its material's density, giving `.mass`, `.com` ([x, y, z] in the part's coordinates) and `.inertia`, the tensor about the centre of mass with products of inertia as −∫xy dm (`.ixx` … `.iyz`). The density band and provenance carry into every entry. `mat.inertia_at(props, point: [...])` applies the parallel-axis theorem I_p = I_c + m(|d|²E − d dᵀ) (P03). `mat.inertia(ixx:, iyy:, izz:, ixy:, ixz:, iyz:)` and `mat.props(mass:, com:, inertia:)` accept supplied values and reject tensors no body can have: not positive definite, or principal moments breaking the triangle inequality (`INERTIA_INVALID`, P10). `mech.revolute(..., link: props)` takes a link's mass, centre of mass and inertia from them, with the part drawn in the link's frame, so changing a density updates gravity torques and the MuJoCo model (`fullinertia`) without touching the shape (P07). Giving `link:` together with `mass:`/`com:` is `ARGUMENT_CONFLICT`.

**Implementation (exports).** `daponte build --format stl,step,3mf` (or `formats = ["3mf"]` on a cad target) writes parts as STL, STEP or 3MF; any other format name is refused with the list of known ones. A 3MF file is in millimetres and carries metadata: Title (the constant's qualified name), Application (Da Ponte and its version), and a Description with the part's content revision, material and named features. The exporter's creation timestamp is removed and the zip entries get fixed dates, so the same source always builds a byte-identical file (spec 16.3). Assemblies build as STEP, with named instances, and STL; 3MF is for single parts.

### 9.3 Kinematics and motion (`@mechanics`, `@motion`)

Forward kinematics returns frame transforms for a particular robot revision and joint state. Inverse kinematics accepts a typed target constraint set, initial guess/seed, joint limits, solver settings, and task-space tolerances. It returns a solution plus residuals and status, or a failure.

The result must distinguish demonstrated infeasibility from failure to find a solution, singularity, timeout, numerical failure, and an unsupported constraint. A local solver failing to converge is not proof that no configuration exists.

A `Path` specifies geometric movement; a `Trajectory` adds time. A `MotionPlan` binds the trajectory to a robot, environment, constraints, solver and verification report. Distinguish joint-space interpolation from Cartesian interpolation. Do not imply that linear joint motion yields a straight tool path.

Trajectory checks include applicable position, velocity, acceleration, and optionally jerk limits. Dynamic feasibility requires the corresponding dynamics and actuator model; kinematic feasibility alone cannot establish it.

**Implementation (timing).** Every trajectory is a geometry q(s), s from 0 to 1, plus a timing. `motion.joint_path` and `motion.line` have linear timing: constant speed that starts and stops instantly. `motion.retime(path, max_speed:, max_accel:, max_jerk:)` gives the path minimum-jerk timing s(τ) = 10τ³ − 15τ⁴ + 6τ⁵, with zero speed and acceleration at both ends, and the shortest duration at which every joint stays within the limits. Because the profile is fixed and only scaled in time, speed scales as 1/T, acceleration as 1/T² and jerk as 1/T³, so the duration is exact for this shape. The shape itself is not time-optimal. `motion.peak_speed` and `motion.peak_accel` report a path's peaks. For linear timing the acceleration is unbounded (`MOTION_UNBOUNDED`). `motion.dynamic_check(path, payload:, duty:, samples: 200)` runs inverse dynamics at evenly spaced times and compares each joint's peak torque with its motor × ratio × efficiency: pass, fail, or unknown. It is unknown for linear timing, for joints without motor models, and for sliding joints. Derivatives of Cartesian paths come from central differences at the waypoint spacing. Velocity and acceleration limits are the same for every revolute joint in this version.

**Implementation (planning).** `motion.plan(robot, start:, goal:, duration:, zones: [...], self_collision: true, seed: 1, budget: 3000)` searches joint space with RRT-Connect. Configurations are checked against the zones and against self-collision of the link capsules, and edges every 2°. A found path is shortened by seeded shortcutting and resampled evenly. The result is a `Result`. `ok(path)` is an ordinary trajectory (linear timing, ready for `retime` and `collision_check`). `err(reason)` either shows that the start or goal itself is in collision, naming what it hits, or says the search was inconclusive within the budget and seed, which is never a claim that no path exists (spec 9.3). The same seed gives the same plan. The planner covers revolute joints in this version.

Collision checking must identify its method: discrete samples, conservative bounds, or a supported continuous method. Sampled collision checks report their resolution and coverage. They must not claim an unconditional continuous collision-free guarantee.

**Implementation (M3 slice).** `std.mechanics` is available inside `@mechanics` modules. `revolute(name:, axis:, offset:, lower:, upper:, mass:, com:)` describes a joint: its offset is in the previous link's frame, its axis is `"x"`, `"y"` or `"z"` of that frame, and the point mass sits at `com` in the joint's own link frame. `chain(base: frame, joints: [...], tool:)` builds a fixed-base serial robot. The checker rejects duplicate joint names (`JOINT_DUPLICATE`), angle lists of the wrong length (`JOINT_COUNT_MISMATCH`) and targets outside the robot's base frame (`FRAME_MISMATCH`).

- `fk(robot, q)` gives the tool `Point<base>`. It uses quantity arithmetic, so tolerances on offsets and angles produce the tool-position stack-up.
- `gravity_torques(robot, q, payload:)` gives the static holding torque of each joint about its own axis.
- `ik(robot, target, seed:)` is a position-only damped-least-squares solver with deterministic restarts. If the target lies beyond the sum of all offsets, it reports `IK_UNREACHABLE` as a proven bound. Otherwise a failure to converge is `SOLVER_INCONCLUSIVE`, which does not claim the target is unreachable.
- `ik_found` is the Boolean form for checks, and `max_reach` returns that bound.
- Joint limits are enforced (`JOINT_LIMIT`).

Orientation targets are supported in two forms. The chain declares which axis of the last link the tool points along (`tool_axis: "x" | "y" | "z"`, default `"z"`). `ik(robot, target, axis: Direction<base>)` solves position plus tool axis (five constraints, matching a five-joint arm; spec 2.3). `aim(robot, at: Point<base>)` points the tool axis at a point and leaves position free, as for a pan-tilt camera. `tool_axis(robot, q)` returns the tool's direction. Convergence requires 0.1 mm in position and 0.05° in axis. Failures report both residuals and remain inconclusive rather than "unreachable". `ik(robot, target, orientation: Rotation)` solves position plus the last link's full orientation, so roll about the tool axis is controlled too; giving both `axis:` and `orientation:` is `MOTION_INVALID`. Orientation convergence is 0.05° on the true rotation angle. An arm with fewer than six joints usually cannot meet a full pose, and the result is then `SOLVER_INCONCLUSIVE`; no degree of freedom is invented (P09). Closed chains, prismatic joints and full dynamics are later work.

**Implementation (joint kinds).** Besides `mech.revolute`, a chain can hold `mech.prismatic(name, axis:, offset:, lower: 0 mm, upper: 200 mm, ...)`, which slides along its axis, and `mech.fixed(name, offset:, ...)`, a rigid segment that may carry mass but takes no value. Joint vectors hold the movable joints in order, and each member has its joint's type: `q.lift` is a Length and `q.turn` an Angle. A robot with only revolute joints still takes a plain list of angles. A robot with a sliding joint refuses lists and takes `mech.q(robot, turn: 90 deg, lift: 50 mm)`, which checks every joint by name and kind (`JOINT_COUNT_MISMATCH`, `TYPE_MISMATCH`, `MEMBER_UNDEFINED` with the closest name). FK, IK (results typed per joint), limits (reported in degrees or millimetres), collision bodies and MuJoCo export (`slide` joints; fixed segments have no joint) all handle the three kinds. For such robots `mech.gravity_torques` returns named efforts: a torque for each revolute joint and a force along each prismatic one. `motion.joint_path` takes `max_linear_speed:` for sliding joints.

**Implementation (Cartesian paths).** `motion.line(robot, start: q, to: point, duration:, spacing: 2 mm, max_speed:, keep_axis: false)` moves the tool along the straight line from FK(start) to the point. IK runs at points `spacing` apart, each seeded with the previous solution, and the trajectory interpolates joint values between those points. If the joints jump more than 20° between neighbouring points, IK has switched arm configuration and the line is refused (`PATH_DISCONTINUOUS`). An IK failure on the way is reported with how far along the line it happened, as inconclusive rather than proof (spec 9.3). `keep_axis: true` also holds the tool axis it starts with. `motion.straightness(path)` measures any path's largest sampled distance from the straight segment between its ends: a line stays within the chord error of its spacing, while `motion.joint_path` between the same ends can bow away by millimetres. Lines are ordinary trajectories, so `tool_at`, `clear_of` and `verify` apply unchanged.

### 9.4 Dynamics (`@mechanics` with `std.dynamics`)

The rigid-body model uses declared joint coordinates, inertias, gravity, external forces, transmissions and loss models. One documented convention is:

```text
M(q) * qddot + c(q, qdot) + gravity_effort(q) + loss_effort(q, qdot)
    = actuator_effort + transpose(J(q)) * external_wrench
```

`gravity_effort` is the generalized effort required to balance gravity under the chosen equation convention. The external wrench is exerted on the robot, expressed at the Jacobian's frame/reference point. Mixed revolute/prismatic coordinates require per-coordinate units and kind-aware interfaces.

**Implementation (kinematic trees, `std.kinematics`).** `kin.tree(base:, branches: [kin.branch(name, joints:, tool:, parent:, mount:, rotate:)])` describes a robot that branches: legs on a body, arms on a torso, fingers on a palm. Each branch is a serial chain of `mech.revolute`/`mech.fixed` joints, mounted on the base (the default) or on an earlier branch's tool frame, at `mount` and turned by `rotate`. A branch mounted on a later or unknown branch, or a repeated name, is `KIN_TREE_INVALID`. A joint vector lists every movable joint, branch by branch, and the joints are named `<branch>.<joint>`. Operations:
- `kin.tips(tree, q)` and `kin.tip(tree, branch, q)` give tool points;
- `kin.ik(tree, branch, target, q)` moves only that branch and returns `ok(q)` or `err(why)`;
- `kin.gravity_torques(tree, q)` charges each joint with every link after it, including the links of branches mounted beyond it.

`daponte build` writes the tree as MJCF, with branches nested in their parents' tool frames. Tests check tips and torques against MuJoCo on that model, to 1e-9 m and 1e-6 N m. Prismatic joints in trees and URDF export of trees come with roadmap item 120.

**Balance and contact.** `kin.tree(..., body_mass:, body_com:)` gives the torso its own mass. `kin.com(tree, q)` is the whole robot's centre of mass. `kin.stability(tree, q, stance: [branches on the ground])` projects it onto the support polygon of those feet, assuming a level body and gravity along -z. Its `margin` is the distance to the polygon's edge (negative outside), `stable` needs three or more feet with the margin positive, and the report flags feet that are not on one level plane. `kin.settle(tree, q, duration:, kp:)` frees the body above a floor in MuJoCo, gives every end branch a small foot and holds `q` with position servos. It reports the tilt (`tipped` above 5 degrees, `fell` above 30), how far the body sank, and the normal force on each foot. Tests check these against each other and against physics: standing feet carry the whole weight within 2%, and a pose the static check calls unstable tips in simulation until its lifted feet catch it.

**Gaits.** `kin.gait(tree, stand:, phases: [[legs that swing together], ...], stride:, lift:, cycle:, heading:, samples: 48, min_margin: 5 mm)` describes periodic walking explicitly: the groups swing in turn, so a hexapod tripod is two groups of three, a trot two pairs and a wave gait one leg per group. With G groups the duty factor is 1 - 1/G. In stance each foot strokes backward by stride x (1 - 1/G) while the body advances `stride` per cycle; in swing it returns with a `lift` arc. Every sample solves each leg's IK and checks the joint limits and the static stability margin of the legs on the ground. The result reports `feasible`, `speed`, the smallest `margin` and each problem with its time, so an over-long stride is reported, never faked. Legs that are not end branches of the tree, a repeated leg, or fewer than two groups are `GAIT_INVALID`. `kin.walk(gait, cycles:, kp:)` runs a feasible gait in MuJoCo with the body free on a floor. It reports the distance covered along the heading against what the gait commands, the sideways drift and the largest tilt. In the tests a hexapod's tripod gait covers 100% of the commanded 120 mm in three cycles.

**Wheeled bases.** `kin.drive(kind: "differential" | "mecanum" | "omni4" | "omni3" | "swerve", wheel_radius:, track:, wheelbase:, mass:, motor:, ratio:, efficiency: 0.9, friction: 0.8, rolling: 0.015)` describes a drivetrain. The body frame has x forward and y left, and the wheel order is front-left, front-right, back-left, back-right. Kinematics:
- `kin.wheel_speeds(drive, vx:, vy:, wz:)` gives each wheel's speed. It returns `err` for a motion the drive cannot make (a differential drive asked to move sideways) or a wheel speed past the motor's limit through the gearing.
- `kin.steer` gives swerve module angles.
- `kin.body_velocity(drive, wheels:)` is the inverse, by least squares where there are more wheels than unknowns.

Checks:
- `kin.drive_check(drive, accel:, speed:, grade:)` passes or fails on traction (`friction` x weight per wheel), motor torque (continuous and peak, through ratio and efficiency) and top speed, and is unknown without a motor model.
- `kin.odometry(drive, distance:, counts_per_rev:, slip:)` bounds the dead-reckoning error by one encoder count plus the slip fraction.

`nav.base_from(drive, name:, footprint:, localization:)` makes the navigation base from a differential drivetrain, so routes use the speeds its motors actually give. Mecanum rollers are ideal 45-degree rollers, and the ground is flat.

**Grippers.** Fingers are branches of a tree. `kin.grip_force(tree, q, finger, toward: point)` is the largest force the fingertip can press toward a point. Each of the finger's joints limits it through tau = J^T F, with the joint's continuous motor torque and a finite-difference Jacobian, and the weakest joint sets it. `kin.grip_check(tree, q, fingers:, mass:, friction:, accel:, safety: 2)` aims every finger at the centre of the fingertips and compares the friction they can hold with safety x mass x (g + accel). Two opposed fingers hold friction x 2 x the weaker squeeze; more fingers hold friction x the sum. It passes or fails, names the limiting joint of each finger, fails when no two fingers push against each other, and is unknown when a finger joint has no motor model. Fewer than two fingers, or one that cannot press toward the object, is `GRIP_INVALID`. Fingertips are rigid and friction is Coulomb, and the check says so; compliant pads and grasp quality metrics are later work.

**Whole robots (`std.system`).** Any module may import `std.system`, because a robot spans domains. `sys.robot(name:, mechanics: robot or tree, devices:, controllers: [control.controller()], sensors: [sensor.define()], power: elec.budget(...), mass_budget:, payload:)` joins them and runs cross-domain checks, each stating what it compared:
- the devices are bound to the same robot the mechanics describe;
- every sensor's worst sample age (period plus latency) is within each controller's `max_input_age`, otherwise its `on_stale` would run constantly;
- a controller faster than its slowest actuator gets a note;
- the robot plus payload fits the mass budget;
- the power budget's peak current is within the supply's.

A missing piece makes its check unknown, never a pass. `sys.check(system)` is pass, fail or unknown, with the reasons. `device.system` now also binds branching robots, by joints named `<branch>.<joint>`.

**ROS 2.** `sys.ros2(mechanics:, package:, rate: 100 Hz)` builds an ament_cmake description package. `package` must follow ROS rules: lowercase letters, digits and underscores. It contains:
- a URDF of the serial robot or tree, with mounts as fixed joints carrying their rotation as roll-pitch-yaw, limits, effort and velocity from the motor model, and a `<ros2_control>` block using mock hardware (`mock_components/GenericSystem`) until a real driver plugin replaces it;
- an SRDF with one planning group per branch;
- `controllers.yaml` with a joint-state broadcaster and a joint-trajectory controller at `rate`;
- a launch file starting robot_state_publisher, ros2_control and both controllers.

ROS joint names are `<branch>_<joint>`, since ROS names avoid dots. The tests load the URDF with MuJoCo's URDF reader and match Da Ponte's kinematics to 1e-7 m for trees and serial arms. The package was not run under ROS itself, which is not installed here.

**Device code by the compiler written in Da Ponte** (item 178l). `daponte compile file.dp` writes the device header (and `daponte_runtime.hpp`, and `<name>.messages.json` when the device names any text) with the device back end written in Da Ponte (compiler/src/device.dp: the typed IR and its C++), the same files the Python back end writes, byte for byte. What it does not compile yet is refused by name and that source is compiled by the Python back end instead: a constant device code needs whose value only the host can work out (a design's gain: folded by the Python evaluator), a generic function, and a function that declares local functions. `--python` always uses the Python back end; `--check` and `--target java` use it too.

**Programs for the host computer** (item 178d). `daponte compile prog.dp --program [--out DIR]` builds a program (a file whose top module exports `fn main(args: Array<Text>) -> Int`) into a native executable, by the compiler written in Da Ponte (compiler/src: its checker and back end), which builds itself: the Python compiler builds it once, that build builds it again, and the second is kept in `$DAPONTE_HOME/native` under a hash of its sources (`--python` uses the Python back end instead; a construct the Da Ponte back end does not compile yet is refused by name, NOT_COMPILED): the host IR (the device IR plus text, lists that grow, maps, enums with data, nested patterns, recursion, call statements, `require` and `std.io`) written as one C++17 file and built with g++. It is the same program `daponte run` runs: text is UTF-32, so positions count characters; lists, maps and records are values; `xs = xs + [x]`, `s = s + t` and `m = put(m, ...)` grow in place; an enum with data is a tag and a shared, unchanging node; Int is 64-bit and overflow checked; numbers are written as Da Ponte writes them (`text(x)` to 6 significant digits, `text(x, exact: true)` as Python's repr); and a failure stops the program with the same code, `error[CODE]` and exit status 1. The command line and files are UTF-8 (on Windows the arguments are read as UTF-16 from the system). What cannot be compiled yet is named with its place: domain operations (CAD, mechanics, simulation), tolerance analysis, frames, generic functions and records, and `text()` of a quantity with units. The proof: test programs run both ways print the same, exit the same and fail with the same code (`tests/test_host_cpp.py`), and every constant of every example and standard-library module that compiles (229 of them) is worked out natively exactly as the Python evaluator works it out.

**Java.** `daponte compile FILE --target java [--package org.firstinspires.ftc.teamcode] [--check]` writes the same typed IR as one Java 8 class, the language level of the FTC SDK:
- records become static nested classes with final fields;
- enums become Java enums;
- constants become static finals and functions static methods;
- lists become arrays;
- `@control` modules get a `<module>_controller` class with `state` and `step(input)`.

Int is `long` with overflow checked. An overflow, a division by zero or an index out of range calls `DaPonte.fault(...)`, which records it in `DaPonte.lastFault` and continues with a safe value, because an exception would stop the robot's OpMode. `--check` compiles with `javac --release 8 -Werror`, runs a harness and compares every constant with the interpreter. A test drives the generated controller and matches the host run step for step. Generic code, Option/Result and `match` are not translated yet; declarations using them are listed at the end of the file.

**FTC (`std.ftc`).** Any module may import `std.ftc`. Catalog:
- `ftc.motor("gobilda_5203_312")` (the goBILDA Yellow Jacket ratios, REV HD Hex and Core Hex) is a `mech.motor` value: free speed and stall torque from the datasheet, and continuous torque taken as 30% of stall;
- `ftc.encoder(...)` gives counts per output revolution;
- `ftc.servo("rev_smart_servo")` is a PWM actuator for `device.bind`;
- `ftc.wheel("gobilda_mecanum_104")` is a wheel radius.

Datasheet values are recorded as `catalog` provenance, with a note to verify them against the current datasheet, and the 30% rule as `inferred`. An unknown part is `FTC_PART_UNKNOWN`, with a suggestion. `ftc.opmode(name:, drive:, motors: [in the drive's wheel order], reversed:)` builds into a TeleOp `.java` file for `org.firstinspires.ftc.teamcode`. Its wheel mixing is the drive's kinematics as a matrix, full stick is the drive's top speed, and powers scale down together so no wheel exceeds full power. The FTC SDK is not installed here, so the test compiles the OpMode against stand-ins for the SDK classes it uses, drives it with a fake gamepad, and matches each motor's power and direction to the kinematics.

**Reference robots.** `examples/spider.dp` describes a hexapod end to end:
- legs as a tree built from helper functions returning `Joint`, a type name added for exactly this (`Motor` and `Transmission` can be named the same way, so a helper can turn a catalog servo into `mech.motor(...)` and its belt into `mech.transmission(...)`);
- static balance, a tripod gait checked at every sample, and holding torques;
- 18 servo bindings with a fault policy;
- a system check that stays unknown until controllers and power are described;
- a ROS 2 package.

`examples/ftc_robot.dp` describes an FTC robot: a catalog-part mecanum chassis with drive and odometry checks, a two-joint arm whose torque check uses the catalog motors and a belt ratio, and a generated TeleOp. Tests walk the spider in MuJoCo, build both robots, and compile the TeleOp.

**Bipeds (dynamic balance).** `kin.zmp_walk(tree, stand:, feet: [left, right], steps:, step_length:, step_time:, lift:, foot: [length, width], double_support: 0.2, min_margin: 5 mm)` plans two-legged walking.
1. Footsteps alternate; the last one closes the stance.
2. A ZMP reference sits under the stance foot and moves to the next foot during double support, after the robot stands still for one preview horizon.
3. ZMP preview control on a linear inverted pendulum (after Kajita et al., 2003; centre of mass at constant height, massless legs) gives the centre of mass's path, looking 1.6 s ahead.
4. Each leg follows by IK with its foot held flat and level.

At every sample the ZMP of the planned motion must lie inside the support polygon (one foot rectangle, or both in double support) by `min_margin`, and every leg must reach within its limits. Otherwise the plan reports `feasible: false` with the times and reasons. `kin.walk(plan, kp:)` plays it in MuJoCo on box feet. In the tests a 1.3 kg biped with six-joint legs covers more than 80% of the planned 120 mm with less than 6 degrees of tilt. Helper functions may now return `Branch` (as well as `Joint`), and branch names may be computed. When names are known only at run time, the tree's structure is checked when it is built.

**Multirotors (`std.aerial`).** Any module may import `std.aerial`.
- `air.rotor(diameter:, ct:, cp:, max_speed:)` follows the propeller model T = Ct rho n^2 D^4, P = Cp rho n^3 D^5, with n in rev/s and sea-level air.
- `air.multirotor(name:, mass:, layout: "quad_x" | "quad_plus" | "hex" | "octo", arm:, rotor:, battery:, efficiency: 0.75, min_ratio: 2)` describes a craft.
- `air.check(craft)` passes or fails on thrust-to-weight against `min_ratio`, and on hover throttle (no more than 75% of rotor speed, leaving room to manoeuvre). It reports hover power at the battery and hover time from the battery's usable energy, assuming constant power, no sag and no reserve.
- `air.fly(craft, climb:, rate:, duration:)` simulates a climb-and-hold, starting with a small roll disturbance. The model is a 6-DOF rigid body with 20 ms rotor lag and a cascaded PD controller updated at the declared rate, which allocates collective and differential thrust to the rotors. It reports the height reached, overshoot, settling time, largest tilt and time at a rotor limit, or `CRASHED` with the time when the craft hits the ground or turns past 90 degrees.

Tests check hover against hand calculations, and show that the same craft that holds at 400 Hz crashes at 5 Hz. Still air, no ground effect. Fixed-wing drones come with the aircraft items (108-111).

**Underwater (`std.marine`).** `sea.vehicle(name:, hull: Part, mass:, com:, water: "fresh" | "salt", cd:)` measures the CAD hull's displaced volume and centroid, the centre of buoyancy, fully submerged. It reports net buoyancy (positive floats), and whether the centre of buoyancy sits above the centre of gravity (self-righting, with the restoring moment at 10 degrees) or not. `sea.thruster(at:, direction:, max:)` places a thruster. `sea.allocate(vehicle, thrusters, force:, moment:)` solves least-squares thrusts about the centre of gravity. It names the motions the thrusters cannot produce, fails when a thruster would exceed its maximum, and when the request is not exactly achievable it says what is left over. For example, horizontal thrusters above the centre of gravity also pitch the vehicle. `sea.drag(vehicle, speed)` is 1/2 rho Cd A v^2, with A the hull's silhouette along +x. `sea.top_speed(vehicle, thrusters)` is where the best surge force (sway, heave and yaw held at zero; roll and pitch left to the righting moment) equals the drag. Tests check all of these against hand calculations.

**Mobile manipulators and shared workspaces.** `kin.mobile(drive:, arm:, mount:, base_com_height:)` puts an arm on a drivetrain.
- `kin.tip_check(mobile, q, payload:, accel:)` combines the base, every arm link and the payload at the tool into one centre of mass. It compares it with the wheels' contact rectangle (a two-wheel base assumes casters), moving the effective pivot by h a / g for the base's acceleration in each direction, and passes or fails with the closest margin.
- `kin.place_base(mobile, target:)` finds the least straight drive toward a target after which the arm reaches it, and returns `ok(placement)` or `err(why)`.
- `motion.at(x:, y:, z:, yaw:)` places a robot on the floor. `motion.conflict(paths:, placements:, step:)` checks two or more robots' paths for contact between their link capsules over time. It reports the time and bodies of a collision, or `pass (bounded)` (the clearance exceeds how far the bodies can move between samples) or `pass (sampled)`, with the closest approach.

Tests check tip-over against a hand calculation, base placement against the arm's reach, and two facing arms.

**Piston engines (`std.engine`).** Any module may import `std.engine`.
- `eng.engine(name:, bore:, stroke:, rod:, reciprocating:, banks: [angles from vertical], spacing:, cylinders: [eng.cylinder(number, bank:, pin:, throw:)], firing_order:)` describes the crank train.
- `eng.balance(engine, rpm:)` sums the reciprocating inertia forces and couples over a revolution, using the exact crank-slider acceleration. It reports the first- and second-order harmonics as balanced, rotating (counterweights or the crank can cancel it) or free (balance shafts are needed, or it remains). `free_force` and `free_couple` give the free parts. Rotating masses are assumed balanced and the crankshaft rigid.
- `eng.firing(engine)` gives the crank angle between successive firings over the four-stroke 720 degrees.

Tests reproduce the textbook results: a single cylinder's primary m r w^2, an inline-4's secondary 4 m r w^2 r/l (within the 2% the exact crank-slider adds), a cross-plane V8 with only a rotating primary couple, a flat-plane V8 with a free secondary force, and a cross-plane V8 firing every 90 degrees.

**Engine cycle.** `eng.cycle(engine, rpm:, compression:, intake: 1 atm, intake_temp: 40 degC, exhaust: 105 kPa, afr: 14.7, fuel: "gasoline" | "e85" | "methanol" | "diesel", spark: -15 deg, burn: 50 deg, heat_loss: true, gamma: 1.28, ve: 0.9)` is a single-zone four-stroke model:
- the trapped charge is set by the volumetric efficiency;
- the first law is integrated with RK4 from bottom dead centre to bottom dead centre, every 0.25 degrees;
- heat release follows a Wiebe curve (a = 5, m = 2) and wall heat Woschni's correlation;
- pumping work is (exhaust - intake) x displacement.

It reports peak pressure and its angle, IMEP, indicated efficiency, indicated torque and power for the whole engine (no friction), wall heat loss, and the largest rod compression and tension from gas force and reciprocating inertia, including the overlap top dead centre. A note flags peak pressure above 150 bar. Tests check that it reaches the ideal Otto efficiency 1 - CR^(1 - gamma) without losses, that it gives a naturally aspirated V8 realistic IMEP and peak pressure, that wall heat lowers efficiency, and that rod force agrees with gas force less inertia. Not modelled: gas exchange, residual gas, knock, emissions, or gamma varying with temperature. The report calls the result an engineering estimate. Pressure is also written in `bar` now.

**V8 reference project.** `examples/v8.dp` carries a 5.7-litre cross-plane V8 from geometry to a structurally checked part in one file:
- the engine: balance (only a rotating primary couple, which counterweights cancel), even 90-degree firing, and the four-stroke cycle at peak-torque speed and at redline;
- a forged 4340 connecting-rod blank in CAD, with catalog material values;
- the cycle's own rod forces (combustion compression at 4000 rpm, inertia tension at 6500 rpm) as FEA loads, a converged static stress check, and a Goodman fatigue check.

Each result states its assumptions: a simplified rod without the I-beam, a single-zone cycle, and linear elasticity. A test checks the chain end to end. A firing order that cannot fit in 720 degrees is now `ENGINE_INVALID`. `tests/run_all.py` skips examples that import `std.fea` or `std.cfd` when their solvers are missing, and says so.

**Gas turbines (`std.jet`, roadmap item 95).** `jet.turbojet(name:, mass_flow:, pressure_ratio:, turbine_inlet:, eta_compressor: 0.85, eta_turbine: 0.88, eta_intake: 0.95, eta_burner: 0.99, eta_mechanical: 0.99, eta_nozzle: 0.95, burner_loss: 0.04, nozzle: "convergent" | "cd")` describes a single-spool turbojet. `jet.run(engine, mach:, altitude:)` runs it in the ISA atmosphere (0 to 20 km) and returns `thrust`, `fuel_flow`, `sfc`, `thermal_efficiency`, `choked`, `compressor_outlet_temperature` and `compressor_outlet_pressure` (station 3, what a combustor takes in) and a `report` with every station's total temperature and pressure.
- The model is the textbook two-gamma cycle: air in the cold section, combustion products in the hot section, constant specific heats in each, kerosene at 43.1 MJ/kg.
- Turbine work equals compressor work divided by mechanical efficiency.
- A convergent nozzle that chokes adds pressure thrust; a convergent-divergent nozzle expands fully.
- Efficiencies count the pressure thrust through an effective jet velocity, so propulsive efficiency stays below one.

`JET_INVALID` names an engine that cannot run: efficiencies outside (0, 1], a turbine that cannot drive its compressor, or no pressure left for the jet. Tests check that the ideal cycle (`ideal: true`, perfect parts) reproduces the Brayton efficiency 1 - PR^((1 - gamma)/gamma), that static thrust matches a station-by-station hand calculation, and that a textbook turbojet at Mach 0.8 and 10 km chokes and burns a realistic 0.13 kg/(N h). Temperature-dependent specific heats (the roadmap's real-gas properties) are not modelled yet; the report says the specific heats are constant per section.

**Nozzle flow (roadmap item 96).** `jet.nozzle(throat_area:, exit_area:, supply:, supply_temp:, back:, gamma: 1.4)` gives quasi-one-dimensional theory with no solver needed:
- the regime: subsonic, shock in nozzle, over-expanded, design or under-expanded;
- `exit_mach`, `exit_pressure` and the choked `mass_flow`;
- `shock_area`, an `Option` that is `none` when no normal shock stands inside.

`cfd.nozzle(inlet:, throat:, exit:, converging:, diverging:, supply:, supply_temp:, back:, cells: 150, flow_times: 15)` runs the same nozzle in OpenFOAM, as a planar two-dimensional channel with cosine walls (the heights are full heights). It uses the density-based `shockFluid` solver (Kurganov fluxes) with total pressure and temperature at the inlet, slip walls, and the back pressure at a subsonic outlet. The flow is run in time until it settles. Da Ponte averages Mach number across each column of cells, finds the normal shock where Mach falls through 1, and returns `shock_at` with the theory's `theory_shock_at`, `exit_mach` with `theory_exit_mach`, `mach_error` (the largest difference from theory away from the shock) and `converged`. `converged` means that between the last two writes the shock moved no more than a cell and Mach changed less than 0.02 on average. Tests check the theory against Anderson's tables, and check that the CFD puts the shock within two cells of the 1D position, with Mach within 0.08 of theory elsewhere. The CFD is inviscid: boundary layers and shock-induced separation, which move real shocks, are not modelled, and the report says so. Axisymmetric nozzles from CAD are not yet supported.

**Turbomachinery (roadmap item 97).** Meanline design of compressors and turbines in `std.jet`:
- `jet.axial(kind: "compressor" | "turbine", rpm:, mean_radius:, axial_velocity:, loading:, reaction: 0.5, inlet_temp:, efficiency: 0.88, solidity: 1, stages: 1)` builds repeating-stage velocity triangles from flow coefficient, loading and reaction. Angles are measured from axial, positive with rotation.
- `jet.centrifugal(rpm:, diameter:, blades:, inlet_temp:, efficiency: 0.78, power_input: 1.04)` uses Euler work with the Stanitz slip factor.
- Both report `pressure_ratio`, `temperature_rise`, `work`, `blade_speed` and the machine's overall isentropic `efficiency`; axial compressors also report `de_haller` and `diffusion_factor`.
- `jet.stage_check` fails a de Haller ratio below 0.72, a diffusion factor above 0.6, a rotor inlet relative Mach above 1.3, or an impeller tip faster than 550 m/s.
- `jet.turbojet(..., compressor:)` takes its pressure ratio and efficiency from a compressor instead of `pressure_ratio:`. Exactly one of the two must be given.
- `jet.turbine_check(run, turbine)` checks that the turbine delivers the work the compressor needs.

Tests check the triangles, Euler work and compounding stages by hand, catch a stalling rotor, and size a turbine that is first too small and then big enough for an RC-scale engine. Not included: blade-passage (cascade) CFD, and compressor and turbine maps for off-design running. When the inlet temperature differs from the design value, the report says the design pressure ratio was used.

**Hot-section structures (roadmap item 98).**
- `fea.spin(rpm:, axis: [0, 0, 1], center: [0 mm, 0 mm, 0 mm])` is a centrifugal body load for `fea.static`, written as CalculiX `CENTRIF`. Linear: no spin softening or stress stiffening.
- `fea.creep(study, temperature:, hours:, alloy:, min_factor: 1)` finds the creep rupture life at the study's peak stress from a Larson-Miller curve (C = 20).
- `fea.creep_life(stress:, temperature:, alloy:)` gives the same life without FEA.
- `fea.lcf(study, cycles:, alloy:, min_factor: 1)` estimates start-stop cycles to crack initiation by Manson's universal slopes, from the elastic strain range.

The material table gains `inconel-718` and `ti-6al-4v`, with room-temperature properties. Their Larson-Miller curves, ductility and highest sensible metal temperature are approximate typical values, labelled so in every result. A metal temperature above the alloy's limit, and a peak stress above yield, are named in the result. Like `fea.check`, the life checks return unknown on an unconverged mesh. Tests check a spinning bar's centrifugal stretch against the closed form (within 3%), Larson-Miller lives on tabulated points, and the universal-slopes equation.

**Rotordynamics (`std.rotor`, roadmap item 99).** Any module may build a rotor and check its critical speeds:
- `rot.rotor(name:, material:, shafts: [rot.shaft(length:, diameter:, bore:)], discs: [rot.disc(at:, mass:, polar:, diametral:)], bearings: [rot.bearing(at:, stiffness:, stiffness_y:, damping:)])` is a finite-element rotor. The shaft is made of Euler-Bernoulli elements with consistent mass in both lateral planes; rigid discs couple the planes gyroscopically.
- `rot.campbell(rotor, max_speed:, orders: [1], modes: 4)` solves the quadratic eigenproblem over the speed range. It classes each mode as forward or backward whirl by the direction its orbit turns, and finds the critical speeds where a forward mode meets an engine order (`criticals`, `first`, `report`).
- `rot.critical_check(campbell, operating: [low, high], margin: 0.15)` fails on a critical speed inside the operating range widened by the margin, and is unknown when the diagram stops short of that band.

`ROTOR_INVALID` names an impossible rotor. Tests check a simply supported shaft and a Jeffcott rotor against their closed forms, and an overhung disc whose forward whirl stiffens while its backward whirl softens. Not modelled: shaft gyroscopics and rotary inertia, shear deformation, cross-coupled fluid-film bearings, and torsional or axial modes.

**Turbojet reference project (roadmap item 100).** `examples/turbojet.dp` takes a hobby-scale turbojet from cycle to spool in one file:
- a 66 mm centrifugal compressor at 120,000 rpm sets the pressure ratio for the cycle (123.6 N static thrust, SFC 0.145 kg/(N h));
- a one-stage axial turbine is checked to deliver the compressor's work;
- a 12 cm² nozzle is sized by 1D theory and passes the engine's gas flow;
- an Inconel 718 turbine blade is spun in FEA and checked for strength, creep at 950 K, and start-stop fatigue;
- the spool's critical speeds are kept 15% clear of the 35,000-120,000 rpm running range.

A test checks that thrust and fuel use fall in the range published for hobby turbines of this size, and that every check passes. It also shows that a softer first spool (an 8 mm shaft on softer bearings) runs through a critical speed. **Phase 16b is complete.**

**Vehicle dynamics (`std.vehicle`, roadmap item 101).**
- `veh.tyre(grip: 1, b:, c:, e:, b_lateral:, c_lateral:, e_lateral:, rated_load: 6000 N)` is a Pacejka magic-formula tyre with typical dry-asphalt coefficients, stated. Its cornering stiffness is load-sensitive, peaking at the rated load.
- `veh.vehicle(name:, mass:, wheelbase:, cg_height:, front_share:, track:, drag_area:, rolling:, tyre:, drive: "front" | "rear" | "all", power:, max_force:, yaw_inertia:, mass_factor: 1.05)` describes the car.
- `veh.accelerate(car, to:, grade:)` integrates the launch with load transfer, drag and rolling resistance. Drive force is the least of power, torque and grip; the result reports `time`, `distance`, and the speed up to which grip limited it.
- `veh.top_speed(car)` is where drive force meets road load.
- `veh.braking(car, from:)` gives the best-case distance with ideal brake balance.
- `veh.handling(car, speed:)` uses the linear bicycle model: understeer gradient in deg/g, characteristic or critical speed, steady yaw gain, and the yaw mode's frequency and damping, with stability.
- `veh.quarter_car(...)` gives body and wheel-hop frequencies and the body damping ratio.

Tests check an exact constant-force launch, top speed against the road-load balance, braking against v^2/(2 mu g), the yaw-gain formula, and the quarter car. They also show that tyre load sensitivity makes a nose-heavy car understeer and a tail-heavy one oversteer, unstable at high speed. `VEHICLE_INVALID` names an impossible car or target.

**Drive cycles and energy (roadmap item 102).**
- `veh.cycle(name:, times: [...], speeds: [...])` writes a speed trace in the source.
- `veh.cycle_file(name:, file: "udds.csv", speed_unit: "km/h" | "mph" | "m/s")` reads one from a CSV or tab-separated file. The file must lie in the asset roots, like a replay, and incremental builds hash it. Official traces are read, not bundled.
- `veh.drive(car, cycle, kind: "electric" | "fuel", efficiency: 0.85, regen: 0.6, auxiliary: 300 W, engine_efficiency: 0.25, idle_fuel: 0.3 [g/s], fuel: "gasoline" | "diesel" | "e85")` resamples the trace at 1 s. It charges the wheels with inertia and road load, and books traction, braking, regeneration, auxiliary and idle energy.
- The result gives `energy_per_km` (shown in Wh/km), `energy`, `fuel_mass`, `fuel_volume`, and `followed`, which is false when the car lacked the power, torque or grip to keep to the trace.
- `veh.range(drive, battery: 60 kWh)` or `veh.range(drive, tank: 50 L)` gives the range.

New units: `Wh`, `kWh`, `MWh`, `L`, `mL` and `mph`. Tests check a steady cruise by hand, regeneration returning braking energy, fuel use and tank range, a CSV trace, and a car too weak for its trace. Engine maps and gears come with item 107.

**Suspension kinematics (roadmap item 103a).** `veh.double_wishbone(upper_front:, upper_rear:, upper_ball:, lower_front:, lower_rear:, lower_ball:, tie_inner:, tie_outer:, wheel_centre:, contact:)` takes the hardpoints of one corner. Coordinates are x forward, y outward and z up, from the ground under the centre line.
- The solver works in 3D: wheel travel turns the lower wishbone, the upper wishbone keeps the upright's ball-joint distance, and the upright turns about the kingpin axis to keep the tie rod's length.
- `veh.corner_at(corner, travel:, rack:)` gives `camber` (negative is top in), `toe` (positive is toe-in), `track_change`, and the front-view `roll_centre`, which is `none` when the instant centre is at infinity. The corner's `report` sweeps camber and toe over +/-50 mm.
- An unreachable travel is `VEHICLE_INVALID`.

Tests check a parallelogram's zero camber and arc track loss, link lengths kept through travel and steer, and camber against an independent planar four-bar. The model assumes rigid links, ideal joints, and no bush compliance.

**Chassis stiffness and load cases (roadmap item 103b).**
- Static studies now keep their displacement field.
- `fea.displacement(study, on:)` gives the mean displacement of a face or feature on the finest mesh.
- `fea.torsion(study, left:, right:, force:)` turns a couple applied on two faces into torsional stiffness: torque over the twist read from the faces' relative vertical motion.
- `veh.wheel_loads(car, lateral:, longitudinal:, vertical: 1)` gives each tyre's vertical load for a steady manoeuvre in g. Longitudinal load moves between the axles; lateral load moves across each axle in proportion to its static share. A lifting wheel is reported. These loads are the cases for chassis and suspension FEA.

Tests check a 40 mm square bar's torsional stiffness against Saint-Venant theory (within 5%; 1.2% as run) and the load-transfer sums. **Item 103 is complete.**

**Battery packs (`std.battery`, roadmap item 104).**
- `bat.cell(name:, chemistry: "nmc" | "lfp", capacity:, nominal:, resistance:, mass:, max_current:, min_voltage:, soc_points:, ocv_points:, activation: 20000)` is an equivalent-circuit cell. Its open-circuit voltage is a typical curve for the chemistry, labelled approximate, or a measured curve given in the source. Its internal resistance rises in the cold (Arrhenius).
- `bat.pack(cell, series:, parallel:, overhead:)` gives `voltage`, `energy`, `capacity`, `mass`, `resistance` and `cells`.
- `bat.load(pack, power:, soc:, temperature:)` solves P = (OCV - I R) I. It returns current, voltage, `sag`, `heat`, the largest deliverable power and what limits it (matched load, cell current, or minimum voltage), and `ok`.
- `bat.run(pack, drive, soc:, coolant:, conductance:)` steps the pack through an electric drive's battery power, second by second. It reports end charge, lowest voltage, peak cell temperature from a lumped thermal model, heat, shortfalls, and when the pack ran empty.
- `fea.heat(power:)` is a body heat load for `fea.thermal`, spread through the part's volume, so pack heat can be checked against a cooling plate.

New units: `Ah`, `mAh`, and `ohm` with prefixes. Tests check the pack sums, the power-current relation, cold sag, an hour's run whose energy balance closes, and a heated slab against q H^2 / (2 k), exact as run. `BATTERY_INVALID` names an impossible cell, pack or use.

**Electric motors (`std.motor`, roadmap item 105).**
- `mot.pmsm(name:, pole_pairs:, flux:, ld:, lq:, resistance:, max_current:, iron:, drag:)` is a permanent-magnet synchronous machine in the d-q frame.
- `mot.envelope(motor, dc_voltage:, max_speed:)` finds the torque-speed envelope under the current limit and the V_dc / sqrt(3) voltage limit: maximum torque per ampere below base speed, field weakening above. It gives `peak_torque`, `base_speed`, `max_power` and a table.
- `mot.torque_at(motor, speed:, dc_voltage:)` gives one point of the envelope.
- `mot.efficiency(motor, torque:, speed:, dc_voltage:)` uses the lowest-current operating point, with copper, iron and drag losses.
- `mot.inverter_check(...)` fails a motor current above the inverter's rating, a DC link within 20% of the device voltage, and a back-EMF at top speed above the DC link. That last one is uncontrolled generation if the inverter stops switching.

New units: `H` and `Wb` with prefixes. Tests check a surface-magnet motor's peak torque and base speed against closed forms, field weakening, reluctance torque from saliency, efficiency against the loss model, and every inverter failure. Magnetic FEA of motor cross-sections (FEMM or Elmer) is not yet included; inductances are constant (no saturation).

**The high-voltage system (`std.hv`, roadmap item 106).**
- `hv.inverter(name:, device: "mosfet" | "igbt", on_resistance:, threshold:, switching_energy:, ref_voltage:, ref_current:, frequency:, max_current:, device_voltage:)` describes a three-phase bridge.
- `hv.inverter_loss(inverter, power:, dc_voltage:, power_factor:)` gives conduction and switching losses, efficiency and phase current under sinusoidal PWM.
- `hv.dcdc_efficiency(rated:, efficiency:, power:)` falls at light load.
- `hv.cable(area:, length:, material:, rating: 150 degC)` and `hv.size_cable(current:, length:, voltage:, ambient:, max_drop: 0.01)` describe or choose a cable. Sizing picks the smallest standard size whose steady conductor temperature (heat balance through insulation and free-air convection) stays within its rating and whose voltage drop stays within the limit.
- `hv.cable_at(cable, current:, ambient:)` gives `temperature`, `drop`, `ampacity` and `ok`.
- `hv.protection_check(...)` fails:
  - a fuse below 1.25x the continuous current;
  - a fuse above the cable's ampacity, because it would not protect the cable;
  - a contactor under-rated for current or for pack voltage;
  - a precharge slower than allowed (3 R C to 95%);
  - a precharge whose 1/2 C V^2 exceeds the resistor's pulse rating.

New unit: `F` with prefixes. Tests check the loss formulas, the IGBT/MOSFET consistency, the cable heat balance and ampacity, sizing against the next size down, and each protection failure. One test shows that a 250 A load needs a cable larger than the one that merely carries 250 A, so that its fuse protects it. Bundled cables, conduits and short-time ratings are not modelled.

**Combustion powertrains (roadmap item 107).**
- `veh.engine_map(engine, compression:, redline:, idle: 800 rpm, fuel:, ve: 0.9)` runs the four-stroke cycle model at full throttle across the speed range and subtracts Heywood's spark-ignition friction correlation. It gives brake torque, `peak_torque` and `peak_power`.
- Part load follows a Willans line: fuel = (torque + friction torque) x w / (indicated efficiency x LHV).
- `veh.gearbox(ratios:, final:, wheel_radius:, efficiency: 0.95)` and `veh.powertrain(map, gearbox, lowest:)` make a powertrain. `veh.vehicle(..., powertrain:)` uses it in place of `power:`, so launch and top speed come from the best gear's full-load force, with a slipping clutch below idle.
- `veh.drive(..., kind: "fuel")` with a powertrain picks the highest workable gear each second. It cuts fuel on overrun, idles when stopped, and reports gear use.

Tests check the map against cycle torque less friction, the Willans line, top speed at the road-load balance, cruise fuel by hand in top gear, and stop-go traffic burning more per kilometre. A 2.0 litre four reaches 194 N m, 111 kW, 0-100 km/h in 8.2 s and 4.8 L/100 km at a steady 90 km/h. Not modelled: volumetric efficiency is constant, so the torque curve is flatter than a real engine's; also not modelled are throttling losses beyond the friction correlation, knock, enrichment, and automatic-gearbox torque converters.

**Aircraft aerodynamics (`std.aircraft`, roadmap item 108a).**
- `ac.naca("2412", reynolds: 1e6)` is a NACA 4-digit airfoil: its camber line, its thin-airfoil zero-lift angle, and a zero-lift profile drag from turbulent skin friction with a thickness form factor.
- `ac.surface(name:, airfoil:, span:, root_chord:, tip_chord:, sweep:, dihedral:, twist:, incidence:, at:, vertical:, panels: 16, chordwise: 4)` is a trapezoidal lifting surface, mirrored unless it is a fin.
- `ac.aircraft(name:, surfaces:, mass:, cg:)` takes its references from the first surface.
- `ac.aero(aircraft, alpha:, speed:, altitude:)` runs a vortex lattice: horseshoe vortices, camber in the tangency condition, Kutta-Joukowski forces, and Trefftz-plane induced drag. It gives `cl`, `cd`, `cdi`, `cd0`, `cm` about the CG, `lift`, `drag`, `l_over_d` and `span_efficiency` in the ISA atmosphere.

Tests check:
- Bertin's textbook swept-wing example (CL_alpha 3.443 per radian, within 1%; 0.3% as run);
- Helmbold's lift slope within 7% (the vortex lattice runs a few percent lower, as lifting-surface methods do);
- span efficiency for rectangular wings;
- the thin-airfoil zero-lift angle of a NACA 2412;
- a tail making the moment slope negative.

The method is inviscid and incompressible with attached flow: no stall and no compressibility correction. Geometry into CAD and CFD verification are item 108b.

**Aircraft geometry into CAD (roadmap item 108b).**
- `ac.part(surface)` lofts a lifting surface between its NACA root and tip sections. It carries the model's chord, incidence, twist, sweep and dihedral, and is mirrored unless it is a fin.
- `ac.fuselage(name:, length:, diameter:, at:, nose: 0.2, tail: 0.35)` is a body of revolution: an elliptical nose, a cylinder and a tail cone. `ac.part(fuselage)` makes it a part.
- Parts are ordinary CAD parts in millimetres: they take materials, mass, export, FEA meshes, and `cfd.external`.
- `ac.aircraft(..., bodies: [...])` adds fuselage drag by Raymer's method: Prandtl-Schlichting skin friction on the wetted area times the form factor 1 + 60 / f^3 + f / 400.

Tests check a wing's volume against 0.685 t c^2 b, its extents, a swept fin's height, setback and thickness, a fuselage's extents, the form factor, and the body drag added. Verifying a whole aircraft's lift with `cfd.external` works, but is left out of the suite because it takes minutes.

**Stability, control and performance (roadmap item 109).**
- `ac.stability(aircraft, speed:, altitude:, inertia: [Ixx, Iyy, Izz])` finds the neutral point from the lattice (where dCm/dCL vanishes) and the static margin. It estimates the modes from literal approximations: short period with the tail's pitch damping, Lanchester's phugoid, and Dutch roll from the lattice's C_n_beta and C_Y_beta with the fin's yaw damping. `stable` needs all of them damped and a positive margin.
- `ac.trim(aircraft, speed:, altitude:)` solves angle of attack and all-moving-tail incidence together, so that lift equals weight with zero moment. It gives trimmed drag, power required and L/D. An aircraft that cannot trim is `AIRCRAFT_INVALID`.
- `ac.performance(aircraft, cl_max:, power:, prop_efficiency: 0.8, battery: | fuel: with sfc:, system_efficiency: 0.9)` fits a parabolic polar to the lattice. It gives stall speed, best glide, climb from excess power, ground roll (1.44 W^2 / (g rho S CLmax T)), and range and endurance: electric E eta (L/D) / W, or Breguet for fuel.

Tests check:
- the neutral point stays put when the CG moves;
- the static margin formula;
- weathercock stability from the fin;
- Lanchester's phugoid;
- an aft CG reported unstable;
- trim (lift = weight, Cm = 0);
- stall speed and both range formulas.

Stick-fixed and rigid; propulsion effects on stability are not modelled.

**Aircraft structures (roadmap item 110).**
- `ac.vn(aircraft, cl_max:, cruise:, dive:, n_limit: 3.8, n_negative: -1.52)` draws the V-n diagram in the style of 14 CFR 23: stall line, manoeuvre speed, and gust lines with the alleviation factor at 50 and 25 ft/s. It gives the design load factors.
- `ac.wing_loads(aircraft, load_factor:, speed:)` scales the vortex lattice's spanwise lift shape to n x weight and integrates shear and bending from the tip inward. The tail's share and inertia relief are neglected, which is conservative.
- `std.composite`, for any module:
  - `comp.ply(...)` gives orthotropic ply data, and `comp.carbon()` gives typical AS4/3501-6-class values, labelled approximate.
  - `comp.laminate(ply, angles:, symmetric:)` applies classical laminate theory, giving `ex`, `ey`, `gxy`, `nu_xy` and `thickness`.
  - `comp.check(laminate, nx:, ny:, nxy:, mx:, my:, mxy:, min_factor: 1.5)` finds Tsai-Wu first-ply failure with the ply named.
  - `comp.buckling(stiffness:, poisson:, thickness:, width:, k: 4)` gives plate buckling stress.

Tests check the V-n speeds and gust scaling, wing root shear equal to n W / 2, and root bending against elliptic loading. They check a quasi-isotropic layup's in-plane isotropy, Tsai-Wu reaching exactly 1 at the fibre strength, pass and fail checks, and the buckling formula. `COMPOSITE_INVALID` names an impossible ply, laminate or check.

**Propulsion integration (roadmap item 111).**
- `ac.propeller(name:, diameter:, hub:, blades:, pitch:, chord_root:, chord_tip:, cl_max:, cd0:)` is a fixed-pitch propeller.
- `ac.prop_at(propeller, rpm:, speed:, altitude:)` runs blade-element momentum theory. Each annulus's axial induction is found by bisection on the thrust balance, which stays robust on heavily loaded blades, with Prandtl's tip loss. It gives thrust, power, torque, efficiency, CT, CP, the advance ratio and tip Mach.
- `ac.prop_match(aircraft, propeller, speed:, power_available: | motor: with dc_voltage:, gear:)` finds the rpm whose thrust equals the aircraft's trimmed drag. It checks shaft power against what is available, motor torque against a `std.motor` envelope through the gear, and tip Mach.
- `ac.thrust_check(aircraft, thrust:, speed:)` compares any thrust, for example a `jet.run(...)` result from Phase 16b, with the drag.

Tests check:
- efficiency below Froude's actuator-disc ideal at every advance ratio;
- the CT definition;
- a static figure of merit below one;
- windmilling past the zero-thrust advance ratio;
- a matched trainer, and an under-powered one named as such;
- jet thrust against drag.

(`match` is a reserved word, hence `prop_match`.) Compressibility at the tips, blade bending and slipstream effects are not modelled.

**Electric car reference project (roadmap item 112).** `examples/electric_car.dp` takes a mid-size electric car from cells to range in one file:
- a 96s46p pack of 21700 cells (77 kWh), with a warm 130 kW sprint that the pack can deliver and the same demand cold and nearly empty that it cannot;
- a permanent-magnet motor (334 N m, about 136 kW on 350 V), checked against its SiC inverter and the back-EMF limit;
- an HV cable sized, then protected with fuse, contactor and precharge;
- the car: 0-100 km/h in 9.5 s, top speed capped by the motor at about 202 km/h;
- an illustrative mixed trace (not an official cycle) at 190 Wh/km for 376 km of range, with the pack's charge and heat over the trip;
- a steel ladder frame's torsional stiffness from FEA.

A test checks that the numbers fall where mid-size electric cars do and that every check passes. Meshing now retries with curvature-based sizes when Gmsh reports overlapping facets, and otherwise names the failure as `FEA_SOLVER_FAILED` instead of crashing.

**Small electric aircraft reference project (roadmap item 113).** `examples/electric_aircraft.dp` is our own design, sized from the published figures for two-seat electric trainers of the Velis Electro class (600 kg, 10.7 m span, 9.5 m^2, 57.6 kW, about 25 kWh, about 50 minutes):
- the airframe: NACA 4415 wing, tail, fin and fuselage, with stability (42% static margin, damped modes) and trim at 45 m/s;
- a 25 kWh pack and a direct-drive motor matched to a two-blade propeller (18 kW shaft at cruise);
- stall at 25 m/s and 63 minutes' cruise endurance;
- a V-n diagram, wing loads at ultimate 6.6 g, and carbon spar caps checked with Tsai-Wu. A first try with ten 0-degree plies failed at 0.79x; sixteen hold at 1.27x.

A test compares the design with those published figures in wide bands. **Phase 17 is complete.**

**Consumer products (`std.product`, roadmap item 123).**
- `prod.vessel(name:, radii:, heights:, wall:, base:)` describes a body of revolution by its outer profile. Its `capacity` is exact over the inner profile (frustums), and `prod.part(vessel)` makes it a CAD part.
- `prod.mold_check(part, pull:, min_draft: 1 deg, min_wall: 0.8 mm, max_wall_ratio: 3, process: "injection" | "blow", samples: 5)` samples every face and checks:
  - draft against the pull direction;
  - local wall thickness, the shortest chord through the material, so rims read their width;
  - the thick-to-thin ratio;
  - undercuts, found by ray visibility toward each mold half.
  Blow molding checks walls only, and the report states that the check is sampled.
- `prod.drop(study, load:, mass:, height:)` estimates a drop by the energy method: stiffness from a static study, then F = sqrt(2 m g h k) with stress scaled linearly. It is labelled a screening estimate.

`examples/water_bottle.dp` makes a 750 mL HDPE bottle (771 mL to the rim) and a POM cap whose walls widen 2 degrees toward its opening. Both pass their mold checks. The drop screen for a full bottle landing flat from 1.5 m exceeds yield, and the example says why: the screen is elastic and undamped, while real HDPE bottles survive by yielding.

Tests check exact capacities, a drafted cap passing, a straight cap failing for draft, a narrowing cap failing for undercuts (it traps the core), thin and uneven walls, a slotted block's undercut, and the drop energy balance. `PRODUCT_INVALID` names an impossible vessel or drop.

**The chip flow (`std.chip`, roadmap items 124 and 131; written in Da Ponte since item 178i, `src/daponte/stdlib/chip.dp`).** Da Ponte drives the open-source digital flow; the hardware stays in Verilog. The functions:
- `chip.design(name:, sources:, top:, clock: "clk", period:, library:, lefs:)` names the HDL files (`File`s, hashed by builds), the top module and the clock; `lefs:` is the technology LEF then the cell LEF (`CHIP_INVALID` otherwise).
- `chip.lint(design)` runs Verilator `--lint-only -Wall`.
- `chip.simulate(design, testbench:, top:)` runs Icarus Verilog. It passes when the testbench prints PASS and never FAIL.
- `chip.implement(design)` runs Yosys synthesis with flip-flops mapped by `dfflibmap` and logic by ABC onto a Liberty library, then OpenSTA timing with the clock constraint and power at a default activity. It gives `area`, `cells`, `slack`, `fmax`, `power` and `met`.
- `chip.timing_check(implementation)` passes when setup timing is met.
- `chip.layout(design, utilization: 0.3, density: 0.6)` places and routes with OpenROAD (floorplan, placement, clock tree, global and detailed routing) on a real process (a Liberty file and its LEFs); `chip.layout_check(layout)` passes with no design-rule violations left and timing met after routing.

The tools run in WSL on Windows: `apt install yosys iverilog verilator opensta`, about 90 MB. Without a process library Da Ponte uses its bundled `daponte_generic.lib`, labelled NOT a real process; `library:` takes a real PDK's Liberty file. Without place and route, `chip.implement` includes no wire delay, and its report says so. The results are records (`ChipDesign`, `ChipImplementation` with `cell_counts`, `area`, `slack`, `fmax`, `power`, `met`, `report`; `ChipLayout`); the Da Ponte module gives the same values and messages as the Python module it replaced.

`examples/riscv_chip.dp` takes a small single-cycle RV32I core (`examples/chip/tiny_rv.v`) through the flow:
- lint clean;
- a hand-assembled program summing 1 to 10 gives 55 in simulation;
- about 17,000 generic cells;
- timing met at 200 MHz.

Tests check:
- a counter: eight flip-flops for eight bits, slack equal to period less setup less arrival, the same netlist under two clocks, and a tight clock failing;
- a wrong testbench failing;
- a missing source named;
- the RISC-V reference.

**Computer and electronics systems (`std.electronics`, roadmap item 125).**
- `elx.microstrip(...)` uses Hammerstad-Jensen with Wheeler's thickness correction, and `elx.stripline(...)` uses Cohn. Both give impedance, effective permittivity, delay and the critical length (t_rise / 6 t_pd, stated as a rule of thumb).
- `elx.impedance_check` and `elx.length_match` (skew from the delay) check traces.
- `elx.trace_current` and `elx.trace_width` apply IPC-2221.
- `elx.capacitor(c:, esr:, esl:, count:)` and `elx.pdn(voltage:, ripple:, transient:, bandwidth:, regulator_resistance:, regulator_inductance:, capacitors:)` compare the decoupling network's impedance sweep with the target V x ripple / transient.
- `elx.component(name:, power:, theta_ja:, max_junction:)` and `elx.thermal(components:, fan_flows:, fan_pressures:, resistance:, inlet:)` find the fan's operating point against dP = k Q^2. The air warms part by part in the listed order, and each junction is checked against its limit.

`examples/sbc_enclosure.dp` is a single-board computer:
- 50-ohm DDR traces, length-matched within 10 ps;
- a 3 A input trace sized;
- the SoC's 0.9 V rail. A first try with two bulk capacitors resonates above target near 50 kHz; four meet it;
- four parts cooled by a 40 mm-class fan on a 35 degC day, with 15.7 K of margin on the SoC.

New unit: `ps`, and `nH` was added. The system resistance is an input; internal-flow CFD of enclosures is not part of this item. Tests check the classic 50-ohm geometry, IPC-2221 both ways, a capacitor's impedance at self-resonance, the fan operating point, and the air's energy balance.

**Space and megastructures (`std.space`, roadmap item 126, theoretical; written in Da Ponte since item 168d).**
- `space.body("sun" | "mercury" | "earth" | "moon" | "mars" | "jupiter")` uses IAU/NASA constants.
- `space.orbit(body, altitude: | radius:)` gives circular speed, period and escape speed.
- `space.hohmann(body, inner:, outer:)` gives both burns and the transfer time.
- `space.sunlight(distance:, absorptivity:, emissivity:, geometry: "plate" | "plate_two_sided" | "sphere")` gives flux and equilibrium temperature.
- `space.sail(areal_density:, reflectivity:)` gives the lightness number, whether it hovers as a statite, and the areal-density limit, which is the same at every distance.
- `space.shell_check(radius:, density:, strength:)` computes a rigid shell's membrane compression G M rho / (2 R) and notes its neutral instability.
- `space.swarm(radius:, fraction:, collector_area:, areal_density:, efficiency:, doubling:, seed:)` gives collector count, mass and its share of Mercury, power, collector temperature, and build time by doubling.

`examples/dyson_swarm.dp` is the feasibility study:
- a rigid shell at 1 AU carries 887 GPa of compression against 5 GPa;
- collectors at 0.4 and 1 AU run at different temperatures;
- a 2 g/m^2 mirror falls while a 1 g/m^2 mirror hovers;
- a 1% swarm of 1 km^2 collectors is 2.8e18 kg (8.5e-6 of Mercury), built in about 41 years by yearly doubling;
- the Hohmann transfer to Mercury's orbit.

New units: `AU`, `d` and `yr`. Tests reproduce the ISS orbit, geostationary radius, the Earth-Mars transfer (5.6 km/s, 259 days), the solar constant, Earth's 255 K blackbody temperature, and the 1.53 g/m^2 statite limit. **Phase 19 is complete.**

**Real-gas turbojet cycle (roadmap item 127).** `jet.turbojet(..., gas: "real")` replaces the two-gamma constants with temperature-dependent properties from Cantera (GRI-Mech 3.0 NASA polynomials):
- air and the products of burning kerosene (CH1.917) completely, with compositions frozen through each component;
- a burner balance on sensible enthalpies plus the fuel's lower heating value;
- isentropes found by entropy;
- a convergent nozzle choking where the flow reaches its local speed of sound.

Dissociation is ignored (accurate below about 1700 K), and the report names the model. Tests check air's cp and gamma against the ideal-gas air tables, close the burner's energy balance, and agree with the two-gamma model within 3% on thrust. The two-gamma model's simpler fuel balance overstates fuel use, which the real-gas cycle corrects. `pip install ".[analysis]"` installs Cantera.

**Magnetic FEA of motor sections (roadmap item 129).** Da Ponte's own 2D magnetostatic finite-element solver, on Gmsh meshes. The functions:
- `mot.section(pole_pairs:, slots:, outer:, bore:, slot_depth:, slot_width:, airgap:, magnet:, magnet_arc: 0.85, remanence:, magnet_mu_r: 1.05, turns:, length:, slotless:)` describes a surface-magnet motor's cross-section.
- `mot.analyze(section, current:, positions: 6, mesh:, skew:, skew_steps:)` solves the vector potential with magnets as remanence sources and nonlinear iron (an approximate electrical-steel curve). The air gap is meshed at a third of its width and the magnets at half the gap, whatever the mesh size. It sweeps rotor positions and reports:
  - phase flux linkage and the back-EMF constant from its fundamental;
  - average torque with q-axis current (Arkkio's method over the air gap) and its ripple, with the waveform as `torque_wave`;
  - cogging torque, swept over its own period (2 pi / lcm(slots, poles)), with the waveform as `cogging_wave`;
  - d- and q-axis inductances from Park-transformed flux linkages;
  - peak air-gap and iron flux densities;
  - `min_h`, the field along the magnetisation below which the worst 1% of the magnets' area lies, with the current on.
  A step skew (`skew:` the angle, `skew_steps:` the slices, 3 by default) solves each slice at its own angle and averages them. The report says when the ripple sweep samples a cogging period fewer than 4 times.
  `jobs:` solves that many rotor angles at a time. The rotor's side and the stator's side are meshed once and only a band in the middle of the air gap is made again at each angle (its nodes facing across at every angle of the sweep; a skew's slices that fall between them are meshed whole); `remesh: true` meshes the whole section again at every angle, as before. The two agree within 0.2% on torque, flux linkage and inductances and 2% on cogging, less than refining the mesh changes.
- `mot.demag(analysis, hcj:, temperature:, coefficient: -0.006)` is `min_h` over the coercivity at that temperature (Hcj (1 + coefficient (T - 20 degC))): above 1, the worst part of the magnets is past its knee.
- `mot.from_fea(analysis, name:, resistance:, max_current:)` builds a `mot.pmsm` from those results, so envelopes and efficiency rest on the FEA.

Tests check:
- a slotless gap flux density against the magnetic-circuit formula Br hm / (hm + mu_r g), within 7%;
- average torque against 1.5 p psi I from the solver's own flux linkage, within 3% (0.06% as run over a period);
- equal d and q inductances for surface magnets;
- the 120-degree phase symmetry.

Not modelled: end effects, skew, eddy currents and iron losses. New units: `T`, `mT`.

**Enclosure airflow (roadmap item 130).** `cfd.enclosure(size: [x, y, z], flow:, blocks: [cfd.block(center:, size:)], mesh:, iterations: 600)` runs OpenFOAM's steady incompressible solver through an enclosure.
- Air enters through the whole -x face and leaves through the whole +x face.
- Components are boxes cut out of the mesh (topoSet and subsetMesh), so their surfaces become walls.
- The flow is laminar below a duct Reynolds number of 2000, and k-omega SST above.
- Results are `pressure_drop`, `resistance` k = dP / Q^2 (the value `elx.thermal` takes), `reynolds` and `converged`.

Heat transfer is not solved: the fan model carries the temperatures. Tests check laminar flow between plates against the developed-flow drop plus Shah's entrance correction (within 5%; 1.6% as run), that blockages raise the resistance, and that the resistance flows into a fan's operating point.

**Chip place and route (roadmap item 131).** `chip.design(..., library: "pdk/cells.lib", lefs: ["pdk/tech.lef", "pdk/cells.lef"])` with `chip.layout(design, utilization: 0.3, density: 0.6)` takes a design from Yosys synthesis through OpenROAD:
- floorplan from the LEF's core site;
- tracks and pins on the second and third routing layers;
- global and detailed placement and a clock tree from the library's clock buffer;
- global routing and detailed routing (TritonRoute).

It reports cell `area`, `utilization`, `wirelength`, design-rule `violations` after routing, post-route `slack` with parasitics estimated from global routing, and `fmax`. `chip.layout_check` fails on remaining violations or negative slack. A real process is required: the illustrative generic library has no physical data.

OpenROAD installs inside WSL with micromamba from the litex-hub channel, about 0.5 GB. Tests use the Nangate45 open cell library (FreePDK45) from OpenROAD's flow scripts, kept outside the repository. Tests route a counter with no violations and timing met at 1 GHz, check that an impossible 20 GHz clock fails, and read the LEF facts. Not included: power-grid synthesis, parasitic extraction from the routed layout, and sign-off DRC/LVS. **Phase 20 is complete.**

Transmission conventions must be explicit. For a simple constant ratio `r = motor_angle / joint_angle`, ideal joint torque magnitude is `r` times motor torque; losses and sign conventions must be separately modeled. Efficiency is not universally one number for both motion directions. Do not double-count reflected inertia or multiply a rated motor torque without checking the applicable speed/thermal regime.

Motor models should distinguish continuous and peak capability, operating duration, supply conditions, and unsupported regions. A missing motor model produces `unknown` feasibility rather than a successful torque check.

**Implementation (actuators).** `mech.motor(continuous:, peak:, max_speed:)` holds a motor's torques, usually `catalog(...)` values from a datasheet. `mech.transmission(ratio:, efficiency:, back_efficiency:, sign:)` has ratio = motor angle / joint angle and keeps separate efficiencies for driving and back-driving. Impossible values are `ACTUATOR_INVALID`. Joints take `motor:` and `transmission:`; without a transmission a joint is direct drive with no loss. `mech.torque_check(robot, q, payload:, duty: "continuous" | "peak", method:)` gives a pass/fail/unknown result usable as a test. Required torque is the static gravity torque. Available torque is motor torque × ratio × drive efficiency, the conservative case for holding. Both are compared as tolerance bands under `method` (worst-case linear by default), so a band straddling the limit is unknown. A loaded joint with no motor model, a `peak` check on a motor with no peak value, and any sliding joint (no force-actuator model yet) make the result unknown, never a pass (B06). The message lists every joint with what it needs, what it has and how that was computed, and states the assumptions: static pose, rigid links, the stated losses. Speed/torque curves, thermal limits and supply-voltage dependence are not modelled yet; dynamic (accelerating) torque arrives with item 44.

**Implementation (`std.dynamics`).** `import std.dynamics as dyn;` inside `@mechanics`. The convention is M(q)·q̈ + c(q, q̇) + gravity_effort(q) = actuator_effort, with no losses or external wrench yet. `dyn.inverse(robot, q, qd, qdd, payload:)` computes joint torques by recursive Newton–Euler in the base frame, using each link's mass, centre of mass and inertia tensor (`link: mat.properties(part)`; a point mass when no tensor is given). With zero speed and acceleration it equals `mech.gravity_torques`. `dyn.mass_matrix(robot, q)` gives M(q) in kg·m², built column by column. `dyn.forward(robot, q, qd, efforts)` solves for joint accelerations and reports `DYNAMICS_SINGULAR` when a joint drives no mass. `dyn.jacobian(robot, q, length_scale:)` is the 6×n geometric Jacobian at the tool, with linear rows divided by the declared length so the matrix is dimensionless. `dyn.manipulability` (√det JᵀJ) and `dyn.condition` (σmax/σmin) use it. The length is required, because without it a singularity measure depends silently on the units (spec 6.5). An exact singularity is `SINGULAR_CONFIGURATION`. Results are nominal: tolerances do not yet pass through dynamics. Inverse dynamics and the mass matrix are tested against MuJoCo's `mj_inverse` and `mj_fullM` on the exported model, after correcting for the armature and damping that export adds. Robots with sliding joints are refused (`TYPE_NOT_YET_SUPPORTED`).

**Implementation (robots from parts).** `mech.link_from(part, joint: part.features.shoulder, next: part.features.elbow)` turns a CAD part with a material into a link. `.props` holds its mass properties with the centre of mass measured from the joint point (the bore's axis at the part's mid-thickness). `.to_next` is the vector from this bore to the next one, used as the next joint's `offset:`. `link:` on a joint accepts the link directly. Bore positions keep their tolerances, so a ±0.1 mm elbow bore shows up in the tool position's tolerance through FK. A different material changes masses, inertias and gravity torques without touching the geometry. Both bores must be features of that part. Names are checked before running, and at evaluation the actual feature is compared too, so another part's bore with the same name is `FEATURE_REFERENCE_INVALID` rather than silently used (the same check guards `cad.fillet`/`cad.chamfer` edges). In this slice the joint axis must be given in the part's frame (a bore drilled along the part's Z is a joint about `"z"`). Fixed rotations between consecutive link frames are not modelled yet.

**Implementation (URDF).** `daponte build` writes every public robot as both MJCF (`.xml`) and URDF (`.urdf`). The URDF has one link per joint with its mass, centre of mass and inertia about the centre of mass (a 1e-9 kg·m² placeholder for point masses, as in MJCF), `revolute`/`prismatic`/`fixed` joints with origins, axes and limits, and a fixed `tool` link. Angles become radians and lengths metres, field by field (B02). Joint effort and velocity limits come from the motor model at the joint (continuous torque × ratio × efficiency; motor speed ÷ ratio). Without one they are written as 0 with a comment saying they are not known. The URDF is tested independently: MuJoCo's own URDF reader loads it and its tool position matches Da Ponte's FK on a revolute/prismatic/fixed robot to 1e-9 m, and a one-joint pendulum from Da Ponte swings with the analytic period 2π√(L/g) in MuJoCo (B01).

### 9.5 Engineering analysis and optimization (`@test`, `@optimize`)

An analysis job declares its question, model fidelity, boundary conditions, loads, solver, tolerances, and interpretation. A rigid-body model cannot answer flexible link stress or deflection without an appropriate structural model.

**Implementation (structural analysis).** `std.analysis` (inside `@test`) has the margin checks of `std.test` plus beam models. `an.beam_deflection(length:, width:, height:, material:, load:, support: "cantilever" | "simply_supported")` gives the tip or mid-span deflection of a solid rectangular Euler–Bernoulli beam under a point load (F·L³/(3EI) or F·L³/(48EI)), using the material's stiffness (`MATERIAL_PROPERTY_MISSING` without one). `an.beam_stress(...)` gives the peak bending stress M·c/I. Tolerances on dimensions, loads and stiffness carry through. Each answer records its model and that model's limits as `inferred` provenance: linear elastic, small deflection, slender beam, no shear, no stress concentrations. Every result built from it shows how the number was obtained. `an.deflection(robot, q)` is refused with `ANALYSIS_MODEL_INSUFFICIENT`: a rigid-body robot model does not bend, and the help points to the beam model. Finite-element models are outside this slice.

**Implementation (finite elements, `std.fea`).** `fea.static(part:, supports: [...], loads: [fea.force(on:, force: [x, y, z])], mesh:, levels: 3, refine: 1.5, tolerance: 0.05)` and `fea.modal(part:, supports:, modes:, mesh:, ...)` analyze a CAD part with its assigned material, which needs stiffness and Poisson's ratio (`FEA_MATERIAL_INCOMPLETE`; the material table now carries typical Poisson's ratios). Supports and loads name the part's features (`"bore"`) or its outer faces (`"top"`, `"bottom"`, `"+x"`, `"-x"`, `"+y"`, `"-y"`); an unknown name is `FEA_SELECTION_INVALID`, and a study with no supports is `FEA_UNDERCONSTRAINED`. The part goes to STEP, Gmsh meshes it with 10-node tetrahedra, and CalculiX solves it (inside WSL on Windows; `BACKEND_MISSING` when a tool is absent, `FEA_SOLVER_FAILED` when one fails), in mm, N, MPa and tonnes. A force is spread over the selected faces as a uniform traction. Every study runs at `levels` meshes, each `refine` times finer, and is converged when its key result (peak von Mises stress, or first frequency) changes by less than `tolerance` on the last refinement. When displacement converges but stress keeps rising, the report says it is likely a stress singularity and where. `fea.check(study, min_safety:)` passes or fails only on converged numbers, using the material's yield strength; otherwise it is unknown. Reports state the model (linear elastic, small strain) and the tool versions. Validated in the tests against a cantilever's tip deflection (within 1%) and first bending frequency (within 2%). `fea.pressure(on:, pressure:)` pushes into the selected faces, with outward normals taken from the mesh; it matches the equivalent force exactly in the tests. `fea.thermal(part:, temperatures: [fea.temperature(on:, value:)], supports:, loads:, reference: 20 degC, mesh:)` solves steady conduction with fixed face temperatures; with supports it also solves the thermal stress (coupled temperature-displacement), from the stress-free `reference`, together with any mechanical loads. `fea.fatigue(alternating:, mean:, min_safety:, criterion: "goodman" | "gerber", factor:)` checks high-cycle fatigue from two converged load cases (amplitude and mean) against the material's fatigue and ultimate strengths. Von Mises is used for both. Without `factor:` no surface, size or reliability factor is applied, and the result says so. The material table now carries typical conductivity and expansion, and ultimate and fatigue strengths for the metals; plastics have no fatigue entry, so their fatigue checks are unknown. `mat.material(...)` accepts the same properties. Not yet: contact between parts, bolt preload, convection boundaries and plasticity.

**Seeing a result, and a whole assembly (roadmap items 177d and 177f).**
- `daponte view` on a static or thermal study writes a heat map page: stress, utilisation of yield, displacement or temperature on the finest mesh; the shape deformed by a slider; a section cut; and the share of the volume below any fraction of the peak stress, greyed out as candidate excess.
- Selectors also take an end band, `"+x 15 mm"`: every surface triangle wholly within that depth of the part's +x end, for ends that are forks or rounded bosses with no single face at the extreme.
- `fea.moment(on:, moment: [x, y, z])` spreads a couple over the selected nodes with no net force: f_i = w x r_i about their centroid, with K w = M and K = sum(|r|^2 I - r r^T).
- `fea.gravity(accel)` is the part's own weight, a CalculiX `GRAV` body load.
- Both agree with beam theory within 6% in the tests: a cantilever under its own weight, and under an end moment.
- `asm.pose(assembly, joints: [...], angles: [...])` turns a posable assembly's joints from the drawn pose. Each joint carries its parts and the joints on it. The result is posable again, with its ranges shifted.
- `fea.map(assembly, parts: [...], studies: [...])` places each instance's study where the instance sits, checking that the study is of that instance's part. `daponte view` draws the studies on one colour scale with the other parts plain, each part's excess against its own peak, and a table of each part's peak, safety and grey share. `.min_safety`, `.max_stress` and `.converged` are values.
- `--solidworks` also writes the result as a SolidWorks assembly, which needs no Simulation licence. Each part's surface is cut along the iso-lines into colour bands, one coloured part per band named for its range, so the feature tree is the legend; the other parts are grey.
- A 7-DOF arm's four printed links, straight out with the payload, are the reference. Each link carries the weight beyond its far joint as a force and a moment, the servos riding on it lumped there with their moment, and its own weight.

**Structural optimization.** `choose` drives FEA directly: an objective or constraint may name a study (`subject to [check.beam.converged, check.beam.safety >= 3]`), and each candidate rebuilds the part and re-solves it. An unconverged study is simply infeasible, and every candidate is recorded in `daponte.choices`. `fea.topology(width:, height:, thickness:, material:, supports: [edges], loads: [fea.point_force(at: [x, y], force: [fx, fy])], volume_fraction:, resolution:, iterations: 80, penalty: 3, filter:)` is minimum-compliance SIMP on a 2D plane-stress grid (sensitivity filter, optimality-criteria update). It matches Timoshenko beam compliance within 3% when solid, and `daponte build` writes the layout as an SVG. Its report and the SVG both say what it is: a starting shape for design, not a manufacturable or verified part.

**Flow (`std.cfd`).** `cfd.external(part:, speed:, fluid: "air" | "water", mesh:, levels: 2, refine: 1.5, tolerance: 0.05, iterations: 400, area:)` computes steady incompressible flow around a CAD part. The flow comes from -x and moves along +x, and lift is +z. Da Ponte writes the OpenFOAM case:
- the part tessellated to metres;
- a free-stream box 3 part-lengths upstream and to the sides and 8 downstream, with slip sides;
- snappyHexMesh refinement on the surface and in a wake box;
- k-omega SST with wall functions.

It runs the case (in parallel, inside WSL's own file system on Windows; `BACKEND_MISSING` when OpenFOAM is absent, and `CFD_SOLVER_FAILED` quoting OpenFOAM's own fatal message) and reads back the drag and lift (N), Cd and Cl, the Reynolds number, y+ and the residuals. The reference `area` defaults to the part's silhouette seen along the flow. A result is converged only if Cd varies by less than `tolerance` over the last fifth of the iterations and changes by less than `tolerance` between the two finest meshes. The report also flags a mean y+ outside 30..300, where wall functions don't apply, and calls itself what it is: steady RANS, an engineering estimate. Validated against a face-on cube (Cd about 1.05 at Re about 7e4) within 15%. Not yet: internal flow, ground effect, transient and compressible flow.

**Implementation (`@optimize`).** `@optimize` modules are supported. Their design variables are `choose` constants (Section 9.11), and `daponte resolve` is the optimization job that records every evaluated candidate. Besides `grid(step:)` and `list`, a range accepts `random(samples:, seed:)`: both ends plus seeded uniform samples, with the seed recorded. It also accepts `golden(tolerance:)`: golden-section refinement down to the tolerance, which assumes one minimum in the range, says so in its record, and treats infeasible candidates as worse than any feasible one. Each method's report says what its result is: the best evaluated grid point, the best sample, or a local optimum within the tolerance. None claims a global optimum. Multi-variable joint optimization is not in this slice; separate `choose` constants are resolved one after another.

Optimization declares variables, allowed ranges/discrete choices, objectives, constraints, and an evaluation budget. Every candidate receives a distinct model revision. Failed geometry, unsupported manufacturing, or failed physics evaluation remains a classified failure; do not convert failures to an arbitrary favorable objective.

Report the best evaluated feasible candidate, search method, seed where applicable, budget, and constraint evidence. Claim global optimality only when the selected algorithm supplies a valid certificate under the stated assumptions. Local search and sampling do not establish it.

**Implementation (`@test`).**

- **Test constants.** Inside `@test` modules, `std.test` (and `std.analysis`, with the same rules) build test constants:
  - `t.expect(condition, "why")`;
  - `t.near(actual, expected, within:)`;
  - `t.at_most(value, limit)` and `t.at_least(value, limit)`;
  - `t.margin(required:, available:, at_least:)`, which compares available ÷ required with the needed factor.
- **Outcomes.** Each result is pass, fail or unknown.
  - A toleranced argument needs `method: "worst_case_linear" | "rss" | "interval"` (`TEST_METHOD_REQUIRED`, `TEST_METHOD_INVALID`; spec 6.8). The whole band is compared: entirely within the limit passes, entirely outside fails, and a band straddling the limit is unknown.
  - Limits and expected values must be single values (`TOLERANCE_DROPPED`).
- **`daponte test [FILE | PACKAGE]`.**
  - It evaluates each test on its own and reports failures and unknowns (`-v` lists passes too). An evaluation that is inconclusive (`SOLVER_INCONCLUSIVE`, `EVAL_BUDGET_EXCEEDED`, an unresolved choice) is unknown; any other evaluation error is a failure with its code.
  - It exits 1 on any failure, unknown result, or file that does not check, and says that unknown is not a pass.
  - A package run covers its source root and `tests/` folder.
  - `daponte package check` runs the same tests.
- **Not yet.** Model-fidelity statements for analyses (deflection needs a structural model) arrive with the structural and dynamics analyses (roadmap items 44 and 55).

### 9.6 Simulation and scenarios (`@sim`)

A simulation job includes robot revision, environment, initial state, controller/task description, engine version, integrator, time step, solver settings, contact/actuation models, random seeds, and selected logging streams.

Backend adapters must explicitly map units, joint conventions, frames, inertias, actuator inputs, contact parameters, and supported constraints. Missing semantics are errors or explicitly accepted approximations. A visually correct robot is not sufficient evidence that its physics export is correct.

MuJoCo is a candidate reference backend. Its XML documentation states that the engine does not fix a physical unit system and that MJCF has angle conventions with exceptions. Therefore the adapter should normalize physical values, set angle interpretation explicitly, and handle exceptions per attribute rather than assuming one flag converts every angular field. [MuJoCo XML reference](https://mujoco.readthedocs.io/en/stable/XMLreference.html)

Scenarios supply initial conditions and disturbances. Randomized scenarios record distributions, correlations, seeds and sample counts. A scenario sweep establishes results for its tested cases; stronger robustness claims require stronger analysis.

**Implementation (`std.scenario`, inside `@sim`).** `scn.uniform(low, high)` and `scn.normal(mean, sigma)` are typed distributions over a quantity; mismatched units are refused. `scn.sweep(path, kp:, samples:, seed:, payload:, start_offset:, friction:, max_torque:)` runs `sim.run` once per sample. Each sample draws the payload, a starting offset for each joint (the robot begins off the plan) and the joint friction independently. It reports the tracking error's `.worst`, `.mean` and `.p95`, `.worst_case` (which sample, with its drawn values), and `.sampled`, which states the sample count, the seed, every distribution, that draws are independent (no correlations modelled), and that the results hold for these samples only. The same seed gives the same sweep.

**Implementation (M3 slice).** `std.sim` is available inside `@sim` modules when MuJoCo is installed. The adapter writes MJCF with SI units, `angle="radian"` and gravity −9.80665 m/s² on z, all stated in the file. Its approximations are listed in every simulation diagnostic: point-mass links, ideal position servos with damping 0.5 N·m·s/rad and rotor inertia 0.002 kg·m², and no contacts.

- `fk_agreement(robot, q)` returns the distance between MuJoCo's tool site and Da Ponte's forward kinematics at the same angles (spec B03).
- `hold(robot, q, duration:, kp:, max_torque:, payload:)` commands a pose, simulates it under gravity with the given servo stiffness and torque limits, and returns how far the tool sagged.
- `daponte build` writes each public robot as `<name>.xml`.

A passing hold test shows the modelled servos can hold the modelled arm. It does not establish that the physical arm can.

**Implementation (runs).** `sim.run(path, kp:, max_torque:, payload:, friction:, obstacles: [zones], contact_friction: 0.8, settle: 0.5 s)` puts a controller in the loop. Until `@control` exists, the controller is a position servo per joint that follows the trajectory's commanded joint values at every 1 ms step. Joint friction is MuJoCo's Coulomb `frictionloss`. Keep-out boxes given as `obstacles` become solid geometry: link capsules collide with them but not with each other, with the stated friction coefficient. The result reports `.tracking_error` (the largest distance of the simulated tool from the commanded FK), `.final_error` after settling, `.max_effort` per joint, `.contact` (the first contact, or "none"), `.engine` (MuJoCo version and step), and its assumptions. `daponte build` writes a run as `<name>.trace.csv`: a header with the engine, the recording interval and every assumption, then time, joint values, tool position and actuator efforts every 10 ms. Obstacles must be in the robot's base frame (`FRAME_MISMATCH`). Revolute joints only in this version. `kp:` (in `sim.run` and `sim.hold`) is one stiffness for every joint, or a list with one per movable joint (`ARGUMENT_COUNT` when the count is wrong): a servo behind an n:1 transmission is n² times stiffer at the joint. A rotational stiffness has the type `RotationalStiffness` (torque per radian).

### 9.7 Sensors, perception, estimation, maps and navigation (`@sensor`, `@navigate`)

Sensor interfaces define measurement type, frame, clock, timestamp origin, nominal rate, latency model, validity conditions and calibration. Sensor dropout, stale samples and saturation are explicit states.

**Implementation (`std.sensor`, inside `@sensor`).** `sensor.define(name:, range: [low, high], clock:, rate:, latency:, sigma:, calibration:)` describes a sensor. The range fixes the measured quantity and its validity limits, the clock is a declared `clock`, the rate a frequency, and sigma must be in the measured quantity's units. `sensor.recording(sensor, file:, column:)` reads a logged stream: a CSV with `t_s` on the sensor's clock and one column in SI units. Empty or `missing` cells are kept as missing, never filled in, and the file is a build input. `sensor.at(stream, timestamp(t, clock:), max_age:)` treats a sample taken at s as available from s + latency. It returns `ok(Measurement)` (the value, its timestamp on the sensor's clock, the sensor, the calibration and sigma) or `err(...)` naming the state: `dropout` (nothing available yet), `stale` (the newest reading is older than `max_age`), or `saturated` (a value at the edge of the range, whose true value is unknown). A missing cell falls back to the previous reading, and its age counts. A time on another clock is `CLOCK_MISMATCH`. `sensor.health(stream)` reports the observed against the nominal rate, dropouts (gaps over two sample periods), missing and saturated samples. Dropouts or a rate more than 10% off fail; missing or saturated samples alone are unknown.

Vision outputs identify their camera model, image geometry, frame, timestamp and confidence/uncertainty meaning. A detection score is not automatically a calibrated probability. Converting a pixel observation into a 3D pose requires sufficient geometry/depth information and calibration.

**Implementation (`std.vision`, inside `@sensor`).** `vision.camera(name:, width:, height:, fx:, fy:, cx:, cy:, k1:, k2:, frame:)` is a pinhole camera with Brown radial distortion, in the OpenCV convention (+X right, +Y down, +Z along the optical axis). Pixels are plain numbers. `vision.ray(camera, pixel: [u, v])` gives a `Direction` in the camera frame. A pixel alone is never a point: `vision.point_at(camera, pixel:, depth:)` needs the depth. `vision.project(camera, point)` maps back to pixels. A pixel outside the image is `VISION_PIXEL_OUTSIDE`, a point behind the camera `VISION_BEHIND_CAMERA`, and a point in another frame `FRAME_MISMATCH`. `vision.marker_pose(camera, corners: [4 × [u, v]], size:, score:, score_meaning:)` takes a square marker's detected corners (top-left, top-right, bottom-right, bottom-left), fits the planar homography, and gives `.position`, `.normal`, `.distance` and `.reprojection_error` (RMS pixels). A score must state its meaning (`VISION_SCORE_MEANING_REQUIRED`). `.probability` exists only when that meaning is `"calibrated probability"`; for a plain detector score it is an error before anything runs (`VISION_SCORE_NOT_PROBABILITY`). Finding markers in images needs a detector such as OpenCV, which is not part of this slice: corners are inputs.

Estimators identify the state representation, process/measurement assumptions, initialization, update rules and uncertainty representation. They reject incompatible units and frames; they cannot automatically correct an unobservable system merely because more samples are provided.

**Implementation (`std.estimate`, inside `@sensor`).** `est.kalman(streams: [...], model: "constant" | "constant_velocity", process_noise:)` runs a Kalman filter over recorded sensor streams, ordering readings by when they were taken and weighting each by its sensor's sigma. The state is Gaussian over the quantity (a random walk whose process noise is a rate) or over the quantity and its rate (process noise an acceleration). Wrong process-noise units are `TYPE_UNIT_MISMATCH`, naming what the model needs. Every stream must measure the same quantity on the same clock (`TYPE_UNIT_MISMATCH`, `CLOCK_MISMATCH`). The filter starts at the first reading with that sensor's variance, plus a stated broad prior on the rate (range per second); missing and saturated readings are skipped and counted. `est.at(estimate, timestamp)` predicts from the last update to that time and returns `ok(Measurement)` with sigma from the covariance, or `err` before any reading. `est.linear_model(states:, F:, H:)` checks a linear model's observability matrix and refuses one that cannot see some states, naming them (`ESTIMATE_UNOBSERVABLE`), since more data would not help. EKFs and frame-aware (3D) estimation are not in this slice.

Maps and navigation bind their frame, scale, environment revision, robot footprint and localization assumptions. These domains are later work and must not be required to complete the arm milestone.

**Implementation (`@navigate`).** `map.grid(frame:, resolution:, size: [x, y], revision:, obstacles: [map.box(center:, size:)])` is an occupancy grid in its own frame, with an environment revision. Obstacles in another frame are `FRAME_MISMATCH`. `nav.base(name:, wheel_radius:, track:, max_speed:, max_turn:, footprint:, localization:)` is a differential-drive base whose localization assumption is written down. `nav.route(map, base, start:, goal:)` runs A*, 8-connected without corner cutting, over the map inflated by the footprint radius, with the map edge counted as a wall, then shortens the path where the straight line is free. It returns `ok(route)` or an error that says why: the start or goal outside the map or too close to an obstacle, or no route on this map at this resolution, noting that a gap narrower than one cell could be missed. A route reports its length, clearance, map revision, footprint and localization assumption. `nav.drive(route, base)` simulates the base's kinematics (pure pursuit within its speed and turn limits) and reports the time, final error and largest deviation. It models no slip or sensing.

### 9.8 Calibration and inspection (`@measure`)

A calibration job specifies its measurements, parameters to estimate, objective, constraints, identifiability checks where supported, and validation procedure. Fitted parameters carry applicability and provenance. A fit that cannot distinguish relevant parameters must report that limitation.

Inspection compares measurements with specified features and tolerances under a declared measurement setup. Measurement uncertainty is reported separately from manufacturing tolerance. Results near a tolerance boundary require an explicit decision rule; a raw pixel difference is not a dimensional tolerance check.

Hardware calibration and inspection jobs require explicit device targets. Pure offline fitting from a saved dataset does not require a live device.

**Implementation.** `@measure` modules use `std.measure`. `meas.fit_offsets(robot, data: "cal.csv", joints: [...])` fits the listed joints' zero offsets to a saved dataset, offline. The CSV holds `q_<joint>_rad` for every joint plus the measured tool position `x_m, y_m, z_m`; the path is a literal tracked by builds, as for replay. The fit is Gauss–Newton on the forward kinematics. Before each step it checks that the data can tell the parameters apart; when two offsets move the tool the same way (or one does not move it at all) it stops with `MEASURE_NOT_IDENTIFIABLE`, naming them, instead of returning an arbitrary split. Each fitted offset carries a ±2σ band from the residual covariance, and the result records `fitted` provenance against the dataset, its RMS residual and its pose count. `meas.apply(robot, cal)` gives the robot with those zero offsets, used by FK, IK, collision checks and dynamics. Exporters do not yet write the offsets into MJCF or URDF. `meas.inspect(part.features.bore, dimension: "diameter", measured: measured(8.018 mm ± 0.004 mm, source: ...), rule:)` checks a measured size against the design's tolerance and keeps the measurement uncertainty separate. The rule is required. `"guard_band"` passes only when the whole uncertainty band is inside the specification, fails only when it is wholly outside, and is otherwise unknown. `"simple"` judges the measured value alone and says that it ignores the uncertainty. A size with no tolerance in the design is `INSPECTION_NO_TOLERANCE`.

### 9.9 Electrical and power (`@electrical`)

Electrical connectivity uses typed ports: voltage/current constraints, signal direction, reference ground where applicable, protocol and pin roles. A graph check can identify declared incompatibilities, but must not imply a complete circuit analysis unless the required electrical model was actually solved.

An optional `std.pcb` adapter may supply explicit board ports and mechanical views under Section 10.8. `std.electrical` owns system-level connectivity; `std.pcb` preserves the board tool's design identity and mapping. Neither may silently infer a firmware pin assignment from a connector label.

**Implementation.** `std.electrical`, inside `@electrical` modules, declares parts with named pins. `elec.pin(name:, kind:, …)` takes kind `power_out` (voltage, max_current), `power_in` (min, max, draw), `signal_out` (level), `signal_in` (max, optional min_high) or `ground`. A wrong field for a kind is `ELEC_PIN_INVALID`. Pin names are checked at compile time (`servo.pins.signal`, or `ELEC_PIN_UNKNOWN`). When a part is returned from a function typed `ElectricalPart`, its pins are checked when the program runs.

`elec.circuit(parts:, wires:)` forms nets and reports every problem at once:

- `ELEC_VOLTAGE_MISMATCH`: a supply outside a device's range, or a signal above a pin's maximum
- `ELEC_SIGNAL_TOO_WEAK`: a logic level below `min_high`
- `ELEC_OVERCURRENT`: the summed declared draw exceeds a supply's `max_current`
- `ELEC_DIRECTION`: two outputs on one net, power into a signal pin, or a signal into a power pin
- `ELEC_SHORT`: ground joined to a non-ground pin
- `ELEC_UNPOWERED`: a power input with no supply
- `ELEC_NO_COMMON_GROUND`: signal partners without a shared ground

`elec.converter(name:, input_min:, input_max:, output:, max_current:, efficiency:)` declares a regulator or BEC with pins `vin`, `out` and `gnd`. Its input current is computed from its output load, as output power divided by efficiency and the supply voltage, and resolved through chains of converters. A loop of converters is reported as `ELEC_CONVERTER_LOOP`. `elec.load(circuit, pin)` gives a supply's total draw. These are checks of declared values, not a circuit simulation.

Power analysis distinguishes electrical input, mechanical output, transient demand, average demand and stored energy. An energy budget requires a duty-cycle scenario; a peak current limit is not an energy capacity. Datasheet values must retain their operating conditions.

**Implementation (power budgets).** `elec.battery(name:, voltage:, capacity: 2200 [mA*h], max_current:, usable: 0.8)` is a power source that knows its capacity. `elec.phase("move", duration: 10 s, active: [parts], others: 0.1)` is one stretch of a duty cycle: active parts draw their rated `draw:` and every other load draws the stated fraction of its own. `elec.budget(circuit, source: pack.pins.out, phases: [...])` works out the source current in each phase, passing converter loads back through their efficiencies. It reports `.peak`, the time-weighted `.average`, `.cycle` length, `.energy` per cycle, and `.runtime`: `some(hours)` for a battery (usable capacity ÷ average current), `none` for any other source. `.report` lists every phase and states the runtime model: constant-current discharge, with no voltage sag, temperature or ageing effects. A phase peak above the source's limit is `ELEC_OVERCURRENT`, naming the phase. Impossible inputs are `POWER_BUDGET_INVALID`.

### 9.10 Recording, replay, and visualization (`@record`, `@sim`, `std.visualize`)

A recording includes model/controller/device revisions, clocks, sequence numbers, units, frames, calibrations, sensor inputs, commands and relevant initial state. Missing streams are recorded as missing. Log formats must be versioned and support incremental reading.

**Implementation (run logs, `@record`).** The format is `daponte.run-log/1`, written as JSON Lines so it can be appended during a run and read incrementally. The header records the run ID, the revisions (model, controller, device, calibration), the clocks, the initial state, and every stream with its kind (`measured`, `commanded`, `estimated` or `simulated`), SI unit, clock and frame. Each record carries its stream, a per-stream sequence number, the time on the stream's clock, and the value. An explicit `missing_from`/`missing_to` record marks a gap with its reason. A jump in sequence numbers is counted as lost records, never ignored. A partial last line from an interrupted writer is tolerated and reported. `import std.record as rec;` in a `@record` module gives `rec.load(file:)`, which reads the header when the program is checked (`RECORD_INVALID` for a malformed or revision-less header; streams known statically). It also gives `rec.trajectory(log, robot)`, which needs a `q_<joint>` stream for every joint and refuses a recorded gap or lost record rather than bridging it. `daponte build` writes every `sim.run` as a run log as well as a CSV, with the robot's content revision as its model revision. Because `record` is a reserved word, annotation names and import paths accept reserved words (`@record`, `std.record`; grammar rule `word_path`). An import whose path ends in one must be named with `as`.

Replay defaults to analysis or simulation. Exact physical replay is not promised; unobserved environment changes, nondeterministic computation and model mismatch limit reconstruction. Recorded timestamps must be distinguished from the replay clock.

**Implementation (`std.replay`, inside `@motion`).** `replay.load(robot, file: "runs/bench.csv")` reads a recorded run into a trajectory with the recording's own timing: waypoints at the recorded times, shifted to start at 0. The CSV has a `t_s` column and a `q_<joint>_rad` column for each joint; this is the format `daponte build` writes for `sim.run` traces, and `#` lines are comments. Every joint needs its stream. A missing one is `REPLAY_STREAM_MISSING`, naming it, and is never filled in. Times that do not increase and non-numeric cells are `REPLAY_INVALID`. The path is a text literal resolved against the source file. Inside a package with `[assets]` roots the file must lie in one of them, otherwise in the source's folder (`ASSET_OUTSIDE_ROOTS`; a missing file is `ASSET_NOT_FOUND`). The file's contents become an input of every declaration that uses it, so editing the recording invalidates cached builds. Replayed trajectories work with `tool_at`, `collision_check`, `retime` and `sim.run`.

Visualizations must show units, coordinate conventions, selected model revision, and the distinction between measured, commanded, estimated and simulated values. Rendering a path does not certify its executability.

**Implementation (`std.visualize`).** Any module may `import std.visualize as viz;`. `viz.plot(title:, unit: "deg", series: [...])` plots series against time. `viz.joint(path, "shoulder", kind: "commanded" | "simulated" | …)` samples a trajectory's joint, and its kind must be stated. `viz.stream(sensor_stream)` is measured data. `viz.log(runlog, "q_shoulder")` takes its kind from the log's header. A series whose quantity differs from the plot's unit is `TYPE_UNIT_MISMATCH` before anything runs, and an unknown unit is `UNIT_UNKNOWN`. `daponte build` writes each exported plot as an SVG whose axes are labelled with their units. Line style marks the kind of each series (solid measured, dashed commanded, dotted simulated, dash-dot estimated), and each legend entry names the revision it came from (robot content revision, sensor calibration, or a log's recorded revisions). Whenever a planned trajectory is drawn, the plot states that a drawn plan is not evidence the motion can be executed.

### 9.11 `choose` expressions

A `choose` expression leaves a design value open within declared bounds and states what makes one value better than another:

```dp
const forearm_length: Length = choose in 150 mm .. 250 mm
    minimizing physical.arm.peak_gravity_torque(joint: shoulder)
    subject to [
        motion.reachable(physical.arm, planning.cup_target),
        cad.fits_bed(parts.forearm, bed: printers.bench_printer)
    ]
    with (method: grid(step: 5 mm));
```

A discrete form takes a list: `choose in [catalog.servo_a, catalog.servo_b, catalog.servo_c]`.

**Resolution is a separate, explicit job.** Elaborating a `choose` never runs a search. `daponte resolve` runs an `@optimize` job for each unresolved or stale `choose` and records the result in `daponte.choices`, a committed file beside the manifest. Each entry records the chosen value, the method and its settings, the seed where applicable, the evaluation budget, every evaluated candidate with its constraint outcomes, and the content identity of all inputs the objective and constraints depend on.

Ordinary elaboration reads the recorded value. If an input identity has changed since resolution, the value is stale and the checker reports `CHOICE_STALE` with the changed inputs. The project can then re-resolve, or explicitly keep the stale value under an exploratory policy that remains labeled in every artifact. If no candidate satisfies the constraints, the result is `CHOICE_INFEASIBLE`, listing the closest candidates and which constraints they failed. A constraint that evaluated to `unknown` does not count as satisfied.

The recorded value is never written back into the source file (Section 16.4). Editors SHOULD show the resolved value and its evidence inline. The result is the best evaluated feasible candidate under the stated method; Section 9.5's rules on optimality claims apply. In particular, a grid search does not establish a global optimum between grid points.

`choose` is allowed in any module, but only where the value is a compile-time constant. The objective and constraints must be host-evaluable and must not have device effects.

**Implementation.**

- **Placement and settings.** A `choose` must be the whole initializer of a module constant (`CHOICE_PLACEMENT`). Settings are `method:` and `budget:` (default 1,000 candidates). A range uses `method: grid(step: …)`; without one it uses 20 equal steps, recorded as a default. A list uses `method: list`.
- **Typing.** The objective must be an untoleranced quantity or number; rank by `nominal`, `upper` or `lower` explicitly. Constraints must be `Bool`. The objective and constraints may refer to constants that depend on the chosen value; they get their own dependency owner, so this is not a cycle.
- **Resolution.** `daponte resolve FILE` builds the candidates. Grid points are written as a person would write them, so 0.15 + 2 × 0.01 is 0.17, not 0.16999999999999998.
  - For each candidate it re-evaluates the program with the constant set to it, then evaluates the objective and each constraint. A constraint that fails to evaluate is recorded as `unknown: CODE …` and is not satisfied.
  - Comparisons are exact, with no global epsilon (Section 6.7), so a constraint landing exactly on its boundary can fall either way in binary floating point. The record shows each candidate's outcome.
  - Several `choose`s resolve in declaration order, and each later one uses the earlier results.
- **The record.** `daponte.choices` (beside `daponte.toml`, or the entry file) is sorted, stable JSON. Each entry holds the value, direction, objective and constraint texts, method settings, budget, seed (none for grid and list), every candidate with its objective and per-constraint outcomes, and a content hash of every declaration the objective and constraints depend on, plus the `choose` itself.
- **Diagnostics.**
  - Over budget is `CHOICE_BUDGET_EXCEEDED`.
  - No feasible candidate is `CHOICE_INFEASIBLE`. It lists the three closest candidates, with each failed constraint and how far it misses ("off by 190 mm"), and records nothing.
  - Checking without a record is `CHOICE_UNRESOLVED`. A changed hash is `CHOICE_STALE`, naming the changed inputs.
- **Exploratory policy.** `daponte resolve --keep-stale` keeps stale values under the exploratory policy, which downgrades `CHOICE_STALE` to a labeled warning. Labeling in artifacts comes with artifact metadata (roadmap item 25).
- **Re-resolving.** `--all` re-resolves everything.
- **Not yet.** The `@optimize` methods beyond grid and list (roadmap item 56), and inline editor display (item 32), are later work.

### 9.12 Keep-out zones

A keep-out zone is a declared region that the robot, or a named set of its bodies, must not enter:

```dp
@motion module safety {
    import std.motion as motion;
    import std.cad as cad;

    export const table = motion.keepout(
        center: point(0 mm, 0 mm, -10 mm, frame: base),   // the zone's frame is the point's frame
        size: [600 mm, 400 mm, 20 mm],                    // axis-aligned box in that frame
        margin: 10 mm
    );
}
```

**Implementation (M3 slice).** `std.motion`, inside `@motion` modules, provides several operations:

- `joint_path(robot, start:, goal:, duration:, max_speed:)` interpolates linearly in joint space. A joint faster than `max_speed` is `MOTION_LIMIT`, and the help gives the minimum duration.
- `keepout(center:, size:, margin:)` declares an axis-aligned box. Its frame must match the trajectory's (`FRAME_MISMATCH`).
- `clear_of(path, zone, step:)` returns a Boolean, and `min_clearance(path, zone, step:)` returns a signed distance.
- `verify(path, zones: [...], step:)` returns the path or reports `KEEPOUT_VIOLATION` with the time, the link, the penetration depth, the joint angles and the sampling resolution.
- `tool_at(path, t)` gives the tool point at time `t`.

All checks sample each body's centre line every 5 mm and every `step` (default 5 ms) in time. Bodies are the fixed `pedestal` (from the base origin to the first joint) and, for each joint, the link it moves. Bodies are capsules: `mech.revolute(..., radius:)` and `mech.chain(..., base_radius:)` give their thickness, and clearance is measured to the capsule surface. A zone may list bodies that are meant to touch it, e.g. `ignore: ["pedestal"]` for the table the arm is bolted to. An unknown body name is `MOTION_INVALID`, and nothing is skipped silently.

**Offline checks.** A motion plan in scope of a keep-out zone is checked against it as part of the plan's verification report. The check states its method (Section 9.3): sampled configurations with a resolution, or a conservative swept-volume bound where a backend supports it. A violation reports the first offending time, the joint configuration, the body, and the penetration depth. A sampled check that finds no violation reports `pass (sampled)` with its resolution; it is not an unconditional guarantee.

**Implementation (collision checks).** `motion.collision_check(path, zones: [...], self_collision: true, step: 5 ms)` returns a test result for keep-out zones and self-collision. Self-collision measures the exact segment-to-segment distance between every pair of non-adjacent body capsules (neighbours share a joint and always touch). A body of zero length, such as a fixed joint with no offset that carries a mass, does not separate its neighbours: the bodies on either side of it count as adjacent. The planner uses the same pairs. A failure gives the time, the bodies and the overlap. A clean result says which method backs it. **pass (bounded)**: at every sample the clearance is larger than the furthest any body point could move before the next sample (the joint motion between samples × the reach bound), plus half the 5 mm centre-line spacing for zones, so the gap holds for the whole path under the capsule model. **pass (sampled)**: clean at every sample, with the sample count and spacing stated, explicitly not a guarantee between samples (B05). `motion.keepout_of(part, frame: base, margin:)` makes a keep-out zone from a CAD part or placed instance: the axis-aligned box that contains it, labelled as such. It is a conservative stand-in, not the part's exact surface.

**Workspace check.** `motion.keepout_reach(robot, zone)` reports whether any configuration within the joint limits can reach the zone. It is reported as `unreachable (proven)` only when the method supplies a bound; otherwise it reports `reachable` with an example configuration, or `unknown`.

**Implementation.** `motion.keepout_reach(robot, zone, samples: 2000, seed: 1)` returns a test result. It passes, as "unreachable (proven)", only when the zone lies beyond the reach bound: the sum of link lengths plus the thickest link capsule. It fails when a seeded sample puts any non-ignored body inside the zone, and names the body and the configuration. Otherwise it is unknown, which says the sampling proves nothing. The zone must be in the robot's base frame (`FRAME_MISMATCH`). `mech.workspace(robot, samples:, seed:, method:)` samples configurations uniformly within the joint limits. It reports `.max_reach` (sampled), `.reach_bound` (proven), `.lowest`/`.highest`, `.worst_deviation` (the largest tool-position tolerance band: per-axis `worst_case_linear` or `rss` half-widths combined as a radius), `.worst_at` (where that occurred) and `.coverage`, which states the sampling and that it is not exhaustive (spec 6.8). Sample counts are limited to 1–20000 (`EVAL_BUDGET_EXCEEDED`).

**Runtime enforcement.** A teleoperation or task target that would enter a keep-out zone is handled by the explicitly selected infeasible-target policy in Section 11.5: reject, hold the last valid target, or use a declared constrained projection. The event is logged. A deployment whose plans or teleoperation mapping fall in scope of declared keep-out zones MUST include the runtime check. Keep-out zones are an engineering check on the declared model. They do not replace physical safety measures such as an emergency stop, and the specification does not present them as a certified safety function.

## 10. Manufacturing, CNC, and PCB integration

### 10.1 Meaning of `@fabricate(process: cnc)`

The programmer specifies manufacturing intent in Da Ponte. The manufacturing backend produces a machine-specific program. A supported machine may still require G-code; the user need not author it manually. LinuxCNC's documented RS274/NGC-based language is a possible initial output dialect. [LinuxCNC G-code overview](https://www.linuxcnc.org/docs/html/gcode/overview.html)

The language must not promise that every CNC controller can execute Da Ponte source directly. Native execution on a custom controller would be a separate runtime implementation.

### 10.2 Manufacturing input contract

A valid manufacturing job requires:

- Target part revision and relevant features/tolerances.
- Stock geometry, material and initial placement.
- Machine identity/profile, axes, travel, supported operations and output dialect.
- Workpiece-to-machine transform and work-offset policy.
- Fixtures/clamps relevant to tool access and clearance.
- Tool geometry, holder model where checked, tool identification and compensation policy.
- Operation sequence, access direction, strategy, cutting parameters and required finish allowance.
- Appropriate clearance, tolerance and verification settings.

Some inputs can be supplied by named profiles. Missing inputs remain missing; CAD geometry alone does not determine a fixture, tool, feed rate or stable cutting process.

### 10.3 Manufacturing IR

Keep intent distinct from resolved paths and emitted controller code:

```text
ManufacturingPlan
  part_revision, stock, setups, fixtures, machine_profile
  operations[]: bore / drill / pocket / contour / face / ...
      feature_ref, tool_requirement, approach, depth, allowance, parameters

ResolvedToolpath
  plan_revision, selected_tools, segments, speeds, spindle_state
  coordinate_convention, compensation_policy, verification_report

MachineProgram
  toolpath_revision, postprocessor_identity, controller_dialect
  emitted_program, modal_state_contract, source_map, configuration_hash
```

Unsupported operations are rejected. A postprocessor must not approximate an unsupported operation by deleting it.

### 10.4 Initial supported operations

The first reference profile should support drilling/bore operations and planar contours/pockets accessible from a declared setup on a three-axis mill. Operation selection depends on implemented strategies and available tools. General freeform finishing, simultaneous five-axis cutting, turning and advanced probing are later capabilities.

The minimum profile must make output units, absolute/incremental positioning, active plane, work offsets, tool-length/radius compensation, arc convention, spindle/coolant behavior, and program end state explicit. These settings must match the selected controller dialect.

Tool radius compensation may be resolved in toolpath geometry or delegated to a supported controller feature; never apply both unintentionally. Tool length and work offsets must likewise have one documented ownership path.

**Implementation (M4 slice).** `std.cnc`, inside `@fabricate(process: cnc)` modules, is designed so a person can read the same plan three ways: in the Da Ponte source, on the setup sheet, and in the G-code.

- **Source.** The source declares `cnc.machine(name:, travel:, max_spindle:, max_feed:)`, `cnc.stock(size:, material:)` and the tools (`cnc.end_mill(number:, diameter:, flutes:)`, `cnc.drill_bit(number:, diameter:)`). It then lists named steps in order: `cnc.helical_bore(hole:, tool:, spindle:, feed:, pitch:)`, `cnc.drill(hole:, tool:, spindle:, feed:, peck:)` and `cnc.profile(tool:, spindle:, feed:, depth_per_pass:)`. Holes are named CAD features (spec 10.6 item 1), and the job rejects a step whose feature is not on the part.
- **Conventions.** G21/G90/G17/G54; X0 Y0 at the part centre and Z0 on the stock top; through-cuts 0.5 mm below the stock. Every step is a commented block naming its feature, tolerance and tool. Drilling uses explicit pecks, not modal canned cycles. Circular outline edges remain G2/G3 arcs.
- **Checks.** Before any program is emitted, Da Ponte checks that the part fits the stock, the stock fits the machine's travel, spindle speed and feed are within the machine's limits, the tools suit each operation, and no tool number is used for two different tools. Any failure (`MACHINING_SETUP_INVALID`, `MACHINING_TOOL_INVALID`) emits nothing.
- **Outputs.** `daponte build` writes `<job>.nc` and a `<job>.setup.md` setup sheet listing stock, origin, tools, steps, estimated time, tolerance warnings and what is not checked. An independent reader (`verify_gcode`) re-checks the modal setup, travel limits, arc consistency and comment nesting (B08).
- **Written by hand.** Plans are meant to be written without AI help, in roughly twice the time an AI would take, not ten times. A tool may carry its own `spindle:` and `feed:`, which its steps inherit. `cnc.holes(tool:)` machines every round feature of the part, choosing a helical bore for an end mill or pecked drilling for a drill bit. `cnc.stock_for(part, margin:, extra_top:, material:)` sizes the stock. `cnc.face(tool:)` flattens extra stock down to the part. Pitch, peck, pass depth and stepover default to stated fractions of the tool diameter, and every default used is printed on the setup sheet beside its step. A tool already in the spindle is not changed again. A missing speed or feed is `MACHINING_SETUP_INCOMPLETE`, with the exact text to add. `docs/CNC_GUIDE.md` is the human-facing reference.
- **Holding and finishing.** `cnc.profile(..., tabs:, tab_width:, tab_height:)` leaves tabs (defaults 5 mm wide, 1 mm high) on straight edges, spread evenly around the outline. Below the tab top the tool lifts over each tab with a commented `G1 Z` move. If the tabs do not fit, the error says how many fit and what to write. `finish:` leaves that much on the wall for the roughing passes, then cuts one full-depth finishing lap at the final size; both laps lift over the same tabs.
- **Tool length (one owner, spec 10.4).** `cnc.machine(..., tool_length_offsets: true)` emits `G43 H<n>` after each tool change, and the machine's tool table owns tool length. By default the machine has no tool table: Z0 is set with the first tool, and each later tool change pauses with `M0` so the operator can re-zero Z. The policy is printed in the program header and on the setup sheet.
- **Multiple setups.** `cnc.flip(about: "y")` (Y is the default; `"x"` is also allowed) stops the spindle and pauses with turn-over instructions. Later steps mirror the matching axis, so features keep their design names and positions. `cnc.stock_for(..., extra_bottom:)` puts stock below the part. The planner tracks the remaining thickness and which side the extra material is on: `cnc.face` removes only the extra on the current top, and through-cuts go to the bottom of the stock in the current setup. Stock still thicker than the part at the end of the plan is reported, with the step to add.
- **Not yet supported.** Pockets (they need CAD pocket features, roadmap Phase 6), fixture and clamp modelling, and controller dialect profiles are later work and are stated on the sheet.

### 10.5 Verification and failure behavior

Check modeled travel limits, approach/retract clearance, fixture/holder interference where supported, tool access, and stock-removal consistency. Report what is checked geometrically and what is not modeled, including cutting forces or chatter if absent.

A postprocessed output should be parsed or independently checked against the target dialect where feasible, then compared with intended path geometry and modal state. Generating syntactically valid G-code alone does not establish a correct machining plan.

Machine execution remains separate from compilation. This is a technical stage boundary, not a request to add repetitive confirmation prompts to every user interaction.

### 10.6 Reusing CNC information elsewhere

There are three supported directions:

1. Feature-driven reuse: the same named hole or profile supplies CAD geometry, mechanical datums and machining intent.
2. Operation-derived geometry: declared stock plus removal operations can produce a nominal result or material-removal approximation, with fidelity metadata.
3. Imported machine-program simulation: known stock, tools, setup, controller dialect and machine interpretation allow supported paths to be replayed against stock.

An arbitrary imported toolpath does not uniquely determine the original parametric CAD, design constraints, tolerances or intent. The tool must preserve that uncertainty instead of inventing recovered features.

**Implementation (pockets, dialects, checks).** `cnc.pocket(part.features.tray, tool, stepover:, depth_per_pass:, finish:)` clears a CAD pocket or slot. Rectangular pockets use concentric loops of the tool centre, circular pockets and slots use arcs, and both work from the inside out at each depth, down to the feature's floor (or through the stock when the feature goes through). With `finish:` the roughing passes leave that much on the walls, and one finishing lap at full size removes it. The tool plunges at the start point, so it must be centre-cutting. A tool wider than the feature is `MACHINING_TOOL_INVALID`. A polygon outline, or a top-face pocket after `cnc.flip()`, is `MACHINING_SETUP_INVALID`, and bores are refused before running. `cnc.machine(..., dialect: "linuxcnc")` adds `G40` and `G64 P0.01` path blending to the header. The default output also suits GRBL. The independent G-code check now follows modal state: a cutting move before any feed rate, or with the spindle off, is reported. Because every Da Ponte path is already a tool-centre path, any `G41`/`G42` in a program is reported as duplicate radius compensation (B09), so a hand-edited or post-processed program cannot shift the cut silently.

### 10.7 Other fabrication processes

`@fabricate(process: print3d)` provides validated geometry and a declared process profile to a supported slicer backend. Slicer/version/material/profile settings contribute to the job revision. `@fabricate(process: laser)` uses planar geometry, kerf, sheet properties and layout constraints. Both may share design features and fixtures with CAD and inspection, but require their own process semantics.

**Implementation (print3d).** `std.print3d` is available only in `@fabricate(process: print3d)` modules (`DOMAIN_CAPABILITY_REQUIRED` elsewhere). `p3.printer(name:, bed: [x, y, z], nozzle:)` describes the machine, and `p3.settings(material:, layer:, walls:, infill:, supports:)` the process. Materials are PLA, PETG, ABS, ASA, PA12 and TPU, each with typical temperatures and filament density. Infill is a fraction, so 0.25 means 25%. Layers thicker than 80% of the nozzle are refused. `p3.job(part:, printer:, settings:, max_overhang: 45 deg)` checks printability on the design as oriented. A part outside the build volume is `PRINT_TOO_LARGE`. Downward faces steeper than `max_overhang` from vertical that do not rest on the bed are measured as `.overhang_area` and named in `.report`, with a warning when supports are off. `daponte build` writes the part's STL, a slicer config generated from the job (`<name>.slicer.ini`), and G-code from PrusaSlicer's command line. It reports the slicer's estimated time and filament mass. The slicer's name and version are part of the build cache key, so upgrading the slicer rebuilds print jobs. Without PrusaSlicer (or `DAPONTE_SLICER`), evaluation still works and the build stops with `BACKEND_MISSING`.

**Implementation (laser).** `std.laser` is available in `@fabricate(process: laser)` modules: `laser.cutter(name:, bed: [x, y], kerf:)`, `laser.sheet(size: [x, y], thickness:, material:)` and `laser.job(parts: [...], sheet:, cutter:, spacing: 3 mm)`. Every part must be a flat slab exactly as thick as the sheet: a top face, a bottom face and vertical walls. Anything else (a pocket floor, a step, a chamfered or filleted top edge) is `LASER_NOT_PLANAR`, naming where, and a different thickness is `LASER_THICKNESS_MISMATCH`. The cut paths come from the top face. The outer contour is offset outward and each hole inward by half the kerf, so parts come out at design size. Parts are nested by shelf packing: tallest first, left to right in rows, each tried both ways round, with the spacing between them. The report calls this method not optimal and gives sheet utilization and cut length. Parts that do not fit, or a sheet larger than the bed, are `LASER_SHEET_FULL`. `daponte build` writes the nested paths as SVG (sheet-sized, in mm) and as ASCII DXF R12 polylines in mm.

### 10.8 Optional PCB integration

Product requirement: PCB integration is optional. Its purpose is to avoid retyping dimensions, recreating mounting geometry, and maintaining conflicting connector/pin descriptions. A robot using purchased controller boards MUST remain buildable without installing a PCB editor or designing a custom board. A simple purchased-board component with a mechanical envelope and typed ports is sufficient when it meets the project's needs.

`std.pcb`, used from an `@electrical` module, does not introduce a second schematic or board-layout language. The first supported path imports a versioned board snapshot from an established PCB tool. KiCad is the proposed first adapter: its documented CLI provides board geometry/manufacturing exports, schematic netlists, and design/electrical rule checks. Exact supported commands and formats depend on the pinned tool version. [KiCad CLI reference](https://docs.kicad.org/10.0/en/cli/cli.html)

#### 10.8.1 Workflows worth supporting

| Existing duplicated work | Shared information | Useful result |
|---|---|---|
| Retyping board size and screw positions in CAD | Board outline, thickness, mounting features and board frame | Enclosure cavity and standoffs reference the actual selected board revision |
| Moving a connector but forgetting the enclosure opening | Connector pose plus an explicitly supplied opening/clearance profile | Dependent cutout regenerates, or fails if its profile or reference is missing |
| Copying connector labels into wiring and firmware configuration | Explicit physical-pad, schematic-pin and device-interface mappings | System wiring and supported driver bindings use the same declared interface |
| Rebuilding a carrier board's mounting data for every robot | A component package containing board, geometry and electrical views | Reusable controller/carrier-board library with one revision identity |
| Losing track of which PCB revision an assembly uses | Source hashes, variant, mapping revision and selected device binding | Assembly/deployment compatibility checks identify mismatched revisions |

For the arm/glove project, begin with the actual controller or sensor board only if one of these problems occurs. A hypothetical future custom PCB is not a reason to delay the arm's first complete workflow.

#### 10.8.2 Ownership and source of truth

In the initial adapter, the PCB application owns schematic connectivity, board outline, footprint placement, routing, layers and PCB constraints. Da Ponte owns enclosure geometry, assembly placement, robot wiring between components, and runtime bindings. The snapshot is a derived immutable view, not a second editable master.

Every shared property has one declared owner. A future opt-in workflow MAY export an enclosure-driven outline or mounting constraint to the PCB tool when that saves work. It must define ownership, resolve conflicts explicitly, and produce a reviewable change; it must not claim arbitrary lossless two-way synchronization or overwrite routing to reconcile a mechanical edit. This reverse direction is excluded from the first PCB milestone.

#### 10.8.3 Board snapshot contract

A snapshot package contains a versioned manifest and content-addressed assets. Paths are relative to the package; absolute paths on one developer's computer cannot be the only reference. Payloads may be absent when a declared consumer does not require them, but absence MUST be explicit.

| Field group | Required meaning |
|---|---|
| Identity | Board definition ID, snapshot schema version, source-project identity, content hashes, selected assembly variant and adapter version |
| Source coverage | Exact source files, resolved library/model assets, configuration and export flags read by the adapter; unresolved external inputs listed |
| Frame | Board-local origin, axes, units, reference plane and top/bottom convention; assembly placement is supplied separately by each instance |
| Geometry | Outline loops/cutouts, board thickness or stackup-derived thickness, model asset references, dimensional tolerance and completeness |
| Mechanical features | Stable mounting-feature IDs, positions, hole kinds/dimensions, connector frames, and separately declared cable/connector clearance envelopes where supplied |
| Electrical mapping | Symbol instance/pin, footprint instance/pad, net identity, exposed component port and optional device/firmware binding as distinct fields |
| Variant | Populated/unpopulated components and substitutions; one explicit resolved selection, even if only a default variant exists |
| Checks | Rule-check reports with tool/version, input revision, rule configuration, severity, exclusions and coverage; `not_run` distinguished from `pass` |
| Derivation | Export/import transforms, simplifications, inferred versus authored values, timestamps where relevant and diagnostics |

Stable source IDs, such as tool-provided UUIDs, SHOULD be preserved where available. Human-readable designators remain labels, not sole persistent identities. Where the source lacks stable IDs, require an authored mapping and detect ambiguity. A renamed connector or renumbered pad must not silently attach to a different runtime signal.

A STEP model supplies geometry; it does not by itself supply a schematic netlist, pin functions, voltage limits, connector mating direction or MCU pin assignment. The electrical interface needs explicit source data or authored metadata. A two-dimensional footprint courtyard is not automatically a complete three-dimensional clearance envelope. Missing component models or cable space must produce unknown coverage for the affected clearance check, not a claim that the assembly fits.

Treat layer-side mirroring, board coordinate direction and model-placement offsets as explicit adapter conversions. The canonical imported frame remains right-handed. Snapshot geometry is expressed in the board-local frame; each assembly instance supplies its own `Transform<BoardFrame, AssemblyFrame>`. A reusable snapshot MUST NOT bake in the placement of one particular robot assembly. Test an asymmetric fixture with top- and bottom-mounted components; symmetric rectangles are insufficient to catch reversed axes. Approximate board/component mass may be supplied with material/stackup assumptions or measurement provenance; a geometric export alone does not establish accurate assembled inertia.

#### 10.8.4 Refresh and evaluation stages

The first implementation uses a deliberate two-step flow:

1. An explicit offline adapter job reads the PCB project and creates a snapshot in a derived-output directory. It records all inputs and never changes the source PCB project.
2. A Da Ponte build imports that existing snapshot as a declared immutable input. Geometry, assembly, electrical and device consumers validate its required views and revision before use.

Snapshot refresh is not a hidden import-time side effect. When the source project is available, compare its relevant input hashes to the snapshot before claiming currency. A stale snapshot requires refresh or deliberate use of a named historical revision; silent fallback is forbidden. A distributed component package may intentionally contain only a pinned snapshot. It remains reproducible as that snapshot, but cannot claim comparison against an unavailable newer source project.

The proposed `std.pcb` API has these contracts; spelling can be frozen with the adapter before implementation:

| Operation | Input → output | Stage and failure contract |
|---|---|---|
| `load_snapshot` | Declared snapshot asset → `BoardSnapshot` | Elaboration reads only declared local assets; missing assets, unsupported schema or invalid hashes are diagnostics |
| `mechanical_view` | Snapshot + explicit completeness requirements → `BoardMechanicalView` | Pure derivation; preserves feature IDs, frame and approximation metadata |
| `electrical_view` | Snapshot + explicit exposed-port mapping → `BoardElectricalView` | Pure derivation; rejects ambiguous/missing required pin mappings |
| `check_clearance` | Mechanical view + assembly + clearance policy → `Job<ClearanceReport>` | Host evaluation; reports checked, failed and unknown regions separately |
| `refresh_snapshot` | Declared PCB project assets + pinned adapter/export configuration → `Job<BoardSnapshot>` | Explicit offline preprocessing; output must be resolved before a later elaboration imports it |

**Implementation (snapshots, consumer side).** A snapshot is a folder holding `snapshot.json` (schema `daponte.board-snapshot/1`: board ID, adapter, variant, source files with their SHA-256, frame, thickness, outline and cutout loops, mounting features with stable IDs and UUIDs, components with side, pose, model and pads, rule-check reports) plus its assets, each listed with a SHA-256. `pcb.load_snapshot(file: "boards/ctrl/snapshot.json", pinned: false)`, in `@electrical`, reads the manifest when the program is checked, so mounting IDs and component names are known statically. The manifest and every asset become build inputs. At evaluation it verifies integrity before anything is consumed: each asset is inside the package and matches its digest, otherwise `PCB_SNAPSHOT_INVALID` (PCB13). It then decides currency against the declared source files when they are present: `current`, or `PCB_SNAPSHOT_STALE` naming the changed files. `pinned: true` accepts that deliberately and labels the snapshot `historical (pinned)`; without the sources, currency is `unverified` (PCB06). Loading never looks for or runs a PCB tool (PCB08, PCB11). The frame is millimetres, right-handed, with +Z out of the top side. Top-side components sit at z = thickness and bottom-side ones at z = 0, with rotation counter-clockwise seen from the top (PCB03). `cad.board(snapshot)` builds the bare board as a part, extruding the outline minus its cutouts and cutting each mounting hole as a feature named by its stable ID. A reference to a hole the board no longer has is therefore a compile-time `FEATURE_REFERENCE_INVALID`. Board parts place like any other: two instances share one definition (PCB15), and a rotated placement moves features once (PCB20).

**Implementation (refresh).** `daponte pcb refresh board.kicad_pcb --out boards/ctrl --board-id ctrl` is the offline job. It reads KiCad's S-expression board file directly, so geometry and mapping need no KiCad install. It takes the thickness, the Edge.Cuts outline and cutouts (polygons, rectangles and chained lines; arcs and circles are refused with `PCB_COVERAGE_INCOMPLETE`), mounting holes (MountingHole footprints, or footprints with only unplated holes) with their UUIDs, and components with side, pose, UUID, pads and nets. 3D models are copied in as hashed assets, and a missing model is noted as incomplete clearance coverage. The conversions are stated in the manifest's `derivation`: KiCad's downward Y becomes the board frame's upward Y, rotations stay counter-clockwise from the top, and bottom-side parts face −Z. The design rule check runs through `kicad-cli` when installed and is otherwise recorded as `not_run`, never as a pass. The source is only read (PCB07). The new snapshot is assembled in a temporary folder, validated for integrity and currency, and only then swapped in; any failure leaves the previous snapshot byte-for-byte intact and reports that nothing was published (PCB12). After a source change, consumers refuse the stale snapshot until it is refreshed, and the refreshed geometry flows to dependents with incremental and clean builds agreeing (PCB01).

**Implementation (consumers).** `pcb.electrical_view(snapshot, ports: [pcb.port("uart_tx", component: "J1", pads: ["2"]), ...], revision: "mapping-2026-11-20")` is the authored mapping, with its own revision identity. A component missing from the snapshot is caught statically, and a renamed part never attaches silently. A missing or renumbered pad is `PCB_PIN_MAPPING_INVALID`, listing the pads that exist (PCB05). So is a component with geometry only, since the mapping is never inferred from a 3D model (PCB10). Several pads sharing one number are one logical terminal; one port spanning several nets is refused as unsupported (PCB17). `pcb.binding(view, port:, mcu:, pad:, signal:)` is a device binding: the MCU pad must carry the port's net. When the board moves that net to another pad, the binding fails, says where the net now goes, and is never reassigned automatically (PCB14). `pcb.require_checks(snapshot, ["drc"], policy: "required" | "exploratory")` reads the recorded rule-check reports. A completed run with error violations fails and lists them (PCB09). Under the required policy, `unknown` or `not_run` fails; under the exploratory one it is `unknown` and labelled unverified (PCB18). `pcb.clearance(snapshot, enclosure)` checks each component's authored clearance envelope (`envelope: {size: [x, y, z]}`, a box at the component's pose and side) against the enclosure part. It reports collisions and components lacking data separately: a collision fails, and missing data alone is `unknown`, never a pass (PCB04, PCB16). `cad.opening(snapshot, "J1", facing: "+x", width:, height:, depth:, offset:)` is an authored enclosure opening at the connector's pose. The facing direction is authored, never guessed, so a moved connector moves its opening (PCB02). Builds treat the manifest and assets as inputs of every dependent declaration. A mapping-only change therefore rebuilds the electrical consumers, and also the mechanical ones, conservatively, with identical results to a clean build (PCB19).

No job output becomes an ordinary elaboration value while still unresolved. The initial two-step workflow avoids a dependency cycle between exporting the board and constructing the enclosure. A later build system may automate stage boundaries only while preserving the same explicit dependencies.

#### 10.8.5 Checks and manufacturing limits

Schematic editing, component placement, trace routing, PCB-specific design/electrical rule checking and fabrication export stay with the PCB application. Da Ponte may request and attach those results. The adapter must interpret the report and configured failure conditions; process completion alone does not prove the board passed. It must record excluded checks and preserve source files unchanged.

Rule-check success means the selected checks passed under the selected rules. It does not prove circuit function, signal integrity, electromagnetic compatibility, thermal behavior or motor-current capacity. Add specialist analysis only with a justified use case and a suitable model/backend.

Gerber and drill artifacts are PCB fabrication outputs. They do not automatically become a valid `@fabricate(process: cnc)` milling job: milling additionally needs stock, tooling, fixture, machine setup and a supported process interpretation. A board snapshot can share its outline and mounting features with a mechanical manufacturing job without pretending that copper artwork is a general robot toolpath.

The initial PCB scope excludes an autorouter, replacement schematic editor, generic circuit simulator and automatic firmware generation from net names. New capabilities require an observed workflow benefit, a defined contract and independent validation.

#### 10.8.6 Benefit and release gate

Before implementing the optional adapter, document one real board/enclosure or board/wiring revision that currently requires duplicate edits. Demonstrate that the adapter removes those edits or catches a reproducible mismatch, and compare setup/maintenance effort with the saved work. If importing a purchased-board envelope and manually declaring a small fixed interface is simpler, use that path.

Mechanical snapshot support can follow M2 when needed. Pin/interface integration follows the electrical/device contracts it consumes. PCB support is not a prerequisite for M3, M4 or M5. Each later PCB capability must justify itself separately; adding `std.pcb` to the standard library does not authorize a mandatory PCB subsystem.

#### 10.8.7 Electrical mapping and firmware boundaries

A board interface is an explicit chain of identities, not a collection of matching labels:

```text
component instance / exposed port
    → schematic symbol identity / pin identifier
    → footprint identity / physical pad identifier
    → board net identity
    → declared device signal
    → optional firmware target / peripheral binding
```

Each arrow represents a declared or source-supported relationship. A mapping may be partial when the consumer requires only a mechanical view; an electrical or device consumer MUST reject missing relationships that its operation requires. Not every exposed port needs a firmware endpoint: power, ground, passive signals, and external connections remain valid without one.

**Implementation (harnesses, in `std.electrical`).** `elec.connector(name:, family:, gender: "plug" | "receptacle", contacts:, rating:)`, `elec.mate(a, b)` and `elec.cable(name:, from:, to:, map: [[1, 1], [2, 3], ...], rating:)` describe a wiring harness; a cable's `map` pairs contact numbers at its two ends explicitly. `elec.link(from: pin, to: pin, enter: elec.contact(J1, 1), exit: elec.contact(J2, 1))` is a wire routed through the harness. The circuit (`mates:`, `cables:`) traces the entry contact through each mate (same position) and cable (its mapped conductor) and requires it to arrive at the declared exit. A crossed or partly mapped cable is `ELEC_MAPPING_MISMATCH`, saying where the contact actually arrives. A fan-out (one contact to several) is refused for a link. Mates must share family and contact count and have opposite genders (`ELEC_CONNECTOR_MISMATCH`). The current a link carries (the draw of its power input) is checked against every contact and conductor on its path, and the weakest is named. Labels are never compared: only the declared chain counts.

The mapping contract MUST distinguish physical connector position, manufacturer contact numbering, schematic pin number, footprint pad number, MCU package pad, and firmware-visible signal name. Equal text is not evidence that these identifiers denote the same object. The adapter MUST preserve supported one-to-many relationships, such as multiple pads connected to one logical terminal, rather than silently discarding all but one pad. Unsupported mapping cardinality is a diagnostic.

System checks use declared signal direction, protocol, voltage limits, reference connections, and applicable operating conditions. Unknown limits remain unknown. Net connectivity does not by itself establish polarity, current capacity, protocol compatibility, peripheral availability, or timing. Intentional exceptions require a scoped explanation and remain visible in the report.

A driver binding MAY consume validated mapping data to populate an already defined configuration interface. It MUST NOT invent pin modes, alternate functions, pull resistors, startup states, or motor-enable behavior from a net name. Those choices belong to an explicit, target-specific device contract. A board revision that preserves connector labels but changes the underlying pad mapping MUST trigger compatibility revalidation.

#### 10.8.8 Status, integrity, and dependency semantics

A snapshot and its reports MUST track these independent dimensions:

| Dimension | Allowed interpretation |
|---|---|
| Integrity | Referenced assets are present and match their recorded digests, or validation fails |
| Currency | `current` against available declared source inputs; `stale` against changed inputs; or `unverified` when source comparison is unavailable |
| Selection policy | Track a declared source revision, or consume an explicitly pinned historical/distributed snapshot |
| Coverage | Required geometry, interfaces, and check scope are complete, partial, or unavailable |
| Check outcome | `pass`, `fail`, `unknown`, or `not_run`, with evidence and applicable policy |

These dimensions MUST NOT be collapsed into one success flag. A historical snapshot can have valid integrity and reproducible outputs without being current. A rule-check report can pass its declared scope while an enclosure-clearance report remains unknown. A report with both a collision and missing geometry records the known failure and the incomplete coverage; uncertainty MUST NOT hide a demonstrated violation.

A required check is satisfied only by `pass` within its declared scope. `unknown` and `not_run` do not satisfy it. Projects MAY permit incomplete information for exploration through an explicit policy, but the resulting artifact MUST retain that limitation and MUST NOT be relabeled as verified. Rule exclusions and accepted violations remain separately recorded.

The build graph SHOULD distinguish mechanical geometry, electrical mappings, rule-check configuration, and presentation-only data. A mounting-hole change invalidates dependent supports and relevant clearance checks. A mapped-pad change invalidates wiring and device compatibility. A report-format change alone need not regenerate enclosure geometry. The first implementation MAY invalidate more conservatively, provided it remains correct; every finer-grained optimization requires comparison with a clean rebuild.

Snapshot refresh MUST validate input coverage and output integrity before atomic publication. A failed, canceled, or interrupted refresh leaves the last successful snapshot intact and reports that no new revision was published. The producer MUST reject asset references escaping the declared package/dependency roots and MUST NOT execute commands embedded in an imported snapshot. Native adapter execution remains an explicitly installed capability under Section 14.4.

#### 10.8.9 Minimal end-to-end acceptance fixture

The optional integration MUST include one synthetic, self-contained board fixture before testing an actual project. Its purpose is to establish reproducible semantics, not to claim hardware validation.

The fixture package contains:

- The declared PCB source assets and pinned adapter configuration for producer-side refresh tests.
- A distributable snapshot with a non-symmetric outline, an internal cutout, explicit thickness, stable mounting-feature IDs, and top- and bottom-side component placements.
- One exposed connector with a separately authored enclosure-opening profile and cable-clearance envelope.
- An explicit pin mapping and a target-specific device-binding contract, each with independent revision identity.
- A nominal enclosure assembly, required-check policy, and independent expected coordinates for mounting and connector references.
- Mutation inputs and expected diagnostic codes for a moved hole, moved connector, removed model, changed pad mapping, stale source, and failed refresh.

The consumer-side workflow is:

1. Load and validate the pinned snapshot without invoking a PCB application.
2. Construct the board mechanical view and place it as an assembly instance.
3. Derive mounting and enclosure features from named references; use authored clearance profiles rather than guessed connector dimensions.
4. Construct only the electrical view required by the selected wiring or device consumer.
5. Evaluate the requested fit and interface checks, preserving scope, evidence, and unknown coverage.
6. Refresh explicitly after a source revision, then rebuild the affected consumers and compare their results with a clean build.
7. Build the unchanged core arm project in an environment without PCB tools and confirm that no PCB discovery or invocation occurs.

The adapter's release evidence MUST include the removed duplicate edits or caught mismatch, the complete mutation results, source-preservation checks, and the exact supported tool/schema versions. A screenshot of a board inside an enclosure is not sufficient acceptance evidence.

## 11. Runtime, controllers, and physical devices

### 11.1 Runtime architecture

Separate host planning/evaluation from time-sensitive device control. The first robot runtime may use one supported host/controller configuration; universal MCU and operating-system support is not an initial requirement.

A controller consumes typed observations and targets, maintains explicit state, and produces typed commands. Its deployment declares period/rate, expected input age, output validity interval, fault behavior and required capabilities.

The simulator and physical adapter should implement the same controller-facing interface where feasible. They can have different timing, actuator and sensor models; interface compatibility is not a claim that their behavior is identical.

### 11.2 Real-time profile

For code claimed to run in a bounded control loop, reject unsupported dynamic allocation, unbounded loops, recursive calls, blocking filesystem/network operations and host-only solver calls. Drivers expose their own timing contract. A source-level rate declaration does not prove the complete system meets its deadline.

Release qualification needs measured execution-time distributions and deadline-miss behavior on the selected target, plus any stronger analysis available. Label a measured timing budget as measured; do not call it a formal worst-case bound without justification.

**Implementation (`@control`).** A controller is a module `@control(rate: 500 Hz, max_input_age: 20 ms)` that exports `initial` (its state, a record) and `fn tick(state: State, input: Input) -> Step`, where `Step` is a record with a `state: State` field plus the outputs; anything else is `CONTROL_TICK_INVALID`. Both arguments must be literals (`CONTROL_INVALID`). With `max_input_age`, the input record needs an `age: Time` field and the module must export `fn on_stale(state: State) -> Step`, the explicit response to old input (`CONTROL_STALE_UNHANDLED` otherwise). The real-time profile applies to `tick`, `on_stale` and every function they reach: a function that can call itself is `CONTROL_RECURSION`; a loop whose bound is not built from literals and constants is `CONTROL_LOOP_UNBOUNDED`; a domain operation is `CONTROL_HOST_CALL`; and anything the device IR cannot represent (text, host values) is `CONTROL_NOT_COMPILABLE`, reported where the cause is. Functions the tick does not reach are unrestricted. `control.run(inputs: [...])` runs one tick per input on the host, from `initial`, calling `on_stale` for inputs older than `max_input_age`, and returns the steps. `daponte compile` and firmware targets emit a `<module>_controller` C++ struct with `rate_hz`, `period_s`, the state and `step(input)`; a test runs it under g++ and matches the host run step for step. The rate is a request to the target: nothing here measures or proves timing on a device.

### 11.3 Scheduling and communication

Define deterministic ordering for tasks with equal logical timestamps within one runtime. Cross-process/device communication uses explicit timestamps and clocks. Queue behavior must specify bounded capacity, overwrite/drop/backpressure policy, and how stale commands are handled.

High-rate control should consume a declared target representation. A slower planner or glove interpreter can update that target through a typed channel. It should not block the controller while performing CAD operations or a slow optimization.

### 11.4 Device and driver interfaces

An actuator interface should declare supported control modes, command units, feedback quantities, limits, timing, addressing, fault states, and calibration requirements. Device binding maps this interface to an installed instance and a driver implementation.

Driver failures, disconnected devices, stale measurements and rejected commands are explicit runtime events. Each controller/task target declares its response. The first arm configuration must provide a concrete fault-response policy rather than inheriting an unspecified generic default.

**Implementation (`@device`: `std.driver`, `std.device`).** Actuator interfaces are `drv.pwm_servo(name:, pulse: [shortest, longest], range:, rate:, max_speed:)`, `drv.bus_servo(name:, protocol:, resolution:, range:, rate:)` and `drv.stepper(name:, steps_per_rev:, microsteps:, range:, rate:, ratio:)`. Each reports its control mode, command units, range, rate and calibration need. `device.bind(joint:, actuator:, channel:, zero:, direction: 1 | -1)` maps a robot joint onto an actuator channel; the zero offset is required. `device.fault_policy(disconnected:, stale:, rejected:, driver_error:)` requires a response for every event, so there is no generic default: `"stop"` (disable every output) for disconnection and driver errors, `"hold"` or `"stop"` for stale input and rejected commands (`DEVICE_FAULT_POLICY_INVALID` otherwise). `device.system(robot:, bindings:, faults:)` checks that every movable joint is bound once to a joint the robot has (`DEVICE_BINDING_INVALID`), that no driver channel is used twice (`DEVICE_CHANNEL_CONFLICT`), and that each joint's limits map inside its actuator's range through the direction and zero (`DEVICE_LIMIT_MISMATCH`). `device.command(system, q)` returns `ok` with driver-native values (pulse widths in µs, bus ticks, step counts) or `err` naming the rejected joint and the policy's response. All of this runs on the host; checking or evaluating a `@device` module never opens a port. Driver code on a board, disconnection detection and the runtime `INPUT_STALE` event come with the on-chip build (roadmap item 78). Revolute joints only.

### 11.5 Teleoperation contract

Glove processing needs a calibrated mapping, coordinate conventions, scaling, filtering, input validity, clutch/enable behavior, and target limits. Robot retargeting handles the difference between human movement and the arm's available degrees of freedom.

When an operator requests an infeasible movement, the behavior must be selected explicitly: reject, hold the last valid target, or use a specified constrained projection. A projection must be visible in telemetry; do not silently represent it as the exact requested motion.

**Implementation (`@teleop`, `std.teleop`).** `tp.channel(name, raw: [r0, r1], value: [v0, v1], valid: [lo, hi])` calibrates one glove channel linearly through two points (`TELEOP_CALIBRATION_INVALID` if they coincide). The value is an angle or a plain number such as a clutch, and readings outside the valid raw range (by default the calibrated one) are invalid input. `tp.glove(name:, calibration:, channels:, smoothing:)` carries the calibration revision; `smoothing` is the weight of each new reading, with 1 meaning none. `tp.retarget(glove:, robot:, joints:, clutch:, infeasible:, keepouts:)` needs every movable joint mapped exactly once, by `tp.follow(joint, channel:, scale:, offset:)` (the coordinate convention, written out) or `tp.fixed(joint, at:)`, and the infeasible-target policy named: `"reject"` (stop sending until the clutch is released and engaged again), `"hold"` (keep the last valid target) or `"clamp"` (project onto the joint limits, recorded as `projected`). A keep-out cannot be clamped away, so it is held or rejected. Anything else is `TELEOP_MAPPING_INVALID`. `tp.rehearse(map, frames: [[raw, ...], ...], rate:)` runs the mapping on recorded or written readings and gives each frame a status: sent, projected, held, rejected, invalid or disengaged. Keep-outs are checked at the tool point. `daponte build` writes a rehearsal as a run log with `target_<joint>` streams and the glove's calibration revision, ready for `daponte teach`. Rehearsal uses no device.

### 11.6 Deployment compatibility

A deployment bundle names the controller/task artifact, robot revision, required driver versions, installed device bindings, calibration revision, and relevant runtime configuration. A mismatch produces a clear diagnostic before activation.

When a device depends on a board electrical view, the bundle MUST also identify the board definition, selected variant, snapshot revision, mapping revision, and firmware/driver compatibility declaration. A connectivity match alone does not authorize a firmware binding. Changes to mapped pads, signal roles, or required electrical limits invalidate the affected compatibility result. A board serial number identifies an installed instance only when explicitly recorded; it is not interchangeable with a design revision.

Building, installing and activating a bundle are separate operations. Importing a library, previewing a robot, or checking source must not activate devices. Deployment does not silently certify a robot; it assembles and checks the declared configuration.

**Implementation (`std.deploy`, `daponte deploy`).** In a `@control` module, `control.controller()` is the controller artifact: module, declared rate, stale-input behavior and a content revision of everything its tick depends on. `deploy.bundle(name:, controller:, system:, calibration:, drivers: [deploy.driver("pwm", version: "^1.2"), ...])` is what is intended: the controller revision, the robot model revision and bindings from the device system, the calibration revision and a version requirement for each driver kind the system uses (`DEPLOY_DRIVER_MISSING` if one is not named). `deploy.target(name:, board:, robot_revision:, calibration:, drivers:)` records what is installed, with exact versions. `deploy.compatible(bundle, target)` returns `ok`, or `err` naming each mismatch: robot revision (`DEPLOY_ROBOT_MISMATCH`), calibration (`DEPLOY_CALIBRATION_MISMATCH`), and drivers missing or outside the requirement (`DEPLOY_DRIVER_MISSING`, `DEPLOY_DRIVER_INCOMPATIBLE`). `daponte deploy FILE --bundle B --target T` refuses on any mismatch, or when the bundle's dependencies break the `[provenance.hardware]` policy (by default: no synthetic data), before writing anything. Otherwise it writes `bundle.json` with the bundle's content id. `--install DIR` copies it into `DIR/bundles/<id>` without activating it, and `--activate` then records it in `DIR/active.json`. The target is always named explicitly; nothing is inferred from a connected device. This build has no device transport, so activation sends nothing to hardware. Board electrical views in bundles come with the on-chip build.

### 11.7 Demonstration to source (`daponte teach`)

An operator can demonstrate a motion with the glove and receive ordinary, reviewable Da Ponte source for it:

```text
daponte teach --input glove --robot physical.arm --into src/taught/pick_cup.dp
```

The workflow has explicit stages:

1. **Record.** A `@record` job captures the glove stream, the retargeted arm targets, and (when the arm is live) joint feedback. It records clocks, calibration revision, and model revision. Teaching may run against the simulator, or against the physical arm through an already deployed teleoperation bundle. `teach` does not activate devices on its own.
2. **Segment and fit.** Waypoints are extracted under a declared fitting tolerance in task space or joint space (for example, "the fitted path stays within 2 mm of the demonstrated tool path"). Pauses longer than a declared dwell threshold become separate segments. The fit reports its maximum and RMS deviation from the demonstration.
3. **Check.** The fitted path is planned as an ordinary `@motion` plan: joint limits, velocity and acceleration limits, reachability, and keep-out zones (Section 9.12). A failed check is reported against the specific waypoint, and generation stops unless the user selects an explicitly labeled draft mode.
4. **Generate.** `teach` writes a new source file. It refuses to overwrite an existing file, in line with Section 16.4. The file contains a `@motion` module whose waypoints are `Measured` values (Section 7.7) referencing the recording, plus a header comment stating the recording identity, fitting tolerance, deviation, and check results.

```dp
// Generated by daponte teach from records/2026-11-22T15-04-11Z.vrec
// Fit: joint space, tolerance 2 mm (tool), max deviation 1.6 mm, RMS 0.7 mm
// Checks: limits pass; keep-out safety.table pass (sampled, 2 ms)
@motion module pick_cup {
    import std.motion as motion;
    import records as rec;

    export const path = motion.joint_spline(
        robot: physical.arm,
        waypoints: rec.demo_2026_11_22_150411.waypoints,
        max_tool_speed: 0.3 [m/s]
    );
}
```

The recording is stored as a declared asset, so the generated source rebuilds reproducibly. Once generated, the file is ordinary source: the user may edit it, and the edit history is the user's. A changed robot revision invalidates the plan as for any other motion (Section 2.2); it does not silently re-fit the old demonstration.

**Implementation.** `daponte teach [FILE] --input LOG --robot NAME --into NEW.dp [--tolerance-deg 2] [--dwell-s 0.5] [--draft] [--cross-revision]` reads a `daponte.run-log/1` demonstration: `target_<joint>` streams (retargeted operator targets) if all are present, else `q_<joint>`, otherwise `TEACH_INPUT_INVALID`. A recording made on another model revision is `MODEL_REVISION_MISMATCH` unless `--cross-revision`, which is then stated in the header. Stillness (every joint under 1 deg/s) lasting at least the dwell splits segments. Each segment is fitted in joint space by keeping the sample that deviates most from linear interpolation until all are within the tolerance, and the header reports the largest and RMS deviation and the largest tool distance through the model. Every waypoint is checked against the joint limits. A failure is `TEACH_CHECK_FAILED`, naming the segment, waypoint, time and joint, and nothing is written; `--draft` writes the file anyway, starting with a `DRAFT` banner that lists the failures. An existing `--into` file is never touched (`TEACH_OUTPUT_EXISTS`). The generated `@motion` module holds each segment as `measured([...], source: "<recording> segment N")` with its times; the recording is referenced relative to the generated file. `motion.joint_waypoints(robot:, waypoints:, times:)` turns a segment into a path, on which speed, keep-out and collision checks then run as for any path. The generated file does not import the robot itself, so the user's package layout and import graph stay theirs.

A demonstration records what the operator did, not what was intended. The generated motion is no safer than its checks: a demonstration near a person or an unmodeled obstacle is not made safe by fitting it.

## 12. Libraries and package system

### 12.1 Package goals

Users must be able to create their own libraries and reuse them in ordinary Da Ponte programs. Libraries should eventually distribute numerical functions, geometry generators, complete components, controllers, tasks, sensor models, manufacturing profiles, device adapters, simulation models and specialized domains.

A library's API must carry the same units, frames, types, component identities and stage rules as application code. A package boundary must not erase this information.

### 12.2 Package layout

Proposed local package:

```text
arm-kit/
  daponte.toml
  README.md
  LICENSE or explicit private-use declaration
  src/
    lib.dp
    geometry.dp
    mechanics.dp
    tasks.dp
  assets/
    meshes/
    measurements/
  profiles/
  tests/
  examples/
```

Only `daponte.toml` and the declared entry source are required for the first local-package milestone. Additional content follows the features the package actually uses. The team must not assume a license has been chosen for a user's project.

### 12.3 Manifest schema

The following is proposed TOML for a local package; it is not a supported format in the current scaffold:

```toml
[package]
name = "arm-kit"
version = "0.1.0"
edition = "robotics-1"
entry = "src/lib.dp"
license = "UNLICENSED"

[dependencies]
robot_math = { path = "../robot-math" }
reference_parts = { path = "../reference-parts" }

[assets]
roots = ["assets", "profiles"]

[targets.bench]
kind = "simulation"
entry = "src/tasks.dp"
export = "bench_run"

[targets.forearm]
kind = "manufacturing"
entry = "src/tasks.dp"
export = "forearm_job"
```

`edition` identifies language semantics, not package maturity. A package version is independent. The example edition is a proposed identifier to freeze when the grammar and semantic contracts are accepted.

Required validation: recognized schema fields; valid names/version text; a supported edition; an entry resolving inside the package; unique dependency aliases; valid target exports; and declared asset roots. Unknown manifest fields should be errors initially to catch misspellings. A future extension field namespace can relax this deliberately.

**Implementation (targets and assets).**

- **`[targets.NAME]` keys.** A target has `kind`, which is one of:
  - `cad`: a Part, written as STL/STEP;
  - `simulation`: a robot, written as MuJoCo MJCF;
  - `manufacturing`: a CNC job, written as G-code and a setup sheet;
  - `firmware`: a module whose functions and constants become C++.

  It also has `export` (a path from the entry's root module). Optional keys are `entry` (defaulting to the package entry), `formats` (cad only) and `provenance` (the `[provenance.*]` policy this target must meet).
- **Manifest checks.** Unknown keys, unknown kinds, a missing export, an entry file that is missing or outside the package, misplaced or unknown formats, and a policy that does not exist are all `MANIFEST_INVALID`.
- **Export checks.** The export is resolved after checking. Every step must be an exported member (`TARGET_EXPORT_INVALID` lists the exported members). The value must be what the kind builds (`TARGET_KIND_MISMATCH`).
- **Commands.**
  - `daponte build [PATH] --target NAME` writes into `build/NAME/`. PATH may be the package folder.
  - `daponte run --target NAME` evaluates and reports the export, with its provenance.
  - `daponte run prog.dp [args...]` (no `--target`, item 178c) runs a **program**: the file's top module must export `fn main(args: Array<Text>) -> Int` (`PROGRAM_NO_MAIN`); main receives the arguments and its result is the exit code. Inside a program, `std.io` (importable from any module) reads and writes files and the console: `io.read_text(path)` (`Result<Text, Text>`), `io.write_text(path, contents)` (`Result<Int, Text>`, the characters written), `io.list(path)` (`Result<Array<Text>, Text>`, the names in a folder, sorted), `io.exists(path)`, `io.print(line)` and `io.print_error(line)`. A missing file is an `err` to handle, not a crash; text is UTF-8 with its line breaks kept; paths are relative to where the program runs. Everything else in Da Ponte is worked out once and may be cached, so `std.io` acts only inside a program: written in a constant it is `IO_OUTSIDE_PROGRAM` when checked, and reached while a design is built, checked or tested it is `IO_OUTSIDE_PROGRAM` when it runs. A program's loops are not held to the design budget of `loop_steps` (it may run as long as it needs), and its calls may nest to 2,000 deep; `[limits]` still applies when set.
  - `io.run(program, args:, input:, limit:)` (item 178i) runs another program to its end and gives `Result<ProgramRun, Text>`: `ok` with its `status` (Int: its exit code; on POSIX, minus the signal that ended it), `output` and `errors` (Text read as UTF-8, a byte that is not UTF-8 read as U+FFFD), or `err` when it cannot be started or is still running at `limit` (default 60 s), when it is stopped with every process it started. Its input, output and errors pass through files, never pipes, so no program waits on a pipe another left open. The program is found as the system finds a command (PATH); its arguments reach it as written, one word each.
  - `std.tool` (item 178i) runs outside tools from a constant, for libraries written in Da Ponte that drive them: `tool.run(program, args:, files:, write:, read:, limit: 10 min, linux: false)` runs the program in a new, empty folder holding the given `File`s and the `write:` texts, and gives `Result<ToolRun, Text>` (`status`, `output`, `errors`, and `files`: a `Map<Text, Text>` of the `read:` files it wrote); `linux: true` runs it on Linux (`wsl --cd FOLDER --exec PROGRAM ...` on Windows). A run is worked out from those inputs alone, so it may be cached like any constant and is not repeated within one evaluation. `tool.found(program, linux:)` is a Bool; `tool.read(file)` is a File's text. A **`File`** is a file the source names: a text literal given where a `File` is expected (a parameter, a list of them, or a declared constant) is the file at that path beside the source, checked like any asset (`ASSET_NOT_FOUND`, `ASSET_OUTSIDE_ROOTS`) and an input of the constant that names it, hashed by builds; only a literal becomes a File. An empty `[]` or `[:]` given as a parameter's default takes the parameter's type, as it does a declared constant's.
  - **Call statements.** Inside a function a call may stand alone as a statement, made for what it does, its value dropped: `io.print(line);`. Only a call may: any other expression standing alone is a syntax error. A call that gives a `Result` cannot be dropped (`RESULT_UNUSED`): match it, or keep it in a constant.
  - `daponte targets` lists them.
  - `daponte build` on a folder builds the package entry.
- **Assets.** `[assets] roots = [...]` must name folders inside the package.

### 12.4 Import semantics

`import robot_math as math;` binds the public members of that dependency's entry module. `import robot_math.geometry as geometry;` selects a public submodule exposed by the package. Internal modules use `self`, for example `import self.geometry as geometry;`, resolved beneath the current package's source root under a documented module-path mapping.

Each source file contains one root module. Its exported members become the module interface. Re-exporting is explicit:

```dp
@library module lib {
    export import self.geometry as geometry;
    export import self.mechanics as mechanics;
}
```

`self.geometry` maps to `src/geometry.dp` when the entry is under the declared/default `src` root. The package loader must define and validate this root; arbitrary filesystem traversal is not part of source import syntax. Add a `source_root` manifest field if the project needs a different root, defaulting to `src`.

An importer can access `kit.geometry` only because the library re-exported it. Private implementation modules and private symbols are not accessible by constructing a longer dotted path.

### 12.5 Library author example

Library source:

```dp
@library module robot_math {
    fn speed_impl(distance: Length, duration: Time) -> LinearSpeed =
        distance / duration;

    export fn average_speed(distance: Length, duration: Time) -> LinearSpeed =
        speed_impl(distance, duration);
}
```

`speed_impl` is a private helper. The application can call `average_speed`, but importing the library does not grant access to that helper. Both function bodies must be checked.

Application source:

```dp
module main {
    import robot_math as math;
    export const example_speed = math.average_speed(180 mm, 2 s);
}
```

The evaluated result is 0.09 m/s. Passing `2 kg` as the duration must fail type checking. Passing zero duration must produce the defined numeric failure, not infinity. The complete application and imported graph must be checked before a selected target executes.

### 12.6 Source initialization and purity

Imports load and check declarations. Pure constant initializers may be elaborated after dependency resolution; initialization order follows the dependency graph. Imported source may construct geometry or job descriptions only when those operations are allowed by its domain/stage.

Imports cannot secretly connect to a robot, perform machining, publish a package, or execute a shell command. Asset reads must be declared. An ordinary source library and a native backend plugin are different package capabilities.

### 12.7 Versioning and resolution

Start with local path dependencies and exact package identities. Add registry and source-control dependencies only after reproducible local resolution works. A public resolver should implement a documented version policy; Semantic Versioning is an appropriate baseline for API compatibility, while physical-model and backend changes may also require explicit compatibility metadata. [Semantic Versioning](https://semver.org/spec/v2.0.0.html)

Do not automatically merge physical types from two incompatible versions of the same component package. The resolved package identity contributes to exported nominal type identity. A compatibility adapter can explicitly convert between supported versions.

### 12.8 Lockfile requirements

The future `daponte.lock` should record each resolved package's name, version, source location, content digest, edition, dependency edges, enabled features, and relevant native/backend identities. Use exact source-control commits rather than mutable branch names for reproducible builds.

Local development paths may remain editable, but the build must hash current inputs and report that it is a development resolution. A changed local dependency invalidates affected artifacts even if its version string is unchanged.

**Implementation.**

- **Dependency forms.**
  - `{ path = "../x" }`.
  - `{ path = …, version = "^0.1" }`. The requirement uses Semantic Versioning: `^`, `~`, `=`, comparisons, and comma lists; a bare `1.2` means `^1.2`. It is checked against the dependency's own manifest (`DEPENDENCY_VERSION_MISMATCH`).
  - `{ git = "URL", rev = "<40-hex commit>" }`. A branch or tag is `DEPENDENCY_SOURCE_INVALID`. The commit is fetched once into a cache (`$DAPONTE_CACHE`, default `~/.cache/daponte`) and verified with `git rev-parse` (`DEPENDENCY_FETCH_FAILED` on failure).
- **The lockfile.** `daponte lock` writes `daponte.lock` (TOML). For each resolved package it records the name, version, edition, source (`path+…` or `git+URL@commit`), content digest (SHA-256 over the manifest, `.dp` files and `daponte.choices`, with no timestamps), whether it is a development (path) resolution, and its dependency edges.
- **Verification.** Loading a program verifies every locked non-development package against its digest (`LOCK_MISMATCH`). `daponte lock --check` also reports changed path dependencies as development resolutions.
- **Cache keys.** Build cache keys hash dependency declarations directly, so editing a local dependency without changing its version rebuilds what depends on it (L13).
- **One identity.** A package reached through two import paths is loaded once and has one identity (L07).
- **Different versions are different types.** The same record or enum from two copies of a package (for example `geo 0.1.0` and `geo 0.2.0`) are different types. Mixing them is `PACKAGE_TYPE_INCOMPATIBLE`, whose help asks for a compatibility adapter function (L14).

A distributable PCB component MUST include every snapshot asset required by its advertised views, or declare an explicit separately resolved dependency. It MUST NOT require access to the author’s working PCB project merely to consume a pinned mechanical or electrical view. Refresh tooling is a producer-side capability; consuming a valid snapshot does not imply permission or a requirement to run it.

### 12.9 Public API evolution

Library documentation should identify semantic types, coordinate conventions, defaults, units, side effects, stage restrictions and error cases. Renaming a stable feature, changing a default coordinate frame, altering a control mode, or changing a physical interpretation can be an incompatible API change even if a function's textual signature is unchanged.

Numerical/model updates need validation data and revision notes. A package must not present an uncharacterized component model as measured simply because its metadata looks complete.

### 12.10 Package authoring commands

Planned commands:

```text
daponte init --library arm-kit
daponte package check
daponte test
daponte docs
daponte package pack
```

`init` creates documentation and source templates without replacing an existing project. `package check` validates the manifest, exports, assets and tests that are required for that package kind. `pack` produces a local distributable archive. Publishing is a future explicit command; packing or importing must not publish anything.

**Implementation.**

- **Manifest additions.** `[package] kind` is `"application"` (the default) or `"library"`. Package names must be lowercase letters, digits, `-` and `_`. Versions must be MAJOR.MINOR.PATCH.
- **`daponte init NAME [--library] [--dir DIR]`.** It writes `daponte.toml` (with `license = "UNLICENSED"` and a comment to choose one), a documented entry file, a README and a `.gitignore`. A non-empty folder is refused.
- **`daponte package check`.**
  - Every source file under the source root must check.
  - A library needs a license field, a README and at least one export (`PACKAGE_INCOMPLETE`). Each export without a `///` doc is a warning (`PACKAGE_UNDOCUMENTED`).
  - Every target must resolve.
  - An existing `daponte.lock` must match.
  - Tests are required once `daponte test` exists (roadmap item 28).
- **`daponte package pack`.** It runs the check first. It then writes `dist/NAME-VERSION.zip` containing the manifest, lockfile, choices, README/LICENSE, sources and asset roots. Entries are sorted and use fixed 1980-01-01 timestamps, so the same package always gives the same SHA-256. Nothing is published.

## 13. Physical component libraries

### 13.1 A component is more than a mesh

A reusable component can expose several coordinated views through one definition identity:

| View | Example content |
|---|---|
| Design | Parametric solid, mounting features, tolerances |
| Collision/rendering | Simplified collision geometry and visual model |
| Mechanical | Mass, inertia, joint/transmission relationships |
| Electrical | Power/signal ports and applicable limits |
| PCB, when useful | Board snapshot, mounting/connector frames, explicit port-to-pin mappings and source-tool provenance |
| Dynamic | Actuator/friction/compliance model with applicability |
| Device | Required interface and supported driver bindings |
| Calibration | Parameter schema and measurement procedure |
| Manufacturing | Supported fabrication plans or purchased-part metadata |
| Inspection | Measurable named features and tolerance policy |
| Tests | Interface, geometry and physical-model validation cases |

No component must provide every view. It must declare what it provides, and consumers must reject a missing required view. A purchased motor can be used without source CAD construction history if the necessary interface and model views are available.

### 13.2 Cross-view invariants

Required invariants include consistent mounting frames, shaft/joint axes, instance identity, parameter revisions and units. A collision approximation must reference the design revision it approximates. Dynamic properties must identify whether they were computed from design geometry or measured on a manufactured component.

A component factory's parameters have types, bounds and defaults. Bounds express the library's supported domain; changing a parameter outside a calibrated model range must not silently extrapolate unless an explicit policy allows and labels it.

**Implementation (`@component`).** `comp.define(name:, revision:, design:, collision:, mechanical:, electrical:, params:)` declares a component and the views it provides; every view is optional. A consumer reading a view the component does not declare (`servo.collision`) is rejected statically with `COMPONENT_VIEW_MISSING`, which lists the views it does provide. `comp.mechanical(props, source: "design" | "measured")` states where mass properties came from. When the component is built, a collision view made from another design revision, or a mechanical view labelled `design` whose mass differs from the design's own, is `COMPONENT_INVARIANT_VIOLATED`. `comp.param(name, value:, min:, max:, calibrated: [low, high], extrapolate:)` gives a parameter units-checked bounds; outside `min`/`max`, or outside `calibrated` without `extrapolate: true`, is `COMPONENT_PARAMETER_OUT_OF_RANGE`, and an allowed extrapolation is labelled in the component's report. Device and calibration views, and checks on mounting frames and axes across views, come with M5.

### 13.3 Mechanisms and assemblies as libraries

Libraries may expose a gearbox, gripper, four-bar mechanism or entire arm as a component. Their public ports/frames hide internal implementation without erasing the physical constraints needed by consumers.

A mechanism can expose several levels of model fidelity. The selected level is part of the build configuration. A rigid approximation and a compliant model are distinct implementations of a documented interface, not interchangeable data with the same validation claim.

### 13.4 Interface contracts

An interface defines operation names, parameter/result types, supported stages, capabilities, timing where relevant, and failure behavior. For a position-controlled joint, it might require target submission and position feedback, while optional capabilities include velocity feedforward or torque sensing.

Interface satisfaction is checked structurally against declared signatures and constraints. Device/backend conformance tests are still required; matching a type signature cannot prove hardware behavior.

**Implementation (`@interface`).** An `@interface` module declares its operations as functions without a body (`export fn submit_target(target: Angle) -> Bool;`); records, enums and functions with bodies in it are ordinary shared definitions. A body-less function anywhere else is `FUNCTION_BODY_MISSING`, and calling an interface operation directly is `INTERFACE_OPERATION_CALLED`. A module states what it implements on its role annotation: `@library(implements: joint_api)` (also `@component` and `@backend`; a list names several). The check is structural: each operation must be exported by the module with the same parameter names (they are part of a call), parameter types and result type; otherwise `INTERFACE_MEMBER_MISSING` or `INTERFACE_SIGNATURE_MISMATCH`, each showing the required signature. An optional capability is an `@interface` module nested in another (`joint_api.torque_sensing`); implementing it requires its own operations and its parent's. Stages, timing and failure behavior of operations are not yet part of the checked signature.

## 14. Custom domains and backend extensions

### 14.1 Extension model

Users should eventually be able to add specialized domains through explicit extension packages. A tendon-routing package, for example, can contribute specialized constraints and geometry transforms while retaining the language's core frames, quantities, component identities and diagnostics.

Domain extensions register qualified names. Standard domains reserve their names. Conflicts must require qualification or explicit aliasing; a package cannot silently replace `@cad` or change what a meter means.

### 14.2 Extension descriptor

An extension must provide its identity/version, compatible language/IR versions, annotation schema, operation signatures, new opaque types if any, semantic checks, stage/effect requirements, lowering hooks, supported backends, source-mapping rules and conformance tests.

Prefer extending operations and types within the standard parser. Custom lexical grammars would fragment tooling and are excluded from the initial extension mechanism.

### 14.3 Backend contract

A backend implements a named set of operations for a declared target profile. Required interface:

```text
describe() -> BackendDescriptor
validate(typed_input, target_profile) -> Diagnostics
lower(typed_input, target_profile, build_context) -> Result<ArtifactSet, BackendError>
```

The build context supplies resolved assets, cancellation, logging, numeric/approximation settings and content identities. Backends must report actual versions and configuration. Failed builds must not replace the last successful artifact with a partial file.

Validation and lowering can be separated, but a successful validation does not permit the backend to ignore later runtime/numerical errors.

### 14.4 Plugin boundary

Native backend plugins execute host code and require explicit installation/activation by the development environment. Ordinary source dependencies do not automatically enable them. Backend effects and required resources must be declared so users and tools can distinguish geometry generation, offline simulation and physical-device access.

**Implementation (extensions and `@backend`).** A package becomes an extension with an `[extension]` section in `daponte.toml`: `plugin` (a file inside the package: the host-code boundary; written in Da Ponte, a `.dp` file, or in the legacy form a Python file that only the Python compiler runs), `namespaces`, `annotation` (an existing domain annotation, or `"*"`), `language` (a Da Ponte version requirement), `effects` (`geometry`, `offline-simulation`, `file-output`, `device-access`) and `tests`. A consumer imports a namespace through its dependency alias (`import tendon.routing as tr;`), which is the explicit aliasing 14.1 asks for; registered names are qualified by the package, so an extension cannot replace a standard domain, and it cannot add annotations or units. Depending on the package never runs the plugin: `daponte extension activate <name>` records the plugin's SHA-256 in the user's Da Ponte home (`$DAPONTE_HOME`, default `~/.daponte`), outside any source tree, and a changed plugin is `EXTENSION_NOT_ACTIVATED` until activated again. `daponte extension list` shows each plugin's effects and status. A plugin written in Da Ponte is a file whose top module exports one module per namespace, carrying the annotation `[extension]` gives (`EXTENSION_DESCRIPTOR_INVALID` otherwise); it is checked and run as Da Ponte by both compilers, a namespace is imported only inside a module with that annotation, and a namespace lowers its own record types by exporting `fn lower(value: T, profile: Text) -> Map<Text, Text>`, a map from each file's suffix to its text, written all together or not at all (`EXTENSION_BACKEND_FAILED` when it refuses); the package, version and plugin hash enter the build's cache key. A legacy Python plugin's descriptor gives `DOMAINS` (the same `SIGNATURES` / `ret_type` / `call` contract as a standard domain), `TYPES` (opaque types, qualified by the package, with their members) and optionally `BACKEND` with `describe()`, `validate(value, profile)` and `lower(value, profile, context)`. Problems are `EXTENSION_DESCRIPTOR_INVALID` or `EXTENSION_INCOMPATIBLE`. `daponte build` lowers exported values of a backend's types; the backend's name, version and plugin hash enter the cache key and the artifact metadata, and a rejected or failed lowering is `EXTENSION_BACKEND_FAILED` with no file replaced. `@backend` is a supported role annotation that takes `implements:` like `@library`. The sample package is `examples/tendon_routing`. The plugin runs in the compiler's own process: activation is consent, not a sandbox. An error the plugin's own code raises while checking or evaluating a call is `EXTENSION_PLUGIN_FAILED`, naming the plugin and the operation, never a traceback from the compiler; a diagnostic the plugin raises on purpose is reported as it is. The extension's conformance tests are declared but not yet run by a command.

### 14.5 Reference integration choices

Use an established geometry kernel for the initial CAD backend; Open CASCADE is a candidate providing solid/surface modeling and data exchange. Treat its numerical tolerances and supported operations as an adapter contract. [Open CASCADE documentation](https://dev.opencascade.org/doc/overview/html/)

The exact implementation language, native plugin ABI, and compiler framework remain decisions to record before their respective milestones. These choices should preserve the shared IR contracts so backend selection does not require redesigning the source language.

## 15. Complete illustrative project

### 15.1 Scope of the example

This example specifies how the planned language connects an arm link, mechanical model, motion-planning job, controller description, simulation job, and manufacturing job. It is a future conformance fixture. The standard APIs and `reference_arm` package below are contracts for the implementing team to supply; they are not existing installed libraries.

The reference package must contain synthetic, explicitly labeled arm dimensions, remaining-link geometry, motor models, fixture/tool/process profiles and controller settings. It must contain enough data to resolve every call. It must not stand in for a user's actual machine configuration.

### 15.2 Required API contracts for the fixture

| API | Inputs | Result and stage |
|---|---|---|
| `reference_arm.forearm` | Length, bore diameter, material profile | `PartDefinition`, elaboration; named bearing bore, outer profile and joint datums |
| `reference_arm.assemble` | Forearm definition, synthetic drive profiles | `RobotModel`, elaboration; five explicit joint identities and base/tool frames |
| `motion.tool_axis_target` | Point in base frame, unit tool-axis direction in same frame, free-roll policy | Typed task-space constraint |
| `motion.plan` | Robot, task constraint, limits, environment | `Job<MotionPlan>`; evaluation can fail or be inconclusive |
| `control.track` | Robot, `ArtifactRef<MotionPlan>`, controller profile | `ControllerSpec` with explicit artifact dependencies |
| `sim.job` | Robot, environment, controller spec, duration, integration settings | `Job<SimulationReport>` |
| `cam.stock_for` | Part bounds, explicit allowance, material | `StockDefinition`; no fixture or tool is inferred |
| `cam.bore` / `cam.contour` | Named feature and declared process profile | `ManufacturingOperation` |
| `cam.job` | Part, stock, setup, machine and operations | `Job<MachineProgram>`; verification is included in its declared pipeline |

### 15.3 Proposed source

```dp
module arm_project {
    import reference_arm as ref;
    import self.profiles as profiles;

    const forearm_length = 180 mm ± 0.1 mm;

    export @cad module parts {
        export const forearm = ref.forearm(
            length: forearm_length,
            bearing_bore: 12 mm,
            material: profiles.link_material
        );
    }

    export @mechanics module physical {
        export const arm = ref.assemble(
            forearm: parts.forearm,
            drives: profiles.synthetic_drives
        );
    }

    export @motion module planning {
        import std.motion as motion;

        const target = motion.tool_axis_target(
            position: point(
                220 mm, 40 mm, 150 mm,
                frame: physical.arm.frames.base
            ),
            tool_axis: direction(
                0, 0, -1,
                frame: physical.arm.frames.base
            ),
            free_roll: true
        );

        export const reach = motion.plan(
            robot: physical.arm,
            target: target,
            limits: profiles.motion_limits,
            environment: profiles.bench_environment
        );
    }

    export @control(rate: 500 Hz) module behavior {
        import std.control as control;

        export const tracker = control.track(
            robot: physical.arm,
            plan: planning.reach.output,
            profile: profiles.tracking
        );
    }

    export @sim module trials {
        import std.sim as sim;

        export const bench = sim.job(
            robot: physical.arm,
            environment: profiles.bench_environment,
            controller: behavior.tracker,
            duration: 5 s,
            integration: profiles.integration
        );
    }

    export @fabricate(process: cnc) module fabrication {
        import std.cnc as cam;

        const stock = cam.stock_for(
            part: parts.forearm,
            allowance: 5 mm,
            material: profiles.link_material
        );

        export const forearm_job = cam.job(
            part: parts.forearm,
            stock: stock,
            setup: profiles.fixture_setup,
            machine: profiles.reference_mill,
            operations: [
                cam.bore(
                    feature: parts.forearm.features.bearing_bore,
                    process: profiles.bore_process
                ),
                cam.contour(
                    feature: parts.forearm.features.outer_profile,
                    process: profiles.contour_process
                )
            ]
        );
    }
}
```

`point` and `direction` are typed core geometry constructors. The direction constructor rejects a zero vector and normalizes under a documented policy. The standard geometry types include their frame identities. All profiles are explicit exports of `src/profiles.dp`; the fixture author must supply each profile rather than relying on hidden defaults.

### 15.4 Application manifest

```toml
[package]
name = "arm-project"
version = "0.1.0"
edition = "robotics-1"
entry = "src/project.dp"
source_root = "src"
license = "UNLICENSED"

[dependencies]
reference_arm = { path = "../reference-arm" }

[targets.bench]
kind = "simulation"
entry = "src/project.dp"
export = "trials.bench"

[targets.forearm]
kind = "manufacturing"
entry = "src/project.dp"
export = "fabrication.forearm_job"
```

Target export paths resolve from the entry module and require exported members at each boundary. The root module's own name is omitted from that path.

### 15.5 Expected build dependency behavior

The simulation target depends on the plan output through the controller specification. The evaluator must finish the motion job successfully before running that simulation. A planning failure blocks the simulation with a dependency diagnostic. The manufacturing target can proceed independently of a motion-planning failure if its own inputs and checks pass.

The forearm's named features are shared directly. Its manufactured geometry is not reconstructed from the simulator's collision mesh. Its mechanical model does not infer joints from an arbitrary triangulated shape.

### 15.6 Required mutation fixtures

The implementation team must supply changes with known expected outcomes:

| Edit | Expected effect |
|---|---|
| Forearm length 180 to 220 mm | Geometry, dependent frames, mass properties, plan and machining results update or report a specific failure |
| Material density only | Mass properties/dynamics-dependent results update; geometric shape remains unchanged |
| Visualization color only | Visual output changes; mechanical quantities and toolpath geometry remain unchanged |
| Delete the bearing-bore feature | The machining operation and any joint datum depending on it fail with the deleted feature identity |
| Introduce an incompatible frame | The invalid geometric/motion expression fails before backend execution |
| Reduce declared motor capability below modeled demand | Dynamic feasibility reports a violation or unsupported/unknown result; it cannot silently pass |
| Use an incompatible machine profile | Manufacturing fails without emitting a purportedly valid program |
| Change controller gains | Controller/simulation results invalidate; unrelated CAD geometry stays cached |
| Select a different calibration revision | Applicable runtime/model results invalidate and deployment identity changes |

## 16. Build system, CLI, and artifacts

### 16.1 CLI

The commands below are implemented (each has tests); `daponte --help` lists the rest (`eval`, `ir`, `compile`, `lock`, `targets`, `lsp`, `extension`, `pcb refresh`, `annotations`):

```text
daponte check [project-or-file]
daponte build --target forearm
daponte run --target bench
daponte test [filter]
daponte inspect artifact-or-model
daponte view [package-or-file] [--export NAME]
daponte diagram [package-or-file]
daponte explain diagnostic-or-artifact
daponte fmt [paths]
daponte docs [package]
daponte init --library NAME
daponte package check
daponte package pack
daponte deploy --target DEVICE_TARGET --bundle BUNDLE
daponte impact SYMBOL [--to VALUE] [--evaluate]
daponte resolve [choice]
daponte teach --input INPUT --robot ROBOT --into FILE
daponte diff MODEL_TRACE RECORDING
```

`check` resolves and checks source without evaluating selected jobs or activating devices. `build` generates the requested artifacts and performs the target's declared offline prerequisites. `run` evaluates the chosen job; a hardware job must be explicitly typed and bound as such. `deploy` prepares/installs a compatible bundle under a target-specific activation contract. It must not infer a machine from whichever device happens to be connected.

`explain` should answer why an artifact was rebuilt, which parameter produced a constraint violation, and what assumptions support a result. This should use structured dependency/provenance data, not require guessing from console text.

**Implementation (`explain`, `inspect`).**

- **`daponte explain CODE`** prints the registry meaning of a diagnostic code, or marks it as planned.
- **`daponte explain NAME [FILE | PACKAGE]`** prints a declaration's location, doc and type. It also prints:
  - what it uses directly;
  - every parameter it ultimately rests on (the leaf constants), with value, provenance and line;
  - its data sources, and its value.

  If evaluating the declaration fails, the diagnostic is shown next to those parameters, which answers "which parameter produced this violation". `daponte impact` then shows what a new value would do.
- **`daponte explain ARTIFACT`** prints why the artifact was last rebuilt, as recorded by `daponte build`, and whether the current sources would rebuild it, naming the changed inputs.
- **`daponte inspect ARTIFACT`** summarises the artifact's metadata and checks every file against its recorded digest. Edited files are reported, and the exit code is 1.

**Implementation (`view`).** `daponte view [path] [--export NAME] [--out DIR] [--no-open]` evaluates one part or assembly (the named one, else the package's first assembly, else its first part), meshes it, and writes `build/<name>.view.html`: one self-contained page (no downloads) with each assembly instance a mesh of its own colour and a row in a parts list (hide one, or hover to pick it out); drag to orbit, shift-drag to pan, scroll to zoom. Coordinates are Da Ponte's, in mm, z up. It opens the page in the system's browser and says so. Parts are drawn as CAD tools draw them: the solid's own edges (from its boundary representation, not guessed from triangles) over faces shaded smooth within each face of the solid and sharp across them; each part looks like its material (printed plastic, aluminium, steel, a servo's black case, rubber, a circuit board, by the material's name), lit on a light backdrop with its shadow on a 10 mm grid; standard views, perspective or orthographic, a section plane whose cut faces are filled, an exploded view, and a click on a part gives its material, mass and size.

**Implementation (shaping, `std.cad`).** Beyond boxes, cylinders and holes: an outline of segments (`cad.outline(start:, segments: [cad.line(to), cad.arc(to, through:), cad.tangent(to), cad.spline(to, through:)])`, closed back to its start), `cad.rounded_rect`, `cad.offset`, `cad.round_corners(sketch, radius:)` (every sharp corner of a sketch rounded, a sketch fillet; joins already smooth, as a tangent arc's, are left alone), and any sketch on another plane (`cad.on(sketch, plane: "xz" | "yz" | "xy", at:)`: on xz the sketch's x is X and y is Z, extruding toward -Y; on yz its x is Y and y is Z, extruding toward +X), or on a part's face (`cad.on_face(sketch, part, face: "+x" | "-x" | "+y" | "-y" | "+z" | "-z")`: the outermost flat face of the part facing that way, `CAD_INVALID` when it has none; the global origin's foot on the face is the sketch's origin, and seen from outside the face the sketch's x runs right and its y up: Z on a side face, so the -y face is the xz plane, Y on +z and -Y on -z; an extrusion grows out of the face, and a pocket is a symmetric extrusion cut from the part). `cad.extrude` takes `symmetric:` and `draft:`; `cad.extrude_to(sketch, part)` extrudes until the sketch meets the part's first face, flat or curved, and joins it (a boss or rib up to a round housing; a sketch that never meets the part is CAD_OPERATION_FAILED); `cad.loft` runs through sketches in order; `cad.sweep` carries a sketch square to a smooth path through 3D points, or with `along:` sweeps a sketch, left where it is drawn, along a `cad.path(start:, segments:)` (the outline's segments, not closed back to the start; placed with `cad.on` or `cad.on_face`), as Onshape and SolidWorks sweep along a sketched path (the profile's turn follows the path, corrected Frenet; a sharp corner is mitred; the ends are capped; any other use of a path is `CAD_INVALID`); `cad.shell` hollows a part to a wall, open on one side or closed (where Open CASCADE's own shell gives up, as on a fillet over a loft, the part's inward offset is cut out instead); `cad.rotate`, `cad.mirror` (keeping the original unless `keep: false`), `cad.circular` and `cad.linear` patterns; `cad.spur_gear(gear_module:, teeth:, width:, bore:)` an involute gear at 20 deg pressure angle (tip diameter m (z + 2), root m z - 2.5 m). `cad.hole` also takes `depth:` (a blind hole, that deep at its full diameter, with a twist drill's 118 deg point below), `counterbore:` with `counterbore_depth:` (a cap screw's head), or `countersink:` (its diameter at the face, 90 deg as ISO metric flat heads); a counterbore without its depth, one no wider than the hole or leaving nothing of it, both heads on one hole, or a hole as deep as the part is `CAD_INVALID` or `FEATURE_INVALID`. A blueprint calls the hole out once with its head (`4× ⌀5.5 THRU, C'BORE ⌀10 ↧ 5.4`, `⌀4.5 THRU, CSK ⌀9 × 90°`), found from the geometry: a wider coaxial bore meeting a bore at one end is its counterbore, a cone widening from its diameter its countersink, and a blind hole's depth is read from the face. A tapped hole is `cad.hole(part, x:, y:, thread: "M3", depth: 6 mm, name:)` in place of a diameter: the part is cut at the ISO 2306 tap drill (ISO 261 coarse pitches from M1.6 to M20, or a fine pitch as `"M8x1"`, drilled at the major diameter less the pitch), `depth` is the thread's and the drill goes 3 pitches deeper; the feature keeps the thread, `daponte view` shows its thread on the wall (a 60 degree V wound at its pitch, as deep as the thread, as a CAD tool's cosmetic thread), and its blueprint callout is `M3×0.5 ↧ 6, ⌀2.5 ↧ 7.5` (or `M4×0.7 THRU`) with the thread drawn as ISO 6410 draws it: a thin three-quarter circle at its major diameter where the hole is seen end on, and thin lines at that diameter as deep as the thread from the side (dashed where hidden, solid in the section when the cut runs through its axis). Any blind hole whose drill point would break through the part is `FEATURE_INVALID`. Every kind of hole goes into another face with `face: "+x" | "-x" | "+y" | "-y" | "-z"` (the outermost flat face that way, `x` and `y` in that face's own coordinates as `cad.on_face` gives them, drilled straight in); the feature's `axis` is the face's normal. `cad.holes(part, at: [[x, y], ...], name: "mount", ...)` makes the same hole, with any of these options, at each point, named `mount_1`, `mount_2`, ... in order; `at` must be a list written in the source, so the checker knows the names. `cnc.drill` and `cnc.helical_bore` refuse a hole whose axis is not vertical (`MACHINING_SETUP_INVALID`): a three-axis program cuts down from the top. Fillets and chamfers also choose edges along an axis ("|x"), on one side ("+z"), round ("circular") or straight, and by the corner they make: "convex" (outside edges, where the material's corner is under 180 degrees: a box's edges, a bore's rim) or "concave" (inside corners, as where a pocket's wall meets its floor), found by stepping a fiftieth of a millimetre from the edge along one face's normal and against the other's and asking whether that point is in the part; so `cad.fillet(housing, edges: "convex", radius: 1.5 mm)` rounds a housing all over the way a casting is.

**Implementation (mirrored twins: `asm.mirror`, `asm.move`, `asm.merge`).** `asm.mirror(assembly, plane: "xz", prefix: "left_")` is an assembly's mirror image as it would be built: a reflection M turns a placement T into M T, the wrong handedness, so each part is placed by M T S with S a reflection of the part's own frame; where S is one of the part's own symmetries (a servo across its width, a link, a pulley) that is the same part, turned; a part with no plane of symmetry is mirrored when it is printed, and refused when it has a maker's name (no one sells its mirror image). A part is symmetric across a plane when its boolean difference with its own mirror image is under 10⁻⁴ of its volume, or, when OpenCascade's booleans leave slivers on lofted and filleted faces, when a 10 × 10 × 10 grid of points through its box and their mirror images are inside or outside it alike at all but 1% of the points. Every placement stays a proper rotation. Joints mirror too: the point mirrored, the axis reversed (M R(a, t) M = R(-M a, t)), ids and slider names prefixed. `asm.move(assembly, by:)` shifts it; `asm.merge([a, b])` joins assemblies (ids must differ), checking every part of one against every part of the other for overlap. A list of assemblies of different parts is a list of assemblies. In SolidWorks, a first joint is mated to the fixed part nearest it, so each of two arms rides on its own base.

**Implementation (STEP for SolidWorks and Onshape).** An assembly's STEP defines each part once and places it by its transform: parts with the same geometry and material are one part (two towers are two instances of `tower`; the part is named from its instances' ids less a shared side or number suffix), each instance keeps its id, and each part carries its colour. `daponte build --format solidworks`, where SolidWorks is installed (Windows), has SolidWorks import that STEP in its own hidden instance (never one the user has open) and save the assembly and its parts as native .SLDASM and .SLDPRT files in `<name>_solidworks/`, reporting the import's errors, components and parts; without SolidWorks it says so and the STEP stands.

**Implementation (bought parts, `std.hardware`).** Written in Da Ponte (an `@cad` module of the standard library): `hw.ds3218mg()`, `hw.mg996r()`, `hw.mg90s()` (case, flange with its holes, output boss and spline, cable exit; the shaft on Z, the top of the case at z = 0), `hw.xl430_w250()` (Robotis's Dynamixel bus servo: the flangeless 28.5 x 46.5 x 34 mm case and 57.2 g Robotis publishes, its horn with four M2 holes, and tapped M2.5 mounts four on each side and four underneath, named `left_1`..., `right_1`..., `under_1`..., as features a frame's screws can be checked against; the horn and mounts are the usual figures, marked to measure), `hw.bearing_608()` and `hw.bearing_625()` (ISO 15 rings in section, turned), `hw.gt2_pulley(teeth, bore:)` (pitch diameter teeth x 2 mm / pi, tips 0.254 mm inside), `hw.gt2_belt(teeth_a, teeth_b, centres)` and `hw.belt_length(...)` (L = 2 C cos(phi) + pi (ra + rb) + 2 phi (rb - ra)), ISO 4762 cap screws `hw.m2_screw(length)`, `hw.m2_5_screw`, `hw.m3_screw`, `hw.m4_screw`, `hw.m5_screw`, `hw.m6_screw` and `hw.m8_screw` (head, chamfered top edge and hex socket to the standard's table; the counterbore and clearance hole for each are in the library's documentation), ISO 10642 flat heads `hw.m3_flat_screw(length)` to `hw.m6_flat_screw` (flush at z = 0, length overall; each fills a `cad.hole(..., countersink:)` of its head diameter exactly), ISO 4032 hex nuts `hw.m2_nut()` to `hw.m8_nut()` (30 degree chamfers on both faces), `hw.sg90()`, `hw.raspberry_pi_pico()`, `hw.arduino_uno_r3()`, `hw.pca9685_board()` and `hw.esp32_s3_devkitc_1()`. Sizes are the makers' published figures, and where a maker publishes none (a servo's flange hole spacing) the usual value for the size, said so in the documentation. A bought part's mass is its maker's figure, spread over the modelled volume as its density, so an assembly's mass and inertia are right.

**Implementation (`fmt`).** `daponte fmt [paths]` rewrites `.dp` files in one canonical layout; `--check` changes nothing and exits 1 if any file would change.

- **How it works.** The formatter works on tokens. Each token keeps its exact source text, and only the whitespace between tokens is rewritten. Every comment is kept, and a file that does not parse is refused.
- **The layout.**
  - Indentation is 4 spaces per open brace or bracket, at most one level per line, with one extra level for a line that continues an unfinished expression.
  - Author line breaks are kept. Runs of blank lines collapse to one, with none just inside braces.
  - Spaces go around binary operators, `=`, `=>`, `->` and `±`, and after `,` and `:`.
  - No spaces go inside `( )`, `[ ]`, unit brackets (`[m/s^2]`), type arguments (`Array<Length>`) or `0..n`. There is one space on each side of `..` between quantities (`150 mm .. 250 mm`).
  - A trailing comment gets two spaces before it. Files use LF line endings and end with exactly one newline.
- **Evidence.** For every example, formatting is idempotent, and the parsed program and its comments are identical before and after (`tests/test_fmt.py`).

PCB snapshot refresh is a separately selected producer job under Section 10.8.4. `check` and snapshot-consuming builds MUST NOT launch a PCB editor, refresh a snapshot, or probe for producer tooling that the selected target does not require. A prebuilt-snapshot consumer validates the snapshot schema and assets, not the local availability of the tool that originally produced them.

### 16.2 Build graph

Graph nodes include resolved modules, typed declarations, assets, model entities, domain transformations, jobs and final artifacts. Edges carry dependency purpose and relevant properties where available.

Independent nodes may execute concurrently. The result must be equivalent to the defined dependency order, aside from declared nondeterminism. Limit concurrent expensive backends according to explicit resource budgets. Propagate cancellation without leaving a partially published result.

**Implementation (incremental builds).**

- **The cache key.** `daponte build` computes each artifact's key from static information, before evaluating anything. A part, robot, CNC job or firmware module is an artifact. The key hashes:
  - the source text of every declaration the artifact depends on, transitively, at the declaration level (so changing one constant rebuilds only what depends on it);
  - the recorded value of any `choose` among them;
  - the Da Ponte version and backend, including CadQuery's version for CAD;
  - the build settings, such as formats.

  No timestamps go into the key.
- **Up to date.** If the key and the hash of every output file match `<out>/.daponte-cache.json`, the artifact is reported "up to date". It is neither evaluated nor written.
- **Rebuilding.** Otherwise the artifact is evaluated and written, and the build says why: the changed inputs by name, no earlier build, edited or missing outputs, or changed compiler/backend/settings. `--clean` ignores the cache.
- **Atomic writes.** Files are written through a temporary file and renamed, so an interrupted build never leaves a partly written artifact under its final name.
- **Evidence.** An incremental rebuild produces byte-identical files to a clean build (B12, `tests/test_buildcache.py`), and so do two clean builds of the same CAD part and CNC job.
- **Later work.** Concurrent execution of independent artifacts, and per-property invalidation finer than declarations, are later work.

### 16.3 Artifact metadata

Every artifact needs:

```text
artifact_id
artifact_type and schema_version
producer compiler/backend identities
source spans or generated-origin mapping
input artifact/model/package identities
numeric profile and units/frame conventions
solver/approximation/process settings as applicable
status and structured diagnostics
content digest and created timestamp
reproducibility classification
```

Timestamps are provenance fields and should not unnecessarily invalidate semantic build caches. Cache keys include the actual content and relevant settings. A human-readable model/part name is supplementary to its identity and revision.

**Implementation.** Each built artifact gets a `<name>.meta.json` beside its files, with these fields:

- `artifact_id`: `package:declaration@` plus the start of the content key, so it comes from content, not time;
- `artifact_type`: one of `cad.part`, `sim.mjcf`, `cnc.program` or `firmware.cpp`, with `schema_version`;
- `producer`: the Da Ponte and backend versions;
- `source`: the declaration, file and line;
- `inputs`: the package and the content hash of every declaration it depends on;
- `numeric_profile` and `conventions`: internal SI units, the units used in the file, and frames;
- `settings` and `status`;
- `diagnostics`: the program's warnings, structured;
- `content`: a SHA-256 for each file;
- `created`: UTC, a provenance field that is never part of a cache key;
- `reproducibility`;
- `provenance`: the sources and the policy, with any waivers used.

Deleting or editing the metadata triggers a rebuild, like any output.

### 16.4 Atomicity and output ownership

Write artifacts to a staging location, validate their structure, then publish atomically where the storage system supports it. Do not overwrite source, imported assets or package manifests as build outputs. Do not silently edit generated output that is also treated as authoritative source.

User edits to generated CAD or machine code must create an explicitly imported/derived artifact or be reported as diverging from the reproducible build. Rebuilding should not erase such edits without an established output-ownership policy.

### 16.5 Supported export formats

Backends may export CAD solids, meshes, robot descriptions, simulator scenes, machine programs and deployment bundles. Each export documents the semantics preserved and lost. For example, a mesh normally lacks the full parametric construction history, and an external robot-description format may not represent every control or manufacturing property.

External formats are interoperability boundaries. Their existence does not replace the richer internal shared model.

### 16.6 Impact analysis (`daponte impact`)

`daponte impact` answers "what does this change affect?" before or after making it:

```text
$ daponte impact forearm_length --to 220mm --evaluate
forearm_length: 180 mm ± 0.1 mm → 220 mm ± 0.1 mm   (src/project.dp:7:5)

invalidated (6)
  parts.forearm            geometry, features bearing_bore, outer_profile
  physical.arm             joint_3 transform, link_3 mass/inertia
  planning.reach           motion plan
  trials.bench             simulation job
  fabrication.forearm_job  toolpath, machine program
  forearm.stl              mesh export

unaffected (4)
  parts.base, parts.gripper, behavior.tracker (controller spec), glove.calibration

checks
  ✗ newly failing   shoulder_gravity_torque: needs 1.31 N·m, servo_stall is 1.2 N·m (Catalog)
  ✓ still passing   reach(cup_target), keepout(safety.table, sampled 2 ms)
  ? unknown         wrist_backlash_budget: no motor model for joint_5
```

**Without `--to`,** the command lists every artifact and check that depends on the symbol, using the dependency graph from Section 7.6. **With `--to`,** it re-elaborates with the proposed value in a scratch build that never touches published artifacts or source, and reports which content identities actually change. **With `--evaluate`,** it also runs the invalidated checks, and only the checks, within the configured resource budget. Checks that exceed the budget are reported as not run.

Requirements:

- The invalidated set MUST be a superset of what a clean rebuild would change. Over-reporting is allowed; under-reporting is a conformance failure, tested by comparing against clean rebuilds (B12).
- Results are classified as `newly failing`, `newly passing`, `still passing`, `still failing`, `unknown` and `not run`. `unknown` never counts as passing.
- Each entry links to the source span and dependency chain that connects it to the changed symbol, so `daponte explain` can show why.
- The output has a stable, versioned JSON form (`--format json`) for editor integration.

**Implementation (JSON and editor).** `daponte impact FILE NAME [--to VALUE] --format json` prints schema `daponte.impact/1`: `target` and each `affected` entry give `name`, `kind`, `type`, `artifact` (`part`, `robot`, `job` or null), `location` (file, line, column), `via` (a shortest dependency chain from the changed symbol), `before`, and with `--to` an `after` value and a `status` (`changed`, `unchanged`, `fails` with its diagnostic, or `not_evaluated`); `artifacts` lists the affected parts, robots and jobs; `unaffected` and `checks` match the text form. Impact covers the entry file and what it imports. In the editor the language server answers find-references with a symbol's dependents, puts a code lens above every constant and function that has dependents ("affects 2 parts, 1 job · 7 dependents"), and serves the same report through a `daponte/impact` request, which the VS Code command "Da Ponte: Impact of Constant at Cursor" shows as a list that jumps to each entry.

**Implementation (`choose`).** A `choose` depends on everything its objective and constraints use, so a change reaching them lists the chosen constant and everything after it. With `--to`, each `choose` the change reaches is searched again in the scratch build, as `daponte resolve` would after the edit. The report says for each one whether the recorded pick is still the best, which pick replaces it, or that no candidate is feasible any more, with the closest candidates. A choice with no feasible pick keeps its recorded pick for the choices after it, which are searched as if it stayed. `daponte.choices` is not written, and the JSON form has a `choices` entry for each. Keeping recorded picks unchecked would under-report: a payload change that makes the shoulder servo too weak was listed as not affecting the shoulder.

### 16.7 Model-versus-recording diff (`daponte diff`)

`daponte diff` compares a simulated or predicted trace with a recording of the physical robot doing the same task:

```text
$ daponte diff runs/sim_reach.vtrace records/bench_reach.vrec
model rev 4f2c… · controller rev 91ab… · calibration cal-2026-11-20
alignment: command-start event, residual clock offset 0.4 ms

joint      max |Δposition|   RMS Δ     lag (xcorr)   status
shoulder   2.1°              0.9°      38 ms         ✗ exceeds tolerance 1.0°
elbow      0.6°              0.2°      12 ms         ✓
wrist_1    0.4°              0.1°       9 ms         ✓

hypotheses (sensitivity, not diagnosis)
  shoulder lag is most sensitive to: servo_response_time (Synthetic), link_3 mass (Measured)
```

Requirements:

- Both inputs must refer to compatible robot and controller revisions; a mismatch is `MODEL_REVISION_MISMATCH` unless the user explicitly asks for a cross-revision comparison, which is then labeled in the output.
- Alignment is explicit: an event, a declared clock mapping, or cross-correlation with its residual reported. The recorded clock and replay clock remain distinct (Section 9.10).
- Differences are reported in units with the tolerance that defines pass or fail. Missing streams are reported as missing.
- **Hypotheses** come from parameter sensitivity of the model and are labeled as such, with their provenance. A sensitivity ranking is not a diagnosis. `diff` never changes model parameters; updating them requires an explicit `@measure` calibration job, which produces a new `Fitted` revision.

**Implementation.** `daponte diff MODEL.vlog RECORDING.vlog [--tolerance-deg 1] [--cross-revision]` compares the `q_<joint>` streams of two run logs. Different model or controller revisions are `MODEL_REVISION_MISMATCH`; with `--cross-revision` the output starts with a `CROSS-REVISION COMPARISON` line. Both logs are aligned at their first samples, which the output states. Per joint it reports the largest and RMS position difference and a lag (the time shift, within ±200 ms in 1 ms steps, that best matches the two), with pass or fail against the stated tolerance. A joint stream absent from either log is reported as missing, never as zero difference, and recorded gaps are shown. The exit status is non-zero unless every joint passes. Event-based alignment and sensitivity hypotheses are not yet implemented, and the output says so.

## 17. Diagnostics and developer experience

### 17.1 Diagnostic structure

Each diagnostic includes a stable code, severity, primary source span, concise explanation, relevant secondary spans, affected artifact/model identities, and an optional suggested correction. Fix suggestions must not silently change physical meaning.

Example codes to reserve by category:

| Category | Example code | Meaning |
|---|---|---|
| Core typing | `TYPE_UNIT_MISMATCH` | Incompatible quantity dimensions or kinds |
| Frame typing | `FRAME_TRANSFORM_REQUIRED` | An operation needs an explicit frame conversion |
| Identity | `MODEL_REVISION_MISMATCH` | Inputs refer to incompatible robot/component revisions |
| Geometry | `FEATURE_REFERENCE_INVALID` | Named feature was removed or became ambiguous |
| Packages | `PACKAGE_CYCLE` | Dependency graph contains a forbidden cycle |
| Visibility | `PRIVATE_SYMBOL` | A consumer attempted access outside an export boundary |
| Backend | `CAPABILITY_UNSUPPORTED` | Selected target cannot implement a required operation |
| Solver | `SOLVER_INCONCLUSIVE` | The solver did not establish the requested result |
| Manufacturing | `MACHINING_SETUP_INCOMPLETE` | Required stock/tool/fixture/machine input is missing |
| Runtime | `INPUT_STALE` | Input age violates the declared runtime policy |
| PCB integrity | `PCB_SNAPSHOT_INVALID` | Snapshot schema, required assets, or recorded digests are invalid |
| PCB currency | `PCB_SNAPSHOT_STALE` | Source inputs changed under a source-tracking policy |
| PCB identity | `PCB_FEATURE_REFERENCE_INVALID` | A required board feature was removed or became ambiguous |
| PCB mapping | `PCB_PIN_MAPPING_INVALID` | A required mapping is missing, ambiguous, or incompatible |
| PCB coverage | `PCB_COVERAGE_INCOMPLETE` | Available data cannot satisfy the requested check scope |
| PCB toolchain | `PCB_ADAPTER_UNAVAILABLE` | An explicitly selected producer job lacks its required adapter/tool |
| Annotations | `ANNOTATION_UNKNOWN` | The annotation is not in the catalog or any installed extension |
| Annotations | `ANNOTATION_REMOVED` | A revision 0.4 annotation was used; the message names its replacement (Section 4.3) |
| Annotations | `ANNOTATION_NOT_YET_SUPPORTED` | The annotation is in the catalog but not in the installed feature set |
| Tolerances | `TOLERANCE_PROPAGATION_UNSUPPORTED` | An operation cannot propagate a toleranced input |
| Tolerances | `TOLERANCE_DROPPED` | A toleranced value was passed where tolerances are not accepted, without `nominal()` |
| Provenance | `PROVENANCE_POLICY_VIOLATION` | A value with forbidden provenance reaches a target governed by a policy |
| Signals | `SIGNAL_RATE_MISMATCH` | Signals with different rates were connected without `resample` |
| Signals | `LATENCY_BUDGET_EXCEEDED` | Declared latencies along a path exceed its deadline |
| Choices | `CHOICE_STALE` | Inputs to a resolved `choose` changed since resolution |
| Choices | `CHOICE_INFEASIBLE` | No evaluated candidate satisfied every constraint |
| Choices | `CHOICE_UNRESOLVED` | A `choose` has no recorded resolution |
| Safety | `KEEPOUT_VIOLATION` | A plan or target enters a declared keep-out zone |

### 17.2 Example diagnostics

```text
FRAME_TRANSFORM_REQUIRED at tasks.dp:18:21
Target position uses camera.optical; the planner expects arm.base.
Provide Transform<camera.optical, arm.base> valid at the observation timestamp.
Camera calibration reference: profiles.dp:12:5
```

```text
FEATURE_REFERENCE_INVALID at manufacture.dp:25:9
Operation bore_bearing refers to forearm/bearing_bore.
The new CAD revision no longer contains that feature.
Origin: geometry.dp:31:5
No replacement face was selected automatically.
```

```text
SOLVER_INCONCLUSIVE at motion.dp:40:3
The selected inverse-kinematics solver exhausted its iteration budget.
Final residuals: included in the attached report with their units.
This result does not establish that the target is unreachable.
```

```text
PCB_PIN_MAPPING_INVALID at wiring.dp:24:9
Port controller.motor_enable expects the pinned connector-to-device mapping.
The refreshed snapshot changes the physical pad associated with this port.
Board: controller_board; variant: default
Required action: review and explicitly revise the mapping and device binding.
No firmware assignment was inferred from the connector label.
```

```text
PCB_COVERAGE_INCOMPLETE at enclosure.dp:37:5
The required connector-clearance check has no cable envelope for port power_in.
Known board/component geometry was checked; cable clearance remains unknown.
Provide an authored envelope or select an explicitly limited exploratory policy.
```

Illustrated line numbers are examples, not locations in an implemented project.

### 17.3 Editor capabilities

Prioritize syntax/type diagnostics, go-to-definition across packages, hover information for units/frames, export-aware completion, references to affected features, and preview of typed artifacts. Error locations must remain useful after code generation and backend processing.

The editor should show installed versus planned domain support. Autocompleting a planned domain as if it were executable would misrepresent the implementation.

**Implementation.** `daponte lsp` runs a Language Server Protocol server over stdio (`src/daponte/lsp.py`, no dependencies). It republishes diagnostics on open, change and save; hover shows a name's type, units, tolerance, provenance, doc comment and defining file and line, and on an annotation whether it is supported in this build or planned; go to definition follows imports across files and packages; completion offers a module's exports after `name.`, a domain's functions after an `std.*` alias (using the last good analysis while the file is mid-edit and unparsable), and otherwise the names in scope, keywords and built-ins. Find-references lists a symbol's dependents and code lenses show what it affects (see 16.6); artifact previews are not implemented. The VS Code extension (0.3.0) is a dependency-free client for this server.

### 17.4 Documentation generation

Generate API documentation from signatures and explicit doc comments. Include units, frames, stage restrictions, capabilities, failure modes, applicability and examples. Component pages should show their available views and provenance. Package docs should identify the version and backend profiles against which examples were validated.

**Implementation.** `daponte docs [FILE | PACKAGE] [--format md|html] [--out DIR]` writes one page per source file (for a package, every file under the source root, imported or not), plus an index.

- **Each exported declaration** gets:
  - its signature as written, and its `///` doc (missing docs are marked);
  - types with dimensions and display units, for example `Length (L; shown in m)`; frames appear in the type, for example `Point<base>`;
  - for functions, a parameter table and the stage: whether it compiles to C++ for devices or is host-only, with the reason from IR lowering;
  - for constants, provenance;
  - for records, a field table with field docs; for enums, variants with their docs.
- **Modules** list their capabilities (`Needs: @mechanics`).
- **The index** names the package, version, kind and edition, its dependencies (with requirements), its targets, and the Da Ponte, CadQuery and MuJoCo versions the docs were generated against.
- **HTML** is a dependency-free conversion of the same Markdown.
- **Not yet.** Failure modes (the diagnostics a call can raise) and examples are later work.

## 18. Testing and acceptance criteria

### 18.1 Meaningful test levels

Test language semantics, representation invariants, backend contracts, cross-domain integration, and actual hardware separately. A unit test passing in a mock backend is not evidence that a physical robot works. Conversely, one successful robot demonstration does not validate every language construct.

### 18.2 Language and package conformance

| ID | Test | Required outcome |
|---|---|---|
| L01 | Add 100 mm and 0.2 m | Correct 0.3 m value and compatible type |
| L02 | Add length to time | Compile-time error at the offending expression |
| L03 | Use scalar where Angle is required | Explicit conversion/constructor required |
| L04 | Pass Energy where Torque is required | Semantic-kind error despite matching dimensions |
| L05 | Pass a parameter with wrong units to an imported function | Error at the call with parameter declaration reference |
| L06 | Call a private helper through an import | Export-boundary error |
| L07 | Import a transitive dependency through two paths | One resolved identity per selected package instance; no accidental duplicate initialization |
| L08 | Create a package or constant dependency cycle | Diagnostic includes a useful cycle path |
| L09 | Import a library containing an invalid unused function | Full-module checking reports the error |
| L10 | Fold arithmetic around an eventual runtime failure | Preserve defined evaluation/error behavior |
| L11 | Import a package declaring a hardware job | No device activation during import/check |
| L12 | Use an unsupported annotation or backend operation | Explicit failure; no empty placeholder output |
| L13 | Alter a local dependency without changing its version string | Affected cache keys change |
| L14 | Use incompatible package-defined nominal types | Require a declared compatibility adapter |

### 18.3 Physical-model and geometry conformance

| ID | Test | Required outcome |
|---|---|---|
| P01 | Transform a known point A to B and back | Recover within a stated numerical tolerance |
| P02 | Compose transforms with mismatched intermediate frames | Type error |
| P03 | Shift an inertia tensor to a known point and compare with an independent calculation | Correct rotated/translated result |
| P04 | Change geometry while keeping a named bore semantically intact | Reference remains valid with updated coordinates |
| P05 | Delete or ambiguously split a required feature | Dependent operations fail without nearest-face guessing |
| P06 | Simplify collision geometry | Preserve source revision and approximation metadata |
| P07 | Change material density | Update derived mass/inertia without changing shape |
| P08 | Use measured geometry alongside nominal CAD | Distinct views/revisions remain distinguishable |
| P09 | Give a five-axis arm an unsupported fully constrained pose task | Correct constraint/solver status; no invented sixth degree of freedom |
| P10 | Supply invalid inertia or zero joint axis | Model validation fails |

### 18.4 Simulation, motion and manufacturing conformance

| ID | Test | Required outcome |
|---|---|---|
| B01 | Export known single-joint/pendulum fixtures | Agreed geometry, axis, mass and qualitative dynamics |
| B02 | Export angle-valued fields with different backend conventions | Correct per-field conversions |
| B03 | Compare simulator and source forward kinematics | Agreement within declared tolerances |
| B04 | Replan after forearm revision | New plan or specific failure tied to the new revision |
| B05 | Sampled path collision test | Report sampling coverage instead of universal clearance |
| B06 | Missing motor dynamics for a torque-feasibility claim | Unknown/unsupported result rather than pass |
| B07 | Resolve a bore operation from a named CAD feature | Correct nominal axis, position and dimensions |
| B08 | Round-trip supported machine output through an independent interpreter/checker | Match intended path and modal settings within tolerances |
| B09 | Deliberately duplicate radius compensation | Detect or fail conformance; do not emit a shifted result silently |
| B10 | Missing fixture/tool/machine profile | Manufacturing job fails with specific missing inputs |
| B11 | Cancel a backend job | No partially published artifact replaces the last successful output |
| B12 | Compare incremental rebuild with clean rebuild | Equivalent relevant artifacts/results under the selected reproducibility policy |

### 18.5 Runtime and hardware qualification

Use one declared reference hardware configuration. Test calibration mapping, command/feedback units, joint direction, input-age policy, fault propagation, disconnect behavior, controller timing and installed-revision compatibility. Perform simulated and bench tests before claims about the complete arm.

Acceptance evidence must distinguish software tests, simulated scenarios, measured bench behavior and full robot demonstrations. State sample counts, measurement conditions, uncertainty and remaining untested regimes where relevant.

### 18.6 Product-level acceptance

For the forearm revision, record the number of manual edits, files touched, time to regenerate consistent artifacts, errors caught, and measured discrepancy between predictions and hardware. Compare with a documented baseline workflow.

The goal is a repeatable reduction in duplicated work and silent inconsistency. Do not fabricate a target improvement percentage before collecting a baseline.

### 18.7 Optional PCB adapter conformance

These tests apply only when the PCB adapter is implemented. Tests for a project without PCB dependencies remain part of the core build's isolation checks.

| ID | Test | Required outcome |
|---|---|---|
| PCB01 | Move a mounting hole in the source board and refresh its snapshot | Dependent standoff/fastener references update; incremental and clean results agree |
| PCB02 | Move a connector with an authored opening and cable-clearance profile | Dependent cutout updates; missing profile or lost identity produces a specific diagnostic |
| PCB03 | Import an asymmetric board with known top/bottom component poses | Units, axes, offsets and side transformations agree with independent expected coordinates |
| PCB04 | Remove a component's 3D model or required clearance data | Affected clearance result is unknown/incomplete, never an unconditional pass |
| PCB05 | Renumber a mapped pad or introduce ambiguous connector identity | Electrical/device consumers fail until an explicit mapping resolves the change |
| PCB06 | Change a relevant source file, model asset or variant without refreshing | Currency check rejects the stale snapshot; a deliberately pinned historical snapshot remains labeled historical |
| PCB07 | Run import, refresh and rule-check capture | Source project hashes remain unchanged; only declared derived outputs are written |
| PCB08 | Build the reference arm without a PCB dependency and without KiCad installed | Normal arm build has no PCB-tool requirement or discovery failure |
| PCB09 | Receive a completed rule-check process with reported violations | Preserve violations and policy status; successful process execution is not converted to a passing design check |
| PCB10 | Supply only a STEP board model to an electrical consumer | Missing electrical mapping is diagnosed instead of inferred from geometry |
| PCB11 | Consume a complete distributed snapshot without the PCB tool installed | Mechanical/electrical consumers run without attempting refresh or tool discovery |
| PCB12 | Cancel or fail snapshot refresh after temporary files are written | Last successful snapshot remains intact; incomplete outputs are not published |
| PCB13 | Tamper with an asset or reference a path outside declared roots | Integrity/path validation fails before geometry or mapping is consumed |
| PCB14 | Preserve connector labels while changing a mapped MCU pad | Affected device compatibility is invalidated; no automatic firmware reassignment occurs |
| PCB15 | Place two instances of the same snapshot at different transforms | Definition identity is shared; instance identity, placement, and wiring remain distinct |
| PCB16 | Encounter one known collision and one region with missing geometry | Report the collision and incomplete coverage; do not hide either behind a single success flag |
| PCB17 | Use a many-pad logical terminal or an explicitly unsupported mapping relationship | Preserve the supported relationship or issue a specific capability diagnostic |
| PCB18 | Run a required check with outcome `unknown` or `not_run` | Required-check policy is not satisfied; exploratory exceptions remain labeled |
| PCB19 | Change only electrical mapping metadata | Affected electrical/device consumers rebuild; any mechanical cache reuse agrees with a clean build |
| PCB20 | Change a board-local feature and place it in a rotated assembly | Derived mounting/cutout coordinates follow the declared transform without double application |

### 18.8 Revision 0.5 feature conformance

| ID | Test | Required outcome |
|---|---|---|
| N01 | Use `@kinematics` from revision 0.4 | `ANNOTATION_REMOVED` naming `@mechanics` with `std.kinematics` |
| N02 | Use `@fabricate` without `process`, or with an uninstalled process | Annotation-argument error listing the supported processes |
| N03 | Use a reserved catalog annotation outside the installed feature set | `ANNOTATION_NOT_YET_SUPPORTED` with the planned milestone; no placeholder output |
| N04 | Add `100 mm ± 0.1 mm` and `50 mm ± 0.2 mm` | Nominal 150 mm; worst-case linear ±0.3 mm; RSS ±0.2236 mm; two contributors |
| N05 | Write `10 mm ± 1 s` | Unit error at the deviation |
| N06 | Pass a toleranced length to an operation that does not accept tolerances | `TOLERANCE_DROPPED`; succeeds with `nominal()` |
| N07 | Compare `tolerance_stack` RSS for a planar two-link arm with an independent hand calculation | Agreement within the stated numerical tolerance; correct contributor shares |
| N08 | Deploy a target that depends on a `Synthetic` value under a policy forbidding it | `PROVENANCE_POLICY_VIOLATION` showing the dependency chain |
| N09 | Connect a 500 Hz signal to a 100 Hz input | `SIGNAL_RATE_MISMATCH`; succeeds with explicit `resample` |
| N10 | Declare latencies summing over a deadline | `LATENCY_BUDGET_EXCEEDED`; a passing budget is labeled `declared` |
| N11 | Change an input of a resolved `choose` | `CHOICE_STALE` listing the changed input; the source file is unchanged |
| N12 | `choose` with constraints no candidate meets | `CHOICE_INFEASIBLE` with the closest candidates and failed constraints |
| N13 | `daponte impact` on each mutation in Section 15.6 | Invalidated set is a superset of what a clean rebuild changes |
| N14 | Plan through a keep-out zone | `KEEPOUT_VIOLATION` with time, configuration, body and penetration |
| N15 | `daponte teach` into an existing file path | Refuses to overwrite; no file is changed |
| N16 | `daponte teach` on a demonstration that violates a joint limit | Generation stops at the offending waypoint unless draft mode is selected and labeled |
| N17 | `daponte diff` between traces from different robot revisions | `MODEL_REVISION_MISMATCH` unless a labeled cross-revision comparison is requested |
| N18 | `daponte diff` with a missing recorded stream | The stream is reported missing, not as zero difference |

## 19. Implementation sequence and ownership

### 19.1 Release gates

| Gate | Deliverable | Required completion evidence |
|---|---|---|
| M0 — contracts | Freeze first-edition grammar, unit/frame semantics, IR boundaries and reference fixture data | Reviewed specification and no unresolved blocker for M1 |
| M1 — language/libraries | Modules, exports/imports, functions, quantities, records, local packages and diagnostics | Applicable L-series tests and self-contained library examples |
| M2 — geometry/identity | One CAD adapter, named features, materials, assemblies and dependency tracking | Applicable P-series tests and edit-sequence fixtures |
| M3 — robot/simulation | Rigid tree model, kinematics, one motion planner, controller description and simulator adapter | Source/export agreement, successful and failing reference tasks |
| M4 — manufacture | Bounded 2.5D operation set, one machine profile/postprocessor and verification | Manufacturing B-series tests and complete offline revision demonstration |
| M5 — arm/glove | One device/driver configuration, controller runtime, calibration and glove mapping | Measured bench/runtime evidence and physical revision demonstration |
| M6 — engineering workflow | Scenarios, stronger dynamics/analysis, optimization, recording/replay and inspection | Documented applicability and scenario-based validation |
| M7 — ecosystem | Version/lock resolution, packaging/docs, additional backends and extension API | Independent package author successfully builds a compatible library |

Revision 0.5 features are assigned to gates as follows:

| Feature | Gate | Notes |
|---|---|---|
| Annotation catalog, removed/reserved diagnostics | M1 | N01–N03 |
| Toleranced quantities: types and arithmetic | M1 | N04–N06 |
| Provenance types and propagation | M1 | Policies are enforced at M5 deployment |
| Rate-typed signals | M1 types; M5 runtime | Latency budgets need the M5 runtime |
| `daponte impact` without `--evaluate` | M2 | Needs the dependency graph |
| Kinematic tolerance stack-up | M3 | N07 |
| Keep-out zones | M3 offline; M5 runtime | N14 |
| `daponte impact --evaluate` | M3 | Needs evaluable checks |
| `choose` and `daponte resolve` | M3 | Grid and list methods first |
| `daponte teach` | M5 simulator first, then hardware | N15–N16 |
| `daponte diff` | M5 | N17–N18 |

The first edition (Section 4.4) is complete when M1–M3 and M5 pass with the six first-edition annotations. M4 (CNC) is not required for a printed-part arm; it remains a gate for machined parts.

The existing 0.1 numerical prototype is background material, not completion of M1. Code changes should begin only in the implementing team's work, using this document as the handoff.

Optional PCB track: after M2, add only the snapshot/consumer features justified by Section 10.8's benefit gate, with the applicable PCB-series tests. It is independently installable and must not block the arm milestones. Circuit design and routing remain external-tool responsibilities.

### 19.2 Dependency order

Do not implement 20 independent annotation handlers before the shared model exists. Establish the type system, identity/provenance, module system and backend contracts, then complete one path through the workflow. Later domains should reuse those contracts.

The geometry and simulation adapters can be developed independently after their shared schemas are frozen. A manufacturing implementation needs stable feature references and setup definitions. Physical deployment needs actual device/interface contracts and calibration data.

### 19.3 Responsibility boundaries

| Area owner | Owns | Must coordinate with |
|---|---|---|
| Language/compiler | Grammar, names, types, stages, source mapping | All domain owners |
| Physical model | Identity, frames, units, graph schemas, provenance | CAD, mechanics, runtime |
| CAD/manufacturing | Feature lineage, geometry, process plans, machine adapters | Physical model and inspection |
| Optional PCB integration | Board snapshots, source ownership, geometry/pin mappings, PCB-tool adapter | CAD, electrical/device libraries and packages |
| Robotics/simulation | Kinematics, dynamics, tasks, simulation adapters | Compiler and runtime |
| Runtime/hardware | Scheduling, drivers, calibration bindings, fault behavior | Controller/task libraries |
| Packages/tooling | Resolution, compatibility, docs/editor/CLI | Compiler and backend maintainers |
| Validation | Conformance fixtures, numerical comparisons, integration evidence | Every owner |

One implementer may fill multiple roles. The interfaces remain explicit so implementation decisions do not conflict silently.

### 19.4 Definition of done for a domain

A domain is supported only when it has documented syntax/API, types and semantic checks, usable lowering/evaluation, at least one supported target where needed, source-level diagnostics, conformance tests, and a versioned example demonstrating its connection to the shared model.

A domain that merely parses or creates a placeholder object is experimental syntax, not a completed feature. The CLI and documentation must state that status.

## 20. Performance, optimization, and reproducibility

### 20.1 Performance priorities

Prioritize correct incremental rebuilds, useful diagnostics, bounded resource use and integration reliability. Native execution speed matters most for selected runtime/numerical workloads; rebuilding a CAD model or running contact simulation has a different performance profile from parsing source.

Publish benchmarks with fixed inputs, hardware, compiler/backend versions, tolerances and correctness criteria. Report frontend time, geometry rebuild time, solver time, serialization, memory and runtime timing separately. Avoid one unsupported claim that the entire language is faster than all alternatives.

### 20.2 Optimization opportunities

Candidate passes include constant propagation, repeated geometry-query reuse, dependency-based incremental rebuilding, elimination of unused pure computations, specialized kinematic kernels, common typed subexpressions, and backend-specific code generation.

Each pass requires equivalence criteria appropriate to its domain. Reassociating floating-point expressions, changing contact approximations, altering solver tolerances or simplifying geometry can change results. Treat those changes as explicit numeric/model policies when exact equivalence is unavailable.

### 20.3 Reproducibility classes

Artifacts should declare one of the supported reproducibility claims:

- Content reproducible: same declared toolchain/inputs produce identical serialized content under a tested profile.
- Numerically reproducible: results agree within declared tolerances under the tested conditions.
- Seeded stochastic: seeds and distributions are recorded, with remaining nondeterminism identified.
- Measured: tied to a physical run and its recorded conditions; not assumed repeatable bit-for-bit.

Do not promise bitwise-identical physics across arbitrary processors, parallel solvers or engine versions. Version-pinned inputs and useful provenance remain valuable even when exact determinism is unavailable.

**Implementation.**

- **Built artifacts.** Parts, MJCF models, G-code and setup sheets, and firmware headers declare `"class": "content"`. That claim is tested: incremental and clean builds are byte-identical (B12), and so are repeated CAD and CNC builds.
- **Seeded stochastic results.** `daponte eval --monte-carlo` results report their seed and distribution (Section 6.8).
- **Measured data.** This is marked with `measured(...)` and listed in provenance.
- **Not claimed.** Numerically reproducible simulation runs are not claimed until simulation runs become artifacts (roadmap item 53).

### 20.4 Resource limits

Provide configurable limits for compilation/elaboration steps, recursion where permitted, memory, backend execution time, optimization evaluations and log size. Defaults must be established using the reference fixtures before a release gate. Budget exhaustion produces a classified incomplete result, not a false feasibility or correctness claim.

**Implementation.**

- **The limits.** `[limits]` in `daponte.toml` sets:
  - `loop_steps`: loop iterations per evaluation, default 1,000,000;
  - `call_depth`: recursion, default 200;
  - `choose_budget`: candidates per `choose`, default 1,000; a `with (budget: …)` on the choose overrides it.

  Each must be a whole number in a stated range (`MANIFEST_INVALID`).
- **Running out.** Exhausting a limit is `EVAL_BUDGET_EXCEEDED` or `CHOICE_BUDGET_EXCEEDED`. The message says the result is incomplete, not wrong, and the help names the limit to raise.
- **Later work.** Memory and backend wall-clock limits are later work.

## 21. Decisions and explicit limits

Revision 1.0 records the decisions the reference implementation made, and the ones still open.

| Decision | Made | Notes |
|---|---|---|
| Core grammar and numeric kinds | Frozen (Section 5.5, `tests/test_grammar.py`) | `Int`, quantities with dimension and kind, tolerances, provenance, signals |
| Compiler implementation language | Python 3.11+ | For direct access to geometry, simulation and analysis tools. The real-time device side is generated C++ or Java |
| Native compiler infrastructure | A typed IR with C++ and Java backends | Checked against the interpreter. MLIR was not needed |
| Geometry backend | Open CASCADE through CadQuery | Feature lineage is tested across edits (P04, P05) |
| Simulator | MuJoCo | MJCF and URDF are generated from the shared model; every approximation is listed |
| Structural and fluid analysis | Gmsh with CalculiX; OpenFOAM | Run in WSL on Windows. Mesh convergence is evidence, not decoration |
| Controller model and task interface | One typed controller with a declared rate, run on the host and compiled to C++ | Real-time profile checked |
| CNC dialect | Generic and LinuxCNC profiles | Independent interpreter round-trip (B08, B09) |
| PCB integration | KiCad `.kicad_pcb` snapshots parsed directly | All of PCB01-PCB20 are met; DRC needs `kicad-cli` and is reported not run without it |
| Chip flow | Yosys, Icarus Verilog, Verilator, OpenSTA | Bundled illustrative cell library; place and route still to come |
| Registry, plugin ABI and licensing | Local and git packages by exact commit; hash-pinned extensions | A public registry and licence choice wait for a public release |
| Runtime hardware for the reference arm | **Open** | Waits on the owner's choice of servos, board and glove (roadmap items 73, 78, 81, 82) |
| Actual arm dimensions and motor models | **Open** | Measured values replace the `synthetic(...)` placeholders once the arm exists |

Explicit limits. Da Ponte does not claim:
- world-first novelty;
- formal physical guarantees;
- universal controller compatibility;
- production certification.

Its analyses are engineering estimates with stated assumptions, and many reference values (alloy creep curves, ply data, the generic cell library) are labelled approximate or illustrative. A verdict of `unknown` (for example on an unconverged mesh) is a result, not a failure to report. The research contributions lie in specific implemented and evaluated mechanisms: feature identity across edits, cross-domain consistency checks, typed provenance and traceable revision propagation.

## 22. Prior art and technical references

The implementing team should read relevant primary documentation and research. These references establish existing approaches and integration constraints; their inclusion does not imply that a listed tool supplies every planned feature.

| Reference | Relevance |
|---|---|
| [MIT Robot Compiler](https://www.csail.mit.edu/research/robot-compiler) | Existing work on co-generating mechanical, electrical and software designs; broad robot compilation is established prior art |
| [UCLA RoCo](https://roco.uclalemur.com/about) | Related robot-compiler project and source ecosystem |
| [RobotCAD](https://robotcad.ru/en/) | CAD-based robot structure, mass properties and generated simulation/ROS infrastructure |
| [Onshape-to-robot](https://onshape-to-robot.readthedocs.io/en/v1.0.9/) | CAD assembly conversion to robot descriptions for simulation and computation |
| [SwRI SWORD](https://sword.mpsdev.swri.org/home) | CAD-environment integration of modeling, robot planning and execution |
| [RoboDK CAM documentation](https://robodk.com/doc/en/Options-Menu-CAM-tab.html) | Existing connections between CAM toolpaths and robot manufacturing programs |
| [Open CASCADE](https://dev.opencascade.org/doc/overview/html/) | Candidate geometry-kernel contract and numerical geometry behavior |
| [MuJoCo XML reference](https://mujoco.readthedocs.io/en/stable/XMLreference.html) | Model schema, units/angle conventions, physical and numerical settings |
| [ROS REP 103](https://raw.githubusercontent.com/ros-infrastructure/rep/master/rep-0103.rst) | SI and common robotics coordinate conventions |
| [LinuxCNC G-code overview](https://www.linuxcnc.org/docs/html/gcode/overview.html) | Example controller-language semantics for a concrete postprocessor |
| [KiCad CLI reference](https://docs.kicad.org/10.0/en/cli/cli.html) | Optional existing-tool adapter for board snapshots, export and rule-check evidence |
| [MLIR language reference](https://mlir.llvm.org/docs/LangRef/) | Extensible typed operations and multiple levels of lowering |
| [Semantic Versioning](https://semver.org/spec/v2.0.0.html) | Baseline for package API version policy |

Differentiation to evaluate: a coherent language and library system that preserves physical meaning across design, manufacturing, simulation and motion revisions, with clearer errors and less duplicated work for actual robot projects. This is a product/research hypothesis; the individual techniques and broad integration goal have precedents.

## 23. Handoff checklist and glossary

### 23.1 Before implementation

- Confirm the first release's feature set and do not treat all 20 annotations as simultaneous requirements; Section 4.4 names the first edition.
- Freeze the initial core grammar, quantity kinds, frame direction and package/module mapping.
- Define shared entity schemas and diagnostic codes before backend-specific structures diverge.
- Build the synthetic reference-arm/profile package with documented expected results.
- Assign owners for each interface and milestone.
- Preserve the distinction between the existing numerical prototype and the target language edition.
- Include PCB work only where a concrete board revision benefits from shared geometry or interface data; keep it optional.

### 23.2 Before calling a milestone complete

- Demonstrate the applicable acceptance fixtures, including deliberately failing cases.
- Verify source locations and provenance survive cross-package/backend work.
- Compare incremental and clean builds for relevant mutations.
- Document unsupported semantics and approximation status.
- Show one complete user workflow, including readable diagnostics when it fails.
- Label software, simulation, bench and full-hardware evidence accurately.

### 23.3 Glossary

| Term | Meaning in this specification |
|---|---|
| Domain | A set of operations, types and rules for a part of robotics work |
| Annotation | An `@` declaration selecting module semantics or role |
| Backend | Implementation translating supported typed representations to an engine or target |
| Component | Reusable physical definition with coordinated views and interfaces |
| Instance | A particular placement/installation of a component definition |
| Feature | Named geometric/design object with tracked semantic identity |
| Frame | Named coordinate system with typed relationships to others |
| Elaboration | Building typed models and job/artifact descriptions from source |
| Job | Explicit scheduled computation producing a typed result artifact |
| Artifact reference | Typed dependency on a job's future output |
| Model revision | Identity of a specific physical/configuration description |
| Calibration | Versioned mapping/parameters derived from a declared measurement procedure |
| Capability | An operation or effect an implementation/target explicitly supports |
| Board snapshot | Immutable, versioned derived view of a PCB project, with declared assets, mappings, provenance, and coverage |
| Board variant | Explicit selection of populated components and substitutions for one snapshot |
| Pin mapping | Declared relationship among logical ports, source pins/pads/nets, and optional device signals |
| Coverage | The portion of a requested model or check supported by available data and methods |
| Currency | Whether a snapshot has been compared with available declared source inputs |
| Conformance | Satisfying the applicable specified contracts and tests |
| Toleranced quantity | A quantity carrying its permitted design variation and per-source contributions |
| Provenance kind | The origin category of a value (authored, synthetic, catalog, measured, fitted, inferred), tracked through dependencies |
| Signal | A typed periodic runtime stream whose rate is part of its type |
| Choice | A `choose` expression and its recorded, revision-checked resolution in `daponte.choices` |
| Keep-out zone | A declared region that named robot bodies must not enter, checked offline and at runtime |
| Impact set | The artifacts and checks that a change invalidates, as reported by `daponte impact` |

Central implementation obligation: make the interfaces agree about what physical object a value describes, in what units and frame, under which assumptions, at which revision and execution stage. That agreement is what turns the broad collection of features into one useful robotics language.
