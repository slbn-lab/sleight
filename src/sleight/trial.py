"""Attach the native assembly hook before the first window."""

import os
import runpy
import sys
from pathlib import Path


from . import NAME


def attach_marks(app):
    if os.environ.get("ASSEMBLY_NATIVE_MARKS") == "none":
        return True
    hook = Path(os.environ.get("ASSEMBLY_QT_MARKS_HOOK", ""))
    cause = "I could not find assembly’s marking tool."
    if hook.is_absolute() and hook.is_file():
        try:
            runpy.run_path(str(hook))["attach"](app)
            return True
        except Exception:
            cause = "I could not attach assembly’s marking tool."
    print(
        "Things left as they were\n\n"
        f"The {NAME} trial stayed closed. I left your audio and settings unchanged.\n\n"
        f"{cause}\n\nOpen the current trial from its assembly card.\n\n"
        "native-marks-required",
        file=sys.stderr,
    )
    return False
