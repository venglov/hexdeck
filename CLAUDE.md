# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

HexDeck is a Decky Loader plugin that runs [Hex](https://github.com/anomalyco/hex) (local voice dictation) in Steam Deck Game Mode. The Python backend lives in `main.py` + `py_modules/hexdeck/`, and the React frontend (Quick Access panel plus a full-screen settings page) is in `src/`.

## Git workflow

- PRs into `main` are always squash-merged: `gh pr merge <n> --squash`, and only when the user asks.
- Do all work on the `dev` branch. Squash-merging leaves `dev`'s own commits off `main`, so before starting new work, check whether `dev` has commits that aren't on `main` yet (`git log origin/main..origin/dev`). If it has none, or they've been squash-merged already, reset `dev` to `main`: `git fetch && git checkout dev && git reset --hard origin/main && git push --force-with-lease origin dev`. If an open PR still holds unmerged work, keep building on `dev` as it is.
- Never commit to, push to, or merge into `main` directly. A hook in `.claude/settings.json` blocks `git commit`/`git push` while `main` is checked out, and any push that targets `main`.
- When the work is done, commit to `dev`, push it, and open a PR into `main` (`gh pr create --base main --head dev`). If a PR from `dev` is already open, just push to it.

## Commands

On this machine Node has no global default (it's managed by mise), so prefix npm/npx with `mise exec node@26.12.1 --`.

```sh
npm install
make test                          # python3 -m pytest -q tests
python3 -m pytest -q tests/test_core.py::test_type_mode_types_the_transcript   # one test
make build                         # npm run typecheck && npm run build -> dist/index.js
make package                       # scripts/package.sh -> out/HexDeck.zip (SKIP_BUILD=1 to reuse dist)
make deploy DECK=deck@steamdeck.local   # scp + install into ~/homebrew/plugins, restart plugin_loader
make preview                       # serves the repo; open http://localhost:8765/dev/preview.html
```

The Python code must stay compatible with 3.9, which is what runs the tests locally (Decky itself runs 3.11). Every module uses `from __future__ import annotations`.

## Architecture

- **Hex is never modified or bundled.** In Game Mode, `service.HexService` starts `hex service` (Hex's headless entry point) as the desktop user. HexDeck talks to Hex only through its control CLI (`hex <cmd> --json`, which returns a versioned reply and exits 0 ok / 1 failed / 2 usage / 3 not running / 4 no speech). `hexcli.HexCli` wraps this; don't call Hex's local HTTP API directly.
- **Root vs. user.** Decky runs the backend as root (the `root` flag in `plugin.json`), which is needed for hidraw and `/dev/uinput`. Anything Hex-related must run as the desktop user: `session.find_account`, `process_identity` (drops root via `subprocess user=/group=`) and `user_environment` (a clean env, not root's). `user_environment` sets `XDG_SESSION_TYPE=x11` with no `WAYLAND_DISPLAY` on purpose, so Hex pastes via X11/XTest into Gamescope's Xwayland instead of adopting Gamescope's Wayland socket.
- **Display discovery** (`session.choose_display`): the game display is the X display whose root window has `GAMESCOPE_XWAYLAND_SERVER_ID = 0` (checked with xprop). The fallback is `:1`. If no Gamescope socket exists, it's Desktop Mode, and HexDeck never spawns its own Hex there; it only drives an already-running one.
- **`core.HexDeck`** is the orchestrator, with four threads:
  - the controller reader (`controller.ControllerReader`, which decodes the raw Valve HID report via `deck_hid`, adapted from Decktation) feeds `ComboDetector` and `BindingCapture`;
  - a single dictation worker consumes a job queue (`_job_start/stop/cancel/toggle`), so press and release are serialized;
  - a session loop (every 3 s, `refresh_session`) re-detects the display/binary, (re)starts or supervises the service (with a `RestartBudget`), and refreshes `hex status`;
  - a paste reporter (`_report_loop`, started with the first paste) that handles paste-mode dictations one at a time, in order.
- **Output modes:** "paste" = `hex dictation stop` (Hex pastes, then the last text comes from `hex history --limit 1`; since Hex 3.6 History is written a moment after the paste and `hex history` reads the file, so an entry stamped before the press is the previous dictation; `pick_entry` takes the oldest entry since the press that an earlier dictation hasn't claimed, polling `hex history` and `hex status` until it appears or Hex has been idle for `HISTORY_GRACE`). "type" = `hex dictation stop --print`, then `typer.VirtualKeyboard` (US-layout uinput; transcript newlines are never typed as Enter). "End with" (`ending`: `space` by default, `enter`, `none`, or `custom` with `ending_text`, only what a US keyboard types: A–Z, digits, ASCII punctuation) follows every insertion, Paste again included (`_ending`); it replaced 0.4's `press_enter`, which `config.migrate` carries over. The space separates back-to-back dictations: Hex joins them only on Wayland (`continuation.rs`; HexDeck runs it on X11) and has no setting for it. Type mode types the text plus the ending; paste mode types the ending on the virtual keyboard only once `hex history` shows this dictation's entry (Hex records it after its paste returns) and `PASTE_SETTLE` has passed (Enter is pressed even without the entry, as before), and as soon as the entry appears, so it lands before Hex pastes a dictation that followed. Paste again ends after `last_text`, or after the newest History entry when HexDeck didn't see the last dictation. Nothing follows when Hex pressed Return itself (a `kind: "send"` entry) or nothing was inserted, and no space when the text already ends in whitespace.
- **Loading vs. downloading:** `hex status`'s `model.preparing` covers both, so `_track_preparation` asks `hex model status <id>` whether the file exists (only when `downloaded_bytes` isn't growing, at most every `DISK_CHECK_INTERVAL`; a failure is still called a download failure when the preparation began as a download) and `get_state` sends `hex.preparation` = `loading`/`downloading`; the UI says "Loading" for an installed model (Whisper can take ~30 s on the Deck).
- **Pill handling:** while HexDeck owns Hex in Game Mode it sets Hex's `indicator_position=hidden`, saves the old value in config (`saved_indicator_position`), and restores it on stop or when switching to Desktop Mode.
- **Model facts:** since 3.8 `hex model list --json` says whether a model detects the language, whether it takes one, its speed (`realtime`) and its family (`architecture`); `older_hex.py` fills those in for a Hex before 3.8 from a frozen table (don't add models to it; delete it when 3.7 is no longer supported). From them `languages.py` works out `language_mode`/`language_choices`/`supported_languages`, and `catalog.py` the wait after 30 s of talking: Hex's figure times the Deck's slowdown for the family (`DECK_SLOWDOWN`: ×2.2 for transducer/CTC models, ×1.6 for Qwen, ×6.3 for Whisper), except for models timed on a Deck and Cohere's (`DECK_WAIT`). So a model Hex adds shows up right without a change here.
- **Still mirrored by hand:** the CLI doesn't give Hex's language list and names (`languages.py`, from `languages.rs`), the picker's one-line blurb (`BLURBS`, from `src/rune_ui/picker/facts.rs`) or its picks. `catalog.py`'s per-language picks follow Hex's `choices_for_runtime`: a model made for the language comes first, such as GigaAM for ru, then a Parakeet that knows it; Parakeet v3/Orukeet lead where there is none, and for Auto; Orukeet gets no "Most accurate" where it does worse than v3 (fr, el); generic Whisper large-v3-turbo only for languages Hex sends to it, such as bn, and tr/fa/mk/ms/fil, where Qwen 0.6B follows as Fastest. When Hex adds or retunes models, update the blurbs and picks, save the new `hex model list --json` models as `dev/hex-models.json` (without `installed`, `selected`, `source`; the tests read it too), and rerun `dev/preview_models.py`.
- **Deleting a model:** `hex model remove` moves the file to the desktop's Trash on Linux, which Game Mode can't empty, so `model_files.py` deletes the file `hex model status <id>` reports for good (flock on `.download.lock`, never creating files as root). This is the only place HexDeck touches Hex's files. Imports go through `hex model remove`.
- **Updating Hex:** a Hex that HexDeck installed is a bare file at `~/.local/bin/hex`; Hex reports `update: available` for it but never replaces it. `update_hex` runs the installer over it, then restarts Hex once no dictation is running (`_after_install`). When the path is a link, Hex's own installer made it and Hex has already switched versions, so it only restarts. Offered (`hex.updatable`) only for a Hex HexDeck runs.
- **Frontend layout:** the Quick Access panel (`src/panel.tsx`) stays short: a status card (`status.ts` `describe` picks the one thing to say and the one fix to offer), Dictation, Model (downloaded ones only), Language, output, Try it / Paste again. Everything else is on the full-screen page (`src/page.tsx`, route `/hexdeck` registered with `routerHook`, `Tabs` with one file per tab in `src/tabs/`). Both use `useHexDeck` (`state.ts`). New options go on a tab unless they change mid-game.
- **Language first:** `speak_language` (plugin config; empty means any language, `auto`) orders the Models tab and is passed as `--language` when a model that takes one is used (`languageFor`). Changing it, or the panel's Language row, also updates the model in use.
- **Settings split:** plugin settings (binding, trigger, output, …) are in `config.py`, validated and saved to Decky's settings dir. Hex's settings (model, language, `dictation_hotkey`, `sound_effects`, `microphone`, `recording_audio_behavior`, …) stay in Hex and are changed only via `hex settings set`/`hex model use|install`; `core.HEX_SETTINGS` allowlists the keys, and `get_hex_settings` passes on the `choices` from `hex settings list` (and drops entries listed `available: false`), so the Audio and Text tabs show a Hex setting only when the running Hex offers it. Vocabulary goes through `hex vocabulary`, Paste again through `hex paste-last`.
- **RPC/events:** `main.Plugin` methods are thin wrappers that run `HexDeck` methods via `asyncio.to_thread`. Each must have a matching `callable("name")` in `src/api.ts`. The backend emits `hexdeck_event` (`kind`: recording/transcribing/done/nothing/error/installed/binding/model_ready), which `src/index.tsx` turns into toasts. The panel polls `get_state` every second.
- **Installer** (`installer.py`) mirrors Hex's official `install-linux.sh`: manifest from `anoma.ly/release/hex/desktop/{stable,dev}.json`, then URL/size/SHA-256 checks, then Ed25519 verification (pure Python, `ed25519.py`, tested with RFC 8032 vectors) against Hex's release key, then `~/.local/bin/hex` owned by the user. Downloads use curl as the user.

## Testing

`tests/fake_hex.py` stands in for the `hex` executable (state in `$HOME/fake-state.json`; every call is logged to `$HOME/calls.log` along with its `DISPLAY`). `tests/test_core.py` runs the real service, CLI and dictation flow against it as subprocesses, monkeypatching `core.detect_display`. When you add a Hex command, extend the fake.

`dev/preview.html` renders the built `dist/index.js` with React from a CDN, stand-ins for `@decky/ui`, and a mock backend behind the `@decky/api` loader hook. Add any new RPC to its `backend` object, and a stand-in for any new `@decky/ui` component; `Navigation.Navigate` renders the page under the panel at 854×534, and Enter/x/y on a focused item act as A/X/Y. Its model list is `dev/preview-models.json`, generated from the backend's tables by `dev/preview_models.py` (`make preview` reruns it).

## Releases

`out/` and `dist/` are gitignored. Releases are GitHub releases with `out/HexDeck.zip` attached (`gh release create vX.Y.Z out/HexDeck.zip`). Keep the version in sync across `package.json` and `py_modules/hexdeck/__init__.py`.
