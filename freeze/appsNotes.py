# Notes app: lists the notes in /sd/cyberdeck/notes or /flash/notes and opens them in lib_TextEditor
#
# Keys:
#   ;  .         up / down
#   ,  /         switch between SD and FLASH (Fn+arrows work too)
#   Enter        open the note, or create a new one on "Create new"
#   Esc          menu: Close, Rename, Copy, Delete (the selected note), Quit (back to the OS)

import gc
import machine
import M5
from M5 import *
from hardware import MatrixKeyboard
import lib_Files
import lib_UI
import lib_TextEditor

NOTES_FOLDERS = ('/sd/cyberdeck/notes', '/flash/notes')
STORAGE_NAMES = ('SD', 'FLASH')
storage = 0                # index in NOTES_FOLDERS, the left/right keys change it
sdMounted = False

notes = []                 # file names in the current notes folder
folderOk = False           # False when the folder can't be read (no SD card...)
menuIndex = 0
menuTop = 0

kb = None

# esc menu (lib_UI.menu, same as the lib_TextEditor one)
ESC_MENU_OPTIONS = ['Close', 'Rename', 'Copy', 'Delete', 'Quit']
ESC_CLOSE = 0
ESC_RENAME = 1
ESC_COPY = 2
ESC_DELETE = 3
ESC_QUIT = 4


# ---------- storage ----------
def tryMountSd():
    # mount the SD card (it may have been inserted after the app started) and create the notes folder
    global sdMounted
    sdMounted = lib_Files.mountSd()
    if sdMounted:
        lib_Files.makeFolders(NOTES_FOLDERS[0])


def loadNotes():
    # reads the note names of the current storage
    global notes, folderOk
    gc.collect()
    notes = lib_Files.listFiles(NOTES_FOLDERS[storage])
    folderOk = notes is not None
    if notes is None:
        notes = []


def changeStorage(step):
    global storage, menuIndex, menuTop
    storage = (storage + step) % len(NOTES_FOLDERS)
    if storage == 0 and not sdMounted:
        tryMountSd()
    menuIndex = 0
    menuTop = 0
    loadNotes()


def notePath(name):
    return lib_Files.join(NOTES_FOLDERS[storage], name)


def selectedNote():
    # name of the selected note, None on "Create new"
    if menuIndex == 0 or not folderOk:
        return None
    return notes[menuIndex - 1]


# ---------- display ----------
def drawMenu(previousIndex=None):
    # "Create new" first, then the notes
    # previousIndex: selection before ; or . was pressed; then only the two rows that change are drawn
    global menuIndex, menuTop
    options = ['Create new'] + notes
    menuIndex = min(menuIndex, len(options) - 1)
    if previousIndex is not None and folderOk:
        menuTop = lib_UI.drawList(options, None, menuIndex, menuTop, 0, None, previousIndex)
        return
    lib_UI.drawTopBar(STORAGE_NAMES[storage], lib_Files.spaceText(NOTES_FOLDERS[storage]))
    if not folderOk:
        lib_UI.clearBody()
        lib_UI.setFont(lib_UI.FONT_16)
        M5.Display.setCursor(4, lib_UI.topPadding + 3)
        M5.Display.print('SD card not found' if storage == 0 else "Can't read folder", lib_UI.colorText)
        M5.Display.setCursor(4, lib_UI.topPadding + lib_UI.lineHeight + 3)
        M5.Display.print('< > change storage', lib_UI.colorText)
        return
    menuTop = lib_UI.drawList(options, None, menuIndex, menuTop)


# ---------- notes ----------
def newNoteName():
    # first free name: note1.txt, note2.txt...
    i = 1
    while 'note' + str(i) + '.txt' in notes:
        i += 1
    return 'note' + str(i)


def addExtension(name):
    return name if '.' in name else name + '.txt'


def openNote(path):
    try:
        lib_TextEditor.main(path, kb)
    except Exception as e:
        print('Error opening note:', e)
        lib_UI.showMessage(str(e), 'Error')
    gc.collect()


def createNote():
    name = lib_UI.textEntry('New note', newNoteName())
    if not name:
        return
    path = notePath(addExtension(name))
    try:
        lib_Files.createFile(path)
    except OSError as e:
        lib_UI.showMessage('Create failed: ' + str(e), 'Error')
        return
    openNote(path)


def renameNote():
    name = selectedNote()
    if name is None:
        lib_UI.showMessage('Select a note first')
        return
    newName = lib_UI.textEntry('Rename', name)
    if not newName or newName == name:
        return
    try:
        lib_Files.rename(notePath(name), addExtension(newName))
    except OSError as e:
        lib_UI.showMessage('Rename failed: ' + str(e), 'Error')


def copyNote():
    name = selectedNote()
    if name is None:
        lib_UI.showMessage('Select a note first')
        return
    # suggested name: note1.txt -> note1_copy.txt
    if '.' in name:
        suggested = name.rsplit('.', 1)[0] + '_copy.' + name.rsplit('.', 1)[1]
    else:
        suggested = name + '_copy'
    newName = lib_UI.textEntry('Copy as', suggested)
    if not newName:
        return
    try:
        lib_Files.copyFile(notePath(name), notePath(addExtension(newName)))
    except OSError as e:
        lib_UI.showMessage('Copy failed: ' + str(e), 'Error')


def deleteNote():
    name = selectedNote()
    if name is None:
        lib_UI.showMessage('Select a note first')
        return
    if not lib_UI.confirmBox('Delete note?', name):
        return
    try:
        lib_Files.delete(notePath(name))
    except OSError as e:
        lib_UI.showMessage('Delete failed: ' + str(e), 'Error')


# ---------- launcher entry points ----------
def setup():
    global kb, storage
    M5.begin()
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)             # colors and display size from settings.py
    M5.Display.fillScreen(lib_UI.colorBackground)
    tryMountSd()
    lib_Files.makeFolders(NOTES_FOLDERS[1])
    storage = 0 if sdMounted else 1     # start on the SD card, on flash when there is no card
    loadNotes()
    drawMenu()


def loop():
    global menuIndex
    key = lib_UI.getKey()
    count = len(notes) + 1              # "Create new" + the notes
    previousIndex = None                # set when only the selection moves
    if key in lib_UI.KEY_UP:
        previousIndex = menuIndex
        menuIndex = (menuIndex - 1) % count
    elif key in lib_UI.KEY_DOWN:
        previousIndex = menuIndex
        menuIndex = (menuIndex + 1) % count
    elif key in lib_UI.KEY_LEFT:
        changeStorage(-1)
    elif key in lib_UI.KEY_RIGHT:
        changeStorage(1)
    elif key in lib_UI.KEY_ENTER and folderOk:
        if menuIndex == 0:
            createNote()
        else:
            openNote(notePath(notes[menuIndex - 1]))
        loadNotes()                     # the editor can add (Save as) or delete notes
    elif key in lib_UI.KEY_ESC:
        choice = lib_UI.menu('Menu', ESC_MENU_OPTIONS, None, STORAGE_NAMES[storage])
        if choice == ESC_QUIT:
            machine.reset()             # back to the OS
        elif choice == ESC_RENAME:
            renameNote()
        elif choice == ESC_COPY:
            copyNote()
        elif choice == ESC_DELETE:
            deleteNote()
        loadNotes()
    drawMenu(previousIndex)


def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    main()
