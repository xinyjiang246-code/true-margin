# 复核报告落实清单 · 2026-12-06

对应 `docs/demo-product-review-2026-12-06.md`。逐条说明改了什么、在哪里、怎么验证；没做到的部分单列，不用「已优化」糊过去。

## 一、经营建议与执行单

| 报告指出的问题 | 现在的行为 | 代码 / 证据 |
| --- | --- | --- |
| 把保本门槛写成预计成交（93 单） | 首屏三数分离：至少要卖 94 单（比参照场多 31）、最多能接 36、预计能卖 63（标注需求未验证）。门槛与参照场不再相加冒充预测。 | `backend/activity_threshold.py` `evaluate()`；`activity_intent.answer()` `_cards()`；截图 `output/live/23-activity-default.png` |
| 执行单拼两个方案（2 小时 / 剩 369 件 / 12-11 交运） | 执行单只引用确认版：时长 3 小时、备货 34 件、库存 420→386、交运 12-18（活动日 12-12 起算）。净贡献为负的版本不生成执行单。 | `backend/action_plan.py` `build()` / `shipping_deadline()`；`backend/activity_decision.py` `execution_sheet()`；`tests/test_activity_delivery_flow.py` |
| 产能只算直播时长，没算发货窗口 | 先反问「半小时是多播还是取件前打包」；补答「能打 40 单、已欠 20 单」后产能=20，计划「先补 4 个打包位」。店主口述产能优先于每小时 12 单的默认费率。 | `activity_intent.parse()` 的 `window` 分支、`PACK_CAPACITY`；`activity_threshold` 的 `fulfil_minutes/backlog_orders/pack_capacity` |
| 导入缺资料仍出结论 | 缺售价/成本/库存/上场记录时 `status=incomplete`、`blocked=true`，不返回 answer/plan；定稿接口 400；待办与查单不受影响。 | `backend/server.py` `_activity_compute()`；`tests/test_activity_delivery_flow.py::test_order_only_import_blocks_activity_but_not_triage` |
| 「只播两小时、优惠再让三个点」答不上 | 「只改折扣」单独分支：每单少赚 $0.91、原有 22 单少赚 $20、要多卖 12 单（+19%）才补回。 | `activity_intent.answer()` `discount_only` 分支；截图 `24-activity-discount.png` |

## 二、「一家店的一场活动」

- 活动页顶部常驻上下文条：`一隅收纳 · 模拟店 / TikTok Shop 美区 / 12 月 12 日年末自播 / 数据截至 12-05`，由 `backend/shop_context.py` 从店铺数据生成，`GET /api/investigation` 与活动接口都带 `shop`。
- 首屏标题、主推款、原定 3 小时都来自同一份上下文；换数据源会跟着换，不写死。
- 参照场 63 单在报告、明细与接口里都标注「独立模拟场次汇总，和普通订单没有逐单对应」，不假装能点进同一批订单。

## 三、按决策顺序分区

1. **这场怎么定**：输入框、一句结论、卡点、三数、一个下一步；追问与补答也在这张卡里。
2. **调整方案**：时长/折扣/人手，下面并排「原方案 vs 这一版」，逐项标「改了 / 变多 / 变少」。
3. **为什么这么判断**：折叠区，放计算口径、模型读到的字段、计算明细、跑过的步骤、工具跳转。
4. **确认执行**：只有存在可执行的一版才出现定稿按钮；执行单、写预览、飞书/PDF 都在这一层；发货待办与逐单查证保留独立入口。

## 四、AI 完成一次澄清

- 原话 → 反问 → 补答 → 重算 → 定稿，全链路走同一个 `answers` 数组；页面保留三段对话，定稿请求也带补答。
- 规则已明确读到的字段优先于模型：真模型若把「半小时」读回 3 小时，补答里的 2.5 小时/40 单不会被覆盖。
- 真模型实测与录屏：`output/live/live-2026-12-06-activity.webm`、`26-live-model.png`、`27-live-answered.png`、`28-live-sheet.png`。

## 五、飞书群机器人接成可配的入口

- 设置页新增「飞书群机器人」：粘贴 Webhook → 保存并测试。保存落本机 `~/.true-margin-feishu.env`（权限 600），只接受 `open.feishu.cn`（国内飞书）与 `open.larksuite.com`（国际 Lark），路径必须带 `/hook/`，其他地址直接拒。
- 保存后立即生效，不用重启；`/api/investigation/feishu-test` 真发一条文本消息，失败把飞书的错误原样带回页面，不假装成功。
- 「确认发送」走群机器人卡片（`msg_type=interactive`），标题是活动决策、正文带执行单与待办摘要；录制/演示仍可「打开飞书」手动粘贴，不接机器人也能用。
- 验证：`tests/test_feishu_config.py` 4 项——双域名保存且 600、拒非法地址、本地 mock webhook 真收到一张卡片且接口回 `sent=true`。
- 出网实测：用临时假 token 调 `open.feishu.cn`，飞书真返回 `19001 incoming webhook access token invalid`，页面按 400 原样显示，证明请求确实出了本机、不是本地假成功。
- 边界：真实群需要店主自己在群设置里加自定义机器人并把 URL 粘进来；本机目前没有有效 webhook，未实测进真实群。

## 六、把售后积压折进售前：一条打包分钟账本

- 原来「最多能接 36 单」只按直播时长除法，积压与取件窗口是两本账，店主看不懂「为什么今晚只能接这么点」。
- 新增 `backend/pack_ledger.py`，统一折成「人·分钟」：本场毛产能 = 上限单数 × 单均分钟；减去开播前积压占用的分钟；剩下的才是这一场还能打的单，和 `capacity` 同源，不再两处各算一套。
- 活动页三数卡下加四格账本：取件前可打包 / 开播前积压 / 这一场还能打 / 参照场要发，底部一句「缺口多少分钟 ≈ 多少单；先补打包位，或把积压清掉再谈加时」。
- 默认场：180 分钟、积压 0、还能打 36 单、参照场要发 315 分钟（63 单），缺口 135 分钟 ≈ 27 单。
- 口述场：40 单上限 → 200 分钟；积压 20 单 → 100 分钟；剩 100 分钟 = 20 单，和产能卡一致；需求 315 分钟，缺口 215 分钟 ≈ 43 单。
- 验证：`tests/test_activity_delivery_flow.py::test_pack_minutes_ledger_matches_capacity`，以及全量 253 项。

## 验证

```
python3 -B -m unittest discover -s tests     # 253 项全绿（新增交付链 4 项 + 飞书 4 项）
python3 -B -m scripts.acceptance             # 6/6
python3 -B -m scripts.model_selfcheck        # RESULT PASS
python3 scripts/preflight.py --full          # 0 阻断
```

## 仍然没做到的

- 本机没有真实 `TRUE_MARGIN_FEISHU_WEBHOOK`，没有实测「确认发送」真的进某个群；保存/测试/真发卡片只用本地 mock webhook 验过。
- 本机只装了国际版 Lark，国内飞书客户端未装；代码支持两个域名，但没有在装双端的机器上复验。
- 与真实 TikTok Shop 的双向同步仍是模拟写预览；比赛范围内不做真实平台写操作。
- 窄屏（≤620px）只做了网格塌缩，没有逐页走查。
