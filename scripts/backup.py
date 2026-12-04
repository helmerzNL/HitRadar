import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

data = Path(os.environ["HITRADAR_DATA_DIR"])
source = data / "push.sqlite3"
if not source.exists():
    print("No HitRadar database exists yet; no database backup is needed.")
else:
    folder = data / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"pre-update-{stamp}.sqlite3"
    with tempfile.NamedTemporaryFile(dir=folder, delete_on_close=False) as temporary:
        staging = Path(temporary.name)
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
            closing(sqlite3.connect(staging)) as copy,
        ):
            original.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise RuntimeError("The backup failed SQLite's integrity check")
        # NamedTemporaryFile removes the original name at context exit.
        os.link(staging, target)
    print(f"SQLite backup: {target}")
