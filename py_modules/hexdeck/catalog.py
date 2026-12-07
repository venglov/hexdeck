"""What Hex's speech-model picker says about each model, for the panel.

``hex model list --json`` names each model with its languages, size and
whether it streams, but not the line Hex's picker shows on its card, how
long it makes you wait, or which models to recommend for a language.
This module fills that in so a model can be judged before it is downloaded:

* ``BLURBS``: the picker's one line per model (``facts::blurb`` in
  ``src/rune_ui/picker/facts.rs``);
* ``DECK_WAIT``: how long a Steam Deck makes you wait after 30 seconds of
  talking, as a range. These are HexDeck's estimates, not Hex's. Hex's
  ``realtime`` figures (``ModelDefinition::realtime`` in
  ``src/transcription/models.rs``) were timed on fast desktop GPUs, and the
  Deck's APU, usually busy with a game, is slower. Three kinds of model
  were timed on a Deck (Parakeet v3 and Orukeet: 1-2 s; Qwen3-ASR 0.6B: up
  to 3 s; Whisper large-v3-turbo: up to 10 s), and the rest are scaled
  from Hex's figures by how their architecture slows down there (see the
  table);
* ``recommendations``: the picks per language with their badges. They
  follow Hex's (``choices_for_runtime`` in ``models.rs``): a model made for
  the language comes first (GigaAM for Russian, NB-Whisper for Norwegian,
  KB-Whisper for Swedish, ivrit.ai for Hebrew, Qwen for Chinese, ...), and
  Parakeet v3 and Orukeet lead where there is none. Unlike Hex, HexDeck
  never recommends the generic Whisper large-v3-turbo where another model
  knows the language: on the Deck it is too slow.

Update the tables when Hex adds or retunes a model. A model they don't
know (an import, a newer Hex) shows only what ``hex model list`` says.
"""

from __future__ import annotations

from typing import Optional, Tuple

from .languages import AUTO, LISTED_CODES

BLURBS = {
    "parakeet_unified_en": "Writes while you talk, so the text is ready when you let go",
    "cohere_transcribe": "The fewest wrong words, in 14 languages. A big download",
    "whisper_large_v3_turbo": "Almost any language, and it reads your vocabulary",
    "parakeet_v2": "The English model before Parakeet Unified",
    "parakeet_v3": "25 European languages, and it hears which one you speak",
    "orukeet": "A Parakeet v3 fine-tune, a bit more accurate in 20 of its 25 languages",
    "fluid_speech_pro": "A Parakeet v3 retrain with fewer wrong words in its 25 languages",
    "parakeet_ultra": "Parakeet v3, retrained for fewer wrong words",
    "qwen3_asr06_b": "Chinese and 29 more, and it reads your vocabulary",
    "qwen3_asr_1_7b": "More accurate in Chinese and 29 more, and it reads your vocabulary",
    "qwencleo_asr_1_7b": "Egyptian Arabic, mixed with English",
    "ivrit_whisper_large_v3_turbo": "Whisper, tuned for Hebrew",
    "sense_voice_small": "Chinese, Japanese, Korean and English. A small download",
    "underdog_bark_3_pro": "Parakeet, tuned for fewer wrong words in English",
    "underdog_bark_3_clean": "English, with the ums and uhs taken out",
    "nemotron_3_5_asr": "Writes while you talk, in 27 languages",
    "gigaam_v3": "Russian, with punctuation. A small download",
    "nb_whisper_medium": "Whisper, tuned for Norwegian by its National Library",
    "kb_whisper_medium": "Whisper, tuned for Swedish by its National Library",
    "granite_speech_5": "IBM's model for seven languages, with punctuation",
}

# Seconds of waiting after 30 s of talking on a Steam Deck, as (low, high):
# low with nothing else running, high with a game running. The label gives
# them in whole seconds ("1–2 s wait"), and ``wait_seconds`` is the high end.
#
# Calibration, timed on a Deck: Parakeet v3 and Orukeet take 1-2 s,
# Qwen3-ASR 0.6B up to 3 s, Whisper large-v3-turbo up to ~10 s. Hex's
# desktop figures for them are 30 s / ~33x = 0.9 s, 30 s / ~16x = 1.9 s and
# 30 s / ~19x = 1.6 s, so the Deck is about 2.2 times slower for transducer
# and CTC models (Parakeet, GigaAM, Granite, SenseVoice), about 1.6 times
# for Qwen, and about 6.3 times for Whisper, whose big encoder and decoder
# run slowly on the Deck. Every other model is Hex's 30 s / realtime times
# its family's factor (the high end), with the low end half of that. Hex's
# figure already carries the model's size; the factor carries its
# architecture.
DECK_WAIT = {
    # Transducer and CTC models: Hex's wait x2.2.
    "parakeet_v2": (0.6, 1.2),                    # Hex ~55x
    "parakeet_v3": (1.0, 2.0),                    # Hex ~33x; timed on a Deck
    "orukeet": (1.0, 2.0),                        # Hex ~33x; timed on a Deck
    "fluid_speech_pro": (1.0, 2.0),               # Hex ~33x
    "parakeet_ultra": (1.0, 2.0),                 # Hex ~33x
    "underdog_bark_3_pro": (1.0, 2.0),            # Hex ~33x
    "underdog_bark_3_clean": (1.0, 2.0),          # Hex ~33x
    "gigaam_v3": (0.8, 1.6),                      # Hex ~40x
    "granite_speech_5": (1.3, 2.6),               # Hex ~25x
    "sense_voice_small": (0.45, 0.9),             # Hex ~72x
    # Whisper: Hex's wait x6.3.
    "whisper_large_v3_turbo": (5.0, 10.0),        # Hex ~19x; timed on a Deck
    "ivrit_whisper_large_v3_turbo": (5.0, 10.0),  # Hex ~19x
    "nb_whisper_medium": (5.5, 11.0),             # Hex ~17x
    "kb_whisper_medium": (5.5, 11.0),             # Hex ~17x
    # Qwen: Hex's wait x1.6.
    "qwen3_asr06_b": (1.5, 3.0),                  # Hex ~16x; timed on a Deck
    "qwen3_asr_1_7b": (2.7, 5.3),                 # Hex ~9x
    "qwencleo_asr_1_7b": (2.7, 5.3),              # Hex ~9x
    # Hex's "73x" for it carries no "~", unlike the figures Hex timed, and
    # would make this 2B model faster than Parakeet's 0.6B. Scaled from
    # Parakeet instead: a Conformer too, with 3.3 times its weights and a
    # small text decoder.
    "cohere_transcribe": (3.0, 7.0),
}

# Models that write while you talk (``ModelDefinition::streams``), for a
# list reply that doesn't say. Their text is ready when you let go.
STREAMING = {"parakeet_unified_en", "nemotron_3_5_asr"}

# Badges; the panel has Hex's wording for each (ROLE_LABELS in src/api.ts).
RECOMMENDED = "recommended"
FASTEST = "fastest"
MOST_ACCURATE = "most_accurate"
VOCABULARY = "vocabulary"
MOST_LANGUAGES = "most_languages"

# Hex's PARAKEET_V3_LANGUAGES and QWEN_LANGUAGES (artifacts.rs), for the
# routing's fallbacks.
PARAKEET_V3_LANGUAGES = (
    "bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro ru sk sl es sv uk"
).split()
QWEN_LANGUAGES = (
    "zh en yue ar de fr es pt id it ko ru th vi ja tr hi ms nl sv da fi pl cs fil fa el ro hu mk"
).split()

# Parakeet v3 (it hears which of its 25 languages you speak) and Orukeet,
# its fine-tune: the picks for Auto and for any of their languages that has
# no model of its own. Orukeet makes fewer wrong words than v3 on FLEURS in
# 23 of the 25, and over all of them (Oruk AI's paired run of both,
# docs/current-checkpoint-benchmarks.md in Oruk-AI/orukeet); in French and
# Greek it makes more, so there v3 stands alone.
PARAKEET_PICKS = (("parakeet_v3", RECOMMENDED), ("orukeet", MOST_ACCURATE))
ORUKEET_WORSE = {"fr", "el"}

_ROUTING = {
    AUTO: PARAKEET_PICKS,
    # Parakeet Unified streams, so there is no wait, and like every
    # Parakeet it reads the vocabulary (Hex biases its decode toward the
    # terms), so Whisper's "reads your vocabulary" pick adds nothing.
    "en": (("parakeet_unified_en", RECOMMENDED), ("cohere_transcribe", MOST_ACCURATE)),
    # A model made for the language first, as in Hex, then the Parakeet
    # with fewer wrong words in it: the faster pick where it is faster, the
    # one that also knows 24 more languages where it isn't. Hex's figures:
    # GigaAM 5.37% FLEURS WER against Parakeet v3's 6.52%; KB-Whisper 6.6%
    # (KBLab's card); Cohere for Greek, where Parakeet does poorly.
    "ru": (("gigaam_v3", RECOMMENDED), ("orukeet", MOST_LANGUAGES)),
    "sv": (("kb_whisper_medium", RECOMMENDED), ("orukeet", FASTEST)),
    "el": (("cohere_transcribe", RECOMMENDED), ("parakeet_v3", FASTEST)),
    # Languages Parakeet doesn't know: Hex's picks, without generic Whisper.
    # NB-Whisper and ivrit.ai are Whispers, so they read the vocabulary too.
    "no": (("nb_whisper_medium", RECOMMENDED),),
    "he": (("ivrit_whisper_large_v3_turbo", RECOMMENDED),),
    "zh": (("qwen3_asr06_b", RECOMMENDED), ("sense_voice_small", FASTEST),
           ("qwen3_asr_1_7b", MOST_ACCURATE)),
    "yue": (("qwen3_asr06_b", RECOMMENDED), ("sense_voice_small", FASTEST)),
    "ko": (("qwen3_asr06_b", RECOMMENDED), ("sense_voice_small", FASTEST)),
    # Hex recommends Whisper for Japanese, but its own FLEURS run has
    # Granite Speech 5.0 tied with it (5.04% CER against 5.02%) at 2.4 times
    # its speed. Neither Granite nor SenseVoice reads the vocabulary; Qwen does.
    "ja": (("granite_speech_5", RECOMMENDED), ("sense_voice_small", FASTEST),
           ("qwen3_asr06_b", VOCABULARY)),
    # Hex: Whisper first, Cohere with the fewest wrong words.
    "ar": (("cohere_transcribe", RECOMMENDED), ("qwen3_asr06_b", VOCABULARY)),
    "vi": (("qwen3_asr06_b", RECOMMENDED), ("cohere_transcribe", MOST_ACCURATE)),
}
# Qwen lists these, but Hex sends them to Whisper, and on the Deck Qwen
# would be no faster.
# Hex routes them to Whisper because Qwen makes more mistakes in them; Qwen
# 0.6B stays as the much quicker choice on the Deck.
for _code in ("tr", "ms", "fil", "fa", "mk"):
    _ROUTING[_code] = (("whisper_large_v3_turbo", RECOMMENDED), ("qwen3_asr06_b", FASTEST))


def recommendations(language: str) -> list:
    """The picks for ``language`` as ``[model id, badge]`` pairs, best
    first: a model made for the language, else Parakeet v3 and Orukeet,
    else Qwen, and Whisper large-v3-turbo only where nothing else knows it."""
    picks = _ROUTING.get(language)
    if picks is None:
        if language in PARAKEET_V3_LANGUAGES:
            picks = PARAKEET_PICKS[:1] if language in ORUKEET_WORSE else PARAKEET_PICKS
        elif language in QWEN_LANGUAGES:
            picks = (("qwen3_asr06_b", RECOMMENDED),)
        else:
            picks = (("whisper_large_v3_turbo", RECOMMENDED),)
    return [list(pick) for pick in picks]


def all_recommendations() -> dict:
    """The picks for Auto and every language Hex's Settings list."""
    return {code: recommendations(code) for code in (AUTO,) + LISTED_CODES}


def wait_range(model: dict) -> Optional[Tuple[float, float]]:
    """The Deck's wait after 30 seconds of talking as (low, high) seconds:
    zero for a model that writes while you talk, ``None`` when unknown."""
    model_id = str(model.get("id", ""))
    if model.get("streams") or model_id in STREAMING:
        return (0.0, 0.0)
    return DECK_WAIT.get(model_id)


def _whole(seconds: float) -> int:
    # Half away from zero, as Hex's picker rounds; Python's round doesn't.
    return max(1, int(seconds + 0.5))


def wait_label(wait: Optional[Tuple[float, float]]) -> Optional[str]:
    """The wait as a short column: "No wait", "Under 1 s wait", "1 s wait",
    "5–10 s wait"."""
    if wait is None:
        return None
    low, high = wait
    if high == 0:
        return "No wait"
    if high < 1:
        return "Under 1 s wait"
    if _whole(low) == _whole(high):
        return f"{_whole(high)} s wait"
    return f"{_whole(low)}–{_whole(high)} s wait"


def model_facts(model: dict) -> dict:
    """``description`` (empty when Hex has none), ``wait`` and
    ``wait_seconds`` (the high end, for sorting; ``None`` when unknown)."""
    wait = wait_range(model)
    return {
        "description": BLURBS.get(str(model.get("id", "")), ""),
        "wait": wait_label(wait),
        "wait_seconds": wait[1] if wait else None,
    }
