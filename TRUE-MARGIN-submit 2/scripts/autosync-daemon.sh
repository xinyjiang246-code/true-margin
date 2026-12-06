#!/usr/bin/env bash
# 常驻守护：每 5 分钟跑一次 autosync，直到进程被杀或关机。
# 启动：nohup bash scripts/autosync-daemon.sh >/dev/null 2>&1 &
# 停止：kill "$(cat .git/autosync.pid)"
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
REPO="$PWD"
PIDFILE="$REPO/.git/autosync.pid"
INTERVAL="${AUTOSYNC_INTERVAL:-300}"

# 同一时间只允许一个守护
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "已有守护在跑：$(cat "$PIDFILE")"
  exit 0
fi
echo $$ > "$PIDFILE"
trap 'rm -f "$PIDFILE"; exit 0' INT TERM
trap 'rm -f "$PIDFILE"' EXIT

while true; do
  bash scripts/autosync.sh
  sleep "$INTERVAL"
done
