#!/usr/bin/env bash
# Export only the publicly sourced compiled program, never the image's data directory.
set -euo pipefail
image=$1
prefix=$2
tag=$3
case "$prefix" in /src|/app) ;; *) exit 2;; esac
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
root=$(cd "$(dirname "$0")" && pwd)
target="$root/prebuilt"
temp=$(mktemp -d)
id=$(docker create "$image")
cleanup(){ docker rm "$id" >/dev/null 2>&1 || true; rm -rf "$temp"; }
trap cleanup EXIT
mkdir -p "$target"
docker cp "$id:$prefix/dist" "$temp/dist"
docker cp "$id:$prefix/dist-server" "$temp/dist-server"
tar --sort=name --owner=0 --group=0 --numeric-owner -C "$temp" -cf - dist dist-server | gzip -n > "$target/app.tar.gz"
(cd "$target" && sha256sum app.tar.gz > app.sha256)
printf '%s\n' "$tag" > "$target/UPSTREAM_TAG"
sha256sum "$root/local-voice.patch" | cut -d' ' -f1 > "$target/PATCH_SHA256"
printf "GitHub Actions run %s; source tag %s\n" "${GITHUB_RUN_ID:-local}" "$tag" > "$target/PROVENANCE"
