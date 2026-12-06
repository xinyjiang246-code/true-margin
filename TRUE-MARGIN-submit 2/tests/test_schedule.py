"""时间轴：今天在哪、距下一场/下个大促几天、上一场什么时候。

只要店铺数据里有场次和活动日历就按真实日期算；缺就留 None，不编平台日历。
"""

import json
import unittest
from datetime import date
from pathlib import Path

from backend import schedule

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


def store():
    return json.loads(STORE.read_text())


class ScheduleTest(unittest.TestCase):
    def test_counts_down_to_planned_session(self):
        data = schedule.build(store(), today=date(2026, 12, 6))
        self.assertEqual(data["today"], "2026-12-06")
        self.assertEqual(data["weekday"], "周日")
        self.assertEqual(data["days_to_session"], 6)
        self.assertEqual(data["phase"], "还有 6 天")
        self.assertEqual(data["kind"], "大促场")
        self.assertEqual(data["next_event"]["name"], "年末自播")

    def test_last_session_gap(self):
        data = schedule.build(store(), today=date(2026, 12, 6))
        self.assertEqual(data["last_session"]["date"], "2026-11-22")
        self.assertEqual(data["last_session"]["days_ago"], 14)
        self.assertEqual(data["last_session"]["orders"], 63)

    def test_daily_session_is_not_promotion(self):
        raw = store()
        raw["live_sessions"][1]["starts_at"] = "2026-12-20 20:00:00"
        data = schedule.build(raw, today=date(2026, 12, 6))
        self.assertEqual(data["days_to_session"], 14)
        self.assertEqual(data["kind"], "日常场")
        self.assertIsNone(data["event"])

    def test_session_already_passed(self):
        data = schedule.build(store(), today=date(2026, 12, 20))
        self.assertEqual(data["days_to_session"], -8)
        self.assertIn("已过", data["phase"])

    def test_missing_planned_session_does_not_crash(self):
        raw = store()
        raw["live_sessions"] = [row for row in raw["live_sessions"] if row["status"] != "planned"]
        data = schedule.build(raw, today=date(2026, 12, 6))
        self.assertIsNone(data["session_date"])
        self.assertIsNone(data["days_to_session"])
        self.assertIsNone(data["kind"])


if __name__ == "__main__":
    unittest.main()
