# Veyra for VS Code

Adds support for `.vey` files:

- Language mode "Veyra", with `//` comments and bracket matching.
- Syntax highlighting for keywords, `@annotations`, units after numbers (`180 mm`, `9.81 [m/s^2]`), `±` and types.
- Live checking: errors from the Veyra checker appear as squiggles while you type. Hover to see the error code and help.
- Commands: **Veyra: Evaluate Current File** and **Veyra: Check Current File**, which print results in the Veyra output panel.
- Debugging: press F5 on a `.vey` file to evaluate it under Veyra's debugger. Set breakpoints on a constant's line (it stops before
  the constant is evaluated) or on a statement in a function; step over, in and out; the stack shows the chain of constants and
  calls being evaluated, and Variables each frame's locals, records and lists opened up.

## Install

```sh
python editors/vscode/build_vsix.py
code --install-extension editors/vscode/veyra-0.5.0.vsix --force
```

Then reload the VS Code window. Rebuild and reinstall after changing the extension.

The extension runs `veyra`: the copy inside it (the packages for each system on the Marketplace and in each release carry Veyra), else the `veyra` on your PATH, or the program the `veyra.path` setting names. Inside the Veyra repository it runs the repository's own compiler instead, for working on Veyra itself.

## Uninstall

```sh
code --uninstall-extension georgeconlan.veyra
```
