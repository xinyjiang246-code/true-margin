"""真实排期接入口岸：字段契约、别名归一、外部优先、手改优先、端口状态。

外部接口现在没有，但「接进来要交什么、交进来页面怎么变」必须现在就定住，
否则以后接入时页面和校验要重写一遍。
"""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import activity_intent, live_port, live_schedule

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


def store():
    return json.loads(STORE.read_text())


ROWS = [
    {"starts_at": "2026-12-06", "live_title": "周末场（平台排期）", "duration_minutes": 120, "discount_rate": 0.15},
    {"starts_at": "2026-12-12", "live_title": "年末自播（平台排期）", "duration_minutes": 180, "discount_rate": 0.18},
]


class LivePortTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        for module, name in ((live_port, "FILE"), (live_schedule, "FILE")):
            patch = mock.patch.object(module, name, Path(self.tmp.name) / f"{module.__name__.rsplit('.', 1)[-1]}.json")
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_contract_names_the_fields(self):
        keys = {field["key"] for field in live_port.status("sample")["contract"]["fields"]}
        self.assertEqual(keys, {"date", "purpose", "minutes", "discount", "status"})
        self.assertEqual(live_port.status("sample")["mode"], "local")

    def test_attach_accepts_platform_field_names(self):
        state = live_port.attach("sample", ROWS, "tiktok-live-export")
        self.assertEqual(state["mode"], "external")
        self.assertEqual(state["rows"], 2)
        built = live_schedule.build(store(), "sample", today=date(2026, 12, 6))
        self.assertTrue(built["external"])
        self.assertEqual([row["date"] for row in built["rows"]], ["2026-12-06", "2026-12-12"])
        self.assertTrue(all(row["origin"] == "外部" for row in built["rows"]))
        self.assertIn("tiktok-live-export", built["note"])

    def test_unknown_field_is_rejected(self):
        with self.assertRaises(Exception):
            live_port.attach("sample", [{"date": "2026-12-06", "purpose": "x", "minutes": 120,
                                         "discount": 0.1, "gmv": 999}], "test")

    def test_detach_falls_back_to_generated(self):
        live_port.attach("sample", ROWS, "test")
        live_port.detach("sample")
        built = live_schedule.build(store(), "sample", today=date(2026, 12, 6))
        self.assertFalse(built["external"])
        self.assertEqual(len(built["rows"]), 8)

    def test_manual_rows_win_over_external(self):
        live_port.attach("sample", ROWS, "test")
        built = live_schedule.build(store(), "sample", today=date(2026, 12, 6))
        rows = built["rows"]
        rows[0]["purpose"] = "我改过的"
        live_schedule.save("sample", rows)
        again = live_schedule.build(store(), "sample", today=date(2026, 12, 6))
        self.assertTrue(again["manual"])
        self.assertEqual(again["rows"][0]["purpose"], "我改过的")

    def test_attach_is_per_source(self):
        live_port.attach("sample", ROWS, "test")
        self.assertEqual(live_port.status("imported")["mode"], "local")


class ScheduleQuestionTest(unittest.TestCase):
    """「用这行算」生成的那句话，必须能被同一套解析读成同样的时长和折扣。"""

    def test_row_question_sets_hours_and_discount(self):
        params = {"minutes_before": 120, "discount_before": 0.12}
        intent = activity_intent.parse("这场播 2 小时，折扣 15%，能接多少单", params, store())
        self.assertEqual(intent["applied"]["minutes_after"], 120)
        self.assertEqual(intent["applied"]["discount_after"], 0.15)

    def test_half_hour_row_is_readable(self):
        params = {"minutes_before": 120, "discount_before": 0.12}
        intent = activity_intent.parse("这场播 1.5 小时，折扣 18%，能接多少单", params, store())
        self.assertEqual(intent["applied"]["minutes_after"], 90)
        self.assertEqual(intent["applied"]["discount_after"], 0.18)


if __name__ == "__main__":
    unittest.main()
