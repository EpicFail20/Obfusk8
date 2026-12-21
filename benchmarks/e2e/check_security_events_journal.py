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
"""
Passe finale, lot 4 (D-081): the security events journal holds metadata only.
Reads AUDIT_DIR/security-events.log on the host (default
/var/log/anonymiseur-audit) and checks every line: exactly the expected fields,
a closed event type, a site that is a host name or null, and none of the
canary words of the benchmarks. Prints counts, never a line.

Usage (on the Docker host, after e2e_extension_oidc.py events):
  python3 benchmarks/e2e/check_security_events_journal.py [JOURNAL]
Exit code 1 on any line out of form.
"""

import json
import re
import sys
from pathlib import Path

FIELDS = {"timestamp", "event", "user", "site", "mode", "client", "request_id"}
SERVER_FIELDS = {  # noqa: E501
    "image_confirmation": FIELDS | {"channel"},
    "object_kept": FIELDS | {"channel", "object", "detections"},
}
EVENTS = {"warned_bypass", "host_access_removed", "host_access_restored", "policy_invalid", *SERVER_FIELDS}
HOST = re.compile(r"[a-z0-9.-]{1,253}")
CANARIES = ("Zébulon", "Canari", "Témoin", "/c/", "https:")


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "/var/log/anonymiseur-audit/security-events.log")
    lines = path.read_text(encoding="utf-8").splitlines()
    bad = 0
    for line in lines:
        record = json.loads(line)
        expected = SERVER_FIELDS.get(record.get("event"), FIELDS)
        ok = (
            set(record) == expected
            and record["event"] in EVENTS
            and (record["site"] is None or HOST.fullmatch(record["site"]) is not None)
            and not any(word in line for word in CANARIES)
        )
        bad += not ok
    print(f"{path.name} : {len(lines)} ligne(s), {bad} hors forme")
    return 1 if bad or not lines else 0


if __name__ == "__main__":
    sys.exit(main())
