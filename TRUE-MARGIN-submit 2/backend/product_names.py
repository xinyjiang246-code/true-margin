"""Readable product labels.

Codes stay in the data and in the protocol; what a shop owner reads is a name.
"""

CATEGORY_NAMES = {
    "utilidades_domesticas": "家居用品",
    "ferramentas_jardim": "园艺工具",
    "esporte_lazer": "运动休闲",
    "beleza_saude": "美妆个护",
    "automotivo": "汽车用品",
    "construcao_ferramentas_iluminacao": "建材与照明",
    "industria_comercio_e_negocios": "商用与办公用品",
    "construcao_ferramentas_construcao": "建筑五金",
    "construcao_ferramentas_ferramentas": "五金工具",
    "moveis_decoracao": "家具装饰",
    "moveis_escritorio": "办公家具",
    "moveis_cozinha_area_de_servico_jantar_e_jardim": "餐厨与花园家具",
    "instrumentos_musicais": "乐器",
    "papelaria": "文具",
    "artes": "手工艺",
    "alimentos": "食品",
    "agro_industria_e_comercio": "农业用品",
    "cool_stuff": "潮流小物",
}


def readable(category):
    if not category:
        return "未分类商品"
    if category in CATEGORY_NAMES:
        return CATEGORY_NAMES[category]
    return category.replace("_", " ")


def name_map(products):
    """One stable, human label per product. Codes stay the key; labels never repeat."""
    rows = sorted(products, key=lambda item: item["sku_id"])

    def base_of(row):
        return (row.get("name") or "").strip() or readable(row.get("category"))

    totals = {}
    for row in rows:
        totals[base_of(row)] = totals.get(base_of(row), 0) + 1
    labels, seen = {}, {}
    for row in rows:
        base = base_of(row)
        seen[base] = seen.get(base, 0) + 1
        labels[row["sku_id"]] = base if totals[base] == 1 else f"{base} · 第{seen[base]}款"
    return labels
