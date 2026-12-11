"""HTTP session and role checks shared by every internal workspace route."""

import hmac
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from station_management.accounts import Accounts, AccessError, COOKIE, SESSION_SECONDS
from station_management.storage import private_path

AUTH_ROUTES = {"/api/auth/login", "/api/auth/logout", "/api/auth/change-password"}
ACCOUNT_ROUTES = {"/api/accounts/add", "/api/accounts/update", "/api/accounts/delete"}
PUBLIC_ASSETS = {"/login", "/public", "/styles.css", "/stations.css", "/stations-map.js", "/login.js", "/public.js"}
PUBLIC_ASSETS.update({"/station-i18n.js", "/i18n/stations.en.json", "/i18n/stations.de.json"})
PUBLIC_ASSETS.update({"/i18n/app.en.json", "/i18n/app.de.json"})
PUBLIC_ASSETS.update({"/model-display.js", "/model-display.css"})
PUBLIC_ASSETS.update({"/models", "/models.js", "/weather", "/weather.js"})
PUBLIC_ASSETS.add("/model-help.js")


def cookie_token(handler):
    try:
        cookie = SimpleCookie(handler.headers.get("Cookie", ""))
        return cookie[COOKIE].value if COOKIE in cookie else None
    except CookieError:
        return None


def public_origin(value):
    """One explicitly trusted HTTPS origin; proxy headers never expand this list."""
    if value is None:
        return None
    if not isinstance(value, str) or not value or any(char.isspace() for char in value):
        raise ValueError("Public origin must be a complete HTTPS origin without whitespace.")
    parsed = urlsplit(value)
    try:
        port = parsed.port
        host = parsed.hostname
        if (parsed.scheme != "https" or not host or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError()
        host = host.encode("idna").decode("ascii").lower()
        if ":" in host:
            host = "[" + host + "]"
    except (ValueError, UnicodeError) as error:
        raise ValueError("Public origin must be an HTTPS origin, for example https://workspace.example.org, without a path or credentials.") from error
    return "https://" + host + (f":{port}" if port is not None and port != 443 else "")


def check_origin(handler):
    origin = handler.headers.get("Origin")
    port = handler.server.server_address[1]
    if origin in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
        return
    trusted = getattr(handler.server, "public_origin", None)
    if trusted:
        try:
            if public_origin(origin) == trusted:
                return
        except ValueError:
            pass
    raise AccessError("This request origin is not allowed for the workspace.", 403)


def secure_cookie(handler):
    trusted = getattr(handler.server, "public_origin", None)
    if not trusted:
        return False
    # Browser authentication POSTs carry the already validated Origin. Host also
    # covers non-browser HTTPS clients; forwarding headers are not trusted.
    try:
        if public_origin(handler.headers.get("Origin")) == trusted:
            return True
    except ValueError:
        pass
    return handler.headers.get("Host", "").lower() == urlsplit(trusted).netloc


def cookie_header(token, *, clear=False, secure=False):
    cookie = SimpleCookie()
    cookie[COOKIE] = token
    item = cookie[COOKIE]
    item["httponly"] = True
    item["samesite"] = "Strict"
    item["path"] = "/"
    item["max-age"] = 0 if clear else SESSION_SECONDS
    if secure:
        item["secure"] = True
    return cookie.output(header="").strip()


def store(handler):
    return Accounts(private_path(handler.server.data, "access.sqlite3"))


def require(handler, *, write=False, admin=False, self_service=False):
    with store(handler) as accounts:
        user = accounts.resolve(cookie_token(handler))
    if user["must_change"] and not self_service:
        raise AccessError("Change your temporary password before using the workspace.", 403)
    if write:
        csrf = handler.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            raise AccessError("Request verification failed. Refresh the page and try again.", 403)
        if not self_service and user["role"] not in ("admin", "operator"):
            raise AccessError("Your account has read-only access.", 403)
    if admin and user["role"] != "admin":
        raise AccessError("Administrator access is required.", 403)
    return user
