#!/usr/bin/env bash
# PipeWire stays a host service. No compiler or headers needed at launch.
set -euo pipefail
cc -std=gnu11 -O2 -Wall -Werror -fPIC -shared -Wl,-z,defs native/pipewire.c \
    $(pkg-config --cflags --libs libpipewire-0.3) -o "$1"
