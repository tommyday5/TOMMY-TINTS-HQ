#!/usr/bin/env bash
# An actual browser and app, using a new fixture DB in an isolated checkout.
# Run only on the hosted development runner. No credentials, live databases or
# provider traffic are needed. A skipped intake branch must fail this job.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
: "${PLAYWRIGHT_CORE_PATH:?Install the pinned test browser first}"
: "${PLAYWRIGHT_BROWSERS_PATH:?Use the dedicated test browser cache}"
fixture="$(mktemp -d "$PWD/.bookings-browser-XXXXXX")"
server=""
cleanup() {
  if [[ -n "$server" ]]; then
    kill "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
  fi
  if [[ -f "$fixture/server.log" ]]; then
    tail -n 40 "$fixture/server.log" || true
  fi
  rm -rf -- "$fixture"
}
trap cleanup EXIT

# Clear inherited environment; the application cannot make outbound connections.
env -i PATH="$PATH" HOME="$fixture" LANG=C.UTF-8 PYTHONUNBUFFERED=1 \
  HQ_DATA_DIR="$fixture" HQ_SESSION_SECRET=fictional-bookings-browser-only \
  HQ_PUBLIC_REQUESTS_ENABLED=true python -u -c '
import sys
def deny_outbound(event, args):
    if event == "socket.connect":
        raise RuntimeError("Offline browser fixture: app outbound connection denied")
sys.addaudithook(deny_outbound)
from app import app
app.run(host="127.0.0.1", port=18397, use_reloader=False)
' >"$fixture/server.log" 2>&1 &
server=$!
ready=false
for _ in $(seq 1 40); do
  if curl --noproxy '*' -fsS --max-time 1 http://127.0.0.1:18397/api/public/customer-request/status >"$fixture/status.json"; then
    ready=true
    break
  fi
  if ! kill -0 "$server" 2>/dev/null; then break; fi
  sleep 1
done
[[ "$ready" == true ]]
python -c 'import json,sys; assert json.load(open(sys.argv[1]))["enabled"] is True' "$fixture/status.json"
test ! -e "$fixture/customer_requests.sqlite3"  # no mounted or reused enquiry data

env -i PATH="$PATH" HOME="$fixture" LANG=C.UTF-8 \
  PLAYWRIGHT_CORE_PATH="$PLAYWRIGHT_CORE_PATH" \
  PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_BROWSERS_PATH" \
  LOCAL_TT_BASE=http://127.0.0.1:18397 TEST_PUBLIC_INTAKE=true \
  TEST_PUBLIC_INTAKE_DB="$fixture/customer_requests.sqlite3" \
  TEST_PUBLIC_RELOAD_BOUNDARY=true node tests/check_customer_bot_browser.cjs | tee "$fixture/browser.log"
grep -Fq 'PUBLIC_INTAKE_BRANCH: PASS' "$fixture/browser.log"
grep -Fq 'PUBLIC_RELOAD_BOUNDARY: PASS' "$fixture/browser.log"
if grep -Eq 'PUBLIC_(INTAKE_BRANCH|RELOAD_BOUNDARY): SKIPPED' "$fixture/browser.log"; then
  exit 1
fi
