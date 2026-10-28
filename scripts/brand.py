#!/usr/bin/env python3
"""Regenerate the brand art from the cloud's own geometry (the same numbers as AUTM/Agents/Cloud.swift):
the app icon set, the logo, the README banner and the state sheet.
    uv run --with pillow --with numpy python scripts/brand.py
Writes AUTM/Assets.xcassets/AppIcon.appiconset and docs/brand/. Change a shape or color in Cloud.swift? Change it
here too, then rerun. See docs/BRAND.md.
"""
import math, os
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SS = 4                        # supersampling

# ── Cloud.swift ─────────────────────────────────────────────────────────────────────────────────
PUFFS = [(-0.50, -0.02, 0.38), (-0.04, -0.22, 0.42), (0.44, -0.06, 0.38), (0.70, 0.22, 0.27), (-0.72, 0.22, 0.27)]
BODY = (-0.96, -0.04, 1.92, 0.62, 0.31)          # x, y, w, h, corner
EYES = [(-0.25, 0.16), (0.25, 0.16)]
EYE_R = (0.165, 0.205)
PUPIL_R = 0.105
GAZE = 0.06
BLUE, LAVENDER, PINK = (107, 163, 255), (184, 163, 255), (255, 158, 209)
DEEP, INK, ROSE = (61, 41, 122), (18, 15, 31), (255, 97, 115)

# the brand's night: deep indigo glowing lavender behind the cloud
NIGHT, NIGHT_DEEP, NIGHT_GLOW = (24, 18, 56), (6, 5, 16), (92, 74, 170)

FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'brand-fonts')


def font(weight, px):
    return ImageFont.truetype(os.path.join(FONTS, f'Inter-{weight}.woff'), int(px))


def lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def mask(size):
    return Image.new('L', size, 0)


def vgrad(size, c0, c1):
    W, H = size
    t = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    col = np.array(c0, np.float32) * (1 - t) + np.array(c1, np.float32) * t
    return Image.fromarray(np.broadcast_to(col[:, None, :], (H, W, 3)).astype(np.uint8))


def glow(size, center, radius, color, alpha):
    W, H = size
    y, x = np.ogrid[0:H, 0:W]
    t = np.clip(np.sqrt((x - center[0]) ** 2 + (y - center[1]) ** 2) / radius, 0, 1)
    a = (1 - t) ** 2 * alpha
    out = np.zeros((H, W, 4), np.uint8)
    out[..., :3] = color
    out[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


# ── the cloud ───────────────────────────────────────────────────────────────────────────────────

def cloud(px, mood='idle', look=(0.0, 0.0), shadow=True):
    """The cloud as a transparent px × px image, drawn like CloudPainter: shadow, gradient body, sheen, shade, eyes."""
    S = px * SS
    half = S / 2 * 0.94
    cx, cy = S / 2, S / 2
    squash = {'happy': 0.06, 'sleep': 0.03, 'alert': -0.05, 'listening': -0.03}.get(mood, 0.0)
    sx, sy = 1 + squash * 0.6, 1 - squash
    cy += (1 - sy) * 0.58 * half

    def P(x, y):
        return cx + x * sx * half, cy + y * sy * half

    shape = mask((S, S))
    d = ImageDraw.Draw(shape)
    for x, y, r in PUFFS:
        (ox, oy) = P(x, y)
        d.ellipse((ox - r * sx * half, oy - r * sy * half, ox + r * sx * half, oy + r * sy * half), fill=255)
    bx, by = P(BODY[0], BODY[1])
    d.rounded_rectangle((bx, by, bx + BODY[2] * sx * half, by + BODY[3] * sy * half), radius=BODY[4] * half, fill=255)

    # the body: a diagonal blue -> lavender -> pink
    y, x = np.mgrid[0:S, 0:S].astype(np.float32)
    ax, ay = P(-0.85, -0.7)
    bx2, by2 = P(0.85, 0.62)
    vx, vy = bx2 - ax, by2 - ay
    t = np.clip(((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy), 0, 1)
    stops = [BLUE, LAVENDER, PINK] if mood != 'alert' else [lerp(c, ROSE, 0.85) for c in (BLUE, LAVENDER, PINK)]
    c0, c1, c2 = (np.array(c, np.float32) for c in stops)
    k = t[..., None]
    col = np.where(k < 0.5, c0 + (c1 - c0) * (k * 2), c1 + (c2 - c1) * (k * 2 - 1))
    # volume: a sheen at the top left, shade underneath
    sxp, syp = P(-0.4, -0.42)
    dist = np.sqrt((x - sxp) ** 2 + (y - syp) ** 2) / (0.95 * half)
    sheen = np.clip(1 - dist, 0, 1)[..., None] * 0.6
    col = col + (255 - col) * sheen
    _, y0 = P(0, 0.12)
    _, y1 = P(0, 0.6)
    shade = np.clip((y - y0) / (y1 - y0), 0, 1)[..., None] * 0.22
    col = col + (np.array(DEEP, np.float32) - col) * shade
    if mood == 'sleep':
        col = col + (np.array(DEEP, np.float32) - col) * 0.25
    body = np.zeros((S, S, 4), np.uint8)
    body[..., :3] = np.clip(col, 0, 255).astype(np.uint8)
    body[..., 3] = np.array(shape)
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    if shadow:
        sh = mask((S, S))
        w, h = 1.25 * sx * half, 0.12 * half
        ImageDraw.Draw(sh).ellipse((cx - w / 2, cy + 0.66 * half - h / 2, cx + w / 2, cy + 0.66 * half + h / 2), fill=60)
        sh = sh.filter(ImageFilter.GaussianBlur(half * 0.06))
        img.paste(DEEP + (255,), (0, 0), sh)
    img.alpha_composite(Image.fromarray(body, 'RGBA'))
    d = ImageDraw.Draw(img)
    gx, gy = P(-0.62, -0.36)
    glint = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glint).ellipse((gx, gy, gx + 0.2 * sx * half, gy + 0.1 * sy * half), fill=(255, 255, 255, 166))
    img.alpha_composite(glint)

    # the eyes
    rx, ry = EYE_R[0] * sx * half, EYE_R[1] * sy * half
    line = max(2, 0.065 * half)
    for i, (ex, ey) in enumerate(EYES):
        c = P(ex, ey)
        if mood in ('happy', 'done'):                                         # ^ ^
            pts = [(c[0] - rx * 0.9 + 1.8 * rx * s / 20, c[1] + ry * 0.25 - 4 * (s / 20) * (1 - s / 20) * ry * 1.1)
                   for s in range(21)]
            d.line(pts, fill=INK + (255,), width=int(line), joint='curve')
            for p in (pts[0], pts[-1]):
                d.ellipse((p[0] - line / 2, p[1] - line / 2, p[0] + line / 2, p[1] + line / 2), fill=INK + (255,))
            continue
        if mood == 'sleep' or (mood == 'wink' and i == 1):                   # shut
            pts = [(c[0] - rx * 0.85 + 1.7 * rx * s / 20, c[1] + 4 * (s / 20) * (1 - s / 20) * ry * 0.28) for s in range(21)]
            d.line(pts, fill=INK + (255,), width=int(line * 0.85), joint='curve')
            continue
        open_ = 0.8 if mood == 'thinking' else 1.0
        eye = mask((S, S))
        ImageDraw.Draw(eye).ellipse((c[0] - rx, c[1] - ry * open_, c[0] + rx, c[1] + ry * open_), fill=255)
        img.paste((255, 255, 255, 255), (0, 0), eye)
        lx, ly = {'thinking': (0.5, -0.8)}.get(mood, look)
        pr = PUPIL_R * (0.7 if mood == 'alert' else 1.1 if mood == 'listening' else 1.0) * min(sx, sy) * half
        pc = (c[0] + lx * GAZE * sx * half, c[1] + ly * GAZE * sy * half)
        pupil = mask((S, S))
        ImageDraw.Draw(pupil).ellipse((pc[0] - pr, pc[1] - pr, pc[0] + pr, pc[1] + pr), fill=255)
        img.paste(INK + (255,), (0, 0), ImageChops.multiply(pupil, eye))
        hr = pr * 0.34
        hx, hy = pc[0] - pr * 0.45, pc[1] - pr * 0.5
        d.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=(255, 255, 255, 242))
    if mood == 'sleep':
        zx, zy = P(0.7, -0.78)
        d.text((zx, zy), 'z', font=font('ExtraBold', 0.36 * half), fill=LAVENDER + (230,), anchor='mm')
    return img.resize((px, px), Image.LANCZOS)


# ── art ────────────────────────────────────────────────────────────────────────────────────────

def night(size, center, radius):
    out = vgrad(size, NIGHT, NIGHT_DEEP).convert('RGBA')
    out.alpha_composite(glow(size, center, radius, NIGHT_GLOW, 0.7))
    return out


def superellipse(n=5, samples=512):
    pts = []
    for i in range(samples):
        t = i / samples * 2 * math.pi
        c, s = math.cos(t), math.sin(t)
        pts.append((math.copysign(abs(c) ** (2 / n), c) * 0.5, math.copysign(abs(s) ** (2 / n), s) * 0.5))
    return pts


def tile(S):
    """Square art for the icon and the logo: the cloud, happy-eyed and looking at you, on the night."""
    art = night((S, S), (S / 2, S * 0.52), S * 0.55)
    c = cloud(int(0.8 * S), 'idle', look=(0.15, 0.25))
    art.alpha_composite(c, (int(S / 2 - c.width / 2), int(S * 0.53 - c.height / 2)))
    return art


def app_icon(path, size=1024):
    """macOS app icon: a squircle on the 824/1024 grid, a hairline of light on its edge, a soft shadow."""
    S = size * 2
    m = 0.1 * S
    pts = [(S / 2 + x * (S - 2 * m), S / 2 + y * (S - 2 * m)) for x, y in superellipse()]
    tile_m = mask((S, S)); ImageDraw.Draw(tile_m).polygon(pts, fill=255)
    art = tile(S)
    rim = mask((S, S)); ImageDraw.Draw(rim).line(pts + pts[:1], fill=60, width=int(0.004 * S))
    art.paste((255, 255, 255, 255), (0, 0), ImageChops.multiply(rim, tile_m))
    shadow = ImageChops.offset(tile_m, 0, int(0.012 * S)).filter(ImageFilter.GaussianBlur(0.012 * S)).point(lambda v: int(v * 0.4))
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    out.paste((0, 0, 0, 255), (0, 0), shadow)
    out.putalpha(shadow)
    out.paste(art, (0, 0), tile_m)
    out.putalpha(ImageChops.lighter(shadow, tile_m))
    out.resize((size, size), Image.LANCZOS).save(path, optimize=True)


def logo(path, size=1024):
    """The logo: the same art on a rounded square, no shadow (README, About)."""
    S = size * 2
    m = mask((S, S)); ImageDraw.Draw(m).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(0.22 * S), fill=255)
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0)); out.paste(tile(S), (0, 0), m)
    out.resize((size, size), Image.LANCZOS).save(path, optimize=True)


MOODS = ['idle', 'listening', 'thinking', 'happy', 'wink', 'alert', 'sleep']


def banner(path, W=1600, H=560):
    """README banner: the notch with the cloud in its wing, the name and the tagline, the cloud's moods below."""
    s = 2
    w, h = W * s, H * s
    img = night((w, h), (w / 2, h * 0.6), w * 0.45)
    nw, nh = 560 * s, 76 * s
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((w / 2 - nw / 2, -30 * s, w / 2 + nw / 2, nh), radius=30 * s, fill=(0, 0, 0, 255))
    for i, bh in enumerate((14, 26, 36, 22, 30)):                  # an equalizer in the left wing
        x = w / 2 - nw / 2 + 52 * s + i * 13 * s
        d.rounded_rectangle((x, nh / 2 - bh * s / 2, x + 6 * s, nh / 2 + bh * s / 2), radius=3 * s, fill=(255, 255, 255, 235))
    small = cloud(64 * s, 'listening', shadow=False)
    img.alpha_composite(small, (int(w / 2 + nw / 2 - 56 * s - small.width / 2), int(nh / 2 - small.height / 2)))
    ty = 132 * s
    d.text((w / 2, ty), 'Autm', font=font('ExtraBold', 104 * s), fill=(250, 250, 250, 255), anchor='mt')
    d.text((w / 2, ty + 128 * s), 'Automate your workflow from your notch!', font=font('Medium', 30 * s),
           fill=(184, 176, 222, 255), anchor='mt')
    n, px = len(MOODS), int(196 * s)
    for i, mood in enumerate(MOODS):
        cx = w * (i + 0.5) / n
        c = cloud(px, mood, look=((i - n / 2) / n * 1.6, -0.4))
        img.alpha_composite(c, (int(cx - px / 2), int(h - px * 0.78)))
    img.convert('RGB').resize((W, H), Image.LANCZOS).save(path, optimize=True)


def states_sheet(path):
    px, pad = 220, 24
    out = Image.new('RGB', (len(MOODS) * (px + pad) + pad, px + 64), (0, 0, 0))
    d = ImageDraw.Draw(out)
    for i, mood in enumerate(MOODS):
        x = pad + i * (px + pad)
        out.paste(cloud(px, mood), (x, 12), cloud(px, mood))
        d.text((x + px / 2, px + 26), mood, font=font('Medium', 18), fill=(170, 165, 200), anchor='mt')
    out.save(path, optimize=True)


if __name__ == '__main__':
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    brand = f'{root}/docs/brand'
    iconset = f'{root}/AUTM/Assets.xcassets/AppIcon.appiconset'
    os.makedirs(brand, exist_ok=True)
    app_icon(f'{brand}/autm-app-icon.png')
    logo(f'{brand}/autm-logo.png')
    banner(f'{brand}/banner.png')
    states_sheet(f'{brand}/cloud-states.png')
    big = Image.open(f'{brand}/autm-app-icon.png')
    for pt in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            name = f'icon_{pt}x{pt}' + ('@2x' if scale == 2 else '') + '.png'
            big.resize((pt * scale,) * 2, Image.LANCZOS).save(f'{iconset}/{name}', optimize=True)
    print('wrote', brand, 'and', iconset)
