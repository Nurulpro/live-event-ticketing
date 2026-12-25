#!/bin/sh
# Every automated test: backend on a real PostgreSQL, frontend units, then a real browser on the running stack.
# Needs Docker and Node 22. CHANNEL=chrome uses the installed Chrome; otherwise Playwright downloads Chromium.
set -eu
cd "$(dirname "$0")"
port="${WEB_PORT:-8090}"

docker compose run --rm --build tests
cd frontend
npm ci
npm run lint
npm run typecheck
npm test
cd ..
docker compose up -d --build
until curl -sf "http://localhost:$port/api/health" > /dev/null; do sleep 2; done
cd frontend
[ -n "${CHANNEL:-}" ] || npx playwright install chromium
BASE_URL="http://localhost:$port" npm run e2e
