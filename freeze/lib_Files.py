# File helpers shared by toolsFileManager, lib_TextEditor and appsNotes
# Functions that change files raise OSError when they fail, the apps show the message.

import os
import gc
import machine
from machine import Pin

SD_MOUNT = '/sd'
FLASH_MOUNT = '/flash'
COPY_CHUNK = 1024          # bytes copied at a time, small so big files don't need much RAM


# ---------- paths ----------
def join(base, name):
    return base + name if base.endswith('/') else base + '/' + name


def parent(path):
    if path == '/':
        return '/'
    p = path.rsplit('/', 1)[0]
    return p if p else '/'


def basename(path):
    return path.rsplit('/', 1)[-1]


# ---------- checks ----------
def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def isDir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def isFile(path):
    try:
        return os.stat(path)[0] & 0x4000 == 0
    except OSError:
        return False


def fileSize(path):
    return os.stat(path)[6]


# ---------- storage ----------
def mountSd():
    try:
        os.listdir(SD_MOUNT)            # already mounted (by the firmware, the OS or another app)
        return True
    except OSError:
        pass
    Pin(5, Pin.OUT, value=1)            # LoRa cap CS high before touching the SPI bus
    try:
        # machine.SDCard directly: UIFlow's hardware.sdcard.SDCard() first unmounts /sd and
        # prints the error when nothing was mounted ("[Errno 22] EINVAL" on every boot)
        sd = machine.SDCard(slot=3, width=1, sck=40, miso=39, mosi=14, cs=12, freq=20000000)
        os.mount(sd, SD_MOUNT)
        os.listdir(SD_MOUNT)            # check that it really worked
        return True
    except Exception as e:
        print('could not mount sd:', e)
        return False


def makeFolders(path):
    # like os.makedirs: create every folder of the path that does not exist yet
    # returns True if the folder is there after
    current = ''
    for part in path.strip('/').split('/'):
        current += '/' + part
        if not isDir(current):
            try:
                os.mkdir(current)
            except OSError:
                pass
    return isDir(path)


def formatSize(size):
    if size >= 1024 * 1024 * 1024:
        return '%.1fG' % (size / (1024 * 1024 * 1024))
    elif size >= 1024 * 1024:
        return '%.1fM' % (size / (1024 * 1024))
    return str(size // 1024) + 'K'


def spaceText(path):
    # 'free / total' of the storage path is on, '' if it can't be read
    try:
        s = os.statvfs(path)
        return formatSize(s[0] * s[3]) + ' free / ' + formatSize(s[0] * s[2])
    except OSError:
        return ''


# ---------- folders ----------
def listFolder(path):
    # sorted names, folders end with '/'; None if the folder can't be read
    try:
        names = os.listdir(path)
    except OSError:
        return None
    out = [name + '/' if isDir(join(path, name)) else name for name in names]
    out.sort()
    return out


def listFiles(path):
    # sorted file names only (no folders); None if the folder can't be read
    try:
        names = os.listdir(path)
    except OSError:
        return None
    out = [name for name in names if isFile(join(path, name))]
    out.sort()
    return out


# ---------- read / write ----------
def readLines(path):
    # returns (lines, lineEnding): one string per line without the line ending,
    # lineEnding is '\r\n' if the file uses Windows line endings, else '\n'.
    # If the file ends with a newline the last line is '' (writeLines puts it back).
    gc.collect()
    # the whole file is kept in memory, so stop before running out of it
    if fileSize(path) > gc.mem_free() // 4:
        raise OSError('File too big to edit')
    lines = []
    lineEnding = '\n'
    endsWithNewline = False
    with open(path, 'rb') as f:
        while True:
            rawLine = f.readline()
            if not rawLine:
                break
            endsWithNewline = rawLine.endswith(b'\n')
            if rawLine.endswith(b'\r\n'):
                lineEnding = '\r\n'
            lines.append(rawLine.rstrip(b'\r\n').decode('utf-8', 'ignore'))
    if endsWithNewline or not lines:
        lines.append('')
    return lines, lineEnding


def replaceFile(tmpPath, path):
    # rename tmpPath over path; the SD card (FAT) can't rename over an existing file
    try:
        os.rename(tmpPath, path)
    except OSError:
        os.remove(path)
        os.rename(tmpPath, path)


def writeLines(path, lines, lineEnding='\n'):
    # write to a temp file, then rename: a failed write doesn't break the old file
    tmpPath = path + '.tmp'
    with open(tmpPath, 'w') as f:
        for i in range(len(lines)):
            if i > 0:
                f.write(lineEnding)
            f.write(lines[i])
    replaceFile(tmpPath, path)


def createFile(path):
    # new empty file, fails if it already exists
    if exists(path):
        raise OSError('Already exists')
    with open(path, 'w') as f:
        pass


# ---------- copy / rename / delete ----------
def copyFile(source, destination):
    # copies in small chunks; fails if destination already exists
    if exists(destination):
        raise OSError('Already exists')
    buffer = bytearray(COPY_CHUNK)
    with open(source, 'rb') as fIn:
        with open(destination, 'wb') as fOut:
            while True:
                n = fIn.readinto(buffer)
                if not n:
                    break
                fOut.write(buffer if n == COPY_CHUNK else buffer[:n])


def rename(path, newName):
    # new name in the same folder; returns the new path
    if not newName or '/' in newName:
        raise OSError('Bad name')
    newPath = join(parent(path), newName)
    if newPath != path and exists(newPath):
        raise OSError('Already exists')
    os.rename(path, newPath)
    return newPath


def delete(path):
    # files, and folders with everything inside them
    if isDir(path):
        for name in os.listdir(path):
            delete(join(path, name))
        os.rmdir(path)
    else:
        os.remove(path)
