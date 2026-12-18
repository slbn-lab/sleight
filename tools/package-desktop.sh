#!/usr/bin/env bash
# Assembly runs this recipe in a clean checkout. Workers inherit the bundled interpreter.
set -euo pipefail
mkdir -p dist
# Keep the bundled runtime and both smoke-test extractions together on
# disk. A small or crowded /tmp cannot hold several copies of Qt.
cache=${XDG_CACHE_HOME:-"$HOME/.cache"}/sleight
mkdir -p "$cache"
work=$(mktemp -d "$cache/build.XXXXXXXX")
export TMPDIR="$work"
trap 'rm -rf "$work"' EXIT
app="$work/AppDir"
mkdir -p "$app"
uv python install 3.12.14
python=$(uv python find --managed-python 3.12.14)
cp -a "$(dirname "$(dirname "$(readlink -f "$python")")")" "$app/runtime"
uv export --locked --no-dev --no-emit-project --format requirements-txt > "$work/requirements.txt"
uv pip install --break-system-packages --python "$app/runtime/bin/python3" --require-hashes -r "$work/requirements.txt"
lib=$("$app/runtime/bin/python3" -c 'import sysconfig;print(sysconfig.get_path("purelib"))')
# Include the package metadata and revision used by copy report.
uv pip install --break-system-packages --python "$app/runtime/bin/python3" --no-deps .
# Assembly builds a git archive, which has no .git directory. Verify the
# installed files before stamping them with the revision from the line.
# Historical sources stay in the repository for comparison only.
test ! -e "$lib/sleight/qml"
diff -qr --exclude=__pycache__ --exclude=qml src/sleight "$lib/sleight"
bash tools/build-filter.sh "$lib/sleight/filter.so"
revision=${ASSEMBLY_COMMIT:-${SLEIGHT_REVISION:-$(git rev-parse HEAD)}}
if [[ -n $revision ]]; then
    printf '%s\n' "$revision" > "$lib/sleight/BUILD"
fi
cat > "$app/AppRun" <<'RUN'
#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1
exec "$root/runtime/bin/python3" -m sleight.app "$@"
RUN
chmod +x "$app/AppRun"
cat > "$app/sleight.desktop" <<'ENTRY'
[Desktop Entry]
Type=Application
Name=sleight
Exec=AppRun
Icon=sleight
Categories=AudioVideo;Audio;
ENTRY
cp src/sleight/listener-moon.png "$app/sleight.png"
tool="$work/appimagetool"
curl -fsSL --retry 2 https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage -o "$tool"
echo "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0  $tool" | sha256sum -c -
chmod +x "$tool"
head -c "$("$tool" --appimage-offset)" "$tool" > "$work/runtime"
ARCH=x86_64 "$tool" --appimage-extract-and-run --runtime-file "$work/runtime" --comp zstd --mksquashfs-opt -processors --mksquashfs-opt 2 "$app" dist/sleight.AppImage
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software dist/sleight.AppImage --appimage-extract-and-run --smoke

# Exercise the packaged widget window, example passage and map controls,
# not just the ordinary window. The hook prints its receipt after all
# interactions pass. A Qt callback failure alone may still exit with 0.
HOME="$work" XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data" \
    QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
    ASSEMBLY_MODE=trial ASSEMBLY_NATIVE_MARKS=qt ASSEMBLY_MARKS_REVISION="$revision" \
    ASSEMBLY_QT_MARKS_HOOK="$PWD/tests/test_trial.py" \
    dist/sleight.AppImage --appimage-extract-and-run | grep -Fx widget-trial-verified
