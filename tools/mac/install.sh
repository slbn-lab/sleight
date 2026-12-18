#!/usr/bin/env bash
# Install sleight on a Mac for someone who has never set up audio routing.
#
#   bash tools/mac/install.sh SOURCE_FOLDER [ARCHIVE]
#
# SOURCE_FOLDER is an unpacked copy of this repository. ARCHIVE, when given,
# is the file it came from; a short hash of it identifies the build in the
# live report. The install line in README.md has already compared ARCHIVE
# with its published SHA-256 and removes both when this ends. Safe to run
# again: each run builds a new copy beside the old one and points the
# launchers at it only once it works.
#
# Nothing here needs an Apple developer account, a driver or sudo. uv brings
# its own Python, so the Mac's Python is never used. A missing uv comes from
# its GitHub release, checked against tools/uv-release.txt before it runs.
# It leaves
#   ~/Library/Application Support/sleight/uninstall.sh
# which removes everything this installed. No Mac has run this yet.
#
# For the installer's own rehearsals and tests only:
#   SLEIGHT_INSTALL_REHEARSAL=1  skips the warning before installing
set -euo pipefail

PYTHON=3.12.14
source=${1:?source folder}
archive=${2:-}
home="$HOME/Library/Application Support/sleight"
copies="$home/copies"
manifest="$home/installed-by-sleight"
dest="$copies/$(date +%Y%m%d-%H%M%S)-$$"
launchers=("$HOME/Applications/sleight.command" "$HOME/Desktop/sleight.command")
pins="$source/tools/uv-release.txt"
# A private folder for uv's download, and the copy being built; both go
# when this ends, whatever the outcome. The copy stays once it works.
work=""
building=""
finish() {
    [[ -z $work ]] || rm -rf "$work"
    [[ -z $building ]] || rm -rf "$building"
}
trap finish EXIT

refuse() {
    # heading, what was left, cause, code
    printf '\n%s\n\n%s\n%b\n\n%s\n' "$1" "$2" "$3" "$4" >&2
    exit 1
}

[[ $(uname -s) == Darwin ]] || refuse "Things left as they were" "I installed nothing." \
    "This installer is for macOS. On Linux run uv run sleight from the source folder." "sleight-install-not-mac"
[[ -f $source/pyproject.toml && -f $source/src/sleight/app.py ]] || refuse "Things I could not find" \
    "I installed nothing." "$source does not hold sleight's source." "sleight-install-source"

# Who to write to, defined once as CONTACT in src/sleight/__init__.py.
contact=$(sed -n 's/^CONTACT = "\(.*\)"$/\1/p' "$source/src/sleight/__init__.py" | head -n 1)
[[ -n $contact ]] || refuse "Things I could not find" "I installed nothing." \
    "$source does not say who to write to (CONTACT in src/sleight/__init__.py)." "sleight-install-source"
UV_VERSION=$(sed -n 's/^version \([0-9.]*\)$/\1/p' "$pins" 2>/dev/null | head -n 1 || true)
[[ -n $UV_VERSION ]] || refuse "Things I could not find" "I installed nothing." \
    "$source does not say which uv to bring (tools/uv-release.txt)." "sleight-install-source"

warning=$(cat <<WARN
Things not yet tried on a Mac

I have installed nothing yet.

sleight's live sound has never been run on a Mac. It was written from Apple's documentation.

Once live hears sound, it silences every other app and plays their sound itself. If the Mac goes quiet and stays quiet, quit sleight or close its Terminal window. The sound returns when sleight stops.

The first time you choose live, macOS asks whether Terminal may record system audio. Until you allow it, live hears only silence and stops after eight seconds, or ten if macOS sends nothing at all.

A gap, an echo or dropouts are possible. Nobody has measured them. Keep your volume low the first time.

A screen recorder running alongside gets sleight's sound, or nothing.

When something goes wrong, press copy report in sleight's setup or on its message and send the text to $contact.

To remove everything later:
bash ~/Library/Application\ Support/sleight/uninstall.sh

sleight-install-untested-mac
WARN
)

stopped() {
    printf 'I installed nothing.\n'
    exit 0
}

# Before anything is downloaded or written. A pop-up when the Mac can show
# one, otherwise the same text here and a typed yes.
if [[ ${SLEIGHT_INSTALL_REHEARSAL:-} != 1 ]]; then
    if answer=$(osascript - "$warning" 2>&1 <<'ASK'
on run argv
    display dialog (item 1 of argv) with title "sleight" buttons {"stop", "install"} default button "install" cancel button "stop" with icon caution
    return button returned of result
end run
ASK
    ); then
        [[ $answer == install ]] || stopped
    elif [[ $answer == *"(-128)"* ]]; then
        # The stop button: AppleScript reports it as "User canceled (-128)".
        stopped
    else
        printf '\n%s\n\nType yes to install: ' "$warning"
        read -r typed || typed=""
        [[ $typed == yes ]] || stopped
    fi
fi

uv=$(command -v uv || true)
if [[ -z $uv && -x $HOME/.local/bin/uv ]]; then
    uv=$HOME/.local/bin/uv
fi
uv_ours=no
if [[ -z $uv ]]; then
    # uv's own release archive for this Mac, compared with its pinned SHA-256
    # before anything in it runs, then put where Astral's installer puts it.
    # Shell profiles are left alone.
    case $(uname -m) in
        arm64 | aarch64) target=aarch64-apple-darwin ;;
        *) target=x86_64-apple-darwin ;;
    esac
    file="uv-$target.tar.gz"
    expected=$(awk -v name="$file" '$2 == name && $1 ~ /^[0-9a-f]+$/ && length($1) == 64 {print $1}' "$pins" | head -n 1)
    work=$(mktemp -d "${TMPDIR:-/tmp}/sleight-install.XXXXXXXX")
    curl -fsSL "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$file" -o "$work/$file" ||
        refuse "Things that did not answer" "I installed nothing." \
            "uv $UV_VERSION did not download from github.com.\nCheck the connection and paste the install line again." \
            "sleight-install-uv-download"
    actual=$(shasum -a 256 "$work/$file" | cut -d ' ' -f 1)
    [[ -n $expected && $actual == "$expected" ]] || refuse "Things left as they were" "I installed nothing." \
        "The uv download from github.com does not match the checksum sleight carries for uv $UV_VERSION.\nPaste the install line again. If this message returns, send it to $contact." \
        "sleight-install-uv-checksum"
    tar -xzf "$work/$file" -C "$work"
    mkdir -p "$HOME/.local/bin"
    for tool in uv uvx; do
        cp "$work/uv-$target/$tool" "$HOME/.local/bin/$tool.new"
        chmod 755 "$HOME/.local/bin/$tool.new"
        mv "$HOME/.local/bin/$tool.new" "$HOME/.local/bin/$tool"
    done
    uv=$HOME/.local/bin/uv
    uv_ours=yes
fi
[[ -x $uv ]] || refuse "Things I could not find" "I installed nothing." \
    "uv did not arrive in ~/.local/bin." "sleight-install-uv"

export UV_PYTHON_PREFERENCE=only-managed
python_ours=no
"$uv" python find --managed-python "$PYTHON" >/dev/null 2>&1 || python_ours=yes

mkdir -p "$copies"
# The first install records what it brought, so the uninstaller removes
# only that. Later installs keep the first answers, and add the Python if
# they brought it.
if [[ ! -f $manifest ]]; then
    printf 'uv=%s\nuv_ours=%s\npython=%s\npython_ours=%s\n' "$uv" "$uv_ours" "$PYTHON" "$python_ours" > "$manifest"
elif [[ $python_ours == yes ]] && ! grep -q '^python_ours=yes$' "$manifest"; then
    { grep -v '^python_ours=' "$manifest"; echo python_ours=yes; } > "$manifest.new"
    mv "$manifest.new" "$manifest"
fi

# Until the new copy works, a failure removes it and the launchers keep the old one.
building=$dest
cp -R "$source" "$dest"
rm -rf "$dest/.venv" "$dest/.git"
if [[ -n $archive && -f $archive ]]; then
    hash=$(shasum -a 256 "$archive" 2>/dev/null | cut -c1-12 || true)
    [[ -z $hash ]] || printf 'archive %s\n' "$hash" > "$dest/src/sleight/BUILD"
fi

"$uv" python install "$PYTHON"
# The checks' tools (ruff, hypothesis, pip-audit) are for the source, not for a friend.
"$uv" sync --locked --no-dev --project "$dest" --python "$PYTHON"

# Check the new copy before it replaces anything: the window has to load,
# and on a Mac that can take live system sound the tap library and its
# native part have to load too.
started=no
for platform in offscreen ""; do
    if env ${platform:+QT_QPA_PLATFORM=$platform} "$uv" run --locked --no-dev --project "$dest" sleight --smoke >/dev/null 2>&1; then
        started=yes
        break
    fi
done
[[ $started == yes ]] || refuse "Things left as they were" "I kept the sleight you had." \
    "The new copy did not open its window.\nRun the installer again. If this message returns, send it to $contact." \
    "sleight-install-broken"
live=$("$uv" run --locked --no-dev --project "$dest" python -c '
import sys
from sleight import mac_tap
if sys.platform != "darwin":
    print("other")
elif mac_tap.mac_version() < mac_tap.MINIMUM:
    print("old")
else:
    try:
        from catap._native_coreaudio import load_native_coreaudio
        load_native_coreaudio()
    except Exception:
        print("library")
    else:
        print("yes" if mac_tap.available() else "library")') || live=broken
version=$(sw_vers -productVersion 2>/dev/null || echo unknown)
case $live in
    yes | old | other) ;;
    library) refuse "Things left as they were" "I kept the sleight you had." \
        "In the new copy the tap library for live system sound did not load on macOS $version.\nRun the installer again. If this message returns, send it to $contact." \
        "sleight-install-library" ;;
    *) refuse "Things left as they were" "I kept the sleight you had." \
        "The new copy did not start.\nRun the installer again. If this message returns, send it to $contact." \
        "sleight-install-broken" ;;
esac

cp "$dest/tools/mac/uninstall.sh" "$home/uninstall.sh.new"
mv "$home/uninstall.sh.new" "$home/uninstall.sh"
for launcher in "${launchers[@]}"; do
    mkdir -p "$(dirname "$launcher")"
    cat > "$launcher.new" <<LAUNCH
#!/bin/bash
# sleight launcher. Opened from Finder this runs in Terminal; closing that
# window quits sleight. macOS asks Terminal, once, whether it may record
# system audio when live starts.
export UV_PYTHON_PREFERENCE=only-managed
exec "$uv" run --locked --no-dev --project "$dest" sleight "\$@"
LAUNCH
    chmod +x "$launcher.new"
    mv "$launcher.new" "$launcher"
done
building=""
for old in "$copies"/*; do
    [[ $old == "$dest" ]] || rm -rf "$old"
done
rm -rf "$home/source"

cat <<DONE

sleight is installed.

To start it, double-click sleight on your Desktop. The same file is in the
Applications folder inside your home folder. It is not in Launchpad.
A Terminal window opens with it. Keep that window open while you use
sleight: closing it quits sleight.
DONE
case $live in
    yes) cat <<LIVE

Live system sound is available on macOS $version. The first time you choose live,
macOS asks whether Terminal may record system audio. Allow it. That lets
anything you start from Terminal record system audio, until you turn it off
in System Settings, Privacy & Security, Screen & System Audio Recording.
Use the Terminal that comes with the Mac.
LIVE
    ;;
    old) printf '\nLive system sound needs macOS 14.2; this Mac runs %s. Files play, and live input in setup takes a capture device.\n' "$version" ;;
    other) printf '\nLive system sound is for macOS only.\n' ;;
esac
cat <<NOTES

Opening a song from Documents, Downloads or the Desktop may make macOS ask
whether Terminal may use that folder.

To remove sleight and everything this installed:
  bash ~/Library/Application\ Support/sleight/uninstall.sh
NOTES
