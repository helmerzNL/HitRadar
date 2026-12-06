import asyncio
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pyotp
import pytest
import requests
import segno
from authlib.common.errors import AuthlibBaseError
from cryptography.fernet import Fernet
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import RSAKey

import app
import auth
from auth_methods import PASSWORDS, BoundedOAuth, MethodError, totp_qr_data_uri
from backups import BackupProblem, Backups
from oauth import OAuth

ORIGIN = "https://hitradar.example"
ISSUER = "https://identity.example"
SETUP = "test-only-owner-setup-" * 3
PASSWORD = "test-only-passphrase-with-entropy"


@pytest.mark.parametrize("username", ["owner-user", "a" * 64])
def test_totp_qr_encodes_the_provisioning_uri_locally(username, monkeypatch):
    secret = pyotp.random_base32()
    uri = pyotp.TOTP(secret).provisioning_uri(username, issuer_name="HitRadar")
    make = segno.make
    encoded = []

    def capture(content, **options):
        encoded.append(content)
        assert options == {"error": "m"}
        return make(content, **options)

    monkeypatch.setattr("auth_methods.segno.make", capture)
    image = totp_qr_data_uri(uri)
    assert encoded == [uri]
    assert image.startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(image.split(",", 1)[1]).decode()
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in svg
    assert "<path" in svg
    assert "#000" in svg and "#fff" in svg
    assert "<script" not in svg and "href=" not in svg


@pytest.fixture
def store(tmp_path, monkeypatch):
    clock = [1_000_000]
    monkeypatch.setattr("auth_methods.time.time", lambda: clock[0])
    monkeypatch.setattr(pyotp.TOTP, "now", lambda self: self.at(clock[0]))
    monkeypatch.delenv("HITRADAR_AUTH_KEY", raising=False)
    monkeypatch.delenv("HITRADAR_PASSWORD_ENABLED", raising=False)
    monkeypatch.setenv("HITRADAR_OIDC_ENABLED", "true")
    monkeypatch.setenv("HITRADAR_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("HITRADAR_OIDC_CLIENT_ID", "hitradar")
    instance = auth.Auth(tmp_path / "auth.sqlite3", ORIGIN, "hitradar.example", SETUP)
    instance.initialize()
    instance.clock = clock
    return instance


def enroll(store, *, phase="setup", code=SETUP, username="owner-user", token=None):
    state, browser, secret, _ = store.password_begin(
        {"phase": phase, "code": code, "username": username, "password": PASSWORD}, token
    )
    session = store.password_finish(state, browser, pyotp.TOTP(secret).now(), token)
    return session, secret


def credentials(store, secret):
    store.clock[0] += 30
    return {"username": "owner-user", "password": PASSWORD, "otp": pyotp.TOTP(secret).now()}


def fresh(store, token):
    with closing(store.connect()) as db, db:
        db.execute("UPDATE sessions SET step_up_until=?", (store.clock[0] + 120,))


def metadata():
    return {
        "issuer": ISSUER,
        "authorization_endpoint": ISSUER + "/authorize",
        "token_endpoint": ISSUER + "/token",
        "jwks_uri": ISSUER + "/jwks",
        "code_challenge_methods_supported": ["S256"],
        "response_types_supported": ["code"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }


@pytest.fixture
def signing_key():
    return RSAKey.generate_key(2048, parameters={"kid": "test-key"})


def claims(store, **extra):
    return {
        "iss": ISSUER,
        "sub": "subject",
        "aud": "hitradar",
        "nonce": "nonce",
        "iat": store.clock[0],
        "exp": store.clock[0] + 300,
        **extra,
    }


def verify(store, key, body, **extra):
    return store.verify_id_token(
        jwt.encode({"alg": "RS256", "kid": "test-key"}, body, key),
        {"keys": [key.as_dict(private=False)]},
        "nonce",
        extra.get("access_token", "access-token"),
    )


def test_password_requires_verified_mfa_and_encrypts_secrets(store):
    state, browser, secret, uri = store.password_begin(
        {"phase": "setup", "code": SETUP, "username": "owner-user", "password": PASSWORD}, None
    )
    assert uri.startswith("otpauth://totp/HitRadar:")
    assert not store.owner()
    with pytest.raises(MethodError):
        store.password_login({"username": "owner-user", "password": PASSWORD, "otp": "000000"})
    token = store.password_finish(state, browser, pyotp.TOTP(secret).now(), None)
    assert store.account_for_token(token)["owner"]
    with closing(store.connect()) as db:
        persisted = "\n".join(db.iterdump())
        password_hash = db.execute("SELECT password_hash FROM password_credentials").fetchone()[0]
    assert PASSWORD not in persisted and secret not in persisted
    assert password_hash.startswith("$argon2id$")
    assert PASSWORDS.verify(password_hash, PASSWORD)
    assert not store.settings("owner")["keys"]
    with pytest.raises(MethodError):
        store.password_login(
            {"username": "owner-user", "password": PASSWORD, "otp": pyotp.TOTP(secret).now()}
        )
    payload = credentials(store, secret)
    token2 = store.password_login(payload)
    assert token2 != token and store.session_valid(token2)
    with pytest.raises(MethodError):
        store.password_login(payload)


@pytest.mark.parametrize(
    "change",
    [
        {"password": "wrong"},
        {"otp": "wrong"},
        {"otp": 123456},
        {"username": "unknown-user"},
        {"username": []},
        {"password": "x" * 257},
    ],
)
def test_password_rejects_invalid_credentials_without_session(store, change):
    _, secret = enroll(store)
    payload = {**credentials(store, secret), **change}
    with pytest.raises(MethodError):
        store.password_login(payload)


def test_totp_replay_is_atomic_across_workers(store):
    _, secret = enroll(store)
    payload = credentials(store, secret)

    def login():
        try:
            return store.password_login(payload)
        except MethodError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: login(), range(2)))
    assert sum(result is not None for result in results) == 1


def test_enrollment_consumption_browser_binding_and_expiry(store):
    payload = {"phase": "setup", "code": SETUP, "username": "owner-user", "password": PASSWORD}
    state, browser, secret, _ = store.password_begin(payload, None)
    with pytest.raises(MethodError):
        store.password_finish(state, "wrong-browser", pyotp.TOTP(secret).now(), None)
    assert not store.owner()
    with pytest.raises(MethodError):
        store.password_finish(state, browser, "wrong", None)
    with pytest.raises(MethodError):
        store.password_finish(state, browser, pyotp.TOTP(secret).now(), None)
    state, browser, secret, _ = store.password_begin(payload, None)
    store.clock[0] += 300
    with pytest.raises(MethodError):
        store.password_finish(state, browser, pyotp.TOTP(secret).now(), None)
    assert not store.owner()


def test_invitation_and_owner_setup_policy(store):
    _, secret = enroll(store)
    with pytest.raises(MethodError):
        enroll(store)
    with pytest.raises(MethodError):
        enroll(store, phase="invite", code="a" * 43, username="member-user")
    code = store.invite("Member").split("#invite=")[1]
    member, _ = enroll(store, phase="invite", code=code, username="member-user")
    assert not store.account_for_token(member)["owner"]
    assert store.settings("owner")["invites"] == []
    with pytest.raises(MethodError):
        enroll(store, phase="invite", code=code, username="second-user")
    assert secret


def test_password_step_up_without_passkeys_rotates_sessions_on_replacement(store):
    token, secret = enroll(store)
    with pytest.raises(MethodError):
        enroll(store, phase="manage", token=token)
    assert store.password_login(credentials(store, secret), token, authorize=True) == token
    state, browser, new_secret, _ = store.password_begin(
        {"phase": "manage", "username": "owner-new", "password": PASSWORD}, token
    )
    with pytest.raises(MethodError):
        store.password_begin({"phase": "manage", "username": "owner-new", "password": PASSWORD}, token)
    new_token = store.password_finish(state, browser, pyotp.TOTP(new_secret).now(), token)
    assert not store.session_valid(token) and store.session_valid(new_token)
    fresh(store, new_token)
    with pytest.raises(MethodError):
        store.remove_method("password", new_token)
    with closing(store.connect()) as db, db:
        db.execute("INSERT INTO passkeys VALUES (?, 'owner', ?, 0, 'Recovery')", (b"key", b"public"))
    store.remove_method("password", new_token)
    assert not store.settings("owner")["password"]


def test_password_enrollment_cannot_finish_after_logout_or_session_switch(store):
    token, secret = enroll(store)
    store.password_login(credentials(store, secret), token, authorize=True)
    state, browser, new_secret, _ = store.password_begin(
        {"phase": "manage", "username": "owner-new", "password": PASSWORD}, token
    )
    store.revoke(token)
    with pytest.raises(MethodError):
        store.password_finish(state, browser, pyotp.TOTP(new_secret).now(), token)
    assert store.settings("owner")["username"] == "owner-user"


def test_removing_credentials_invalidates_pending_enrollment_and_link(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, _ = enroll(store)
    add_recovery_key(store)
    fresh(store, token)
    state, browser, pending_secret, _ = store.password_begin(
        {"phase": "manage", "username": "new-password", "password": PASSWORD}, token
    )
    fresh(store, token)
    oidc_state, oidc_browser, _ = begin_oidc(store, "link", token)
    fresh(store, token)
    store.remove_method("password", token)
    with pytest.raises(MethodError):
        store.password_finish(state, browser, pyotp.TOTP(pending_secret).now(), token)
    with pytest.raises(MethodError):
        store.oidc_finish(oidc_state, oidc_browser, "code", token)
    assert not store.settings("owner")["password"] and not store.settings("owner")["oidc_linked"]


def test_password_can_add_passkey_using_existing_step_up(store, monkeypatch):
    token, secret = enroll(store)
    assert store.issue("add", None, "Recovery", token)[0] == 403
    store.password_login(credentials(store, secret), token, authorize=True)
    status, issued = store.issue("add", None, "Recovery", token)
    assert status == 200
    monkeypatch.setattr(
        auth,
        "verify_registration_response",
        lambda **_: SimpleNamespace(credential_id=b"recovery", credential_public_key=b"public", sign_count=0),
    )
    assert store.finish("add", issued["ticket"], {}, token) == token
    assert store.settings("owner")["keys"] == ["Recovery"]


def test_oidc_signature_and_claims_with_real_library(store, signing_key):
    assert verify(store, signing_key, claims(store)) == "subject"
    access = "access-token"
    at_hash = base64.urlsafe_b64encode(hashlib.sha256(access.encode()).digest()[:16]).rstrip(b"=").decode()
    assert verify(store, signing_key, claims(store, at_hash=at_hash), access_token=access) == "subject"
    assert verify(store, signing_key, claims(store, aud=["hitradar", "other"], azp="hitradar")) == "subject"


@pytest.mark.parametrize(
    "changed",
    [
        {"iss": "https://attacker.example"},
        {"iss": ISSUER + "/"},
        {"aud": "other"},
        {"aud": ["other", "third"], "azp": "hitradar"},
        {"aud": ["hitradar", "other"]},
        {"azp": "other"},
        {"nonce": "wrong"},
        {"sub": ""},
        {"sub": 3},
        {"exp": 999_900},
        {"iat": 1_000_100},
        {"nbf": 1_000_100},
        {"at_hash": "wrong"},
        {"exp": True},
        {"iat": "1000000"},
        {"nbf": "1000000"},
    ],
)
def test_oidc_rejects_invalid_claims(store, signing_key, changed):
    with pytest.raises((MethodError, JoseError, AuthlibBaseError)):
        verify(store, signing_key, claims(store, **changed))


@pytest.mark.parametrize("missing", ["iss", "sub", "aud", "exp", "iat", "nonce"])
def test_oidc_requires_essential_claims(store, signing_key, missing):
    body = claims(store)
    body.pop(missing)
    with pytest.raises((MethodError, JoseError, AuthlibBaseError)):
        verify(store, signing_key, body)


def test_oidc_rejects_wrong_signature_and_symmetric_algorithms(store, signing_key):
    other = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    encoded = jwt.encode({"alg": "RS256", "kid": "test-key"}, claims(store), other)
    with pytest.raises((MethodError, JoseError, AuthlibBaseError)):
        store.verify_id_token(encoded, {"keys": [signing_key.as_dict(private=False)]}, "nonce", "access")
    from joserfc.jwk import OctKey

    encoded = jwt.encode({"alg": "HS256"}, claims(store), OctKey.generate_key(256))
    with pytest.raises((MethodError, JoseError, AuthlibBaseError)):
        store.verify_id_token(encoded, {"keys": [signing_key.as_dict(private=False)]}, "nonce", "access")


def mock_provider(monkeypatch, store, signing_key, subject="subject", extra=None):
    recorded = []

    def send(self, prepared, **kwargs):
        recorded.append(prepared)
        response = requests.Response()
        response.status_code = 200
        response.url = prepared.url
        if prepared.url.endswith("openid-configuration"):
            body = metadata()
        elif prepared.url.endswith("/jwks"):
            assert "Authorization" not in prepared.headers
            body = {"keys": [signing_key.as_dict(private=False)]}
        else:
            posted = parse_qs(prepared.body)
            assert posted["grant_type"] == ["authorization_code"]
            assert posted["redirect_uri"] == [ORIGIN + "/api/auth/oidc/callback"]
            assert len(posted["code_verifier"][0]) >= 43
            body = {
                "access_token": "access-token",
                "token_type": "Bearer",
                "id_token": jwt.encode(
                    {"alg": "RS256", "kid": "test-key"},
                    claims(
                        store,
                        nonce=store.test_nonce,
                        sub=subject,
                        email="same@example.invalid",
                        **(extra or {}),
                    ),
                    signing_key,
                ),
            }
        response._content = json.dumps(body).encode()
        return response

    monkeypatch.setattr(BoundedOAuth, "send", send)
    return recorded


def begin_oidc(store, phase, token, next_path=None):
    state, browser, url = store.oidc_begin(phase, token, next_path)
    query = parse_qs(urlsplit(url).query)
    store.test_nonce = query["nonce"][0]
    assert query["state"] == [state]
    assert query["code_challenge_method"] == ["S256"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["openid"]
    return state, browser, url


def bootstrap_oidc(store):
    state, browser, url = store.oidc_begin("setup", None, setup_code=SETUP)
    store.test_nonce = parse_qs(urlsplit(url).query)["nonce"][0]
    return state, browser


def setup_configuration_grant(store):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        store.admission(db, "setup", SETUP)
    return store.flow({"kind": "setup-config", "started": int(store.clock[0])})


def provider_values(**extra):
    return {"issuer": ISSUER, "client_id": "hitradar", "secret": "synthetic-write-only-secret", **extra}


def test_oidc_setup_key_gate_browser_replay_and_owner_race(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    for code in (None, "wrong", [], ""):
        with pytest.raises(MethodError):
            store.oidc_begin("setup", None, setup_code=code)
    first = bootstrap_oidc(store)
    first_nonce = store.test_nonce
    with pytest.raises(MethodError):
        store.oidc_finish(first[0], "wrong-browser", "code", None)
    with pytest.raises(MethodError):
        store.oidc_finish("x" * 43, first[1], "code", None)
    # Two authorized setups may start; only the first completion can create an owner.
    second = bootstrap_oidc(store)
    token, linked, _ = store.oidc_finish(*second, "code", None)
    assert not linked and store.account_for_token(token)["owner"]
    with pytest.raises(MethodError):
        store.oidc_finish(*second, "code", None)
    store.test_nonce = first_nonce
    with pytest.raises(MethodError):
        store.oidc_finish(*first, "code", None)
    with pytest.raises(MethodError):
        bootstrap_oidc(store)
    with closing(store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM password_credentials").fetchone()


def test_oidc_two_valid_bootstrap_completions_are_atomic(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    first = bootstrap_oidc(store)
    with closing(store.connect()) as db:
        encrypted = db.execute("SELECT content FROM method_flows").fetchone()[0]
    # Separate, valid browser transactions with the same synthetic provider response.
    second = store.flow(json.loads(store.cipher.decrypt(encrypted)))

    def complete(flow):
        try:
            return store.oidc_finish(*flow, "code", None)
        except MethodError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(value is not None for value in pool.map(complete, [first, second])) == 1


def test_oidc_setup_cannot_replace_local_owner_or_claim_existing_identity(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    enroll(store)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", None)
    assert not store.settings("owner")["oidc_linked"]
    with closing(store.connect()) as db, db:
        db.execute("DELETE FROM accounts")
        db.execute("INSERT INTO accounts VALUES ('member', ?, 'Member', NULL)", (b"member",))
        db.execute("INSERT INTO external_identities VALUES (?, 'subject', 'member')", (ISSUER,))
    state, browser = bootstrap_oidc(store)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", None)
    assert not store.owner()


@pytest.mark.parametrize("extra", [{"iss": "https://wrong.example"}, {"nonce": "wrong"}])
def test_oidc_bootstrap_rejects_wrong_issuer_or_nonce(store, signing_key, monkeypatch, extra):
    # Override claims only after a correctly bound authorization has started.
    mock_provider(monkeypatch, store, signing_key, extra={k: v for k, v in extra.items() if k != "nonce"})
    state, browser = bootstrap_oidc(store)
    if "nonce" in extra:
        store.test_nonce = extra["nonce"]
    with pytest.raises((MethodError, AuthlibBaseError, JoseError)):
        store.oidc_finish(state, browser, "code", None)
    assert not store.owner()


def test_oidc_only_owner_requires_fresh_same_identity_session_and_can_add_password(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    token, _, _ = store.oidc_finish(state, browser, "code", None)
    with pytest.raises(MethodError):
        enroll(store, phase="manage", token=token)
    assert store.issue("add", None, "Recovery", token)[0] == 403
    state, browser, url = begin_oidc(store, "authorize", token)
    query = parse_qs(urlsplit(url).query)
    assert query["prompt"] == ["login"] and query["max_age"] == ["0"]
    with pytest.raises(MethodError):  # auth_time is mandatory, even with a new ID token.
        store.oidc_finish(state, browser, "code", token)
    for extra, subject in (
        ({"auth_time": store.clock[0] - 1}, "subject"),
        ({"auth_time": store.clock[0] + 1}, "subject"),
        ({"auth_time": True}, "subject"),
        ({"auth_time": store.clock[0]}, "different-identity"),
    ):
        mock_provider(monkeypatch, store, signing_key, subject=subject, extra=extra)
        state, browser, _ = begin_oidc(store, "authorize", token)
        with pytest.raises(MethodError):
            store.oidc_finish(state, browser, "code", token)
        assert not store.settings("owner", token)["step_up"]
    mock_provider(monkeypatch, store, signing_key, extra={"auth_time": store.clock[0]})
    state, browser, _ = begin_oidc(store, "authorize", token)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", "x" * 43)
    state, browser, _ = begin_oidc(store, "authorize", token)
    assert store.oidc_finish(state, browser, "code", token)[:2] == (token, True)
    assert store.settings("owner", token)["step_up"]
    new_token, _ = enroll(store, phase="manage", token=token)
    assert store.account_for_token(new_token)["owner"]
    assert not store.session_valid(token)


def test_provider_configuration_is_encrypted_durable_and_invalidates_flows(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    pending = bootstrap_oidc(store)
    state, browser = setup_configuration_grant(store)
    public = store.configure_oidc({"phase": "setup", "state": state, **provider_values()}, None, browser)
    assert public["secret_set"] and public["callback"] == ORIGIN + "/api/auth/oidc/callback"
    assert "secret" not in public and "synthetic-write-only-secret" not in json.dumps(public)
    with closing(store.connect()) as db:
        assert "synthetic-write-only-secret" not in "\n".join(db.iterdump())
        assert not db.execute("SELECT 1 FROM method_flows").fetchone()
    with pytest.raises(MethodError):
        store.oidc_finish(*pending, "code", None)
    monkeypatch.setenv("HITRADAR_OIDC_ISSUER", "invalid-env-is-ignored")
    restarted = auth.Auth(store.path, ORIGIN, "hitradar.example", SETUP)
    restarted.initialize()
    assert restarted.oidc["CLIENT_SECRET"] == "synthetic-write-only-secret"
    assert restarted.oidc["ISSUER"] == ISSUER
    monkeypatch.setenv("HITRADAR_AUTH_KEY", Fernet.generate_key().decode())
    wrong_key = auth.Auth(store.path, ORIGIN, "hitradar.example", SETUP)
    with pytest.raises(RuntimeError, match="OIDC configuration"):
        wrong_key.initialize()


@pytest.mark.parametrize("secret_field", [{}, {"secret": ""}])
def test_managed_provider_blank_or_omitted_secret_keeps_value_and_invalidates_revision(
    store, signing_key, monkeypatch, secret_field
):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = setup_configuration_grant(store)
    store.configure_oidc({"phase": "setup", "state": state, **provider_values()}, None, browser)
    token, _ = enroll(store)
    pending = begin_oidc(store, "login", None)[:2]
    with closing(store.connect()) as db:
        revision = store.account_revision(db, "owner")
    fresh(store, token)
    public = store.configure_oidc(
        {"phase": "manage", "issuer": ISSUER, "client_id": "hitradar", **secret_field}, token, None
    )
    assert store.oidc["CLIENT_SECRET"] == "synthetic-write-only-secret"
    assert public["secret_set"] and "synthetic-write-only-secret" not in json.dumps(public)
    with closing(store.connect()) as db:
        assert store.account_revision(db, "owner") != revision
        assert not db.execute("SELECT 1 FROM method_flows").fetchone()
    with pytest.raises(MethodError):
        store.oidc_finish(*pending, "code", None)


def test_managed_provider_secret_replace_clear_and_client_change_are_explicit(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = setup_configuration_grant(store)
    store.configure_oidc({"phase": "setup", "state": state, **provider_values()}, None, browser)
    token, _ = enroll(store)
    base = {"phase": "manage", "issuer": ISSUER, "client_id": "hitradar"}
    fresh(store, token)
    public = store.configure_oidc({**base, "secret": "synthetic-replacement-secret"}, token, None)
    assert store.oidc["CLIENT_SECRET"] == "synthetic-replacement-secret"
    assert public["secret_set"] and "synthetic-replacement-secret" not in json.dumps(public)
    with closing(store.connect()) as db:
        revision = store.account_revision(db, "owner")
    for fields in (
        {"client_id": "unrelated-client"},
        {"issuer": "https://unrelated.example"},
        {"clear_secret": "true"},
        {"clear_secret": True, "secret": "conflicting-replacement"},
    ):
        fresh(store, token)
        with pytest.raises(MethodError):
            store.configure_oidc({**base, **fields}, token, None)
        assert store.oidc["CLIENT_SECRET"] == "synthetic-replacement-secret"
        with closing(store.connect()) as db:
            assert store.account_revision(db, "owner") == revision
    fresh(store, token)
    public = store.configure_oidc({**base, "clear_secret": True}, token, None)
    assert not public["secret_set"] and store.oidc["CLIENT_SECRET"] == ""
    with closing(store.connect()) as db:
        assert store.account_revision(db, "owner") != revision
        assert "synthetic-replacement-secret" not in "\n".join(db.iterdump())
    # A changed client may use a supplied replacement, never inherit the old secret.
    fresh(store, token)
    store.configure_oidc({**base, "secret": "synthetic-new-secret"}, token, None)
    fresh(store, token)
    public = store.configure_oidc(
        {**base, "client_id": "new-client", "secret": "synthetic-new-client-secret"}, token, None
    )
    assert public["client_id"] == "new-client" and public["secret_set"]
    assert store.oidc["CLIENT_SECRET"] == "synthetic-new-client-secret"
    fresh(store, token)
    store.configure_oidc({**base, "client_id": "public-client", "clear_secret": True}, token, None)
    assert store.oidc["CLIENT_ID"] == "public-client" and store.oidc["CLIENT_SECRET"] == ""


def test_initial_blank_provider_secret_uses_public_client_and_setup_preserves_saved_secret(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = setup_configuration_grant(store)
    public = store.configure_oidc(
        {"phase": "setup", "state": state, **provider_values(secret="")}, None, browser
    )
    assert not public["secret_set"] and store.oidc["CLIENT_SECRET"] == ""
    state, browser = setup_configuration_grant(store)
    store.configure_oidc({"phase": "setup", "state": state, **provider_values()}, None, browser)
    state, browser = setup_configuration_grant(store)
    public = store.configure_oidc(
        {"phase": "setup", "state": state, **provider_values(secret="")}, None, browser
    )
    assert public["secret_set"] and store.oidc["CLIENT_SECRET"] == "synthetic-write-only-secret"


@pytest.mark.parametrize("phase", ["setup", "authorize"])
def test_oidc_completion_rechecks_age_after_slow_token_exchange(store, signing_key, monkeypatch, phase):
    mock_provider(monkeypatch, store, signing_key)
    token = None
    if phase == "authorize":
        setup_state, setup_browser = bootstrap_oidc(store)
        token, _, _ = store.oidc_finish(setup_state, setup_browser, "code", None)
        # Provider authentication is fresh even though the overall transaction expires.
        mock_provider(monkeypatch, store, signing_key, extra={"auth_time": store.clock[0] + 290})
        state, browser, _ = begin_oidc(store, "authorize", token)
    else:
        state, browser = bootstrap_oidc(store)
    original_send = BoundedOAuth.send

    def slow_exchange(self, prepared, **kwargs):
        if prepared.url.endswith("/token"):
            store.clock[0] += 300
        return original_send(self, prepared, **kwargs)

    monkeypatch.setattr(BoundedOAuth, "send", slow_exchange)
    with pytest.raises(MethodError, match="transaction expired during exchange"):
        store.oidc_finish(state, browser, "code", token)
    if phase == "setup":
        assert not store.owner()
    else:
        assert not store.settings("owner", token)["step_up"]
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)


def test_oidc_only_owner_cannot_change_client_or_credentials_without_local_recovery(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    token, _, _ = store.oidc_finish(state, browser, "code", None)
    original = store.oidc.copy()
    for change in ({"client_id": "pairwise-new-client"}, {"secret": "synthetic-new-client-secret"}):
        fresh(store, token)
        with pytest.raises(MethodError, match="usable local"):
            store.configure_oidc(
                {"phase": "manage", "issuer": ISSUER, "client_id": "hitradar", **change}, token, None
            )
        assert store.oidc == original


def test_client_replacement_protects_every_oidc_member_with_disabled_password(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    owner, _ = enroll(store)
    add_recovery_key(store)
    invitation = store.invite("OIDC Member").split("#invite=")[1]
    member, _ = enroll(store, phase="invite", code=invitation, username="oidc-member")
    member_id = store.account_for_token(member)["id"]
    fresh(store, member)
    state, browser, _ = begin_oidc(store, "link", member)
    store.oidc_finish(state, browser, "code", member)
    fresh(store, owner)
    store.set_password_enabled(False, owner)
    assert store.settings(member_id)["password"] and not store.password_enabled
    fresh(store, owner)
    payload = {"phase": "manage", "issuer": ISSUER, "client_id": "pairwise-new-client", "clear_secret": True}
    with pytest.raises(MethodError, match="usable local"):
        store.configure_oidc(payload, owner, None)
    assert store.oidc["CLIENT_ID"] == "hitradar"
    # Once the affected member has local recovery, replacement is permitted.
    add_recovery_key(store, member_id)
    fresh(store, owner)
    store.configure_oidc(payload, owner, None)
    mock_provider(
        monkeypatch, store, signing_key, subject="new-pairwise-subject", extra={"aud": "pairwise-new-client"}
    )
    state, browser, _ = begin_oidc(store, "login", None)
    with pytest.raises(MethodError, match="not linked"):
        store.oidc_finish(state, browser, "code", None)
    assert store.settings(member_id)["keys"]  # This is why client replacement needed local recovery.


@pytest.mark.parametrize("valid_fallback", [True, False])
def test_restore_without_saved_provider_uses_immediate_validated_environment_fallback(
    store, signing_key, monkeypatch, valid_fallback
):
    store.clock[0] = 1_800_000_000  # ZIP timestamps must be within the DOS date range.
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(Path(store.path).parent))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_SETUP_CODE", SETUP)
    monkeypatch.setenv("HITRADAR_OIDC_CLIENT_SECRET", "")
    mock_provider(monkeypatch, store, signing_key)

    async def initialize_databases():
        async with app.create_app().test_app():
            pass

    asyncio.run(initialize_databases())
    state, browser = bootstrap_oidc(store)
    token, _, _ = store.oidc_finish(state, browser, "code", None)
    backup = Backups(Path(store.path).parent, app.VERSION)
    backup.auth = store
    snapshot = backup.create()  # OIDC-only owner, no saved provider snapshot.
    saved = {"ISSUER": ISSUER, "CLIENT_ID": "saved-client", "CLIENT_SECRET": "synthetic-saved-secret"}
    with closing(store.connect()) as db, db:
        db.execute(
            "INSERT INTO auth_method_settings VALUES ('oidc_configuration', ?)",
            (store.cipher.encrypt(json.dumps(saved).encode()),),
        )
    if not valid_fallback:
        monkeypatch.setenv("HITRADAR_OIDC_ISSUER", "invalid-fallback")
    restarted = auth.Auth(store.path, ORIGIN, "hitradar.example", SETUP)
    restarted.initialize()  # Saved complete snapshot must mask even an invalid fallback.
    restarted.clock = store.clock
    assert restarted.oidc == saved
    backup.auth = restarted
    mock_provider(monkeypatch, restarted, signing_key)
    if not valid_fallback:
        with pytest.raises(BackupProblem, match="owner"):
            backup.restore(snapshot["name"])
        assert restarted.oidc == saved
        return
    backup.restore(snapshot["name"])
    assert not restarted.session_valid(token)
    assert restarted.oidc["CLIENT_ID"] == "hitradar"
    assert restarted.oidc["CLIENT_SECRET"] == ""
    state, browser, _ = begin_oidc(restarted, "login", None)
    new_token, _, _ = restarted.oidc_finish(state, browser, "code", None)
    assert restarted.account_for_token(new_token)["owner"]


def test_provider_configuration_grants_reject_unauthorized_expired_replay_and_owner_race(
    store, signing_key, monkeypatch
):
    mock_provider(monkeypatch, store, signing_key)
    data = {"phase": "setup", "state": "x" * 43, **provider_values()}
    with pytest.raises(MethodError):
        store.configure_oidc(data, None, None)
    state, browser = setup_configuration_grant(store)
    data["state"] = state
    with pytest.raises(MethodError):
        store.configure_oidc(data, None, "wrong-browser")
    store.clock[0] += 300
    with pytest.raises(MethodError):
        store.configure_oidc(data, None, browser)
    state, browser = setup_configuration_grant(store)
    data["state"] = state
    token, _ = enroll(store)
    with pytest.raises(MethodError):
        store.configure_oidc(data, None, browser)
    with pytest.raises(MethodError):
        store.configure_oidc(data, None, browser)
    with pytest.raises(MethodError):
        store.configure_oidc({"phase": "manage", **provider_values()}, token, None)
    fresh(store, token)
    assert store.configure_oidc({"phase": "manage", **provider_values()}, token, None)["secret_set"]
    with pytest.raises(MethodError):
        store.configure_oidc({"phase": "manage", **provider_values()}, token, None)


def test_configuration_owner_race_during_discovery_and_invalid_values(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    for changes in ({"issuer": "http://evil.example"}, {"client_id": ""}, {"secret": "\n"}):
        state, browser = setup_configuration_grant(store)
        with pytest.raises(MethodError):
            store.configure_oidc(
                {"phase": "setup", "state": state, **provider_values(**changes)}, None, browser
            )
        assert not store.owner()
    state, browser = setup_configuration_grant(store)
    original = store.provider_metadata

    def race(config=None):
        result = original(config)
        enroll(store)
        return result

    monkeypatch.setattr(store, "provider_metadata", race)
    with pytest.raises(MethodError):
        store.configure_oidc({"phase": "setup", "state": state, **provider_values()}, None, browser)
    with closing(store.connect()) as db:
        assert not db.execute("SELECT 1 FROM auth_method_settings WHERE key='oidc_configuration'").fetchone()


def test_bootstrap_rechecks_configuration_after_token_exchange(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    grant, binding = setup_configuration_grant(store)
    original = store.verify_id_token

    def changed_provider(*args, **kwargs):
        subject = original(*args, **kwargs)
        store.configure_oidc({"phase": "setup", "state": grant, **provider_values()}, None, binding)
        return subject

    monkeypatch.setattr(store, "verify_id_token", changed_provider)
    with pytest.raises(MethodError, match="Provider changed"):
        store.oidc_finish(state, browser, "code", None)
    assert not store.owner()


def test_oidc_only_owner_can_add_passkey_after_fresh_provider_authentication(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    token, _, _ = store.oidc_finish(state, browser, "code", None)
    mock_provider(monkeypatch, store, signing_key, extra={"auth_time": store.clock[0]})
    state, browser, _ = begin_oidc(store, "authorize", token)
    store.oidc_finish(state, browser, "code", token)
    status, issued = store.issue("add", None, "OIDC recovery", token)
    assert status == 200
    monkeypatch.setattr(
        auth,
        "verify_registration_response",
        lambda **_: SimpleNamespace(credential_id=b"oidc-key", credential_public_key=b"public", sign_count=0),
    )
    assert store.finish("add", issued["ticket"], {}, token) == token
    assert store.settings("owner")["keys"] == ["OIDC recovery"]
    assert store.issue("add", None, "Second key", token)[0] == 403


def test_oidc_setup_configuration_http_authorization_and_secret_redaction(store, signing_key, monkeypatch):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(Path(store.path).parent))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_SETUP_CODE", SETUP)
    mock_provider(monkeypatch, store, signing_key)

    async def check():
        instance = app.create_app()
        await instance.startup()
        try:
            client = instance.test_client()
            headers = {"Origin": ORIGIN}
            gate = "/api/auth/setup/gate"
            assert (await client.post(gate, json={"code": SETUP})).status_code == 403
            assert (
                await client.post(gate, json={"code": SETUP}, headers={"Origin": "https://wrong.example"})
            ).status_code == 403
            assert (await client.post(gate, json={"code": "bad"}, headers=headers)).status_code == 401
            assert (await client.post("/api/auth/oidc/configuration", json={})).status_code == 403
            assert (
                await client.post("/api/auth/oidc/configuration", json={}, headers=headers)
            ).status_code == 401
            assert (
                await client.post(
                    "/api/auth/oidc/configure", json={"phase": "setup", **provider_values()}, headers=headers
                )
            ).status_code == 400
            response = await client.post(gate, json={"code": SETUP}, headers=headers)
            granted = await response.get_json()
            assert response.status_code == 200
            assert not store.owner()
            assert (await client.get("/api/auth/settings")).status_code == 401
            saved = await client.post(
                "/api/auth/oidc/configure",
                json={"phase": "setup", "state": granted["state"], **provider_values()},
                headers=headers,
            )
            assert saved.status_code == 200
            assert "synthetic-write-only-secret" not in await saved.get_data(as_text=True)
            assert (
                await client.post(
                    "/api/auth/oidc/configure",
                    json={"phase": "setup", "state": granted["state"], **provider_values()},
                    headers=headers,
                )
            ).status_code == 400
            started = await client.post(
                "/api/auth/oidc/start", json={"phase": "setup", "code": SETUP}, headers=headers
            )
            assert started.status_code == 200
            query = parse_qs(urlsplit((await started.get_json())["url"]).query)
            store.test_nonce = query["nonce"][0]
            finished = await client.post(
                "/api/auth/oidc/finish",
                json={"state": query["state"][0], "code": "code"},
                headers=headers,
            )
            assert finished.status_code == 200
            assert (
                await client.post("/api/auth/oidc/configuration", json={}, headers=headers)
            ).status_code == 401
            with closing(store.connect()) as db, db:
                db.execute("UPDATE sessions SET step_up_until=?", (store.clock[0] + 120,))
            public = await client.post("/api/auth/oidc/configuration", json={}, headers=headers)
            assert public.status_code == 200
            assert "synthetic-write-only-secret" not in await public.get_data(as_text=True)
            with closing(store.connect()) as db, db:
                db.execute("UPDATE sessions SET step_up_until=0")
            assert (await client.post(gate, json={"code": SETUP}, headers=headers)).status_code == 401
            assert (
                await client.post(
                    "/api/auth/oidc/configure", json={"phase": "manage", **provider_values()}, headers=headers
                )
            ).status_code == 400
        finally:
            await instance.shutdown()

    asyncio.run(check())


def test_oidc_stepup_fails_after_revision_change_logout_and_expiry(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    state, browser = bootstrap_oidc(store)
    token, _, _ = store.oidc_finish(state, browser, "code", None)
    mock_provider(monkeypatch, store, signing_key, extra={"auth_time": store.clock[0]})
    state, browser, _ = begin_oidc(store, "authorize", token)
    with closing(store.connect()) as db, db:
        store.changed_credentials(db, "owner")
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)
    state, browser, _ = begin_oidc(store, "authorize", token)
    store.clock[0] += 300
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)
    state, browser, _ = begin_oidc(store, "authorize", token)
    store.revoke(token)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)


def test_oidc_link_login_email_does_not_register_and_replay(store, signing_key, monkeypatch):
    requests_seen = mock_provider(monkeypatch, store, signing_key)
    state, browser, _ = begin_oidc(store, "login", None)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", None)
    assert not store.owner()
    token, secret = enroll(store)
    with pytest.raises(MethodError):
        store.oidc_begin("link", token)
    store.password_login(credentials(store, secret), token, authorize=True)
    state, browser, _ = begin_oidc(store, "link", token)
    result = store.oidc_finish(state, browser, "code", token)
    assert result[:2] == (token, True)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)
    state, browser, _ = begin_oidc(store, "login", None, "/oauth/authorize?client_id=assistant")
    with pytest.raises(MethodError):
        store.oidc_finish(state, "other-browser", "code", None)
    new_token, linked, next_path = store.oidc_finish(state, browser, "code", None)
    assert not linked and new_token != token
    assert next_path == "/oauth/authorize?client_id=assistant"
    assert store.account_for_token(new_token)["owner"]
    assert any(r.url.endswith("/token") for r in requests_seen)
    with closing(store.connect()) as db:
        dump = "\n".join(db.iterdump())
    assert "access-token" not in dump and "same@example.invalid" not in dump
    fresh(store, new_token)
    store.remove_method("oidc", new_token)
    state, browser, _ = begin_oidc(store, "login", None)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", None)


def test_oidc_link_requires_same_live_session_at_callback(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, secret = enroll(store)
    store.password_login(credentials(store, secret), token, authorize=True)
    state, browser, _ = begin_oidc(store, "link", token)
    store.revoke(token)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", token)
    assert not store.settings("owner")["oidc_linked"]


def test_oidc_duplicate_identity_cannot_take_over_an_account(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, _ = enroll(store)
    fresh(store, token)
    state, browser, _ = begin_oidc(store, "link", token)
    store.oidc_finish(state, browser, "code", token)
    code = store.invite("Member").split("#invite=")[1]
    member, _ = enroll(store, phase="invite", code=code, username="member-user")
    fresh(store, member)
    state, browser, _ = begin_oidc(store, "link", member)
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", member)
    assert not store.settings(store.account_for_token(member)["id"])["oidc_linked"]


def test_oidc_callback_replay_is_atomic_and_expired_flows_fail(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, _ = enroll(store)
    fresh(store, token)
    state, browser, _ = begin_oidc(store, "link", token)

    def complete():
        try:
            return store.oidc_finish(state, browser, "code", token)
        except MethodError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(value is not None for value in pool.map(lambda _: complete(), range(2))) == 1
    state, browser, _ = begin_oidc(store, "login", None)
    store.clock[0] += 300
    with pytest.raises(MethodError):
        store.oidc_finish(state, browser, "code", None)


def test_real_method_mutations_revoke_mcp_grants(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, _ = enroll(store)
    oauth = OAuth(store)
    oauth.initialize()
    client = oauth.register({"redirect_uris": ["https://assistant.example/callback"]})

    def grant():
        verifier = "v" * 43
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = oauth.authorization(
            {
                "client_id": client["client_id"],
                "redirect_uri": client["redirect_uris"][0],
                "response_type": "code",
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
        )
        return oauth.exchange(
            {
                "grant_type": "authorization_code",
                "client_id": params["client_id"],
                "redirect_uri": params["redirect_uri"],
                "code": oauth.issue(params, "owner"),
                "code_verifier": verifier,
            }
        )

    tokens = grant()
    assert oauth.verify(tokens["access_token"])
    fresh(store, token)
    token, _ = enroll(store, phase="manage", token=token)
    assert oauth.verify(tokens["access_token"]) is None
    tokens = grant()
    fresh(store, token)
    state, browser, _ = begin_oidc(store, "link", token)
    store.oidc_finish(state, browser, "code", token)
    assert oauth.verify(tokens["access_token"]) is None
    tokens = grant()
    fresh(store, token)
    store.remove_method("oidc", token)
    assert oauth.verify(tokens["access_token"]) is None
    add_recovery_key(store)
    tokens = grant()
    fresh(store, token)
    store.remove_method("password", token)
    assert oauth.verify(tokens["access_token"]) is None


@pytest.mark.parametrize(
    "value",
    [
        "https://evil.example/oauth/authorize?x=1",
        "//evil.example/oauth/authorize?x=1",
        "/other?x=1",
        "/oauth/authorize?x=1#fragment",
        "/oauth/authorize?\ninvalid",
    ],
)
def test_oidc_rejects_external_return_paths(store, value):
    assert store.return_path(value) == "/"


def test_restart_clears_flows_and_wrong_encryption_key_fails_explicitly(store, monkeypatch):
    token, _ = enroll(store)
    store.flow({"kind": "oidc"})
    store.initialize()
    assert store.session_valid(token)
    with closing(store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM method_flows").fetchone()[0] == 0
    monkeypatch.setenv("HITRADAR_AUTH_KEY", Fernet.generate_key().decode())
    with pytest.raises(RuntimeError, match="cannot decrypt"):
        store.initialize()


@pytest.mark.parametrize(
    "values",
    [
        {"HITRADAR_OIDC_ENABLED": "yes"},
        {"HITRADAR_OIDC_ISSUER": ""},
        {"HITRADAR_OIDC_CLIENT_ID": ""},
        {"HITRADAR_OIDC_ISSUER": "http://identity.example"},
        {"HITRADAR_OIDC_ISSUER": "http://localhost:8181"},
        {"HITRADAR_OIDC_ISSUER": "https://identity.example:invalid"},
        {"HITRADAR_OIDC_CLIENT_ID": "   "},
        {"HITRADAR_OIDC_ISSUER": "https://user:password@identity.example"},
        {"HITRADAR_AUTH_KEY": "invalid"},
        {"HITRADAR_PASSWORD_ENABLED": "yes"},
    ],
)
def test_invalid_configuration_fails_explicitly(store, monkeypatch, values):
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(RuntimeError):
        store.initialize()


def test_optional_disabling_keeps_existing_passkeys_and_credentials(store, monkeypatch):
    token, secret = enroll(store)
    monkeypatch.setenv("HITRADAR_PASSWORD_ENABLED", "false")
    monkeypatch.setenv("HITRADAR_OIDC_ENABLED", "false")
    store.initialize()
    assert store.session_valid(token)
    assert store.oidc is None
    # The environment supplies only the first-run default; saved owner settings persist.
    assert store.password_enabled
    add_recovery_key(store)
    fresh(store, token)
    store.set_password_enabled(False, token)
    with pytest.raises(MethodError):
        store.password_login(credentials(store, secret))


def add_recovery_key(store, account_id="owner"):
    with closing(store.connect()) as db, db:
        db.execute(
            "INSERT INTO passkeys VALUES (?, ?, ?, 0, 'Recovery')",
            (account_id.encode(), account_id, b"public"),
        )


def test_owner_password_toggle_persists_and_invalidates_pending_enrollments(store):
    token, secret = enroll(store)
    add_recovery_key(store)
    code = store.invite("Member").split("#invite=")[1]
    state, browser, pending_secret, _ = store.password_begin(
        {"phase": "invite", "code": code, "username": "member-user", "password": PASSWORD}, None
    )
    with pytest.raises(MethodError):
        store.set_password_enabled(False, token)
    store.password_login(credentials(store, secret), token, authorize=True)
    store.set_password_enabled(False, token)
    assert not store.password_enabled and store.settings("owner")["password"]
    with pytest.raises(MethodError):
        store.password_login(credentials(store, secret))
    with pytest.raises(MethodError):
        store.password_finish(state, browser, pyotp.TOTP(pending_secret).now(), None)
    store.initialize()
    assert not store.password_enabled
    # Disabled browser login does not remove password + MFA reauthentication for recovery.
    store.password_login(credentials(store, secret), token, authorize=True)
    store.set_password_enabled(True, token)
    assert store.password_enabled
    assert store.password_login(credentials(store, secret))


def test_owner_toggle_rejects_owner_and_member_lockout(store):
    token, _ = enroll(store)
    fresh(store, token)
    with pytest.raises(MethodError):
        store.set_password_enabled(False, token)
    assert store.password_enabled
    add_recovery_key(store)
    code = store.invite("Member").split("#invite=")[1]
    member, _ = enroll(store, phase="invite", code=code, username="member-user")
    fresh(store, member)
    with pytest.raises(MethodError):
        store.set_password_enabled(False, member)
    fresh(store, token)
    with pytest.raises(MethodError):
        store.set_password_enabled(False, token)
    assert store.password_enabled
    add_recovery_key(store, store.account_for_token(member)["id"])
    store.set_password_enabled(False, token)
    assert not store.password_enabled


def test_owner_toggle_requires_linked_valid_oidc_not_only_provider_config(store, signing_key, monkeypatch):
    mock_provider(monkeypatch, store, signing_key)
    token, _ = enroll(store)
    fresh(store, token)
    with pytest.raises(MethodError):
        store.set_password_enabled(False, token)
    state, browser, _ = begin_oidc(store, "link", token)
    store.oidc_finish(state, browser, "code", token)
    fresh(store, token)
    store.set_password_enabled(False, token)
    fresh(store, token)
    with pytest.raises(MethodError):
        store.remove_method("oidc", token)
    fresh(store, token)
    store.set_password_enabled(True, token)
    fresh(store, token)
    monkeypatch.setattr(
        store, "provider_metadata", lambda: (_ for _ in ()).throw(requests.ConnectionError("offline"))
    )
    with pytest.raises(MethodError):
        store.set_password_enabled(False, token)
    assert store.password_enabled


def test_bounded_http_rejects_redirects_and_large_responses(monkeypatch):
    def fake_send(self, prepared, **kwargs):
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"] == (5, 10)
        response = requests.Response()
        response.status_code = 302
        response.headers["Location"] = "https://evil.example"
        response._content = b""
        response._content_consumed = True
        return response

    monkeypatch.setattr(requests.Session, "send", fake_send)
    with BoundedOAuth() as client, pytest.raises(MethodError):
        client.get(ISSUER, withhold_token=True)

    def large_send(self, prepared, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = b"x" * (1024 * 1024 + 1)
        response._content_consumed = True
        return response

    monkeypatch.setattr(requests.Session, "send", large_send)
    with BoundedOAuth() as client, pytest.raises(MethodError):
        client.get(ISSUER, withhold_token=True)


def test_provider_metadata_rejects_issuer_mismatch_and_untrusted_endpoints(store, monkeypatch):
    def response(self, url, **kwargs):
        return SimpleNamespace(json=lambda: {**metadata(), "issuer": ISSUER + "/"})

    monkeypatch.setattr(BoundedOAuth, "get", response)
    with pytest.raises(MethodError):
        store.provider_metadata()
    monkeypatch.setattr(
        BoundedOAuth,
        "get",
        lambda *a, **k: SimpleNamespace(json=lambda: {**metadata(), "jwks_uri": "https://evil.example/jwks"}),
    )
    with pytest.raises(MethodError):
        store.provider_metadata()
    with pytest.raises(MethodError):
        store.validate_provider_url("https://identity.example/jwks#fragment", ISSUER)


def test_locales_are_complete_and_have_usable_strings():
    root = Path(__file__).resolve().parents[1]
    locales = json.loads((root / "messages.json").read_text(encoding="utf-8"))
    copies = json.loads((root / "static/security-messages.json").read_text(encoding="utf-8"))
    assert copies.keys() == locales.keys()
    for copy in copies.values():
        assert copy.keys() == copies["en"].keys()
        assert all(isinstance(value, str) and value.strip() for value in copy.values())


def test_password_http_origin_cookies_limits_and_no_session_before_mfa(tmp_path, monkeypatch):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_SETUP_CODE", SETUP)
    monkeypatch.setenv("HITRADAR_OIDC_ENABLED", "false")
    clock = [1_000_000]
    monkeypatch.setattr("auth_methods.time.time", lambda: clock[0])
    monkeypatch.setattr(pyotp.TOTP, "now", lambda self: self.at(clock[0]))

    async def check():
        instance = app.create_app()
        await instance.startup()
        try:
            client = instance.test_client()
            headers = {"Origin": ORIGIN}
            body = {"phase": "setup", "code": SETUP, "username": "owner-user", "password": PASSWORD}
            assert (await client.post("/api/auth/password/begin", json=body)).status_code == 403
            assert (
                await client.post(
                    "/api/auth/password/begin", json=body, headers={"Origin": "https://evil.example"}
                )
            ).status_code == 403
            started = await client.post("/api/auth/password/begin", json=body, headers=headers)
            assert started.status_code == 200
            assert started.headers["Cache-Control"] == "no-store"
            assert "Secure" in started.headers["Set-Cookie"] and "HttpOnly" in started.headers["Set-Cookie"]
            pending = await started.get_json()
            assert pending["qr"] == totp_qr_data_uri(pending["uri"])
            assert pending["uri"] == pyotp.TOTP(pending["secret"]).provisioning_uri(
                body["username"], issuer_name="HitRadar"
            )
            assert (await client.get("/api/auth/settings")).status_code == 401
            finished = await client.post(
                "/api/auth/password/finish",
                json={"state": pending["state"], "otp": pyotp.TOTP(pending["secret"]).now()},
                headers=headers,
            )
            assert finished.status_code == 200
            assert "SameSite=Strict" in finished.headers["Set-Cookie"]
            assert (await client.get("/api/auth/settings")).status_code == 200
            for _ in range(20):
                assert (
                    await client.post(
                        "/api/auth/password/login",
                        headers=headers,
                        json={"username": "owner-user", "password": "bad"},
                    )
                ).status_code in {401, 429}
            assert (
                await client.post(
                    "/api/auth/password/login",
                    headers=headers,
                    json={"username": "owner-user", "password": "bad"},
                )
            ).status_code == 429
        finally:
            await instance.shutdown()

    asyncio.run(check())


def test_password_toggle_http_owner_stepup_and_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_SETUP_CODE", SETUP)
    monkeypatch.setenv("HITRADAR_OIDC_ENABLED", "false")

    async def check():
        instance = app.create_app()
        await instance.startup()
        try:
            store = auth.Auth(tmp_path / "auth.sqlite3", ORIGIN, "hitradar.example", SETUP)
            store.initialize()
            token, _ = enroll(store)
            add_recovery_key(store)
            code = store.invite("Member").split("#invite=")[1]
            member, _ = enroll(store, phase="invite", code=code, username="member-user")
            client = instance.test_client(use_cookies=False)
            path = "/api/auth/methods/password-enabled"
            headers = {"Cookie": f"__Host-hitradar={token}", "Origin": ORIGIN}
            assert (await client.post(path, json={"enabled": False})).status_code == 403
            assert (
                await client.post(path, json={"enabled": False}, headers={"Origin": ORIGIN})
            ).status_code == 401
            assert (
                await client.post(
                    path,
                    json={"enabled": False},
                    headers={"Cookie": f"__Host-hitradar={member}", "Origin": ORIGIN},
                )
            ).status_code == 403
            assert (await client.post(path, json={"enabled": False}, headers=headers)).status_code == 409
            add_recovery_key(store, store.account_for_token(member)["id"])
            with closing(store.connect()) as db, db:
                db.execute("UPDATE sessions SET step_up_until=?", (__import__("time").time() + 120,))
            assert (await client.post(path, json={"enabled": False}, headers=headers)).status_code == 200
            assert not store.password_enabled
            assert (await client.post(path, json={"enabled": True}, headers=headers)).status_code == 409
        finally:
            await instance.shutdown()

    asyncio.run(check())


def test_oidc_http_binding_origin_and_strict_session_preserved(store, signing_key, monkeypatch):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(Path(store.path).parent))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_SETUP_CODE", SETUP)
    mock_provider(monkeypatch, store, signing_key)

    async def check():
        instance = app.create_app()
        await instance.startup()
        try:
            token, _ = enroll(store)
            fresh(store, token)
            client = instance.test_client(use_cookies=False)
            headers = {"Origin": ORIGIN, "Cookie": f"__Host-hitradar={token}"}
            response = await client.post("/api/auth/oidc/start", headers=headers, json={"phase": "link"})
            assert response.status_code == 200
            cookie = SimpleCookie()
            cookie.load(response.headers["Set-Cookie"])
            flow_name = next(iter(cookie))
            assert cookie[flow_name]["samesite"] == "Lax"
            query = parse_qs(urlsplit((await response.get_json())["url"]).query)
            store.test_nonce = query["nonce"][0]
            body = {"state": query["state"][0], "code": "synthetic-provider-code"}
            callback = await client.get("/api/auth/oidc/callback?code=synthetic-provider-code")
            assert callback.headers["Cache-Control"] == "no-store"
            assert callback.headers["Referrer-Policy"] == "no-referrer"
            assert "synthetic-provider-code" not in await callback.get_data(as_text=True)
            assert (await client.post("/api/auth/oidc/finish", json=body)).status_code == 403
            linked = await client.post(
                "/api/auth/oidc/finish",
                json=body,
                headers={**headers, "Cookie": headers["Cookie"] + f"; {flow_name}={cookie[flow_name].value}"},
            )
            assert linked.status_code == 200
            assert (await linked.get_json())["linked"]
            assert "__Host-hitradar=" not in linked.headers.get("Set-Cookie", "")
            assert (await client.post("/api/auth/oidc/finish", json=body, headers=headers)).status_code == 401
        finally:
            await instance.shutdown()

    asyncio.run(check())
