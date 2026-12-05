import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parents[1] / "static" / "style.css").read_text(encoding="utf-8")


def tokens(selector):
    block = re.search(re.escape(selector) + r"\s*\{([^}]+)}", CSS)[1]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


def luminance(colour):
    assert re.fullmatch(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?", colour), colour
    digits = colour[1:]
    if len(digits) == 3:
        digits = "".join(char * 2 for char in digits)
    channels = [int(digits[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("accent", ["rose", "blue", "amber"])
@pytest.mark.parametrize("extra_contrast", [False, True])
def test_theme_palettes_keep_text_controls_and_focus_readable(mode, accent, extra_contrast):
    palette = tokens(":root")
    if mode == "dark":
        palette.update(tokens(':root[data-theme="dark"]'))
    if accent != "rose":
        palette.update(tokens(f':root[data-accent="{accent}"]'))
        if mode == "dark":
            palette.update(tokens(f':root[data-theme="dark"][data-accent="{accent}"]'))
    if extra_contrast:
        palette.update(tokens(':root[data-contrast="more"]'))
        if mode == "dark":
            palette.update(tokens(':root[data-theme="dark"][data-contrast="more"]'))

    for foreground, background, minimum in [
        ("--text", "--bg", 4.5),
        ("--text", "--surface", 4.5),
        ("--muted", "--bg", 4.5),
        ("--muted", "--surface-muted", 4.5),
        ("--primary", "--surface", 4.5),
        ("--primary-strong", "--selection", 4.5),
        ("--on-primary", "--primary", 4.5),
        ("--on-primary", "--primary-strong", 4.5),
        ("--control-border", "--surface", 3),
        ("--primary", "--bg", 3),
    ]:
        values = sorted([luminance(palette[foreground]), luminance(palette[background])])
        ratio = (values[1] + 0.05) / (values[0] + 0.05)
        assert ratio >= minimum, (mode, accent, extra_contrast, foreground, background, ratio)
