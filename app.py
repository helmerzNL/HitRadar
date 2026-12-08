import asyncio
import base64
import binascii
import json
import os
import re
import sqlite3
import tempfile
import time
from contextlib import asynccontextmanager, closing
from hashlib import sha256
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import requests
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PIL import Image, UnidentifiedImageError
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from quart import Quart, Request, Response, abort, g, jsonify, render_template, request, send_from_directory

from analyses import Analyses, AnalysisProblem, identifier
from artists import Lookup
from auth import AVATAR_LIMIT, Auth, image_bytes
from backups import ZIP_LIMIT, BackupOperations, BackupProblem, Backups, Maintenance, finish_thread
from chart_statistics import Statistics
from charts import FILE_LIMIT, Charts, ImportProblem, edition_fields, import_review_reason, parse_file
from import_jobs import ImportJobs
from mcp_http import MESSAGES as MCP_MESSAGES
from mcp_http import register_routes as register_mcp_routes
from sources import Sources
from updates import ReleaseCheck

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()
MESSAGES = json.loads((ROOT / "messages.json").read_text(encoding="utf-8"))
CHART_MESSAGES = json.loads((ROOT / "chart_messages.json").read_text(encoding="utf-8"))
ACCOUNT_MESSAGES = json.loads((ROOT / "account_messages.json").read_text(encoding="utf-8"))
BACKUP_MESSAGES = json.loads((ROOT / "backup_messages.json").read_text(encoding="utf-8"))
ANALYSIS_MESSAGES = json.loads((ROOT / "analysis_messages.json").read_text(encoding="utf-8"))
STATISTICS_MESSAGES = json.loads((ROOT / "statistics_messages.json").read_text(encoding="utf-8"))
PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
WEB_PUSH_TTL = 300  # A test notification is useful for five minutes.
COUNTRY_CODES = """
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO
FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE
JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO
MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW
PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM
TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
"""
COUNTRIES = tuple(COUNTRY_CODES.split())
LANGUAGES = (
    ("nl", "Nederlands"),
    ("en", "English"),
    ("it", "Italiano"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("es", "Español"),
)


class BackupRequest(Request):
    def __init__(self, method, scheme, path, *args, **kwargs):
        limit = None
        if path == "/api/backups/upload" and method == "POST":
            limit = ZIP_LIMIT
            kwargs["body_timeout"] = 300
        elif method == "POST" and re.fullmatch(r"/api/charts/catalog/[a-f0-9]{32}(/delete)?", path):
            limit = 8192 if path.endswith("/delete") else AVATAR_LIMIT + 16 * 1024
        if limit is not None:
            kwargs["max_content_length"] = limit
        super().__init__(method, scheme, path, *args, **kwargs)
        if limit is not None:
            self.max_content_length = limit


class NoRedirectSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, **{**kwargs, "allow_redirects": False})


def decode_key(value, length):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise ValueError("Invalid Web Push key")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if len(decoded) != length:
        raise ValueError("Invalid Web Push key length")
    return decoded


def validate_subscription(subscription):
    if not isinstance(subscription, dict):
        raise TypeError("Missing Web Push subscription")
    endpoint = subscription.get("endpoint")
    if (
        not isinstance(endpoint, str)
        or not endpoint.isascii()
        or not 1 <= len(endpoint) <= 2048
        or any(ord(char) <= 32 or ord(char) == 127 for char in endpoint)
        or "\\" in endpoint
    ):
        raise ValueError("Invalid Web Push endpoint")
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or parsed.netloc not in PUSH_HOSTS
        or not parsed.path.startswith("/")
        or parsed.fragment
    ):
        raise ValueError("Unsupported Web Push service")
    keys = subscription.get("keys")
    if not isinstance(keys, dict):
        raise TypeError("Invalid Web Push public key")
    EllipticCurvePublicKey.from_encoded_point(SECP256R1(), decode_key(keys.get("p256dh"), 65))
    decode_key(keys.get("auth"), 16)
    return {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}


def reserve_test(database):
    now = int(time.time())
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE IF NOT EXISTS push_tests (sent_at INTEGER NOT NULL)")
        connection.execute("DELETE FROM push_tests WHERE sent_at <= ?", (now - 60,))
        if connection.execute("SELECT COUNT(*) FROM push_tests").fetchone()[0] >= 5:
            return False
        connection.execute("INSERT INTO push_tests (sent_at) VALUES (?)", (now,))
        return True


def deliver_test(subscription, private_key, subject, text):
    with NoRedirectSession() as session:
        response = webpush(
            subscription,
            data=json.dumps({"title": "HitRadar", "body": text}),
            vapid_private_key=private_key,
            vapid_claims={"sub": subject},
            content_encoding="aes128gcm",
            ttl=WEB_PUSH_TTL,
            headers={"Urgency": "normal", "Topic": "hitradar-test"},
            timeout=5,
            requests_session=session,
        )
    return response.status_code


def create_app():
    app = Quart(__name__)
    app.request_class = BackupRequest
    app.config.update(MAX_CONTENT_LENGTH=FILE_LIMIT + 16 * 1024, MAX_FORM_PARTS=5)
    asset_version = sha256(
        b"".join(
            path.read_bytes()
            for path in sorted((ROOT / "static").iterdir())
            if path.suffix in {".css", ".js"}
        )
    ).hexdigest()

    @app.context_processor
    def asset_context():
        return {"asset_version": asset_version}

    origin = os.environ.get("HITRADAR_ORIGIN", "http://localhost:7272").rstrip("/")
    parsed_origin = urlsplit(origin)
    if parsed_origin.hostname:
        try:
            ip_address(parsed_origin.hostname)
        except ValueError:
            pass
        else:
            raise RuntimeError(
                "Passkeys require a hostname: set HITRADAR_ORIGIN to HTTPS or local http://localhost."
            )
    if (
        parsed_origin.path
        or parsed_origin.query
        or parsed_origin.fragment
        or parsed_origin.username is not None
        or not (
            (parsed_origin.scheme == "https" and parsed_origin.hostname)
            or (parsed_origin.scheme == "http" and parsed_origin.hostname == "localhost")
        )
    ):
        raise RuntimeError("Set HITRADAR_ORIGIN to the public HTTPS origin (HTTP only for localhost).")
    data = Path(os.environ.get("HITRADAR_DATA_DIR", str(ROOT / "data")))
    backups = Backups(data, VERSION)
    maintenance = Maintenance()
    backup_operations = BackupOperations(backups)
    backup_operation_lock = asyncio.Lock()
    app.extensions["backup_operations"] = backup_operations

    @app.before_request
    async def guard_data_access():
        if request.path in {"/healthz", "/sw.js", "/manifest.webmanifest"} or request.path.startswith(
            "/static/"
        ):
            return
        if request.method == "GET" and re.fullmatch(r"/api/backups/operations/[a-f0-9]{32}", request.path):
            return
        if (
            maintenance.busy
            and request.method == "GET"
            and (
                request.path
                in {
                    "/",
                    "/artist",
                    "/track",
                    "/charts",
                    "/import",
                    "/profile",
                    "/profile/ai",
                    "/settings",
                    "/analyze",
                    "/statistics",
                }
                or re.fullmatch(r"/charts/[a-f0-9]{32}(/edit)?", request.path)
            )
            and backup_operations.matches(request.cookies.get(auth.cookie))
        ):
            locale = request.args.get("lang", "nl")
            if locale not in BACKUP_MESSAGES:
                locale = "nl"
            return await render_template(
                "backup_wait.html", locale=locale, backup_copy=BACKUP_MESSAGES[locale]
            )
        await maintenance.enter()
        g.data_access = True

    @app.teardown_request
    async def release_data_access(_error):
        if g.pop("data_access", False):
            await maintenance.leave()

    @app.errorhandler(BackupProblem)
    async def backup_problem(error):
        code = str(error)
        app.logger.warning("HitRadar backup action rejected: %s", code)
        status = 503 if code == "busy" else 404 if code == "missing" else 413 if code == "size" else 400
        response = jsonify(error=code)
        response.status_code = status
        response.headers["Cache-Control"] = "no-store"
        if status == 503:
            response.headers["Retry-After"] = "5"
        return response

    auth = Auth(
        data / "auth.sqlite3", origin, parsed_origin.hostname, os.environ.get("HITRADAR_SETUP_CODE", "")
    )
    auth.register_routes(app)
    charts = Charts(data / "charts.sqlite3")
    analyses = Analyses(charts, auth)
    statistics = Statistics(charts, auth)
    analysis_lock = asyncio.Semaphore(2)
    lookup = Lookup(
        charts,
        VERSION,
        os.environ.get("HITRADAR_ARTIST_LOOKUP", "true").lower() not in {"false", "off", "no", "0"},
    )
    oauth = register_mcp_routes(app, auth, charts, lookup, VERSION, asset_version)
    import_lock = asyncio.Semaphore(1)
    sources = Sources(VERSION)
    jobs = ImportJobs(charts, sources, app.logger, maintenance, lookup)
    app.extensions["import_jobs"] = jobs
    host_data = os.environ.get("DATA_PATH")
    if host_data is not None and not host_data.startswith("/"):
        raise RuntimeError("Set DATA_PATH to an absolute folder on the Linux Docker host.")
    private_key = os.environ.get("HITRADAR_VAPID_PRIVATE_KEY", "")
    subject = os.environ.get("HITRADAR_VAPID_SUBJECT", "")
    beta = "beta" in os.environ.get("HITRADAR_TAG", "")
    build = os.environ.get("HITRADAR_COMMIT") or VERSION
    release_check = ReleaseCheck(
        VERSION,
        not beta
        and os.environ.get("HITRADAR_UPDATE_CHECK", "true").lower() not in {"false", "off", "no", "0"},
        app.logger,
    )
    public_key = ""
    if private_key or subject:
        if not private_key or not subject.startswith(("mailto:", "https://")):
            raise RuntimeError("Set both HITRADAR_VAPID_PRIVATE_KEY and HITRADAR_VAPID_SUBJECT.")
        key_bytes = Vapid.from_string(private_key).public_key.public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint
        )
        public_key = base64.urlsafe_b64encode(key_bytes).decode().rstrip("=")

    @app.before_serving
    async def create_data_folder():
        await finish_thread(data.mkdir, parents=True, exist_ok=True)
        if not os.access(data, os.W_OK | os.X_OK):
            raise RuntimeError(
                f"Data directory {data} is not writable by HitRadar. Check ownership on the Docker host."
            )
        await finish_thread(jobs.acquire)
        try:
            await finish_thread(backups.initialize)
            await finish_thread(backup_operations.initialize)
            await finish_thread(auth.initialize)
            await finish_thread(oauth.initialize)
            await finish_thread(charts.initialize)
            await finish_thread(analyses.initialize)
            await finish_thread(statistics.initialize)
            await finish_thread(lookup.initialize)
            await finish_thread(jobs.initialize)
        except BaseException:
            await jobs.shutdown()
            raise
        jobs.worker = asyncio.create_task(jobs.run())
        jobs.worker.add_done_callback(jobs.worker_finished)

    @app.after_serving
    async def stop_import_worker():
        await backup_operations.shutdown()
        await jobs.shutdown()

    @app.before_request
    async def limit_small_posts():
        if (
            request.method in {"POST", "PUT"}
            and request.path.startswith(("/api/analyze", "/api/statistics"))
            and ((request.content_length or 0) > 8192 or len(await request.get_data()) > 8192)
        ):
            abort(413)
        if request.method == "POST" and (
            request.path.startswith(("/api/auth/", "/api/push/"))
            or request.path in {"/api/backups", "/api/backups/restore"}
            or request.path.startswith("/api/backups/operations")
        ):
            limit = AVATAR_LIMIT if request.path == "/api/auth/avatar" else 8192
            if (request.content_length or 0) > limit or len(await request.get_data()) > limit:
                abort(413)

    @app.after_request
    async def prevent_app_cache(response):
        if request.path in {
            "/",
            "/artist",
            "/track",
            "/charts",
            "/compare",
            "/import",
            "/profile",
            "/profile/ai",
            "/settings",
            "/analyze",
            "/statistics",
            "/sw.js",
            "/manifest.webmanifest",
        } or request.path.startswith(
            ("/charts/", "/api/charts", "/api/analyze", "/api/statistics", "/api/backups", "/static/")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.after_request
    async def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        callback_source = getattr(g, "oauth_callback_source", None)
        form_action = "'self'" + (f" {callback_source}" if callback_source else "")
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
            f"object-src 'none'; form-action {form_action}; "
            "img-src 'self' data: blob: https://*.mzstatic.com https://*.dzcdn.net; "
            "media-src 'self' https://*.itunes.apple.com https://*.mzstatic.com"
        )
        return response

    @app.get("/")
    async def index():
        return await home()

    @app.get("/artist")
    async def artist_page():
        name = request.args.get("name", "").strip()
        if not name or len(name) > 200:
            abort(404)
        return await home(name)

    @app.get("/import")
    async def import_page():
        await auth.require_account(owner=True)
        return await home(page="import")

    @app.get("/profile")
    async def profile_page():
        return await home(page="profile")

    @app.get("/profile/ai")
    async def profile_ai_page():
        return await home(page="profile-ai")

    @app.get("/analyze")
    async def analyze_page():
        return await home(page="analyze")

    @app.get("/statistics")
    async def statistics_page():
        return await home(page="statistics")

    async def analysis_action(function, *args):
        try:
            async with analysis_lock:
                return jsonify(await finish_thread(function, *args))
        except AnalysisProblem as error:
            app.logger.warning("Chart calculation rejected: %s", error)
            return jsonify(error=str(error)), 404 if str(error) == "not_found" else 400
        except sqlite3.Error:
            app.logger.exception("Chart calculation storage failure")
            return jsonify(error="storage"), 503

    async def analysis_write():
        if request.headers.get("Origin") != origin:
            abort(403)
        return await auth.require_account()

    @app.get("/api/analyze/sources")
    async def analysis_sources():
        await auth.require_account()
        return await analysis_action(analyses.sources)

    @app.get("/api/analyze/tracks")
    async def analysis_tracks():
        await auth.require_account()
        chart_id, query = request.args.get("chart_id"), request.args.get("q", "").strip()
        if not identifier(chart_id) or not 1 <= len(query) <= 100:
            return jsonify(error="definition"), 400
        return await analysis_action(analyses.search_tracks, chart_id, query)

    @app.get("/api/analyze/latest")
    async def analysis_latest():
        await auth.require_account()
        count = request.args.get("count", "")
        return await analysis_action(
            analyses.latest,
            request.args.get("chart_id"),
            request.args.get("cadence"),
            int(count) if count.isdecimal() and len(count) <= 3 else None,
        )

    @app.post("/api/analyze/run")
    async def analysis_run():
        await analysis_write()
        return await analysis_action(analyses.run, await request.get_json(silent=True))

    @app.get("/api/analyze/saved")
    async def analysis_saved():
        account = await auth.require_account()
        return await analysis_action(analyses.saved, account["id"])

    @app.post("/api/analyze/saved")
    async def analysis_save():
        account = await analysis_write()
        return await analysis_action(analyses.save, account["id"], await request.get_json(silent=True))

    @app.put("/api/analyze/saved/<analysis_id>")
    async def analysis_update(analysis_id):
        account = await analysis_write()
        if not identifier(analysis_id):
            return jsonify(error="not_found"), 404
        return await analysis_action(
            analyses.save, account["id"], await request.get_json(silent=True), analysis_id
        )

    @app.delete("/api/analyze/saved/<analysis_id>")
    async def analysis_delete(analysis_id):
        account = await analysis_write()
        if not identifier(analysis_id):
            return jsonify(error="not_found"), 404
        return await analysis_action(analyses.delete, account["id"], analysis_id)

    @app.get("/api/statistics/sources")
    async def statistics_sources():
        await auth.require_account()
        return await analysis_action(statistics.sources)

    @app.post("/api/statistics/run")
    async def statistics_run():
        await analysis_write()
        return await analysis_action(statistics.run, await request.get_json(silent=True))

    @app.get("/api/statistics/saved")
    async def statistics_saved():
        account = await auth.require_account()
        return await analysis_action(statistics.saved, account["id"])

    @app.post("/api/statistics/saved")
    async def statistics_save():
        account = await analysis_write()
        return await analysis_action(statistics.save, account["id"], await request.get_json(silent=True))

    @app.put("/api/statistics/saved/<definition_id>")
    async def statistics_update(definition_id):
        account = await analysis_write()
        if not identifier(definition_id):
            return jsonify(error="not_found"), 404
        return await analysis_action(
            statistics.save, account["id"], await request.get_json(silent=True), definition_id
        )

    @app.delete("/api/statistics/saved/<definition_id>")
    async def statistics_delete(definition_id):
        account = await analysis_write()
        if not identifier(definition_id):
            return jsonify(error="not_found"), 404
        return await analysis_action(statistics.delete, account["id"], definition_id)

    @app.get("/settings")
    async def settings_page():
        tab = request.args.get("tab", "general")
        if tab not in {"general", "passkeys", "device", "users", "backups", "about"}:
            abort(404)
        if tab in {"users", "backups"}:
            await auth.require_account(owner=True)
        return await home(page="settings", settings_tab=tab)

    @app.get("/track")
    async def track_page():
        track_id = request.args.get("id", "")
        track = re.fullmatch(r"[a-f0-9]{32}", track_id) and await finish_thread(charts.track, track_id)
        if not track:
            abort(404)
        return await home(track={**track, "id": track_id})

    @app.get("/charts")
    async def charts_page():
        return await home(page="chart-catalog")

    @app.get("/compare")
    async def compare_page():
        return await home(page="chart-compare")

    @app.get("/charts/<identifier>/edit")
    async def chart_edit_page(identifier):
        await auth.require_account(owner=True)
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            abort(404)
        rows = await finish_thread(charts.catalog, identifier)
        if not rows:
            abort(404)
        return await home(page="chart-edit", chart_detail=rows[0])

    @app.get("/charts/<identifier>")
    async def chart_editions_page(identifier):
        await auth.require_account()
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            abort(404)
        rows = await finish_thread(charts.catalog, identifier)
        if not rows:
            abort(404)
        years = await finish_thread(charts.chart_edition_years, identifier)
        filter_years = len(years) > 1 and any(row["weekly"] for row in years)
        year = None
        requested_year = request.args.get("year")
        if requested_year is not None:
            if not re.fullmatch(r"[0-9]{4}", requested_year) or int(requested_year) not in {
                row["year"] for row in years
            }:
                abort(400)
            year = int(requested_year)
        elif filter_years:
            year = years[0]["year"]
        offset = request.args.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,6}", offset):
            abort(400)
        offset = int(offset)
        editions = await finish_thread(charts.chart_editions, identifier, year, offset)
        total = sum(row["editions"] for row in years if year is None or row["year"] == year)
        return await home(
            page="chart-editions",
            chart_detail=rows[0],
            chart_editions={
                "items": editions,
                "years": years,
                "filter_years": filter_years,
                "year": year,
                "total": total,
                "offset": offset,
                "next": offset + 12 if offset + len(editions) < total else None,
                "previous": max(0, offset - 12) if offset else None,
            },
        )

    async def home(
        artist=None, track=None, page=None, chart_detail=None, chart_editions=None, settings_tab=None
    ):
        locale = request.args.get("lang") or request.accept_languages.best_match(MESSAGES.keys()) or "en"
        if locale not in MESSAGES:
            locale = "en"
        language_links = {
            code: request.path
            + "?"
            + urlencode(
                [(name, value) for name, value in request.args.items(multi=True) if name != "lang"]
                + [("lang", code)]
            )
            for code, _ in LANGUAGES
        }
        account = await auth.account()
        joining = request.args.get("join") == "1"
        if not account or joining:
            owner = await finish_thread(auth.owner)
            return await render_template(
                "login.html",
                locale=locale,
                messages=MESSAGES[locale],
                account_copy=ACCOUNT_MESSAGES[locale],
                languages=LANGUAGES,
                language_links=language_links,
                mode="invite"
                if joining
                else "login"
                if owner
                else "setup"
                if auth.setup_hash
                else "unconfigured",
                beta=beta,
                backup_copy=BACKUP_MESSAGES[locale],
            )
        return await render_template(
            "index.html",
            locale=locale,
            messages=MESSAGES[locale],
            public_key=public_key,
            charts=CHART_MESSAGES[locale],
            account=account,
            account_copy=ACCOUNT_MESSAGES[locale],
            backup_copy=BACKUP_MESSAGES[locale],
            mcp_copy=MCP_MESSAGES[locale],
            analysis_copy=ANALYSIS_MESSAGES[locale],
            statistics_copy={**ANALYSIS_MESSAGES[locale], **STATISTICS_MESSAGES[locale]},
            version=VERSION,
            beta=beta,
            build=build,
            artist=artist,
            track=track,
            page=page,
            settings_tab=settings_tab,
            statistics=await finish_thread(charts.statistics) if settings_tab == "about" else None,
            languages=LANGUAGES,
            language_links=language_links,
            chart_detail=chart_detail,
            chart_editions=chart_editions,
            countries=COUNTRIES,
        )

    async def backup_owner():
        if request.method in {"POST", "DELETE"} and request.headers.get("Origin") != origin:
            abort(403)
        return await auth.require_account(owner=True)

    @app.get("/api/backups/operations")
    async def backup_latest_operation():
        await backup_owner()
        return jsonify(operation=backup_operations.public())

    @app.get("/api/backups/operations/<identifier>")
    async def backup_operation_status(identifier):
        # Progress remains available during maintenance without opening the live databases.
        state = backup_operations.public()
        if not state or state["id"] != identifier:
            abort(404)
        if not backup_operations.matches(request.cookies.get(auth.cookie)):
            if maintenance.busy:
                abort(404)
            async with maintenance.shared():
                await backup_owner()
        return jsonify(state)

    @app.post("/api/backups/operations")
    async def backup_start_operation():
        await backup_owner()
        payload = await request.get_json()
        if not isinstance(payload, dict) or payload.get("kind") not in {"create", "restore", "upload"}:
            raise BackupProblem("invalid")
        kind = payload["kind"]
        identifier = payload.get("id")
        if identifier is not None and (
            not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier)
        ):
            raise BackupProblem("invalid")
        if kind == "restore":
            if payload.get("confirmed") is not True:
                raise BackupProblem("confirm")
            await finish_thread(backups.path, payload.get("name"))
        size = payload.get("size", 0)
        if kind == "upload" and (type(size) is not int or not 0 < size <= ZIP_LIMIT):
            raise BackupProblem("size")
        if kind != "upload" and (type(size) is not int or size != 0):
            raise BackupProblem("invalid")
        session = request.cookies.get(auth.cookie)
        async with backup_operation_lock:
            state = backup_operations.public()
            if identifier and state and state["id"] == identifier:
                if (
                    not backup_operations.matches(session)
                    or state["kind"] != kind
                    or state["name"] != payload.get("name")
                    or state["size"] != size
                ):
                    raise BackupProblem("invalid")
                return jsonify(state), 202
            result = await finish_thread(
                backup_operations.start,
                kind,
                session,
                name=payload.get("name"),
                size=size,
                identifier=identifier,
            )
            if kind != "upload":
                backup_operations.task = asyncio.create_task(
                    backup_operations.run(maintenance, auth, session, app.logger)
                )
        return jsonify(result), 202

    @app.put("/api/backups/operations/<identifier>/upload")
    async def backup_receive_chunk(identifier):
        await backup_owner()
        if (
            request.mimetype != "application/zip"
            or not backup_operations.matches(request.cookies.get(auth.cookie))
            or backup_operations.state["id"] != identifier
            or not re.fullmatch(r"\d{1,10}", request.headers.get("Upload-Offset", ""))
        ):
            raise BackupProblem("invalid")
        if (request.content_length or 0) > 4 * 1024 * 1024:
            raise BackupProblem("size")
        chunk = await request.get_data()
        if len(chunk) > 4 * 1024 * 1024:
            raise BackupProblem("size")
        async with backup_operation_lock:
            result = await finish_thread(
                backup_operations.receive, int(request.headers["Upload-Offset"]), chunk
            )
        return jsonify(result)

    @app.post("/api/backups/operations/<identifier>/finish")
    async def backup_finish_upload(identifier):
        await backup_owner()
        async with backup_operation_lock:
            state = backup_operations.public()
            if (
                not state
                or state["id"] != identifier
                or not backup_operations.matches(request.cookies.get(auth.cookie))
            ):
                raise BackupProblem("missing")
            if state["state"] == "receiving":
                if state["step"] != state["steps"]:
                    raise BackupProblem("invalid")
                backup_operations.update(state="running", phase="waiting", step=0, steps=0)
                backup_operations.task = asyncio.create_task(
                    backup_operations.run(maintenance, auth, request.cookies.get(auth.cookie), app.logger)
                )
        return jsonify(backup_operations.public()), 202

    @app.post("/api/backups/operations/<identifier>/cancel")
    async def backup_cancel_upload(identifier):
        await backup_owner()
        async with backup_operation_lock:
            state = backup_operations.public()
            if not state or state["id"] != identifier:
                raise BackupProblem("missing")
            if state["state"] != "receiving":
                raise BackupProblem("busy")
            backup_operations.update(state="failed", error="interrupted")
            backup_operations.upload_path.unlink(missing_ok=True)
        return jsonify(ok=True)

    @app.post("/api/backups/operations/<identifier>/dismiss")
    async def backup_dismiss_operation(identifier):
        if request.headers.get("Origin") != origin:
            abort(403)
        if not backup_operations.matches(request.cookies.get(auth.cookie)):
            await backup_owner()
        async with backup_operation_lock:
            state = backup_operations.public()
            if not state or state["id"] != identifier:
                raise BackupProblem("missing")
            if state["state"] not in {"done", "failed", "dismissed"}:
                raise BackupProblem("busy")
            backup_operations.update(state="dismissed")
        return jsonify(ok=True)

    @asynccontextmanager
    async def backup_maintenance():
        await maintenance.leave()
        g.data_access = False
        async with maintenance.exclusive():
            # Re-check authorization after draining concurrent data requests.
            await backup_owner()
            yield

    @app.get("/api/backups")
    async def backup_list():
        await backup_owner()
        return jsonify(backups=await finish_thread(backups.list))

    @app.post("/api/backups")
    async def backup_create():
        await backup_owner()
        if backup_operations.busy:
            raise BackupProblem("busy")
        async with backup_maintenance():
            result = await finish_thread(backups.create)
        return jsonify(result), 201

    @app.get("/api/backups/<name>")
    async def backup_download(name):
        await backup_owner()
        path = await finish_thread(backups.path, name)
        return await send_from_directory(
            backups.folder, path.name, mimetype="application/zip", as_attachment=True
        )

    @app.delete("/api/backups/<name>")
    async def backup_delete(name):
        await backup_owner()
        payload = await request.get_json()
        if not isinstance(payload, dict) or payload.get("confirmed") is not True:
            raise BackupProblem("confirm")
        async with backup_operation_lock:
            if backup_operations.busy:
                raise BackupProblem("busy")
            async with backup_maintenance():
                await finish_thread(backups.delete, name)
        return jsonify(ok=True)

    @app.post("/api/backups/upload")
    async def backup_upload():
        await backup_owner()
        if backup_operations.busy:
            raise BackupProblem("busy")
        if request.mimetype != "application/zip":
            raise BackupProblem("invalid")
        with tempfile.TemporaryDirectory(prefix=".upload-", dir=backups.folder) as temporary:
            path = Path(temporary) / "upload.zip"
            size = 0
            with path.open("wb") as output:
                async for chunk in request.body:
                    size += len(chunk)
                    if size > ZIP_LIMIT:
                        raise BackupProblem("size")
                    await finish_thread(output.write, chunk)
            result = await finish_thread(backups.upload, path)
        return jsonify(result), 201

    @app.post("/api/backups/restore")
    async def backup_restore():
        await backup_owner()
        if backup_operations.busy:
            raise BackupProblem("busy")
        payload = await request.get_json()
        if not isinstance(payload, dict) or payload.get("confirmed") is not True:
            raise BackupProblem("confirm")
        name = payload.get("name")
        async with backup_maintenance():
            safety = await finish_thread(backups.restore, name)
        return jsonify(ok=True, safety_backup=safety["name"])

    @app.get("/api/charts")
    async def chart_editions():
        if not await auth.signed_in():
            abort(401)
        return jsonify(await finish_thread(charts.editions))

    @app.get("/api/charts/summary")
    async def chart_summary():
        if not await auth.signed_in():
            abort(401)
        return jsonify(await finish_thread(charts.summary))

    @app.get("/api/charts/catalog")
    async def chart_catalog():
        await auth.require_account()
        return jsonify(await finish_thread(charts.catalog))

    @app.get("/api/charts/catalog/<identifier>/logo")
    async def chart_logo(identifier):
        await auth.require_account()
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            abort(404)
        image = await finish_thread(charts.chart_logo, identifier)
        return Response(image, mimetype="image/webp") if image else abort(404)

    @app.post("/api/charts/catalog/<identifier>")
    async def chart_update(identifier):
        if request.headers.get("Origin") != origin:
            abort(403)
        await auth.require_account(owner=True)
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            abort(404)
        form, files = await request.form, await request.files
        name, description, country = (
            form.get("name", "").strip(),
            form.get("description", "").strip(),
            form.get("country", ""),
        )
        remove_logo = form.get("remove_logo", "false")
        if (
            not 1 <= len(name) <= 100
            or not name.isprintable()
            or len(description) > 2000
            or any(not char.isprintable() and char not in "\r\n\t" for char in description)
            or (country and country not in COUNTRIES)
            or remove_logo not in {"true", "false"}
            or len(files.getlist("logo")) > 1
        ):
            return jsonify(error="chart_invalid"), 400
        logo = None
        upload = files.get("logo")
        if upload and upload.filename:
            if remove_logo == "true":
                return jsonify(error="chart_invalid"), 400
            raw = await finish_thread(upload.read, AVATAR_LIMIT + 1)
            if len(raw) > AVATAR_LIMIT:
                return jsonify(error="chart_logo_size"), 413
            try:
                logo = await finish_thread(image_bytes, raw, transparent=True)
            except UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError:
                return jsonify(error="chart_logo_error"), 400
        if not await finish_thread(
            charts.update_chart,
            identifier,
            name,
            description,
            country,
            logo,
            remove_logo=remove_logo == "true",
        ):
            abort(404)
        return jsonify(ok=True)

    @app.post("/api/charts/catalog/<identifier>/delete")
    async def chart_delete(identifier):
        if request.headers.get("Origin") != origin:
            abort(403)
        await auth.require_account(owner=True)
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            abort(404)
        payload = await request.get_json()
        if not isinstance(payload, dict):
            return jsonify(error="chart_confirmation"), 400
        try:
            async with import_lock:
                if not await finish_thread(charts.delete_chart, identifier, payload):
                    abort(404)
        except ImportProblem as error:
            return jsonify(error=str(error)), 409
        return jsonify(ok=True)

    @app.get("/api/charts/compare")
    async def chart_compare():
        if not await auth.signed_in():
            abort(401)
        editions = request.args.getlist("edition")
        start, limit = request.args.get("start", "1"), request.args.get("limit", "50")
        if (
            not 2 <= len(editions) <= 30
            or len(set(editions)) != len(editions)
            or not all(re.fullmatch(r"[a-f0-9]{32}", edition) for edition in editions)
            or not re.fullmatch(r"[0-9]{1,6}", start)
            or not re.fullmatch(r"[0-9]{1,3}", limit)
            or not 1 <= int(start)
            or not 1 <= int(limit) <= 200
        ):
            abort(400)
        result = await finish_thread(charts.compare, editions, int(start), int(limit))
        if not result:
            abort(404)
        return jsonify(result)

    @app.get("/api/charts/compare/search")
    async def chart_compare_search():
        if not await auth.signed_in():
            abort(401)
        edition, query = request.args.get("edition", ""), request.args.get("q", "").strip()
        if not re.fullmatch(r"[a-f0-9]{32}", edition) or not 1 <= len(query) <= 100:
            abort(400)
        return jsonify(await finish_thread(charts.compare_search, edition, query))

    @app.get("/api/charts/<edition>/entries")
    async def chart_entries(edition):
        if not await auth.signed_in():
            abort(401)
        after = request.args.get("after", "0")
        query = request.args.get("q", "")
        if (
            not re.fullmatch(r"[a-f0-9]{32}", edition)
            or not re.fullmatch(r"[0-9]{1,6}", after)
            or len(query) > 100
        ):
            abort(400)
        return jsonify(await finish_thread(charts.entries, edition, query, int(after)))

    @app.get("/api/charts/library")
    async def library():
        await auth.require_account()
        filters = {}
        chart, query = request.args.get("chart", ""), request.args.get("q", "")
        sort, direction = request.args.get("sort", "year"), request.args.get("direction", "desc")
        offset = request.args.get("offset", "0")
        if (
            len(query) > 100
            or (chart and not re.fullmatch(r"[a-f0-9]{32}", chart))
            or sort not in {"title", "artist", "editions", "year", "position"}
            or direction not in {"asc", "desc"}
            or not re.fullmatch(r"[0-9]{1,9}", offset)
        ):
            abort(400)
        if chart:
            filters["chart"] = chart
        filters["q"] = query
        for part, minimum, maximum in (("year", 1900, 9999), ("week", 1, 53)):
            for bound in ("from", "to"):
                name = f"{part}_{bound}"
                raw = request.args.get(name, "")
                if raw:
                    if not re.fullmatch(r"[0-9]{1,4}", raw) or not minimum <= int(raw) <= maximum:
                        abort(400)
                    filters[name] = int(raw)
            if filters.get(f"{part}_from", minimum) > filters.get(f"{part}_to", maximum):
                abort(400)
        return jsonify(await finish_thread(charts.library, filters, sort, direction == "desc", int(offset)))

    @app.post("/api/charts/import/<any(preview,save,auto):action>")
    async def chart_import(action):
        if request.headers.get("Origin") != origin:
            abort(403)
        await auth.require_account(owner=True)
        files = await request.files
        upload = files.get("file")
        if not upload or not upload.filename or len(files.getlist("file")) != 1:
            return jsonify(error="format"), 400
        try:
            fields = edition_fields(await request.form)
            if action == "auto" and await finish_thread(charts.exists, *fields):
                return jsonify(state="skipped", count=0)
            async with import_lock:
                content = await finish_thread(upload.read, FILE_LIMIT + 1)
                rows = await finish_thread(parse_file, upload.filename, content)
            reason = None
            if action == "auto":
                reason = import_review_reason(fields[0], fields[2], upload.filename, rows)
                if reason is None:
                    try:
                        edition = await finish_thread(charts.save, *fields, rows, only_new=True)
                        return jsonify(state="saved", edition=edition, count=len(rows))
                    except ImportProblem as error:
                        if str(error) != "review_existing":
                            raise
                        return jsonify(state="skipped", count=0)
            if action == "save":
                edition = await finish_thread(charts.save, *fields, rows)
                return jsonify(edition=edition, count=len(rows))
        except ImportProblem as error:
            return jsonify(error=str(error), row=error.row), 400
        chart, year, week = fields
        return jsonify(
            rows=[{**row, "chart": chart, "year": year, "week": week} for row in rows[:20]],
            count=len(rows),
            state="review" if reason else "preview",
            reason=reason,
        )

    @app.route("/api/charts/sources/<any(top2000,top40,billboard):source>", methods=["GET", "POST"])
    async def source_import(source):
        if request.method == "POST" and request.headers.get("Origin") != origin:
            abort(403)
        await auth.require_account(owner=True)
        try:
            if request.method == "GET":
                return jsonify(await finish_thread(sources.catalog, source))
            if source == "billboard":
                abort(405)
            form = await request.form
            mode = form.get("mode", "preview")
            if mode not in {"preview", "auto"}:
                raise ImportProblem("edition")
            year, week = form.get("year", ""), form.get("week", "")
            if not re.fullmatch(r"[0-9]{4}", year) or not re.fullmatch(r"[0-9]{1,2}", week):
                raise ImportProblem("edition")
            fields = edition_fields(
                {
                    "chart": "Top 40" if source == "top40" else "Top 2000",
                    "year": year,
                    "week": "" if source == "top2000" and week == "0" else week,
                }
            )
            if source == "top2000" and fields[2] != 0:
                raise ImportProblem("edition")
            if mode == "auto" and await finish_thread(charts.exists, *fields):
                return jsonify(state="skipped", count=0)
            data = await finish_thread(sources.fetch, source, int(year), int(week))
            if mode == "auto":
                rows = await finish_thread(parse_file, "source.csv", data["content"].encode("utf-8"))
                try:
                    data["edition"] = await finish_thread(
                        charts.save, data["chart"], data["year"], data["week"], rows, only_new=True
                    )
                    data["state"] = "saved"
                except ImportProblem as error:
                    if str(error) != "review_existing":
                        raise
                    return jsonify(state="skipped", count=0)
            return jsonify(data)
        except ImportProblem as error:
            if str(error).startswith("source_"):
                app.logger.warning("Chart source %s failed: %s", source, error)
            return jsonify(error=str(error)), 502 if str(error) in {
                "source_unavailable",
                "source_layout",
                "source_archive_size",
            } else 400

    def job_error(error):
        if str(error).startswith("source_"):
            app.logger.warning("Chart source import failed: %s", error)
        return jsonify(error=str(error), row=error.row), {
            "batch_missing": 404,
            "batch_full": 409,
            "batch_state": 409,
            "source_unavailable": 502,
            "source_layout": 502,
            "source_archive_size": 502,
        }.get(str(error), 400)

    async def job_owner():
        if request.method != "GET" and request.headers.get("Origin") != origin:
            abort(403)
        return (await auth.require_account(owner=True))["id"]

    @app.get("/api/charts/jobs")
    async def import_job_status():
        owner = await job_owner()
        if jobs.worker.done():
            return jsonify(error="failure"), 503
        return jsonify(await finish_thread(jobs.list, owner))

    @app.get("/api/charts/jobs/<identifier>")
    async def import_job_page(identifier):
        owner = await job_owner()
        if jobs.worker.done():
            return jsonify(error="failure"), 503
        try:
            offset = request.args.get("offset", "0")
            if not offset.isascii() or not offset.isdecimal() or len(offset) > 6:
                raise ImportProblem("edition")
            return jsonify((await finish_thread(jobs.list, owner, identifier, int(offset)))[0])
        except ImportProblem as error:
            return job_error(error)

    @app.post("/api/charts/jobs")
    async def create_import_job():
        owner = await job_owner()
        payload = await request.get_json()
        try:
            if not isinstance(payload, dict) or payload.get("kind") not in {"upload", "source"}:
                raise ImportProblem("edition")
            items = []
            if payload["kind"] == "source":
                source = payload.get("source")
                if (
                    source not in {"top40", "top2000", "billboard"}
                    or type(payload.get("preview_only", False)) is not bool
                ):
                    raise ImportProblem("edition")
                if source == "billboard":
                    items = await finish_thread(
                        sources.billboard_items,
                        payload.get("date_from"),
                        payload.get("date_to"),
                        payload.get("preview_only", False),
                    )
                else:
                    names = ["year_from", "year_to"] + (["week_from", "week_to"] if source == "top40" else [])
                    if any(type(payload.get(name)) is not int for name in names):
                        raise ImportProblem("edition")
                    start, end = payload["year_from"], payload["year_to"]
                    first, last = (payload["week_from"], payload["week_to"]) if source == "top40" else (0, 0)
                    if not (1965 if source == "top40" else 1999) <= start <= end <= 9999 or (
                        source == "top40" and not 1 <= first <= last <= 53
                    ):
                        raise ImportProblem("edition")
                    catalog = await finish_thread(sources.catalog, source)
                    if start not in catalog["years"] or end not in catalog["years"]:
                        raise ImportProblem("edition")
                    for year in range(start, end + 1):
                        if year not in catalog["years"]:
                            continue
                        for week in range(first, last + 1):
                            if (
                                source == "top40"
                                and year == catalog["years"][-1]
                                and week > catalog["latest_week"]
                            ):
                                continue
                            items.append(
                                {
                                    "source": source,
                                    "chart": "Top 40" if source == "top40" else "Top 2000",
                                    "year": str(year),
                                    "week": str(week) if week else "",
                                    "preview_only": payload.get("preview_only", False),
                                }
                            )
                if not items:
                    raise ImportProblem("edition")
            identifier = await finish_thread(jobs.create, owner, payload["kind"], items)
            return jsonify(id=identifier), 201
        except ImportProblem as error:
            return job_error(error)

    @app.post("/api/charts/jobs/<identifier>/files")
    async def stage_import_file(identifier):
        owner = await job_owner()
        files = await request.files
        upload = files.get("file")
        try:
            if not upload or not upload.filename or len(files.getlist("file")) != 1:
                raise ImportProblem("format")
            form = await request.form
            content = await finish_thread(upload.read, FILE_LIMIT + 1)
            item = await finish_thread(
                jobs.stage,
                owner,
                identifier,
                upload.filename,
                {name: form.get(name, "") for name in ("chart", "year", "week")},
                content,
            )
            return jsonify(id=item), 201
        except ImportProblem as error:
            return job_error(error)

    @app.post("/api/charts/jobs/<identifier>/<any(start,stop,delete):action>")
    async def change_import_job(identifier, action):
        owner = await job_owner()
        try:
            await finish_thread(jobs.change, owner, identifier, action)
            return jsonify(ok=True)
        except ImportProblem as error:
            return job_error(error)

    @app.post("/api/charts/jobs/<identifier>/items/<item_id>/<any(preview,save):action>")
    async def review_import_item(identifier, item_id, action):
        owner = await job_owner()
        try:
            async with import_lock:
                result = await finish_thread(
                    jobs.review,
                    owner,
                    identifier,
                    item_id,
                    action,
                    await request.form,
                )
            return jsonify(result)
        except ImportProblem as error:
            return job_error(error)

    @app.get("/api/artists/tracks")
    async def artist_tracks():
        await auth.require_account()
        name = request.args.get("name", "").strip()
        if not name or len(name) > 200:
            abort(400)
        return jsonify(await finish_thread(charts.artist_tracks, name))

    @app.get("/api/artists/info")
    async def artist_info():
        await auth.require_account()
        name = request.args.get("name", "").strip()
        if not name or len(name) > 200:
            abort(400)
        return jsonify(await finish_thread(lookup.artist, name))

    @app.get("/api/artists/image")
    async def artist_image():
        await auth.require_account()
        name = request.args.get("name", "").strip()
        if not name or len(name) > 200:
            abort(400)
        return jsonify(await finish_thread(lookup.image, name))

    @app.get("/api/tracks/<track_id>/stats")
    async def track_stats(track_id):
        await auth.require_account()
        stats = re.fullmatch(r"[a-f0-9]{32}", track_id) and await finish_thread(charts.track_stats, track_id)
        if not stats:
            abort(404)
        return jsonify(stats)

    @app.get("/api/tracks/<track_id>/listen")
    async def track_listen(track_id):
        await auth.require_account()
        track = re.fullmatch(r"[a-f0-9]{32}", track_id) and await finish_thread(charts.track, track_id)
        if not track:
            abort(404)
        return jsonify(await finish_thread(lookup.listen, track_id, track["artist"], track["title"]))

    @app.get("/healthz")
    async def health():
        return {"status": "ok"}

    @app.get("/api/version")
    async def version():
        response = jsonify(version=VERSION, build=build, channel="beta" if beta else "stable")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/update")
    async def update_status():
        await auth.require_account(owner=True)
        response = jsonify(await finish_thread(release_check.status))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/sw.js")
    async def service_worker():
        response = await app.make_response(await render_template("sw.js", build=build))
        response.content_type = "text/javascript"
        return response

    @app.get("/manifest.webmanifest")
    async def manifest():
        if beta:
            manifest_data = json.loads((ROOT / "static" / "manifest.webmanifest").read_text(encoding="utf-8"))
            response = jsonify({**manifest_data, "name": "HitRadar beta", "short_name": "HitRadar beta"})
            response.content_type = "application/manifest+json"
            return response
        return await send_from_directory(
            app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json"
        )

    @app.post("/api/push/test")
    async def test_push():
        if request.headers.get("Origin") != origin:
            abort(403)
        if not await auth.signed_in():
            abort(401)
        if not public_key:
            return jsonify(error="push_not_configured"), 503
        payload = await request.get_json()
        try:
            subscription = validate_subscription(
                payload.get("subscription") if isinstance(payload, dict) else None
            )
            locale = payload.get("locale")
            text = MESSAGES[locale if isinstance(locale, str) and locale in MESSAGES else "en"]["test_body"]
        except ValueError, TypeError, binascii.Error:
            return jsonify(error="invalid_subscription"), 400
        if not await finish_thread(reserve_test, data / "push.sqlite3"):
            return jsonify(error="try_again_later"), 429
        try:
            status = await finish_thread(deliver_test, subscription, private_key, subject, text)
        except WebPushException as error:
            status = error.response.status_code if error.response is not None else None
        except requests.RequestException:
            status = None
        if status in {404, 410}:
            return jsonify(error="subscription_expired"), 410
        if status is None or not 200 <= status < 300:
            app.logger.warning("Web Push provider did not accept the test notification (status %s)", status)
            return jsonify(error="delivery_failed"), 502
        return "", 204

    return app


app = create_app()
