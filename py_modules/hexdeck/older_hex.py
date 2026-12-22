"""What ``hex model list --json`` didn't say before Hex 3.8.

Since 3.8 Hex reports for each model whether it detects the language
(``supports_language_detection``), whether the language it is set to reaches
transcription (``accepts_language_hint``), its speed (``realtime``) and its
family (``architecture``). HexDeck reads them from there. For a Hex that
hasn't been updated, this module fills them in from the catalog Hex had
then. That catalog no longer changes, so neither does this table: a model
Hex adds needs no line here. Delete the module when HexDeck stops
supporting Hex 3.7.
"""

from __future__ import annotations

FIELDS = ("supports_language_detection", "accepts_language_hint", "realtime", "architecture")

# id -> FIELDS, from the catalogs of Hex 3.4 to 3.7.
MODELS = {
    "parakeet_unified_en": (False, True, 163.0, "parakeet"),
    "parakeet_v2": (False, True, 55.0, "parakeet"),
    "parakeet_v3": (True, False, 33.0, "parakeet"),
    "orukeet": (True, False, 33.0, "parakeet"),
    "fluid_speech_pro": (True, False, 33.0, "parakeet"),
    "parakeet_ultra": (True, False, 33.0, "parakeet"),
    "underdog_bark_3_pro": (False, False, 33.0, "parakeet"),
    "underdog_bark_3_clean": (False, False, 33.0, "parakeet"),
    "nemotron_3_5_asr": (True, True, 25.0, "parakeet"),
    "granite_speech_5": (True, False, 25.0, "granite_speech5_ctc"),
    "gigaam_v3": (False, False, 40.0, "gigaam"),
    "sense_voice_small": (True, True, 72.0, "sensevoice"),  # gone since 3.7
    "whisper_large_v3_turbo": (True, True, 19.0, "whisper"),
    "ivrit_whisper_large_v3_turbo": (False, True, 19.0, "whisper"),
    "nb_whisper_medium": (False, True, 17.0, "whisper"),
    "kb_whisper_medium": (False, True, 17.0, "whisper"),
    "qwen3_asr06_b": (True, True, 16.0, "qwen3_asr"),
    "qwen3_asr_1_7b": (True, True, 9.0, "qwen3_asr"),
    "qwencleo_asr_1_7b": (False, True, 9.0, "qwen3_asr"),
    "cohere_transcribe": (False, True, 73.0, "cohere_asr"),
    "cohere_transcribe_2": (True, True, 93.0, "cohere_v2"),
    "cohere_transcribe_2_nano": (True, True, 110.0, "cohere_v2"),
}


def fill_in(model: dict) -> dict:
    """``model`` with the fields an older Hex left out, where the table
    knows them. What Hex says itself always stands."""
    known = MODELS.get(str(model.get("id", "")))
    if known is None:
        return model
    missing = {name: value for name, value in zip(FIELDS, known) if model.get(name) is None}
    return {**model, **missing}
