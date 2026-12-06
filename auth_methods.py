"""Additional login methods, using the existing accounts and local sessions."""

import base64
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import pyotp
import requests
import segno
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.requests_client import OAuth2Session
from authlib.oidc.core import CodeIDToken
from cryptography.fernet import Fernet, InvalidToken
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from quart import abort, jsonify, render_template, request

from backups import finish_thread

AGE = 300
PASSWORDS = PasswordHasher()
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,63}")
BODY_LIMIT = 1024 * 1024


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


def totp_qr_data_uri(uri):
    output = io.BytesIO()
    segno.make(uri, error="m").save(
        output,
        kind="svg",
        scale=5,
        border=2,
        dark="#000",
        light="#fff",
        xmldecl=False,
        svgns=True,
    )
    return "data:image/svg+xml;base64," + base64.b64encode(output.getvalue()).decode("ascii")


class MethodError(ValueError):
    pass


class SetupError(MethodError):
    """Setup authorization failed before any provider or credential ceremony."""


class BoundedOAuth(OAuth2Session):
    """No redirects, bounded response bodies and timeouts, including token exchange."""

    def send(self, prepared, **kwargs):
        kwargs.update(timeout=(5, 10), allow_redirects=False, stream=True)
        response = super().send(prepared, **kwargs)
        try:
            if response.is_redirect:
                raise MethodError("OIDC redirects are not supported")
            data = bytearray()
            for chunk in response.iter_content(16384):
                data.extend(chunk)
                if len(data) > BODY_LIMIT:
                    raise MethodError("OIDC response too large")
            response._content = bytes(data)
            response._content_consumed = True
            response.raise_for_status()
            return response
        finally:
            response.close()


class Methods:
    def initialize_methods(self):
        # This key is deliberately outside SQLite and outside application backups.
        key = os.environ.get("HITRADAR_AUTH_KEY") or None
        key_path = Path(self.path).parent / "auth.key"
        if key is None:
            try:
                with os.fdopen(
                    os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
                ) as target:
                    target.write(Fernet.generate_key())
            except FileExistsError:
                pass
            key = key_path.read_bytes()
        try:
            self.cipher = Fernet(key)
        except (ValueError, TypeError) as error:
            raise RuntimeError("HITRADAR_AUTH_KEY must be a Fernet key.") from error
        password_default = os.environ.get("HITRADAR_PASSWORD_ENABLED", "true").lower()
        if password_default not in {"true", "false"}:
            raise RuntimeError("HITRADAR_PASSWORD_ENABLED must be true or false.")
        self.dummy_password = PASSWORDS.hash(secrets.token_urlsafe(32))
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS auth_method_settings (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS security_epochs (
                    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
                    revision TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS password_credentials (
                    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
                    username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                    secret BLOB NOT NULL, last_counter INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS external_identities (
                    issuer TEXT NOT NULL, subject TEXT NOT NULL,
                    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    PRIMARY KEY (issuer, subject), UNIQUE (account_id, issuer)
                );
                CREATE TABLE IF NOT EXISTS method_flows (
                    state TEXT PRIMARY KEY, browser TEXT NOT NULL,
                    content BLOB NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS method_limits (
                    bucket TEXT NOT NULL, minute INTEGER NOT NULL, attempts INTEGER NOT NULL,
                    PRIMARY KEY (bucket, minute)
                );
            """)
            db.execute(
                "INSERT OR IGNORE INTO auth_method_settings VALUES ('password_enabled', ?)",
                (password_default,),
            )
            # Restarts/configuration changes and restored backups cannot revive pending flows.
            db.execute("DELETE FROM method_flows")
            for (secret,) in db.execute("SELECT secret FROM password_credentials"):
                try:
                    self.cipher.decrypt(secret)
                except InvalidToken as error:
                    raise RuntimeError("Authentication key cannot decrypt stored MFA credentials.") from error
            saved = db.execute(
                "SELECT value FROM auth_method_settings WHERE key='oidc_configuration'"
            ).fetchone()
            if saved:
                try:
                    self.validate_oidc_configuration(
                        json.loads(self.cipher.decrypt(saved[0]).decode()), secure=self.secure
                    )
                except InvalidToken as error:
                    raise RuntimeError(
                        "Authentication key cannot decrypt stored OIDC configuration."
                    ) from error
            else:
                self.oidc_configuration()

    @property
    def password_enabled(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM auth_method_settings WHERE key='password_enabled'").fetchone()
            return bool(row and row[0] == "true")

    def set_password_enabled(self, enabled, token):
        if not isinstance(enabled, bool):
            raise MethodError("Expected true or false")
        with closing(self.connect()) as db:
            if self.session_row(db, token, fresh=True) != "owner":
                raise MethodError("Owner required")
            needs_provider = db.execute(
                "SELECT 1 FROM accounts a WHERE NOT EXISTS (SELECT 1 FROM passkeys p WHERE p.account_id=a.id)"
            ).fetchone()
        # Validate backchannel before taking a write lock. A configured but unreachable
        # provider must not count as recovery when disabling the owner's local login.
        provider_usable = bool(not enabled and needs_provider and self.provider_ready())
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.consume_step_up(db, token) != "owner":
                raise MethodError("Owner required")
            if not enabled:
                for (account_id,) in db.execute("SELECT id FROM accounts"):
                    if db.execute("SELECT 1 FROM passkeys WHERE account_id=?", (account_id,)).fetchone():
                        continue
                    if (
                        provider_usable
                        and db.execute(
                            "SELECT 1 FROM external_identities WHERE account_id=? AND issuer=?",
                            (account_id, self.oidc["ISSUER"]),
                        ).fetchone()
                    ):
                        continue
                    raise MethodError("Every account needs a remaining sign-in method")
            db.execute(
                "UPDATE auth_method_settings SET value=? WHERE key='password_enabled'",
                ("true" if enabled else "false",),
            )
            db.execute("DELETE FROM method_flows")
            for (account_id,) in db.execute("SELECT id FROM accounts"):
                self.changed_credentials(db, account_id)

    @property
    def oidc(self):
        with closing(self.connect()) as db:
            saved = db.execute(
                "SELECT value FROM auth_method_settings WHERE key='oidc_configuration'"
            ).fetchone()
        # A restore may remove the saved snapshot without restarting this instance.
        # Resolve and validate the environment only when it actually becomes effective.
        return json.loads(self.cipher.decrypt(saved[0]).decode()) if saved else self.oidc_configuration()

    def oidc_configuration(self, fields=None):
        if fields is not None:
            self.validate_oidc_configuration(fields, secure=self.secure)
            return fields
        enabled = os.environ.get("HITRADAR_OIDC_ENABLED", "").lower()
        fields = {
            name: os.environ.get(f"HITRADAR_OIDC_{name}", "")
            for name in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET")
        }
        if enabled not in {"", "true", "false"}:
            raise RuntimeError("HITRADAR_OIDC_ENABLED must be true or false.")
        if enabled == "false" or (not enabled and not any(fields.values())):
            return None
        self.validate_oidc_configuration(fields, secure=self.secure)
        return fields

    @staticmethod
    def validate_oidc_configuration(fields, *, secure=True):
        if not fields["ISSUER"] or not fields["CLIENT_ID"]:
            raise RuntimeError("OIDC requires HITRADAR_OIDC_ISSUER and HITRADAR_OIDC_CLIENT_ID.")
        try:
            Methods.validate_provider_url(fields["ISSUER"])
            if secure and urlsplit(fields["ISSUER"]).scheme != "https":
                raise MethodError("Production OIDC requires HTTPS")
        except MethodError as error:
            raise RuntimeError("OIDC issuer must be an HTTPS URL (HTTP only on localhost).") from error
        if (
            len(fields["CLIENT_ID"]) > 1024
            or not fields["CLIENT_ID"].strip()
            or not fields["CLIENT_ID"].isprintable()
            or len(fields["CLIENT_SECRET"]) > 4096
            or (fields["CLIENT_SECRET"] and not fields["CLIENT_SECRET"].isprintable())
        ):
            raise RuntimeError("OIDC client ID/secret must be bounded printable values.")

    def public_oidc_configuration(self):
        config = self.oidc
        return {
            "issuer": config["ISSUER"] if config else "",
            "client_id": config["CLIENT_ID"] if config else "",
            "secret_set": bool(config and config["CLIENT_SECRET"]),
            "callback": self.origin + "/api/auth/oidc/callback",
        }

    def configure_oidc(self, data, token, browser):
        phase = data.get("phase")
        if phase == "setup":
            grant = self.take_flow(data.get("state"), browser, "setup-config")
            with closing(self.connect()) as db:
                if db.execute("SELECT 1 FROM accounts WHERE id='owner'").fetchone():
                    raise SetupError("Setup unavailable")
            revision = None
        elif phase == "manage":
            with closing(self.connect()) as db:
                if self.session_row(db, token, fresh=True) != "owner":
                    raise MethodError("Owner required")
                revision = self.account_revision(db, "owner")
        else:
            raise MethodError("Invalid configuration operation")
        fields = {
            name: data.get(key, "")
            for name, key in (("ISSUER", "issuer"), ("CLIENT_ID", "client_id"), ("CLIENT_SECRET", "secret"))
        }
        if any(not isinstance(value, str) for value in fields.values()):
            raise MethodError("Invalid configuration values")
        previous = self.oidc
        previous_snapshot = hashed(json.dumps(previous, sort_keys=True))
        clear_secret = data.get("clear_secret", False)
        if not isinstance(clear_secret, bool) or (clear_secret and fields["CLIENT_SECRET"]):
            raise MethodError("Invalid secret operation")
        if not fields["CLIENT_SECRET"] and not clear_secret and previous:
            same_client = all(fields[name] == previous[name] for name in ("ISSUER", "CLIENT_ID"))
            if not same_client and previous["CLIENT_SECRET"]:
                raise MethodError("Replace or explicitly clear the secret when changing client")
            if same_client:
                fields["CLIENT_SECRET"] = previous["CLIENT_SECRET"]
        # Blank preserves a matching client's secret; only explicit clear removes it.
        try:
            self.validate_oidc_configuration(fields, secure=self.secure)
            self.provider_metadata(fields)
        except RuntimeError, MethodError, ValueError, TypeError, KeyError, requests.RequestException:
            raise MethodError("Invalid or unavailable provider configuration") from None
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if previous_snapshot != hashed(json.dumps(self.oidc, sort_keys=True)):
                raise MethodError("Provider changed during configuration")
            if phase == "setup":
                if (
                    db.execute("SELECT 1 FROM accounts WHERE id='owner'").fetchone()
                    or int(time.time()) - grant["started"] >= AGE
                ):
                    raise SetupError("Setup unavailable")
            else:
                if self.consume_step_up(db, token) != "owner":
                    raise MethodError("Owner required")
                if self.account_revision(db, "owner") != revision:
                    raise MethodError("Credentials changed")
                for account_id, issuer in db.execute("SELECT account_id, issuer FROM external_identities"):
                    if (
                        issuer == fields["ISSUER"]
                        and previous
                        and all(
                            previous[name] == fields[name]
                            for name in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET")
                        )
                    ):
                        continue
                    if not db.execute("SELECT 1 FROM passkeys WHERE account_id=?", (account_id,)).fetchone():
                        password = db.execute(
                            "SELECT 1 FROM password_credentials WHERE account_id=?", (account_id,)
                        ).fetchone()
                        if not password or not self.password_enabled:
                            raise MethodError("Keep a usable local sign-in method before changing issuer")
            encrypted = self.cipher.encrypt(json.dumps(fields).encode())
            db.execute(
                "INSERT INTO auth_method_settings VALUES ('oidc_configuration', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (encrypted,),
            )
            db.execute("DELETE FROM method_flows")
            for (account_id,) in db.execute("SELECT id FROM accounts"):
                self.changed_credentials(db, account_id)
        return self.public_oidc_configuration()

    @staticmethod
    def changed_credentials(db, account_id):
        db.execute(
            "INSERT INTO security_epochs VALUES (?, ?) ON CONFLICT(account_id) "
            "DO UPDATE SET revision=excluded.revision",
            (account_id, secrets.token_hex(32)),
        )

    @staticmethod
    def account_revision(db, account_id):
        row = db.execute("SELECT revision FROM security_epochs WHERE account_id=?", (account_id,)).fetchone()
        return row[0] if row else ""

    @staticmethod
    def return_path(value):
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
            return "/"
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or parsed.fragment or parsed.path != "/oauth/authorize":
            return "/"
        return value if value.startswith("/oauth/authorize?") else "/"

    @staticmethod
    def validate_provider_url(value, issuer=None):
        if not isinstance(value, str):
            raise MethodError("Invalid provider URL")
        try:
            parsed = urlsplit(value)
            _ = parsed.port
        except ValueError as error:
            raise MethodError("Invalid provider URL") from error
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.query
            or not (parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname == "localhost"))
        ):
            raise MethodError("Invalid provider URL")
        # Env configuration trusts exactly this origin, not arbitrary discovered destinations.
        if issuer and (parsed.scheme, parsed.netloc) != (urlsplit(issuer).scheme, urlsplit(issuer).netloc):
            raise MethodError("Provider endpoints must share the configured issuer origin")

    def provider_metadata(self, configuration=None):
        configuration = configuration or self.oidc
        if not configuration:
            raise MethodError("OIDC is disabled")
        issuer = configuration["ISSUER"]
        with BoundedOAuth() as client:
            metadata = client.get(
                issuer.rstrip("/") + "/.well-known/openid-configuration", withhold_token=True
            ).json()
        if not isinstance(metadata, dict) or metadata.get("issuer") != issuer:
            raise MethodError("Discovery issuer mismatch")
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            self.validate_provider_url(metadata.get(name, ""), issuer)
        methods = metadata.get("code_challenge_methods_supported", [])
        if not isinstance(methods, list) or "S256" not in methods:
            raise MethodError("Provider must support PKCE S256")
        response_types = metadata.get("response_types_supported", [])
        if not isinstance(response_types, list) or "code" not in response_types:
            raise MethodError("Provider must support authorization code")
        algorithms = metadata.get("id_token_signing_alg_values_supported", [])
        if not isinstance(algorithms, list) or not any(
            isinstance(alg, str) and alg in {"RS256", "ES256"} for alg in algorithms
        ):
            raise MethodError("Provider must support RS256 or ES256 ID tokens")
        return metadata

    def provider_ready(self, configuration=None):
        if not (configuration or self.oidc):
            return False
        try:
            metadata = self.provider_metadata(configuration) if configuration else self.provider_metadata()
            with BoundedOAuth() as client:
                keys = client.get(metadata["jwks_uri"], withhold_token=True).json()
            KeySet.import_key_set(keys)
            return any(
                key.get("kty") in {"RSA", "EC"}
                and key.get("use", "sig") == "sig"
                and key.get("alg", "RS256" if key["kty"] == "RSA" else "ES256") in {"RS256", "ES256"}
                and key.get("alg", "RS256" if key["kty"] == "RSA" else "ES256")
                in metadata["id_token_signing_alg_values_supported"]
                for key in keys.get("keys", [])
                if isinstance(key, dict)
            )
        except MethodError, JoseError, AuthlibBaseError, ValueError, TypeError, requests.RequestException:
            return False

    def limit_method(self, bucket):
        minute = int(time.time()) // 60
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM method_limits WHERE minute < ?", (minute - 10,))
            count = db.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM method_limits WHERE bucket=? AND minute>?",
                (bucket, minute - 10),
            ).fetchone()[0]
            if count >= (200 if bucket == "all" else 20):
                return False
            db.execute(
                "INSERT INTO method_limits VALUES (?, ?, 1) ON CONFLICT(bucket, minute) "
                "DO UPDATE SET attempts=attempts+1",
                (bucket, minute),
            )
            return True

    def session_row(self, db, token, *, fresh=False):
        if not token or len(token) != 43:
            raise MethodError("Authentication required")
        row = db.execute(
            "SELECT s.account_id FROM sessions s JOIN accounts a ON a.id=s.account_id "
            "WHERE s.token=? AND s.expires>? AND (?=0 OR s.step_up_until>?)",
            (bytes.fromhex(hashed(token)), int(time.time()), int(fresh), int(time.time())),
        ).fetchone()
        if not row:
            raise MethodError("Fresh authentication required")
        return row[0]

    def consume_step_up(self, db, token):
        account_id = self.session_row(db, token, fresh=True)
        db.execute("UPDATE sessions SET step_up_until=0 WHERE token=?", (bytes.fromhex(hashed(token)),))
        return account_id

    def flow(self, content, db=None):
        if db is None:
            with closing(self.connect()) as connection, connection:
                return self.flow(content, connection)
        state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db.execute("DELETE FROM method_flows WHERE expires<=?", (int(time.time()),))
        if db.execute("SELECT COUNT(*) FROM method_flows").fetchone()[0] >= 100:
            raise MethodError("Too many pending authentication requests")
        db.execute(
            "INSERT INTO method_flows VALUES (?, ?, ?, ?)",
            (
                hashed(state),
                hashed(browser),
                self.cipher.encrypt(json.dumps(content).encode()),
                int(time.time()) + AGE,
            ),
        )
        return state, browser

    def setup_grant(self, code):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.admission(db, "setup", code)
            state, browser = self.flow({"kind": "setup-config", "started": int(time.time())}, db)
            config = self.public_oidc_configuration()
            return state, browser, config

    def take_flow(self, state, browser, kind):
        if not isinstance(state, str) or len(state) != 43 or not browser:
            raise MethodError("Invalid transaction")
        with closing(self.connect()) as db, db:
            row = db.execute(
                "DELETE FROM method_flows WHERE state=? AND browser=? AND expires>? RETURNING content",
                (hashed(state), hashed(browser), int(time.time())),
            ).fetchone()
        if not row:
            raise MethodError("Expired or consumed transaction")
        content = json.loads(self.cipher.decrypt(row[0]))
        if content["kind"] != kind:
            raise MethodError("Wrong transaction")
        return content

    def admission(self, db, phase, code):
        if phase == "setup":
            if (
                db.execute("SELECT 1 FROM accounts WHERE id='owner'").fetchone()
                or not self.setup_hash
                or not isinstance(code, str)
                or not hmac.compare_digest(self.setup_hash, bytes.fromhex(hashed(code)))
            ):
                raise SetupError("Setup unavailable or incorrect code")
            return "owner", "Owner", ""
        if phase != "invite" or not isinstance(code, str) or len(code) != 43:
            raise MethodError("Invalid invitation")
        invite = db.execute(
            "SELECT name FROM invites WHERE code=? AND expires>?", (hashed(code), int(time.time()))
        ).fetchone()
        if not invite:
            raise MethodError("Invalid invitation")
        return secrets.token_hex(16), invite[0], hashed(code)

    def password_begin(self, payload, token):
        if not self.password_enabled and payload.get("phase") != "manage":
            raise MethodError("Password authentication is disabled")
        username, password = payload.get("username"), payload.get("password")
        if not isinstance(username, str) or not USERNAME.fullmatch(username):
            raise MethodError("Invalid username")
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise MethodError("Passwords must contain 12–256 characters")
        password_hash = PASSWORDS.hash(password)
        phase = payload.get("phase")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if phase == "manage":
                account_id = self.consume_step_up(db, token)
                name, invitation = "", ""
            else:
                account_id, name, invitation = self.admission(db, phase, payload.get("code"))
            if db.execute(
                "SELECT 1 FROM password_credentials WHERE username=? AND account_id!=?",
                (username, account_id),
            ).fetchone():
                raise MethodError("Username is unavailable")
            revision = self.account_revision(db, account_id)
        secret = pyotp.random_base32()
        content = {
            "kind": "password",
            "phase": phase,
            "account": account_id,
            "name": name,
            "invitation": invitation,
            "username": username,
            "password_hash": password_hash,
            "secret": secret,
            "session": hashed(token) if phase == "manage" else "",
            "revision": revision,
        }
        state, browser = self.flow(content)
        return state, browser, secret, pyotp.TOTP(secret).provisioning_uri(username, issuer_name="HitRadar")

    @staticmethod
    def totp_counter(secret, code):
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code, flags=re.ASCII):
            raise MethodError("Invalid authentication code")
        totp = pyotp.TOTP(secret)
        now = int(time.time())
        counter = now // 30
        for candidate in (counter, counter - 1, counter + 1):
            if candidate >= 0 and totp.verify(code, for_time=candidate * 30):
                return candidate
        raise MethodError("Invalid authentication code")

    def new_session(self, db, account_id):
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires<=?", (int(time.time()),))
        db.execute(
            "INSERT INTO sessions(token, expires, account_id) VALUES (?, ?, ?)",
            (bytes.fromhex(hashed(token)), int(time.time()) + 86400, account_id),
        )
        return token

    def password_finish(self, state, browser, code, token):
        content = self.take_flow(state, browser, "password")
        if not self.password_enabled and content["phase"] != "manage":
            raise MethodError("Password authentication is disabled")
        counter = self.totp_counter(content["secret"], code)
        account_id = content["account"]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                content["phase"] != "manage"
                and db.execute(
                    "SELECT value FROM auth_method_settings WHERE key='password_enabled'"
                ).fetchone()[0]
                != "true"
            ):
                raise MethodError("Password authentication is disabled")
            if content["phase"] == "manage":
                if not token or not hmac.compare_digest(content["session"], hashed(token)):
                    raise MethodError("Session changed")
                if self.session_row(db, token) != account_id:
                    raise MethodError("Session changed")
                if self.account_revision(db, account_id) != content["revision"]:
                    raise MethodError("Credentials changed during enrollment")
            else:
                if content["phase"] == "setup":
                    if db.execute("SELECT 1 FROM accounts WHERE id='owner'").fetchone():
                        raise MethodError("Owner already configured")
                elif not db.execute(
                    "DELETE FROM invites WHERE code=? AND expires>? RETURNING name",
                    (content["invitation"], int(time.time())),
                ).fetchone():
                    raise MethodError("Invitation expired")
                db.execute(
                    "INSERT INTO accounts VALUES (?, ?, ?, NULL)",
                    (account_id, secrets.token_bytes(32), content["name"]),
                )
            db.execute(
                "INSERT INTO password_credentials VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id) "
                "DO UPDATE SET username=excluded.username, password_hash=excluded.password_hash, "
                "secret=excluded.secret, last_counter=excluded.last_counter",
                (
                    account_id,
                    content["username"],
                    content["password_hash"],
                    self.cipher.encrypt(content["secret"].encode()),
                    counter,
                ),
            )
            self.changed_credentials(db, account_id)
            # Credential replacement invalidates every existing session, including pending links.
            db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
            return self.new_session(db, account_id)

    def password_login(self, payload, token=None, *, authorize=False):
        if not self.password_enabled and not authorize:
            raise MethodError("Password authentication is disabled")
        password = payload.get("password")
        if not isinstance(password, str) or len(password) > 256:
            raise MethodError("Invalid credentials")
        if not authorize and (
            not isinstance(payload.get("username"), str) or not USERNAME.fullmatch(payload["username"])
        ):
            raise MethodError("Invalid credentials")
        with closing(self.connect()) as db:
            account_id = self.session_row(db, token) if authorize else None
            row = db.execute(
                "SELECT account_id, password_hash, secret, last_counter FROM password_credentials "
                "WHERE account_id=?"
                if authorize
                else "SELECT account_id, password_hash, secret, last_counter FROM password_credentials WHERE username=?",
                (account_id if authorize else payload.get("username", ""),),
            ).fetchone()
        try:
            PASSWORDS.verify(row[1] if row else self.dummy_password, password)
        except VerificationError as error:
            raise MethodError("Invalid credentials") from error
        if not row:
            raise MethodError("Invalid credentials")
        counter = self.totp_counter(self.cipher.decrypt(row[2]).decode(), payload.get("otp"))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                not authorize
                and db.execute(
                    "SELECT value FROM auth_method_settings WHERE key='password_enabled'"
                ).fetchone()[0]
                != "true"
            ):
                raise MethodError("Password authentication is disabled")
            if authorize and self.session_row(db, token) != row[0]:
                raise MethodError("Session changed")
            if (
                counter <= row[3]
                or db.execute(
                    "UPDATE password_credentials SET last_counter=? WHERE account_id=? "
                    "AND last_counter<? AND password_hash=? AND secret=?",
                    (counter, row[0], counter, row[1], row[2]),
                ).rowcount
                != 1
            ):
                raise MethodError("Invalid credentials")
            if authorize:
                db.execute(
                    "UPDATE sessions SET step_up_until=? WHERE token=?",
                    (int(time.time()) + 120, bytes.fromhex(hashed(token))),
                )
                return token
            if PASSWORDS.check_needs_rehash(row[1]):
                db.execute(
                    "UPDATE password_credentials SET password_hash=? WHERE account_id=?",
                    (PASSWORDS.hash(password), row[0]),
                )
            return self.new_session(db, row[0])

    def oidc_begin(self, phase, token, next_path=None, setup_code=None):
        if phase not in {"login", "link", "setup", "authorize"}:
            raise MethodError("Invalid OIDC operation")
        # Reject unauthorized bootstrap before contacting the provider.
        if phase == "setup":
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                self.admission(db, phase, setup_code)
        configuration = self.oidc
        metadata = self.provider_metadata(configuration)
        account_id = None
        revision = ""
        subject = None
        if phase in {"link", "authorize", "setup"}:
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if phase == "setup":
                    account_id, _, _ = self.admission(db, phase, setup_code)
                elif phase == "link":
                    account_id = self.consume_step_up(db, token)
                else:
                    account_id = self.session_row(db, token)
                    identity = db.execute(
                        "SELECT subject FROM external_identities WHERE account_id=? AND issuer=?",
                        (account_id, self.oidc["ISSUER"]),
                    ).fetchone()
                    if not identity:
                        raise MethodError("No linked identity for fresh authentication")
                    subject = identity[0]
                revision = self.account_revision(db, account_id)
                if configuration != self.oidc:
                    raise MethodError("Provider changed during authentication")
        nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        state, browser = self.flow(
            {
                "kind": "oidc",
                "phase": phase,
                "account": account_id,
                "session": hashed(token) if phase in {"link", "authorize"} else "",
                "nonce": nonce,
                "verifier": verifier,
                "metadata": metadata,
                "configuration": hashed(json.dumps(configuration, sort_keys=True)),
                "next": self.return_path(next_path),
                "revision": revision,
                "subject": subject,
                "started": int(time.time()),
            }
        )
        with self.oidc_client(configuration) as client:
            url, _ = client.create_authorization_url(
                metadata["authorization_endpoint"],
                state=state,
                nonce=nonce,
                code_verifier=verifier,
                **({"prompt": "login", "max_age": 0} if phase == "authorize" else {}),
            )
        return state, browser, url

    def oidc_client(self, configuration=None):
        configuration = configuration or self.oidc
        return BoundedOAuth(
            configuration["CLIENT_ID"],
            configuration["CLIENT_SECRET"] or None,
            redirect_uri=self.origin + "/api/auth/oidc/callback",
            scope="openid",
            code_challenge_method="S256",
            token_endpoint_auth_method="client_secret_basic" if configuration["CLIENT_SECRET"] else "none",
        )

    def verify_id_token(self, encoded, keys, nonce, access_token, *, fresh_after=None, configuration=None):
        configuration = configuration or self.oidc
        decoded = jwt.decode(encoded, KeySet.import_key_set(keys), algorithms=["RS256", "ES256"])
        claims = CodeIDToken(
            decoded.claims,
            decoded.header,
            options={
                "iss": {"value": configuration["ISSUER"]},
                "aud": {"value": configuration["CLIENT_ID"]},
            },
            params={"client_id": configuration["CLIENT_ID"], "nonce": nonce, "access_token": access_token},
        )
        for name in ("exp", "iat", "nbf"):
            if name == "nbf" and name not in claims:
                continue
            value = claims.get(name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (isinstance(value, float) and not math.isfinite(value))
            ):
                raise MethodError("Invalid ID token times")
        claims.validate(now=int(time.time()), leeway=30)
        if (
            not isinstance(claims.get("sub"), str)
            or not claims["sub"]
            or not isinstance(claims.get("nonce"), str)
            or not hmac.compare_digest(hashed(claims["nonce"]), hashed(nonce))
            or claims["iat"] > time.time() + 30
            or ("at_hash" in claims and not access_token)
        ):
            raise MethodError("Invalid ID token claims")
        if fresh_after is not None:
            auth_time = claims.get("auth_time")
            now = time.time()
            if (
                isinstance(auth_time, bool)
                or not isinstance(auth_time, (int, float))
                or not math.isfinite(auth_time)
                or auth_time < fresh_after
                or auth_time > now
                or now - auth_time >= AGE
            ):
                raise MethodError("Fresh provider authentication required")
        return claims["sub"]

    def oidc_finish(self, state, browser, code, token):
        configuration = self.oidc
        if not configuration:
            raise MethodError("Invalid OIDC response")
        content = self.take_flow(state, browser, "oidc")
        if not isinstance(code, str) or not 1 <= len(code) <= 4096:
            raise MethodError("Invalid OIDC response")
        if content["metadata"]["issuer"] != configuration["ISSUER"] or content["configuration"] != hashed(
            json.dumps(configuration, sort_keys=True)
        ):
            raise MethodError("Provider changed during authentication")
        if content["phase"] in {"link", "authorize"}:
            with closing(self.connect()) as db:
                if (
                    not token
                    or hashed(token) != content["session"]
                    or self.session_row(db, token) != content["account"]
                ):
                    raise MethodError("Session changed")
                if self.account_revision(db, content["account"]) != content["revision"]:
                    raise MethodError("Credentials changed during linking")
        metadata = content["metadata"]
        with self.oidc_client(configuration) as client:
            tokens = client.fetch_token(
                metadata["token_endpoint"],
                grant_type="authorization_code",
                code=code,
                code_verifier=content["verifier"],
            )
            keys = client.get(metadata["jwks_uri"], withhold_token=True).json()
        subject = self.verify_id_token(
            tokens["id_token"],
            keys,
            content["nonce"],
            tokens.get("access_token"),
            fresh_after=content["started"] if content["phase"] == "authorize" else None,
            configuration=configuration,
        )
        issuer = configuration["ISSUER"]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if int(time.time()) - content["started"] >= AGE:
                raise MethodError("Authentication transaction expired during exchange")
            if content["configuration"] != hashed(json.dumps(self.oidc, sort_keys=True)):
                raise MethodError("Provider changed during authentication")
            existing = db.execute(
                "SELECT account_id FROM external_identities WHERE issuer=? AND subject=?", (issuer, subject)
            ).fetchone()
            if content["phase"] in {"link", "authorize"}:
                account_id = self.session_row(db, token)
                if hashed(token) != content["session"] or account_id != content["account"]:
                    raise MethodError("Session changed")
                if self.account_revision(db, account_id) != content["revision"]:
                    raise MethodError("Credentials changed during linking")
                if content["phase"] == "authorize":
                    if not existing or existing[0] != account_id or subject != content["subject"]:
                        raise MethodError("Fresh authentication identity changed")
                    db.execute(
                        "UPDATE sessions SET step_up_until=? WHERE token=?",
                        (int(time.time()) + 120, bytes.fromhex(hashed(token))),
                    )
                    return token, True, "/settings?tab=passkeys"
                if existing and existing[0] != account_id:
                    raise MethodError("Identity is already linked")
                if not existing:
                    db.execute(
                        "INSERT INTO external_identities VALUES (?, ?, ?)", (issuer, subject, account_id)
                    )
                    self.changed_credentials(db, account_id)
                return token, True, "/settings?tab=passkeys"
            if content["phase"] == "setup":
                if db.execute("SELECT 1 FROM accounts WHERE id='owner'").fetchone() or existing:
                    raise MethodError("Owner or identity already configured")
                db.execute(
                    "INSERT INTO accounts VALUES ('owner', ?, 'Owner', NULL)", (secrets.token_bytes(32),)
                )
                db.execute("INSERT INTO external_identities VALUES (?, ?, 'owner')", (issuer, subject))
                self.changed_credentials(db, "owner")
                return self.new_session(db, "owner"), False, "/"
            if not existing or not db.execute("SELECT 1 FROM accounts WHERE id=?", (existing[0],)).fetchone():
                raise MethodError("External identity is not linked")
            return self.new_session(db, existing[0]), False, content["next"]

    def remove_method(self, kind, token):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            account_id = self.consume_step_up(db, token)
            # Always retain a local recovery method, even when the provider is unavailable.
            if kind == "password":
                if not db.execute("SELECT 1 FROM passkeys WHERE account_id=?", (account_id,)).fetchone():
                    raise MethodError("Keep a local recovery method")
                db.execute("DELETE FROM password_credentials WHERE account_id=?", (account_id,))
                db.execute(
                    "DELETE FROM sessions WHERE account_id=? AND token!=?",
                    (account_id, bytes.fromhex(hashed(token))),
                )
            elif kind == "oidc":
                if not db.execute("SELECT 1 FROM passkeys WHERE account_id=?", (account_id,)).fetchone() and (
                    not self.password_enabled
                    or not db.execute(
                        "SELECT 1 FROM password_credentials WHERE account_id=?", (account_id,)
                    ).fetchone()
                ):
                    raise MethodError("Keep a usable sign-in method")
                db.execute("DELETE FROM external_identities WHERE account_id=?", (account_id,))
                db.execute(
                    "DELETE FROM sessions WHERE account_id=? AND token!=?",
                    (account_id, bytes.fromhex(hashed(token))),
                )
            else:
                raise MethodError("Unknown method")
            self.changed_credentials(db, account_id)

    def method_cookie(self, state):
        return ("__Host-" if self.secure else "") + "hitradar-flow-" + state

    def login_response(self, token):
        response = jsonify(ok=True)
        response.set_cookie(
            self.cookie, token, max_age=86400, path="/", httponly=True, secure=self.secure, samesite="Strict"
        )
        return response

    def register_method_routes(self, app):
        async def payload():
            if request.content_length and request.content_length > 8192:
                abort(413)
            data = await request.get_json()
            if not isinstance(data, dict):
                abort(400)
            # Persistent, cross-worker global and source budgets. Never trust forwarded IPs.
            for bucket in ("all", "source:" + hashed(request.remote_addr or "unknown")):
                if not await finish_thread(self.limit_method, bucket):
                    abort(429)
            if isinstance(data.get("username"), str) and not await finish_thread(
                self.limit_method, "username:" + hashed(data["username"])
            ):
                abort(429)
            return data

        @app.get("/api/auth/methods")
        async def methods():
            return jsonify(password=self.password_enabled, oidc=bool(self.oidc))

        @app.post("/api/auth/setup/gate")
        async def setup_gate():
            data = await payload()
            state, browser, config = await finish_thread(self.setup_grant, data.get("code"))
            response = jsonify(ok=True, state=state, configuration=config)
            response.set_cookie(
                self.method_cookie(state),
                browser,
                max_age=AGE,
                httponly=True,
                secure=self.secure,
                samesite="Strict",
            )
            return response

        @app.post("/api/auth/oidc/configuration")
        async def oidc_configuration():
            await payload()
            await self.require_account(owner=True)
            with closing(self.connect()) as db:
                if self.session_row(db, request.cookies.get(self.cookie), fresh=True) != "owner":
                    abort(403)
            return jsonify(self.public_oidc_configuration())

        @app.post("/api/auth/oidc/configure")
        async def oidc_configure():
            data = await payload()
            state = data.get("state", "")
            if not isinstance(state, str):
                abort(400)
            try:
                config = await finish_thread(
                    self.configure_oidc,
                    data,
                    request.cookies.get(self.cookie),
                    request.cookies.get(self.method_cookie(state)),
                )
            except SetupError:
                return jsonify(error="setup_bad_code"), 401
            except MethodError:
                return jsonify(error="provider_configuration_failed"), 400
            return jsonify(config)

        @app.post("/api/auth/methods/password-enabled")
        async def password_enabled():
            await self.require_account(owner=True)
            data = await payload()
            try:
                await finish_thread(
                    self.set_password_enabled, data.get("enabled"), request.cookies.get(self.cookie)
                )
            except MethodError:
                return jsonify(error="remaining_method_required"), 409
            return jsonify(ok=True)

        @app.post("/api/auth/password/begin")
        async def password_begin():
            data = await payload()
            state, browser, secret, uri = await finish_thread(
                self.password_begin, data, request.cookies.get(self.cookie)
            )
            qr = await finish_thread(totp_qr_data_uri, uri)
            response = jsonify(state=state, secret=secret, uri=uri, qr=qr)
            response.set_cookie(
                self.method_cookie(state),
                browser,
                max_age=AGE,
                httponly=True,
                secure=self.secure,
                samesite="Strict",
            )
            return response

        @app.post("/api/auth/password/finish")
        async def password_finish():
            data = await payload()
            state = data.get("state", "")
            if not isinstance(state, str):
                abort(400)
            try:
                token = await finish_thread(
                    self.password_finish,
                    state,
                    request.cookies.get(self.method_cookie(state)),
                    data.get("otp"),
                    request.cookies.get(self.cookie),
                )
            except sqlite3.IntegrityError:
                return jsonify(error="authentication_failed"), 409
            response = self.login_response(token)
            response.delete_cookie(
                self.method_cookie(state), secure=self.secure, httponly=True, samesite="Strict"
            )
            return response

        @app.post("/api/auth/password/<any(login,authorize):phase>")
        async def password_login(phase):
            data = await payload()
            token = await finish_thread(
                self.password_login, data, request.cookies.get(self.cookie), authorize=phase == "authorize"
            )
            return jsonify(ok=True) if phase == "authorize" else self.login_response(token)

        @app.post("/api/auth/oidc/start")
        async def oidc_start():
            data = await payload()
            try:
                state, browser, url = await finish_thread(
                    self.oidc_begin,
                    data.get("phase"),
                    request.cookies.get(self.cookie),
                    data.get("next"),
                    data.get("code"),
                )
            except SetupError:
                return jsonify(error="setup_bad_code"), 401
            except AuthlibBaseError, JoseError, KeyError, TypeError, ValueError, requests.RequestException:
                return jsonify(error="provider_unavailable"), 503
            response = jsonify(url=url)
            response.set_cookie(
                self.method_cookie(state),
                browser,
                max_age=AGE,
                httponly=True,
                secure=self.secure,
                samesite="Lax",
            )
            return response

        @app.get("/api/auth/oidc/callback")
        async def oidc_callback():
            # A same-origin fetch restores the existing Strict session cookie for linking.
            # The page removes the query before exchange and contains no interpolated tokens.
            if not self.oidc:
                abort(404)
            return await render_template("oidc_callback.html")

        @app.post("/api/auth/oidc/finish")
        async def oidc_finish():
            data = await payload()
            state = data.get("state", "")
            if not isinstance(state, str):
                abort(400)
            try:
                token, linked, next_path = await finish_thread(
                    self.oidc_finish,
                    state,
                    request.cookies.get(self.method_cookie(state)),
                    data.get("code"),
                    request.cookies.get(self.cookie),
                )
            except (
                AuthlibBaseError,
                JoseError,
                KeyError,
                TypeError,
                ValueError,
                requests.RequestException,
                sqlite3.IntegrityError,
            ):
                return jsonify(error="authentication_failed"), 401
            response = jsonify(ok=True, linked=linked, next=next_path)
            if not linked:
                response.set_cookie(
                    self.cookie,
                    token,
                    max_age=86400,
                    path="/",
                    httponly=True,
                    secure=self.secure,
                    samesite="Strict",
                )
            response.delete_cookie(
                self.method_cookie(state), secure=self.secure, httponly=True, samesite="Lax"
            )
            return response

        @app.post("/api/auth/methods/<any(password,oidc):kind>/remove")
        async def remove_method(kind):
            await payload()
            await finish_thread(self.remove_method, kind, request.cookies.get(self.cookie))
            return jsonify(ok=True)

        @app.errorhandler(MethodError)
        async def method_error(error):
            # Never expose library responses, identifiers, codes or credential material.
            return jsonify(error="authentication_failed"), 401

        @app.errorhandler(SetupError)
        async def setup_error(error):
            return jsonify(error="setup_bad_code"), 401

        @app.errorhandler(InvalidToken)
        async def invalid_secret(error):
            return jsonify(error="authentication_failed"), 401
