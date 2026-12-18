"""The sound scene's controller: every operation a sleight interface can ask for.

No window, view or widget is created or imported here. An interface binds to
the properties, calls the slots and listens to the signals.
"""

import importlib
import json
import logging
import os
import platform
import re
import threading
from uuid import uuid4
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from time import monotonic

import numpy as np
from pedalboard.io import AudioStream
from PySide6.QtCore import (
    Property,
    QLockFile,
    QObject,
    QProcess,
    QSettings,
    QStandardPaths,
    QTimer,
    QUrl,
    Signal,
    Slot,
    QtMsgType,
)
from PySide6.QtGui import QGuiApplication

from . import CONTACT, NAME, logbook, protocol
from .binaural import HEADS
from .pipewire import available
from .system_audio import system_backend
from .output import LoopOutput
from .walls import DEFAULT_ROOM, FACES, MATERIALS, MAX_DISTANCE, surfaces
from .library import ARTISTS, ARTIST_LINKS, EFFECTS, listening_cue, primary_control
from .preset import STEREO, valid_matrix, Preset, read_document, write_json
from .worker import RATE

LOGGER = logging.getLogger(__name__)
# A system-sound worker gets this long to stop before it is ended. Pipewire
# restores routes on the way out and keeps its own pace.
STOP_DEADLINE = 3000
# A worker that has sent `heartbeat` once is ended after this much silence.
HEARTBEAT_LIMIT = 5.0
# Problems a person may send on: every live one and these two.
UNEXPECTED = "sleight-unexpected-error"
UNCLOSED = "sleight-last-run-unclosed"
REPORTED = ("sleight-live", UNEXPECTED, UNCLOSED)


@lru_cache(maxsize=1)
def build_revision():
    """Read the installed revision independently of the launching card."""
    stamp = Path(__file__).with_name("BUILD")
    commit = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
    # Only a source checkout asks git. On a Mac without developer tools the
    # git shim would offer to install them.
    if not commit and (Path(__file__).resolve().parents[2] / ".git").exists():
        try:
            commit = subprocess.run(["git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"],
                                    capture_output=True, text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return commit


@lru_cache(maxsize=1)
def build_identity():
    """Version and commit of this copy, without paths or names."""
    try:
        version = metadata.version(NAME)
    except metadata.PackageNotFoundError:
        version = "unknown"
    return f"{version} ({build_revision()[:12] or 'commit unknown'})"


def system_kind():
    """The system and its version, never the computer's or the person's name."""
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0] or 'unknown'}"
    if sys.platform == "win32":
        return f"Windows build {sys.getwindowsversion().build}"
    return f"{platform.system()} {platform.release()}"


def named_entries(text):
    """The named presets kept in settings: ``[[name, document], ...]``.

    Entries of any other shape are left out and the rest kept; text that is
    not such a list at all reads as none. Each document is checked only
    when it is recalled.
    """
    try:
        entries = json.loads(text) if isinstance(text, str) else None
    except (ValueError, RecursionError):
        entries = None
    if not isinstance(entries, list):
        if text not in ("", "[]"):
            logbook.event("named presets unreadable")
        return []
    kept = [(entry[0], entry[1]) for entry in entries
            if isinstance(entry, list) and len(entry) == 2 and isinstance(entry[0], str) and isinstance(entry[1], dict)]
    if len(kept) != len(entries):
        logbook.event("named presets skipped", count=len(entries) - len(kept))
    return kept


class Session:
    """Whether the last run of sleight on this account ended without closing.

    ``running`` is written at the start and removed at a clean end. The lock
    tells a second window apart from a run that died: only the sleight that
    holds it reads or writes the mark.
    """

    def __init__(self, place):
        self.place = Path(place)
        self.mark = self.place / "running"
        self.lock = QLockFile(str(self.place / "app.lock"))
        self.lock.setStaleLockTime(0)
        self.owned = False
        self.previous = ""

    def begin(self):
        try:
            self.place.mkdir(parents=True, exist_ok=True)
            if not self.lock.tryLock(0):
                return ""
            self.owned = True
            if self.mark.is_file():
                text = self.mark.read_text(encoding="utf-8", errors="replace")[:19]
                self.previous = text if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", text) else "unknown"
            self.mark.write_text(datetime.now().strftime(logbook.STAMP), encoding="utf-8")
        except OSError:
            pass
        return self.previous

    def end(self):
        if self.owned:
            try:
                self.mark.unlink(missing_ok=True)
            except OSError:
                pass
            self.lock.unlock()
            self.owned = False


QT_LEVELS = {QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
             QtMsgType.QtFatalMsg: logging.CRITICAL}


def qt_message(kind, context, text):
    """Qt's warnings into the log; the log's terminal handler prints them as before."""
    level = QT_LEVELS.get(kind)
    if level is None:
        if sys.stderr is not None:
            try:
                sys.stderr.write(text + "\n")
            except (OSError, ValueError):
                pass
        return
    logging.getLogger("qt").log(level, "%s", text)
    # Only a file of sleight's own QML is named, by its file name.
    where = str(context.file or "")
    ours = "/qml/" in where.replace("\\", "/")
    logbook.event("qt message", level=logging.getLevelName(level).lower(),
                  file=where.replace("\\", "/").rsplit("/", 1)[-1] if ours else "-", line=context.line if ours else 0)
    if kind == QtMsgType.QtFatalMsg and logbook.ACTIVE is not None:
        logbook.ACTIVE.drain()


def show_faults(controller):
    """Unhandled exceptions, already logged, become a problem sheet."""
    previous, thread_previous = sys.excepthook, threading.excepthook

    def unhandled(kind, error, trace):
        previous(kind, error, trace)
        if not issubclass(kind, (KeyboardInterrupt, SystemExit)):
            try:
                controller.unexpected()
            except Exception:
                logging.getLogger(__name__).exception("The fault sheet failed")

    def thread_unhandled(args):
        thread_previous(args)
        if args.exc_type is not SystemExit:
            controller.faulted.emit()

    sys.excepthook = unhandled
    threading.excepthook = thread_unhandled


class Soundmap(QObject):
    changed = Signal()
    parameterChanged = Signal()
    mapChanged = Signal()
    distancesChanged = Signal()
    wallsChanged = Signal()
    mixChanged = Signal()
    timingChanged = Signal()
    audioSaveConfirmed = Signal()
    waveFrame = Signal("QVariantList")
    # From the system backend's own watch thread, delivered on this one.
    systemNotice = Signal("QVariantMap")
    # An unhandled exception in another thread, shown on this one.
    faulted = Signal()
    # The report's log lines, read off this thread.
    logRead = Signal("QStringList")

    def __init__(self):
        super().__init__()
        # A preset recall updates everything. A drag or timing report
        # should not rebuild the paper unless the room itself changed.
        self.changed.connect(self.parameterChanged)
        self.changed.connect(self.mapChanged)
        self.changed.connect(self.distancesChanged)
        self.distancesChanged.connect(self.wallsChanged)
        # Any of the edit signals can invalidate a saved audio snapshot.
        self.changed.connect(self.mixChanged)
        self.changed.connect(self.timingChanged)
        self.settings = QSettings()
        self.source = ""
        self.trial = os.environ.get("ASSEMBLY_MODE") == "trial"
        self.pipewire_host = available()
        self.pipewire = not self.trial and self.pipewire_host
        self.has_filter = False
        if self.pipewire_host:
            from .native_filter import available as has_filter
            self.has_filter = has_filter()
        self.system = "" if self.trial else system_backend()
        # Before anything else: a live session that died may have left apps
        # turned down. A backend that can tell says so here.
        recovered = self.recover_system()
        self.rewind = False
        self.preset = Preset.listening().unified()
        self.comparison = None
        self.retained_surface = False
        self.last_width_order = self.preset.width_order
        self.stopping = False
        self.snapshot = None
        self.issue = ""
        self.recovery = ""
        self.last_problem = ""
        self.live_backend = ""
        self.live_facts = {}
        self.live_heartbeat = None
        self.live_forced = ""
        self.live_watch = QTimer(self)
        self.live_watch.setInterval(1000)
        self.live_watch.timeout.connect(self.check_heartbeat)
        self.stop_deadline = QTimer(self)
        self.stop_deadline.setSingleShot(True)
        self.stop_deadline.setInterval(STOP_DEADLINE)
        self.stop_deadline.timeout.connect(lambda: self.force_live("stop"))
        self.systemNotice.connect(self.system_notice)
        self.faulted.connect(self.unexpected)
        self.logRead.connect(self.log_read)
        self.offer_report = False
        self.report_since = ""
        self.log_excerpt = []
        self.watching = self.watch_system()
        if recovered:
            self.system_notice(recovered)
        self.audio = {}
        self.gains = {}
        self.plain = {}
        self.job = None
        self.live_job = None
        self.connected = False
        music = QStandardPaths.writableLocation(QStandardPaths.MusicLocation)
        default = Path(music or Path.home() / "Music") / ("sleight-trial" if self.trial else "sleight")
        self.recordings = Path(self.settings.value("recordingFolder", str(default), str))
        if not self.recordings.is_absolute():
            self.recordings = default
        self.take_folder = self.recordings
        self.take = ""
        self.take_state = ""
        self.take_seconds = 0
        self.saved_take = ""
        self.take_timer = QTimer(self, interval=100)
        self.take_timer.timeout.connect(self.read_take)
        self.timing_text = ""
        self.timing_summary = ""
        self.gesturing = False
        self.deferred = False
        self.pending = False
        self.bypass = False
        self.matched = True
        self.mono_held = False
        self.mono_latched = False
        self.saver = None
        self.writing_mix = self.written_mix = None
        self.saved = 0.
        self.kept = self.read_named()
        self.status = ""
        self.output = LoopOutput(self.output_problem, self)
        self.output.waveFrame.connect(self.waveFrame)
        self.deadline = QTimer(self, interval=30000, singleShot=True)
        self.deadline.timeout.connect(self.cancel_worker)

    @Property(str, notify=changed)
    def sourceName(self):
        return Path(self.source).name if self.source else ""

    @Property(str, notify=changed)
    def note(self):
        if self.working:
            return "preparing passage" + (" · playing previous render" if self.playing else "")
        if self.saving:
            return f"saving audio · {round(100 * self.saved)}%"
        return self.status

    @Property(str, notify=changed)
    def problem(self):
        return self.issue

    @Property(str, notify=changed)
    def remedy(self):
        return self.recovery

    def report(self, heading, state, cause, action, code):
        # The report keeps only live problems and faults. File and preset errors stay out.
        if code.startswith(REPORTED):
            self.last_problem = code
        logbook.event("problem shown", code=code)
        self.recovery = action
        self.issue = f"{heading}\n\n{state}\n{cause}\n\n{code}"
        self.refresh_log()
        self.changed.emit()

    @Slot()
    def unexpected(self):
        """An exception sleight's code did not handle, logged already."""
        self.offer_report = True
        self.report("Things half done", "What you did last may not have taken effect. sleight is still open.",
                    "sleight's code met something it does not handle. If something now looks wrong, close "
                    f"sleight and open it again. Copy the report for {CONTACT}.", "", UNEXPECTED)

    def last_run_unclosed(self, began):
        """Said once, at the start after a run that never reached its end.

        A notice already showing (volumes set back, say) comes first; this
        one follows when it is closed.
        """
        if self.issue:
            self.waiting_notice = began
            return
        self.offer_report = True
        self.report_since = "" if began == "unknown" else began
        self.report("Things half done", "The last time sleight ran, it ended without closing.",
                    f"Nothing is needed from you. If it ended by itself, copy the report for {CONTACT}.",
                    "", UNCLOSED)

    def refresh_log(self):
        # Read on a thread of its own, never in a binding: this thread also
        # feeds file playback. A report shows what was read last.
        if logbook.ACTIVE is None:
            return
        since = self.report_since

        def read():
            active = logbook.ACTIVE
            if active is not None:
                active.drain()
            self.logRead.emit(logbook.excerpt(since=since))
        threading.Thread(target=read, name="sleight-report-log", daemon=True).start()

    def log_read(self, lines):
        self.log_excerpt = list(lines)
        self.changed.emit()

    @Slot()
    def refreshReport(self):
        if self.live_backend or self.offer_report:
            self.refresh_log()
            self.changed.emit()

    @Property(bool, notify=changed)
    def reportOffered(self):
        return self.issue.rsplit("\n", 1)[-1].startswith(REPORTED)

    @Slot()
    def dismiss(self):
        self.issue = self.recovery = ""
        self.changed.emit()
        waiting, self.waiting_notice = getattr(self, "waiting_notice", ""), ""
        if waiting:
            self.last_run_unclosed(waiting)

    @Property(bool, constant=True)
    def captureAllowed(self):
        return not self.trial

    @Property(bool, notify=changed)
    def working(self):
        return self.job is not None

    @Property(bool, notify=changed)
    def canPlay(self):
        return bool(self.audio) and not self.liveOn

    @Property(bool, notify=changed)
    def playing(self):
        return self.output.playing

    @Property(bool, notify=changed)
    def bypassed(self):
        return self.bypass

    @Property(bool, notify=changed)
    def matchedLevel(self):
        return self.matched

    @Property(bool, notify=changed)
    def supportsLive(self):
        return self.pipewire or bool(self.system)

    @Property(bool, notify=changed)
    def routesPlayer(self):
        return self.pipewire

    @Property(bool, constant=True)
    def filterAvailable(self):
        return self.has_filter

    @Property(bool, notify=changed)
    def nativeFilter(self):
        return self.has_filter and self.settings.value("nativeFilter", False, bool)

    @Slot(bool)
    def setNativeFilter(self, enabled):
        if self.has_filter and not self.liveOn:
            self.settings.setValue("nativeFilter", enabled)
            self.changed.emit()

    @Property("QStringList", notify=changed)
    def inputs(self):
        try:
            names = AudioStream.input_device_names if self.captureAllowed else []
        except Exception:
            LOGGER.exception("Cannot enumerate audio devices")
            names = []
        return ["choose a stereo capture device", *names]

    @Slot(str)
    def liveInput(self, device):
        self.start_live(device)

    @Slot(str)
    def setPlayer(self, application):
        self.settings.setValue("player", application.strip() or "tauon")
        self.changed.emit()

    @Property(str, notify=changed)
    def playerName(self):
        return self.settings.value("player", "tauon", str)

    @Property(bool, notify=changed)
    def liveOn(self):
        return self.live_job is not None

    @Slot()
    def live(self):
        self.start_live()

    @Slot()
    def liveExample(self):
        if self.trial:
            self.start_live(example=True)

    @Property(bool, constant=True)
    def exampleAvailable(self):
        return self.trial

    @Property(bool, notify=changed)
    def recording(self):
        return self.take_state == "recording"

    @Property(bool, notify=changed)
    def canRecord(self):
        return self.liveOn and not self.stopping and self.take_state != "saving" and (self.connected or bool(self.take))

    @Property(str, notify=changed)
    def recordLabel(self):
        if self.take_state == "saving":
            return "saving"
        if self.recording:
            minutes, seconds = divmod(self.take_seconds, 60)
            return f"stop {minutes}:{seconds:02d}"
        return "stop" if self.take else "record"

    @Property(str, notify=changed)
    def recordedFile(self):
        return self.saved_take

    @Property(str, notify=changed)
    def recordingLocation(self):
        return str(self.take_folder if self.take else self.recordings)

    @Property(QUrl, notify=changed)
    def savedFolder(self):
        return QUrl.fromLocalFile(str(self.take_folder))

    @Slot(QUrl)
    def setRecordingFolder(self, url):
        folder = Path(url.toLocalFile())
        if not folder.is_absolute() or not folder.is_dir():
            self.report("Things I could not find", "I kept the recording folder.",
                        "The new folder is unavailable.", "choose folder", "sleight-record-folder")
            return
        self.recordings = folder
        self.settings.setValue("recordingFolder", str(folder))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.report("Things half done", "I set the recording folder for this session.",
                        "I could not write your settings.", "", "sleight-record-settings")
        self.changed.emit()

    @Property(QUrl, notify=changed)
    def recordingFolder(self):
        return QUrl.fromLocalFile(str(self.recordings))

    @Slot()
    def record(self):
        if not self.canRecord:
            return
        if self.take:
            self.take_state = "saving"
            name = ""
        else:
            name = datetime.now().strftime("sleight-%Y%m%d-%H%M%S-") + uuid4().hex[:8]
            self.take_folder = self.recordings
            self.take = name
            self.take_seconds = 0
            self.take_state = "starting"
            self.saved_take = ""
            self.take_timer.start()
        self.take_since = monotonic()
        command = {"record": name}
        if name:
            command["folder"] = str(self.take_folder)
        if self.live_job.write((json.dumps(command) + "\n").encode()) < 0:
            self.stop_live()
        self.changed.emit()

    def read_take(self, final=False):
        if not self.take:
            return
        receipt = Path(self.live_temp.name) / (self.take + ".json")
        try:
            data = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        state = data.get("state")
        if state in (None, "recording"):
            if final:
                state = "failed"
            elif self.take_state == "saving" or state is None:
                if monotonic() - self.take_since > 5 and not self.stopping:
                    # Never leave a capture running after losing its acknowledgement.
                    self.stop_live()
                return
            else:
                seconds = data["frames"] // RATE
                if not self.recording or self.take_seconds != seconds:
                    self.take_state = state
                    self.take_seconds = seconds
                    self.changed.emit()
                return

        self.take_timer.stop()
        filename = self.take + ".wav"
        self.take = self.take_state = ""
        if state == "saved":
            self.saved_take = str(self.take_folder / filename)
        elif state in ("limit", "slow"):
            cause = ("The WAV reached its size limit." if state == "limit" else
                     "The disk fell behind the sound.")
            self.report("Things half done", f"I saved the beginning in {self.take_folder / filename}.",
                        cause, "show folder", "sleight-record-" + state)
        elif state != "empty":
            self.report("Things half done", f"I could not confirm a complete recording of {filename}.",
                        f"Check space and write access in {self.take_folder} before recording again.",
                        "choose folder", "sleight-record-write")
        self.changed.emit()
        if state == "saved":
            self.audioSaveConfirmed.emit()

    def start_live(self, device=None, example=False):
        if self.job is not None or (self.trial and not example and not self.liveOn):
            return
        if self.live_job is not None:
            self.stop_live()
            return
        self.invalidate()
        self.stopping = False
        self.live_temp = TemporaryDirectory(prefix="sleight-live.")
        path = Path(self.live_temp.name) / "request.json"
        self.connected = False
        self.saved_take = ""
        use_pipewire = not device and (self.pipewire or (example and self.pipewire_host))
        transport = "native" if self.nativeFilter else "buffered"
        write_json(path, {"preset": self.preset.document(), "player": self.playerName, "input": device,
                          "example": example, "transport": transport if use_pipewire else ""})
        self.timing_text = ""
        self.timing_summary = ""
        self.live_started = monotonic()
        self.underruns = 0
        self.last_underrun = ""
        self.live_job = QProcess(self)
        self.live_job.setProgram(sys.executable)
        backend = "sleight.pipewire" if use_pipewire else "sleight.device_input" if device or example else self.system
        self.live_device = device
        self.live_source = "live example" if example else device or (self.playerName if self.pipewire else "system sound")
        self.live_backend = backend
        self.live_facts = {"transport": transport} if use_pipewire else {}
        self.last_problem = ""
        self.live_heartbeat = None
        self.live_forced = ""
        self.live_watch.start()
        self.live_job.setArguments(["-m", backend, str(path)])
        logbook.event("live worker started", backend=backend.rsplit(".", 1)[-1])
        self.live_job.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedErrorChannel)
        self.live_job.readyReadStandardOutput.connect(self.live_ready)
        self.live_job.finished.connect(self.live_finished)
        self.live_job.errorOccurred.connect(self.live_error)
        self.status = f"connecting to {self.live_source}"
        self.live_job.start()
        self.changed.emit()

    def stop_live(self):
        self.stopping = True
        self.live_job.closeWriteChannel()
        if self.system and self.live_backend == self.system:
            self.stop_deadline.start()
        self.changed.emit()

    def force_live(self, why):
        """End a live worker that did not stop or stopped answering."""
        if self.live_job is None or self.live_forced:
            return
        self.live_forced = why
        self.live_job.kill()

    def check_heartbeat(self):
        if self.live_job is not None and self.live_heartbeat is not None \
                and monotonic() - self.live_heartbeat > HEARTBEAT_LIMIT:
            self.force_live("hung")

    def worker_report(self, facts):
        # A live worker names the problems only it can observe, with their
        # messages, inside its report. A problem it no longer sees goes away.
        before = (self.live_facts.get("problem") or {}).get("code")
        self.live_facts = facts
        problem = facts.get("problem")
        if problem and problem["code"] != before:
            self.report(problem["heading"], problem["state"], problem["cause"], problem["action"], problem["code"])
        elif not problem and before and self.issue.endswith(before):
            self.dismiss()

    def system_module(self):
        try:
            return importlib.import_module(self.system) if self.system else None
        except Exception:
            LOGGER.exception("Cannot load the system audio backend")
            return None

    def recover_system(self):
        recover = getattr(self.system_module(), "recover", None)
        try:
            return recover() if recover else None
        except Exception:
            LOGGER.exception("Cannot restore system audio volumes")
            return None

    def watch_system(self):
        watch = getattr(self.system_module(), "keep_watch", None)
        return watch(self.systemNotice.emit) if watch else None

    def system_notice(self, found):
        # Volumes set back with no live session running. A live session's
        # own report speaks for itself.
        if getattr(self, "live_job", None) is None or found.get("code", "").endswith("recovered"):
            self.live_backend = self.live_backend or self.system
            self.report(found["heading"], found["state"], found["cause"], found["action"], found["code"])

    @Property(str, notify=changed)
    def liveReport(self):
        """Plain text a person can paste to the owner. Empty before the first live session."""
        if not self.live_backend and not self.offer_report:
            return ""
        if self.live_backend:
            lines = ["sleight live report", f"version: {build_identity()}", f"backend: {self.live_backend}"]
        else:
            lines = ["sleight report", f"version: {build_identity()}", f"system: {system_kind()}"]
        for key, value in self.live_facts.items():
            if key != "problem":
                lines.append(f"{key}: {('yes' if value else 'no') if isinstance(value, bool) else value}")
        lines.append(f"last problem: {self.last_problem or 'none'}")
        if self.log_excerpt:
            lines += ["recent log:", *self.log_excerpt]
        return "\n".join(lines)

    @Slot()
    def copyReport(self):
        QGuiApplication.clipboard().setText(self.liveReport)

    @Property(str, notify=timingChanged)
    def liveTiming(self):
        return self.timing_text

    @Property(str, notify=timingChanged)
    def liveTimingSummary(self):
        return self.timing_summary

    @Property(bool, notify=changed)
    def reportsUnderruns(self):
        # Only the PipeWire adapter hears about output underruns.
        return self.liveOn and self.live_backend == "sleight.pipewire"

    def live_ready(self):
        status_changed = timing_changed = False
        while self.live_job.canReadLine():
            found = protocol.event(bytes(self.live_job.readLine()))
            if found is None:
                # A line that cannot be read is skipped; the session goes on.
                logbook.event("unreadable worker line skipped")
                continue
            kind, value = found
            if kind == "heartbeat":
                self.live_heartbeat = monotonic()
                continue
            if kind == "wave":
                if value is not None:
                    self.waveFrame.emit(value)
                continue
            if kind != "timing":
                status_changed = True
            if kind == "report":
                self.worker_report(value)
                continue
            if kind == "timing":
                timing_changed = True
                edits, slow, phase, count = value
                self.timing_summary = f"{edits} edits · {slow} slow"
                self.timing_text = f"Control updates applied {edits}   ·   Slow processing blocks {slow}"
                if slow != 0:
                    when = "during a control update" if phase == "adjusting" else "with controls steady"
                    self.timing_text += f"   ·   Last slow block {when}"
                if count != -1:
                    self.timing_summary += f" · {count} underruns"
                    if count > self.underruns:
                        minutes, seconds = divmod(int(monotonic() - self.live_started), 60)
                        self.last_underrun = f" (last at {minutes}:{seconds:02d})"
                    self.underruns = count
                    self.timing_text += f"   ·   Output underruns {count}{self.last_underrun}"
                continue
            if kind == "ready":
                self.live_control()
            if kind == "attached" or ((self.live_device or self.trial) and kind == "ready"):
                self.connected = True
                self.status = f"live audio connected · {self.live_source}"
            elif kind in ("waiting", "ready"):
                self.connected = False
                self.saved_take = ""
                self.status = f"waiting for playback · {self.live_source}"
        if status_changed:
            self.changed.emit()
        elif timing_changed:
            self.timingChanged.emit()

    def live_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.live_finished(-1, QProcess.ExitStatus.CrashExit)

    def live_finished(self, code, _exit):
        if self.live_job is None:
            return
        logbook.event("live worker ended", backend=self.live_backend.rsplit(".", 1)[-1], code=code,
                      forced=self.live_forced or "no")
        self.read_take(final=True)
        self.connected = False
        self.live_job.deleteLater()
        self.live_job = None
        self.live_temp.cleanup()
        self.live_watch.stop()
        self.stop_deadline.stop()
        forced, self.live_forced = self.live_forced, ""
        # A notice about the running session ends with it.
        notice = self.live_facts.get("problem")
        if notice and not notice.get("final") and self.issue.endswith(notice["code"]):
            self.dismiss()
        self.stopping = False
        self.status = f"saved · {self.saved_take}" if self.saved_take else ""
        self.changed.emit()
        if self.source:
            self.render()
        final = (self.live_facts.get("problem") or {}).get("final")
        recovered = None
        if code != 0 and self.system and self.live_backend == self.system:
            # Ended by itself, by a crash or by the stop deadline: whatever
            # the worker still held goes back now. Volumes set back outrank
            # every other message here.
            recovered = self.recover_system()
            if recovered and not ("I set " in recovered["cause"] or "full volume" in recovered["cause"]) and final:
                recovered = None
        if recovered:
            self.system_notice(recovered)
        elif forced == "stop":
            self.report("Things half done", "I ended live myself.",
                        "The live worker had not stopped three seconds after I asked.",
                        "", "sleight-live-stop-forced")
        elif forced == "hung":
            self.report("Things that did not answer", "I ended live.",
                        "The live worker sent nothing for five seconds.", "live", "sleight-live-unresponsive")
        elif code != 0 and not final:
            self.report("Things that did not answer", "I stopped the live session.",
                        "The stream stopped. Check the player or stereo input and output.",
                        "setup", "sleight-live-stopped")

    def recall_render(self):
        self.bypass = False
        # A recall is a complete scene edit. Keep the live route and any
        # active recording on the same worker, just as a slider edit does.
        self.render()

    def adopt_preset(self, preset):
        # Recall legacy audio without substituting its dormant settings.
        # The current paper and camera stay available for the next edit.
        self.retained_surface = self.unifiedView
        self.comparison = None
        self.preset = preset
        self.recall_render()

    def live_control(self):
        if self.live_job is not None and not self.stopping:
            payload = {"bypass": self.bypass, "match": self.matched, "mono": self.mono_held,
                       "scene": self.preset.scene_controls()}
            self.live_job.write((json.dumps(payload) + "\n").encode("utf-8"))

    @Property(float, notify=mapChanged)
    def breadth(self):
        if self.unifiedView and not self.unified_routing and self.preset.binaural:
            return 0.
        return self.preset.breadth

    @Property(float, notify=mapChanged)
    def room(self):
        if (self.unifiedView and not self.unified_routing and self.preset.binaural
                and self.preset.width_order is not None and not self.preset.placement):
            return 0.
        return self.preset.room

    @Property("QStringList", constant=True)
    def faces(self):
        return list(FACES)

    @Property("QStringList", constant=True)
    def materials(self):
        return list(MATERIALS)

    @Property("QVariantList", notify=wallsChanged)
    def boundaries(self):
        return list(surfaces(self.preset.walls or DEFAULT_ROOM, self.softness))

    @Property("QVariantList", notify=distancesChanged)
    def wallDistances(self):
        return self.boundaries[:6]

    @Property(int, notify=wallsChanged)
    def wallCount(self):
        return len(self.preset.walls)

    @Slot(int, int)
    def chooseWalls(self, index, current):
        # -2 recalls the original pair, -1 links at the current face.
        if index == -2:
            self.preset.walls = ()
        elif index == -1:
            if not 0 <= current < 6:
                return
            values = self.boundaries
            self.preset.walls = (values[current],)
            self.preset.softness = values[6+current]
        elif 0 <= index < 6:
            self.preset.walls = tuple(self.boundaries)
        else:
            return
        self.render()

    @Slot(int, float)
    def editSurfaceDistance(self, index, distance):
        # An individual distance edit splits a linked room in the same
        # gesture, preserving each material and the snapshot for Escape.
        if self.wallCount and 0 <= index < 6:
            self.editWall(index, distance, self.boundaries[6+index], separate=True)

    @Slot(int, float, float)
    def editWall(self, index, distance, softness, *, separate=False):
        if not (0 <= index < 6 and 1 <= distance <= MAX_DISTANCE and 0 <= softness <= 1):
            return
        values = self.boundaries
        moved = distance != values[index]
        if separate or self.wallCount == 12:
            values[index], values[6+index] = distance, softness
            self.preset.walls = tuple(values)
        else:
            self.preset.walls = (distance,)
            self.preset.softness = softness
        self.render(gesture_signal=self.distancesChanged if moved else self.wallsChanged)

    @Property(float, notify=wallsChanged)
    def softness(self):
        return self.preset.softness

    @Slot(float)
    def setSoftness(self, amount):
        if 0 <= amount <= 1 and amount != self.preset.softness:
            self.preset.softness = amount
            self.render(gesture_signal=self.wallsChanged)

    @Property(int, notify=changed)
    def start(self):
        return int(self.preset.start)

    @Property(int, notify=changed)
    def length(self):
        return int(self.preset.length)

    @Property(bool, notify=changed)
    def wholeSong(self):
        return self.preset.whole

    def invalidate(self):
        self.output.stop()
        self.output.select(np.empty((0, 2), dtype=np.float32))
        self.audio = {}

    @Slot(QUrl)
    def openSong(self, url):
        self.invalidate()
        # Even a reopened path can contain a different recording.
        self.writing_mix = self.written_mix = None
        self.source = url.toLocalFile()
        self.preset.start = 0
        if self.liveOn:
            self.stop_live()
        else:
            self.render()

    @Slot(QUrl)
    def importPreset(self, url):
        try:
            preset = Preset.read(read_document(url.toLocalFile()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            self.report("Things left as they were", "I kept the current preset.",
                        "I could not read this file as a sleight preset.", "choose preset", "sleight-preset-unreadable")
            return
        self.adopt_preset(preset)

    @Slot(QUrl)
    def exportPreset(self, url):
        try:
            write_json(url.toLocalFile(), self.preset.document())
        except OSError:
            self.report("Things left as they were", "The preset is still open here.",
                        "I could not save it to that location.", "save elsewhere", "sleight-preset-save")
            return
        self.status = "preset exported"
        self.changed.emit()

    @Slot(int, int)
    def setPassage(self, start, length):
        """A length of 0 plays from start to the end of the song."""
        moved = start != self.preset.start or (length and length != self.preset.length)
        self.preset.whole = not length
        self.preset.start = start
        if length:
            self.preset.length = length
        if moved or not self.audio:
            # The passage still playing keeps its place until the new one arrives.
            self.rewind = True
            self.render()
        else:
            self.select_audio()

    @Slot(float, float)
    def setMap(self, breadth, room):
        if not 0 <= breadth <= 1 or not 0 <= room <= 1:
            return
        if breadth == self.breadth and room == self.room:
            return
        promoted = self.unifiedView and not self.unified_routing
        if promoted:
            self.preset = self.preset.unified()
        self.preset.breadth = breadth
        self.preset.room = room
        self.render(gesture_signal=None if promoted else self.mapChanged)

    @Property(float, notify=parameterChanged)
    def cutoff(self):
        return self.preset.low_bypass_hz

    @Property(float, notify=parameterChanged)
    def position(self):
        if self.unifiedView and self.preset.binaural and not self.unified_routing:
            return 0.
        return self.preset.position

    @Property(bool, notify=changed)
    def binaural(self):
        return self.preset.binaural

    @Property(bool, notify=changed)
    def unifiedView(self):
        return self.retained_surface or self.unified_routing

    @property
    def unified_routing(self):
        return self.preset.placement_amount is not None

    @Property(float, notify=parameterChanged)
    def placementAmount(self):
        choice = self.preset.placement_amount
        return float(self.preset.binaural) if choice is None else choice

    @Slot(float)
    def setPlacementAmount(self, amount):
        if not 0 <= amount <= 1 or amount == self.placementAmount:
            return
        promoted = not self.unified_routing
        self.preset = self.preset.unified()
        self.preset.placement_amount = amount
        self.render(gesture_signal=None if promoted else self.parameterChanged)

    @Slot(float)
    def setPan(self, pan):
        if -1 <= pan <= 1 and pan != self.position:
            if self.unifiedView:
                self.preset = self.preset.unified()
            self.preset.position = pan
            self.render(gesture_signal=self.parameterChanged)

    @Property(int, notify=changed)
    def comparisonIndex(self):
        return self.comparison[0] if self.comparison is not None else -1

    @Property(bool, notify=changed)
    def comparisonActive(self):
        return self.comparison is not None

    def on_passage(self, scene):
        return replace(scene, start=self.preset.start, length=self.preset.length, whole=self.preset.whole)

    def finish_comparison_edit(self):
        # A finished edit makes this the new mix. Never resurrect an older
        # return target on the next audition. Passage changes and canceled
        # drags leave the comparison intact.
        if self.comparison is not None and not self.gesturing:
            if self.preset != self.on_passage(Preset.comparison(self.comparisonIndex)):
                self.comparison = None
                return True
        return False

    @Slot(int)
    def compareScene(self, index):
        if self.gesturing or index not in (-1, 0, 1, 2):
            return
        if index == -1:
            if self.comparison is None:
                return
            scene, self.comparison = self.comparison[1], None
        else:
            before = self.comparison[1] if self.comparison is not None else self.preset
            self.comparison = index, before
            scene = Preset.comparison(index)
        self.preset = self.on_passage(scene)
        self.recall_render()

    @Property("QVariantList", notify=parameterChanged)
    def placement(self):
        return [self.preset.azimuth, self.preset.elevation, self.preset.distance, self.preset.focus]

    @Property(float, constant=True)
    def maxWallDistance(self):
        return MAX_DISTANCE

    @Property(bool, notify=changed)
    def microRoom(self):
        return self.preset.linked_acoustics

    @Slot()
    def useMicroRoom(self):
        if self.wallCount == 1 and not self.microRoom:
            self.preset.micro_room = True
            self.preset.scaled_room = False
            self.render()

    @Property(bool, notify=changed)
    def scaledRoom(self):
        return self.preset.scaled_room

    @Property(bool, notify=changed)
    def wideningOn(self):
        return self.preset.widening

    @Property(bool, notify=changed)
    def placementOn(self):
        return self.preset.placement

    @Property(bool, notify=changed)
    def reflectionsOn(self):
        return self.preset.reflections

    @Slot(str, bool)
    def setStage(self, name, enabled):
        if name == "scaled_room" and self.preset.micro_room:
            self.preset.micro_room = False
            self.preset.scaled_room = enabled
            self.render()
        elif name in ("widening", "placement", "reflections", "scaled_room") and getattr(self.preset, name) != enabled:
            setattr(self.preset, name, enabled)
            self.render()

    @Property(float, notify=parameterChanged)
    def reflectionDb(self):
        return self.preset.reflection_db

    @Slot(float)
    def setReflectionDb(self, db):
        if -25 <= db <= 20 and db != self.preset.reflection_db:
            self.preset.reflection_db = db
            self.render(gesture_signal=self.parameterChanged)

    @Property(float, notify=parameterChanged)
    def stereoWidth(self):
        return self.preset.stereo_width

    @Slot(float)
    def setStereoWidth(self, value):
        if 0 <= value <= 1:
            if self.unifiedView:
                self.preset = self.preset.unified()
            self.preset.stereo_width = value
            self.render(gesture_signal=self.parameterChanged)

    @Property(float, notify=parameterChanged)
    def emitterAngle(self):
        return self.preset.emitter_angle

    @Slot(float)
    def setEmitterAngle(self, value):
        if 0 <= value <= 180:
            self.preset.emitter_angle = value
            self.render(gesture_signal=self.parameterChanged)

    @Property(bool, notify=changed)
    def classic(self):
        return self.preset.width_order is None

    @Property(float, notify=parameterChanged)
    def widthOrder(self):
        return .5 if self.classic else self.preset.width_order

    @Slot(float)
    def setWidthOrder(self, value):
        if 0 <= value <= 1:
            was_classic = self.classic
            if self.unifiedView:
                self.preset = self.preset.unified()
            self.preset.width_order = value
            self.render(gesture_signal=None if was_classic else self.parameterChanged)

    @Slot(bool)
    def useClassic(self, enabled):
        if self.unifiedView or enabled == self.classic:
            return
        if enabled:
            self.last_width_order = self.preset.width_order
        self.preset.width_order = None if enabled else self.last_width_order
        self.render()

    @Property(float, notify=parameterChanged)
    def focus(self):
        return self.preset.focus

    @Slot(float)
    def setFocus(self, value):
        if not 0 <= value <= 1:
            return
        self.preset.focus = value
        self.render(gesture_signal=self.parameterChanged)

    @Property("QVariantList", constant=True)
    def heads(self):
        return [{"id": key, "label": label, "detail": detail} for key, (label, detail) in HEADS.items()]

    @Property(str, notify=changed)
    def head(self):
        return self.preset.head

    @Slot(str)
    def setHead(self, head):
        if head in HEADS and head != self.preset.head:
            self.preset.head = head
            self.render()

    @Property("QVariantList", notify=parameterChanged)
    def matrix(self):
        return list(STEREO if self.preset.binaural and not self.unified_routing else self.preset.matrix or STEREO)

    @Property(bool, notify=parameterChanged)
    def matrixActive(self):
        return self.unifiedView or bool(self.preset.matrix) and not self.preset.binaural

    @Slot(int, float)
    def setMatrix(self, index, value):
        values = self.matrix
        if not self.matrixActive or not 0 <= index < len(values):
            return
        if value == values[index]:
            return
        values[index] = value
        if valid_matrix(values):
            if self.unifiedView:
                self.preset = self.preset.unified()
            self.preset.matrix = tuple(values)
            self.render(gesture_signal=self.parameterChanged)

    @Slot(bool)
    def useBinaural(self, enabled):
        if self.unifiedView:
            self.setPlacementAmount(float(enabled))
            return
        if not enabled and self.preset.binaural and not self.preset.matrix:
            self.preset.matrix = STEREO
        self.preset.binaural = enabled
        self.render()

    @Slot(float, float)
    def placeSource(self, azimuth, distance):
        self.preset.azimuth = max(-180, min(180, azimuth))
        if not self.microRoom:
            self.preset.distance = max(1, min(6, distance))
        self.render(gesture_signal=self.parameterChanged)

    @Slot(bool)
    def gesture(self, active):
        # Reflect every edit immediately. Decode a file just once on release.
        if active == self.gesturing:
            return
        self.snapshot = deepcopy(self.preset) if active else None
        self.gesturing = active
        if not active and self.deferred:
            self.deferred = False
            self.render()
        elif not active and self.finish_comparison_edit():
            self.changed.emit()

    @Slot()
    def cancelGesture(self):
        if not self.gesturing:
            return
        self.preset, self.snapshot = self.snapshot, None
        self.gesturing = self.deferred = False
        self.render()

    @Slot("QStringList")
    def restore(self, names):
        """Put the named scene settings back to their defaults as one edit."""
        before = self.preset.document()
        default = Preset.listening().unified() if self.unifiedView else Preset(width_order=.5)
        for name in names:
            setattr(self.preset, name, getattr(default, name))
        if self.preset.document() != before:
            self.render()

    @Slot(int, float)
    def setPlacement(self, index, value):
        if self.microRoom and index == 2:
            return
        name = ("azimuth", "elevation", "distance", "focus")[index]
        setattr(self.preset, name, value)
        self.render(gesture_signal=self.parameterChanged)

    @Slot(float, float)
    def setScene(self, cutoff, position):
        if not (cutoff == 0 or 20 <= cutoff <= 20000) or not -1 <= position <= 1:
            return
        self.preset.low_bypass_hz = cutoff
        self.preset.position = position
        self.render(gesture_signal=self.parameterChanged)

    @Slot(int)
    def pin(self, index):
        self.settings.setValue(f"pin/{index}", json.dumps(self.preset.document()))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.report("Things half done", f"I kept pin {index} in this session.",
                        "I could not write your settings. Check write access and try again.", "presets", "sleight-pin-write")
            return
        self.status = f"pin {index} saved"
        self.changed.emit()

    @Slot(int)
    def recall(self, index):
        value = self.settings.value(f"pin/{index}", "", str)
        if value:
            try:
                preset = Preset.read(json.loads(value))
            except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                self.report("Things left as they were", "I kept your current settings.",
                            f"I could not read pin {index}.", "presets", "sleight-pin-unreadable")
                return
            self.adopt_preset(preset)
        else:
            self.status = f"pin {index} is empty"
            self.changed.emit()

    def named(self):
        return list(self.kept)

    def read_named(self):
        return named_entries(self.settings.value("named", "[]", str))

    def store_named(self, entries, done, name):
        self.kept = entries
        self.settings.setValue("named", json.dumps(entries))
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.report("Things half done", f"I kept {name} in this session.",
                        "I could not write your settings. Check write access and try again.", "presets", "sleight-named-write")
            return False
        self.status = done
        self.changed.emit()
        return True

    @Property("QStringList", notify=changed)
    def namedPresets(self):
        return [name for name, _ in self.named()]

    @Property("QStringList", constant=True)
    def effectPresets(self):
        return list(EFFECTS)

    @Property("QStringList", constant=True)
    def artistPresets(self):
        return sorted(ARTISTS, key=str.casefold)

    @Slot(str, result=str)
    def presetCue(self, name):
        return listening_cue(name)

    @Slot(str, result=str)
    def presetControl(self, name):
        return primary_control(name)

    @Slot(str, result=str)
    def recallArtist(self, artist):
        if artist not in ARTISTS:
            return ""
        self.recall_library(ARTISTS[artist])
        return ARTIST_LINKS.get(artist, "")

    @Slot(str)
    def recallEffect(self, name):
        if name in EFFECTS:
            self.recall_library(EFFECTS[name])

    @Slot()
    def recallDefault(self):
        if self.unifiedView:
            self.recall_library(Preset.listening().unified())
        else:
            scene = Preset.listening()
            if not self.binaural:
                scene = replace(scene, binaural=False, matrix=STEREO)
            self.adopt_passage(scene)

    def recall_library(self, scene):
        # The teaching control must keep its value at both ends of placement.
        # Older binaural renderers cannot apply the final stereo matrix.
        if self.unifiedView or self.binaural:
            scene = replace(scene, placement_amount=self.placementAmount)
        else:
            scene = replace(scene, placement_amount=None, binaural=False)
        self.adopt_passage(scene)

    def adopt_passage(self, scene):
        self.adopt_preset(replace(scene, start=self.preset.start,
                                  length=self.preset.length, whole=self.preset.whole))

    @Slot(str, result=bool)
    def keep(self, name):
        """Keep the current preset under this name, replacing one of the same name."""
        name = name.strip()
        if not name:
            return False
        entries = self.named()
        document = self.preset.document()
        names = [entry[0] for entry in entries]
        if name in names:
            entries[names.index(name)] = (name, document)
        else:
            entries.append((name, document))
        return self.store_named(entries, f"{name} saved", name)

    @Slot(str)
    def recallNamed(self, name):
        documents = dict(self.named())
        if name not in documents:
            return
        try:
            preset = Preset.read(documents[name])
        except ValueError:
            self.report("Things left as they were", "I kept your current settings.",
                        f"I could not read the preset {name}.", "presets", "sleight-named-unreadable")
            return
        self.adopt_preset(preset)

    @Slot(str, str)
    def renameNamed(self, old, new):
        """Rename in place. A name already in use is replaced by this one."""
        new = new.strip()
        entries = self.named()
        names = [entry[0] for entry in entries]
        if not new or old not in names or new == old:
            return
        document = entries[names.index(old)][1]
        entries = [(name, kept) for name, kept in entries if name != new]
        entries = [(new, document) if name == old else (name, kept) for name, kept in entries]
        self.store_named(entries, f"{old} renamed {new}", new)

    @Slot(str)
    def removeNamed(self, name):
        entries = self.named()
        if name in dict(entries):
            self.store_named([entry for entry in entries if entry[0] != name], f"{name} removed", name)

    @Property(bool, notify=changed)
    def monoLatched(self):
        return self.mono_latched

    @Slot(bool)
    def latchMono(self, enabled):
        changed = self.mono_latched != enabled
        self.mono_latched = enabled
        if self.mono_held != enabled:
            self.setMono(enabled)
        elif changed:
            self.changed.emit()

    @Property(bool, notify=changed)
    def mono(self):
        return self.mono_held

    @Slot(bool)
    def setMono(self, held):
        if (self.mono_latched and not held) or self.mono_held == held:
            return
        self.mono_held = held
        self.output.monitor.held = held
        self.live_control()
        self.changed.emit()

    @Slot()
    def original(self):
        self.bypass = not self.bypass
        self.live_control()
        self.select_audio()

    @Slot()
    def match(self):
        self.matched = not self.matched
        self.live_control()
        self.select_audio()

    @Slot()
    def play(self):
        if self.output.playing:
            self.output.stop()
        else:
            self.output.play()
        self.changed.emit()

    def output_problem(self, kind="output"):
        self.changed.emit()
        if kind == "song":
            self.report("Things half done", "I stopped the song partway.",
                        "I could not read further into this file.", "open a song", "sleight-song-unreadable")
            return
        self.report("Things I could not find", "I stopped this loop.",
                    "The current output could not open a stereo stream. Choose a stereo system output.",
                    "play again", "sleight-output-format")

    def heard(self):
        return "dry" if self.bypass else "scene"

    def select_audio(self):
        if self.liveOn:
            self.changed.emit()
            return
        key = self.heard()
        if self.wholeSong and key in self.audio:
            # The song streams from start, so its level follows loudness as it plays.
            self.output.song(self.source, self.preset.start, self.preset.scene_controls(),
                             self.bypass, self.matched)
        elif key in self.audio:
            gain = (self.gains if self.matched else self.plain)[key]
            if key == "scene":
                # The scene runs while its dry passage plays, so an edit is
                # heard as the hand moves. Its level follows the last render.
                self.output.select(self.audio["dry"], gain, self.preset.scene_controls())
            else:
                self.output.select(self.audio[key], gain)
        self.changed.emit()

    @Property(bool, notify=changed)
    def saving(self):
        return self.saver is not None

    @Property(bool, notify=changed)
    def canSave(self):
        # A render in flight means new bounds or settings not yet heard.
        return self.canPlay and not self.saving and not self.working

    def export_mix(self):
        return {"source": self.source, "preset": self.preset.document(),
                "key": self.heard(), "match": self.matched, "whole": self.wholeSong}

    @Property(bool, notify=mixChanged)
    def audioSaved(self):
        return self.canPlay and self.written_mix is not None and self.export_mix() == self.written_mix

    @Slot(QUrl)
    def saveAudio(self, url):
        """Write what plays now to a WAV file, rendered offline in a worker."""
        if not self.canSave:
            return
        target = Path(url.toLocalFile())
        if target.suffix.lower() != ".wav":
            target = target.with_name(target.name + ".wav")
        self.save_temp = TemporaryDirectory(prefix="sleight-save.")
        request = Path(self.save_temp.name) / "request.json"
        # Named here, beside the destination, so it can be removed if sleight closes first.
        self.save_part = target.with_name(f".sleight-{os.getpid()}-{monotonic():.0f}.wav")
        # The user can keep editing while the worker writes this snapshot.
        self.writing_mix = self.export_mix()
        self.written_mix = None
        write_json(request, {**self.writing_mix,
                             "target": str(target), "partial": str(self.save_part)})
        self.save_target = target
        self.saved = 0.
        self.saver = QProcess(self)
        self.saver.setProgram(sys.executable)
        self.saver.setArguments(["-m", "sleight.worker", str(request)])
        self.saver.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedErrorChannel)
        self.saver.readyReadStandardOutput.connect(self.save_progress)
        self.saver.finished.connect(self.save_finished)
        self.saver.errorOccurred.connect(self.save_error)
        self.saver.start()
        self.changed.emit()

    def save_progress(self):
        while self.saver is not None and self.saver.canReadLine():
            line = bytes(self.saver.readLine()).decode(errors="replace").split()
            if len(line) == 2 and line[0] == "progress":
                self.saved = float(line[1])
        self.changed.emit()

    def save_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.save_finished(-1, QProcess.ExitStatus.CrashExit)

    def save_finished(self, code, exit_status):
        logbook.event("save worker ended", code=code)
        saver, self.saver = self.saver, None
        if saver is None:
            return
        saver.deleteLater()
        self.save_temp.cleanup()
        self.save_part.unlink(missing_ok=True)
        mix, self.writing_mix = self.writing_mix, None
        if code == 0 and exit_status == QProcess.ExitStatus.NormalExit and self.save_target.is_file():
            self.written_mix = mix
            self.status = f"audio saved · {self.save_target.name}"
            self.changed.emit()
            if self.audioSaved:
                self.audioSaveConfirmed.emit()
            return
        self.changed.emit()
        if code == 3:
            self.report("Things left as they were", "Playback goes on as before.",
                        "I could not write a sound file to that location.", "save audio", "sleight-audio-save")
        else:
            self.report("Things left as they were", "Playback goes on as before.",
                        "I could not render this song to a file.", "open a song", "sleight-audio-render")

    def render(self, *, gesture_signal=None):
        self.finish_comparison_edit()
        # During a drag publish only the affected properties. A preset
        # recall, cancellation or mode switch still refreshes every group.
        def notify():
            if self.gesturing and gesture_signal is not None:
                gesture_signal.emit()
                self.mixChanged.emit()
            else:
                self.changed.emit()

        if self.live_job is not None:
            self.live_control()
            notify()
            return
        self.output.configure(self.preset.scene_controls())
        # Any edit supersedes the in-flight result, even before button release.
        if self.job is not None:
            self.pending = True
        if self.gesturing:
            self.deferred = bool(self.source)
            notify()
            return
        if self.job is not None:
            self.changed.emit()
            return
        self.status = ""
        if not self.source:
            self.changed.emit()
            return
        self.temp = TemporaryDirectory(prefix="sleight.")
        root = Path(self.temp.name)
        request = root / "request.json"
        write_json(request, {"output": str(root), "source": self.source,
                             "preset": self.preset.document()})
        self.job = QProcess(self)
        self.job.setProgram(sys.executable)
        self.job.setArguments(["-m", "sleight.worker", str(request)])
        self.job.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedChannels)
        self.job.finished.connect(self.complete)
        self.job.errorOccurred.connect(self.worker_error)
        self.job.start()
        self.deadline.start()
        self.changed.emit()

    def cancel_worker(self):
        if self.job is not None:
            self.job.kill()

    def worker_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.complete(-1, QProcess.ExitStatus.CrashExit)

    def complete(self, code, _exit):
        logbook.event("file worker ended", code=code)
        self.deadline.stop()
        job, self.job = self.job, None
        if job is None:
            return
        job.deleteLater()
        if self.pending:
            self.temp.cleanup()
            self.pending = False
            self.render()
            return
        try:
            if code != 0:
                raise ValueError(f"Worker exit {code}")
            root = Path(self.temp.name)
            result = json.loads((root / "result.json").read_text(encoding="utf-8"))
            with np.load(root / "audio.npz", allow_pickle=False) as audio:
                self.audio = dict(audio)
            # Only the arrival of the changed passage sends playback to its start.
            if self.rewind and not self.pending:
                self.output.cursor = 0
                self.rewind = False
            self.gains, self.plain = result["gains"], result["plain"]
            self.status = ""
        except (OSError, ValueError, KeyError):
            LOGGER.exception("Passage worker error")
            self.invalidate()
            self.status = ""
            retry = "from start" if self.start else "open a song"
            self.report("Things half done", "I stopped playback and kept your settings.",
                        "I could not prepare this passage.", retry, "sleight-render-failed")
        finally:
            self.temp.cleanup()
        self.select_audio()

    def close(self):
        if self.watching is not None:
            self.watching.set()
        self.pending = False
        if self.live_job is not None:
            self.source = ""
            self.live_job.closeWriteChannel()
            self.live_job.waitForFinished(7000)
        self.output.stop()
        for job in (self.job, self.saver):
            if job is not None:
                job.kill()
                job.waitForFinished(1500)
        if self.saver is not None:
            self.save_finished(-1, QProcess.ExitStatus.CrashExit)
