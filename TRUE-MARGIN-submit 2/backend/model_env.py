"""Persistent local model credentials.

The project already keeps the Feishu webhook in ~/.true-margin-feishu.env for cron.
Model keys follow the same pattern: ~/.true-margin.env, mode 600, never in the repo.
Values already present in the real environment win, so a one-off `export` still works.
"""

import os
from pathlib import Path

FILE = Path.home() / ".true-margin.env"
_loaded = False


def load(path=None):
    """Read KEY=VALUE lines once. Missing file is not an error (demo mode is valid)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    target = Path(path) if path else FILE
    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
