#!/usr/bin/env bash
set -euo pipefail

PORT=8765
BASE_URL="http://127.0.0.1:${PORT}"
SERVER_LOG="/tmp/attune-screenshot-server.log"

cleanup() {
  if [[ -n "${SERVER_PID:-}" ]]; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

mkdir -p screenshots .data
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}" >"${SERVER_LOG}" 2>&1 &
SERVER_PID=$!

for _ in {1..30}; do
  if curl --silent --fail "${BASE_URL}/api/health" >/dev/null; then
    break
  fi
  sleep 0.2
done
curl --silent --fail "${BASE_URL}/api/health" >/dev/null

MEETING_ID=$(curl --silent --fail "${BASE_URL}/api/meetings" | .venv/bin/python -c \
  'import json,sys; print(json.load(sys.stdin)["items"][0]["id"])')

curl --silent --fail -X DELETE "${BASE_URL}/api/meetings/${MEETING_ID}/messages" >/dev/null

google-chrome \
  --headless=new \
  --no-sandbox \
  --disable-gpu \
  --disable-renderer-backgrounding \
  --disable-backgrounding-occluded-windows \
  --disable-dev-shm-usage \
  --run-all-compositor-stages-before-draw \
  --user-data-dir="$(mktemp -d)" \
  --hide-scrollbars \
  --window-size=1440,1000 \
  --virtual-time-budget=3500 \
  --screenshot="screenshots/attune-overview.png" \
  "${BASE_URL}?capture=1" >/dev/null 2>&1

curl --silent --fail \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the action items and owners?","history":[]}' \
  "${BASE_URL}/api/meetings/${MEETING_ID}/chat" >/dev/null

google-chrome \
  --headless=new \
  --no-sandbox \
  --disable-gpu \
  --disable-renderer-backgrounding \
  --disable-backgrounding-occluded-windows \
  --disable-dev-shm-usage \
  --run-all-compositor-stages-before-draw \
  --user-data-dir="$(mktemp -d)" \
  --hide-scrollbars \
  --window-size=1440,1000 \
  --virtual-time-budget=3500 \
  --screenshot="screenshots/attune-chat.png" \
  "${BASE_URL}?capture=1" >/dev/null 2>&1

CHAT_CORNER=$(.venv/bin/python -m scripts.png_pixel screenshots/attune-chat.png 4 4)
if [[ "${CHAT_CORNER}" == "0,0,0" ]]; then
  google-chrome \
    --headless=new \
    --no-sandbox \
    --disable-gpu \
    --disable-renderer-backgrounding \
    --disable-backgrounding-occluded-windows \
    --disable-dev-shm-usage \
    --run-all-compositor-stages-before-draw \
    --user-data-dir="$(mktemp -d)" \
    --hide-scrollbars \
    --window-size=1440,1000 \
    --virtual-time-budget=3500 \
    --screenshot="screenshots/attune-chat.png" \
    "${BASE_URL}?capture=1" >/dev/null 2>&1
fi

CHAT_CORNER=$(.venv/bin/python -m scripts.png_pixel screenshots/attune-chat.png 4 4)
if [[ "${CHAT_CORNER}" == "0,0,0" ]]; then
  printf 'Headless Chrome produced an invalid black desktop capture. Run the script again.\n' >&2
  exit 1
fi

google-chrome \
  --headless=new \
  --no-sandbox \
  --disable-gpu \
  --disable-renderer-backgrounding \
  --disable-backgrounding-occluded-windows \
  --disable-dev-shm-usage \
  --run-all-compositor-stages-before-draw \
  --user-data-dir="$(mktemp -d)" \
  --hide-scrollbars \
  --window-size=390,844 \
  --force-device-scale-factor=1 \
  --virtual-time-budget=3500 \
  --screenshot="screenshots/attune-mobile.png" \
  "${BASE_URL}?capture=1" >/dev/null 2>&1

printf 'Captured screenshots/attune-overview.png, screenshots/attune-chat.png, and screenshots/attune-mobile.png\n'
