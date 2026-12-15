# Veyra for VS Code

[Veyra](https://github.com/George-Conlan/Veyra) is a programming language for robots and engineering. Units are checked as you type (`0.3 m + 25 cm` is fine, `0.3 m + 2 s` is an error), and the same files describe parts (`@cad`), mechanisms, simulations, electronics and firmware.

This extension has Veyra inside it, so there is nothing else to install.

## Features

- **Live checking:** errors appear as squiggles while you type. Hover over one to see its code and how to fix it.
- **Hover, go to definition, completion and find references,** from the Veyra language server.
- **Syntax highlighting** for keywords, `@annotations`, units after numbers (`180 mm`, `9.81 [m/s^2]`), `±` and types.
- **Commands:** **Veyra: Evaluate Current File** and **Veyra: Check Current File** print their results in the Veyra output panel.
- **Debugging:** press F5 on a `.vey` file to evaluate it under Veyra's debugger.
  - Set breakpoints on a constant's line (it stops before the constant is evaluated) or on a statement in a function.
  - Step over, in and out.
  - The stack shows the constants and calls being evaluated. Variables shows each frame's locals, records and lists.

## Getting started

Make a file named `hello.vey`:

```
module hello {
    export const reach = 0.3 m + 25 cm;
}
```

Then run **Veyra: Evaluate Current File**. The output panel shows `reach = 0.55 m`.

The [examples](https://github.com/George-Conlan/Veyra/tree/master/examples) and the [syntax guide](https://github.com/George-Conlan/Veyra/blob/master/docs/VEYRA_SYNTAX_GUIDE.md) cover the rest of the language.

## Settings

The extension uses its own copy of Veyra. To use another one, put it on your PATH or set `veyra.path` to the program. To use Veyra from a terminal as well, install it with the one-line installer in the [README](https://github.com/George-Conlan/Veyra#install).

CAD (`@cad`) needs Gmsh, which you fetch once with `veyra setup gmsh`. Building native programs needs a C++ compiler (g++ or clang; on Windows, MinGW-w64).

## Feedback

Report problems at [Issues](https://github.com/George-Conlan/Veyra/issues). Ask questions in [Discussions](https://github.com/George-Conlan/Veyra/discussions).

## Building the extension

From the Veyra repository:

```sh
python editors/vscode/build_vsix.py
code --install-extension editors/vscode/veyra-lang-0.5.0.vsix --force
```
