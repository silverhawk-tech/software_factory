#!/usr/bin/env bash
# Build the release assets for an existing tag: dev-skills-<tag>.tar.gz (the tag's tracked files under dev-skills-<tag>/)
# and SHA256SUMS. Usage (from inside the repo): installer/build-release.sh <tag> [outdir]   (outdir defaults to ./release-assets)
# The same tag always gives the same bytes. Nothing outside outdir is written.
set -euo pipefail

tag="${1:-}"
out="${2:-release-assets}"
if [[ ! "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]]; then
  echo "error: '$tag' is not a release tag (expected vX.Y.Z)" >&2
  exit 2
fi
if ! git rev-parse -q --verify "refs/tags/$tag^{commit}" >/dev/null; then
  echo "error: tag $tag does not exist in this repository" >&2
  exit 1
fi
mkdir -p "$out"
name="dev-skills-$tag"
git archive --format=tar --prefix="$name/" "refs/tags/$tag" | gzip -n >"$out/$name.tar.gz"
(cd "$out" && sha256sum "$name.tar.gz" >SHA256SUMS && sha256sum -c SHA256SUMS >/dev/null)
printf 'built %s/%s.tar.gz and SHA256SUMS for %s (%s)\n' "$out" "$name" "$tag" "$(git rev-parse "refs/tags/$tag^{commit}")"
