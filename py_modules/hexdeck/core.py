"""HexDeck's backend: the controller, Hex, and the Quick Access panel.

Threads:

* the controller reader (``controller.ControllerReader``) reports binding
  presses and releases;
* one dictation worker runs Hex commands in order, so a quick press and
  release can never reach Hex as stop-before-start;
* a session loop every few seconds finds the display, starts or restarts
  ``hex service`` in Game Mode, and refreshes Hex's status for the panel;
* a paste reporter, started with the first paste, follows Hex's pastes in
  order: it finds each one's History entry, types its ending and says what
  was pasted.

Decky RPC methods (``main.py``) call the public methods here from a thread
pool; ``emit`` sends events to the frontend for toasts.
"""

from __future__ import annotations

import logging
import os
import queue
import shutil
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

from . import VERSION
from .catalog import all_recommendations, model_facts
from .config import Config
from .controller import ControllerReader
from .hexcli import (EXIT_NO_SPEECH, EXIT_NOT_RUNNING, EXIT_OK, HexCli, HexResult, find_hex, model_file,
                     setting_choices, setting_value)
from .installer import Installer
from .languages import LANGUAGE_NAMES, language_info
from .model_files import RemoveError, remove_model_files
from .older_hex import fill_in
from .service import HexService
from .session import Account, DisplayChoice, detect_display, find_account
from .typer import VirtualKeyboard

logger = logging.getLogger("hexdeck.core")

SESSION_INTERVAL = 3.0
STATUS_MAX_AGE = 1.5

# While a paste is reported: how often HexDeck looks at ``hex history``
# and ``hex status``, how many History entries it reads (enough to see past
# dictations that came after this one), and how long after Hex goes idle it
# keeps looking for this dictation's entry (Hex writes History after its
# paste, later on a Deck busy with a game). After REPORT_TIMEOUT it gives up.
HISTORY_POLL = 0.25
HISTORY_DEPTH = 5
HISTORY_GRACE = 4.0
REPORT_TIMEOUT = 60.0

# While a model's bytes stand still, how often HexDeck asks ``hex model
# status`` whether its file is there (see ``_track_preparation``).
DISK_CHECK_INTERVAL = 3.0

# How long an installed Hex update waits for a dictation to finish.
UPDATE_WAIT = 60.0

# How long a key HexDeck sends after Hex's paste (Enter, the space) waits.
# Hex's paste returns once its Ctrl+V is sent, and the game reads the
# clipboard after that, while HexDeck's keys take another path (uinput).
PASTE_SETTLE = 0.15

# Hex's settings the panel shows and changes; everything else stays Hex's.
HEX_SETTINGS = (
    "dictation_hotkey", "sound_effects", "microphone", "avoid_bluetooth_microphone",
    "recording_audio_behavior", "transcription_device",
    # Hex 3.6: English clean-up (on by default), and how Chinese is written.
    "clean_up_what_i_say", "chinese_script", "cjk_spacing",
)

# Keyboard shortcuts offered for Hex's own dictation hotkey (external or
# Bluetooth keyboards). Hex's names: option is Alt, control is Ctrl.
KEYBOARD_SHORTCUTS = [
    ("option+space", "Alt + Space"),
    ("control+space", "Ctrl + Space"),
    ("control+option+space", "Ctrl + Alt + Space"),
    ("f9", "F9"),
    ("f10", "F10"),
    ("f12", "F12"),
]


def file_stamp(path: Optional[str]) -> Optional[tuple]:
    """What tells one build of the file at ``path`` from the next."""
    try:
        found = os.stat(path) if path else None
    except OSError:
        return None
    return (found.st_ino, found.st_mtime_ns, found.st_size) if found else None


def failure(message: str) -> dict:
    """An RPC answer saying what went wrong."""
    return {"ok": False, "error": message}


def transcript_text(reply: dict) -> str:
    """The text of a ``transcript`` reply."""
    text = reply.get("text")
    return text if isinstance(text, str) else ""


def history_entries(reply: dict) -> list:
    """The entries of a ``hex history --json`` reply, newest first."""
    lists = (reply.get(key) for key in ("value", "entries", "history", "results", "dictations"))
    found = next((found for found in lists if isinstance(found, list)), [])
    return [entry for entry in found if isinstance(entry, dict)]


def entry_stamp(entry: dict) -> Optional[float]:
    """When Hex recorded ``entry`` (``timestamp_ms``); ``None`` for a Hex
    before 3.6, whose entries carry no stamp."""
    stamp = entry.get("timestamp_ms")
    return stamp if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) else None


def entry_key(entry: dict) -> tuple:
    """What tells History entries apart: Hex's id, else stamp and text."""
    return ("id", entry["id"]) if "id" in entry else ("at", entry_stamp(entry), entry_text(entry))


def pick_entry(entries: list, since_ms: float, claimed: Any = ()) -> Optional[dict]:
    """This dictation's History entry: the oldest one recorded since
    ``since_ms`` (when it started; Hex stamps an entry when it records it,
    after the paste) that an earlier dictation hasn't claimed. ``None``
    until Hex has written it. Entries are newest first."""
    for entry in reversed(entries):
        stamp = entry_stamp(entry)
        if stamp is not None and stamp >= since_ms and entry_key(entry) not in claimed:
            return entry
    return None


def entry_text(entry: dict) -> str:
    """The text a History entry says was inserted."""
    for key in ("text", "final", "final_text", "transcript"):
        if isinstance(entry.get(key), str):
            return entry[key]
    return ""


class HexDeck:
    def __init__(self, settings_dir: str, log_dir: str,
                 emit: Callable[[str, dict], None] = lambda _event, _payload: None,
                 account: Optional[Account] = None):
        self.config = Config(os.path.join(settings_dir, "settings.json"))
        self.account = account or find_account()
        self.emit_event = emit
        self.service = HexService(self.account, os.path.join(log_dir, "hex-service.log"))
        self.installer = Installer(self.account, on_change=self._on_install_change)
        self.keyboard = VirtualKeyboard()
        self.reader = ControllerReader(self.config["binding"], self._on_combo, self._on_capture)

        self.lock = threading.RLock()
        self.choice = DisplayChoice(None, "desktop", "Not checked yet")
        self.binary: Optional[str] = None
        self.binary_stamp: Optional[tuple] = None
        self.version: Optional[str] = None
        self.cli: Optional[HexCli] = None
        self.status: dict = {}
        self.status_code = EXIT_NOT_RUNNING
        self.status_at = 0.0
        self.phase = "idle"  # idle | recording | transcribing
        self.pressed_at = 0.0
        self.last_text = ""
        self.started_ms = 0
        self.last_error = ""
        self.pill_hidden = False
        self.download_cancelled = False
        # What Hex's ``model.preparing`` is doing: "loading" a model already
        # on disk, or "downloading" one (see ``_track_preparation``).
        self.preparation = ""
        self.preparation_model: Optional[str] = None
        self.preparation_bytes: Optional[int] = None
        # What this preparation was when it began ("downloading" stays so
        # after the file is in), and when the file was last looked for.
        self.preparation_origin = ""
        self.preparation_checked = 0.0
        self.preparation_lock = threading.Lock()

        # Pastes to report, in order: each dictation's start (ms since the
        # epoch); None ends the reporter. ``reported`` holds the History
        # entries already matched to a dictation.
        self.reports: "queue.Queue[Optional[int]]" = queue.Queue()
        self.reporter: Optional[threading.Thread] = None
        self.reported: deque = deque(maxlen=32)

        # "start", "stop", "cancel", "toggle"; None ends the worker.
        self.jobs: "queue.Queue[Optional[str]]" = queue.Queue()
        self.stopping = threading.Event()
        self.threads: list[threading.Thread] = []

    # -- Lifecycle -------------------------------------------------------------

    def start(self) -> None:
        self.reader.start()
        for target, name in ((self._worker, "hexdeck-dictation"), (self._session_loop, "hexdeck-session")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self.threads.append(thread)

    def stop(self) -> None:
        self.stopping.set()
        self.jobs.put(None)
        self.reports.put(None)
        self.reader.stop()
        for thread in self.threads:
            thread.join(timeout=5)
        self._restore_pill()
        self.service.stop()
        self.keyboard.close()

    # -- Events ----------------------------------------------------------------

    def emit(self, kind: str, **payload: Any) -> None:
        payload["kind"] = kind
        payload["notify"] = self.config["notifications"]
        try:
            self.emit_event("hexdeck_event", payload)
        except Exception as error:  # pragma: no cover - frontend gone
            logger.debug("emit failed: %s", error)

    def _fail(self, message: str) -> None:
        self.last_error = message
        logger.warning(message)
        self.emit("error", message=message)

    # -- Session loop ----------------------------------------------------------

    def _session_loop(self) -> None:
        while not self.stopping.is_set():
            try:
                self.refresh_session()
            except Exception:  # pragma: no cover - keep the loop alive
                logger.exception("Session check failed")
            self.stopping.wait(SESSION_INTERVAL)

    def refresh_session(self) -> None:
        choice = detect_display(self.account, self.config["display"])
        binary = find_hex(self.account, self.config["hex_path"])
        stamp = file_stamp(binary)
        with self.lock:
            # An update replaces the file in place.
            if (binary, stamp) != (self.binary, self.binary_stamp):
                self.version = HexCli(self.account, binary).version() if binary else None
            self.choice, self.binary, self.binary_stamp = choice, binary, stamp
        if binary is None:
            self.cli = None
            self._set_status(EXIT_NOT_RUNNING, {})
            return
        cli = HexCli(self.account, binary, choice.display)
        if choice.kind == "gamescope" and choice.display and self.config["enabled"]:
            self._run_service(cli)
            if self.service.error and self.service.error != self.last_error:
                self._fail(self.service.error)
            self.cli = self.service.cli or cli
        else:
            # Desktop Mode, or HexDeck disabled: never run a Hex of our own;
            # the controller still drives the user's Hex if one is running.
            if self.service.wanted:
                self._restore_pill()
                self.service.stop()
            self.cli = cli
        self.refresh_status(force=True)

    def _run_service(self, cli: HexCli) -> None:
        """Have a Hex running on ``cli``'s display, starting one if needed."""
        if not self.service.wanted or not self.service.targets(cli):
            self.service.budget.reset()
            started = self.service.start(cli)
        else:
            started = self.service.supervise()
        if started:
            self._apply_game_mode_settings()

    def _apply_game_mode_settings(self) -> None:
        """Hide Hex's recording pill while HexDeck owns Hex in Game Mode."""
        cli = self.service.cli
        if not self.config["hide_hex_pill"] or self.service.external or cli is None \
                or not self.service.owned_running:
            return
        current = setting_value(cli.get_setting("indicator_position").reply, "indicator_position")
        if current and current != "hidden":
            self.config.set("saved_indicator_position", current)
        if current != "hidden" and cli.set_setting("indicator_position", "hidden").ok:
            self.pill_hidden = True

    def _restore_pill(self) -> None:
        saved = self.config["saved_indicator_position"]
        cli = self.service.cli
        if saved and cli is not None and (self.pill_hidden or self.service.owned_running):
            if cli.set_setting("indicator_position", saved).ok:
                self.config.set("saved_indicator_position", None)
                self.pill_hidden = False

    def refresh_status(self, force: bool = False) -> None:
        if not force and time.monotonic() - self.status_at < STATUS_MAX_AGE:
            return
        cli = self.cli
        if cli is None:
            return
        result = cli.status()
        self._set_status(result.code, result.reply if result.ok else {}, cli)

    def _set_status(self, code: int, reply: dict, cli: Optional[HexCli] = None) -> None:
        model = reply.get("model") or {}
        with self.preparation_lock:
            was, origin = self.preparation, self.preparation_origin
            self.preparation = self._track_preparation(model, cli)
        with self.lock:
            before = self.status.get("model") or {}
            self.status_code, self.status, self.status_at = code, reply, time.monotonic()
        # A download or load that was running has finished: say so, since
        # the panel is usually closed by then.
        if code == EXIT_OK and before.get("preparing") and not model.get("preparing"):
            if model.get("error"):
                loaded = was == "loading" and origin == "loading"
                self._fail(f"Couldn't load the model: {model['error']}" if loaded
                           else f"Model download failed: {model['error']}")
            elif model.get("installed", True) and not self.download_cancelled:
                self.emit("model_ready", name=model.get("name") or model.get("id") or "The model")
            self.download_cancelled = False

    def _track_preparation(self, model: dict, cli: Optional[HexCli]) -> str:
        """Whether Hex's ``model.preparing`` is downloading the model or only
        loading it into memory. ``hex status`` says neither (Hex keeps its
        preparation stage to itself), so a model whose file ``hex model
        status`` finds is loading: ``model use`` (verify, then load), or a
        download that has finished. While a download runs its bytes grow;
        the file is looked for again only when they stand still, since a
        finished download's bytes stop at the model's size, and then at most
        every ``DISK_CHECK_INTERVAL`` (a stalled download isn't worth a
        ``hex model status`` per poll)."""
        preparing = model.get("preparing")
        if not preparing or not isinstance(preparing, str):
            self.preparation_model = self.preparation_bytes = None
            self.preparation_origin = ""
            return ""
        received = model.get("downloaded_bytes")
        received = received if isinstance(received, int) else 0
        new = preparing != self.preparation_model
        known = "" if new else self.preparation
        now = time.monotonic()
        stalled = received == self.preparation_bytes and now - self.preparation_checked >= DISK_CHECK_INTERVAL
        if known != "loading" and (not known or stalled):
            known = "loading" if self._on_disk(cli, preparing) else "downloading"
            self.preparation_checked = now
        if new:
            self.preparation_origin = known
        self.preparation_model, self.preparation_bytes = preparing, received
        return known

    @staticmethod
    def _on_disk(cli: Optional[HexCli], model_id: str) -> bool:
        if cli is None:
            return False
        result = cli.model_status(model_id)
        found = model_file(result.reply) if result.ok else None
        return bool(found and found[0])

    # -- Controller ------------------------------------------------------------

    def _on_combo(self, edge: str) -> None:
        if not self.config["enabled"]:
            return
        if self.config["trigger_mode"] == "toggle":
            if edge == "press":
                self.jobs.put("toggle")
        elif edge == "press":
            self.pressed_at = time.monotonic()
            self.jobs.put("start")
        else:
            held_ms = (time.monotonic() - self.pressed_at) * 1000
            self.jobs.put("cancel" if held_ms < self.config["min_hold_ms"] else "stop")

    def _on_capture(self, snapshot: dict) -> None:
        if snapshot.get("phase") == "captured" and snapshot.get("buttons"):
            self.set_config("binding", snapshot["buttons"])
            self.emit("binding", buttons=self.config["binding"])

    # -- Dictation worker ------------------------------------------------------

    def _worker(self) -> None:
        while True:
            job = self.jobs.get()
            if job is None:
                return
            try:
                self._run_job(job)
            except Exception as error:  # pragma: no cover - keep the worker alive
                logger.exception("Dictation job %s failed", job)
                self._fail(f"Dictation failed: {error}")

    def _run_job(self, job: str) -> None:
        cli = self.cli
        if cli is None:
            self._fail("Install Hex first")
            return
        getattr(self, f"_job_{job}")(cli)

    def _job_start(self, cli: HexCli) -> None:
        # History entries are stamped when they're recorded, so this
        # dictation's is never older than this.
        self.started_ms = int(time.time() * 1000)
        result = cli.dictation("start")
        if result.ok:
            self.phase = "recording"
            self.last_error = ""
            self.emit("recording")
        else:
            self._fail(f"Couldn't start dictation: {result.message}")

    def _job_cancel(self, cli: HexCli) -> None:
        cli.dictation("cancel")
        if self.phase == "recording":
            self.phase = "idle"
            self.emit("cancelled")

    def _job_toggle(self, cli: HexCli) -> None:
        status = cli.status()
        recording = status.ok and (status.reply.get("capture") or {}).get("state") == "recording"
        if recording or self.phase == "recording":
            self._job_stop(cli)
        else:
            self._job_start(cli)

    def _job_stop(self, cli: HexCli) -> None:
        if self.config["output"] == "type":
            self.phase = "transcribing"
            self.emit("transcribing")
            result = cli.dictation("stop", print_text=True)
            self.phase = "idle"
            self._finish_typed(result)
        else:
            result = cli.dictation("stop")
            self.phase = "idle"
            self._finish_pasted(result)

    def _finish_pasted(self, result: HexResult) -> None:
        reply = result.reply
        if not result.ok:
            self._fail(f"Couldn't finish dictation: {result.message}")
        elif reply.get("status") != "done" or reply.get("changed") is False \
                or "discard" in str(reply.get("message", "")).lower():
            self.emit("nothing", message=result.message)
        else:
            # Hex transcribes and pastes on its own from here.
            self.emit("transcribing")
            self._queue_report(self.started_ms)

    def _finish_typed(self, result: HexResult) -> None:
        text = transcript_text(result.reply).strip()
        if result.code == EXIT_NO_SPEECH or (result.ok and not text):
            self.emit("nothing", message="No speech heard")
            return
        if not result.ok:
            self._fail(f"Transcription failed: {result.message}")
            return
        try:
            dropped = self._type_with_ending(text)
        except OSError as error:
            self._fail(f"Couldn't type the text: {error.strerror or error}")
            return
        self.last_text = text
        self.emit("done", text=text, dropped=dropped)

    def _queue_report(self, since_ms: int) -> None:
        """Report a paste once Hex has made it, after any still waiting:
        one reporter takes them in order, so a dictation started while the
        previous one is transcribing can't take its History entry."""
        with self.lock:
            if self.reporter is None or not self.reporter.is_alive():
                self.reporter = threading.Thread(target=self._report_loop, name="hexdeck-report", daemon=True)
                self.reporter.start()
        self.reports.put(since_ms)

    def _report_loop(self) -> None:
        while True:
            since_ms = self.reports.get()
            if since_ms is None or self.stopping.is_set():
                return
            try:
                self._report_pasted(since_ms)
            except Exception:  # pragma: no cover - keep reporting
                logger.exception("Reporting a paste failed")

    def _report_pasted(self, since_ms: int = 0) -> None:
        """Wait for Hex's paste, then type the ending and show what it
        pasted: this dictation's History entry, as soon as Hex writes it
        (so the ending lands before Hex pastes a dictation that followed)."""
        cli = self.cli
        if cli is None:
            return
        entry = self._await_entry(cli, since_ms)
        if entry is None:
            # Nothing is known to be in: no text follows (Enter still does,
            # as before), and Paste again asks Hex for its last text.
            entry = {}
            self.last_text = ""
        else:
            self.reported.append(entry_key(entry))
        text = entry_text(entry)
        if text:
            self.last_text = text
        # A "send" entry is one Hex already pressed Return after.
        if entry.get("kind") != "send":
            self._end_paste(text)
        self.emit("done", text=text)

    def _await_entry(self, cli: HexCli, since_ms: int) -> Optional[dict]:
        """This dictation's History entry, once Hex has written it; ``None``
        when Hex has gone idle for ``HISTORY_GRACE`` without one. A Hex
        whose entries carry no stamp gets its newest entry once it's idle."""
        deadline = time.monotonic() + REPORT_TIMEOUT
        idle_since: Optional[float] = None
        while not self.stopping.is_set():
            status = cli.status()
            capture = (status.reply.get("capture") or {}) if status.ok else {}
            idle = not status.ok or (capture.get("state") == "idle" and not capture.get("pending_jobs"))
            history = cli.history(HISTORY_DEPTH)
            entries = history_entries(history.reply) if history.ok else []
            entry = pick_entry(entries, since_ms, self.reported)
            if entry is not None:
                return entry
            if idle and entries and entry_stamp(entries[0]) is None:
                return entries[0]
            now = time.monotonic()
            if idle:
                idle_since = now if idle_since is None else idle_since
            else:
                idle_since = None
            if not history.ok and idle:
                return None
            if now >= deadline or (idle_since is not None and now - idle_since >= HISTORY_GRACE):
                return None
            self.stopping.wait(HISTORY_POLL)
        return None

    def _ending(self, text: str) -> tuple[str, bool]:
        """What follows ``text`` (the ``ending`` setting): the characters
        to type after it, and whether Enter is pressed. A space only when
        the text doesn't end in one; nothing after no text but Enter."""
        ending = self.config["ending"]
        if ending == "enter":
            return "", True
        if not text:
            return "", False
        if ending == "space":
            return ("" if text[-1].isspace() else " "), False
        if ending == "custom":
            return self.config["ending_text"], False
        return "", False

    def _type_with_ending(self, text: str) -> int:
        """Type ``text`` and its ending on the virtual keyboard; returns
        the characters it couldn't type."""
        suffix, enter = self._ending(text)
        return self.keyboard.type(text + suffix, enter)

    def _end_paste(self, text: str) -> None:
        """Type the ending after Hex's paste of ``text``."""
        suffix, enter = self._ending(text)
        if not suffix and not enter:
            return
        try:
            # Give Hex's Ctrl+V a moment to land before the ending follows it.
            time.sleep(PASTE_SETTLE)
            self.keyboard.type(suffix, enter)
        except OSError as error:
            self._fail(f"Couldn't type the ending: {error.strerror or error}")

    # -- RPC: state ------------------------------------------------------------

    def get_state(self) -> dict:
        self.refresh_status()
        with self.lock:
            status = self.status
            hex_state = {
                "installed": self.binary is not None,
                "path": self.binary,
                # The running Hex's, which an update leaves behind until
                # the restart; else the program's.
                "version": status.get("app_version") or self.version,
                "running": self.status_code == EXIT_OK,
                "owned": self.service.owned_running,
                "external": self.service.external,
                "service_error": self.service.error,
                "listener": (status.get("listener") or {}).get("status", ""),
                "capture": (status.get("capture") or {}).get("state", ""),
                "model": status.get("model") or {},
                # While model.preparing: "loading" (already downloaded) or
                # "downloading"; empty otherwise.
                "preparation": self.preparation,
                "log": self.service.log_path,
                # What Hex holds in memory, and whether it has an update.
                "memory": status.get("memory_footprint_bytes"),
                "update": status.get("update") or "",
                "updatable": self._updatable(),
            }
        return {
            "version": VERSION,
            "config": self.config.public(),
            "session": {"kind": self.choice.kind, "display": self.choice.display, "reason": self.choice.reason},
            "hex": hex_state,
            "controller": self.reader.snapshot(),
            "install": self.installer.snapshot(),
            "phase": self.phase,
            "last_text": self.last_text,
            "last_error": self.last_error,
            "keyboard_shortcuts": [{"value": value, "label": label} for value, label in KEYBOARD_SHORTCUTS],
        }

    def set_config(self, key: str, value: Any) -> dict:
        stored = self.config.set(key, value)
        if key == "binding":
            self.reader.set_binding(stored)
        if key in ("enabled", "display", "hex_path"):
            threading.Thread(target=self.refresh_session, daemon=True).start()
        if key == "hide_hex_pill" and self.service.owned_running:
            if stored:
                self._apply_game_mode_settings()
            else:
                self._restore_pill()
        return {"ok": True, "key": key, "value": stored}

    # -- RPC: Hex --------------------------------------------------------------

    def _cli_or_raise(self) -> HexCli:
        if self.cli is None:
            raise RuntimeError("Hex isn't installed")
        return self.cli

    @staticmethod
    def _answer(result: HexResult) -> dict:
        if result.ok:
            return {"ok": True, "message": str(result.reply.get("message") or "")}
        return failure(result.message)

    def list_models(self) -> dict:
        result = self._cli_or_raise().models()
        if not result.ok:
            return {**failure(result.message), "models": []}
        models = [fill_in(m) for m in result.reply.get("models") or [] if isinstance(m, dict)]
        return {
            "ok": True,
            "models": [{**m, **language_info(m), **model_facts(m)} for m in models],
            # For the model list: Hex's names for every language, and its
            # picks per language.
            "language_names": dict(LANGUAGE_NAMES),
            "recommendations": all_recommendations([m.get("id") for m in models]),
            "disk_free": self._disk_free(),
        }

    def _disk_free(self) -> Optional[int]:
        """Free bytes where Hex keeps its models (the user's home)."""
        try:
            return shutil.disk_usage(self.account.home).free
        except OSError:
            return None

    def _find_model(self, model_id: str) -> Optional[dict]:
        return next((m for m in self.list_models()["models"] if m.get("id") == model_id), None)

    def remove_model(self, model_id: str) -> dict:
        """Delete a downloaded model's files (see ``model_files``)."""
        cli = self._cli_or_raise()
        model = self._find_model(model_id)
        if model is None:
            return failure(f"Hex has no model {model_id}")
        name = model.get("name") or model_id
        kept = self._why_kept(model, name)
        if kept:
            return failure(kept)
        if model_id.startswith("custom-") or model.get("source") == "imported":
            answer = self._answer(cli.remove_import(model_id))
        else:
            answer = self._delete_download(cli, model_id)
        if answer["ok"]:
            logger.info("removed model %s", model_id)
            answer["message"] = f"Deleted {name}"
        return answer

    def _why_kept(self, model: dict, name: str) -> str:
        """Why a model mustn't be deleted now; empty when it can be."""
        if not model.get("installed"):
            return f"{name} isn't downloaded"
        self.refresh_status(force=True)
        with self.lock:
            report = dict(self.status.get("model") or {})
        fallback = report.get("fallback") if isinstance(report.get("fallback"), dict) else {}
        if model.get("selected") or model["id"] in (report.get("id"), fallback.get("id")):
            return f"{name} is the model Hex uses. Choose another one first."
        if report.get("preparing"):
            if self.preparation == "loading":
                return "Hex is loading a model. Try again when it's ready."
            return "A model download is in progress. Try again when it finishes."
        source = str(model.get("source") or "")
        if source.startswith("found"):
            return f"{name} belongs to another app ({source[6:].strip()}); HexDeck leaves it alone"
        return ""

    @staticmethod
    def _delete_download(cli: HexCli, model_id: str) -> dict:
        status = cli.model_status(model_id)
        if not status.ok:
            return failure(status.message)
        found = model_file(status.reply)
        if found is None:
            return failure("Hex didn't say where the model is")
        _installed, path = found
        try:
            remove_model_files(path, cli.account.home)
        except RemoveError as error:
            return failure(str(error))
        return {"ok": True}

    def select_model(self, model_id: str, language: str = "") -> dict:
        cli = self._cli_or_raise()
        model = self._find_model(model_id)
        if model is None:
            return failure(f"Hex has no model {model_id}")
        installed = bool(model.get("installed"))
        result = cli.use_model(model_id, language) if installed else cli.install_model(model_id, language)
        self.refresh_status(force=True)
        return {**self._answer(result), "downloading": not installed}

    def cancel_model_download(self) -> dict:
        self.download_cancelled = True
        return self._answer(self._cli_or_raise().cancel_model())

    def get_hex_settings(self) -> dict:
        """The Hex settings the panel shows, with the choices Hex offers for
        each (``hex settings list``); a Hex without the list answers one
        key at a time, without choices. A setting Hex lists as unavailable
        here (``available: false``) stays ``None``, so the panel hides it."""
        cli = self._cli_or_raise()
        values: dict = dict.fromkeys(HEX_SETTINGS)
        choices: dict = {}
        listed = cli.list_settings()
        entries = listed.reply.get("settings") if listed.ok else None
        if isinstance(entries, list) and entries:
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("key") not in values:
                    continue
                if entry.get("available") is False:
                    continue
                values[entry["key"]] = entry.get("value")
                found = setting_choices(entry)
                if found:
                    choices[entry["key"]] = found
        else:
            for key in HEX_SETTINGS:
                result = cli.get_setting(key)
                values[key] = setting_value(result.reply, key) if result.ok else None
        return {"ok": True, "settings": values, "choices": choices}

    def set_hex_setting(self, key: str, value: str) -> dict:
        if key not in HEX_SETTINGS:
            return failure(f"HexDeck doesn't change {key}")
        return self._answer(self._cli_or_raise().set_setting(key, value))

    def paste_last(self) -> dict:
        """Insert the last dictation again: Hex's Paste Last, or, in typing
        mode, the virtual keyboard."""
        if self.config["output"] == "type":
            if not self.last_text:
                return failure("Nothing has been dictated yet")
            try:
                self._type_with_ending(self.last_text)
            except OSError as error:
                return failure(f"Couldn't type the text: {error.strerror or error}")
            return {"ok": True}
        cli = self._cli_or_raise()
        answer = self._answer(cli.paste_last())
        if answer["ok"]:
            self._end_paste(self.last_text or self._newest_text(cli))
        return answer

    def _newest_text(self, cli: HexCli) -> str:
        """The newest History entry's text: what Hex's Paste Last inserts
        when HexDeck didn't see the last dictation (a restart since, or an
        entry that came too late)."""
        history = cli.history(1)
        entries = history_entries(history.reply) if history.ok else []
        return entry_text(entries[0]) if entries else ""

    # -- RPC: vocabulary -------------------------------------------------------

    def get_vocabulary(self) -> dict:
        result = self._cli_or_raise().vocabulary()
        if not result.ok:
            return {**failure(result.message), "terms": []}
        terms = [entry["term"] for entry in result.reply.get("entries") or []
                 if isinstance(entry, dict) and isinstance(entry.get("term"), str)]
        return {"ok": True, "terms": terms}

    def add_vocabulary(self, term: str) -> dict:
        return self._change_vocabulary(HexCli.add_vocabulary, term)

    def remove_vocabulary(self, term: str) -> dict:
        return self._change_vocabulary(HexCli.remove_vocabulary, term)

    def _change_vocabulary(self, change: Callable[[HexCli, str], HexResult], term: str) -> dict:
        term = " ".join(term.split()) if isinstance(term, str) else ""
        if not 1 <= len(term) <= 80:
            return failure("A vocabulary term is 1 to 80 characters")
        if term.startswith("-"):
            return failure("A vocabulary term can't start with a dash")
        return self._answer(change(self._cli_or_raise(), term))

    # -- RPC: install and service ----------------------------------------------

    def install_hex(self) -> dict:
        if not self.installer.start():
            return failure("An install is already running")
        return {"ok": True}

    def _updatable(self) -> bool:
        """Whether ``update_hex`` can bring a newer Hex: one is out, and the
        Hex in use is one HexDeck runs from the path its installer writes."""
        return self.status.get("update") == "available" and self.service.owned_running \
            and self.binary == self.installer.destination

    def update_hex(self) -> dict:
        """Update Hex. One HexDeck installed is a single file, which Hex sees
        updates for but never replaces: install the new one over it, and
        restart Hex when it's in (``_after_install``). Hex's own installer
        makes the path a link to a version folder; there Hex has already
        put the update in place, and only a restart is missing."""
        if not self._updatable():
            return failure("There is no Hex update to install")
        if os.path.islink(self.installer.destination):
            return self.restart_hex()
        # Stay on the channel this Hex came from.
        channel = "dev" if "-dev" in (self.version or "") else ""
        if not self.installer.start(channel):
            return failure("An install is already running")
        return {"ok": True}

    def _after_install(self) -> None:
        """Run the Hex just installed, in place of the one still running,
        once a dictation in progress is done."""
        if not self.service.owned_running:
            self.refresh_session()
            return
        deadline = time.monotonic() + UPDATE_WAIT
        while self.phase != "idle" and time.monotonic() < deadline:
            if self.stopping.wait(0.5):
                return
        self.restart_hex()

    def _on_install_change(self) -> None:
        snapshot = self.installer.snapshot()
        if snapshot["state"] == "done":
            self.emit("installed", version=snapshot["version"])
            threading.Thread(target=self._after_install, daemon=True).start()
        elif snapshot["state"] == "failed":
            self._fail(snapshot["error"])

    def take_over_hex(self) -> dict:
        """Quit a Hex HexDeck didn't start and run one on Game Mode's display."""
        if self.binary is None or self.choice.kind != "gamescope" or not self.choice.display:
            return failure("Only available in Game Mode with Hex installed")
        ok = self.service.take_over(HexCli(self.account, self.binary, self.choice.display))
        if ok:
            self._apply_game_mode_settings()
        self.cli = self.service.cli
        self.refresh_status(force=True)
        return {"ok": ok, "error": self.service.error}

    def restart_hex(self) -> dict:
        self._restore_pill()
        self.service.stop()
        self.service.budget.reset()
        self.refresh_session()
        return {"ok": self.status_code == EXIT_OK, "error": self.service.error}

    def test_dictation(self, seconds: float = 4.0) -> dict:
        """Record for ``seconds`` and return the transcript without pasting."""
        cli = self._cli_or_raise()
        seconds = max(1.0, min(10.0, float(seconds)))
        started = cli.dictation("start")
        if not started.ok:
            return failure(started.message)
        self.emit("recording")
        time.sleep(seconds)
        result = cli.dictation("stop", print_text=True)
        if result.code == EXIT_NO_SPEECH:
            self.emit("nothing", message="No speech heard")
            return {"ok": True, "text": ""}
        if not result.ok:
            return failure(result.message)
        text = transcript_text(result.reply)
        self.last_text = text
        return {"ok": True, "text": text}

    # -- RPC: binding capture --------------------------------------------------

    def start_binding_capture(self) -> dict:
        return self.reader.start_capture()

    def get_binding_capture(self) -> Optional[dict]:
        return self.reader.capture_snapshot()

    def cancel_binding_capture(self) -> None:
        self.reader.cancel_capture()
