"""Turn a seller's own order export into the same store shape the sample uses.

The importer accepts one flat CSV: one row per order line. It never invents a field:
a missing timestamp stays missing, so the page keeps saying 无法判断 instead of guessing.
"""

import csv
import hashlib
import io
import re
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree

from .contracts import InputError

COLUMNS = ["order_id", "sku_id", "purchased_at", "approved_at", "carrier_handoff_at",
           "estimated_delivery_at", "delivered_at", "review_score", "review_at"]
REQUIRED = ["order_id", "sku_id", "purchased_at"]
OPTIONAL_EXTRA = ["product_name"]
MAX_ROWS = 20000
MAX_BYTES = 4 * 1024 * 1024


_SERIAL = re.compile(r"^\d{4,5}(\.\d+)?$")


def _stamp(value, where, line):
    text = (value or "").strip()
    if not text:
        return None
    if _SERIAL.match(text) and 15000 <= float(text) <= 80000:
        # Excel 把日期存成自 1899-12-30 起的天数；带时间会是小数。
        return (datetime(1899, 12, 30) + timedelta(days=float(text))).strftime("%Y-%m-%d %H:%M:%S")
    normalized = text.replace("/", "-").replace("T", " ").replace("年", "-").replace("月", "-").replace("日", " ")
    normalized = normalized.strip().rstrip("Z").replace(".", "-", 2) if re.match(r"^\d{4}\.", text) else normalized.strip().rstrip("Z")
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(normalized, pattern).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    raise InputError(f"第 {line} 行的 {where} 不是可识别的日期：{text}。请用 2026-01-31 或 2026-01-31 10:20:30。")


def build_store(text, name="本店导入", aliases=None):
    raw = text.encode("utf-8") if isinstance(text, str) else text
    if len(raw) > MAX_BYTES:
        raise InputError("文件超过 4 MB，请先按时间范围裁剪。")
    if not raw.strip():
        raise InputError("文件是空的。")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InputError("请另存为 UTF-8 编码的 CSV 再导入。") from error

    # 表头先按模板对齐（认别名），再按列名读；认不出的列记进 ignored，不静默丢。
    aligned, mapping, ignored = _canonical_rows(_delimited_rows(decoded), aliases)
    reader = csv.DictReader(io.StringIO(aligned))
    header = [column.strip() for column in reader.fieldnames or []]
    missing = [column for column in REQUIRED if column not in header]
    if missing:
        raise InputError(f"缺少必需的列：{'、'.join(LABELS[column] for column in missing)}。模板见页面的「下载模板」。")

    orders, products, names, seen = {}, set(), {}, 0
    for line, row in enumerate(reader, start=2):
        if not any((value or "").strip() for value in row.values()):
            continue
        seen += 1
        if seen > MAX_ROWS:
            raise InputError(f"超过 {MAX_ROWS} 行，请先按时间范围裁剪。")
        order_id = (row.get("order_id") or "").strip()
        sku = (row.get("sku_id") or "").strip()
        if not order_id:
            raise InputError(f"第 {line} 行缺少 order_id。")
        if not sku:
            raise InputError(f"第 {line} 行缺少 sku_id。")
        purchased = _stamp(row.get("purchased_at"), "purchased_at", line)
        approved = _stamp(row.get("approved_at"), "approved_at", line)
        handoff = _stamp(row.get("carrier_handoff_at"), "carrier_handoff_at", line)
        estimated = _stamp(row.get("estimated_delivery_at"), "estimated_delivery_at", line)
        delivered = _stamp(row.get("delivered_at"), "delivered_at", line)
        if approved and purchased and approved < purchased:
            raise InputError(f"第 {line} 行 approved_at 早于 purchased_at。")
        if handoff and approved and handoff < approved:
            raise InputError(f"第 {line} 行 carrier_handoff_at 早于 approved_at。")
        if delivered and purchased and delivered < purchased:
            raise InputError(f"第 {line} 行 delivered_at 早于 purchased_at。")

        score = (row.get("review_score") or "").strip().replace("星", "").replace("分", "")
        if re.fullmatch(r"\d+(\.0+)?", score or "x"):
            score = score.split(".")[0]
        if score and not score.isdigit():
            raise InputError(f"第 {line} 行 review_score 需要是 1–5 的整数。")
        if score and not 1 <= int(score) <= 5:
            raise InputError(f"第 {line} 行 review_score 超出 1–5。")

        products.add(sku)
        if row.get("product_name") and sku not in names:
            names[sku] = row["product_name"].strip()[:60]
        order = orders.get(order_id)
        if order is None:
            order = orders[order_id] = {
                "order_id": order_id, "purchased_at": purchased, "approved_at": approved,
                "carrier_handoff_at": handoff, "estimated_delivery_at": estimated,
                "delivered_at": delivered, "items": [], "reviews": [],
            }
        order["items"].append({"sku_id": sku})
        # 一张单只记一条评价：同单多行时只认第一次出现的分数。
        if score and not order["reviews"]:
            order["reviews"].append({"score": int(score), "answered_at": _stamp(row.get("review_at"), "review_at", line)})

    if not orders:
        raise InputError("没有读到任何订单行。")

    rows = sorted(orders.values(), key=lambda item: (item["purchased_at"] or "", item["order_id"]))
    starts = [row["purchased_at"] for row in rows if row["purchased_at"]]
    if not starts:
        raise InputError("所有订单都缺 purchased_at，无法确定时间范围。")
    store = {
        "name": name,
        "country": "", "currency": "", "source_url": "店主导出的订单表",
        "source_license": "店主提供，未核验来源",
        "seller_id": "", "history_start": min(starts)[:10], "history_end": max(starts)[:10],
        "products": [{"sku_id": sku, "name": names.get(sku, "")} for sku in sorted(products)],
        "orders": rows,
    }
    store["import_map"] = {"columns": mapping, "ignored": ignored, "file": ""}
    store["source_sha256"] = {
        "orders": hashlib.sha256("\n".join(sorted(orders)).encode()).hexdigest(),
        "csv": hashlib.sha256(raw).hexdigest(),
    }
    return store


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

SYNONYMS = {
    "order_id": ("orderid", "订单号", "订单编号", "订单id", "子订单号", "order", "orderno", "订单"),
    "sku_id": ("skuid", "sku", "商品编号", "商品id", "商品编码", "货号", "款式编码", "款号", "productid", "商品"),
    "purchased_at": ("purchasedat", "下单时间", "下单日期", "订单创建时间", "创建时间", "成交时间", "createdat", "purchasetime", "下单"),
    "approved_at": ("approvedat", "审核时间", "付款时间", "支付时间", "paidat", "订单审核时间", "付款"),
    "carrier_handoff_at": ("carrierhandoffat", "发货时间", "揽收时间", "交接时间", "交给承运商时间", "shippedat", "handoffat", "发货"),
    "estimated_delivery_at": ("estimateddeliveryat", "预计送达时间", "预计送达", "承诺送达时间", "预计到达时间", "estimateddelivery", "承诺送达"),
    "delivered_at": ("deliveredat", "送达时间", "签收时间", "妥投时间", "完成时间", "deliveredtime", "签收", "送达"),
    "review_score": ("reviewscore", "评分", "星级", "评价分数", "评价星级", "rating", "star", "score"),
    "review_at": ("reviewat", "评价时间", "评论时间", "评价日期", "reviewtime", "评论"),
    "product_name": ("productname", "商品名称", "品名", "产品名称", "商品名", "货品名称", "title"),
}
_LOOKUP = {alias: column for column, aliases in SYNONYMS.items() for alias in aliases}
LABELS = {"order_id": "订单号", "sku_id": "商品编号", "product_name": "商品名称", "purchased_at": "下单时间",
          "approved_at": "审核/付款时间", "carrier_handoff_at": "交接承运商时间",
          "estimated_delivery_at": "预计送达时间", "delivered_at": "实际送达时间",
          "review_score": "评分", "review_at": "评价时间"}


def _squash(text):
    return re.sub(r"[\s_\-()（）:：/\\.]", "", str(text or "")).lower()


def _canonical(header, lookup=None):
    lookup = _LOOKUP if lookup is None else lookup
    key = _squash(header)
    if not key:
        return None
    if key in lookup:
        return lookup[key]
    for alias, column in lookup.items():
        if len(alias) >= 2 and (alias in key or key in alias):
            return column
    return None


def _column_index(reference):
    letters = "".join(ch for ch in reference if ch.isalpha())
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch.upper()) - 64)
    return max(index - 1, 0)


def _cell_text(cell, shared):
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(_NS + "t"))
    value = cell.find(_NS + "v")
    text = "" if value is None else (value.text or "")
    if kind == "s" and text:
        try:
            return shared[int(text)]
        except (ValueError, IndexError):
            return ""
    return text


def _xlsx_sheets(book):
    """按工作簿里的顺序返回 [(表名, 文件路径)]。"""
    names = set(book.namelist())
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
        rels = {}
        for rel in ElementTree.fromstring(book.read("xl/_rels/workbook.xml.rels")).iter(
                "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"):
            target = rel.get("Target") or ""
            target = target[1:] if target.startswith("/") else "xl/" + target.lstrip("./")
            rels[rel.get("Id")] = target
        sheets = []
        for sheet in ElementTree.fromstring(book.read("xl/workbook.xml")).iter(_NS + "sheet"):
            path = rels.get(sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"))
            if path and path in names:
                sheets.append((sheet.get("name") or path, path))
        if sheets:
            return sheets
    return [(name.rsplit("/", 1)[-1].replace(".xml", ""), name) for name in
            sorted(name for name in names if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))]


def _xlsx_rows(raw, sheet=""):
    try:
        book = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as error:
        raise InputError("这个文件读不出表格，请存成 .xlsx 或 CSV 再导入。") from error
    sheets = _xlsx_sheets(book)
    if not sheets:
        raise InputError("Excel 里没有找到工作表。")
    titles = [name for name, _ in sheets]
    if sheet and sheet not in titles:
        raise InputError(f"Excel 里没有名为「{sheet}」的工作表，现有：{'、'.join(titles)}。")
    path = [item for name, item in sheets if name == sheet][0] if sheet else sheets[0][1]
    names = set(book.namelist())
    shared = []
    if "xl/sharedStrings.xml" in names:
        for item in ElementTree.fromstring(book.read("xl/sharedStrings.xml")).iter(_NS + "si"):
            shared.append("".join(node.text or "" for node in item.iter(_NS + "t")))
    rows = []
    for row in ElementTree.fromstring(book.read(path)).iter(_NS + "row"):
        cells = {}
        for cell in row.iter(_NS + "c"):
            cells[_column_index(cell.get("r") or "")] = _cell_text(cell, shared).strip()
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(index, "") for index in range(width)])
    return [row for row in rows if any(row)]


def _delimited_rows(text):
    head = text.splitlines()[0] if text.splitlines() else ""
    delimiter = "\t" if head.count("\t") > head.count(",") else (";" if head.count(";") > head.count(",") else ",")
    return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]


def _json_rows(text):
    import json

    try:
        payload = json.loads(text)
    except ValueError as error:
        raise InputError("这个 JSON 读不出来，请确认是订单数组或导出工具的原始 JSON。") from error
    if isinstance(payload, dict):
        for key in ("orders", "items", "data", "rows", "list"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise InputError("JSON 里没有读到订单数组。")
    keys = []
    for record in payload:
        for key in record:
            if key not in keys:
                keys.append(key)
    return [keys] + [[str(record.get(key, "") if record.get(key) is not None else "") for key in keys]
                     for record in payload if isinstance(record, dict)]


def _canonical_rows(rows, aliases=None):
    """把任意表头对齐到模板九列；认不出表头就按位置读，认不出必填列就报错。"""
    header = [str(cell).strip() for cell in rows[0]]
    lookup = dict(_LOOKUP)
    # 来源插件里的别名补充进来：换一套店后台的表头也能认。
    for column, names in (aliases or {}).items():
        if column not in COLUMNS + OPTIONAL_EXTRA:
            continue
        for name in names:
            lookup.setdefault(_squash(name), column)
    find = lambda name: _canonical(name, lookup)
    mapping = {}
    for index, name in enumerate(header):
        column = find(name)
        if column and column not in mapping:
            mapping[column] = index
    canonical = COLUMNS + OPTIONAL_EXTRA
    has_header = len(mapping) >= 2  # 单格命中可能是数据本身，比如 "SKU-03"
    if has_header:
        missing = [column for column in REQUIRED if column not in mapping]
        if missing:
            raise InputError(f"表头里缺少必需的列：{'、'.join(LABELS[column] for column in missing)}。"
                             f"认出的列：{'、'.join(f'{LABELS[column]}={header[index]}' for column, index in mapping.items())}。")
        body = rows[1:]
        rows = [[row[mapping[column]] if column in mapping and mapping[column] < len(row) else ""
                 for column in canonical] for row in body]
        ignored = [name for name in header if name and find(name) not in canonical]
    else:
        if len(header) < len(REQUIRED):
            raise InputError("表里没有表头也没有足够的列。请用「下载模板」里的九列结构，或补一行列名。")
        rows = [[row[index] if index < len(row) else "" for index in range(len(COLUMNS))] for row in rows]
        ignored = []
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(canonical)
    writer.writerows(rows)
    return text.getvalue(), {column: header[index] for column, index in mapping.items()}, ignored


def read_upload(raw, filename="", sheet="", aliases=None):
    """CSV / TSV / TXT / XLSX / JSON 都走同一条校验；PDF、图片、.xls 说明为什么读不了。"""
    sheets = []
    mapping, ignored = {}, []
    if raw[:2] == b"PK":
        try:
            book = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile as error:
            raise InputError("这个文件读不出表格，请存成 .xlsx 或 CSV 再导入。") from error
        sheets = [title for title, _ in _xlsx_sheets(book)]
        first_error = None
        for title in ([sheet] if sheet else sheets):
            try:
                rows = _xlsx_rows(raw, title)
                csv_text, mapping, ignored = _canonical_rows(rows, aliases)
                sheet = title
                break
            except InputError as error:
                first_error = first_error or error
                if sheet:  # 用户点名的工作表读不了，就直接说原因
                    raise
        else:
            raise InputError(f"这几个工作表都读不出订单表：{'、'.join(sheets)}。第一个问题：{first_error}")
    elif raw[:4] == b"\xd0\xcf\x11\xe0":
        raise InputError("旧版 .xls 是二进制格式，读不了。请在 Excel 里另存为 .xlsx 或 CSV。")
    elif raw[:4] == b"%PDF":
        raise InputError("PDF 里的表格要先转成 Excel 或 CSV。扫描件和图片需要文字识别，这条路径还没做。")
    elif raw[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"RIFF"):
        raise InputError("图片不是表格文件。请先把表格数据导出成 Excel 或 CSV。")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("gbk")
            except UnicodeDecodeError as error:
                raise InputError("请另存为 UTF-8 编码的 CSV 再导入。") from error
        if not text.strip():
            raise InputError("文件是空的。")
        rows = _json_rows(text) if text.lstrip()[:1] in "[{" else _delimited_rows(text)
        if not rows:
            raise InputError("这张表是空的。")
        csv_text, mapping, ignored = _canonical_rows(rows, aliases)
    store = build_store(csv_text)
    store["import_map"] = {"columns": mapping, "ignored": ignored, "file": filename or "",
                           "sheets": sheets, "sheet": (sheet or (sheets[0] if sheets else ""))}
    return store


def describe(store):
    rows = store["orders"]
    return {"name": store["name"], "orders": len(rows), "products": len(store["products"]),
            "skus": [item["sku_id"] for item in store["products"]][:200],
            "product_names": {item["sku_id"]: item.get("name", "") for item in store["products"]},
            "start": store["history_start"], "end": store["history_end"],
            "columns": store.get("import_map", {}).get("columns", {}),
            "ignored": store.get("import_map", {}).get("ignored", []),
            "sheets": store.get("import_map", {}).get("sheets", []),
            "sheet": store.get("import_map", {}).get("sheet", ""),
            "missing_delivery_dates": sum(1 for row in rows if not (row.get("delivered_at") and row.get("estimated_delivery_at")))}


TEMPLATE = """order_id,sku_id,purchased_at,approved_at,carrier_handoff_at,estimated_delivery_at,delivered_at,review_score,review_at
A1001,SKU-01,2026-09-02 10:12:00,2026-09-02 11:05:00,2026-09-03 09:30:00,2026-09-12,2026-09-15,2,2026-09-17
A1002,SKU-01,2026-09-08 15:40:00,2026-09-09 08:20:00,2026-09-09 17:10:00,2026-09-18,2026-09-17,5,2026-09-20
A1003,SKU-02,2026-09-14 09:00:00,2026-09-14 09:40:00,,2026-09-24,,,
"""
