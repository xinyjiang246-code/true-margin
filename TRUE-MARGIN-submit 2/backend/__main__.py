"""JSON command-line entry point for the Phase 1 analysis engine."""

import argparse
import json
from pathlib import Path

from .contracts import InputError
from .engine import SCHEMA_VERSION, analyze


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise InputError(f"invalid JSON constant: {value}")


def main():
    parser = argparse.ArgumentParser(description="Analyze a TRUE MARGIN JSON snapshot.")
    parser.add_argument("input", type=Path)
    previews = parser.add_mutually_exclusive_group()
    previews.add_argument("--synthetic-preview", action="store_true")
    previews.add_argument("--competition-preview", action="store_true")
    parser.add_argument("--interference", choices=("none_reported", "material", "unknown"))
    parser.add_argument("--simulate-failure", action="store_true")
    args = parser.parse_args()
    try:
        payload = json.loads(
            args.input.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_invalid_constant,
        )
        result = analyze(payload, synthetic_preview=args.synthetic_preview, competition_preview=args.competition_preview,
                         interference=args.interference, simulate_failure=args.simulate_failure)
        exit_code = 2 if result["tool"]["status"] == "failed" else 0
    except (OSError, ValueError) as error:
        result = {
            "schema_version": SCHEMA_VERSION,
            "tool": {
                "name": "analyze",
                "status": "failed",
                "parameters": {"synthetic_preview": args.synthetic_preview},
                "result_ref": None,
                "error": {"code": "input_read_failed" if isinstance(error, OSError) else "invalid_input",
                          "message": str(error)},
            },
            "evidence": [],
            "groups": [],
        }
        exit_code = 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
