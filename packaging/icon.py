"""Draws the program's mark: balloon number one, with its leader line, as it sits on a first-off drawing."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S, ORANGE = 1024, "#D33F08"
HERE = Path(__file__).resolve().parent


def mark(small=False):
    """At 32 pixels and below the line is heavier and the number larger, so it stays readable."""
    img = Image.new("RGBA", (S, S))
    d = ImageDraw.Draw(img)
    c, r = (590, 434), 404
    tip, wide, dot = (78, 946), 92 if small else 60, 78 if small else 62
    d.line([(c[0] - r * .6, c[1] + r * .6), (tip[0] + dot, tip[1] - dot)], fill=ORANGE, width=wide)
    d.ellipse((tip[0], tip[1] - 2 * dot, tip[0] + 2 * dot, tip[1]), fill=ORANGE)
    d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=ORANGE)
    f = ImageFont.truetype(str(HERE.parent / "firstoff" / "ui" / "fonts" / "Geist-Medium.ttf"), 600 if small else 540)
    d.text((c[0] - 14, c[1]), "1", font=f, fill="white", anchor="mm", stroke_width=14 if small else 0, stroke_fill="white")
    return img


big, little = mark(), mark(True)
sizes = [little.resize((n, n), Image.LANCZOS) for n in (16, 20, 24, 32)] + [big.resize((n, n), Image.LANCZOS) for n in (48, 64, 128, 256)]
for ico in (HERE / "firstoff.ico", HERE.parent / "firstoff" / "ui" / "firstoff.ico"):
    sizes[-1].save(ico, append_images=sizes[:-1], sizes=[i.size for i in sizes])
sizes[-1].save(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "firstoff" / "ui" / "firstoff.png")
