"""Local accounts and opaque, revocable sessions; no dependency on a web framework.

KlimaCheck's account/permission lifecycle is the reference. This implementation
uses PBKDF2-HMAC-SHA256 and hashed random session tokens in private SQLite.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from .storage import private_path, require_private

ROLES = ("admin", "operator", "viewer")
COOKIE = "burgwald_session"
SESSION_SECONDS = 8 * 3600
ITERATIONS = 600000
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{1,39}")
_DUMMY = None
SCHEMA_VERSION = 2
LOGIN_SCHEMA = """
CREATE TABLE login_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','operator','viewer')),
    kind TEXT NOT NULL CHECK(kind IN ('login','password_change'))
);
CREATE INDEX login_events_by_user ON login_events(username, event_id);
CREATE TABLE login_recording (id INTEGER PRIMARY KEY CHECK(id=1), started_at INTEGER NOT NULL);
INSERT INTO login_recording VALUES (1, CAST(strftime('%s','now') AS INTEGER));
"""


def utc_timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class AccessError(ValueError):
    def __init__(self, message, status=401):
        super().__init__(message)
        self.status = status


def password_hash(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError("Use a password of 12 to 256 characters.")
    salt = secrets.token_bytes(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${value.hex()}"


def check_password(password, encoded):
    if not isinstance(password, str) or len(password) > 256:
        return False
    try:
        algorithm, rounds, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or not 100000 <= int(rounds) <= 2000000:
            return False
        salt, expected = bytes.fromhex(salt), bytes.fromhex(expected)
        if len(salt) != 16 or len(expected) != 32:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rounds))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def public_user(row):
    return {key: row[key] for key in ("username", "role", "active", "must_change")}


class Accounts:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise AccessError("Account storage is not configured.", 503)
        require_private(self.path)
        self.connection = sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        if self.connection.execute("PRAGMA application_id").fetchone()[0] != 1113016385 or self.connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            self.connection.close()
            raise AccessError("Unsupported account storage.", 503)

    @classmethod
    def initialise(cls, path):
        path = Path(path)
        if path.exists():
            cls.migrate(path)
            with cls(path):
                return False
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        require_private(path.parent, directory=True)
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        require_private(path)
        connection = sqlite3.connect(path)
        try:
            connection.executescript("""
                CREATE TABLE users (
                    username TEXT PRIMARY KEY NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','operator','viewer')),
                    active INTEGER NOT NULL CHECK(active IN (0,1)),
                    must_change INTEGER NOT NULL CHECK(must_change IN (0,1))
                );
                CREATE TABLE sessions (
                    token_hash TEXT PRIMARY KEY NOT NULL,
                    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
                    expires INTEGER NOT NULL, csrf TEXT NOT NULL
                );
                CREATE TABLE login_failures (key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, blocked_until INTEGER NOT NULL);
            """ + LOGIN_SCHEMA + f"PRAGMA application_id=1113016385; PRAGMA user_version={SCHEMA_VERSION};")
        finally:
            connection.close()
        return True

    @classmethod
    def migrate(cls, path):
        path = Path(path)
        require_private(path)
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if connection.execute("PRAGMA application_id").fetchone()[0] != 1113016385 or version not in (1, SCHEMA_VERSION):
                    raise AccessError("Unsupported account storage.", 503)
                if version == SCHEMA_VERSION:
                    return False
                for statement in LOGIN_SCHEMA.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            return True
        finally:
            connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.connection.close()

    def list_users(self):
        return [{**public_user(row), "last_login_utc": utc_timestamp(row["last_login"]) if row["last_login"] is not None else None}
                for row in self.connection.execute("SELECT users.*, (SELECT MAX(occurred_at) FROM login_events WHERE login_events.username=users.username AND kind='login') AS last_login FROM users ORDER BY username")]

    def login_history(self, *, username=None, before=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("History limit must be between 1 and 100.")
        if username is not None and (not isinstance(username, str) or not USERNAME.fullmatch(username)):
            raise ValueError("Choose a valid username for the sign-in filter.")
        if before is not None and (type(before) is not int or before < 1):
            raise ValueError("Choose a valid sign-in history cursor.")
        clauses, values = [], []
        if username is not None:
            clauses.append("username=?"); values.append(username)
        if before is not None:
            clauses.append("event_id<?"); values.append(before)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = list(self.connection.execute("SELECT event_id,username,occurred_at,role,kind FROM login_events" + where + " ORDER BY event_id DESC LIMIT ?", (*values, limit + 1)))
        selected = rows[:limit]
        return {"events": [{"event_id": row["event_id"], "username": row["username"], "time_utc": utc_timestamp(row["occurred_at"]),
                            "role": row["role"], "kind": row["kind"]} for row in selected],
                "next_before": selected[-1]["event_id"] if len(rows) > limit else None,
                "usernames": [row[0] for row in self.connection.execute("SELECT username FROM users UNION SELECT username FROM login_events ORDER BY username")],
                "recording_since_utc": utc_timestamp(self.connection.execute("SELECT started_at FROM login_recording WHERE id=1").fetchone()[0])}

    def add_user(self, username, password, role="viewer", active=True, must_change=True):
        if not isinstance(username, str) or not USERNAME.fullmatch(username):
            raise ValueError("Username: 2–40 lowercase letters, digits, dot, underscore or hyphen.")
        if role not in ROLES or type(active) is not bool or type(must_change) is not bool:
            raise ValueError("Choose a valid role and boolean account settings.")
        encoded = password_hash(password)
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            if self.connection.execute("SELECT 1 FROM login_events WHERE username=? LIMIT 1", (username,)).fetchone() and not self.connection.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ValueError("This username belongs to a deleted account. Use a new username to keep sign-in history unambiguous.")
            self.connection.execute("INSERT INTO users VALUES (?,?,?,?,?)", (username, encoded, role, int(active), int(must_change)))
        return public_user(self.connection.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone())

    def delete_user(self, username):
        if not isinstance(username, str) or not USERNAME.fullmatch(username):
            raise ValueError("Choose a valid account to delete.")
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.connection.execute("SELECT role,active FROM users WHERE username=?", (username,)).fetchone()
            if row is None:
                raise ValueError("Unknown account.")
            if row["role"] == "admin" and row["active"]:
                if not self.connection.execute("SELECT 1 FROM users WHERE role='admin' AND active=1 AND username<>?", (username,)).fetchone():
                    raise ValueError("Keep at least one active administrator.")
            self.connection.execute("DELETE FROM users WHERE username=?", (username,))
        return {"deleted": username}

    def update_user(self, username, *, role=None, active=None, password=None):
        if role is not None and role not in ROLES or active is not None and type(active) is not bool:
            raise ValueError("Choose a valid role and active setting.")
        encoded = password_hash(password) if password is not None else None
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.connection.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if row is None:
                raise ValueError("Unknown account.")
            next_role, next_active = role or row["role"], row["active"] if active is None else int(active)
            if row["role"] == "admin" and row["active"] and (next_role != "admin" or not next_active):
                others = self.connection.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1 AND username<>?", (username,)).fetchone()[0]
                if not others:
                    raise ValueError("Keep at least one active administrator.")
            self.connection.execute("UPDATE users SET role=?, active=?, password_hash=?, must_change=? WHERE username=?",
                (next_role, next_active, encoded or row["password_hash"], 1 if encoded else row["must_change"], username))
            if encoded or not next_active:
                self.connection.execute("DELETE FROM sessions WHERE username=?", (username,))
        return public_user(self.connection.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone())

    def login(self, username, password, *, peer="local", now=None, event="login"):
        global _DUMMY
        now = int(time.time() if now is None else now)
        if event not in ("login", "password_change"):
            raise ValueError("Unknown sign-in event.")
        username = username.strip().lower() if isinstance(username, str) else ""
        key = hashlib.sha256((peer + ":" + username).encode()).hexdigest()
        limit = self.connection.execute("SELECT * FROM login_failures WHERE key=?", (key,)).fetchone()
        if limit and limit["blocked_until"] > now:
            raise AccessError("Too many login attempts. Try again later.", 429)
        row = self.connection.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            _DUMMY = _DUMMY or password_hash(secrets.token_urlsafe(24))
        valid = check_password(password, row["password_hash"] if row else _DUMMY)
        if not row or not valid or not row["active"]:
            attempts = limit["attempts"] + 1 if limit and limit["blocked_until"] >= now - 900 else 1
            with self.connection:
                self.connection.execute("INSERT OR REPLACE INTO login_failures VALUES (?,?,?)", (key, attempts, now + 900 if attempts >= 6 else now))
            raise AccessError("Invalid username or password.")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with self.connection:
            self.connection.execute("DELETE FROM login_failures WHERE key=?", (key,))
            self.connection.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            self.connection.execute("INSERT INTO sessions VALUES (?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), username, now + SESSION_SECONDS, csrf))
            self.connection.execute("INSERT INTO login_events (username,occurred_at,role,kind) VALUES (?,?,?,?)", (username, now, row["role"], event))
        return token, {**public_user(row), "csrf": csrf}

    def resolve(self, token, *, now=None):
        if not isinstance(token, str) or not 20 <= len(token) <= 128:
            raise AccessError("Sign in to use the internal workspace.")
        now = int(time.time() if now is None else now)
        row = self.connection.execute("SELECT users.*, sessions.csrf FROM sessions JOIN users USING(username) WHERE token_hash=? AND expires>? AND active=1",
            (hashlib.sha256(token.encode()).hexdigest(), now)).fetchone()
        if row is None:
            raise AccessError("Session expired or account inactive. Sign in again.")
        return {**public_user(row), "csrf": row["csrf"]}

    def logout(self, token):
        with self.connection:
            self.connection.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256((token or "").encode()).hexdigest(),))

    def change_password(self, username, current_password, new_password):
        row = self.connection.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row or not check_password(current_password, row["password_hash"]):
            raise AccessError("Current password is incorrect.", 403)
        if current_password == new_password:
            raise ValueError("Choose a different new password.")
        encoded = password_hash(new_password)
        with self.connection:
            self.connection.execute("UPDATE users SET password_hash=?, must_change=0 WHERE username=?", (encoded, username))
            self.connection.execute("DELETE FROM sessions WHERE username=?", (username,))


def provision(data, root):
    path = root / "access.sqlite3"
    Accounts.initialise(path)
    with Accounts(path) as accounts:
        if accounts.list_users():
            return None
        password = secrets.token_urlsafe(24)
        file = root / "initial-admin-password.txt"
        descriptor = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            handle.write("Username: admin\nTemporary password: " + password + "\nChange it on first sign-in.\n")
        require_private(file)
        accounts.add_user("admin", password, role="admin", must_change=True)
        return file


def main():
    import getpass
    from .storage import native_root
    parser = argparse.ArgumentParser(description="Reset a local Burgwald account password through its OS owner.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("username")
    args = parser.parse_args()
    password = getpass.getpass("New temporary password: ")
    if password != getpass.getpass("Repeat password: "):
        parser.error("Passwords do not match.")
    with Accounts(private_path(args.data, "access.sqlite3")) as accounts:
        accounts.update_user(args.username, password=password)
    print("Password reset; existing sessions are invalidated. Change it on next sign-in.")


if __name__ == "__main__":
    main()
