#!/usr/bin/env bash
# Download a pinned Node.js into .tools/node if not present (no system node required).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
NODE_DIR="${1:-$HERE/.tools/node}"
V="${NODE_VERSION:-v20.18.0}"
if [ -x "$NODE_DIR/bin/node" ]; then
  echo "node: $( "$NODE_DIR/bin/node" --version ) (cached at $NODE_DIR)"
  exit 0
fi
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64) LARCH=x64 ;;
  aarch64|arm64) LARCH=arm64 ;;
  *) echo "unsupported arch: $ARCH" >&2; exit 1 ;;
esac
mkdir -p "$NODE_DIR"
TARBALL="node-$V-linux-$LARCH.tar.xz"
echo "downloading https://nodejs.org/dist/$V/$TARBALL"
curl -fsSL -o "/tmp/$TARBALL" "https://nodejs.org/dist/$V/$TARBALL"
tar -xJf "/tmp/$TARBALL" -C "$NODE_DIR" --strip-components=1
rm -f "/tmp/$TARBALL"
"$NODE_DIR/bin/node" --version