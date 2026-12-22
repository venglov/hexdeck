#!/usr/bin/env python3
"""Writes dev/preview-models.json, the model list preview.html's mock
backend returns: Hex's catalog (dev/hex-models.json) run through HexDeck's own
backend (languages.py, catalog.py), so the preview shows what list_models
sends. Run it again after changing either (``make preview`` does).

dev/hex-models.json is the ``models`` of ``hex model list --json`` (Hex 3.8.1,
whose catalog 3.9.1 still has), without what depends on the machine
(``installed``, ``selected``, ``source``)."""

import json
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "py_modules"))

from hexdeck.catalog import all_recommendations, model_facts  # noqa: E402
from hexdeck.languages import LANGUAGE_NAMES, language_info  # noqa: E402

with open(os.path.join(here, "hex-models.json")) as stream:
    models = [{**model, **language_info(model), **model_facts(model)} for model in json.load(stream)]

with open(os.path.join(here, "preview-models.json"), "w") as stream:
    json.dump({"models": models, "language_names": LANGUAGE_NAMES,
               "recommendations": all_recommendations()}, stream, indent=1)
    stream.write("\n")
