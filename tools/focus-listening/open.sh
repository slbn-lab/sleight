#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
session="${XDG_DATA_HOME:-$HOME/.local/share}/sleight-study/listening-focus-v1"
url=http://127.0.0.1:18746
test -r "$session/manifest.json"
ready() {
  curl -fsS --max-time 2 "$url/" | cmp -s - index.html &&
    curl -fsS --max-time 2 "$url/trial" | runtime/bin/python3 -c 'import json,sys; t=json.load(sys.stdin); sys.exit(not ("index" in t or t.get("done")))'
}
if ! ready; then
  systemd-run --user --collect --unit=sleight-focus-trial --setenv=PATH="$PATH" \
    "$PWD/runtime/bin/python3" "$PWD/serve.py" "$session" --agent ee341ac5-cb0f-4662-8f7c-dd862d53fcea
  for attempt in {1..30}; do
    if ready; then break; fi
    sleep 0.2
  done
fi
ready
exec xdg-open "$url/"
