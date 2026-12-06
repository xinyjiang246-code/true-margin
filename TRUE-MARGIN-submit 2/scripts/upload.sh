#!/usr/bin/env bash
# 一键上传：体检 → 拉取 → 提交 → 变基 → 推送 → 核对远端。
# 用法：scripts/upload.sh "这次改了什么"
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

MSG="${1:-}"
if [[ -z "$MSG" ]]; then
  echo "用法：scripts/upload.sh \"提交说明\""
  exit 2
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
echo "分支：$BRANCH"

echo
echo "== 1/5 上传前体检（含单元测试与类型检查）=="
python3 scripts/preflight.py --full

echo
echo "== 2/5 拉取远端最新状态 =="
git fetch --prune
if git rev-parse --verify --quiet "origin/$BRANCH" >/dev/null; then
  BEHIND="$(git rev-list --count "HEAD..origin/$BRANCH")"
  echo "落后远端 $BEHIND 个提交"
else
  BEHIND=0
  echo "远端暂无该分支，将新建"
fi

echo
echo "== 3/5 提交本地改动 =="
git add -A
if git diff --cached --quiet; then
  echo "没有需要提交的改动"
else
  git commit -m "$MSG"
fi

echo
echo "== 4/5 与远端对齐 =="
if [[ "$BEHIND" != "0" ]]; then
  if ! git rebase "origin/$BRANCH"; then
    echo
    echo "❌ 变基冲突。本地改动没有丢，已停在冲突状态。"
    echo "   解决冲突后执行：git add -A && git rebase --continue && scripts/upload.sh \"$MSG\""
    echo "   想退回变基前：git rebase --abort"
    exit 1
  fi
  echo "已变基到 origin/$BRANCH"
else
  echo "无需变基"
fi

echo
echo "== 5/5 推送并核对 =="
git push -u origin "$BRANCH"
git fetch origin --quiet
LOCAL="$(git rev-parse HEAD)"
REMOTE="$(git rev-parse "origin/$BRANCH")"
if [[ "$LOCAL" == "$REMOTE" ]]; then
  echo
  echo "✅ 已上传，本地与远端一致：${LOCAL:0:10}"
  echo "   本次提交：$(git log -1 --pretty=%s)"
  git status -sb
else
  echo "❌ 本地 $LOCAL 与远端 $REMOTE 不一致，请检查网络后重跑。"
  exit 1
fi
