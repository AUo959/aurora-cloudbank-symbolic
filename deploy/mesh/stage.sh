#!/bin/sh
# Copy the committed mesh server, and nothing else, into an empty folder laid out
# for its own Vercel project. This script deploys nothing.
set -eu
target="${1:?usage: stage.sh <new folder>}"
[ ! -e "$target" ] || { echo "$target already exists" >&2; exit 1; }
repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
mkdir -p "$target"
git -C "$repo" archive HEAD -- \
  config/mesh modules/ai_core modules/data_guardian \
  src/__init__.py src/core src/dashboard/agent_constellation.html src/interfaces src/mesh \
  src/middleware src/security src/servers/mesh_server.py \
  | tar -x -C "$target"
git -C "$repo" archive HEAD:deploy/mesh -- .python-version app.py requirements.txt vercel.json | tar -x -C "$target"
git -C "$repo" rev-parse HEAD > "$target/COMMIT"
echo "Staged in $target"
