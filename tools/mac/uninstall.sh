#!/usr/bin/env bash
# Remove sleight and what its installer brought to this Mac.
#
#   bash ~/Library/Application\ Support/sleight/uninstall.sh
#
# uv and its Python stay if they were here before sleight. Permissions you
# gave Terminal stay with Terminal; the last lines say where to withdraw them.
# No Mac has run this yet.
set -euo pipefail

home="$HOME/Library/Application Support/sleight"
manifest="$home/installed-by-sleight"
launchers=("$HOME/Applications/sleight.command" "$HOME/Desktop/sleight.command")

refuse() {
    printf '\n%s\n\n%s\n%b\n\n%s\n' "$1" "$2" "$3" "$4" >&2
    exit 1
}

value() {
    # A missing or unreadable manifest reads as empty: nothing is taken as sleight's.
    sed -n "s/^$1=//p" "$manifest" 2>/dev/null | head -n 1 || true
}

if pgrep -f "$home/copies" >/dev/null 2>&1; then
    refuse "Things left as they were" "I removed nothing." \
        "sleight is still running.\nQuit it, or close its Terminal window, then run this again." \
        "sleight-uninstall-running"
fi

removed=()
for launcher in "${launchers[@]}"; do
    # Only a launcher this installer wrote.
    if [[ -f $launcher ]] && grep -q '^# sleight launcher' "$launcher"; then
        rm -f "$launcher"
        removed+=("$launcher")
    fi
done

uv=$(value uv)
uv_ours=$(value uv_ours)
python_ours=$(value python_ours)
python=$(value python)
# Only what the installer could have written counts. A damaged manifest
# leaves uv and its Python where they are.
[[ $uv_ours == yes && $uv == "$HOME/.local/bin/uv" ]] || uv_ours=no
[[ $python_ours == yes && $python =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || python_ours=no
[[ ${uv##*/} == uv ]] || uv=""
if [[ -n $uv && -x $uv ]]; then
    if [[ $python_ours == yes ]]; then
        UV_PYTHON_PREFERENCE=only-managed "$uv" python uninstall "$python" >/dev/null 2>&1 || true
        removed+=("uv's Python $python")
    fi
    if [[ $uv_ours == yes ]]; then
        "$uv" cache clean >/dev/null 2>&1 || true
        # uv's Python folder goes only if nothing is left in it: Pythons
        # installed by anything else stay.
        pythons=$("$uv" python dir 2>/dev/null || true)
        if [[ $pythons == /?* ]]; then
            rmdir "$pythons" "$(dirname "$pythons")" 2>/dev/null || true
        fi
        rm -f "$HOME/.local/bin/uv" "$HOME/.local/bin/uvx"
        rm -f "$HOME/.config/uv/uv-receipt.json"
        rmdir "$HOME/.config/uv" 2>/dev/null || true
        removed+=("uv and its cache")
    fi
fi

# Settings Qt keeps for sleight and its assembly trial.
for domain in com.sleight.sleight com.sleight-trial.sleight; do
    defaults delete "$domain" >/dev/null 2>&1 || true
    rm -f "$HOME/Library/Preferences/$domain.plist"
done
removed+=("sleight's settings")

# Each worker cleans its own TemporaryDirectory. A name in shared
# TMPDIR cannot establish ownership, even if it looks like a worker file.
# Its log and crash files are in here too (src/sleight/logbook.py).
rm -rf "$home"
removed+=("$home")

printf '\nsleight is removed. Gone:\n'
printf '  %s\n' "${removed[@]}"
if [[ $uv_ours != yes ]]; then
    printf '\nuv was here before sleight, so it stays.\n'
fi
cat <<GRANT

Terminal keeps the permissions you gave it. To withdraw them, open System
Settings, then Privacy & Security:
  Screen & System Audio Recording: turn off Terminal.
  Files and Folders: turn off what Terminal was given, if macOS asked.
GRANT
