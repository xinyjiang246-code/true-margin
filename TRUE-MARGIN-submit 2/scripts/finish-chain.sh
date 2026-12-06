#!/usr/bin/env bash
# 收尾一条修改链：体检通过后合回 main 并推送。体检不通过就不动 main。
# 用法：scripts/finish-chain.sh chain/售后重算 "说明"
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

BRANCH="${1:-}"
MSG="${2:-合并 $BRANCH}"
if [[ -z "$BRANCH" ]]; then
  echo "用法：scripts/finish-chain.sh chain/<名字> \"说明\""
  exit 2
fi
if [[ "$BRANCH" == "main" ]]; then
  echo "当前已在 main，直接用 scripts/upload.sh 推送即可。"
  exit 2
fi

CURRENT="$(git rev-parse --abbrev-ref HEAD)"
DEFAULT="main"
git fetch --prune origin 2>/dev/null || true
[[ -z "$(git rev-parse --verify --quiet origin/$DEFAULT)" ]] && DEFAULT="$CURRENT"

echo "== 1/4 在 $BRANCH 上体检 =="
git switch "$BRANCH"
python3 scripts/preflight.py --full

echo
echo "== 2/4 切回 $DEFAULT 并合入 =="
git switch "$DEFAULT"
git pull --ff-only origin "$DEFAULT" 2>/dev/null || true
git merge --no-ff "$BRANCH" -m "$MSG"

echo
echo "== 3/4 合并后再体检 =="
python3 scripts/preflight.py --full

echo
echo "== 4/4 推送 =="
git push -u origin "$DEFAULT"
echo "✅ 已合入 $DEFAULT 并推送：$(git log -1 --pretty='%h %s')"
echo "   分支 $BRANCH 保留未删，确认无误后可：git branch -d $BRANCH"
