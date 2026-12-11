"""Private native storage for a workspace whose data volume may ignore chmod."""

import hashlib
import os
from pathlib import Path
import sqlite3
import stat
from contextlib import contextmanager
import fcntl


@contextmanager
def workspace_lock(data, *, exclusive=False):
    """Keep transfers exclusive while web/worker processes share the workspace."""
    root = native_root(data)
    root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_private(root.parent, directory=True)
    descriptor = os.open(root.parent / ("." + root.name + ".lock"),
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        require_private(root.parent / ("." + root.name + ".lock"))
        try:
            fcntl.flock(descriptor, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Workspace is in use. Stop its web/worker and transfer processes first.") from error
        yield
    finally:
        os.close(descriptor)


def native_root(data, state_home=None):
    state = Path(state_home if state_home is not None else os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    workspace = hashlib.sha256(str(Path(data).resolve()).encode()).hexdigest()[:16]
    return state / "burgwaldhydro" / workspace


def private_path(data, name):
    native = native_root(data) / name
    return native if native.exists() else Path(data) / "private" / name


def require_private(path, directory=False):
    path = Path(path)
    path.chmod(0o700 if directory else 0o600)
    info = path.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("Private storage must enforce owner-only access; choose a native user state directory.")


def prepare_inventory(data):
    """Run while the inventory webserver is stopped; preserve a private backup."""
    from .registry import Registry, database_path
    data = Path(data).resolve()
    root = native_root(data)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_private(root, directory=True)
    destination = database_path(root / "stations.sqlite3")
    legacy = data / "private/stations.sqlite3"
    if destination.exists() and legacy.is_file() and not legacy.is_symlink() and legacy.resolve() != destination:
        raise ValueError("Both native and legacy inventory files exist. Review them before replacing either copy.")
    if not destination.exists():
        if legacy.is_file():
            before = legacy.stat()
            for path in (root / "stations.before-access.sqlite3", destination):
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(descriptor)
                source = sqlite3.connect(legacy.resolve().as_uri() + "?mode=ro", uri=True)
                target = sqlite3.connect(path)
                try:
                    source.backup(target)
                    if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("The private inventory copy failed its integrity check.")
                finally:
                    source.close(); target.close()
                require_private(path)
            after = legacy.stat()
            if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                raise ValueError("Inventory changed during transfer; keep the server stopped and review both copies.")
        else:
            Registry.initialise(destination)
    require_private(destination)
    Registry.migrate(destination)
    # Keep old CLI paths usable, but the webserver resolves the native path itself.
    if legacy.exists() and legacy.resolve() != destination.resolve():
        temporary = legacy.with_name("stations.native-link")
        try:
            temporary.symlink_to(destination)
            temporary.replace(legacy)
        except OSError:
            temporary.unlink(missing_ok=True)
            # The native copy and owner-only pre-migration backup are already
            # verified. Do not retain a world-readable copy on an unsuitable disk.
            legacy.unlink()
            (legacy.parent / "stations-location.txt").write_text(str(destination) + "\n", encoding="utf-8")
    return root
