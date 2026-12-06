# 每日推送到飞书

把当天的核查清单排好先后顺序，推到飞书群。店主在手机上就能看到「今天先追哪几单」。

## 分级怎么来的

两段分工，和页面上一致：

1. **代码算事实**：每个商品的晚到笔数、最久晚到几天、缺送达日期几笔、样本是否偏少，全部由 `backend/feishu_daily.facts` 从订单表算出。
2. **模型排序**：只做判断——哪一件今天处理、哪一件本周、哪一件先观察，并各写一句理由和一句动作。输入里只有上面这些字段。

模型输出必须同时满足才能用：商品必须是清单里已有的、档位只能是 `now/week/watch`、每条理由和动作不超过 60 字且**不含任何数字**（数字一律由程序显示）、样本偏少的商品不许判 `now`。任一条不满足，整份分级退回规则排序，卡片底部会写明是谁分的级。

规则兜底：晚到且（最久 ≥7 天 或 晚到 ≥2 笔）判今天；只有一单晚到或只缺送达日期判本周；其余观察。

## 已结案的订单不再推送

店主在结果页点「已核对原件，结案」之后，这一单会写进 `data/case-state.json`。
页面、全店待办和每天的推送读同一份记录：结案的单不再计入晚到笔数与待补笔数，
第二天不会再出现在卡片里。订单总数和可比较数不变——结案表示「这件事办完了」，
不表示「这单不存在」。

要重新演示从零开始，删掉这个文件即可：`rm data/case-state.json`。

## 配置

1. 在飞书群里加「自定义机器人」，拿到 webhook 地址（只勾选发送消息即可，不需要任何读权限）。
2. 把地址和可选的模型配置写进 `~/.true-margin-feishu.env`，不要写进仓库：

```sh
cat > ~/.true-margin-feishu.env <<'EOF'
export TRUE_MARGIN_FEISHU_WEBHOOK='https://open.feishu.cn/open-apis/bot/v2/hook/xxxx'
export TRUE_MARGIN_MODEL_ENDPOINT='https://api.deepseek.com/chat/completions'
export TRUE_MARGIN_MODEL='deepseek-flash'
export TRUE_MARGIN_MODEL_KEY='sk-xxxx'
EOF
chmod 600 ~/.true-margin-feishu.env
```

没有模型配置时脚本自动按规则排序，卡片会标注「按规则排序（未使用模型）」。

## 先试一次

```sh
python3 -B -m backend.feishu_daily                  # 只打印预览，不发
python3 -B -m backend.feishu_daily --grade rule     # 看规则排序长什么样
python3 -B -m backend.feishu_daily --send --grade ai
```

## 每天自动跑

```sh
crontab -e
# 每个工作日 9:00 推一次；日志留一份，失败好查
0 9 * * 1-5 /Users/s/Desktop/黑客松/字节广告/scripts/feishu_daily.sh >> /tmp/true-margin-feishu.log 2>&1
```

`scripts/feishu_daily.sh` 会把 env 文件读进来再执行，所以 crontab 里不出现密钥。

## 边界

- 只发群消息，不读店铺后台、不写任何经营系统、不需要平台授权。
- 数据来自当前数据源（演示样本或导入的订单表）。导入数据只在本机内存里，服务重启后定时任务会用回演示样本——这一点必须在演示时说明。
- 分级是建议，不是判责。凭证原件仍需人工核验，结案也由店主自己点。
- 结案记录只在本机，换一台机器或删掉 `data/case-state.json` 就会回到未结案状态。
- 定时任务失败不会静默：退出码非零，日志里有模型或 webhook 的具体报错。
