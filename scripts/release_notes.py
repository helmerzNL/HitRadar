import re
import sys
from pathlib import Path

SECTIONS = ("Nederlands", "English")
HEADING = re.compile(r"^## (.+)$", re.MULTILINE)


def has_bilingual_notes(text):
    headings = list(HEADING.finditer(text))
    for language in SECTIONS:
        sections = [
            text[heading.end() : headings[index + 1].start() if index + 1 < len(headings) else len(text)]
            for index, heading in enumerate(headings)
            if heading.group(1).strip() == language
        ]
        if len(sections) != 1 or not re.search(
            r"\w", re.sub(r"<!--.*?-->", "", sections[0], flags=re.DOTALL)
        ):
            return False
    return True


def require_bilingual_notes(text, path):
    if not has_bilingual_notes(text):
        raise SystemExit(
            f"Add release notes in {path} with non-empty `## Nederlands` and `## English` sections."
        )


if __name__ == "__main__":
    path = Path(sys.argv[1])
    require_bilingual_notes(path.read_text(encoding="utf-8") if path.is_file() else "", path)
