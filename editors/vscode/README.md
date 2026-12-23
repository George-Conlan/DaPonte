# Da Ponte Language

**Describe a machine once.** [Da Ponte](https://github.com/George-Conlan/DaPonte) is a programming language for robotics and engineering. In one source, checked for units as you type, you design a machine's parts and electronics, analyse them, simulate them, plan how they're made and program the boards that run them. Every stage shares the same objects, units, coordinate frames and tolerances. Change one dimension and Da Ponte shows what moves and which checks now fail, before anything is built.

This extension has Da Ponte inside it, so there's nothing else to install.

![Changing the forearm's length: the CAD part, its mass and its printer check update](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/forearm.gif)

## A whole machine in one hierarchy

A Da Ponte file is a tree of modules. The root module is the machine. The modules inside it are its parts, mechanics, electronics, tests, manufacturing and firmware, each marked with what it is:

```daponte
module bracket {
    export @cad module parts {                       // geometry: sketches, features, assemblies
        import std.cad as cad;
        import std.material as mat;
        export const rod = mat.assign(cad.extrude(cad.rect(150 mm, 22 mm), 18 mm), mat.named("1018"));
    }

    export @test module checks {                     // engineering checks: pass, fail or unknown
        import std.fea as fea;
        export const squeeze = fea.static(part: parts.rod, supports: ["-x"],
                                          loads: [fea.force(on: "+x", force: [-40 kN, 0 N, 0 N])], mesh: 4 mm);
        export const strong_enough = fea.check(squeeze, min_safety: 2);
    }
}
```

The test reads the CAD part directly, so changing the rod's size re-runs the stress check. There are annotations for each kind of work: `@cad`, `@mechanics`, `@motion`, `@sim`, `@control`, `@electrical`, `@device`, `@test`, `@fabricate(process: cnc)` and more. A robot's system diagram is drawn from the same tree.

## What you can design with it

- **Robots:** industrial arms (up to seven axes) and cobots checked against ISO/TS 15066, legged robots and humanoids, medical robots (surgical arms, exoskeletons), marine robots (ROV housings, tethers, survey boats), drones, wheeled and tracked robots and warehouse fleets, grippers and hands, parallel, cable, snake and continuum robots, gantries, and FTC and FRC robots. Covers kinematics, inverse kinematics, dynamics and gaits, with MuJoCo simulation, URDF and SDF export, and ROS 2 packages.
- **CAD:** parametric parts whose named features survive edits, plus assemblies, materials and mass properties. Exports STEP, STL and 3MF, native SolidWorks parts, and shop drawings with GD&T.
- **Manufacturing:** CNC G-code with setup sheets, 3D printing through PrusaSlicer, and laser cutting.
- **Analysis:** structural FEA (static, thermal, modal, fatigue), CFD, motors, engines, vehicles, aircraft and battery packs.
- **Electronics:**
  - Schematics built from KiCad's own parts, then checked by KiCad's electrical rules and netlist.
  - Circuit boards designed in Da Ponte: trace widths sized by IPC-2221, KiCad's design rule check, and Gerber and drill files ready for a board maker.
  - A robot's wiring schematic drawn from the robot itself, plus wiring and power budgets.
  - Trace impedance, power delivery and enclosure temperatures.
  - Chip design with the open-source tools (Yosys, Icarus Verilog, Verilator, OpenSTA).
- **Firmware and control:** controllers that run at declared rates, device drivers, and firmware compiled to C++ for Arduino, Raspberry Pi Pico, ESP32 and other boards, with inverse kinematics on the board.

## See it work

Every picture comes from the Da Ponte source beside it.

![Unit mistakes caught as they are typed](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/units.gif)

![A pan-tilt head modelled in Da Ponte, saved and shown by SolidWorks](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/solidworks.gif)

![A machining plan, its G-code and the toolpath](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/cnc.gif)

![A schematic and circuit board written in Da Ponte, in KiCad](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/kicad.gif)

![A hexapod's gait, simulated and rendered by Da Ponte](https://raw.githubusercontent.com/George-Conlan/DaPonte/master/docs/media/spider.gif)

## Checked as you type

- **Units are part of the type.** `0.3 m + 25 cm` is fine; `0.3 m + 2 s` is an error. Torque is not energy, and degrees passed to `cos` are caught.
- **Tolerances are values.** `220 mm ± 0.15 mm` carries through the maths and the CAD, and Da Ponte reports the worst-case stack.
- **Checks have three outcomes.** `pass`, `fail` or `unknown`. An unconverged mesh is `unknown`, never a pass.

## The extension

- **Live checking:** errors appear as squiggles while you type. Hover over one to see its code and how to fix it.
- **Language server:** hover (with units and tolerances), go to definition, completion and find references.
- **Syntax highlighting** for keywords, `@annotations`, units after numbers (`180 mm`, `9.81 [m/s^2]`), `±` and types.
- **Commands:** **Da Ponte: Evaluate Current File** and **Da Ponte: Check Current File** print results in the Da Ponte output panel.
- **Edit the model in 3D:** **Da Ponte: Edit Model in 3D** (the button at the top right of a `.dp` file) shows the
  part or assembly beside its source, with an orange handle on each dimension written in the file (`width = 30 mm`,
  `radius: 14.9 mm`). Drag a handle, or type a value in the list, and that number is rewritten in the source; the
  rest of the file stays as you wrote it. Edit the source and save, and the view follows. A value worked out from
  others has no handle of its own: drag the numbers it comes from.
- **Sketch an outline:** put the cursor in a `cad.outline(...)` and run **Da Ponte: Sketch Outline** (also on the
  right-click menu). The outline is drawn beside the source: drag a blue point and its numbers are rewritten. A point
  written with a constant's name (`[w, h]`) moves every point that uses the name, and that is how points stay
  level or equal. A point worked out from others (`[w / 2, h + 10 mm]`) is grey and stays put. Shift-click points,
  type a name and press **Name x** or **Name y** to make their coordinates one constant. **New outline** draws one
  corner by corner and writes it at the cursor. Edit the source and the sketch follows.
- **Changes made in SolidWorks:** build with `daponte build FILE --format solidworks` and the part's dimensions go to
  SolidWorks as global variables (Tools > Equations). Change them there, save, and run **Da Ponte: Pull Dimensions
  from SolidWorks** (right-click menu) in the `.dp` file: the new values are written into the file, each in its
  own unit, and the rest stays as you wrote it. Build again for the new shape.
- **Debugging:** press F5 on a `.dp` file to step through its evaluation, with breakpoints, the call stack and variables.

## Getting started

Make a file named `hello.dp`:

```daponte
module hello {
    export const reach = 0.3 m + 25 cm;
}
```

Then run **Da Ponte: Evaluate Current File**. The output panel shows `reach = 0.55 m`.

The [examples](https://github.com/George-Conlan/DaPonte/tree/master/examples) include a hexapod, a quadruped on a Raspberry Pi Pico, a quadcopter, a V8 engine and an electric car, each in one file. The [syntax guide](https://github.com/George-Conlan/DaPonte/blob/master/docs/DAPONTE_SYNTAX_GUIDE.md) covers the language.

## Settings and requirements

- The extension uses its own copy of Da Ponte. To use another, put it on your PATH or set `daponte.path`. To use Da Ponte from a terminal too, use the one-line installer in the [README](https://github.com/George-Conlan/DaPonte#install).
- CAD needs Gmsh, fetched once with `daponte setup gmsh`.
- Building native programs needs a C++ compiler: g++ or clang (on Windows, MinGW-w64).

## Feedback

Report problems at [Issues](https://github.com/George-Conlan/DaPonte/issues). Ask questions in [Discussions](https://github.com/George-Conlan/DaPonte/discussions).

## Building the extension

From the Da Ponte repository:

```sh
python editors/vscode/build_vsix.py
code --install-extension editors/vscode/daponte-lang-0.7.0.vsix --force
```
