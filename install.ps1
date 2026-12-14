# Installs Veyra on Windows: the latest release, into %LOCALAPPDATA%\Programs\veyra, on your PATH.
#   irm https://raw.githubusercontent.com/George-Conlan/Veyra/master/install.ps1 | iex
$ErrorActionPreference = "Stop"
$release = Invoke-RestMethod "https://api.github.com/repos/George-Conlan/Veyra/releases/latest"
$asset = $release.assets | Where-Object { $_.name -like "veyra-*-windows-x64.zip" } | Select-Object -First 1
if (-not $asset) { throw "the latest release ($($release.tag_name)) has no Windows download" }
$dest = Join-Path $env:LOCALAPPDATA "Programs"
$zip = Join-Path $env:TEMP $asset.name
Write-Host "Downloading $($asset.name)..."
Invoke-WebRequest $asset.browser_download_url -OutFile $zip
if (Test-Path (Join-Path $dest "veyra")) { Remove-Item -Recurse -Force (Join-Path $dest "veyra") }
New-Item -ItemType Directory -Force $dest | Out-Null
Expand-Archive $zip -DestinationPath $dest
Remove-Item $zip
$bin = Join-Path $dest "veyra"
$path = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($path -split ";") -contains $bin)) {
    [Environment]::SetEnvironmentVariable("Path", ($path.TrimEnd(";") + ";" + $bin), "User")
    Write-Host "Added $bin to your PATH (open a new terminal to use it)."
}
& (Join-Path $bin "veyra.exe") --version
Write-Host "CAD needs Gmsh once: veyra setup gmsh. Building programs needs g++ (MinGW-w64)."
