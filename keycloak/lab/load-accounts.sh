#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# LAB ONLY (D-046): fictitious accounts of the load test (D-096), charge-01 to
# charge-NN, in the lab Keycloak's `lab` realm, members of the agents' group.
# Never used against a real identity provider. The other accounts are never
# touched: `delete` removes only the names charge-<digits>.
#
# The passwords are random, generated at run time, written to the given file
# (mode 600, outside the repository, "user, password" per line, as
# ~/.obfusk8-test-accounts) and never printed. The admin password is read
# INSIDE the container from the Docker secret.
#
# Usage (from the repository root, lab stack running, profile `lab`):
#   keycloak/lab/load-accounts.sh create 50 <accounts file>
#   keycloak/lab/load-accounts.sh delete <accounts file>
set -eu
container=${KEYCLOAK_CONTAINER:-obfusk8-keycloak-1}
group=SG-Anonymiseur-Utilisateurs

in_keycloak() {  # the script on $1, its data on stdin
    docker exec -i "$container" sh -c '
        set -eu
        K=/opt/keycloak/bin/kcadm.sh
        C=$(mktemp /tmp/kcadm.XXXXXX)
        trap "rm -f $C" EXIT
        $K config credentials --config "$C" --server http://localhost:8080 --realm master --user admin \
            --password "$(cat /run/secrets/keycloak_admin_password)" >/dev/null 2>&1
        '"$1" sh "$group"
}

case ${1:-} in
    create)
        count=$2 file=$3
        [ ! -e "$file" ] || { echo "$0: $file already exists" >&2; exit 1; }
        python3 -I - "$count" "$file" <<'PY'
import os, secrets, sys
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w", encoding="ascii") as out:
    for number in range(1, int(sys.argv[1]) + 1):
        out.write(f"charge-{number:02d}, {secrets.token_urlsafe(24)}\n")
PY
        # One partial import: kcadm starts a JVM per call.
        python3 -I - "$file" "$group" <<'PY' | in_keycloak '
            $K create partialImport -r lab --config "$C" -f - >/dev/null
            echo "  comptes fictifs : $($K get users -r lab --config "$C" -q search=charge- -q max=500 --fields username --format csv --noquotes | grep -cE "^charge-[0-9]+$")"'
import json, sys
users = []
for line in open(sys.argv[1], encoding="ascii"):
    name, password = (part.strip() for part in line.split(","))
    users.append({
        "username": name, "enabled": True, "emailVerified": True, "email": f"{name}@example.invalid",
        "firstName": "Charge", "lastName": "Fictive", "groups": ["/" + sys.argv[2]],
        "credentials": [{"type": "password", "value": password, "temporary": False}],
    })
print(json.dumps({"ifResourceExists": "FAIL", "users": users}))
PY
        ;;
    delete)
        in_keycloak '
            $K get users -r lab --config "$C" -q search=charge- -q max=500 --fields id,username --format csv --noquotes \
                | while IFS=, read -r id name; do
                    case $name in charge-*[!0-9]*) ;; charge-[0-9]*) $K delete "users/$id" -r lab --config "$C" </dev/null ;; esac
                done
            echo "  comptes restants du royaume : $($K get users -r lab --config "$C" -q max=500 --fields username --format csv --noquotes | tr "\n" " ")"' </dev/null
        rm -f "$2"
        ;;
    *) echo "usage: $0 create <count> <accounts file> | delete <accounts file>" >&2; exit 2 ;;
esac
