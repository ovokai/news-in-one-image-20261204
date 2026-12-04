#!/usr/bin/env python3
"""THE WORLD IN ONE DAY - Friday 4 December 2026.
One-page newspaper image, 1024x1024, built with the Python standard library only.
Renders smooth text from bundled Noto Sans subset TTF files (pure-stdlib parser:
cmap format 4 + glyf quadratic outlines, scanline fill, supersampled coverage AA).
No network, no Pillow, no system fonts. Deterministic: two runs are byte-identical.
"""
import os
import struct
import sys
import zlib

W, H = 1024, 1024
BASE = os.path.dirname(os.path.abspath(__file__))
FONT_REG = os.path.join(BASE, "assets", "news-sans-regular.ttf")
FONT_BOLD = os.path.join(BASE, "assets", "news-sans-bold.ttf")

# ---------------------------------------------------------------- TTF parsing
def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]

def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]

def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]

class Font:
    def __init__(self, path):
        self.data = open(path, "rb").read()
        d = self.data
        n = _u16(d, 4)
        self.tables = {}
        for i in range(n):
            o = 12 + i * 16
            tag = d[o:o + 4].decode("latin1")
            to, ln = struct.unpack_from(">II", d, o + 8)
            self.tables[tag] = d[to:to + ln]
        head = self.tables["head"]
        self.upem = _u16(head, 18)
        self.loc_fmt = _i16(head, 50)
        self.num_glyphs = _u16(self.tables["maxp"], 4)
        self.num_hmetrics = _u16(self.tables["hhea"], 34)
        self._parse_cmap()
        self._glyph_cache = {}

    def _parse_cmap(self):
        cmap = self.tables["cmap"]
        nsub = _u16(cmap, 2)
        best = None
        for i in range(nsub):
            plat, enc = struct.unpack_from(">HH", cmap, 4 + i * 8)
            off = _u32(cmap, 4 + i * 8 + 4)
            fmt = _u16(cmap, off)
            if fmt == 4 and (plat, enc) in ((3, 1), (0, 3)):
                best = off
                if plat == 3:
                    break
        if best is None:
            raise ValueError("no cmap format 4 subtable")
        c = cmap
        o = best
        seg_count = _u16(c, o + 6) // 2
        end_off = o + 14
        start_off = end_off + 2 * seg_count + 2
        delta_off = start_off + 2 * seg_count
        range_off = delta_off + 2 * seg_count
        self.cmap4 = []
        self._bmp_cache = {}
        for i in range(seg_count):
            end = _u16(c, end_off + 2 * i)
            start = _u16(c, start_off + 2 * i)
            delta = _i16(c, delta_off + 2 * i)
            ro = _u16(c, range_off + 2 * i)
            self.cmap4.append((start, end, delta, ro, range_off + 2 * i))

    def glyph_id(self, ch):
        code = ord(ch)
        if code > 0xFFFF:
            return 0
        for start, end, delta, ro, ro_addr in self.cmap4:
            if start <= code <= end:
                if ro == 0:
                    return (code + delta) & 0xFFFF
                idx = ro_addr + ro + 2 * (code - start)
                g = _u16(self.tables["cmap"], idx)
                if g:
                    return (g + delta) & 0xFFFF
                return 0
        return 0

    def advance(self, gid):
        hmtx = self.tables["hmtx"]
        if gid < self.num_hmetrics:
            return _u16(hmtx, gid * 4)
        return _u16(hmtx, (self.num_hmetrics - 1) * 4)

    def _glyph_offset(self, gid):
        loca = self.tables["loca"]
        if self.loc_fmt == 0:
            a = _u16(loca, gid * 2) * 2
            b = _u16(loca, (gid + 1) * 2) * 2
        else:
            a = _u32(loca, gid * 4)
            b = _u32(loca, (gid + 1) * 4)
        return a, b

    def _outline(self, gid):
        """Return list of contours; each contour is a list of (x, y, on_curve)."""
        if gid in self._glyph_cache:
            return self._glyph_cache[gid]
        glyf = self.tables["glyf"]
        a, b = self._glyph_offset(gid)
        contours = []
        if a == b:
            self._glyph_cache[gid] = contours
            return contours
        n_cont = _i16(glyf, a)
        if n_cont < 0:  # compound glyph
            p = a + 10
            while True:
                flags, comp = struct.unpack_from(">HH", glyf, p)
                p += 4
                if flags & 0x0001:  # ARG_1_AND_2_ARE_WORDS
                    dx, dy = struct.unpack_from(">hh", glyf, p)
                    p += 4
                else:
                    dx, dy = struct.unpack_from(">bb", glyf, p)
                    p += 2
                sx = sy = 1.0
                if flags & 0x0008:  # WE_HAVE_A_SCALE
                    s = struct.unpack_from(">h", glyf, p)[0] / 16384.0
                    p += 2
                    sx = sy = s
                elif flags & 0x0080:  # WE_HAVE_AN_X_AND_Y_SCALE
                    sx = struct.unpack_from(">h", glyf, p)[0] / 16384.0
                    sy = struct.unpack_from(">h", glyf, p + 2)[0] / 16384.0
                    p += 4
                elif flags & 0x0040:  # WE_HAVE_A_TWO_BY_TWO
                    sx, _, _, sy = struct.unpack_from(">hhhh", glyf, p)
                    sx /= 16384.0
                    sy /= 16384.0
                    p += 8
                for cont in self._outline(comp):
                    contours.append([(x * sx + dx, y * sy + dy, on)
                                     for (x, y, on) in cont])
                if not (flags & 0x0020):  # MORE_COMPONENTS
                    break
            self._glyph_cache[gid] = contours
            return contours
        end_pts = [_u16(glyf, a + 10 + 2 * i) for i in range(n_cont)]
        n_pts = end_pts[-1] + 1
        p = a + 10 + 2 * n_cont + 2  # skip instructionLength + instructions
        instr_len = _u16(glyf, a + 10 + 2 * n_cont)
        p = a + 10 + 2 * n_cont + 2 + instr_len
        flags = []
        while len(flags) < n_pts:
            f = glyf[p]
            p += 1
            flags.append(f)
            if f & 0x08:  # REPEAT_FLAG
                rep = glyf[p]
                p += 1
                flags.extend([f] * rep)
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:  # X_SHORT_VECTOR
                dx = glyf[p]
                p += 1
                x += dx if (f & 0x10) else -dx
            elif not (f & 0x10):  # X_IS_SAME_OR_POSITIVE_X_SHORT
                x += _i16(glyf, p)
                p += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:  # Y_SHORT_VECTOR
                dy = glyf[p]
                p += 1
                y += dy if (f & 0x20) else -dy
            elif not (f & 0x20):
                y += _i16(glyf, p)
                p += 2
            ys.append(y)
        idx = 0
        for e in end_pts:
            cont = [(xs[i], ys[i], bool(flags[i] & 0x01))
                    for i in range(idx, e + 1)]
            contours.append(cont)
            idx = e + 1
        self._glyph_cache[gid] = contours
        return contours

    def _flatten(self, contours):
        """Quadratic outlines -> list of line segments (x0,y0,x1,y1) in font units."""
        segs = []
        for cont in contours:
            if not cont:
                continue
            pts = cont[:]
            # A contour must start on-curve: rotate so first point is on-curve.
            if not pts[0][2]:
                if pts[-1][2]:
                    pts = [pts[-1]] + pts[:-1]
                else:
                    mx = (pts[0][0] + pts[-1][0]) / 2.0
                    my = (pts[0][1] + pts[-1][1]) / 2.0
                    pts = [(mx, my, True)] + pts
            n = len(pts)
            cur = pts[0]
            i = 1
            while i <= n:
                nxt = pts[i % n]
                if nxt[2]:
                    segs.append((cur[0], cur[1], nxt[0], nxt[1]))
                    cur = nxt
                    i += 1
                else:
                    after = pts[(i + 1) % n]
                    if after[2]:
                        ex, ey = after[0], after[1]
                        j = i + 2
                    else:
                        ex = (nxt[0] + after[0]) / 2.0
                        ey = (nxt[1] + after[1]) / 2.0
                        j = i + 1
                    x0, y0 = cur[0], cur[1]
                    cx, cy = nxt[0], nxt[1]
                    steps = 10
                    px, py = x0, y0
                    for s in range(1, steps + 1):
                        t = s / steps
                        mt = 1 - t
                        qx = mt * mt * x0 + 2 * mt * t * cx + t * t * ex
                        qy = mt * mt * y0 + 2 * mt * t * cy + t * t * ey
                        segs.append((px, py, qx, qy))
                        px, py = qx, qy
                    cur = (ex, ey, True)
                    i = j
        return segs

    def rasterize(self, ch, px, ss=4):
        """Render one glyph to an (w, h, alpha bytes) bitmap at pixel size px."""
        gid = self.glyph_id(ch)
        if gid == 0:
            gid = self.glyph_id("?")
        key = (gid, px)
        if key in self._bmp_cache:
            return self._bmp_cache[key]
        contours = self._outline(gid)
        scale = px / self.upem
        segs = self._flatten(contours)
        if not segs:
            bmp = (0, 0, b"")
            self._bmp_cache[key] = bmp
            return bmp
        xs = [s[0] for s in segs] + [s[2] for s in segs]
        ys = [s[1] for s in segs] + [s[3] for s in segs]
        # y axis: font y up; bitmap y down.
        minx = min(xs) * scale
        maxx = max(xs) * scale
        miny = min(ys) * scale
        maxy = max(ys) * scale
        ox = -minx
        oy = maxy
        w = max(1, int(maxx - minx + 0.999) + 1)
        h = max(1, int(maxy - miny + 0.999) + 1)
        sw, sh = w * ss, h * ss
        grid = bytearray(sw * sh)
        # Scale segments into supersampled bitmap space.
        ssegs = []
        for (x0, y0, x1, y1) in segs:
            ssegs.append(((x0 * scale + ox) * ss,
                          (oy - y0 * scale) * ss,
                          (x1 * scale + ox) * ss,
                          (oy - y1 * scale) * ss))
        for row in range(sh):
            yc = row + 0.5
            crosses = []
            for (x0, y0, x1, y1) in ssegs:
                if (y0 <= yc < y1) or (y1 <= yc < y0):
                    t = (yc - y0) / (y1 - y0)
                    crosses.append((x0 + t * (x1 - x0), 1 if y1 > y0 else -1))
            if not crosses:
                continue
            crosses.sort(key=lambda c: c[0])
            wind = 0
            for k in range(len(crosses) - 1):
                wind += crosses[k][1]
                if wind != 0:
                    xa = max(0, int(crosses[k][0] + 0.5))
                    xb = min(sw, int(crosses[k + 1][0] + 0.5))
                    base = row * sw
                    for xx in range(xa, xb):
                        grid[base + xx] = 1
        # Downsample ss x ss blocks -> coverage alpha.
        out = bytearray(w * h)
        area = ss * ss
        for by in range(h):
            for bx in range(w):
                tot = 0
                for sy in range(ss):
                    base = (by * ss + sy) * sw + bx * ss
                    for sx in range(ss):
                        tot += grid[base + sx]
                out[by * w + bx] = (tot * 255 + area // 2) // area
        bmp = (w, h, bytes(out))
        self._bmp_cache[key] = bmp
        return bmp

    def text_width(self, text, px):
        scale = px / self.upem
        return sum(self.advance(self.glyph_id(c)) * scale for c in text)

    def glyph_origin(self, ch, px):
        """Left side bearing offset (pixels) for blitting the rasterized bitmap."""
        gid = self.glyph_id(ch)
        contours = self._outline(gid)
        segs = self._flatten(contours)
        if not segs:
            return 0.0
        scale = px / self.upem
        minx = min(min(s[0], s[2]) for s in segs) * scale
        return minx

# ---------------------------------------------------------------- canvas
PAPER = (247, 243, 234)
INK = (17, 17, 17)
NAVY = (20, 38, 63)
RED = (179, 32, 44)
GREY = (90, 86, 78)
LIGHT = (232, 226, 214)
WHITE = (255, 255, 255)

class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.pix = bytearray(bg * (w * h))

    def _idx(self, x, y):
        return (y * self.w + x) * 3

    def set(self, x, y, rgb):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = self._idx(x, y)
            self.pix[i:i + 3] = bytes(rgb)

    def rect(self, x, y, w, h, rgb):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        row = bytes(rgb) * (x1 - x0)
        for yy in range(y0, y1):
            i = self._idx(x0, yy)
            self.pix[i:i + len(row)] = row

    def blend(self, x, y, rgb, a):
        if a <= 0 or not (0 <= x < self.w and 0 <= y < self.h):
            return
        if a >= 255:
            self.set(x, y, rgb)
            return
        i = self._idx(x, y)
        for c in range(3):
            self.pix[i + c] = (rgb[c] * a + self.pix[i + c] * (255 - a)) // 255

    def blit_alpha(self, x0, y0, w, h, alpha, rgb):
        for by in range(h):
            yy = y0 + by
            if yy < 0 or yy >= self.h:
                continue
            for bx in range(w):
                a = alpha[by * w + bx]
                if a:
                    self.blend(x0 + bx, yy, rgb, a)

    def disc(self, cx, cy, r, rgb):
        for yy in range(cy - r, cy + r + 1):
            dy = yy - cy
            dx = int((r * r - dy * dy) ** 0.5) if r * r - dy * dy >= 0 else 0
            self.rect(cx - dx, yy, 2 * dx + 1, 1, rgb)

    def ring(self, cx, cy, r, rgb, t=2):
        for yy in range(cy - r - t, cy + r + t + 1):
            for xx in range(cx - r - t, cx + r + t + 1):
                d = ((xx - cx) ** 2 + (yy - cy) ** 2) ** 0.5
                if abs(d - r) <= t / 2.0:
                    self.set(xx, yy, rgb)

    def hline(self, x0, x1, y, rgb, t=1):
        self.rect(x0, y - t // 2, x1 - x0, t, rgb)

    def vline(self, x, y0, y1, rgb, t=1):
        self.rect(x - t // 2, y0, t, y1 - y0, rgb)

    def line(self, x0, y0, x1, y1, rgb, t=1):
        dx, dy = x1 - x0, y1 - y0
        steps = max(abs(dx), abs(dy), 1)
        for s in range(steps + 1):
            x = x0 + dx * s // steps
            y = y0 + dy * s // steps
            self.rect(x - t // 2, y - t // 2, t, t, rgb)

    def poly(self, pts, rgb):
        """Scanline fill of a polygon (even-odd)."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        for yy in range(max(0, min(ys)), min(self.h, max(ys) + 1)):
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    xs.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.rect(int(xs[k]), yy, max(1, int(xs[k + 1]) - int(xs[k])), 1, rgb)

    def frame(self, x, y, w, h, rgb, t=1):
        self.rect(x, y, w, t, rgb)
        self.rect(x, y + h - t, w, t, rgb)
        self.rect(x, y, t, h, rgb)
        self.rect(x + w - t, y, t, h, rgb)

# ---------------------------------------------------------------- text
REG = Font(FONT_REG)
BOLD = Font(FONT_BOLD)

def text_width(font, text, px):
    return font.text_width(text, px)

def draw_text(cv, font, px, x, y, text, rgb, tracking=0):
    """Draw text; y is the top of the em box. Returns width drawn."""
    cur = x
    scale = px / font.upem
    for ch in text:
        if ch == " ":
            cur += font.advance(font.glyph_id(" ")) * scale + tracking
            continue
        w, h, alpha = font.rasterize(ch, px)
        ox = font.glyph_origin(ch, px)
        # bitmap top = baseline - ascent; place so em top aligns with y.
        asc = font.upem * scale  # approx: glyph bitmap already offset by its own bbox
        # rasterize() bitmap spans the glyph bbox; its top is at maxy.
        # Recompute top offset: bitmap y=0 corresponds to maxy in font units.
        contours = font._outline(font.glyph_id(ch))
        segs = font._flatten(contours)
        if segs:
            maxy = max(max(s[1], s[3]) for s in segs) * scale
            top = y + int(round(px - maxy))
        else:
            top = y
        cv.blit_alpha(int(round(cur + ox)), top, w, h, alpha, rgb)
        cur += font.advance(font.glyph_id(ch)) * scale + tracking
    return cur - x

def text_height(px):
    return px

def wrap(font, px, text, max_w):
    words = text.split(" ")
    lines, cur = [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if text_width(font, trial, px) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines

def draw_para(cv, font, px, x, y, text, rgb, max_w, leading=None):
    lead = leading or int(px * 1.25)
    lines = wrap(font, px, text, max_w)
    for i, ln in enumerate(lines):
        draw_text(cv, font, px, x, y + i * lead, ln, rgb)
    return len(lines) * lead

def fit_text(font, text, px, max_w):
    while px > 8 and text_width(font, text, px) > max_w:
        px -= 1
    return px

# ---------------------------------------------------------------- PNG
def encode_png(cv):
    w, h = cv.w, cv.h
    raw = bytearray()
    prev = bytearray(w * 3)
    for yy in range(h):
        row = cv.pix[yy * w * 3:(yy + 1) * w * 3]
        # choose filter: None vs Up by sum of |signed byte|
        def score(filt):
            if filt == 0:
                s = 0
                for b in row:
                    s += abs(b - 128)
                return s
            s = 0
            for i in range(len(row)):
                d = (row[i] - prev[i]) & 0xFF
                s += abs(d - 128) if d >= 128 else d
                if d >= 128:
                    s += 0
            return s
        # simpler deterministic choice: Up if it reduces byte magnitude
        up_cost = 0
        none_cost = 0
        for i in range(len(row)):
            d = (row[i] - prev[i]) & 0xFF
            up_cost += d if d < 128 else 256 - d
            none_cost += row[i] if row[i] < 128 else 256 - row[i]
        if up_cost < none_cost:
            raw.append(2)
            raw.extend(bytes((row[i] - prev[i]) & 0xFF for i in range(len(row))))
        else:
            raw.append(0)
            raw.extend(row)
        prev = bytearray(row)
    comp = zlib.compress(bytes(raw), 9)
    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    return png

# ---------------------------------------------------------------- the news
# Every item is dated Friday 4 December 2026 (publication / confirmation date),
# with the wire or official source named. Older items are excluded in DATE CHECK.
HEADLINES = [
    dict(n=1, region="Middle East", field="Energy", status="REPORTED",
         scene="sea", chip="3 TANKERS - MINES",
         title="THREE TANKERS HIT BY MINES IN THE STRAIT OF HORMUZ",
         body=("Iran's Revolutionary Guard Navy says three tankers struck mines in the "
               "strait, causing fires and explosions."),
         why="WHY IT MATTERS: A fifth of world oil passes through Hormuz - mines there "
             "lift fuel prices everywhere.",
         source="Source: AP"),
    dict(n=2, region="Russia", field="Nuclear", status="OFFICIAL",
         scene="nuclear", chip="5 DEAD - NO LEAK",
         title="BLAST AT RUSSIA'S MAIN NUCLEAR CENTRE KILLS FIVE",
         body=("An explosion and fire at the Federal Nuclear Centre in Sarov killed five "
               "staff; officials say radiation is normal."),
         why="WHY IT MATTERS: A blast inside Russia's nuclear weapons labs raises safety "
             "questions, even with no leak.",
         source="Source: AP / Reuters"),
    dict(n=3, region="India", field="Finance", status="OFFICIAL",
         scene="bank", chip="6.00% - +50 BPS",
         title="INDIA'S CENTRAL BANK HIKES RATES BY 50 POINTS TO 6%",
         body=("The Reserve Bank of India raised its repo rate to 6.00%, its biggest single "
               "hike since September 2022."),
         why="WHY IT MATTERS: A jumbo hike in a huge economy ripples through borrowing "
             "costs across Asia.",
         source="Source: RBI / Reuters"),
]

CARDS = [
    dict(n=4, region="Middle East", field="Conflict", status="REPORTED",
         scene="strike", chip="4 OFFICERS KILLED",
         title="HOUTHI STRIKE KILLS SYRIA'S NAVY CHIEF IN SAUDI ARABIA",
         body="Strike on a Saudi base killed Syria's navy chief and three officers.",
         source="AP"),
    dict(n=5, region="Europe", field="Disinformation", status="REPORTED",
         scene="fake", chip="DENOUNCED AS FAKE",
         title="KREMLIN AIRS 'FAKE' MACRON-BURNHAM CALL",
         body="Moscow aired a fake UK-France leaders' transcript, both capitals say.",
         source="AP / BBC"),
    dict(n=6, region="United States", field="Semiconductors", status="REPORTED",
         scene="chip", chip="NVDA -0.8%",
         title="NVIDIA CHIEF GRILLED IN SENATE OVER CHINA CHIPS",
         body="Huang faced senators on China chip smuggling; shares fell.",
         source="AP / Reuters"),
    dict(n=7, region="United States", field="Energy", status="OFFICIAL",
         scene="pipe", chip="KEYSTONE XL BACK",
         title="TRUMP SIGNS PERMITTING OVERHAUL, PUSHES KEYSTONE XL",
         body="Trump signed a permitting bill and promoted the Keystone XL pipeline.",
         source="Reuters"),
    dict(n=8, region="Global", field="Climate", status="OFFICIAL",
         scene="ship", chip="NO DEAL",
         title="UN SHIPPING TALKS END WITH NO CARBON PRICE DEAL",
         body="IMO talks in London ended with no shipping carbon price deal.",
         source="Reuters"),
    dict(n=9, region="Middle East", field="Diplomacy", status="REPORTED",
         scene="flag", chip="500 IN 60 DAYS",
         title="500 TROOPS COULD DEPLOY TO GAZA WITHIN 60 DAYS",
         body="A US general outlined a Gaza force; 500 troops could arrive in 60 days.",
         source="PBS / AP"),
    dict(n=10, region="Global", field="Crypto", status="REPORTED",
         scene="coin", chip="BTC -12.3%",
         title="CRYPTO MARKET VALUE FALLS BELOW $2 TRILLION",
         body="Bitcoin slid 12.3% to $51,946; crypto fell below $2 trillion.",
         source="Reuters"),
    dict(n=11, region="Southeast Asia", field="Politics", status="REPORTED",
         scene="court", chip="ON TRIAL",
         title="DUTERTE BLASTS 'PERSECUTION' AT IMPEACHMENT TRIAL",
         body="Duterte testified at her trial and called the case persecution.",
         source="Reuters"),
    dict(n=12, region="Southeast Asia", field="Conflict", status="OFFICIAL",
         scene="crowd", chip="62 DEAD",
         title="DEATH TOLL HITS 62 IN PAPUA UNREST",
         body="Police say 62 died in unrest in Indonesia's Papua region.",
         source="AP"),
    dict(n=13, region="United States", field="Space", status="OFFICIAL",
         scene="space", chip="3,228 KM",
         title="EUROPA CLIPPER SWINGS PAST EARTH TO JUPITER",
         body="Clipper completed its Earth flyby, calibrating instruments for 2030.",
         source="NASA / AP"),
]

BRIEFS = [
    (14, "United States", "Markets", "WALL STREET", "Dow ends seven-day rally; S&P +0.06%, Nasdaq +0.34% (Thu)", "Zacks"),
    (15, "United States", "Cybersecurity", "DOORDASH", "AI-assisted breach exposes customer contact, delivery data", "Reuters"),
    (16, "Global", "Technology", "BIG TECH", "OpenAI, Google, Apple warn AI threatens encryption", "Reuters"),
    (17, "United States", "Politics", "WASHINGTON", "Trump issues 63 pardons and commutations", "CBS"),
    (18, "United States", "Law", "WASHINGTON", "Rep. Al Green files impeachment articles over Iran war", "AP"),
    (19, "United States", "Law", "NEW YORK", "Kushner sues author, publisher over 'Princes and Thieves'", "AP"),
    (20, "Europe", "Technology", "BRUSSELS", "European Commission IT outage idles thousands of staff", "Reuters"),
    (21, "Europe", "Diplomacy", "BERLIN", "Germany summons Russia's ambassador over Kyiv attack", "Reuters"),
    (22, "Europe", "Energy", "BUDAPEST", "Hungary reassesses Russian-backed Paks nuclear project", "Reuters"),
    (23, "United Kingdom", "Security", "LONDON", "Three charged over bid to enter Sheffield Forgemasters plant", "AP"),
    (24, "India", "Politics", "NEW DELHI", "Parliament passes delimitation, women's reservation bills", "Indian Express"),
    (25, "India", "Business", "BENGALURU", "Flipkart names Rohit Bhagat as new CEO", "Reuters"),
    (26, "South Asia", "Trade", "ISLAMABAD", "Pakistan seeks offers for 1.5 million tonnes of wheat", "Reuters"),
    (27, "India", "Environment", "MAHARASHTRA", "Four tigers found dead in a wildlife sanctuary", "Indian Express"),
    (28, "Middle East", "Shipping", "FUJAIRAH", "Tanker catches fire off UAE coast, crew injured", "Reuters"),
    (29, "Global", "Diplomacy", "UNITED NATIONS", "No deal yet on next secretary-general as Dec. 31 nears", "AP"),
    (30, "Global", "Wealth", "WORLD", "Billionaires pass 3,000 as wealth nears $20 trillion", "AP"),
    (31, "Latin America", "Economy", "SAN SALVADOR", "El Salvador's economy takes off after gang crackdown", "AP"),
    (32, "Latin America", "Culture", "PARIS", "Remains of six from Paris 'human zoo' head home", "AP"),
    (33, "Global", "Energy", "WASHINGTON", "US-backed deal for Lukoil assets may take a year", "AP"),
    (34, "Africa", "Transport", "TUNIS", "Tunisia to expand main airport to 18.5m passengers a year", "Reuters"),
    (35, "Europe", "Migration", "CRETE", "Greece, Europe urged to help migrants after Crete surge", "Reuters"),
    (36, "United States", "Weather", "NEVADA", "Winter storm dumps 25-40 inches of snow in Nevada", "NWS"),
    (37, "United States", "Sport", "KANSAS CITY", "Chiefs 17, Rams 10 on Thursday night", "AP"),
    (38, "United States", "Sport", "LOS ANGELES", "Doncic's 45-point triple-double lifts Lakers 129-123", "AP"),
]

STATS = [
    ("3", "TANKERS HIT IN HORMUZ"),
    ("5", "KILLED AT SAROV CENTRE"),
    ("62", "DEAD IN PAPUA UNREST"),
    ("6.00%", "INDIA'S NEW REPO RATE"),
    ("-12.3%", "BITCOIN IN A DAY"),
    ("3,000+", "BILLIONAIRES WORLDWIDE"),
]

TIMELINE = [
    ("04:30 GMT", "RBI lifts repo to 6.00%"),
    ("08:46 ET", "Snow warning: 25-40 in"),
    ("10:00 ET", "RBI governor defends hike"),
    ("12:00 GMT", "IMO talks end, no deal"),
    ("14:31 UTC", "Wall St slides midday"),
    ("22:12", "Clipper flyby confirmed"),
]

EXCLUDED = [
    "Thu 3 Dec: Denver's first snow (2nd-latest since 1882)",
    "Thu 3 Dec: German power peak 994.19 euros/MWh",
    "Sun 29 Nov: 134 medicines launched to the ISS",
    "Mon 16 Nov: Handala email claimed US prison theft",
    "Tue 1 Dec: Cygnus XL berths with the ISS",
]
NOT_YET = [
    "Sat 5 Dec: Big Ten final, Indiana-UCLA",
    "Sat 5 Dec: snow hits Wyoming, Colorado",
    "Mon 14 Dec: Forgemasters suspects in court",
    "Feb 2027: next RBI meeting",
]

ALL_STORIES = HEADLINES + CARDS + [
    dict(n=n, region=r, field=f) for (n, r, f, p, t, s) in BRIEFS
]
REGIONS = []
for s in ALL_STORIES:
    if s["region"] not in REGIONS:
        REGIONS.append(s["region"])
FIELDS = sorted({s["field"] for s in ALL_STORIES})
REGION_COUNTS = {r: sum(1 for s in ALL_STORIES if s["region"] == r) for r in REGIONS}
TOTAL = len(ALL_STORIES)
PINS = [  # (story n, lon, lat)
    (1, 56, 26), (2, 43, 54), (3, 72, 19), (4, 45, 18), (5, 2, 48),
    (6, -77, 38), (7, -104, 48), (8, 0, 51), (9, 34, 31), (10, -74, 40),
    (11, 121, 14), (12, 141, -4), (13, -80, 28),
]
LAND = [  # rough continent rectangles (lon_min, lon_max, lat_min, lat_max)
    (-168, -95, 60, 72), (-165, -55, 48, 60), (-125, -66, 25, 49),
    (-118, -86, 14, 32), (-80, -35, -55, 10), (-10, 40, 36, 70),
    (-17, 35, 5, 35), (10, 50, -35, 5), (40, 180, 50, 75),
    (40, 135, 35, 50), (60, 140, 5, 35), (95, 110, 5, 28),
    (113, 154, -40, -10),
]
REGION_COLORS = {
    "Middle East": (179, 32, 44), "Russia": (90, 60, 120),
    "United States": (20, 60, 120), "India": (200, 110, 20),
    "Southeast Asia": (0, 120, 90), "Europe": (40, 90, 160),
    "United Kingdom": (120, 40, 90), "South Asia": (180, 140, 0),
    "Africa": (140, 90, 30), "Latin America": (0, 130, 130),
    "Global": (90, 86, 78),
}

# ---------------------------------------------------------------- scenes
def draw_scene(cv, kind, x, y, w, h):
    if kind == "sea":
        cv.rect(x, y, w, h, (28, 80, 120))
        cv.disc(x + int(w * 0.78), y + 14, 9, (250, 200, 90))
        cv.rect(x, y + int(h * 0.62), w, h - int(h * 0.62), (16, 55, 95))
        for i in range(3):
            cv.hline(x + 6, x + w - 6, y + int(h * 0.68) + i * 5, (220, 235, 245), 2)
        cv.rect(x + int(w * 0.2), y + int(h * 0.42), int(w * 0.55), int(h * 0.16), (30, 30, 34))
        cv.rect(x + int(w * 0.62), y + int(h * 0.26), int(w * 0.12), int(h * 0.18), (30, 30, 34))
        cv.disc(x + int(w * 0.68), y + int(h * 0.2), 5, (120, 120, 120))
        cv.disc(x + int(w * 0.74), y + int(h * 0.14), 4, (150, 150, 150))
    elif kind == "nuclear":
        cv.rect(x, y, w, h, (200, 205, 210))
        cv.poly([(x + int(w * 0.14), y + h), (x + int(w * 0.20), y + int(h * 0.18)),
                 (x + int(w * 0.34), y + int(h * 0.18)), (x + int(w * 0.40), y + h)], (120, 125, 130))
        cv.poly([(x + int(w * 0.52), y + h), (x + int(w * 0.58), y + int(h * 0.18)),
                 (x + int(w * 0.72), y + int(h * 0.18)), (x + int(w * 0.78), y + h)], (100, 105, 110))
        cv.rect(x + int(w * 0.14), y + int(h * 0.55), int(w * 0.26), 5, (179, 32, 44))
        cv.rect(x + int(w * 0.52), y + int(h * 0.55), int(w * 0.26), 5, (179, 32, 44))
        cv.disc(x + int(w * 0.27), y + int(h * 0.12), 6, (240, 240, 240))
        cv.disc(x + int(w * 0.65), y + int(h * 0.10), 6, (240, 240, 240))
        cv.rect(x, y + h - 6, w, 6, (70, 75, 80))
    elif kind == "bank":
        cv.rect(x, y, w, h, NAVY)
        cv.poly([(x + int(w * 0.1), y + int(h * 0.34)), (x + int(w * 0.5), y + int(h * 0.08)),
                 (x + int(w * 0.9), y + int(h * 0.34))], (247, 243, 234))
        for i in range(4):
            cx = x + int(w * (0.18 + i * 0.21))
            cv.rect(cx, y + int(h * 0.38), 10, int(h * 0.42), (247, 243, 234))
        cv.rect(x + int(w * 0.08), y + int(h * 0.80), int(w * 0.84), 6, (247, 243, 234))
        cv.poly([(x + int(w * 0.62), y + int(h * 0.55)), (x + int(w * 0.78), y + int(h * 0.30)),
                 (x + int(w * 0.86), y + int(h * 0.38)), (x + int(w * 0.78), y + int(h * 0.42)),
                 (x + int(w * 0.70), y + int(h * 0.34))], (220, 60, 50))
    elif kind == "strike":
        cv.rect(x, y, w, h, (40, 36, 34))
        cx, cy = x + w // 2, y + h // 2
        for r, col in ((26, (240, 120, 30)), (18, (250, 180, 60)), (10, (255, 230, 120))):
            cv.disc(cx, cy, r, col)
        cv.disc(x + int(w * 0.2), y + int(h * 0.25), 5, (150, 150, 150))
        cv.disc(x + int(w * 0.82), y + int(h * 0.2), 4, (150, 150, 150))
        cv.rect(x, y + h - 8, w, 8, (20, 20, 20))
    elif kind == "fake":
        cv.rect(x, y, w, h, (235, 230, 220))
        cv.rect(x + int(w * 0.1), y + int(h * 0.12), int(w * 0.62), int(h * 0.5), WHITE)
        cv.poly([(x + int(w * 0.18), y + int(h * 0.62)), (x + int(w * 0.30), y + int(h * 0.62)),
                 (x + int(w * 0.18), y + int(h * 0.82))], WHITE)
        for i in range(3):
            cv.rect(x + int(w * 0.16), y + int(h * 0.2) + i * 9, int(w * 0.5), 3, (120, 120, 120))
        cx, cy = x + int(w * 0.84), y + int(h * 0.68)
        cv.line(cx - 10, cy - 10, cx + 10, cy + 10, RED, 5)
        cv.line(cx - 10, cy + 10, cx + 10, cy - 10, RED, 5)
    elif kind == "chip":
        cv.rect(x, y, w, h, (24, 28, 40))
        cx, cy = x + w // 2, y + h // 2
        cv.rect(cx - 16, cy - 16, 32, 32, (0, 120, 90))
        cv.rect(cx - 10, cy - 10, 20, 20, (20, 60, 50))
        for i in range(4):
            cv.rect(cx - 16 + i * 9, cy - 22, 3, 6, (0, 120, 90))
            cv.rect(cx - 16 + i * 9, cy + 16, 3, 6, (0, 120, 90))
            cv.rect(cx - 22, cy - 16 + i * 9, 6, 3, (0, 120, 90))
            cv.rect(cx + 16, cy - 16 + i * 9, 6, 3, (0, 120, 90))
        cv.line(x + 4, y + 4, cx - 20, cy - 20, (0, 120, 90), 1)
    elif kind == "pipe":
        cv.rect(x, y, w, h, (210, 220, 225))
        cv.rect(x, y + int(h * 0.45), w, int(h * 0.22), (90, 95, 100))
        cv.rect(x + int(w * 0.3), y + int(h * 0.40), 8, int(h * 0.32), (60, 65, 70))
        cv.rect(x + int(w * 0.65), y + int(h * 0.40), 8, int(h * 0.32), (60, 65, 70))
        cv.ring(x + int(w * 0.48), y + int(h * 0.3), 9, (179, 32, 44), 3)
        cv.rect(x, y + h - 8, w, 8, (70, 75, 80))
    elif kind == "ship":
        cv.rect(x, y, w, h, (30, 90, 130))
        cv.disc(x + int(w * 0.5), y + int(h * 0.42), 22, (120, 180, 110))
        cv.vline(x + int(w * 0.5), y + int(h * 0.42) - 22, y + int(h * 0.42) + 22, (60, 120, 80), 1)
        cv.hline(x + int(w * 0.5) - 22, x + int(w * 0.5) + 22, y + int(h * 0.42), (60, 120, 80), 1)
        cv.rect(x, y + int(h * 0.68), w, h - int(h * 0.68), (16, 55, 95))
        cv.poly([(x + int(w * 0.2), y + int(h * 0.62)), (x + int(w * 0.8), y + int(h * 0.62)),
                 (x + int(w * 0.72), y + int(h * 0.78)), (x + int(w * 0.28), y + int(h * 0.78))], (30, 30, 34))
        cv.rect(x + int(w * 0.46), y + int(h * 0.38), 4, int(h * 0.24), (30, 30, 34))
    elif kind == "flag":
        cv.rect(x, y, w, h, (220, 200, 150))
        cv.poly([(x + int(w * 0.15), y + h), (x + int(w * 0.32), y + int(h * 0.35)),
                 (x + int(w * 0.49), y + h)], (200, 170, 120))
        cv.poly([(x + int(w * 0.55), y + h), (x + int(w * 0.72), y + int(h * 0.35)),
                 (x + int(w * 0.89), y + h)], (180, 150, 100))
        cv.vline(x + int(w * 0.5), y + int(h * 0.1), y + int(h * 0.75), (60, 60, 60), 3)
        cv.rect(x + int(w * 0.5), y + int(h * 0.1), int(w * 0.28), int(h * 0.2), (179, 32, 44))
    elif kind == "coin":
        cv.rect(x, y, w, h, (24, 28, 40))
        cv.disc(x + int(w * 0.4), y + h // 2, 20, (220, 170, 40))
        cv.ring(x + int(w * 0.4), y + h // 2, 20, (180, 130, 20), 2)
        draw_text(cv, BOLD, 26, x + int(w * 0.4) - 8, y + h // 2 - 13, "B", (120, 85, 10))
        cv.poly([(x + int(w * 0.72), y + int(h * 0.25)), (x + int(w * 0.80), y + int(h * 0.25)),
                 (x + int(w * 0.80), y + int(h * 0.55)), (x + int(w * 0.88), y + int(h * 0.55)),
                 (x + int(w * 0.80), y + int(h * 0.78)), (x + int(w * 0.72), y + int(h * 0.55)),
                 (x + int(w * 0.72), y + int(h * 0.38))], (220, 60, 50))
    elif kind == "court":
        cv.rect(x, y, w, h, (90, 70, 60))
        for i in range(3):
            cx = x + int(w * (0.22 + i * 0.28))
            cv.rect(cx, y + int(h * 0.2), 8, int(h * 0.55), (240, 235, 225))
        cv.rect(x + int(w * 0.1), y + int(h * 0.14), int(w * 0.8), 6, (240, 235, 225))
        cv.rect(x + int(w * 0.1), y + int(h * 0.76), int(w * 0.8), 6, (240, 235, 225))
    elif kind == "crowd":
        cv.rect(x, y, w, h, (70, 75, 85))
        for i in range(8):
            cx = x + 8 + (i % 4) * int(w * 0.24)
            cy = y + int(h * 0.35) + (i // 4) * int(h * 0.3)
            cv.disc(cx, cy, 6, (230, 225, 215))
            cv.rect(cx - 7, cy + 7, 14, int(h * 0.25), (200, 60, 50) if i % 3 == 0 else (240, 235, 225))
        cv.rect(x + int(w * 0.55), y + int(h * 0.12), int(w * 0.35), int(h * 0.16), WHITE)
    elif kind == "space":
        cv.rect(x, y, w, h, (12, 16, 34))
        for (sx, sy, r) in ((0.15, 0.2, 1), (0.3, 0.1, 1), (0.85, 0.15, 2), (0.7, 0.3, 1),
                            (0.1, 0.6, 1), (0.9, 0.55, 1), (0.55, 0.12, 1), (0.25, 0.75, 2)):
            cv.disc(x + int(w * sx), y + int(h * sy), r, WHITE)
        cv.disc(x + int(w * 0.38), y + int(h * 0.55), 16, (200, 140, 60))
        cv.line(x + int(w * 0.2), y + int(h * 0.62), x + int(w * 0.56), y + int(h * 0.48), (220, 220, 220), 2)
        cv.poly([(x + int(w * 0.78), y + int(h * 0.3)), (x + int(w * 0.86), y + int(h * 0.38)),
                 (x + int(w * 0.78), y + int(h * 0.46)), (x + int(w * 0.72), y + int(h * 0.38))], (200, 200, 200))

def chip_label(cv, x, y, text, fg=WHITE, bg=RED, px=11):
    w = int(text_width(BOLD, text, px)) + 12
    cv.rect(x, y, w, px + 6, bg)
    draw_text(cv, BOLD, px, x + 6, y + 3, text, fg)
    return w

def status_chip(cv, x, y, status, px=9):
    bg = {"OFFICIAL": (0, 110, 70), "REPORTED": (20, 60, 120),
          "CLAIM": (180, 120, 0), "CONFIRMED": (90, 60, 120)}[status]
    return chip_label(cv, x, y, status, WHITE, bg, px)
# ---------------------------------------------------------------- layout
FIELD_SHORT = {"Semiconductors": "CHIPS", "Disinformation": "DISINFO"}
REGION_SHORT = {"Middle East": "MIDEAST", "Russia": "RUSSIA", "United States": "USA",
                "India": "INDIA", "Southeast Asia": "SE ASIA", "Europe": "EUROPE",
                "United Kingdom": "UK", "South Asia": "S ASIA", "Africa": "AFRICA",
                "Latin America": "LATAM", "Global": "GLOBAL"}

def wrap_mixed(tokens, max_w, px, max_lines=2):
    """Wrap tokens [(word, font, color)] into up to max_lines lines; returns lines."""
    words = []
    for text, font, color in tokens:
        for wd in text.split(" "):
            words.append((wd, font, color))
    space_w = lambda f: f.text_width(" ", px)
    lines, cur, cur_w = [], [], 0.0
    for wd, font, color in words:
        ww = font.text_width(wd, px)
        add = ww if not cur else ww + space_w(font)
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = [(wd, font, color)], ww
            if len(lines) == max_lines:
                break
        else:
            cur.append((wd, font, color))
            cur_w += add
    else:
        if cur:
            lines.append(cur)
    return lines[:max_lines]

def draw_mixed(cv, tokens, x, y, max_w, px, leading, max_lines=2):
    """Draw wrapped tokens; returns the lines drawn (so callers can check fit)."""
    lines = wrap_mixed(tokens, max_w, px, max_lines)
    space_w = lambda f: f.text_width(" ", px)
    for i, ln in enumerate(lines):
        cx = x
        for j, (wd, font, color) in enumerate(ln):
            if j:
                cx += space_w(font)
            draw_text(cv, font, px, int(round(cx)), y + i * leading, wd, color)
            cx += font.text_width(wd, px)
    return lines

def render():
    cv = Canvas(W, H, PAPER)
    M = 24
    # 1. top black bar
    cv.rect(0, 0, W, 32, NAVY)
    draw_text(cv, BOLD, 14, M, 9, "THE WORLD IN ONE DAY", WHITE)
    right = "%d DATED STORIES  -  %d REGIONS  -  %d FIELDS  -  ALL FROM FRI 4 DEC 2026" % (
        TOTAL, len(REGIONS), len(FIELDS))
    draw_text(cv, BOLD, 12, W - M - int(text_width(BOLD, right, 12)), 10, right, (220, 210, 180))
    # 2. date title
    draw_text(cv, BOLD, 34, M, 40, "FRIDAY 4 DECEMBER 2026", INK)
    draw_text(cv, BOLD, 13, W - M - int(text_width(BOLD, "THE DAY THE WORLD MOVED", 13)),
              52, "THE DAY THE WORLD MOVED", RED)
    # 3. red summary line
    summ = "Hormuz mined: 3 tankers hit  -  Sarov blast kills 5  -  India hikes rates to 6.00%"
    draw_text(cv, BOLD, 13, M, 80, summ, RED)
    # 4. stats band
    y = 98
    cell_w = (W - 2 * M) // len(STATS)
    for i, (num, lab) in enumerate(STATS):
        cx = M + i * cell_w
        if i:
            cv.vline(cx, y, y + 38, (200, 192, 175), 1)
        draw_text(cv, BOLD, 24, cx + 8, y, num, RED)
        draw_text(cv, BOLD, 9, cx + 8, y + 27, lab, INK)
    cv.hline(M, W - M, y + 42, (200, 192, 175), 1)
    # 5. region bar (min widths for labels, rest split by story count)
    y = 148
    total_w = W - 2 * M
    labels = {r: "%s %d" % (REGION_SHORT[r], REGION_COUNTS[r]) for r in REGIONS}
    mins = {r: int(text_width(BOLD, labels[r], 8)) + 8 for r in REGIONS}
    rest = total_w - sum(mins.values())
    segs = {r: mins[r] + int(rest * REGION_COUNTS[r] / TOTAL) for r in REGIONS}
    rx = M
    for r in REGIONS:
        cv.rect(rx, y, segs[r] - 1, 16, REGION_COLORS[r])
        draw_text(cv, BOLD, 8, rx + 3, y + 4, labels[r], WHITE)
        rx += segs[r]
    # 6. UTC timeline
    y = 170
    draw_text(cv, BOLD, 9, M, y, "UTC TIMELINE", GREY)
    tx = M + 86
    for t, what in TIMELINE:
        s = "%s %s" % (t, what)
        sw = int(text_width(REG, s, 9)) + 14
        if tx + sw > W - M:
            break
        draw_text(cv, REG, 9, tx, y, s, INK)
        tx += sw
    cv.hline(M, W - M, y + 13, (200, 192, 175), 1)
    # 7. headlines
    col_w = (W - 2 * M - 2 * 12) // 3
    hy = 190
    for i, st in enumerate(HEADLINES):
        hx = M + i * (col_w + 12)
        draw_scene(cv, st["scene"], hx, hy, col_w, 72)
        chip_label(cv, hx + 6, hy + 72 - 20, st["chip"])
        cv.disc(hx + 13, hy + 86, 11, RED)
        draw_text(cv, BOLD, 13, hx + 9, hy + 80, str(st["n"]), WHITE)
        tag = "%s  -  %s" % (st["region"].upper(), st["field"].upper())
        tw = text_width(BOLD, tag, 10)
        draw_text(cv, BOLD, 10, hx + 30, hy + 84, tag, RED)
        status_chip(cv, hx + 30 + int(tw) + 8, hy + 82, st["status"])
        ty = hy + 102
        for ln in wrap(BOLD, 16, st["title"], col_w)[:2]:
            draw_text(cv, BOLD, 16, hx, ty, ln, INK)
            ty += 19
        ty += 2
        for ln in wrap(REG, 12, st["body"], col_w)[:2]:
            draw_text(cv, REG, 12, hx, ty, ln, INK)
            ty += 14
        ty += 2
        for ln in wrap(BOLD, 11, st["why"], col_w)[:2]:
            draw_text(cv, BOLD, 11, hx, ty, ln, RED)
            ty += 13
        draw_text(cv, REG, 10, hx, ty + 2, st["source"], GREY)
        if i < 2:
            cv.vline(hx + col_w + 6, hy, hy + 216, (210, 203, 188), 1)
    # 8. cards: two rows of five
    card_w = (W - 2 * M - 4 * 8) // 5
    for row in range(2):
        cy = 410 + row * 108
        for col in range(5):
            st = CARDS[row * 5 + col]
            cx = M + col * (card_w + 8)
            draw_scene(cv, st["scene"], cx, cy, card_w, 26)
            chip_label(cv, cx + 4, cy + 26 - 17, st["chip"], px=9)
            sw = int(text_width(BOLD, st["status"], 8)) + 12
            status_chip(cv, cx + card_w - sw - 4, cy + 4, st["status"], px=8)
            cv.disc(cx + 11, cy + 36, 9, RED)
            draw_text(cv, BOLD, 11, cx + 8, cy + 31, str(st["n"]), WHITE)
            tag = "%s - %s" % (st["region"].upper(),
                               FIELD_SHORT.get(st["field"], st["field"]).upper())
            draw_text(cv, BOLD, 9, cx + 24, cy + 33, tag, RED)
            ty = cy + 48
            for ln in wrap(BOLD, 12, st["title"], card_w)[:2]:
                draw_text(cv, BOLD, 12, cx, ty, ln, INK)
                ty += 14
            for ln in wrap(REG, 10, st["body"], card_w)[:2]:
                draw_text(cv, REG, 10, cx, ty, ln, INK)
                ty += 12
            draw_text(cv, REG, 9, cx, cy + 98, "Source: " + st["source"], GREY)
    # 9. map + briefs
    my = 634
    draw_text(cv, BOLD, 13, M, my, "WHERE IT HAPPENED", INK)
    draw_text(cv, REG, 10, M, my + 16, "Pins 1-13 match the stories above.", GREY)
    map_x, map_y, map_w, map_h = M, my + 34, 292, 150
    cv.frame(map_x, map_y, map_w, map_h, (200, 192, 175), 1)
    for gx in range(58):
        for gy in range(30):
            lon = -180 + (gx + 0.5) * 360 / 58
            lat = 75 - (gy + 0.5) * 130 / 30
            if any(lo0 <= lon <= lo1 and la0 <= lat <= la1 for (lo0, lo1, la0, la1) in LAND):
                if (gx * 7 + gy * 13) % 11 == 0:
                    continue
                cv.disc(map_x + 4 + int(gx * (map_w - 8) / 58),
                        map_y + 4 + int(gy * (map_h - 8) / 30), 1, (90, 110, 130))
    for (n, lon, lat) in PINS:
        px = map_x + 4 + int((lon + 180) / 360 * (map_w - 8))
        py = map_y + 4 + int((75 - lat) / 130 * (map_h - 8))
        cv.disc(px, py, 7, RED)
        draw_text(cv, BOLD, 9, px - 3, py - 5, str(n), WHITE)
    ly = map_y + map_h + 10
    draw_text(cv, BOLD, 10, M, ly, "HOW SURE", INK)
    for i, (k, v) in enumerate([("OFFICIAL", "official record"), ("REPORTED", "wire agency"),
                                ("CLAIM", "single-source claim"), ("CONFIRMED", "two sources")]):
        yy = ly + 14 + i * 13
        cv.rect(M, yy, 8, 8, {"OFFICIAL": (0, 110, 70), "REPORTED": (20, 60, 120),
                              "CLAIM": (180, 120, 0), "CONFIRMED": (90, 60, 120)}[k])
        draw_text(cv, REG, 10, M + 12, yy - 1, "%s = %s" % (k, v), INK)
    draw_text(cv, REG, 10, M, ly + 70, "Map: code-drawn dots, not to scale.", GREY)
    # briefs: three columns, mixed bold head + regular text, 2 lines each
    bx0 = 332
    col_w = (W - M - bx0 - 20) // 3
    draw_text(cv, BOLD, 13, bx0, my, "ALSO ON 4 DECEMBER", INK)
    draw_text(cv, REG, 10, bx0, my + 16, "Every item sourced. Numbering continues from the cards.", GREY)
    per_col = [9, 8, 8]
    idx = 0
    for c in range(3):
        bx = bx0 + c * (col_w + 10)
        by = my + 34
        for _ in range(per_col[c]):
            n, region, field, place, text, src = BRIEFS[idx]
            idx += 1
            words = text.split(" ")
            while True:
                tokens = [("%d." % n, BOLD, RED), (place, BOLD, RED), ("-", REG, INK)]
                tokens += [(w, REG, INK) for w in words]
                tokens.append(("(%s)" % src, REG, GREY))
                lines = wrap_mixed(tokens, col_w, 11, 2)
                last = " ".join(wd for (wd, _, _) in lines[-1]) if lines else ""
                if ("(%s)" % src) in last or len(words) <= 4:
                    break
                words = words[:-1]
            draw_mixed(cv, tokens, bx, by, col_w, 11, 12, max_lines=2)
            by += 28
    # 10. DATE CHECK
    dy = 940
    cv.rect(M, dy, W - 2 * M, 64, (255, 240, 238))
    cv.frame(M, dy, W - 2 * M, 64, RED, 2)
    draw_text(cv, BOLD, 11, M + 8, dy + 5, "DATE CHECK - ONLY 4 DECEMBER 2026 NEWS", RED)
    ex = "EXCLUDED (older): " + "  |  ".join(EXCLUDED)
    for i, ln in enumerate(wrap(REG, 10, ex, W - 2 * M - 16)[:2]):
        draw_text(cv, REG, 10, M + 8, dy + 20 + i * 12, ln, INK)
    ny = "NOT YET HAPPENED: " + "  |  ".join(NOT_YET)
    draw_text(cv, REG, 10, M + 8, dy + 46, ny, INK)
    # 11. footer
    fy = 1010
    draw_text(cv, REG, 10, M, fy,
              "Sources: Reuters, AP, BBC, AFP, RBI, NASA, NWS, PBS, CBS, Zacks, Indian Express, The Hindu BusinessLine.",
              GREY)
    draw_text(cv, BOLD, 9, W - M - int(text_width(BOLD, "DRAWN IN CODE - NOT PHOTOGRAPHS", 9)),
              fy, "DRAWN IN CODE - NOT PHOTOGRAPHS", RED)
    return cv

def main():
    cv = render()
    png = encode_png(cv)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if out_dir:
        path = os.path.join(out_dir, "news-in-one-image-20261204.png")
        with open(path, "wb") as f:
            f.write(png)
    else:
        os.makedirs(os.path.join(BASE, "out"), exist_ok=True)
        path = os.path.join(BASE, "out", "news-in-one-image-20261204.png")
        with open(path, "wb") as f:
            f.write(png)
    # best-effort copy into repo assets for verification (never fatal in sandbox)
    try:
        os.makedirs(os.path.join(BASE, "assets"), exist_ok=True)
        with open(os.path.join(BASE, "assets", "news-in-one-image-20261204.png"), "wb") as f:
            f.write(png)
    except OSError:
        pass
    print("wrote %s (%d bytes) stories=%d regions=%d fields=%d" % (
        path, len(png), TOTAL, len(REGIONS), len(FIELDS)))

if __name__ == "__main__":
    main()
