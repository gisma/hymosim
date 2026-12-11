"""Export/import an integrity-protected OpenPGP container, never a public dump."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import getpass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import tempfile

from station_management import accounts, registry
from station_management.storage import native_root, private_path, require_private, workspace_lock

FORMAT = "burgwaldhydro-workspace"
VERSION = 1
MAX_BYTES = 100 * 1024**3
SECRET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


def regular(path):
    info = Path(path).lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Only regular files are accepted; symlinks are not transferred.")
    return info


def private_file(path):
    info = regular(path)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("Secret and passphrase input files must be owned by you and have mode 0600 or 0400.")


def passphrase(path=None, *, confirm=False):
    if path:
        private_file(path)
        if Path(path).stat().st_size > 4096:
            raise ValueError("Passphrase file is too large.")
        value = Path(path).read_text(encoding="utf-8").removesuffix("\n")
    else:
        value = getpass.getpass("Container passphrase (at least 16 characters): ")
        if confirm and value != getpass.getpass("Repeat passphrase: "):
            raise ValueError("Passphrases do not match.")
    if not 16 <= len(value) <= 1024 or any(c in value for c in "\r\n\0"):
        raise ValueError("Use a single-line passphrase of 16 to 1024 characters.")
    return value


def stopped(data):
    """Also recognise old application versions which predate workspace locks."""
    data = Path(data).resolve()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or entry.name == str(os.getpid()):
            continue
        try:
            args = (entry / "cmdline").read_bytes().decode().split("\0")
            if not any(module in args for module in ("webserver.server", "analysis.run_control.worker")):
                continue
            selected = None
            for index, value in enumerate(args):
                if value == "--data":
                    selected = args[index + 1]
                elif value.startswith("--data="):
                    selected = value.split("=", 1)[1]
            if selected is None:
                selected = (entry / "environ").read_bytes().split(b"\0")
                selected = next((v.split(b"=", 1)[1].decode() for v in selected if v.startswith(b"BURGWALDHYDRO_DATA=")), None)
            if selected is None:
                raise ValueError("An application process has no explicit data path. Stop it before transferring.")
            path = Path(selected)
            if not path.is_absolute():
                path = (entry / "cwd").resolve() / path
            if path.resolve() == data:
                raise ValueError("Stop this workspace's webserver and worker before transferring.")
        except (FileNotFoundError, ProcessLookupError, PermissionError, UnicodeError, IndexError):
            continue


@contextmanager
def scratch(parent):
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_private(parent, directory=True)
    with tempfile.TemporaryDirectory(prefix=".transfer-", dir=parent) as temporary:
        root = Path(temporary)
        require_private(root, directory=True)
        yield root


def copy_database(source, destination, *, account=False):
    regular(source)
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with closing(sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(destination)) as target:
            original.backup(target)
            if account:
                target.execute("PRAGMA secure_delete=ON")
                target.execute("DELETE FROM sessions")
                target.execute("DELETE FROM login_failures")
                target.commit()
                target.execute("VACUUM")
    validate_database(destination, account=account)


def validate_database(path, *, account=False):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        expected = 1113016385 if account else registry.APPLICATION_ID
        version = accounts.SCHEMA_VERSION if account else registry.SCHEMA_VERSION
        if (connection.execute("PRAGMA application_id").fetchone()[0] != expected
                or connection.execute("PRAGMA user_version").fetchone()[0] != version
                or connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or connection.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError("Container database identity, schema or integrity check failed.")
        # A transfer is data, never a vehicle for executable SQLite schema.
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
            raise ValueError("Executable database schema is not accepted.")
        if account:
            if connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] or connection.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0]:
                raise ValueError("Portable accounts must not contain sessions or login throttles.")
            with accounts.Accounts(path) as store:
                store.list_users()
        else:
            with registry.Registry(path) as store:
                store.connection.execute("SELECT COUNT(*) FROM stations").fetchone()


@contextmanager
def gpg_process(work, phrase, *, encrypt):
    if not shutil.which("gpg"):
        raise ValueError("GnuPG 2.2 or newer is required (Debian/Ubuntu package: gnupg).")
    home = work / "gnupg"
    home.mkdir(mode=0o700)
    read_fd, write_fd = os.pipe()
    command = ["gpg", "--no-options", "--homedir", str(home), "--batch", "--no-tty",
               "--pinentry-mode", "loopback", "--no-symkey-cache", "--passphrase-fd", str(read_fd),
               "--status-fd", "2"]
    command += (["--symmetric", "--cipher-algo", "AES256", "--s2k-mode", "3",
                 "--s2k-digest-algo", "SHA512", "--s2k-count", "65011712",
                 "--compress-algo", "none", "--force-mdc", "--output", "-"] if encrypt
                else ["--decrypt", "--output", "-"])
    with tempfile.TemporaryFile(dir=work) as errors:
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=errors, pass_fds=(read_fd,))
        finally:
            os.close(read_fd)
        try:
            os.write(write_fd, phrase.encode() + b"\n")
        finally:
            os.close(write_fd)
        try:
            yield process
            result = process.wait(timeout=30)
            errors.seek(0)
            status = errors.read()
            if result or (not encrypt and b"[GNUPG:] GOODMDC" not in status):
                raise ValueError("Container encryption/integrity check failed. Check the passphrase and container.")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()
            # Do not leave an agent for the temporary, key-free GnuPG home.
            if shutil.which("gpgconf"):
                subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def allowed(name):
    parts = PurePosixPath(name).parts
    if not parts or PurePosixPath(name).is_absolute() or any(p in ("", ".", "..") for p in name.split("/")) or "\\" in name:
        return False
    if name in ("private/stations.sqlite3", "private/access.sqlite3"):
        return True
    if len(parts) == 3 and parts[:2] == ("private", "secrets"):
        return bool(SECRET_NAME.fullmatch(parts[2]))
    return len(parts) > 1 and parts[0] == "data" and parts[1] != "private" and parts[:3] != ("data", "published", "stations")


def export_container(data, output, phrase, *, include_data=False):
    data, output = Path(data).resolve(), Path(output).absolute()
    if data.is_relative_to(registry.REPOSITORY) or registry.REPOSITORY.is_relative_to(data):
        raise ValueError("Choose a data directory outside the program checkout.")
    if output.is_relative_to(data) or output.is_relative_to(native_root(data)):
        raise ValueError("Write the encrypted container outside the source workspace.")
    if output.exists() or output.is_symlink():
        raise ValueError("Container destination already exists.")
    stopped(data)
    with workspace_lock(data, exclusive=True), scratch(native_root(data).parent) as work:
        stopped(data)
        files = {}
        for name in ("stations.sqlite3", "access.sqlite3"):
            source = private_path(data, name)
            if name == "stations.sqlite3" or source.exists():
                copy_database(source, work / name, account=name == "access.sqlite3")
                files["private/" + name] = work / name
        secrets = native_root(data) / "secrets"
        if secrets.exists():
            if secrets.is_symlink():
                raise ValueError("Secret directories must not be symlinks.")
            for source in sorted(secrets.iterdir()):
                if not SECRET_NAME.fullmatch(source.name):
                    raise ValueError("Unsupported secret filename.")
                private_file(source)
                files["private/secrets/" + source.name] = source
        if include_data:
            for directory, directories, names in os.walk(data, followlinks=False):
                relative = Path(directory).relative_to(data)
                if relative == Path("."):
                    directories[:] = [v for v in directories if v != "private"]
                if relative == Path("published"):
                    directories[:] = [v for v in directories if v != "stations"]
                if any((Path(directory) / v).is_symlink() for v in directories):
                    raise ValueError("Bulk data contain a symlink; resolve it explicitly before exporting.")
                for name in sorted(names):
                    source = Path(directory) / name
                    regular(source)
                    files["data/" + source.relative_to(data).as_posix()] = source
        manifest = {"format": FORMAT, "version": VERSION,
                    "created_utc": datetime.now(timezone.utc).isoformat(),
                    "bulk_data": include_data, "sessions_included": False,
                    "files": {name: {"size": regular(path).st_size, "sha256": digest(path)} for name, path in files.items()}}
        # GPG writes only ciphertext here. A partial container is never promoted.
        descriptor, temporary = tempfile.mkstemp(prefix=".container-", dir=output.parent)
        temporary = Path(temporary)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as target, gpg_process(work, phrase, encrypt=True) as process:
                # Drain ciphertext concurrently while tar streams into GPG.
                import threading
                errors = []
                def drain():
                    try:
                        shutil.copyfileobj(process.stdout, target, 1024 * 1024)
                    except BaseException as error:
                        errors.append(error)
                        process.kill()
                thread = threading.Thread(target=drain)
                thread.start()
                try:
                    with tarfile.open(fileobj=process.stdin, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                        metadata = json.dumps(manifest, sort_keys=True).encode()
                        info = tarfile.TarInfo("manifest.json")
                        info.size, info.mode = len(metadata), 0o600
                        archive.addfile(info, io.BytesIO(metadata))
                        for name, path in files.items():
                            regular(path)
                            info = tarfile.TarInfo(name)
                            info.size, info.mode = manifest["files"][name]["size"], 0o600
                            with path.open("rb") as source:
                                archive.addfile(info, source)
                            if regular(path).st_size != info.size or digest(path) != manifest["files"][name]["sha256"]:
                                raise ValueError("Source changed during export. Keep the workspace stopped.")
                finally:
                    process.stdin.close()
                    thread.join()
                if errors:
                    raise errors[0]
                target.flush()
                os.fsync(target.fileno())
            # link is atomic and refuses an existing file, including symlinks.
            os.link(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
    return len(files)


def import_container(data, source, phrase, *, max_bytes=MAX_BYTES):
    data, source = Path(data).resolve(), Path(source).resolve()
    root = native_root(data)
    if data.is_relative_to(registry.REPOSITORY) or registry.REPOSITORY.is_relative_to(data):
        raise ValueError("Choose a data directory outside the program checkout.")
    stopped(data)
    with workspace_lock(data, exclusive=True), scratch(root.parent) as work:
        stopped(data)
        if root.exists() or (data.exists() and any(data.iterdir())):
            raise ValueError("Import requires a new private store and an empty data directory. Existing data are never overwritten.")
        with (work / "payload.tar").open("xb") as target:
            os.chmod(target.name, 0o600)
            with gpg_process(work, phrase, encrypt=False) as process:
                # The input file is fed by a thread, with no plaintext in argv.
                import threading
                def feed():
                    try:
                        with source.open("rb") as encrypted:
                            shutil.copyfileobj(encrypted, process.stdin, 1024 * 1024)
                    except (BrokenPipeError, OSError):
                        pass
                    finally:
                        process.stdin.close()
                thread = threading.Thread(target=feed)
                thread.start()
                try:
                    size = 0
                    for block in iter(lambda: process.stdout.read(1024 * 1024), b""):
                        size += len(block)
                        if size > max_bytes:
                            process.kill()
                            raise ValueError("Container exceeds the configured plaintext size limit.")
                        target.write(block)
                finally:
                    if process.poll() is None and size > max_bytes:
                        process.kill()
                    thread.join()
        # No content is interpreted until GPG has validated the whole message.
        staged = work / "restore"
        staged.mkdir(mode=0o700)
        with tarfile.open(work / "payload.tar", mode="r:") as archive:
            first = archive.next()
            if first is None or first.name != "manifest.json" or not first.isfile() or first.size > 16 * 1024**2:
                raise ValueError("Missing or oversized container manifest.")
            manifest = json.load(archive.extractfile(first))
            if (manifest.get("format") != FORMAT or manifest.get("version") != VERSION
                    or manifest.get("sessions_included") is not False or not isinstance(manifest.get("files"), dict)):
                raise ValueError("Unsupported container format.")
            expected = manifest["files"]
            if "private/stations.sqlite3" not in expected or not all(allowed(name) for name in expected):
                raise ValueError("Container contains an unsupported file path.")
            seen = set()
            while (member := archive.next()) is not None:
                if member.name not in expected or member.name in seen or not member.isfile() or member.linkname:
                    raise ValueError("Container contains duplicate, linked or unexpected files.")
                record = expected[member.name]
                if not isinstance(record, dict) or member.size != record.get("size"):
                    raise ValueError("Container file size mismatch.")
                path = staged / member.name
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with path.open("xb") as target:
                    os.chmod(path, 0o600)
                    shutil.copyfileobj(archive.extractfile(member), target, 1024 * 1024)
                if digest(path) != record.get("sha256"):
                    raise ValueError("Container file checksum mismatch.")
                seen.add(member.name)
            if seen != set(expected):
                raise ValueError("Container is incomplete.")
        validate_database(staged / "private/stations.sqlite3")
        if (staged / "private/access.sqlite3").exists():
            validate_database(staged / "private/access.sqlite3", account=True)
        # Stage bulk data on its target filesystem before promoting private state.
        data.parent.mkdir(parents=True, exist_ok=True)
        incoming = Path(tempfile.mkdtemp(prefix=".burgwald-import-", dir=data.parent))
        try:
            if (staged / "data").exists():
                shutil.copytree(staged / "data", incoming, dirs_exist_ok=True)
            if data.exists():
                data.rmdir()  # Still requires empty destination; no destructive replacement.
            os.rename(incoming, data)
            try:
                os.rename(staged / "private", root)
                require_private(root, directory=True)
            except BaseException:
                if root.exists():
                    os.rename(root, staged / "private")
                os.rename(data, incoming)
                raise
        finally:
            if incoming.exists():
                shutil.rmtree(incoming)
    return len(seen)


def add_secret(data, source, name):
    if not SECRET_NAME.fullmatch(name):
        raise ValueError("Use a plain secret filename of 1 to 80 letters, digits, dot, underscore or hyphen.")
    private_file(source)
    with workspace_lock(data, exclusive=True):
        root = native_root(data)
        if not (root / "stations.sqlite3").is_file():
            raise ValueError("Set up or import this workspace first.")
        destination = root / "secrets"
        if destination.is_symlink():
            raise ValueError("Secret directory must not be a symlink.")
        destination.mkdir(mode=0o700, exist_ok=True)
        require_private(destination, directory=True)
        descriptor = os.open(destination / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as target, Path(source).open("rb") as original:
            shutil.copyfileobj(original, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="Export private inventory/accounts/secrets; optionally all bulk data.")
    export.add_argument("container", type=Path)
    export.add_argument("--include-data", action="store_true")
    restore = commands.add_parser("import", help="Import into a new, empty workspace.")
    restore.add_argument("container", type=Path)
    restore.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    for command in (export, restore):
        command.add_argument("--passphrase-file", type=Path, help="Optional owner-only single-line file; otherwise a hidden prompt.")
    secret = commands.add_parser("secret-add", help="Register one explicit secret file; never search other projects.")
    secret.add_argument("--file", type=Path, required=True)
    secret.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        if args.command == "secret-add":
            add_secret(args.data, args.file, args.name)
            print("Secret stored with owner-only access. No value was printed.")
        else:
            phrase = passphrase(args.passphrase_file, confirm=args.command == "export")
            if args.command == "export":
                count = export_container(args.data, args.container, phrase, include_data=args.include_data)
            else:
                if args.max_bytes < 10240:
                    raise ValueError("Use a plaintext limit of at least 10240 bytes.")
                count = import_container(args.data, args.container, phrase, max_bytes=args.max_bytes)
            print(f"{args.command.capitalize()} verified: {count} files. Services were not started.")
    except (OSError, ValueError, sqlite3.Error, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Transfer failed: {error}\n")


if __name__ == "__main__":
    main()
