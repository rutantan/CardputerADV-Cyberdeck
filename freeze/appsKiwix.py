# Encyclopedia: offline search in the Kiwix index on the SD card (/sd/cyberdeck/kiwix, made on the
# PC by kiwix_index_builder/build_from_folder.sh) and a reader for the articles (lib_Kiwix).
#
# Keys:
#   search       type words, Enter searches (plain letters: "schrodinger" finds Schrödinger),
#                Esc asks to quit
#   results      ;  .  up / down, Enter opens the article, Esc back to the search
#   reader       ;  .  one line up / down (at the end of a section, down goes on to the next one)
#                ,  /  one page up / down
#                Enter / Backspace  next / previous section of the article
#                Esc   back to the results

import gc
import os
import machine
import M5
from M5 import *
from hardware import MatrixKeyboard
import lib_UI
import lib_Files
import lib_Kiwix

TITLE = 'Encyclopedia'
RESULTS = 10                    # articles listed per search
READER_FONT = lib_UI.FONT_12    # DejaVuSansCd12: the font the encyclopedia text is checked against
READER_LINE_HEIGHT = 16         # its line height
READER_TEXT_Y = 1               # text y inside a line (baseline 14 px down)
MARGIN = 4
HEADING = '\x01'               # marks the lines of a section heading in the wrapped text

kb = None
knowledgeBase = None
fontRanges = None               # characters READER_FONT can draw (lib_Kiwix.fontCharacters)
query = ''


# ---------- start ----------
def openIndex():
    # returns an error message, or '' when the index is open
    global knowledgeBase, fontRanges
    if not lib_Files.mountSd():
        return 'No SD card'
    try:
        empty = not os.listdir(lib_Kiwix.KIWIX_FOLDER)
    except OSError:                     # the folder doesn't exist
        empty = True
    if empty:
        return 'Files should be put into ' + lib_Kiwix.KIWIX_FOLDER
    try:
        knowledgeBase = lib_Kiwix.KnowledgeBase()
    except OSError:                     # files there, but no docs.bin or not an index
        return 'No valid index in ' + lib_Kiwix.KIWIX_FOLDER
    try:
        fontRanges = lib_Kiwix.fontCharacters(READER_FONT)
    except OSError:
        fontRanges = [[32, 126]]        # font file missing: ASCII only
    return ''


def showStatus(text):
    lib_UI.drawTopBar(TITLE)
    lib_UI.clearBody()
    lib_UI.setFont(lib_UI.FONT_16)
    M5.Display.setCursor(MARGIN, lib_UI.topPadding + lib_UI.TEXT_Y_16)
    M5.Display.print(text, lib_UI.colorText)


# ---------- reader ----------
def wrapText(text, width):
    # lines that fit in width pixels in the font in use; words longer than a line are cut
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split(' '):
            if not word:
                continue
            candidate = line + ' ' + word if line else word
            if M5.Display.textWidth(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while M5.Display.textWidth(word) > width:
                cut = len(word) - 1
                while cut > 1 and M5.Display.textWidth(word[:cut]) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)              # an empty paragraph stays as an empty line
    while lines and not lines[-1]:
        lines.pop()
    return lines


def loadSection(docId):
    # (article title, wrapped lines); heading lines start with HEADING, the section heading
    gc.collect()
    text = knowledgeBase.text(docId)       # title \n [§ heading \n] \n body
    end = text.find('\n')
    title = text if end < 0 else text[:end]
    body = '' if end < 0 else text[end + 1:]
    heading = ''
    if body.startswith('\u00a7 '):
        end = body.find('\n')
        heading = body[2:] if end < 0 else body[2:end]
        body = '' if end < 0 else body[end + 1:]
    text = None
    lib_UI.setFont(READER_FONT)
    width = lib_UI.displayWidth - 2 * MARGIN
    lines = [HEADING + line for line in wrapText(lib_Kiwix.forFont(heading, fontRanges), width)]
    if lines:
        lines.append('')                    # gap between the heading and its text
    lines += wrapText(lib_Kiwix.forFont(body.lstrip('\n'), fontRanges), width)
    return lib_Kiwix.forFont(title, fontRanges), lines


def visibleLines():
    return max(1, (lib_UI.displayHeight - lib_UI.topPadding) // READER_LINE_HEIGHT)


def drawReader(title, lines, top):
    rows = visibleLines()
    last = min(len(lines), top + rows)
    lib_UI.drawTopBar(title, str(last) + '/' + str(len(lines)))
    lib_UI.clearBody()
    lib_UI.setFont(READER_FONT)
    for row in range(last - top):
        line = lines[top + row]
        y = lib_UI.topPadding + row * READER_LINE_HEIGHT
        if line.startswith(HEADING):        # section heading
            M5.Display.fillRect(0, y, lib_UI.displayWidth, READER_LINE_HEIGHT, lib_UI.colorAccent)
            line = line[1:]
        M5.Display.setCursor(MARGIN, y + READER_TEXT_Y)
        M5.Display.print(line, lib_UI.colorText)


def readArticle(docId):
    # shows a section, moves through the article; returns on Esc
    title, lines = loadSection(docId)
    top = 0
    while True:
        drawReader(title, lines, top)
        key = lib_UI.getKey()
        rows = visibleLines()
        lastTop = max(0, len(lines) - rows)
        move = None                         # 'next' / 'previous' section
        if key in lib_UI.KEY_ESC:
            return
        elif key in lib_UI.KEY_DOWN:
            if top < lastTop:
                top += 1
            else:
                move = 'next'
        elif key in lib_UI.KEY_UP:
            if top > 0:
                top -= 1
            else:
                move = 'previous'
        elif key in lib_UI.KEY_RIGHT:
            if top < lastTop:
                top = min(lastTop, top + rows - 1)
            else:
                move = 'next'
        elif key in lib_UI.KEY_LEFT:
            if top > 0:
                top = max(0, top - rows + 1)
            else:
                move = 'previous'
        elif key in lib_UI.KEY_ENTER:
            move = 'next'
        elif key == lib_UI.KEY_BACKSPACE:
            move = 'previous'
        if move == 'next':
            nextId = knowledgeBase.nextSection(docId)
            if nextId is not None:
                docId = nextId
                title, lines = loadSection(docId)
                top = 0
        elif move == 'previous':
            previousId = knowledgeBase.previousSection(docId)
            if previousId is not None:
                docId = previousId
                title, lines = loadSection(docId)
                # coming back from the next section: show the end of this one
                top = max(0, len(lines) - visibleLines()) if key in lib_UI.KEY_UP or key in lib_UI.KEY_LEFT else 0


# ---------- search ----------
def showResults(results):
    # list of results until Esc
    names = [lib_Kiwix.forFont(title, fontRanges) for docId, score, title in results]
    while True:
        choice = lib_UI.menu(query, names, None, str(len(results)))
        if choice is None:
            return
        readArticle(results[choice][0])
        gc.collect()


def askQuit():
    if lib_UI.confirmBox('Quit ' + TITLE + '?', 'Back to the menu'):
        if knowledgeBase:
            knowledgeBase.close()
        machine.reset()                 # back to the OS


def setup():
    global kb
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)
    M5.Display.fillScreen(lib_UI.colorBackground)
    showStatus('Opening index...')
    error = openIndex()
    if error:
        lib_UI.showMessage(error, TITLE)
        machine.reset()


def loop():
    global query
    typed = lib_UI.textEntry('Search ' + TITLE.lower(), query)
    if typed is None:
        askQuit()
        return
    if not typed.strip():
        return
    query = typed.strip()
    showStatus('Searching...')
    gc.collect()
    try:
        results = knowledgeBase.search(query, RESULTS)
    except Exception as e:              # a damaged index file must not end the app
        lib_UI.showMessage('Search failed: ' + str(e), TITLE)
        return
    if not results:
        lib_UI.showMessage('Nothing found for ' + query, TITLE)
        return
    showResults(results)


def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    main()
