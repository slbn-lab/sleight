#!/usr/bin/env bash
# The hosted workflow's Linux uv, from its release, checked against the hash
# in tools/uv-release.txt before it runs. Installs into ~/.local/bin.
set -euo pipefail
pins=tools/uv-release.txt
version=$(sed -n 's/^version \([0-9.]*\)$/\1/p' "$pins")
file=uv-x86_64-unknown-linux-gnu.tar.gz
expected=$(awk -v name="$file" '$2 == name {print $1}' "$pins")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL "https://github.com/astral-sh/uv/releases/download/$version/$file" -o "$work/$file"
echo "$expected  $work/$file" | sha256sum -c -
tar -xzf "$work/$file" -C "$work"
mkdir -p "$HOME/.local/bin"
install -m 755 "$work/uv-x86_64-unknown-linux-gnu/uv" "$work/uv-x86_64-unknown-linux-gnu/uvx" "$HOME/.local/bin/"
