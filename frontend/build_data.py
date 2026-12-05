"""Build the auditable Python snapshots that ship in the offline competition demo."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.contracts import parse_input
from backend.demo import ANSWERS, load_scenarios, prepare_snapshot
from backend.engine import analyze, cell_summaries


def sample_data():
    fixtures = load_scenarios()
    for scenario in fixtures:
        variants = {}
        costs = ("11000", "9000", "7000") if scenario == "B" else (None,)
        for cost in costs:
            payload = prepare_snapshot(fixtures, scenario, cost)
            variants[cost or "original"] = {
                "cells": payload["snapshot"]["cells"],
                "summaries": cell_summaries(parse_input(payload)[1]),
                "provenance": fixtures[scenario].get("provenance"),
                "reports": {
                    answer: analyze(payload, competition_preview=True, interference=answer)
                    for answer in ANSWERS
                },
                "failure": analyze(payload, competition_preview=True, simulate_failure=True),
            }
        yield scenario, variants


print(json.dumps(dict(sample_data()), ensure_ascii=False))
