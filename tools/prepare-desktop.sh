#!/usr/bin/env bash
# Assembly owns the retained AppImage and its lifetime. Use the same launch
# command and working directory from the applications menu as from the card.
set -euo pipefail
name=sleight
menu=${XDG_DATA_HOME:-"$HOME/.local/share"}/applications
case "$ASSEMBLY_MODE" in
    trial) entry="$menu/$name-trial.desktop"; title="$name trial"; comment="Assembly trial · shape a stereo sound field" ;;
    accepted) entry="$menu/$name.desktop"; title=$name; comment="Shape a stereo sound field" ;;
    *) exit 1 ;;
esac
if [[ ${1:-} == remove ]]; then
    [[ $ASSEMBLY_MODE == trial ]] || exit 1
    if [[ -f $entry ]] && grep -Fxq "Path=$PWD" "$entry"; then
        rm -- "$entry"
    fi
    # The trial's own log folder (src/sleight/logbook.py), by its exact path.
    rm -rf -- "${XDG_DATA_HOME:-"$HOME/.local/share"}/$name-trial/$name/logs"
    exit 0
fi

# Trial marks require the environment that assembly supplies on launch.
command="bash tools/launch-desktop.sh"
if [[ $ASSEMBLY_MODE == trial ]]; then
    [[ $ASSEMBLY_CANDIDATE =~ ^[a-zA-Z0-9._-]+$ ]] || exit 1
    assembly=$(command -v assembly || printf '%s' "$HOME/.local/bin/assembly")
    [[ -x $assembly ]] || exit 1
    command="\"$assembly\" launch $ASSEMBLY_CANDIDATE"
fi
chmod +x "dist/$name.AppImage"
printf '%s\n' "$ASSEMBLY_MODE" > dist/mode
mkdir -p "$menu"
temp=$(mktemp "$menu/.$name.XXXXXXXX")
trap 'rm -f -- "$temp"' EXIT
cat > "$temp" <<ENTRY
[Desktop Entry]
Type=Application
Name=$title
Comment=$comment
Path=$PWD
Exec=$command
Icon=$PWD/src/sleight/listener-moon.png
Terminal=false
Categories=AudioVideo;Audio;
ENTRY
chmod 644 "$temp"
mv -fT -- "$temp" "$entry"
