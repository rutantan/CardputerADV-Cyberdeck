# toolsBTKeyboard.py - the Cardputer as a Bluetooth LE keyboard and remote (HID over GATT)
#
# Pair it once on the TV (Android TV / Google TV: Settings > Remotes & accessories > Pair
# accessory; it shows up as BT_NAME). The bond is kept in SECRETS_PATH, so the TV connects
# again by itself the next time the app runs. Works with phones and computers too.
#
# Three modes, Fn+Tab goes to the next one (plain Tab too in the TV modes, which need no Tab key):
#   TV REMOTE  the same keys as the IR remote's TV screen (lib_IRremote): ; , . / arrows,
#              Enter OK, Backspace back, h home, m mute, - = volume, [ ] channel, p play/pause...
#   TV TYPE    every key types; Fn+key sends the TV keys of FN_KEYS + FN_TV (Fn+H home,
#              Fn+Backspace back, Fn+= volume up, Fn+S settings...)
#   ANDROID    every key types, Tab too; Fn+key sends FN_KEYS + FN_ANDROID (Fn+A recent apps,
#              Fn+N notifications, Fn+S screenshot...)
# In the typing modes Shift, Ctrl and Alt work as on a keyboard, Opt is Meta (the Windows /
# Search key, for Android's Meta shortcuts), Fn+; , . / are the arrows and Fn+Esc is Esc.
# Esc (the ` key) leaves the app; Opt+Backspace forgets the paired devices.
# Fn+letter: the ADV keyboard driver gives code 0 for it, but the event keeps the key's place,
# so readKeys() looks the key up in the driver's map (no Fn+letter on the old Cardputer).
#
# Needs a firmware with Bluetooth (build_firmware.sh: REMOVE_BLUETOOTH=0).

import time
import struct
import machine
import binascii
import json
import M5
from M5 import *
from hardware import MatrixKeyboard
from micropython import const
import lib_UI

BT_NAME = 'Cardputer Keyboard'
SECRETS_PATH = '/flash/bt_keyboard_secrets.json'

# ---------- BLE constants ----------
_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)
_IRQ_ENCRYPTION_UPDATE = const(28)
_IRQ_GET_SECRET = const(29)
_IRQ_SET_SECRET = const(30)

_F_READ = const(0x0002)
_F_WRITE_NO_RESPONSE = const(0x0004)
_F_WRITE = const(0x0008)
_F_NOTIFY = const(0x0010)
_F_READ_ENCRYPTED = const(0x0200)
_F_WRITE_ENCRYPTED = const(0x1000)
_R = _F_READ | _F_READ_ENCRYPTED                    # readable once the link is encrypted (makes the host pair)
_W = _F_WRITE | _F_WRITE_NO_RESPONSE | _F_WRITE_ENCRYPTED

_IO_NO_INPUT_OUTPUT = const(3)                      # "just works" pairing: nothing to type on either side
_ADV_INTERVAL_US = const(50000)

# ---------- HID report map: keyboard (report 1) + consumer control (report 2) ----------
REPORT_MAP = bytes((
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01,             # Generic Desktop, Keyboard, Application
    0x85, 0x01,                                     #   Report ID 1
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7,             #   modifiers: Ctrl Shift Alt GUI (left, right)
    0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x08, 0x81, 0x01,             #   reserved byte
    0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01, 0x29, 0x05, 0x91, 0x02,   # LEDs (output)
    0x95, 0x01, 0x75, 0x03, 0x91, 0x01,             #   LED padding
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, # 6 keys
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,
    0xC0,
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01,             # Consumer, Consumer Control, Application
    0x85, 0x02,                                     #   Report ID 2
    0x15, 0x00, 0x26, 0xFF, 0x03, 0x19, 0x00, 0x2A, 0xFF, 0x03,   # one 16-bit usage, 0-0x3FF
    0x75, 0x10, 0x95, 0x01, 0x81, 0x00,
    0xC0,
))

# ASCII -> HID usage (US layout); bit 0x80 = with Shift. From hardware/keyboard/asciimap.py.
ASCII_TO_HID = (
    b"\x00\x00\x00\x00\x00\x00\x00\x00\x2a\x2b\x28\x00\x00\x00\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    b"\x2c\x9e\xb4\xa0\xa1\xa2\xa4\x34\xa6\xa7\xa5\xae\x36\x2d\x37\x38"
    b"\x27\x1e\x1f\x20\x21\x22\x23\x24\x25\x26\xb3\x33\xb6\x2e\xb7\xb8"
    b"\x9f\x84\x85\x86\x87\x88\x89\x8a\x8b\x8c\x8d\x8e\x8f\x90\x91\x92"
    b"\x93\x94\x95\x96\x97\x98\x99\x9a\x9b\x9c\x9d\x2f\x31\x30\xa3\xad"
    b"\x35\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f\x10\x11\x12"
    b"\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\xaf\xb1\xb0\xb5\x00"
)
MOD_CTRL, MOD_SHIFT, MOD_ALT, MOD_OPT = 0x01, 0x02, 0x04, 0x08     # driver's modifier mask (left keys)

# keyboard usages for the keys that are not ASCII
HID_ENTER, HID_ESC, HID_BACKSPACE, HID_DELETE = 0x28, 0x29, 0x2A, 0x4C
HID_ARROWS = {181: 0x52, 182: 0x51, 180: 0x50, 183: 0x4F}         # Fn+; . , / -> up down left right

# consumer usages (Android maps them through its Generic.kl)
C_HOME, C_BACK, C_MENU, C_SEARCH = 0x223, 0x224, 0x040, 0x221
C_VOL_UP, C_VOL_DN, C_MUTE = 0x0E9, 0x0EA, 0x0E2
C_PLAY_PAUSE, C_NEXT, C_PREV, C_STOP = 0x0CD, 0x0B5, 0x0B6, 0x0B7
C_CH_UP, C_CH_DN, C_POWER = 0x09C, 0x09D, 0x030
C_SETTINGS = 0x09F       # what Haier's Google TV remote sends for its gear; other TVs may ignore it

MOD_GUI = 0x08            # HID Left GUI (Meta) bit: the same bit as the driver's Opt
HID_TAB = 0x2B

# typing modes: Fn + key -> ('c', consumer usage, name) or ('k', keyboard usage, modifiers, name)
FN_KEYS = {
    ord('h'): ('c', C_HOME, 'Home'), 127: ('c', C_BACK, 'Back'),        # Fn+Backspace gives 127
    ord('='): ('c', C_VOL_UP, 'Vol +'), ord('-'): ('c', C_VOL_DN, 'Vol -'), ord('m'): ('c', C_MUTE, 'Mute'),
    ord('p'): ('c', C_PLAY_PAUSE, 'Play/Pause'), ord(']'): ('c', C_NEXT, 'Next'), ord('['): ('c', C_PREV, 'Prev'),
    ord('f'): ('c', C_SEARCH, 'Search'),
}
FN_TV = {
    ord('s'): ('c', C_SETTINGS, 'Settings'), ord('n'): ('c', C_MENU, 'Menu'),
    ord('o'): ('c', C_POWER, 'Power'),
}
FN_ANDROID = {   # Android's keyboard shortcuts (Meta = the Windows / Search key)
    ord('a'): ('k', HID_TAB, MOD_GUI, 'Recent apps'),
    ord('n'): ('k', 0x11, MOD_GUI, 'Notifications'),                    # Meta+N
    ord('s'): ('k', 0x16, MOD_GUI | MOD_CTRL, 'Screenshot'),            # Meta+Ctrl+S
    ord('k'): ('k', 0x38, MOD_GUI, 'Shortcut list'),                    # Meta+/
    ord(' '): ('k', 0x2C, MOD_CTRL, 'Language'),                        # Ctrl+Space: next keyboard layout
    ord('l'): ('k', 0x0F, MOD_GUI, 'Lock'),                             # Meta+L (Android 15 and newer)
    ord('b'): ('k', 0x05, MOD_GUI, 'Browser'),                          # Meta+B
    ord('o'): ('c', C_POWER, 'Power'),
}

# REMOTE mode: key -> ('c', consumer usage) or ('k', keyboard usage), with its name
REMOTE_KEYS = {
    59: ('k', 0x52, 'Up'), 46: ('k', 0x51, 'Down'), 44: ('k', 0x50, 'Left'), 47: ('k', 0x4F, 'Right'),
    181: ('k', 0x52, 'Up'), 182: ('k', 0x51, 'Down'), 180: ('k', 0x50, 'Left'), 183: ('k', 0x4F, 'Right'),
    13: ('k', HID_ENTER, 'OK'), 10: ('k', HID_ENTER, 'OK'),
    8: ('c', C_BACK, 'Back'), 27: ('c', C_BACK, 'Back'),
    ord('h'): ('c', C_HOME, 'Home'), ord('m'): ('c', C_MUTE, 'Mute'),
    ord('-'): ('c', C_VOL_DN, 'Vol -'), ord('_'): ('c', C_VOL_DN, 'Vol -'),
    ord('='): ('c', C_VOL_UP, 'Vol +'), ord('+'): ('c', C_VOL_UP, 'Vol +'),
    ord('['): ('c', C_CH_DN, 'Ch -'), ord(']'): ('c', C_CH_UP, 'Ch +'),
    ord('p'): ('c', C_PLAY_PAUSE, 'Play/Pause'), ord('s'): ('c', C_SETTINGS, 'Settings'),
    ord('n'): ('c', C_MENU, 'Menu'), ord('f'): ('c', C_SEARCH, 'Search'), ord('o'): ('c', C_POWER, 'Power'),
}
for _d in range(10):
    REMOTE_KEYS[48 + _d] = ('k', 0x27 if _d == 0 else 0x1D + _d, str(_d))

KEY_EXIT = 96            # the Esc (`) key
KEY_TAB = 9              # readKeys() gives 9 for Tab on both Cardputers
TAB_POSITION = (1, 0)    # the ADV sends Tab as 0x2B = '+': only its place tells them apart
KEY_FORGET = 8           # Opt+Backspace

MODES = ('TV REMOTE', 'TV TYPE', 'ANDROID')
HELP = {
    'TV REMOTE': (';,./ arrows  Enter OK  Bksp back  h home',
                  'm mute  -/= vol  [/] ch  p play  s settings',
                  'n menu  Tab mode  ` exit'),
    'TV TYPE': ('Fn+;,./ arrows  Fn+Bksp back  Fn+H home',
                'Fn+-/= vol  Fn+M mute  Fn+P play',
                'Fn+S settings  Fn+N menu  Tab mode  ` exit'),
    'ANDROID': ('Fn+Bksp back  Fn+H home  Fn+A apps',
                'Fn+N notifications  Fn+S screenshot',
                'Fn+-/= vol  Opt=Meta  Fn+Tab mode  ` exit'),
}

try:
    from hardware.keyboard import _key_value_map    # (row, col) -> key, for Fn+key on the ADV
except ImportError:
    _key_value_map = None

kb = None
ble = None
conn = None              # connection handle of the host, or None
encrypted = False
handles = {}
secrets = {}             # (sec_type, key bytes) -> value bytes, kept in SECRETS_PATH
secretsDirty = False
mode = MODES[0]
typed = ''               # what was typed in TYPE mode (shown on screen)
lastSent = ''
needsDraw = True


# ---------- bonds (so the TV reconnects without pairing again) ----------
def loadSecrets():
    global secrets
    secrets = {}
    try:
        with open(SECRETS_PATH) as f:
            for secType, key, value in json.load(f):
                secrets[(secType, binascii.unhexlify(key))] = binascii.unhexlify(value)
    except (OSError, ValueError):
        pass


def saveSecrets():
    global secretsDirty
    secretsDirty = False
    try:
        with open(SECRETS_PATH, 'w') as f:
            json.dump([(t, binascii.hexlify(k).decode(), binascii.hexlify(v).decode())
                       for (t, k), v in secrets.items()], f)
    except OSError as e:
        print('could not save the bonds', e)


# ---------- BLE ----------
def irq(event, data):
    global conn, encrypted, secretsDirty, needsDraw
    if event == _IRQ_CENTRAL_CONNECT:
        conn, encrypted = data[0], False
        needsDraw = True
        try:
            ble.gap_pair(conn)      # ask for encryption (a bonded host re-encrypts, a new one pairs)
        except OSError:
            pass
    elif event == _IRQ_CENTRAL_DISCONNECT:
        conn, encrypted = None, False
        needsDraw = True
        advertise()
    elif event == _IRQ_ENCRYPTION_UPDATE:
        encrypted = bool(data[1])
        needsDraw = True
    elif event == _IRQ_GET_SECRET:
        secType, index, key = data
        if key is None:             # the index-th secret of this type
            i = 0
            for (t, _k), value in secrets.items():
                if t == secType:
                    if i == index:
                        return value
                    i += 1
            return None
        return secrets.get((secType, bytes(key)), None)
    elif event == _IRQ_SET_SECRET:
        secType, key, value = data
        key = (secType, bytes(key))
        if value is None:
            secrets.pop(key, None)
        else:
            secrets[key] = bytes(value)
        secretsDirty = True         # written to flash from the main loop, not from the BLE task
        return True
    elif event == _IRQ_GATTS_WRITE:
        pass                        # LEDs, protocol mode, control point: nothing to do


def advertise():
    adv = bytes((2, 0x01, 0x06))                     # LE general discoverable, no classic BT
    adv += bytes((3, 0x19, 0xC1, 0x03))              # appearance: keyboard
    adv += bytes((3, 0x03, 0x12, 0x18))              # 16-bit services: HID
    name = BT_NAME.encode()
    resp = bytes((len(name) + 1, 0x09)) + name       # full name in the scan response
    try:
        ble.gap_advertise(_ADV_INTERVAL_US, adv_data=adv, resp_data=resp)
    except OSError as e:
        print('advertise failed', e)


def startBle():
    global ble, handles
    import bluetooth
    UUID = bluetooth.UUID
    ble = bluetooth.BLE()
    ble.active(True)
    ble.config(gap_name=BT_NAME)
    ble.config(bond=True, le_secure=True, mitm=False, io=_IO_NO_INPUT_OUTPUT)
    ble.irq(irq)
    hid = (UUID(0x1812), (
        (UUID(0x2A4A), _R),                                              # HID information
        (UUID(0x2A4B), _R),                                              # report map
        (UUID(0x2A4C), _F_WRITE_NO_RESPONSE | _F_WRITE_ENCRYPTED),       # control point
        (UUID(0x2A4D), _R | _F_NOTIFY, ((UUID(0x2908), _R),)),           # keyboard input (report 1)
        (UUID(0x2A4D), _R | _F_NOTIFY, ((UUID(0x2908), _R),)),           # consumer input (report 2)
        (UUID(0x2A4D), _R | _W, ((UUID(0x2908), _R),)),                  # keyboard LEDs (output 1)
        (UUID(0x2A4E), _R | _F_WRITE_NO_RESPONSE | _F_WRITE_ENCRYPTED),  # protocol mode
    ))
    info = (UUID(0x180A), (
        (UUID(0x2A29), _F_READ),                                         # manufacturer
        (UUID(0x2A50), _F_READ),                                         # PnP ID
    ))
    battery = (UUID(0x180F), (
        (UUID(0x2A19), _F_READ | _F_NOTIFY),                             # battery level
    ))
    (h_info, h_map, h_ctrl, h_kb, h_kb_ref, h_cc, h_cc_ref, h_led, h_led_ref, h_proto), \
        (h_maker, h_pnp), (h_batt,) = ble.gatts_register_services((hid, info, battery))
    ble.gatts_write(h_info, b'\x11\x01\x00\x02')                         # HID 1.11, no country, connectable
    ble.gatts_set_buffer(h_map, len(REPORT_MAP))
    ble.gatts_write(h_map, REPORT_MAP)
    ble.gatts_write(h_kb, bytes(8))
    ble.gatts_write(h_kb_ref, b'\x01\x01')                               # report 1, input
    ble.gatts_write(h_cc, bytes(2))
    ble.gatts_write(h_cc_ref, b'\x02\x01')                               # report 2, input
    ble.gatts_write(h_led, b'\x00')
    ble.gatts_write(h_led_ref, b'\x01\x02')                              # report 1, output
    ble.gatts_write(h_proto, b'\x01')                                    # report protocol
    ble.gatts_write(h_maker, b'M5Stack')
    ble.gatts_write(h_pnp, struct.pack('<BHHH', 0x02, 0x303A, 0x8001, 0x0100))   # USB VID 303A (Espressif)
    try:
        ble.gatts_write(h_batt, bytes((max(0, min(100, Power.getBatteryLevel())),)))
    except Exception:
        ble.gatts_write(h_batt, b'\x64')
    handles = {'kb': h_kb, 'cc': h_cc}
    advertise()


def notify(handle, data):
    # the TV only takes reports over an encrypted link; a full buffer is retried a few times
    if conn is None or not encrypted:
        return False
    for _ in range(5):
        try:
            ble.gatts_notify(conn, handle, data)
            return True
        except OSError:
            time.sleep_ms(10)
    return False


def sendKey(usage, modifiers=0):
    # press and release of one key (keyboard report 1: modifiers, reserved, 6 keys)
    ok = notify(handles['kb'], bytes((modifiers, 0, usage, 0, 0, 0, 0, 0)))
    time.sleep_ms(8)
    notify(handles['kb'], bytes(8))
    return ok


def sendConsumer(usage):
    ok = notify(handles['cc'], struct.pack('<H', usage))
    time.sleep_ms(8)
    notify(handles['cc'], b'\x00\x00')
    return ok


def forgetBonds():
    global secrets
    secrets = {}
    saveSecrets()
    try:
        if conn is not None:
            ble.gap_disconnect(conn)
    except OSError:
        pass


# ---------- keys ----------
def readKeys():
    # (key code, modifier mask, Fn held) for every queued key. The ADV driver keeps the
    # modifiers (Ctrl/Opt/Alt) in each event, and gives code 0 for Fn+key: its place in the
    # key map says which key it was. The old Cardputer gives the code only.
    lib_UI.unstickKeyboard(kb)
    kb.tick()
    events = getattr(getattr(kb, '_keyboard', None), '_keyevents', None)
    out = []
    if events is not None:
        while events:
            e = events.pop(0)
            if (e.row, e.col) == TAB_POSITION:
                out.append((KEY_TAB, e.modifier_mask, not e.keycode))  # Fn+Tab gives code 0
            elif e.keycode in (27, 127, 180, 181, 182, 183):     # Fn+Esc, Fn+Del, Fn+arrows
                out.append((e.keycode, e.modifier_mask, True))
            elif e.keycode:
                if e.keycode < 0x80:                              # not Shift/Ctrl/Opt/Alt alone
                    out.append((e.keycode, e.modifier_mask, False))
            elif _key_value_map is not None and (e.row, e.col) != (2, 0):   # Fn+key (not Fn alone)
                key = _key_value_map[e.row][e.col].first
                if key < 0x80:
                    out.append((key, e.modifier_mask, True))
    else:
        while kb.is_pressed():
            k = kb.get_key()
            if k:
                out.append((k, 0, k in (27, 127, 180, 181, 182, 183)))
    return out


def send(hit):
    # hit: ('c', consumer usage, name) or ('k', keyboard usage, modifiers, name)
    if hit[0] == 'c':
        sendConsumer(hit[1])
    else:
        sendKey(hit[1], hit[2])
    return hit[-1]


def typeKey(key, mods, fn):
    # TV TYPE and ANDROID modes: returns what was sent, for the screen
    global typed
    if fn:
        k = key | 0x20 if 65 <= key <= 90 else key
        hit = (FN_ANDROID if mode == 'ANDROID' else FN_TV).get(k) or FN_KEYS.get(k)
        if hit:
            return send(hit)
        if key in HID_ARROWS:
            sendKey(HID_ARROWS[key])
            return ('Up', 'Down', 'Left', 'Right')[(181, 182, 180, 183).index(key)]
        if key == 27:
            sendKey(HID_ESC)
            return 'Esc'
        return ''
    hidMods = mods & (MOD_CTRL | MOD_ALT | MOD_GUI)       # Opt is Meta
    if key == KEY_TAB:
        sendKey(HID_TAB, hidMods)
        return ('Alt+' if mods & MOD_ALT else 'Meta+' if mods & MOD_GUI else '') + 'Tab'
    if key in (13, 10):
        sendKey(HID_ENTER, hidMods)
        typed = ''
        return 'Enter'
    if key == 8:
        sendKey(HID_BACKSPACE, hidMods)
        typed = typed[:-1]
        return 'Backspace'
    if 32 <= key < 127:
        code = ASCII_TO_HID[key]
        if not code:
            return ''
        if code & 0x80:
            hidMods |= MOD_SHIFT
        sendKey(code & 0x7F, hidMods)
        if hidMods & (MOD_CTRL | MOD_ALT | MOD_GUI):
            return ('Ctrl+' if mods & MOD_CTRL else 'Alt+' if mods & MOD_ALT else 'Meta+') + chr(key)
        typed = (typed + chr(key))[-60:]
        return chr(key)
    return ''


def remoteKey(key, fn):
    k = key | 0x20 if 65 <= key <= 90 else key
    hit = REMOTE_KEYS.get(k)
    if fn and k in FN_KEYS:                  # Fn+H, Fn+= ... as in the typing modes
        return send(FN_KEYS[k])
    if not hit:
        return ''
    if hit[0] == 'c':
        sendConsumer(hit[1])
    else:
        sendKey(hit[1])
    return hit[2]


# ---------- screen ----------
def statusText():
    if conn is None:
        return 'Pair "%s" on the TV' % BT_NAME if not secrets else 'Waiting for the TV...'
    return 'Connected' if encrypted else 'Pairing...'


def draw():
    global needsDraw
    needsDraw = False
    w, h = lib_UI.displayWidth, lib_UI.displayHeight
    M5.Display.startWrite()
    lib_UI.drawTopBar('BT Keyboard', mode, 'TAB')
    lib_UI.clearBody()
    y = lib_UI.topPadding + 2
    lib_UI.setFont(lib_UI.FONT_16)
    M5.Display.setCursor(4, y)
    M5.Display.print(lib_UI.fitText(statusText(), w - 8, lib_UI.FONT_16),
                     lib_UI.colorText if conn is not None and encrypted else lib_UI.colorBasic)
    y += lib_UI.lineHeight
    M5.Display.drawLine(0, y - 2, w, y - 2, lib_UI.colorAccent)
    if mode != 'TV REMOTE':
        text = typed
        while text and lib_UI.textWidth(text, lib_UI.FONT_16) > w - 14:
            text = text[1:]                  # the end of the text stays in view
        M5.Display.setCursor(4, y + 2)
        M5.Display.print(text + '_', lib_UI.colorText)
    if lastSent:
        lib_UI.setFont(lib_UI.FONT_12)
        M5.Display.setCursor(4, y + 24)
        M5.Display.print(lib_UI.fitText('Sent: ' + lastSent, w - 8, lib_UI.FONT_12), lib_UI.colorBasic)
    lib_UI.setFont(lib_UI.FONT_12)
    lines = HELP[mode]
    for i in range(len(lines)):
        M5.Display.setCursor(4, h - 14 * (len(lines) - i))
        M5.Display.print(lib_UI.fitText(lines[i], w - 8, lib_UI.FONT_12), lib_UI.colorText)
    M5.Display.endWrite()


# ---------- app ----------
def setup():
    global kb
    M5.begin()
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)
    lib_UI.flushKeys(kb)
    loadSecrets()
    try:
        startBle()
    except ImportError:
        lib_UI.showMessage('This firmware has no Bluetooth (build it with REMOVE_BLUETOOTH=0).',
                           'BT Keyboard')
        machine.reset()


def leave():
    try:
        if conn is not None:
            ble.gap_disconnect(conn)
        ble.active(False)
    except Exception:
        pass
    machine.reset()


def loop():
    global mode, lastSent, needsDraw
    for key, mods, fn in readKeys():
        if key == KEY_EXIT and not fn:
            if lib_UI.confirmBox('BT Keyboard', 'Leave the keyboard?'):
                leave()
            needsDraw = True
            continue
        # Fn+Tab: next mode everywhere; plain Tab too in the TV modes (Android types it)
        if key == KEY_TAB and not mods and (fn or mode != 'ANDROID'):
            mode = MODES[(MODES.index(mode) + 1) % len(MODES)]
            needsDraw = True
            continue
        if key == KEY_FORGET and mods & MOD_OPT and not fn:
            if lib_UI.confirmBox('BT Keyboard', 'Forget the paired devices?'):
                forgetBonds()
            needsDraw = True
            continue
        sent = remoteKey(key, fn) if mode == 'TV REMOTE' else typeKey(key, mods, fn)
        if sent:
            lastSent = sent if conn is not None and encrypted else sent + ' (not connected)'
            needsDraw = True
    if secretsDirty:
        saveSecrets()
    if needsDraw:
        draw()
    time.sleep_ms(10)


def main():
    try:
        setup()
        while True:
            loop()
    except (Exception, KeyboardInterrupt) as e:
        lib_UI.showError(e)


if __name__ == '__main__':
    main()
