#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Load test (D-096): starts host_monitor.py on the host and agents_load.py in a
# throwaway container of the app image (lab CA trusted), bounded to 1 CPU and
# 1.5 GB so that it cannot starve the stack unnoticed (its own use is in the report).
#
# Usage (from the repository root, lab stack running, accounts created by
# keycloak/lab/load-accounts.sh in $LOAD_DIR/accounts):
#   benchmarks/load/run.sh <mode> <run name> [agents_load.py options]
#   python3 benchmarks/load/report.py $LOAD_DIR/<run name>
set -eu
mode=$1 name=$2
shift 2
dir=${LOAD_DIR:-$HOME/.cache/obfusk8-load}
address=${BENCH_RESOLVE_ADDRESS:-$(sed -n 's/^BIND_ADDRESS=//p' .env)}
python3 benchmarks/load/host_monitor.py "$dir/$name.host.jsonl" &
monitor=$!
trap 'kill $monitor 2>/dev/null || true' EXIT
docker run --rm --name obfusk8-load --cpus 1 --memory 1500m --user "$(id -u):$(id -g)" \
    -e REQUESTS_CA_BUNDLE=/ca.crt -v "$HOME/.obfusk8-lab-ca/ca.crt:/ca.crt:ro" \
    -e BENCH_RESOLVE_ADDRESS="$address" -e BENCH_ACCOUNTS_FILE=/load/accounts -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$dir:/load" -v "$PWD:/repo:ro" -w /repo \
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev \
    benchmarks/load/agents_load.py "$mode" --out "/load/$name.events.jsonl" "$@"
