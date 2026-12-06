import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from cryptography.fernet import Fernet, InvalidToken

ZIP_LIMIT = 1024 * 1024 * 1024
EXPANDED_LIMIT = 2 * ZIP_LIMIT
ENTRY_LIMIT = 10_000
DATABASES = {"auth.sqlite3", "charts.sqlite3", "push.sqlite3"}
REQUIRED_DATABASES = {"auth.sqlite3", "charts.sqlite3"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
NAME = re.compile(r"hitradar-\d{8}T\d{12}Z\.zip")
TRANSIENT_AUTH = (
    "method_flows",
    "method_limits",
    "sessions",
    "challenges",
    "setup_limit",
    "invites",
    "oauth_tokens",
    "oauth_codes",
    "oauth_families",
)


class BackupProblem(Exception):
    pass


class Maintenance:
    """Drain requests and whole import items before replacing shared data."""

    def __init__(self):
        self.condition = asyncio.Condition()
        self.readers = 0
        self.busy = False

    async def enter(self, *, wait=False):
        async with self.condition:
            if wait:
                await self.condition.wait_for(lambda: not self.busy)
            elif self.busy:
                raise BackupProblem("busy")
            self.readers += 1

    async def leave(self):
        async with self.condition:
            self.readers -= 1
            self.condition.notify_all()

    @asynccontextmanager
    async def shared(self):
        await self.enter(wait=True)
        try:
            yield
        finally:
            await self.leave()

    @asynccontextmanager
    async def exclusive(self):
        async with self.condition:
            if self.busy:
                raise BackupProblem("busy")
            self.busy = True
        try:
            async with self.condition:
                await self.condition.wait_for(lambda: self.readers == 0)
            yield
        finally:
            async with self.condition:
                self.busy = False
                self.condition.notify_all()


async def finish_thread(function, *args, **kwargs):
    # A disconnected browser must not release maintenance while its disk operation is still running.
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


def data_name(name):
    if not isinstance(name, str):
        return False
    parts = name.split("/")
    return (
        bool(name)
        and "\\" not in name
        and ":" not in name
        and all(part and not part.startswith(".") and part == part.rstrip(" .") for part in parts)
        and parts[0].casefold() not in {"backup", "backups"}
        and (name in DATABASES or Path(name).suffix.lower() in IMAGE_SUFFIXES)
        and all(not re.match(r"(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", part) for part in parts)
        and all(ord(char) >= 32 for char in name)
        and not any(char in name for char in '<>"|?*')
    )


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def schema(db):
    return {
        (kind, name): re.sub(r"\s+", " ", sql.strip())
        for kind, name, sql in db.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
        )
    }


def scrub(db):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    db.execute("PRAGMA secure_delete=ON")
    for table in TRANSIENT_AUTH:
        if table in tables:
            db.execute(f"DELETE FROM {table}")
    db.commit()


class Backups:
    def __init__(self, data, version):
        self.data = data
        self.folder = data / "backup"
        self.version = version
        self.auth = None

    def initialize(self):
        if self.folder.is_symlink():
            raise BackupProblem("unsafe_path")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for folder in self.data.glob(".restore-*"):
            if folder.is_dir() and not folder.is_symlink():
                self.recover(folder)

    def path(self, name):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise BackupProblem("missing")
        path = self.folder / name
        if path.is_symlink() or not path.is_file():
            raise BackupProblem("missing")
        return path

    def list(self):
        return [
            {"name": path.name, "size": path.stat().st_size}
            for path in sorted(self.folder.glob("hitradar-*.zip"), reverse=True)
            if NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink()
        ]

    def files(self):
        found = []
        for root, dirs, files in self.data.walk():
            dirs[:] = [
                name for name in dirs if name not in {"backup", "backups"} and not name.startswith(".")
            ]
            if any((root / name).is_symlink() for name in dirs):
                raise BackupProblem("unsafe_path")
            for name in files:
                path = root / name
                relative = path.relative_to(self.data).as_posix()
                if not data_name(relative):
                    continue
                if path.is_symlink() or not path.is_file():
                    raise BackupProblem("unsafe_path")
                found.append((relative, path))
        if not REQUIRED_DATABASES <= {name for name, _ in found}:
            raise BackupProblem("database")
        if len(found) >= ENTRY_LIMIT:
            raise BackupProblem("size")
        if len({name.casefold() for name, _ in found}) != len(found):
            raise BackupProblem("unsafe_path")
        return sorted(found)

    @staticmethod
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def publish(self, source):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = self.folder / f"hitradar-{stamp}.zip"
        # No partially written archive is ever listed or downloaded.
        os.link(source, target)
        return {"name": target.name, "size": target.stat().st_size}

    def create(self, progress=None):
        with tempfile.TemporaryDirectory(prefix=".backup-", dir=self.folder) as temporary:
            staging = Path(temporary)
            metadata = {}
            total = 0
            archive = staging / "archive.zip"
            with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as zipped:
                files = self.files()
                for index, (name, source) in enumerate(files):
                    if progress:
                        progress("creating", index, len(files))
                    if name in DATABASES:
                        copy = staging / name
                        with closing(readonly(source)) as original, closing(sqlite3.connect(copy)) as db:
                            original.backup(db)
                            if name == "auth.sqlite3":
                                scrub(db)
                            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                                raise BackupProblem("database")
                        source = copy
                    size = source.stat().st_size
                    total += size
                    if total > EXPANDED_LIMIT:
                        raise BackupProblem("size")
                    metadata[name] = {"size": size, "sha256": self.digest(source)}
                    zipped.write(source, name)
                    if progress:
                        progress("creating", index + 1, len(files))
                zipped.writestr(
                    "manifest.json",
                    json.dumps(
                        {
                            "application": "HitRadar",
                            "format": 1,
                            "version": self.version,
                            "created": datetime.now(UTC).isoformat(),
                            "files": metadata,
                        }
                    ),
                )
            if archive.stat().st_size > ZIP_LIMIT:
                raise BackupProblem("size")
            return self.publish(archive)

    def validate(self, archive, destination, progress=None):
        try:
            with ZipFile(archive) as zipped:
                entries = zipped.infolist()
                names = [item.filename for item in entries]
                if len(entries) > ENTRY_LIMIT or sum(item.file_size for item in entries) > EXPANDED_LIMIT:
                    raise BackupProblem("size")
                folded = {name.casefold() for name in names}
                if (
                    len(entries) <= 1
                    or len(folded) != len(names)
                    or any(
                        "/".join(name.split("/")[:index]).casefold() in folded
                        for name in names
                        for index in range(1, len(name.split("/")))
                    )
                    or any(
                        item.is_dir()
                        or item.flag_bits & 1
                        or stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFREG}
                        or item.compress_type not in {0, ZIP_DEFLATED}
                        for item in entries
                    )
                    or "manifest.json" not in names
                    or zipped.getinfo("manifest.json").file_size > 1024 * 1024
                ):
                    raise BackupProblem("invalid")
                manifest = json.loads(zipped.read("manifest.json"))
                if not isinstance(manifest, dict) or manifest.get("application") != "HitRadar":
                    raise BackupProblem("invalid")
                version = manifest.get("version", "")
                if (
                    manifest.get("format") != 1
                    or not isinstance(version, str)
                    or not re.fullmatch(r"\d+\.\d+\.\d+", version)
                    or tuple(map(int, version.split("."))) > tuple(map(int, self.version.split(".")))
                ):
                    raise BackupProblem("incompatible")
                files = manifest.get("files")
                if (
                    not isinstance(files, dict)
                    or set(files) != set(names) - {"manifest.json"}
                    or not REQUIRED_DATABASES <= set(files)
                ):
                    raise BackupProblem("invalid")
                for index, (name, metadata) in enumerate(files.items()):
                    if progress:
                        progress("checking", index, len(files))
                    if not data_name(name) or not isinstance(metadata, dict):
                        raise BackupProblem("invalid")
                    item = zipped.getinfo(name)
                    if metadata.get("size") != item.file_size:
                        raise BackupProblem("invalid")
                    target = destination.joinpath(*name.split("/"))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zipped.open(item) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output, 1024 * 1024)
                    if self.digest(target) != metadata.get("sha256"):
                        raise BackupProblem("invalid")
                    if name in DATABASES:
                        self.validate_database(name, target)
                    if progress:
                        progress("checking", index + 1, len(files))
                return files
        except (BadZipFile, ValueError, TypeError, KeyError, NotImplementedError, EOFError) as error:
            raise BackupProblem("invalid") from error

    def validate_database(self, name, path):
        try:
            with closing(readonly(path)) as db:
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise BackupProblem("database")
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise BackupProblem("database")
                live = self.data / name
                if live.is_file():
                    with closing(readonly(live)) as current:
                        if schema(db) != schema(current):
                            raise BackupProblem("incompatible")
                elif name != "push.sqlite3" or schema(db) != {
                    ("table", "push_tests"): "CREATE TABLE push_tests (sent_at INTEGER NOT NULL)"
                }:
                    raise BackupProblem("incompatible")
                if name == "auth.sqlite3":
                    password_owner = False
                    passwords = []
                    saved_oidc = None
                    if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='auth_method_settings'"
                    ).fetchone():
                        saved_oidc = db.execute(
                            "SELECT value FROM auth_method_settings WHERE key='oidc_configuration'"
                        ).fetchone()
                    restored_oidc = None
                    if saved_oidc:
                        try:
                            key = os.environ.get("HITRADAR_AUTH_KEY") or (self.data / "auth.key").read_bytes()
                            restored_oidc = json.loads(Fernet(key).decrypt(saved_oidc[0]))
                            from auth_methods import Methods

                            Methods.validate_oidc_configuration(
                                restored_oidc, secure=self.auth.secure if self.auth else False
                            )
                        except (
                            OSError,
                            ValueError,
                            RuntimeError,
                            TypeError,
                            KeyError,
                            InvalidToken,
                        ) as error:
                            raise BackupProblem("auth_key") from error
                    elif self.auth:
                        try:
                            # Match what the running resolver uses after this backup
                            # removes a saved snapshot, not today's live saved provider.
                            restored_oidc = self.auth.oidc_configuration()
                        except (RuntimeError, ValueError, TypeError, KeyError) as error:
                            raise BackupProblem("owner") from error
                    if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='password_credentials'"
                    ).fetchone():
                        passwords = db.execute(
                            "SELECT account_id, secret FROM password_credentials"
                        ).fetchall()
                        if passwords:
                            try:
                                key = (
                                    os.environ.get("HITRADAR_AUTH_KEY")
                                    or (self.data / "auth.key").read_bytes()
                                )
                                cipher = Fernet(key)
                                for account_id, encrypted in passwords:
                                    cipher.decrypt(encrypted)
                                    password_owner |= account_id == "owner"
                            except (OSError, ValueError, InvalidToken) as error:
                                raise BackupProblem("auth_key") from error
                    enabled = (
                        db.execute(
                            "SELECT value FROM auth_method_settings WHERE key='password_enabled'"
                        ).fetchone()
                        if passwords
                        else None
                    )
                    password_owner = password_owner and enabled and enabled[0] == "true"
                    passkey_owner = db.execute(
                        "SELECT 1 FROM accounts JOIN passkeys ON accounts.id = passkeys.account_id "
                        "WHERE accounts.id = 'owner'"
                    ).fetchone()
                    oidc_owner = False
                    provider = restored_oidc
                    if not passkey_owner and not password_owner and self.auth and provider:
                        oidc_owner = db.execute(
                            "SELECT 1 FROM external_identities WHERE account_id='owner' AND issuer=?",
                            (provider["ISSUER"],),
                        ).fetchone()
                        if oidc_owner:
                            oidc_owner = self.auth.provider_ready(provider)
                    if not (passkey_owner or password_owner or oidc_owner):
                        raise BackupProblem("owner")
        except sqlite3.DatabaseError as error:
            raise BackupProblem("database") from error

    def upload(self, source, progress=None):
        if source.stat().st_size > ZIP_LIMIT:
            raise BackupProblem("size")
        with tempfile.TemporaryDirectory(prefix=".validate-", dir=self.folder) as temporary:
            self.validate(source, Path(temporary), progress)
        return self.publish(source)

    def safe_target(self, name):
        if not data_name(name):
            raise BackupProblem("unsafe_path")
        target = self.data.joinpath(*name.split("/"))
        if target.is_symlink() or any(
            parent.is_symlink() or (parent.exists() and not parent.is_dir())
            for parent in target.parents
            if parent.is_relative_to(self.data)
        ):
            raise BackupProblem("unsafe_path")
        return target

    def recover(self, folder):
        journal = folder / "journal.json"
        if journal.is_file() and not (folder / "committed").exists():
            entries = json.loads(journal.read_text(encoding="utf-8"))
            for name, existed in entries.items():
                target = self.safe_target(name)
                original = folder / "original" / name
                if original.is_file():
                    target.unlink(missing_ok=True)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(original, target)
                elif not existed:
                    target.unlink(missing_ok=True)
        shutil.rmtree(folder)

    def restore(self, backup_name, progress=None):
        archive = self.path(backup_name)
        folder = Path(tempfile.mkdtemp(prefix=".restore-", dir=self.data))
        try:
            incoming = folder / "incoming"
            incoming.mkdir()
            files = self.validate(archive, incoming, progress)
            with closing(sqlite3.connect(incoming / "auth.sqlite3")) as db:
                scrub(db)
            with closing(sqlite3.connect(incoming / "charts.sqlite3")) as db, db:
                db.execute("UPDATE import_items SET state = 'pending' WHERE state = 'running'")
                db.execute("UPDATE import_jobs SET state = 'paused' WHERE state != 'completed'")
                # A restored revision must never collide with a cached post-backup import.
                db.execute("UPDATE library_state SET token = ?", (uuid4().hex,))
            if progress:
                progress("safety", 0, 0)
            safety = self.create(
                (lambda _phase, step, steps: progress("safety", step, steps)) if progress else None
            )
            existing = dict(self.files())
            names = sorted(set(existing) | set(files))
            targets = {name: self.safe_target(name) for name in names}
            for name in DATABASES & existing.keys():
                with closing(sqlite3.connect(existing[name])) as db:
                    if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                        raise BackupProblem("busy")
                for suffix in ("-wal", "-shm", "-journal"):
                    if Path(str(existing[name]) + suffix).exists():
                        raise BackupProblem("busy")
            (folder / "journal.json").write_text(
                json.dumps({name: name in existing for name in names}), encoding="utf-8"
            )
            for index, (name, target) in enumerate(targets.items()):
                if progress:
                    progress("replacing", index, len(targets))
                if name in existing:
                    original = folder / "original" / name
                    original.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(target, original)
                if name in files:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(incoming / name, target)
                if progress:
                    progress("replacing", index + 1, len(targets))
            (folder / "committed").touch()
        except BaseException:
            self.recover(folder)
            raise
        self.recover(folder)
        return safety


class BackupOperations:
    """One durable operation outside the databases that a restore replaces."""

    def __init__(self, store):
        self.store = store
        self.path = store.folder / ".operation.json"
        self.upload_path = store.folder / ".transfer.zip"
        self.lock = threading.Lock()
        self.state = None
        self.task = None

    def initialize(self):
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
            if self.busy:
                self.update(state="failed", error="interrupted")
        self.upload_path.unlink(missing_ok=True)

    @property
    def busy(self):
        return self.state is not None and self.state["state"] in {"receiving", "running"}

    def update(self, **values):
        with self.lock:
            self.state = {**self.state, **values}
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state), encoding="utf-8")
            os.replace(temporary, self.path)

    def start(self, kind, session, *, name=None, size=0, identifier=None):
        if self.busy:
            raise BackupProblem("busy")
        self.state = {
            "id": identifier or uuid4().hex,
            "kind": kind,
            "session": hashlib.sha256(session.encode()).hexdigest(),
            "state": "receiving" if kind == "upload" else "running",
            "phase": "uploading" if kind == "upload" else "waiting",
            "step": 0,
            "steps": size,
            "name": name,
            "size": size,
            "error": None,
            "result": None,
        }
        self.update()
        if kind == "upload":
            self.upload_path.write_bytes(b"")
        return self.public()

    def matches(self, session):
        return bool(
            self.state and session and self.state["session"] == hashlib.sha256(session.encode()).hexdigest()
        )

    def public(self):
        with self.lock:
            return (
                {key: value for key, value in self.state.items() if key != "session"} if self.state else None
            )

    def progress(self, phase, step, steps):
        self.update(phase=phase, step=step, steps=steps)

    def receive(self, offset, chunk):
        if not self.state or self.state["state"] != "receiving":
            raise BackupProblem("busy")
        current, total = self.state["step"], self.state["steps"]
        if offset < 0 or not chunk or offset + len(chunk) > total:
            raise BackupProblem("invalid")
        with self.upload_path.open("r+b") as output:
            if offset < current:
                output.seek(offset)
                if offset + len(chunk) > current or output.read(len(chunk)) != chunk:
                    raise BackupProblem("invalid")
                return self.public()
            if offset != current:
                raise BackupProblem("invalid")
            output.seek(offset)
            output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        self.progress("uploading", offset + len(chunk), total)
        return self.public()

    async def run(self, maintenance, auth, session, logger):
        try:
            async with maintenance.exclusive():
                account = await finish_thread(auth.account_for_token, session)
                if not account or not account["owner"]:
                    raise BackupProblem("owner")
                kind = self.state["kind"]
                if kind == "create":
                    result = await finish_thread(self.store.create, self.progress)
                elif kind == "restore":
                    safety = await finish_thread(self.store.restore, self.state["name"], self.progress)
                    result = {"safety_backup": safety["name"]}
                else:
                    result = await finish_thread(self.store.upload, self.upload_path, self.progress)
                self.update(state="done", phase="done", result=result)
        except BackupProblem as error:
            logger.warning("HitRadar background backup rejected: %s", error)
            self.update(state="failed", error=str(error))
        except asyncio.CancelledError:
            self.update(state="failed", error="interrupted")
            raise
        except Exception:
            logger.exception("HitRadar background backup failed")
            self.update(state="failed", error="failed")
        finally:
            self.upload_path.unlink(missing_ok=True)

    async def shutdown(self):
        if self.task:
            # Complete disk work and retain its real outcome during graceful shutdown.
            await self.task
