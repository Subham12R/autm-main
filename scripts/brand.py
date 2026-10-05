#!/usr/bin/env python3
"""Regenerate the brand assets from the mascot's geometry and shading (mirrors AUTM/Agents:
AgentStyle, BlobView, BlobPoses).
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
    logo(f'{brand}/autm-logo.png')
    app_icon(f'{brand}/autm-app-icon.png')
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
