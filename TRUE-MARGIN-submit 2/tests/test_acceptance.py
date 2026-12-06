import os
import unittest
from pathlib import Path

from scripts import acceptance

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


class AcceptanceTests(unittest.TestCase):
    """验收用例固定跑演示店铺数据，不跟着环境变量漂。"""

    def setUp(self):
        self.before = os.environ.get("TRUE_MARGIN_STORE")
        os.environ["TRUE_MARGIN_STORE"] = str(STORE)

    def tearDown(self):
        if self.before is None:
            os.environ.pop("TRUE_MARGIN_STORE", None)
        else:
            os.environ["TRUE_MARGIN_STORE"] = self.before

    def test_five_rubric_cases_pass(self):
        failures = 0
        for name, run in acceptance.CASES:
            try:
                run()
            except Exception as error:  # noqa: BLE001 - 验收必须报告任意失败
                failures += 1
                self.fail(f"{name} 未通过：{error}")
        self.assertEqual(failures, 0)


if __name__ == "__main__":
    unittest.main()
