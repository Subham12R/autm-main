#!/usr/bin/env python3
"""Regenerate the brand assets: the app icon, logo and banner from the orb's own renders (docs/brand/orb, made by
a debug build with -AUTMBrandSnapshot), and the earlier mascot's sheets from its geometry and shading.
    uv run --with pillow --with numpy python scripts/brand.py
Writes AUTM/Assets.xcassets/AppIcon.appiconset (app icon) and docs/brand/ (logo, icon, state sheets).
Change a shape, shade or color in Swift? Change it here too, then rerun. See docs/BRAND.md.
"""
import colorsys, json, math, os
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

SS = 4                       # supersampling
RIM = 0.13                   # shell thickness around the screen, units (1 = half the frame)


class Palette:
    """AgentStyle: a graphite shell around a vivid screen. sat=0 is graphite (the default)."""
    def __init__(self, name, hue, sat):
        def hsb(h, s_, b):
            return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s_, b))
        grey = lambda w: (round(w * 255),) * 3
        self.name = name
        self.face = grey(0.95) if sat == 0 else hsb(hue, sat, 1.0)
        self.face_deep = grey(0.74) if sat == 0 else hsb(hue, min(1, sat + 0.12), 0.9)
        self.shell_lit, self.shell_deep = grey(0.27), grey(0.08)
        self.ink, self.shine = grey(0.08), (255, 255, 255)
        self.paper, self.paper_deep = hsb(hue, sat * 0.12, 0.98), hsb(hue, sat * 0.2, 0.9)   # logo / icon background


PALETTES = [Palette('graphite', 0, 0), Palette('orange', 0.07, 0.85), Palette('yellow', 0.13, 0.85),
            Palette('green', 0.33, 0.75), Palette('mint', 0.47, 0.75), Palette('blue', 0.58, 0.8),
            Palette('violet', 0.74, 0.65), Palette('pink', 0.93, 0.7)]
GRAPHITE = PALETTES[0]

def superellipse(a, b, n=3.6, samples=256, sx=1, sy=1, rot=0, cx=0, cy=0):
    pts = []
    for i in range(samples):
        t = i / samples * 2 * math.pi
        r = (abs(math.sin(t) / a) ** n + abs(math.cos(t) / b) ** n) ** (-1 / n)
        x, y = math.sin(t) * r * sx, -math.cos(t) * r * sy
        pts.append((x * math.cos(rot) - y * math.sin(rot) + cx, x * math.sin(rot) + y * math.cos(rot) + cy))
    return pts

def bez(p0, p1, p2, p3, n=24):
    out = []
    for i in range(1, n + 1):
        t = i / n; u = 1 - t
        out.append((u**3*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t**3*p3[0],
                    u**3*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t**3*p3[1]))
    return out

def smile(w, h):
    c = min(h * 0.3, w * 0.2)
    pts = [(-w/2, -h/2 + c)]
    pts += bez(pts[-1], (-w/2, -h/2), (-w/2, -h/2), (-w/2 + c, -h/2), 8)
    pts.append((w/2 - c, -h/2))
    pts += bez(pts[-1], (w/2, -h/2), (w/2, -h/2), (w/2, -h/2 + c), 8)
    pts += bez(pts[-1], (w/2, h*0.3), (w*0.28, h/2), (0, h/2))
    pts += bez(pts[-1], (-w*0.28, h/2), (-w/2, h*0.3), (-w/2, -h/2 + c))
    return pts

def pose(state, t=0.3):
    p = dict(a=0.70, b=0.44, sx=1, sy=1, rot=0, cy=0.02, eyes=[[0.095, 0.15, 1]] * 2, split=24,
             pitch=4, yaw=0, roll=0, eyeAlpha=1, mouth=(0.15, 0.065), dots=[], glow=1, scale=1)
    p['eyes'] = [list(e) for e in p['eyes']]
    if state == 'listening':
        p['eyes'] = [[0.1, 0.17, 1], [0.1, 0.17, 1]]; p['mouth'] = (0.06, 0.06); p['pitch'] += 6
    elif state == 'thinking':
        p['eyeAlpha'] = 0; p['mouth'] = None
        p['dots'] = [(-0.25, 0.02, 0.09, 0), (0, 0.02, 0.07, 0), (0.25, 0.02, 0.06, 0)]
    elif state == 'wink':
        p['eyes'][0][2] = 0.05; p['roll'] = 6; p['mouth'] = (0.12, 0.05)
    elif state == 'happy':
        p['sx'], p['sy'] = 1.04, 0.95; p['eyes'] = [[0.1, 0.09, 1], [0.1, 0.09, 1]]
        p['mouth'] = (0.2, 0.1); p['pitch'] += 3
    elif state == 'done':
        p['mouth'] = (0.18, 0.09)
    elif state == 'alert':
        p['rot'] = 5 * math.pi / 180; p['eyeAlpha'] = 0; p['mouth'] = None
        p['dots'] = [(0, -0.08, 0.07, 0.1), (0, 0.24, 0.07, 0)]
    elif state == 'sleep':
        p['cy'] += 0.05; p['eyes'] = [[0.1, 0.15, 0.04], [0.1, 0.15, 0.04]]
        p['mouth'] = (0.06, 0.03); p['mouthY'] = 0.18; p['pitch'] = -8; p['glow'] = 0.45
    return p

def mask(size):
    return Image.new('L', size, 0)


def fade(m, k):
    """Scale a mask's alpha by k."""
    return m.point(lambda v: int(v * k))


def vgrad(size, y0, y1, c0, c1):
    W, H = size
    t = np.clip((np.arange(H, dtype=np.float32) - y0) / max(y1 - y0, 1), 0, 1)[:, None]
    col = np.array(c0, np.float32) * (1 - t) + np.array(c1, np.float32) * t
    return Image.fromarray(np.broadcast_to(col[:, None, :], (H, W, 3)).astype(np.uint8))


def rgrad(size, center, radius, c0, c1):
    W, H = size
    y, x = np.ogrid[0:H, 0:W]
    t = np.clip(np.sqrt((x - center[0]) ** 2 + (y - center[1]) ** 2) / radius, 0, 1)[..., None]
    img = np.array(c0, np.float32) * (1 - t) + np.array(c1, np.float32) * t
    return Image.fromarray(img.astype(np.uint8))


def rounded(d, box, r, fill):
    x0, y0, x1, y1 = box
    d.rounded_rectangle([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], radius=r, fill=fill)


def draw_mascot(img, box, state='idle', pal=GRAPHITE, ox=0.0, oy=0.0, k=1.0, look=None):
    """Draw onto RGB `img`. box = (x, y, side) px; ox/oy shift the character in units, k scales it;
    look = (yaw, pitch) degrees overrides the gaze."""
    X, Y, side = box
    size = img.size
    p = pose(state)
    if look:
        p['yaw'], p['pitch'] = look
    unit = side / 2 * p['scale'] * k
    cx0, cy0 = X + side / 2 + ox * side / 2, Y + side / 2 + oy * side / 2
    P = lambda x, y: (cx0 + x * unit, cy0 + y * unit)
    fc = P(0, p['cy'])
    half_w, half_h = p['a'] * p['sx'], p['b'] * p['sy']
    blur = lambda m, r: m.filter(ImageFilter.GaussianBlur(r * unit))

    # shoulders: a small dome under the head, lit from the upper left
    m = mask(size); ImageDraw.Draw(m).ellipse([P(-0.52, 0.58), P(0.52, 1.82)], fill=255)
    img.paste(rgrad(size, P(-0.2, 0.66), 0.7 * unit, pal.shell_lit, pal.shell_deep), (0, 0), m)
    spill = mask(size); ImageDraw.Draw(spill).ellipse([P(-0.55, p['cy'] + 0.02), P(0.55, p['cy'] + 1.12)], fill=255)
    img.paste(pal.face, (0, 0), ImageChops.multiply(fade(blur(spill, 0.12), 0.22 * p['glow']), m))
    rim_m = mask(size); ImageDraw.Draw(rim_m).ellipse([P(-0.50, 0.60), P(0.50, 1.80)], outline=255, width=max(1, int(0.04 * unit)))
    img.paste(pal.shine, (0, 0), ImageChops.multiply(fade(blur(rim_m, 0.03), 0.16), m))

    # head: screen outline dilated by the rim (a true offset), plus the side sensor pods
    face_pts = [P(*q) for q in superellipse(p['a'], p['b'], n=3, sx=p['sx'], sy=p['sy'], rot=p['rot'], cy=p['cy'])]
    face_m = mask(size); ImageDraw.Draw(face_m).polygon(face_pts, fill=255)
    head_m = face_m.copy(); hd = ImageDraw.Draw(head_m)
    r = RIM * unit
    for q in face_pts:
        hd.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=255)
    pods_m = mask(size); pd = ImageDraw.Draw(pods_m)
    outer = half_w + RIM
    for x in (-outer - 0.05, outer - 0.04):
        rounded(pd, [*P(x, p['cy'] - 0.13), *P(x + 0.09, p['cy'] + 0.13)], 0.05 * unit, 255)
    if p['rot']:
        pods_m = pods_m.rotate(-math.degrees(p['rot']), center=fc)
    shell_m = ImageChops.lighter(head_m, pods_m)

    # soft shadow onto the shoulders, then the shell shaded top to bottom
    shadow = blur(ImageChops.offset(shell_m, 0, int(0.04 * unit)), 0.05)
    img.paste((0, 0, 0), (0, 0), fade(shadow, 0.5))
    img.paste(pal.shell_deep, (0, 0), pods_m)
    top, bottom = P(0, p['cy'] - half_h - RIM)[1], P(0, p['cy'] + half_h + RIM)[1]
    img.paste(vgrad(size, top, bottom, pal.shell_lit, pal.shell_deep), (0, 0), head_m)
    m = mask(size); ImageDraw.Draw(m).ellipse([fc[0] - 0.55 * unit, top - 0.02 * unit, fc[0] + 0.55 * unit, top + 0.14 * unit], fill=255)
    ring = ImageChops.subtract(head_m, face_m)
    img.paste(pal.shine, (0, 0), ImageChops.multiply(fade(blur(m, 0.04), 0.14), ring))

    # the screen: lit top to bottom, dimmed by glow, recessed (inner shadow along the top)
    ftop, fbottom = P(0, p['cy'] - half_h)[1], P(0, p['cy'] + half_h)[1]
    img.paste(vgrad(size, ftop, fbottom, pal.face, pal.face_deep), (0, 0), face_m)
    if p['glow'] < 0.99:
        img.paste(pal.shell_deep, (0, 0), fade(face_m, 1 - p['glow']))
    m = mask(size); ImageDraw.Draw(m).line(face_pts + face_pts[:1], fill=255, width=int(0.1 * unit), joint='curve')
    img.paste(pal.shell_deep, (0, 0), ImageChops.multiply(fade(blur(ImageChops.offset(m, 0, int(0.04 * unit)), 0.05), 0.35), face_m))

    # eyes, mouth, screen marks, on a layer clipped to the screen
    layer = Image.new('RGBA', size, (0, 0, 0, 0)); ld = ImageDraw.Draw(layer)
    rad = math.pi / 180
    yaw, pitch = p['yaw'] * rad, p['pitch'] * rad
    roll = p['roll'] * rad + p['rot']
    sphere = 0.82 * p['sx']
    def rotp(x, y):
        return (fc[0] + x * math.cos(roll) - y * math.sin(roll), fc[1] + x * math.sin(roll) + y * math.cos(roll))
    if p['eyeAlpha'] > 0.01:
        for i, (ew, eh, op) in enumerate(p['eyes']):
            lon = yaw + (-1 if i == 0 else 1) * p['split'] * rad
            x0, y0 = math.sin(lon) * math.cos(pitch) * sphere, -math.sin(pitch) * sphere
            w = ew * side * k * math.cos(lon)
            h = max(eh * side * k * math.cos(pitch) * op, w * 0.35)
            c = rotp(x0 * unit, y0 * unit)
            rounded(ld, [c[0] - w / 2, c[1] - h / 2, c[0] + w / 2, c[1] + h / 2], min(w, h) / 2, pal.ink + (255,))
            if h > w * 1.2:                       # catchlight
                d = w * 0.32
                hx, hy = c[0] - w * 0.22, c[1] - h / 2 + w * 0.18
                ld.ellipse([hx, hy, hx + d, hy + d], fill=pal.shine + (140,))
    if p['mouth']:
        mw, mh = p['mouth']
        w, h = mw * side * k * math.cos(yaw), mh * side * k
        mx = math.sin(yaw) * math.cos(pitch) * sphere * unit
        my = (p.get('mouthY', 0.29) - math.sin(pitch) * sphere) * unit
        ld.polygon([rotp(x + mx, y + my) for x, y in smile(w, h)], fill=pal.ink + (255,))
    for (dx, dy, dr, dh) in p['dots']:
        rr, hh = dr * unit, dh * unit
        c = rotp(dx * unit, dy * unit)
        rounded(ld, [c[0] - rr, c[1] - rr - hh, c[0] + rr, c[1] + rr + hh], rr, pal.ink + (255,))
    img.paste(layer.convert('RGB'), (0, 0), ImageChops.multiply(layer.split()[3], face_m))

    # glass glare, upper left
    m = mask(size)
    gx, gy = fc[0] - (0.3 + math.sin(yaw) * 0.12) * unit, ftop + 0.12 * unit
    ImageDraw.Draw(m).ellipse([gx - 0.22 * unit, gy - 0.05 * unit, gx + 0.22 * unit, gy + 0.05 * unit], fill=255)
    m = m.rotate(12, center=(gx, gy))
    img.paste(pal.shine, (0, 0), ImageChops.multiply(fade(blur(m, 0.03), 0.22 * p['glow']), face_m))


def fade_bottom(img, bg, start=0.82):
    """The shoulders dissolve into the background toward the bottom edge (BlobView's fade)."""
    W, H = img.size
    t = np.clip((np.arange(H, dtype=np.float32) / H - start) / (1 - start), 0, 1)
    a = Image.fromarray(np.broadcast_to((t ** 0.8 * 255)[:, None], (H, W)).astype(np.uint8))
    img.paste(bg, (0, 0), a)


FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'brand-fonts')


def font(weight, px):
    from PIL import ImageFont
    return ImageFont.truetype(os.path.join(FONTS, f'Inter-{weight}.woff'), int(px))


def finish(img, size):
    return img.resize((size, size) if isinstance(size, int) else size, Image.LANCZOS)


def states_sheet(path, pal=GRAPHITE, bg=(0, 0, 0)):
    states = ['idle', 'listening', 'thinking', 'wink', 'happy', 'done', 'alert', 'sleep']
    cell, f = 220, 160
    W, H = cell * 4, cell * 2
    out = Image.new('RGB', (W, H), bg)
    d = ImageDraw.Draw(out)
    for i, s in enumerate(states):
        tile = Image.new('RGB', (f * SS, f * SS), bg)
        draw_mascot(tile, (0, 0, f * SS), s, pal)
        fade_bottom(tile, bg)
        x, y = (i % 4) * cell + 30, (i // 4) * cell + 15
        out.paste(finish(tile, f), (x, y))
        d.text((x + f / 2 - 3 * len(s), y + f + 12), s, fill=(170, 170, 170))
    out.save(path, optimize=True)


def colors_sheet(path, bg=(0, 0, 0)):
    """Every face color, as the Settings picker shows them."""
    cell, f = 150, 120
    out = Image.new('RGB', (cell * len(PALETTES), cell + 24), bg)
    d = ImageDraw.Draw(out)
    for i, pal in enumerate(PALETTES):
        tile = Image.new('RGB', (f * SS, f * SS), bg)
        draw_mascot(tile, (0, 0, f * SS), 'idle', pal)
        fade_bottom(tile, bg)
        x = i * cell + (cell - f) // 2
        out.paste(finish(tile, f), (x, 10))
        d.text((x + f / 2 - 3 * len(pal.name), f + 16), pal.name, fill=(170, 170, 170))
    out.save(path, optimize=True)


def render_rgba(size, height=None, **kw):
    """The character alone, with alpha: drawn on black and on white, alpha from the difference
    (every layer is a plain alpha blend, so this is exact, soft shadows included)."""
    dims = (size, height or size)                         # taller than wide: shoulders carry on below the frame
    on_black, on_white = Image.new('RGB', dims, (0, 0, 0)), Image.new('RGB', dims, (255, 255, 255))
    for img in (on_black, on_white):
        draw_mascot(img, (0, 0, size), **kw)
    b = np.asarray(on_black, np.float32)
    w = np.asarray(on_white, np.float32)
    alpha = np.clip(255 - (w - b).mean(axis=2), 0, 255)
    rgb = np.clip(b * 255 / np.maximum(alpha, 1)[..., None], 0, 255)
    return Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8), 'RGBA')


def logo(path, pal=GRAPHITE, size=1024, tilt=10):
    """Square mark: the character centered, peeking up from the bottom edge with its head tilted."""
    S = size * SS
    img = vgrad((S, S), 0, S, pal.paper, pal.paper_deep).convert('RGBA')
    oy, k = 0.32, 0.92
    char = render_rgba(S, height=2 * S, state='idle', pal=pal, oy=oy, k=k, look=(0, 7))
    head = (S / 2, S / 2 + (oy + 0.02 * k) * S / 2)          # tilt around the head's center, so it stays centered
    char = char.rotate(-tilt, resample=Image.BICUBIC, center=head).crop((0, 0, S, S))
    img.alpha_composite(char)
    finish(img.convert('RGB'), size).save(path, optimize=True)


def peeker(size, pal, tilt, look, oy=0.38, tall=1.0):
    """One character peeking up from the bottom edge of a `size` wide, `tall` × size high frame,
    head tilted, with alpha."""
    char = render_rgba(size, height=2 * size, state='idle', pal=pal, oy=oy, k=1.0, look=look)
    head = (size / 2, size / 2 + (oy + 0.02) * size / 2)
    return char.rotate(-tilt, resample=Image.BICUBIC, center=head).crop((0, 0, size, int(size * tall)))


def banner(path, W=1600, H=560):
    """README banner: the notch at the top with the graphite mascot living in it, the name and
    tagline in the middle, and every face color peeking up from the bottom, looking at the notch."""
    s = 3
    w, h = W * s, H * s
    bg_top, bg_bottom = (6, 6, 8), (22, 22, 26)
    img = vgrad((w, h), 0, h, bg_top, bg_bottom).convert('RGBA')
    # soft glows: one behind the title, one rising behind the row of characters
    glow = mask((w, h)); gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.3, h * 0.2, w * 0.7, h * 0.55], fill=150)
    gd.ellipse([w * 0.08, h * 0.62, w * 0.92, h * 1.6], fill=255)
    img.paste((255, 255, 255, 255), (0, 0), fade(glow.filter(ImageFilter.GaussianBlur(h * 0.14)), 0.07))

    # the notch: flush with the top edge, round bottom corners, concave fillets where it meets the edge
    nw, nh, r, f = 560 * s, 76 * s, 30 * s, 14 * s
    x0, x1 = (w - nw) / 2, (w + nw) / 2
    notch = mask((w, h)); nd = ImageDraw.Draw(notch)
    nd.rounded_rectangle([x0, -r, x1, nh], radius=r, fill=255)
    nd.rectangle([x0 - f, 0, x1 + f, f], fill=255)
    nd.ellipse([x0 - 2 * f, 0, x0, 2 * f], fill=0)
    nd.ellipse([x1, 0, x1 + 2 * f, 2 * f], fill=0)
    img.paste((0, 0, 0, 255), (0, 0), notch)
    # left wing: a little level meter, as while listening
    for i, bh in enumerate((0.35, 0.7, 1.0, 0.55, 0.8)):
        bx, bhh = x0 + 46 * s + i * 13 * s, bh * 30 * s
        ImageDraw.Draw(img).rounded_rectangle([bx, nh / 2 - bhh / 2, bx + 6 * s, nh / 2 + bhh / 2], radius=3 * s,
                                             fill=(235, 235, 240, 255))
    # right wing: the mascot itself, at home in the notch
    m = int(64 * s)
    tile = Image.new('RGB', (m * SS, m * SS), (0, 0, 0))
    draw_mascot(tile, (0, 0, m * SS), 'idle', GRAPHITE, look=(-14, 4))
    fade_bottom(tile, (0, 0, 0))
    img.paste(finish(tile, m), (int(x1 - 30 * s - m), int(nh / 2 - m / 2)))

    # the name and the tagline, centered
    d = ImageDraw.Draw(img)
    title, tagline = 'Autm', 'Automate your workflow from your notch!'
    tf, sf = font('ExtraBold', 104 * s), font('Medium', 30 * s)
    ty = 128 * s
    d.text((w / 2, ty), title, font=tf, fill=(250, 250, 250, 255), anchor='mt')
    d.text((w / 2, ty + 128 * s), tagline, font=sf, fill=(161, 161, 170, 255), anchor='mt')

    # every face color peeking up with its shoulders showing, each looking toward the title
    n, size = len(PALETTES), int(206 * s)
    tilts = (-9, 6, -4, 8, -7, 4, -8, 7)
    order = [1, 2, 3, 0, 4, 5, 6, 7]                    # graphite near the middle
    for slot, pi in enumerate(order):
        cx = w * (slot + 0.5) / n
        yaw = max(-20, min(20, (w / 2 - cx) / (w / 2) * 22))
        char = peeker(size * 2, PALETTES[pi], tilts[slot], (yaw, 12), oy=0.04, tall=1.3)   # 2x, then down
        char = char.resize((size, int(size * 1.3)), Image.LANCZOS)
        img.alpha_composite(char, (int(cx - size / 2), h - int(size * 1.17)))

    out = img.convert('RGB')
    fade_bottom(out, bg_bottom, start=0.9)               # shoulders dissolve, no hard cut at the edge
    out.resize((W, H), Image.LANCZOS).save(path, optimize=True)


def app_icon(path, pal=GRAPHITE, size=1024):
    """macOS app icon: squircle tile on the 824/1024 grid, mascot rising from its bottom edge."""
    S = size * SS
    m = 0.1 * S
    tile_pts = [(S / 2 + x * (S - 2 * m), S / 2 + y * (S - 2 * m)) for x, y in superellipse(0.5, 0.5, n=5, samples=512)]
    tile_m = mask((S, S)); ImageDraw.Draw(tile_m).polygon(tile_pts, fill=255)
    art = vgrad((S, S), m, S - m, pal.paper, pal.paper_deep)
    draw_mascot(art, (0, 0, S), 'idle', pal, oy=0.1, k=0.9)
    # the tile's own drop shadow, so it sits on the Dock like the system icons
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    shadow = fade(ImageChops.offset(tile_m, 0, int(0.012 * S)).filter(ImageFilter.GaussianBlur(0.012 * S)), 0.35)
    out.paste((0, 0, 0, 255), (0, 0), shadow)
    out.putalpha(shadow)
    out.paste(art, (0, 0), tile_m)
    out.putalpha(ImageChops.lighter(shadow, tile_m))
    finish(out, size).save(path, optimize=True)


# ── The orb (since 2026-10-06) ─────────────────────────────────────────────────────────────────
# The orb is a Metal shader (AUTM/Agents/Orb.metal), so it isn't redrawn here: a debug build renders it to
# transparent PNGs (`autm-main -AUTMBrandSnapshot docs/brand/orb`) and these functions compose the brand art.

ORB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'brand', 'orb')
ORB_ORDER = ['ember', 'solar', 'aurora', 'nebula', 'ice', 'violet', 'rose', 'mono']   # warm to cool, Nebula near the middle
NIGHT, NIGHT_DEEP, NIGHT_GLOW = (14, 17, 42), (3, 4, 10), (44, 52, 128)


def orb(name, px):
    return Image.open(f'{ORB}/orb-{name}.png').convert('RGBA').resize((px, px), Image.LANCZOS)


def night(size, center, radius):
    """The orb's sky: deep navy glowing behind it, almost black at the edges."""
    out = vgrad(size, 0, size[1], NIGHT, NIGHT_DEEP).convert('RGBA')
    glow = rgrad(size, center, radius, NIGHT_GLOW + (150,), NIGHT_GLOW + (0,))
    out.alpha_composite(glow)
    return out


def notch_bar(img, cx, top, w, h, r):
    """The MacBook notch: square into the top edge, rounded below."""
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((cx - w / 2, top - r, cx + w / 2, top + h), radius=r, fill=(0, 0, 0, 255))


def orb_tile(S):
    """Square art for the icon and the logo: the hero orb under a notch, on the night sky."""
    art = night((S, S), (S / 2, S * 0.56), S * 0.5)
    notch_bar(art, S / 2, 0.1 * S, 0.34 * S, 0.075 * S, 0.035 * S)
    o = orb('hero', int(0.72 * S))
    art.alpha_composite(o, (int(S / 2 - o.width / 2), int(S * 0.57 - o.height / 2)))
    return art


def orb_app_icon(path, size=1024):
    """macOS app icon: a squircle tile on the 824/1024 grid with its own soft shadow."""
    S = size * 2
    m = 0.1 * S
    tile_pts = [(S / 2 + x * (S - 2 * m), S / 2 + y * (S - 2 * m)) for x, y in superellipse(0.5, 0.5, n=5, samples=512)]
    tile_m = mask((S, S)); ImageDraw.Draw(tile_m).polygon(tile_pts, fill=255)
    art = orb_tile(S)
    rim = mask((S, S)); ImageDraw.Draw(rim).line(tile_pts + tile_pts[:1], fill=60, width=int(0.004 * S))
    art.paste((255, 255, 255, 255), (0, 0), ImageChops.multiply(rim, tile_m))      # a hairline of light on the glass
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    shadow = fade(ImageChops.offset(tile_m, 0, int(0.012 * S)).filter(ImageFilter.GaussianBlur(0.012 * S)), 0.4)
    out.paste((0, 0, 0, 255), (0, 0), shadow)
    out.putalpha(shadow)
    out.paste(art, (0, 0), tile_m)
    out.putalpha(ImageChops.lighter(shadow, tile_m))
    out.resize((size, size), Image.LANCZOS).save(path, optimize=True)


def orb_logo(path, size=1024):
    """The logo: the same art on a rounded square, no shadow (README, About)."""
    S = size * 2
    art = orb_tile(S)
    m = mask((S, S)); ImageDraw.Draw(m).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(0.22 * S), fill=255)
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0)); out.paste(art, (0, 0), m)
    out.resize((size, size), Image.LANCZOS).save(path, optimize=True)


def orb_banner(path, W=1600, H=560):
    """README banner: the notch with the orb in its wing, the name and the tagline, and every palette rising
    from the bottom edge."""
    s = 2
    w, h = W * s, H * s
    img = night((w, h), (w / 2, h * 0.55), w * 0.42)
    # the notch: an equalizer on the left, the orb on the right
    nw, nh = 560 * s, 76 * s
    notch_bar(img, w / 2, 0, nw, nh, 30 * s)
    d = ImageDraw.Draw(img)
    for i, bh in enumerate((14, 26, 36, 22, 30)):
        x = w / 2 - nw / 2 + 52 * s + i * 13 * s
        d.rounded_rectangle((x, nh / 2 - bh * s / 2, x + 6 * s, nh / 2 + bh * s / 2), radius=3 * s, fill=(255, 255, 255, 235))
    small = orb('nebula', 64 * s)
    img.alpha_composite(small, (int(w / 2 + nw / 2 - 52 * s - small.width / 2), int(nh / 2 - small.height / 2)))
    # the name and the tagline
    title, tagline = 'Autm', 'Automate your workflow from your notch!'
    ty = 132 * s
    d.text((w / 2, ty), title, font=font('ExtraBold', 104 * s), fill=(250, 250, 250, 255), anchor='mt')
    d.text((w / 2, ty + 128 * s), tagline, font=font('Medium', 30 * s), fill=(165, 170, 195, 255), anchor='mt')
    # every palette, rising from the bottom edge
    n, px = len(ORB_ORDER), int(230 * s)
    for i, name in enumerate(ORB_ORDER):
        cx = w * (i + 0.5) / n
        o = orb(name, px)
        img.alpha_composite(o, (int(cx - px / 2), int(h - px * 0.47)))
    out = img.convert('RGB')
    fade_bottom(out, NIGHT_DEEP, start=0.93)
    out.resize((W, H), Image.LANCZOS).save(path, optimize=True)


if __name__ == '__main__':
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    brand = f'{root}/docs/brand'
    catalog = f'{root}/AUTM/Assets.xcassets'
    iconset = f'{catalog}/AppIcon.appiconset'
    os.makedirs(brand, exist_ok=True)
    os.makedirs(iconset, exist_ok=True)

    for old in ('autm-logo-graphite.png', 'mascot-states-graphite.png'):
        if os.path.exists(f'{brand}/{old}'):
            os.remove(f'{brand}/{old}')
    if os.path.exists(f'{ORB}/orb-hero.png'):                   # the orb is the brand
        orb_logo(f'{brand}/autm-logo.png')
        orb_app_icon(f'{brand}/autm-app-icon.png')
        orb_banner(f'{brand}/banner.png')
    else:                                                         # no orb renders: the earlier mascot
        logo(f'{brand}/autm-logo.png')
        app_icon(f'{brand}/autm-app-icon.png')
        banner(f'{brand}/banner.png')
    states_sheet(f'{brand}/mascot-states.png')
    colors_sheet(f'{brand}/mascot-colors.png')

    big = Image.open(f'{brand}/autm-app-icon.png')
    images = []
    for pt in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            name = f'icon_{pt}x{pt}' + ('@2x' if scale == 2 else '') + '.png'
            big.resize((pt * scale,) * 2, Image.LANCZOS).save(f'{iconset}/{name}', optimize=True)
            images.append({'filename': name, 'idiom': 'mac', 'scale': f'{scale}x', 'size': f'{pt}x{pt}'})
    info = {'author': 'xcode', 'version': 1}
    with open(f'{iconset}/Contents.json', 'w') as f:
        json.dump({'images': images, 'info': info}, f, indent=2)
    with open(f'{catalog}/Contents.json', 'w') as f:
        json.dump({'info': info}, f, indent=2)
    print(f'wrote {brand} and {iconset}')
