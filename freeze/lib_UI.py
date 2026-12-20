# Screens shared by main_cyberdeck, appsGPS, appsCalendar, lib_TextEditor, appsNotes and toolsFileManager:
# top bar, list, menu, confirmation box, text entry and messages (same look as the appsGPS menu).
# Call loadSettings(kb) once before using the rest (apps with their own colors can call setColors and
# setDisplaySize instead; getKey/menu/textEntry/confirmBox need the kb from loadSettings).

import time
import settings
import M5
from M5 import *

colorBackground = 0x0A0E16   # defaults = Neon theme (settings.THEMES[0]), loadSettings() replaces them
colorText = 0x9FE7F0
colorAccent = 0x8A2A6E
colorBasic = 0x4A5568       # gray, for things that are not available
displayHeight = 135
displayWidth = 240
topPadding = 15            # top bar (font 12)
lineHeight = 22            # list/menu rows (font 16)
kb = None

# fonts: .vlw files in /flash (DejaVu Sans Condensed). Use setFont / textWidth / fontHeight below,
# never M5.Display.textWidth(text, path) or fontHeight(path): M5 takes a font argument there as a
# built-in font object, and a path string makes it read garbage (crash).
FONT_10 = '/flash/res/font/DejaVuSansCd10.vlw'
FONT_12 = '/flash/res/font/DejaVuSansCd12.vlw'
FONT_16 = '/flash/res/font/DejaVuSansCd16.vlw'
FONT_48_DIGITS = '/flash/res/font/DejaVuSansCd48_DigitsOnly.vlw'   # only 0-9 + - , ; . : / \ * ^ M S H D Y m s h d y
FONT_HIDDEN = '/flash/res/font/AlienLines16.vlw'
currentFont = None         # font loaded now, so the same .vlw is not read from flash again
TEXT_Y_12 = 0              # text y in the top bar (baseline 13 px down, as Montserrat 12 at y 1)
TEXT_Y_16 = 2              # text y in a list row (baseline 18 px down, as Montserrat 16 at y + 3)

KEY_UP = (59, 181)         # ';' or Fn+;
KEY_DOWN = (46, 182)       # '.' or Fn+.
KEY_LEFT = (44, 180)       # ',' or Fn+,
KEY_RIGHT = (47, 183)      # '/' or Fn+/
KEY_ENTER = (13, 10)
KEY_ESC = (96, 27)         # Esc key (96), Fn+Esc (27)
KEY_BACKSPACE = 8
FN_KEYS = {181: 59, 182: 46, 183: 47, 180: 44, 27: 96}   # Fn+; Fn+. Fn+/ Fn+, Fn+Esc -> ; . / , Esc
KEYS_SETTLE_MS = 50        # flushKeys(): time for key reads still in the scheduler to arrive

# characters the fonts can't draw are replaced (accents are drawn since the DejaVu fonts)
# only the drawing changes: the text kept by the apps (and saved to files) is not changed
ACCENT_REPLACEMENTS = {
    'á': 'a', 'à': 'a', 'â': 'a', 'ã': 'a', 'ä': 'a', 'å': 'a',
    'é': 'e', 'è': 'e', 'ê': 'e', 'ë': 'e',
    'í': 'i', 'ì': 'i', 'î': 'i', 'ï': 'i',
    'ó': 'o', 'ò': 'o', 'ô': 'o', 'õ': 'o', 'ö': 'o',
    'ú': 'u', 'ù': 'u', 'û': 'u', 'ü': 'u',
    'ç': 'c', 'ñ': 'n', 'ý': 'y',
    'Á': 'A', 'À': 'A', 'Â': 'A', 'Ã': 'A', 'Ä': 'A', 'Å': 'A',
    'É': 'E', 'È': 'E', 'Ê': 'E', 'Ë': 'E',
    'Í': 'I', 'Ì': 'I', 'Î': 'I', 'Ï': 'I',
    'Ó': 'O', 'Ò': 'O', 'Ô': 'O', 'Õ': 'O', 'Ö': 'O',
    'Ú': 'U', 'Ù': 'U', 'Û': 'U', 'Ü': 'U',
    'Ç': 'C', 'Ñ': 'N',
    '\u2013': '-', '\u2014': '-', '\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"',
}


def toColor(value):
    # settings.json can have colors as '0x6600cc' / '6600cc' strings or as numbers
    if isinstance(value, str):
        text = value.strip().lower()
        if text.startswith('0x'):
            text = text[2:]
        return int(text, 16)
    return int(value)


def loadSettings(keyboard):
    # colors, display size and brightness from settings.py
    global kb, colorBackground, colorText, colorAccent, colorBasic, displayHeight, displayWidth
    kb = keyboard
    try:
        cfg = settings.load()
        M5.Display.setBrightness(int(cfg['brightness']) * 255 // 100)
        colorBackground = toColor(cfg['colorBackground'])
        colorText = toColor(cfg['colorText'])
        colorAccent = toColor(cfg['colorAccent'])
        colorBasic = toColor(cfg.get('colorBasic', colorBasic))
        displayHeight = int(cfg['displayHeight'])
        displayWidth = int(cfg['displayWidth'])
    except Exception as e:
        M5.Display.setBrightness(127)
        print('could not load settings', e)
    startAutoOff(keyboard)


def setColors(text, background, accent, basic=None):
    # for apps that keep their own colors (e.g. the launcher theme), so lib_UI draws with the same ones
    global colorText, colorBackground, colorAccent, colorBasic
    colorText = toColor(text)
    colorBackground = toColor(background)
    colorAccent = toColor(accent)
    if basic is not None:
        colorBasic = toColor(basic)


def setDisplaySize(width, height):
    global displayWidth, displayHeight
    displayWidth = int(width)
    displayHeight = int(height)


# ---------- accents (dead keys) ----------
# ' ^ ~ " wait for the next key: a vowel gets the accent (' e = é, ' c = ç, ~ n = ñ...), the same
# key again or space gives the plain character (' ' = '), any other key types both (' k = 'k).
# Used where people type words (textEntry with accents=True, the text editor), not in file
# names, passwords, addresses or the terminal.
ACCENTED_LETTERS = {        # dead key: pairs of letter + accented letter
    "'": "aáeéiíoóuúyýcçAÁEÉIÍOÓUÚYÝCÇ",
    '^': "aâeêiîoôuûAÂEÊIÎOÔUÛ",
    '~': "aãoõnñAÃOÕNÑ",
    '"': "aäeëiïoöuüyÿAÄEËIÏOÖUÜYŸ",
}
DEAD_KEYS = tuple(ACCENTED_LETTERS)
COMPOSED = {}
for deadKey, pairs in ACCENTED_LETTERS.items():
    for pairIndex in range(0, len(pairs), 2):
        COMPOSED[deadKey + pairs[pairIndex]] = pairs[pairIndex + 1]


def composeKey(pending, key):
    # key: a printable key code (32-126); pending: the dead key waiting ('' = none)
    # returns (text to insert, dead key waiting now)
    character = chr(key)
    if pending:
        if character == pending or character == ' ':
            return pending, ''
        accented = COMPOSED.get(pending + character)
        if accented:
            return accented, ''
        if character in DEAD_KEYS:              # ' then ^: the ' is typed, ^ waits
            return pending, character
        return pending + character, ''
    if character in DEAD_KEYS:
        return '', character
    return character, ''


# ---------- auto off ----------
# The Cardputer powers off when no key is pressed for autoOffMinutes (settings 'autoOffMinutes', 0 = never).
# startAutoOff(kb) wraps the keyboard's is_pressed() and get_key(): every app reads its keys with them,
# so each key press counts and the idle time is checked in every app loop, without changing the apps.
# An app that must stay on while nobody types (e.g. a running timer) calls stayAwake() in its loop.
AUTO_OFF_DEFAULT = 5
autoOffMinutes = AUTO_OFF_DEFAULT
lastKeyMs = time.ticks_ms()


def stayAwake():
    global lastKeyMs
    lastKeyMs = time.ticks_ms()


def checkAutoOff():
    if autoOffMinutes > 0 and time.ticks_diff(time.ticks_ms(), lastKeyMs) > autoOffMinutes * 60000:
        M5.Power.powerOff()


def startAutoOff(keyboard, minutes=None):
    # minutes: None = read it from settings
    global autoOffMinutes
    if minutes is None:
        try:
            minutes = int(settings.load().get('autoOffMinutes', AUTO_OFF_DEFAULT))
        except Exception:
            minutes = AUTO_OFF_DEFAULT
    autoOffMinutes = minutes
    stayAwake()
    if keyboard is None or getattr(keyboard, '_autoOffWrapped', False):
        return                       # MatrixKeyboard is a singleton: wrap it once
    isPressed = keyboard.is_pressed
    getKeyCode = keyboard.get_key

    def is_pressed():
        pressed = isPressed()
        if not pressed:
            checkAutoOff()
        return pressed

    def get_key():
        key = getKeyCode()
        if key:
            stayAwake()
        return key

    keyboard.is_pressed = is_pressed
    keyboard.get_key = get_key
    keyboard._autoOffWrapped = True


def getKey():
    # wait for a key; the keyboard driver queues one code per press, so no need to wait for the release
    # (waiting until is_pressed() is False hangs when a second key is already queued: nothing reads it)
    while True:
        M5.update()
        kb.tick()
        if kb.is_pressed():
            return kb.get_key()
        time.sleep_ms(15)


# ---------- keyboard for apps with their own loop ----------
# Read keys with pollKeys() in the app loop, never with kb.set_callback(). The Cardputer ADV keyboard driver
# (hardware/keyboard KeyboardI2C) queues each key press and schedules one callback per press with
# micropython.schedule. That schedule queue holds 4: while the app is busy (drawing, downloading, starting) it
# fills up, the callback is lost, and the key stays queued; from then on each callback reads the key before,
# so one button works as another. Keys pressed while the board resets (the Esc that closed an app) also wait in
# the keyboard chip and are queued at start-up with no callback. Polling reads all that is queued, so nothing
# lags behind; flushKeys() at start-up drops the keys from before.
INT_STUCK_MS = 200         # unstickKeyboard(): INT low this long = its interrupt was lost
intLowSince = None


def unstickKeyboard(keyboard):
    # Cardputer ADV: if the driver loses an interrupt (scheduler queue full), the keyboard chip
    # keeps its INT line low, no new edge comes and the keyboard stops working. A handled
    # interrupt brings INT back up at once, so INT low on two polls INT_STUCK_MS apart means it
    # was lost: read the chip here (this also clears INT).
    global intLowSince
    driver = getattr(keyboard, '_keyboard', None)
    pin = getattr(driver, '_intr_pin', None)
    if pin is None or not hasattr(driver, '_irq_handler'):
        return                 # matrix keyboard (Cardputer): no interrupts
    if pin.value():
        intLowSince = None
    elif intLowSince is None:
        intLowSince = time.ticks_ms()
    elif time.ticks_diff(time.ticks_ms(), intLowSince) > INT_STUCK_MS:
        intLowSince = None
        print('keyboard interrupt was lost, reading the keyboard')
        driver._irq_handler(pin)


def pollKeys(keyboard, handler):
    # calls handler(key) for every queued key, oldest first
    unstickKeyboard(keyboard)
    keyboard.tick()            # reads the matrix keyboard (Cardputer); does nothing on the ADV (interrupts)
    while keyboard.is_pressed():
        key = keyboard.get_key()
        if key:                # 0 = Fn alone or an Fn combination with no meaning
            handler(key)


def flushKeys(keyboard):
    # drops the queued keys (pressed during start-up or before the last reset)
    time.sleep_ms(KEYS_SETTLE_MS)    # scheduled keyboard reads run during the sleep
    keyboard.tick()
    while keyboard.is_pressed():
        keyboard.get_key()


def plainKey(key):
    # Fn+arrows and Fn+Esc as the plain keys, so apps only check 59 46 44 47 96
    return FN_KEYS.get(key, key)


def removeAccents(text):
    # plain ASCII version of text, e.g. to compare 'É' with 'e' (characters not in the table are dropped)
    cleanCharacters = []
    for character in text:
        if ord(character) < 128:
            cleanCharacters.append(character)
        else:
            cleanCharacters.append(ACCENT_REPLACEMENTS.get(character, ''))
    return ''.join(cleanCharacters)


def drawable(code):
    # True when the DejaVu fonts have the character: ASCII, Latin-1, Latin Extended-A, Greek,
    # dashes, quotes, bullet, ellipsis and the arrows <- ^ -> v
    return (32 <= code < 127 or 0xA0 <= code <= 0x17F or 0x391 <= code <= 0x3C9
            or 0x2013 <= code <= 0x2014 or 0x2018 <= code <= 0x201D or 0x2020 <= code <= 0x2022
            or code == 0x2026 or 0x2190 <= code <= 0x2193)


def displayText(text):
    # text as it is drawn: what the fonts have stays (accents too), the rest is dropped (emoji...)
    for character in text:
        if not drawable(ord(character)):
            return ''.join(character for character in text if drawable(ord(character)))
    return text


# ---------- fonts ----------
def setFont(font):
    # font: a .vlw path (FONT_12...) or a built-in font (Widgets.FONTS.ASCII7);
    # a .vlw is read from flash only when another font was used in between
    global currentFont
    if font != currentFont:
        M5.Display.setFont(font)
        currentFont = font


def textWidth(text, font=None):
    # width in pixels of text in font (or in the font in use)
    if font is not None:
        setFont(font)
    return M5.Display.textWidth(text)


def fontHeight(font=None):
    if font is not None:
        setFont(font)
    return M5.Display.fontHeight()


def fitText(text, maxWidth, font):
    # cut text so it fits in maxWidth pixels (characters the font can't draw removed)
    text = displayText(text)
    setFont(font)
    while text and M5.Display.textWidth(text) > maxWidth:
        text = text[:-1]
    return text


# ---------- drawing ----------
def drawTextCentered(text, centerpointX, centerpointY, textColor, font):
    # text centered on the point (centerpointX, centerpointY)
    text = displayText(text)
    setFont(font)
    height = M5.Display.fontHeight() / 2
    width = M5.Display.textWidth(text) / 2
    M5.Display.setCursor(round(centerpointX - width), round(centerpointY - height))
    M5.Display.print(text, textColor)


def drawStatusBar(title='', dateTime=None, wifiState=None):
    # accent bar on top: speaker icon + volume on the left, date and time (or title) in the middle,
    # wifi icon (if wifiState is given, see drawWifiIcon) and battery on the right
    # dateTime is a time.gmtime() tuple
    font = FONT_12
    M5.Display.fillRect(0, 0, displayWidth, topPadding, colorAccent)
    M5.Display.fillRect(3, 4, 3, 5, colorText)
    for i in range(1, 5):
        M5.Display.fillRect(i + 5, 4 - i, 1, i * 2 + 5, colorText)
    drawTextCentered(str(round(Speaker.getVolumePercentage() * 100)), 20, 5, colorText, font)
    if dateTime:
        drawTextCentered(str(dateTime[2]) + '/' + str(dateTime[1]), 60, 5, colorText, font)
        drawTextCentered('%d:%02d' % (dateTime[3], dateTime[4]), displayWidth / 2, 5, colorText, font)
    elif title:
        drawTextCentered(title, displayWidth / 2, 5, colorText, font)
    if wifiState:
        drawWifiIcon(displayWidth - 50, wifiState)
    drawTextCentered(str(Power.getBatteryLevel()) + '%', displayWidth - 20, 5, colorText, font)


def drawTopBar(title, rightText='', leftBox=''):
    # leftBox: small box on the top left before the title, like the 'TAB' box in appsGPS (e.g. 'FN')
    font = FONT_12
    M5.Display.fillRect(0, 0, displayWidth, topPadding, colorAccent)
    setFont(font)
    titleX = 2
    if leftBox:
        boxW = textWidth(leftBox, font) + 6
        M5.Display.fillRect(0, 0, boxW, topPadding, colorBackground)
        M5.Display.setCursor(3, TEXT_Y_12)
        M5.Display.print(leftBox, colorText)
        titleX = boxW + 4
    w = 0
    if rightText:
        rightText = displayText(rightText)
        w = textWidth(rightText, font)
        M5.Display.setCursor(displayWidth - w - 2, TEXT_Y_12)
        M5.Display.print(rightText, colorText)
    M5.Display.setCursor(titleX, TEXT_Y_12)
    M5.Display.print(fitText(title, displayWidth - w - titleX - 8, font), colorText)


def clearBody():
    # everything under the top bar
    M5.Display.fillRect(0, topPadding, displayWidth, displayHeight - topPadding, colorBackground)


def visibleRows(bottomReserved=0):
    return max(1, (displayHeight - topPadding - bottomReserved) // lineHeight)


def drawListRow(options, options2, i, top, selected, rowColors=None):
    # one row of drawList: its background (accent when selected), right column and label
    font = FONT_16
    y = topPadding + (i - top) * lineHeight
    M5.Display.fillRect(0, y, displayWidth, lineHeight, colorAccent if selected else colorBackground)
    setFont(font)
    w = 0
    color = rowColors[i] if rowColors else colorText
    if options2 and str(options2[i]) != '':
        value = displayText(str(options2[i]))
        w = textWidth(value, font)
        if w + textWidth(str(options[i]), font) + 12 > displayWidth:
            value = fitText(value, displayWidth * 2 // 5, font)   # both don't fit: right column gets up to 40%
            w = textWidth(value, font)
        M5.Display.setCursor(displayWidth - w - 4, y + TEXT_Y_16)
        M5.Display.print(value, color)
    M5.Display.setCursor(4, y + TEXT_Y_16)
    M5.Display.print(fitText(str(options[i]), displayWidth - w - 12, font), color)


def drawList(options, options2, index, top, bottomReserved=0, rowColors=None, previousIndex=None):
    # rows under the top bar, the selected one on accent; options2 is the right column (or None / '')
    # bottomReserved: pixels kept free under the list (e.g. for a warning text)
    # rowColors: text color per row (or None = colorText for all), e.g. colorBasic for things not available
    # previousIndex: the row selected when the list was last drawn with this top; when the list
    #   doesn't scroll, only that row and the new one are drawn again (as lib_TextEditor does)
    # returns the first row shown (scrolls only when the selection leaves the visible window)
    rows = visibleRows(bottomReserved)
    newTop = top
    if index < newTop:
        newTop = index
    elif index >= newTop + rows:
        newTop = index - rows + 1
    newTop = max(0, min(newTop, len(options) - rows))
    if previousIndex is not None and newTop == top:
        if previousIndex != index and 0 <= previousIndex < len(options):
            drawListRow(options, options2, previousIndex, top, False, rowColors)
        drawListRow(options, options2, index, top, True, rowColors)
        return top
    M5.Display.fillRect(0, topPadding, displayWidth, displayHeight - topPadding - bottomReserved, colorBackground)
    for i in range(newTop, min(newTop + rows, len(options))):
        drawListRow(options, options2, i, newTop, i == index, rowColors)
    return newTop

def drawListWithHiddenText(options, options2, index, top, bottomReserved=0, previousIndex=None):
    # like drawList, but the right column (options2) is drawn in FONT_HIDDEN in the background color
    # (hidden text). All hidden values are drawn first, then all labels: each font change reads a
    # .vlw file, so the font changes twice per call instead of twice per row.
    # previousIndex: as in drawList, only the old and the new selected rows when the list doesn't scroll
    font = FONT_16
    rows = visibleRows(bottomReserved)
    newTop = top
    if index < newTop:
        newTop = index
    elif index >= newTop + rows:
        newTop = index - rows + 1
    newTop = max(0, min(newTop, len(options) - rows))
    if previousIndex is not None and newTop == top:
        shown = [index]
        if previousIndex != index and 0 <= previousIndex < len(options):
            shown.append(previousIndex)
    else:
        M5.Display.fillRect(0, topPadding, displayWidth, displayHeight - topPadding - bottomReserved, colorBackground)
        shown = range(newTop, min(newTop + rows, len(options)))
    top = newTop
    widths = {}
    for i in shown:
        y = topPadding + (i - top) * lineHeight
        M5.Display.fillRect(0, y, displayWidth, lineHeight, colorAccent if i == index else colorBackground)
        if options2 and str(options2[i]) != '':
            value = displayText(str(options2[i]))
            setFont(FONT_HIDDEN)
            widths[i] = M5.Display.textWidth(value)
            M5.Display.setCursor(displayWidth - widths[i] - 4, y + 3)
            M5.Display.print(value, colorBackground)
    setFont(font)
    for i in shown:
        y = topPadding + (i - top) * lineHeight
        M5.Display.setCursor(4, y + TEXT_Y_16)
        M5.Display.print(fitText(str(options[i]), displayWidth - widths.get(i, 0) - 12, font), colorText)
    return top


def drawWifiIcon(x, state):
    # wifi icon for a top bar: 3 bars, widest on top
    #   'connected'    filled bars (STA connected, or AP on)
    #   'notConnected' outlined bars (STA on but not connected yet)
    #   'off'          filled bars with a / line across (WLAN off)
    if state == 'notConnected':
        M5.Display.drawRect(x, 2, 10, 2, colorText)
        M5.Display.drawRect(x + 2, 5, 6, 2, colorText)
        M5.Display.drawRect(x + 4, 8, 2, 2, colorText)
    else:
        M5.Display.fillRect(x, 2, 10, 2, colorText)
        M5.Display.fillRect(x + 2, 5, 6, 2, colorText)
        M5.Display.fillRect(x + 4, 8, 2, 2, colorText)
    if state == 'off':
        # / from bottom left to top right, 2 px thick, with an accent colored edge so it stands out from the bars
        M5.Display.drawLine(x - 1, 12, x + 11, 0, colorAccent)
        M5.Display.drawLine(x + 1, 12, x + 13, 0, colorAccent)
        M5.Display.drawLine(x, 12, x + 12, 0, colorText)
        M5.Display.drawLine(x, 11, x + 11, 0, colorText)


# ---------- screens ----------
def menu(title, options, options2=None, rightText=''):
    # returns the index of the chosen option, or None when Esc is pressed
    # the screen is drawn once; moving the selection redraws only the two rows that change
    index = 0
    top = 0
    drawTopBar(title, rightText)
    top = drawList(options, options2, index, top)
    while True:
        key = getKey()
        previousIndex = index
        if key in KEY_UP:
            index = (index - 1) % len(options)
        elif key in KEY_DOWN:
            index = (index + 1) % len(options)
        elif key in KEY_ENTER:
            return index
        elif key in KEY_ESC:
            return None
        else:
            continue
        top = drawList(options, options2, index, top, 0, None, previousIndex)


def showMessage(text, title='Info'):
    # message under the top bar, waits for any key
    font = FONT_16
    drawTopBar(title)
    clearBody()
    setFont(font)
    text = displayText(text)   # before cutting in parts, so the part lengths match the text
    y = topPadding + TEXT_Y_16
    while text and y < displayHeight - 2 * lineHeight:   # long messages go on more lines
        part = fitText(text, displayWidth - 8, font)
        M5.Display.setCursor(4, y)
        M5.Display.print(part, colorText)
        text = text[len(part):]
        y += lineHeight
    M5.Display.setCursor(4, y)
    M5.Display.print('Press any key', colorText)
    getKey()


def showError(e):
    # an app crashed: the traceback goes to the serial port, the error on the screen
    import sys
    sys.print_exception(e)
    try:
        font = FONT_12
        M5.Display.fillScreen(colorBackground)
        setFont(font)
        M5.Display.setCursor(4, 4)
        M5.Display.print('Error - see the serial port', colorText)
        text = displayText(type(e).__name__ + ': ' + str(e))
        y = 24
        while text and y < displayHeight - 16:
            part = fitText(text, displayWidth - 8, font) or text[0]   # never stuck on an empty part
            M5.Display.setCursor(4, y)
            M5.Display.print(part, colorText)
            text = text[len(part):]
            y += 16
    except Exception:
        pass                   # the screen itself failed: the serial port still has the traceback


def drawTextEntry(title, text, pendingAccent=''):
    # pendingAccent: dead key waiting for its letter, shown before the cursor ('_)
    font = FONT_16
    drawTopBar(title)
    clearBody()
    setFont(font)
    # show the end of the text if it doesn't fit
    shown = displayText(text) + pendingAccent + '_'
    while len(shown) > 1 and textWidth(shown, font) > displayWidth - 8:
        shown = shown[1:]
    M5.Display.setCursor(4, topPadding + TEXT_Y_16)
    M5.Display.print(shown, colorText)
    setFont(FONT_12)
    M5.Display.setCursor(4, displayHeight - 31)
    M5.Display.print('Enter: OK', colorText)
    M5.Display.setCursor(4, displayHeight - 16)
    M5.Display.print('Esc: cancel', colorText)


def textEntry(title, text='', allowSlash=False, accents=False):
    # returns the typed text, or None when Esc is pressed
    # accents=True: ' ^ ~ " are dead keys (see composeKey); keep it False for file names,
    # passwords, addresses and anything sent to another system
    pending = ''
    while True:
        drawTextEntry(title, text, pending)
        key = getKey()
        if key in KEY_ENTER:
            return text + pending
        elif key in KEY_ESC:
            return None
        elif key == KEY_BACKSPACE:
            if pending:
                pending = ''                     # drop the accent that was waiting
            else:
                text = text[:-1]
        elif 32 <= key < 127 and (allowSlash or chr(key) != '/'):
            if accents:
                typed, pending = composeKey(pending, key)
                text += typed
            else:
                text += chr(key)


def drawConfirmBox(title, text, yesSelected):
    # box in the middle of the screen with No / Yes buttons, the selected one is filled
    font = FONT_16
    boxX = 10
    boxY = topPadding + 8
    boxW = displayWidth - 20
    boxH = displayHeight - topPadding - 16
    M5.Display.fillRect(boxX, boxY, boxW, boxH, colorBackground)
    M5.Display.drawRect(boxX, boxY, boxW, boxH, colorAccent)
    M5.Display.drawRect(boxX + 1, boxY + 1, boxW - 2, boxH - 2, colorAccent)
    setFont(font)
    M5.Display.setCursor(boxX + 8, boxY + 5)
    M5.Display.print(fitText(title, boxW - 16, font), colorText)
    M5.Display.setCursor(boxX + 8, boxY + 27)
    M5.Display.print(fitText(text, boxW - 16, font), colorText)
    buttonW = 70
    buttonH = 22
    buttonY = boxY + boxH - buttonH - 8
    for label, x, selected in (('No', boxX + 12, not yesSelected), ('Yes', boxX + boxW - buttonW - 12, yesSelected)):
        if selected:
            M5.Display.fillRect(x, buttonY, buttonW, buttonH, colorAccent)
        else:
            M5.Display.fillRect(x, buttonY, buttonW, buttonH, colorBackground)
            M5.Display.drawRect(x, buttonY, buttonW, buttonH, colorAccent)
        w = textWidth(label, font)
        M5.Display.setCursor(x + (buttonW - w) // 2, buttonY + TEXT_Y_16)
        M5.Display.print(label, colorText)


def confirmBox(title, text):
    # returns True only when Yes is selected and Enter pressed; starts on No so a stray Enter doesn't delete
    yesSelected = False
    while True:
        drawConfirmBox(title, text, yesSelected)
        key = getKey()
        if key in KEY_LEFT or key in KEY_RIGHT or key in KEY_UP or key in KEY_DOWN:   # any arrow switches No <-> Yes
            yesSelected = not yesSelected
        elif key in KEY_ENTER:
            return yesSelected
        elif key in KEY_ESC:
            return False
