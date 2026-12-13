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

# Aurora answers from a copy of canon at the commits pinned in canon.pin.
fetch() { # <repository> <commit> <folder>
  name="$1" commit="$2" folder="$3"
  git init -q "$folder"
  git -C "$folder" fetch -q --depth 1 "https://github.com/AUo959/$name.git" "$commit"
  git -C "$folder" checkout -q FETCH_HEAD
}
. "$target/app/deploy/aurora-home/canon.pin"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fetch CanonRec "$CANONREC" "$work/canonrec"
fetch Aurora_ORIONCORE_Directory_Main "$ORIONCORE" "$work/orioncore"
library="$target/app/aurora_canon"
mkdir "$library"
cp -R "$work/canonrec/canon" "$work/canonrec/DRIFT_LOG.md" "$library/"
cp -R "$work/orioncore/tools/aurora_l1" "$library/aurora_l1"
echo "$CANONREC" > "$library/COMMIT"
echo "Staged in $target"
