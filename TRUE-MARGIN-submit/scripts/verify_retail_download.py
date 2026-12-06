"""Read every workbook cell and verify the saved public reference snapshot.

Requires openpyxl. The project can use the already bundled Python runtime.
This script is read-only and does not clean or generate business data.
"""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import openpyxl


ROOT = Path(__file__).resolve().parents[1] / 'data/reference/online-retail'
FIELDS = ('InvoiceNo', 'StockCode', 'Description', 'Quantity', 'InvoiceDate',
          'UnitPrice', 'CustomerID', 'Country')


def normalize_number(value):
    if value in (None, ''):
        return ''
    return format(Decimal(str(value)).normalize(), 'f')


def main():
    path = ROOT / 'Online Retail.xlsx'
    expected = json.loads((ROOT / 'workbook-verification.json').read_text())
    profile = json.loads((ROOT / 'profile.json').read_text())
    raw = path.read_bytes()
    blob_digest = hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest()
    assert blob_digest == expected['expected_git_blob_sha1'], 'Git blob digest mismatch'
    assert hashlib.sha256(raw).hexdigest() == expected['sha256'], 'File SHA-256 mismatch'
    with ZipFile(path) as archive:
        assert archive.testzip() is None, 'Workbook member CRC mismatch'

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    digest = hashlib.sha256()
    count = 0
    try:
        rows = book['Online Retail'].iter_rows(values_only=True)
        assert next(rows) == FIELDS, 'Workbook schema mismatch'
        for invoice, sku, description, quantity, moment, price, customer, country in rows:
            normalized = [
                str(invoice), str(sku), '' if description is None else str(description), normalize_number(quantity),
                moment.isoformat(' '), normalize_number(price), normalize_number(customer), country or '',
            ]
            encoded = json.dumps(normalized, ensure_ascii=False, separators=(',', ':')).encode()
            digest.update(encoded)
            digest.update(b'\n')
            count += 1
            if count % 150000 == 0:
                print(f'已核对 {count} 行', flush=True)
    finally:
        book.close()
    assert count == expected['data_rows'] == 541909, 'Data row count mismatch'
    assert digest.hexdigest() == profile['csv_canonical_sha256'], 'CSV equivalence check failed'
    subset = ROOT / profile['storage_subset']['file']
    assert hashlib.sha256(subset.read_bytes()).hexdigest() == profile['storage_subset']['sha256']
    print('PASS 完整文件摘要、CRC、541,909 行内容及收纳参考子集校验')


if __name__ == '__main__':
    main()
