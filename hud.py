"""Jarvis's screen: a living orb rendered frame by frame with real glow and transparency.

Each frame is drawn as light on black (Pillow), blurred into a glow, and shown on a per-pixel-alpha
layered window, so it floats over the desktop with soft edges. States:
  idle/loading  small breathing orb in the corner
  connecting    particles spin up, arcs race round
  live          the orb's surface ripples with your voice
  approval      gold pulse at the top
  error         red, with the problem written under it
"""
import ctypes, ctypes.wintypes as wt, math, random
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = r"C:\Windows\Fonts\bahnschrift.ttf"
PALETTE = {   # (main, second, third) colours per state
    "idle": ((56, 225, 255), (40, 110, 255), (150, 80, 255)),
    "loading": ((255, 180, 58), (255, 120, 40), (255, 220, 120)),
    "connecting": ((56, 225, 255), (40, 110, 255), (150, 80, 255)),
    "live": ((56, 225, 255), (60, 120, 255), (190, 90, 255)),
    "approval": ((255, 190, 60), (255, 140, 30), (255, 230, 140)),
    "reminder": ((255, 210, 90), (255, 150, 60), (120, 220, 255)),
    "offline": ((60, 255, 170), (20, 200, 140), (120, 255, 220)),
    "error": ((255, 85, 72), (255, 40, 80), (255, 150, 110)),
}

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
GWL_EXSTYLE, WS_EX_LAYERED, ULW_ALPHA = -20, 0x80000, 2


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_byte), ("fmt", ctypes.c_byte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE), wt.HDC,
                                       ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.DeleteDC.argtypes = [wt.HDC]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.GetParent.restype = wt.HWND
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]


class Layered:
    """Shows premultiplied BGRA frames on a Tk toplevel as a per-pixel-alpha window."""
    def __init__(self, root):
        root.update_idletasks()
        self.hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        try:
            root.attributes("-transparentcolor", "")   # the old colour key blocks per-pixel alpha
        except Exception:
            pass
        style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        # Turning the layered flag off and on clears any colour-key/alpha set earlier, which would refuse every frame.
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)

    def show(self, bgra, x, y):
        h, w = bgra.shape[:2]
        screen = user32.GetDC(None); mem = gdi32.CreateCompatibleDC(screen)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(mem, bmp)
        ctypes.memmove(bits, np.ascontiguousarray(bgra).ctypes.data, w * h * 4)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        ok = user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wt.POINT(x, y)), ctypes.byref(wt.SIZE(w, h)),
                                        mem, ctypes.byref(wt.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA)
        err = ctypes.GetLastError() if not ok else 0
        gdi32.SelectObject(mem, old); gdi32.DeleteObject(bmp); gdi32.DeleteDC(mem); user32.ReleaseDC(None, screen)
        return ok, err


class Orb:
    """Draws one frame of the orb for a state, a voice level (0..1) and a time."""
    def __init__(self, seed=7):
        rnd = random.Random(seed)
        self.parts = [(rnd.uniform(0, 6.283), rnd.uniform(1.12, 1.62), rnd.uniform(0.25, 1.0), rnd.uniform(0, 6.283),
                       rnd.choice((0, 1, 2))) for _ in range(110)]
        self.fonts = {}
        self.energy = 0.0          # smoothed voice level, so the orb swells and settles instead of jittering

    def font(self, px):
        px = max(9, int(px))
        if px not in self.fonts:
            self.fonts[px] = ImageFont.truetype(FONT, px)
        return self.fonts[px]

    def frame(self, size, state, level, t, title="", sub="", note=""):
        target = level if state == "live" else {"connecting": 0.35, "approval": 0.25, "error": 0.15}.get(state, 0.08)
        self.energy += (target - self.energy) * 0.25
        e = self.energy
        c1, c2, c3 = PALETTE.get(state, PALETTE["idle"])
        S = size; m = S / 2; R = S * (0.21 if S > 120 else 0.27)
        light = Image.new("RGB", (S, S)); d = ImageDraw.Draw(light)
        dim = lambda c, f: tuple(int(v * f) for v in c)
        breathe = 0.5 + 0.5 * math.sin(t * (2.2 if state == "approval" else 1.3))

        # Core: stacked soft discs, brighter with your voice.
        for i in range(7, 0, -1):
            r = R * (0.18 + 0.11 * i) * (1 + 0.12 * e)
            d.ellipse((m - r, m - r, m + r, m + r), fill=dim(c2 if i > 3 else c1, (0.05 + 0.03 * (8 - i)) * (0.7 + 0.6 * e + 0.2 * breathe)))

        # Surface: three ripple lines that bend with the voice, each its own colour and rhythm.
        speed = {"connecting": 2.4, "live": 1.6, "offline": 1.6}.get(state, 0.7)
        for k, col in enumerate((c1, c2, c3)):
            pts = []
            for j in range(120):
                a = j / 120 * 6.283
                wob = (math.sin(3 * a + t * speed * (1.1 + 0.3 * k) + k * 2.1) * 0.55 +
                       math.sin(5 * a - t * speed * (0.8 + 0.2 * k) + k) * 0.30 +
                       math.sin(8 * a + t * speed * 2.3 + k * 4) * 0.15)
                r = R * (1 + (0.04 + 0.26 * e) * wob + 0.015 * breathe)
                pts.append((m + r * math.cos(a), m + r * math.sin(a)))
            d.line(pts + pts[:1], fill=dim(col, 0.95), width=max(1, int(S / 190)), joint="curve")

        if S > 120:
            # HUD rings: ticks and racing arcs keep the Jarvis feel.
            rr = R * 1.75
            for i in range(90):
                a = math.radians(i * 4 + t * 6)
                l = 0.06 if i % 9 == 0 else 0.03
                d.line((m + rr * math.cos(a), m + rr * math.sin(a), m + rr * (1 - l) * math.cos(a), m + rr * (1 - l) * math.sin(a)),
                       fill=dim(c1, 0.55 if i % 9 == 0 else 0.18), width=1)
            spin = {"connecting": 140, "live": 40, "offline": 40, "approval": 70}.get(state, 20)
            for i in range(3):
                b = R * 1.62
                d.arc((m - b, m - b, m + b, m + b), t * spin + i * 120, t * spin + i * 120 + 38, fill=dim(c1, 0.8), width=max(1, int(S / 140)))
                b = R * 1.48
                d.arc((m - b, m - b, m + b, m + b), -t * spin * 1.6 + i * 120, -t * spin * 1.6 + i * 120 + 18, fill=dim(c3, 0.7), width=max(1, int(S / 280)))

        # Particles orbiting; they run faster and closer while connecting, scatter wider when you speak.
        orbit = {"connecting": 1.6, "live": 0.5, "offline": 0.5}.get(state, 0.25)
        for a0, rad, sp, ph, ci in self.parts:
            a = a0 + t * orbit * sp * (1 if ci != 1 else -1)
            r = R * (rad + 0.35 * e * math.sin(t * 3 + ph))
            tw = 0.4 + 0.6 * (0.5 + 0.5 * math.sin(t * 4 * sp + ph))
            p = max(1, S / 300) * (1 + sp)
            col = dim((c1, c2, c3)[ci], tw)
            d.ellipse((m + r * math.cos(a) - p, m + r * math.sin(a) - p, m + r * math.cos(a) + p, m + r * math.sin(a) + p), fill=col)

        # Glow: blur at half size (fast), then add it back on top of the sharp lines.
        small = light.resize((S // 2, S // 2), Image.BILINEAR)
        tiny = small.resize((S // 6, S // 6), Image.BILINEAR)
        glow = small.filter(ImageFilter.GaussianBlur(S / 36)).resize((S, S), Image.BILINEAR)
        halo = tiny.filter(ImageFilter.GaussianBlur(S / 36)).resize((S, S), Image.BILINEAR)
        # Add light + glow + halo in 8-bit with saturation (fast), instead of float maths on every pixel.
        from PIL import ImageChops
        bright = ImageChops.add(ImageChops.add(light, glow), ImageChops.add(glow, halo))

        # Text goes on last, crisp, with its own small glow.
        if S > 120 and (title or sub or note):
            txt = Image.new("RGB", (S, S)); td = ImageDraw.Draw(txt)
            if title:
                fs = S * 0.05
                while fs > 9 and td.textlength(title, font=self.font(fs)) > R * 1.7:
                    fs -= 1                      # long titles shrink to fit inside the orb
                td.text((m, m - S * 0.008), title, font=self.font(fs), fill=dim((235, 250, 255), 0.95), anchor="mm")
            if sub:
                td.text((m, m + S * 0.05), sub, font=self.font(S * 0.026), fill=dim(c1, 0.75), anchor="mm")
            if note:
                td.text((m, m + R * 2.05), note, font=self.font(S * 0.03), fill=(255, 235, 230), anchor="mm")
            bright = ImageChops.add(bright, ImageChops.add(txt, txt.filter(ImageFilter.GaussianBlur(S / 120))))

        img = np.asarray(bright)
        # A faint dark disc behind the orb so it stays readable on bright screens (worked out once per size).
        if getattr(self, "_shade_size", None) != S:
            yy, xx = np.ogrid[:S, :S]
            dist = np.sqrt((xx - m) ** 2 + (yy - m) ** 2) / (R * (1.95 if S > 120 else 1.5))
            self._shade = (np.clip(1 - dist, 0, 1) ** 0.6 * (150 if S > 120 else 110)).astype(np.uint8)
            self._shade_size = S
        bgra = np.empty((S, S, 4), np.uint8)
        bgra[..., 0], bgra[..., 1], bgra[..., 2] = img[..., 2], img[..., 1], img[..., 0]
        bgra[..., 3] = np.maximum(img.max(axis=2), self._shade)
        return bgra
