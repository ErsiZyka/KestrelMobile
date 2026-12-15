#!/usr/bin/env python3
"""Generate Kestrel brand assets (coral + charcoal) from a single vector-like glyph.

Run from the repository root:  python scripts/branding/generate_brand_assets.py
Requires Pillow. Overwrites Android mipmaps/splash and Compose resources (Android scope).
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
BG = (11, 12, 14)          # #0B0C0E charcoal
TEXT = (244, 244, 245)     # #F4F4F5
MAIN = ("FF5A5F", "FFB4B8")  # coral -> light coral
VARIANTS = {
    "": MAIN,
    "arctic_blue": ("38BDF8", "A5D8FF"),
    "emerald": ("34D399", "A7F3D0"),
    "rose_gold": ("F4A6A3", "FFD6C9"),
    "copper": ("D98B5F", "FFD0A8"),
    "graphite": ("A3AAB5", "E5E7EB"),
    "gold": ("F5C451", "FFE7A3"),
}
DENSITIES = {"mdpi": 1.0, "hdpi": 1.5, "xhdpi": 2.0, "xxhdpi": 3.0, "xxxhdpi": 4.0}


def hexc(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def bezier(p0, p1, p2, p3, n=48):
    out = []
    for i in range(n + 1):
        t = i / n
        mt = 1 - t
        out.append((
            mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * p3[0],
            mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * p3[1],
        ))
    return out


def rounded_polygon(points, radius, n=12):
    out = []
    m = len(points)
    for i in range(m):
        p_prev, p, p_next = points[(i - 1) % m], points[i], points[(i + 1) % m]
        v1 = (p_prev[0] - p[0], p_prev[1] - p[1])
        v2 = (p_next[0] - p[0], p_next[1] - p[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        r = min(radius, l1 / 2, l2 / 2)
        a = (p[0] + v1[0] / l1 * r, p[1] + v1[1] / l1 * r)
        b = (p[0] + v2[0] / l2 * r, p[1] + v2[1] / l2 * r)
        for k in range(n + 1):
            t = k / n
            mt = 1 - t
            out.append((
                mt * mt * a[0] + 2 * mt * t * p[0] + t * t * b[0],
                mt * mt * a[1] + 2 * mt * t * p[1] + t * t * b[1],
            ))
    return out


def glyph_mask(size: int, cut: bool = True) -> Image.Image:
    s = size * 4
    m = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(m)
    # Play/wing triangle with a swooping feather slash.
    pts = [(0.285 * s, 0.235 * s), (0.285 * s, 0.775 * s), (0.775 * s, 0.505 * s)]
    d.polygon(rounded_polygon(pts, 0.055 * s), fill=255)
    if cut:
        top = bezier((0.20 * s, 0.63 * s), (0.42 * s, 0.61 * s), (0.66 * s, 0.47 * s), (0.875 * s, 0.23 * s), 64)
        bot = bezier((0.875 * s, 0.31 * s), (0.64 * s, 0.55 * s), (0.42 * s, 0.685 * s), (0.20 * s, 0.715 * s), 64)
        d.polygon(top + list(reversed(bot)), fill=0)
        f_top = bezier((0.30 * s, 0.80 * s), (0.46 * s, 0.775 * s), (0.60 * s, 0.735 * s), (0.72 * s, 0.675 * s), 40)
        f_bot = bezier((0.72 * s, 0.72 * s), (0.60 * s, 0.79 * s), (0.46 * s, 0.825 * s), (0.30 * s, 0.845 * s), 40)
        d.polygon(f_top + list(reversed(f_bot)), fill=255)
    return m.resize((size, size), Image.Resampling.LANCZOS)


def gradient(size: int, c1, c2, angle: float = 35) -> Image.Image:
    g = Image.new("RGB", (size, size))
    px = g.load()
    a = math.radians(angle)
    dx, dy = math.cos(a), math.sin(a)
    vals = []
    for y in range(size):
        for x in range(size):
            vals.append((x / size) * dx + (y / size) * dy)
    mn, mx = min(vals), max(vals)
    denom = mx - mn or 1.0
    i = 0
    for y in range(size):
        for x in range(size):
            t = (vals[i] - mn) / denom
            i += 1
            px[x, y] = (
                int(c1[0] + (c2[0] - c1[0]) * t),
                int(c1[1] + (c2[1] - c1[1]) * t),
                int(c1[2] + (c2[2] - c1[2]) * t),
            )
    return g


def make_glyph(size: int, c1, c2, cut: bool = True):
    mask = glyph_mask(size, cut=cut)
    grad = gradient(size, c1, c2)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    return out, mask


def icon(size: int, c1, c2, rounded: bool = False, circle: bool = False, glyph_frac: float = 0.70) -> Image.Image:
    s = size * 4
    im = Image.new("RGBA", (s, s), BG + (255,))
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-s * 0.2, -s * 0.3, s * 0.8, s * 0.7), fill=c1 + (55,))
    gd.ellipse((s * 0.35, s * 0.45, s * 1.2, s * 1.25), fill=c1 + (32,))
    glow = glow.filter(ImageFilter.GaussianBlur(s * 0.12))
    im.alpha_composite(glow)
    if rounded or circle:
        mask = Image.new("L", (s, s), 0)
        md = ImageDraw.Draw(mask)
        if circle:
            md.ellipse((0, 0, s, s), fill=255)
        else:
            md.rounded_rectangle((0, 0, s, s), radius=int(s * 0.225), fill=255)
        out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        im = out
    gw = int(s * glyph_frac)
    glyph, _ = make_glyph(gw, c1, c2)
    im.alpha_composite(glyph, ((s - gw) // 2, (s - gw) // 2))
    return im.resize((size, size), Image.Resampling.LANCZOS)


def glyph_only(size: int, c1, c2, frac: float = 0.62, white: bool = False) -> Image.Image:
    s = size * 4
    gw = int(s * frac)
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    mask = glyph_mask(gw, cut=True)
    if white:
        fill = Image.new("RGBA", (gw, gw), (255, 255, 255, 255))
    else:
        fill = gradient(gw, c1, c2).convert("RGBA")
    im.paste(fill, ((s - gw) // 2, (s - gw) // 2), mask)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def wordmark(width: int, height: int, c1, c2) -> Image.Image:
    scale = 4
    w, h = width * scale, height * scale
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gw = int(h * 0.86)
    glyph, _ = make_glyph(gw, c1, c2)
    gx = int(h * 0.05)
    im.alpha_composite(glyph, (gx, (h - gw) // 2))
    windir = os.environ.get("WINDIR", "C:/Windows")
    candidates = [Path(windir) / "Fonts/segseub.ttf", Path(windir) / "Fonts/segoeuib.ttf",
                  Path(windir) / "Fonts/seguisb.ttf", Path(windir) / "Fonts/arialbd.ttf"]
    font_path = next((str(p) for p in candidates if p.exists()), None)
    if font_path is None:
        raise SystemExit("No suitable bold font found for the wordmark")
    assert font_path is not None
    text = "kestrel"
    tracking_frac = 0.012
    fs = int(h * 0.62)
    avail = w - (gx + gw) - int(w * 0.03)
    while fs > 10:
        font = ImageFont.truetype(font_path, fs)
        widths = [font.getlength(ch) for ch in text]
        tracking = int(h * tracking_frac)
        total = sum(widths) + tracking * (len(text) - 1)
        if total <= avail:
            break
        fs -= 2
    font = ImageFont.truetype(font_path, fs)
    widths = [font.getlength(ch) for ch in text]
    tracking = int(h * tracking_frac)
    total = sum(widths) + tracking * (len(text) - 1)
    x = int(gx + gw + (avail - total) / 2 + h * 0.06)
    tb = font.getbbox(text)
    y = (h - (tb[3] - tb[1])) // 2 - tb[1]
    d = ImageDraw.Draw(im)
    for ch, cw in zip(text, widths):
        d.text((x, y), ch, font=font, fill=TEXT + (255,))
        x += cw + tracking
    return im.resize((width, height), Image.Resampling.LANCZOS)


def save(img: Image.Image, path: Path, **kwargs):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".webp":
        kwargs.setdefault("quality", 92)
        kwargs.setdefault("method", 6)
    img.save(path, **kwargs)


def main():
    res = ROOT / "composeApp/src/commonMain/composeResources/drawable"
    andres = ROOT / "composeApp/src/androidMain/res"

    # Compose resources: app icons, wordmarks, launch symbol.
    for name, (h1, h2) in VARIANTS.items():
        c1, c2 = hexc(h1), hexc(h2)
        suffix = f"_{name}" if name else ""
        icon(256, c1, c2).convert("RGB").save(res / f"app_icon_{'original' if not name else name}.png")
        wordmark(1085, 344, c1, c2).save(res / f"app_logo_wordmark_{'original' if not name else name}.png")
        save(icon(256, c1, c2), ROOT / "composeApp/src/commonMain/composeResources/drawable/launch_symbol.png")
    save(glyph_only(588, hexc(MAIN[0]), hexc(MAIN[1]), frac=0.72), ROOT / "composeApp/src/commonMain/composeResources/drawable/launch_symbol.png")

    # Android launcher icons + splash logos.
    for (variant, (h1, h2)) in VARIANTS.items():
        c1, c2 = hexc(h1), hexc(h2)
        suffix = f"_{variant}" if variant else ""
        save(glyph_only(770, c1, c2, frac=0.62), andres / f"drawable-nodpi/ic_splash_logo{suffix}.webp")
        for density, factor in DENSITIES.items():
            legacy = int(48 * factor)
            fg = int(108 * factor)
            d = andres / f"mipmap-{density}"
            if not variant:
                save(icon(legacy, c1, c2), d / "ic_launcher.webp")
                save(icon(legacy, c1, c2, circle=True), d / "ic_launcher_round.webp")
            else:
                save(icon(legacy, c1, c2), d / f"ic_launcher_{variant}.webp")
            save(glyph_only(fg, c1, c2, frac=0.58), d / f"ic_launcher{suffix}_foreground.webp")
            save(glyph_only(fg, c1, c2, frac=0.58, white=True), d / "ic_launcher_monochrome.webp")

    print("Kestrel brand assets generated.")


if __name__ == "__main__":
    main()
