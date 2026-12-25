"""Draw Elakku's icons: the white "E" on Elakku's blue, the same mark as the logo on every page (base.html).

    python scripts/make_icons.py          writes app/static/icon-*.png, site/icon.png and the Android launcher icons

Run again only when the mark or the colour changes. Needs Pillow and the DejaVu Sans Bold font (any Linux has it).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BLUE, WHITE = (47, 91, 211, 255), (255, 255, 255, 255)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
RES = ROOT / "android" / "app" / "src" / "main" / "res"
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def letter(img: Image.Image, cap: float) -> None:
    """A white E centred on the image, `cap` = the letter's height as a share of the image's height."""
    size = img.size[0]
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, 10)
    font = ImageFont.truetype(FONT, int(10 * cap * size / (font.getbbox("E")[3] - font.getbbox("E")[1])))
    x0, y0, x1, y1 = draw.textbbox((0, 0), "E", font=font)
    draw.text(((size - (x1 - x0)) / 2 - x0, (size - (y1 - y0)) / 2 - y0), "E", font=font, fill=WHITE)


def rounded(size: int, scale: int = 4) -> Image.Image:
    """The blue rounded square with the E (drawn 4× bigger, then made smaller, for smooth edges)."""
    big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * scale - 1, size * scale - 1), radius=int(size * scale * 0.22), fill=BLUE)
    letter(big, 0.48)
    return big.resize((size, size), Image.LANCZOS)


def full(size: int, cap: float, background=BLUE, scale: int = 4) -> Image.Image:
    big = Image.new("RGBA", (size * scale, size * scale), background)
    letter(big, cap)
    return big.resize((size, size), Image.LANCZOS)


def main() -> None:
    static = ROOT / "app" / "static"
    rounded(192).save(static / "icon-192.png", optimize=True)
    rounded(512).save(static / "icon-512.png", optimize=True)
    full(512, 0.34).save(static / "icon-maskable-512.png", optimize=True)  # the E inside the safe circle (80%)
    rounded(192).save(ROOT / "site" / "icon.png", optimize=True)
    for name, k in DENSITIES.items():
        folder = RES / f"mipmap-{name}"
        folder.mkdir(parents=True, exist_ok=True)
        rounded(round(48 * k)).save(folder / "ic_launcher.png", optimize=True)  # before Android 8
        # Android 8+: the blue comes from @color/icon_background; the E sits in the 66 of 108 dp that always show.
        full(round(108 * k), 0.30, background=(0, 0, 0, 0)).save(folder / "ic_launcher_foreground.png", optimize=True)
    print("Icons written.")


if __name__ == "__main__":
    main()
