"""Package the extension as a .vsix without needing npm or vsce.

    python editors/vscode/build_vsix.py [--dist FOLDER --target PLATFORM]
    code --install-extension editors/vscode/daponte-<version>.vsix --force

With --dist, Da Ponte itself (the folder tools/make_dist.py lays out) is bundled under extension/server/, so the
extension checks .dp files with nothing else installed; the package is then for one platform (win32-x64,
linux-x64, darwin-arm64, ...). Without it, the extension runs the daponte on the PATH.
"""

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
FILES = ["package.json", "extension.js", "editview.js", "dragedit.js", "dragpage.js", "sketchview.js", "sketchedit.js", "sketchpage.js", "importcad.js", "language-configuration.json", "syntaxes/daponte.tmLanguage.json",
         "README.md", "icons/daponte-light.svg", "icons/daponte-dark.svg", "icon.png"]

pkg = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
args = sys.argv[1:]
dist = Path(args[args.index("--dist") + 1]) if "--dist" in args else None
target = args[args.index("--target") + 1] if "--target" in args else ""
out = HERE / f"{pkg['name']}-{pkg['version']}{'-' + target if target else ''}.vsix"

manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{pkg['name']}" Version="{pkg['version']}" Publisher="{pkg['publisher']}"{f' TargetPlatform="{target}"' if target else ''} />
    <DisplayName>{escape(pkg['displayName'])}</DisplayName>
    <Description xml:space="preserve">{escape(pkg['description'])}</Description>
    <Tags>{escape(','.join(pkg.get('keywords', []) + ['dp']))}</Tags>
    <Categories>{escape(','.join(pkg['categories']))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{escape(pkg['engines']['vscode'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Source" Value="{escape(pkg['repository']['url'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.GitHub" Value="{escape(pkg['repository']['url'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Learn" Value="{escape(pkg['homepage'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Support" Value="{escape(pkg['bugs']['url'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Branding.Color" Value="{escape(pkg['galleryBanner']['color'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Branding.Theme" Value="{escape(pkg['galleryBanner']['theme'])}" />
      <Property Id="Microsoft.VisualStudio.Services.GitHubFlavoredMarkdown" Value="true" />
      <Property Id="Microsoft.VisualStudio.Services.Content.Pricing" Value="Free" />
    </Properties>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/{pkg['icon']}</Icon>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/{pkg['icon']}" Addressable="true" />
  </Assets>
</PackageManifest>
"""

content_types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".svg" ContentType="image/svg+xml" />
  <Default Extension=".png" ContentType="image/png" />
  <Default Extension=".py" ContentType="text/x-python" />
  <Default Extension=".txt" ContentType="text/plain" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
  <Default Extension=".dp" ContentType="text/plain" />
  <Default Extension=".hpp" ContentType="text/plain" />
  <Default Extension=".h" ContentType="text/plain" />
  <Default Extension=".cpp" ContentType="text/plain" />
  <Default Extension=".in" ContentType="text/plain" />
  <Default Extension=".cs" ContentType="text/plain" />
  <Default Extension=".lib" ContentType="application/octet-stream" />
  <Default Extension=".exe" ContentType="application/octet-stream" />
  <Default Extension=".dll" ContentType="application/octet-stream" />
  <Default Extension=".so" ContentType="application/octet-stream" />
  <Default Extension=".dylib" ContentType="application/octet-stream" />
</Types>
"""

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", content_types)
    z.writestr("extension.vsixmanifest", manifest)
    for f in FILES:
        z.write(HERE / f, f"extension/{f}")
    z.write(HERE.parents[1] / "LICENSE", "extension/LICENSE.txt")
    if dist is not None:  # Da Ponte itself: the compiler, its standard library and runtime, and the workers
        for f in sorted(dist.rglob("*")):
            if f.is_file():
                info = zipfile.ZipInfo.from_file(f, "extension/server/" + f.relative_to(dist).as_posix())
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
print(out)
