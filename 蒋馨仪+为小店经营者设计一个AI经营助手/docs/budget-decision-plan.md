# TRUE MARGIN｜下一笔广告预算决策方案

2026-12-02 · 产品方案提议，业务规则待 PO 确认。本文保留原两样本脚本；执行版已采用三个合成剧本，现行结果见 [验收记录](acceptance.md)。

## 首版回答一个问题

面向使用 TikTok Shop 美国站 **Product GMV Max** 的小店卖家。触发场景是一个正在投放的商品看起来有不错的面板 ROI，卖家正考虑为它追加一笔预算。

**卖家问**「这个猫爬架的广告 ROI 看着还行，我要不要再加一笔？」  
**产品交付**一条当前行动、支撑行动的证据、尚未解决的问题，以及重新判断所需的信息。首版建议范围为单个 SKU 与明确时间窗。全店数据可作背景，不能代替该 SKU 的账。系统提供试算和验证计划，商家自行决定和执行。

## 追加前依次看三项证据

| 证据 | 要看到什么 | 对决策的作用 |
| --- | --- | --- |
| 平台报表 | SKU 与活动范围、时间窗、币种、实际消耗、归因 Gross Revenue、原始 ROI 字段及模式 | 确认面板到底计了什么，区分预算上限与实际支出。标准 Product GMV Max ROI 的分子含相关付费、自然及达人订单。Ad + Affiliate ROI 另存，不能与标准 ROI 混算 |
| 店铺经营账 | 同 SKU 同周期的全部净订单、净收入、退款和折扣口径、货品成本、履约、平台费、达人佣金、实际广告支出 | 得出已发生的经营贡献，定位哪项收入或成本改变了结论。核对已从净收入扣除的项目，避免再扣一次。缺关键费用时显示未知，并点名欠哪份数据 |
| 额外预算的证据 | 当前投放作为基线，拟增加多少实际支出、是否有同期可比且维持基线的对照、是否同时改价/促销/缺货/大幅增加达人内容 | 判断能否估计**从当前投放再多花的钱**带来的新增订单和贡献。启停前后、历史平均 ROI 或现有投放对无投放的实验，可作背景。它们不能直接回答下一笔钱的边际回报 |

每项都可展开来源、时间、SKU 和计算口径。按依赖分别判定缺失，缺增量对照不妨碍展示已对齐的经营账。若原始报表名称、分母或时间窗不匹配，先补证据，避免输出假精确的比率。

标准面板 ROI = 归因 Gross Revenue ÷ 广告花费。Gross Revenue 按买家支付金额减销售税、加平台商品折扣的官方口径理解。对照是增量推断的条件，普通前后比较仍可作为排查线索。 [归因说明](https://ads.tiktok.com/resources/help/article/about-attribution-for-gmv-max?lang=en) · [Product GMV Max 报表](https://ads.tiktok.com/resources/help/article/how-to-see-reporting-for-your-product-gmv-max-campaign) · [Gross Revenue 定义](https://ads.tiktok.com/resources/help/article/about-gross-revenue-for-tiktok-shop-ads?lang=en) · [达人费用口径](https://ads.tiktok.com/resources/help/article/about-affiliate-cost-optimization) · [表现评估](https://ads.tiktok.com/resources/help/article/how-to-evaluate-the-performance-of-product-gmv-max?lang=en) · [Conversion Lift Study](https://ads.tiktok.com/resources/help/article/about-conversion-lift-study?lang=en)

## 首版给什么行动

按顺序检查，每次推荐一项当前行动。以下是拟议产品分支，正式会计公式、对照条件和决策边界【待 PO 确认】。

| 当前证据 | 给卖家的行动 | 什么时候重看 |
| --- | --- | --- |
| 关键经营数据缺失、口径对不上，或账单和报表花费异常 | **先补账。** 指定缺失字段或冲突记录，可继续查看已有证据。经营贡献留空 | 同一 SKU、时间窗与币种的收入、费用及花费核对完成 |
| 账已对齐，当前经营贡献为负 | **暂缓追加，先排查亏在哪。** 优先展示可定位并有证据的费用项。如果仅知贡献为负，展示费用分解，持续原因留待核查 | 成本和退款口径核实后重新对账，再看下一笔预算条件 |
| 经营贡献不为负，但实际消耗长期低于预算、或本期交付数据过少 | **先确认钱有没有花出去。** 对比预算上限、实际消耗和目标设置，检查素材投放状态、大促或库存等变化 | 有足够的实际消耗和订单观测；覆盖条件【待 PO 确认】 |
| 已有可用经营账，但新增单在广告费前的贡献未知或不为正 | **先核对每单能留多少。** 未知时补单笔收入与变动成本；若在当前假设下不为正，先改善成本或净售价 | 得到正的、可追溯的新增单贡献假设 |
| 经营贡献为正或打平，实际消耗和单笔贡献可用，缺追加预算的有效对照 | **先准备一次限额验证。** 试算保本新增单，把结果用作验证目标。对照不可执行时，给出待补条件并保留增量未知 | 卖家确认可承受的试验预算、可比对象、记录方式与评估结束条件 |
| 已有与这笔预算相匹配的有效对照 | **复核试验再决定。** 估计的新增经营贡献扣追加广告费后，保守结果仍覆盖支出时，可考虑在已验证范围内小步调整。结果明显不足时暂缓，区间跨保本线或证据太弱时继续验证 | 换商品、换活动条件或超出已验证的预算范围时重新评估 |

**试算口径。** 在新增单广告前贡献为正且近似稳定的合成情景下，保本新增订单数 = 向上取整（额外实际广告支出 ÷ 每笔新增订单的广告前贡献）。例如预算试算输入 $2,000、每笔 $25，结果为至少 **80 笔**。这里假设额度全部花出，$25 也是假设。正式单位贡献计算和试验适用性【待 PO 确认】。

**验证计划只保留够用的字段。** 写明这一笔要检验的预算变化、基线投放设置、对照如何维持基线、观察期间的价格/促销/库存/内容变化、实际追加花费、全部净订单、退款与成本。卖家确认预算上限和观察结束条件。若无法找到可比对照，把结果记为一次描述性观察。周期、样本量、停损阈值与不确定性判定【待 PO 确认】。

## Demo 演完整一次决定

**拟议脚本约两分钟。** 历史账复用本地合成样本，以下为更名前的两样本稿，使用合成 SKU A、两个报告周。现行竞赛版商品为 **猫爬架（CT-001）**。旧稿两个样本的 SKU 口径分别是 **−$2,800** 和 **+$500**。全店的 −$1,300 与 +$2,000 不混入这条演示。

| 镜头 | 评委操作与界面反馈 |
| --- | --- |
| 1 · 发问并确认范围 | 从「猫爬架，过去两个报告周，广告看着还行，要不要加预算？」开始。确认店铺、SKU、时间窗，显示实际广告花费与报表包含自然订单的说明 |
| 2 · 用证据解释暂缓 | 原进货价样本显示平台归因收入 $14,000、合成面板 ROI 2.80×、历史经营贡献 −$2,800。展开成本行，确认其中一周进货成本是 $7,300。行动为暂缓追加、先核成本。广告增量显示暂无法估计 |
| 3 · 只改一项数据 | 切到进货价降低后，同一成本行变为 $4,000，面板 ROI 仍为 2.80×，经营贡献变为 +$500。行动转为准备验证。两套样本没有新增对照，增量状态继续未知 |
| 4 · 试算并收尾 | 输入 $2,000 与每单 $25，看到保本需 80 笔新增订单。打开待验证清单，看到要记录哪些数据、维持哪个基线，明确什么信息带回来才会重新判断 |

当前构建已支持样本切换、三粒度分析、证据展开及试算。上述行动分支、验证清单、正式指标和有效对照路径属于后续实现。首版演示以两套样本讲透因果边界，缺费用和口径错配可作为验收用例。已有对照分支先保留为产品规则，待 PO 确认后再考虑加入 Demo。

**验收一句话。** 首次体验者能解释「同一个 ROI，为什么第一次先查成本，第二次先准备验证」，能点开支持这个变化的同一条成本记录，并能区分 80 笔保本所需订单与未来实际新增订单。

## 12 条卖家讨论如何支持范围取舍

公开样本用于发现问题。卖家自报不代表全体卖家，也不能据此判定平台效果。

- **放进主线。** 面板与总销量脱节、平台建议和商家保本线不同、加预算前担心不回本、销量起来但算上费用仍可能亏，分别支持三笔账和下一笔预算行动。 [ROI 约 7 与销量变化](https://www.reddit.com/r/TikTokshop/comments/1so3s91/re_gmv_max_ads_actually_driving_sales_or_just/) · [卖家保本线](https://www.reddit.com/r/TikTokshop/comments/1wsiflu/gmv_max_confusion/) · [被建议加预算](https://www.reddit.com/r/TikTokshop/comments/1uwe1mj/gmv_max_ads_spend_budget/) · [佣金和样品费用](https://www.reddit.com/r/TikTokshop/comments/1rshdyi/gmv_max_do_you_trust_it/) · [接近保本后减预算](https://www.reddit.com/r/TikTokshop/comments/1nce5dq/)
- **做成前置排查。** 异常高 ROI、低消耗、目标变更后交付变化、有消耗无成交，提示产品先核对实际花费、数据覆盖和交付状态。 [异常扣费](https://www.reddit.com/r/TikTokshop/comments/1pcd8io/gmv_max_glitch_not_charging_the_full_amount_but/) · [实际消耗低于预算](https://www.reddit.com/r/TikTokshop/comments/1nj61fh/) · [调高目标后消耗骤降](https://www.reddit.com/r/TikTokshop/comments/1qkwnlm/gmv_max_ads_roi_increase_killed_spend_should_i/) · [新品花费无成交](https://www.reddit.com/r/TikTokshop/comments/1y3wxyc/gmv_max_is_not_spending/)
- **进验证记录。** 内容更新与销量同降、活动邀约及大促期间波动，提示验证中记录同期变化。这些场景留作判断边界，无需把首版扩成素材优化或大促运营工具。 [视频更新与销量](https://www.reddit.com/r/TikTokshop/comments/1t3sqtq/gmv_max_stops_when_videos_stop/) · [大促邀约](https://www.reddit.com/r/TikTokshop/comments/1rwm2tz/spring_glow_up_campaign_and_gmv_max/) · [BFCM 波动](https://www.reddit.com/r/TikTokshop/comments/1y2cnnt/i_am_seriously_starting_to_think_that_gmv_max_is/)
