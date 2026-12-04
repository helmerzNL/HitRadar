import sys
from pathlib import Path
from subprocess import run

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py"


@pytest.mark.parametrize(
    ("text", "accepted"),
    [
        ("# Release\n\n## Nederlands\n- Nieuw.\n\n## English\n- New.\n", True),
        ("## Nederlands\n- Nieuw.\n", False),
        ("## Nederlands\n- Nieuw.\n\n## English\n<!-- TODO -->\n## Other\n- Not English notes.", False),
    ],
)
def test_release_requires_both_languages(tmp_path, text, accepted):
    notes = tmp_path / "v1.2.3-beta.1.md"
    notes.write_text(text, encoding="utf-8")
    result = run([sys.executable, str(SCRIPT), str(notes)], capture_output=True, text=True, check=False)
    assert (result.returncode == 0) is accepted
    if not accepted:
        assert notes.name in result.stderr
