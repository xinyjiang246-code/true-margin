import unittest

from backend.contracts import InputError
from backend.imported_store import MAX_ROWS, TEMPLATE, build_store, describe, read_upload


HEAD = "order_id,sku_id,purchased_at,approved_at,carrier_handoff_at,estimated_delivery_at,delivered_at,review_score,review_at\n"


class ImportedStoreTest(unittest.TestCase):
    def test_template_builds_a_store(self):
        store = build_store(TEMPLATE)
        self.assertEqual(store["name"], "本店导入")
        self.assertEqual(store["source_license"], "店主提供，未核验来源")
        self.assertEqual((store["history_start"], store["history_end"]), ("2026-09-02", "2026-09-14"))
        self.assertEqual([item["sku_id"] for item in store["products"]], ["SKU-01", "SKU-02"])
        self.assertEqual(len(store["orders"]), 3)
        self.assertEqual(store["orders"][0]["approved_at"], "2026-09-02 11:05:00")

    def test_missing_field_stays_missing_instead_of_zero(self):
        store = build_store(TEMPLATE)
        bare = [row for row in store["orders"] if row["order_id"] == "A1003"][0]
        self.assertIsNone(bare["carrier_handoff_at"])
        self.assertIsNone(bare["delivered_at"])
        self.assertEqual(bare["reviews"], [])
        self.assertEqual(describe(store)["missing_delivery_dates"], 1)

    def test_rows_of_one_order_merge_into_one_order(self):
        text = HEAD + ("A1,SKU-01,2026-09-02,2026-09-02 10:00,2026-09-02 12:00,2026-09-10,2026-09-09,5,2026-09-11\n"
                       "A1,SKU-02,2026-09-02,2026-09-02 10:00,2026-09-02 12:00,2026-09-10,2026-09-09,3,2026-09-12\n")
        store = build_store(text)
        self.assertEqual(len(store["orders"]), 1)
        self.assertEqual(len(store["orders"][0]["items"]), 2)
        self.assertEqual([item["score"] for item in store["orders"][0]["reviews"]], [5])

    def test_header_with_unknown_extra_columns_is_accepted(self):
        text = ("order_id,sku_id,purchased_at,buyer_city\n"
                "A1,SKU-01,2026-09-02,Osasco\n")
        self.assertEqual(len(build_store(text)["orders"]), 1)

    def test_missing_required_column_is_refused(self):
        with self.assertRaisesRegex(InputError, "必需的列"):
            build_store("order_id,sku_id\nA1,SKU-01\n")

    def test_bad_date_is_refused_with_its_line(self):
        text = HEAD + "A1,SKU-01,02/09/2026,,,2026-09-10,2026-09-09,5,\n"
        with self.assertRaisesRegex(InputError, "第 2 行"):
            build_store(text)

    def test_dates_out_of_order_are_refused(self):
        cases = [
            "A1,SKU-01,2026-09-02,2026-09-01 09:00,,,,\n",
            "A1,SKU-01,2026-09-02,2026-09-02 09:00,2026-09-02 08:00,,,\n",
            "A1,SKU-01,2026-09-02,,,2026-09-10,2026-09-01,,\n",
        ]
        for row in cases:
            with self.subTest(row=row):
                with self.assertRaisesRegex(InputError, "早于"):
                    build_store(HEAD + row)

    def test_review_score_outside_range_is_refused(self):
        for score in ("0", "6", "4.5"):
            with self.subTest(score=score):
                with self.assertRaises(InputError):
                    build_store(HEAD + f"A1,SKU-01,2026-09-02,,,,,{score},\n")

    def test_empty_file_is_refused(self):
        for text in ("", "   \n", HEAD):
            with self.subTest(text=text):
                with self.assertRaises(InputError):
                    build_store(text)

    def test_oversized_file_is_refused(self):
        with self.assertRaisesRegex(InputError, "4 MB"):
            build_store("x" * (4 * 1024 * 1024 + 1))

    def test_too_many_rows_are_refused(self):
        body = "".join(f"A{i},SKU-01,2026-09-02,,,,,,\n" for i in range(MAX_ROWS + 1))
        with self.assertRaisesRegex(InputError, str(MAX_ROWS)):
            build_store(HEAD + body)

    def test_non_utf8_is_refused(self):
        with self.assertRaisesRegex(InputError, "UTF-8"):
            build_store((HEAD + "A1,测试款,2026-09-02,,,,,,\n").encode("gbk"))

    def test_identical_input_gives_identical_fingerprint(self):
        one = build_store(TEMPLATE)["source_sha256"]
        two = build_store(TEMPLATE)["source_sha256"]
        self.assertEqual(one, two)
        self.assertEqual(len(one["csv"]), 64)


if __name__ == "__main__":
    unittest.main()


def _xlsx(rows, shared=True):
    """最小 xlsx：只用标准库拼 zip，避免测试依赖 openpyxl。"""
    from io import BytesIO
    from zipfile import ZIP_DEFLATED, ZipFile

    strings = {}
    body = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            reference = f"{chr(65 + c)}{r}"
            if value is None:
                continue
            if shared and isinstance(value, str):
                strings.setdefault(value, len(strings))
                cells.append(f'<c r="{reference}" t="s"><v>{strings[value]}</v></c>')
            elif isinstance(value, str):
                cells.append(f'<c r="{reference}" t="inlineStr"><is><t>{value}</t></is></c>')
            else:
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
        body.append(f'<row r="{r}">{"".join(cells)}</row>')

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                 f'<sheetData>{"".join(body)}</sheetData></worksheet>')
        book.writestr("xl/worksheets/sheet1.xml", sheet)
        if shared:
            items = "".join(f"<si><t>{text}</t></si>" for text in strings)
            book.writestr("xl/sharedStrings.xml",
                          '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                          f'{items}</sst>')
    return buffer.getvalue()


class ExcelUploadTest(unittest.TestCase):
    def test_xlsx_with_header_and_shared_strings(self):
        rows = [
            ["order_id", "sku_id", "purchased_at", "approved_at", "carrier_handoff_at",
             "estimated_delivery_at", "delivered_at", "review_score", "review_at"],
            ["E1", "SKU-07", 46300.0, 46367.0, 46368.0, 46372.0, 46373.0, 2, 46374.0],
        ]
        store = read_upload(_xlsx(rows), "orders.xlsx")
        self.assertEqual((store["history_start"], store["history_end"]), ("2026-10-05", "2026-10-05"))
        self.assertEqual(store["orders"][0]["items"], [{"sku_id": "SKU-07"}])
        self.assertEqual([review["score"] for review in store["orders"][0]["reviews"]], [2])

    def test_xlsx_columns_follow_the_header_order(self):
        rows = [
            ["sku_id", "order_id", "review_score", "purchased_at"],
            ["SKU-02", "E2", 5, "2026-09-02"],
        ]
        store = read_upload(_xlsx(rows, shared=False), "orders.xlsx")
        self.assertEqual(store["orders"][0]["order_id"], "E2")
        self.assertEqual(store["products"], [{"sku_id": "SKU-02", "name": ""}])

    def test_xlsx_without_header_reads_by_position(self):
        rows = [["E3", "SKU-03", "2026-09-02"]]
        store = read_upload(_xlsx(rows), "no-header.xlsx")
        self.assertEqual(store["orders"][0]["order_id"], "E3")

    def test_xlsx_missing_required_column_is_refused(self):
        rows = [["order_id", "purchased_at"], ["E4", "2026-09-02"]]
        with self.assertRaisesRegex(InputError, "必需的列"):
            read_upload(_xlsx(rows), "bad.xlsx")

    def test_xlsx_dates_as_plain_numbers_still_parse(self):
        store = build_store(HEAD + "E5,SKU-01,46300,,,46310,46320,,\n")
        self.assertEqual(store["orders"][0]["purchased_at"], "2026-10-05 00:00:00")

    def test_old_xls_is_refused_with_a_way_out(self):
        with self.assertRaisesRegex(InputError, "另存为"):
            read_upload(b"\xd0\xcf\x11\xe0" + b"\x00" * 64, "legacy.xls")

    def test_csv_bytes_still_work_through_read_upload(self):
        store = read_upload(TEMPLATE.encode("utf-8"), "orders.csv")
        self.assertEqual(len(store["orders"]), 3)

    def test_broken_zip_is_refused(self):
        with self.assertRaisesRegex(InputError, "读不出表格"):
            read_upload(b"PK\x03\x04not really", "broken.xlsx")


class AnyFormatUploadTest(unittest.TestCase):
    CHINESE = ("订单编号\t商品编号\t下单时间\t付款时间\t发货时间\t承诺送达\t签收时间\t评分\t评价时间\t备注\n"
               "T-1\tSKU-A1\t2026年9月2日 10:12\t2026/9/2 11:05\t2026/9/3 9:30\t2026-09-12\t2026-09-15\t2星\t2026-09-17\t顺丰\n")

    def test_tab_separated_chinese_headers_are_mapped(self):
        store = read_upload(self.CHINESE.encode("utf-8"), "店铺订单导出.tsv")
        self.assertEqual(store["orders"][0]["approved_at"], "2026-09-02 11:05:00")
        self.assertEqual(store["orders"][0]["reviews"][0]["score"], 2)
        self.assertEqual(store["import_map"]["columns"]["delivered_at"], "签收时间")
        self.assertEqual(store["import_map"]["ignored"], ["备注"])

    def test_json_records_are_mapped(self):
        import json
        payload = [{"订单号": "J1", "sku": "SKU-J", "下单时间": "2026-10-01",
                    "预计送达": "2026-10-05", "送达时间": "2026-10-09", "评分": 1}]
        store = read_upload(json.dumps(payload, ensure_ascii=False).encode(), "orders.json")
        self.assertEqual(store["orders"][0]["delivered_at"], "2026-10-09 00:00:00")
        self.assertEqual(store["import_map"]["columns"]["review_score"], "评分")

    def test_unrecognised_required_column_reports_what_it_did_read(self):
        text = "订单编号,品名,下单时间\nT-1,猫爬架,2026-09-02\n"
        with self.assertRaisesRegex(InputError, "缺少必需的列.*订单号=订单编号"):
            read_upload(text.encode(), "half.tsv")

    def test_gbk_file_is_still_accepted(self):
        store = read_upload(self.CHINESE.encode("gbk"), "gbk.tsv")
        self.assertEqual(store["products"], [{"sku_id": "SKU-A1", "name": ""}])

    def test_pdf_is_refused_with_the_reason(self):
        with self.assertRaisesRegex(InputError, "PDF"):
            read_upload(b"%PDF-1.4\n%fake\n", "statement.pdf")


def _xlsx_book(sheets):
    """多工作表的 xlsx：sheets 是 [(表名, 行列表)]，用内联字符串。"""
    from io import BytesIO
    from zipfile import ZIP_DEFLATED, ZipFile

    def sheet_xml(rows):
        body = []
        for r, row in enumerate(rows, start=1):
            cells = "".join(
                f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{value}</t></is></c>'
                for c, value in enumerate(row) if value not in (None, ""))
            body.append(f'<row r="{r}">{cells}</row>')
        return ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<sheetData>{"".join(body)}</sheetData></worksheet>')

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as book:
        entries = "".join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>'
                          for i, (name, _) in enumerate(sheets, start=1))
        book.writestr("xl/workbook.xml",
                      '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                      f'<sheets>{entries}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i}" Type="worksheet" Target="worksheets/sheet{i}.xml"/>'
                       for i in range(1, len(sheets) + 1))
        book.writestr("xl/_rels/workbook.xml.rels",
                      '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                      f'{rels}</Relationships>')
        for i, (_, rows) in enumerate(sheets, start=1):
            book.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml(rows))
    return buffer.getvalue()


class SheetPickerTest(unittest.TestCase):
    BOOK = _xlsx_book([
        ("说明", [["这是一张说明页"], ["没有表头"]]),
        ("订单明细", [["订单号", "商品编码", "下单时间"], ["S1", "SKU-S1", "2026-09-02"]]),
    ])

    def test_first_readable_sheet_is_used_and_all_names_are_listed(self):
        store = describe(read_upload(self.BOOK, "multi.xlsx"))
        self.assertEqual(store["sheets"], ["说明", "订单明细"])
        self.assertEqual(store["sheet"], "订单明细")

    def test_unreadable_first_sheet_does_not_block_the_file(self):
        book = _xlsx_book([("封面", [["某某店铺 2026 年订单导出"]]),
                           ("Sheet2", [["订单号", "商品编码", "下单时间"], ["S9", "SKU-9", "2026-09-09"]])])
        self.assertEqual(len(read_upload(book, "cover.xlsx")["orders"]), 1)

    def test_named_sheet_is_read(self):
        store = read_upload(self.BOOK, "multi.xlsx", "订单明细")
        self.assertEqual(len(store["orders"]), 1)
        self.assertEqual(store["import_map"]["columns"]["purchased_at"], "下单时间")

    def test_unknown_sheet_lists_what_exists(self):
        with self.assertRaisesRegex(InputError, "说明、订单明细"):
            read_upload(self.BOOK, "multi.xlsx", "Sheet9")

    def test_single_sheet_file_still_works(self):
        store = describe(read_upload(_xlsx_book([("Sheet1", [["订单号", "商品编码", "下单时间"],
                                                             ["S2", "SKU-S2", "2026-09-03"]])]), "one.xlsx"))
        self.assertEqual(store["sheets"], ["Sheet1"])
        self.assertEqual(store["sheet"], "Sheet1")
