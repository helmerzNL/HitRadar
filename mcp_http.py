import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from quart import Response, abort, g, jsonify, redirect, render_template, request

from backups import finish_thread
from mcp import PROTOCOL_VERSIONS, TOOLS, dispatch
from oauth import OAuth, OAuthError, valid_redirect_uri

MESSAGES = json.loads(Path(__file__).with_name("mcp_messages.json").read_text(encoding="utf-8"))
BODY_LIMIT = 64 * 1024
PUBLIC_PATHS = {
    "/mcp",
    "/oauth/register",
    "/oauth/token",
    "/oauth/revoke",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-authorization-server",
}


def valid_origin(origin):
    if not valid_redirect_uri(origin):
        return False
    parsed = urlsplit(origin)
    return parsed.scheme in {"https", "http"} and not (parsed.path or parsed.query or parsed.fragment)


def authority(origin):
    parsed = urlsplit(origin)
    return parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def locale():
    language = request.args.get("lang") or request.accept_languages.best_match(MESSAGES) or "en"
    return language if language in MESSAGES else "en"


def signed_consent(payload, secret):
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def read_consent(value, secret, account_id):
    if not isinstance(value, str) or len(value) > 16384:
        raise ValueError("Invalid consent")
    body, separator, signature = value.partition(".")
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not separator or not hmac.compare_digest(expected, signature):
        raise ValueError("Invalid consent signature")
    payload = json.loads(base64.urlsafe_b64decode(body))
    if payload["account_id"] != account_id or payload["expires"] <= time.time():
        raise ValueError("Consent expired or belongs to another user")
    return payload["authorization"]


def authorization_redirect(params, **values):
    parsed = urlsplit(params["redirect_uri"])
    query = parse_qsl(parsed.query, keep_blank_values=True)
    query.extend({"state": params.get("state", ""), **values}.items())
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


def register_routes(app, auth, charts, lookup, version, asset_version):
    store = OAuth(auth)
    allowed_origins = {auth.origin}
    for origin in os.environ.get("HITRADAR_MCP_ORIGINS", "").split(","):
        origin = origin.strip().rstrip("/")
        if not origin:
            continue
        if not valid_origin(origin):
            raise RuntimeError("HITRADAR_MCP_ORIGINS must contain HTTPS origins or HTTP loopback origins.")
        allowed_origins.add(origin)

    def origin_allowed(origin):
        # Public HTTPS clients use their own bearer grants, never ambient web cookies.
        # Local installations keep an exact allowlist instead of opening LAN access.
        return origin in allowed_origins or (
            auth.secure and valid_origin(origin) and urlsplit(origin).scheme == "https"
        )

    @app.before_request
    async def mcp_guard():
        if request.path not in PUBLIC_PATHS and request.path != "/oauth/authorize":
            return
        if not await finish_thread(auth.owner) or not (await finish_thread(store.status))["enabled"]:
            return jsonify(error="mcp_disabled"), 404
        # Pin the destination authority as well as checking Origin. Never derive it
        # from Forwarded headers: a rebinding hostname must not reach this service.
        target = f"{urlsplit(auth.origin).scheme}://{request.host}"
        if not valid_origin(target) or authority(target) != authority(auth.origin):
            return jsonify(error="invalid_host", error_description="Use the configured HitRadar host."), 403
        if request.path in PUBLIC_PATHS:
            origin = request.headers.get("Origin")
            if origin is not None and not origin_allowed(origin):
                return jsonify(
                    error="invalid_origin",
                    error_description="Use an HTTPS client origin or a configured local browser origin.",
                ), 403
        if request.method == "POST" and (
            (request.content_length or 0) > BODY_LIMIT or len(await request.get_data()) > BODY_LIMIT
        ):
            abort(413)
        if request.method == "OPTIONS" and request.path in PUBLIC_PATHS:
            return Response(status=204)

    @app.after_request
    async def mcp_headers(response):
        if request.path in PUBLIC_PATHS or request.path == "/oauth/authorize":
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Frame-Options"] = "DENY"
        if request.path in PUBLIC_PATHS:
            origin = request.headers.get("Origin")
            response.headers.add("Vary", "Origin")
            if response.status_code != 403 and origin is not None and origin_allowed(origin):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Allow-Headers"] = (
                    "Authorization, Content-Type, MCP-Protocol-Version, MCP-Session-Id"
                )
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
                response.headers["Access-Control-Expose-Headers"] = "WWW-Authenticate, MCP-Protocol-Version"
        return response

    @app.get("/.well-known/oauth-protected-resource")
    @app.get("/.well-known/oauth-protected-resource/mcp")
    async def resource_metadata():
        return jsonify(
            resource=f"{auth.origin}/mcp",
            authorization_servers=[auth.origin],
            scopes_supported=["mcp.read"],
            bearer_methods_supported=["header"],
        )

    @app.get("/.well-known/oauth-authorization-server")
    async def server_metadata():
        return jsonify(
            issuer=auth.origin,
            authorization_endpoint=f"{auth.origin}/oauth/authorize",
            token_endpoint=f"{auth.origin}/oauth/token",
            registration_endpoint=f"{auth.origin}/oauth/register",
            revocation_endpoint=f"{auth.origin}/oauth/revoke",
            response_types_supported=["code"],
            grant_types_supported=["authorization_code", "refresh_token"],
            code_challenge_methods_supported=["S256"],
            token_endpoint_auth_methods_supported=["none"],
            scopes_supported=["mcp.read"],
            authorization_response_iss_parameter_supported=True,
        )

    async def token_payload():
        if request.is_json:
            payload = await request.get_json()
        else:
            form = await request.form
            if any(len(form.getlist(key)) != 1 for key in form):
                abort(400)
            payload = form.to_dict()
        if not isinstance(payload, dict):
            abort(400)
        return payload

    @app.post("/oauth/register")
    async def oauth_register():
        payload = await request.get_json()
        if not isinstance(payload, dict):
            return jsonify(error="invalid_client_metadata"), 400
        try:
            return jsonify(await finish_thread(store.register, payload)), 201
        except OAuthError as error:
            return jsonify(error=error.code), 400

    @app.route("/oauth/authorize", methods=["GET", "POST"])
    async def oauth_authorize():
        language = locale()
        copy = MESSAGES[language]
        account = await auth.account()
        if request.method == "GET":
            if any(len(request.args.getlist(key)) != 1 for key in request.args):
                abort(400)
            try:
                params = await finish_thread(store.authorization, request.args.to_dict())
            except OAuthError:
                return await render_template("oauth.html", locale=language, mcp_copy=copy, invalid=True), 400
            if not account:
                return redirect("/?" + urlencode({"next": request.full_path.rstrip("?"), "lang": language}))
            consent = signed_consent(
                {
                    "account_id": account["id"],
                    "expires": int(time.time()) + 600,
                    "authorization": params,
                },
                await finish_thread(store.secret),
            )
            # Chromium applies form-action to the POST's external redirect too.
            # authorization() has validated this URI and its registration; never
            # interpolate its path/query (which may contain CSP delimiters).
            callback = urlsplit(params["redirect_uri"])
            g.oauth_callback_source = (
                f"{callback.scheme}://{callback.netloc}"
                if callback.scheme in {"http", "https"}
                else f"{callback.scheme}:"
            )
            return await render_template(
                "oauth.html",
                locale=language,
                mcp_copy=copy,
                account=account,
                client_name=params["client_name"],
                redirect_uri=params["redirect_uri"],
                consent=consent,
                asset_version=asset_version,
            )
        if not account:
            abort(401)
        if request.headers.get("Origin") != auth.origin:
            abort(403)
        form = await request.form
        if any(len(form.getlist(key)) != 1 for key in form):
            abort(400)
        try:
            params = read_consent(form.get("consent"), await finish_thread(store.secret), account["id"])
        except ValueError:
            abort(400)
        if form.get("decision") == "deny":
            try:
                params = await finish_thread(
                    store.authorization,
                    {**params, "response_type": "code", "code_challenge_method": "S256"},
                )
            except OAuthError as error:
                return jsonify(error=error.code), 400
            return redirect(authorization_redirect(params, error="access_denied", iss=auth.origin))
        if form.get("decision") != "allow":
            abort(400)
        try:
            code = await finish_thread(store.issue, params, account["id"])
        except OAuthError as error:
            return jsonify(error=error.code), 400
        return redirect(authorization_redirect(params, code=code, iss=auth.origin))

    @app.post("/oauth/token")
    async def oauth_token():
        payload = await token_payload()
        try:
            return jsonify(await finish_thread(store.exchange, payload))
        except OAuthError as error:
            return jsonify(error=error.code), 400

    @app.post("/oauth/revoke")
    async def oauth_revoke():
        payload = await token_payload()
        token = payload.get("token")
        client_id = payload.get("client_id")
        if not isinstance(token, str) or (client_id is not None and not isinstance(client_id, str)):
            return jsonify(error="invalid_request"), 400
        await finish_thread(store.revoke, token, client_id)
        return Response(status=200)

    @app.route("/mcp", methods=["GET", "POST", "DELETE"])
    async def mcp_endpoint():
        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        account = await finish_thread(store.verify, token) if scheme.lower() == "bearer" else None
        if not account:
            response = jsonify(error="invalid_token" if authorization else "unauthorized")
            response.status_code = 401
            response.headers["WWW-Authenticate"] = (
                f'Bearer resource_metadata="{auth.origin}/.well-known/oauth-protected-resource/mcp"'
                + ', scope="mcp.read"'
                + (', error="invalid_token"' if authorization else "")
            )
            return response
        if request.method != "POST":
            return Response(status=405, headers={"Allow": "POST"})
        protocol = request.headers.get("MCP-Protocol-Version", "2025-03-26")
        if protocol not in PROTOCOL_VERSIONS:
            return jsonify(error="unsupported_protocol_version"), 400
        if request.mimetype != "application/json":
            abort(415)
        try:
            message = json.loads(await request.get_data())
        except ValueError, UnicodeDecodeError:
            return jsonify(jsonrpc="2.0", id=None, error={"code": -32700, "message": "Parse error"}), 400
        result = await dispatch(message, charts, lookup, version)
        if result is None:
            return Response(status=202)
        return jsonify(result)

    @app.get("/api/auth/mcp")
    async def apps():
        account = await auth.require_account()
        status = await finish_thread(store.status)
        return jsonify(
            **status,
            available=bool(await finish_thread(auth.owner)),
            apps=await finish_thread(store.apps, account["id"]),
            tools=TOOLS,
        )

    @app.post("/api/auth/mcp/settings")
    async def mcp_settings():
        await auth.require_account(owner=True)
        payload = await request.get_json()
        if (
            not isinstance(payload, dict)
            or set(payload) != {"enabled"}
            or not isinstance(payload["enabled"], bool)
        ):
            abort(400)
        await finish_thread(store.set_enabled, payload["enabled"])
        return jsonify(ok=True)

    @app.post("/api/auth/mcp/apps/<family>/remove")
    async def mcp_remove(family):
        account = await auth.require_account()
        if not await finish_thread(store.remove_app, account["id"], family):
            abort(404)
        return jsonify(ok=True)

    return store
