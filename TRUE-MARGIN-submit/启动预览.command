#!/bin/bash
# 打开 TRUE MARGIN 实时预览。源码比服务新就自动重启，保证看到的是最新代码。
cd "$(dirname "$0")" || exit 1

PORT=8800
URL="http://127.0.0.1:$PORT/investigation"

# 源码里最新的修改时间（backend + frontend/src）
NEWEST=$(find backend frontend/src -type f \( -name "*.py" -o -name "*.html" -o -name "*.js" -o -name "*.css" \) \
  -exec stat -f%m {} + 2>/dev/null | sort -n | tail -1)
NEWEST=${NEWEST:-0}

PID=$(lsof -ti:$PORT | head -1)
STARTED_IT=0

if [ -n "$PID" ]; then
  START_EPOCH=$(date -j -f "%a %b %d %T %Y" "$(ps -p "$PID" -o lstart= | sed 's/^ *//')" +%s 2>/dev/null || echo 0)
  if [ "${START_EPOCH:-0}" -lt "$NEWEST" ]; then
    echo "检测到源码比正在运行的服务新，重启服务…"
    kill "$PID" 2>/dev/null
    sleep 1
    PID=""
  fi
fi

if [ -z "$PID" ]; then
  echo "正在启动 TRUE MARGIN 演示服务（端口 $PORT）…"
  TRUE_MARGIN_STORE=data/simulated-store.json python3 -B -m backend.server --investigation-only --demo-model --port $PORT &
  STARTED_IT=1
  sleep 2.5
fi

# 带时间戳打开，避免浏览器拿旧页面
open "$URL?v=$(date +%s)"
echo "已打开最新页面：$URL"
echo "页面外壳：frontend/src/investigation.html + investigation.js；结论由 backend/ 实时计算。"
echo "关闭这个窗口即停止服务。"

if [ "$STARTED_IT" = "1" ]; then
  wait
fi
