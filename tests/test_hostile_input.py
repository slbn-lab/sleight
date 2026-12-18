"""Every file and line sleight reads, fed random, truncated, oversized and wrong-typed input.

Each reader must end in its documented refusal (ValueError, or None for a
protocol line) or its documented recovery (the Windows journal keeps what it
can read), never another exception, a hang or memory that grows with the input.
"""
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from sleight import protocol
from sleight.app import named_entries
from sleight.preset import Preset, read_document
from sleight.windows_tap import Journal, valid

settings.register_profile("sleight", deadline=None, database=None, max_examples=150,
                          suppress_health_check=[HealthCheck.too_slow])
settings.load_profile("sleight")

ROOT = Path(__file__).resolve().parents[1]
scalars = st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20)
json_values = st.recursive(scalars, lambda inner: st.lists(inner, max_size=5)
                           | st.dictionaries(st.text(max_size=12), inner, max_size=6), max_leaves=30)
VALID = Preset().document()


def mutated_documents():
    """A valid preset with fields replaced, removed or added."""
    keys = st.sampled_from(sorted(VALID) + ["extra"])
    return st.lists(st.tuples(keys, json_values | st.just(None), st.booleans()), max_size=6).map(
        lambda changes: mutate(dict(VALID), changes))


def mutate(document, changes):
    for key, value, remove in changes:
        if remove:
            document.pop(key, None)
        else:
            document[key] = value
    return document


class Presets(unittest.TestCase):
    @given(json_values | mutated_documents())
    def test_read_refuses_with_value_error_only(self, document):
        try:
            preset = Preset.read(document)
        except ValueError:
            return
        self.assertIsInstance(preset, Preset)
        # Whatever it accepted, it can write out again.
        json.dumps(preset.document())

    def test_deep_nesting_is_a_refusal(self):
        deep = []
        for _ in range(100_000):
            deep = [deep]
        with self.assertRaises(ValueError):
            Preset.read({**VALID, "head": deep})

    @given(st.binary(max_size=4096))
    def test_a_chosen_file_is_json_or_a_refusal(self, data):
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(data)
        try:
            read_document(handle.name)
        except ValueError:
            pass
        finally:
            os.unlink(handle.name)

    def test_oversized_and_deeply_nested_files_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.json"
            path.write_text("[" * 200_000 + "]" * 200_000)
            with self.assertRaises(ValueError):
                read_document(path)
            path.write_bytes(b" " * 2048)
            with self.assertRaises(ValueError):
                read_document(path, limit=1024)


class NamedPresets(unittest.TestCase):
    @given(st.text(max_size=2000) | json_values.map(json.dumps))
    def test_settings_text_reads_as_kept_entries(self, text):
        with patch("sleight.controller.logbook.event"):
            entries = named_entries(text)
        for name, document in entries:
            self.assertIsInstance(name, str)
            self.assertIsInstance(document, dict)

    def test_readable_entries_survive_a_damaged_one(self):
        text = json.dumps([["kept", VALID], ["broken"], [3, {}], "x", ["also", {"version": 1}]])
        with patch("sleight.controller.logbook.event") as logged:
            self.assertEqual([name for name, _ in named_entries(text)], ["kept", "also"])
        logged.assert_called_once_with("named presets skipped", count=3)
        self.assertEqual(named_entries("[" * 100_000), [])


class WindowsJournal(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="sleight-journal-test."))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def load(self, data):
        path = self.folder / "live-volumes.json"
        for old in self.folder.iterdir():
            old.unlink()
        path.write_bytes(data)
        return Journal(path)

    @given(st.binary(max_size=4096) | json_values.map(lambda value: json.dumps(value).encode()))
    def test_any_journal_reads_as_valid_entries(self, data):
        journal = self.load(data)
        for key, entry in journal.entries.items():
            self.assertIsInstance(key, str)
            self.assertTrue(valid(entry))

    @given(st.text(max_size=300))
    def test_what_can_be_read_is_kept(self, noise):
        good = {"session": "s", "prior": .5, "set": 5e-5}
        text = json.dumps({"entries": {"one": good, "two": good}})
        journal = self.load((text[:len(text) // 2] + noise + text[len(text) // 2:]).encode("utf-8", "surrogatepass"))
        if journal.damaged:
            self.assertLessEqual(set(journal.entries), {"one", "two"})

    def test_a_readable_journal_with_an_unreadable_entry_is_damaged(self):
        good = {"session": "s", "prior": .5, "set": 5e-5, "name": "game"}
        journal = self.load(json.dumps({"entries": {"one": good, "two": {"prior": "x"}}}).encode())
        self.assertEqual(set(journal.entries), {"one"})
        self.assertTrue(journal.damaged)
        self.assertFalse(self.load(json.dumps({"entries": {"one": good}}).encode()).damaged)

    def test_an_entry_without_a_name_is_still_set_back(self):
        from sleight.windows_tap import restore
        journal = self.load(json.dumps({"entries": {"one": {"session": "s", "prior": .5, "set": 5e-5},
                                                    "two": {"session": "t", "prior": .5, "set": 5e-5, "name": "game"}}}).encode())
        result = restore(journal, [], 0.)
        self.assertEqual(sorted(result.waiting), ["an app", "game"])

    @given(st.binary(max_size=2048) | json_values.map(lambda value: json.dumps({"entries": value}).encode()))
    def test_recovery_runs_on_whatever_the_journal_held(self, data):
        from sleight.windows_tap import restore
        restore(self.load(data), [], 0., guess=True)

    def test_a_bad_escape_in_a_damaged_journal_is_skipped(self):
        journal = self.load(b'{"entries": {"a\\x": {"session": "s", "prior": 1, "set": 0.0001}, '
                            b'"b": {"session": "t", "prior": 1, "set": 0.0001}} broken')
        self.assertEqual(set(journal.entries), {"b"})
        self.assertTrue(journal.damaged)


class Stream:
    """A stdin that hands out its bytes in chunks and records what was asked of it."""

    def __init__(self, data, chunk):
        self.data = io.BytesIO(data)
        self.chunk = chunk
        self.asked = []

    def readline(self, size):
        self.asked.append(size)
        return self.data.readline(min(size, self.chunk))


class Protocol(unittest.TestCase):
    @given(st.binary(max_size=4096), st.integers(1, 64))
    def test_control_lines_are_objects_whatever_arrives(self, data, chunk):
        stream = Stream(data, chunk)
        for command in protocol.controls(stream):
            self.assertIsInstance(command, dict)
        self.assertTrue(all(size == protocol.LINE_LIMIT + 1 for size in stream.asked))

    @given(st.dictionaries(st.sampled_from(["order", "bypass", "match", "mono", "controls", "scene", "target", "other"]),
                           json_values, max_size=6))
    def test_every_command_passed_on_is_one_the_live_chain_takes(self, value):
        import numpy as np
        from sleight.live_worker import LiveChain
        command = protocol.command_from(value)
        if command is None:
            return
        self.assertLessEqual(set(command), {"bypass", "match", "mono", "scene", "target"})
        command.pop("target", None)
        chain = LiveChain(Preset())
        chain.handle(command)
        chain.process(np.zeros((2, 256), dtype="f4"))

    def test_the_app_s_own_commands_pass(self):
        for preset in (Preset(), Preset(binaural=False, softness=.4), Preset(head="h4", softness=.1)):
            sent = {"bypass": False, "match": True, "mono": True,
                    "scene": list(preset.scene_controls())}
            self.assertEqual(protocol.command_from(json.loads(json.dumps(sent))), sent)
        for bad in ({"order": 1}, {"controls": {}}, {"bypass": 1}, {"match": "yes"}, {"mono": 1},
                    {"scene": [1, 2]}, {"scene": [0, 0, 0, float("nan")]}, {"other": 1}, {},
                    {"scene": [10 ** 400, 0, 0, 0]}):
            self.assertIsNone(protocol.command_from(bad), bad)

    def test_a_bad_scene_leaves_the_last_good_scene_playing(self):
        from sleight.live_worker import LiveChain
        preset = Preset(head="h4", softness=.3)
        chain = LiveChain(preset)
        for scene in ([1, 1, 0, 0, 2], [1] * 6, [*preset.scene_controls()[:-1], 100]):
            chain.handle(protocol.command_from({"scene": scene}))
            self.assertEqual(chain.scene.controls, preset.scene_controls())

    def test_a_huge_integer_is_skipped_and_the_next_line_read(self):
        stream = io.BytesIO(b'{"scene": [' + b"9" * 400 + b', 0, 0, 0]}\n{"bypass": true}\n')
        self.assertEqual(list(protocol.controls(stream)), [{"bypass": True}])

    def test_an_oversized_line_is_skipped_and_the_next_one_read(self):
        data = b'{"a": "' + b"x" * (3 * protocol.LINE_LIMIT) + b'"}\n{"match": true}\n[1]\nnot json\n{"b": 2}'
        stream = io.BytesIO(data)
        self.assertEqual(list(protocol.controls(stream)), [{"match": True}])
        # Text streams too, as the Mac worker's tests pass them.
        self.assertEqual(list(protocol.controls(io.StringIO('{"bypass": true}\n\n{'))), [{"bypass": True}])

    @given(st.binary(max_size=600) | st.sampled_from([
        b"heartbeat", b"ready", b"wave 1 2 nan", b"wave 1e400", b"wave x", b"parameters [1]", b"parameters {}",
        b"report {}", b'report {"problem": {"code": 1}}', b'report {"problem": null}', b"timing 1 2 steady -1",
        b"timing 1 2 steady", b"timing a b c d", b"report " + b"[" * 50_000]))
    def test_worker_events_have_their_documented_shapes(self, line):
        found = protocol.event(line)
        if found is None:
            return
        kind, value = found
        if kind == "wave":
            self.assertTrue(all(isinstance(item, float) and abs(item) < 1e6 for item in value))
        elif kind == "report":
            self.assertIsInstance(value, dict)
            if value.get("problem") is not None:
                self.assertTrue(all(isinstance(value["problem"][key], str) for key in protocol.PROBLEM_KEYS))
        elif kind == "timing":
            edits, slow, phase, underruns = value
            self.assertIsInstance(edits + slow + underruns, int)
        else:
            self.assertIsNone(value)
            self.assertTrue(kind.isalpha())

    def test_the_app_skips_a_line_it_cannot_read(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication
        from sleight.app import Soundmap
        QGuiApplication.instance() or QGuiApplication([])
        with patch("sleight.controller.LoopOutput"), patch("sleight.controller.available", return_value=False), \
                patch("sleight.controller.system_backend", return_value=""):
            c = Soundmap()
        pending = [b"report {broken\n", b"timing 1\n", b"wave nan nan\n", b"\xff\xfe\n",
                   b'report {"problem": {"code": "x"}}\n', b"timing 3 0 steady -1\n"]

        class Job:
            def canReadLine(self):
                return bool(pending)

            def readLine(self):
                return pending.pop(0)
        c.live_job = Job()
        c.live_ready()
        self.assertEqual(c.timing_text, "Control updates applied 3   ·   Slow processing blocks 0")
        self.assertEqual(c.problem, "")


@unittest.skipUnless(os.name == "posix", "rehearses a bash script")
class MacManifest(unittest.TestCase):
    """The uninstaller reads installed-by-sleight; a damaged one must not reach past sleight's own."""

    TOOLS = {
        "defaults": "exit 1",
        "pgrep": "exit 1",
        "uv": 'printf "%s\\n" "$*" >> "$SCRATCH/uv.log"\n[[ "$1 $2" != "python dir" ]] || echo "${FAKE_DIR:-/}"',
    }

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="sleight-manifest-test."))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        for name in ("bash", "sed", "head", "rm", "rmdir", "grep", "id", "cat", "printf"):
            found = shutil.which(name, path="/usr/bin:/bin")
            if found:
                (self.bin / name).symlink_to(found)
        for name, body in self.TOOLS.items():
            (self.bin / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.bin / name).chmod(0o755)

    def run_uninstall(self, home, manifest, python_dir):
        support = home / "Library/Application Support/sleight"
        support.mkdir(parents=True, exist_ok=True)
        (support / "installed-by-sleight").write_text(manifest)
        (self.scratch / "tmp").mkdir(exist_ok=True)
        (self.scratch / "cwd").mkdir(exist_ok=True)
        env = {"PATH": str(self.bin), "HOME": str(home), "TMPDIR": str(self.scratch / "tmp"),
               "SCRATCH": str(self.scratch), "FAKE_DIR": str(python_dir)}
        return subprocess.run([str(self.bin / "bash"), str(ROOT / "tools/mac/uninstall.sh")], env=env,
                              cwd=self.scratch / "cwd", capture_output=True, text=True, timeout=30)

    def test_no_manifest_still_removes_sleight_and_nothing_else(self):
        home = self.scratch / "no-manifest"
        support = home / "Library/Application Support/sleight"
        (support / "logs").mkdir(parents=True)
        (home / ".local/bin").mkdir(parents=True)
        shutil.copy(self.bin / "uv", home / ".local/bin/uv")
        (self.scratch / "tmp").mkdir(exist_ok=True)
        (self.scratch / "cwd").mkdir(exist_ok=True)
        done = subprocess.run([str(self.bin / "bash"), str(ROOT / "tools/mac/uninstall.sh")], cwd=self.scratch / "cwd",
                              env={"PATH": str(self.bin), "HOME": str(home), "TMPDIR": str(self.scratch / "tmp"),
                                   "SCRATCH": str(self.scratch)}, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(support.exists())
        self.assertTrue((home / ".local/bin/uv").exists())

    def test_uv_s_python_folder_goes_only_when_empty(self):
        for others in (True, False):
            home = self.scratch / f"home-{others}"
            (home / ".local/bin").mkdir(parents=True)
            shutil.copy(self.bin / "uv", home / ".local/bin/uv")
            pythons = home / ".local/share/uv/python"
            pythons.mkdir(parents=True)
            if others:
                (pythons / "cpython-3.13.1-macos-aarch64-none").mkdir()
            done = self.run_uninstall(home, f"uv={home}/.local/bin/uv\nuv_ours=yes\npython=3.12.14\npython_ours=yes\n",
                                      pythons)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(pythons.exists(), others)
            self.assertFalse((home / ".local/bin/uv").exists())
            self.assertIn("python uninstall 3.12.14", (self.scratch / "uv.log").read_text())

    @given(st.lists(st.sampled_from(["uv", "uv_ours", "python", "python_ours", "other"]).flatmap(
        lambda key: st.tuples(st.just(key), st.sampled_from(
            ["yes", "no", "3.12.14", "../..", "/", "$HOME/.local/bin/uv", "BIN/uv", "BIN/rm", "", "x y", "*"])
            | st.text(max_size=12))), max_size=8), st.sampled_from(["/", "HOME", "HOME/..", "HOME/.local/share/uv/python"]))
    def test_a_damaged_manifest_removes_only_sleight_s_own(self, pairs, python_dir):
        home = self.scratch / "home"
        if home.exists():
            shutil.rmtree(home)
        support = home / "Library/Application Support/sleight"
        support.mkdir(parents=True)
        # uv where the installer puts it, so a manifest that names it is followed.
        (home / ".local/bin").mkdir(parents=True)
        shutil.copy(self.bin / "uv", home / ".local/bin/uv")
        keep = [home / "Music/song.flac", home / ".local/share/other/file", self.scratch / "cwd/python",
                self.scratch / "cwd/uninstall", self.scratch / "outside"]
        for path in keep:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("keep")
        text = "".join(f"{key}={value}\n" for key, value in pairs)
        text = text.replace("$HOME", str(home)).replace("BIN", str(self.bin))
        (support / "installed-by-sleight").write_text(text.replace("\x00", ""))
        env = {"PATH": str(self.bin), "HOME": str(home), "TMPDIR": str(self.scratch / "tmp"),
               "SCRATCH": str(self.scratch), "FAKE_DIR": python_dir.replace("HOME", str(home))}
        (self.scratch / "tmp").mkdir(exist_ok=True)
        done = subprocess.run([str(self.bin / "bash"), str(ROOT / "tools/mac/uninstall.sh")], env=env, cwd=self.scratch / "cwd",
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(support.exists())
        for path in keep:
            self.assertTrue(path.exists(), (path, text))
        self.assertTrue((self.bin / "rm").exists())


if __name__ == "__main__":
    unittest.main()
