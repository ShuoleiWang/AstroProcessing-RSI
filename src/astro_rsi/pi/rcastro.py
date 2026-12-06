"""Keep the RC-Astro settings file byte-identical across a PixInsight session.

The file holds licence material: it is handled as opaque bytes (copy, compare,
rename, a digest kept in memory to tell whether it changed) and never written to a log, a
result or the console.

The copy taken before a session lives at a fixed private path (``rcastro-inflight/``
in the state directory: ``ASTRO_RSI_STATE_DIR``, default
``~/.local/share/astro-rsi``; folder 0700, file 0600) beside a marker holding the
owning process id and its start time. If this process is killed during a session, the
next guard finds the copy, sees that its owner is gone (or that the process id now
belongs to a process started later), and restores it before taking its own copy; when
it cannot tell, it refuses to start and says what the user can do. A folder without a
copy (a session that failed while setting up) holds nothing to restore and is removed
unless its owner is running. Putting the settings back runs with SIGINT, SIGTERM and
SIGHUP held until it is done. A file that changed while the caller saw a PixInsight it did not
launch is left as found (the change may be that instance's) and the copy removed. A copy
that is a symlink, not owned by this user, or not private is refused without touching
anything. One guard per process: a nested guard is refused.
"""

from __future__ import annotations

import filecmp
import hashlib
import os
import shutil
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .process import deliver, exists, signals_deferred, start_time, state

STATE_ENV = "ASTRO_RSI_STATE_DIR"
DEFAULT_STATE_DIR = Path("~/.local/share/astro-rsi")
INFLIGHT = "rcastro-inflight"
BACKUP = "settings.bak"
OWNER = "owner"


class RcAstroRestoreError(RuntimeError):
    """The settings file changed and could not be put back; the copy is kept."""


class RcAstroBusy(RuntimeError):
    """Another running process (or a guard further up this one) holds the in-flight copy;
    no session may start."""


class RcAstroUnsafe(RuntimeError):
    """The in-flight path is not this user's private folder and file; nothing was touched."""


_ACTIVE = False  # a guard is open in this process


def settings_signature(settings: Path) -> object:
    """What tells whether ``settings`` changed: size, modification and change times, inode and a
    digest of its bytes (kept in memory, never shown); None when absent, and an object equal to
    nothing else when it cannot be read."""
    try:
        st = settings.stat()
        digest = hashlib.sha256()
        with open(settings, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                digest.update(chunk)
    except FileNotFoundError:
        return None
    except OSError:
        return object()
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, digest.digest())


def shown(path: Path) -> str:
    """``path`` for a message: the home folder written as ~."""
    home = Path.home()
    try:
        return "~/" + str(Path(path).relative_to(home))
    except ValueError:
        return str(path)


def state_dir() -> Path:
    """This tool's private state folder: ``ASTRO_RSI_STATE_DIR`` or the default."""
    env = os.environ.get(STATE_ENV)
    return Path(env).expanduser() if env else DEFAULT_STATE_DIR.expanduser()


def _owner(keep: Path) -> tuple[int | None, float | None]:
    """(pid, start time in epoch seconds) from the marker; None for what it does not hold."""
    try:
        parts = (keep / OWNER).read_text(encoding="ascii").split()
    except (OSError, UnicodeDecodeError):
        return None, None
    pid = int(parts[0]) if parts and parts[0].isdigit() else None
    try:
        start = float(parts[1]) if len(parts) > 1 else None
    except ValueError:
        start = None
    return pid, start


def _check_private(keep: Path) -> None:
    """Refuse (RcAstroUnsafe) an in-flight path that is a symlink, not this user's, or not
    private, and entries in it that are not this user's regular files."""
    try:
        st = keep.lstat()
    except FileNotFoundError:
        return
    where = shown(keep)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise RcAstroUnsafe(f"RC-Astro in-flight path {where} is not a plain folder; not starting")
    if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise RcAstroUnsafe(
            f"RC-Astro in-flight folder {where} is not this user's with mode 0700; not starting"
        )
    for entry in keep.iterdir():
        est = entry.lstat()
        if not stat.S_ISREG(est.st_mode) or est.st_uid != os.getuid():
            raise RcAstroUnsafe(
                f"RC-Astro in-flight entry {shown(entry)} is not this user's regular file; "
                "not starting"
            )


def _recover(settings: Path, keep: Path) -> str:
    """Restore a copy an interrupted session left behind; '' when there was none."""
    if not os.path.lexists(keep):
        return ""
    _check_private(keep)
    owner, start = _owner(keep)
    alive = "alive" if owner == os.getpid() else state(owner, start)
    who = (
        f"process {owner}"
        if owner is not None
        else "a process its marker does not name (unreadable)"
    )
    backup = keep / BACKUP
    if not backup.is_file():  # its session failed while setting up: no copy, nothing to put back
        if alive == "alive" and owner != os.getpid():
            raise RcAstroBusy(
                f"process {owner} is setting up its RC-Astro settings copy in {shown(keep)}; "
                "not starting"
            )
        shutil.rmtree(keep)
        return f"removed an RC-Astro in-flight folder without a settings copy, left by {who}"
    if owner != os.getpid():
        if alive == "alive":
            raise RcAstroBusy(
                f"RC-Astro settings copy of running process {owner} in {shown(keep)}; not starting"
            )
        if alive == "unknown":
            raise RcAstroBusy(
                f"cannot tell whether {who} that holds the RC-Astro settings copy in "
                f"{shown(keep)} is still running; not starting. If no astro-rsi session is "
                "running, check the RC-Astro settings in PixInsight, then remove that folder"
            )
    _restore(settings, backup)
    reused = owner is not None and exists(owner) and owner != os.getpid()
    shutil.rmtree(keep)
    return (
        f"restored the RC-Astro settings left by an interrupted session "
        f"(process {owner if owner is not None else 'unknown'}"
        f"{'; its id now belongs to another process' if reused else ''})"
    )


@contextmanager
def rcastro_guard(settings: Path, leave_changed: Callable[[], bool] | None = None) -> Iterator[str]:
    """Copy ``settings`` aside before the block and restore it afterwards if it changed.

    ``leave_changed`` is asked only when the file changed: True leaves it as found and removes
    the copy (another PixInsight may have made the change); an exception raised in the block
    then carries a note saying so.

    Yields a note ('' normally) saying that a copy left by an interrupted session was
    restored first. Raises RcAstroBusy, before anything is copied, when a process that
    is still running holds the in-flight copy or a guard is already open in this process,
    and RcAstroUnsafe when the in-flight path is not private. An exception or interrupt
    raised in the block propagates after the restore, with a failed restore as a note. A file
    that does not exist before the block is left alone. The copy is removed after a verified
    restore; on failure it is left in place and only its path is reported.
    """
    global _ACTIVE
    if _ACTIVE:
        raise RcAstroBusy(
            "an RC-Astro settings guard is already open in this process; not starting"
        )
    _ACTIVE = True
    try:
        keep = state_dir() / INFLIGHT
        note = _recover(settings, keep)
        if not settings.is_file():
            yield note
            return
        copy = _take_copy(settings, keep)
        try:
            yield note
        except BaseException as exc:
            # put the settings back, but let what interrupted the block (Ctrl-C included)
            # propagate; a failed restore travels with it as a note
            try:
                if _cleanup_held(settings, keep, copy, leave_changed):
                    exc.add_note(
                        "the RC-Astro settings changed while another PixInsight ran and were left "
                        "as found"
                    )
            except RcAstroRestoreError as failed:
                exc.add_note(str(failed))
            raise
        _cleanup_held(settings, keep, copy, leave_changed)
    finally:
        _ACTIVE = False


def _take_copy(settings: Path, keep: Path) -> Path:
    """Create the private in-flight folder ``keep`` with the owner marker (this process's id
    and start time) and a copy of ``settings``; returns the copy. A failure leaves no folder
    behind to block the next session."""
    me = start_time(os.getpid())
    if me is None:
        raise RcAstroBusy(
            "cannot read this process's start time from ps, so a later session could not tell "
            "whether it still holds the RC-Astro settings copy; not starting"
        )
    keep.parent.mkdir(parents=True, exist_ok=True)
    keep.mkdir(mode=0o700)
    copy = keep / BACKUP
    try:
        os.chmod(keep, 0o700)
        marker = keep / (OWNER + ".part")
        marker.write_text(f"{os.getpid()} {me:.0f}\n", encoding="ascii")
        os.replace(marker, keep / OWNER)
        staged = keep / (BACKUP + ".part")
        shutil.copy2(settings, staged)
        os.chmod(staged, 0o600)
        os.replace(staged, copy)
    except BaseException:
        shutil.rmtree(keep, ignore_errors=True)
        raise
    return copy


def _cleanup_held(
    settings: Path, keep: Path, copy: Path, leave_changed: Callable[[], bool] | None
) -> bool:
    """`_cleanup` with SIGINT, SIGTERM and SIGHUP held until it is done, then delivered; a failed
    restore travels with such a signal as a note. True when the changed file was left as found."""
    noted: list[int] = []
    try:
        with signals_deferred() as noted:
            left = _cleanup(settings, keep, copy, leave_changed)
    except RcAstroRestoreError as failed:
        try:
            deliver(noted)
        except BaseException as signalled:
            signalled.add_note(str(failed))
            raise
        raise
    deliver(noted)
    return left


def _changed(settings: Path, copy: Path) -> bool:
    """Whether ``settings`` differs from ``copy`` in its bytes, or cannot be compared."""
    filecmp.clear_cache()  # the cache keys on stat signatures, not bytes
    try:
        return not (settings.is_file() and filecmp.cmp(settings, copy, shallow=False))
    except OSError:
        return True


def _cleanup(
    settings: Path, keep: Path, copy: Path, leave_changed: Callable[[], bool] | None
) -> bool:
    """Put the settings back (or leave a changed file as found when ``leave_changed`` says
    so) and remove the in-flight folder; True when the file was left as found."""
    left = leave_changed is not None and _changed(settings, copy) and leave_changed()
    if not left:
        _restore(settings, copy)
    try:
        # first the copy, so a folder left behind holds nothing a later session would restore
        if left:
            copy.unlink()
        shutil.rmtree(keep)
    except OSError as exc:
        done = "left as found" if left else "restored"
        raise RcAstroRestoreError(
            f"RC-Astro settings {done}, but the in-flight folder could not be removed "
            f"({exc.__class__.__name__}); the next session refuses or recovers it: {shown(keep)}"
        ) from None
    return left


def _restore(settings: Path, copy: Path) -> None:
    """Make ``settings`` byte-identical to ``copy`` through a staged file, and check it."""
    filecmp.clear_cache()  # the cache keys on stat signatures, not bytes
    try:
        if settings.is_file() and filecmp.cmp(settings, copy, shallow=False):
            return
        staged = settings.with_name(settings.name + ".astro-rsi-restore")
        try:
            shutil.copy2(copy, staged)
            os.replace(staged, settings)
        except BaseException:
            try:
                staged.unlink()  # our own staged file, never another
            except OSError:
                pass
            raise
        if not filecmp.cmp(settings, copy, shallow=False):
            raise OSError("restored file differs from the saved copy")
    except OSError as exc:
        raise RcAstroRestoreError(
            f"RC-Astro settings not restored ({exc.__class__.__name__}); "
            f"the saved copy is kept at {shown(copy)}"
        ) from None
