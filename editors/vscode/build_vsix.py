"""Package the extension as a .vsix without needing npm or vsce.

    python editors/vscode/build_vsix.py
    code --install-extension editors/vscode/veyra-<version>.vsix --force

The Veyra compiler (src/veyra) is bundled under extension/server/, so the extension checks .vey
files in any folder without a separate `pip install`.
"""

import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
FILES = ["package.json", "extension.js", "language-configuration.json", "syntaxes/veyra.tmLanguage.json",
         "README.md", "icons/veyra-light.svg", "icons/veyra-dark.svg"]

pkg = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
out = HERE / f"{pkg['name']}-{pkg['version']}.vsix"

manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{pkg['name']}" Version="{pkg['version']}" Publisher="{pkg['publisher']}" />
    <DisplayName>{escape(pkg['displayName'])}</DisplayName>
    <Description xml:space="preserve">{escape(pkg['description'])}</Description>
    <Categories>{escape(','.join(pkg['categories']))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{escape(pkg['engines']['vscode'])}" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""

content_types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".svg" ContentType="image/svg+xml" />
  <Default Extension=".py" ContentType="text/x-python" />
  <Default Extension=".txt" ContentType="text/plain" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
  <Default Extension=".vey" ContentType="text/plain" />
  <Default Extension=".hpp" ContentType="text/plain" />
  <Default Extension=".h" ContentType="text/plain" />
  <Default Extension=".cpp" ContentType="text/plain" />
  <Default Extension=".in" ContentType="text/plain" />
  <Default Extension=".cs" ContentType="text/plain" />
  <Default Extension=".lib" ContentType="application/octet-stream" />
</Types>
"""

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", content_types)
    z.writestr("extension.vsixmanifest", manifest)
    for f in FILES:
        z.write(HERE / f, f"extension/{f}")
    z.write(HERE.parents[1] / "LICENSE", "extension/LICENSE.txt")
    src = HERE.parents[1] / "src" / "veyra"
    for f in sorted(src.rglob("*")):  # the compiler with its standard library in Veyra and its C++ runtime
        if f.is_file() and "__pycache__" not in f.parts:
            z.write(f, "extension/server/veyra/" + f.relative_to(src).as_posix())
print(out)
