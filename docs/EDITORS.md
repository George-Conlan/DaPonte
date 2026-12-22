# Veyra in your editor

Veyra comes with a language server, `veyra lsp`, that speaks the standard Language Server Protocol over its input and
output. Any editor that can start a language server gets:

- errors and warnings as you type (units, fits, loads, everything `veyra check` reports);
- hover: a value's units, tolerance and where it came from;
- go to definition and find references;
- completion (after a `.` too);
- code lenses: each constant's worked-out value above it.

Install Veyra first (veyra.georgeconlan.com, or `install.ps1` / `install.sh` in this repository), and check that
`veyra --version` works in a new terminal. Every setup below starts `veyra lsp` for files ending in `.vey`; a
project's root is the folder holding its `veyra.toml`.

| Editor | How | Checked here |
|---|---|---|
| VS Code, Cursor, VSCodium | the Veyra extension (Marketplace: `georgeconlan.veyra-lang`) | yes |
| Android Studio, IntelliJ IDEA, CLion, PyCharm, GoLand, Rider, WebStorm | the Veyra plugin (below) | yes: tests in the IDE without a window, and JetBrains' Plugin Verifier against Android Studio 2026.2 and IntelliJ IDEA 2025.3 |
| Neovim, Vim, Emacs, Helix, Sublime Text, Eclipse | the settings below | no: written from each editor's own language-server instructions |

## VS Code

Install **Veyra** from the Extensions view (search `@id:georgeconlan.veyra-lang`). It carries its own copy of Veyra for
Windows, macOS (Apple silicon) and Linux, so nothing else is needed.

## Android Studio and the other JetBrains IDEs

The plugin needs **LSP4IJ**, Red Hat's free language-server plugin, which the IDE offers to install with it.

1. Download `veyra-jetbrains-VERSION.zip` from the latest release on GitHub (don't unzip it).
2. **Settings > Plugins >** the gear icon **> Install Plugin from Disk...** and choose the zip. Restart the IDE.
3. Open a `.vey` file. If Veyra isn't on your PATH or where the installer puts it, set its path in
   **Settings > Languages & Frameworks > Veyra**.

Works in IDE versions 2025.3 and later. To build the plugin yourself: `gradle buildPlugin` in `editors/jetbrains`
(Gradle 9 and a JDK 21).

FTC teams: `veyra build` on your robot's `.vey` file writes `VeyraTeleOp.java`; copy it into
`TeamCode/src/main/java/org/firstinspires/ftc/teamcode/` in your FtcRobotController project and build as usual.

## Neovim (0.11 and later)

In `init.lua`:

```lua
vim.filetype.add({ extension = { vey = "veyra" } })
vim.lsp.config("veyra", {
  cmd = { "veyra", "lsp" },
  filetypes = { "veyra" },
  root_markers = { "veyra.toml", ".git" },
})
vim.lsp.enable("veyra")
```

## Vim (with vim-lsp)

```vim
autocmd BufNewFile,BufRead *.vey setfiletype veyra
if executable('veyra')
  autocmd User lsp_setup call lsp#register_server({
    \ 'name': 'veyra',
    \ 'cmd': {server_info->['veyra', 'lsp']},
    \ 'allowlist': ['veyra'],
    \ })
endif
```

## Emacs (Eglot, built in since Emacs 29)

```elisp
(define-derived-mode veyra-mode prog-mode "Veyra")
(add-to-list 'auto-mode-alist '("\\.vey\\'" . veyra-mode))
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs '(veyra-mode "veyra" "lsp")))
(add-hook 'veyra-mode-hook #'eglot-ensure)
```

## Helix

In `languages.toml`:

```toml
[language-server.veyra]
command = "veyra"
args = ["lsp"]

[[language]]
name = "veyra"
scope = "source.veyra"
file-types = ["vey"]
roots = ["veyra.toml"]
comment-token = "//"
language-servers = ["veyra"]
```

## Sublime Text (with the LSP package)

**Preferences > Package Settings > LSP > Settings**:

```json
{
  "clients": {
    "veyra": {
      "enabled": true,
      "command": ["veyra", "lsp"],
      "selector": "source.veyra"
    }
  }
}
```

For colouring, copy `editors/vscode/syntaxes/veyra.tmLanguage.json` into your `Packages/User` folder; Sublime reads
TextMate grammars.

## Zed and Kate

Not yet. Both attach a language server only to a language they already know, which for Zed means an extension and
for Kate a syntax definition; neither exists for Veyra yet.

## Eclipse

Install **LSP4E** and **TM4E** (both from the Eclipse Marketplace). Add `editors/vscode/syntaxes/veyra.tmLanguage.json`
under **Preferences > TextMate > Grammar**, then a **Program** launch for `veyra lsp` under **Preferences > Language
Servers**, linked to the `.vey` content type.

## Visual Studio

Visual Studio has no general way to add a language server without writing an extension. Use VS Code for `.vey`
files beside your Visual Studio solution; Veyra's generated C++ builds with the compilers it supports (g++ and clang).
