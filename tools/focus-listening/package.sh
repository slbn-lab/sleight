#!/usr/bin/env bash
set -eu
target=dist/focus-session
mkdir -p "$target"
uv python install 3.12.14
runtime=$(uv python find --managed-python 3.12.14)
cp -a "$(dirname "$(dirname "$(readlink -f "$runtime")")")" "$target/runtime"
cp tools/focus-listening/{open.sh,serve.py,session.py,index.html} "$target/"
