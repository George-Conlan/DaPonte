#!/bin/sh
# Installs Da Ponte on macOS or Linux: the latest release, into ~/.local/share/daponte, linked from ~/.local/bin.
#   curl -fsSL https://raw.githubusercontent.com/George-Conlan/DaPonte/master/install.sh | sh
set -eu
case "$(uname -s)" in
  Darwin) os=macos ;;
  Linux) os=linux ;;
  *) echo "Da Ponte's installer knows macOS and Linux; on Windows use install.ps1" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  arm64|aarch64) arch=arm64 ;;
  *) arch=x64 ;;
esac
url=$(curl -fsSL https://api.github.com/repos/George-Conlan/DaPonte/releases/latest \
  | grep -o "https://[^\"]*daponte-[^\"]*-$os-$arch.zip" | head -n 1)
if [ -z "$url" ]; then echo "the latest release has no download for $os-$arch" >&2; exit 1; fi
share="$HOME/.local/share"
bin="$HOME/.local/bin"
mkdir -p "$share" "$bin"
tmp=$(mktemp -d)
echo "Downloading $(basename "$url")..."
curl -fsSL "$url" -o "$tmp/daponte.zip"
rm -rf "$share/daponte"
unzip -q "$tmp/daponte.zip" -d "$share"
rm -rf "$tmp"
chmod +x "$share/daponte/daponte" "$share/daponte/workers/"* 2>/dev/null || true
ln -sf "$share/daponte/daponte" "$bin/daponte"
"$bin/daponte" --version
case ":$PATH:" in
  *":$bin:"*) ;;
  *) echo "Add $bin to your PATH, e.g. echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.profile" ;;
esac
echo "CAD needs Gmsh once: daponte setup gmsh. Building programs needs g++ or clang."
