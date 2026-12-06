#!/bin/bash
# 打开 TRUE MARGIN 实时预览。源码比服务新就自动重启，保证看到的是最新代码。
cd "$(dirname "$0")" || exit 1

PORT=8800
URL="http://127.0.0.1:$PORT/investigation"

# 模式选择：本机配了模型密钥就默认真模型；没配才回落脚本替身。
# 想强制演示：TRUE_MARGIN_DEMO=1 ./启动预览.command
MODE_FLAG="--demo-model"
MODE_LABEL="演示模式（脚本替身，不联网）"
if [ "${TRUE_MARGIN_DEMO:-0}" != "1" ]; then
  if [ -n "${TRUE_MARGIN_MODEL_KEY:-}" ] || grep -q '^TRUE_MARGIN_MODEL_KEY=.' "$HOME/.true-margin.env" 2>/dev/null; then
    MODE_FLAG=""
    MODE_LABEL="真模型模式（进页面先勾「允许把这句话发送给已配置模型」再点算）"
  fi
fi

# 源码里最新的修改时间（backend + frontend/src）
NEWEST=$(find backend frontend/src -type f \( -name "*.py" -o -name "*.html" -o -name "*.js" -o -name "*.css" \) \
  -exec stat -f%m {} + 2>/dev/null | sort -n | tail -1)
NEWEST=${NEWEST:-0}

PID=$(lsof -ti:$PORT | head -1)
STARTED_IT=0

if [ -n "$PID" ]; then
  START_EPOCH=$(date -j -f "%a %b %d %T %Y" "$(ps -p "$PID" -o lstart= | sed 's/^ *//')" +%s 2>/dev/null || echo 0)
  RUNNING_CMD=$(ps -p "$PID" -o command= 2>/dev/null || true)
  MODE_MISMATCH=0
  if [ -n "$MODE_FLAG" ] && ! printf '%s' "$RUNNING_CMD" | grep -q -- '--demo-model'; then MODE_MISMATCH=1; fi
  if [ -z "$MODE_FLAG" ] && printf '%s' "$RUNNING_CMD" | grep -q -- '--demo-model'; then MODE_MISMATCH=1; fi
  if [ "${START_EPOCH:-0}" -lt "$NEWEST" ] || [ "$MODE_MISMATCH" = "1" ]; then
    echo "检测到源码更新或运行模式不符，重启服务…"
    kill "$PID" 2>/dev/null
    sleep 1
    PID=""
  fi
fi

if [ -z "$PID" ]; then
  echo "正在启动 TRUE MARGIN 服务（端口 $PORT）· $MODE_LABEL"
  TRUE_MARGIN_STORE=data/simulated-store.json python3 -B -m backend.server --investigation-only $MODE_FLAG --port $PORT &
  STARTED_IT=1
  sleep 2.5
fi

# 带时间戳打开，避免浏览器拿旧页面
open "$URL?v=$(date +%s)"
echo "已打开最新页面：$URL"
echo "当前模式：$MODE_LABEL"
echo "页面外壳：frontend/src/investigation.html + investigation.js；结论由 backend/ 实时计算。"
echo "关闭这个窗口即停止服务。"

if [ "$STARTED_IT" = "1" ]; then
  wait
fi
