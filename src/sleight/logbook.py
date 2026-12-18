"""sleight's own log on this computer, and the part of it a report may carry.

Every process writes its own small rotating file in sleight's per-user data
folder: the app, and each worker started with ``python -m sleight.<module>``.
Records go through a queue to one writing thread, so a log call never waits
on the disk; no audio loop logs per block. ``faulthandler`` writes hard
crashes to a file beside the log.

The log keeps whatever a record says. A report keeps only what this module
can vouch for: plain events written with ``event()`` (fixed words and
number-like values), the level, process and logger of every other record,
and a one-line summary of each exception with its type and the positions in
code it passed through. No message text, path, device, app or song name from
another record reaches a report.
"""

import atexit
import faulthandler
import logging
import logging.handlers
import os
import queue
import re
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

from . import NAME

LIMIT = 256 * 1024
KEEP = 2
CRASH_LIMIT = 64 * 1024
REPORT_LINES = 12

STAMP = "%Y-%m-%d %H:%M:%S"
HEADER = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ([A-Z]+) ([a-z_]+) (=|!) (.*)$")
TOKEN = re.compile(r"^[A-Za-z0-9._+-]{0,64}$")
WORD = re.compile(r"[^A-Za-z0-9_<>.]")
FRAME = re.compile(r'^\s*File "(.*)", line (\d+),? in (.*)$')
START = "--- start "
# Every character some reader takes for a line break, written escaped.
SEPARATORS = re.compile("[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def folder(env=None, platform=None, home=None):
    """sleight's own log folder for this account.

    Windows: beside the live volume journal in %LOCALAPPDATA%\\sleight.
    macOS: the folder the installer keeps in Application Support.
    Linux: Qt's application data folder for sleight's organisation and name.
    A trial (ASSEMBLY_MODE=trial) keeps its own.
    """
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home = Path(home) if home else Path.home()
    trial = env.get("ASSEMBLY_MODE") == "trial"
    name = NAME + ("-trial" if trial else "")
    if platform == "win32":
        base = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / name
    elif platform == "darwin":
        base = home / "Library" / "Application Support" / name
    else:
        base = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / name / NAME
    return base / "logs"


def role_of(module):
    """``sleight.mac_tap`` -> ``mac_tap``; the app is ``app``."""
    return WORD.sub("_", module.rsplit(".", 1)[-1]).lower() or "app"


def where(path):
    """A position in code without the folders above it."""
    path = str(path).replace("\\", "/")
    for marker in ("/site-packages/", "/sleight/", "/lib/python3", "/Lib/"):
        at = path.rfind(marker)
        if at >= 0:
            rest = path[at + 1:] if marker == "/sleight/" else path[at + len(marker):]
            if marker == "/lib/python3":
                rest = rest.split("/", 1)[-1]
            return "/".join(WORD.sub("_", part) for part in rest.split("/"))
    return "<file>"


def summary(error):
    """``ValueError at sleight/app.py:12 in render < ...``: types and code positions only."""
    kind = type(error)
    name = WORD.sub("_", kind.__qualname__)
    module = kind.__module__
    if module not in ("builtins", "__main__"):
        name = WORD.sub("_", module) + "." + name
    frames = traceback.extract_tb(error.__traceback__)[-4:]
    steps = [f"{where(frame.filename)}:{frame.lineno} in {WORD.sub('_', frame.name)}" for frame in reversed(frames)]
    return f"{name} at {' < '.join(steps)}" if steps else name


def escaped(text):
    """``text`` on one line: every line separator written as its escape."""
    return SEPARATORS.sub(lambda found: repr(found.group())[1:-1], text)


class Lines(logging.Formatter):
    """One header line per record; anything after it starts with a tab.

    ``=`` marks a plain event a report may carry whole, ``!`` any other
    record. Exception text follows behind ``\\t| `` and its summary behind
    ``\\t= ``, so no message can pass for either.
    """

    def __init__(self, role):
        super().__init__()
        self.role = role

    def format(self, record):
        when = datetime.fromtimestamp(record.created).strftime(STAMP)
        if getattr(record, "plain", False):
            head = f"{when} {record.levelname} {self.role} = {record.getMessage()}"
        else:
            message = escaped(record.getMessage())
            head = f"{when} {record.levelname} {self.role} ! {WORD.sub('_', record.name)}: {message}"
        lines = [head]
        if record.exc_info and record.exc_info[1] is not None:
            text = "".join(traceback.format_exception(*record.exc_info))
            lines += ["\t| " + escaped(line) for line in text.rstrip("\n").split("\n")]
            lines.append("\t= " + summary(record.exc_info[1]))
        return "\n".join(lines)


def event(message, /, **facts):
    """Log a plain event: fixed words from the caller and short token values.

    A value that is not a number, a bool or a short token of letters, digits
    and ``._+-`` is written as ``?``, so an event never carries a name.
    """
    parts = [WORD.sub("_", word) for word in str(message).split()]
    for key, value in facts.items():
        if isinstance(value, bool):
            value = "yes" if value else "no"
        elif isinstance(value, (int, float)):
            value = f"{value:g}" if isinstance(value, float) else str(value)
        elif not (isinstance(value, str) and TOKEN.match(value)):
            value = "?"
        parts.append(f"{WORD.sub('_', key)}={value or '-'}")
    logging.getLogger(NAME).info(" ".join(parts), extra={"plain": True})


class Handoff(logging.handlers.QueueHandler):
    """Hands the record itself to the writing thread, exception included."""

    def prepare(self, record):
        record.msg, record.args = record.getMessage(), None
        return record


class Setup:
    """What ``start()`` made, so a test or the app can stop it again."""

    def __init__(self, folder, role, listener, handoff, crash):
        self.lock = threading.Lock()
        self.folder = folder
        self.role = role
        self.listener = listener
        self.handoff = handoff
        self.crash = crash

    def drain(self):
        """Write every record queued so far before going on."""
        with self.lock:
            if self.listener is not None:
                self.listener.stop()
                self.listener.start()

    def stop(self):
        with self.lock:
            self.stop_locked()

    def stop_locked(self):
        global ACTIVE
        if self.handoff is not None:
            logging.getLogger().removeHandler(self.handoff)
            loud = getattr(self.handoff, "loud", None)
            if loud is not None:
                logging.getLogger().removeHandler(loud)
            self.handoff = None
        if self.listener is not None:
            self.listener.stop()
            for handler in self.listener.handlers:
                handler.close()
            self.listener = None
        if self.crash is not None:
            if faulthandler.is_enabled():
                faulthandler.disable()
            self.crash.close()
            self.crash = None
        if ACTIVE is self:
            ACTIVE = None


ACTIVE = None


def trim(path, limit):
    """Keep the last ``limit`` bytes of a file, from a line start."""
    try:
        if path.stat().st_size <= limit:
            return
        data = path.read_bytes()[-limit:]
        cut = data.find(b"\n")
        path.write_bytes(data[cut + 1:] if cut >= 0 else data)
    except OSError:
        pass


def start(module, place=None, hooks=True):
    """Log this process to its own file. Never raises: no log is no reason to stop.

    ``hooks`` also logs unhandled exceptions in any thread before Python's
    own handling. The app adds its own on top to show a sheet.
    """
    global ACTIVE
    if ACTIVE is not None:
        return ACTIVE
    role = role_of(module)
    place = Path(place) if place else folder()
    listener = handoff = crash = None
    try:
        place.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            place / f"{role}.log", maxBytes=LIMIT, backupCount=KEEP, encoding="utf-8", delay=True)
        handler.setFormatter(Lines(role))
        records = queue.SimpleQueue()
        listener = logging.handlers.QueueListener(records, handler, respect_handler_level=False)
        listener.start()
        root = logging.getLogger()
        handoff = Handoff(records)
        root.addHandler(handoff)
        root.setLevel(min(root.level or logging.INFO, logging.INFO))
        if sys.stderr is not None:
            # What Python printed before this log existed, it still prints.
            loud = logging.StreamHandler()
            loud.setLevel(logging.WARNING)
            handoff.loud = loud
            root.addHandler(loud)
        crash_path = place / f"crash-{role}.txt"
        trim(crash_path, CRASH_LIMIT)
        crash = open(crash_path, "a", encoding="utf-8")
        crash.write(f"{START}{datetime.now().strftime(STAMP)}\n")
        crash.flush()
        faulthandler.enable(crash, all_threads=True)
    except Exception:  # noqa: S110 - no log is no reason to stop sleight
        pass
    ACTIVE = Setup(place, role, listener, handoff, crash)
    if hooks:
        install_hooks()
    atexit.register(ACTIVE.stop)
    return ACTIVE


def install_hooks():
    previous = sys.excepthook
    thread_previous = threading.excepthook

    def unhandled(kind, error, trace):
        if not issubclass(kind, KeyboardInterrupt):
            logging.getLogger(NAME).critical("Unhandled exception", exc_info=(kind, error, trace))
        previous(kind, error, trace)

    def thread_unhandled(args):
        if args.exc_type is not SystemExit:
            logging.getLogger(NAME).critical("Unhandled exception in a thread",
                                             exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        thread_previous(args)

    sys.excepthook = unhandled
    threading.excepthook = thread_unhandled


# What a report may carry ---------------------------------------------------

def report_lines(text):
    """The lines of one log's text a report may carry, in order."""
    kept = []
    # Only LF ends a record's line. splitlines() would also break at the
    # Unicode separators a message may carry, letting its text pass for a line.
    for line in text.split("\n"):
        # Windows writes CRLF; the CR is the line's end, not its text.
        line = line.removesuffix("\r")
        if line.startswith("\t= "):
            kept.append("  " + line[1:])
            continue
        match = HEADER.match(line)
        if not match:
            continue
        when, level, role, mark, rest = match.groups()
        if mark == "=":
            kept.append(f"{when} {level} {role} {rest}")
        else:
            logger = rest.split(":", 1)[0]
            kept.append(f"{when} {level} {role} {WORD.sub('_', logger)}")
    return kept


def crash_lines(text, since=""):
    """The hard crashes in one faulthandler file that began at or after ``since``."""
    kept, block, began = [], [], ""
    for line in [part.removesuffix("\r") for part in text.split("\n")] + [START]:
        if line.startswith(START):
            if began >= since and any(entry.startswith(("Fatal", "Windows fatal")) for entry in block):
                kept += [f"hard crash in a run started {began}"] + block[:12]
            block, began = [], line[len(START):].strip()[:19]
            continue
        frame = FRAME.match(line)
        if frame:
            path, number, name = frame.groups()
            block.append(f"  {where(path)}:{number} in {WORD.sub('_', name)}")
        elif re.match(r"^(Fatal Python error|Windows fatal exception): [A-Za-z0-9 _x]{1,60}$", line):
            block.append(line)
        elif re.match(r"^(Current thread|Thread) 0x[0-9a-f]+", line):
            block.append("thread:")
    return kept


def excerpt(place=None, since="", lines=REPORT_LINES):
    """The last ``lines`` report lines across every process's log, oldest first."""
    place = Path(place) if place else (ACTIVE.folder if ACTIVE else folder())
    kept = []
    try:
        logs = sorted(place.glob("*.log"))
        crashes = sorted(place.glob("crash-*.txt"))
    except OSError:
        return []
    for path in logs:
        try:
            # Bytes, not text mode: universal newlines would make a line of a lone CR.
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        kept += report_lines(text[-LIMIT:])
    # Summaries sort with the record above them.
    ordered, last = [], ""
    for line in kept:
        if not line.startswith("  "):
            last = line[:19]
        ordered.append((last, len(ordered), line))
    ordered.sort()
    tail = [line for _, _, line in ordered][-lines:]
    for path in crashes:
        try:
            tail += crash_lines(path.read_bytes().decode("utf-8", errors="replace")[-CRASH_LIMIT:], since)
        except OSError:
            continue
    return tail
