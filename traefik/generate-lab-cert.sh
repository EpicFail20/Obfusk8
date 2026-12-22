#!/usr/bin/env bash
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# LAB ONLY (D-054 point 2): a certificate authority restricted to *.lab.local
# and server certificates for APP_DOMAIN and keycloak.lab.local (D-062 point 2),
# served by Traefik instead of its default certificate. Traefik's default certificate (CN=TRAEFIK DEFAULT
# CERT) is regenerated at every start and does not name the service: no
# workstation can trust it, and the browser extension can only reach a
# server whose certificate the browser trusts (observed on 2026-10-07).
#
#   traefik/generate-lab-cert.sh            # CA (once) + server certificate
#   LAB_CA_DIR=/path traefik/generate-lab-cert.sh
#
# - The CA carries a critical nameConstraints extension (permitted DNS
#   .lab.local): a certificate it signs for any other name is refused by a
#   browser that trusts it (checked in Chromium on 2026-10-07). Importing it
#   on a workstation therefore cannot let it vouch for a real site.
# - The CA private key stays OUTSIDE the repository (LAB_CA_DIR, default
#   ~/.obfusk8-lab-ca, mode 700). Never copy it to a workstation: only
#   ca.crt is imported there (deploiement-lab.md / deployment-lab.md).
# - The server key is written to traefik/certs/ (ignored by git). Mode 644,
#   like traefik/dynamic/gateway-secret.yml: Traefik runs with cap_drop ALL
#   (no CAP_DAC_OVERRIDE) and must read it; the parent traefik/ directory
#   stays 700, so no other host account can.
# - Pilot and production use the establishment's certificates, never this CA.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
domain="${APP_DOMAIN:-$(sed -n 's/^APP_DOMAIN=//p' "$repo/.env" 2>/dev/null | tail -n 1)}"
ca_dir="${LAB_CA_DIR:-$HOME/.obfusk8-lab-ca}"
certs="$repo/traefik/certs"
# 397 days: below the 398-day limit browsers apply to server certificates.
leaf_days=397
ca_days=730

case "$domain" in
  *.lab.local) ;;
  *) echo "APP_DOMAIN must end in .lab.local (got '${domain}'): this CA is for the lab only" >&2; exit 1 ;;
esac
[ -w "$certs" ] || { echo "$certs is not writable (fix once: sudo chown \"\$USER\" $certs)" >&2; exit 1; }
[ "$(stat -c %a "$repo/traefik")" = 700 ] || { echo "$repo/traefik must be mode 700 (it protects the server key)" >&2; exit 1; }

umask 077
mkdir -p "$ca_dir"
chmod 700 "$ca_dir"
work="$(mktemp -d "$ca_dir/work.XXXXXX")"
trap 'rm -rf "$work"' EXIT

if [ ! -f "$ca_dir/ca.key" ]; then
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$ca_dir/ca.key"
  cat > "$work/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
prompt = no
x509_extensions = ca
[dn]
CN = obfusk8 lab CA (lab.local only)
[ca]
basicConstraints = critical, CA:true, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
nameConstraints = critical, permitted;DNS:.lab.local, permitted;DNS:lab.local
subjectKeyIdentifier = hash
EOF
  openssl req -new -x509 -key "$ca_dir/ca.key" -days "$ca_days" -sha256 -config "$work/ca.cnf" -out "$ca_dir/ca.crt"
  echo "lab CA created: $ca_dir/ca.crt (private key $ca_dir/ca.key, never leaves this directory)"
fi

# One server certificate per name: APP_DOMAIN (the application) and
# keycloak.lab.local (the lab Keycloak behind Traefik in HTTPS, D-062 point 2),
# picked by Traefik from the SNI (traefik/dynamic/lab-tls.yml).
issue() {
  local name="$1" out="$2"
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$work/$out.key"
  cat > "$work/$out.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = ${name}
[server]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:${name}
authorityKeyIdentifier = keyid
subjectKeyIdentifier = hash
EOF
  openssl req -new -key "$work/$out.key" -config "$work/$out.cnf" -out "$work/$out.csr"
  openssl x509 -req -in "$work/$out.csr" -CA "$ca_dir/ca.crt" -CAkey "$ca_dir/ca.key" -CAcreateserial \
    -days "$leaf_days" -sha256 -extfile "$work/$out.cnf" -extensions server -out "$work/$out.crt"
  openssl verify -CAfile "$ca_dir/ca.crt" "$work/$out.crt" >/dev/null
  install -m 644 "$work/$out.key" "$certs/$out.key"
  install -m 644 "$work/$out.crt" "$certs/$out.pem"
  echo "server certificate for ${name}: $certs/$out.pem (valid ${leaf_days} days)"
  openssl x509 -in "$certs/$out.pem" -noout -subject -enddate -fingerprint -sha256
}

issue "$domain" lab-server
issue keycloak.lab.local lab-keycloak
# The CA certificate (public, never its key) for oauth2-proxy, which reaches
# Keycloak in HTTPS through Traefik and must verify it (provider_ca_files in
# oauth2-proxy/oauth2-proxy.cfg; TLS verification is never disabled).
install -m 644 "$ca_dir/ca.crt" "$certs/lab-ca.pem"
echo "lab CA certificate for oauth2-proxy: $certs/lab-ca.pem"
