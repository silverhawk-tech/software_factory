#!/usr/bin/env python3
"""Install pinned CLI tools (node, claude, codex, agy) with checksum verification."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple


DOWNLOAD_TIMEOUT_SECONDS = 120
CHUNK_SIZE = 65536

AGENT_TO_TOOL: Dict[str, str] = {
    "claude": "claude",
    "codex": "codex",
    "gemini": "agy",
    "agy": "agy",
}

TOOL_BIN_ENV: Dict[str, str] = {
    "claude": "CLAUDE_BIN",
    "codex": "CODEX_BIN",
    "agy": "AGY_BIN",
}

LOGIN_MESSAGES: Dict[str, str] = {
    "claude": "login: claude auth login",
    "codex": "login: codex login",
    "agy": "login: agy (run it once; it asks you to sign in)",
}


class RefusedError(Exception):
    """Raised when an install step is refused for safety or integrity reasons."""


class InstallFailedError(Exception):
    """Raised when an install step fails due to I/O, network, or archive errors."""


# Test hooks: set only by the unit tests (in-process). The environment never changes where pins come from,
# which platform is assumed, or whether plain http is allowed.
_TEST_PINS_PATH: Optional[Path] = None
_TEST_PLATFORM: Optional[str] = None
_TEST_ALLOW_HTTP = False


def _is_test_mode() -> bool:
    return _TEST_ALLOW_HTTP


def _get_home() -> Path:
    env_home = os.environ.get("HOME")
    if env_home:
        return Path(env_home)
    return Path.home()


def _get_pins_path() -> Path:
    if _TEST_PINS_PATH is not None:
        return _TEST_PINS_PATH
    return Path(__file__).resolve().parent / "tools.json"


def _is_musl(machine: str) -> bool:
    candidates = [
        Path(f"/lib/libc.musl-{machine}.so.1"),
        Path("/lib/libc.musl-x86_64.so.1"),
        Path("/lib/libc.musl-aarch64.so.1"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return True
    try:
        proc = subprocess.run(
            ["ldd", "/bin/ls"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}".lower()
        return "musl" in combined
    except (OSError, subprocess.SubprocessError):
        return False


def detect_platform() -> Tuple[str, str]:
    """Return (platform_key, os_name)."""
    if _TEST_PLATFORM:
        return _TEST_PLATFORM, _TEST_PLATFORM.split("-", 1)[0].lower()

    sys_os = platform.system().lower()
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        arch = "x64"
    elif machine in ("aarch64", "arm64"):
        arch = "arm64"
    else:
        arch = machine or "unknown"

    if sys_os != "linux":
        return f"{sys_os}-{arch}", sys_os

    plat = f"linux-{arch}"
    if _is_musl(machine):
        plat = f"{plat}-musl"
    return plat, "linux"


def _is_executable_file(path: Path) -> bool:
    try:
        return path.is_file() and os.access(str(path), os.X_OK)
    except OSError:
        return False


def is_tool_present(tool: str, home: Path) -> bool:
    env_path = os.environ.get("PATH", "")
    local_bin = home / ".local" / "bin"

    if tool == "node":
        if shutil.which("node", path=env_path):
            return True
        return _is_executable_file(local_bin / "node")

    env_var = TOOL_BIN_ENV.get(tool)
    candidate = (os.environ.get(env_var, "").strip() if env_var else "") or tool
    if os.sep in candidate:
        return _is_executable_file(Path(candidate))
    if shutil.which(candidate, path=env_path):
        return True
    return _is_executable_file(local_bin / candidate)


def _validate_url(url: str, test_mode: bool) -> None:
    if not url.isascii():
        raise RefusedError("url is not plain ASCII")
    parsed = urllib.parse.urlparse(url)
    if test_mode:
        allowed = ("https", "http")
    else:
        allowed = ("https",)
    if parsed.scheme not in allowed or not parsed.netloc:
        raise RefusedError(f"disallowed url scheme: {parsed.scheme or 'none'}")


def _extract_checksum(pin_entry: Dict[str, str]) -> Tuple[str, str]:
    if "integrity" in pin_entry:  # npm style: sha512-<base64>
        algo, _, b64 = str(pin_entry["integrity"]).partition("-")
        if algo != "sha512" or not b64:
            raise RefusedError("integrity must be sha512-<base64>")
        try:
            return "sha512", base64.b64decode(b64, validate=True).hex()
        except (binascii.Error, ValueError) as exc:
            raise RefusedError("integrity is not valid base64") from exc
    if "sha512" in pin_entry:
        return "sha512", str(pin_entry["sha512"]).strip().lower()
    if "sha256" in pin_entry:
        return "sha256", str(pin_entry["sha256"]).strip().lower()
    raise RefusedError("missing checksum in pin")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def _refuse(self, req, fp, code, msg, headers):  # noqa: ANN001
        raise RefusedError(f"unexpected redirect (HTTP {code})")  # before the Location header is parsed

    http_error_301 = http_error_302 = http_error_303 = http_error_307 = http_error_308 = _refuse


def _entry_ok(entry: Path, root: Path) -> bool:
    """A regular, non-symlink file whose real path is inside root's real path."""
    try:
        return entry.is_file() and not entry.is_symlink() and _is_within(Path(os.path.realpath(root)), Path(os.path.realpath(entry)))
    except OSError:
        return False


def _open(req: urllib.request.Request, follow_redirects: bool = True):
    if follow_redirects:
        return urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SECONDS)
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=DOWNLOAD_TIMEOUT_SECONDS)


def _download_and_verify(
    url: str,
    pin_entry: Dict[str, str],
    dest_file: Path,
    test_mode: bool,
    follow_redirects: bool = True,
) -> None:
    _validate_url(url, test_mode=test_mode)
    algo, expected = _extract_checksum(pin_entry)
    hasher = hashlib.new(algo)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "dev-skills-tools-installer/1.0"},
    )
    try:
        with _open(req, follow_redirects) as resp:
            with dest_file.open("wb") as out:
                while True:
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    out.write(chunk)
    except (urllib.error.URLError, urllib.error.HTTPError, http.client.HTTPException, TimeoutError, OSError) as exc:
        if dest_file.exists():
            try:
                dest_file.unlink()
            except OSError:
                pass
        raise InstallFailedError(str(exc)) from exc

    actual = hasher.hexdigest().lower()
    if not hmac.compare_digest(actual, expected):
        if dest_file.exists():
            try:
                dest_file.unlink()
            except OSError:
                pass
        raise RefusedError("checksum mismatch")


def _is_within(root: Path, candidate: Path) -> bool:
    return candidate == root or root in candidate.parents


def _validate_tar_members(tf: tarfile.TarFile, dest_dir: Path) -> None:
    dest_root = dest_dir.resolve()
    for member in tf.getmembers():
        name = member.name
        if not name:
            raise RefusedError("empty archive member name")
        normalized = name.replace("\\", "/")
        if normalized.startswith("/") or os.path.isabs(name) or PurePosixPath(normalized).is_absolute():
            raise RefusedError(f"unsafe archive member: {name}")
        if ".." in normalized.split("/"):
            raise RefusedError(f"unsafe archive member: {name}")
        if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
            raise RefusedError(f"unsupported archive member type: {name}")

        target_path = (dest_root / normalized).resolve()
        if not _is_within(dest_root, target_path):
            raise RefusedError(f"archive member escapes root: {name}")

        if member.issym():
            linkname = member.linkname
            link_norm = linkname.replace("\\", "/")
            if link_norm.startswith("/") or os.path.isabs(linkname):
                raise RefusedError(f"unsafe symlink target: {linkname}")
            link_target = (target_path.parent / link_norm).resolve()
            if not _is_within(dest_root, link_target):
                raise RefusedError(f"symlink escapes root: {name} -> {linkname}")
        elif member.islnk():
            linkname = member.linkname
            link_norm = linkname.replace("\\", "/")
            if link_norm.startswith("/") or os.path.isabs(linkname) or ".." in link_norm.split("/"):
                raise RefusedError(f"unsafe hardlink target: {linkname}")
            link_target = (dest_root / link_norm).resolve()
            if not _is_within(dest_root, link_target):
                raise RefusedError(f"hardlink escapes root: {name} -> {linkname}")


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(str(archive_path), "r:*") as tf:
            _validate_tar_members(tf, dest_dir)
            if sys.version_info >= (3, 12):
                tf.extractall(path=str(dest_dir), filter="data")
            else:
                tf.extractall(path=str(dest_dir))
    except RefusedError:
        raise
    except (tarfile.TarError, OSError) as exc:
        raise InstallFailedError(f"invalid archive: {exc}") from exc


def _symlink_atomic(target: Path, link_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link_path.parent / f".{link_path.name}.tmp.{os.getpid()}"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(str(target), str(tmp_link))
    os.replace(str(tmp_link), str(link_path))


def _place_binary_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.parent / f".{dst.name}.tmp.{os.getpid()}"
    if tmp_dst.exists() or tmp_dst.is_symlink():
        tmp_dst.unlink()
    shutil.copy2(str(src), str(tmp_dst))
    os.chmod(str(tmp_dst), 0o755)
    os.replace(str(tmp_dst), str(dst))


def _find_extracted_root(stage_dir: Path, expected_rel: Path) -> Path:
    if (stage_dir / expected_rel).exists():
        return stage_dir
    entries = [p for p in stage_dir.iterdir() if p.is_dir()]
    if len(entries) == 1 and (entries[0] / expected_rel).exists():
        return entries[0]
    raise RefusedError(f"expected {expected_rel} not found in archive")


def _find_file_named(root: Path, filename: str) -> Optional[Path]:
    direct = root / filename
    if direct.is_file():
        return direct
    for dirpath, _dirnames, filenames in os.walk(str(root)):
        if filename in filenames:
            candidate = Path(dirpath) / filename
            if candidate.is_file():
                return candidate
    return None


def _swap_in_dir(src: Path, dst: Path) -> None:
    """Move src to dst; an existing dst is kept aside until the move works, then removed."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    backup = dst.parent / f".{dst.name}.old.{os.getpid()}"
    had_old = dst.exists() or dst.is_symlink()
    if had_old:
        os.replace(str(dst), str(backup))
    try:
        shutil.move(str(src), str(dst))
    except OSError:
        if had_old:
            shutil.rmtree(str(dst), ignore_errors=True)
            os.replace(str(backup), str(dst))
        raise
    if had_old:
        shutil.rmtree(str(backup), ignore_errors=True)


def _place_tool(
    kind: str,
    version: str,
    plat: str,
    download_path: Path,
    tmpdir: Path,
    home: Path,
) -> None:
    local_bin = home / ".local" / "bin"

    if kind == "node":
        stage_dir = tmpdir / "extract"
        _safe_extract_tar(download_path, stage_dir)
        extracted_root = _find_extracted_root(stage_dir, Path("bin") / "node")
        install_dir = home / ".local" / "share" / "dev-skills-tools" / "node" / f"v{version}"
        _swap_in_dir(extracted_root, install_dir)
        bin_dir = install_dir / "bin"
        for name in ("node", "npm", "npx"):
            target = bin_dir / name
            if target.exists() or target.is_symlink():
                if target.is_file() and not target.is_symlink():
                    os.chmod(str(target), 0o755)
                link = local_bin / name
                if link.exists() or link.is_symlink():
                    if not link.is_symlink() or "dev-skills-tools" not in os.readlink(str(link)):
                        print(f"note: left your existing {link} in place")
                        continue
                _symlink_atomic(target, link)
        return

    if kind == "claude-cli":
        target = home / ".local" / "share" / "claude" / "versions" / version
        _place_binary_atomic(download_path, target)
        _symlink_atomic(target, local_bin / "claude")
        return

    if kind == "codex-cli":
        stage_dir = tmpdir / "extract"
        _safe_extract_tar(download_path, stage_dir)
        extracted_root = _find_extracted_root(stage_dir, Path("bin") / "codex")
        triple = "aarch64-unknown-linux-musl" if "arm64" in plat else "x86_64-unknown-linux-musl"
        install_dir = home / ".codex" / "packages" / "standalone" / "releases" / f"{version}-{triple}"
        _swap_in_dir(extracted_root, install_dir)
        codex_bin = install_dir / "bin" / "codex"
        if codex_bin.is_file() and not codex_bin.is_symlink():
            os.chmod(str(codex_bin), 0o755)
        _symlink_atomic(codex_bin, local_bin / "codex")
        return

    if kind == "agy-cli":
        stage_dir = tmpdir / "extract"
        _safe_extract_tar(download_path, stage_dir)
        found = _find_file_named(stage_dir, "antigravity")
        if found is None:
            raise RefusedError("antigravity binary not found in archive")
        _place_binary_atomic(found, local_bin / "agy")
        return

    raise RefusedError(f"unknown tool kind: {kind}")


def _resolve_platform_pin(
    tool_cfg: Dict[str, object],
    plat: str,
) -> Optional[Dict[str, str]]:
    platforms = tool_cfg.get("platforms")
    if not isinstance(platforms, dict):
        return None
    if plat in platforms:
        return platforms[plat]
    if plat.endswith("-musl") and tool_cfg.get("kind") == "codex-cli":
        base_plat = plat[:-5]
        if base_plat in platforms:
            return platforms[base_plat]
    return None


def _parse_agents(raw: str) -> List[str]:
    selected: List[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name not in AGENT_TO_TOOL:
            raise InstallFailedError(f"unknown agent: {name}")
        tool = AGENT_TO_TOOL[name]
        if tool not in selected:
            selected.append(tool)
    return selected


def is_app_present(app_cfg: Dict[str, object], home: Path) -> bool:
    detect = app_cfg.get("detect")
    if not isinstance(detect, dict):
        return False
    env_path = os.environ.get("PATH", "")
    for cmd in detect.get("commands", []):
        if shutil.which(str(cmd), path=env_path) or _is_executable_file(home / ".local" / "bin" / str(cmd)):
            return True
    xdg = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs = [home / ".local" / "share" / "applications"] + [Path(d) / "applications" for d in xdg.split(":") if d]
    for name in detect.get("desktop", []):
        if any((d / str(name)).is_file() for d in dirs):
            return True
    for pkg in detect.get("dpkg", []):
        try:
            proc = subprocess.run(["dpkg-query", "-W", "-f=${Status}", str(pkg)], capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0 and "install ok installed" in proc.stdout:
            return True
    return False


def _install_deb(deb: Path) -> None:
    if not shutil.which("apt-get"):
        raise RefusedError("apt-get not found; this app installs on Debian/Ubuntu only")
    prefix: List[str] = []
    if os.geteuid() != 0:
        if not shutil.which("sudo"):
            raise InstallFailedError("sudo is not available; install the app yourself")
        subprocess.run(["sudo", "-v"], check=True)
        prefix = ["sudo"]
    deb_in_place = deb.parent / "app.deb"  # apt needs a path with a slash and a .deb name
    os.replace(str(deb), str(deb_in_place))
    proc = subprocess.run(prefix + ["apt-get", "install", "-y", str(deb_in_place)], stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise InstallFailedError(f"apt-get exited {proc.returncode}")


def _handle_app(app_cfg: Dict[str, object], plat: str, os_name: str, home: Path, dry_run: bool, test_mode: bool) -> int:
    name = str(app_cfg.get("name", "app"))
    if is_app_present(app_cfg, home):
        print(f"ok, already installed: {name}")
        return 0
    pin_entry = _resolve_platform_pin(app_cfg, plat)
    skip_map = app_cfg.get("skip")
    if pin_entry is None:
        reason = skip_map.get(os_name) if isinstance(skip_map, dict) else None
        print(f"skipped: {name}: {reason or 'no build for ' + plat}")
        return 0
    if app_cfg.get("kind") == "deb" and not shutil.which("apt-get"):
        print(f"skipped: {name}: installs on Debian/Ubuntu (apt) only; see the vendor's install page")
        return 0
    version = str(app_cfg.get("version", ""))
    if dry_run:
        print(f"would install: {name} {version}")
        return 0
    note = app_cfg.get("note")
    if note:
        print(f"note: {name}: {note}")
    try:
        with tempfile.TemporaryDirectory(prefix="dev-skills-tools-") as tmpdir_str:
            tmpdir = Path(tmpdir_str)
            download_path = tmpdir / "download"
            _download_and_verify(str(pin_entry["url"]), pin_entry, download_path, test_mode)
            if app_cfg.get("kind") == "deb":
                _install_deb(download_path)
            else:
                stage = tmpdir / "extract"
                _safe_extract_tar(download_path, stage)
                entries = [p for p in stage.iterdir() if p.is_dir()]
                root = entries[0] if len(entries) == 1 else stage
                exe = root / "antigravity"
                if not exe.is_file():
                    raise RefusedError("antigravity executable not found in archive")
                _swap_in_dir(root, home / ".local" / "share" / "dev-skills-tools" / "antigravity-app" / f"v{version}")
                _symlink_atomic(home / ".local" / "share" / "dev-skills-tools" / "antigravity-app" / f"v{version}" / "antigravity", home / ".local" / "bin" / "antigravity-app")
    except RefusedError as exc:
        print(f"refused: {name}: {exc}", file=sys.stderr)
        return 1
    except (InstallFailedError, subprocess.CalledProcessError) as exc:
        print(f"failed: {name}: {exc}", file=sys.stderr)
        return 1
    print(f"installed: {name} {version}")
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    home = _get_home()
    test_mode = _is_test_mode()
    pins_path = _get_pins_path()

    try:
        pins = json.loads(pins_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"failed: pins: {exc}", file=sys.stderr)
        return 1

    try:
        selected_agents = _parse_agents(args.agents)
    except InstallFailedError as exc:
        print(f"failed: agents: {exc}", file=sys.stderr)
        return 1

    tools_to_process = ["node"] + selected_agents
    plat, os_name = detect_platform()

    if os_name != "linux":
        for tool in tools_to_process:
            print(f"skipped: {tool}: no pinned build for {os_name} (install it yourself)")
        return 0

    for tool in tools_to_process:
        if is_tool_present(tool, home):
            print(f"ok, already installed: {tool}")
            continue
        env_var = TOOL_BIN_ENV.get(tool)
        if env_var and os.environ.get(env_var, "").strip() not in ("", tool):
            print(f"skipped: {tool}: {env_var} names a command that is not installed; unset it or install it yourself")
            continue

        tool_cfg = pins.get(tool)
        if not isinstance(tool_cfg, dict):
            print(f"skipped: {tool}: no pinned build for {os_name} (install it yourself)")
            continue

        pin_entry = _resolve_platform_pin(tool_cfg, plat)
        if pin_entry is None:
            print(f"skipped: {tool}: no pinned build for {plat} (install it yourself)")
            continue

        version = str(tool_cfg.get("version", ""))
        kind = str(tool_cfg.get("kind", ""))

        if args.dry_run:
            print(f"would install: {tool} {version}")
            continue

        try:
            with tempfile.TemporaryDirectory(prefix="dev-skills-tools-") as tmpdir_str:
                tmpdir = Path(tmpdir_str)
                download_path = tmpdir / "download"
                _download_and_verify(
                    url=str(pin_entry["url"]),
                    pin_entry=pin_entry,
                    dest_file=download_path,
                    test_mode=test_mode,
                )
                _place_tool(
                    kind=kind,
                    version=version,
                    plat=plat,
                    download_path=download_path,
                    tmpdir=tmpdir,
                    home=home,
                )
        except RefusedError as exc:
            print(f"refused: {tool}: {exc}", file=sys.stderr)
            return 1
        except InstallFailedError as exc:
            print(f"failed: {tool}: {exc}", file=sys.stderr)
            return 1

        print(f"installed: {tool} {version}")

    apps = pins.get("apps")
    if isinstance(apps, dict):
        for agent_tool in selected_agents:
            app_cfg = apps.get(agent_tool)
            if isinstance(app_cfg, dict):
                rc = _handle_app(app_cfg, plat, os_name, home, args.dry_run, test_mode)
                if rc:
                    return rc

    for agent_tool in selected_agents:
        login_line = LOGIN_MESSAGES.get(agent_tool)
        if login_line:
            print(login_line)

    local_bin = os.path.normpath(str(home / ".local" / "bin"))
    path_entries = [
        os.path.normpath(p)
        for p in os.environ.get("PATH", "").split(os.pathsep)
        if p
    ]
    if local_bin not in path_entries:
        print('PATH note: add to your shell profile: export PATH="$HOME/.local/bin:$PATH"')

    return 0


NPM_REGISTRY = "https://registry.npmjs.org"


_NAME_PART = r"[a-z0-9][a-z0-9._-]*"


def _split_spec(spec: str) -> Tuple[str, int]:
    """'@scope/name@^N' -> ('@scope/name', N). shortcut: scoped names and caret-major ranges only, widen if a pin ever needs more."""
    m = re.fullmatch(rf"(@{_NAME_PART}/{_NAME_PART})@\^(0|[1-9][0-9]*)", spec, re.ASCII)
    if not m or any(part in (".", "..") for part in m.group(1)[1:].split("/")):
        raise RefusedError(f"unsupported npm spec: {spec}")
    return m.group(1), int(m.group(2))


def _same_origin(a: str, b: str) -> bool:
    pa, pb = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
    return (pa.scheme, pa.netloc) == (pb.scheme, pb.netloc)


def _resolve_npm(spec: str, test_mode: bool, registry: str = NPM_REGISTRY) -> Tuple[str, str, str]:
    """Latest stable version in the range from the registry: (version, tarball url, sha512 integrity)."""
    name, major = _split_spec(spec)
    registry = registry.rstrip("/")
    url = f"{registry}/{name.replace('/', '%2f')}"
    try:
        _validate_url(url, test_mode)
    except ValueError as exc:
        raise RefusedError(f"bad registry url: {exc}") from exc
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "dev-skills-tools-installer/1.0"})
        with _open(req, follow_redirects=False) as resp:
            doc = json.loads(resp.read(32 * 1024 * 1024))
        versions = doc["versions"]
        found = [v for v in versions if re.fullmatch(rf"{major}\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", v, re.ASCII)]  # stable only
        if not found:
            raise InstallFailedError(f"no stable {spec} on the registry")
        version = max(found, key=lambda v: tuple(int(x) for x in v.split(".")))
        dist = versions[version]["dist"]
        tarball, integrity = dist["tarball"], dist["integrity"]
        if not isinstance(tarball, str) or not isinstance(integrity, str):
            raise TypeError("dist fields are not strings")
    except (RefusedError, InstallFailedError):
        raise
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InstallFailedError(f"registry lookup failed: {exc}") from exc
    try:
        if not _same_origin(tarball, registry) or not tarball.startswith(registry + "/"):
            raise RefusedError("tarball is not served by the registry")
        _validate_url(tarball, test_mode)
    except ValueError as exc:
        raise RefusedError(f"bad tarball url: {exc}") from exc
    _extract_checksum({"integrity": integrity})  # refuses anything but sha512-<base64>
    return version, tarball, integrity


def cmd_install_delegator(args: argparse.Namespace) -> int:
    try:
        return _install_delegator(args)
    except OSError as exc:  # unwritable or wrong-kind dest or bin dir, npm not executable, chmod or link failure
        print(f"failed: ai-delegator: {exc}", file=sys.stderr)
        return 1


def _install_delegator(args: argparse.Namespace) -> int:
    """Install the latest ai-delegator in the pinned range (registry integrity checked, scripts never run)."""
    home = _get_home()
    try:
        doc = json.loads(_get_pins_path().read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("top level is not an object")
        cfg = doc.get("ai-delegator")
    except (OSError, ValueError) as exc:
        print(f"failed: pins: {exc}", file=sys.stderr)
        return 1
    if not isinstance(cfg, dict) or cfg.get("kind") != "npm-package":
        print("skipped: ai-delegator: no pin (pass --delegator-path to use a checkout)")
        return 0
    test_mode = _is_test_mode()
    spec = str(cfg.get("spec", ""))
    registry = str(cfg.get("registry", NPM_REGISTRY)) if test_mode else NPM_REGISTRY
    try:
        name, _ = _split_spec(spec)
        if args.dry_run:
            print(f"would install: ai-delegator, latest {spec.rpartition('@')[2]} from npm (registry sha512 checked, no install scripts)")
            return 0
        version, tarball, integrity = _resolve_npm(spec, test_mode, registry)
    except RefusedError as exc:
        print(f"refused: ai-delegator: {exc}", file=sys.stderr)
        return 1
    except InstallFailedError as exc:
        print(f"failed: ai-delegator: {exc}", file=sys.stderr)
        return 1
    dest_root = Path(args.dest).resolve()  # absolute, so the PATH link never dangles from another cwd
    install_dir = dest_root / f"ai-delegator-{version}"
    pkg = install_dir / "node_modules" / name
    try:
        doc = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
        have = doc.get("version") if isinstance(doc, dict) else None
    except (OSError, ValueError):
        have = None
    entry = pkg / "dist" / "cli" / "index.js"
    if os.path.lexists(install_dir) and not _is_within(dest_root, Path(os.path.realpath(pkg))):
        print("refused: ai-delegator: the install dir resolves outside the tools dir", file=sys.stderr)
        return 1
    if have == version and _entry_ok(entry, dest_root):
        print(f"ok, already installed: ai-delegator {version}")
    else:
        local_bin = str(home / ".local" / "bin")
        path = local_bin + os.pathsep + os.environ.get("PATH", "")
        npm = shutil.which("npm", path=path)
        if not npm:
            print("failed: ai-delegator: npm not found (run with --install-tools, or install node)", file=sys.stderr)
            return 1
        try:
            with tempfile.TemporaryDirectory(prefix="dev-skills-delegator-") as tmp_str:
                tmp = Path(tmp_str)
                tgz = tmp / f"ai-delegator-{version}.tgz"
                _download_and_verify(tarball, {"integrity": integrity}, tgz, test_mode, follow_redirects=False)
                stage = tmp / "stage"
                stage.mkdir()
                (stage / "package.json").write_text('{"private": true}\n', encoding="utf-8")
                done = subprocess.run(
                    [npm, "install", "--ignore-scripts", "--no-audit", "--no-fund", "--omit=dev", "--no-package-lock", "--prefix", str(stage), str(tgz)],
                    env={**os.environ, "PATH": path}, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, check=False,
                )
                staged = stage / "node_modules" / name
                if done.returncode != 0:
                    tail = (done.stderr or done.stdout).strip().splitlines()
                    raise InstallFailedError("npm install failed" + (": " + tail[-1] if tail else ""))
                if not _entry_ok(staged / "dist" / "cli" / "index.js", stage) or not _is_within(Path(os.path.realpath(stage)), Path(os.path.realpath(staged))):
                    raise InstallFailedError("entry point is not a plain file inside the package")
                _swap_in_dir(stage, install_dir)
        except RefusedError as exc:
            print(f"refused: ai-delegator: {exc}", file=sys.stderr)
            return 1
        except InstallFailedError as exc:
            print(f"failed: ai-delegator: {exc}", file=sys.stderr)
            return 1
        print(f"installed: ai-delegator {version}")
    if not _entry_ok(entry, dest_root):
        print("failed: ai-delegator: entry point is not a plain file inside the tools dir", file=sys.stderr)
        return 1
    link = home / ".local" / "bin" / "ai-delegator"
    managed = link.is_symlink() and _is_within(dest_root, Path(os.path.realpath(link)))  # ours only if it points into the tools dir
    if (link.is_symlink() and not managed) or (link.exists() and not link.is_symlink()):
        print(f"note: left your existing {link} in place")
    else:
        os.chmod(str(entry), 0o755)
        _symlink_atomic(entry, link)
    print(f"path: {pkg}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Install pinned dev-skills tools.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    install_parser = subparsers.add_parser("install", help="Install missing tools")
    install_parser.add_argument(
        "--agents",
        default="claude,codex,gemini",
        help="Comma-separated agent names (claude,codex,gemini)",
    )
    install_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be installed without downloading or writing files",
    )
    install_parser.set_defaults(func=cmd_install)

    deleg = subparsers.add_parser("install-delegator", help="Install the latest ai-delegator in the pinned range")
    deleg.add_argument("--dest", required=True, help="directory that will hold ai-delegator-<version>/")
    deleg.add_argument("--dry-run", action="store_true")
    deleg.set_defaults(func=cmd_install_delegator)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
