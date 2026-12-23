# Installs Da Ponte on Windows: the latest release, into %LOCALAPPDATA%\Programs\daponte, on your PATH.
#   irm https://raw.githubusercontent.com/George-Conlan/DaPonte/master/install.ps1 | iex
$ErrorActionPreference = "Stop"
$release = Invoke-RestMethod "https://api.github.com/repos/George-Conlan/DaPonte/releases/latest"
$asset = $release.assets | Where-Object { $_.name -like "daponte-*-windows-x64.zip" } | Select-Object -First 1
if (-not $asset) { throw "the latest release ($($release.tag_name)) has no Windows download" }
$dest = Join-Path $env:LOCALAPPDATA "Programs"
$zip = Join-Path $env:TEMP $asset.name
Write-Host "Downloading $($asset.name)..."
Invoke-WebRequest $asset.browser_download_url -OutFile $zip
if (Test-Path (Join-Path $dest "daponte")) { Remove-Item -Recurse -Force (Join-Path $dest "daponte") }
New-Item -ItemType Directory -Force $dest | Out-Null
Expand-Archive $zip -DestinationPath $dest
Remove-Item $zip
$bin = Join-Path $dest "daponte"
$path = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($path -split ";") -contains $bin)) {
    [Environment]::SetEnvironmentVariable("Path", ($path.TrimEnd(";") + ";" + $bin), "User")
    Write-Host "Added $bin to your PATH (open a new terminal to use it)."
}
& (Join-Path $bin "daponte.exe") --version
Write-Host "CAD needs Gmsh once: daponte setup gmsh. Building programs needs g++ (MinGW-w64)."
