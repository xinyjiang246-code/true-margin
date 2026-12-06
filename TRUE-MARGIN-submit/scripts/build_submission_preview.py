"""Build only the files used to evaluate the fulfillment prototype."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scripts.build_investigation_offline import ROOT, build


def archive(output):
    sources = {
        "02-guide.md": ROOT / "docs/submission-guide.md",
        **{str(path.relative_to(ROOT)): path for path in sorted((ROOT / "backend").glob("*.py"))},
        **{str(path.relative_to(ROOT)): path for path in sorted((ROOT / "tests").rglob("*"))
           if path.suffix in (".py", ".json")},
        **{str(path.relative_to(ROOT)): path for path in sorted((ROOT / "plugins/commerce").glob("*.md"))},
        **{name: ROOT / name for name in (
            "data/olist-demo-store.json",
            "frontend/src/investigation.html",
            "frontend/src/investigation.js",
            "docs/olist-demo-store.md",
            "docs/acceptance.md",
            "docs/submission-plan.md",
            "docs/personal-ai-store.md",
            "docs/ai-gain-evaluation.md",
            "docs/ai-gain-results.json",
            "scripts/evaluate_ai_gain.py",
            "scripts/acceptance.py",
        )},
    }
    with ZipFile(output, "x") as package:
        files = {"01-demo.html": build().encode("utf-8"), "03-demo.webm": (ROOT / "docs/demo.webm").read_bytes()}
        files.update({name: source.read_bytes() for name, source in sources.items()})
        files['02-guide.md'] = files['02-guide.md'].replace(b'(ai-gain-evaluation.md)', b'(docs/ai-gain-evaluation.md)')
        for name, content in sorted(files.items()):
            package.writestr(ZipInfo(name, (2026, 12, 3, 0, 0, 0)), content, ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    archive(parser.parse_args().output)
