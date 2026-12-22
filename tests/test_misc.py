import json
import os

import pytest

from hexdeck.config import DEFAULTS, Config
from hexdeck.hexcli import HexResult, parse_reply, setting_value
from hexdeck.service import RestartBudget
from hexdeck.session import Account, choose_display, parse_server_id, user_environment, x_displays
from hexdeck.typer import KEY_ENTER, KEY_LEFTSHIFT, key_sequence, to_typeable


# -- typer ---------------------------------------------------------------------

def test_typeable_folds_punctuation_and_accents():
    assert to_typeable("It’s “fine” — ok…") == ("It's \"fine\" - ok...", 0)
    assert to_typeable("mañana café") == ("manana cafe", 0)
    assert to_typeable("при hi") == (" hi", 3)


def test_newlines_never_press_enter():
    text, _ = to_typeable("one\ntwo")
    assert all(code != KEY_ENTER for code, _ in key_sequence(text))


def test_key_sequence_shifts_capitals_and_presses_enter_on_request():
    events = key_sequence("Hi!", press_enter=True)
    assert events[0] == (KEY_LEFTSHIFT, 1)
    assert events[-2:] == [(KEY_ENTER, 1), (KEY_ENTER, 0)]
    presses = [code for code, value in events if value == 1]
    assert presses.count(KEY_LEFTSHIFT) == 2


# -- config --------------------------------------------------------------------

def test_config_round_trip_and_validation(tmp_path):
    path = tmp_path / "settings.json"
    config = Config(str(path))
    assert config["binding"] == DEFAULTS["binding"]
    config.set("binding", ["R5", "L5"])
    config.set("output", "type")
    with pytest.raises(ValueError):
        config.set("output", "shout")
    with pytest.raises(ValueError):
        config.set("display", "localhost:0")
    again = Config(str(path))
    assert again["binding"] == ["L5", "R5"]
    assert again["output"] == "type"


def test_config_ignores_bad_saved_values(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"binding": ["Nope"], "trigger_mode": "toggle", "junk": 1}))
    config = Config(str(path))
    assert config["binding"] == DEFAULTS["binding"]
    assert config["trigger_mode"] == "toggle"


def test_ending_replaces_press_enter(tmp_path):
    path = tmp_path / "settings.json"
    assert Config(str(path))["ending"] == "space"
    path.write_text(json.dumps({"press_enter": True}))
    assert Config(str(path))["ending"] == "enter"
    path.write_text(json.dumps({"press_enter": False}))
    config = Config(str(path))
    assert config["ending"] == "space"
    assert "press_enter" not in config.values
    path.write_text(json.dumps({"press_enter": True, "ending": "custom"}))
    assert Config(str(path))["ending"] == "custom"


def test_a_custom_ending_must_be_typeable(tmp_path):
    config = Config(str(tmp_path / "settings.json"))
    assert config.set("ending_text", ", ") == ", "
    for bad in ("ещё", "café", "x" * 41, 5):
        with pytest.raises(ValueError):
            config.set("ending_text", bad)


# -- hex CLI parsing ------------------------------------------------------------

def test_parse_reply_tolerates_log_lines():
    assert parse_reply('{"version": 4, "status": "done"}')["status"] == "done"
    assert parse_reply('warning: something\n{"status": "models", "models": []}')["status"] == "models"
    assert parse_reply("hex 3.4.0") == {"message": "hex 3.4.0"}
    assert parse_reply("") == {}


def test_result_messages():
    assert HexResult(3).message == "Hex isn't running"
    assert HexResult(1, {"message": "Busy"}).message == "Busy"
    assert HexResult(1, {}, "error: boom\n").message == "error: boom"


def test_setting_value():
    reply = {"status": "settings", "settings": [{"key": "sound_effects", "value": True}]}
    assert setting_value(reply, "sound_effects") is True
    assert setting_value(reply, "dictation_hotkey") is None


# -- session -------------------------------------------------------------------

ACCOUNT = Account("deck", 1000, 1000, "/home/deck")


def test_user_environment_pins_hex_to_x11():
    env = user_environment(ACCOUNT, ":1")
    assert env["DISPLAY"] == ":1"
    assert env["XDG_SESSION_TYPE"] == "x11"
    assert "WAYLAND_DISPLAY" not in env
    assert env["XDG_RUNTIME_DIR"] == "/run/user/1000"
    assert env["HOME"] == "/home/deck"


def test_server_id_parsing():
    assert parse_server_id("GAMESCOPE_XWAYLAND_SERVER_ID(CARDINAL) = 0\n") == 0
    assert parse_server_id("GAMESCOPE_XWAYLAND_SERVER_ID:  not found.") is None
    assert parse_server_id(None) is None


def test_choose_display_prefers_gamescope_server_zero():
    ids = {":0": "X(CARDINAL) = 1", ":1": "X(CARDINAL) = 0"}
    choice = choose_display("auto", [":0", ":1"], True, ids.get)
    assert (choice.display, choice.kind) == (":1", "gamescope")


def test_choose_display_falls_back_without_xprop():
    choice = choose_display("auto", [":0", ":1"], True, lambda _display: None)
    assert choice.display == ":1"


def test_choose_display_in_desktop_mode():
    choice = choose_display("auto", [":0"], False, lambda _display: None)
    assert (choice.display, choice.kind) == (":0", "desktop")


def test_choose_display_override():
    choice = choose_display(":2", [":0", ":1"], True, lambda _display: None)
    assert (choice.display, choice.kind) == (":2", "gamescope")


def test_x_displays(tmp_path):
    for name in ("X1", "X0", "X10", "Xfoo"):
        (tmp_path / name).write_text("")
    assert x_displays(str(tmp_path)) == [":0", ":1", ":10"]


# -- service -------------------------------------------------------------------

def test_restart_budget():
    now = [0.0]
    budget = RestartBudget(limit=2, window=10, clock=lambda: now[0])
    assert budget.allow() and budget.allow()
    assert not budget.allow()
    now[0] = 11
    assert budget.allow()


def test_remove_model_files_stays_in_home(tmp_path):
    import pytest
    from hexdeck.model_files import RemoveError, remove_model_files
    home = tmp_path / "home"
    home.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "m.gguf").write_text("x")
    with pytest.raises(RemoveError):
        remove_model_files(str(outside / "m.gguf"), str(home))
    with pytest.raises(RemoveError):
        remove_model_files(str(home / "notes.txt"), str(home))
    with pytest.raises(RemoveError):
        remove_model_files("relative.gguf", str(home))
    assert (outside / "m.gguf").exists()


def test_model_file_parses_hex_model_status():
    from hexdeck.hexcli import model_file
    assert model_file({"message": "installed\tverified\tParakeet v3\t/h/.local/share/hex/models/p.gguf"}) == \
        (True, "/h/.local/share/hex/models/p.gguf")
    assert model_file({"message": "missing\tunverified\tX\t/a b/x.gguf"}) == (False, "/a b/x.gguf")
    assert model_file({"message": "nonsense"}) is None


def hex_catalog():
    """Hex 3.8's own ``model list`` reply, by id."""
    with open(os.path.join(os.path.dirname(__file__), "..", "dev", "hex-models.json")) as stream:
        return {model["id"]: model for model in json.load(stream)}


def test_the_table_for_older_hex_matches_what_hex_says_now():
    from hexdeck.older_hex import FIELDS, MODELS, fill_in
    catalog = hex_catalog()
    for model_id, model in catalog.items():
        assert MODELS[model_id] == tuple(model[name] for name in FIELDS), model_id
        bare = {key: value for key, value in model.items() if key not in FIELDS}
        assert fill_in(bare) == model
    # What Hex says stands, and a model the table doesn't know stays as is.
    assert fill_in({"id": "parakeet_v3", "realtime": 40.0})["realtime"] == 40.0
    assert fill_in({"id": "custom-1", "realtime": None}) == {"id": "custom-1", "realtime": None}


def test_language_info_for_an_unknown_model():
    from hexdeck.languages import language_info
    assert language_info({"id": "custom-1", "languages": ["en", "de"]}) == \
        {"language_mode": "choice", "detects_language": None, "language_choices": ["en", "de"],
         "supported_languages": ["en", "de"]}
    assert language_info({"id": "custom-2", "languages": ["en"]})["language_mode"] == "fixed"


def test_whisper_offers_the_languages_hex_lists_in_hex_order():
    from hexdeck.languages import LANGUAGE_NAMES, LISTED_CODES, language_info
    whisper = language_info(hex_catalog()["whisper_large_v3_turbo"])
    assert whisper["supported_languages"] == list(LISTED_CODES) and len(LISTED_CODES) == 45
    assert LISTED_CODES[-3:] == ("km", "az", "ca")  # Hex 3.6 lists them
    assert whisper["language_choices"] == ["auto"] + list(LISTED_CODES)
    # Parakeet v3 hears the language itself, but still says which it knows.
    parakeet = language_info({**hex_catalog()["parakeet_v3"], "languages": ["de", "en", "ru", "auto"]})
    assert parakeet["language_choices"] == ["auto"]
    assert parakeet["supported_languages"] == ["en", "de", "ru"]
    # Fluid Speech Pro, like v3, has no language input (Hex 3.6).
    assert language_info(hex_catalog()["fluid_speech_pro"])["language_mode"] == "automatic"
    assert language_info(hex_catalog()["kb_whisper_medium"])["language_mode"] == "fixed"
    # An import's unlisted language comes after the listed ones.
    assert language_info({"id": "custom-3", "languages": ["nn", "en"]})["supported_languages"] == ["en", "nn"]
    assert LANGUAGE_NAMES["zh"] == "Mandarin Chinese"
    assert LANGUAGE_NAMES["nn"] == "Norwegian Nynorsk"
    assert LANGUAGE_NAMES["nb"] == "Norwegian Bokmål"


def test_model_facts_give_deck_waits():
    from hexdeck.catalog import BLURBS, model_facts
    facts = {model_id: model_facts(model) for model_id, model in hex_catalog().items()}
    assert {model_id: fact["wait"] for model_id, fact in facts.items()} == {
        # Timed on a Deck.
        "parakeet_v3": "1–2 s wait", "orukeet": "1–2 s wait", "qwen3_asr06_b": "2–3 s wait",
        "whisper_large_v3_turbo": "5–10 s wait",
        # Scaled from Hex's figures by family.
        "parakeet_v2": "1 s wait", "fluid_speech_pro": "1–2 s wait", "underdog_bark_3_pro": "1–2 s wait",
        "underdog_bark_3_clean": "1–2 s wait", "gigaam_v3": "1–2 s wait", "granite_speech_5": "1–3 s wait",
        "qwen3_asr_1_7b": "3–5 s wait", "qwencleo_asr_1_7b": "3–5 s wait",
        "ivrit_whisper_large_v3_turbo": "5–10 s wait",
        "nb_whisper_medium": "6–11 s wait", "kb_whisper_medium": "6–11 s wait",
        # From Hex's integrated-Radeon figures.
        "cohere_transcribe": "4–7 s wait", "cohere_transcribe_2": "3–6 s wait",
        "cohere_transcribe_2_nano": "1–2 s wait",
        # They write while you talk.
        "parakeet_unified_en": "No wait", "nemotron_3_5_asr": "No wait",
    }
    assert facts["parakeet_unified_en"]["wait_seconds"] == 0.0
    assert facts["whisper_large_v3_turbo"]["wait_seconds"] == 10.0
    # Every model Hex lists has its line.
    assert all(fact["description"] for fact in facts.values()), BLURBS.keys() ^ facts.keys()
    # A model HexDeck has never heard of still gets a wait from Hex's figures.
    assert model_facts({"id": "new", "realtime": 72.0, "architecture": "parakeet"})["wait"] == "Under 1 s wait"
    assert model_facts({"id": "custom-1", "streams": True})["wait"] == "No wait"
    for unknown in ({}, {"realtime": None, "architecture": "whisper"}, {"realtime": 50.0, "architecture": "new"}):
        assert model_facts({"id": "custom-1", **unknown}) == {"description": "", "wait": None, "wait_seconds": None}


def test_recommendations_put_the_language_model_first():
    from hexdeck.catalog import BLURBS, all_recommendations, model_facts, recommendations
    parakeet = [["parakeet_v3", "recommended"], ["orukeet", "most_accurate"]]
    assert recommendations("auto") == parakeet
    assert recommendations("en") == [["parakeet_unified_en", "recommended"],
                                     ["cohere_transcribe_2", "most_accurate"]]
    # A model made for the language first, then a Parakeet that knows it.
    assert recommendations("ru") == [["gigaam_v3", "recommended"], ["orukeet", "most_languages"]]
    assert recommendations("sv") == [["kb_whisper_medium", "recommended"], ["orukeet", "fastest"]]
    assert recommendations("el") == [["cohere_transcribe_2", "recommended"], ["parakeet_v3", "fastest"]]
    assert recommendations("no") == [["nb_whisper_medium", "recommended"]]
    assert recommendations("he") == [["ivrit_whisper_large_v3_turbo", "recommended"]]
    assert recommendations("zh") == [["qwen3_asr06_b", "recommended"], ["qwen3_asr_1_7b", "most_accurate"]]
    assert recommendations("ko") == recommendations("yue") == [["qwen3_asr06_b", "recommended"]]
    assert recommendations("ja") == [["granite_speech_5", "recommended"], ["qwen3_asr06_b", "vocabulary"]]
    # No model of its own: Parakeet v3 and Orukeet, without Orukeet where
    # it makes more mistakes than v3.
    for code in ("de", "es", "it", "pl", "fi", "da", "mt", "uk"):
        assert recommendations(code) == parakeet, code
    assert recommendations("fr") == [["parakeet_v3", "recommended"]]
    assert recommendations("th") == [["qwen3_asr06_b", "recommended"]]  # Qwen's languages
    # Whisper only where nothing faster knows the language (or Hex sends it there).
    assert recommendations("bn") == [["whisper_large_v3_turbo", "recommended"]]
    # Hex sends these to Whisper (Qwen makes more mistakes in them); Qwen is the quick choice.
    assert recommendations("tr") == [["whisper_large_v3_turbo", "recommended"], ["qwen3_asr06_b", "fastest"]]
    whisper_only = {"bn", "km", "az", "ca", "tr", "ms", "fil", "fa", "mk"}
    catalog = hex_catalog()
    waits = {model_id: model_facts(model)["wait_seconds"] for model_id, model in catalog.items()}
    picks = all_recommendations(catalog)
    assert len(picks) == 46
    for code, choices in picks.items():
        ids = [model for model, _ in choices]
        assert ("whisper_large_v3_turbo" in ids) == (code in whisper_only), code
        assert len(set(ids)) == len(ids), code
        assert all(model in BLURBS and model in catalog for model in ids), code
        # Fastest is true: faster on the Deck than the first pick.
        for model, badge in choices:
            if badge == "fastest":
                assert waits[model] < waits[ids[0]], code
    # A Hex before 3.7 has the first Cohere Transcribe only.
    older = all_recommendations(set(catalog) - {"cohere_transcribe_2"})
    assert older["el"] == [["cohere_transcribe", "recommended"], ["parakeet_v3", "fastest"]]
    assert older["en"][1] == ["cohere_transcribe", "most_accurate"] and older["ru"] == picks["ru"]
