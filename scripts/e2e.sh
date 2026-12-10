#!/usr/bin/env bash
# End-to-end browser test of the web app (make e2e). Starts the app on port 18181 with an
# empty data directory, runs apps/web/e2e/flow.py in the Playwright Docker image, stops the app.
# System Docker or rootless Docker for dev (scripts/docker-env.sh, ADR-182): with rootless, the
# container's "host" network is rootlesskit's own, and the app on 127.0.0.1 is reached as
# $DOCKER_HOST_ADDR (10.0.2.2 over the default bridge, not --network host; the daemon needs
# DOCKERD_ROOTLESS_ROOTLESSKIT_DISABLE_HOST_LOOPBACK=false).
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=docker-env.sh
. scripts/docker-env.sh
DATA=$(mktemp -d)
trap 'kill $APP 2>/dev/null || true; rm -rf "$DATA"' EXIT
[ -f testdata/generated/chair.stl ] || uv run python testdata/generate.py
(cd apps/web && npm run build >/dev/null)
# a user for the browser test (logins are on, as in production)
COVER_DATA_DIR=$DATA uv run python -c "
from pathlib import Path; import os
from coverapi.auth import Auth
a = Auth(Path(os.environ['COVER_DATA_DIR']) / 'app.db')
u = a.add_user('tester', 'Tester', 'admin', None, True)
a.set_password(a.invite(u.id), 'browser-test-password')"
# no login code by mail on a scratch directory without a mail server (ADR-123)
COVER_DATA_DIR=$DATA uv run cover-users two-factor off >/dev/null
COVER_DATA_DIR=$DATA COVER_PORT=18181 uv run cover-web >"$DATA/web.log" 2>&1 &
APP=$!
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:18181/api/health >/dev/null && break; sleep 1; done
docker run --rm "${DOCKER_NET[@]}" "${DOCKER_AS_ME[@]}" -e HOME=/tmp -v "$PWD:/repo:ro" \
  -e COVER_E2E_URL="http://$DOCKER_HOST_ADDR:18181" \
  mcr.microsoft.com/playwright/python:v1.63.0-noble \
  bash -c "pip install -q --user playwright==1.63.0 >/dev/null 2>&1 && python /repo/apps/web/e2e/flow.py"
