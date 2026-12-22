import os
import shutil
import stat
import sys
import time

import pytest

from hexdeck import core as core_module
from hexdeck.core import HexDeck, entry_text, history_entries, pick_entry
from hexdeck.hexcli import HexCli
from hexdeck.service import HexService
from hexdeck.session import Account, DisplayChoice

FAKE = os.path.join(os.path.dirname(__file__), "fake_hex.py")


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    binary = home / ".local" / "bin" / "hex"
    binary.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    yield home
    pid = home / "service.pid"
    if pid.exists():
        pid.unlink()


@pytest.fixture
def account(home):
    return Account(os.environ.get("USER", "me"), os.getuid(), os.getgid(), str(home))


def calls(home):
    path = home / "calls.log"
    return path.read_text().splitlines() if path.exists() else []


class FakeKeyboard:
    def __init__(self):
        self.typed = []

    def type(self, text, press_enter=False):
        self.typed.append((text, press_enter))
        return 0

    def close(self):
        pass


@pytest.fixture
def deck(tmp_path, account, monkeypatch):
    events = []
    monkeypatch.setattr(core_module, "detect_display",
                        lambda _account, _override: DisplayChoice(":1", "gamescope", "test"))
    deck = HexDeck(str(tmp_path / "settings"), str(tmp_path / "logs"),
                   emit=lambda _name, payload: events.append(payload), account=account)
    deck.keyboard = FakeKeyboard()
    deck.events = events
    yield deck
    deck.service.stop()


def drain(deck):
    while not deck.jobs.empty():
        deck._run_job(deck.jobs.get())


def kinds(deck):
    return [event["kind"] for event in deck.events]


def test_service_starts_hex_on_the_gamescope_display_and_hides_the_pill(deck, home):
    deck.refresh_session()
    assert deck.service.owned_running
    assert deck.status_code == 0
    assert "service DISPLAY=:1" in calls(home)
    assert "settings set indicator_position hidden DISPLAY=:1" in calls(home)
    assert deck.config["saved_indicator_position"] == "top"
    deck.stop()
    assert not deck.service.owned_running
    assert "settings set indicator_position top DISPLAY=:1" in calls(home)


def test_uses_an_already_running_hex(account, home, tmp_path):
    first = HexService(account, str(tmp_path / "a.log"))
    assert first.start(HexCli(account, str(home / ".local/bin/hex"), ":1"))
    second = HexService(account, str(tmp_path / "b.log"))
    assert second.start(HexCli(account, str(home / ".local/bin/hex"), ":1"))
    assert second.external and not second.owned_running
    first.stop()


def test_service_is_restarted_after_a_crash(deck, home):
    deck.refresh_session()
    os.kill(deck.service.process.pid, 9)
    deck.service.process.wait()
    (home / "service.pid").unlink()
    deck.refresh_session()
    assert deck.service.owned_running
    assert calls(home).count("service DISPLAY=:1") == 2


def test_takes_over_when_a_borrowed_hex_goes_away(deck, account, home, tmp_path):
    other = HexService(account, str(tmp_path / "other.log"))
    assert other.start(HexCli(account, str(home / ".local/bin/hex"), ":0"))
    deck.refresh_session()
    assert deck.service.external
    assert "settings set indicator_position hidden DISPLAY=:1" not in calls(home)
    other.stop()
    deck.refresh_session()
    assert deck.service.owned_running and not deck.service.external
    assert "settings set indicator_position hidden DISPLAY=:1" in calls(home)


def test_hold_to_dictate_pastes_through_hex(deck, home):
    deck.refresh_session()
    deck._on_combo("press")
    deck.pressed_at -= 1  # held for a second
    deck._on_combo("release")
    drain(deck)
    assert "dictation start DISPLAY=:1" in calls(home)
    assert "dictation stop DISPLAY=:1" in calls(home)
    assert kinds(deck)[:2] == ["recording", "transcribing"]


def test_a_tap_shorter_than_the_minimum_is_cancelled(deck, home):
    deck.refresh_session()
    deck._on_combo("press")
    deck._on_combo("release")
    drain(deck)
    assert "dictation cancel DISPLAY=:1" in calls(home)
    assert "dictation stop DISPLAY=:1" not in calls(home)


def test_type_mode_types_the_transcript(deck, home):
    deck.refresh_session()
    deck.set_config("output", "type")
    deck.set_config("ending", "enter")
    deck._on_combo("press")
    deck.pressed_at -= 1
    deck._on_combo("release")
    drain(deck)
    assert "dictation stop --print DISPLAY=:1" in calls(home)
    assert deck.keyboard.typed == [("Hello from Hex.", True)]
    assert deck.events[-1]["kind"] == "done"
    assert deck.events[-1]["text"] == "Hello from Hex."


def test_toggle_mode(deck, home):
    deck.refresh_session()
    deck.set_config("trigger_mode", "toggle")
    deck._on_combo("press")
    deck._on_combo("release")
    drain(deck)
    assert deck.phase == "recording"
    deck._on_combo("press")
    drain(deck)
    assert "dictation stop DISPLAY=:1" in calls(home)


def test_disabled_ignores_the_controller(deck, home):
    deck.refresh_session()
    deck.config.set("enabled", False)
    deck._on_combo("press")
    assert deck.jobs.empty()


def test_model_selection_uses_installed_models_and_installs_others(deck, home):
    deck.refresh_session()
    models = deck.list_models()["models"]
    assert [m["id"] for m in models][:2] == ["parakeet_v3", "whisper_large_v3_turbo"]
    assert deck.select_model("parakeet_v3", "de")["ok"]
    assert "model use parakeet_v3 --language de DISPLAY=:1" in calls(home)
    answer = deck.select_model("whisper_large_v3_turbo")
    assert answer["ok"] and answer["downloading"]
    assert "model install whisper_large_v3_turbo DISPLAY=:1" in calls(home)
    assert not deck.select_model("nope")["ok"]


def test_keyboard_shortcut_goes_to_hex(deck, home):
    deck.refresh_session()
    assert deck.set_hex_setting("dictation_hotkey", "f9")["ok"]
    assert deck.get_hex_settings()["settings"]["dictation_hotkey"] == "f9"
    assert not deck.set_hex_setting("history_retention", "off")["ok"]


def test_binding_capture_saves_the_new_binding(deck):
    deck._on_capture({"phase": "captured", "buttons": ["R5"]})
    assert deck.config["binding"] == ["R5"]
    assert deck.reader.detector.binding == {"R5"}


def test_state_snapshot(deck):
    deck.refresh_session()
    state = deck.get_state()
    assert state["hex"]["installed"] and state["hex"]["running"] and state["hex"]["owned"]
    assert state["hex"]["version"] == "3.9.1"
    assert state["hex"]["listener"] == "Listening"
    assert state["session"]["kind"] == "gamescope"


def test_desktop_mode_never_starts_hex(deck, home, monkeypatch):
    monkeypatch.setattr(core_module, "detect_display",
                        lambda _account, _override: DisplayChoice(":0", "desktop", "test"))
    deck.refresh_session()
    assert not deck.service.owned_running
    assert not any(line.startswith("service") for line in calls(home))


def test_history_entries_and_picks():
    assert entry_text(history_entries({"entries": [{"text": "hi"}]})[0]) == "hi"
    assert entry_text(history_entries({"value": ["junk", {"final": "yo"}]})[0]) == "yo"
    assert history_entries({}) == []
    # Hex 3.6's rows, newest first; one recorded before the dictation started
    # is an older one, and the oldest one since is this dictation's.
    rows = history_entries({"entries": [
        {"id": 9, "timestamp_ms": 7000, "kind": "dictation", "final_text": "later"},
        {"id": 8, "timestamp_ms": 5000, "kind": "send", "final_text": "new"},
        {"id": 7, "timestamp_ms": 3000, "kind": "dictation", "final_text": "old"},
    ]})
    assert pick_entry(rows, since_ms=4000)["kind"] == "send"
    assert entry_text(pick_entry(rows, since_ms=4000)) == "new"
    # Claimed by the dictation before: the next one is this dictation's.
    assert entry_text(pick_entry(rows, since_ms=4000, claimed={("id", 8)})) == "later"
    assert pick_entry(rows, since_ms=8000) is None
    # A Hex before 3.6 stamps nothing.
    assert pick_entry([{"text": "hi"}], since_ms=0) is None


def fake_state(home):
    import json
    return json.loads((home / "fake-state.json").read_text())


def write_fake_state(home, **changes):
    import json
    state = fake_state(home)
    state.update(changes)
    (home / "fake-state.json").write_text(json.dumps(state))


def models_by_id(deck):
    return {m["id"]: m for m in deck.list_models()["models"]}


def test_models_say_what_their_language_setting_does(deck):
    deck.refresh_session()
    models = models_by_id(deck)
    # Parakeet v3 hears the language itself: no choice to make.
    assert models["parakeet_v3"]["language_mode"] == "automatic"
    assert models["parakeet_v3"]["language_choices"] == ["auto"]
    # Whisper takes any of Hex's languages, Auto first.
    whisper = models["whisper_large_v3_turbo"]
    assert whisper["language_mode"] == "choice"
    assert whisper["language_choices"][:3] == ["auto", "en", "zh"]
    assert "ru" in whisper["language_choices"] and "*" not in whisper["language_choices"]
    assert models["nemotron_3_5_asr"]["language_choices"] == ["auto", "en", "de", "ru"]
    unified = models["parakeet_unified_en"]
    assert unified["language_mode"] == "fixed" and unified["language_choices"] == ["en"]


def test_models_come_with_hex_picker_facts(deck):
    deck.refresh_session()
    answer = deck.list_models()
    models = {m["id"]: m for m in answer["models"]}
    assert models["parakeet_v3"]["description"].startswith("25 European languages")
    assert models["parakeet_v3"]["supported_languages"] == ["en", "de", "ru"]
    assert models["whisper_large_v3_turbo"]["wait"] == "5–10 s wait"
    assert models["nemotron_3_5_asr"]["wait"] == "No wait"
    assert answer["language_names"]["de"] == "German"
    assert answer["recommendations"]["en"][0] == ["parakeet_unified_en", "recommended"]


def test_an_older_hex_gets_the_same_answers(deck, home):
    deck.refresh_session()
    newer = deck.list_models()
    write_fake_state(home, older=True)
    older = deck.list_models()
    for answer in (newer, older):
        del answer["disk_free"]  # other programs write to the disk
    assert older == newer and older["models"][0]["architecture"] == "parakeet"


def test_auto_language_goes_to_hex(deck, home):
    deck.refresh_session()
    deck.select_model("nemotron_3_5_asr", "")
    assert deck.select_model("nemotron_3_5_asr", "auto")["ok"]
    assert "model use nemotron_3_5_asr --language auto DISPLAY=:1" in calls(home)
    assert deck.get_state()["hex"]["model"]["language"] in ("auto", "en")


def test_remove_model_deletes_its_files(deck, home):
    deck.refresh_session()
    deck.select_model("whisper_large_v3_turbo")  # downloads and switches
    deck.select_model("parakeet_v3")
    folder = home / ".local" / "share" / "hex" / "models"
    (folder / "whisper_large_v3_turbo.gguf.verified.json").write_text("{}")
    (folder / "whisper_large_v3_turbo.gguf.partial").write_text("")
    answer = deck.remove_model("whisper_large_v3_turbo")
    assert answer["ok"], answer
    assert sorted(p.name for p in folder.iterdir()) == ["parakeet_v3.gguf"]
    assert not models_by_id(deck)["whisper_large_v3_turbo"]["installed"]
    # Deleted for good, not moved to a Trash that Game Mode can't empty.
    assert not any(call.startswith("model remove") for call in calls(home))
    # It never creates a lock file of its own.
    assert not (folder / ".download.lock").exists()


def test_remove_model_refuses_the_selected_model_and_missing_ones(deck, home):
    deck.refresh_session()
    assert "Choose another" in deck.remove_model("parakeet_v3")["error"]
    assert (home / ".local" / "share" / "hex" / "models" / "parakeet_v3.gguf").exists()
    assert "isn't downloaded" in deck.remove_model("nemotron_3_5_asr")["error"]
    assert not deck.remove_model("nope")["ok"]


def test_remove_model_waits_for_a_download(deck, home):
    import fcntl
    deck.refresh_session()
    deck.select_model("whisper_large_v3_turbo")
    deck.select_model("parakeet_v3")
    write_fake_state(home, preparing="nemotron_3_5_asr")
    assert "in progress" in deck.remove_model("whisper_large_v3_turbo")["error"]
    write_fake_state(home, preparing=None)
    folder = home / ".local" / "share" / "hex" / "models"
    with open(folder / ".download.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert "in progress" in deck.remove_model("whisper_large_v3_turbo")["error"]
    assert (folder / "whisper_large_v3_turbo.gguf").exists()
    assert deck.remove_model("whisper_large_v3_turbo")["ok"]


def test_remove_model_leaves_other_apps_files_alone(deck, home):
    deck.refresh_session()
    write_fake_state(home, extra_models=[
        {"id": "custom-0123456789abcdef", "name": "Found", "languages": ["en"], "size": "90 MB",
         "installed": True, "selected": False, "source": "found: someone/model@abc1234 (not tested by Hex)"},
        {"id": "custom-fedcba9876543210", "name": "Mine", "languages": ["en"], "size": "90 MB",
         "installed": True, "selected": False, "source": "imported"},
    ])
    assert "another app" in deck.remove_model("custom-0123456789abcdef")["error"]
    assert deck.remove_model("custom-fedcba9876543210")["ok"]
    assert "model remove custom-fedcba9876543210 DISPLAY=:1" in calls(home)


def test_enter_follows_a_paste_when_asked(deck, home):
    deck.refresh_session()
    deck.set_config("ending", "enter")
    deck._report_pasted()
    assert deck.keyboard.typed == [("", True)]
    assert deck.events[-1] == {"kind": "done", "text": "Hello from Hex.", "notify": True}


def dictate(deck):
    deck._job_start(deck.cli)
    deck._job_stop(deck.cli)


def wait_for_done(deck, timeout=10.0):
    deadline = time.monotonic() + timeout
    while "done" not in kinds(deck):
        assert time.monotonic() < deadline, kinds(deck)
        time.sleep(0.05)


def test_a_paste_reports_this_dictations_history_entry(deck, home):
    deck.refresh_session()
    dictate(deck)  # reports in the background
    wait_for_done(deck)
    assert deck.events[-1]["text"] == "Pasted by Hex."
    assert deck.last_text == "Pasted by Hex."


def test_a_paste_never_reports_the_previous_dictation(deck, home, monkeypatch):
    # Hex 3.6 writes History a moment after the paste; until this
    # dictation's entry is there, the newest one is the last dictation's.
    monkeypatch.setattr(core_module, "HISTORY_GRACE", 0.3)
    monkeypatch.setattr(core_module, "HISTORY_POLL", 0.05)
    deck.refresh_session()
    deck.last_text = "An earlier one"
    write_fake_state(home, history_lag=True)
    dictate(deck)
    wait_for_done(deck)
    assert deck.events[-1] == {"kind": "done", "text": "", "notify": True}
    # Not known: Paste again asks Hex for its last text instead.
    assert deck.last_text == ""
    assert sum(line.startswith("history ") for line in calls(home)) >= 2


def test_pastes_are_reported_in_order_as_hex_records_them(deck, home, monkeypatch):
    # Two dictations close together: the first's entry is matched (and its
    # ending typed) while Hex is still busy with the second, which then
    # gets the next entry, not the first's.
    monkeypatch.setattr(core_module, "HISTORY_GRACE", 60.0)
    deck.refresh_session()
    write_fake_state(home, recording=True, history=[
        {"id": 3, "timestamp_ms": 3000, "kind": "dictation", "final_text": "world"},
        {"id": 2, "timestamp_ms": 2000, "kind": "dictation", "final_text": "hello"},
        {"id": 1, "timestamp_ms": 0, "kind": "dictation", "final_text": "before"},
    ])
    started = time.monotonic()
    deck._report_pasted(1000)
    deck._report_pasted(1500)
    assert time.monotonic() - started < 5  # didn't wait for Hex to be idle
    assert [e["text"] for e in deck.events if e["kind"] == "done"] == ["hello", "world"]
    assert deck.keyboard.typed == [(" ", False), (" ", False)]


def test_a_space_follows_a_paste_once_hex_has_recorded_it(deck, home):
    deck.refresh_session()
    last_call_when_typed = []
    record = deck.keyboard.type

    def typing(text, press_enter=False):
        last_call_when_typed.append(calls(home)[-1])
        return record(text, press_enter)

    deck.keyboard.type = typing
    dictate(deck)
    wait_for_done(deck)
    assert deck.keyboard.typed == [(" ", False)]
    # Only after History shows this dictation, which Hex writes after its paste.
    assert last_call_when_typed == ["history --limit 5 DISPLAY=:1"]
    assert deck.events[-1]["text"] == "Pasted by Hex."
    assert deck.last_text == "Pasted by Hex."


@pytest.mark.parametrize("config, hex_state", [
    ({"ending": "enter"}, {}),               # Enter sends the message instead
    ({"ending": "none"}, {}),
    ({}, {"no_speech": True}),               # nothing was pasted
    ({}, {"history_lag": True}),             # no sign the paste landed
    ({}, {"transcript": "Hello there. "}),  # already ends with a space
    ({}, {"sent": True}),                    # Hex pressed Return itself
])
def test_no_space_after_a_paste(deck, home, monkeypatch, config, hex_state):
    monkeypatch.setattr(core_module, "HISTORY_GRACE", 0.3)
    monkeypatch.setattr(core_module, "HISTORY_POLL", 0.05)
    deck.refresh_session()
    for key, value in config.items():
        deck.set_config(key, value)
    write_fake_state(home, **hex_state)
    dictate(deck)
    wait_for_done(deck)
    assert (" ", False) not in deck.keyboard.typed
    assert deck.keyboard.typed == ([("", True)] if config.get("ending") == "enter" else [])


def test_type_mode_types_a_space_after_the_text(deck, home):
    deck.refresh_session()
    deck.set_config("output", "type")
    dictate(deck)
    assert deck.keyboard.typed == [("Hello from Hex. ", False)]
    assert deck.last_text == deck.events[-1]["text"] == "Hello from Hex."
    deck.set_config("ending", "none")
    dictate(deck)
    assert deck.keyboard.typed[-1] == ("Hello from Hex.", False)
    deck.set_config("ending", "space")
    write_fake_state(home, no_speech=True)
    dictate(deck)
    assert len(deck.keyboard.typed) == 2
    assert deck.events[-1]["kind"] == "nothing"


def test_paste_again_uses_hex_or_the_keyboard(deck, home):
    deck.refresh_session()
    assert deck.paste_last()["ok"]
    assert "paste-last DISPLAY=:1" in calls(home)
    # HexDeck hasn't seen a dictation yet: Hex's History says what it pasted.
    assert deck.keyboard.typed == [(" ", False)]
    deck.keyboard.typed.clear()
    deck.set_config("output", "type")
    assert not deck.paste_last()["ok"]  # nothing dictated yet
    deck.last_text = "Once more"
    assert deck.paste_last()["ok"]
    assert deck.keyboard.typed == [("Once more ", False)]  # with the ending


def test_a_finished_download_is_announced(deck, home):
    deck.refresh_session()
    write_fake_state(home, preparing="nemotron_3_5_asr")
    deck.refresh_status(force=True)
    assert "model_ready" not in kinds(deck)
    write_fake_state(home, preparing=None)
    deck.refresh_status(force=True)
    assert kinds(deck).count("model_ready") == 1
    deck.refresh_status(force=True)
    assert kinds(deck).count("model_ready") == 1


def test_a_cancelled_download_is_not_announced(deck, home):
    deck.refresh_session()
    write_fake_state(home, preparing="nemotron_3_5_asr")
    deck.refresh_status(force=True)
    assert deck.cancel_model_download()["ok"]
    deck.refresh_status(force=True)
    assert "model_ready" not in kinds(deck)


def test_a_downloaded_model_is_loading_not_downloading(deck, home):
    deck.refresh_session()
    write_fake_state(home, slow_models=True)
    (home / ".local" / "share" / "hex" / "models" / "whisper_large_v3_turbo.gguf").write_text("gguf")
    answer = deck.select_model("whisper_large_v3_turbo")
    assert answer["ok"] and not answer["downloading"]
    assert "model use whisper_large_v3_turbo DISPLAY=:1" in calls(home)
    state = deck.get_state()["hex"]
    assert state["model"]["preparing"] == "whisper_large_v3_turbo"
    assert state["preparation"] == "loading"
    # Loaded: Hex uses it now.
    write_fake_state(home, preparing=None, model="whisper_large_v3_turbo")
    deck.refresh_status(force=True)
    assert deck.get_state()["hex"]["preparation"] == ""
    assert kinds(deck).count("model_ready") == 1


def test_a_download_turns_to_loading_once_the_file_is_there(deck, home, monkeypatch):
    deck.refresh_session()
    write_fake_state(home, slow_models=True)
    answer = deck.select_model("nemotron_3_5_asr")
    assert answer["ok"] and answer["downloading"]
    assert deck.get_state()["hex"]["preparation"] == "downloading"
    checks = calls(home).count("model status nemotron_3_5_asr DISPLAY=:1")
    # While the bytes grow, the download goes on: no need to look for the file.
    for received in (1000, 2000):
        write_fake_state(home, downloaded_bytes=received)
        deck.refresh_status(force=True)
        assert deck.preparation == "downloading"
    assert calls(home).count("model status nemotron_3_5_asr DISPLAY=:1") == checks
    # The bytes stand still (a stall, or Hex verifying the download), but
    # the file was looked for a moment ago.
    deck.refresh_status(force=True)
    assert deck.get_state()["hex"]["preparation"] == "downloading"
    assert calls(home).count("model status nemotron_3_5_asr DISPLAY=:1") == checks
    monkeypatch.setattr(core_module, "DISK_CHECK_INTERVAL", 0.0)
    (home / ".local" / "share" / "hex" / "models" / "nemotron_3_5_asr.gguf").write_text("gguf")
    deck.refresh_status(force=True)
    assert deck.get_state()["hex"]["preparation"] == "loading"
    assert deck.cancel_model_download()["ok"]
    deck.refresh_status(force=True)
    assert deck.get_state()["hex"]["preparation"] == ""


def test_a_failed_download_is_not_called_a_failed_load(deck, home, monkeypatch):
    monkeypatch.setattr(core_module, "DISK_CHECK_INTERVAL", 0.0)
    deck.refresh_session()
    write_fake_state(home, slow_models=True)
    deck.select_model("nemotron_3_5_asr")
    # Downloaded, so it reads as loading, but Hex's check then fails it.
    (home / ".local" / "share" / "hex" / "models" / "nemotron_3_5_asr.gguf").write_text("gguf")
    deck.refresh_status(force=True)
    assert deck.preparation == "loading"
    write_fake_state(home, preparing=None, model_error="checksum mismatch")
    deck.refresh_status(force=True)
    assert deck.events[-1]["message"] == "Model download failed: checksum mismatch"


def test_hex_settings_come_with_hex_choices(deck, home):
    deck.refresh_session()
    answer = deck.get_hex_settings()
    assert answer["settings"]["microphone"] == "system-default"
    assert answer["settings"]["avoid_bluetooth_microphone"] is True
    assert answer["choices"]["microphone"][1] == {"value": "Steam Deck Microphone", "label": "Steam Deck Microphone"}
    assert [c["value"] for c in answer["choices"]["recording_audio_behavior"]] == ["nothing", "duck", "mute"]
    assert deck.set_hex_setting("recording_audio_behavior", "duck")["ok"]
    assert not deck.set_hex_setting("history_retention", "forever")["ok"]
    # Hex 3.6's text settings.
    assert answer["settings"]["clean_up_what_i_say"] is True
    assert [c["value"] for c in answer["choices"]["chinese_script"]] == \
        ["simplified", "traditional_tw", "traditional_hk"]
    assert deck.set_hex_setting("chinese_script", "traditional_tw")["ok"]
    assert deck.set_hex_setting("clean_up_what_i_say", "off")["ok"]


def test_a_setting_hex_lists_as_unavailable_is_hidden(deck, home):
    deck.refresh_session()
    write_fake_state(home, unavailable=["cjk_spacing"])
    settings = deck.get_hex_settings()["settings"]
    assert settings["cjk_spacing"] is None
    assert settings["clean_up_what_i_say"] is True


def test_vocabulary_round_trip(deck, home):
    deck.refresh_session()
    assert deck.get_vocabulary() == {"ok": True, "terms": []}
    assert deck.add_vocabulary("  Rivia  ")["ok"]
    assert not deck.add_vocabulary("--force")["ok"]
    assert not deck.add_vocabulary("")["ok"]
    assert deck.get_vocabulary()["terms"] == ["Rivia"]
    assert deck.remove_vocabulary("rivia")["ok"]
    assert deck.get_vocabulary()["terms"] == []


def test_state_reports_memory_and_the_model_list_free_space(deck):
    deck.refresh_session()
    assert deck.get_state()["hex"]["memory"] == 412000000
    assert deck.get_state()["config"]["speak_language"] == ""
    assert deck.list_models()["disk_free"] > 0
    assert deck.set_config("speak_language", "de")["value"] == "de"
    with pytest.raises(ValueError):
        deck.set_config("speak_language", "klingon")


def test_a_custom_ending_follows_the_text(deck, home):
    deck.refresh_session()
    deck.set_config("ending", "custom")
    deck.set_config("ending_text", ", ")
    dictate(deck)
    wait_for_done(deck)
    assert deck.keyboard.typed == [(", ", False)]  # after Hex's paste
    deck.set_config("output", "type")
    dictate(deck)
    assert deck.keyboard.typed[-1] == ("Hello from Hex., ", False)
    deck.set_config("ending_text", "")
    dictate(deck)
    assert deck.keyboard.typed[-1] == ("Hello from Hex.", False)


def test_paste_again_ends_like_a_dictation(deck, home):
    deck.refresh_session()
    deck.set_config("output", "type")
    dictate(deck)
    assert deck.paste_last()["ok"]
    assert deck.keyboard.typed[-1] == ("Hello from Hex. ", False)
    deck.set_config("ending", "enter")
    assert deck.paste_last()["ok"]
    assert deck.keyboard.typed[-1] == ("Hello from Hex.", True)


def installs(deck, monkeypatch, home, version="3.9.1"):
    """Stands in for the installer: records the channel it was asked for, and
    replaces the program at once."""
    channels = []

    def start(channel=""):
        channels.append(channel)
        write_fake_state(home, version=version, update="current")
        binary = home / ".local" / "bin" / "hex"
        fresh = binary.with_name("hex.new")
        fresh.write_text(binary.read_text() + "# newer\n")
        fresh.chmod(0o755)
        fresh.replace(binary)
        deck.installer.state, deck.installer.version = "done", version
        deck._on_install_change()
        return True

    monkeypatch.setattr(deck.installer, "start", start)
    return channels


def wait_until(condition, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert condition()


def test_update_installs_the_new_hex_and_restarts_it(deck, home, monkeypatch):
    deck.refresh_session()
    channels = installs(deck, monkeypatch, home)
    assert not deck.get_state()["hex"]["updatable"]
    assert "no Hex update" in deck.update_hex()["error"]

    write_fake_state(home, version="3.6.1", update="available")
    deck.restart_hex()
    state = deck.get_state()["hex"]
    assert state["updatable"] and state["version"] == "3.6.1"
    old = deck.service.process.pid
    deck.phase = "recording"  # the restart waits for this dictation
    assert deck.update_hex()["ok"] and channels == [""]
    time.sleep(0.3)
    assert deck.service.process.pid == old
    deck.refresh_session()  # sees the new program, but the old one still runs
    assert deck.version == "3.9.1" and deck.get_state()["hex"]["version"] == "3.6.1"
    deck.phase = "idle"
    wait_until(lambda: deck.service.owned_running and deck.service.process.pid != old)
    wait_until(lambda: deck.get_state()["hex"]["running"] and deck.get_state()["hex"]["version"] == "3.9.1")
    assert not deck.get_state()["hex"]["updatable"]


def test_update_keeps_a_dev_build_on_its_channel(deck, home, monkeypatch):
    deck.refresh_session()
    write_fake_state(home, version="0.0.0-dev-2339", update="available")
    deck.binary_stamp = None  # read the version again
    channels = installs(deck, monkeypatch, home, "0.0.0-dev-2400")
    deck.refresh_session()
    assert deck.update_hex()["ok"] and channels == ["dev"]
    wait_until(lambda: deck.version == "0.0.0-dev-2400")


def test_update_of_hexs_own_install_only_restarts_it(deck, home, monkeypatch):
    # Hex's installer links ~/.local/bin/hex to a version folder, and Hex
    # switches versions there itself; the link must stay.
    channels = installs(deck, monkeypatch, home)
    link, real = home / ".local" / "bin" / "hex", home / "hex-3.9.1"
    link.rename(real)
    link.symlink_to(real)
    deck.refresh_session()
    write_fake_state(home, update="available")
    deck.refresh_session()
    old = deck.service.process.pid
    assert deck.update_hex()["ok"]
    assert link.is_symlink() and channels == []
    assert deck.service.process.pid != old


def test_a_hex_started_elsewhere_is_not_updated(deck, account, home, tmp_path):
    other = HexService(account, str(tmp_path / "other.log"))
    assert other.start(HexCli(account, str(home / ".local/bin/hex"), ":0"))
    write_fake_state(home, update="available")
    deck.refresh_session()
    assert not deck.get_state()["hex"]["updatable"] and not deck.update_hex()["ok"]
    other.stop()
