#!/usr/bin/env bash
set -eu
read -r ASSEMBLY_MODE < dist/mode
case "$ASSEMBLY_MODE" in trial|accepted) ;; *) exit 1 ;; esac
export ASSEMBLY_MODE
# Keep trial and accepted runtime extractions off the shared RAM disk.
export TMPDIR=${XDG_CACHE_HOME:-"$HOME/.cache"}/sleight/"$ASSEMBLY_MODE"
mkdir -p -m 700 "$TMPDIR"
exec ./dist/sleight.AppImage --appimage-extract-and-run
