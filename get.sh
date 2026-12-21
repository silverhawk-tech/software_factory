#!/usr/bin/env bash
# Software Factory one-line installer (Linux and WSL). The copy attached to a release has its three values stamped in.
set -euo pipefail
umask 077

usage() {
  cat <<'USAGE'
Usage:
  curl -fsSL <release url>/get.sh | bash -s -- [install.sh flags]
  bash get.sh [install.sh flags]
Downloads this release's tarball, checks it against two sha256 sums, unpacks it and runs its install.sh.
Needs: curl, tar, sha256sum, python3. SF_BASE_URL overrides the download location (tests only): https://github.com/... or http://127.0.0.1:PORT/... or http://localhost:PORT/...
USAGE
}

err() {
  printf 'error: %s\n' "$1" >&2
}

# stamped by installer/stamp-get.sh at release time
tag="__SF_TAG__"
tarball="__SF_TARBALL__"
want_sha="__SF_TARBALL_SHA256__"

# no backslash anywhere, no user info (an @) in the authority; an @ in the path or query is fine
bad_authority() {
  local a="${1#*://}"
  a="${a%%[/?#]*}"
  [[ "$1" == *\\* || "$a" == *@* ]]
}

# Download with redirects followed by hand (max 5): every hop must be https, or loopback http when the base itself is loopback.
fetch() {
  local url="$1" out="$2" base="$3" hdr="$2.hdr" code loc
  for _ in 0 1 2 3 4 5; do
    bad_authority "$url" && return 1
    case "$url" in
      https://*) ;;
      http://127.0.0.1:*|http://localhost:*) [[ "$base" == http://* ]] || return 1 ;;
      *) return 1 ;;
    esac
    code="$(curl -g -sS --proto '=https,http' --max-time 300 --retry 2 -D "$hdr" -o "$out" -w '%{http_code}' "$url")" || return 1
    case "$code" in
      200) return 0 ;;
      301|302|303|307|308)
        loc="$(sed -n 's/^[Ll][Oo][Cc][Aa][Tt][Ii][Oo][Nn]:[[:space:]]*\(.*[^[:space:]]\)[[:space:]]*$/\1/p' "$hdr" | tail -n 1)"
        [[ -n "$loc" ]] || return 1
        loc="$(python3 -I -c 'import sys, urllib.parse as u; print(u.urljoin(sys.argv[1], sys.argv[2]))' "$url" "$loc")" || return 1
        url="$loc" ;;
      *) return 1 ;;
    esac
  done
  return 1
}

main() {
  case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    --) shift ;;
  esac
  if [[ "$tag" == __SF_* || "$tarball" == __SF_* || "$want_sha" == __SF_* ]]; then
    err "this get.sh is an unstamped template; use the get.sh attached to a release"
    exit 2
  fi
  local t
  for t in curl tar sha256sum python3; do
    command -v "$t" >/dev/null 2>&1 || { err "missing prerequisite: $t"; exit 2; }
  done

  local base="${SF_BASE_URL:-https://github.com/silverhawk-tech/software_factory/releases/download/$tag}"
  base="${base%/}"
  # https only, except a loopback web server (tests); https hosts other than github.com are refused
  if bad_authority "$base"; then err "refusing download base '$base': no user info or backslash allowed"; exit 2; fi
  case "$base" in
    https://github.com/*|http://127.0.0.1:*|http://localhost:*) ;;
    *) err "refusing download base '$base' (allowed: https://github.com/... or http://127.0.0.1:PORT/... or http://localhost:PORT/...)"; exit 2 ;;
  esac

  local work
  work="$(mktemp -d)"
  # shellcheck disable=SC2329
  cleanup() {
    if [[ "${DS_GET_KEEP:-0}" != "1" ]]; then rm -rf "$work"; fi
  }
  trap cleanup EXIT

  local f
  for f in "$tarball" SHA256SUMS; do
    fetch "$base/$f" "$work/$f" "$base" </dev/null || { err "cannot download $base/$f"; exit 1; }
  done

  local got listed
  got="$(sha256sum "$work/$tarball" | awk '{print $1}')"
  if [[ "$got" != "$want_sha" ]]; then
    err "check 1 failed: tarball sha256 does not match the value stamped into get.sh; nothing installed"
    exit 1
  fi
  listed="$(awk -v n="$tarball" '{ f=$2; sub(/^\*/, "", f); if (f == n) { print $1; exit } }' "$work/SHA256SUMS")"
  if [[ "$listed" != "$want_sha" ]]; then
    err "check 2 failed: SHA256SUMS does not list the stamped hash for $tarball; nothing installed"
    exit 1
  fi

  # refuse anything but regular files and directories, absolute or `..` names, and more than one top directory
  python3 -I -c '
import sys, tarfile
tops = set()
with tarfile.open(sys.argv[1]) as tf:
    for m in tf:
        parts = m.name.split("/")
        if not (m.isreg() or m.isdir()) or m.name.startswith("/") or ".." in parts or not parts[0] or parts[0] == ".":
            sys.exit("unsafe member in tarball: " + m.name)
        tops.add(parts[0])
if len(tops) != 1:
    sys.exit("tarball must have exactly one top directory")
' "$work/$tarball" || { err "tarball has an unsafe member or layout; nothing installed"; exit 1; }

  mkdir "$work/src"
  tar -xzf "$work/$tarball" --no-same-owner -C "$work/src" || { err "cannot unpack the tarball"; exit 1; }
  local dirs=("$work"/src/*/)
  if [[ ${#dirs[@]} -ne 1 || ! -f "${dirs[0]}install.sh" ]]; then
    err "tarball must hold one top directory with install.sh"
    exit 1
  fi

  local rc=0
  DS_REPO="${dirs[0]%/}" DS_SOURCE="get:$tag" bash "${dirs[0]}install.sh" "$@" || rc=$?
  exit "$rc"
}

# a function body is read whole, so a child process cannot eat the rest of a piped script
main "$@"
