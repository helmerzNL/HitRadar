import subprocess
from pathlib import Path

subprocess.run(
    ["git", "config", "--local", "core.hooksPath", ".githooks"],
    cwd=Path(__file__).resolve().parents[1],
    check=True,
)
