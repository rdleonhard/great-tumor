import json, math, random, sys, subprocess, os
from multiprocessing import Pool
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, S, FPS = 1920, 1080, 2, 30
TL = json.load(open(os.path.join(os.path.dirname(__file__), 'timeline.json')))
DUR = TL['duration']
SC = {s['name']: s for s in TL['scenes']}
AV = '/System/Library/Fonts/Avenir Next.ttc'
BOLD, DEMI, MED, REG, HEAVY = 0, 2, 5, 7, 8
_fonts = {}

INK = (238, 244, 250)
MUTED = (150, 168, 186)
GOLD = (242, 184, 75)
PINK = (236, 200, 190)
GREEN = (96, 205, 140)
RED = (226, 62, 50)
ORANGE = (244, 114, 48)


def font(idx, size, path=AV):
    k = (path, idx, size)
    if k not in _fonts:
        _fonts[k] = ImageFont.truetype(path, size, index=idx)
    return _fonts[k]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def ramp(t, t0, d):
    return ease((t - t0) / d) if d > 0 else (1.0 if t >= t0 else 0.0)


def lerp(a, b, f):
    return a + (b - a) * f


def mix(c1, c2, f):
    return tuple(int(lerp(a, b, f)) for a, b in zip(c1, c2))


# ---------- backgrounds ----------
def make_bg(floor):
    y = np.linspace(0, 1, H)[:, None]
    x = np.linspace(-1, 1, W)[None, :]
    top = np.array([12, 50, 74], float)
    mid = np.array([7, 26, 46], float)
    bot = np.array([4, 10, 20], float)
    f1 = np.clip(y / 0.55, 0, 1)[..., None]
    f2 = np.clip((y - 0.55) / 0.45, 0, 1)[..., None]
    img = (top * (1 - f1) + mid * f1) * (1 - f2) + bot * f2
    glow = np.exp(-((x * 1.1) ** 2 + (y * 2.2) ** 2))[..., None]
    img = img + glow * np.array([14, 30, 34], float)
    img += np.random.RandomState(1).uniform(-0.6, 0.6, img.shape)
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).resize((W * S, H * S), Image.BICUBIC)
    if floor:
        d = ImageDraw.Draw(im, 'RGBA')
        pts = [(0, H * S)]
        for xx in range(0, W + 20, 20):
            pts.append((xx * S, floor_y(xx) * S))
        pts.append((W * S, H * S))
        d.polygon(pts, fill=(13, 23, 35, 255))
        d.line(pts[1:-1], fill=(34, 54, 74, 255), width=3 * S)
    return im


def floor_y(x):
    return 935 + 18 * math.sin(x / 210.0) + 10 * math.sin(x / 77.0 + 1.0)


BG = {}


def bg(floor):
    if floor not in BG:
        im = make_bg(floor)
        BG[floor] = (im, im.reduce(S))
    return BG[floor]


# ---------- canvas ----------
class Canvas:
    def __init__(self, im):
        self.d = ImageDraw.Draw(im, 'RGBA')
        self.texts = []

    def circle(self, x, y, r, fill=None, outline=None, width=0):
        if r <= 0:
            return
        self.d.ellipse([S * (x - r), S * (y - r), S * (x + r), S * (y + r)], fill=fill, outline=outline,
                       width=max(1, int(width * S)) if outline else 0)

    def ellipse(self, x0, y0, x1, y1, fill=None, outline=None, width=0):
        self.d.ellipse([S * x0, S * y0, S * x1, S * y1], fill=fill, outline=outline,
                       width=max(1, int(width * S)) if outline else 0)

    def chord(self, x0, y0, x1, y1, a0, a1, fill=None, outline=None, width=0):
        self.d.chord([S * x0, S * y0, S * x1, S * y1], a0, a1, fill=fill, outline=outline,
                     width=max(1, int(width * S)) if outline else 0)

    def arc(self, x0, y0, x1, y1, a0, a1, fill, width):
        self.d.arc([S * x0, S * y0, S * x1, S * y1], a0, a1, fill=fill, width=max(1, int(width * S)))

    def poly(self, pts, fill):
        self.d.polygon([(S * x, S * y) for x, y in pts], fill=fill)

    def line(self, pts, fill, width):
        self.d.line([(S * x, S * y) for x, y in pts], fill=fill, width=max(1, int(width * S)), joint='curve')

    def rrect(self, x0, y0, x1, y1, r, fill=None, outline=None, width=0):
        self.d.rounded_rectangle([S * x0, S * y0, S * x1, S * y1], radius=S * r, fill=fill, outline=outline,
                                 width=max(1, int(width * S)) if outline else 0)

    def text(self, x, y, s, idx=MED, size=34, col=INK, a=1.0, anchor='mm', path=AV):
        if a > 0.01:
            self.texts.append((x, y, s, idx, size, col, a, anchor, path))


def A(col, a):
    return (col[0], col[1], col[2], int(255 * clamp(a)))


# ---------- drawing pieces ----------
def cell(c, x, y, r, a=1.0, tint=PINK):
    if a <= 0.01:
        return
    c.circle(x, y, r, fill=A(tint, 0.46 * a), outline=A(mix(tint, (255, 255, 255), 0.55), 0.82 * a), width=2)
    c.circle(x - r * 0.15, y + r * 0.1, r * 0.32, fill=A(mix(tint, (90, 50, 70), 0.6), 0.66 * a))


def bact(c, x, y, ang, a=1.0, col=GOLD, L=15, wd=7):
    if a <= 0.01:
        return
    dx, dy = math.cos(ang) * L / 2, math.sin(ang) * L / 2
    c.line([(x - dx, y - dy), (x + dx, y + dy)], fill=A(col, a), width=wd)
    c.circle(x - dx, y - dy, wd / 2, fill=A(col, a))
    c.circle(x + dx, y + dy, wd / 2, fill=A(col, a))


def blade(c, x0, y0, L, wmax, sway, col, a=1.0, up=True, n=12):
    if L <= 2 or a <= 0.01:
        return
    left, right = [], []
    for i in range(n + 1):
        s = i / n
        cx = x0 + sway * s * s
        cy = y0 - L * s if up else y0 + L * s
        hw = wmax * math.sin(math.pi * (0.10 + 0.90 * s)) ** 0.8
        left.append((cx - hw, cy))
        right.append((cx + hw, cy))
    c.poly(left + right[::-1], fill=A(col, a))


_rc = random.Random(7)
CANOPY = [(x + _rc.uniform(-12, 12), _rc.uniform(110, 230), _rc.uniform(13, 22), _rc.random(), _rc.uniform(0, 6.28))
          for x in range(-20, W + 40, 34)]


def canopy(c, t, g=1.0, x0=-50, x1=W + 50, ytop=-12, scale=1.0, a=1.0):
    for (x, L, wd, shade, ph) in CANOPY:
        if x < x0 or x > x1:
            continue
        col = mix((150, 30, 34), (222, 64, 50), shade)
        blade(c, x, ytop, L * g * scale, wd * scale, 26 * scale * math.sin(t * 0.7 + ph), col, 0.92 * a, up=False)


def redlight(c, x0, x1, ytop, ybot, inten, spread=60):
    if inten <= 0.01:
        return
    n = 30
    for k in range(n):
        f = (k + 1) / n
        yb = lerp(ytop, ybot, f)
        sp = spread * f
        c.poly([(x0, ytop), (x1, ytop), (x1 + sp, yb), (x0 - sp, yb)], fill=A((255, 58, 46), 0.3 / n * inten))


def jelly(c, x, y, sz, t, mot=1.0, a=1.0, dots=0, flash=0.0, ph0=0.0, col=(150, 215, 245)):
    if a <= 0.01:
        return
    ph = mot * (0.5 + 0.5 * math.sin(2 * math.pi * 0.75 * t + ph0))
    w = sz * (1.0 - 0.16 * ph)
    h = sz * (0.66 + 0.10 * ph)
    amp = sz * 0.07 * (0.25 + 0.75 * mot)
    for k in range(5):
        fx = x + (k - 2) * w * 0.36
        pts = []
        for j in range(10):
            s = j / 9
            pts.append((fx + math.sin(t * 2.0 + k * 1.3 + s * 5 + ph0) * amp * s, y + s * sz * (1.05 - 0.2 * ph)))
        c.line(pts, fill=A(col, 0.5 * a), width=max(2, sz * 0.035))
    c.chord(x - w, y - h, x + w, y + h, 180, 360, fill=A(col, 0.42 * a), outline=A((225, 245, 255), 0.85 * a), width=2)
    c.ellipse(x - w, y - h * 0.16, x + w, y + h * 0.16, fill=A(mix(col, (20, 60, 90), 0.35), 0.55 * a))
    for i in range(dots):
        ang = math.pi * (1.15 + 0.7 * (i + 0.5) / dots)
        rr = (0.42 + 0.22 * ((i * 37) % 5) / 4)
        dx, dy = math.cos(ang) * w * rr, math.sin(ang) * h * rr
        if flash > 0.01:
            c.circle(x + dx, y + dy, sz * 0.05 + sz * 0.09 * flash, fill=A(GOLD, 0.35 * flash * a))
        bact(c, x + dx, y + dy, ang + 1.2, a, L=sz * 0.085, wd=max(3, sz * 0.045))


def dashed_ellipse(c, cx, cy, rx, ry, col, a, width=2):
    for k in range(0, 360, 10):
        c.arc(cx - rx, cy - ry, cx + rx, cy + ry, k, k + 6, fill=A(col, a), width=width)


_rp = random.Random(3)
PART = [(_rp.uniform(0, W), _rp.uniform(0, H), _rp.uniform(4, 16), _rp.uniform(3, 9), _rp.uniform(1.2, 2.8),
         _rp.uniform(0.12, 0.35)) for _ in range(80)]


def particles(c, t):
    for (x, y, vx, vy, r, a) in PART:
        c.circle((x + vx * t) % W, (y + vy * t) % H, r, fill=A((190, 220, 235), a))


# ---------- the mass of cells ----------
BCX, BCY, BA, BB = 960, 500, 610, 172
_rb = random.Random(11)
BLOB = []
_sp = 58
for row in range(-4, 5):
    for colm in range(-12, 13):
        bx = colm * _sp + (_sp / 2 if row % 2 else 0)
        by = row * _sp * 0.86
        if (bx / BA) ** 2 + (by / BB) ** 2 <= 1.0:
            BLOB.append(dict(x=bx + _rb.uniform(-7, 7), y=by + _rb.uniform(-7, 7), r=_rb.uniform(25, 33),
                             ph=_rb.uniform(0, 6.28), d=math.hypot(bx / BA, by / BB) + _rb.uniform(0, 0.12)))
_mx = max(b['d'] for b in BLOB)
for b in BLOB:
    b['d'] /= _mx
    b['frag'] = 1 if (b['x'] < -300 and b['y'] > 20) else (2 if (b['x'] > 300 and b['y'] < -20) else 0)
F1 = [b for b in BLOB if b['frag'] == 1]
F2 = [b for b in BLOB if b['frag'] == 2]
F1C = (sum(b['x'] for b in F1) / len(F1), sum(b['y'] for b in F1) / len(F1))
F2C = (sum(b['x'] for b in F2) / len(F2), sum(b['y'] for b in F2) / len(F2))


def blob(c, t, grow=1.0, a=1.0, skip_frag=False, cx=BCX, cy=BCY, scale=1.0):
    for b in BLOB:
        if skip_frag and b['frag']:
            continue
        vis = clamp((grow * 1.15 - b['d']) / 0.15)
        if vis <= 0:
            continue
        cell(c, cx + scale * (b['x'] + 3 * math.sin(t * 0.8 + b['ph'])),
             cy + scale * (b['y'] + 3 * math.cos(t * 0.7 + b['ph'])), scale * b['r'] * (0.6 + 0.4 * vis), a * vis)


# ---------- common chrome ----------
def heading(c, title, sub, a, back=0):
    if back:
        c.rrect(78, 52, 78 + back, 184 if sub else 140, 22, fill=A((4, 10, 20), 0.82 * a))
    c.text(110, 96, title, DEMI, 54, INK, a, 'lm')
    if sub:
        c.text(112, 152, sub, REG, 30, MUTED, a, 'lm')


def chip(c, a=1.0, back=False):
    if back:
        c.rrect(1484, 72, 1812, 120, 24, fill=A((4, 10, 20), 0.88 * a))
    c.rrect(1484, 72, 1812, 120, 24, fill=A((244, 114, 48), 0.14 * a), outline=A(ORANGE, 0.9 * a), width=2)
    c.text(1648, 97, 'CONJECTURE  ·  UNTESTED', DEMI, 22, ORANGE, a, 'mm')


HEAD = []


# ---------- scenes ----------
def sc_title(c, t, s, cs, es):
    blob(c, t, 1.0, 0.09)
    c.text(960, 430, 'The Great Tumor', HEAVY, 132, INK, ramp(t, cs[0] - 0.5, 0.9))
    c.text(960, 560, 'A conjecture about how bodies began', MED, 48, (200, 214, 228), ramp(t, cs[1] - 0.2, 0.7))
    a = ramp(t, cs[2] - 0.1, 0.6)
    c.rrect(826, 636, 1094, 696, 30, fill=A((244, 114, 48), 0.16 * a), outline=A(ORANGE, a), width=2)
    c.text(960, 667, 'UNTESTED', DEMI, 30, ORANGE, a)
    c.text(960, 980, 'Robert Donald Leonhard, J.D., LL.M.', REG, 30, MUTED, ramp(t, cs[1], 0.8))


HEX19 = [(0, 0)] + [(math.cos(k * math.pi / 3), math.sin(k * math.pi / 3)) for k in range(6)] + \
        [(2 * math.cos(k * math.pi / 3), 2 * math.sin(k * math.pi / 3)) for k in range(6)] + \
        [(math.sqrt(3) * math.cos(k * math.pi / 3 + math.pi / 6), math.sqrt(3) * math.sin(k * math.pi / 3 + math.pi / 6))
         for k in range(6)]


def sc_premise(c, t, s, cs, es):
    heading(c, 'The premise', 'the Ghostwriter conjecture', ramp(t, cs[0], 0.6))
    a1 = ramp(t, cs[1] - 0.2, 0.7)
    r = 66 * (1 + 0.04 * math.sin(t * 2))
    cell(c, 470, 500, r, a1)
    c.text(470, 640, 'one cell', DEMI, 38, INK, a1)
    c.text(470, 688, 'evolves on its own', REG, 32, GREEN, a1)
    a2 = ramp(t, cs[2] - 0.2, 0.8)
    cx, cy = 1210, 480
    for i, (hx, hy) in enumerate(HEX19):
        cell(c, cx + hx * 60 + 2 * math.sin(t + i), cy + hy * 60 + 2 * math.cos(t * 0.9 + i), 29, a2 * ramp(t, cs[2] - 0.2 + i * 0.04, 0.5))
    c.text(cx, 690, 'a body of many cells', DEMI, 38, INK, a2)
    c.text(cx, 738, 'no major new adaptation by itself', REG, 32, (236, 150, 140), a2)
    rb = random.Random(5)
    for i in range(14):
        ang = rb.uniform(0, 6.28)
        rad = rb.uniform(20, 120)
        tx, ty = cx + math.cos(ang) * rad, cy + math.sin(ang) * rad
        f = ramp(t, cs[3] + i * 0.10, 1.6)
        sx, sy = W + 60 + i * 30, 200 + i * 45
        x, y = lerp(sx, tx, f), lerp(sy, ty, f) + 30 * math.sin(f * math.pi) * (1 if i % 2 else -1)
        bact(c, x + 3 * math.sin(t * 3 + i), y + 3 * math.cos(t * 2.5 + i), ang + t * 0.6 * (1 - f) + i, clamp(f * 4))
    a3 = ramp(t, cs[3] + 0.8, 0.8)
    c.text(cx, 812, 'new material: inherited bacteria, mother to offspring', MED, 32, GOLD, a3)


def sc_tumor(c, t, s, cs, es):
    heading(c, '1 · A body with no plan', None, ramp(t, cs[1] - 0.1, 0.6))
    g = 0.10 + 0.90 * ramp(t, cs[2] - 0.3, es[4] - cs[2] - 0.6)
    blob(c, t, g, ramp(t, s['t0'], 1.0))
    a = ramp(t, cs[3] - 0.1, 0.7)
    c.text(960, 742, 'the Great Tumor', DEMI, 58, PINK, a)
    c.text(960, 800, 'undifferentiated  ·  not photosynthetic', REG, 32, MUTED, ramp(t, cs[4], 0.7))


FRONDS = [(250, 190, 20, 0.3), (300, 250, 24, 1.1), (356, 215, 22, 2.0), (410, 270, 25, 2.9), (470, 200, 21, 3.7),
          (528, 240, 23, 4.4), (585, 180, 19, 5.2)]


def fronds(c, t, g, a=1.0):
    for (x, L, wd, ph) in FRONDS:
        blade(c, x, floor_y(x) + 6, L * g, wd, 22 * math.sin(t * 0.6 + ph), (222, 178, 156), 0.9 * a)


def sc_breakoffs(c, t, s, cs, es):
    heading(c, '2 · Two break-offs', None, ramp(t, cs[0], 0.6))
    die = ramp(t, cs[4], es[4] - cs[4])
    blob(c, t, 1.0, 1.0 - 0.93 * die, skip_frag=True)
    if die > 0:
        dashed_ellipse(c, BCX, BCY, BA + 14, BB + 22, MUTED, 0.7 * ramp(t, cs[5] - 0.2, 0.7))
        c.text(BCX, BCY, 'no fossil identified', MED, 38, MUTED, ramp(t, cs[5], 0.7))
    # bacteria arrive, fragments detach
    arrive = ramp(t, cs[1], 2.0)
    det = ramp(t, cs[1] + 1.9, es[1] - cs[1] - 1.5)
    # fragment 1: down to the sea floor
    m1 = ramp(t, cs[2] - 0.1, 2.3)
    t1x, t1y = 415 - (BCX + F1C[0]), 800 - (BCY + F1C[1])
    o1x, o1y = lerp(-40 * det, t1x, m1), lerp(46 * det, t1y, m1)
    grow1 = ramp(t, cs[2] + 1.9, 1.8)
    for i, b in enumerate(F1):
        k = lerp(1.0, 0.72, det)
        x = BCX + F1C[0] + (b['x'] - F1C[0]) * k + o1x + 3 * math.sin(t * 0.8 + b['ph'])
        y = BCY + F1C[1] + (b['y'] - F1C[1]) * k + o1y + 3 * math.cos(t * 0.7 + b['ph'])
        cell(c, x, y, b['r'] * lerp(1, 0.85, det), 1.0 - grow1)
        if i % 2 == 0 and grow1 < 1:
            f = clamp(arrive * 1.2 - (i % 5) * 0.05)
            bx, by = lerp(-80 - i * 20, x + 14, ease(f)), lerp(H - 120 - i * 12, y - 10, ease(f))
            bact(c, bx, by, t * 1.5 * (1 - f) + i, clamp(f * 5) * (1 - grow1))
    fronds(c, t, grow1)
    c.text(415, 598, 'sea floor', DEMI, 34, INK, ramp(t, cs[2] + 1.8, 0.7))
    c.text(415, 640, 'absorbs its food', REG, 30, (222, 178, 156), ramp(t, cs[2] + 2.0, 0.7))
    # fragment 2: up to shallow water
    m2 = ramp(t, cs[3] - 0.1, 2.0)
    t2x, t2y = 1570 - (BCX + F2C[0]), 215 - (BCY + F2C[1])
    o2x, o2y = lerp(40 * det, t2x, m2), lerp(-46 * det, t2y, m2)
    gin = ramp(t, cs[3] + 1.5, 1.4)
    green = ramp(t, cs[3] + 2.9, 1.5)
    c.poly([(1360, 0), (1780, 0), (1860, 400), (1280, 400)], fill=A((170, 230, 220), 0.05 * m2))
    for i, b in enumerate(F2):
        k = lerp(1.0, 0.72, det)
        x = BCX + F2C[0] + (b['x'] - F2C[0]) * k + o2x + 3 * math.sin(t * 0.8 + b['ph'])
        y = BCY + F2C[1] + (b['y'] - F2C[1]) * k + o2y + 3 * math.cos(t * 0.7 + b['ph'])
        cell(c, x, y, b['r'] * lerp(1, 0.85, det), 1.0, mix(PINK, (120, 214, 150), green))
        if i % 2 == 0:
            f = clamp(arrive * 1.2 - (i % 5) * 0.05)
            bx, by = lerp(W + 80 + i * 20, x - 14, ease(f)), lerp(60 + i * 12, y + 10, ease(f))
            bact(c, bx, by, t * 1.5 * (1 - f) + i, clamp(f * 5))
    if 0 < gin and green < 1:
        gx, gy = lerp(W + 60, 1570, gin), lerp(40, 215, gin) + 40 * math.sin(gin * math.pi)
        c.circle(gx, gy, 20 + 6 * math.sin(t * 4), fill=A(GREEN, 0.18 * (1 - green)))
        bact(c, gx, gy, 0.5 + t * 0.8, 1 - green, col=GREEN, L=26, wd=13)
    c.text(1570, 338, 'shallow water', DEMI, 34, INK, ramp(t, cs[3] + 1.2, 0.7))
    c.text(1570, 380, 'becomes the algae', REG, 30, GREEN, ramp(t, cs[3] + 3.0, 0.7))


_ra = random.Random(21)
ANIMALS = [(260 + i * 200 + _ra.uniform(-30, 30), _ra.uniform(470, 760), _ra.uniform(40, 58), _ra.uniform(0, 6.28), i % 2 == 0)
           for i in range(8)]


def sc_red(c, t, s, cs, es):
    HEAD.append(('3 · The red algae', None, ramp(t, cs[0], 0.6), 520))
    g = ramp(t, cs[0] - 0.2, 1.6)
    redlight(c, 0, W, 60, 900, 0.9 * ramp(t, cs[1], 2.0), 0)
    canopy(c, t, g)
    c.text(960, 300, 'toxic red algae', DEMI, 36, (255, 150, 140), ramp(t, cs[0] + 0.8, 0.7))
    fate = ramp(t, cs[1] + 3.4, 1.6)
    for i, (x, y, sz, ph, survives) in enumerate(ANIMALS):
        yy = y + 14 * math.sin(t * 0.9 + ph)
        if survives:
            jelly(c, x, yy, sz, t, 1.0, ramp(t, s['t0'] + 0.2, 0.8), ph0=ph)
            if fate > 0:
                c.circle(x, yy + sz * 0.2, sz * 1.5, outline=A(GOLD, 0.8 * fate), width=2)
                c.text(x, yy + sz * 2.1, 'adapted', MED, 26, GOLD, fate)
        else:
            jelly(c, x, yy + 60 * fate, sz, t, 1.0 - fate, (1 - 0.85 * fate) * ramp(t, s['t0'] + 0.2, 0.8), ph0=ph)
            c.text(x, yy + 60 * fate + sz * 2.1, 'extinct', MED, 26, MUTED, fate)


def sc_sleep(c, t, s, cs, es):
    HEAD.append(('Sleep', 'one claimed adaptation', ramp(t, cs[0], 0.6), 400))
    inten = 0.45 + 0.55 * ramp(t, cs[1], 1.6)
    redlight(c, 640, 1280, 60, 900, inten * 1.3, 180)
    canopy(c, t, 1.0)
    still = ramp(t, cs[1] + 2.6, 2.4)
    flash = clamp(ramp(t, cs[1] + 0.9, 0.5) - ramp(t, cs[1] + 4.6, 1.0)) * (0.6 + 0.4 * math.sin(t * 9))
    y = 520 + 18 * math.sin(t * 0.8) * (1 - still) + 150 * still
    if flash > 0.01:
        for k in range(3):
            rr = ((t * 0.9 + k / 3) % 1.0)
            c.circle(960, y - 30, 60 + rr * 170, outline=A(GOLD, 0.5 * (1 - rr) * clamp(flash * 1.5)), width=2)
    jelly(c, 960, y, 150, t, 1.0 - still, 1.0, dots=7, flash=flash)
    c.text(1400, 470, 'inherited bacteria', DEMI, 34, GOLD, ramp(t, cs[1] + 0.6, 0.7), 'lm')
    c.text(1400, 514, 'sense the red light', REG, 30, GOLD, ramp(t, cs[1] + 0.6, 0.7), 'lm')
    c.text(1400, 640, 'the animal stops moving', DEMI, 34, INK, ramp(t, cs[1] + 3.0, 0.7), 'lm')
    c.text(1400, 684, 'and sinks', REG, 30, INK, ramp(t, cs[1] + 3.0, 0.7), 'lm')


PANELS = [(380, 'with its bacteria', True), (960, 'germ-free', False), (1540, 'bacteria restored', True)]


def sc_test(c, t, s, cs, es):
    heading(c, 'The test', 'a colour-blind box jellyfish under red algal light', ramp(t, cs[0], 0.6))
    appear = [ramp(t, cs[1] - 0.1, 0.8), ramp(t, cs[2] - 0.1, 0.8), ramp(t, cs[2] + 2.6, 0.8)]
    # hypothetical outcomes: still (1) or moving (0) per panel
    A3 = ramp(t, cs[3] + 0.2, 0.9) - ramp(t, es[3] + 0.1, 0.5)          # survives pattern: 1 0 1
    half = (cs[4] + es[4]) / 2
    B1 = ramp(t, cs[4] + 0.1, 0.6) - ramp(t, half - 0.15, 0.4)          # nothing happens: 0 0 0
    B2 = ramp(t, half + 0.25, 0.6)                                      # happens without bacteria: 1 1 1
    stills = [clamp(A3 + B2), clamp(B2), clamp(A3 + B2)]
    in4 = ramp(t, cs[4] + 0.1, 0.6)
    shown = clamp(A3 + in4)
    for i, (px, label, hasb) in enumerate(PANELS):
        a = appear[i]
        if a <= 0.01:
            continue
        c.rrect(px - 250, 240, px + 250, 800, 26, fill=A((255, 255, 255), 0.035 * a), outline=A((120, 150, 180), 0.55 * a), width=2)
        redlight(c, px - 150, px + 150, 262, 720, 1.2 * a, 70)
        for (x, L, wd, shade, ph) in CANOPY:
            if px - 215 < x < px + 215:
                blade(c, x, 250, L * 0.42, wd * 0.7, 12 * math.sin(t * 0.7 + ph), mix((150, 30, 34), (222, 64, 50), shade), 0.92 * a, up=False)
        st = stills[i]
        jelly(c, px, 520 + 10 * math.sin(t * 0.8 + i) * (1 - st) + 70 * st, 82, t, 1.0 - st, a, dots=6 if hasb else 0, ph0=i * 1.7)
        c.text(px, 206, label, DEMI, 34, GOLD if hasb else INK, a)
        word = 'goes still' if st > 0.5 else 'keeps moving'
        c.text(px, 756, word, DEMI, 32, INK, a * shown)
        c.text(px, 756, '?', DEMI, 40, MUTED, a * (1 - shown))
    c.rrect(700, 832, 1220, 898, 33, fill=A(GREEN, 0.14 * clamp(A3)), outline=A(GREEN, clamp(A3)), width=2)
    c.text(960, 865, 'the claim survives', DEMI, 34, GREEN, clamp(A3))
    fa = in4
    c.rrect(730, 832, 1190, 898, 33, fill=A(RED, 0.14 * fa), outline=A(RED, fa), width=2)
    c.text(960, 865, 'the claim fails', DEMI, 34, (255, 120, 108), fa)


def sc_honest(c, t, s, cs, es):
    blob(c, t, 1.0, 0.07)
    c.text(960, 210, 'None of this has been tested', HEAVY, 76, INK, ramp(t, cs[0] - 0.2, 0.7))
    rows = [(cs[1], 'An objection is printed beside every claim', None, None),
            (cs[2], 'Red algae in the fossil record: about 1.6 billion years', 'the story has to start earlier, with no fossil to anchor it', 'Bengtson et al. 2017'),
            (cs[3], 'Many-celled life is thought to have arisen many times', 'not once', 'Rokas 2008')]
    y = 370
    for (t0, main, sub, src) in rows:
        a = ramp(t, t0 - 0.1, 0.7)
        hgt = 150 if sub else 104
        c.rrect(260, y, 1660, y + hgt, 22, fill=A((255, 255, 255), 0.045 * a), outline=A((120, 150, 180), 0.5 * a), width=2)
        c.rrect(260, y, 272, y + hgt, 6, fill=A(ORANGE, a))
        c.text(316, y + (50 if sub else hgt / 2), main, DEMI, 38, INK, a, 'lm')
        if sub:
            c.text(316, y + 104, sub, REG, 30, MUTED, a, 'lm')
        if src:
            c.text(1620, y + 104, src, 0, 22, MUTED, a, 'rm', '/System/Library/Fonts/Menlo.ttc')
        y += hgt + 26


def sc_call(c, t, s, cs, es):
    blob(c, t, 1.0, 0.10)
    c.text(960, 360, 'Help break it', HEAVY, 120, INK, ramp(t, cs[0] - 0.2, 0.8))
    c.text(960, 500, 'github.com/rdleonhard/great-tumor', DEMI, 54, GOLD, ramp(t, cs[1] - 0.6, 0.8))
    c.text(960, 610, 'The Great Tumor  ·  a conjecture, neither proven nor disproven', MED, 34, (200, 214, 228), ramp(t, cs[1], 0.8))
    c.text(960, 690, 'Robert Donald Leonhard, J.D., LL.M.', REG, 32, MUTED, ramp(t, cs[1] + 0.4, 0.8))
    c.text(960, 1010, 'Narration: synthetic voice  ·  Animation built with Claude (Anthropic)', REG, 22, (110, 128, 146), ramp(t, cs[1] + 0.8, 0.8))


SCENE_FN = dict(title=(sc_title, False), premise=(sc_premise, False), tumor=(sc_tumor, True), breakoffs=(sc_breakoffs, True),
                red=(sc_red, True), sleep=(sc_sleep, True), test=(sc_test, False), honest=(sc_honest, False), call=(sc_call, False))


def wrap(d, s, f, maxw):
    words, lines, cur = s.split(), [], ''
    for w in words:
        trial = (cur + ' ' + w).strip()
        if d.textlength(trial, font=f) <= maxw:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) == 2:  # balance
        best = None
        for k in range(1, len(words)):
            a, b = ' '.join(words[:k]), ' '.join(words[k:])
            la, lb = d.textlength(a, font=f), d.textlength(b, font=f)
            if la <= maxw and lb <= maxw and (best is None or abs(la - lb) < best[0]):
                best = (abs(la - lb), [a, b])
        if best:
            lines = best[1]
    return lines


def frame(t):
    sc = TL['scenes'][-1]
    for s in TL['scenes']:
        if s['t0'] <= t < s['t1']:
            sc = s
            break
    fn, floor = SCENE_FN[sc['name']]
    big, small = bg(floor)
    im = big.copy()
    c = Canvas(im)
    particles(c, t)
    cs = [x['t0'] for x in sc['sents']]
    es = [x['t1'] for x in sc['sents']]
    del HEAD[:]
    fn(c, t, sc, cs, es)
    for (ti, su, a_, bk) in HEAD:
        heading(c, ti, su, a_, bk)
    if sc['name'] not in ('title',):
        chip(c, ramp(t, sc['t0'], 0.5), back=sc['name'] in ('red', 'sleep'))
    out = im.reduce(S)
    d = ImageDraw.Draw(out, 'RGBA')
    for (x, y, s_, idx, size, col, a, anchor, path) in c.texts:
        d.text((x, y), s_, font=font(idx, size, path), fill=A(col, a), anchor=anchor)
    # caption
    if sc['name'] != 'title':
        for snt in sc['sents']:
            a = min(ramp(t, snt['t0'] - 0.15, 0.25), 1 - ramp(t, snt['t1'] + 0.12, 0.22))
            if a > 0.01:
                f = font(MED, 38)
                lines = wrap(d, snt['cap'], f, 1480)
                lh = 52
                wmax = max(d.textlength(l, font=f) for l in lines)
                yc = 990
                y0 = yc - lh * len(lines) / 2
                d.rounded_rectangle([960 - wmax / 2 - 34, y0 - 16, 960 + wmax / 2 + 34, y0 + lh * len(lines) + 14], radius=20,
                                    fill=(3, 8, 16, int(175 * a)))
                for i, l in enumerate(lines):
                    d.text((960, y0 + lh * (i + 0.5)), l, font=f, fill=A(INK, a), anchor='mm')
    # scene edge fades
    fd = min(ramp(t, sc['t0'], 0.4), 1 - ramp(t, sc['t1'] - 0.4, 0.4)) if sc is not TL['scenes'][-1] else ramp(t, sc['t0'], 0.4)
    if t > DUR - 1.2:
        fd = min(fd, 1 - ramp(t, DUR - 1.2, 1.1))
        return Image.blend(Image.new('RGB', (W, H), (2, 5, 10)), out, fd) if sc is TL['scenes'][-1] else out
    if fd < 0.999:
        base = bg(False)[1] if sc['t0'] > 0.01 or t > 1 else Image.new('RGB', (W, H), (2, 5, 10))
        out = Image.blend(base, out, fd)
    return out


def frame_bytes(i):
    return frame(i / FPS).tobytes()


if __name__ == '__main__':
    if sys.argv[1] == 'stills':
        os.makedirs('stills', exist_ok=True)
        times = [float(x) for x in sys.argv[2:]]
        for tt in times:
            frame(tt).save(f'stills/t{tt:07.2f}.png')
        print('ok', len(times))
    else:
        out = sys.argv[2]
        FF = __import__('imageio_ffmpeg').get_ffmpeg_exe()
        n = int(DUR * FPS)
        p = subprocess.Popen([FF, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                              '-i', 'narration.wav', '-c:v', 'libx264', '-preset', 'medium', '-crf', '19', '-pix_fmt', 'yuv420p',
                              '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', out], stdin=subprocess.PIPE)
        with Pool(int(sys.argv[3]) if len(sys.argv) > 3 else 8) as pool:
            for k, b in enumerate(pool.imap(frame_bytes, range(n), chunksize=6)):
                p.stdin.write(b)
                if k % 300 == 0:
                    print(k, '/', n, flush=True)
        p.stdin.close()
        p.wait()
        print('done', out)
