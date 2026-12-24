"""Draw the site's raster brand assets: the social preview card and the icons.

Run once and commit the output; nothing in the pipeline depends on it.

    python scripts/make_brand_assets.py

Writes site/og.png (1200x630, the Open Graph / Twitter card), site/favicon.ico
and site/apple-touch-icon.png.  Needs Pillow and a bold sans-serif font.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SITE = Path(__file__).resolve().parent.parent / "site"
FONTS = [  # (path, index of the bold face, index of the regular face)
    ("/System/Library/Fonts/Helvetica.ttc", 1, 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0, 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0, 0),
]
PAGE, INK, INK2, MUTED, ACCENT, TRACK = "#f9f9f7", "#0b0b0b", "#52514e", "#898781", "#2a78d6", "#e9e8e2"
BARS = [("Maturity", 0.86, "#0ca30c"), ("Health", 0.78, "#0ca30c"), ("Popularity", 0.64, "#2a78d6"),
        ("Sustainability", 0.71, "#0ca30c"), ("Risk", 0.18, "#0ca30c")]


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    for path, bold_index, regular_index in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, size, index=bold_index if bold else regular_index)
    raise SystemExit("No usable font found; add one to FONTS.")


def rounded(draw: ImageDraw.ImageDraw, box, radius: int, fill: str) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def mark(size: int) -> Image.Image:
    """The blue rounded square with a white W, drawn large and scaled down."""
    scale = 8
    big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    rounded(d, (0, 0, size * scale - 1, size * scale - 1), size * scale // 4, ACCENT)
    f = font(int(size * scale * 0.56))
    box = d.textbbox((0, 0), "W", font=f)
    d.text(((size * scale - (box[2] - box[0])) / 2 - box[0], (size * scale - (box[3] - box[1])) / 2 - box[1]),
           "W", font=f, fill="#ffffff")
    return big.resize((size, size), Image.LANCZOS)


def social_card() -> Image.Image:
    img = Image.new("RGB", (1200, 630), PAGE)
    d = ImageDraw.Draw(img)
    img.paste(mark(96), (80, 78), mark(96))
    d.text((204, 84), "OpenScores", font=font(76), fill=INK)
    d.text((82, 218), "White Scores for open source AI", font=font(54), fill=INK)
    d.text((82, 296), "About 2,000 GitHub projects ranked on maturity, health,", font=font(30, bold=False), fill=INK2)
    d.text((82, 338), "popularity, sustainability and risk. Refreshed every four hours.", font=font(30, bold=False), fill=INK2)
    x, y, width = 82, 420, 190
    for label, value, colour in BARS:
        d.text((x, y), label.upper(), font=font(17), fill=MUTED)
        rounded(d, (x, y + 34, x + width, y + 46), 6, TRACK)
        rounded(d, (x, y + 34, x + int(width * value), y + 46), 6, colour)
        x += width + 22
    d.text((82, 540), "openscores.io", font=font(30), fill=ACCENT)
    d.text((300, 543), "·  run by the Open Intelligence Foundation  ·  data CC BY 4.0", font=font(26, bold=False), fill=MUTED)
    return img


def main() -> None:
    social_card().save(SITE / "og.png", optimize=True)
    mark(180).save(SITE / "apple-touch-icon.png", optimize=True)
    mark(256).save(SITE / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    for name in ("og.png", "apple-touch-icon.png", "favicon.ico"):
        print("%s  %d bytes" % (name, (SITE / name).stat().st_size))


if __name__ == "__main__":
    main()
