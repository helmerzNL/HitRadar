import asyncio
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import closing

from quart import abort, jsonify, request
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
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

SESSION_AGE = 86400
CHALLENGE_AGE = 300


def digest(value):
    return hashlib.sha256(value.encode()).digest()


class Auth:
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
        return sqlite3.connect(self.path, timeout=3)

    def initialize(self):
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS owner (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    credential BLOB NOT NULL, public_key BLOB NOT NULL, sign_count INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS challenges (
                    ticket TEXT PRIMARY KEY, phase TEXT NOT NULL, challenge BLOB NOT NULL, expires INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS challenges_expiry ON challenges(expires);
                CREATE TABLE IF NOT EXISTS sessions (token BLOB PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);
                CREATE TABLE IF NOT EXISTS setup_limit (minute INTEGER PRIMARY KEY, attempts INTEGER NOT NULL);
            """)

    def owner(self):
        with closing(self.connect()) as db:
            return db.execute(
                "SELECT credential, public_key, sign_count FROM owner WHERE singleton = 1"
            ).fetchone()

    def session_valid(self, token):
        if not token or len(token) != 43:
            return False
        with closing(self.connect()) as db:
            return (
                db.execute(
                    "SELECT 1 FROM sessions WHERE token = ? AND expires > ?",
                    (digest(token), int(time.time())),
                ).fetchone()
                is not None
            )

    async def signed_in(self):
        return await asyncio.to_thread(self.session_valid, request.cookies.get(self.cookie))

    def issue(self, phase, code):
        if phase == "setup":
            if self.owner() or not self.setup_hash:
                return 409, "setup_unavailable"
            if not isinstance(code, str) or not hmac.compare_digest(self.setup_hash, digest(code)):
                return 401, "bad_code"
            options = generate_registration_options(
                rp_id=self.rp_id,
                rp_name="HitRadar",
                user_name="owner",
                user_display_name="HitRadar owner",
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED,
                    user_verification=UserVerificationRequirement.REQUIRED,
                ),
            )
        else:
            if not self.owner():
                return 409, "setup_required"
            options = generate_authentication_options(
                rp_id=self.rp_id, user_verification=UserVerificationRequirement.REQUIRED
            )
        now = int(time.time())
        ticket = secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM challenges WHERE expires <= ?", (now,))
            if db.execute("SELECT COUNT(*) FROM challenges").fetchone()[0] >= 100:
                return 429, "try_again"
            db.execute(
                "INSERT INTO challenges VALUES (?, ?, ?, ?)",
                (ticket, phase, options.challenge, now + CHALLENGE_AGE),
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

    def finish(self, phase, ticket, credential):
        with closing(self.connect()) as db, db:
            row = db.execute(
                "DELETE FROM challenges WHERE ticket = ? AND phase = ? AND expires > ? RETURNING challenge",
                (ticket, phase, int(time.time())),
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
            if phase == "setup":
                verified = verify_registration_response(**verification)
            else:
                owner = self.owner()
                if not owner or base64url_to_bytes(credential.get("id", "")) != owner[0]:
                    return None
                verified = verify_authentication_response(
                    **verification, credential_public_key=owner[1], credential_current_sign_count=owner[2]
                )
        except WebAuthnException, ValueError, TypeError:
            return None
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with closing(self.connect()) as db, db:
            if phase == "setup":
                result = db.execute(
                    "INSERT OR IGNORE INTO owner VALUES (1, ?, ?, ?)",
                    (verified.credential_id, verified.credential_public_key, verified.sign_count),
                )
            else:
                result = db.execute(
                    "UPDATE owner SET sign_count = ? WHERE singleton = 1 AND credential = ? AND sign_count = ?",
                    (verified.new_sign_count, owner[0], owner[2]),
                )
            if result.rowcount != 1:
                return None
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?)", (digest(token), now + SESSION_AGE))
        return token

    def revoke(self, token):
        if token:
            with closing(self.connect()) as db, db:
                db.execute("DELETE FROM sessions WHERE token = ?", (digest(token),))

    def register_routes(self, app):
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
            return response

        @app.post("/api/auth/<any(setup,login):phase>/options")
        async def options(phase):
            payload = await request.get_json()
            if not isinstance(payload, dict):
                abort(400)
            if phase == "setup" and not await asyncio.to_thread(self.reserve_setup):
                return jsonify(error="try_again"), 429
            status, result = await asyncio.to_thread(self.issue, phase, payload.get("code"))
            return (jsonify(result) if status == 200 else jsonify(error=result)), status

        @app.post("/api/auth/<any(setup,login):phase>/verify")
        async def verify(phase):
            payload = await request.get_json()
            if not isinstance(payload, dict):
                abort(400)
            ticket, credential = payload.get("ticket"), payload.get("credential")
            if not isinstance(ticket, str) or len(ticket) != 43 or not isinstance(credential, dict):
                abort(400)
            token = await asyncio.to_thread(self.finish, phase, ticket, credential)
            if not token:
                app.logger.info("Rejected a WebAuthn %s response", phase)
                return jsonify(error="invalid_passkey"), 401
            response = jsonify(ok=True)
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

        @app.post("/api/auth/logout")
        async def logout():
            await asyncio.to_thread(self.revoke, request.cookies.get(self.cookie))
            response = jsonify(ok=True)
            response.delete_cookie(
                self.cookie, path="/", secure=self.secure, httponly=True, samesite="Strict"
            )
            return response
