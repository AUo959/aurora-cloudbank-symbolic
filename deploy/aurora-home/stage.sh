#!/bin/sh
# Copy the committed code into an empty folder laid out for Aurora's own Vercel
# project. The website's vercel.json and .vercelignore (which drops the API) are
# left out. The code goes in app/, because Vercel publishes a top-level api/
# folder as public functions. This script deploys nothing.
set -eu
target="${1:?usage: stage.sh <new folder>}"
[ ! -e "$target" ] || { echo "$target already exists" >&2; exit 1; }
repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
mkdir -p "$target/app"
git -C "$repo" archive HEAD | tar -x -C "$target/app"
rm -rf "$target/app/.vercelignore" "$target/app/vercel.json" "$target/app/tests" "$target/app/docs"
cp "$target/app/deploy/aurora-home/vercel.json" "$target/vercel.json"
cp -R "$target/app/deploy/aurora-home/public" "$target/public"
echo "Staged in $target"
