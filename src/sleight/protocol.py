"""The line protocol between the app and its workers, read defensively.

The app writes one JSON object per line to a worker's stdin; a worker writes
one event per line to stdout. Both sides are sleight's own, but a line that
cannot be read (cut short, not JSON, the wrong shape, absurdly long) is
skipped rather than ending the session. Nothing here imports audio code.
"""

import json
import math
import re
from pathlib import Path

# A control snapshot is a few hundred bytes; a report a few kilobytes.
LINE_LIMIT = 1 << 20


def lines(stream, limit=LINE_LIMIT):
    """Each complete line of ``stream`` as text, skipping any longer than ``limit``.

    Memory stays within ``limit`` whatever arrives. Bytes that are not UTF-8
    are replaced, so a damaged line is skipped by its reader, not here.
    """
    while True:
        line = stream.readline(limit + 1)
        if not line:
            return
        end = b"\n" if isinstance(line, bytes) else "\n"
        if len(line) > limit and not line.endswith(end):
            # Too long: drop the rest of it as it arrives.
            while line and not line.endswith(end):
                line = stream.readline(limit + 1)
            continue
        yield line.decode("utf-8", errors="replace") if isinstance(line, bytes) else line


def object_from(text):
    """The JSON object in ``text``, or None for anything else."""
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # An integer too large for a float.
        return False


def command_from(value):
    """A control snapshot the live chain can take, or None.

    Only the keys the app sends are kept, each in the shape it sends.
    """
    if not isinstance(value, dict):
        return None
    if "record" in value:
        if value == {"record": ""}:
            return value
        name, folder = value["record"], value.get("folder")
        if (len(value) == 2 and isinstance(name, str) and
                re.fullmatch(r"sleight-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", name) and
                isinstance(folder, str) and "\0" not in folder and Path(folder).is_absolute()):
            return value
        return None
    shapes = {
        "bypass": lambda v: isinstance(v, bool),
        "match": lambda v: isinstance(v, bool),
        "mono": lambda v: isinstance(v, bool),
        "scene": lambda v: isinstance(v, list) and (3 <= len(v) <= 38) and all(number(item) for item in v),
        "target": lambda v: isinstance(v, str) and 0 < len(v) < 512,
    }
    command = {key: item for key, item in value.items() if key in shapes}
    return command if command and all(shapes[key](item) for key, item in command.items()) else None


def controls(stream):
    """Each control snapshot the app sends, in a shape the live chain takes."""
    for line in lines(stream):
        command = command_from(object_from(line))
        if command is not None:
            yield command


PROBLEM_KEYS = ("code", "heading", "state", "cause", "action")
# Kinds that carry a value; without one the line cannot be read.
CARRIED = ("wave", "report", "timing")


def event(line):
    """One line from a live worker as ``(kind, value)``, or None when it cannot be read.

    Kinds: ``heartbeat``, ``ready``, ``attached``, ``waiting`` and other bare
    words (value None); ``wave`` (finite floats);
    ``report`` (an object whose ``problem`` is None or a complete problem);
    ``timing`` (edits, slow, phase, underruns).
    """
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    line = line.strip()
    if len(line) > LINE_LIMIT:
        return None
    kind, _, rest = line.partition(" ")
    if not rest:
        return (kind, None) if kind.isascii() and kind.isalpha() and kind not in CARRIED else None
    if kind == "wave":
        try:
            values = [float(value) for value in rest.split()]
        except ValueError:
            return None
        return ("wave", values) if all(abs(value) < 1e6 for value in values) else None
    if kind == "report":
        value = object_from(rest)
        if value is None:
            return None
        problem = value.get("problem")
        if problem is not None and not (isinstance(problem, dict) and all(
                isinstance(problem.get(key), str) for key in PROBLEM_KEYS)):
            return None
        return kind, value
    if kind == "timing":
        parts = rest.split()
        if len(parts) != 4:
            return None
        edits, slow, phase, underruns = parts
        try:
            return "timing", (int(edits), int(slow), phase, int(underruns))
        except ValueError:
            return None
    return None
