"""Synthetic authenticated clients for local HTTP tests."""

from http.cookiejar import CookieJar
import json
from urllib.request import HTTPCookieProcessor, Request, build_opener

from station_management.accounts import Accounts

PASSWORD = "synthetic-test-password-only"


def signed_in(data, base, *, username="synthetic-admin", role="admin", must_change=False):
    path = data / "private/access.sqlite3"
    Accounts.initialise(path)
    with Accounts(path) as accounts:
        if not any(row["username"] == username for row in accounts.list_users()):
            accounts.add_user(username, PASSWORD, role=role, must_change=must_change)
    client = build_opener(HTTPCookieProcessor(CookieJar()))
    request = Request(base + "/api/auth/login", json.dumps({"username": username, "password": PASSWORD}).encode(),
                      headers={"Content-Type": "application/json", "Origin": base})
    with client.open(request) as response:
        user = json.load(response)
    client.addheaders = [("X-CSRF-Token", user["csrf"])]
    return client, user
