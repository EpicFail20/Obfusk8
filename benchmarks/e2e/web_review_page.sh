#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# The JavaScript of the web review pages in Chromium (D-092): renders the real
# pages with the app image (render_review_pages.py), then runs
# web_review_page.mjs in the Playwright image the extension already pins (its
# Chromium only: no npm package, no new dependency). No network, no stack.
#
# Usage: benchmarks/e2e/web_review_page.sh [APP_IMAGE]   (default: the local app image)
set -eu
cd "$(dirname "$0")/../.."
APP_IMAGE="${1:-ghcr.io/epicfail20/obfusk8-app:0.2.0-dev}"
# Same image and digest as PLAYWRIGHT_IMAGE in the extension's tools/run.sh: update both together.
PLAYWRIGHT_IMAGE="mcr.microsoft.com/playwright:v1.63.0-noble@sha256:eff16c30e6f3f4af0a03fa4b706120d5e9b0891c344a27d64559aff5900a4a27"
PAGES="$(mktemp -d)"
trap 'rm -rf "$PAGES"' EXIT
docker run --rm --network none --read-only --memory 1g --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp --tmpfs "/data/tmp:uid=$(id -u)" --tmpfs "/data/audit:uid=$(id -u)" \
  -v "$PWD:/repo:ro" -v "$PAGES:/out" -w /tmp --user "$(id -u):$(id -g)" \
  -e PYTHONPATH=/repo/app -e PYTHONDONTWRITEBYTECODE=1 -e DOCUMENT_WORKER_START=fork \
  --entrypoint python "$APP_IMAGE" /repo/benchmarks/e2e/render_review_pages.py /out
docker run --rm --init --network none --memory 2g --pids-limit 512 --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e HOME=/tmp/home --tmpfs /tmp:size=512m --shm-size 256m \
  -v "$PWD/benchmarks/e2e/web_review_page.mjs:/w/check.mjs:ro" -v "$PAGES:/pages:ro" -w /w \
  "$PLAYWRIGHT_IMAGE" timeout 120 node check.mjs /pages/
