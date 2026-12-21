# lib_GuestApp.py - check, install and start another firmware (.bin) in the ota_0 partition
import os, struct, hashlib

CHIP_ESP32S3 = 9
FLASH_SIZES = ('1MB', '2MB', '4MB', '8MB', '16MB', '32MB', '64MB', '128MB')
FLASH_SIZE_8MB = 3                 # value of the high 4 bits of header byte 3
GENERIC_NAMES = ('', 'arduino-lib-builder', 'app-template', 'esp-idf')
BLOCK = 4096


def _partition():
    import esp32
    found = esp32.Partition.find(esp32.Partition.TYPE_APP, label='ota_0')
    return found[0] if found else None


def _app_offset(f):
    # a "merged" .bin (bootloader + partition table + app, flashed at 0x0) has the
    # partition table at 0x8000: the app is at the offset of the first app partition
    f.seek(0x8000)
    table = f.read(0xC00)
    if table[:2] != b'\xaa\x50':
        return 0                                   # plain app .bin
    for i in range(0, len(table) - 32, 32):
        if table[i:i + 2] != b'\xaa\x50':
            break
        if table[i + 2] == 0:                      # type 0 = app
            return struct.unpack_from('<I', table, i + 4)[0]
    raise ValueError('merged .bin without an app')


def _text(raw):
    raw = raw.split(b'\x00')[0]
    try:
        return raw.decode().strip()
    except UnicodeError:
        return ''


def check(path, maxSize=None):
    # returns a dict describing the app, raises ValueError with a readable reason
    with open(path, 'rb') as f:
        fileSize = f.seek(0, 2)
        off = _app_offset(f)
        f.seek(off)
        h = f.read(24 + 8 + 256)                   # image header, 1st segment header, app description
        if len(h) < 288 or h[0] != 0xE9:
            raise ValueError('not an ESP32 firmware')
        chip = struct.unpack_from('<H', h, 12)[0]
        if chip != CHIP_ESP32S3:
            raise ValueError('not for ESP32-S3 (chip id %d)' % chip)
        if struct.unpack_from('<I', h, 32)[0] != 0xABCD5432:
            raise ValueError('not an app image (bootloader?)')
        segments, hashAppended = h[1], h[23]
        # walk the segments to find where the image ends
        pos = off + 24
        for _ in range(segments):
            f.seek(pos)
            pos += 8 + struct.unpack_from('<I', f.read(8), 4)[0]
        length = pos - off
        length += 16 - length % 16                 # padding + 1 checksum byte
        if hashAppended:
            length += 32                           # SHA-256 of the image
        if off + length > fileSize:
            raise ValueError('file is truncated')
        if hashAppended:                           # integrity check, like the bootloader does
            sha = hashlib.sha256()
            f.seek(off)
            left = length - 32
            while left:
                chunk = f.read(min(BLOCK, left))
                sha.update(chunk)
                left -= len(chunk)
            if sha.digest() != f.read(32):
                raise ValueError('corrupted file (SHA-256 mismatch)')
    if maxSize is not None and length > maxSize:
        raise ValueError('too big: %d KB, slot is %d KB' % (length // 1024, maxSize // 1024))
    name = _text(h[80:112])
    if name.lower() in GENERIC_NAMES:
        name = path.split('/')[-1]
        if name.lower().endswith('.bin'):
            name = name[:-4]
    return {
        'name': name,
        'version': _text(h[48:80]),
        'idf': _text(h[144:176]),
        'offset': off,
        'length': length,
        'flashSize': FLASH_SIZES[h[3] >> 4],
        'fixFlashSize': (h[3] >> 4) > FLASH_SIZE_8MB,
        'verified': bool(hashAppended),
    }


def install(path, info, progress=None):
    # copies the app into ota_0. An app built for a bigger flash chip than the Cardputer's
    # 8 MB would stop at startup: its header is changed to 8 MB and the SHA-256 recomputed
    part = _partition()
    if part is None:
        raise ValueError('no ota_0 partition in this firmware')
    off, length = info['offset'], info['length']
    hashStart = length - 32 if info['verified'] else None
    sha = hashlib.sha256()
    buf = bytearray(BLOCK)
    with open(path, 'rb') as f:
        f.seek(off)
        done = 0
        block = 0
        while done < length:
            n = f.readinto(buf)
            n = min(n, length - done)
            for i in range(n, BLOCK):
                buf[i] = 0xFF                      # pad the last block
            if done == 0 and info['fixFlashSize']:
                buf[3] = (FLASH_SIZE_8MB << 4) | (buf[3] & 0x0F)
            if hashStart is not None:
                if done + n <= hashStart:
                    sha.update(buf[:n] if n < BLOCK else buf)
                elif done < hashStart + 32:        # this block holds the hash: replace it
                    k = hashStart - done
                    if k > 0:
                        sha.update(buf[:k])
                    digest = sha.digest()
                    for i in range(32):
                        if 0 <= k + i < n:
                            buf[k + i] = digest[i]
            part.writeblocks(block, buf)           # erases the 4 KB block, then writes it
            block += 1
            done += n
            if progress:
                progress(done, length)
    return part


def boot():
    # starts the installed app. The bootloader keeps booting it on software resets (the app
    # restarting itself); power off/on, the reset button or USB bring back CyberDeck
    import machine
    part = _partition()
    part.set_boot()                                # raises OSError if the app is not valid
    machine.reset()


def clear_boot():
    # run first on every CyberDeck boot: forget the guest app choice in otadata, so that
    # CyberDeck's own resets (it resets to start each app) come back to CyberDeck. Writes the
    # flash only when there is a choice to forget
    import esp32
    found = esp32.Partition.find(esp32.Partition.TYPE_DATA, label='otadata')
    if not found:
        return
    head = bytearray(32)
    for block in (0, 1):                           # otadata keeps a copy in each 4 KB sector
        found[0].readblocks(block, head)
        if any(b != 0xFF for b in head):
            esp32.Partition(esp32.Partition.RUNNING).set_boot()   # factory: erases otadata
            return


def remove():
    # deletes the installed app: its first block is erased, so the slot no longer holds a valid
    # image, and the spiffs partition (the app's saved files) is erased so the next app starts clean
    import esp32
    part = _partition()
    if part is None:
        return
    clear_boot()
    part.ioctl(6, 0)                               # 6 = erase block: the image header is gone
    found = esp32.Partition.find(esp32.Partition.TYPE_DATA, label='spiffs')
    if found:
        for block in range(found[0].ioctl(4, 0)):  # 4 = block count
            found[0].ioctl(6, block)
