#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# EXT-98: the same load through the same Traefik on two `app` containers, with
# uvicorn's default keep-alive (5 s) and with 100 s. Throwaway containers on an
# internal network, about one minute. With "frozen", both `app` containers are
# paused 0.3 s every second, as the previews froze the process (EXT-95): a
# request that arrives during a freeze is still unread when the 5 s expire.
# Usage: benchmarks/load/keepalive_probe.sh <app image> <traefik image> [frozen]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
app=$1 traefik=$2 frozen=${3:-} net=obfusk8-keepalive conf=$(mktemp -d)
clean() { docker rm -f ka-5 ka-100 ka-traefik >/dev/null 2>&1 || true; docker network rm "$net" >/dev/null 2>&1 || true; rm -r "$conf"; }
trap clean EXIT INT TERM
docker network create --internal "$net" >/dev/null
for keep in 5 100; do
    docker run -d --name "ka-$keep" --network "$net" --memory 1g --tmpfs /tmp --tmpfs /data/tmp:uid=1000,gid=1000 \
        --tmpfs /data/audit:uid=1000,gid=1000 --entrypoint uvicorn "$app" \
        main:app --host 0.0.0.0 --port 8000 --no-proxy-headers --no-access-log --timeout-keep-alive "$keep" >/dev/null
done
cat > "$conf/routes.yml" <<YML
http:
  routers:
    k5: {rule: "PathPrefix(\`/k5\`)", service: k5, middlewares: [strip]}
    k100: {rule: "PathPrefix(\`/k100\`)", service: k100, middlewares: [strip]}
  middlewares:
    strip: {stripPrefix: {prefixes: [/k5, /k100]}}
  services:
    k5: {loadBalancer: {servers: [{url: "http://ka-5:8000"}]}}
    k100: {loadBalancer: {servers: [{url: "http://ka-100:8000"}]}}
YML
chmod 755 "$conf" && chmod 644 "$conf/routes.yml"
docker run -d --name ka-traefik --network "$net" -v "$conf:/conf:ro" "$traefik" \
    --entrypoints.web.address=:8080 --providers.file.filename=/conf/routes.yml >/dev/null
sleep 12
for keep in 5 100; do
    docker run --rm --network "$net" -v "$here:/bench:ro" --entrypoint python "$app" \
        /bench/keepalive_probe.py "http://ka-traefik:8080/k$keep/health" 5 45 &
done
if [ "$frozen" = frozen ]; then
    end=$(($(date +%s) + 45))
    while [ "$(date +%s)" -lt "$end" ]; do
        docker pause ka-5 ka-100 >/dev/null; sleep 0.3
        docker unpause ka-5 ka-100 >/dev/null; sleep 0.6
    done
fi
wait
