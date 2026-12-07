import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def backup(source, target, exclude=()):
    folder = target.parent
    folder.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete_on_close=False) as temporary:
        staging = Path(temporary.name)
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
            closing(sqlite3.connect(staging)) as copy,
        ):
            original.backup(copy)
            copy.execute("PRAGMA secure_delete=ON")
            for table in exclude:
                if copy.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone():
                    copy.execute(f"DELETE FROM {table}")
            copy.commit()
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise RuntimeError("The backup failed SQLite's integrity check")
        # NamedTemporaryFile removes the original name at context exit.
        os.link(staging, target)
    print(f"SQLite backup: {target}")


data = Path(os.environ["HITRADAR_DATA_DIR"])
stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
for name, suffix, exclude in (
    ("push.sqlite3", "", ()),
    (
        "auth.sqlite3",
        "-auth",
        (
            "sessions",
            "challenges",
            "setup_limit",
            "invites",
            "method_flows",
            "method_limits",
            "oauth_tokens",
            "oauth_codes",
            "oauth_families",
        ),
    ),
    ("charts.sqlite3", "-charts", ()),
):
    source = data / name
    if source.is_file():
        backup(source, data / "backups" / f"pre-update-{stamp}{suffix}.sqlite3", exclude)
