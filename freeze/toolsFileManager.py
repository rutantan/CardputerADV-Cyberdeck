# SD and flash file manager for M5Stack Cardputer (ADV) - UIFlow2 MicroPython
# Runs inside a launcher: setup() once, then loop() repeatedly.
#
# Keys:
#   ;      up
#   .      down
#   ,  /   page up / page down (left / right)
#   Enter  open folder / options of a file / confirm
#   Tab    options of the selected file or folder (Open, Rename, Copy, New folder, Delete)
#   Esc    back (`). On the main menu reboots the cardputer
#   Bksp   delete char in text entry (8)
#

import machine
import M5
import os
from M5 import *
from hardware import MatrixKeyboard
import lib_Files
import lib_UI
from time import sleep_ms

# ---------- config ----------
SD_MOUNT = lib_Files.SD_MOUNT
FLASH_MOUNT = lib_Files.FLASH_MOUNT

lineHeight = lib_UI.lineHeight
topPadding = lib_UI.topPadding           # accent top bar like the other apps (lib_UI)
displayWidth, displayHeight = 240, 135
maxLinesInDisplay = (displayHeight - topPadding) // lineHeight
MAX_CHARS = 20
MAX_NAME = 60

colorBackground, colorText, colorAccent = 0x000000, 0xFFFFFF, 0x00AAFF

KEY_UP = ord(";")
KEY_DOWN = ord(".")
KEY_PAGE_UP = lib_UI.KEY_LEFT          # ',' (left) one page up
KEY_PAGE_DOWN = lib_UI.KEY_RIGHT       # '/' (right) one page down
KEY_ENTER = (13, 10)
KEY_BACK = 96
KEY_BKSP = 8
KEY_TAB = (9, 43)        # Cardputer sends 9, the ADV sends 43 (same code as '+', no typing in the list)

# options menus
FILE_OPTIONS = ["Open", "Rename", "Copy", "New folder", "Delete"]
FOLDER_OPTIONS = ["Open", "Rename", "New folder", "Delete"]
EMPTY_OPTIONS = ["New folder"]           # on ".." or in an empty folder

kb = None
startPath = None
FILEMANAGER = '/flash/filemanager.txt'

# ---------- keyboard ----------
get_key = lib_UI.getKey                 # wait for a key, then for its release


# ---------- display (lib_UI look) ----------
def draw_frame(title):
    # clear screen + accent top bar; long titles (paths) keep their end
    M5.Display.fillScreen(colorBackground)
    font = lib_UI.FONT_12
    while len(title) > 1 and lib_UI.textWidth(title, font) > displayWidth - 8:
        title = title[1:]
    lib_UI.drawTopBar(title)


def draw_list(items, sel, top, title, previousIndex=None):
    # returns the first row shown (lib_UI.drawList scrolls to keep sel visible)
    # previousIndex: selection before ; or . was pressed; when the list doesn't scroll only
    # those two rows are drawn again, not the whole screen
    if previousIndex is not None and items:
        return lib_UI.drawList(items, None, sel, top, 0, None, previousIndex)
    draw_frame(title)
    if not items:
        lib_UI.setFont(lib_UI.FONT_16)
        M5.Display.setCursor(4, topPadding + 3)
        M5.Display.print("(empty)", colorText)
        return 0
    return lib_UI.drawList(items, None, sel, top)

def page_jump(k, sel, top, count):
    # left/right: move the selection and the first row shown by one page (stops at the first/last item)
    # returns (sel, top); drawList keeps top inside the list
    rows = lib_UI.visibleRows()
    step = -rows if k in KEY_PAGE_UP else rows
    return max(0, min(sel + step, count - 1)), max(0, top + step)


def choose(items, title, sel=0):
    """Scrolling list. Returns the selected index, or None on Back."""
    if not items:
        popup("Nothing here")
        return None
    top = max(0, sel - maxLinesInDisplay + 1)
    previousIndex = None
    while True:
        top = draw_list(items, sel, top, title, previousIndex)
        previousIndex = None
        k = get_key()
        if k == KEY_UP:
            previousIndex = sel
            sel = (sel - 1) % len(items)
        elif k == KEY_DOWN:
            previousIndex = sel
            sel = (sel + 1) % len(items)
        elif k in KEY_PAGE_UP or k in KEY_PAGE_DOWN:
            sel, top = page_jump(k, sel, top, len(items))
        elif k in KEY_ENTER:
            return sel
        elif k == KEY_BACK:
            return None

def show(lines, title="Info"):
    """Show up to 4 lines, without waiting (for progress messages)."""
    draw_frame(title)
    lib_UI.setFont(lib_UI.FONT_16)
    for i, line in enumerate(lines[:4]):
        M5.Display.setCursor(4, topPadding + 4 + i * lineHeight)
        M5.Display.print(line[:MAX_CHARS], colorText)


def say(lines, title="Info"):
    """Show up to 4 lines and wait for any key."""
    show(lines, title)
    get_key()


def popup(msg, title="Error"):
    say([msg[i:i + MAX_CHARS] for i in range(0, len(msg), MAX_CHARS)], title)


def text_entry(title, buf=""):
    """Return entered string, or None on Back."""
    return lib_UI.textEntry(title, buf)


# ---------- paths / filesystem (lib_Files) ----------
join = lib_Files.join
parent = lib_Files.parent
basename = lib_Files.basename
is_dir = lib_Files.isDir
mount_sd = lib_Files.mountSd


def list_dir(path, root):
    """Return display names (dirs end with '/'), or None on error."""
    out = lib_Files.listFolder(path)
    if out is not None and path != root:
        out.insert(0, "..")
    return out


# ---------- actions ----------
def open_file(path):
    if path.lower().endswith(".ir"):
        import lib_IRremote
        lib_IRremote.init(kb, choose, popup, say, text_entry, draw_frame, is_dir)
        lib_IRremote.send_file(path)
        return
    elif path.lower().endswith(".bin"):
        install_guest_app(path)
        return
    elif path.lower().endswith(".vcf"):
        try:
            import lib_Contacts
            lib_Contacts.main(path, kb)
        except Exception as e:
            say(["Error opening file:", str(e)], "Error")
        return
    else:
        try:
            import lib_TextEditor
            lib_TextEditor.main(path, kb)
            return
        except Exception as e:
            say(["Error opening file:", str(e)], "Error")


def install_guest_app(path):
    # a firmware .bin: check it, copy it to the guest app slot (ota_0), offer to start it
    import lib_GuestApp
    import settings
    part = lib_GuestApp._partition()
    if part is None:
        popup("This firmware has no app slot")
        return
    show(["Checking", basename(path)[:MAX_CHARS], "..."], "Install app")
    try:
        info = lib_GuestApp.check(path, part.ioctl(4, 0) * 4096)   # slot size in bytes
    except (ValueError, OSError) as e:
        popup(str(e), "Can't install")
        return
    current = settings.load().get('guestApp', '')   # only one slot: installing replaces it
    if current:
        question = "Replace " + current + "?"
    else:
        question = "Install app?"
    if not lib_UI.confirmBox(question, info['name'] + " (" + str(info['length'] // 1024) + " KB)"):
        return
    settings.update(guestApp='')            # the slot is being overwritten: no app until it finishes
    def progress(done, total):
        if done % 65536 < 4096 or done == total:   # redraw every 64 KB, not every block
            show(["Installing", info['name'][:MAX_CHARS], str(done * 100 // total) + "%"], "Install app")
    try:
        lib_GuestApp.install(path, info, progress)
    except OSError as e:
        popup("Install failed: " + str(e))
        return
    settings.update(guestApp=info['name'])
    if lib_UI.confirmBox("Installed", "Start " + info['name'] + " now?"):
        try:
            lib_GuestApp.boot()             # resets into the app, does not return
        except OSError as e:
            popup("Can't start: " + str(e))


def rename_path(path):
    old = basename(path)
    new = text_entry("Rename", old)
    if not new or new == old or "/" in new:
        return False
    try:
        lib_Files.rename(path, new)
        return True
    except OSError as e:
        popup("Rename failed: " + str(e))
        return False


def copy_path(path):
    """Copy a file in the same folder, asks for the new name."""
    old = basename(path)
    new = text_entry("Copy as", old)
    if not new or new == old or "/" in new:
        return False
    try:
        lib_Files.copyFile(path, join(parent(path), new))
        return True
    except OSError as e:
        popup("Copy failed: " + str(e))
        return False


def new_folder(folder):
    """Ask for a name and create it in folder. Returns the new name, or None."""
    name = text_entry("New folder", "")
    if not name or "/" in name:
        return None
    path = join(folder, name)
    if lib_Files.exists(path):
        popup("Already exists: " + name)
        return None
    if not lib_Files.makeFolders(path):
        popup("Could not create " + name)
        return None
    return name


def delete_confirm(path):
    # lib_UI box starts on "No", so a stray Enter doesn't delete
    if is_dir(path):
        inside = lib_Files.listFolder(path) or []
        ok = lib_UI.confirmBox("Delete folder?", basename(path) + " (" + str(len(inside)) + " items)")
    else:
        ok = lib_UI.confirmBox("Delete?", basename(path))
    if not ok:
        return False
    try:
        lib_Files.delete(path)
        return True
    except OSError as e:
        popup("Delete failed: " + str(e))
        return False


def item_menu(folder, name):
    """Options for the selected row (name as listed: folders end with '/', None = nothing selected).
    Returns False (nothing changed), True (reload the list), "open" (open the folder)
    or the new folder name + "/" (reload and select it)."""
    if name is None or name == "..":
        options = EMPTY_OPTIONS
        title = basename(folder) or folder
    elif name.endswith("/"):
        options = FOLDER_OPTIONS
        title = name
    else:
        options = FILE_OPTIONS
        title = name
    sel = choose(options, title)
    if sel is None:
        return False
    option = options[sel]
    path = join(folder, name.rstrip("/")) if name and name != ".." else folder
    if option == "Open":
        if name.endswith("/"):
            return "open"
        open_file(path)
        return False
    if option == "Rename":
        return rename_path(path)
    if option == "Copy":
        return copy_path(path)
    if option == "New folder":
        new = new_folder(folder)
        return new + "/" if new else False
    return delete_confirm(path)


# ---------- browser ----------
def browse(root):
    """Browse inside root. Returns when Esc is pressed at root or root is unreadable."""
    path = root
    items, sel, top, want = None, 0, 0, None
    previousIndex = None                   # set when only the selection moved: two rows are drawn
    while True:
        if items is None:
            items = list_dir(path, root)
            if items is None:
                popup("Can't read " + path)
                if path == root:
                    return
                want = basename(path) + "/"
                path = parent(path)
                continue
            if want is not None:
                sel = items.index(want) if want in items else 0
                top = 0
            want = None

        if items:
            sel = min(sel, len(items) - 1)

        top = draw_list(items, sel, top, path[-MAX_CHARS:], previousIndex)
        previousIndex = None
        k = get_key()

        if k == KEY_UP and items:
            previousIndex = sel
            sel = (sel - 1) % len(items)
        elif k == KEY_DOWN and items:
            previousIndex = sel
            sel = (sel + 1) % len(items)
        elif (k in KEY_PAGE_UP or k in KEY_PAGE_DOWN) and items:
            sel, top = page_jump(k, sel, top, len(items))
        elif k in KEY_ENTER and items:
            name = items[sel]
            if name == "..":
                want = basename(path) + "/"
                path = parent(path)
                items = None
            elif name.endswith("/"):
                path = join(path, name[:-1])
                want = ""
                items = None
            else:
                result = item_menu(path, name)   # options of the file
                if result:
                    if isinstance(result, str):
                        want = result      # new folder: select it
                    items = None           # reload, keep selection
        elif k in KEY_TAB:
            result = item_menu(path, items[sel] if items else None)
            if result == "open":
                path = join(path, items[sel][:-1])
                want = ""
                items = None
            elif result:
                if isinstance(result, str):
                    want = result          # select the new folder
                items = None
        elif k == KEY_BACK:
            if path == root:
                return                     # back to main menu
            want = basename(path) + "/"
            path = parent(path)
            items = None


# ---------- main menu ----------
def main_menu():
    global startPath
    sel = 0
    previousIndex = None
    while True:
        sd_ok = mount_sd()
        if startPath:
            tempPath = startPath
            startPath = None
            browse(tempPath)
            previousIndex = None
        items = ["SD card" if sd_ok else "SD card (not inserted)", "Flash memory"]
        draw_list(items, sel, 0, "Storage", previousIndex)
        previousIndex = None
        k = get_key()

        if k == KEY_UP:
            previousIndex = sel
            sel = (sel - 1) % len(items)
        elif k == KEY_DOWN:
            previousIndex = sel
            sel = (sel + 1) % len(items)
        elif k == KEY_BACK:
            machine.reset()                # Esc on main menu exits the app
        elif k in KEY_ENTER:
            if sel == 0:
                if sd_ok:
                    browse(SD_MOUNT)
                else:
                    popup("SD card not inserted")
            else:
                if is_dir(FLASH_MOUNT):
                    browse(FLASH_MOUNT)
                else:
                    popup("Flash not mounted")


# ---------- launcher entry points ----------
def setup():
    global kb, colorBackground, colorText, colorAccent, displayHeight, displayWidth, maxLinesInDisplay, startPath
    M5.begin()
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)            # colors, display size and brightness from settings.py
    colorBackground = lib_UI.colorBackground
    colorText = lib_UI.colorText
    colorAccent = lib_UI.colorAccent
    displayHeight = lib_UI.displayHeight
    displayWidth = lib_UI.displayWidth
    maxLinesInDisplay = (displayHeight - topPadding) // lineHeight
    mount_sd()
    try:
        with open(FILEMANAGER) as f:
            startPath = f.read().strip()
        os.remove(FILEMANAGER) 
    except OSError:
        startPath = None
    main_menu()


def loop():
    M5.update()
    sleep_ms(20)


# ---------- main ----------
def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    setup()
    while True:
        loop()
