"""演示模式下，调查用的 planner 必须是能读工具消息的那一个。

2026-12-05 的故障：`feishu_daily` 也导出了一个叫 `scripted_planner` 的评分替身，
把它一起 import 进 server 后覆盖了调查用的 planner。结果是「确认范围并查询」每次都
返回 400（`Expecting value: line 1 column 1`），页面永远显示上一次的规则结果。
这组测试把接线固定住。
"""

import unittest

from backend import server
from backend.demo_planner import scripted_planner as investigation_planner
from backend.feishu_daily import scripted_planner as grading_planner
from backend.olist_store import load_store
from backend.store_investigation import investigate_store


class PlannerWiringTest(unittest.TestCase):
    def test_two_planners_are_different_objects(self):
        self.assertIsNot(investigation_planner, grading_planner)

    def test_server_uses_the_investigation_planner(self):
        self.assertIs(server.scripted_planner, investigation_planner)

    def test_demo_investigation_reaches_ready_for_review(self):
        report = investigate_store(load_store(), {
            "sku": "OL-10", "start": "2018-06-01", "end": "2018-08-31",
            "question": "晚到订单下一步该找谁核对什么？", "lens": "who",
        }, investigation_planner())
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual(report["answer"]["lens"], "who")


if __name__ == "__main__":
    unittest.main()
