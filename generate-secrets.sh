#!/usr/bin/env bash
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# -----------------------------------------------------------------------------
# Generates the ./secrets/ folder used by docker-compose (top-level "secrets:").
# To be run ONCE from the project root (where docker-compose.yml is located).
#
# Why a script rather than commands typed by hand:
# - avoids the generated values ending up in the shell history (~/.bash_history)
# - guarantees restrictive permissions from the moment of creation (no window
#   where the file is world-readable before a corrective chmod)
#
# Usage: ./generate-secrets.sh [--force]
#   --force  regenerate every secret, overwriting any existing file.
# -----------------------------------------------------------------------------
set -euo pipefail

FORCE=0
for arg in "$@"; do
    case "$arg" in
        --force) FORCE=1 ;;
        *)
            echo "Argument inconnu : $arg (seul --force est supporté)" >&2
            exit 1
            ;;
    esac
done

SECRETS_DIR="./secrets"
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

generate_random_secret() {
    local target_file="$1"
    if [ -f "$target_file" ] && [ "$FORCE" -ne 1 ]; then
        echo "  -> $target_file existe déjà, on ne l'écrase pas (relance avec --force pour régénérer)."
        return
    fi
    # 16 random bytes hex-encoded = exactly 32 ASCII characters = 32 bytes
    # once read as a literal string. oauth2-proxy accepts a cookie_secret
    # directly as raw bytes of length 16/24/32 *without* needing any
    # base64 decoding step, which sidesteps a real bug this script used
    # to have: `openssl rand -base64 32` uses the STANDARD base64 alphabet
    # (+, /, padding =), while oauth2-proxy decodes with the URL-safe
    # alphabet (-, _, no padding). Any +, / or = in the value makes that
    # decode fail silently, and oauth2-proxy then falls back to the raw
    # string length instead — which is almost never 16/24/32, hence the
    # "cookie_secret must be 16, 24, or 32 bytes... but is N bytes" error.
    # Hex encoding has no such ambiguity: what you generate is exactly
    # what gets used, byte for byte.
    umask 077
    openssl rand -hex 16 | tr -d '\n' > "$target_file"
    # 644, not 600: this file is read by containers running as their
    # own non-root image user (e.g. oauth2-proxy), whose UID generally
    # does not match the host user's. Docker Compose secrets (outside
    # Swarm mode) bind-mount the host file as-is, with no UID remapping
    # — a 600 file owned by the host user is unreadable by a different
    # container UID, causing a silent-looking "could not read cookie
    # secret file" at container startup. The secrets/ directory itself
    # stays 700, so no other host user can browse or open this file
    # directly regardless.
    chmod 644 "$target_file"
    echo "  -> $target_file généré (600, 32 octets hex)."
}

prompt_secret() {
    local label="$1"
    local target_file="$2"
    if [ -f "$target_file" ] && [ "$FORCE" -ne 1 ]; then
        echo "  -> $target_file existe déjà, on ne l'écrase pas (relance avec --force pour ressaisir)."
        return
    fi
    umask 077
    read -rsp "  Colle la valeur pour [$label] (rien ne s'affiche à l'écran) : " value
    echo
    printf '%s' "$value" > "$target_file"
    # 644 for the same reason as generate_random_secret above: the
    # consuming container's non-root UID rarely matches the host user's.
    chmod 644 "$target_file"
    echo "  -> $target_file écrit (600)."
}

# -----------------------------------------------------------------------------
# Shared gateway secret (audit 3.7): known only to Traefik and to `app`.
# Traefik injects it (overwriting any client-supplied value) on every
# request routed to `app` via a dynamic configuration file; `app`
# verifies it before any processing. Prevents a neighboring container
# on the same Docker network from joining `app` directly, outside
# Traefik, and forging X-Auth-Request-Email. The value must be
# IDENTICAL on both sides: it is generated once into the Docker
# secret, then the Traefik dynamic file is rendered from that same
# value.
GATEWAY_DYNAMIC_FILE="./traefik/dynamic/gateway-secret.yml"

render_gateway_dynamic() {
    local secret_file="$1"
    local value
    value="$(cat "$secret_file")"
    mkdir -p "$(dirname "$GATEWAY_DYNAMIC_FILE")"
    # 755, not the 700 that `umask 077` would otherwise produce: this
    # directory is bind-mounted (read-only) directly into Traefik, which
    # runs as its own non-root image user — a UID that does not match
    # the host user's. A 700 directory blocks that UID from even
    # traversing it, which silently kills Traefik's file provider
    # entirely (not just this one file), taking every router that
    # depends on the gateway-secret@file middleware down with it.
    # Reproduced for real: Traefik ran fine on a stale config until its
    # first restart after this directory was (re)created, at which
    # point every app-facing route started returning 404.
    chmod 755 "$(dirname "$GATEWAY_DYNAMIC_FILE")"
    umask 077
    cat > "$GATEWAY_DYNAMIC_FILE" <<EOF
# File GENERATED by generate-secrets.sh — DO NOT COMMIT (gitignored).
# Contains the shared gateway secret (audit 3.7) in clear text. Traefik
# injects it on every request routed to \`app\` (gateway-secret@file
# middleware, referenced by the app/app-upload/app-preview/app-metrics
# routers), overwriting any client-supplied value. Must match EXACTLY
# $secret_file (same value, generated at the same time). Regenerate
# BOTH together via this script after any rotation.
http:
  middlewares:
    gateway-secret:
      headers:
        customRequestHeaders:
          X-Internal-Gateway-Secret: "$value"
EOF
    chmod 644 "$GATEWAY_DYNAMIC_FILE"
    echo "  -> $GATEWAY_DYNAMIC_FILE rendu (600) à partir de $secret_file."
}

if [ "$FORCE" -eq 1 ]; then
    echo "⚠️  --force : les secrets existants seront régénérés et écrasés."
    echo
fi

echo "== Secrets générés automatiquement =="
generate_random_secret "$SECRETS_DIR/oauth2_cookie_secret.txt"
generate_random_secret "$SECRETS_DIR/gateway_secret.txt"
render_gateway_dynamic "$SECRETS_DIR/gateway_secret.txt"

echo
echo "== Secrets à saisir manuellement (valeurs existantes, ex: client secret Keycloak/Entra) =="
echo "⚠️  Si ces valeurs ont déjà circulé en clair ailleurs (chat, .env commité, capture d'écran),"
echo "    considère-les comme compromises : régénère un NOUVEAU secret côté Keycloak/Entra"
echo "    avant de le coller ici, plutôt que de recopier l'ancien."
prompt_secret "OAUTH2_PROXY_CLIENT_SECRET (client OIDC)" "$SECRETS_DIR/oauth2_client_secret.txt"
prompt_secret "Mot de passe admin Keycloak (lab uniquement)" "$SECRETS_DIR/keycloak_admin_password.txt"

echo
echo "Terminé. Contenu de $SECRETS_DIR :"
ls -la "$SECRETS_DIR"
echo
echo "Rappel : ajoute '$SECRETS_DIR/' à .gitignore si ce n'est pas déjà fait (voir gitignore-additions.txt)."
