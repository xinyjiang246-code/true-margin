import unittest

from backend.imported_store import build_store, read_upload
from backend.product_names import name_map, readable


class ProductNameTest(unittest.TestCase):
    def test_category_becomes_readable_label(self):
        self.assertEqual(readable("utilidades_domesticas"), "家居用品")
        self.assertEqual(readable("some_new_category"), "some new category")

    def test_labels_are_unique_and_keep_codes_as_keys(self):
        products = [{"sku_id": f"OL-{i:02d}", "category": "utilidades_domesticas"} for i in range(1, 4)]
        labels = name_map(products)
        self.assertEqual(set(labels), {"OL-01", "OL-02", "OL-03"})
        self.assertEqual(len(set(labels.values())), 3)
        self.assertTrue(all(label.startswith("家居用品") for label in labels.values()))

    def test_single_product_in_a_category_needs_no_ordinal(self):
        labels = name_map([{"sku_id": "OL-01", "category": "papelaria"}])
        self.assertEqual(labels["OL-01"], "文具")

    def test_imported_name_wins_over_generated_label(self):
        store = build_store("order_id,sku_id,product_name,purchased_at\nA1,K-9,折叠收纳箱,2026-09-02 10:00:00\n")
        self.assertEqual(name_map(store["products"])["K-9"], "折叠收纳箱")

    def test_upload_keeps_optional_name_column(self):
        text = "订单号,商品编号,商品名称,下单时间\nA1,K-9,折叠收纳箱,2026-09-02 10:00:00\n".encode("utf-8")
        store = read_upload(text, "named.csv")
        self.assertEqual(store["products"], [{"sku_id": "K-9", "name": "折叠收纳箱"}])
        self.assertEqual(store["import_map"]["ignored"], [])


if __name__ == "__main__":
    unittest.main()


class ProductOrderCountTest(unittest.TestCase):
    def test_catalog_volume_matches_distinct_order_investigation(self):
        from types import SimpleNamespace
        from backend.server import DemoHandler
        from backend.olist_store import load_store
        from backend.store_investigation import investigate_store

        responses = []
        handler = object.__new__(DemoHandler)
        handler.path = '/api/investigation'
        handler.server = SimpleNamespace(investigation_only=True, demo_model=True, imported=None)
        handler._local_request = lambda: True
        handler._json = lambda status, response: responses.append(response)
        handler.do_GET()
        store = load_store()
        for product in responses[0]['products']:
            expected = investigate_store(store, {'sku': product['sku_id']})['summary']['orders']
            self.assertEqual(product['orders'], expected, product['sku_id'])
        primary = next(product for product in responses[0]['products'] if product['sku_id'] == 'OL-10')
        self.assertEqual(primary['orders'], 21)
