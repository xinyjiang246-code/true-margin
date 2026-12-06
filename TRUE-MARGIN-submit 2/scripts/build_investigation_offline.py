"""Package the historical screening page as a self-contained HTML file."""

import argparse
import json
import re
from pathlib import Path

from backend.olist_store import load_store
from backend.store_investigation import investigate_store

ROOT = Path(__file__).resolve().parents[1]


def build():
    store = load_store()
    report = investigate_store(store, {})
    late = {row["order_id"]: row for row in report["late_orders"]}
    data = {
        "start": store["history_start"],
        "end": store["history_end"],
        "products": sorted(row["sku_id"] for row in store["products"]),
        "orders": [
            {"date": row["purchased_at"][:10], "skus": sorted({item["sku_id"] for item in row["items"]}),
             "comparable": row["delivery_late"] is not None, "late": late.get(row["order_id"])}
            for row in store["orders"]
        ],
        "snapshot": report["snapshot_sha256"],
    }
    markup = (ROOT / "frontend/src/investigation-offline.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return re.sub(r"__OFFLINE_DATA__", lambda _: payload, markup, count=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(build(), encoding="utf-8")
