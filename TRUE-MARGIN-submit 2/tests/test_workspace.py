import base64
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from backend.contracts import InputError
from backend.workspace import Workspace
from backend.workspace_agent import investigate


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Workspace(Path(directory.name) / "workspace.sqlite")

    def upload(self, name, content, replace=None):
        raw = content.encode() if isinstance(content, str) else content
        return self.workspace.upload({"name": name, "content": base64.b64encode(raw).decode(), "replace": replace})

    def test_cross_table_query_confirmation_and_replacement(self):
        self.assertEqual(self.workspace.datasets(), [])
        orders = self.upload("orders.csv", "商品编号,order_id,销售金额\nCT-001,o1,30\nCT-001,o2,12\n")
        returns = self.upload("returns.json", '[{"order_id":"o2","amount":5},{"order_id":"unknown","amount":4}]')
        status = self.workspace.confirm({"id": orders["id"], "mapping": {
            "sku": "商品编号", "amount": "销售金额", "amount_basis": "unknown",
        }})
        self.assertEqual(status["datasets"][1]["mapping"]["amount_basis"], "unknown")
        sql = 'WITH amounts AS (SELECT order_id, SUM(amount) subtotal FROM data_2 GROUP BY order_id) SELECT o."商品编号",SUM(a.subtotal) FROM data_1 o JOIN amounts a USING(order_id) GROUP BY 1'
        result = self.workspace.query(sql)
        self.assertEqual(result["rows"], [("CT-001", 5)])
        self.assertEqual([row["table"] for row in result["sources"]], ["data_1", "data_2"])
        self.upload("returns_jan.json", '[{"order_id":"o2","amount":9}]', returns["id"])
        self.assertFalse(next(item for item in self.workspace.datasets() if item["id"] == returns["id"])["active"])
        self.assertEqual(self.workspace.query(sql.replace("data_2", "data_3"))["rows"], [("CT-001", 9)])
        self.assertEqual(self.workspace.query(sql)["rows"], [("CT-001", 5)])

    def test_quality_and_readonly_controls(self):
        report = self.upload("a.csv", "order_date,code\n2026-11-01,001\n,\n")
        fields = report["datasets"][0]["fields"]
        self.assertEqual(fields[0]["missing"], 1)
        self.assertEqual(fields[1]["type"], "TEXT")
        self.assertEqual(self.workspace.query("SELECT code FROM data_1 LIMIT 1")["rows"], [("001",)])
        for sql in ("SELECT * FROM datasets", "SELECT * FROM sqlite_master", "SELECT load_extension('other') FROM data_1",
                    "WITH x AS (SELECT 1) DELETE FROM data_1", "SELECT * FROM data_1; DELETE FROM data_1"):
            with self.subTest(sql=sql), self.assertRaises(InputError):
                self.workspace.query(sql)
        self.assertEqual(self.workspace.query("SELECT COUNT(*) FROM data_1")["rows"], [(2,)])

    def test_xlsx_reads_first_sheet_sparse_cells_and_shared_strings(self):
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        pack = "http://schemas.openxmlformats.org/package/2006/relationships"
        target = io.BytesIO()
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet r:id="rId1"/></sheets></workbook>')
            archive.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{pack}"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{main}"><si><t>销量</t></si></sst>')
            archive.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{main}"><sheetData><row><c r="A1" t="inlineStr"><is><t>SKU</t></is></c><c r="B1" t="s"><v>0</v></c></row><row><c r="B2"><v>8</v></c></row></sheetData></worksheet>')
        self.upload("order.xlsx", target.getvalue())
        self.assertEqual(self.workspace.query("SELECT * FROM data_1")["rows"], [(None, 8)])

    def test_planner_receives_actual_results_and_can_change_path(self):
        self.upload("items.csv", "SKU,revenue\nCT-001,22\n")
        questions = []
        def planner(messages):
            questions.append(messages[-1]["content"])
            if len(questions) == 1:
                return {"action": "query", "sql": 'SELECT "SKU", SUM(revenue) FROM data_1 GROUP BY 1'}
            return {"action": "clarify", "note": "还没有退款表，请补充。"}
        report = investigate(self.workspace, "哪个 SKU 退款后收入最高？", planner)
        self.assertEqual(report["status"], "clarify")
        self.assertIn("22", questions[1])
        self.assertEqual(report["steps"][0]["result"]["rows"], [("CT-001", 22)])

    def test_only_local_allowlisted_readonly_skills_can_be_loaded(self):
        self.upload("orders.csv", "order_id,status\no1,pending\n")
        turns = iter([
            {"action": "skill", "id": "../other"},
            {"action": "skill", "id": "fulfillment-triage"},
            {"action": "query", "sql": "SELECT COUNT(*) FROM data_1"},
            {"action": "finish", "note": "缺少扫描信息。"},
        ])
        seen = []
        def planner(messages):
            seen.append(messages[-1]["content"])
            return next(turns)
        result = investigate(self.workspace, "先追哪个订单？", planner)
        self.assertIn("技能无效", seen[1])
        self.assertIn("首次实扫", seen[2])
        self.assertEqual(result["skills"], ["fulfillment-triage"])
        self.assertEqual(result["steps"][0]["result"]["rows"], [(1,)])
