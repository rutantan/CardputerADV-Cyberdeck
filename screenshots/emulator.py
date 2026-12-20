# emulator.py - runs the Cyberdeck apps on a PC (CPython 3) to take screenshots for the README.
#
# Stands in for the UIFlow modules (M5, hardware, machine, esp32, network...) with fakes. The
# screen is a 240x135 Pillow image; text is drawn from the same .vlw fonts the Cardputer uses, so
# the screenshots match the device pixel for pixel (apart from built-in fonts, which are rare).
# Keys come from a script; when the app waits for a key and the script is empty, the screen is
# saved and the run stops. /flash and /sd are folders of a temporary root (see make_screenshots.py).
#
#   run(module, keys, out_png, root, function='main')

import builtins
import os
import struct
import sys
import time
import types

from PIL import Image

W, H = 240, 135
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)


class Done(BaseException):
    """Stops the app: the script is empty (or the app reset). BaseException, so the apps'
    'except Exception' handlers don't catch it."""


# ---------- clock: fixed, so the screenshots don't change from one run to the next ----------
START = time.mktime((2026, 12, 20, 14, 35, 0, 0, 0, 0)) - time.timezone   # UTC epoch seconds
_t0 = time.monotonic()


def _now():
    return START + (time.monotonic() - _t0)


TZ = time.timezone


def _patch_time():
    time.timezone = lambda *a: None               # MicroPython: sets the time zone (UIFlow)
    time.time = _now
    _gm = time.gmtime
    time.gmtime = lambda t=None: _gm(_now() if t is None else t)
    time.localtime = time.gmtime
    _mk = time.mktime
    time.mktime = lambda t: int(_mk(tuple(t)[:9] if len(t) >= 9 else tuple(t) + (0,) * (9 - len(t))) - TZ)
    time.ticks_ms = lambda: int((time.monotonic() - _t0) * 1000)
    time.ticks_us = lambda: int((time.monotonic() - _t0) * 1000000)
    time.ticks_add = lambda a, b: a + b
    time.ticks_diff = lambda a, b: a - b
    time.sleep_ms = lambda ms: time.sleep(min(ms, 20) / 1000)
    time.sleep_us = lambda us: None
    _sleep = time.sleep
    time.sleep = lambda s: _sleep(min(s, 0.02))


# ---------- /flash and /sd live in a temporary root ----------
ROOT = None
_real_open = builtins.open


def _map(path):
    if isinstance(path, str) and (path == '/' or path.startswith('/flash') or path.startswith('/sd')):
        return ROOT + path.rstrip('/') if path != '/' else ROOT
    return path


def _patch_files():
    builtins.open = lambda path, *a, **k: _real_open(_map(path), *a, **k)
    for name in ('stat', 'listdir', 'remove', 'mkdir', 'rmdir', 'makedirs', 'statvfs'):
        real = getattr(os, name)
        setattr(os, name, (lambda real: lambda path='.', *a, **k: real(_map(path), *a, **k))(real))
    real_rename = os.rename
    os.rename = lambda a, b: real_rename(_map(a), _map(b))
    # os.stat: CPython's result has the MicroPython tuple order ([0] mode, [6] size, [8] mtime)
    real_statvfs = os.statvfs

    def statvfs(path):
        if path.startswith(ROOT + '/flash') or path == ROOT:
            return (4096, 4096, 256, 160, 160, 0, 0, 0, 0, 255)     # 1 MB, 640 KB free
        return (32768, 32768, 970000, 800000, 800000, 0, 0, 0, 0, 255)
    os.statvfs = lambda path: statvfs(path)
    os.ilistdir = lambda path='.': [(n, 0x4000 if os.path.isdir(os.path.join(path, n)) else 0x8000, 0, 0)
                                    for n in os.listdir(path)]


# ---------- fonts ----------
class VlwFont:
    """Processing .vlw font as M5GFX reads it: 24-byte header, 28 bytes per glyph, then the
    glyph alpha bitmaps one after the other."""

    def __init__(self, path):
        data = _real_open(path, 'rb').read()
        count = struct.unpack('>i', data[:4])[0]
        self.glyphs = {}
        off = 24
        bitmap = 24 + count * 28
        self.max_ascent = self.max_descent = 0
        for _ in range(count):
            code, h, w, adv, dy, dx, _pad = struct.unpack('>7i', data[off:off + 28])
            off += 28
            self.glyphs[chr(code)] = (w, h, adv, dy, dx, data[bitmap:bitmap + w * h])
            bitmap += w * h
            if code > 0x20 and code != 0x3000:
                self.max_ascent = max(self.max_ascent, dy)
                self.max_descent = max(self.max_descent, h - dy)
        self.height = self.max_ascent + self.max_descent
        self.space = self.glyphs.get(' ', (0, 0, max(1, self.height // 4), 0, 0, b''))[2]

    def width(self, text):
        return sum(self.glyphs[c][2] if c in self.glyphs else self.space for c in text)


_fonts = {}


def _font(path):
    if not isinstance(path, str):
        path = '/flash/res/font/DejaVuSansCd12.vlw'      # built-in fonts: the closest .vlw
    if path not in _fonts:
        _fonts[path] = VlwFont(_map(path))
    return _fonts[path]


def _rgb(c):
    c = int(c) & 0xFFFFFF
    return (c >> 16, (c >> 8) & 0xFF, c & 0xFF)


# ---------- M5.Display ----------
class Display:
    def __init__(self):
        self.img = Image.new('RGB', (W, H))
        self.px = self.img.load()
        self.x = self.y = 0
        self.font = _font(None)
        self.color = 0xFFFFFF
        self.size = 1

    def _set(self, x, y, c):
        if 0 <= x < W and 0 <= y < H:
            self.px[x, y] = c

    # state
    def startWrite(self): pass
    def endWrite(self): pass
    def setBrightness(self, *a): pass
    def setRotation(self, *a): pass
    def width(self): return W
    def height(self): return H
    def setFont(self, f): self.font = _font(f)
    def setTextSize(self, s): self.size = s
    def setTextColor(self, fg, bg=None): self.color = fg
    def setCursor(self, x, y): self.x, self.y = int(x), int(y)
    def getCursorX(self): return self.x
    def getCursorY(self): return self.y
    def textWidth(self, text, font=None): return self.font.width(str(text))
    def fontHeight(self, font=None): return self.font.height

    # shapes
    def fillScreen(self, c=0): self.fillRect(0, 0, W, H, c)
    def clear(self, c=0): self.fillScreen(c)

    def fillRect(self, x, y, w, h, c=0):
        x, y, w, h = int(x), int(y), int(w), int(h)
        if w <= 0 or h <= 0:
            return
        self.img.paste(_rgb(c), (max(0, x), max(0, y), min(W, x + w), min(H, y + h)))

    def drawRect(self, x, y, w, h, c=0):
        x, y, w, h = int(x), int(y), int(w), int(h)
        self.fillRect(x, y, w, 1, c); self.fillRect(x, y + h - 1, w, 1, c)
        self.fillRect(x, y, 1, h, c); self.fillRect(x + w - 1, y, 1, h, c)

    def drawPixel(self, x, y, c=0): self._set(int(x), int(y), _rgb(c))
    def drawFastHLine(self, x, y, w, c=0): self.fillRect(x, y, w, 1, c)
    def drawFastVLine(self, x, y, h, c=0): self.fillRect(x, y, 1, h, c)

    def drawLine(self, x0, y0, x1, y1, c=0):
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err, col = dx + dy, _rgb(c)
        while True:
            self._set(x0, y0, col)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy; x0 += sx
            if e2 <= dx:
                err += dx; y0 += sy

    def _circle_points(self, x0, y0, r):
        for dy in range(-r, r + 1):
            dx = int((r * r - dy * dy) ** 0.5 + 0.5)
            yield dy, dx

    def fillCircle(self, x, y, r, c=0):
        for dy, dx in self._circle_points(int(x), int(y), int(r)):
            self.fillRect(x - dx, y + dy, 2 * dx + 1, 1, c)

    def drawCircle(self, x, y, r, c=0):
        x, y, r = int(x), int(y), int(r)
        prev = None
        for dy, dx in self._circle_points(x, y, r):
            for sx in (-1, 1):
                lo = dx if prev is None else min(dx, prev)
                hi = dx if prev is None else max(dx, prev)
                for d in range(lo, hi + 1):
                    self._set(x + sx * d, y + dy, _rgb(c))
            prev = dx

    def fillRoundRect(self, x, y, w, h, r, c=0): self.fillRect(x, y, w, h, c)
    def drawRoundRect(self, x, y, w, h, r, c=0): self.drawRect(x, y, w, h, c)

    def fillTriangle(self, x0, y0, x1, y1, x2, y2, c=0):
        pts = sorted(((int(x0), int(y0)), (int(x1), int(y1)), (int(x2), int(y2))), key=lambda p: p[1])
        (ax, ay), (bx, by), (cx, cy) = pts

        def at(y, p, q):
            return p[0] if q[1] == p[1] else p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1])
        for yy in range(ay, cy + 1):
            xa = at(yy, (ax, ay), (cx, cy))
            xb = at(yy, (ax, ay), (bx, by)) if yy < by else at(yy, (bx, by), (cx, cy))
            if xa > xb:
                xa, xb = xb, xa
            self.fillRect(round(xa), yy, round(xb) - round(xa) + 1, 1, c)

    def drawTriangle(self, x0, y0, x1, y1, x2, y2, c=0):
        self.drawLine(x0, y0, x1, y1, c); self.drawLine(x1, y1, x2, y2, c); self.drawLine(x2, y2, x0, y0, c)

    def drawPng(self, src, x=0, y=0, *a):
        try:
            im = Image.open(_map(src) if isinstance(src, str) else __import__('io').BytesIO(src)).convert('RGB')
            self.img.paste(im, (int(x), int(y)))
        except Exception as e:
            print('drawPng:', e)
    drawImage = drawJpg = drawPng

    # text
    def print(self, text, color=None):
        text = str(text)
        col = _rgb(self.color if color is None else color)
        f = self.font
        for ch in text:
            if ch == '\n':
                self.x = 0
                self.y += f.height
                continue
            g = f.glyphs.get(ch)
            if g is None:
                self.x += f.space
                continue
            w, h, adv, dy, dx, bmp = g
            gx, gy = self.x + dx, self.y + f.max_ascent - dy
            for j in range(h):
                for i in range(w):
                    a = bmp[j * w + i]
                    if a and 0 <= gx + i < W and 0 <= gy + j < H:
                        if a == 255:
                            self.px[gx + i, gy + j] = col
                        else:
                            b = self.px[gx + i, gy + j]
                            self.px[gx + i, gy + j] = tuple((col[k] * a + b[k] * (255 - a)) // 255 for k in range(3))
            self.x += adv

    def println(self, text=''):
        self.print(text)
        self.x = 0
        self.y += self.font.height

    def drawString(self, text, x, y, *a):
        self.setCursor(x, y)
        self.print(text)


# ---------- keyboard ----------
KEYS = []                  # the scene's keys still to come
KEY_GAP = 0.25             # s the app polls with no key before the next one comes (start-up
                           # flushKeys() and redraws get done first, as with a real person)
IDLE = 0.4                 # s of polling with no key left before the screen is saved
_last = [0.0]              # time of the last key (or of the start)
_wait_until = [0.0]


def _ready():
    # True when the next key may be given; saves the screen when the script is used up
    now = time.monotonic()
    if now < _wait_until[0]:
        return False
    if KEYS and isinstance(KEYS[0], tuple):          # ('wait', ms): the app runs on meanwhile
        _wait_until[0] = now + KEYS.pop(0)[1] / 1000
        _last[0] = _wait_until[0] - KEY_GAP
        return False
    if not KEYS:
        if now - _last[0] >= IDLE:
            snap()
        return False
    return now - _last[0] >= KEY_GAP


class Keyboard:
    """MatrixKeyboard fed from the scene's key list. Items: an int (key code), a str (typed
    one character at a time), or ('wait', ms) to let the app run for a while."""

    def __init__(self, *a, **k):
        self._keyboard = None

    def tick(self):
        pass

    def set_callback(self, cb):
        pass

    def is_pressed(self):
        return _ready()

    def get_key(self):
        if not _ready():
            return 0
        _last[0] = time.monotonic()
        return KEYS.pop(0)


def _expand(keys):
    out = []
    for k in keys:
        if isinstance(k, str):
            out.extend(ord(c) for c in k)
        else:
            out.append(k)
    return out


OUT = None
DISPLAY = None


def snap():
    DISPLAY.img.save(OUT)
    raise Done()


# ---------- fake modules ----------
class Dummy:
    """Any attribute or call gives another Dummy; used for hardware nobody looks at."""

    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return Dummy()
    def __call__(self, *a, **k): return Dummy()
    def __bool__(self): return False
    def __int__(self): return 0
    def __iter__(self): return iter(())
    def __index__(self): return 0


def _module(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    m.__getattr__ = lambda attr: Dummy()
    sys.modules[name] = m
    return m


def _install_fakes():
    global DISPLAY
    DISPLAY = Display()
    fonts = types.SimpleNamespace(ASCII7=None, DejaVu9=None, DejaVu12=None, DejaVu18=None, DejaVu24=None,
                                  DejaVu40=None, DejaVu56=None, DejaVu72=None, EFontCN24=None,
                                  Montserrat12=None, Montserrat16=None)
    widgets = types.SimpleNamespace(setRotation=lambda *a: None, fillScreen=DISPLAY.fillScreen,
                                    setBrightness=lambda *a: None, FONTS=fonts,
                                    Label=Dummy, Image=Dummy, Rectangle=Dummy)
    speaker = types.SimpleNamespace(_v=0.5, tone=lambda *a, **k: None, end=lambda: None, stop=lambda: None,
                                    begin=lambda: None, isPlaying=lambda: False,
                                    setVolumePercentage=lambda v: setattr(speaker, '_v', v),
                                    getVolumePercentage=lambda: speaker._v,
                                    setVolume=lambda v: None, getVolume=lambda: 128)
    power = types.SimpleNamespace(getBatteryLevel=lambda: 87, getBatteryVoltage=lambda: 4010,
                                  isCharging=lambda: False, powerOff=lambda: snap(),
                                  setExtOutput=lambda *a: None, getExtOutput=lambda: True)
    m5 = _module('M5', Display=DISPLAY, Lcd=DISPLAY, Widgets=widgets, Speaker=speaker, Power=power,
                 begin=lambda *a: None, update=lambda: None, BtnA=Dummy(), Imu=Dummy(), Mic=Dummy())
    m5.__all__ = ['Display', 'Lcd', 'Widgets', 'Speaker', 'Power', 'BtnA', 'Imu', 'Mic']

    class Pin:
        OUT = IN = PULL_UP = PULL_DOWN = IRQ_FALLING = IRQ_RISING = 0
        def __init__(self, *a, **k): pass
        def value(self, *a): return 1
        def on(self): pass
        def off(self): pass
        def irq(self, *a, **k): pass
        __call__ = value

    class RTC:
        def datetime(self, *a):
            t = time.gmtime()
            return (t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0)

    def reset():
        snap()

    _module('machine', Pin=Pin, RTC=RTC, reset=reset, soft_reset=reset, freq=lambda *a: 240000000,
            disable_irq=lambda: 0, enable_irq=lambda s: None, unique_id=lambda: b'\x12\x34\x56\x78\x9a\xbc',
            PWM=Dummy, ADC=Dummy, UART=Dummy, I2C=Dummy, SPI=Dummy, Timer=Dummy, lightsleep=lambda *a: None,
            deepsleep=lambda *a: snap())
    _module('micropython', const=lambda x: x, schedule=lambda f, a: f(a), mem_info=lambda *a: None,
            alloc_emergency_exception_buf=lambda n: None)
    _module('esp32', RMT=Dummy, Partition=Dummy, NVS=Dummy)

    class Button:
        CB_TYPE = types.SimpleNamespace(WAS_PRESSED=0, WAS_RELEASED=1, WAS_CLICKED=2, WAS_HOLD=3)
        def __init__(self, *a, **k): pass
        def setCallback(self, *a, **k): pass
        def isPressed(self): return False
        def wasPressed(self): return False
        def __getattr__(self, n): return lambda *a, **k: False

    hardware = _module('hardware', MatrixKeyboard=Keyboard, Button=Button,
                       sdcard=types.SimpleNamespace(SDCard=lambda *a, **k: None))
    hardware.__path__ = []
    _module('hardware.keyboard', KeyboardI2C=Keyboard)

    class WLAN:
        def __init__(self, *a): self._active = False
        def active(self, *a):
            if a:
                self._active = a[0]
            return self._active
        def isconnected(self): return getattr(self, '_connected', False)
        def connect(self, *a, **k): self._connected = True
        def disconnect(self): self._connected = False
        def status(self, *a): return 0
        def config(self, *a, **k): return '' if a else None
        def ifconfig(self, *a): return ('0.0.0.0',) * 4
        def scan(self):
            return [(b'Home-Network', b'', 1, -48, 3, 0), (b'Cafe Guest', b'', 6, -67, 0, 0),
                    (b'Office 5G', b'', 11, -74, 4, 0)]

    _module('network', WLAN=WLAN, STA_IF=0, AP_IF=1, STAT_CONNECTING=1, STAT_GOT_IP=1010,
            hostname=lambda *a: 'cardputer')
    _module('ntptime', settime=lambda: None)
    class BLE(Dummy):
        def gatts_register_services(self, services):
            # one handle per characteristic and per descriptor, as MicroPython returns them
            n = [0]

            def handle():
                n[0] += 1
                return n[0]
            return tuple(tuple(h for ch in chars for h in [handle()] + [handle() for _ in (ch[2] if len(ch) > 2 else ())])
                         for _uuid, chars in services)

    _module('bluetooth', BLE=BLE, UUID=lambda x: x, FLAG_READ=2, FLAG_WRITE=8, FLAG_NOTIFY=16,
            FLAG_WRITE_NO_RESPONSE=4)
    class GPSCap(Dummy):
        # a fix at the Royal Observatory, Greenwich (the demo map tiles are around it)
        def get_latitude(self): return 51.47788
        def get_longitude(self): return -0.00148
        def get_altitude(self): return 46.0
        def get_satellite_num(self): return 9
        def get_gps_date_time(self):
            t = time.gmtime()
            return [str(v) for v in t[:6]]

    _module('cap', GPSCap=GPSCap)
    _module('requests2')
    for name in ('ussl', 'ucryptolib', 'cryptolib'):
        _module(name)
    sys.print_exception = lambda e, *a: __import__('traceback').print_exception(e)
    import gc
    gc.mem_free = lambda: 180000
    gc.mem_alloc = lambda: 60000
    gc.threshold = lambda *a: None


def run(module, keys, out_png, root, function='main'):
    """Imports module (from freeze/ or filesInFlash/), calls function and saves the screen
    to out_png when the key script is used up (or when the app returns).
    function: a name in the module, a callable that gets the module, or None (the import runs it)."""
    global ROOT, OUT
    ROOT, OUT = root, out_png
    KEYS[:] = _expand(keys)
    _last[0] = time.monotonic()
    _patch_time()
    _patch_files()
    _install_fakes()
    sys.path[:0] = [os.path.join(PROJECT, 'freeze'), os.path.join(PROJECT, 'filesInFlash')]
    try:
        mod = __import__(module)
        if callable(function):
            function(mod)
        elif function:
            getattr(mod, function)()
        snap()                                  # the app returned: save what is on the screen
    except Done:
        pass
