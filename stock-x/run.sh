#!/usr/bin/env bash

set +x
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WEB_DIR="$PROJECT_DIR/web"
RUNTIME_DIR="${STOCKX_RUNTIME_DIR:-$PROJECT_DIR/.run}"
API_PID_FILE="$RUNTIME_DIR/api.pid"
WEB_PID_FILE="$RUNTIME_DIR/web.pid"
API_LOG="$RUNTIME_DIR/api.log"
WEB_LOG="$RUNTIME_DIR/web.log"
API_PORT="${STOCKX_API_PORT:-8000}"
WEB_PORT="${STOCKX_WEB_PORT:-3001}"
API_URL="${STOCKX_API_URL:-http://127.0.0.1:$API_PORT}"
WEB_URL="${STOCKX_WEB_URL:-http://localhost:$WEB_PORT}"
CODEX_NODE_DIR="/Users/mathakkar/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin"

mkdir -p "$RUNTIME_DIR"

read_pid() {
  local pid_file="$1"
  if [[ -f "$pid_file" ]]; then
    tr -dc '0-9' < "$pid_file"
  fi
}

process_cwd() {
  local pid="$1"
  lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1
}

is_managed_process() {
  local pid_file="$1"
  local expected_dir="$2"
  local pid
  pid="$(read_pid "$pid_file")"
  [[ -n "$pid" ]] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  [[ "$(process_cwd "$pid")" == "$expected_dir" ]]
}

listener_pid() {
  local port="$1"
  lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | head -1 || true
}

require_free_port() {
  local name="$1"
  local port="$2"
  local pid
  pid="$(listener_pid "$port")"
  if [[ -n "$pid" ]]; then
    echo "$name cannot start: port $port is already used by PID $pid." >&2
    echo "Inspect it with: lsof -nP -iTCP:$port -sTCP:LISTEN" >&2
    return 1
  fi
}

terminate_tree() {
  local pid="$1"
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    terminate_tree "$child"
  done
  kill -TERM "$pid" 2>/dev/null || true
}

wait_for_exit() {
  local pid="$1"
  local _
  for _ in {1..20}; do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.25
  done
  kill -KILL "$pid" 2>/dev/null || true
}

stop_service() {
  local name="$1"
  local pid_file="$2"
  local expected_dir="$3"
  local pid
  pid="$(read_pid "$pid_file")"
  if [[ -z "$pid" ]]; then
    echo "$name is not running"
    return 0
  fi
  if ! is_managed_process "$pid_file" "$expected_dir"; then
    echo "$name has a stale PID file; no process was killed"
    rm -f "$pid_file"
    return 0
  fi
  echo "Stopping $name (PID $pid)..."
  terminate_tree "$pid"
  wait_for_exit "$pid"
  rm -f "$pid_file"
  echo "$name stopped"
}

wait_for_url() {
  local name="$1"
  local url="$2"
  local log_file="$3"
  local request_timeout="${4:-2}"
  local _
  for _ in {1..40}; do
    if curl -fsS --max-time "$request_timeout" "$url" >/dev/null 2>&1; then
      echo "$name is ready at $url"
      return 0
    fi
    sleep 0.5
  done
  echo "$name did not become ready. Last log lines:"
  tail -30 "$log_file" 2>/dev/null || true
  return 1
}

validate_web_path() {
  local candidate_path="$1"
  local node_version
  local npm_version
  local major
  node_version="$(env PATH="$candidate_path" node --version 2>/dev/null)" || return 1
  npm_version="$(env PATH="$candidate_path" npm --version 2>/dev/null)" || return 1
  major="$(echo "$node_version" | sed 's/^v//' | cut -d. -f1)"
  [[ "$major" =~ ^[0-9]+$ ]] || return 1
  if [[ "$major" -lt 22 ]]; then
    return 1
  fi
  [[ -n "$npm_version" ]]
}

web_path() {
  local candidate_path="$CODEX_NODE_DIR:/opt/homebrew/bin:/usr/bin:/bin"
  if validate_web_path "$candidate_path"; then
    echo "$candidate_path"
    return 0
  fi
  local node_command
  node_command="$(command -v node 2>/dev/null || true)"
  if [[ -n "$node_command" ]]; then
    candidate_path="$(dirname "$node_command"):/opt/homebrew/bin:/usr/bin:/bin"
    if validate_web_path "$candidate_path"; then
      echo "$candidate_path"
      return 0
    fi
  fi
  echo "No working Node.js 22.13+ and npm combination was found." >&2
  echo "The Homebrew Node installation may be linked to a missing ICU library." >&2
  return 1
}

start_api() {
  if is_managed_process "$API_PID_FILE" "$PROJECT_DIR"; then
    echo "API is already running (PID $(read_pid "$API_PID_FILE"))"
    return 0
  fi
  rm -f "$API_PID_FILE"
  if [[ ! -x "$PROJECT_DIR/.venv/bin/stock-options-api" ]]; then
    echo "Missing $PROJECT_DIR/.venv/bin/stock-options-api" >&2
    echo "Create the virtual environment and install the project first." >&2
    return 1
  fi
  require_free_port "API" "$API_PORT"
  echo "Starting API..."
  cd "$PROJECT_DIR"
  nohup "$PROJECT_DIR/.venv/bin/stock-options-api" >>"$API_LOG" 2>&1 </dev/null &
  echo $! > "$API_PID_FILE"
  cd - >/dev/null
  if ! wait_for_url "API" "$API_URL/openapi.json" "$API_LOG"; then
    stop_service "API" "$API_PID_FILE" "$PROJECT_DIR"
    return 1
  fi
}

start_web() {
  if is_managed_process "$WEB_PID_FILE" "$WEB_DIR"; then
    echo "Dashboard is already running (PID $(read_pid "$WEB_PID_FILE"))"
    return 0
  fi
  rm -f "$WEB_PID_FILE"
  if [[ ! -d "$WEB_DIR/node_modules" ]]; then
    echo "Missing web/node_modules; run 'cd web && npm install' first." >&2
    return 1
  fi
  if [[ ! -f "$WEB_DIR/.env.local" ]]; then
    cp "$WEB_DIR/.env.example" "$WEB_DIR/.env.local"
    echo "Created web/.env.local from web/.env.example"
  fi
  local path_value
  path_value="$(web_path)"
  require_free_port "Dashboard" "$WEB_PORT"
  echo "Starting dashboard..."
  cd "$WEB_DIR"
  nohup env PATH="$path_value" npm run dev -- --host localhost --port "$WEB_PORT" --strictPort >>"$WEB_LOG" 2>&1 </dev/null &
  echo $! > "$WEB_PID_FILE"
  cd - >/dev/null
  if ! wait_for_url "Dashboard" "$WEB_URL/api/health" "$WEB_LOG" 10; then
    stop_service "Dashboard" "$WEB_PID_FILE" "$WEB_DIR"
    return 1
  fi
}

start_all() {
  refresh_default_scans
  start_api
  if ! start_web; then
    stop_service "API" "$API_PID_FILE" "$PROJECT_DIR"
    return 1
  fi
  echo
  echo "StockX is running"
  echo "Dashboard: $WEB_URL/scanner"
  echo "API:       $API_URL"
  echo "Logs:      $RUNTIME_DIR"
}

stop_all() {
  stop_service "Dashboard" "$WEB_PID_FILE" "$WEB_DIR"
  stop_service "API" "$API_PID_FILE" "$PROJECT_DIR"
}

status_service() {
  local name="$1"
  local pid_file="$2"
  local expected_dir="$3"
  local url="$4"
  if is_managed_process "$pid_file" "$expected_dir"; then
    echo "$name: running (PID $(read_pid "$pid_file"), $url)"
  else
    echo "$name: stopped"
  fi
}

status_all() {
  status_service "API" "$API_PID_FILE" "$PROJECT_DIR" "$API_URL"
  status_service "Dashboard" "$WEB_PID_FILE" "$WEB_DIR" "$WEB_URL/scanner"
}

show_logs() {
  echo "== API: $API_LOG =="
  tail -40 "$API_LOG" 2>/dev/null || true
  echo
  echo "== Dashboard: $WEB_LOG =="
  tail -40 "$WEB_LOG" 2>/dev/null || true
}

run_scan() {
  local strategy="${1:-}"
  local horizon="${2:-standard}"
  local universe="${3:-combined}"
  local version="v2"
  if [[ -z "$strategy" ]] || [[ ! "$strategy" =~ ^(put_sell|long_call|covered_call)$ ]]; then
    echo "Usage: ./run.sh scan {put_sell|long_call|covered_call} {standard|weekly|biweekly|monthly|long_term} [combined|sp500|nasdaq100]" >&2
    return 2
  fi
  if [[ ! "$horizon" =~ ^(standard|weekly|biweekly|monthly|long_term)$ ]]; then
    echo "Unsupported horizon: $horizon" >&2
    return 2
  fi
  if [[ ! "$universe" =~ ^(combined|sp500|nasdaq100)$ ]]; then
    echo "Unsupported universe: $universe" >&2
    return 2
  fi
  if [[ "$horizon" != "standard" ]]; then
    version="short_term"
  elif [[ "$strategy" == "covered_call" ]]; then
    echo "Covered calls support weekly, biweekly, or monthly horizons, not standard." >&2
    return 2
  fi
  if [[ "$strategy" == "covered_call" && "$horizon" == "monthly" ]]; then
    version="v3"
  fi
  echo "Generating $strategy/$universe/$horizon scanner snapshot..."
  "$PROJECT_DIR/.venv/bin/stock-options" scan --provider auto --version "$version" --strategy "$strategy" --horizon "$horizon" --universe "$universe" --top-movers 50 --limit 25 --covered-call-yield-cap 25
  echo "Snapshot ready. Refresh $WEB_URL/scanner"
}

refresh_default_scans() {
  echo "Refreshing all scanner snapshots..."
  run_scan put_sell standard combined
  run_scan put_sell weekly combined
  run_scan put_sell biweekly combined
  run_scan long_call standard combined
  run_scan long_call weekly combined
  run_scan long_call biweekly combined
  run_scan long_call monthly combined
  run_scan long_call long_term combined
  run_scan covered_call weekly combined
  run_scan covered_call biweekly combined
  run_scan covered_call monthly combined
  echo "Put-sell, long-call, and covered-call scanner snapshots are current."
}

usage() {
  echo "Usage: ./run.sh {start|stop|restart|status|logs}"
  echo "       ./run.sh scan {put_sell|long_call|covered_call} {standard|weekly|biweekly|monthly|long_term} [combined|sp500|nasdaq100]"
  echo "       ./run.sh scan-all"
}

case "${1:-}" in
  start)
    start_all
    ;;
  stop)
    stop_all
    ;;
  restart)
    stop_all
    start_all
    ;;
  status)
    status_all
    ;;
  logs)
    show_logs
    ;;
  scan)
    run_scan "${2:-}" "${3:-standard}" "${4:-combined}"
    ;;
  scan-all)
    refresh_default_scans
    ;;
  *)
    usage
    exit 2
    ;;
esac
