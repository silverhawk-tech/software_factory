"""Test helper: give this test process one private temp root and delete it when the process ends.

Import it first in a self-check (`import testtmp`). It makes `<system temp>/aidlc-test-<pid>-XXXX`, points
`tempfile.tempdir` and `TMPDIR` at it, so every bare `tempfile.mkdtemp()` in the test and in the hooks it
runs as children lands inside, and removes the whole root on a normal exit, an uncaught error, Ctrl-C,
SIGTERM or SIGHUP. A run killed with SIGKILL cannot clean up, so each import also removes the roots of
test processes that are gone (dead pid and untouched for STALE seconds).

The root sits directly under the system temp dir, so `dsconfig._test_override` (config must be under the
temp dir) still accepts the test configs."""
import atexit, os, shutil, signal, stat, sys, tempfile, time

PREFIX = "aidlc-test-"
STALE = 3600  # a dead test's root is removed once it has not changed for an hour


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OverflowError, ValueError):  # not a real pid
        return False
    return True


def sweep(base, now=None):
    """Remove `aidlc-test-<pid>-*` roots in base whose pid is gone and that are older than STALE. Returns the names removed."""
    now = time.time() if now is None else now; gone = []
    try:
        names = os.listdir(base)
    except OSError:
        return gone
    for n in names:
        if not n.startswith(PREFIX):
            continue
        try:
            pid = int(n[len(PREFIX):].split("-", 1)[0])
        except ValueError:
            continue
        p = os.path.join(base, n)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if pid <= 0 or pid == os.getpid() or now - st.st_mtime < STALE or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or _alive(pid):  # a real folder of ours, not a link; the pid check last so a huge number in a name cannot reach os.kill
            continue
        shutil.rmtree(p, ignore_errors=True); gone.append(n)
    return gone


BASE = os.path.realpath(tempfile.gettempdir())
sweep(BASE)
ROOT = tempfile.mkdtemp(prefix="%s%d-" % (PREFIX, os.getpid()), dir=BASE)
_OWNER = os.getpid()
tempfile.tempdir = ROOT
os.environ["TMPDIR"] = ROOT


def cleanup():
    # a forked child (multiprocessing, os.fork) must not remove the parent's root
    if os.getpid() == _OWNER:
        shutil.rmtree(ROOT, ignore_errors=True)


atexit.register(cleanup)


def _on_signal(signum, frame):
    cleanup()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


for _s in (signal.SIGTERM, signal.SIGHUP):
    try:
        if signal.getsignal(_s) in (signal.SIG_DFL, None):
            signal.signal(_s, _on_signal)
    except (ValueError, OSError):  # not the main thread, or not on this platform
        pass
# SIGINT raises KeyboardInterrupt, which still runs atexit; nothing more needed.
