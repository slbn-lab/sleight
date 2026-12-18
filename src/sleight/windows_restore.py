"""Set back app volumes a live session left turned down, with nobody watching.

Two ways in, both windowless through ``pythonw.exe`` and neither needing an
administrator:

``python -m sleight.windows_restore --sign-in``
    Run by the Startup-folder shortcut the installer makes, at every sign-in.
    It sets back every app the journal names that has a sound session now,
    then keeps looking while some are still closed, for up to an hour, so an
    app opened soon after sign-in comes back too. After a power cut, a blue
    screen or a sign-out this is what puts things right.

``python -m sleight.windows_restore``
    The Start-menu entry "sleight restore volumes". It does the same once and
    says what it did in a small window.

``python -m sleight.windows_restore --quiet``
    For the installer and uninstaller: the same once, then the names of apps
    still turned down, one a line.

Windows stores each app's volume while it is closed in a registry key whose
format it does not document, and the known way to clear it stops the audio
service, which needs an administrator. So an app that stays closed keeps its
quiet volume until it opens while one of these runs, or until Reset in the
Volume mixer.
"""

import sys
from time import monotonic, sleep

from . import NAME
from .windows_tap import RESET, Journal, journal_path, recover  # RESET names CONTACT

PATIENCE = 3600.
EVERY = 3.


def waiting(path):
    if not path.exists():
        return False
    journal = Journal(path)
    return bool(journal.entries) or journal.damaged


def sign_in(platform=None, path=None, clock=monotonic, pause=sleep, patience=PATIENCE, every=EVERY):
    """Set back what can be, then keep looking while apps are still closed. Returns what was said."""
    path = path or journal_path()
    said = []
    deadline = clock() + patience
    while waiting(path) and clock() < deadline:
        found = recover(platform=platform, journal=Journal(path))
        if found is not None:
            said.append(found)
        if not waiting(path):
            break
        pause(every)
    return said


def summary(path, found):
    """The window's text for the Start-menu entry, from what happened."""
    if found is None and not path.exists():
        return "Things left as they were", "sleight holds no app's volume. I changed nothing."
    journal = Journal(path)
    if journal.lock is None and not journal.claim():
        return ("Things left as they were",
                "sleight is live right now and holds the volumes it turned down. Stop live and they go back.")
    journal.let_go()
    if found is None:
        return "Things left as they were", "I found nothing to set back. I changed nothing."
    return found["heading"], f"{found['state']}\n\n{found['cause']}"


def message_box(heading, text):  # pragma: no cover - needs Windows
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, f"{heading}\n\n{text}", f"{NAME} restore volumes", 0x40)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--sign-in" in argv:
        sign_in()
        return 0
    if "--quiet" in argv:
        # For the installer and uninstaller: set back what can be, then name
        # what is still turned down, one app a line, for them to say.
        path = journal_path()
        if waiting(path):
            recover()
        if path.exists():
            for name in sorted({entry["name"] for entry in Journal(path).entries.values()}):
                print(name)
        return 0
    path = journal_path()
    found = recover() if waiting(path) else None
    heading, text = summary(path, found)
    if found is None and waiting(path):
        # RESET ends by naming CONTACT for anything still quiet after it.
        text += f"\n\n{RESET}"
    (message_box if sys.platform == "win32" else lambda *parts: print(*parts, sep="\n\n"))(heading, text)
    return 0


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.windows_restore")
    raise SystemExit(main())
