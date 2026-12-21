#!/usr/bin/env bash
set -euo pipefail
umask 077

usage() {
  cat <<'EOF'
Usage:
  bash -s -- --tag vX.Y.Z --sha <40 hex> [--repo owner/name] [--install-tools] [-- <install.sh flags...>]
EOF
}

err() {
  printf 'error: %s\n' "$1" >&2
}

repo="${DS_BOOT_REPO:-silverhawk-tech/software_factory}"
tag=""
sha=""
install_tools=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag)
      if [[ $# -lt 2 ]]; then
        err "--tag requires a value"
        exit 2
      fi
      tag="$2"
      shift 2
      ;;
    --tag=*)
      tag="${1#--tag=}"
      shift
      ;;
    --sha)
      if [[ $# -lt 2 ]]; then
        err "--sha requires a value"
        exit 2
      fi
      sha="$2"
      shift 2
      ;;
    --sha=*)
      sha="${1#--sha=}"
      shift
      ;;
    --repo)
      if [[ $# -lt 2 ]]; then
        err "--repo requires a value"
        exit 2
      fi
      repo="$2"
      shift 2
      ;;
    --repo=*)
      repo="${1#--repo=}"
      shift
      ;;
    --install-tools)
      install_tools=1
      shift
      ;;
    --)
      shift
      break
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      err "unknown flag: $1"
      exit 2
      ;;
  esac
done

if [[ -z "$tag" ]]; then
  err "--tag is required"
  exit 2
fi

if [[ -z "$sha" ]]; then
  err "--sha is required"
  exit 2
fi

if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
  err "--sha must be a 40-character lowercase hex commit id"
  exit 2
fi

if [[ -z "$repo" ]]; then
  err "--repo cannot be empty"
  exit 2
fi

# --install-tools: git and python3 from the system package manager (sudo asked once); node and the agent CLIs are
# installed later by install.sh from pinned, checksum-verified downloads.
install_system_pkgs() {
  local missing=() pm sudo=""
  command -v git >/dev/null 2>&1 || missing+=(git)
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'; then
    missing+=(python3)
  fi
  if [[ ${#missing[@]} -eq 0 ]]; then
    printf 'ok, already installed: git, python3\n'
    return 0
  fi
  for pm in apt-get dnf pacman zypper apk brew; do
    command -v "$pm" >/dev/null 2>&1 && break
    pm=""
  done
  if [[ -z "$pm" ]]; then
    err "cannot install ${missing[*]}: no supported package manager (apt-get, dnf, pacman, zypper, apk, brew); install them yourself"
    exit 2
  fi
  if [[ "$pm" != brew && "$(id -u)" -ne 0 ]]; then
    if ! command -v sudo >/dev/null 2>&1; then
      err "cannot install ${missing[*]}: sudo is not available; install them yourself"
      exit 2
    fi
    sudo="sudo"
    printf 'installing %s with %s; sudo will ask for your password once\n' "${missing[*]}" "$pm"
    sudo -v || { err "sudo was not granted"; exit 2; }
  fi
  case "$pm" in
    apt-get) $sudo apt-get update -qq </dev/null && $sudo apt-get install -y -qq "${missing[@]}" </dev/null ;;
    dnf) $sudo dnf install -y -q "${missing[@]}" </dev/null ;;
    pacman) $sudo pacman -S --noconfirm --needed "${missing[@]/python3/python}" </dev/null ;;
    zypper) $sudo zypper --non-interactive install "${missing[@]}" </dev/null ;;
    apk) $sudo apk add --quiet "${missing[@]}" </dev/null ;;
    brew) brew install "${missing[@]}" </dev/null ;;
  esac || { err "package install failed for ${missing[*]}"; exit 1; }
  printf 'installed: %s\n' "${missing[*]}"
}

if [[ "$install_tools" -eq 1 ]]; then
  install_system_pkgs
fi

if ! command -v gh >/dev/null 2>&1; then
  err "missing prerequisite: gh (install the GitHub CLI, then run gh auth login)"
  exit 2
fi

if ! command -v git >/dev/null 2>&1; then
  err "missing prerequisite: git (install git)"
  exit 2
fi

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'; then
  err "missing prerequisite: python3 (>= 3.9)"
  exit 2
fi

if ! gh auth status </dev/null >/dev/null 2>&1; then
  err "gh is not logged in (run: gh auth login)"
  exit 2
fi

work=""
# shellcheck disable=SC2329
cleanup() {
  if [[ "${DS_BOOT_KEEP:-0}" != "1" && -n "$work" && -d "$work" ]]; then
    rm -rf "$work"
  fi
}
trap cleanup EXIT

work="$(mktemp -d)"

if ! gh repo clone "$repo" "$work/src" -- --quiet --no-checkout --branch "$tag" --depth 1 </dev/null; then
  err "cannot fetch $repo at $tag"
  exit 1
fi

actual_sha="$(git -C "$work/src" rev-parse HEAD)"
if [[ "$actual_sha" != "$sha" ]]; then
  err "tag $tag is at ${actual_sha:0:12}, not the pinned ${sha:0:12}; refusing to install"
  exit 1
fi

# Materialize only the verified commit, with hooks and user/system git config (filters) off
if ! GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null git -C "$work/src" -c core.hooksPath=/dev/null -c advice.detachedHead=false checkout --quiet --detach "$sha" </dev/null; then
  err "cannot check out the verified commit"
  exit 1
fi

install_args=("$@")
if [[ "$install_tools" -eq 1 ]]; then
  install_args+=(--install-tools)
fi

rc=0
export DS_SOURCE="gh:$repo@$tag"
if [[ ${#install_args[@]} -gt 0 ]]; then
  DS_REPO="$work/src" bash "$work/src/install.sh" "${install_args[@]}" || rc=$?
else
  DS_REPO="$work/src" bash "$work/src/install.sh" || rc=$?
fi
exit "$rc"
