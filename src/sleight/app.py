"""The soundmap window's entry point. The controller lives in ``controller``."""

import os
import platform
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QTimer, QUrl, qInstallMessageHandler
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from .paper.window import Window

from . import NAME, logbook
from .controller import (  # noqa: F401  (names other modules and tests import from here)
    UNCLOSED,
    UNEXPECTED,
    Session,
    Soundmap,
    build_identity,
    build_revision,
    named_entries,
    qt_message,
    show_faults,
    system_kind,
)


def main():
    """Run sleight. Only a run that gets back here counts as closed."""
    revision = build_revision()
    expected = os.environ.get("ASSEMBLY_MARKS_REVISION")
    if os.environ.get("ASSEMBLY_MODE") == "trial" and expected and revision != expected:
        print(
            "Things that do not agree\n\n"
            f"I left the {NAME} trial closed and your settings untouched.\n"
            f"The card calls for {expected}. This copy carries {revision or 'no revision'}.\n"
            "Reopen the latest trial card and choose Open on host.\n\n"
            "sleight-trial-revision",
            file=sys.stderr,
        )
        return 1
    log = logbook.start("sleight.app")
    session = Session(log.folder)
    previous = session.begin()
    logbook.event(
        "sleight started",
        version=build_identity().split()[0],
        revision=revision[:12],
        system=sys.platform,
        release=platform.release(),
        python=platform.python_version(),
    )
    qInstallMessageHandler(qt_message)
    code = run(previous)
    logbook.event("sleight closed", code=code)
    session.end()
    return code


def run(previous=""):
    trial = os.environ.get("ASSEMBLY_MODE") == "trial"
    smoke = "--smoke" in sys.argv
    app = QApplication(sys.argv)
    if trial and not smoke:
        from .trial import attach_marks

        if not attach_marks(app):
            return 1
    app.setApplicationName(NAME)
    app.setDesktopFileName(NAME + ("-trial" if trial else ""))
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "listener-moon.png")))
    app.setOrganizationName(NAME + ("-trial" if trial else ""))
    controller = Soundmap()
    show_faults(controller)
    if previous:
        controller.last_run_unclosed(previous)
    app.aboutToQuit.connect(controller.close)
    # Signing out or shutting down: Windows asks first, and live stops then so
    # every volume goes back. The sign-in restore covers what this misses.
    app.commitDataRequest.connect(lambda _manager: controller.close())
    window = Window(controller, build_revision())
    window.show()
    if trial and not smoke:
        from .example import listening_file

        with TemporaryDirectory(prefix="sleight-trial.") as directory:
            controller.preset.length = 6
            controller.openSong(QUrl.fromLocalFile(str(listening_file(directory, trial=True))))
            return app.exec()
    if smoke:
        QTimer.singleShot(250, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
