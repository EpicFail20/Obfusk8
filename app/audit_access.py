# Copyright (C) 2026 CARROLAGGI Xavier
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""Who may read the audit log (GET /api/audit, decision of 2026-12-22, D-086).

Every signed-in agent used to read the metadata of every other agent's
documents (identity, theme, counts). The route now answers only a member of
one of the groups listed in AUDIT_ADMIN_GROUPS, and nobody when the variable
is empty (closed by default, the human decision).

The caller's groups come from oauth2-proxy (`set_xauthrequest`), which
answers Traefik's forwardAuth with X-Auth-Request-Groups: the group claim of
the session, joined by commas (full paths such as "/SG-…" with Keycloak,
object identifiers with Entra ID). Traefik deletes a client-supplied copy of
every header listed in `authResponseHeaders` before setting the
authenticated one, so the header must stay in that list (docker-compose.yml,
middleware oidc-auth); checked on the stack by e2e_audit_access.py.
"""

import unicodedata
from collections.abc import Mapping

ENV_VAR = "AUDIT_ADMIN_GROUPS"
GROUPS_HEADER = "x-auth-request-groups"
# Bounds of the configuration only (the header itself is bounded by Traefik's
# header size limit): an Entra ID object id has 36 characters, a Keycloak path
# a few dozen; a handful of administrator groups is expected.
MAX_GROUPS = 50
MAX_GROUP_CHARS = 256


class AuditAccessConfigError(ValueError):
    """Invalid AUDIT_ADMIN_GROUPS: startup fails (same fail-fast choice as
    the other configurations of the application)."""


def _split(value: str) -> list[str]:
    return [group.strip() for group in value.split(",") if group.strip()]


def admin_groups_from_env(environ: Mapping[str, str]) -> frozenset[str]:
    """The administrator groups, empty when the variable is unset or blank.
    A control or format character (an invisible difference with the name the
    identity provider sends), an overlong name or too many groups is refused."""
    groups = _split(environ.get(ENV_VAR, ""))
    if len(groups) > MAX_GROUPS:
        raise AuditAccessConfigError(f"{ENV_VAR}: more than {MAX_GROUPS} groups")
    for group in groups:
        if len(group) > MAX_GROUP_CHARS:
            raise AuditAccessConfigError(f"{ENV_VAR}: a group name exceeds {MAX_GROUP_CHARS} characters")
        if any(unicodedata.category(char) in ("Cc", "Cf") for char in group):
            raise AuditAccessConfigError(f"{ENV_VAR}: control or format character in a group name")
    return frozenset(groups)


def is_audit_admin(groups_header: str, admin_groups: frozenset[str]) -> bool:
    """True when one of the caller's groups is exactly an administrator group
    (no prefix, substring or case folding). Always false with no group
    configured."""
    return bool(admin_groups) and not admin_groups.isdisjoint(_split(groups_header))
