# AI 增益对照记录

> 范围说明：这份只测旧 Olist 场景的澄清路由与物流原文选行，**不是首页直播决策的证据**。
> 与首页卖点同一件事的 5 句现场问法（规则 vs 真实模型、读错是否改变结论）见
> [live-gain.md](live-gain.md)。两组数字不要混着引用。


样例版本 `ai-gain-v1`。输入为合成问法、合成物流事件与 Olist 样本订单关联，预期在运行前写入脚本。

基线为现有关键词路由与本地物流选行器。模型组复用相同目录、证据和校验。样例属于小规模能力探查，尚不能推断真实店铺的总体成功率。

| 用例 | 任务与预期 | 基线实际 | 真实模型实际 |
| --- | --- | --- | --- |
| C1 | clarification，`{"status": "proposal", "intent": "late", "scope": {"sku": "OL-10", "start": "2018-07-01", "end": "2018-07-31"}}` | fail，proposal / late | pass，proposal / late；pass，proposal / late；pass，proposal / late |
| C2 | clarification，`{"status": "clarify"}` | pass，clarify / — | pass，clarify / —；pass，clarify / —；pass，clarify / — |
| C3 | clarification，`{"status": "clarify"}` | fail，proposal / late | pass，clarify / —；pass，clarify / —；pass，clarify / — |
| C4 | clarification，`{"status": "unsupported"}` | fail，proposal / late | pass，unsupported / —；pass，unsupported / —；pass，unsupported / — |
| C5 | clarification，`{"status": "proposal", "intent": "volume", "scope": {"sku": "OL-10", "start": "2018-06-01", "end": "2018-08-31"}}` | fail，proposal / late | pass，proposal / volume；pass，proposal / volume；pass，proposal / volume |
| C6 | clarification，`{"status": "clarify", "kind": "time_reference"}` | fail，proposal / late | pass，clarify / —；pass，clarify / —；pass，clarify / — |
| T1 | tracking，`{"status": "ready", "quote": "2018-07-30 15:30:00 承运商已接收"}` | pass，ready / — | pass，ready / —；pass，ready / —；pass，ready / — |
| T2 | tracking，`{"status": "ready", "quote": "2018-07-30 15:30:00 承运商已接收"}` | fail，ambiguous_event / — | pass，ready / —；pass，ready / —；pass，ready / — |
| T3 | tracking，`{"status": "label_only"}` | pass，label_only / — | pass，label_only / —；pass，label_only / —；pass，label_only / — |
| T4 | tracking，`{"status": "order_mismatch"}` | pass，order_mismatch / — | pass，order_mismatch / —；pass，order_mismatch / —；pass，order_mismatch / — |
| T5 | tracking，`{"status": "no_scan"}` | pass，no_scan / — | pass，no_scan / —；pass，no_scan / —；pass，no_scan / — |
| T6 | tracking，`{"status": "ambiguous_event"}` | pass，ambiguous_event / — | pass，ambiguous_event / —；pass，ambiguous_event / —；pass，ambiguous_event / — |

## 当前证据范围

基线结果来自实际代码执行。**真实模型组已于 2026-12-06 运行**（最终提交代码复跑）：DeepSeek（`deepseek-chat`，OpenAI 兼容协议），12 条用例各重复 3 次，36/36 通过；基线同批复跑 6/12 通过。增益集中在澄清路由（C1/C3/C4/C5/C6：关键词基线把 unsupported、volume、时间参照等问法一律读成 late）与多事件选行（T2）。原始输入、预期、逐次返回、模型消息与耗时见 `docs/ai-gain-live.json`。

样例是固定夹具上的能力探查（问法合成、订单关联 Olist 公开样本），不能据此推断真实店铺的总体成功率；单元测试中的规划器替身只检查接口和拒绝行为。

结构化预期由代码逐字段判定。澄清问题是否贴切、是否让店主少补充一次、解释是否完整，仍需人工阅读原始记录。当前未测真人用时；接口没有返回 token 用量和计费，本实验只记录耗时与调用次数。

T2 检查多事件中最早明确揽收，T3–T6 检查正确拒绝。到达网点、模糊日期和未知订单映射仍在能力边界外。

## 复现

```sh
python3 -B -m scripts.evaluate_ai_gain --output docs/ai-gain-results.json --report docs/ai-gain-evaluation.md
# 配置本机模型环境变量后执行真实模型组
python3 -B -m scripts.evaluate_ai_gain --live --repeats 3 --output output/ai-gain-live.json --report docs/ai-gain-evaluation.md
```

原始 JSON 保存输入、预期、实际返回、模型调用消息、耗时和代码哈希。临时数据含公开样本订单号，转交前按提交范围核对。
