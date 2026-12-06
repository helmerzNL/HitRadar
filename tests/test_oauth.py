import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from auth import Auth
from oauth import ACCESS_TTL, CODE_TTL, MAX_CLIENTS, REFRESH_TTL, OAuth, OAuthError, valid_redirect_uri


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HITRADAR_MCP_ENABLED", "true")
    clock = [1_000_000]
    monkeypatch.setattr("oauth.time.time", lambda: clock[0])
    auth = Auth(tmp_path / "auth.sqlite3", "https://hitradar.example", "hitradar.example", None)
    auth.initialize()
    with closing(auth.connect()) as db, db:
        for name in ("owner", "member"):
            db.execute("INSERT INTO accounts VALUES (?, ?, ?, NULL)", (name, name.encode(), name.title()))
            db.execute("INSERT INTO passkeys VALUES (?, ?, ?, 0, 'Passkey')", (name.encode(), name, b"key"))
    instance = OAuth(auth)
    instance.initialize()
    instance.clock = clock
    return instance


def client(store, **extra):
    return store.register(
        {"client_name": "Assistant", "redirect_uris": ["http://127.0.0.1:1234/callback"], **extra}
    )


def request(store, registered=None, **extra):
    registered = registered or client(store)
    verifier = "v" * 43
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "client_id": registered["client_id"],
        "redirect_uri": registered["redirect_uris"][0],
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "state": "state",
        **extra,
    }
    return store.authorization(params), verifier


def flow(store, registered=None, user="owner", **extra):
    params, verifier = request(store, registered, **extra)
    code = store.issue(params, user)
    payload = {
        "grant_type": "authorization_code",
        "client_id": params["client_id"],
        "redirect_uri": params["redirect_uri"],
        "code": code,
        "code_verifier": verifier,
    }
    return store.exchange(payload), payload


def refresh(tokens, payload, **extra):
    return {
        "grant_type": "refresh_token",
        "client_id": payload["client_id"],
        "refresh_token": tokens["refresh_token"],
        **extra,
    }


def fails(code, function, *args):
    with pytest.raises(OAuthError) as error:
        function(*args)
    assert error.value.code == code


def test_initialize_preserves_existing_auth_schema_and_data(store):
    secret = store.secret()
    store.set_enabled(False)
    store.initialize()
    store.auth.initialize()
    with closing(store.auth.connect()) as db, db:
        assert len(list(db.execute("PRAGMA table_info(accounts)"))) == 4
        db.execute("INSERT INTO accounts VALUES ('new', ?, 'New', NULL)", (b"new",))
        assert db.execute("SELECT COUNT(*) FROM passkeys").fetchone()[0] == 2
    assert OAuth(store.auth).secret() == secret
    assert store.status() == {"enabled": False, "url": "https://hitradar.example/mcp"}


def test_environment_default_is_persisted(tmp_path, monkeypatch):
    monkeypatch.setenv("HITRADAR_MCP_ENABLED", "false")
    auth = Auth(tmp_path / "auth.sqlite3", "http://localhost:7272", "localhost", None)
    auth.initialize()
    store = OAuth(auth)
    store.initialize()
    assert not store.status()["enabled"]
    monkeypatch.setenv("HITRADAR_MCP_ENABLED", "true")
    store.initialize()
    assert not store.status()["enabled"]
    store.set_enabled(True)
    assert store.status()["enabled"]
    with pytest.raises(TypeError):
        store.set_enabled("false")


def test_pkce_flow_and_hash_only_storage(store):
    tokens, payload = flow(store)
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == ACCESS_TTL
    assert tokens["scope"] == "mcp.read"
    assert len(tokens["access_token"]) == len(tokens["refresh_token"]) == 47
    assert store.verify(tokens["access_token"]) == {
        "id": "owner",
        "name": "Owner",
        "avatar": False,
        "owner": True,
    }
    with closing(store.auth.connect()) as db:
        persisted = "\n".join(db.iterdump())
    for secret in (payload["code"], tokens["access_token"], tokens["refresh_token"]):
        assert secret not in persisted
    assert store.apps("owner")[0].keys() == {"id", "name", "created", "expires"}
    assert store.apps("owner")[0]["expires"] == store.clock[0] + REFRESH_TTL


def test_authentication_credential_epoch_changes_revoke_mcp_grants(store):
    tokens, payload = flow(store)
    params, verifier = request(store)
    code = store.issue(params, "owner")
    member_tokens, _ = flow(store, user="member")
    with closing(store.auth.connect()) as db, db:
        # All credential mutations call this in the same transaction as the write.
        store.auth.changed_credentials(db, "owner")
    assert store.verify(tokens["access_token"]) is None
    assert store.verify(member_tokens["access_token"])["id"] == "member"
    fails("invalid_grant", store.exchange, refresh(tokens, payload))
    fails(
        "invalid_grant",
        store.exchange,
        {
            "grant_type": "authorization_code",
            "client_id": params["client_id"],
            "redirect_uri": params["redirect_uri"],
            "code": code,
            "code_verifier": verifier,
        },
    )


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.com/callback",
        "https://example.com:8443/path?a=1",
        "http://localhost:4444/callback",
        "http://127.0.0.1/callback",
        "http://127.23.1.1:8765/callback",
        "http://[::1]:1234/callback",
        "vscode://vendor.extension/callback",
        "cursor://vendor.extension/callback",
    ],
)
def test_redirects_allowed(uri):
    assert valid_redirect_uri(uri)


@pytest.mark.parametrize(
    "uri",
    [
        None,
        5,
        {},
        "",
        "javascript:alert(1)",
        "file:///tmp/callback",
        "data:text/plain,a",
        "ftp://example.com/callback",
        "custom://example.com/callback",
        "https://",
        "http://example.com",
        "http://localhost.evil",
        "http://127.0.0.1.evil",
        "http://192.168.1.1",
        "http://[::ffff:192.168.1.1]",
        "http://127.1/callback",
        "https://user:password@example.com/callback",
        "https://@example.com",
        "https://example.com/#fragment",
        "https://example.com/#",
        "https://example.com/ path",
        "https://example.com/\tpath",
        "https://example.com/\n",
        "https://example.com\\evil",
        "https://exa_mple.com",
        "https://-example.com",
        "https://example..com",
        "https://example.com:0/path",
        "https://example.com:65536/path",
        "https://example.com:/path",
        "https://example.com/%zz",
        "https://example.com/" + "a" * 2000,
        "vscode://user@example.com/callback",
        "http://[::1]evil.example/callback",
        "https://[::1]junk/callback",
        "http://[::1%25eth0]/callback",
    ],
)
def test_redirects_rejected(uri):
    assert not valid_redirect_uri(uri)


def test_loopback_changes_only_port(store):
    registered = client(store)
    params, verifier = request(store, registered, redirect_uri="http://127.0.0.1:54321/callback")
    code = store.issue(params, "owner")
    tokens = store.exchange(
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": registered["client_id"],
            "redirect_uri": params["redirect_uri"],
        }
    )
    assert store.verify(tokens["access_token"])
    for redirect in (
        "http://localhost:54321/callback",
        "http://127.0.0.1:54321/other",
        "http://127.0.0.1:54321/callback?x=1",
    ):
        with pytest.raises(OAuthError):
            request(store, registered, redirect_uri=redirect)
    https = client(store, redirect_uris=["https://example.com:1234/callback"])
    with pytest.raises(OAuthError):
        request(store, https, redirect_uri="https://example.com:54321/callback")


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"redirect_uris": []}, "invalid_redirect_uri"),
        ({"redirect_uris": ["https://example.com"] * 11}, "invalid_redirect_uri"),
        ({"token_endpoint_auth_method": "client_secret_post"}, "invalid_client_metadata"),
        ({"client_secret": "secret"}, "invalid_client_metadata"),
        ({"grant_types": ["password"]}, "invalid_client_metadata"),
        ({"grant_types": [{}]}, "invalid_client_metadata"),
        ({"response_types": ["token"]}, "invalid_client_metadata"),
        ({"scope": "write"}, "invalid_client_metadata"),
        ({"client_name": {}}, "invalid_client_metadata"),
        ({"client_name": ""}, "invalid_client_metadata"),
        ({"client_name": "a" * 201}, "invalid_client_metadata"),
    ],
)
def test_registration_validation(store, extra, code):
    with pytest.raises(OAuthError) as error:
        client(store, **extra)
    assert error.value.code == code


def test_registration_cap_cleanup_and_live_consent_protection(store):
    registered = client(store)
    params, _ = request(store, registered)
    store.issue(params, "owner")
    with closing(store.auth.connect()) as db, db:
        db.execute("UPDATE oauth_clients SET created=?", (store.clock[0] - 86401,))
        db.executemany(
            "INSERT INTO oauth_clients VALUES (?, 'Unused', '[]', ?)",
            [(str(i), store.clock[0]) for i in range(MAX_CLIENTS - 1)],
        )
    fails("temporarily_unavailable", client, store)
    with closing(store.auth.connect()) as db, db:
        db.execute("UPDATE oauth_clients SET created=? WHERE id='0'", (store.clock[0] - 901,))
    client(store)
    assert request(store, registered)[0]["client_id"] == registered["client_id"]
    with closing(store.auth.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM oauth_clients").fetchone()[0] == MAX_CLIENTS
        assert db.execute("SELECT 1 FROM oauth_clients WHERE id='0'").fetchone() is None


def test_old_unused_clients_and_expired_unissued_codes_are_removed(store):
    registered = client(store)
    params, _ = request(store, registered)
    store.issue(params, "owner")
    store.clock[0] += 86401
    client(store)
    with closing(store.auth.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM oauth_codes").fetchone()[0] == 0
        assert (
            db.execute("SELECT 1 FROM oauth_clients WHERE id=?", (registered["client_id"],)).fetchone()
            is None
        )


def test_authorization_client_and_redirect_checked_first(store):
    fails("invalid_client", store.authorization, {"client_id": "unknown", "response_type": "token"})
    registered = client(store)
    fails(
        "invalid_request",
        store.authorization,
        {
            "client_id": registered["client_id"],
            "redirect_uri": "https://evil.example",
            "response_type": "token",
        },
    )


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge": "x" * 42}, "invalid_request"),
        ({"code_challenge": "!" * 43}, "invalid_request"),
        ({"state": "a" * 1025}, "invalid_request"),
        ({"state": []}, "invalid_request"),
        ({"scope": "mcp.write"}, "invalid_scope"),
        ({"resource": "https://evil.example/mcp"}, "invalid_target"),
        ({"resource": "https://hitradar.example/mcp/"}, "invalid_target"),
    ],
)
def test_authorization_validation(store, extra, code):
    with pytest.raises(OAuthError) as error:
        request(store, **extra)
    assert error.value.code == code


@pytest.mark.parametrize(
    "extra",
    [
        {"code_verifier": "w" * 43},
        {"code_verifier": "v" * 42},
        {"code_verifier": []},
        {"redirect_uri": "http://127.0.0.1:9999/callback"},
        {"resource": "https://evil.example/mcp"},
    ],
)
def test_failed_exchange_does_not_consume_code(store, extra):
    params, verifier = request(store)
    code = store.issue(params, "owner")
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": verifier,
        "client_id": params["client_id"],
        "redirect_uri": params["redirect_uri"],
    }
    fails("invalid_grant", store.exchange, {**payload, **extra})
    assert store.verify(store.exchange(payload)["access_token"])


def test_wrong_client_never_consumes_or_revokes_code(store):
    first, second = client(store), client(store)
    tokens, payload = flow(store, first)
    fails("invalid_grant", store.exchange, {**payload, "client_id": second["client_id"]})
    assert store.verify(tokens["access_token"])
    fails("invalid_grant", store.exchange, payload)
    assert OAuth(store.auth).verify(tokens["access_token"]) is None


def test_code_replay_commits_revocation_even_after_code_expiry(store):
    tokens, payload = flow(store)
    other, _ = flow(store)
    store.clock[0] += CODE_TTL
    fails("invalid_grant", store.exchange, payload)
    assert OAuth(store.auth).verify(tokens["access_token"]) is None
    assert store.verify(other["access_token"])
    fails("invalid_grant", store.exchange, refresh(tokens, payload))


def test_refresh_rotation_and_replay_persistence(store):
    tokens, payload = flow(store)
    rotated = store.exchange(refresh(tokens, payload))
    assert rotated["refresh_token"] != tokens["refresh_token"]
    assert store.verify(rotated["access_token"])
    wrong = client(store)
    fails("invalid_grant", store.exchange, refresh(tokens, payload, client_id=wrong["client_id"]))
    fails("invalid_grant", store.exchange, refresh(tokens, payload, resource="https://evil.example"))
    assert store.verify(rotated["access_token"])
    fails("invalid_grant", store.exchange, refresh(tokens, payload))
    reopened = OAuth(store.auth)
    assert reopened.verify(rotated["access_token"]) is None
    assert reopened.verify(tokens["access_token"]) is None
    fails("invalid_grant", reopened.exchange, refresh(rotated, payload))


def test_resource_binding_and_origin_change(store):
    tokens, payload = flow(store, resource=store.auth.origin)
    fails("invalid_grant", store.exchange, refresh(tokens, payload, resource=store.auth.origin + "/mcp"))
    assert store.verify(tokens["access_token"])
    store.auth.origin = "https://new.example"
    assert store.verify(tokens["access_token"]) is None
    assert store.apps("owner") == []
    fails("invalid_grant", store.exchange, refresh(tokens, payload))


def test_token_type_separation_and_invalid_payloads(store):
    tokens, payload = flow(store)
    assert store.verify(tokens["refresh_token"]) is None
    for value in (payload["code"], "a" * 43, "hra_" + "!" * 43, None, [], {}):
        assert store.verify(value) is None
        store.revoke(value)
    fails("invalid_grant", store.exchange, refresh(tokens, payload, refresh_token=tokens["access_token"]))
    fails("invalid_request", store.exchange, [])
    fails("unsupported_grant_type", store.exchange, {"grant_type": "password"})
    fails("invalid_client", store.exchange, {**payload, "client_id": []})
    assert store.verify(tokens["access_token"])


def test_expiration_boundaries(store):
    tokens, payload = flow(store)
    store.clock[0] += ACCESS_TTL
    assert store.verify(tokens["access_token"]) is None
    rotated = store.exchange(refresh(tokens, payload))
    assert store.verify(rotated["access_token"])
    store.clock[0] = 1_000_000 + REFRESH_TTL
    fails("invalid_grant", store.exchange, refresh(rotated, payload))
    assert store.apps("owner") == []


def test_unexchanged_code_expiry_and_deleted_account(store):
    params, verifier = request(store)
    code = store.issue(params, "member")
    store.clock[0] += CODE_TTL
    fails(
        "invalid_grant",
        store.exchange,
        {
            "grant_type": "authorization_code",
            "client_id": params["client_id"],
            "code": code,
            "redirect_uri": params["redirect_uri"],
            "code_verifier": verifier,
        },
    )
    tokens, payload = flow(store, user="member")
    with closing(store.auth.connect()) as db, db:
        db.execute("DELETE FROM accounts WHERE id='member'")
    assert store.verify(tokens["access_token"]) is None
    fails("invalid_grant", store.exchange, refresh(tokens, payload))
    fails("access_denied", store.issue, params, "member")


def test_passkey_fingerprint_ignores_counters_names_and_profile(store):
    tokens, payload = flow(store)
    with closing(store.auth.connect()) as db, db:
        db.execute("UPDATE passkeys SET sign_count=42,name='Renamed' WHERE account_id='owner'")
        db.execute("UPDATE accounts SET name='Changed',avatar=? WHERE id='owner'", (b"photo",))
    assert store.verify(tokens["access_token"])["avatar"] is True
    assert store.exchange(refresh(tokens, payload))


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE passkeys SET public_key=x'01' WHERE account_id='owner'",
        "UPDATE passkeys SET credential=x'02' WHERE account_id='owner'",
        "DELETE FROM passkeys WHERE account_id='owner'",
        "INSERT INTO passkeys VALUES (x'03','owner',x'04',0,'Extra')",
    ],
)
def test_passkey_changes_invalidate_user_only(store, mutation):
    tokens, payload = flow(store)
    member, _ = flow(store, user="member")
    pending, verifier = request(store)
    code = store.issue(pending, "owner")
    with closing(store.auth.connect()) as db, db:
        db.execute(mutation)
    assert store.verify(tokens["access_token"]) is None
    assert store.apps("owner") == []
    assert store.verify(member["access_token"])
    fails("invalid_grant", store.exchange, refresh(tokens, payload))
    fails(
        "invalid_grant",
        store.exchange,
        {
            "grant_type": "authorization_code",
            "client_id": pending["client_id"],
            "redirect_uri": pending["redirect_uri"],
            "code": code,
            "code_verifier": verifier,
        },
    )


def test_same_client_multiple_users_and_family_isolation(store):
    registered = client(store)
    owner, payload = flow(store, registered)
    second_owner, _ = flow(store, registered)
    member, _ = flow(store, registered, user="member")
    family = store.apps("owner")[0]["id"]
    assert not store.remove_app("member", family)
    assert store.verify(owner["access_token"])
    store.revoke(owner["access_token"], client_id="wrong")
    assert store.verify(owner["access_token"])
    store.revoke(owner["access_token"], payload["client_id"])
    assert store.verify(owner["access_token"]) is None
    assert store.verify(second_owner["access_token"])
    assert store.verify(member["access_token"])
    remaining = store.apps("owner")
    assert len(remaining) == 1
    assert store.remove_app("owner", remaining[0]["id"])
    assert not store.remove_app("owner", remaining[0]["id"])
    assert store.apps("owner") == []
    assert len(store.apps("member")) == 1
    assert "hash" not in json.dumps(store.apps("member"))


def test_disabled_store_blocks_issuance_exchange_and_verification(store):
    tokens, payload = flow(store)
    params, _ = request(store)
    store.set_enabled(False)
    assert store.verify(tokens["access_token"]) is None
    fails("temporarily_unavailable", client, store)
    fails("temporarily_unavailable", store.issue, params, "owner")
    fails("temporarily_unavailable", store.exchange, refresh(tokens, payload))
    store.set_enabled(True)
    assert store.verify(tokens["access_token"])
    store.revoke(tokens["refresh_token"])
    assert store.verify(tokens["access_token"]) is None


def test_concurrent_code_exchange_one_winner_replay_revokes(store):
    params, verifier = request(store)
    payload = {
        "grant_type": "authorization_code",
        "client_id": params["client_id"],
        "redirect_uri": params["redirect_uri"],
        "code_verifier": verifier,
        "code": store.issue(params, "owner"),
    }

    def exchange():
        try:
            return store.exchange(payload)
        except OAuthError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: exchange(), range(2)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert "invalid_grant" in results
    winner = next(result for result in results if isinstance(result, dict))
    assert store.verify(winner["access_token"]) is None
