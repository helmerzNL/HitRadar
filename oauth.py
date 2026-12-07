"""Blocking, public-client OAuth store for the read-only MCP endpoint.

Only hashes of bearer credentials are stored. Replay tombstones live until their
family expires, and replay revocation is committed before returning an error.
The caller owns HTTP, consent authentication and CSRF protection.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from urllib.parse import urlsplit

SCOPE = "mcp.read"
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 86400
CODE_TTL = 300
MAX_CLIENTS = 1000


class OAuthError(Exception):
    def __init__(self, code, description="Invalid OAuth request"):
        super().__init__(description)
        self.code = code


def _hash(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _opaque(value, prefix=""):
    return isinstance(value, str) and re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_-]{43}", value)


def _loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_valid(host):
    if not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in host.split(".")
        )


def valid_redirect_uri(uri):
    """Allow HTTPS, true HTTP loopback and the two supported editor callbacks."""
    if (
        not isinstance(uri, str)
        or not uri
        or len(uri) > 2000
        or any(ord(c) <= 32 or ord(c) >= 127 for c in uri)
        or "\\" in uri
        or "#" in uri
        or re.search(r"%(?![a-fA-F0-9]{2})", uri)
    ):
        return False
    try:
        parts = urlsplit(uri)
        if (
            parts.scheme not in {"https", "http", "vscode", "cursor"}
            or not re.fullmatch(r"(?:\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(?::[0-9]+)?", parts.netloc)
            or not _host_valid(parts.hostname)
            or parts.username is not None
            or parts.password is not None
            or (parts.port is not None and parts.port == 0)
            or parts.netloc.endswith(":")
        ):
            return False
        return parts.scheme != "http" or _loopback(parts.hostname)
    except ValueError:
        return False


def _same_redirect(registered, requested):
    if not valid_redirect_uri(requested):
        return False
    if registered == requested:
        return True
    a, b = urlsplit(registered), urlsplit(requested)
    # RFC 8252 permits varying only the port on a loopback redirect.
    return (
        a.scheme == b.scheme == "http"
        and a.hostname == b.hostname
        and _loopback(a.hostname)
        and (a.path, a.query) == (b.path, b.query)
    )


class OAuth:
    def __init__(self, auth):
        self.auth = auth

    def _connect(self):
        db = self.auth.connect()
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        """Run after Auth.initialize(); deliberately leave Auth's schema intact."""
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS oauth_settings (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_clients (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    redirects TEXT NOT NULL, created INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_families (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL REFERENCES oauth_clients(id) ON DELETE CASCADE,
                    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    epoch TEXT NOT NULL, resource TEXT NOT NULL,
                    created INTEGER NOT NULL, expires INTEGER NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS oauth_codes (
                    hash TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL REFERENCES oauth_clients(id) ON DELETE CASCADE,
                    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    epoch TEXT NOT NULL, redirect TEXT NOT NULL,
                    challenge TEXT NOT NULL, resource TEXT NOT NULL, expires INTEGER NOT NULL,
                    family TEXT REFERENCES oauth_families(id) ON DELETE SET NULL,
                    used INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS oauth_tokens (
                    hash TEXT PRIMARY KEY,
                    family TEXT NOT NULL REFERENCES oauth_families(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL, expires INTEGER NOT NULL,
                    rotated INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS oauth_families_account ON oauth_families(account_id);
                CREATE INDEX IF NOT EXISTS oauth_families_client ON oauth_families(client_id);
                CREATE INDEX IF NOT EXISTS oauth_codes_client ON oauth_codes(client_id);
                CREATE INDEX IF NOT EXISTS oauth_tokens_family ON oauth_tokens(family);
            """)
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO oauth_settings VALUES ('enabled', ?)",
                    ("false" if os.getenv("HITRADAR_MCP_ENABLED", "true").lower() == "false" else "true",),
                )
                db.execute(
                    "INSERT OR IGNORE INTO oauth_settings VALUES ('secret', ?)",
                    (secrets.token_urlsafe(32),),
                )

    def status(self):
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM oauth_settings WHERE key='enabled'").fetchone()
        return {"enabled": bool(row and row[0] == "true"), "url": self.auth.origin + "/mcp"}

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise TypeError("enabled must be a boolean")
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE oauth_settings SET value=? WHERE key='enabled'", ("true" if enabled else "false",)
            )

    def secret(self):
        with closing(self._connect()) as db:
            return db.execute("SELECT value FROM oauth_settings WHERE key='secret'").fetchone()[0]

    def _enabled(self):
        if not self.status()["enabled"]:
            raise OAuthError("temporarily_unavailable", "MCP access is disabled")

    def _resource(self, resource):
        return isinstance(resource, str) and resource in {self.auth.origin, self.auth.origin + "/mcp"}

    @staticmethod
    def _epoch(db, account_id):
        if not db.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone():
            return None
        digest = hashlib.sha256()
        revision = db.execute(
            "SELECT revision FROM security_epochs WHERE account_id=?", (account_id,)
        ).fetchone()
        if revision:
            digest.update(revision[0].encode())
        for row in db.execute(
            "SELECT credential, public_key FROM passkeys WHERE account_id=? ORDER BY credential",
            (account_id,),
        ):
            for value in row:
                digest.update(len(value).to_bytes(8, "big"))
                digest.update(value)
        return digest.hexdigest()

    @staticmethod
    def _cleanup(db, now):
        db.execute("DELETE FROM oauth_families WHERE expires<=?", (now,))
        db.execute("DELETE FROM oauth_codes WHERE expires<=? AND family IS NULL", (now,))

    def register(self, payload):
        self._enabled()
        if not isinstance(payload, dict):
            raise OAuthError("invalid_client_metadata")
        uris = payload.get("redirect_uris")
        if not isinstance(uris, list) or not 1 <= len(uris) <= 10 or not all(map(valid_redirect_uri, uris)):
            raise OAuthError("invalid_redirect_uri", "Supply 1–10 safe redirect URIs")
        grants = payload.get("grant_types", ["authorization_code", "refresh_token"])
        if (
            payload.get("token_endpoint_auth_method", "none") != "none"
            or "client_secret" in payload
            or not isinstance(grants, list)
            or "authorization_code" not in grants
            or any(g not in ("authorization_code", "refresh_token") for g in grants)
            or payload.get("response_types", ["code"]) != ["code"]
            or payload.get("scope", SCOPE) != SCOPE
        ):
            raise OAuthError("invalid_client_metadata", "Only public PKCE clients and mcp.read are supported")
        name = payload.get("client_name", "AI app")
        if not isinstance(name, str) or not name.strip() or len(name) > 200 or any(ord(c) < 32 for c in name):
            raise OAuthError(
                "invalid_client_metadata", "client_name must be nonempty text of at most 200 characters"
            )
        now, client_id = int(time.time()), secrets.token_urlsafe(24)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._cleanup(db, now)
            for age in (86400, 900):
                db.execute(
                    """DELETE FROM oauth_clients WHERE created<?
                       AND NOT EXISTS (SELECT 1 FROM oauth_families WHERE client_id=oauth_clients.id)
                       AND NOT EXISTS (SELECT 1 FROM oauth_codes WHERE client_id=oauth_clients.id)""",
                    (now - age,),
                )
                if db.execute("SELECT COUNT(*) FROM oauth_clients").fetchone()[0] < MAX_CLIENTS:
                    break
            else:
                raise OAuthError("temporarily_unavailable", "Too many registered apps; retry later")
            db.execute(
                "INSERT INTO oauth_clients VALUES (?, ?, ?, ?)",
                (client_id, name.strip(), json.dumps(uris), now),
            )
        return {
            "client_id": client_id,
            "client_name": name.strip(),
            "redirect_uris": uris,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": SCOPE,
        }

    def authorization(self, params):
        if not isinstance(params, dict):
            raise OAuthError("invalid_request")
        client_id = params.get("client_id")
        if not isinstance(client_id, str):
            raise OAuthError("invalid_client")
        with closing(self._connect()) as db:
            client = db.execute("SELECT * FROM oauth_clients WHERE id=?", (client_id,)).fetchone()
        if not client:
            raise OAuthError("invalid_client", "Unknown app")
        redirect = params.get("redirect_uri")
        if not any(_same_redirect(uri, redirect) for uri in json.loads(client["redirects"])):
            raise OAuthError("invalid_request", "Redirect URI is not registered for this app")
        self._enabled()
        if params.get("response_type") != "code":
            raise OAuthError("unsupported_response_type")
        challenge = params.get("code_challenge")
        if params.get("code_challenge_method") != "S256" or not _opaque(challenge):
            raise OAuthError("invalid_request", "A 43-character S256 PKCE challenge is required")
        state = params.get("state", "")
        if not isinstance(state, str) or len(state) > 1024 or any(ord(c) < 32 for c in state):
            raise OAuthError("invalid_request", "state must be bounded text")
        scope, resource = params.get("scope", SCOPE), params.get("resource", self.auth.origin + "/mcp")
        if scope != SCOPE:
            raise OAuthError("invalid_scope")
        if not self._resource(resource):
            raise OAuthError("invalid_target")
        return {
            "client_name": client["name"],
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "resource": resource,
            "scope": scope,
            "state": state,
        }

    def issue(self, params, account_id):
        # Revalidate normalized consent fields: registrations may have expired.
        params = self.authorization({**params, "response_type": "code", "code_challenge_method": "S256"})
        code, now = secrets.token_urlsafe(32), int(time.time())
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            epoch = self._epoch(db, account_id)
            if epoch is None:
                raise OAuthError("access_denied", "Account no longer exists")
            db.execute(
                """INSERT INTO oauth_codes
                   (hash,client_id,account_id,epoch,redirect,challenge,resource,expires)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    _hash(code),
                    params["client_id"],
                    account_id,
                    epoch,
                    params["redirect_uri"],
                    params["code_challenge"],
                    params["resource"],
                    now + CODE_TTL,
                ),
            )
        return code

    @staticmethod
    def _tokens(db, family, now, expires):
        access, refresh = "hra_" + secrets.token_urlsafe(32), "hrr_" + secrets.token_urlsafe(32)
        db.executemany(
            "INSERT INTO oauth_tokens (hash,family,kind,expires) VALUES (?,?,?,?)",
            [
                (_hash(access), family, "access", now + ACCESS_TTL),
                (_hash(refresh), family, "refresh", expires),
            ],
        )
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL,
            "refresh_token": refresh,
            "scope": SCOPE,
        }

    def exchange(self, payload):
        self._enabled()
        if not isinstance(payload, dict):
            raise OAuthError("invalid_request")
        grant = payload.get("grant_type")
        if grant not in ("authorization_code", "refresh_token"):
            raise OAuthError("unsupported_grant_type")
        client_id = payload.get("client_id")
        if not isinstance(client_id, str):
            raise OAuthError("invalid_client")
        now, replay, result = int(time.time()), False, None
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM oauth_clients WHERE id=?", (client_id,)).fetchone():
                raise OAuthError("invalid_client")
            if grant == "authorization_code":
                code, verifier = payload.get("code"), payload.get("code_verifier")
                if not _opaque(code):
                    raise OAuthError("invalid_grant")
                row = db.execute("SELECT * FROM oauth_codes WHERE hash=?", (_hash(code),)).fetchone()
                if (
                    not row
                    or row["client_id"] != client_id
                    or payload.get("redirect_uri") != row["redirect"]
                    or not isinstance(verifier, str)
                    or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier)
                    or not hmac.compare_digest(
                        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
                        .rstrip(b"=")
                        .decode(),
                        row["challenge"],
                    )
                    or payload.get("resource", row["resource"]) != row["resource"]
                    or not self._resource(row["resource"])
                    or self._epoch(db, row["account_id"]) != row["epoch"]
                ):
                    raise OAuthError("invalid_grant", "Code, PKCE, client or resource is invalid")
                if row["used"]:
                    db.execute("UPDATE oauth_families SET revoked=1 WHERE id=?", (row["family"],))
                    replay = True
                elif row["expires"] <= now:
                    raise OAuthError("invalid_grant", "Authorization code expired")
                else:
                    family = secrets.token_urlsafe(24)
                    db.execute(
                        """INSERT INTO oauth_families
                           (id,client_id,account_id,epoch,resource,created,expires) VALUES (?,?,?,?,?,?,?)""",
                        (
                            family,
                            client_id,
                            row["account_id"],
                            row["epoch"],
                            row["resource"],
                            now,
                            now + REFRESH_TTL,
                        ),
                    )
                    db.execute("UPDATE oauth_codes SET used=1,family=? WHERE hash=?", (family, _hash(code)))
                    result = self._tokens(db, family, now, now + REFRESH_TTL)
            else:
                token = payload.get("refresh_token")
                if not _opaque(token, "hrr_"):
                    raise OAuthError("invalid_grant")
                row = db.execute(
                    """SELECT oauth_tokens.*, f.client_id,f.account_id,f.epoch,f.resource,f.revoked,
                              f.expires AS family_expires
                       FROM oauth_tokens JOIN oauth_families f ON f.id=oauth_tokens.family
                       WHERE hash=? AND kind='refresh'""",
                    (_hash(token),),
                ).fetchone()
                if (
                    not row
                    or row["client_id"] != client_id
                    or payload.get("resource", row["resource"]) != row["resource"]
                    or not self._resource(row["resource"])
                    or self._epoch(db, row["account_id"]) != row["epoch"]
                ):
                    raise OAuthError("invalid_grant", "Refresh token, client or resource is invalid")
                if row["rotated"]:
                    db.execute("UPDATE oauth_families SET revoked=1 WHERE id=?", (row["family"],))
                    replay = True
                elif row["revoked"] or row["expires"] <= now or row["family_expires"] <= now:
                    raise OAuthError("invalid_grant", "Refresh grant expired or revoked")
                else:
                    db.execute("UPDATE oauth_tokens SET rotated=1 WHERE hash=?", (_hash(token),))
                    result = self._tokens(db, row["family"], now, row["family_expires"])
        if replay:
            raise OAuthError("invalid_grant", "Replayed credential; this app's grant has been revoked")
        return result

    def verify(self, token):
        if not _opaque(token, "hra_") or not self.status()["enabled"]:
            return None
        now = int(time.time())
        with closing(self._connect()) as db:
            row = db.execute(
                """SELECT a.id,a.name,a.avatar IS NOT NULL AS avatar,f.epoch,f.resource
                   FROM oauth_tokens t JOIN oauth_families f ON f.id=t.family
                   JOIN accounts a ON a.id=f.account_id
                   WHERE t.hash=? AND t.kind='access' AND t.expires>? AND f.expires>? AND f.revoked=0""",
                (_hash(token), now, now),
            ).fetchone()
            if not row or not self._resource(row["resource"]) or self._epoch(db, row["id"]) != row["epoch"]:
                return None
        return {
            "id": row["id"],
            "name": row["name"],
            "avatar": bool(row["avatar"]),
            "owner": row["id"] == "owner",
        }

    def revoke(self, token, client_id=None):
        if not (_opaque(token, "hra_") or _opaque(token, "hrr_")):
            return
        if client_id is not None and not isinstance(client_id, str):
            return
        with closing(self._connect()) as db, db:
            db.execute(
                """UPDATE oauth_families SET revoked=1 WHERE id IN
                   (SELECT family FROM oauth_tokens WHERE hash=?)
                   AND (? IS NULL OR client_id=?)""",
                (_hash(token), client_id, client_id),
            )

    def apps(self, account_id):
        with closing(self._connect()) as db:
            epoch = self._epoch(db, account_id)
            if epoch is None:
                return []
            return [
                {"id": row["id"], "name": row["name"], "created": row["created"], "expires": row["expires"]}
                for row in db.execute(
                    """SELECT f.id,c.name,f.created,f.expires,f.resource FROM oauth_families f
                       JOIN oauth_clients c ON c.id=f.client_id
                       WHERE f.account_id=? AND f.epoch=? AND f.revoked=0 AND f.expires>?
                       ORDER BY f.created,f.id""",
                    (account_id, epoch, int(time.time())),
                )
                if self._resource(row["resource"])
            ]

    def remove_app(self, account_id, family):
        if not isinstance(family, str):
            return False
        with closing(self._connect()) as db, db:
            return bool(
                db.execute(
                    "UPDATE oauth_families SET revoked=1 WHERE id=? AND account_id=? AND revoked=0",
                    (family, account_id),
                ).rowcount
            )
