#!/bin/sh
# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Copies the hooks into the clone's own hooks directory (D-088). Not core.hooksPath=tools/git-hooks: that path is read
# in the checked-out tree, so a branch without these files (the integration branches before the merge, any older
# branch) would run no hook at all. Rerun after any change to tools/git-hooks/.
set -eu
src=$(cd "$(dirname "$0")" && pwd)
dest=$(git rev-parse --git-common-dir)/hooks
git config --unset core.hooksPath || true
for f in pre-commit pre-merge-commit reference-transaction protected-branches; do
  install -m 755 "$src/$f" "$dest/$f"
done
echo "hooks installed in $dest"
