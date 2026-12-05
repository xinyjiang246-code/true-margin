# Online Retail 完整参考数据

2026-12-05 适用性修正。用户已明确排除这批 2010–2011 年交易作为 2026 年美区模拟店铺的母样本。完整文件保留用于导入、清洗和计算测试，当前不参与经营参数校准。


完整公开工作簿已获取。数据作者为 Daqing Chen，原发布为 UCI Online Retail（2015），DOI `10.24432/C5BW33`，使用 CC BY 4.0。它记录英国注册线上零售商在 2010-12-01 至 2011-12-09 的历史交易，顾客分布多个国家，含批发顾客。数据属于公共参考材料，不代表模拟美区小店的实际经营。[UCI 原发布](https://archive.ics.uci.edu/dataset/352/online+retail) · [许可](https://creativecommons.org/licenses/by/4.0/)

## 文件

| 文件 | 内容 |
| --- | --- |
| `Online Retail.xlsx` | 未修改的完整工作簿，541,909 条数据行、8 列，文件 23,715,344 字节 |
| `storage-reference-uk.csv` | 英国顾客、收纳袋／收纳盒／收纳方盒候选 SKU 的参考切片，8 个 SKU、2,626 条原始行；增加原始记录序号 |
| `profile.json` | 全量记录的日期、缺失、取消前缀、负数量、重复行及候选商品统计 |
| `source-manifest.json` | 来源、镜像、许可、摘要、时间和适用边界 |
| `workbook-verification.json` | Excel 全量读取和 CSV 镜像的内容核对记录 |

每行是发票明细，不能直接称为一笔订单。商品候选统计中的 `positive_sales_invoices` 为该 SKU 的去重销售发票标识数，筛选条件为正数量、正单价且发票号无 C 前缀；它不证明付款完成或交付完成。`positive_sales_units` 为相同条件下的商品数量。价格单位保留 GBP。

参考切片先用商品描述中的 STORAGE BAG、STORAGE BOX、STORAGE CUBES 找到英国顾客记录中的 SKU，再保留这些 SKU 的全部英国记录。取消、负数量、重复记录和缺失仍保留，尚未清洗为可直接训练的数据。`source_record_index` 从完整 CSV 的第一条数据记录起按 1 计数；对应工作簿的数据记录顺序，Excel 行号为该值加 1。切片从已核验的 CSV 镜像导出为 UTF-8，完整 Excel 未改写。

## 完整性与获取过程

UCI 官方元数据 API 可访问，原大文件直链速度较慢，测试的 Range 请求返回 200 而未按范围响应。镜像原始域名连接重置，随后改用 GitHub 官方 Git blob API，逐段检查 206 响应、Content-Range 与字节数，合并后核对 Git blob 摘要。另从 Kaggle 获取完整 CSV 压缩包，核对 CRC 和 UCI 公布的 541,909 条记录。[Excel 镜像](https://github.com/amir-hojjati/Data-Analysis-Online-Retail-Transactions/blob/master/Original-Dataset/Online%20Retail.xlsx) · [CSV 镜像](https://www.kaggle.com/datasets/carrie1/ecommerce-data)

工作簿 SHA-256 为 `43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d`，对应 Git blob SHA-1 为 `a58636c3714c4cca4e2e1cfe9a1fcb28af30494e`。这些摘要证明文件与所选镜像版本一致；未取得 UCI 原始二进制包的独立摘要。

Excel 与 CSV 比较统一发票及 SKU 的文本表示、数字十进制表示和日期格式。核验发现第 420,392 条记录的 Description 在 Excel 中为数值 20713，在 CSV 中为文本 20713；将描述字段统一为文本，不改动原文件。最终结果以 `workbook-verification.json` 记录为准。

## 本机复验

复验脚本只读原文件，检查摘要、ZIP CRC、全量数据行、内容摘要与参考切片。使用本机已安装 openpyxl 的随附 Python，无需增加项目运行依赖。完整扫描需要一些时间。

```sh
/Users/s/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -B scripts/verify_retail_download.py
```

## 后续用途

可据此筛选相近商品、分析普通销售与购物篮结构，之后在真实留出时间段上做预测回测。缺少直播场次、点击购买链路、当前库存、进货成本和确认产能，不能据此直接估计美区直播转化率、毛利或库存。该来源能够约束模拟生成的部分参数，生成结果应继续标注合成。方法与备选见 [模拟数据研究](../../../research/data-grounded-simulation.md)。
