#!/usr/bin/env bash
# Usage: patches/regen.sh [--check]  (UP = upstream dir, default ../upstream)
# Regenerates patches/<skill>.patch = diff -ru upstream vendored; --check proves each applies cleanly and reproduces skills/<skill>.
set -euo pipefail
R=$(cd "$(dirname "$0")/.." && pwd); UP=${UP:-$R/../upstream}
src(){ case $1 in verification-before-completion|finishing-a-development-branch) echo obra;; *) echo mattpocock;; esac; }
SK=(grilling to-spec to-tickets implement tdd pr diagnosing-bugs retro verification-before-completion finishing-a-development-branch)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
for s in "${SK[@]}"; do
  o=$(src $s)
  if [ "${1:-}" = --check ]; then
    cp -r "$UP/$o/$s" "$W/$s"
    (cd "$W" && patch -s -p3 --no-backup-if-mismatch -d "$s" < "$R/patches/$s.patch" >/dev/null) \
      || { echo "FAIL apply $s"; exit 1; }
    diff -r "$W/$s" "$R/skills/$s" >/dev/null || { echo "FAIL differs $s"; exit 1; }
    echo "ok $s"
  else
    mkdir -p "$W/g/upstream/$o" "$W/g/dev-skills/skills"
    cp -r "$UP/$o/$s" "$W/g/upstream/$o/$s"; cp -r "$R/skills/$s" "$W/g/dev-skills/skills/$s"
    (cd "$W/g" && diff -ruN "upstream/$o/$s" "dev-skills/skills/$s" | sed -E "s/^(---|\+\+\+) ([^\t]+)\t.*/\1 \2/" > "$R/patches/$s.patch" || [ ${PIPESTATUS[0]} -le 1 ])
    rm -rf "$W/g"
  fi
done
