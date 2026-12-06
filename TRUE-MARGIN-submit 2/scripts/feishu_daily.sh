#!/bin/sh
# 每日把核查清单分级后推到飞书群。由 crontab 调用，密钥放在用户目录的 env 文件里。
set -eu
cd "$(dirname "$0")/.."
if [ -f "$HOME/.true-margin-feishu.env" ]; then
  . "$HOME/.true-margin-feishu.env"
fi
exec python3 -B -m backend.feishu_daily --send --grade ai
