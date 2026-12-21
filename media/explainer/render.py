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



_rp = random.Random(3)
PART = [(_rp.uniform(0, W), _rp.uniform(0, H), _rp.uniform(4, 16), _rp.uniform(3, 9), _rp.uniform(1.2, 2.8),
         _rp.uniform(0.12, 0.35)) for _ in range(80)]


def particles(c, t):
    for (x, y, vx, vy, r, a) in PART:
        c.circle((x + vx * t) % W, (y + vy * t) % H, r, fill=A((190, 220, 235), a))


PYR, PYR_L, PYR_D = (178, 148, 92), (224, 198, 136), (92, 74, 44)
SKY = (120, 190, 235)
GREY = (170, 186, 204)
MENLO = '/System/Library/Fonts/Menlo.ttc'


def fossil(c, x, y, r, a=1.0, ph=0.0, lobes=9):
    if a <= 0.01 or r <= 1:
        return
    pts = []
    for k in range(72):
        th = k * math.pi / 36
        rr = r * (1 + 0.10 * math.cos(lobes * th + ph))
        pts.append((x + rr * math.cos(th), y + 0.86 * rr * math.sin(th)))
    c.poly(pts, fill=A(PYR, 0.88 * a))
    c.line(pts + [pts[0]], fill=A(PYR_L, 0.9 * a), width=2)
    if r > 20:
        for k in range(lobes * 2):
            th = k * math.pi / lobes + ph
            c.line([(x + 0.42 * r * math.cos(th), y + 0.36 * r * math.sin(th)),
                    (x + 0.88 * r * math.cos(th), y + 0.76 * r * math.sin(th))], fill=A(PYR_D, 0.45 * a), width=1.5)
    c.ellipse(x - 0.36 * r, y - 0.31 * r, x + 0.36 * r, y + 0.31 * r, fill=A(PYR_L, 0.5 * a))


def _ring(cx, cy, r, n, rot):
    return [(cx + r * math.cos(rot + 2 * math.pi * k / n), cy + r * math.sin(rot + 2 * math.pi * k / n)) for k in range(n)]


def sterol(c, x, y, r, col, a=1.0, width=2.5):
    """Four fused rings (three six-membered, one five-membered), centred on x, y."""
    if a <= 0.01:
        return
    q = math.sqrt(3) * r
    rings = [_ring(0, 0, r, 6, math.pi / 6), _ring(q, 0, r, 6, math.pi / 6), _ring(1.5 * q, -1.5 * r, r, 6, math.pi / 6),
             _ring(1.5 * q + 0.93 * q, -1.5 * r - 0.12 * r, 0.86 * r, 5, math.pi)]
    xs = [p[0] for rg in rings for p in rg]
    ys = [p[1] for rg in rings for p in rg]
    ox, oy = x - (min(xs) + max(xs)) / 2, y - (min(ys) + max(ys)) / 2
    for rg in rings:
        pts = [(px + ox, py + oy) for px, py in rg]
        c.line(pts + [pts[0]], fill=A(col, a), width=width)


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
_rf = random.Random(17)
FEEDERS = [(k * 2 * math.pi / 30 + _rf.uniform(-0.06, 0.06), _rf.uniform(28, 70), _rf.uniform(0, 6.28)) for k in range(30)]


def blob(c, t, grow=1.0, a=1.0, cx=BCX, cy=BCY, scale=1.0):
    for b in BLOB:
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


def chip(c, a=1.0, label='CONJECTURE  ·  UNTESTED', col=ORANGE):
    c.rrect(1484, 72, 1812, 120, 24, fill=A(col, 0.14 * a), outline=A(col, 0.9 * a), width=2)
    c.text(1648, 97, label, DEMI, 22, col, a, 'mm')


HEAD = []


# ---------- scenes ----------
def sc_title(c, t, s, cs, es):
    blob(c, t, 1.0, 0.09)
    c.text(960, 430, 'The Great Tumor', HEAVY, 132, INK, ramp(t, cs[0] - 0.5, 0.9))
    c.text(960, 560, 'A conjecture about the first body made of many cells', MED, 48, (200, 214, 228), ramp(t, cs[1] - 0.2, 0.7))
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



def sc_claim(c, t, s, cs, es):
    heading(c, 'The claim', 'the first body made of many cells', ramp(t, cs[0], 0.6))
    g = 0.10 + 0.90 * ramp(t, cs[1] - 0.3, es[2] - cs[1] - 1.0)
    blob(c, t, g, ramp(t, s['t0'], 1.0))
    fa = ramp(t, cs[2] + 0.8, 1.4)
    for i, (ang, off, ph) in enumerate(FEEDERS):
        rx, ry = BA + off, BB + off
        x = BCX + rx * math.cos(ang) + 6 * math.sin(t * 1.3 + ph)
        y = BCY + ry * math.sin(ang) + 6 * math.cos(t * 1.1 + ph)
        bact(c, x, y, ang + 1.4 + 0.3 * math.sin(t + ph), fa * clamp(ramp(t, cs[2] + 0.8 + i * 0.03, 0.6)))
    c.text(960, 762, 'no specialised parts  ·  not living on light', REG, 34, MUTED, ramp(t, cs[1] + 2.4, 0.7))
    c.text(960, 812, 'food for the bacteria around it  ·  never diversified', REG, 34, GOLD, ramp(t, cs[2] + 1.0, 0.7))
    c.text(960, 232, 'the Great Tumor', DEMI, 58, PINK, ramp(t, cs[3] - 0.1, 0.7))


FOSSILS = [(430, 400, 104, 0.3, 9), (690, 470, 74, 1.4, 8), (900, 370, 60, 2.2, 7), (1090, 480, 84, 0.9, 9),
           (1300, 390, 66, 3.0, 8), (1180, 322, 38, 4.1, 7)]
_rl = random.Random(29)
LAMS = [(_rl.uniform(240, 1300), _rl.uniform(250, 815), _rl.uniform(60, 260), _rl.uniform(0.05, 0.14)) for _ in range(46)]


def trail_pt(f):
    return lerp(380, 1300, f), 690 + 38 * math.sin(f * 2 * math.pi * 1.5)


def sc_gabon(c, t, s, cs, es):
    heading(c, 'The candidate', 'Francevillian biota  ·  Gabon  ·  about 2.1 billion years old', ramp(t, cs[1] - 0.2, 0.6))
    sa = ramp(t, cs[1] + 0.6, 1.0)
    dim = ramp(t, cs[5] + 0.8, 2.0)
    c.rrect(220, 230, 1480, 830, 30, fill=A((23, 27, 33), 0.96 * sa), outline=A((62, 76, 92), sa), width=2)
    for (x, y, ln, al) in LAMS:
        c.line([(x, y), (min(1460, x + ln), y)], fill=A((120, 134, 150), al * sa), width=1.5)
    c.text(252, 262, 'black shale  ·  stylised drawing, not the specimens', REG, 24, MUTED, sa, 'lm')
    c.text(1480, 206, 'El Albani et al. 2010, 2019  ·  Canfield et al. 2013', 0, 20, MUTED, ramp(t, cs[2], 0.8), 'rm', MENLO)
    live = 1 - 0.72 * dim
    for i, (x, y, r, ph, lobes) in enumerate(FOSSILS):
        a = ramp(t, cs[2] + 0.3 + i * 0.35, 0.9)
        fossil(c, x, y, r * (0.7 + 0.3 * a), a * live, ph, lobes)
    ba = ramp(t, cs[2] + 3.6, 0.7) * live
    c.line([(326, 532), (534, 532)], fill=A(INK, ba), width=3)
    c.line([(326, 522), (326, 542)], fill=A(INK, ba), width=3)
    c.line([(534, 522), (534, 542)], fill=A(INK, ba), width=3)
    c.text(430, 562, '12 cm', DEMI, 26, INK, ba)
    # trail
    f = ramp(t, cs[4] + 0.4, es[4] - cs[4] - 1.6)
    if f > 0:
        n = max(2, int(80 * f))
        pts = [trail_pt(f * k / n) for k in range(n + 1)]
        c.line(pts, fill=A(PYR, 0.85 * live), width=8)
        hx, hy = trail_pt(f)
        for k, (ux, uy) in enumerate(HEX19[:7]):
            cell(c, hx + ux * 19 + 1.5 * math.sin(t * 3 + k), hy + uy * 19 + 1.5 * math.cos(t * 2.6 + k), 11, live)
    c.text(840, 782, 'trail of a moving mass of cells  ·  up to 17 cm', REG, 28, PYR_L, ramp(t, cs[4] + 2.2, 0.7) * live)
    # oxygen gauge
    ga = ramp(t, cs[3] + 2.6, 0.8)
    lvl = 0.84 - 0.72 * ramp(t, cs[5] + 0.2, es[5] - cs[5] + 0.2)
    c.rrect(1572, 300, 1642, 760, 22, fill=A((255, 255, 255), 0.04 * ga), outline=A((120, 150, 180), 0.8 * ga), width=2)
    yl = 754 - 448 * lvl
    c.rrect(1578, yl, 1636, 754, 16, fill=A(SKY, 0.75 * ga))
    c.text(1607, 268, 'oxygen', DEMI, 30, SKY, ga)
    c.text(850, 598, 'gone from the record', DEMI, 46, INK, ramp(t, cs[5] + 1.4, 0.9))


def sc_landing(c, t, s, cs, es):
    heading(c, 'How the predictions land', "Claude's reading, made at the author's request  ·  not the author's view", ramp(t, cs[0], 0.6))
    ia = min(ramp(t, cs[0] + 0.2, 0.7), 1 - ramp(t, cs[2] - 0.5, 0.4))
    if ia > 0.01:
        c.rrect(300, 360, 1620, 640, 28, fill=A((255, 255, 255), 0.045 * ia), outline=A(GREY, 0.6 * ia), width=2)
        c.text(960, 440, 'The author asks Claude for rigorous pushback', DEMI, 46, INK, ia)
        c.text(960, 508, 'so that he has to defend the conjecture scientifically', MED, 36, (200, 214, 228), ia)
        c.text(960, 580, "What follows is Claude's reading. It is not the author's view.", MED, 32, GOLD, ia * ramp(t, cs[1], 0.6))
    rows = [(228, 130, cs[2], 'Many cells, not living on light', cs[2], 'colonies of cells; trails of a mass moving to food',
             'AGREES', GREEN, None, None),
            (380, 130, cs[3], 'A gathering of separate cells', cs[3], "the team's own comparison is a slime mould",
             'AGREES, AS A COMPARISON', GREEN, None, None),
            (532, 170, cs[4], 'No specialised parts', cs[4], 'arsenic held in specialised compartments',
             'LEANS AGAINST', ORANGE, cs[5], "the author's reading: the work of bacteria living in the body"),
            (724, 130, cs[6], 'Cells with a nucleus', cs[7], 'still debated as fossils; the claim rests on the team that found them',
             'OPEN', GREY, None, None)]
    for (y, hgt, t0, claim, t1, rec, verdict, col, t2, extra) in rows:
        a = ramp(t, t0 - 0.1, 0.7)
        if a <= 0.01:
            continue
        c.rrect(200, y, 1720, y + hgt, 22, fill=A((255, 255, 255), 0.045 * a), outline=A((120, 150, 180), 0.5 * a), width=2)
        c.rrect(200, y, 212, y + hgt, 6, fill=A(col, a))
        c.text(250, y + 44, claim, DEMI, 38, INK, a, 'lm')
        c.text(250, y + 92, rec, REG, 28, MUTED, ramp(t, t1 + 0.5, 0.7), 'lm')
        if extra:
            c.text(250, y + 134, extra, MED, 28, GOLD, ramp(t, t2, 0.7), 'lm')
        va = ramp(t, t0 + 1.6, 0.6)
        wd = 64 + len(verdict) * 15.5
        c.rrect(1690 - wd, y + 22, 1690, y + 68, 23, fill=A(col, 0.16 * va), outline=A(col, va), width=2)
        c.text(1690 - wd / 2, y + 45, verdict, DEMI, 24, col, va)
    c.text(960, 886, 'El Albani et al. 2010, 2019  ·  El Khoury et al. 2025', 0, 20, MUTED, ramp(t, cs[2], 0.8), 'mm', MENLO)


def sc_test(c, t, s, cs, es):
    heading(c, 'The test', 'early sterols in the Gabon fossil beds', ramp(t, cs[0], 0.6))
    a1 = ramp(t, cs[1] - 0.1, 0.8)
    sterol(c, 400, 370, 46, SKY, a1, 4)
    c.text(400, 500, 'sterols', DEMI, 42, INK, a1)
    c.text(400, 548, 'in the membranes of cells with a nucleus', REG, 28, MUTED, ramp(t, cs[1] + 1.0, 0.7))
    c.text(400, 588, 'traces can survive in rock', REG, 28, MUTED, ramp(t, cs[1] + 4.0, 0.7))
    a2 = ramp(t, cs[2] - 0.1, 0.8)
    c.line([(190, 730), (610, 730)], fill=A(MUTED, a2), width=3)
    for (x, top, bot, col) in [(190, 'Gabon beds', '2.1 billion', PYR_L), (610, 'oldest found', '1.64 billion', SKY)]:
        c.circle(x, 730, 9, fill=A(col, a2))
        c.text(x, 690, top, DEMI, 26, col, a2)
        c.text(x, 770, bot, REG, 26, INK, a2)
    c.text(400, 706, '450 million years', REG, 24, MUTED, a2)
    c.text(400, 822, 'Brocks et al. 2023', 0, 20, MUTED, a2, 'mm', MENLO)
    # rock column
    a3 = ramp(t, cs[3] - 0.2, 0.8)
    SV = ramp(t, cs[4] + 0.2, 0.8) - ramp(t, es[4] + 0.1, 0.5)
    FL = ramp(t, cs[5] + 0.1, 0.6) - ramp(t, cs[6] - 0.1, 0.5)
    BC = ramp(t, cs[6] + 0.2, 0.7)
    shown = ramp(t, cs[4] + 0.2, 0.8)
    mol = clamp(SV + BC)
    c.text(1300, 208, 'Gabon fossil beds  ·  no search reported', DEMI, 28, INK, a3)
    for i in range(6):
        y0 = 240 + 95 * i
        yc = y0 + 47
        fos = i % 2 == 0
        c.rrect(900, y0 + 2, 1700, y0 + 93, 10, fill=A((24, 28, 34) if fos else (46, 50, 56), 0.96 * a3),
                outline=A((70, 84, 100), 0.8 * a3), width=1.5)
        if fos:
            for k, fx in enumerate((960, 1040, 1120)):
                fossil(c, fx, yc, 26, a3, i + k, 7)
        else:
            c.text(930, yc, 'no fossils', REG, 24, MUTED, a3, 'lm')
        c.text(1440, yc, '?', DEMI, 40, MUTED, a3 * (1 - shown))
        for k in range(5 if fos else 1):
            sterol(c, 1260 + 90 * k, yc, 13, SKY, a3 * mol, 2)
        if fos:
            c.text(1440, yc, 'none', DEMI, 30, (255, 120, 108), a3 * clamp(FL))
        for k in range(2 if fos else 1):
            bact(c, 1305 + 180 * k, yc + 24, 0.4 + k + 0.3 * math.sin(t * 2 + i + k), a3 * BC, L=20, wd=9)
    sv = clamp(SV)
    c.rrect(1040, 832, 1560, 898, 33, fill=A(GREEN, 0.14 * sv), outline=A(GREEN, sv), width=2)
    c.text(1300, 865, 'the candidate survives', DEMI, 34, GREEN, sv)
    fl = clamp(FL)
    c.rrect(1020, 832, 1580, 898, 33, fill=A(RED, 0.14 * fl), outline=A(RED, fl), width=2)
    c.text(1300, 865, 'the candidate is in trouble', DEMI, 34, (255, 120, 108), fl)
    c.rrect(960, 832, 1640, 898, 33, fill=A(GOLD, 0.12 * BC), outline=A(GOLD, BC), width=2)
    c.text(1300, 865, 'not conclusive: some bacteria make them too', DEMI, 30, GOLD, BC)


def sc_honest(c, t, s, cs, es):
    blob(c, t, 1.0, 0.07)
    c.text(960, 210, 'None of this has been tested', HEAVY, 76, INK, ramp(t, cs[0] - 0.2, 0.7))
    rows = [(cs[1], "Claude's pushback is printed beside every claim", "with room for the author's answer", None, GREY, INK),
            (cs[2], "Claude's main objection: falling oxygen already explains why they vanished", 'the standard account',
             'Canfield et al. 2013 · Kipp et al. 2017', ORANGE, INK),
            (cs[3], 'The author does not accept that', 'he holds that the lineage outlived Gabon, and that its trace has not been found yet',
             None, GOLD, GOLD)]
    y = 340
    for (t0, main, sub, src, bar, col) in rows:
        a = ramp(t, t0 - 0.1, 0.7)
        hgt = 150
        c.rrect(200, y, 1720, y + hgt, 22, fill=A((255, 255, 255), 0.045 * a), outline=A((120, 150, 180), 0.5 * a), width=2)
        c.rrect(200, y, 212, y + hgt, 6, fill=A(bar, a))
        c.text(256, y + 50, main, DEMI, 36, col, a, 'lm')
        c.text(256, y + 104, sub, REG, 30, MUTED, a, 'lm')
        if src:
            c.text(1680, y + 104, src, 0, 22, MUTED, a, 'rm', MENLO)
        y += hgt + 26


def sc_call(c, t, s, cs, es):
    blob(c, t, 1.0, 0.10)
    c.text(960, 360, 'Help break it', HEAVY, 120, INK, ramp(t, cs[0] - 0.2, 0.8))
    c.text(960, 500, 'github.com/rdleonhard/great-tumor', DEMI, 54, GOLD, ramp(t, cs[1] - 0.6, 0.8))
    c.text(960, 610, 'The Great Tumor  ·  a conjecture, neither proven nor disproven', MED, 34, (200, 214, 228), ramp(t, cs[1], 0.8))
    c.text(960, 690, 'Robert Donald Leonhard, J.D., LL.M.', REG, 32, MUTED, ramp(t, cs[1] + 0.4, 0.8))
    c.text(960, 890, 'Narration: synthetic voice  ·  Animation built with Claude (Anthropic)', REG, 22, (110, 128, 146), ramp(t, cs[1] + 0.8, 0.8))


SCENE_FN = dict(title=(sc_title, False), premise=(sc_premise, False), claim=(sc_claim, True), gabon=(sc_gabon, False),
                landing=(sc_landing, False), test=(sc_test, False), honest=(sc_honest, False), call=(sc_call, False))
CHIP = dict(gabon=('PUBLISHED RESEARCH', SKY), landing=("CLAUDE'S PUSHBACK", GREY))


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
        chip(c, ramp(t, sc['t0'], 0.5), *CHIP.get(sc['name'], ()))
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
