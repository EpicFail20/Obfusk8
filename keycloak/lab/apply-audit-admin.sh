#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# LAB ONLY (D-046): creates the group allowed to read the audit log
# (AUDIT_ADMIN_GROUPS, D-086) in the lab Keycloak's `lab` realm, if missing,
# and makes one test account a member. Never used against a real identity
# provider: there, the establishment's administrators manage the group.
#
# The account is designated by its label (compte-N, line N of
# ~/.obfusk8-test-accounts); its user name goes to the container on stdin
# and is never printed. The admin password is read INSIDE the container from
# the Docker secret; kcadm's session file is removed on exit. Idempotent.
# The group reaches the session at the account's next sign-in.
#
# Usage (from the repository root, lab stack running, profile `lab`):
#   keycloak/lab/apply-audit-admin.sh compte-3
set -eu
container=${KEYCLOAK_CONTAINER:-obfusk8-keycloak-1}
accounts=${BENCH_ACCOUNTS_FILE:-$HOME/.obfusk8-test-accounts}
group=SG-Anonymiseur-Audit
case ${1:-} in
    compte-[0-9]*) line=${1#compte-} ;;
    *) echo "usage: $0 compte-N" >&2; exit 2 ;;
esac
user=$(sed -n "${line}p" "$accounts" | cut -d, -f1 | tr -d ' ')
[ -n "$user" ] || { echo "$0: $1 not found in the accounts file" >&2; exit 1; }
printf '%s\n' "$user" | docker exec -i "$container" sh -c '
    set -eu
    read -r user
    K=/opt/keycloak/bin/kcadm.sh
    C=$(mktemp /tmp/kcadm.XXXXXX)
    trap "rm -f $C" EXIT
    # No awk in the Keycloak image: exact name match in the shell.
    group_id() {
        $K get groups -r lab --config "$C" -q search="$1" -q exact=true --fields id,name --format csv --noquotes \
            | while IFS=, read -r id name; do [ "$name" = "$1" ] && echo "$id"; done; true
    }
    $K config credentials --config "$C" --server http://localhost:8080 --realm master --user admin \
        --password "$(cat /run/secrets/keycloak_admin_password)" >/dev/null 2>&1
    gid=$(group_id "$1")
    if [ -z "$gid" ]; then
        $K create groups -r lab --config "$C" -s name="$1" >/dev/null
        gid=$(group_id "$1")
        echo "  groupe créé : $1"
    fi
    uid=$($K get users -r lab --config "$C" -q username="$user" -q exact=true --fields id --format csv --noquotes)
    [ -n "$uid" ] || { echo "  compte introuvable dans le royaume" >&2; exit 1; }
    $K update "users/$uid/groups/$gid" -r lab --config "$C" -s realm=lab -s userId="$uid" -s groupId="$gid" -n
    echo "  membre : $2"
' sh "$group" "$1"
