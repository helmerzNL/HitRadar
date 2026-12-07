import argparse
import re
import subprocess
import tomllib
from pathlib import Path

from release_notes import require_bilingual_notes

ROOT = Path(__file__).resolve().parents[1]
PROTECTED = (".github/workflows/", ".githooks/", "scripts/", "static/", "templates/", "tests/")
RUNTIME_FILES = {
    ".dockerignore",
    ".env.example",
    ".gitignore",
    ".python-version",
    "Dockerfile",
    "docker-compose.yml",
    "app.py",
    "analyses.py",
    "analysis_messages.json",
    "chart_statistics.py",
    "statistics_messages.json",
    "artists.py",
    "auth.py",
    "auth_methods.py",
    "backups.py",
    "backup_messages.json",
    "account_messages.json",
    "charts.py",
    "library_index.py",
    "library_vectors.py",
    "sources.py",
    "import_jobs.py",
    "chart_messages.json",
    "messages.json",
    "mcp.py",
    "mcp_http.py",
    "oauth.py",
    "mcp_messages.json",
    "pyproject.toml",
    "updates.py",
    "uv.lock",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8").strip()


def version(value):
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", value):
        raise SystemExit(f"Invalid VERSION: {value!r}. Use MAJOR.MINOR.PATCH.")
    return tuple(map(int, value.split(".")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--bump", action="store_true")
    args = parser.parse_args()
    diff = ["diff", "--name-only", "--no-renames"]
    diff += ["--cached", args.base] if args.staged else [args.base, "HEAD"]
    changed = git(*diff).splitlines()
    if not any(
        not path.endswith((".md", ".txt")) and (path in RUNTIME_FILES or path.startswith(PROTECTED))
        for path in changed
    ):
        return
    content = (
        (lambda path: git("show", f":{path}"))
        if args.staged and not args.bump
        else (lambda path: (ROOT / path).read_text(encoding="utf-8"))
    )
    existing = subprocess.run(
        ["git", "cat-file", "-e", f"{args.base}:VERSION"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    old = version(git("show", f"{args.base}:VERSION")) if existing.returncode == 0 else None
    current = version(content("VERSION").strip())
    if args.bump and old is not None and current <= old:
        new = ".".join(map(str, (old[0], old[1], old[2] + 1)))
        (ROOT / "VERSION").write_text(new + "\n", encoding="utf-8")
        for path, pattern in (
            ("pyproject.toml", r'(?m)^version = "[^"]+"'),
            ("uv.lock", r'(?m)(name = "hitradar"\n)version = "[^"]+"'),
        ):
            file = ROOT / path
            text = file.read_text(encoding="utf-8")
            text, matches = re.subn(
                pattern,
                lambda match: f'{match.group(1) if match.lastindex else ""}version = "{new}"',
                text,
                count=1,
            )
            if matches != 1:
                raise SystemExit(f"Could not synchronize {path}; set version {new} and regenerate uv.lock.")
            file.write_text(text, encoding="utf-8")
        return
    if old is not None and current <= old:
        raise SystemExit(
            "Protected paths changed: run `python scripts/version.py --staged --bump` and stage VERSION, pyproject.toml and uv.lock."
        )
    lock_version = next(
        (
            package["version"]
            for package in tomllib.loads(content("uv.lock"))["package"]
            if package["name"] == "hitradar"
        ),
        None,
    )
    if (
        content("VERSION").strip() != tomllib.loads(content("pyproject.toml"))["project"]["version"]
        or content("VERSION").strip() != lock_version
    ):
        raise SystemExit("Sync VERSION with pyproject.toml and run `uv lock`, then stage the three files.")
    notes = f"docs/releases/v{content('VERSION').strip()}.md"
    if args.staged:
        notes_exist = (
            subprocess.run(
                ["git", "cat-file", "-e", f":{notes}"], cwd=ROOT, capture_output=True, check=False
            ).returncode
            == 0
        )
    else:
        notes_exist = (ROOT / notes).is_file()
    require_bilingual_notes(content(notes) if notes in changed and notes_exist else "", notes)


if __name__ == "__main__":
    main()
