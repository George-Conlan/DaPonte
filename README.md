<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/media/daponte-wordmark-dark.png"><img alt="Da Ponte" src="docs/media/daponte-wordmark-light.png" width="440"></picture></h1>

> Da Ponte was called Veyra until version 0.7. Your `.vey` files still run when you name them; rename them to `.dp` and they work everywhere.
>
> Da Ponte is only published at [github.com/George-Conlan/DaPonte](https://github.com/George-Conlan/DaPonte), [daponte.georgeconlan.com](https://daponte.georgeconlan.com) and under the publisher `georgeconlan` on the VS Code Marketplace. It has no connection to daponte.com or any other site using the name.

**Describe a machine once.** Da Ponte is a programming language for engineering. In one typed, unit-checked source you design parts, plan their manufacture, analyse them, simulate them and program them. Every stage shares the same objects, units, coordinate frames, tolerances, provenance and revisions. Change a forearm length, a battery cell or a wing chord, and `daponte impact` shows what moves and which checks newly fail, before anything is built.

![Changing the forearm's length in forearm.dp: the CAD part, its mass and its printer check update](docs/media/forearm.gif)

*Change one number and the part, its mass and its checks follow ([examples/forearm](examples/forearm/src/forearm.dp)). A 27-second overview: [docs/media/daponte_overview.mp4](docs/media/daponte_overview.mp4).*

```daponte
module bracket {
    export @cad module parts {
        import std.cad as cad;
        import std.material as mat;
        export const rod = mat.assign(cad.extrude(cad.rect(150 mm, 22 mm), 18 mm), mat.named("1018"));
    }

    export @test module checks {
        import std.fea as fea;
        export const squeeze = fea.static(part: parts.rod, supports: ["-x"],
                                          loads: [fea.force(on: "+x", force: [-40 kN, 0 N, 0 N])], mesh: 4 mm);
        export const strong_enough = fea.check(squeeze, min_safety: 2);
    }
}
```

`daponte eval` reports `strong_enough = unknown: safety factor 2.13 on a mesh that has not converged ... likely a stress singularity` because the clamped corner is a singularity. Da Ponte never turns an unconverged number into a pass.

**Measured, against Python at its best:** on 18 engineering mistakes, three of them real accidents (Mars Climate Orbiter, the Gimli Glider, Korean Air 6316), Da Ponte caught or prevented all 18 before anything ran, with no false alarm on the corrected versions. Python with the pint units library caught 11, six of them only when the faulty line ran; plain Python caught 2. On 15 unit, sign, frame and timing bugs fixed in real flight-control and robot code (ArduPilot, PX4, ROS), Da Ponte caught 14, pint 5 and plain Python none; six of them are every bug in the published ROBUST dataset of ROS bugs that a checker could catch, and two of those six were caught only after a check was added for them ([all 35 of its physics bugs, and why 29 are out of reach](benchmarks/ROBUST.md)). And on 1016 mistakes planted at random in Da Ponte's own examples, the checker caught every one; its first run caught 96.9% and exposed a real hole, now fixed ([results and limitations](benchmarks/RESULTS.md), [mutation](benchmarks/MUTATION.md), [method](docs/EVALUATION.md)).

The language is defined by [the specification](DaPonte_Unified_Robotics_Specification.md), revision 1.0. This repository is its reference implementation: a compiler written in Da Ponte, first built by a stage-0 compiler in Python 3.12+ that runs only when the release is made. Every spec test ID has a passing test; see [conformance](tools/conformance.py). GitHub's language bar counts only the Python and C++, because it does not recognise `.dp` files: the code is about 89,000 lines of Da Ponte (the compiler's 71,000 among them), 69,000 lines of the Python stage 0 and 34,000 lines of Python tests. The compiler rebuilds itself to a fixed point: stage 2 and stage 3 write the same C++, byte for byte ([test_bootstrap.py](tests/test_bootstrap.py)).

## See it work

Each picture below comes from the Da Ponte source beside it: the errors and numbers are what Da Ponte printed, and the parts, programs and boards are the files `daponte build` wrote.

**Units are checked as you type.** Adding a length to a time, or putting a force where a torque belongs, is an error before anything runs. Fixed, the file evaluates.

![Typing a small arm in Da Ponte: two unit mistakes are caught as they are typed, fixed, and the file evaluates](docs/media/units.gif)

**CAD, saved by SolidWorks.** Parts and assemblies are modelled in Da Ponte, with their materials and colours, built to STEP and STL, and saved as native `.SLDPRT` and `.SLDASM` files by SolidWorks itself ([examples/actuator.dp](examples/actuator.dp): a robot joint actuator on its bracket, 25 components, with an overlap check that no two parts collide). The file's dimensions go to SolidWorks as global variables: change one there, run `daponte pull`, and the number changes in the Da Ponte file.

![A robot joint actuator modelled in Da Ponte, turning in SolidWorks](docs/media/solidworks.gif)

**CNC from the same part.** The machining plan reads like a machinist's. `daponte build` writes the G-code and a setup sheet from it, including turning the part over ([examples/forearm/src/machining.dp](examples/forearm/src/machining.dp)).

![The forearm's machining plan beside its G-code, with the toolpath drawn as the program runs](docs/media/cnc.gif)

**Electronics in KiCad.** A schematic is written from KiCad's own parts, and the board is laid out from it. KiCad reads both back, and its netlist must be exactly the nets in the code ([examples/schematics.dp](examples/schematics.dp)).

![A schematic and circuit board written in Da Ponte, shown in KiCad](docs/media/kicad.gif)

**Walking robots.** A tripod gait is checked at every sample for reach, joint limits and balance, then walked in MuJoCo, and the walk is recorded. The picture is drawn by [a Da Ponte program](examples/spider_film/film.dp) that ray traces each frame and writes the GIF itself ([examples/spider_film](examples/spider_film/src/spider.dp)).

![A hexapod's tripod gait in Da Ponte beside the walk, simulated and rendered by Da Ponte](docs/media/spider.gif)

## What you can design with it

| Area | What Da Ponte does | Namespaces |
|---|---|---|
| **Robots** | Arms (including seven-axis arms, precision gearboxes and two-arm cells), collaborative arms checked against ISO/TS 15066's limits for working beside people, medical robots (surgical arms through an incision, exoskeletons sized from a person), legged robots, bipeds (ZMP walking), humanoids (whole bodies, centroidal momentum, push recovery), drones (motors, ESCs, your flight controller flown in simulation and built into firmware), underwater vehicles (pressure housings, tethers), surface vessels, wheeled (differential, mecanum, omni, swerve, Ackermann, skid-steer) and tracked robots on soil, mobile manipulators, fleets of mobile robots (charging, scheduling, sizing), Cartesian gantries (CNC, printers, plotters), FTC and FRC robots. Kinematic trees, planar linkages (four-bars, slider-cranks), delta robots, Stewart platforms, cable robots, continuum and snake robots, balancing robots (LQR), inverse kinematics on the board, dynamics, gaits, drivetrains, grippers (jaws, suction, tool changers, tendon fingers), whole-robot checks across domains; MuJoCo simulation; URDF and SDF (Gazebo) export; ROS 2 packages; C++ and Java (FTC) code | `std.mechanics`, `std.kinematics`, `std.ik`, `std.arm`, `std.ground`, `std.gantry`, `std.grip`, `std.safety`, `std.cable`, `std.continuum`, `std.naval`, `std.medical`, `std.balance`, `std.linkage`, `std.parallel`, `std.dynamics`, `std.motion`, `std.sim`, `std.system`, `std.ftc`, `std.aerial`, `std.marine` |
| **Parts and manufacturing** | Parametric CAD with named features that survive edits, assemblies, materials and mass properties; CNC G-code with setup sheets, planned in Da Ponte for 2.5D milling, 3D surfaces (roughing, scallop-height finishing, waterline walls) and lathe turning (facing, drilling, boring, grooving, threading, parting off), tilted (3+2), 4-axis rotary work (indexed faces, a finish wrapped round a bar) and simultaneous 5-axis flank milling of ruled walls, point milling of curved ones (a leaning ball-nose, under overhangs too), blade milling round an axis (blisks) and impeller passages along their flow lines; bull-nose roughing; 3D printing via PrusaSlicer, and metal powder-bed builds (orientation, support, islands, trapped powder, thin walls, time); gyroid, diamond and strut lattices meshed watertight and written as STL; laser cutting; KiCad board snapshots; circuit boards designed in Da Ponte, checked against IPC-2221 and KiCad's DRC, built to Gerber and drill files; schematics from KiCad's own parts, proven by KiCad's ERC and netlist; drawings with GD&T (three views, datums, feature control frames, Y14.5 rules) | `std.cad`, `std.assembly`, `std.material`, `std.cnc`, `std.mill3d`, `std.lathe`, `std.print3d`, `std.lpbf`, `std.lattice`, `std.laser`, `std.pcb`, `std.board`, `std.schematic`, `std.drawing` |
| **Structures and fluids** | FEA (static, thermal, modal, fatigue, centrifugal, creep, low-cycle fatigue, torsion) with Gmsh and CalculiX; CFD (external aerodynamics, compressible nozzles with shocks, enclosure airflow) with OpenFOAM; topology optimization; composite laminates | `std.fea`, `std.cfd`, `std.composite` |
| **Motors and gears** | Torque-speed envelopes, efficiency, inverter checks, and 2D magnetic FEA of motor cross-sections, inner or outer rotor (flux linkage, torque and cogging waveforms, ripple, inductances, step skew, iron loss, magnet eddy loss with the magnets cut along or across, demagnetisation of the magnets; rotor angles solved side by side, only the air gap meshed again as the rotor turns); spur, helical and planetary gears with helical ring gears as CAD, cycloidal and strain-wave drives (contact stress to ISO 6336, bending by Lewis); thermal networks checked against CalculiX, with the contact conductance of pressed joints; parameter sweeps run several cases at a time | `std.motor`, `std.gear`, `std.thermal`, `std.sweep` |
| **Engines** | Piston engines (balance, firing, four-stroke cycle); gas turbines (cycles, nozzles, compressors and turbines, blade shapes from the flow angles, rotordynamics); recuperators (square-channel and printed gyroid cores) and recuperated microturbines; combustors (sizing, air split, hole layout, flames at chemical equilibrium) | `std.engine`, `std.jet`, `std.rotor`, `std.heat`, `std.combustor` |
| **Vehicles and aircraft** | Vehicle dynamics, drive cycles, suspension, battery packs, motors, high-voltage systems, combustion powertrains; aircraft aerodynamics (vortex lattice), stability, performance, structures, propellers | `std.vehicle`, `std.battery`, `std.motor`, `std.hv`, `std.aircraft` |
| **Products, chips, electronics** | Vessel capacity, moldability and drop checks; the open-source chip flow (Verilator, Icarus, Yosys, OpenSTA, OpenROAD place and route); trace impedance, power delivery and enclosure thermals; wiring and power budgets | `std.product`, `std.chip`, `std.electronics`, `std.electrical` |
| **Space** | Orbits and transfers, sunlight and temperatures, solar sails, megastructure scaling | `std.space` |
| **Sensing and control** | Sensors, cameras, Kalman estimation, run logs, controllers at declared rates (compiled to C++ for boards, Java for FTC, JavaScript for the web), devices and deployment, teleoperation, `daponte teach` and `daponte diff` | `std.sensor`, `std.vision`, `std.estimate`, `std.control`, `std.device`, `std.deploy`, `std.teleop` |

Da Ponte has no CAD kernel or solver of its own. It owns the model, units, provenance and verdicts, and drives established tools: Open CASCADE (via CadQuery), MuJoCo, Gmsh, CalculiX, OpenFOAM, PrusaSlicer, Yosys, Icarus Verilog, Verilator and OpenSTA. A missing tool is reported, never silently skipped.

## Reference projects

Each one is a single file that checks and runs, with a test comparing its numbers to theory or published data.

| Project | File | What it shows |
|---|---|---|
| Five-axis arm | `examples/forearm/`, `examples/arm_project/` | CAD forearm, kinematics, CNC and print jobs, targets |
| Hexapod spider, FTC robot | `examples/spider.dp`, `examples/ftc_robot.dp` | Gaits walked in MuJoCo; FTC TeleOp in Java |
| SCARA arm on an Arduino Uno | `examples/scara_uno.dp` | Steppers through belts, inverse kinematics on the board, points sent from a computer |
| Quadruped on a Raspberry Pi Pico | `examples/quadruped_pico.dp` | Its wiring schematic drawn from the robot and proven by KiCad; twelve hobby servos, each leg's inverse kinematics on the board |
| Seven-axis arm, two-arm cell | `examples/industrial_arms.dp` | Strain-wave and cycloidal gearboxes, redundant IK and elbow swing, tool sag, clearance between arms |
| Cart, skid-steer rover, tracked explorer | `examples/ground_robots.dp` | Steering linkage and cornering limits, turning on the spot, sinkage and climbing in sand and snow |
| CNC router, belt plotter | `examples/gantry_machines.dp` | Ball-screw critical speed, buckling and life; reflected inertia; belt resonance; bridge sag |
| Quadcopter | `examples/quadcopter.dp` | Motors matched to propellers and battery, a flight controller flown in simulation, flight-board and radio firmware |
| Arm on CAN drives | `examples/can_arm.dp` | An ODrive, a CubeMars actuator and a CANopen CiA 402 servo drive on one bus |
| Grippers and a finger | `examples/end_effectors.dp` | Suction load cases and evacuation, jaw force, tool-changer moment, a tendon finger's pinch |
| Cobot cell | `examples/cobot_cell.dp` | ISO/TS 15066 speed limits by body region, a move's tool speed, clamping force |
| Cable camera, cable platform | `examples/cable_cam.dp` | Tensions that only pull, the flyable workspace, winch sizing |
| Tendon trunk and snake | `examples/continuum_snake.dp` | Constant-curvature kinematics, tendon pulls and tensions, a serpenoid gait |
| ROV housing, tether, survey boat | `examples/marine_robots.dp` | Rated depth, tether drag in a tide, a boat's stability with a winch over the side |
| FRC robot | `examples/frc_robot.dp` | Arm and elevator feedforward gains from physics, a swerve sprint that would brown out without current limits, and Constants.java |
| Humanoid | `examples/humanoid.dp` | A 1.6 m body from human proportions: momentum mid-stride with and without arm swing, and the hardest shove it takes without stepping |
| Warehouse fleet | `examples/fleet.dp` | Two robots and one charger: deliveries planned on time above each robot's reserve, and the fleet sized for 40 orders an hour |
| Motor plate drawing | `examples/drawings.dp` | A shop drawing with datums and position tolerances at MMC, checked against Y14.5, and a check that M3 screws assemble |
| Power board, schematic to Gerbers | `examples/schematics.dp` | A 5 V to 3.3 V board in KiCad's own parts: every pin accounted for, KiCad's netlist exactly the declared nets, and the routed board matching the schematic by KiCad's parity check |
| Servo power board | `examples/circuit_boards.dp` | A two-layer board for three servos: 3 A tracks sized by IPC-2221, Da Ponte's and KiCad's rule checks, Gerbers for a fab house |
| Surgical port, exoskeleton leg | `examples/medical_mechanisms.dp` | An instrument kept through a port along a planned path; motors sized to carry half a leg's holding torque |
| Two-wheeled balancer | `examples/balancer.dp` | LQR at the loop's rate, recovery from a push, the controller compiled with its gains |
| Gripper, delta, Stewart platform | `examples/parallel_robots.dp` | Four-bar transmission and torque, delta workspace and motor load, platform reach and leg forces |
| V8 engine | `examples/v8.dp` | Geometry, balance, firing, cycle loads; connecting-rod stress and fatigue in FEA |
| Hobby turbojet | `examples/turbojet.dp` | Compressor wheel and turbine blades from the cycle, nozzle, blade stress and creep, spool critical speeds, combustor; all 21 parts made and assembled with their clearances checked: the shaft turned, both wheels milled on 5 axes, the liner printed in Inconel |
| Turbojet controller | `examples/turbojet_ecu.dp` | Start sequence, speed governor with acceleration and deceleration fuel schedules, an exhaust-temperature limiter, trips for flameout, overspeed, overtemperature, a failed light-off and stale sensors; tested against an engine model and compiled to C++ |
| 36 kW microturbine | `examples/microturbine.dp` | Recuperated cycle, printed recuperator, combustor laid out for the cycle, its liner drawn and planned for a metal print |
| Mould half, lathe spindle | `examples/mould_cavity.dp`, `examples/lathe_spindle.dp` | 3D-milled cavity (roughing, finishing, walls); a bored, threaded spindle turned on a lathe |
| Electric car | `examples/electric_car.dp` | Cells to range: pack, motor, inverter, HV protection, drive cycle, chassis stiffness |
| Electric aircraft | `examples/electric_aircraft.dp` | Aerodynamics, stability, propeller and motor, endurance, carbon spar caps |
| Water bottle | `examples/water_bottle.dp` | Capacity, mold checks, drop screen |
| RISC-V core | `examples/riscv_chip.dp` | Lint, simulation, synthesis and timing of a small RV32I core |
| Single-board computer | `examples/sbc_enclosure.dp` | 50-ohm traces, decoupling, fan and junction temperatures |
| Dyson swarm | `examples/dyson_swarm.dp` | Why a rigid shell fails; what a swarm costs |

Each project includes a design that fails before the final one passes: an 8 mm turbojet spool that runs through a critical speed, spar caps that fail at 0.79x, a decoupling network that resonates above target. These are real iterations, and the language catches them.

## Install

Da Ponte is one program with no other requirements: its compiler is written in Da Ponte.

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/George-Conlan/DaPonte/master/install.ps1 | iex
```

**macOS and Linux:**

```sh
curl -fsSL https://raw.githubusercontent.com/George-Conlan/DaPonte/master/install.sh | sh
```

Or download `daponte-<version>-<system>.zip` from the [releases](https://github.com/George-Conlan/DaPonte/releases), unpack it anywhere and put the folder on your PATH. Then:

```sh
daponte eval examples/arm_reach.dp      # the examples are in this repository
daponte setup gmsh                       # once, for CAD (@cad, std.cad, std.fea): fetches Gmsh from gmsh.info
```

`daponte run` and `daponte compile --program` build native programs, so they need a C++ compiler (g++ or clang; on Windows, MinGW-w64). On Linux, CAD also uses the system's GLU and X libraries that Gmsh loads (on Ubuntu: `apt install libglu1-mesa libxcursor1 libxinerama1 libxft2`); `daponte setup gmsh` says so. Working on Da Ponte's own compiler is the one thing that uses Python: see [CONTRIBUTING.md](CONTRIBUTING.md).

Optional tools, found automatically and reported when missing:

| For | Install |
|---|---|
| FEA (`std.fea`) | `daponte setup gmsh`, plus CalculiX `ccx` (on Windows: inside WSL, `apt install calculix-ccx`) |
| CFD (`std.cfd`) | OpenFOAM from openfoam.org (on Windows: inside WSL) |
| 3D printing | PrusaSlicer |
| Chip flow (`std.chip`) | `apt install yosys iverilog verilator opensta`; place and route: OpenROAD (`micromamba create -p ~/eda/env -c litex-hub -c conda-forge openroad`) and a process's Liberty and LEF files (on Windows: inside WSL) |
| C++ checks / Java (FTC) | g++, or a JDK |
| Firmware (`std.firmware`; CAN drives need a CAN transceiver on the ESP32) | PlatformIO Core (platformio.org's installer); its platforms (ESP32; `raspberrypi` for the Pico; `atmelavr` for the Uno, Nano and Mega), and AccelStepper, ESP32Encoder and Servo libraries, download on the first build |

The VS Code extension (`editors/vscode`) is a language-server client for `daponte lsp`. It gives diagnostics, hover with units, tolerances and provenance, go-to-definition, completion and impact code lenses, and **Da Ponte: Edit Model in 3D**, which shows a model beside its source with a handle on each dimension: dragging one rewrites that number in the file, and saving the file updates the view; and **Da Ponte: Sketch Outline**, a 2D sketcher for the `cad.outline(...)` at the cursor, whose drags and names are written into the source. Its package for each system has Da Ponte inside it, so it needs nothing else: install it from the Marketplace (search for "Da Ponte Language"), or download `daponte-lang-<system>-<version>.vsix` from a release and run `code --install-extension` on it.

## The language in five minutes

- **Modules and annotations.** A file holds one root module. Nested modules are private unless exported. An annotation selects a domain: `@cad`, `@mechanics`, `@motion`, `@sim`, `@test`, `@fabricate(process: cnc)` and 14 more. Most engineering namespaces (`std.fea`, `std.vehicle`, `std.aircraft`...) work in any module.
- **Units are part of the type.** `180 mm`, `9.81 [m/s^2]`, `0.5 [N*m]`. Torque is not energy, an angle is not a plain number, and absolute temperatures are not temperature differences. Compound units go in brackets.
- **Tolerances are values.** `220 mm ± 0.15 mm` propagates through arithmetic, kinematics and CAD, and reports worst-case, RSS and Monte Carlo spreads with each contributor's share.
- **Provenance is typed.** `measured(...)`, `catalog(...)`, `synthetic(...)`, `fitted(...)`. Deployment policies refuse synthetic data on hardware.
- **Checks have three outcomes.** `pass`, `fail`, or `unknown`, for example on an unconverged mesh. An `unknown` is never reported as a pass.
- **Every analysis states its model.** Each report says what was assumed: linear elastic, vortex lattice, single-zone cycle, illustrative cell library, and so on.
- **Core language.** `Int`, records, enums, `Option`/`Result` with exhaustive `match`, generics, frames and transforms, quaternions, clocks and timestamps, rate-typed signals, `choose` for open design values resolved by search.

For models and tools learning Da Ponte, [docs/DAPONTE_FOR_AI.md](docs/DAPONTE_FOR_AI.md) is a compact reference with the rules that most often trip up new code.

## Commands

| Command | Does |
|---|---|
| `daponte check FILE` | Resolve and type-check; diagnostics with stable codes |
| `daponte eval FILE` | Evaluate every constant and print values with units and tolerances |
| `daponte test FILE` | Run `@test` checks: pass, fail or unknown |
| `daponte build FILE [--target T]` | Write artifacts (STL, STEP, 3MF, G-code, MJCF, URDF, slices, logs) incrementally |
| `daponte build FILE --format solidworks` | Native SolidWorks parts and assembly, saved by SolidWorks itself, with the file's dimensions as global variables |
| `daponte pull DOC.SLDPRT` | Write dimensions changed in SolidWorks back into the `.dp` file it was built from |
| `daponte import PART.step` | Write a part or a whole assembly from any CAD program as Da Ponte source (turned and prismatic parts, holes, counterbores, bosses and cuts at any angle, sloped pocket walls, fillets and chamfers), every part rebuilt and checked against the file; a part it cannot write exactly (freeform surfaces) stays a STEP file, still placed, milled and meshed. `--cnc` writes a milling job beside each part. Works in the plain download, with no Python |
| `daponte sync PART.step` | Keep a STEP file and the Da Ponte source made from it one design: a change on either side is written to the other, and your own edits to the source are kept |
| `daponte view [PATH] [--export NAME]` | Turn a part or assembly in the browser (one self-contained page) |
| `daponte diagram [PATH]` | Draw and open the robot's system diagram (`sch.system`) |
| `daponte impact FILE NAME --to VALUE` | What a change would move, which checks newly fail, and which `choose` picks it would change |
| `daponte resolve` | Resolve `choose` expressions by search and record the evidence |
| `daponte explain CODE-or-NAME` | What a diagnostic means, or what a value rests on |
| `daponte setup gmsh` | Fetch Gmsh (from gmsh.info) for CAD, meshing and FEA, and for `@native` modules that call its C API; LAPACK and MuJoCo come with Da Ponte |
| `daponte run FILE --target T --view` | Write a robot target's MuJoCo model and open it in MuJoCo's viewer (`daponte setup mujoco` fetches the viewer once) |
| `daponte compile FILE --target cpp\|java\|js --check` | Generate C++, Java or JavaScript and check it against the interpreter |
| `daponte deploy`, `teach`, `diff` | Deployment bundles, demonstrations to source, model against recording |
| `daponte fmt`, `docs`, `lsp`, `init`, `package`, `lock` | Formatting, API docs, editor server, packages |

## Status and limits

- **Done:** roadmap Phases 1-19, apart from the hardware items. 74/74 spec test IDs and every diagnostic code are tested, and all 21 annotations are supported (the 21st, `@native`, calls C functions). The commit gate runs over 1,000 unit tests, a bug benchmark, the conformance index and every example.
- **Honest limits:** these are engineering estimates with stated assumptions, not certification. Several reference data sets (alloy creep curves, composite ply data, the generic chip cell library) are labelled approximate or illustrative. Not included: chip power grids and sign-off DRC/LVS, explicit-dynamics impact, and general five-axis machining.

## Tests

```sh
python tests/run_all.py          # the commit gate: unit tests, bug benchmark, conformance index, every example
cd tests && python -m unittest   # unit tests only
```

Examples that need a missing optional tool are skipped, and the skip is named. CI (`.github/workflows/ci.yml`) runs on Linux and Windows, with and without the optional backends.

## Repository layout

```text
src/daponte/        lexer, parser, checker, evaluator, IR, C++/Java backends, CLI, LSP
src/daponte/std_*   one module per standard namespace, with the domain model beside it (fea, vlm, motor, chip...)
tests/            tests named by spec ID where one exists, plus a test per feature
examples/         the reference projects above, and smaller programs
benchmarks/       the bug benchmark (Da Ponte, Python and Python + pint, real-project bugs) and the mutation benchmark
docs/             roadmap, design decisions, evaluation protocol, CNC guide, arm guide, AI reference
editors/vscode/   the VS Code extension
```

## Further reading

[Specification](DaPonte_Unified_Robotics_Specification.md) · [Roadmap](docs/ROADMAP.md) · [Design decisions](docs/DESIGN_DECISIONS.md) · [Evaluation](docs/EVALUATION.md) · [Writing CNC jobs by hand](docs/CNC_GUIDE.md) · [For AI models](docs/DAPONTE_FOR_AI.md)

## License

Apache License 2.0: see [LICENSE](LICENSE).
