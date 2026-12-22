"""Hex's control CLI, run as the desktop user.

Every Hex control command takes ``--json`` and answers a versioned
``ControlResponse`` on stdout with a stable exit code (Hex's docs/cli.md):

    0 done, or nothing to change       1 refused or failed
    2 usage error                      3 Hex isn't running
    4 no speech (``--print`` commands)

HexDeck never talks to Hex's local API directly; the CLI is Hex's supported
contract and keeps working across Hex's wire-format versions.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Optional

from .session import Account, process_identity, user_environment

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NOT_RUNNING = 3
EXIT_NO_SPEECH = 4


@dataclass
class HexResult:
    code: int
    reply: dict = field(default_factory=dict)
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.code == EXIT_OK

    @property
    def message(self) -> str:
        """The most useful human-readable explanation of the reply."""
        text = self.reply.get("message")
        if text:
            return str(text)
        if self.code == EXIT_NOT_RUNNING:
            return "Hex isn't running"
        if self.code == EXIT_NO_SPEECH:
            return "No speech heard"
        return self.stderr.strip().splitlines()[-1] if self.stderr.strip() else f"hex exited {self.code}"


def parse_reply(stdout: str) -> dict:
    """The JSON reply, tolerating log lines before it."""
    stdout = stdout.strip()
    if not stdout:
        return {}
    try:
        value = json.loads(stdout)
        return value if isinstance(value, dict) else {"value": value}
    except ValueError:
        pass
    # Take the last line that parses as an object.
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    return value
            except ValueError:
                continue
    return {"message": stdout.splitlines()[-1]}


def candidate_paths(account: Account, configured: str = "") -> list[str]:
    """Where Hex may be, best first."""
    paths = [
        os.path.expanduser(configured),
        os.path.join(account.home, ".local", "bin", "hex"),
        "/usr/bin/hex",
        "/usr/local/bin/hex",
        shutil.which("hex", path=user_environment(account)["PATH"]),
    ]
    return list(dict.fromkeys(path for path in paths if path))


def find_hex(account: Account, configured: str = "") -> Optional[str]:
    for path in candidate_paths(account, configured):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


class HexCli:
    """Runs ``hex <args> --json`` as the desktop user."""

    def __init__(self, account: Account, binary: str, display: Optional[str] = None):
        self.account = account
        self.binary = binary
        self.display = display

    def environment(self) -> dict:
        return user_environment(self.account, self.display)

    def run(self, *args: str, timeout: float = 20.0, json_flag: bool = True) -> HexResult:
        argv = [self.binary, *args]
        if json_flag:
            argv.append("--json")
        try:
            completed = subprocess.run(
                argv,
                env=self.environment(),
                cwd=self.account.home,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                **process_identity(self.account),
            )
        except subprocess.TimeoutExpired:
            return HexResult(EXIT_FAILED, {"message": f"hex {args[0] if args else ''} timed out"})
        except OSError as error:
            return HexResult(EXIT_FAILED, {"message": f"Could not run Hex: {error.strerror or error}"})
        return HexResult(completed.returncode, parse_reply(completed.stdout), completed.stderr)

    # -- Convenience wrappers ------------------------------------------------

    def version(self) -> Optional[str]:
        result = self.run("--version", timeout=5, json_flag=False)
        if not result.ok:
            return None
        text = result.reply.get("message", "")
        return text.split()[-1] if text else None

    def status(self) -> HexResult:
        return self.run("status", timeout=5)

    def dictation(self, action: str, print_text: bool = False) -> HexResult:
        args = ["dictation", action]
        if print_text:
            args.append("--print")
        # ``stop --print`` waits up to 60 s for the transcript; Hex's own CLI
        # waits 70 s.
        return self.run(*args, timeout=75 if print_text else 20)

    def models(self) -> HexResult:
        return self.run("model", "list", timeout=20)

    def use_model(self, model_id: str, language: str = "") -> HexResult:
        return self._choose_model("use", model_id, language)

    def install_model(self, model_id: str, language: str = "") -> HexResult:
        return self._choose_model("install", model_id, language)

    def _choose_model(self, action: str, model_id: str, language: str) -> HexResult:
        args = ["--language", language] if language else []
        return self.run("model", action, model_id, *args, timeout=30)

    def cancel_model(self) -> HexResult:
        return self.run("model", "cancel", timeout=10)

    def model_status(self, model_id: str) -> HexResult:
        """``hex model status <id>``, a local tool on Linux with no ``--json``:
        one line, ``installed|missing <tab> verified|unverified <tab> name
        <tab> path``. The reply's ``message`` holds that line."""
        return self.run("model", "status", model_id, timeout=20, json_flag=False)

    def remove_import(self, model_id: str) -> HexResult:
        """``hex model remove <id>`` for Hex's copy of an import, which also
        forgets it. A download goes through ``model_files`` instead."""
        return self.run("model", "remove", model_id, timeout=20, json_flag=False)

    def get_setting(self, key: str) -> HexResult:
        return self.run("settings", "get", key, timeout=10)

    def set_setting(self, key: str, value: str) -> HexResult:
        return self.run("settings", "set", key, value, timeout=10)

    def list_settings(self) -> HexResult:
        """Every setting, with its ``choices`` where it has them."""
        return self.run("settings", "list", timeout=10)

    def paste_last(self) -> HexResult:
        return self.run("paste-last", timeout=20)

    def history(self, limit: int) -> HexResult:
        return self.run("history", "--limit", str(limit), timeout=10)

    def vocabulary(self) -> HexResult:
        return self.run("vocabulary", "list", timeout=10)

    def add_vocabulary(self, term: str) -> HexResult:
        return self.run("vocabulary", "add", term, timeout=10)

    def remove_vocabulary(self, term: str) -> HexResult:
        return self.run("vocabulary", "remove", term, timeout=10)

    def quit(self) -> HexResult:
        return self.run("quit", "--force", timeout=20)


def model_file(reply: dict) -> Optional[tuple]:
    """``(installed, path)`` from a ``model status`` reply, or ``None``."""
    line = str(reply.get("message", "")).strip()
    parts = line.split("\t")
    if len(parts) < 4 or parts[0] not in ("installed", "missing"):
        return None
    return parts[0] == "installed", "\t".join(parts[3:])


def setting_choices(entry: dict) -> list:
    """A setting's ``choices`` as ``{"value", "label"}`` pairs; Hex lists
    them as plain values or as objects."""
    choices = []
    for choice in entry.get("choices") or []:
        if isinstance(choice, dict):
            value = choice.get("value", choice.get("id"))
            label = choice.get("label") or choice.get("name") or value
        else:
            value = label = choice
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            choices.append({"value": str(value), "label": str(label)})
    return choices


def setting_value(reply: dict, key: str):
    """A setting's value from a ``settings`` reply, or ``None``."""
    for entry in reply.get("settings", []) or []:
        if isinstance(entry, dict) and entry.get("key") == key:
            return entry.get("value")
    return None
