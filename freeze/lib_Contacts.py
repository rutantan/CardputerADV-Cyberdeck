# Contacts for .vcf files (vCard 3.0, also reads 2.1 and 4.0), opened by toolsFileManager
#
# Keys:
#   ;  .         up / down
#   ,  /         page up / page down
#   a..z         jump to the next contact starting with that letter
#   Enter        "Add contact" / show the contact / edit it / "Delete contact"
#   Esc          back
#
# Big files: only the names and where each contact starts in the file are kept in memory,
# a contact is read again from the file when it is opened. Photos are skipped.
# Saving writes the file again (through a .tmp file); an edited contact keeps the lines the
# form doesn't show (notes, birthday, photo...) and is saved as vCard 3.0.

import gc
from array import array
import M5
from M5 import *
import lib_UI
import lib_Files

kb = None
filePath = ''
names = []                  # contact names, sorted
offsets = array('I')        # where each contact starts in the file (same order as names)

SD_CONTACTS_FILE = '/sd/cyberdeck/contacts.vcf'
FLASH_CONTACTS_FILE = '/flash/contacts.vcf'
SKIPPED_PROPERTIES = (b'PHOTO', b'LOGO', b'SOUND', b'KEY')   # big base64 data, not shown
PHONE_TYPES = (('cell', 'Mobile'), ('home', 'Home'), ('work', 'Work'), ('fax', 'Fax'))

# add / edit form
FORM_LABELS = ['Name', 'Last name', 'Phone', 'Phone 2', 'E-mail', 'Company', 'Address']
FORM_NAME = 0
FORM_LAST_NAME = 1
FORM_PHONE = 2
FORM_PHONE_2 = 3
FORM_EMAIL = 4
FORM_COMPANY = 5
FORM_ADDRESS = 6
FORM_ACCENT_FIELDS = (FORM_NAME, FORM_LAST_NAME, FORM_COMPANY, FORM_ADDRESS)   # ' e = é... (not phones, e-mail)
# lines of the old contact that the form replaces: always, or the first n of them
REPLACED_ALWAYS = (b'BEGIN', b'VERSION', b'END', b'FN', b'N')
REPLACED_FIRST = {b'TEL': 2, b'EMAIL': 1, b'ORG': 1, b'ADR': 1}
COPY_CHUNK = 512


# ---------- reading the file ----------
def decodeText(data):
    # utf-8, other bytes become '?'
    try:
        return data.decode('utf-8')
    except UnicodeError:
        return ''.join(chr(c) if c < 128 else '?' for c in data)


def isQuotedPrintable(line):
    return b'QUOTED-PRINTABLE' in line.split(b':', 1)[0].upper()


def propertyName(line):
    # 'item1.TEL;TYPE=CELL:...' -> b'TEL'
    end = len(line)
    for separator in (b';', b':'):
        i = line.find(separator)
        if i != -1 and i < end:
            end = i
    return line[:end].split(b'.')[-1].upper()


def readLines(f, start):
    # yields (offset, line) from start: folded lines are joined (v3/v4: next line starts
    # with a space or tab; v2.1 quoted-printable: line ends with '='), PHOTO data is dropped
    f.seek(start)
    offset = start
    current = None
    currentOffset = start
    skipping = False
    while True:
        rawLine = f.readline()
        if not rawLine:
            break
        rawOffset = offset
        offset += len(rawLine)
        line = rawLine.rstrip(b'\r\n')
        if current is not None:
            if line[:1] in (b' ', b'\t'):
                if not skipping:
                    current += line[1:]
                continue
            if not skipping and current.endswith(b'=') and isQuotedPrintable(current):
                current = current[:-1] + line
                continue
            yield currentOffset, current
        skipping = propertyName(line) in SKIPPED_PROPERTIES
        current = line[:8] if skipping else line
        currentOffset = rawOffset
    if current is not None:
        yield currentOffset, current


def quotedPrintableDecode(data):
    # =C3=A9 -> bytes
    out = bytearray()
    i = 0
    while i < len(data):
        if data[i] == 61 and i + 2 < len(data):    # '=' followed by 2 hex digits
            try:
                out.append(int(data[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(data[i])
        i += 1
    return bytes(out)


def parseLine(line):
    # returns (name, types, value) or None: name 'TEL', types ['cell', 'voice'], value as text
    colon = -1
    inQuotes = False
    for i in range(len(line)):
        c = line[i]
        if c == 34:                     # '"'
            inQuotes = not inQuotes
        elif c == 58 and not inQuotes:  # ':'
            colon = i
            break
    if colon == -1:
        return None
    parts = line[:colon].split(b';')
    name = parts[0].split(b'.')[-1].upper()
    types = []
    encoding = b''
    for part in parts[1:]:
        if b'=' in part:
            key, value = part.split(b'=', 1)
            key = key.upper()
            value = value.strip(b'"')
            if key == b'TYPE':
                types += [decodeText(t).lower() for t in value.split(b',')]
            elif key == b'ENCODING':
                encoding = value.upper()
        else:
            types.append(decodeText(part).lower())    # v2.1: TEL;CELL;HOME:
    value = line[colon + 1:]
    if encoding == b'QUOTED-PRINTABLE':
        value = quotedPrintableDecode(value)
    elif encoding in (b'B', b'BASE64'):
        return None
    return decodeText(name), types, decodeText(value)


def unescape(text):
    # \n -> new line, \, \; \\ -> the char
    if '\\' not in text:
        return text
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == '\\' and i + 1 < len(text):
            following = text[i + 1]
            out.append('\n' if following in 'nN' else following)
            i += 2
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def splitStructured(text):
    # N, ADR, ORG: parts separated by ';' (not '\;')
    parts = []
    start = 0
    i = 0
    while i < len(text):
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == ';':
            parts.append(unescape(text[start:i]))
            start = i + 1
        i += 1
    parts.append(unescape(text[start:]))
    return parts


def nameFromN(value):
    # N:family;given;additional;prefix;suffix -> 'given family'
    parts = splitStructured(value) + ['', '', '', '', '']
    return ' '.join(p for p in (parts[3], parts[1], parts[2], parts[0], parts[4]) if p)


# ---------- index ----------
def loadIndex(path):
    # names (sorted) and offsets of every contact, without keeping the contacts in memory
    global names, offsets
    gc.collect()
    found = []
    cardOffset = None
    fullName = ''
    nName = ''
    other = ''
    with open(path, 'rb') as f:
        for offset, line in readLines(f, 0):
            upper = line.upper()
            if upper == b'BEGIN:VCARD':
                cardOffset = offset
                fullName = nName = other = ''
            elif upper == b'END:VCARD' and cardOffset is not None:
                name = fullName or nName or other or '(no name)'
                found.append((name.lower(), name, cardOffset))
                cardOffset = None
            elif cardOffset is not None:
                key = propertyName(line)
                if key in (b'FN', b'N') or (key in (b'TEL', b'EMAIL', b'ORG') and not other):
                    parsed = parseLine(line)
                    if parsed:
                        if key == b'FN':
                            fullName = unescape(parsed[2]).strip()
                        elif key == b'N':
                            nName = nameFromN(parsed[2]).strip()
                        elif key == b'ORG':
                            other = splitStructured(parsed[2])[0].strip()
                        else:
                            other = parsed[2].strip()
    found.sort()
    names = [item[1] for item in found]
    offsets = array('I', [item[2] for item in found])
    found = None
    gc.collect()


# ---------- one contact ----------
def phoneLabel(types):
    for typeName, label in PHONE_TYPES:
        if typeName in types:
            return label
    return 'Phone'


def readContact(path, offset):
    # rows (value, label) of the contact that starts at offset
    rows = []
    fullName = ''
    with open(path, 'rb') as f:
        for lineOffset, line in readLines(f, offset):
            if line.upper() == b'END:VCARD':
                break
            parsed = parseLine(line)
            if not parsed:
                continue
            name, types, value = parsed
            if name == 'FN':
                fullName = unescape(value)
            elif name == 'N' and not fullName:
                fullName = nameFromN(value)
            elif name == 'TEL':
                if value.lower().startswith('tel:'):          # v4: TEL;VALUE=uri:tel:+351...
                    value = value[4:]
                rows.append((value, phoneLabel(types)))
            elif name == 'EMAIL':
                rows.append((unescape(value), 'Email'))
            elif name == 'ORG':
                rows.append((' - '.join(p for p in splitStructured(value) if p), 'Company'))
            elif name == 'TITLE':
                rows.append((unescape(value), 'Job'))
            elif name == 'ADR':
                rows.append((', '.join(p for p in splitStructured(value) if p), 'Address'))
            elif name == 'BDAY':
                if len(value) == 8 and value.isdigit():       # 19800521 -> 1980-05-21
                    value = value[:4] + '-' + value[4:6] + '-' + value[6:]
                rows.append((value, 'Birthday'))
            elif name == 'URL':
                rows.append((unescape(value), 'Web'))
            elif name == 'NOTE':
                rows.append((unescape(value), 'Note'))
    if fullName:
        rows.insert(0, (fullName, 'Name'))
    return rows


# ---------- default contacts file ----------
def createContactsFile():
    # empty contacts file: on the SD card if there is one, else asks to create it on flash
    # called by main_cyberdeck (Apps > Contacts) before it starts the file manager
    if lib_Files.mountSd():
        if not lib_Files.exists(SD_CONTACTS_FILE):
            try:
                lib_Files.makeFolders(lib_Files.parent(SD_CONTACTS_FILE))
                lib_Files.createFile(SD_CONTACTS_FILE)
            except OSError as e:
                lib_UI.showMessage('Could not create ' + SD_CONTACTS_FILE + ': ' + str(e), 'Error')
        return 'SD'
    if lib_Files.exists(FLASH_CONTACTS_FILE):
        return 'FLASH'
    if lib_UI.confirmBox('No SD card', 'Create ' + FLASH_CONTACTS_FILE + '?'):
        try:
            lib_Files.createFile(FLASH_CONTACTS_FILE)
        except OSError as e:
            lib_UI.showMessage('Could not create ' + FLASH_CONTACTS_FILE + ': ' + str(e), 'Error')


# ---------- add / edit / delete ----------
def newOriginal():
    # what buildCard keeps from the old contact: phone types, the other N parts, the full name
    return {'phoneTypes': [[], []], 'nameParts': ['', '', '', '', ''], 'fullName': ''}


def readForm(path, offset):
    # form values of the contact at offset, and what the form doesn't show (see newOriginal)
    values = [''] * len(FORM_LABELS)
    original = newOriginal()
    fullName = ''
    phones = 0
    with open(path, 'rb') as f:
        for lineOffset, line in readLines(f, offset):
            if line.upper() == b'END:VCARD':
                break
            parsed = parseLine(line)
            if not parsed:
                continue
            name, types, value = parsed
            if name == 'FN':
                fullName = unescape(value)
            elif name == 'N':
                parts = (splitStructured(value) + ['', '', '', '', ''])[:5]
                original['nameParts'] = parts       # family;given;additional;prefix;suffix
                values[FORM_LAST_NAME] = parts[0]
                values[FORM_NAME] = parts[1]
            elif name == 'TEL' and phones < 2:
                if value.lower().startswith('tel:'):
                    value = value[4:]
                values[FORM_PHONE + phones] = value
                original['phoneTypes'][phones] = types
                phones += 1
            elif name == 'EMAIL' and not values[FORM_EMAIL]:
                values[FORM_EMAIL] = unescape(value)
            elif name == 'ORG' and not values[FORM_COMPANY]:
                values[FORM_COMPANY] = ' - '.join(p for p in splitStructured(value) if p)
            elif name == 'ADR' and not values[FORM_ADDRESS]:
                values[FORM_ADDRESS] = ', '.join(p for p in splitStructured(value) if p)
    if not values[FORM_NAME] and not values[FORM_LAST_NAME]:
        values[FORM_NAME] = fullName           # no N line: the whole name goes in Name
        original['nameParts'][1] = fullName
    original['fullName'] = fullName
    return values, original


def escapeText(text):
    # vCard 3.0: \ , ; and new lines are escaped
    return text.replace('\\', '\\\\').replace('\n', '\\n').replace(',', '\\,').replace(';', '\\;')


def buildCard(values, original):
    # vCard 3.0 lines of the form values (empty fields are left out), END:VCARD last
    nameParts = original['nameParts']
    if original['fullName'] and values[FORM_NAME] == nameParts[1] and values[FORM_LAST_NAME] == nameParts[0]:
        fullName = original['fullName']        # name not changed: keep it as it was (middle name, Dr. ...)
    else:
        fullName = ' '.join(v for v in (nameParts[3], values[FORM_NAME], nameParts[2], values[FORM_LAST_NAME], nameParts[4]) if v)
    if not fullName:
        fullName = values[FORM_COMPANY] or values[FORM_PHONE] or values[FORM_EMAIL]
    lines = ['BEGIN:VCARD', 'VERSION:3.0',
             'N:' + ';'.join(escapeText(v) for v in (values[FORM_LAST_NAME], values[FORM_NAME], nameParts[2], nameParts[3], nameParts[4])),
             'FN:' + escapeText(fullName)]
    for i in range(2):
        phone = values[FORM_PHONE + i]
        if phone:
            types = [t.upper() for t in original['phoneTypes'][i]] or (['CELL'] if i == 0 else ['HOME'])
            lines.append('TEL;TYPE=' + ','.join(types) + ':' + phone)
    if values[FORM_EMAIL]:
        lines.append('EMAIL;TYPE=INTERNET:' + escapeText(values[FORM_EMAIL]))
    if values[FORM_COMPANY]:
        lines.append('ORG:' + escapeText(values[FORM_COMPANY]))
    if values[FORM_ADDRESS]:
        lines.append('ADR;TYPE=HOME:;;' + escapeText(values[FORM_ADDRESS]) + ';;;;')
    lines.append('END:VCARD')
    return lines


def cardEnd(path, offset):
    # where the contact that starts at offset ends (after its END:VCARD line)
    with open(path, 'rb') as f:
        f.seek(offset)
        position = offset
        while True:
            rawLine = f.readline()
            if not rawLine:
                return position
            position += len(rawLine)
            if rawLine.strip().upper() == b'END:VCARD':
                return position


def copyBytes(fIn, fOut, start, end):
    # copies the bytes from start to end (end None = to the end of the file)
    fIn.seek(start)
    while end is None or start < end:
        size = COPY_CHUNK if end is None else min(COPY_CHUNK, end - start)
        data = fIn.read(size)
        if not data:
            break
        fOut.write(data)
        start += len(data)


def copyKeptLines(fIn, fOut, start, end):
    # lines of the old contact the form doesn't replace (notes, 3rd phone, photo...), as they were
    fIn.seek(start)
    position = start
    counts = {}
    keep = False
    propertyStart = b''
    previous = b''
    while position < end:
        rawLine = fIn.readline()
        if not rawLine:
            break
        position += len(rawLine)
        line = rawLine.rstrip(b'\r\n')
        isContinuation = line[:1] in (b' ', b'\t') or (previous.endswith(b'=') and isQuotedPrintable(propertyStart))
        if not isContinuation:
            key = propertyName(line)
            counts[key] = counts.get(key, 0) + 1
            keep = not (key in REPLACED_ALWAYS or (key in REPLACED_FIRST and counts[key] <= REPLACED_FIRST[key]))
            propertyStart = line
        if keep:
            fOut.write(line + b'\r\n')
        previous = line


def saveCard(start, end, cardLines):
    # writes the file again with the contact from start to end replaced by cardLines:
    # cardLines None = delete it, start == end = new contact at that place
    tmpPath = filePath + '.tmp'
    with open(filePath, 'rb') as fIn:
        with open(tmpPath, 'wb') as fOut:
            copyBytes(fIn, fOut, 0, start)
            if cardLines is not None:
                if start > 0:
                    fIn.seek(start - 1)
                    if fIn.read(1) != b'\n':
                        fOut.write(b'\r\n')     # the file didn't end with a new line
                for line in cardLines[:-1]:
                    fOut.write(line.encode('utf-8') + b'\r\n')
                if end > start:
                    copyKeptLines(fIn, fOut, start, end)
                fOut.write(cardLines[-1].encode('utf-8') + b'\r\n')
            copyBytes(fIn, fOut, end, None)
    lib_Files.replaceFile(tmpPath, filePath)


def editForm(title, values, index=0):
    # Name, Last name, Phone... and Save; returns the new values, or None (Esc)
    values = list(values)
    changed = False
    menuTop = 0
    previousIndex = None                   # set when only the selection moved: two rows are drawn
    while True:
        options = [FORM_LABELS[i] + ': ' + values[i] for i in range(len(FORM_LABELS))] + ['Save']
        if previousIndex is None:
            lib_UI.drawTopBar(title)
        menuTop = lib_UI.drawList(options, None, index, menuTop, 0, None, previousIndex)
        previousIndex = None
        key = lib_UI.getKey()
        if key in lib_UI.KEY_UP:
            previousIndex = index
            index = (index - 1) % len(options)
        elif key in lib_UI.KEY_DOWN:
            previousIndex = index
            index = (index + 1) % len(options)
        elif key in lib_UI.KEY_ENTER:
            if index == len(FORM_LABELS):          # Save
                if not any(values):
                    lib_UI.showMessage('Fill in at least one field', title)
                else:
                    return values
            else:
                text = lib_UI.textEntry(FORM_LABELS[index], values[index], True, index in FORM_ACCENT_FIELDS)
                if text is not None and text != values[index]:
                    values[index] = text.strip()
                    changed = True
        elif key in lib_UI.KEY_ESC:
            if not changed or lib_UI.confirmBox('Discard changes?', title):
                return None


def addContact():
    # returns the new contact name, or None
    values = editForm('Add contact', [''] * len(FORM_LABELS))
    if values is None:
        return None
    lines = buildCard(values, newOriginal())
    try:
        size = lib_Files.fileSize(filePath)
        saveCard(size, size, lines)
    except OSError as e:
        lib_UI.showMessage('Save failed: ' + str(e), 'Error')
        return None
    return unescape(lines[3][3:])              # FN


def formField(rows, index):
    # form field to select when Enter is pressed on rows[index] of the contact screen
    label = rows[index][1]
    if label == 'Email':
        return FORM_EMAIL
    if label == 'Company':
        return FORM_COMPANY
    if label == 'Address':
        return FORM_ADDRESS
    if label in ('Mobile', 'Home', 'Work', 'Fax', 'Phone'):
        phonesBefore = 0
        for row in rows[:index]:
            if row[1] in ('Mobile', 'Home', 'Work', 'Fax', 'Phone'):
                phonesBefore += 1
        if phonesBefore < 2:
            return FORM_PHONE + phonesBefore
    return FORM_NAME


def editContact(index, field):
    # returns True when the contact was saved
    start = offsets[index]
    values, original = readForm(filePath, start)
    values = editForm(names[index], values, field)
    if values is None:
        return False
    try:
        saveCard(start, cardEnd(filePath, start), buildCard(values, original))
    except OSError as e:
        lib_UI.showMessage('Save failed: ' + str(e), 'Error')
        return False
    return True


def deleteContact(index):
    # returns True when the contact was deleted (confirm box starts on No)
    if not lib_UI.confirmBox('Delete contact?', names[index]):
        return False
    start = offsets[index]
    try:
        saveCard(start, cardEnd(filePath, start), None)
    except OSError as e:
        lib_UI.showMessage('Delete failed: ' + str(e), 'Error')
        return False
    return True


# ---------- screens ----------
def showContact(index):
    # returns True when the contact was edited or deleted (the list must be read again)
    rows = readContact(filePath, offsets[index])
    values = [row[0].replace('\n', ' ') for row in rows] + ['Delete contact']
    labels = [row[1] for row in rows] + ['']
    menuIndex = 0
    menuTop = 0
    previousIndex = None                   # set when only the selection moved: two rows are drawn
    while True:
        if previousIndex is None:
            lib_UI.drawTopBar(names[index], str(index + 1) + '/' + str(len(names)))
        menuTop = lib_UI.drawList(values, labels, menuIndex, menuTop, 0, None, previousIndex)
        previousIndex = None
        key = lib_UI.getKey()
        if key in lib_UI.KEY_UP:
            previousIndex = menuIndex
            menuIndex = (menuIndex - 1) % len(values)
        elif key in lib_UI.KEY_DOWN:
            previousIndex = menuIndex
            menuIndex = (menuIndex + 1) % len(values)
        elif key in lib_UI.KEY_ENTER:
            if menuIndex == len(values) - 1:
                if deleteContact(index):
                    return True
            elif editContact(index, formField(rows, menuIndex)):
                return True
        elif key in lib_UI.KEY_ESC:
            return False


def nextWithLetter(letter, start):
    # index of the next name starting with letter after start (wraps), or start
    for step in range(1, len(names) + 1):
        i = (start + step) % len(names)
        if lib_UI.removeAccents(names[i][:1]).lower() == letter:   # 'É' found with 'e'
            return i
    return start


def main(path, keyboard, rebootOnEsc=False):
    global kb, filePath
    kb = keyboard
    filePath = path
    lib_UI.loadSettings(kb)                # theme colors and display size from settings.py
    M5.Display.fillScreen(lib_UI.colorBackground)
    lib_UI.drawTopBar('Contacts')
    lib_UI.clearBody()
    lib_UI.setFont(lib_UI.FONT_16)
    M5.Display.setCursor(4, lib_UI.topPadding + 3)
    M5.Display.print('Reading...', lib_UI.colorText)
    loadIndex(path)
    menuIndex = 0                          # 0 = "Add contact", contact i is row i + 1
    menuTop = 0
    rows = lib_UI.visibleRows()
    previousIndex = None                   # set when only the selection moved: two rows are drawn
    while True:
        options = ['Add contact'] + names
        if previousIndex is None:
            lib_UI.drawTopBar(lib_Files.basename(path), str(len(names)) + ' contacts')
        menuTop = lib_UI.drawList(options, None, menuIndex, menuTop, 0, None, previousIndex)
        previousIndex = None
        key = lib_UI.getKey()
        if key in lib_UI.KEY_UP:
            previousIndex = menuIndex
            menuIndex = (menuIndex - 1) % len(options)
        elif key in lib_UI.KEY_DOWN:
            previousIndex = menuIndex
            menuIndex = (menuIndex + 1) % len(options)
        elif key in lib_UI.KEY_LEFT:
            previousIndex = menuIndex
            menuIndex = max(0, menuIndex - rows)
        elif key in lib_UI.KEY_RIGHT:
            previousIndex = menuIndex
            menuIndex = min(len(options) - 1, menuIndex + rows)
        elif key in lib_UI.KEY_ENTER:
            if menuIndex == 0:
                newName = addContact()
                if newName is not None:
                    loadIndex(path)
                    menuIndex = names.index(newName) + 1 if newName in names else 0
            elif showContact(menuIndex - 1):
                loadIndex(path)                # edited or deleted
                menuIndex = min(menuIndex, len(names))
        elif key in lib_UI.KEY_ESC:
            if rebootOnEsc:
                import machine
                machine.reset()
            else:
                return
        elif (97 <= key <= 122 or 65 <= key <= 90) and names:     # letter: jump
            previousIndex = menuIndex
            menuIndex = nextWithLetter(chr(key).lower(), menuIndex - 1) + 1
