import gc
import time

import M5
from M5 import *
import lib_Files
import lib_UI

colorBackground = 0x000000
colorText = 0xFFFFFF
colorAccent = 0xFF0000
displayHeight = 135
displayWidth = 240
topPadding = 15
lineHeight = 16
displayMaxLines = 0
filePath = ''

lines = []                 # the whole file, one string per line (without the line ending)
lineEnding = '\n'          # '\r\n' if the file used Windows line endings, saving keeps it
modified = False           # True when there are changes that are not saved yet
statusText = ''            # short message in the top bar ('Saved', 'Save failed'), cleared by the next key

currentLine = 0
currentColumn = 0          # cursor position inside the current line (0 = before the first char)
scrollColumn = 0           # first char shown on screen, moves when the cursor goes past the right edge
currentPageStart = -1      # first line of the page on screen, -1 = nothing drawn yet
drawnScrollColumn = 0      # scrollColumn the page on screen was drawn with
needsFullRedraw = True     # set when lines are added/removed, the whole page is drawn again
previousLine = 0
kb = None
isFnLocked = False         # Fn toggle: when on, ; . , / move the cursor like the arrows (easier for reading)
pendingAccent = ''         # dead key (' ^ ~ ") waiting for its letter, see lib_UI.composeKey

# esc menu (lib_UI.menu)
MENU_OPTIONS = ['Close', 'Save', 'Save as', 'Save and quit', 'Delete', 'Quit']
MENU_CLOSE = 0
MENU_SAVE = 1
MENU_SAVE_AS = 2
MENU_SAVE_QUIT = 3
MENU_DELETE = 4
MENU_QUIT = 5

# keys: 59 ; 46 . 44 , 47 / are plain characters here, the arrows are Fn + those keys
KEY_UP = 181
KEY_DOWN = 182
KEY_LEFT = 180
KEY_RIGHT = 183
KEY_ESC = (96, 27)         # Esc key (96), Fn+Esc (27)
KEY_ENTER = (13, 10)
KEY_BACKSPACE = 8
KEY_TAB = 9                # the ADV sends 43 for Tab, the same code as '+', so there it types '+'
KEY_FN = 255               # returned by readKey when Fn is pressed alone
FN_KEY_POSITION = (2, 0)   # row/col of the Fn key on the ADV keyboard
FN_ARROWS = {59: KEY_UP, 46: KEY_DOWN, 44: KEY_LEFT, 47: KEY_RIGHT}   # ; . , / with Fn locked
TAB_SPACES = '    '


def openFile(path):
    global lines, lineEnding, currentLine, currentColumn, scrollColumn, currentPageStart, previousLine, modified, needsFullRedraw
    lines, lineEnding = lib_Files.readLines(path)
    currentLine = 0
    currentColumn = 0
    scrollColumn = 0
    currentPageStart = -1
    previousLine = 0
    modified = False
    needsFullRedraw = True


def saveFile(path):
    global modified, statusText
    try:
        lib_Files.writeLines(path, lines, lineEnding)
        modified = False
        statusText = 'Saved'
        return True
    except Exception as e:
        print('Error saving file:', e)
        statusText = 'Save failed'
        return False


def updateScroll():
    # move scrollColumn so the cursor stays on screen
    global scrollColumn
    font = lib_UI.FONT_16
    line = lines[currentLine]
    if currentColumn < scrollColumn:
        scrollColumn = max(0, currentColumn - 10)   # jump back a bit so it doesn't scroll on every key
    while scrollColumn < currentColumn and lib_UI.textWidth(line[scrollColumn:currentColumn], font) > displayWidth - 4:
        scrollColumn += 1


def drawLine(i, background):
    # one line of the page, from scrollColumn on, on the given background
    y = (i - currentPageStart) * lineHeight + topPadding
    M5.Display.fillRect(0, y, displayWidth, lineHeight, background)
    if i < len(lines):
        # print wraps long text onto the next lines, so cut the line to the screen width first
        text = lib_UI.fitText(lines[i][scrollColumn:scrollColumn + displayWidth // 3], displayWidth, lib_UI.FONT_16)
        M5.Display.setCursor(0, y)
        M5.Display.print(text, colorText)


def drawCursor():
    font = lib_UI.FONT_16
    x = lib_UI.textWidth(lines[currentLine][scrollColumn:currentColumn], font)
    y = (currentLine - currentPageStart) * lineHeight + topPadding
    if pendingAccent:
        # the accent waiting for its letter, drawn at the cursor (the line is redrawn on the next key)
        w = lib_UI.textWidth(pendingAccent, font)
        M5.Display.fillRect(x, y, w + 1, lineHeight, colorAccent)
        M5.Display.setCursor(x, y)
        M5.Display.print(pendingAccent, colorText)
        x += w + 1
    M5.Display.fillRect(x, y + 1, 2, lineHeight - 2, colorText)


def drawTopBar():
    if statusText:
        title = statusText
    else:
        title = ('*' if modified else '') + lib_Files.basename(filePath)
    lib_UI.drawTopBar(title, str(currentLine + 1) + ':' + str(currentColumn + 1) + ' ' + str(len(lines)),
                      'FN' if isFnLocked else '')


def displayFile(path):
    global currentPageStart, drawnScrollColumn, previousLine, needsFullRedraw
    lib_UI.setFont(lib_UI.FONT_16)
    updateScroll()
    pageStart = currentLine - currentLine % displayMaxLines   # first line of the page the cursor is on
    if pageStart != currentPageStart or scrollColumn != drawnScrollColumn or needsFullRedraw:
        # other page, horizontal scroll or lines added/removed: draw the whole page
        currentPageStart = pageStart
        drawnScrollColumn = scrollColumn
        M5.Display.fillRect(0, topPadding, displayWidth, displayHeight - topPadding, colorBackground)
        for i in range(pageStart, min(pageStart + displayMaxLines, len(lines))):
            drawLine(i, colorAccent if i == currentLine else colorBackground)
        needsFullRedraw = False
    else:
        # same page: redraw only the old cursor line (normal background) and the new one (accent)
        if previousLine != currentLine:
            drawLine(previousLine, colorBackground)
        drawLine(currentLine, colorAccent)
    drawCursor()
    previousLine = currentLine
    drawTopBar()


# ---------- editing ----------
def insertText(text):
    global currentColumn, modified
    line = lines[currentLine]
    lines[currentLine] = line[:currentColumn] + text + line[currentColumn:]
    currentColumn += len(text)
    modified = True


def newLine():
    # Enter: split the line at the cursor
    global currentLine, currentColumn, modified, needsFullRedraw
    line = lines[currentLine]
    lines[currentLine] = line[:currentColumn]
    lines.insert(currentLine + 1, line[currentColumn:])
    currentLine += 1
    currentColumn = 0
    modified = True
    needsFullRedraw = True


def backspace():
    # delete the char before the cursor, at the start of a line join it to the line above
    global currentLine, currentColumn, modified, needsFullRedraw
    if currentColumn > 0:
        line = lines[currentLine]
        lines[currentLine] = line[:currentColumn - 1] + line[currentColumn:]
        currentColumn -= 1
        modified = True
    elif currentLine > 0:
        currentColumn = len(lines[currentLine - 1])
        lines[currentLine - 1] += lines.pop(currentLine)
        currentLine -= 1
        modified = True
        needsFullRedraw = True


def moveCursor(key):
    global currentLine, currentColumn
    if key == KEY_UP:
        if currentLine > 0:
            currentLine -= 1
            currentColumn = min(currentColumn, len(lines[currentLine]))
    elif key == KEY_DOWN:
        if currentLine < len(lines) - 1:
            currentLine += 1
            currentColumn = min(currentColumn, len(lines[currentLine]))
    elif key == KEY_LEFT:
        if currentColumn > 0:
            currentColumn -= 1
        elif currentLine > 0:            # start of line: go to the end of the line above
            currentLine -= 1
            currentColumn = len(lines[currentLine])
    elif key == KEY_RIGHT:
        if currentColumn < len(lines[currentLine]):
            currentColumn += 1
        elif currentLine < len(lines) - 1:   # end of line: go to the start of the next line
            currentLine += 1
            currentColumn = 0


# ---------- menu actions ----------
def deleteFile():
    # returns True when the file was deleted
    global statusText
    if not lib_UI.confirmBox('Delete file?', lib_Files.basename(filePath)):
        return False
    try:
        lib_Files.delete(filePath)
        return True
    except OSError as e:
        print('Error deleting file:', e)
        statusText = 'Delete failed'
        return False


def saveFileAs():
    # asks for a new name (same folder, or a full path starting with '/') and saves there
    global filePath, statusText
    name = lib_UI.textEntry('Save as', lib_Files.basename(filePath), True)
    if not name:
        return
    newPath = name if name.startswith('/') else lib_Files.join(lib_Files.parent(filePath), name)
    if newPath != filePath and lib_Files.exists(newPath):
        statusText = 'File exists'     # don't overwrite another file
        return
    if saveFile(newPath):
        filePath = newPath               # from now on Save writes to the new file


def readKey():
    # like kb.get_key(), but returns KEY_FN when Fn is pressed alone
    # (the ADV driver queues Fn as a key with code 0, so it is found by its position on the keyboard)
    keyEvents = getattr(getattr(kb, '_keyboard', None), '_keyevents', None)
    if keyEvents and (keyEvents[0].row, keyEvents[0].col) == FN_KEY_POSITION:
        kb.get_key()
        return KEY_FN
    return kb.get_key()


def typePendingAccent():
    # a key that is not a letter (Enter, Tab, arrows, Esc) types the waiting accent as it is
    global pendingAccent
    if pendingAccent:
        insertText(pendingAccent)
        pendingAccent = ''


def main(path, keyboard):
    global colorBackground, colorText, colorAccent, displayHeight, displayWidth, displayMaxLines, filePath
    global kb, currentPageStart, statusText, isFnLocked, pendingAccent
    filePath = path
    kb = keyboard
    isFnLocked = False
    pendingAccent = ''
    lib_UI.loadSettings(kb)            # colors and display size from settings.py
    colorBackground = lib_UI.colorBackground
    colorText = lib_UI.colorText
    colorAccent = lib_UI.colorAccent
    displayHeight = lib_UI.displayHeight
    displayWidth = lib_UI.displayWidth
    M5.Display.fillScreen(colorBackground)
    M5.Display.setCursor(0, 0)
    lib_UI.setFont(lib_UI.FONT_16)
    displayMaxLines = (displayHeight - topPadding) // lineHeight
    openFile(filePath)
    displayFile(filePath)
    while True:
        M5.update()
        kb.tick()
        key = readKey()
        if key:
            print('Key pressed:', key)
            statusText = ''
            if isFnLocked and key in FN_ARROWS:
                key = FN_ARROWS[key]
            if key == KEY_FN:
                isFnLocked = not isFnLocked
            elif key in KEY_ESC:
                typePendingAccent()
                choice = lib_UI.menu('Menu', MENU_OPTIONS, ['', '', '', '', '', 'Unsaved' if modified else ''])
                if choice == MENU_QUIT:
                    return
                elif choice == MENU_SAVE:
                    saveFile(filePath)
                elif choice == MENU_SAVE_AS:
                    saveFileAs()
                elif choice == MENU_SAVE_QUIT:
                    if saveFile(filePath):
                        return
                    # save failed: stay in the editor, the top bar shows 'Save failed'
                elif choice == MENU_DELETE:
                    if deleteFile():
                        return                 # nothing left to edit
                # back to the text: draw everything again
                M5.Display.fillScreen(colorBackground)
                currentPageStart = -1
            elif key in (KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT):
                typePendingAccent()
                moveCursor(key)
            elif key in KEY_ENTER:
                typePendingAccent()
                newLine()
            elif key == KEY_BACKSPACE:
                if pendingAccent:
                    pendingAccent = ''           # drop the accent that was waiting
                else:
                    backspace()
            elif key == KEY_TAB:
                typePendingAccent()
                insertText(TAB_SPACES)
            elif 32 <= key < 127:
                typed, pendingAccent = lib_UI.composeKey(pendingAccent, key)
                if typed:
                    insertText(typed)
            displayFile(filePath)
        time.sleep_ms(20)
