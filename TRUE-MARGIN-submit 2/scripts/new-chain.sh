#!/usr/bin/env bash
# 开一条新的修改链：从最新的 main 拉一个独立分支，互不干扰。
# 用法：scripts/new-chain.sh 售后重算
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

NAME="${1:-}"
if [[ -z "$NAME" ]]; then
  echo "用法：scripts/new-chain.sh <链条名，例如 售后重算>"
  exit 2
fi

SLUG="$(printf '%s' "$NAME" | tr ' /' '--' | tr -cd '[:alnum:]-_')"
[[ -z "$SLUG" ]] && SLUG="chain"

git fetch --prune origin 2>/dev/null || true
BASE="main"
if git rev-parse --verify --quiet origin/main >/dev/null; then
  BASE="origin/main"
fi

git switch -c "chain/$SLUG" "$BASE"
echo
echo "已在 $BASE 基础上开出分支 chain/$SLUG"
echo "这条链上的改动不会影响其他链，也不会影响 main。"
echo "做完并自测通过后：scripts/finish-chain.sh chain/$SLUG \"说明\""
