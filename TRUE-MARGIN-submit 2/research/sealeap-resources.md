# TRUE MARGIN｜SeaLeap 改编与数据资源

## 已下载和改编的范围

两个公开仓库均已下载供筛选。项目保留六个相关技能及其参考文档，分别位于 [Amazon 上游选编](vendor/sealeap-amazon) 与 [eCommerce 上游选编](vendor/sealeap-ecommerce)。保留上游 LICENSE、NOTICE 及已有第三方许可说明。未引入品牌素材、课程原文、上游安装脚本或工具配置。SeaLeap 的 MIT 许可覆盖其原创内容，第三方内容按各自条款处理。

- Amazon 仓库提交 `1283764556e61cbe56c600bbe504b8731b2254cb`，选取 TikTok Shop 订单履约和商品经营分析两个入口。 [上游仓库](https://github.com/xjli360/sealeap-amazon-skills/tree/1283764556e61cbe56c600bbe504b8731b2254cb)
- eCommerce 仓库提交 `914f920b368fd73f867e3d03af7e48b9ab1e18ed`，选取履约服务、退货反馈、商品挂链核验与趋势验证四条。 [上游仓库](https://github.com/xjli360/sealeap-ecommerce-skills/tree/914f920b368fd73f867e3d03af7e48b9ab1e18ed)

| TRUE MARGIN 改编 | 可以帮卖家做什么 | 需要真正同步或上传的数据 |
| --- | --- | --- |
| [履约异常](../plugins/commerce/fulfillment-triage.md) | 从平台状态查到仓库交接和承运商首次实扫，给按时限排序的只读待办 | 站点、订单/包裹状态与截止时间。要判断是否卡在仓库，另需仓库交接记录 |
| [售后排查](../plugins/commerce/returns-diagnosis.md) | 判断该先查商品说明、仓库拣货还是物流 | 订单行、售后原因及状态、可关联的商品/规格，以及实际物流记录 |
| [商品审核](../plugins/commerce/listing-review.md) | 给一个被驳回商品的字段级整改清单 | 平台真实驳回理由、对应商品字段、当期官方类目规则；上游挂链规则仅用于参考写法 |
| [趋势核验](../plugins/commerce/trend-validation.md) | 判断哪些搜索或内容线索值得回店查销量 | 来源、市场、期间、单位，以及可验证的店内 SKU 映射 |

以上四个是可供工作区模型规划器选择的项目内知识文档。原始 SeaLeap 内容留在研究目录，未全局安装，也不会自动解析上游工具名或动作指令。没有实际可用数据时必须列缺项；能力可用性由工具状态决定。

## 资源按用途选择

| 优先级 / 资源 | 对本项目的作用 | 适用边界 |
| --- | --- | --- |
| A · TikTok Shop 官方订单 API、Development Shop、SDK | 校验应用授权、订单状态拉取与变更同步；先验证一个订单能否从平台同步到页面，随状态变化更新待办 | 平台测试店的数据是测试订单；生产店需店铺授权。SDK 下载取决于有效应用和权限。 [订单接口](https://partner.tiktokshop.com/docv2/page/order-api-overview) · [测试店](https://partner.tiktokshop.com/docv2/page/64f199a2dc7f3e028d383538) · [SDK](https://partner.tiktokshop.com/docv2/page/tts-api-sdk-overview) |
| A · TikTok Shop Search Returns | 以后扩展售后可按订单关联退款与退货事件 | 需要单独接口权限，状态及金额以指定市场与接口版本为准。 [Search Returns](https://partner.tiktokshop.com/docv2/page/search-returns-202602) |
| B · Olist 巴西电商公开数据 | 历史订单、商品、履约时间与评价适合验证跨表关联和交付分析 | 巴西历史数据。承运商交接时间可用于测试，不能当 TikTok 首扫事件或用来校验目标站点规则。使用前从发布页核定许可。 [Olist 发布页](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) |
| B · 菜鸟 LaDe-P | 中国城市的揽收任务及事件时间，可验证事件顺序、缺事件和时间窗计算 | 城市末端物流历史数据，缺平台订单承诺和仓库交接。与 TikTok 店铺数据难以直接关联；使用前核对数据许可。 [菜鸟发布页](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) |
| B · UCI Online Retail II | 测 SKU 聚合、取消票据识别和跨期销售。CC BY 4.0，可据此做注明出处的小样本 | 英国线上零售交易，缺物流扫描、平台审核及 GMV Max；原 Excel 超出现有工作区单次限制。 [UCI 原始发布](https://archive.ics.uci.edu/dataset/502/online_retail%2Bii) |
| B · Shopify Dev Store 和 Admin GraphQL | 若日后接独立站，可用开发店测试订单连接和数据变化 | 测试店生成数据；实际店铺数据受应用权限限制。 [测试数据](https://shopify.dev/docs/apps/build/stores/generated-test-data) · [订单查询](https://shopify.dev/docs/api/admin-graphql/latest/queries/orders) |
| C · Amazon 官方 SP-API 沙盒与 Agent Toolkit | 能参考订单权限、对账工具及人为审核的流程 | Amazon 数据和状态适配单独处理；不用于证明 TikTok 同步能力。 [SP-API 沙盒](https://developer-docs.amazon/sp-api/docs/sp-api-sandbox) · [官方 Toolkit](https://github.com/amzn/selling-partner-agentic-toolkit) |
| C · TikTok 商业 API 趋势词、Google Trends | 给选品、内容和市场调查提供线索 | TikTok 关键词端点需要相应权限，词表不足以证明连续增长或销量；Google Trends API 目前是 Alpha。 [TikTok 趋势词接口](https://business-api.tiktok.com/gateway/docs/index?doc_id=1832798345014338&language=ENGLISH) · [Google Trends API](https://developers.google.com/search/apis/trends) |
| C · 社区 SDK 与跨平台 Skills | 对照接口结构以及供应链、订单、仓储的任务设计 | 选择以官方合同为准。社区 TikTok SDK 自述签名尚未在实时 API 验证。 [TikTok 社区 SDK](https://github.com/isaackogan/TikTok-Shop-Api-SDKs) · [Nexscope Skills](https://github.com/nexscope-ai/eCommerce-Skills) |

## 先定市场，再选业务验收数据

卖家语言与店铺市场分别登记。目标用户可为中国跨境运营团队，实际规则取决于 TikTok Shop 的店铺站点。东南亚应选一个国家作为首版，国内电商应另核对目标平台及数据授权。美国站是现有资料最多的候选，正式首站取决于可授权的生产或测试店。真实店铺快照、官方测试订单、跨市场历史数据及公开趋势分别标注来源。候选公开数据没有下载导入，也没有接通平台账户。

每个业务用例在验收时记录 `platform`、`market`、授权店铺与数据环境、时区、时间窗口、字段版本、同步时间与适用规则原始链接。异地数据可测计算和证据链；当地政策判断、时限与经营基准须使用对应站点材料。
