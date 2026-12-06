#!/usr/bin/env bash
# 自动同步：有改动 → 等写盘安静 → 体检（含测试）→ 提交 → 对齐远端 → 推送 → 核对。
# 由 launchd 每 5 分钟唤起一次；也可以手动跑：
#   scripts/autosync.sh              正常执行
#   scripts/autosync.sh --dry-run    只体检、不提交不推送
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
REPO="$PWD"
LOG="$REPO/.git/autosync.log"
LOCK="$REPO/.git/autosync.lock"
QUIET_SECONDS="${AUTOSYNC_QUIET:-60}"
MAX_LOG_BYTES=1048576
DRY_RUN="${1:-}"

mkdir -p "$(dirname "$LOG")"
# 日志超过 1MB 就截断
if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG" 2>/dev/null || echo 0)" -gt "$MAX_LOG_BYTES" ]; then
  tail -c 200000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi

log() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"; }

# 防重入
if ! mkdir "$LOCK" 2>/dev/null; then
  log "上一轮还没跑完，跳过"
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

notify() {
  osascript -e "display notification \"$1\" with title \"TRUE MARGIN 自动上传\"" >/dev/null 2>&1 || true
}

# 1. 有改动吗（只看 git 关心的文件，忽略 output/ 之类被 .gitignore 挡住的产物）
CHANGED="$(git status --porcelain -z | tr '\0' '\n' | cut -c4- | sed '/^$/d')"
if [ -z "$CHANGED" ]; then
  rm -f "$REPO/.git/autosync.dirty_since"
  log "无改动"
  exit 0
fi

# 2. 静默期：改动文件里还有最近被写过的，说明别的进程正在改，先等下一轮
NOW="$(date +%s)"
NEWEST=0
while IFS= read -r f; do
  [ -n "$f" ] && [ -f "$f" ] || continue
  m="$(stat -f%m "$f" 2>/dev/null || echo 0)"
  [ "$m" -gt "$NEWEST" ] && NEWEST="$m"
done <<< "$CHANGED"

SKIP_QUIET=0
if [ "$NEWEST" -gt 0 ] && [ $((NOW - NEWEST)) -lt "$QUIET_SECONDS" ]; then
  SKIP_QUIET=1
fi

# 一直有进程在写时，最多等 15 分钟就强制提交一次，避免永远卡住
DIRTY_SINCE="$REPO/.git/autosync.dirty_since"
if [ "$SKIP_QUIET" = "1" ]; then
  if [ ! -f "$DIRTY_SINCE" ]; then
    echo "$NOW" > "$DIRTY_SINCE"
    log "文件仍在写入，本轮跳过"
    exit 0
  fi
  if [ $((NOW - $(cat "$DIRTY_SINCE"))) -lt 900 ]; then
    log "文件仍在写入（已等待 $((NOW - $(cat "$DIRTY_SINCE"))) 秒），本轮跳过"
    exit 0
  fi
  log "改动已持续 15 分钟仍有写入，按当前快照提交一次"
else
  rm -f "$DIRTY_SINCE"
fi

# 3. 体检：结构与密钥 + 单元测试 + 前端类型检查
if ! CHECK="$(python3 scripts/preflight.py --full 2>&1)"; then
  log "体检未通过，不提交："
  printf '%s\n' "$CHECK" | grep -E "^(❌|⚠️)" | head -20
  notify "体检未通过，改动留在本地（见 .git/autosync.log）"
  exit 1
fi
log "体检通过"

if [ "$DRY_RUN" = "--dry-run" ]; then
  log "dry-run：到此为止，不提交"
  exit 0
fi

# 4. 提交
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
git add -A
COUNT="$(git diff --cached --name-only | wc -l | tr -d ' ')"
if ! git commit -q -m "auto: $(date '+%m-%d %H:%M') 自动同步 ${COUNT} 个文件"; then
  log "提交失败，停止"
  notify "自动提交失败（见 .git/autosync.log）"
  exit 1
fi
log "已提交 $COUNT 个文件：$(git log -1 --pretty=%h)"

# 5. 对齐远端（不覆盖别人的提交；工作区可能刚被别的进程写脏，用 autostash 兜住）
git fetch -q origin
if git rev-parse --verify --quiet "origin/$BRANCH" >/dev/null; then
  if ! git rebase --autostash "origin/$BRANCH" >/dev/null 2>&1; then
    if [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; then
      log "变基冲突，已中止；本地提交保留，需要人工处理一次"
      git rebase --abort 2>/dev/null
      notify "与远端冲突，需要你处理一次（见 .git/autosync.log）"
    else
      log "变基没完成（工作区刚被写脏），提交保留在本地，下一轮重试"
    fi
    exit 1
  fi
fi

# 6. 推送并核对
if ! git push -q origin "$BRANCH"; then
  log "推送失败（网络或权限），下一轮重试"
  notify "推送失败，下一轮重试"
  exit 1
fi
git fetch -q origin
LOCAL="$(git rev-parse HEAD)"
REMOTE="$(git rev-parse "origin/$BRANCH")"
if [ "$LOCAL" = "$REMOTE" ]; then
  log "已推送并核对一致：${LOCAL:0:7}"
else
  log "推送后仍不一致，停止"
  notify "推送后核对不一致（见 .git/autosync.log）"
  exit 1
fi
