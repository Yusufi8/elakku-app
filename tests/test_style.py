"""The stylesheet keeps to its own rules: five text sizes and one spacing scale (app/static/style.css, top)."""
import re
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "app" / "static" / "style.css").read_text()
SCALE = {0, 1, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24}
# Room the layout needs, not spacing between things: the page's bottom (over the phone's tab bar), the search
# box's icon, numbered steps' numbers, the password box's Show button, an empty deck's message.
ROOM = {36, 40, 50, 68, 70, 84}


def test_spacing_stays_on_the_scale():
    off = []
    for m in re.finditer(r"(?<![-\w])(?:padding|margin|gap|row-gap|column-gap)(?:-[a-z-]+)?\s*:\s*([^;}]+)", CSS):
        for v in re.findall(r"(\d+(?:\.\d+)?)px", m.group(1)):
            if float(v) not in SCALE | ROOM:
                off.append(f"line {CSS.count(chr(10), 0, m.start()) + 1}: {v}px")
    assert not off, "Spacing off the scale: " + ", ".join(off)


def test_font_sizes_use_the_five_tokens():
    sizes = re.findall(r"(?<![-\w])font-size\s*:\s*([^;}]+)", CSS)
    # 16px in phone form fields is deliberate: below that, phones zoom in when a field is tapped.
    loose = [s.strip() for s in sizes if "var(--t-" not in s and s.strip() not in ("inherit", "100%", "1em", "16px")]
    assert not loose, f"Font sizes outside the five tokens: {loose}"


def test_text_on_coloured_backgrounds_follows_the_theme():
    """White text on --good or --accent fails contrast in dark mode, where those colours are light."""
    for rule in re.findall(r"\{[^}]*background:\s*var\(--(?:good|accent)\)[^}]*\}", CSS):
        assert "color: #fff" not in rule, rule
