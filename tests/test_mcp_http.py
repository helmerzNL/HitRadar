import asyncio
import base64
import hashlib
import html
import json
import re
import secrets
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from quart.testing import QuartClient
from werkzeug.datastructures import Headers

import app
from auth import digest
from mcp import TOOLS
from mcp_http import BODY_LIMIT, MESSAGES

ORIGIN = "https://hitradar.example.com"
HEADERS = {"Origin": ORIGIN}
VERIFIER = "a" * 43
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


class MCPClient(QuartClient):
    async def open(self, path, *, headers=None, **kwargs):
        headers = Headers(headers)
        headers.setdefault("Host", self.app.config["MCP_TEST_HOST"])
        return await super().open(path, headers=headers, **kwargs)


async def installation(monkeypatch, tmp_path, *, owner=True):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_ORIGIN", ORIGIN)
    monkeypatch.setenv("HITRADAR_MCP_ENABLED", "true")
    monkeypatch.delenv("HITRADAR_MCP_ORIGINS", raising=False)
    instance = app.create_app()
    instance.config["MCP_TEST_HOST"] = urlsplit(ORIGIN).netloc
    instance.test_client_class = MCPClient
    await instance.startup()
    client = instance.test_client(use_cookies=False)
    cookies = {}
    if owner:
        with closing(sqlite3.connect(tmp_path / "auth.sqlite3")) as db, db:
            for user in ("owner", "member"):
                session = secrets.token_urlsafe(32)
                db.execute(
                    "INSERT INTO accounts(id, handle, name, avatar) VALUES (?, ?, ?, NULL)",
                    (user, user.encode(), user),
                )
                db.execute(
                    "INSERT INTO passkeys VALUES (?, ?, ?, 0, 'Passkey')", (user.encode(), user, b"key")
                )
                db.execute(
                    "INSERT INTO sessions(token, expires, account_id) VALUES (?, ?, ?)",
                    (digest(session), int(time.time()) + 3600, user),
                )
                cookies[user] = {"Cookie": f"__Host-hitradar={session}", **HEADERS}
    return instance, client, cookies


async def authorization(client, *, headers=None, redirect_uri="https://assistant.example/callback"):
    registered = await client.post(
        "/oauth/register",
        json={"client_name": "Test <assistant>", "redirect_uris": [redirect_uri]},
        headers=headers,
    )
    assert registered.status_code == 201
    client_id = (await registered.get_json())["client_id"]
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": CHALLENGE,
        "scope": "mcp.read",
        "resource": ORIGIN + "/mcp",
        "state": "opaque+state&value",
    }
    return client_id, params, "/oauth/authorize?" + urlencode(params)


async def grant(client, cookies, *, headers=None, registered=None):
    client_id, params, url = registered or await authorization(client, headers=headers)
    page = await client.get(url, headers=cookies["member"])
    assert page.status_code == 200
    markup = await page.get_data(as_text=True)
    assert "Test &lt;assistant&gt;" in markup
    assert html.escape(params["redirect_uri"]) in markup
    signed = html.unescape(re.search(r'name="consent" value="([^"]+)"', markup)[1])
    approved = await client.post(
        "/oauth/authorize", form={"consent": signed, "decision": "allow"}, headers=cookies["member"]
    )
    assert approved.status_code == 302
    query = parse_qs(urlsplit(approved.headers["Location"]).query)
    assert query["state"] == [params["state"]]
    assert query["iss"] == [ORIGIN]
    response = await client.post(
        "/oauth/token",
        form={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": query["code"][0],
            "redirect_uri": params["redirect_uri"],
            "code_verifier": VERIFIER,
            "resource": params["resource"],
        },
        headers=headers,
    )
    assert response.status_code == 200
    tokens = await response.get_json()
    return {"Authorization": "Bearer " + tokens["access_token"]}, tokens, signed


def test_discovery_auth_origin_cors_and_limits(monkeypatch, tmp_path):
    async def check():
        _, client, _ = await installation(monkeypatch, tmp_path, owner=False)
        assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 404
        with closing(sqlite3.connect(tmp_path / "auth.sqlite3")) as db, db:
            db.execute("INSERT INTO accounts(id, handle, name) VALUES ('owner', ?, 'Owner')", (b"owner",))
        metadata = await client.get("/.well-known/oauth-authorization-server")
        data = await metadata.get_json()
        assert data["issuer"] == ORIGIN
        assert data["code_challenge_methods_supported"] == ["S256"]
        assert data["token_endpoint_auth_methods_supported"] == ["none"]
        for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            assert (await (await client.get(path)).get_json())["resource"] == ORIGIN + "/mcp"
        missing = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert missing.status_code == 401
        assert 'resource_metadata="' + ORIGIN in missing.headers["WWW-Authenticate"]
        assert missing.headers["Cache-Control"] == "no-store"
        allowed = {"Origin": "https://claude.ai"}
        preflight = await client.options("/mcp", headers=allowed)
        assert preflight.status_code == 204
        assert preflight.headers["Access-Control-Allow-Origin"] == allowed["Origin"]
        assert "Access-Control-Allow-Credentials" not in preflight.headers
        assert (await client.options("/mcp", headers={"Origin": "http://evil.example"})).status_code == 403
        assert (
            "Access-Control-Allow-Origin" not in (await client.get("/api/version", headers=allowed)).headers
        )
        assert (await client.post("/oauth/register", data=b"x" * (BODY_LIMIT + 1))).status_code == 413
        assert (
            await client.get("/oauth/authorize?client_id=unknown&redirect_uri=https://evil.example")
        ).status_code == 400

    asyncio.run(check())


def test_consent_login_return_integrity_and_user_binding(monkeypatch, tmp_path):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        _, _, url = await authorization(client)
        login = await client.get(url)
        assert login.status_code == 302
        next_params = parse_qs(urlsplit(login.headers["Location"]).query)
        assert next_params["next"] == [url]
        page = await client.get(url, headers=cookies["member"])
        assert page.headers["X-Frame-Options"] == "DENY"
        assert page.headers["Cache-Control"] == "no-store"
        signed = html.unescape(
            re.search(r'name="consent" value="([^"]+)"', await page.get_data(as_text=True))[1]
        )
        for headers, signature, expected in (
            (cookies["member"], signed[:-1] + ("a" if signed[-1] != "a" else "b"), 400),
            (cookies["owner"], signed, 400),
            ({**cookies["member"], "Origin": "https://evil.example"}, signed, 403),
            ({key: value for key, value in cookies["member"].items() if key != "Origin"}, signed, 403),
            ({}, signed, 401),
        ):
            for decision in ("allow", "deny"):
                response = await client.post(
                    "/oauth/authorize", form={"consent": signature, "decision": decision}, headers=headers
                )
                assert response.status_code == expected
                assert "Location" not in response.headers
        denied = await client.post(
            "/oauth/authorize", form={"consent": signed, "decision": "deny"}, headers=cookies["member"]
        )
        assert parse_qs(urlsplit(denied.headers["Location"]).query)["error"] == ["access_denied"]

    asyncio.run(check())


@pytest.mark.parametrize(
    "callback,source",
    [
        ("https://claude.ai/api/mcp/auth_callback", "https://claude.ai"),
        (
            "https://assistant.example:8443/callback?next=%3B&x=';form-action=*",
            "https://assistant.example:8443",
        ),
        ("http://127.0.0.1:54321/callback", "http://127.0.0.1:54321"),
        ("http://[::1]:54321/callback", "http://[::1]:54321"),
        ("vscode://client/callback", "vscode:"),
        ("cursor://client/callback", "cursor:"),
    ],
)
def test_consent_csp_allows_only_validated_callback_source(monkeypatch, tmp_path, callback, source):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        _, params, url = await authorization(client, redirect_uri=callback)
        baseline = (await client.get("/")).headers["Content-Security-Policy"]
        assert "form-action 'self';" in baseline
        login = await client.get(url)
        assert login.headers["Content-Security-Policy"] == baseline
        page = await client.get(url, headers=cookies["member"])
        assert page.headers["Content-Security-Policy"] == baseline.replace(
            "form-action 'self';", f"form-action 'self' {source};"
        )
        signed = html.unescape(
            re.search(r'name="consent" value="([^"]+)"', await page.get_data(as_text=True))[1]
        )
        for decision in ("allow", "deny"):
            response = await client.post(
                "/oauth/authorize", form={"consent": signed, "decision": decision}, headers=cookies["member"]
            )
            assert response.status_code == 302
            query = parse_qs(urlsplit(response.headers["Location"]).query)
            assert query["state"] == [params["state"]]
            assert query["iss"] == [ORIGIN]
            assert ("code" in query) if decision == "allow" else query["error"] == ["access_denied"]
            assert response.headers["Content-Security-Policy"] == baseline
        invalid = await client.get(
            url.replace(
                urlencode({"redirect_uri": callback}), urlencode({"redirect_uri": "https://evil.example"})
            ),
            headers=cookies["member"],
        )
        assert invalid.status_code == 400
        assert invalid.headers["Content-Security-Policy"] == baseline
        with closing(sqlite3.connect(tmp_path / "auth.sqlite3")) as db, db:
            db.execute("DELETE FROM oauth_clients")
        for decision in ("allow", "deny"):
            response = await client.post(
                "/oauth/authorize", form={"consent": signed, "decision": decision}, headers=cookies["member"]
            )
            assert response.status_code == 400
            assert "Location" not in response.headers
            assert response.headers["Content-Security-Policy"] == baseline

    asyncio.run(check())


def test_remote_origins_host_pinning_and_cookie_separation(monkeypatch, tmp_path):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        for origin in ("https://claude.ai", "https://browser-assistant.example:8443"):
            headers = {"Origin": origin}
            for path in (
                "/.well-known/oauth-protected-resource/mcp",
                "/.well-known/oauth-authorization-server",
            ):
                response = await client.get(path, headers=headers)
                assert response.status_code == 200
                assert response.headers["Access-Control-Allow-Origin"] == origin
            missing = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={**cookies["member"], **headers},
            )
            assert missing.status_code == 401
            assert 'scope="mcp.read"' in missing.headers["WWW-Authenticate"]
            assert missing.headers["Access-Control-Allow-Origin"] == origin
            assert "Access-Control-Allow-Credentials" not in missing.headers
        for origin in (
            "null",
            "",
            "http://evil.example",
            "https://user@evil.example",
            "https://evil.example/path",
            "https://evil.example?query",
            "https://evil.example:65536",
            "https://evil.example\\path",
        ):
            response = await client.options("/mcp", headers={"Origin": origin})
            assert response.status_code == 403
            assert (await response.get_json())["error"] == "invalid_origin"
            assert "Access-Control-Allow-Origin" not in response.headers
        bearer, _, _ = await grant(client, cookies)
        for host in ("evil.example", "hitradar.example.com.evil", "hitradar.example.com:444"):
            headers = {
                **bearer,
                "Host": host,
                "Origin": "https://claude.ai",
                "Forwarded": "host=hitradar.example.com;proto=https",
                "X-Forwarded-Host": "hitradar.example.com",
                "X-Forwarded-Proto": "https",
            }
            for path in ("/mcp", "/oauth/token", "/oauth/authorize"):
                response = await client.post(path, json={}, headers=headers)
                assert response.status_code == 403
                assert (await response.get_json())["error"] == "invalid_host"
                assert "Access-Control-Allow-Origin" not in response.headers
            for path in (
                "/.well-known/oauth-protected-resource/mcp",
                "/.well-known/oauth-authorization-server",
            ):
                for origin_headers in (
                    headers,
                    {key: value for key, value in headers.items() if key != "Origin"},
                ):
                    response = await client.get(path, headers=origin_headers)
                    assert response.status_code == 403
                    assert (await response.get_json())["error"] == "invalid_host"
                    assert "Access-Control-Allow-Origin" not in response.headers
        # Reverse proxies may use HTTP internally; Host is the configured public authority.
        assert (
            await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={**bearer, "Host": "HITRADAR.EXAMPLE.COM:443"},
            )
        ).status_code == 200
        for path in ("/api/auth/mcp", "/api/auth/mcp/settings"):
            response = await client.post(
                path,
                json={},
                headers={
                    **cookies["owner"],
                    "Origin": "https://claude.ai",
                },
            )
            assert response.status_code == 403
            assert "Access-Control-Allow-Origin" not in response.headers

    asyncio.run(check())


def test_local_deployment_keeps_explicit_browser_origins(monkeypatch, tmp_path):
    async def check():
        previous, _, _ = await installation(monkeypatch, tmp_path)
        await previous.shutdown()
        monkeypatch.setenv("HITRADAR_ORIGIN", "http://localhost:7272")
        monkeypatch.setenv("HITRADAR_MCP_ORIGINS", "http://127.0.0.1:6274")
        instance = app.create_app()
        instance.config["MCP_TEST_HOST"] = "localhost:7272"
        instance.test_client_class = MCPClient
        await instance.startup()
        client = instance.test_client(use_cookies=False)
        for origin in ("http://localhost:7272", "http://127.0.0.1:6274"):
            response = await client.options("/mcp", headers={"Origin": origin})
            assert response.status_code == 204
            assert response.headers["Access-Control-Allow-Origin"] == origin
        for origin in ("https://evil.example", "http://127.0.0.1:9999", "http://evil.example"):
            assert (await client.options("/mcp", headers={"Origin": origin})).status_code == 403
        assert (await client.post("/mcp", json={})).status_code == 401
        assert (await client.post("/mcp", json={}, headers={"Host": "evil.example:7272"})).status_code == 403

    asyncio.run(check())


def test_simultaneous_grants_refresh_and_individual_revocation(monkeypatch, tmp_path):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        remote = {"Origin": "https://claude.ai"}
        hosted = await authorization(
            client,
            headers=remote,
            redirect_uri="https://claude.ai/api/mcp/auth_callback",
        )
        native = await authorization(client, redirect_uri="http://localhost/callback")
        client_id, params, _ = native
        params["redirect_uri"] = "http://localhost:3118/callback"
        native = (client_id, params, "/oauth/authorize?" + urlencode(params))
        grants, families = [], []
        for registration, headers in ((hosted, remote), (hosted, remote), (native, None)):
            bearer, tokens, _ = await grant(client, cookies, headers=headers, registered=registration)
            grants.append((bearer, tokens, registration[0]))
            apps = (await (await client.get("/api/auth/mcp", headers=cookies["member"])).get_json())["apps"]
            families.append(next(row["id"] for row in apps if row["id"] not in families))
        assert len({tokens["access_token"] for _, tokens, _ in grants}) == 3
        assert len({tokens["refresh_token"] for _, tokens, _ in grants}) == 3
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "Local compatibility check", "version": "1"},
            },
        }
        responses = await asyncio.gather(
            *(client.post("/mcp", json=message, headers={**bearer, **remote}) for bearer, _, _ in grants)
        )
        for response in responses:
            assert response.status_code == 200
            result = (await response.get_json())["result"]
            assert result["protocolVersion"] == "2025-11-25"
            assert result["capabilities"] == {"tools": {"listChanged": False}}
        rotated = await client.post(
            "/oauth/token",
            form={
                "grant_type": "refresh_token",
                "client_id": grants[0][2],
                "refresh_token": grants[0][1]["refresh_token"],
                "resource": ORIGIN + "/mcp",
            },
            headers=remote,
        )
        assert rotated.status_code == 200
        rotated_tokens = await rotated.get_json()
        assert rotated_tokens["refresh_token"] != grants[0][1]["refresh_token"]
        assert (
            await client.post(f"/api/auth/mcp/apps/{families[1]}/remove", json={}, headers=cookies["owner"])
        ).status_code == 404
        assert (
            await client.post(
                f"/api/auth/mcp/apps/{families[1]}/remove", json={}, headers={**cookies["member"], **remote}
            )
        ).status_code == 403
        assert (
            await client.post(
                "/oauth/revoke",
                form={
                    "token": rotated_tokens["refresh_token"],
                    "client_id": grants[0][2],
                },
                headers=remote,
            )
        ).status_code == 200
        for token in (grants[0][1]["access_token"], rotated_tokens["access_token"]):
            assert (
                await client.post(
                    "/mcp",
                    json=message,
                    headers={
                        "Authorization": "Bearer " + token,
                        **remote,
                    },
                )
            ).status_code == 401
        assert (
            await client.post(f"/api/auth/mcp/apps/{families[1]}/remove", json={}, headers=cookies["member"])
        ).status_code == 200
        assert (await client.post("/mcp", json=message, headers=grants[1][0])).status_code == 401
        assert (await client.post("/mcp", json=message, headers=grants[2][0])).status_code == 200
        for index in (0, 1):
            denied = await client.post(
                "/oauth/token",
                form={
                    "grant_type": "refresh_token",
                    "client_id": grants[index][2],
                    "refresh_token": rotated_tokens["refresh_token"]
                    if index == 0
                    else grants[index][1]["refresh_token"],
                },
                headers=remote,
            )
            assert denied.status_code == 400
            assert (await denied.get_json())["error"] == "invalid_grant"
        own = (await (await client.get("/api/auth/mcp", headers=cookies["member"])).get_json())["apps"]
        assert [row["id"] for row in own] == [families[2]]
        assert (await (await client.get("/api/auth/mcp", headers=cookies["owner"])).get_json())["apps"] == []

    asyncio.run(check())


def test_oauth_mcp_and_per_user_management_end_to_end(monkeypatch, tmp_path):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        bearer, tokens, _ = await grant(client, cookies)
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        assert (await client.post("/mcp", json=message, headers=cookies["member"])).status_code == 401
        assert (await client.get("/api/charts", headers=bearer)).status_code == 401
        assert (await client.get("/mcp", headers=bearer)).status_code == 405
        assert (await client.delete("/mcp", headers=bearer)).headers["Allow"] == "POST"
        result = await (await client.post("/mcp", json=message, headers=bearer)).get_json()
        assert result["result"]["tools"]
        assert all(tool["annotations"]["readOnlyHint"] for tool in result["result"]["tools"])
        invalid_version = await client.post(
            "/mcp", json=message, headers={**bearer, "MCP-Protocol-Version": "2099-01-01"}
        )
        assert invalid_version.status_code == 400
        notification = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=bearer
        )
        assert notification.status_code == 202
        assert await notification.get_data() == b""
        invalid = await client.post("/mcp", data=b"{", headers={**bearer, "Content-Type": "application/json"})
        assert invalid.status_code == 400
        assert (await invalid.get_json())["error"]["code"] == -32700
        batch = await (await client.post("/mcp", json=[message], headers=bearer)).get_json()
        assert batch["error"]["code"] == -32600
        own = await (await client.get("/api/auth/mcp", headers=cookies["member"])).get_json()
        other = await (await client.get("/api/auth/mcp", headers=cookies["owner"])).get_json()
        assert len(own["apps"]) == 1
        assert other["apps"] == []
        assert tokens["access_token"] not in json.dumps(own)
        family = own["apps"][0]["id"]
        assert (
            await client.post(f"/api/auth/mcp/apps/{family}/remove", json={}, headers=cookies["owner"])
        ).status_code == 404
        assert (
            await client.post("/api/auth/mcp/settings", json={"enabled": False}, headers=cookies["member"])
        ).status_code == 403
        assert (
            await client.post("/api/auth/mcp/settings", json={"enabled": False}, headers=cookies["owner"])
        ).status_code == 200
        assert (await client.post("/mcp", json=message, headers=bearer)).status_code == 404
        assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 404
        assert (
            await client.post("/api/auth/mcp/settings", json={"enabled": True}, headers=cookies["owner"])
        ).status_code == 200
        assert (await client.post("/mcp", json=message, headers=bearer)).status_code == 200
        assert (
            await client.post(f"/api/auth/mcp/apps/{family}/remove", json={}, headers=cookies["member"])
        ).status_code == 200
        assert (await client.post("/mcp", json=message, headers=bearer)).status_code == 401

    asyncio.run(check())


def test_profile_and_consent_are_available_in_all_languages(monkeypatch, tmp_path):
    async def check():
        _, client, cookies = await installation(monkeypatch, tmp_path)
        _, _, url = await authorization(client)
        for language, copy in MESSAGES.items():
            assert copy.keys() == MESSAGES["en"].keys()
            profile = await client.get(f"/profile/ai?lang={language}", headers=cookies["member"])
            markup = await profile.get_data(as_text=True)
            assert profile.status_code == 200
            assert profile.headers["Cache-Control"] == "no-store"
            assert 'id="mcp-apps"' in markup
            assert 'id="mcp-settings"' not in markup
            assert html.escape(copy["title"]) in markup
            assert copy["copy"] in html.unescape(markup)
            assert "built-in method" not in markup
            assert f'href="/profile?lang={language}"' in markup
            assert f'href="/profile/ai?lang={language}" aria-current="page"' in markup
            assert markup.count('class="mcp-guide"') == 4
            assert '<pre class="mcp-code"><code id="mcp-cli">' in markup
            assert '<pre class="mcp-code"><code id="mcp-vscode">' in markup
            assert copy["tool_titles"].keys() == {tool["name"] for tool in TOOLS}
            assert all(title and title != name for name, title in copy["tool_titles"].items())
            if language != "en":
                assert all(
                    title != MESSAGES["en"]["tool_titles"][name]
                    for name, title in copy["tool_titles"].items()
                )
                assert copy["read_only"] != MESSAGES["en"]["read_only"]
            owner = await client.get(f"/profile/ai?lang={language}", headers=cookies["owner"])
            owner_markup = await owner.get_data(as_text=True)
            cards = ["mcp-owner", "mcp-connect", "mcp-tools-card", "mcp-connections-card"]
            offsets = [owner_markup.index(f'id="{card}"') for card in cards]
            assert offsets == sorted(offsets)
            assert 'id="mcp-settings"' in owner_markup
            assert 'id="mcp-origin" readonly' in owner_markup
            assert "HITRADAR_ORIGIN" in owner_markup
            for path in ("/profile", "/settings"):
                general = await client.get(f"{path}?lang={language}", headers=cookies["owner"])
                general_markup = await general.get_data(as_text=True)
                assert 'id="mcp-apps"' not in general_markup
                assert "/static/mcp.js" not in general_markup
                assert f'href="/profile/ai?lang={language}"' in general_markup
            consent = await client.get(url + "&lang=" + language, headers=cookies["member"])
            assert f'<html lang="{language}">' in await consent.get_data(as_text=True)

    asyncio.run(check())


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is needed to exercise the MCP UI")
def test_mcp_ui_states_examples_copy_and_revoke():
    source = (Path(__file__).resolve().parents[1] / "static" / "mcp.js").read_text(encoding="utf-8")
    harness = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor() { this.children=[]; this.hidden=false; this.disabled=false; this.textContent=""; this.isConnected=true; this.events={}; }
  append(...children) { this.children.push(...children); children.forEach(child=>child.parent=this); }
  replaceChildren(...children) { this.children.forEach(child=>child.isConnected=false); this.children=[]; this.append(...children); }
  remove() { this.parent.children=this.parent.children.filter(child=>child!==this); this.isConnected=false; }
  setAttribute(key,value) { this[key]=value; }
  addEventListener(key,fn) { this.events[key]=fn; }
  querySelectorAll(selector) {
    const children=this.children.flatMap(child=>[child,...child.querySelectorAll(selector)]);
    return children.filter(child=>selector==="button" ? child.tag==="button" : child.tag==="button" || child.type==="checkbox");
  }
  select() { this.selected=true; }
}
async function check(owner) {
  const ids={};
  for (const id of ["mcp-apps","mcp-status","mcp-settings","mcp-origin","mcp-connect-body","mcp-tools-card",
    "mcp-connections-card","mcp-url","mcp-warning","mcp-cli","mcp-vscode","mcp-tools","mcp-connections",
    "mcp-connections-status","mcp-settings-status","mcp-copy","mcp-copy-status","mcp-retry","mcp-retry-action"])
    ids[id]=new Element();
  const copy={failed:"Failed",confirm:"Confirm",revoke:"Revoke",empty:"Empty",saved:"Saved",disabled:"Disabled",
    noOwner:"No owner",loading:"Loading",copied:"Copied",revoked:"Revoked",readOnly:"Read only",
    toolTitles:JSON.stringify({search_tracks:"Search tracks"})};
  ids["mcp-apps"].dataset=copy;
  const checkbox=new Element(); checkbox.type="checkbox";
  const save=new Element(); save.tag="button";
  ids["mcp-settings"].elements={enabled:checkbox};
  ids["mcp-settings"].append(checkbox,save);
  if (!owner) delete ids["mcp-settings"];
  ids["mcp-apps"].append(ids["mcp-connections"],...(owner?[ids["mcp-settings"]]:[]));
  let data={enabled:true,available:true,url:"https://hitradar.example.com/mcp",
    tools:[{name:"search_tracks",description:"RAW PROTOCOL DESCRIPTION"}],apps:[]};
  let fail=false, failRead=false, copied, confirm=false, removals=0, settings=0, release;
  const ready=new Promise(resolve=>release=resolve);
  let first=true;
  const context={URL,JSON,console,document:{getElementById:id=>ids[id]||null,createElement:tag=>{
    const item=new Element(); item.tag=tag; return item;
  }},navigator:{clipboard:{writeText:async value=>{copied=value;}}},window:{confirm:()=>confirm},
  fetch:async(path,options)=>{
    if (first) { first=false; await ready; }
    if (fail || (failRead && options?.method!=="POST")) return {ok:false,status:503};
    if (path.endsWith("/remove")) {
      removals++;
      data.apps=data.apps.filter(app=>path!==`/api/auth/mcp/apps/${encodeURIComponent(app.id)}/remove`);
    }
    if (path.endsWith("/settings")) { settings++; data.enabled=JSON.parse(options.body).enabled; }
    return {ok:true,json:async()=>structuredClone(data)};
  }};
  const settle=async()=>{for(let i=0;i<12;i++) await new Promise(resolve=>setImmediate(resolve));};
  vm.runInNewContext(SOURCE,context);
  assert.equal(ids["mcp-status"].textContent,"Loading");
  if(owner) assert.equal(save.disabled,true);
  release(); await settle();
  const visible=expected=>{for(const id of ["mcp-connect-body","mcp-tools-card","mcp-connections-card"])
    assert.equal(ids[id].hidden,!expected);};
  visible(true);
  assert.equal(ids["mcp-connections"].children[0].textContent,"Empty");
  assert.equal(ids["mcp-tools"].children[0].children[0].textContent,"Search tracks");
  assert.equal(ids["mcp-tools"].children[0].children[1].textContent,"Read only");
  const json=ids["mcp-vscode"].textContent;
  assert.ok(json.includes("\n  "));
  assert.equal(JSON.parse(json).servers.hitradar.url,data.url);
  assert.equal(ids["mcp-cli"].textContent.replace(/\\\n\s*/g,""),"claude mcp add --transport http hitradar '"+data.url+"'");
  await ids["mcp-copy"].events.click();
  assert.equal(copied,data.url);
  assert.equal(ids["mcp-copy-status"].textContent,"Copied");
  context.navigator.clipboard.writeText=async()=>{throw Error("clipboard");};
  await ids["mcp-copy"].events.click();
  assert.equal(ids["mcp-copy-status"].textContent,"Failed");
  for(const state of [{enabled:false,available:true,message:"Disabled"},{enabled:true,available:false,message:"No owner"}]) {
    Object.assign(data,state);
    await ids["mcp-retry"].events.click(); visible(false);
    assert.equal(ids["mcp-status"].textContent,state.message);
  }
  Object.assign(data,{enabled:true,available:true,apps:[
    {id:"abc/def",name:"<Assistant>"},{id:"second",name:"<Assistant>"}
  ]});
  await ids["mcp-retry"].events.click(); visible(true);
  assert.equal(ids["mcp-connections"].children.length,2);
  let revoke=ids["mcp-connections"].children[0].children[1].children[0];
  await revoke.events.click(); assert.equal(removals,0);
  confirm=true; fail=true;
  await revoke.events.click(); assert.equal(removals,0);
  assert.equal(ids["mcp-connections"].children[0].children[1].children[1].textContent,"Failed");
  assert.equal(revoke.disabled,false);
  fail=false;
  await revoke.events.click(); assert.equal(removals,1);
  assert.equal(ids["mcp-connections"].children.length,1);
  assert.equal(data.apps[0].id,"second");
  revoke=ids["mcp-connections"].children[0].children[1].children[0];
  await revoke.events.click(); assert.equal(removals,2);
  assert.equal(ids["mcp-connections"].children[0].textContent,"Empty");
  assert.equal(ids["mcp-connections-status"].textContent,"Revoked");
  fail=true; await ids["mcp-retry"].events.click(); visible(false);
  assert.equal(ids["mcp-status"].textContent,"Failed");
  assert.equal(ids["mcp-retry-action"].hidden,false);
  fail=false; await ids["mcp-retry"].events.click(); visible(true);
  assert.equal(ids["mcp-retry-action"].hidden,true);
  if(owner) {
    assert.equal(ids["mcp-origin"].value,"https://hitradar.example.com");
    checkbox.checked=false;
    await ids["mcp-settings"].events.submit({preventDefault(){}});
    assert.equal(settings,1); visible(false);
    assert.equal(ids["mcp-settings-status"].textContent,"Saved");
    checkbox.checked=true; failRead=true;
    await ids["mcp-settings"].events.submit({preventDefault(){}});
    visible(false); assert.equal(ids["mcp-settings-status"].textContent,"Failed");
    failRead=false; await ids["mcp-retry"].events.click(); visible(true);
  }
}
(async()=>{await check(true);await check(false);})().catch(error=>{console.error(error);process.exit(1)});
"""
    subprocess.run(["node", "-e", "const SOURCE=" + json.dumps(source) + ";" + harness], check=True)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is needed to exercise the real login handler")
def test_login_javascript_returns_only_to_local_consent():
    source = (Path(__file__).resolve().parents[1] / "static" / "auth.js").read_text()
    source = source.replace(
        source.splitlines()[0], "const ceremony = async () => {}; const supported = () => true;"
    )
    source = source.replace(source.splitlines()[1], "const inviteCode = null;")
    source = source.replace(source.splitlines()[2], "const copies = {en:{}};")
    harness = """
const vm = require("node:vm");
async function check(next, expected) {
  let submit, destination, reloaded = false;
  const form = {dataset:{phase:"login"}, querySelector:()=>({}), addEventListener:(_, fn)=>{submit=fn}};
  const location = {origin:"https://hitradar.example.com", search:"?next="+encodeURIComponent(next),
    hash:"", replace:(url)=>{destination=url}, reload:()=>{reloaded=true}};
  const context = {URL, URLSearchParams, console, location, navigator:{},
    document:{documentElement:{lang:"en"},getElementById:(id)=>id==="passkey"?form:id==="auth-status"?{}:null}};
  vm.runInNewContext(SOURCE, context);
  await submit({preventDefault(){}});
  if (expected ? destination!==expected : !reloaded || destination) throw Error("Unsafe or missing login return: "+next);
}
(async()=>{
 await check("/oauth/authorize?client_id=abc&state=test", "https://hitradar.example.com/oauth/authorize?client_id=abc&state=test");
 for (const value of ["https://evil.example/", "//evil.example/oauth/authorize?x", "/other", "http://[", "/oauth/authorize?x#fragment"])
   await check(value, value==="/oauth/authorize?x#fragment" ? "https://hitradar.example.com"+value : null);
})().catch(error=>{console.error(error);process.exit(1)});
"""
    subprocess.run(["node", "-e", "const SOURCE=" + json.dumps(source) + ";" + harness], check=True)
