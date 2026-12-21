#!/usr/bin/env bash
# Stamp a get.sh template for a release. Usage: installer/stamp-get.sh <get.sh> <tarball> <tag> <outfile>
# Writes outfile (0755) with the tag, the tarball's file name and its sha256 filled in. The input is never edited.
set -euo pipefail

err() { printf 'error: %s\n' "$1" >&2; }

if [[ $# -ne 4 ]]; then
  err "usage: stamp-get.sh <get.sh> <tarball> <tag> <outfile>"
  exit 2
fi
in="$1" tarball="$2" tag="$3" out="$4"
[[ -f "$in" ]] || { err "template not found: $in"; exit 2; }
[[ -f "$tarball" ]] || { err "tarball not found: $tarball"; exit 2; }
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]] || { err "'$tag' is not a release tag (expected vX.Y.Z)"; exit 2; }
name="$(basename "$tarball")"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || { err "tarball name '$name' has characters other than letters, digits, . _ -"; exit 2; }
[[ "$(realpath -m "$in")" != "$(realpath -m "$out")" ]] || { err "outfile must differ from the template"; exit 2; }
for p in __SF_TAG__ __SF_TARBALL__ __SF_TARBALL_SHA256__; do
  [[ "$(grep -o "$p" "$in" | wc -l)" -eq 1 ]] || { err "template must hold $p exactly once"; exit 2; }
done
sum="$(sha256sum "$tarball" | awk '{print $1}')"
sed -e "s|__SF_TAG__|$tag|" -e "s|__SF_TARBALL__|$name|" -e "s|__SF_TARBALL_SHA256__|$sum|" "$in" >"$out"
chmod 0755 "$out"
printf 'stamped %s for %s (%s, sha256 %s)\n' "$out" "$tag" "$name" "$sum"
