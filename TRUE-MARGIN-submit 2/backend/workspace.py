"""Local workspace for uploaded records and read-only exploratory SQL."""

import base64
import binascii
import csv
import hashlib
import io
import json
import math
import posixpath
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from contextlib import closing
from pathlib import Path

from .contracts import InputError

MAX_FILE = 4 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 120
DATA_TABLE = re.compile(r"data_[1-9][0-9]*\Z")
FIELD_HINTS = {
    "sku": {"sku", "product_id", "商品编号", "商品编码"},
    "date": {"date", "order_date", "created_at", "下单时间", "日期"},
    "order_id": {"order_id", "订单号", "订单编号"},
    "amount": {"sales_amount", "revenue", "销售金额", "net_sales", "gross_sales"},
    "channel": {"channel", "source", "渠道", "来源"},
}


def identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _headers(headers):
    headers = [str(name).strip() for name in headers]
    if not headers or len(headers) > MAX_COLUMNS or any(not name or "\0" in name or len(name) > 160 for name in headers):
        raise InputError("请提供有效表头，最多 120 列。")
    if len({name.casefold() for name in headers}) != len(headers):
        raise InputError("字段名重复，请先修改源文件。")
    return headers


def _sheet_rows(raw):
    """Read the first XLSX sheet; preserve numeric/date serials without guessing units."""
    main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    package_rel = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 500 or sum(item.file_size for item in archive.infolist()) > 16 * MAX_FILE:
                raise InputError("Excel 解压后的内容超出限制。")
            def read_xml(path):
                text = archive.read(path)
                if b"<!DOCTYPE" in text.upper():
                    raise InputError("Excel XML 格式不受支持。")
                return ET.fromstring(text)
            book = read_xml("xl/workbook.xml")
            sheet = book.find(f"{main}sheets/{main}sheet")
            if sheet is None:
                raise InputError("Excel 没有工作表。")
            sheet_id = sheet.attrib[rel + "id"]
            relations = read_xml("xl/_rels/workbook.xml.rels")
            target = next(item.attrib["Target"] for item in relations.findall(package_rel + "Relationship")
                          if item.attrib["Id"] == sheet_id and item.get("TargetMode") != "External")
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
            if not path.startswith("xl/worksheets/"):
                raise InputError("无法识别 Excel 工作表路径。")
            shared = []
            if "xl/sharedStrings.xml" in archive.namelist():
                strings = read_xml("xl/sharedStrings.xml")
                shared = ["".join(item.itertext()) for item in strings.findall(main + "si")]
            grid = read_xml(path)
            width = 0
            for number, row in enumerate(grid.findall(f"{main}sheetData/{main}row")):
                cells = {}
                for column, cell in enumerate(row.findall(main + "c")):
                    match = re.match(r"([A-Z]+)[1-9][0-9]*$", cell.get("r", ""))
                    if match:
                        column = 0
                        for letter in match[1]:
                            column = column * 26 + ord(letter) - 64
                        column -= 1
                    if column >= MAX_COLUMNS:
                        raise InputError("Excel 第一张表超出列数限制。")
                    value = cell.findtext(main + "v")
                    if cell.get("t") == "s" and value is not None:
                        value = shared[int(value)]
                    if cell.get("t") == "inlineStr":
                        value = "".join(cell.find(main + "is").itertext())
                    cells[column] = value
                used = max(cells, default=-1) + 1
                if number == 0:
                    width = used
                elif used > width:
                    raise InputError("Excel 数据使用了表头范围以外的列。")
                if used:
                    yield [cells.get(index) for index in range(width)]
    except (zipfile.BadZipFile, ET.ParseError, KeyError, IndexError, StopIteration, AttributeError) as error:
        raise InputError("无法读取这份 XLSX，请核对文件或另存为 CSV。") from error


def _parse(filename, raw):
    ext = Path(filename).suffix.lower()
    if ext == ".json":
        records = json.loads(raw)
        if not isinstance(records, list) or not records or len(records) > MAX_ROWS or any(not isinstance(row, dict) for row in records):
            raise InputError("JSON 请使用 1 至 50,000 条对象记录组成的数组。")
        original = list(dict.fromkeys(key for row in records for key in row))
        headers = _headers(original)
        data = ([row.get(key) for key in original] for row in records)
    else:
        if ext == ".csv":
            data = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        elif ext == ".xlsx":
            data = iter(_sheet_rows(raw))
        else:
            raise InputError("支持 UTF-8 CSV、JSON 及 XLSX。")
        first = next(data, None)
        if first is None or any(name is None for name in first):
            raise InputError("文件缺少完整的第一行表头。")
        headers = _headers(first)
    rows = []
    for row in data:
        if len(rows) >= MAX_ROWS:
            raise InputError("每份文件最多 50,000 行。")
        if len(row) != len(headers):
            raise InputError(f"第 {len(rows) + 2} 行的字段数与表头不一致。")
        if any(isinstance(cell, (list, dict)) for cell in row):
            raise InputError("请先展开嵌套字段。")
        if any(isinstance(cell, float) and not math.isfinite(cell) for cell in row):
            raise InputError("文件含无效数字。")
        rows.append([None if cell is None or cell == "" else str(cell) for cell in row])
    if not rows:
        raise InputError("文件没有数据行。")
    return headers, rows


def _profile(headers, rows):
    fields = []
    for header, values in zip(headers, zip(*rows), strict=True):
        present = [value for value in values if value is not None]
        integer = all(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,17})", value) for value in present)
        numeric = all(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?", value) for value in present)
        kind = "INTEGER" if present and integer else "REAL" if present and numeric else "TEXT"
        candidates = [name for name, aliases in FIELD_HINTS.items() if header.casefold() in aliases]
        fields.append({"name": header, "type": kind, "missing": len(rows) - len(present), "candidates": candidates})
    return fields


class Workspace:
    def __init__(self, path):
        self.path = Path(path).resolve()

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        db.execute("""CREATE TABLE IF NOT EXISTS datasets (
            id INTEGER PRIMARY KEY, name TEXT, digest TEXT, row_count INTEGER, fields TEXT,
            mapping TEXT NOT NULL, supersedes INTEGER, active INTEGER NOT NULL DEFAULT 1)""")
        return db

    def datasets(self):
        if not self.path.exists():
            return []
        with closing(self._write()) as db:
            records = db.execute("SELECT id,name,digest,row_count,fields,mapping,supersedes,active FROM datasets ORDER BY id DESC")
            return [{"id": id_, "table": f"data_{id_}", "name": name, "sha256": digest,
                     "rows": count, "fields": json.loads(fields), "mapping": json.loads(mapping),
                     "supersedes": prior, "active": bool(active)}
                    for id_, name, digest, count, fields, mapping, prior, active in records]

    def upload(self, request):
        filename = request.get("name")
        content = request.get("content")
        prior = request.get("replace")
        if not isinstance(filename, str) or not filename or len(filename) > 220 or not isinstance(content, str):
            raise InputError("文件名或内容无效。")
        if prior is not None and (type(prior) is not int or prior < 1):
            raise InputError("替换目标无效。")
        try:
            raw = base64.b64decode(content, validate=True)
            if not 0 < len(raw) <= MAX_FILE:
                raise InputError("单文件需小于 4 MiB。")
            headers, rows = _parse(filename, raw)
        except (UnicodeError, csv.Error, binascii.Error, json.JSONDecodeError) as error:
            raise InputError(f"无法读取文件：{error}") from error
        fields = _profile(headers, rows)
        digest = hashlib.sha256(raw).hexdigest()
        with closing(self._write()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if prior is not None and not db.execute("SELECT 1 FROM datasets WHERE id=? AND active=1", (prior,)).fetchone():
                raise InputError("旧版本不存在或已被替换。")
            id_ = db.execute("INSERT INTO datasets (name,digest,row_count,fields,mapping,supersedes) VALUES (?,?,?,?,?,?)",
                             (filename, digest, len(rows), json.dumps(fields), "{}", prior)).lastrowid
            table = f"data_{id_}"
            definitions = ", ".join(identifier(field["name"]) + " " + field["type"] for field in fields)
            db.execute(f"CREATE TABLE {table} ({definitions})")
            placeholders = ",".join("?" for _ in fields)
            db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
            if prior is not None:
                db.execute("UPDATE datasets SET active=0 WHERE id=?", (prior,))
        return {"id": id_, "datasets": self.datasets()}

    def confirm(self, request):
        id_, mapping = request.get("id"), request.get("mapping")
        if type(id_) is not int or not isinstance(mapping, dict) or set(mapping) - {*FIELD_HINTS, "amount_basis"}:
            raise InputError("字段映射不完整。")
        with closing(self._write()) as db, db:
            stored = db.execute("SELECT fields FROM datasets WHERE id=? AND active=1", (id_,)).fetchone()
            if not stored:
                raise InputError("当前文件不存在。")
            fields = {field["name"] for field in json.loads(stored[0])}
            selected = [value for key, value in mapping.items() if key != "amount_basis"]
            if any(not isinstance(value, str) or value not in fields for value in selected):
                raise InputError("只能映射上传文件中的字段。")
            if "amount" in mapping and mapping.get("amount_basis") not in {"gross", "net", "unknown"}:
                raise InputError("请确认金额是毛额、净额或口径未知。")
            if "amount_basis" in mapping and "amount" not in mapping:
                raise InputError("请先选择金额列。")
            db.execute("UPDATE datasets SET mapping=? WHERE id=?", (json.dumps(mapping), id_))
        return {"datasets": self.datasets()}

    def query(self, sql):
        if not isinstance(sql, str) or len(sql) > 6000 or not re.match(r"^\s*(SELECT|WITH)\b", sql, re.I):
            raise InputError("请提交一条只读 SELECT 或 WITH 查询。")
        if not self.path.exists():
            raise InputError("先上传至少一份文件。")
        versions = {item["table"]: item for item in self.datasets()}
        sources = set()
        functions = {"abs", "avg", "coalesce", "count", "date", "datetime", "group_concat", "ifnull", "instr", "julianday",
                     "length", "lower", "ltrim", "max", "min", "nullif", "printf", "replace", "round", "rtrim", "strftime",
                     "substr", "sum", "time", "total", "trim", "typeof", "upper"}

        def authorize(action, first, second, database, trigger):
            if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_FUNCTION and second in functions:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and first and DATA_TABLE.fullmatch(first) and first in versions:
                sources.add(first)
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        ticks = 0

        def limit():
            nonlocal ticks
            ticks += 1
            return ticks > 1000

        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.set_authorizer(authorize)
            db.set_progress_handler(limit, 1000)
            try:
                cursor = db.execute(sql)
                columns = [entry[0] for entry in cursor.description]
                if len(columns) > MAX_COLUMNS:
                    raise InputError("查询结果列数超过限制。")
                rows = cursor.fetchmany(201)
            except sqlite3.Error as error:
                raise InputError(f"查询未执行：{error}") from error
        if not sources:
            raise InputError("查询必须引用已上传的数据表。")
        return {"sql": sql, "columns": columns, "rows": rows[:200], "truncated": len(rows) > 200,
                "sources": [{"table": name, "name": versions[name]["name"], "sha256": versions[name]["sha256"]}
                            for name in sorted(sources)]}
