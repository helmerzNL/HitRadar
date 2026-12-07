import hashlib
import hmac
import io
import json
import secrets
import sqlite3
import time
from contextlib import closing

from PIL import Image, ImageOps, UnidentifiedImageError
from quart import Response, abort, jsonify, request
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from auth_methods import Methods
from backups import finish_thread

SESSION_AGE = 86400
CHALLENGE_AGE = 300
OWNER = "owner"
AVATAR_LIMIT = 512 * 1024


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def label(value):
    if isinstance(value, str) and 1 <= len(value.strip()) <= 60 and value.strip().isprintable():
        return value.strip()
    return None


def image_bytes(raw, *, transparent=False):
    if not raw or len(raw) > AVATAR_LIMIT:
        raise ValueError("Invalid image length")
    with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
        if image.width * image.height > 8_000_000:
            raise ValueError("Image too large")
        resized = ImageOps.exif_transpose(image).convert("RGBA" if transparent else "RGB")
        resized.thumbnail((192, 192))
        target = io.BytesIO()
        resized.save(target, "WEBP")
        return target.getvalue()


def avatar_bytes(raw):
    return image_bytes(raw)


class Auth(Methods):
    def __init__(self, path, origin, rp_id, setup_code):
        if setup_code and (len(setup_code) < 32 or not setup_code.isascii() or not setup_code.isprintable()):
            raise RuntimeError("Generate a random HITRADAR_SETUP_CODE of at least 32 characters.")
        self.path = path
        self.origin = origin
        self.rp_id = rp_id
        self.setup_hash = digest(setup_code) if setup_code else None
        self.secure = origin.startswith("https://")
        self.cookie = "__Host-hitradar" if self.secure else "hitradar-local"

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def initialize(self):
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY, handle BLOB NOT NULL UNIQUE,
                    name TEXT NOT NULL, avatar BLOB
                );
                CREATE TABLE IF NOT EXISTS passkeys (
                    credential BLOB PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    public_key BLOB NOT NULL, sign_count INTEGER NOT NULL, name TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS passkeys_account ON passkeys(account_id);
                CREATE TABLE IF NOT EXISTS invites (
                    code TEXT PRIMARY KEY, name TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS challenges (
                    ticket TEXT PRIMARY KEY, phase TEXT NOT NULL, challenge BLOB NOT NULL, expires INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS challenges_expiry ON challenges(expires);
                CREATE TABLE IF NOT EXISTS sessions (token BLOB PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);
                CREATE TABLE IF NOT EXISTS setup_limit (minute INTEGER PRIMARY KEY, attempts INTEGER NOT NULL);
            """)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if "account_id" not in {row[1] for row in db.execute("PRAGMA table_info(sessions)")}:
                    db.execute("ALTER TABLE sessions ADD COLUMN account_id TEXT NOT NULL DEFAULT 'owner'")
                if "step_up_until" not in {row[1] for row in db.execute("PRAGMA table_info(sessions)")}:
                    db.execute("ALTER TABLE sessions ADD COLUMN step_up_until INTEGER NOT NULL DEFAULT 0")
                challenge_columns = {row[1] for row in db.execute("PRAGMA table_info(challenges)")}
                if "context" not in challenge_columns:
                    db.execute("ALTER TABLE challenges ADD COLUMN context TEXT NOT NULL DEFAULT ''")
                    db.execute("ALTER TABLE challenges ADD COLUMN handle BLOB")
                    db.execute("ALTER TABLE challenges ADD COLUMN name TEXT NOT NULL DEFAULT ''")
                    db.execute("DELETE FROM challenges")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner'").fetchone():
                    legacy = db.execute(
                        "SELECT credential, public_key, sign_count FROM owner WHERE singleton=1"
                    ).fetchone()
                    if legacy:
                        db.execute(
                            "INSERT INTO accounts VALUES (?, ?, ?, NULL)",
                            (OWNER, secrets.token_bytes(32), "Owner"),
                        )
                        db.execute(
                            "INSERT INTO passkeys VALUES (?, ?, ?, ?, ?)",
                            (legacy[0], OWNER, *legacy[1:], "Passkey"),
                        )
                    db.execute("DROP TABLE owner")
                db.execute("CREATE INDEX IF NOT EXISTS sessions_account ON sessions(account_id)")
        self.initialize_methods()

    def owner(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM accounts WHERE id = ?", (OWNER,)).fetchone()

    def account_for_token(self, token):
        if not token or len(token) != 43:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT accounts.id, name, avatar IS NOT NULL FROM sessions JOIN accounts ON accounts.id = sessions.account_id "
                "WHERE token = ? AND expires > ?",
                (digest(token), int(time.time())),
            ).fetchone()
        return (
            {"id": row[0], "name": row[1], "avatar": bool(row[2]), "owner": row[0] == OWNER} if row else None
        )

    def session_valid(self, token):
        return self.account_for_token(token) is not None

    async def signed_in(self):
        return await finish_thread(self.session_valid, request.cookies.get(self.cookie))

    async def account(self):
        return await finish_thread(self.account_for_token, request.cookies.get(self.cookie))

    async def require_account(self, *, owner=False):
        account = await self.account()
        if not account:
            abort(401)
        if owner and not account["owner"]:
            abort(403)
        return account

    def issue(self, phase, code, name=None, token=None):
        context, handle, excludes = "", None, []
        if phase == "setup":
            if self.owner() or not self.setup_hash:
                return 409, "setup_unavailable"
            if not isinstance(code, str) or not hmac.compare_digest(self.setup_hash, digest(code)):
                return 401, "bad_code"
            name, display, handle = "Passkey", "Owner", secrets.token_bytes(32)
        elif phase == "invite":
            if not isinstance(code, str) or len(code) != 43:
                return 401, "bad_code"
            context = digest(code).hex()
            with closing(self.connect()) as db:
                invite = db.execute(
                    "SELECT name FROM invites WHERE code = ? AND expires > ?", (context, int(time.time()))
                ).fetchone()
            if not invite:
                return 401, "bad_code"
            name, display, handle = label(name) or "Passkey", invite[0], secrets.token_bytes(32)
        elif phase in {"add", "authorize"}:
            account = self.account_for_token(token)
            name = label(name)
            if not account or (phase == "add" and not name):
                return 400, "invalid_passkey"
            context, display = digest(token).hex(), account["name"]
            with closing(self.connect()) as db:
                if (
                    phase == "add"
                    and not db.execute(
                        "SELECT 1 FROM sessions WHERE token = ? AND step_up_until > ?",
                        (digest(token), int(time.time())),
                    ).fetchone()
                ):
                    return 403, "invalid_passkey"
                row = db.execute("SELECT handle FROM accounts WHERE id = ?", (account["id"],)).fetchone()
                if not row:
                    return 401, "invalid_passkey"
                handle = row[0]
                excludes = [
                    PublicKeyCredentialDescriptor(id=row[0])
                    for row in db.execute(
                        "SELECT credential FROM passkeys WHERE account_id = ?", (account["id"],)
                    )
                ]
        if phase in {"login", "authorize"}:
            if not self.owner():
                return 409, "setup_required"
            name = None
            options = generate_authentication_options(
                rp_id=self.rp_id,
                user_verification=UserVerificationRequirement.REQUIRED,
                allow_credentials=excludes if phase == "authorize" else None,
            )
        else:
            options = generate_registration_options(
                rp_id=self.rp_id,
                rp_name="HitRadar",
                user_name=handle.hex(),
                user_id=handle,
                user_display_name=display,
                exclude_credentials=excludes,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED,
                    user_verification=UserVerificationRequirement.REQUIRED,
                ),
            )
        now = int(time.time())
        ticket = secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM challenges WHERE expires <= ?", (now,))
            if db.execute("SELECT COUNT(*) FROM challenges").fetchone()[0] >= 100:
                return 429, "try_again"
            db.execute(
                "INSERT INTO challenges(ticket, phase, challenge, expires, context, handle, name) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ticket, phase, options.challenge, now + CHALLENGE_AGE, context, handle, name or ""),
            )
        return 200, {"ticket": ticket, "options": json.loads(options_to_json(options))}

    def reserve_setup(self):
        minute = int(time.time()) // 60
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM setup_limit WHERE minute < ?", (minute,))
            return (
                db.execute(
                    "INSERT INTO setup_limit VALUES (?, 1) ON CONFLICT(minute) DO UPDATE "
                    "SET attempts = attempts + 1 WHERE attempts < 10 RETURNING attempts",
                    (minute,),
                ).fetchone()
                is not None
            )

    def finish(self, phase, ticket, credential, session=None):
        context = digest(session).hex() if phase in {"add", "authorize"} and session else ""
        with closing(self.connect()) as db, db:
            row = db.execute(
                "DELETE FROM challenges WHERE ticket = ? AND phase = ? AND expires > ? "
                "AND (phase NOT IN ('add', 'authorize') OR context = ?) RETURNING challenge, context, handle, name",
                (ticket, phase, int(time.time()), context),
            ).fetchone()
        if not row:
            return None
        verification = {
            "credential": credential,
            "expected_challenge": row[0],
            "expected_origin": self.origin,
            "expected_rp_id": self.rp_id,
            "require_user_verification": True,
        }
        try:
            if phase not in {"login", "authorize"}:
                verified = verify_registration_response(**verification)
            else:
                cred_id = base64url_to_bytes(credential.get("id", ""))
                with closing(self.connect()) as db:
                    passkey = db.execute(
                        "SELECT account_id, public_key, sign_count FROM passkeys WHERE credential = ?",
                        (cred_id,),
                    ).fetchone()
                if not passkey:
                    return None
                verified = verify_authentication_response(
                    **verification, credential_public_key=passkey[1], credential_current_sign_count=passkey[2]
                )
        except WebAuthnException, ValueError, TypeError:
            return None
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if phase in {"login", "authorize"}:
                account_id = passkey[0]
                if (
                    phase == "authorize"
                    and not db.execute(
                        "UPDATE sessions SET step_up_until = ? WHERE token = ? AND account_id = ? AND expires > ? RETURNING token",
                        (now + 120, digest(session), account_id, now),
                    ).fetchone()
                ):
                    return None
                result = db.execute(
                    "UPDATE passkeys SET sign_count = ? WHERE credential = ? AND sign_count = ?",
                    (verified.new_sign_count, cred_id, passkey[2]),
                )
                if result.rowcount != 1:
                    db.rollback()
                    return None
                if phase == "authorize":
                    return session
            else:
                if db.execute(
                    "SELECT 1 FROM passkeys WHERE credential = ?", (verified.credential_id,)
                ).fetchone():
                    return None
                if phase == "add":
                    existing = db.execute(
                        "SELECT id FROM sessions JOIN accounts ON id = account_id "
                        "WHERE token = ? AND expires > ? AND step_up_until > ? AND handle = ?",
                        (digest(session), now, now, row[2]),
                    ).fetchone()
                    if not existing:
                        return None
                    db.execute("UPDATE sessions SET step_up_until = 0 WHERE token = ?", (digest(session),))
                    account_id = existing[0]
                elif phase == "setup":
                    account_id = OWNER
                    if db.execute("SELECT 1 FROM accounts WHERE id = ?", (OWNER,)).fetchone():
                        return None
                    db.execute("INSERT INTO accounts VALUES (?, ?, ?, NULL)", (OWNER, row[2], "Owner"))
                else:
                    invite = db.execute(
                        "DELETE FROM invites WHERE code = ? AND expires > ? RETURNING name", (row[1], now)
                    ).fetchone()
                    if not invite:
                        return None
                    account_id = secrets.token_hex(16)
                    db.execute("INSERT INTO accounts VALUES (?, ?, ?, NULL)", (account_id, row[2], invite[0]))
                db.execute(
                    "INSERT INTO passkeys VALUES (?, ?, ?, ?, ?)",
                    (
                        verified.credential_id,
                        account_id,
                        verified.credential_public_key,
                        verified.sign_count,
                        row[3],
                    ),
                )
                if phase == "add":
                    return session
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO sessions(token, expires, account_id) VALUES (?, ?, ?)",
                (digest(token), now + SESSION_AGE, account_id),
            )
        return token

    def revoke(self, token):
        if token:
            with closing(self.connect()) as db, db:
                db.execute("DELETE FROM sessions WHERE token = ?", (digest(token),))

    def settings(self, account_id, session=None):
        with closing(self.connect()) as db:
            keys = [
                row[0]
                for row in db.execute(
                    "SELECT name FROM passkeys WHERE account_id = ? ORDER BY name", (account_id,)
                )
            ]
            password = db.execute(
                "SELECT username FROM password_credentials WHERE account_id=?", (account_id,)
            ).fetchone()
            result = {
                "owner": account_id == OWNER,
                "keys": keys,
                "password": bool(password),
                "username": password[0] if password else "",
                "password_enabled": self.password_enabled,
                "oidc_enabled": bool(self.oidc),
                "step_up": bool(
                    db.execute(
                        "SELECT 1 FROM sessions WHERE token=? AND account_id=? AND expires>? "
                        "AND step_up_until>?",
                        (digest(session), account_id, int(time.time()), int(time.time())),
                    ).fetchone()
                )
                if session
                else False,
                "oidc_linked": bool(
                    db.execute(
                        "SELECT 1 FROM external_identities WHERE account_id=?", (account_id,)
                    ).fetchone()
                ),
            }
            if account_id == OWNER:
                result["users"] = [
                    {"id": row[0], "name": row[1]}
                    for row in db.execute("SELECT id, name FROM accounts ORDER BY id != 'owner', name, id")
                ]
                result["invites"] = [
                    {"id": row[0], "name": row[1]}
                    for row in db.execute(
                        "SELECT code, name FROM invites WHERE expires > ? ORDER BY expires",
                        (int(time.time()),),
                    )
                ]
            return result

    def update_profile(self, account_id, name):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE accounts SET name = ? WHERE id = ?", (name, account_id))

    def photo(self, account_id, *, change=False, raw=None):
        if change:
            converted = avatar_bytes(raw) if raw is not None else None
            with closing(self.connect()) as db, db:
                db.execute("UPDATE accounts SET avatar = ? WHERE id = ?", (converted, account_id))
            return None
        with closing(self.connect()) as db:
            row = db.execute("SELECT avatar FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return row[0] if row else None

    def invite(self, name):
        code = secrets.token_urlsafe(32)
        now = int(time.time())
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM invites WHERE expires <= ?", (now,))
            db.execute("INSERT INTO invites VALUES (?, ?, ?)", (digest(code).hex(), name, now + 86400))
        return f"{self.origin}/?join=1#invite={code}"

    def remove_user(self, account_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sessions WHERE account_id = ? AND account_id != ?", (account_id, OWNER))
            return (
                db.execute("DELETE FROM accounts WHERE id = ? AND id != ?", (account_id, OWNER)).rowcount == 1
            )

    def cancel_invite(self, invite_id):
        with closing(self.connect()) as db, db:
            return db.execute("DELETE FROM invites WHERE code = ?", (invite_id,)).rowcount == 1

    def register_routes(self, app):
        self.register_method_routes(app)

        @app.before_request
        async def require_origin():
            if (
                request.path.startswith("/api/auth/")
                and request.method == "POST"
                and request.headers.get("Origin") != self.origin
            ):
                abort(403)

        @app.after_request
        async def prevent_auth_cache(response):
            if request.path == "/" or request.path.startswith("/api/auth/"):
                response.headers["Cache-Control"] = "no-store"
                response.headers["Referrer-Policy"] = "no-referrer"
            return response

        @app.post("/api/auth/<any(setup,login,invite,add,authorize):phase>/options")
        async def options(phase):
            payload = await request.get_json()
            if not isinstance(payload, dict):
                abort(400)
            if phase in {"add", "authorize"}:
                await self.require_account()
            if phase in {"setup", "invite"} and not await finish_thread(self.reserve_setup):
                return jsonify(error="try_again"), 429
            status, result = await finish_thread(
                self.issue, phase, payload.get("code"), payload.get("name"), request.cookies.get(self.cookie)
            )
            return (jsonify(result) if status == 200 else jsonify(error=result)), status

        @app.post("/api/auth/<any(setup,login,invite,add,authorize):phase>/verify")
        async def verify(phase):
            payload = await request.get_json()
            if not isinstance(payload, dict):
                abort(400)
            ticket, credential = payload.get("ticket"), payload.get("credential")
            if not isinstance(ticket, str) or len(ticket) != 43 or not isinstance(credential, dict):
                abort(400)
            if phase in {"add", "authorize"}:
                await self.require_account()
            token = await finish_thread(
                self.finish, phase, ticket, credential, request.cookies.get(self.cookie)
            )
            if not token:
                app.logger.info("Rejected a WebAuthn %s response", phase)
                return jsonify(error="invalid_passkey"), 401
            response = jsonify(ok=True)
            if phase in {"add", "authorize"}:
                return response
            response.set_cookie(
                self.cookie,
                token,
                max_age=SESSION_AGE,
                path="/",
                httponly=True,
                secure=self.secure,
                samesite="Strict",
            )
            return response

        @app.get("/api/auth/settings")
        async def settings():
            account = await self.require_account()
            return jsonify(
                await finish_thread(self.settings, account["id"], request.cookies.get(self.cookie))
            )

        @app.post("/api/auth/profile")
        async def profile():
            account = await self.require_account()
            payload = await request.get_json()
            name = label(payload.get("name")) if isinstance(payload, dict) else None
            if not name:
                abort(400)
            await finish_thread(self.update_profile, account["id"], name)
            return jsonify(ok=True)

        @app.get("/api/auth/avatar")
        async def photo():
            account = await self.require_account()
            image = await finish_thread(self.photo, account["id"])
            return Response(image, mimetype="image/webp") if image else abort(404)

        @app.post("/api/auth/avatar")
        async def change_photo():
            account = await self.require_account()
            raw = await request.get_data()
            try:
                if len(raw) > AVATAR_LIMIT:
                    abort(413)
                await finish_thread(self.photo, account["id"], change=True, raw=raw or None)
            except UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError:
                abort(400)
            return jsonify(ok=True)

        @app.post("/api/auth/invites")
        async def invite():
            await self.require_account(owner=True)
            data = await request.get_json()
            name = label(data.get("name")) if isinstance(data, dict) else None
            if not name:
                abort(400)
            return jsonify(url=await finish_thread(self.invite, name))

        @app.post("/api/auth/<any(users,invites):kind>/<identifier>/remove")
        async def remove(kind, identifier):
            await self.require_account(owner=True)
            handler = self.remove_user if kind == "users" else self.cancel_invite
            if not await finish_thread(handler, identifier):
                abort(404)
            return jsonify(ok=True)

        @app.post("/api/auth/logout")
        async def logout():
            await finish_thread(self.revoke, request.cookies.get(self.cookie))
            response = jsonify(ok=True)
            response.delete_cookie(
                self.cookie, path="/", secure=self.secure, httponly=True, samesite="Strict"
            )
            return response
