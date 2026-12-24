# Da Ponte in your editor

Da Ponte comes with a language server, `daponte lsp`, that speaks the standard Language Server Protocol over its input and
output. Any editor that can start a language server gets:

- errors and warnings as you type (units, fits, loads, everything `daponte check` reports);
- hover: a value's units, tolerance and where it came from;
- go to definition and find references;
- completion (after a `.` too);
- code lenses: each constant's worked-out value above it.

Install Da Ponte first (dapontelang.com, or `install.ps1` / `install.sh` in this repository), and check that
`daponte --version` works in a new terminal. Every setup below starts `daponte lsp` for files ending in `.dp`; a
project's root is the folder holding its `daponte.toml`.

| Editor | How | Checked here |
|---|---|---|
| VS Code, Cursor, VSCodium | the Da Ponte extension (Marketplace: `georgeconlan.daponte`) | yes |
| Android Studio, IntelliJ IDEA, CLion, PyCharm, GoLand, Rider, WebStorm | the Da Ponte plugin (below) | yes: tests in the IDE without a window, and JetBrains' Plugin Verifier against Android Studio 2026.2 and IntelliJ IDEA 2025.3 |
| Neovim | the settings below | yes: Neovim 0.13 starts the server for a `.dp` file and shows its errors |
| Helix | the settings below | partly: Helix 25.07 loads them and finds the server (`hx --health daponte`) |
| Vim, Emacs, Sublime Text, Eclipse | the settings below | no: written from each editor's own language-server instructions |

## VS Code

Install **Da Ponte** from the Extensions view (search `@id:georgeconlan.daponte`). It carries its own copy of Da Ponte for
Windows, macOS (Apple silicon) and Linux, so nothing else is needed.

## Android Studio and the other JetBrains IDEs

The plugin needs **LSP4IJ**, Red Hat's free language-server plugin, which the IDE offers to install with it.

1. Download `daponte-jetbrains-VERSION.zip` from the latest release on GitHub (don't unzip it).
2. **Settings > Plugins >** the gear icon **> Install Plugin from Disk...** and choose the zip. Restart the IDE.
3. Open a `.dp` file. If Da Ponte isn't on your PATH or where the installer puts it, set its path in
   **Settings > Languages & Frameworks > Da Ponte**.

Works in IDE versions 2025.3 and later. To build the plugin yourself: `gradle buildPlugin` in `editors/jetbrains`
(Gradle 9 and a JDK 21).

FTC teams: `daponte build` on your robot's `.dp` file writes `DaPonteTeleOp.java`; copy it into
`TeamCode/src/main/java/org/firstinspires/ftc/teamcode/` in your FtcRobotController project and build as usual.

## Neovim (0.11 and later)

In `init.lua`:

```lua
vim.filetype.add({ extension = { dp = "daponte" } })
vim.lsp.config("daponte", {
  cmd = { "daponte", "lsp" },
  filetypes = { "daponte" },
  root_markers = { "daponte.toml", ".git" },
})
vim.lsp.enable("daponte")
```

## Vim (with vim-lsp)

```vim
autocmd BufNewFile,BufRead *.dp setfiletype daponte
if executable('daponte')
  autocmd User lsp_setup call lsp#register_server({
    \ 'name': 'daponte',
    \ 'cmd': {server_info->['daponte', 'lsp']},
    \ 'allowlist': ['daponte'],
    \ })
endif
```

## Emacs (Eglot, built in since Emacs 29)

```elisp
(define-derived-mode daponte-mode prog-mode "Da Ponte")
(add-to-list 'auto-mode-alist '("\\.dp\\'" . daponte-mode))
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs '(daponte-mode "daponte" "lsp")))
(add-hook 'daponte-mode-hook #'eglot-ensure)
```

## Helix

In `languages.toml`:

```toml
[language-server.daponte]
command = "daponte"
args = ["lsp"]

[[language]]
name = "daponte"
scope = "source.daponte"
file-types = ["dp"]
roots = ["daponte.toml"]
comment-token = "//"
language-servers = ["daponte"]
```

## Sublime Text (with the LSP package)

**Preferences > Package Settings > LSP > Settings**:

```json
{
  "clients": {
    "daponte": {
      "enabled": true,
      "command": ["daponte", "lsp"],
      "selector": "source.daponte"
    }
  }
}
```

For colouring, copy `editors/vscode/syntaxes/daponte.tmLanguage.json` into your `Packages/User` folder; Sublime reads
TextMate grammars.

## Zed and Kate

Not yet. Both attach a language server only to a language they already know, which for Zed means an extension and
for Kate a syntax definition; neither exists for Da Ponte yet.

## Eclipse

Install **LSP4E** and **TM4E** (both from the Eclipse Marketplace). Add `editors/vscode/syntaxes/daponte.tmLanguage.json`
under **Preferences > TextMate > Grammar**, then a **Program** launch for `daponte lsp` under **Preferences > Language
Servers**, linked to the `.dp` content type.

## Visual Studio

Visual Studio has no general way to add a language server without writing an extension. Use VS Code for `.dp`
files beside your Visual Studio solution; Da Ponte's generated C++ builds with the compilers it supports (g++ and clang).
