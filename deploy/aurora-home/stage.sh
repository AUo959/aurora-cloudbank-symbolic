#!/bin/sh
# Copy the committed code into an empty folder laid out for Aurora's own Vercel
# project. The website's vercel.json and .vercelignore (which drops the API) are
# left out. This script deploys nothing.
set -eu
target="${1:?usage: stage.sh <new folder>}"
[ ! -e "$target" ] || { echo "$target already exists" >&2; exit 1; }
repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
mkdir -p "$target"
git -C "$repo" archive HEAD | tar -x -C "$target"
rm -rf "$target/.vercelignore" "$target/tests" "$target/docs"
cp "$target/deploy/aurora-home/vercel.json" "$target/vercel.json"
echo "Staged in $target"
