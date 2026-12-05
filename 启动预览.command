#!/bin/bash
cd "$(dirname "$0")" || exit 1
PORT=8800
if lsof -ti:$PORT >/dev/null 2>&1; then
  open "http://127.0.0.1:$PORT/investigation"
  exit 0
fi
echo "正在启动 TRUE MARGIN 演示服务（端口 $PORT）…"
TRUE_MARGIN_STORE=data/simulated-store.json python3 -B -m backend.server --investigation-only --demo-model --port $PORT &
sleep 2.5
open "http://127.0.0.1:$PORT/investigation"
echo "已打开浏览器。关闭这个窗口即停止服务。"
wait
