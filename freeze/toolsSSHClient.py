# SSH client: logs in to user@host[:port] with a password over WiFi (WiFi from the OS settings)
# and opens a shell. The output uses the NK57 monospace font (48x9); you type in the input line
# at the bottom and Enter sends it.
#
# Keys in the shell:
#   Enter          send the input line (it is kept in the history)
#   Fn+;  Fn+.     previous / next input from the history (up / down)
#   Fn+,  Fn+/     scroll the output back / forward
#   Tab            send the input line + Tab (shell completion)
#   Backspace      delete in the input line; when it is empty, Backspace goes to the host
#   Ctrl+letter    send that control key at once (Ctrl+C, Ctrl+D, Ctrl+Z, Ctrl+L...)
#   Fn+Esc         send Esc to the host (top, vim, less...)
#   Esc            types ` (what the key has printed on it)
#   Ctrl+Esc       menu with these shortcuts, the last option is Quit
#
# History: the last 50 inputs, in /sd/cyberdeck/sshclient.txt when there is an SD card
# (only in memory without it). An input typed when the shell shows a password prompt is not kept.
# Known hosts (host key fingerprints, last host used): /sd/cyberdeck/sshknownhosts.txt, or
# /flash/sshknownhosts.txt without an SD card.

import gc
import time
import binascii
import machine
import M5
from M5 import *
from hardware import MatrixKeyboard
import settings
import lib_UI
import lib_Files
import lib_WiFi
import lib_SSH
import lib_Terminal

CYBERDECK_FOLDER = '/sd/cyberdeck'
HISTORY_PATH = '/sd/cyberdeck/sshclient.txt'
KNOWN_HOSTS_SD = '/sd/cyberdeck/sshknownhosts.txt'
KNOWN_HOSTS_FLASH = '/flash/sshknownhosts.txt'
HISTORY_MAX = 50
SCROLLBACK_ROWS = 100
TERM_TYPE = 'vt100'

# terminal font: monospace .vlw, every character 5 px wide; capitals 8 px, 12 px from the
# print position to the baseline (see the shell screen part for how the rows are placed)
TERM_FONT = '/flash/res/font/DejaVuSansCd10.vlw'
CHAR_W = 5                 # 48 columns
CHAR_H = 11                # row height: 9 rows
TEXT_Y = -4                # text printed this far above the row top: baseline 8 px into the row
TALL = 4                   # how far the tall glyphs go above the row top: [ ] { } 4 px, ( ) | 3, $ / \ 2
KEY_FN_UP = 181            # Fn+;
KEY_FN_DOWN = 182          # Fn+.
KEY_FN_LEFT = 180          # Fn+,
KEY_FN_RIGHT = 183         # Fn+/
KEY_TAB = 9
KEY_DEL = 127              # Fn+Backspace on the ADV keyboard
KEY_FN_ESC = 27            # Fn+Esc: sent to the host as Esc
CTRL_ESC_KEYS = (96, 126, 27)   # Esc key with Ctrl ('~' on the first Cardputer: Ctrl works like Shift there)
CTRL_MASK = 0x11           # left / right Ctrl in the ADV keyboard modifier mask

kb = None
sdMounted = False
knownHostsPath = KNOWN_HOSTS_FLASH

history = []               # oldest first
historyIndex = 0           # len(history) = the line being typed, not a history entry
draft = ''                 # what was typed before browsing the history

client = None
term = None
inputText = ''
sentPart = ''              # text already sent with Tab since the last Enter (for the history)
scrollOffset = 0           # rows scrolled back, 0 = live screen
title = ''
columns = 40
rows = 13
termTop = 18
inputTop = 124
separatorY = 120
termFontLoaded = False
lastCursor = (0, 0)
lastBatteryDraw = 0
topBarText = None


# ---------- files ----------
def readTextLines(path):
    try:
        lines, ending = lib_Files.readLines(path)
    except Exception:
        return []
    return [line for line in lines if line.strip()]


def writeTextLines(path, lines):
    try:
        lib_Files.writeLines(path, lines + [''])
    except Exception as e:
        print('could not write', path, e)


def loadHistory():
    global history, historyIndex
    history = readTextLines(HISTORY_PATH)[-HISTORY_MAX:] if sdMounted else []
    historyIndex = len(history)


def addToHistory(entry):
    global history, historyIndex, draft
    if entry.strip():
        if entry in history:
            history.remove(entry)          # keep only the newest copy
        history.append(entry)
        history = history[-HISTORY_MAX:]
        if sdMounted:
            writeTextLines(HISTORY_PATH, history)
    historyIndex = len(history)
    draft = ''


def readKnownHosts():
    # lines "user@host:port SHA256:fingerprint", the last one is the last host used
    return readTextLines(knownHostsPath)


def hostPart(target):
    return target.rpartition('@')[2]


def knownFingerprint(target):
    for line in readKnownHosts():
        parts = line.split()
        if len(parts) == 2 and hostPart(parts[0]) == hostPart(target):
            return parts[1]
    return None


def rememberHost(target, fingerprint):
    lines = [line for line in readKnownHosts()
             if not (line.split() and hostPart(line.split()[0]) == hostPart(target))]
    lines.append(target + ' ' + fingerprint)
    writeTextLines(knownHostsPath, lines)


def lastTarget():
    lines = readKnownHosts()
    if lines:
        return lines[-1].split()[0]
    return ''


def fingerprintOf(keyBlob):
    # same text as OpenSSH shows: SHA256:<base64 without '='>
    text = binascii.b2a_base64(lib_SSH.sha256(keyBlob)).decode().strip()
    return 'SHA256:' + text.rstrip('=')


# ---------- keyboard ----------
def nextKey():
    # (key, ctrlHeld) or None when no key is waiting; does not wait
    M5.update()
    kb.tick()
    if not kb.is_pressed():
        return None
    ctrl = False
    try:
        keyboard = kb._keyboard
        events = getattr(keyboard, '_keyevents', None)
        if events:                                     # Cardputer ADV (I2C keyboard)
            ctrl = bool(events[0].modifier_mask & CTRL_MASK)
        elif hasattr(keyboard, 'keys_state'):          # first Cardputer (matrix keyboard)
            ctrl = keyboard.keys_state().ctrl
    except Exception:
        pass
    key = kb.get_key()
    if key is None:
        return None
    return key, ctrl


def escPressed():
    # for lib_WiFi.connect: Esc cancels the wait
    pressed = nextKey()
    return pressed is not None and pressed[0] in lib_UI.KEY_ESC


# ---------- screens ----------
def showStatus(text):
    lib_UI.drawTopBar('SSH')
    lib_UI.clearBody()
    font = lib_UI.FONT_16
    lib_UI.setFont(font)
    M5.Display.setCursor(4, lib_UI.topPadding + 3)
    M5.Display.print(lib_UI.fitText(text, lib_UI.displayWidth - 8, font), lib_UI.colorText)
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(4, lib_UI.displayHeight - 15)
    M5.Display.print('Please wait...', lib_UI.colorText)


def passwordEntry(title):
    # like lib_UI.textEntry but shows '*'; returns None on Esc
    text = ''
    while True:
        lib_UI.drawTextEntry(title, '*' * len(text))
        key = lib_UI.getKey()
        if key in lib_UI.KEY_ENTER:
            return text
        elif key in lib_UI.KEY_ESC:
            return None
        elif key == lib_UI.KEY_BACKSPACE:
            text = text[:-1]
        elif 32 <= key < 127:
            text += chr(key)


def askQuit():
    # quit window; does not return when Yes is chosen
    if lib_UI.confirmBox('Quit SSH client?', 'Disconnect and exit'):
        if client:
            client.close()
        machine.reset()                  # back to the OS
    return False


# shortcut, what it does (shown by the Ctrl+Esc menu); the last row is Quit
SHORTCUTS = (
    ('Enter', 'send line'),
    ('Fn+;  Fn+.', 'history'),
    ('Fn+,  Fn+/', 'scroll'),
    ('Tab', 'complete'),
    ('Ctrl+key', 'Ctrl+C...'),
    ('Fn+Esc', 'send Esc'),
    ('Ctrl+Esc', 'this menu'),
    ('Quit', ''),
)


def shortcutsMenu():
    # Enter on Quit asks yes / no; anything else (or Esc) goes back to the shell
    choice = lib_UI.menu('Shortcuts', [row[0] for row in SHORTCUTS], [row[1] for row in SHORTCUTS])
    if choice == len(SHORTCUTS) - 1:
        askQuit()


def checkHostKey(target):
    # trust on first use: new hosts are asked, a changed key is a big warning
    def check(keyBlob):
        fingerprint = fingerprintOf(keyBlob)
        known = knownFingerprint(target)
        if known == fingerprint:
            return True
        if known is None:
            lib_UI.showMessage('New host. Key ' + fingerprint, 'Host key')
            trusted = lib_UI.confirmBox('Trust this host?', hostPart(target))
        else:
            lib_UI.showMessage('KEY CHANGED! Maybe an attack. Now ' + fingerprint, 'WARNING')
            trusted = lib_UI.confirmBox('Key changed!', 'Connect anyway?')
        if trusted:
            rememberHost(target, fingerprint)
        else:
            return False
        showStatus('Checking host key')
        return True
    return check


# ---------- shell screen ----------
# Rows are CHAR_H tall and the text is printed TEXT_Y pixels above the row top, so capitals,
# descenders and '_' stay inside the row. Only the tall glyphs $()/[\]{|} go up to TALL pixels
# into the row above (there is no clipping), so drawTerminal redraws in an order that keeps them.
def useTermFont():
    # lib_UI.setFont reads the .vlw only when another font was used in between
    global termFontLoaded
    try:
        lib_UI.setFont(TERM_FONT)
    except Exception as e:
        if not termFontLoaded:
            print('could not load', TERM_FONT, e)
        lib_UI.setFont(Widgets.FONTS.ASCII7)
    termFontLoaded = True


def layout():
    global columns, rows, termTop, inputTop, separatorY
    columns = lib_UI.displayWidth // CHAR_W
    termTop = lib_UI.topPadding + TALL                 # room for the tall glyphs of the first row
    inputTop = lib_UI.displayHeight - CHAR_H
    separatorY = inputTop - TALL - 1
    rows = (separatorY - termTop) // CHAR_H


def isSecretInput():
    # the shell shows a password prompt (sudo, su, ssh...): hide the input and don't keep it
    if term is None or scrollOffset:
        return False
    line = term.rowText(term.y).lower()
    return 'password' in line or 'passphrase' in line


def drawTopBar(force=False):
    global topBarText, lastBatteryDraw, termFontLoaded
    if scrollOffset:
        right = 'scroll -' + str(scrollOffset)
    elif historyIndex < len(history):
        right = 'hist ' + str(historyIndex + 1) + '/' + str(len(history))
    else:
        right = str(Power.getBatteryLevel()) + '%'
    if force or right != topBarText:
        lib_UI.drawTopBar(title, right)
        termFontLoaded = False                         # lib_UI switched to its own font
        topBarText = right
        lastBatteryDraw = time.ticks_ms()


def printRow(row, text):
    if text:
        M5.Display.setCursor(0, termTop + row * CHAR_H + TEXT_Y)
        M5.Display.print(text, lib_UI.colorText)


def drawRow(row, text):
    y = termTop + row * CHAR_H
    if row == 0:                                       # also the gap under the top bar (tall glyphs of row 0)
        M5.Display.fillRect(0, y - TALL, lib_UI.displayWidth, CHAR_H + TALL, lib_UI.colorBackground)
    else:
        M5.Display.fillRect(0, y, lib_UI.displayWidth, CHAR_H, lib_UI.colorBackground)
    printRow(row, text)


def drawTerminal(full=False):
    global lastCursor
    useTermFont()
    if scrollOffset:
        allRows = term.scrollback + term.lines
        end = len(allRows) - scrollOffset
        for row in range(rows):
            index = end - rows + row
            drawRow(row, bytes(allRows[index]).decode().rstrip() if index >= 0 else '')
        return
    cursor = (term.x, term.y)
    if cursor != lastCursor:
        term.dirty[lastCursor[1]] = True
        term.dirty[term.y] = True
        lastCursor = cursor
    # a changed row also clears the row above (its bottom has the old tops of the tall glyphs);
    # after the first redrawn row, the rows under it are printed again (no clearing) so the
    # rows overlap in the same order as a full redraw: lower rows on top
    redraw = [full or term.dirty[row] or (row + 1 < rows and term.dirty[row + 1]) for row in range(rows)]
    drawn = False
    for row in range(rows):
        if redraw[row]:
            drawRow(row, term.rowText(row))
            drawn = True
        elif drawn:
            printRow(row, term.rowText(row))
        term.dirty[row] = False
    # host cursor: a line under the character
    M5.Display.fillRect(min(term.x, columns - 1) * CHAR_W, termTop + term.y * CHAR_H + CHAR_H - 1,
                        CHAR_W, 1, lib_UI.colorAccent)


def drawInput():
    M5.Display.fillRect(0, separatorY, lib_UI.displayWidth, 1, lib_UI.colorAccent)
    M5.Display.fillRect(0, separatorY + 1, lib_UI.displayWidth, lib_UI.displayHeight - separatorY - 1,
                        lib_UI.colorBackground)
    text = '*' * len(inputText) if isSecretInput() else inputText
    shown = '>' + text
    if len(shown) + 1 > columns:
        shown = '<' + shown[len(shown) - columns + 2:]
    useTermFont()
    M5.Display.setCursor(0, inputTop + TEXT_Y)
    M5.Display.print(shown, lib_UI.colorText)
    M5.Display.fillRect(len(shown) * CHAR_W, inputTop + CHAR_H - 1, CHAR_W, 1, lib_UI.colorText)


def drawAll():
    global termFontLoaded
    termFontLoaded = False                             # menus and messages use the lib_UI fonts
    M5.Display.fillScreen(lib_UI.colorBackground)
    drawTerminal(True)
    drawInput()
    drawTopBar(True)


# ---------- shell keys ----------
def historyMove(step):
    global historyIndex, inputText, draft
    newIndex = historyIndex + step
    if newIndex < 0 or newIndex > len(history):
        return
    if historyIndex == len(history):
        draft = inputText
    historyIndex = newIndex
    inputText = draft if historyIndex == len(history) else history[historyIndex]


def scroll(step):
    global scrollOffset
    scrollOffset = max(0, min(len(term.scrollback), scrollOffset + step))
    drawTerminal(True)


def sendLine():
    global inputText, sentPart, historyIndex
    secret = isSecretInput()
    client.send(inputText + '\r')
    entry = sentPart + inputText
    inputText = ''
    sentPart = ''
    if secret:
        historyIndex = len(history)
    else:
        addToHistory(entry)


def handleKey(key, ctrl):
    global inputText, sentPart, historyIndex, scrollOffset
    if key in (KEY_FN_LEFT, KEY_FN_RIGHT):
        scroll(rows // 2 if key == KEY_FN_LEFT else -(rows // 2))
        return
    if scrollOffset:                       # any other key goes back to the live screen
        scrollOffset = 0
        drawTerminal(True)
    if ctrl and key in CTRL_ESC_KEYS:
        shortcutsMenu()
        drawAll()
    elif ctrl and (65 <= key <= 90 or 97 <= key <= 122):
        client.send(bytes([key & 0x1F]))
        if key in (67, 99):                # Ctrl+C also clears the input line
            inputText = ''
            sentPart = ''
            historyIndex = len(history)
    elif key == KEY_FN_ESC:
        client.send(b'\x1b')
    elif key in lib_UI.KEY_ENTER:
        sendLine()
    elif key == lib_UI.KEY_BACKSPACE or key == KEY_DEL:
        if inputText:
            inputText = inputText[:-1]
        else:
            client.send(b'\x7f')
            sentPart = sentPart[:-1]
    elif key == KEY_TAB:
        client.send(inputText + '\t')
        sentPart += inputText
        inputText = ''
    elif key == KEY_FN_UP:
        historyMove(-1)
    elif key == KEY_FN_DOWN:
        historyMove(1)
    elif 32 <= key < 127:
        inputText += chr(key)


def shellLoop():
    # until the connection ends (Quit in the Ctrl+Esc menu resets the device instead)
    global lastBatteryDraw
    drawAll()
    while True:
        changed = False
        pressed = nextKey()
        while pressed:
            handleKey(pressed[0], pressed[1])
            changed = True
            pressed = nextKey()
        data = client.poll()
        if data:
            term.feed(data)
            if term.reply:
                client.send(term.reply)
                term.reply = b''
            if scrollOffset:
                drawTerminal(True)         # the scrolled view moves with the new rows
        if client.closed:
            return 'Connection closed ' + client.closeReason
        M5.Display.startWrite()
        if not scrollOffset:
            drawTerminal()
        if changed or data:
            drawInput()                    # also when data comes: the password mask depends on the prompt
            drawTopBar()
        elif time.ticks_diff(time.ticks_ms(), lastBatteryDraw) > 60000:
            drawTopBar(True)
        M5.Display.endWrite()
        if not data and not changed and not client.hasMoreData():
            time.sleep_ms(15)


# ---------- connecting ----------
def parseTarget(text):
    # 'user@host[:port]' -> (user, host, port) or None
    user, at, hostPort = text.strip().rpartition('@')
    if not at or not user or not hostPort:
        return None
    host, colon, port = hostPort.partition(':')
    if not host:
        return None
    if colon:
        try:
            port = int(port)
        except ValueError:
            return None
        if not 0 < port < 65536:
            return None
    else:
        port = 22
    return user, host, port


NO_WIFI_MESSAGE = 'No WiFi network set. Pick one in Settings > WLAN Setup'


def ensureWifi():
    if lib_WiFi.isConnected():
        return True
    cfg = settings.load()
    ssid = cfg.get('wlanSSID', '')
    if not ssid:                        # setup() already checked, kept in case settings change
        lib_UI.showMessage(NO_WIFI_MESSAGE, 'WiFi')
        return False
    showStatus('WiFi: ' + ssid)
    if lib_WiFi.connect(ssid, cfg.get('wlanPassword', ''), 15000, escPressed):
        return True
    lib_UI.showMessage('Could not connect to ' + ssid, 'WiFi')
    return False


def session(target, user, host, port, password):
    global client, term, title, inputText, sentPart, scrollOffset, lastCursor
    gc.collect()
    client = lib_SSH.SshClient(showStatus)
    try:
        client.connect(host, port, checkHostKey(target))
        while not client.login(user, password):
            password = passwordEntry('Wrong. Password again')
            if password is None:
                client.close()
                return
        rememberHost(target, fingerprintOf(client.hostKey))   # moves it to the end: last host used
        layout()
        client.openShell(TERM_TYPE, columns, rows, columns * CHAR_W, rows * CHAR_H)
    except Exception as e:
        client.close()
        lib_UI.showMessage(str(e), 'SSH error')
        return
    password = None
    term = lib_Terminal.Terminal(columns, rows, SCROLLBACK_ROWS)
    if client.banner:
        term.feed(client.banner.replace('\r\n', '\n').replace('\n', '\r\n').encode())
    title = target
    inputText = ''
    sentPart = ''
    scrollOffset = 0
    lastCursor = (0, 0)
    try:
        message = shellLoop()
    except Exception as e:
        message = 'Error: ' + str(e)
    client.close()
    client = None
    term = None
    gc.collect()
    lib_UI.showMessage(message, 'SSH')


def setup():
    global kb, sdMounted, knownHostsPath
    M5.begin()
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)               # colors and display size from settings.py
    M5.Display.setTextSize(1)
    M5.Display.fillScreen(lib_UI.colorBackground)
    sdMounted = lib_Files.mountSd() and lib_Files.makeFolders(CYBERDECK_FOLDER)
    knownHostsPath = KNOWN_HOSTS_SD if sdMounted else KNOWN_HOSTS_FLASH
    loadHistory()
    if not settings.load().get('wlanSSID', ''):
        # SSH needs Wi-Fi: say it now, not after typing the host and password
        lib_UI.showMessage(NO_WIFI_MESSAGE, 'WiFi')
        machine.reset()                  # back to the OS
    lib_UI.showMessage('To quit press ctrl + esc', 'SSH')


def loop():
    target = lastTarget()
    while True:
        text = lib_UI.textEntry('SSH user@host:port', target)
        if text is None:
            askQuit()
            continue
        target = text.strip()
        parsed = parseTarget(target)
        if parsed is None:
            lib_UI.showMessage('Write it as user@host or user@host:port', 'SSH')
            continue
        password = passwordEntry('Password for ' + parsed[0])
        if password is None:
            continue
        if not ensureWifi():
            continue
        session(target, parsed[0], parsed[1], parsed[2], password)


def main():
    setup()
    loop()


if __name__ == '__main__':
    main()
