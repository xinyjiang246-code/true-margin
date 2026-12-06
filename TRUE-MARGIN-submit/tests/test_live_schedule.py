"""直播排期：按店铺生成、可手改、按数据源分开存、换店会跟着变。

1. 生成规则：已播场次照店铺数据；今天标「今天」；大促当天写开播、前 1–2 天写预热；
2. 手改保存后按数据源独立，另一份数据源仍是生成版；
3. 校验：空目的、时长越界、折扣越界都拒绝，不落半截排期；
4. 换店铺（本场日期变）排期终点跟着变。
"""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import live_schedule

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


def store():
    return json.loads(STORE.read_text())


class LiveScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.patch = mock.patch.object(live_schedule, "FILE", Path(self.tmp.name) / "live-schedule.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_generated_covers_today_to_session(self):
        rows = live_schedule.build(store(), "sample", today=date(2026, 12, 6))["rows"]
        dates = [row["date"] for row in rows]
        self.assertEqual(dates[0], "2026-11-22")
        self.assertIn("2026-12-06", dates)
        self.assertEqual(dates[-1], "2026-12-12")
        today_row = next(row for row in rows if row["date"] == "2026-12-06")
        self.assertEqual(today_row["status"], "今天")
        self.assertEqual(today_row["origin"], "生成")

    def test_event_day_and_preheat_purposes(self):
        rows = live_schedule.build(store(), "sample", today=date(2026, 12, 6))["rows"]
        by_date = {row["date"]: row for row in rows}
        self.assertIn("开播", by_date["2026-12-12"]["purpose"])
        self.assertEqual(by_date["2026-12-12"]["origin"], "店铺场次")
        self.assertIn("预热", by_date["2026-12-11"]["purpose"])
        self.assertIn("预热", by_date["2026-12-10"]["purpose"])

    def test_saved_schedule_per_source(self):
        rows = live_schedule.build(store(), "sample", today=date(2026, 12, 6))["rows"]
        rows[0]["purpose"] = "我改的第一场"
        live_schedule.save("sample", rows)
        mine = live_schedule.build(store(), "sample", today=date(2026, 12, 6))
        self.assertTrue(mine["manual"])
        self.assertEqual(mine["rows"][0]["purpose"], "我改的第一场")
        other = live_schedule.build(store(), "imported", today=date(2026, 12, 6))
        self.assertFalse(other["manual"])

    def test_reset_returns_to_generated(self):
        rows = live_schedule.build(store(), "sample", today=date(2026, 12, 6))["rows"]
        live_schedule.save("sample", rows)
        live_schedule.reset("sample")
        self.assertFalse(live_schedule.build(store(), "sample", today=date(2026, 12, 6))["manual"])

    def test_invalid_rows_rejected(self):
        good = {"date": "2026-12-07", "purpose": "清库存", "minutes": 120, "discount": 0.15}
        for bad in ({"date": "2026-13-01", "purpose": "x", "minutes": 120, "discount": 0.1},
                    {"date": "2026-12-07", "purpose": "", "minutes": 120, "discount": 0.1},
                    {"date": "2026-12-07", "purpose": "x", "minutes": 5, "discount": 0.1},
                    {"date": "2026-12-07", "purpose": "x", "minutes": 120, "discount": 1.2}):
            with self.assertRaises(Exception):
                live_schedule.save("sample", [good, bad])

    def test_schedule_follows_shop(self):
        raw = store()
        raw["live_sessions"][1]["starts_at"] = "2026-12-15 20:00:00"
        rows = live_schedule.build(raw, "sample", today=date(2026, 12, 6))["rows"]
        self.assertEqual(rows[-1]["date"], "2026-12-15")
        self.assertNotIn("开播", next(row for row in rows if row["date"] == "2026-12-12")["purpose"])


if __name__ == "__main__":
    unittest.main()
