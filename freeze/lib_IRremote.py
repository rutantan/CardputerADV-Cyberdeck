# irremote.py - IR helper module for the Cardputer (ADV) file manager, UIFlow2 MicroPython
# Based on github.com/ndrnmnk/mh_infrared for MicroHydra.
# UpyIrRx / UpyIrTx from github.com/meloncookie/RemotePy
#
#   irremote.init(kb, choose, popup, say, text_entry, draw_frame, is_dir)
#   irremote.send_file(path)     # use a .ir file as a remote (asks the device type first)
#   irremote.scan_remote()       # record signals from a real remote into SCAN_DIR
#
# Opening a file asks for the device type (TV, Soundbar/Speaker, Lights, Others); each
# type has its own keys, see PROFILES. Two screens, each with its own keys:
#   remote screen: every key sends a button; the screen shows only the keys the
#                  chosen type uses and the file has (see PROFILES groups)
#   button list:   ; .  move   Enter  send the selected button
#   Tab switches between them ("Others" only has the list), Esc leaves.

import os
import esp32
import M5
from M5 import Widgets
from machine import Pin, disable_irq, enable_irq
from micropython import const
import time
import lib_UI
import lib_Files

IR_TX_PIN = 44
SCAN_DIR = "/sd/cyberdeck/ir/scanned"
KEY_ESC = (27, 96)
KEY_TAB = (9, 43)        # Cardputer sends 9, the ADV sends 0x2B (same code as Shift+=, so '+' can't be used)
KEY_ENTER = (13, 10)
KEY_UP = 59              # ';'
KEY_DOWN = 46            # '.'

# remote keys: (key codes, key label, button label, signal names to look for in the .ir file)
# names are compared after _norm() ("Ch Up", "ch_up", "CH-UP" -> "chup"); the first
# alias found in the file is used. Aliases come from the Flipper files on the SD card.
K_POWER = ((111, 79), "o", "On/Off", ("power", "onoff", "on/off", "poweronoff", "powertoggle", "pwr",
                                      "tvpwr", "tvon/off", "standby"))
K_PLAY = ((112, 80), "p", "Play/Pause", ("playpause", "play/pause", "pauseplay", "pause/play", "play|pause",
                                         "playpa", "play"))
K_MUTE = ((109, 77), "m", "Mute", ("mute", "volmute", "volumemute", "mutetoggle"))
K_ARROWS = (
    ((59,), ";", "Up", ("up", "uparrow", "arrowup", "navup", "cursorup", "dpadup", "menuup")),
    ((46,), ".", "Down", ("down", "dn", "downarrow", "arrowdown", "navdn", "navdown", "cursordown",
                                      "dpaddown", "menudown")),
    ((44,), ",", "Left", ("left", "leftarrow", "arrowleft", "navleft", "cursorleft", "dpadleft",
                                      "menuleft")),
    ((47,), "/", "Right", ("right", "rightarrow", "arrowright", "navright", "cursorright",
                                        "dpadright", "menuright")),
    ((13, 10), "Enter", "OK", ("ok", "enter", "select", "navok", "enterok", "center", "ent", "dpadok",
                            "dpadcenter", "menuenter", "menuok")),
)
K_DIGITS = tuple(((48 + d,), str(d), str(d), (str(d), "num" + str(d), "key" + str(d))) for d in range(10))
K_INPUT = ((105, 73), "i", "Input", ("input", "source", "inputtv", "lginput", "inputsource", "src", "av",
                                     "tvav", "hdmi", "function", "inputnext"))
K_BACK = ((8,), "\u2190", "Back", ("back", "return", "navback", "menuback", "exit"))
K_VOL = (
    ((45, 95), "-", "Vol -", ("voldn", "voldown", "voldwn", "vol-", "volumedown", "volume-", "voln")),
    ((61,), "=", "Vol +", ("volup", "vol+", "volumeup", "volume+")),
)

TV_KEYS = (K_POWER, K_PLAY) + K_ARROWS + K_DIGITS + (K_INPUT, K_BACK, K_MUTE) + K_VOL + (
    ((104, 72), "h", "Home", ("home", "smarthub", "menuhome", "homemenu", "hub", "hometcl")),
    # older TVs have no Settings button: their Menu opens the settings, so it is the last alias
    ((115, 83), "s", "Settings", ("settings", "setting", "setup", "quicksettings", "tvsettings", "options",
                                  "config", "gear", "menu")),
    ((91, 123), "[ {", "Ch -", ("chprev", "chdown", "chdn", "chdwn", "ch-", "channeldown", "chandown",
                                "channel-", "pdown", "p-", "progdown", "prog-")),
    ((93, 125), "] }", "Ch +", ("chnext", "chup", "ch+", "channelup", "chanup", "channel+",
                                "pup", "p+", "progup", "prog+")),
)

# soundbars and speakers share their common buttons (Power, Vol, Mute, Play/Pause,
# Next/Prev, Bluetooth, Input), so they use one profile
AUDIO_KEYS = (K_POWER, K_PLAY, K_MUTE) + K_VOL + (
    ((91, 123), "[ {", "Prev", ("prev", "previous", "prevtrack", "skipback", "skipbackward", "skip-",
                                "skipprev", "track-")),
    ((93, 125), "] }", "Next", ("next", "nexttrack", "skipforward", "skip+", "skipnext", "track+")),
    K_INPUT,
    ((98, 66), "b", "Bluetooth", ("bluetooth", "bt", "btpair", "inputbt", "bluetoothpair")),
) + K_ARROWS + (K_BACK,) + K_DIGITS

# most lights have separate On and Off buttons; a single Power button is used for both
LIGHT_KEYS = (
    ((111, 79), "o", "On", ("on", "poweron", "lighton", "ledon", "power", "onoff", "on/off", "pwr")),
    ((102, 70), "f", "Off", ("off", "poweroff", "lightoff", "ledoff", "power", "onoff", "on/off", "pwr")),
    ((61, 59), "= ;", "Brighter", ("brightup", "brighter", "brightnessup", "brightness+",
                                              "bright+", "dimmer+", "up", "plus", "+")),
    ((45, 95, 46), "- .", "Darker", ("brightdown", "darker", "brightnessdown", "brightness-",
                                                  "bright-", "dimmer-", "dim", "down", "minus", "-")),
    # colors: the most common ones in the Flipper light files (o is On, so orange is a = amber)
    ((114, 82), "r", "Red", ("red", "r", "red1")),
    ((103, 71), "g", "Green", ("green", "g", "green1")),
    ((98, 66), "b", "Blue", ("blue", "b", "blue1")),
    ((119, 87), "w", "White", ("white", "w", "white1", "coolwhite", "coldwhite")),
    ((121, 89), "y", "Yellow", ("yellow", "y")),
    ((99, 67), "c", "Cyan", ("cyan", "aqua", "turquoise", "teal")),
    ((109, 77), "m", "Magenta", ("magenta", "fuchsia")),
    ((112, 80), "p", "Pink", ("pink", "pink1", "lightred")),
    ((97, 65), "a", "Orange", ("orange", "amber", "lightorange", "darkorange")),
    ((118, 86), "v", "Violet", ("violet", "purple", "lightpurple", "darkpurple", "indigo")),
    ((108, 76), "l", "Light blue", ("lightblue", "skyblue", "royalblue")),
) + K_DIGITS

# remote screen: each profile draws its own key "chips" (key in a box + short word),
# only for buttons the file has. groups: (chip text, word, buttons, chip color, text color)
# word GEAR draws a gear icon instead of a word ("settings" is too long for the row)
GEAR = "\x00gear"
DIGITS = tuple(str(d) for d in range(10))
TV_GROUPS = (
    ("o", "power", ("On/Off",)),
    ("p", "play", ("Play/Pause",)),
    ("m", "mute", ("Mute",)),
    ("i", "input", ("Input",)),
    ("h", "home", ("Home",)),
    ("s", GEAR, ("Settings",)),
    ("- +", "vol", ("Vol -", "Vol +")),
    ("[ ]", "ch", ("Ch -", "Ch +")),
    ("0-9", "", DIGITS),
    ("\u2190", "back", ("Back",)),
)
AUDIO_GROUPS = (
    ("o", "power", ("On/Off",)),
    ("p", "play", ("Play/Pause",)),
    ("m", "mute", ("Mute",)),
    ("i", "input", ("Input",)),
    ("- =", "vol", ("Vol -", "Vol +")),
    ("[ ]", "track", ("Prev", "Next")),
    ("b", "bt", ("Bluetooth",)),
    ("0-9", "", DIGITS),
    ("\u2190", "back", ("Back",)),
)
LIGHT_GROUPS = (
    ("o", "on", ("On",)),
    ("f", "off", ("Off",)),
    ("- =", "bright", ("Darker", "Brighter")),
    ("r", "", ("Red",), 0xE00000, 0xFFFFFF),
    ("g", "", ("Green",), 0x00A000, 0xFFFFFF),
    ("b", "", ("Blue",), 0x0040FF, 0xFFFFFF),
    ("w", "", ("White",), 0xFFFFFF, 0x000000),
    ("y", "", ("Yellow",), 0xFFD000, 0x000000),
    ("c", "", ("Cyan",), 0x00D0D0, 0x000000),
    ("m", "", ("Magenta",), 0xD000D0, 0xFFFFFF),
    ("p", "", ("Pink",), 0xFF80C0, 0x000000),
    ("a", "", ("Orange",), 0xFF8000, 0x000000),
    ("v", "", ("Violet",), 0x8000FF, 0xFFFFFF),
    ("l", "", ("Light blue",), 0x80C0FF, 0x000000),
    ("0-9", "", DIGITS),
)
# arrow pad drawn on the left like a remote: (key, button, column, row, shape) in a 3x3
# grid; the arrows are triangles pointing their way, OK is a box
DPAD = ((";", "Up", 1, 0, "up"), (",", "Left", 0, 1, "left"), ("ok", "OK", 1, 1, "box"),
        ("/", "Right", 2, 1, "right"), (".", "Down", 1, 2, "down"))

# (menu label, keys, remote screen groups, arrow pad); no keys = button list only
PROFILES = (
    ("TV", TV_KEYS, TV_GROUPS, True),
    ("Soundbar/Speaker", AUDIO_KEYS, AUDIO_GROUPS, True),
    ("Lights", LIGHT_KEYS, LIGHT_GROUPS, False),
    ("Others", (), (), False),
)

# names that hint at a device type, used to pre-select it in the type menu
# (only a suggestion: right for ~84% of the 524 Flipper files on the SD card)
TV_HINTS = ("chnext", "chup", "chprev", "chdown", "netflix", "guide", "epg", "teletext", "text",
            "chlist", "smarthub", "youtube", "subtitle", "pip", "menu", "home", "exit", "info", "sleep",
            "tools", "list", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "up", "down", "left",
            "right", "ok", "source", "input", "back", "return", "settings", "apps", "prime",
            "red", "green", "yellow", "blue")
AUDIO_HINTS = ("bluetooth", "bt", "btpair", "aux", "usb", "optical", "opt", "bassup", "bassdn", "bassdown",
               "subup", "subdown", "soundeffect", "surround", "trebleup", "fm", "phono", "coax", "next",
               "prev", "previous", "music", "movie", "playpause", "play/pause", "news", "voice", "cd",
               "line1", "line2", "eq", "soundmode", "night", "dimmer")
LIGHT_HINTS = ("on", "off", "poweron", "poweroff", "brightup", "brighter", "brightnessup", "brightdown",
               "darker", "dim", "flash", "fade", "strobe", "smooth", "white", "orange", "pink", "purple",
               "cyan", "2h", "4h", "8h", "timer", "auto", "mode")


def _norm(name):
    """Signal name for matching: lower case, no spaces/_/. and no '-' except at the end."""
    s = name.lower().replace(" ", "").replace("_", "").replace(".", "")
    if len(s) > 1 and "-" in s[:-1]:
        s = s[:-1].replace("-", "") + s[-1]
    return s

# screen layout (same look as the appsGPS Tab menu). Two fonts: 12 for the top bar,
# 16 for everything else (the remote screen keys drop to 12 only when 16 doesn't fit).
# Positions use displayWidth/displayHeight from settings, so bigger screen mods
# (2.5", 2.8") get more rows and more room for keys.
_cBg, _cText, _cAccent, _cBasic = 0x000000, 0xFFFFFF, 0x6600CC, 0x999999
_w, _h = 240, 135
BAR_H = 15               # top bar (font 12)
LINE_H = 22              # list row and status line (font 16)
STATUS_H = 28
PAD = 4                  # text margin
CHIP_GAP = 3             # space between key boxes

# borrowed from the file manager by init()
_kb = _choose = _popup = _say = _text_entry = _draw_frame = _is_dir = None
_tx = None

# ---------- IR RX (github.com/meloncookie/RemotePy) ----------
class UpyIrRx():
    # Default record stop condition
    WAIT_MS_DEFAULT  = const(5000)   # [ms]
    BLANK_MS_DEFAULT = const(200)    # [ms]
    MAX_DEFAULT      = const(1023)
    # Binary bytes per sample
    UNIT_BYTES = const(3)

    # Record mode
    MODE_STAND_BY  = const(0)    # stop recording
    MODE_DONE_OK   = const(1)
    MODE_DONE_NG   = const(2)
    MODE_READY     = const(3)    # run recording
    MODE_RECORDING = const(4)

    # Error code
    ERROR_NONE        = const(0)
    ERROR_NO_DATA     = const(1)
    ERROR_OVERFLOW    = const(2)
    ERROR_START_POINT = const(3)
    ERROR_END_POINT   = const(4)
    ERROR_TIMEOUT     = const(5)

    def __init__(self, pin, max_size=0, idle_level=1):
        self._pin = pin
        if max_size <= 0:
            self._max_size = UpyIrRx.MAX_DEFAULT
        else:
            if max_size % 2 == 0:
                self._max_size = max_size + 1
            else:
                self._max_size = max_size
        if idle_level:
            self._idle_level = 1
        else:
            self._idle_level = 0
        self._buffer = bytearray(self._max_size * UpyIrRx.UNIT_BYTES)
        self._record_size = 0
        self._mode = UpyIrRx.MODE_STAND_BY
        self._error = UpyIrRx.ERROR_NONE
        self._now = 0
        self._last = 0
        self._stop_size = 0
        dmy = self._pin.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=self._callback)

    def get_mode(self):
        return(self._mode)

    def get_error_code(self):
        return(self._error)

    def get_record_buffer(self):
        if self._mode == UpyIrRx.MODE_DONE_OK:
            return(self._buffer)
        else:
            return(b'')

    def get_record_size(self):
        if self._mode == UpyIrRx.MODE_DONE_OK:
            return(self._record_size)
        else:
            return(0)

    def get_encode_bytes(self):
        return(UpyIrRx.UNIT_BYTES)

    def get_record_list(self):
        if self._mode == UpyIrRx.MODE_DONE_OK:
            return([int.from_bytes(self._buffer[i*UpyIrRx.UNIT_BYTES: (i+1)*UpyIrRx.UNIT_BYTES], 'little') for i in range(self._record_size)])
        else:
            return([])

    def get_calibrate_list(self):
        top32 = [9999]*32
        for i in range(self._record_size if self._record_size < 32 else 32):
            top32[i] = int.from_bytes(self._buffer[i*UpyIrRx.UNIT_BYTES: (i+1)*UpyIrRx.UNIT_BYTES], 'little')
        min_interval = min(top32)
        for i in range(31):
            if top32[i] < min_interval*1.4 and top32[i+1] < min_interval*1.4:
                basic_time = (top32[i]+top32[i+1]) // 2
                break
        else:
            return([])
        return([round(int.from_bytes(self._buffer[i*UpyIrRx.UNIT_BYTES: (i+1)*UpyIrRx.UNIT_BYTES], 'little')/basic_time)*basic_time for i in range(self._record_size)])

    def record(self, wait_ms=0, blank_ms=0, stop_size=0):
        if wait_ms <= 0:
            _wait_ms = UpyIrRx.WAIT_MS_DEFAULT
        else:
            _wait_ms = wait_ms
        if blank_ms <= 0:
            _blank_us = UpyIrRx.BLANK_MS_DEFAULT*1000
        else:
            _blank_us = blank_ms*1000
        if stop_size <= 0:
            self._stop_size = self._max_size
        else:
            if stop_size % 2 == 0:
                self._stop_size = stop_size + 1
            else:
                self._stop_size = stop_size
            if self._stop_size > self._max_size:
                self._stop_size = self._max_size
        self._record_size = 0
        self._error = UpyIrRx.ERROR_NONE
        if self._pin.value() != self._idle_level:
            self._mode = UpyIrRx.MODE_DONE_NG
            self._error = UpyIrRx.ERROR_START_POINT
            self._record_size = 0
            return(self._error)
        # begin recording
        self._mode = UpyIrRx.MODE_READY
        _start_us = time.ticks_us()
        time.sleep_ms(_wait_ms)
        # judgement
        if self._mode == UpyIrRx.MODE_DONE_NG:
            return(self._error)
        elif self._mode == UpyIrRx.MODE_DONE_OK:
            return(self._error)
        # begin critical
        irq_state = disable_irq()
        if self._mode == UpyIrRx.MODE_READY:
            self._mode = UpyIrRx.MODE_DONE_NG
            self._error = UpyIrRx.ERROR_NO_DATA
            self._record_size = 0
        elif time.ticks_diff(self._last, _start_us) + _blank_us > _wait_ms*1000:
            # < self._mode == UpyIrRx.MODE_RECORDING >
            self._mode = UpyIrRx.MODE_DONE_NG
            self._error = UpyIrRx.ERROR_TIMEOUT
            self._record_size = 0
        else:
            for i in range(self._record_size):
                if int.from_bytes(self._buffer[i*UpyIrRx.UNIT_BYTES: (i+1)*UpyIrRx.UNIT_BYTES], 'little') >= _blank_us:
                    self._record_size = i
                    break
            if self._record_size % 2 == 0:
                self._mode = UpyIrRx.MODE_DONE_NG
                self._error = UpyIrRx.ERROR_END_POINT
                self._record_size = 0
            else:
                self._mode = UpyIrRx.MODE_DONE_OK
                self._error = UpyIrRx.ERROR_NONE
        enable_irq(irq_state)
        # end critial
        return(self._error)

    def _callback(self, p):
        if self._mode == UpyIrRx.MODE_READY:
            self._last = time.ticks_us()
            self._mode = UpyIrRx.MODE_RECORDING
        elif self._mode == UpyIrRx.MODE_RECORDING:
            self._now = time.ticks_us()
            if self._record_size >= self._max_size:
                self._mode = UpyIrRx.MODE_DONE_NG
                self._error = UpyIrRx.ERROR_OVERFLOW
                self._record_size = 0
                return
            self._buffer[self._record_size*UpyIrRx.UNIT_BYTES: (self._record_size+1)*UpyIrRx.UNIT_BYTES] = time.ticks_diff(self._now, self._last).to_bytes(UpyIrRx.UNIT_BYTES, 'little')
            self._last = self._now
            self._record_size += 1
            if self._record_size >= self._stop_size:
                self._mode = UpyIrRx.MODE_DONE_OK
                self._error = UpyIrRx.ERROR_NONE


# ---------- IR TX (github.com/meloncookie/RemotePy) ----------
class UpyIrTx():

    def __init__(self, ch, pin, freq=38000, duty=33, idle_level=0):
        self._raise = False
        if freq <= 0 or duty <= 0 or duty >= 100 or ch < 0 or ch > 7:
            raise(IndexError())
        if idle_level:
            self._rmt = esp32.RMT(ch, pin=pin, clock_div=80, tx_carrier=(freq, (100-duty), 0), idle_level=True)
            self._posi = 0
        else:
            self._rmt = esp32.RMT(ch, pin=pin, clock_div=80, tx_carrier=(freq, duty, 1), idle_level=False)
            self._posi = 1

    def send_raw(self, signal_tuple):
        # Blocking until transmission
        # Value[us] must be less than 32,768(15bit)
        if signal_tuple:
            self._rmt.write_pulses(signal_tuple, self._posi)
            self._rmt.wait_done(timeout=2000)
        return(True)

    def send(self, signal_tuple):
        # Blocking until transmission
        # Value[us] is free
        if not signal_tuple:
            return(True)
        overindex = []
        offsets = []
        cumsum = 0
        len_signal = len(signal_tuple)
        if len_signal % 2 == 0:
            return(False)
        for i in range(len_signal):
            if signal_tuple[i] >= 32768:
                if i % 2 == 0:
                    return(False)
                else:
                    overindex.append(i)
                    offsets.append(cumsum)
                    cumsum = 0
            else:
                cumsum += signal_tuple[i]
        if len(overindex) == 0:
            self._rmt.write_pulses(signal_tuple, self._posi)
            self._rmt.wait_done(timeout=2000)
        else:
            last_index = 0
            for i in range(len(overindex)):
                self._rmt.write_pulses(signal_tuple[last_index: overindex[i]], self._posi)
                time.sleep_us(signal_tuple[overindex[i]]+offsets[i])
                last_index = overindex[i] + 1
            self._rmt.write_pulses(signal_tuple[last_index: len_signal], self._posi)
            self._rmt.wait_done(timeout=2000)
        return(True)

    def send_cls(self, ir_rx):
        # Blocking until transmission
        if ir_rx.get_record_size() != 0:
            return(self.send(ir_rx.get_calibrate_list()))
        else:
            return(False)


# ---------- config ----------

def init(kb, choose, popup, say, text_entry, draw_frame, is_dir):
    """Hand over the file manager's helpers:
       kb          MatrixKeyboard (only used to poll Esc while scanning)
       choose      choose(items, title, sel=0) -> index or None
       popup       popup(msg, title="Error")
       say         say(lines, title)
       text_entry  text_entry(title, buf="") -> str or None
       draw_frame  draw_frame(title)
       is_dir      is_dir(path)"""
    global _kb, _choose, _popup, _say, _text_entry, _draw_frame, _is_dir
    _kb, _choose, _popup, _say = kb, choose, popup, say
    _text_entry, _draw_frame, _is_dir = text_entry, draw_frame, is_dir


_tx_freq = 0


def _get_tx(freq=38000):
    # the RMT channel can only be claimed once, so keep a single transmitter;
    # the carrier is fixed when it is created, so a new frequency (Sony 40 kHz)
    # frees the channel and creates it again
    global _tx, _tx_freq
    if _tx is not None and _tx_freq != freq:
        try:
            _tx._rmt.deinit()
        except Exception:
            pass
        _tx = None
    if _tx is None:
        _tx = UpyIrTx(0, Pin(IR_TX_PIN), freq=freq, duty=33)  # ~33% carrier duty, like M5 NEC driver
        _tx_freq = freq
    return _tx


def _esc_held():
    _kb.tick()
    return _kb.is_pressed() and _kb.get_key() in KEY_ESC


# ---------- .ir files (raw + parsed protocols) ----------
# A parsed entry only stores protocol + address + command; the timing rules of each
# protocol live here. Pulse lists are in us and always start and end with a mark (LED on).
# carrier frequency (Hz) per protocol
PROTOCOL_FREQ = {
    "NEC": 38000, "NECext": 38000,
    "Samsung32": 38000,
    "SIRC": 40000, "SIRC15": 40000, "SIRC20": 40000,
    "RC5": 36000, "RC5X": 36000, "RC6": 36000,      # Philips, Hitachi, many EU brands
    "Kaseikyo": 37000,                              # Panasonic
    "RCA": 56000,                                   # TCL, Thomson
}
SIRC_FRAMES = 3          # Sony TVs only react after the same frame was seen 3 times
SIRC_PERIOD = 45000      # us from the start of one Sony frame to the start of the next
_toggle = 0              # RC5/RC6 toggle bit: flipped on every press, so pressing the
                         # same key twice is not taken as one long press


def _hex_bytes(s):
    return [int(x, 16) for x in s.split()]


def _pulse_distance(header, data_bytes, mark, one_space, zero_space):
    """NEC-style frame: header, then each bit LSB first as mark + space, then a final mark."""
    pulses = list(header)
    for byte in data_bytes:
        for i in range(8):                      # LSB first
            pulses.append(mark)
            pulses.append(one_space if (byte >> i) & 1 else zero_space)
    pulses.append(mark)                         # final mark
    return pulses


def nec_frame(address, command, ext=False):
    """Build a raw NEC pulse list (us) from Flipper address/command bytes."""
    a0, c0 = address[0], command[0]
    if ext:   # NECext: 16-bit address, 16-bit command
        b = [a0, address[1], c0, command[1]]
    else:     # NEC: address + inverse, command + inverse
        b = [a0, a0 ^ 0xFF, c0, c0 ^ 0xFF]
    return _pulse_distance((9000, 4500), b, 560, 1690, 560)


def samsung32_frame(address, command):
    """Samsung32: like NEC, but a 4.5 ms + 4.5 ms header and the address sent twice
    (address, address, command, inverse command)."""
    a0, c0 = address[0], command[0]
    return _pulse_distance((4500, 4500), (a0, a0, c0, c0 ^ 0xFF), 550, 1650, 550)


def sirc_frame(address, command, bits=12):
    """Sony SIRC (12, 15 or 20 bits): 2.4 ms header, then 7 command bits and 5/8/13
    address bits, LSB first. The LED is on 1.2 ms for a 1 and 0.6 ms for a 0, with
    0.6 ms off before each bit. The frame is sent SIRC_FRAMES times, 45 ms apart."""
    addr = address[0] | (address[1] << 8)      # SIRC20 addresses use 2 bytes
    value = (command[0] & 0x7F) | ((addr & ((1 << (bits - 7)) - 1)) << 7)
    frame = [2400]
    for i in range(bits):
        frame.append(600)                       # space before the bit
        frame.append(1200 if (value >> i) & 1 else 600)
    gap = SIRC_PERIOD - sum(frame)
    pulses = []
    for n in range(SIRC_FRAMES):
        if n:
            pulses.append(gap)
        pulses.extend(frame)
    return pulses


def _levels_to_pulses(levels):
    """levels: [(on, us), ...] -> pulse list that starts and ends with a mark
    (runs of the same level are merged, leading and trailing spaces dropped)."""
    pulses = []
    last = None
    for on, us in levels:
        if on == last:
            pulses[-1] += us
        elif on or pulses:                     # skip spaces before the first mark
            pulses.append(us)
            last = on
    if last == 0:
        pulses.pop()
    return pulses


def _bits_msb(value, n):
    return [(value >> i) & 1 for i in range(n - 1, -1, -1)]


def rc5_frame(address, command, toggle, extended=False):
    """Philips RC5: Manchester, 889 us half bits, 1 = off then on. Bits (MSB first):
    start 1, field bit, toggle, 5 address bits, 6 command bits. RC5X is RC5 with a
    7th command bit sent inverted as the field bit; Flipper stores RC5X commands
    without that bit (field bit 0)."""
    T = 889
    bits = [1, 0 if extended else 1, toggle] + _bits_msb(address[0], 5) + _bits_msb(command[0], 6)
    levels = []
    for b in bits:
        levels += ((0, T), (1, T)) if b else ((1, T), (0, T))
    return _levels_to_pulses(levels)


def rc6_frame(address, command, toggle):
    """Philips RC6 mode 0: 444 us units, 1 = on then off. Leader 6t on + 2t off,
    start bit 1, mode 000, toggle bit (double width), 8 address bits, 8 command bits."""
    T = 444
    levels = [(1, 6 * T), (0, 2 * T)]
    bits = [(1, T), (0, T), (0, T), (0, T), (toggle, 2 * T)]
    bits += [(b, T) for b in _bits_msb(address[0], 8) + _bits_msb(command[0], 8)]
    for b, t in bits:
        levels += ((1, t), (0, t)) if b else ((0, t), (1, t))
    return _levels_to_pulses(levels)


def kaseikyo_frame(address, command):
    """Panasonic Kaseikyo (48 bits, LSB first). Flipper packs the 32-bit address as
    genre2 (bits 0-3), genre1 (4-7), vendor id (8-23), id (24-25) and the command as
    10 bits. Bytes sent: vendor lo, vendor hi, parity|genre1, genre2|cmd lo,
    id|cmd hi, xor of bytes 2-4."""
    addr = address[0] | (address[1] << 8) | (address[2] << 16) | (address[3] << 24)
    cmd = command[0] | (command[1] << 8)
    vendor = (addr >> 8) & 0xFFFF
    genre1, genre2, ident = (addr >> 4) & 0xF, addr & 0xF, (addr >> 24) & 3
    d0, d1 = vendor & 0xFF, vendor >> 8
    par = d0 ^ d1
    par = (par & 0xF) ^ (par >> 4)
    d2 = par | (genre1 << 4)
    d3 = genre2 | ((cmd & 0xF) << 4)
    d4 = (ident << 6) | ((cmd >> 4) & 0x3F)
    return _pulse_distance((3456, 1728), (d0, d1, d2, d3, d4, d2 ^ d3 ^ d4), 432, 1296, 432)


def rca_frame(address, command):
    """RCA (TCL, Thomson): 4 ms + 4 ms header, then MSB first 4 address bits,
    8 command bits and the inverse of both; 500 us marks, 2 ms space = 1, 1 ms = 0."""
    a, c = address[0] & 0xF, command[0]
    bits = _bits_msb(a, 4) + _bits_msb(c, 8) + _bits_msb(a ^ 0xF, 4) + _bits_msb(c ^ 0xFF, 8)
    pulses = [4000, 4000]
    for b in bits:
        pulses += (500, 2000 if b else 1000)
    pulses.append(500)
    return pulses


def _build_pulses(sig):
    """sig: dict of one .ir entry's fields -> (pulse list, carrier Hz), or None if unsupported."""
    global _toggle
    try:
        t = sig.get("type")
        if t == "raw":
            freq = int(float(sig.get("frequency", 38000)))
            if not 30000 <= freq <= 60000:      # ignore odd values, use the usual carrier
                freq = 38000
            return [int(x) for x in sig["data"].split()], freq
        if t != "parsed":
            return None
        proto = sig.get("protocol")
        if proto not in PROTOCOL_FREQ:
            return None
        address, command = _hex_bytes(sig["address"]), _hex_bytes(sig["command"])
        if proto in ("NEC", "NECext"):
            pulses = nec_frame(address, command, proto == "NECext")
        elif proto == "Samsung32":
            pulses = samsung32_frame(address, command)
        elif proto in ("RC5", "RC5X"):
            _toggle ^= 1
            pulses = rc5_frame(address, command, _toggle, proto == "RC5X")
        elif proto == "RC6":
            _toggle ^= 1
            pulses = rc6_frame(address, command, _toggle)
        elif proto == "Kaseikyo":
            pulses = kaseikyo_frame(address, command)
        elif proto == "RCA":
            pulses = rca_frame(address, command)
        else:                                   # SIRC, SIRC15, SIRC20
            pulses = sirc_frame(address, command, {"SIRC": 12, "SIRC15": 15, "SIRC20": 20}[proto])
        return pulses, PROTOCOL_FREQ[proto]
    except (KeyError, ValueError, IndexError):
        pass
    return None


def index_ir_file(path):
    """Fast pass over a .ir file: returns [(name, file_offset, tag)] for supported
    signals only. Pulse data is NOT loaded, so big library files stay cheap in RAM."""
    items = []
    cur = None
    with open(path, "r") as f:
        while True:
            pos = f.tell()
            line = f.readline()
            if not line:
                break
            if line.startswith("name:"):
                cur = [line[5:].strip(), pos, ""]
            elif cur is not None:
                if line.startswith("type: raw") or line.startswith("type:raw"):
                    cur[2] = "raw"
                    items.append(tuple(cur))
                    cur = None
                elif line.startswith("protocol:"):
                    proto = line.split(":", 1)[1].strip()
                    if proto in PROTOCOL_FREQ:
                        cur[2] = proto
                        items.append(tuple(cur))
                    cur = None
    return items


def load_signal(path, pos):
    """Load ONE signal (the entry starting at file offset pos) -> (pulse list, carrier Hz) or None."""
    sig = {}
    seen_name = False
    with open(path, "r") as f:
        f.seek(pos)
        while True:
            line = f.readline()
            if not line:
                break
            line = line.strip()
            if line.startswith("#") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip()
            if k == "name":
                if seen_name:
                    break
                seen_name = True
            sig[k] = v
    return _build_pulses(sig)


def _labels(items):
    """Menu labels; repeated names (big libraries) get #1, #2..."""
    total, count, out = {}, {}, []
    for it in items:
        total[it[0]] = total.get(it[0], 0) + 1
    for it in items:
        n = it[0]
        if total[n] > 1:
            count[n] = count.get(n, 0) + 1
            out.append("{} #{}".format(n, count[n]))
        else:
            out.append(n)
    return out


def _save_scanned(filename, signal_name, data):
    lib_Files.makeFolders(SCAN_DIR)
    path = "{}/{}.ir".format(SCAN_DIR, filename)
    new_file = True
    try:
        new_file = os.stat(path)[6] == 0
    except OSError:
        pass
    with open(path, "a") as f:
        if new_file:
            f.write("Filetype: IR signals file\nVersion: 1\n# Generated by Cardputer IR app")
        f.write("\n#\nname: {}\ntype: raw\nfrequency: 38200\nduty_cycle: 0.330000\ndata: {}".format(
            signal_name, " ".join(map(str, data))))


# ---------- sending ----------
def _send(tx, data):
    # send_raw() can't take values >= 32768 us (RMT 15-bit limit); send() splits
    # long gaps but rejects even-length lists. Fall back to clamped send_raw().
    if not tx.send(data):
        tx.send_raw([min(v, 32767) for v in data])


def _send_item(path, item):
    """Send one indexed signal -> status text for the screen. The transmitter is
    picked by _get_tx() for the signal's carrier frequency."""
    try:
        sig = load_signal(path, item[1])
        if not sig or not sig[0]:
            return "Bad signal data"
        _send(_get_tx(sig[1]), sig[0])
        return "Sent: " + item[0]
    except Exception as e:
        return "Send failed: " + str(e)


# ---------- remote screen ----------
def _fonts():
    """(font 12, font 16): the lib_UI .vlw fonts."""
    return lib_UI.FONT_12, lib_UI.FONT_16


def _load_settings():
    """Theme colors and display size from settings (lib_UI)."""
    global _cBg, _cText, _cAccent, _cBasic, _w, _h
    lib_UI.loadSettings(_kb)
    _cBg = lib_UI.colorBackground
    _cText = lib_UI.colorText
    _cAccent = lib_UI.colorAccent
    _cBasic = lib_UI.colorBasic
    _w = lib_UI.displayWidth
    _h = lib_UI.displayHeight


_fit = lib_UI.fitText            # cut text so it fits in maxw pixels


def _text_y(y, box_h, size):
    """y for text of the given font size centered in a box of height box_h."""
    return y + max(0, (box_h - size) // 2)


_get_key = lib_UI.getKey         # wait for a key, then for its release (one press = one signal)


def _draw_bar(text):
    # accent bar on top with the "TAB" box on the left, like appsGPS (font 12)
    font = _fonts()[0]
    ty = _text_y(0, BAR_H, 12)
    M5.Display.fillRect(0, 0, _w, BAR_H, _cAccent)
    lib_UI.setFont(font)
    tabW = lib_UI.textWidth('TAB', font) + 6
    M5.Display.fillRect(0, 0, tabW, BAR_H, _cBg)
    M5.Display.setCursor(3, ty)
    M5.Display.print('TAB', _cText)
    x = tabW + PAD
    M5.Display.setCursor(x, ty)
    M5.Display.print(_fit(text, _w - x - 3, font), _cText)


def _draw_status(status):
    font = _fonts()[1]
    M5.Display.fillRect(0, BAR_H, _w, STATUS_H, _cBg)
    lib_UI.setFont(font)
    M5.Display.setCursor(PAD, _text_y(BAR_H, STATUS_H, 16))
    M5.Display.print(_fit(status, _w - 2 * PAD, font), _cText)


def _draw_chip(x, y, text, font, size, w, fill=None, tcolor=None):
    """Rounded box of width w with a key centered in it (box height = font size + 6)."""
    lib_UI.setFont(font)
    tw = lib_UI.textWidth(text, font)
    h = size + 6
    M5.Display.fillRoundRect(x, y, w, h, 4, _cAccent if fill is None else fill)
    M5.Display.setCursor(x + (w - tw) // 2, _text_y(y, h, size))
    M5.Display.print(text, _cText if tcolor is None else tcolor)


def _draw_arrow(x, y, w, side, shape, text, font, size):
    """Accent triangle (side x side, centered in a cell w wide) pointing up/down/left/right,
    with the key in text color near its widest part."""
    tx = x + (w - side) // 2
    e, m = side - 1, side // 2
    if shape == "up":
        pts = (tx + m, y, tx, y + e, tx + e, y + e)
        cx, cy = tx + m, y + side * 5 // 8
    elif shape == "down":
        pts = (tx, y, tx + e, y, tx + m, y + e)
        cx, cy = tx + m, y + side * 3 // 8
    elif shape == "left":
        pts = (tx, y + m, tx + e, y, tx + e, y + e)
        cx, cy = tx + side * 5 // 8, y + m
    else:
        pts = (tx, y, tx, y + e, tx + e, y + m)
        cx, cy = tx + side * 3 // 8, y + m
    M5.Display.fillTriangle(pts[0], pts[1], pts[2], pts[3], pts[4], pts[5], _cAccent)
    lib_UI.setFont(font)
    M5.Display.setCursor(cx - lib_UI.textWidth(text, font) // 2, cy - size // 2)
    M5.Display.print(text, _cText)


def _draw_gear(x, y, d, color):
    """Gear icon d x d at (x, y): 8 teeth around a ring. Worked out pixel by pixel (rotated
    shapes look ragged at 14-18 px) and drawn as runs of one row each."""
    import math
    c = d / 2
    step = math.pi / 4                             # 8 teeth
    for j in range(d):
        yy = j + 0.5 - c
        run = -1                                   # first column of the run being drawn
        for i in range(d + 1):
            on = False
            if i < d:
                xx = i + 0.5 - c
                r = math.sqrt(xx * xx + yy * yy) / c
                if 0.32 < r <= 0.70:               # the ring
                    on = True
                elif 0.70 < r <= 1.0:              # a tooth: close to the axis of the nearest one
                    a = math.atan2(yy, xx)
                    da = a - round(a / step) * step
                    on = abs(r * math.sin(da)) <= 0.17
            if on and run < 0:
                run = i
            elif not on and run >= 0:
                M5.Display.fillRect(x + run, y + j, i - run, 1, color)
                run = -1


def _gear_size(h):
    """Gear icon size for a key box h high."""
    return h - 4


def _layout_keys(groups, dpad, found, font, size, y0):
    """Positions of the keys for one font size, or None when they don't fit.
    -> [(x, y, w, h, key, word, fill, text color, shape)]"""
    chips = []
    h = size + 6
    margin = 2
    x0 = margin
    if dpad:
        pad = [d for d in DPAD if d[1] in found]
        if pad:
            lib_UI.setFont(font)
            cell = h + 6                                    # square cells, room for the triangles
            pw = max(cell, lib_UI.textWidth("ok", font) + 8)
            for key, button, col, row, shape in pad:
                cx, cy = margin + col * (pw + 2), y0 + row * (cell + CHIP_GAP)
                if shape == "box":                          # OK: normal key box in the middle
                    chips.append((cx, cy + (cell - h) // 2, pw, h, key, "", None, None, shape))
                else:
                    chips.append((cx, cy, pw, cell, key, "", None, None, shape))
            x0 = margin + 3 * (pw + 2) + 8                  # the other keys go right of the pad
            if y0 + 3 * cell + 2 * CHIP_GAP > _h:
                return None
    x, y = x0, y0
    for g in groups:
        key, word, buttons = g[0], g[1], g[2]
        if not any(b in found for b in buttons):
            continue
        lib_UI.setFont(font)
        cw = lib_UI.textWidth(key, font) + 8
        ww = (_gear_size(h) + 3 if word == GEAR else lib_UI.textWidth(word, font) + 3) if word else 0
        if x + cw + ww > _w - margin and x > x0:            # next row
            x = x0
            y += h + CHIP_GAP
        if y + h > _h or x + cw + ww > _w:                  # no room left: try a smaller font
            return None
        chips.append((x, y, cw, h, key, word, g[3] if len(g) > 3 else None,
                      g[4] if len(g) > 4 else None, "box"))
        x += cw + ww + 6
    return chips


def _draw_remote(title, status, profile, found):
    """Remote screen: status line, then only the keys this device type uses and the
    file has (found: set of button labels present). Keys use font 16 when they all
    fit, otherwise font 12."""
    groups, dpad = profile[2], profile[3]
    f12, f16 = _fonts()
    M5.Display.fillScreen(_cBg)
    _draw_bar(title)
    _draw_status(status)
    y0 = BAR_H + STATUS_H + 3
    M5.Display.drawLine(0, y0 - 2, _w, y0 - 2, _cAccent)
    font, size = f16, 16
    chips = _layout_keys(groups, dpad, found, f16, 16, y0)
    if chips is None:
        font, size = f12, 12
        chips = _layout_keys(groups, dpad, found, f12, 12, y0) or []
    for x, y, w, h, key, word, fill, tcolor, shape in chips:
        if shape == "box":
            _draw_chip(x, y, key, font, size, w, fill, tcolor)
        else:
            _draw_arrow(x, y, w, h, shape, key, font, size)
        if word == GEAR:
            g = _gear_size(h)
            _draw_gear(x + w + 3, y + (h - g) // 2, g, _cText)
        elif word:
            lib_UI.setFont(font)
            M5.Display.setCursor(x + w + 3, _text_y(y, h, size))
            M5.Display.print(word, _cText)


def _draw_menu(rows, sel, top, previous=None):
    """rows: (left, right, found); missing buttons are drawn in colorBasic.
    previous: selection before ; or . (only the rows that change are drawn).
    Returns the first row shown (lib_UI.drawList scrolls)."""
    return lib_UI.drawList([r[0] for r in rows], [r[1] for r in rows], sel, top, 0,
                           [_cText if r[2] else _cBasic for r in rows], previous)


def _tab_menu(path, items, rows, targets, sel, status):
    """Button list: ; . move, Enter sends the selected button.
    Returns (key, sel, status) when Tab (go to the remote screen) or Esc (leave) is pressed."""
    top = 0
    previous = None                        # set when only the selection moved: two rows are drawn
    while True:
        if previous is None:
            _draw_bar(status)
        top = _draw_menu(rows, sel, top, previous)
        previous = None
        k = _get_key()
        if k == KEY_UP:
            previous = sel
            sel = (sel - 1) % len(rows)
        elif k == KEY_DOWN:
            previous = sel
            sel = (sel + 1) % len(rows)
        elif k in KEY_ENTER:
            idx = targets[sel]
            if idx is None:
                status = "No " + rows[sel][1] + " in file"
            else:
                status = _send_item(path, items[idx])
        elif k in KEY_TAB or k in KEY_ESC:
            return k, sel, status


def _guess_profile(by_name):
    """Index in PROFILES to pre-select in the type menu, from the names in the file.
    TV names are common (arrows, digits, colors), so audio and light names count double."""
    def count(names):
        n = 0
        for x in names:
            if x in by_name:
                n += 1
        return n
    scores = [count(TV_HINTS), count(AUDIO_HINTS) * 2, count(LIGHT_HINTS) * 2]
    best = max(scores)
    return scores.index(best) if best else 0


def _pick_profile(title, sel):
    """Device type menu, same look as the button list. Returns an index in PROFILES or None (Esc)."""
    rows = [(p[0], "" if p[1] else "list only", True) for p in PROFILES]
    top = 0
    while True:
        _draw_bar("Device type: " + title)
        top = _draw_menu(rows, sel, top)
        k = _get_key()
        if k == KEY_UP:
            sel = (sel - 1) % len(rows)
        elif k == KEY_DOWN:
            sel = (sel + 1) % len(rows)
        elif k in KEY_ENTER:
            return sel
        elif k in KEY_ESC:
            return None


# ---------- public API ----------
def send_file(path):
    """Use a .ir file as a remote: asks the device type, then the remote screen with that
    type's keys (see PROFILES). Tab lists all buttons, Esc returns."""
    _load_settings()
    try:
        items = index_ir_file(path)
    except Exception as e:
        _popup("Read failed: " + str(e))
        return
    if not items:
        _say(["No supported", "signals in file"], "IR")
        return
    labels = _labels(items)
    title = path.rsplit("/", 1)[-1]
    try:
        _get_tx()                     # claim the IR LED now, so a failure shows up at once
    except Exception as e:
        _popup("IR TX failed: " + str(e))
        return

    # first signal for each normalized name
    by_name = {}
    for i in range(len(items)):
        n = _norm(items[i][0])
        if n not in by_name:
            by_name[n] = i

    M5.Display.fillScreen(_cBg)
    p = _pick_profile(title, _guess_profile(by_name))
    if p is None:
        return
    keys = PROFILES[p][1]

    # keyboard keys -> (button, item index or None)
    key_map = {}
    rows, targets, used = [], [], set()
    found = set()                          # buttons of this type that the file has
    for codes, keyLabel, button, names in keys:
        idx = None
        for n in names:
            idx = by_name.get(n)
            if idx is not None:
                break
        for c in codes:
            key_map[c] = (button, idx)
        # button list: the profile's keys first (missing ones greyed)...
        rows.append((keyLabel, button, idx is not None))
        targets.append(idx)
        if idx is not None:
            used.add(idx)
            found.add(button)
    # ...then the file's other signals (Netflix, Flash, Bass+...)
    for i in range(len(items)):
        if i not in used:
            rows.append((labels[i], '', True))
            targets.append(i)

    status = "Ready"
    sel = 0
    if not keys:
        # "Others": only the button list
        M5.Display.fillScreen(_cBg)
        while True:
            k, sel, status = _tab_menu(path, items, rows, targets, sel, status if status != "Ready" else title)
            if k in KEY_ESC:
                return
    _draw_remote(title, status, PROFILES[p], found)
    while True:
        k = _get_key()
        if k in KEY_ESC:
            return
        if k in KEY_TAB:
            k, sel, status = _tab_menu(path, items, rows, targets, sel, status)
            if k in KEY_ESC:
                return
            _draw_remote(title, status, PROFILES[p], found)
            continue
        hit = key_map.get(k)
        if hit is None:
            continue
        button, idx = hit
        if idx is None:
            status = "No " + button + " in file"
        else:
            status = _send_item(path, items[idx])
        _draw_status(status)


def scan_remote():
    """Record signals from a real remote (IR receiver on Grove G1/G2) into SCAN_DIR."""
    _say(["Connect IR receiver", "to Grove, then", "press any key"], "IR scan")
    pins = ["1", "2"]
    p = _choose(pins, "Select pin")
    if p is None:
        return
    fname = _text_entry("Filename to write")
    if not fname:
        return
    pin = Pin(int(pins[p]), Pin.IN)
    rx = UpyIrRx(pin)
    try:
        while True:
            _draw_frame("Scanning (hold Esc)")
            rx.record(wait_ms=2000)
            if rx.get_mode() == UpyIrRx.MODE_DONE_OK:
                name = _text_entry("Signal name")
                if not name:          # empty or Esc -> done
                    return
                _save_scanned(fname, name, rx.get_record_list())
            if _esc_held():
                return
    finally:
        pin.irq(handler=None)         # detach the receiver interrupt