#!/usr/bin/env bash
# 后台启动图片浏览器；若已在运行则先停止再启动（等同 restart）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PID_FILE="$ROOT/imgbrowser.pid"
LOG_DIR="$ROOT/logs"
LOG_FILE="$LOG_DIR/imgbrowser.log"
PYTHON="$ROOT/venv/bin/python"

usage() {
    cat <<'EOF'
用法: ./start.sh [start|stop|restart|status]

  start    后台启动（默认）；进程已存在则先停止再启动
  stop     停止服务
  restart  停止后重新启动
  status   查看运行状态
EOF
}

ensure_venv() {
    if [[ ! -x "$PYTHON" ]]; then
        echo "错误: 未找到 $PYTHON，请先创建虚拟环境并安装依赖：" >&2
        echo "  python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt" >&2
        exit 1
    fi
}

read_pid() {
    if [[ -f "$PID_FILE" ]]; then
        tr -d '[:space:]' <"$PID_FILE"
    fi
}

is_our_process() {
    local pid="$1"
    [[ -n "$pid" ]] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    # 确认 PID 对应当前项目的 server.main
    ps -p "$pid" -o args= 2>/dev/null | grep -qE "[Pp]ython.*-m server\.main"
}

find_running_pid() {
    local pid
    pid="$(read_pid || true)"
    if is_our_process "$pid"; then
        echo "$pid"
        return 0
    fi
    # PID 文件过期时，按本项目 venv 的 python 命令行匹配
    local found
    found="$(pgrep -f "${PYTHON} -m server.main" 2>/dev/null | head -n 1)"
    if [[ -n "$found" ]] && is_our_process "$found"; then
        echo "$found"
        return 0
    fi
    return 1
}

stop_server() {
    local pid
    pid="$(find_running_pid 2>/dev/null || true)"
    if [[ -z "$pid" ]]; then
        rm -f "$PID_FILE"
        echo "未在运行"
        return 0
    fi

    echo "停止进程 $pid ..."
    kill "$pid" 2>/dev/null || true

    local i
    for i in $(seq 1 20); do
        is_our_process "$pid" || break
        sleep 0.25
    done

    if is_our_process "$pid"; then
        echo "进程未退出，强制结束 ..."
        kill -9 "$pid" 2>/dev/null || true
        sleep 0.5
    fi

    rm -f "$PID_FILE"
    echo "已停止"
}

start_server() {
    ensure_venv
    mkdir -p "$LOG_DIR"

    local existing
    existing="$(find_running_pid 2>/dev/null || true)"
    if [[ -n "$existing" ]]; then
        echo "检测到已在运行 (PID $existing)，正在重启 ..."
        stop_server
    fi

    echo "启动中，日志: $LOG_FILE"
    nohup "$PYTHON" -m server.main >>"$LOG_FILE" 2>&1 &
    local pid=$!
    echo "$pid" >"$PID_FILE"

    sleep 0.5
    if ! is_our_process "$pid"; then
        echo "启动失败，最近日志：" >&2
        tail -n 30 "$LOG_FILE" >&2 || true
        rm -f "$PID_FILE"
        exit 1
    fi

    local port
    port="$("$PYTHON" -c "from server.config import load_config; print(load_config()['server']['port'])" 2>/dev/null || echo "8000")"
    echo "已启动 (PID $pid)"
    echo "访问: http://127.0.0.1:${port}"
}

show_status() {
    local pid
    pid="$(find_running_pid 2>/dev/null || true)"
    if [[ -n "$pid" ]]; then
        echo "运行中 (PID $pid)"
        echo "日志: $LOG_FILE"
    else
        echo "未运行"
        [[ -f "$PID_FILE" ]] && echo "（存在过期的 PID 文件: $PID_FILE）"
    fi
}

cmd="${1:-start}"
case "$cmd" in
    start) start_server ;;
    stop) stop_server ;;
    restart) stop_server; start_server ;;
    status) show_status ;;
    -h|--help|help) usage ;;
    *)
        echo "未知命令: $cmd" >&2
        usage >&2
        exit 1
        ;;
esac
