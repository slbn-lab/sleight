#!/usr/bin/env bash
# Use a private server with only virtual sinks. Never borrow the desktop bus.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r src/sleight "$work/"
bash tools/build-filter.sh "$work/sleight/filter.so"
export HOME="$work" XDG_RUNTIME_DIR="$work" PIPEWIRE_RUNTIME_DIR="$work" PYTHONPATH="$work"
export XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data" XDG_STATE_HOME="$work/state"
export PULSE_SERVER="unix:$work/pulse/native" PIPEWIRE_REMOTE=pipewire-0
dbus-run-session -- bash -eu -c '
    pipewire >&2 & pw=$!
    wireplumber -p policy >&2 & wp=$!
    pipewire-pulse >&2 & pp=$!
    trap "kill $pp $wp $pw 2>/dev/null || true" EXIT
    for i in {1..50}; do pactl info >/dev/null 2>&1 && break; sleep .1; done
    for name in leftdesk rightdesk; do
        pactl load-module module-null-sink sink_name=$name format=float32le rate=44100 channels=2 >/dev/null
    done
    timeout 80 python -B tools/check_pipewire.py
'
