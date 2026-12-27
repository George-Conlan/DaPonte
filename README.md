<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/media/daponte-wordmark-dark.png"><img alt="Da Ponte" src="docs/media/daponte-wordmark-light.png" width="440"></picture></h1>

> Da Ponte was called Veyra until version 0.7. Projects with a `veyra.toml` and `.vey` files still work as they are.
>
> The only official places for Da Ponte are this repository, [dapontelang.com](https://dapontelang.com) and the `georgeconlan` publisher on the VS Code Marketplace. It has nothing to do with daponte.com.

Da Ponte is a programming language for designing robots and other machines. You write the parts, the manufacturing plan, the analysis, the simulation and the robot's code in one program, and every number in it carries its units. Because it's all one program, a change to one value reaches everything that depends on it. If you make a forearm 20 mm longer, `daponte impact` lists what moves and which checks start to fail before you build anything.

![Changing the forearm's length in forearm.dp: the CAD part, its mass and its printer check update](docs/media/forearm.gif)

*Changing the forearm's length in [examples/forearm](examples/forearm/src/forearm.dp). There's also a 27-second overview video: [docs/media/daponte_overview.mp4](docs/media/daponte_overview.mp4).*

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

Running `daponte eval` on this prints `strong_enough = unknown: safety factor 2.13 on a mesh that has not converged ... likely a stress singularity`. The stress at the clamped corner keeps rising as the mesh gets finer, so the 2.13 can't be trusted, and the check says `unknown` instead of `pass`.

### How well it catches mistakes

I compared Da Ponte against Python with the pint units library, which is the best Python has for this, and against plain Python.

- **70 engineering mistakes.** Ten of them are real accidents, such as the Mars Climate Orbiter, the Gimli Glider and the Hyatt Regency walkways. Da Ponte caught or prevented 55 before the program ran, five of the ten accidents among them, and it raised no false alarms on the corrected versions. Python with pint caught 21, and 15 of those only when the bad line actually ran. Plain Python caught 3. I wrote these cases myself, so I knew what Da Ponte could catch when I wrote them.
- **99 real bugs** from the fix history of ArduPilot, PX4, ROS packages and other public projects. They're unit, sign, frame, angle and timing bugs. Da Ponte caught or prevented 70, pint 49 and plain Python none. Most of the 29 misses are wrong signs. Six of the 99 come from ROBUST, a published dataset of ROS bugs. They're every bug in it that a checker could find without running the robot. Two of the six were only caught after I added a check for them. [ROBUST.md](benchmarks/ROBUST.md) goes through all 35 of its physics bugs and explains why the other 29 are out of reach.
- **32,162 mistakes planted by a program** in Da Ponte's own examples. The checker catches 28,602 of them (88.9%); on the first run it caught 28,592. When a unit is left off or belongs to another dimension, it catches 11,278 of 11,288 (99.9%). Most of what gets through has the right type and the wrong value, such as `mm` mistyped as `m`. Wrong signs and wrong sizes are counted apart, and the checker sees almost none of those.

The details are in [RESULTS.md](benchmarks/RESULTS.md), [MUTATION.md](benchmarks/MUTATION.md) and [EVALUATION.md](docs/EVALUATION.md), along with how to rerun them.

### How it's built

[The specification](DaPonte_Unified_Robotics_Specification.md) (revision 1.0) defines the language, and this repository is its reference implementation. The compiler is written in Da Ponte. A small first-stage compiler in Python 3.12+ builds it when a release is made, and you never need Python to use the release. Every test ID in the spec has a passing test ([conformance](tools/conformance.py)).

GitHub's language bar only shows Python and C++ because it doesn't know `.dp` files. The code is about 89,000 lines of Da Ponte, 71,000 of which are the compiler. There are also 69,000 lines in the Python first stage and 34,000 lines of Python tests. The compiler can rebuild itself, and the second and third rebuilds write the same C++ byte for byte ([test_bootstrap.py](tests/test_bootstrap.py)).

## Examples in pictures

Each picture was made from the Da Ponte file linked beside it. The errors and numbers are what Da Ponte printed, and the parts, programs and boards are files that `daponte build` wrote.

### Unit checking

If you add a length to a time, or pass a force where a torque should go, the editor marks it as you type. Here two mistakes get fixed and then the file runs.

![Typing a small arm in Da Ponte: two unit mistakes are caught as they are typed, fixed, and the file evaluates](docs/media/units.gif)

### CAD in SolidWorks

This is a robot joint actuator on its bracket, 25 parts in all ([examples/actuator.dp](examples/actuator.dp)). The parts and their materials are written in Da Ponte, which builds them to STEP and STL. It can also have SolidWorks save them as its own `.SLDPRT` and `.SLDASM` files. An overlap check makes sure no two parts collide. The dimensions show up in SolidWorks as global variables, so you can change one there, run `daponte pull`, and the number changes in the Da Ponte file too.

![A robot joint actuator modelled in Da Ponte, turning in SolidWorks](docs/media/solidworks.gif)

### CNC

The forearm's machining plan is written in the order a machinist would do the work, including flipping the part over for the second side ([examples/forearm/src/machining.dp](examples/forearm/src/machining.dp)). `daponte build` turns it into G-code and a setup sheet.

![The forearm's machining plan beside its G-code, with the toolpath drawn as the program runs](docs/media/cnc.gif)

### Electronics in KiCad

The schematic uses KiCad's own part libraries, and the board layout comes from it ([examples/schematics.dp](examples/schematics.dp)). KiCad opens both files, and the test fails unless KiCad's netlist matches the nets in the code exactly.

![A schematic and circuit board written in Da Ponte, shown in KiCad](docs/media/kicad.gif)

### Walking robots

This hexapod's tripod gait is checked at every step for reach, joint limits and balance before it walks in MuJoCo ([examples/spider_film](examples/spider_film/src/spider.dp)). The animation itself was made by [a Da Ponte program](examples/spider_film/film.dp) that ray traces each frame and writes the GIF.

![A hexapod's tripod gait in Da Ponte beside the walk, simulated and rendered by Da Ponte](docs/media/spider.gif)

## What's in the standard library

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

Da Ponte doesn't have its own CAD kernel or solvers. It keeps the model, the units and the results, and it runs established tools to do the heavy work: Open CASCADE (through CadQuery), MuJoCo, Gmsh, CalculiX, OpenFOAM, PrusaSlicer, Yosys, Icarus Verilog, Verilator and OpenSTA. If one of them isn't installed, Da Ponte tells you instead of skipping the step.

## Example projects

Each of these is one file that type-checks and runs. Each has a test that compares its numbers with theory or published data.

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

Most of these projects also keep an earlier version of the design that fails. The turbojet has an 8 mm shaft that runs through a critical speed, the electric aircraft has spar caps that fail at 0.79 of their load, and the single-board computer has a decoupling network that resonates above its target. I kept them because they were real mistakes made along the way, and the checks caught them.

## Install

Da Ponte is a single program and doesn't need Python or anything else to run.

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

`daponte run` and `daponte compile --program` build native programs, so they need a C++ compiler. That's g++ or clang, or MinGW-w64 on Windows. On Linux, Gmsh also needs a few system libraries for CAD. On Ubuntu that's `apt install libglu1-mesa libxcursor1 libxinerama1 libxft2`, and `daponte setup gmsh` will remind you. You only need Python if you want to work on the compiler itself ([CONTRIBUTING.md](CONTRIBUTING.md)).

Some features use other tools. Da Ponte finds them on its own and tells you when one is missing.

| For | Install |
|---|---|
| FEA (`std.fea`) | `daponte setup gmsh`, plus CalculiX `ccx` (on Windows: inside WSL, `apt install calculix-ccx`) |
| CFD (`std.cfd`) | OpenFOAM from openfoam.org (on Windows: inside WSL) |
| 3D printing | PrusaSlicer |
| Chip flow (`std.chip`) | `apt install yosys iverilog verilator opensta`; place and route: OpenROAD (`micromamba create -p ~/eda/env -c litex-hub -c conda-forge openroad`) and a process's Liberty and LEF files (on Windows: inside WSL) |
| C++ checks / Java (FTC) | g++, or a JDK |
| Firmware (`std.firmware`; CAN drives need a CAN transceiver on the ESP32) | PlatformIO Core (platformio.org's installer); its platforms (ESP32; `raspberrypi` for the Pico; `atmelavr` for the Uno, Nano and Mega), and AccelStepper, ESP32Encoder and Servo libraries, download on the first build |

### VS Code

The VS Code extension (`editors/vscode`) talks to `daponte lsp`. It shows errors as you type, and hovering over a value shows its units, tolerance and where it came from. It also has go-to-definition, completion, and a note above each value showing what a change to it would affect.

Two commands let you edit with the mouse. **Da Ponte: Edit Model in 3D** opens the model next to its source with a handle on each dimension. Drag a handle and the number changes in the file, and when you save the file the view updates. **Da Ponte: Sketch Outline** opens a 2D sketcher for the `cad.outline(...)` under the cursor, and what you draw is written back into the code.

Each system's extension package has Da Ponte built in, so you don't need to install anything else. Search for "Da Ponte" in the Marketplace, or download `daponte-<system>-<version>.vsix` from a release and run `code --install-extension` on it.

## Language basics

A file holds one root module, and modules nested inside it are private unless you export them. An annotation on a module says what kind of work it does. There are 21 of them, including `@cad`, `@mechanics`, `@motion`, `@sim`, `@test` and `@fabricate(process: cnc)`. Many engineering libraries, like `std.vehicle` or `std.motor`, can be used in any module. Others belong to one annotation. `std.cad` needs a `@cad` module, and `std.fea` and `std.cfd` need a `@test` module, because a study is a check on the design.

Units are part of a value's type. You write `180 mm`, `9.81 [m/s^2]` or `0.5 [N*m]`, with compound units in brackets. The checker knows that torque and energy are different things even though both are N·m. It also knows an angle isn't a plain number and an absolute temperature isn't a temperature difference.

A tolerance is part of a value too. `220 mm ± 0.15 mm` carries through arithmetic, kinematics and CAD. At the end you get the worst case, the RSS and a Monte Carlo spread, along with how much each input contributed.

Values can record where they came from: `measured(...)`, `catalog(...)`, `synthetic(...)` or `fitted(...)`. A deployment policy can then refuse to send made-up data to real hardware.

A check returns `pass`, `fail` or `unknown`. You get `unknown` when the answer can't be trusted, for example when an FEA mesh hasn't converged, and it's never counted as a pass. Each analysis also states the model it used, such as linear elastic or vortex lattice, so you can see what was assumed.

The rest is a normal typed language. It has `Int`, records, enums, `Option` and `Result` with exhaustive `match`, and generics. It also has coordinate frames and transforms, quaternions, clocks and timestamps, and signals typed by their rate. `choose` leaves a design value open and lets a search pick it.

If you're an AI model or a tool learning the language, [docs/DAPONTE_FOR_AI.md](docs/DAPONTE_FOR_AI.md) is a short reference that covers the rules new code gets wrong most often.

## Writing a program

This short program shows most of the syntax you need day to day.

```daponte
module shelf {
    // A constant has a type, and a quantity carries its unit.
    export const width = 600 mm;
    export const load = 12 kg * 9.81 [m/s^2];

    // A record groups named fields.
    export record Bracket {
        name: Text;
        reach: Length;
        rated: Force;
    }

    export const brackets = [
        Bracket(name: "left", reach: 150 mm, rated: 80 N),
        Bracket(name: "right", reach: 150 mm, rated: 60 N),
    ];

    // A function with one expression uses `=`. `if` needs an `else` when it gives a value.
    export fn share(total: Force, count: Int) -> Force = if count > 0 { total / count } else { 0 N };

    // A block body ends with `return`. A `for` loop runs over a list or a range like 0..n.
    export fn weakest(bs: Array<Bracket>) -> Force {
        var least = bs[0].rated;
        for b in bs {
            if b.rated < least { least = b.rated; }
        }
        return least;
    }

    export const per_bracket = share(load, len(brackets));
    export const reaches = [b.reach for b in brackets];
    export const spacing = [i * width / 4 for i in 1..4];

    @test module checks {
        import std.test as test;

        export const strong_enough = test.expect(per_bracket < weakest(brackets), "a bracket is overloaded");
        export const fits = test.at_most(sum(reaches), width);
        export const two_brackets = len(brackets) == 2;
    }
}
```

A file holds one `module`, and `export` makes a name visible outside it. `const` names a value that never changes, and its type is inferred unless you write one (`const width: Length = 600 mm;`). A number with a unit is written with a space, as in `600 mm`, and a compound unit goes in brackets.

A record lists its fields, and you build one by naming every field. You read a field with a dot, as in `b.rated`. Lists hold values of one type. `len(xs)` counts them, `xs + ys` joins two lists and `[f(x) for x in xs if ...]` builds a new one.

Functions declare their parameter and result types. A body that is one expression follows `=`, while a block body ends with `return`. Inside a block, `var` makes a local you can reassign. `for x in xs` and `for i in 0..n` are the loops, and `0..n` stops before `n`. An `if` that gives a value needs an `else`.

In a `@test` module, every exported check is a test, and `daponte test` runs them. A `Bool` constant counts as a test too. `test.expect(cond, "why")` passes when the condition holds and prints its reason only when it fails. `test.at_most`, `test.at_least` and `test.near` compare quantities and print both values. You can try the program above with `daponte check`, `daponte eval` and `daponte test`.

[docs/DAPONTE_SYNTAX_GUIDE.md](docs/DAPONTE_SYNTAX_GUIDE.md) covers the rest of the language with examples, including enums, `match`, `Option` and `Result`, generics, frames and `choose`.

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

Phases 1 to 19 of the roadmap are done, except the items that need hardware I don't have. All 74 test IDs in the spec and every diagnostic code have tests. All 21 annotations work, including `@native`, which calls C functions. Before each commit, more than 1,000 unit tests run, along with the bug benchmark, the conformance index and every example.

The results are engineering estimates with their assumptions stated. They aren't a certification. Some of the reference data is marked approximate or illustrative, such as the alloy creep curves, the composite ply data and the generic chip cell library. Da Ponte doesn't do chip power grids, sign-off DRC/LVS, explicit-dynamics impact or general five-axis machining yet.

## Tests

```sh
python tests/run_all.py          # the commit gate: unit tests, bug benchmark, conformance index, every example
cd tests && python -m unittest   # unit tests only
```

If an example needs a tool that isn't installed, it's skipped and the skip is reported by name. CI (`.github/workflows/ci.yml`) runs on Linux and Windows, with and without the optional tools.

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

[Specification](DaPonte_Unified_Robotics_Specification.md) · [Syntax guide](docs/DAPONTE_SYNTAX_GUIDE.md) · [Roadmap](docs/ROADMAP.md) · [Design decisions](docs/DESIGN_DECISIONS.md) · [Evaluation](docs/EVALUATION.md) · [Writing CNC jobs by hand](docs/CNC_GUIDE.md) · [For AI models](docs/DAPONTE_FOR_AI.md)

## License

Apache License 2.0. See [LICENSE](LICENSE).
