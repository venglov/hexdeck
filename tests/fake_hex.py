#!/usr/bin/env python3
"""A stand-in for the ``hex`` executable, driven by files in $HOME.

``hex service`` writes a pid file and sleeps; every other command answers as
the real CLI would (JSON on stdout, Hex's exit codes) and is logged to
``$HOME/calls.log``.
"""

import json
import os
import signal
import sys
import time

home = os.environ["HOME"]
state_path = os.path.join(home, "fake-state.json")
pid_path = os.path.join(home, "service.pid")


models_dir = os.path.join(home, ".local", "share", "hex", "models")

# id, name, languages, size, streams, then what Hex says since 3.8: detects
# the language, takes one, speed, family (`"older": true` in the state leaves
# those out, as a Hex before 3.8 does).
CATALOG = [
    ("parakeet_v3", "Parakeet V3", ["en", "de", "ru"], "478 MB", False, True, False, 33.0, "parakeet"),
    ("whisper_large_v3_turbo", "Whisper Large V3 Turbo", ["*"], "1.6 GB", False, True, True, 19.0, "whisper"),
    ("nemotron_3_5_asr", "Nemotron 3.5 ASR", ["en", "de", "ru"], "1.2 GB", True, True, True, 25.0, "parakeet"),
    ("parakeet_unified_en", "Parakeet Unified English", ["en"], "731 MB", True, False, True, 163.0, "parakeet"),
]
TRAITS = ("supports_language_detection", "accepts_language_hint", "realtime", "architecture")


def model_path(model_id):
    return os.path.join(models_dir, model_id + ".gguf")


def install_file(model_id):
    os.makedirs(models_dir, exist_ok=True)
    with open(model_path(model_id), "w") as stream:
        stream.write("gguf")


def load():
    try:
        with open(state_path) as stream:
            return json.load(stream)
    except (OSError, ValueError):
        state = {"recording": False, "model": "parakeet_v3", "language": "en",
                 "settings": {"indicator_position": "top", "sound_effects": True,
                              "dictation_hotkey": "option+space",
                              "microphone": "system-default", "avoid_bluetooth_microphone": True,
                              "recording_audio_behavior": "nothing",
                              "clean_up_what_i_say": True, "chinese_script": "simplified",
                              "cjk_spacing": True},
                 # Newest first, as `hex history` lists it.
                 "history": [{"id": 1, "timestamp_ms": 0, "kind": "dictation",
                              "final_text": "Hello from Hex."}]}
        install_file("parakeet_v3")
        save(state)
        return state


def save(state):
    with open(state_path, "w") as stream:
        json.dump(state, stream)


def running():
    try:
        with open(pid_path) as stream:
            os.kill(int(stream.read()), 0)
        return True
    except (OSError, ValueError):
        return False


def reply(exit_code, **fields):
    print(json.dumps({"version": 4, **fields}))
    sys.exit(exit_code)


args = [a for a in sys.argv[1:] if a != "--json"]
with open(os.path.join(home, "calls.log"), "a") as log:
    log.write(" ".join(args) + f" DISPLAY={os.environ.get('DISPLAY')}\n")

if args == ["--version"]:
    print("hex " + load().get("version", "3.9.1"))
    sys.exit(0)

if args == ["service"]:
    with open(pid_path, "w") as stream:
        stream.write(str(os.getpid()))
    with open(os.path.join(home, "service.version"), "w") as stream:
        stream.write(load().get("version", "3.9.1"))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    while os.path.exists(pid_path):
        time.sleep(0.05)
    sys.exit(0)

if args[:2] == ["model", "status"]:
    model_id = args[2] if len(args) > 2 else load()["model"]
    if model_id not in [entry[0] for entry in CATALOG]:
        print(f"hex: unknown model {model_id}", file=sys.stderr)
        sys.exit(1)
    present = os.path.exists(model_path(model_id))
    print(f"{'installed' if present else 'missing'}\tunverified\t{model_id}\t{model_path(model_id)}")
    sys.exit(0)
if args[:2] == ["model", "remove"]:
    if not args[2].startswith("custom-"):
        print(f"hex: no imported model is {args[2]}; run `hex model list`", file=sys.stderr)
        sys.exit(1)
    state = load()
    state["extra_models"] = [m for m in state.get("extra_models", []) if m["id"] != args[2]]
    save(state)
    print(f"removed\t{args[2]}")
    sys.exit(0)

if not running():
    reply(3, status="error", code="not-running", message="Hex isn't running")

state = load()
if args == ["status"]:
    with open(os.path.join(home, "service.version")) as stream:
        app_version = stream.read()
    reply(0, status="status", app_version=app_version, listener={"running": True, "status": "Listening"},
          capture={"state": "recording" if state["recording"] else "idle", "pending_jobs": 0},
          model={"id": state["model"], "name": state["model"], "language": state.get("language", "en"),
                 "installed": True, "preparing": state.get("preparing"),
                 "downloaded_bytes": state.get("downloaded_bytes", 0), "error": state.get("model_error")},
          memory_footprint_bytes=412000000, update=state.get("update", "current"))
if args == ["quit", "--force"]:
    os.unlink(pid_path)
    reply(0, status="done", message="Quit", changed=True)
if args[:1] == ["dictation"]:
    action = args[1]
    if action == "start":
        state["recording"] = True
        save(state)
        reply(0, status="done", message="Recording", changed=True)
    if action == "cancel":
        state["recording"] = False
        save(state)
        reply(0, status="done", message="Cancelled", changed=True)
    if action == "stop":
        was = state["recording"]
        state["recording"] = False
        save(state)
        if "--print" in args:
            if not was:
                reply(1, status="error", code="not-recording", message="Nothing is recording")
            if state.get("no_speech"):
                reply(4, status="error", code="no-speech", message="no speech was recorded; nothing to print")
            reply(0, status="transcript", text=state.get("transcript", "Hello from Hex."))
        # Hex records the dictation in History once it has pasted it; with
        # `history_lag` the entry isn't on disk yet when HexDeck reads it,
        # and with `no_speech` nothing is pasted or recorded. `sent` is Hex
        # pressing Return after the paste itself (YOLO send).
        if was and not state.get("history_lag") and not state.get("no_speech"):
            history = state.setdefault("history", [])
            history.insert(0, {"id": len(history) + 1, "timestamp_ms": int(time.time() * 1000),
                               "kind": "send" if state.get("sent") else "dictation",
                               "final_text": state.get("transcript", "Pasted by Hex.")})
            save(state)
        reply(0, status="done", message="Transcribing", changed=True)
if args[:2] == ["model", "list"]:
    reply(0, status="models", models=[
        {"id": model_id, "name": name, "languages": languages, "size": size,
         "installed": os.path.exists(model_path(model_id)), "selected": state["model"] == model_id,
         "streams": streams, "source": "hex" if os.path.exists(model_path(model_id)) else "download",
         **({} if state.get("older") else dict(zip(TRAITS, traits)))}
        for model_id, name, languages, size, streams, *traits in CATALOG
    ] + state.get("extra_models", []))
if args[:2] in (["model", "use"], ["model", "install"]) and state.get("slow_models"):
    # As Hex does with a big model: the reply comes before it is ready, and
    # `hex status` reports it in `model.preparing` until then. `model use`
    # loads the file on disk (no bytes to download); `model install`
    # downloads first.
    state["preparing"], state["downloaded_bytes"] = args[2], 0
    save(state)
    if args[1] == "use":
        reply(0, status="done", message=f"Loading {args[2]}; `hex status` shows when it's ready", changed=True)
    reply(0, status="done", message=f"Downloading {args[2]}; Hex switches to it once it's ready", changed=True)
if args[:2] in (["model", "use"], ["model", "install"]):
    state["model"] = args[2]
    if "--language" in args:
        state["language"] = args[args.index("--language") + 1]
    if args[1] == "install":
        install_file(args[2])
    save(state)
    reply(0, status="done", message=f"Using {args[2]}", changed=True)
if args == ["settings", "list"]:
    choices = {"microphone": ["system-default", "Steam Deck Microphone", {"value": "USB Headset", "label": "USB Headset"}],
               "recording_audio_behavior": ["nothing", "duck", "mute"],
               "chinese_script": ["simplified", "traditional_tw", "traditional_hk"]}
    unavailable = state.get("unavailable", [])
    reply(0, status="settings", settings=[
        {"key": key, "value": value, "available": key not in unavailable,
         **({"choices": choices[key]} if key in choices else {})}
        for key, value in state["settings"].items()])
if args == ["paste-last"]:
    reply(0, status="done", message="Pasted", changed=True)
if args[:2] == ["model", "cancel"]:
    state["preparing"], state["downloaded_bytes"] = None, 0
    save(state)
    reply(0, status="done", message="Cancelled", changed=True)
if args == ["vocabulary", "list"]:
    reply(0, status="vocabulary", entries=[{"term": term} for term in state.get("vocabulary", [])])
if args[:2] == ["vocabulary", "add"]:
    terms = state.setdefault("vocabulary", [])
    changed = args[2] not in terms
    if changed:
        terms.append(args[2])
    save(state)
    reply(0, status="done", message="Added", changed=changed)
if args[:2] == ["vocabulary", "remove"]:
    state["vocabulary"] = [term for term in state.get("vocabulary", []) if term.lower() != args[2].lower()]
    save(state)
    reply(0, status="done", message="Removed", changed=True)
if args[:2] == ["settings", "get"]:
    key = args[2]
    reply(0, status="settings", settings=[{"key": key, "value": state["settings"].get(key)}])
if args[:2] == ["settings", "set"]:
    state["settings"][args[2]] = args[3]
    save(state)
    reply(0, status="done", message="Saved", changed=True)
if args[:1] == ["history"]:
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 20
    reply(0, status="history", version=1, retention="forever",
          entries=state.get("history", [])[:limit], truncated=False)
reply(2, status="error", code="usage", message="unknown command " + " ".join(args))
