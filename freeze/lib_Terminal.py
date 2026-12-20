# Text screen that understands the vt100 / ANSI codes a shell sends, used by toolsSSHClient
# (no drawing here: the app draws the rows marked in dirty)
#
#   term = Terminal(columns, rows)
#   term.feed(bytes)              text from the host
#   term.lines[row]               bytearray of columns characters (only ASCII 32..126)
#   term.dirty[row]               True when the row changed since the app drew it (the app sets it back)
#   term.x, term.y                cursor
#   term.scrollback               rows that went off the top (oldest first), at most scrollbackMax
#   term.reply                    bytes the terminal must send back (cursor position report...), the app sends and clears it
#
# Colors and other attributes are ignored; characters that are not ASCII are shown as '?'.

NORMAL = 0
ESCAPE = 1
CSI = 2            # ESC [ ... final letter
STRING = 3         # ESC ] ... (window title...) until BEL or ESC \
STRING_ESCAPE = 4  # ESC inside a string
SKIP_ONE = 5       # ESC ( B and friends: one more byte to drop


class Terminal:
    def __init__(self, columns, rows, scrollbackMax=100):
        self.columns = columns
        self.rows = rows
        self.scrollbackMax = scrollbackMax
        self.scrollback = []
        self.reply = b''
        self.reset()

    def reset(self):
        self.lines = [self.blank() for _ in range(self.rows)]
        self.dirty = [True] * self.rows
        self.x = 0
        self.y = 0
        self.wrapNext = False           # the cursor is past the last column: the next character goes on a new line
        self.top = 0                    # scroll region
        self.bottom = self.rows - 1
        self.saved = (0, 0)
        self.state = NORMAL
        self.params = bytearray()

    def blank(self):
        return bytearray(b' ' * self.columns)

    def rowText(self, row):
        return bytes(self.lines[row]).decode().rstrip()

    def markDirty(self, first, last):
        for row in range(first, last + 1):
            self.dirty[row] = True

    # ---------- scrolling ----------
    def scrollUp(self, count=1):
        for _ in range(count):
            line = self.lines.pop(self.top)
            if self.top == 0 and self.bottom == self.rows - 1:
                self.scrollback.append(bytes(line))
                if len(self.scrollback) > self.scrollbackMax:
                    self.scrollback.pop(0)
            self.lines.insert(self.bottom, self.blank())
        self.markDirty(self.top, self.bottom)

    def scrollDown(self, count=1):
        for _ in range(count):
            self.lines.pop(self.bottom)
            self.lines.insert(self.top, self.blank())
        self.markDirty(self.top, self.bottom)

    def lineFeed(self):
        if self.y == self.bottom:
            self.scrollUp(1)
        elif self.y < self.rows - 1:
            self.y += 1

    # ---------- input ----------
    def feed(self, data):
        for c in data:
            state = self.state
            if state == NORMAL:
                if 32 <= c < 127:
                    if self.wrapNext:
                        self.x = 0
                        self.lineFeed()
                        self.wrapNext = False
                    self.lines[self.y][self.x] = c
                    self.dirty[self.y] = True
                    if self.x == self.columns - 1:
                        self.wrapNext = True
                    else:
                        self.x += 1
                elif c >= 0xC0:                # first byte of a UTF-8 character: one '?'
                    self.feed(b'?')
                elif c >= 0x80:                # rest of a UTF-8 character
                    pass
                elif c == 27:
                    self.state = ESCAPE
                elif c == 13:
                    self.x = 0
                    self.wrapNext = False
                elif c == 10 or c == 11 or c == 12:
                    self.lineFeed()
                    self.wrapNext = False
                elif c == 8:
                    if self.x > 0:
                        self.x -= 1
                    self.wrapNext = False
                elif c == 9:
                    self.x = min(self.columns - 1, (self.x // 8 + 1) * 8)
                    self.wrapNext = False
            elif state == ESCAPE:
                self.escape(c)
            elif state == CSI:
                if 0x30 <= c <= 0x3F:
                    self.params.append(c)
                elif 0x40 <= c <= 0x7E:
                    self.state = NORMAL
                    self.csi(c)
                elif c == 27:
                    self.state = ESCAPE
                elif c == 24 or c == 26:       # CAN / SUB cancel the sequence
                    self.state = NORMAL
            elif state == STRING:
                if c == 7:
                    self.state = NORMAL
                elif c == 27:
                    self.state = STRING_ESCAPE
            elif state == STRING_ESCAPE:
                self.state = NORMAL if c == 92 else STRING
            else:                              # SKIP_ONE
                self.state = NORMAL

    def escape(self, c):
        self.state = NORMAL
        if c == 91:                            # [
            self.state = CSI
            self.params = bytearray()
        elif c in (93, 80, 88, 94, 95):        # ] P X ^ _ : strings we ignore
            self.state = STRING
        elif c in (40, 41, 42, 43, 35, 37):    # ( ) * + # % : one more byte
            self.state = SKIP_ONE
        elif c == 55:                          # 7 save cursor
            self.saved = (self.x, self.y)
        elif c == 56:                          # 8 restore cursor
            self.x, self.y = self.saved
            self.wrapNext = False
        elif c == 68:                          # D index
            self.lineFeed()
        elif c == 69:                          # E next line
            self.x = 0
            self.lineFeed()
        elif c == 77:                          # M reverse index
            if self.y == self.top:
                self.scrollDown(1)
            elif self.y > 0:
                self.y -= 1
        elif c == 99:                          # c reset
            self.reset()

    def csi(self, final):
        params = self.params
        if params and params[0] in (60, 61, 62, 63):   # < = > ? private modes (cursor on/off...) ignored
            return
        numbers = []
        if params:
            for part in bytes(params).decode().split(';'):
                try:
                    numbers.append(int(part))
                except ValueError:
                    numbers.append(0)

        def number(index, default=1):
            value = numbers[index] if index < len(numbers) else 0
            return value if value else default

        if final == 109:                       # m colors: ignored
            return
        self.wrapNext = False
        rows = self.rows
        columns = self.columns
        if final == 65:                        # A up
            self.y = max(self.top if self.y >= self.top else 0, self.y - number(0))
        elif final == 66 or final == 101:      # B e down
            self.y = min(self.bottom if self.y <= self.bottom else rows - 1, self.y + number(0))
        elif final == 67 or final == 97:       # C a right
            self.x = min(columns - 1, self.x + number(0))
        elif final == 68:                      # D left
            self.x = max(0, self.x - number(0))
        elif final == 69:                      # E next lines
            self.y = min(rows - 1, self.y + number(0))
            self.x = 0
        elif final == 70:                      # F previous lines
            self.y = max(0, self.y - number(0))
            self.x = 0
        elif final == 71 or final == 96:       # G ` column
            self.x = min(columns - 1, number(0) - 1)
        elif final == 72 or final == 102:      # H f position
            self.y = min(rows - 1, number(0) - 1)
            self.x = min(columns - 1, number(1) - 1)
        elif final == 100:                     # d row
            self.y = min(rows - 1, number(0) - 1)
        elif final == 74:                      # J erase screen
            mode = number(0, 0)
            if mode == 0:
                self.eraseLine(self.y, self.x, columns)
                for row in range(self.y + 1, rows):
                    self.eraseLine(row, 0, columns)
            elif mode == 1:
                for row in range(0, self.y):
                    self.eraseLine(row, 0, columns)
                self.eraseLine(self.y, 0, self.x + 1)
            else:
                for row in range(rows):
                    self.eraseLine(row, 0, columns)
        elif final == 75:                      # K erase line
            mode = number(0, 0)
            if mode == 0:
                self.eraseLine(self.y, self.x, columns)
            elif mode == 1:
                self.eraseLine(self.y, 0, self.x + 1)
            else:
                self.eraseLine(self.y, 0, columns)
        elif final == 88:                      # X erase characters
            self.eraseLine(self.y, self.x, min(columns, self.x + number(0)))
        elif final == 80:                      # P delete characters
            line = self.lines[self.y]
            count = min(number(0), columns - self.x)
            self.lines[self.y] = bytearray(line[:self.x] + line[self.x + count:] + b' ' * count)
            self.dirty[self.y] = True
        elif final == 64:                      # @ insert blanks
            line = self.lines[self.y]
            count = min(number(0), columns - self.x)
            self.lines[self.y] = bytearray((line[:self.x] + b' ' * count + line[self.x:])[:columns])
            self.dirty[self.y] = True
        elif final == 76:                      # L insert lines
            if self.top <= self.y <= self.bottom:
                for _ in range(min(number(0), self.bottom - self.y + 1)):
                    self.lines.pop(self.bottom)
                    self.lines.insert(self.y, self.blank())
                self.markDirty(self.y, self.bottom)
                self.x = 0
        elif final == 77:                      # M delete lines
            if self.top <= self.y <= self.bottom:
                for _ in range(min(number(0), self.bottom - self.y + 1)):
                    self.lines.pop(self.y)
                    self.lines.insert(self.bottom, self.blank())
                self.markDirty(self.y, self.bottom)
                self.x = 0
        elif final == 83:                      # S scroll up
            self.scrollUp(min(number(0), rows))
        elif final == 84:                      # T scroll down
            self.scrollDown(min(number(0), rows))
        elif final == 114:                     # r scroll region
            top = number(0) - 1
            bottom = min(rows, number(1, rows)) - 1
            if top < bottom:
                self.top = top
                self.bottom = bottom
                self.x = 0
                self.y = 0
        elif final == 115:                     # s save cursor
            self.saved = (self.x, self.y)
        elif final == 117:                     # u restore cursor
            self.x, self.y = self.saved
        elif final == 110:                     # n status report
            if number(0) == 6:
                self.reply += ('\x1b[%d;%dR' % (self.y + 1, self.x + 1)).encode()
            elif number(0) == 5:
                self.reply += b'\x1b[0n'
        elif final == 99:                      # c "what terminal are you": a vt100
            self.reply += b'\x1b[?1;2c'
        # h l (modes), t, q...: ignored

    def eraseLine(self, row, start, end):
        line = self.lines[row]
        for i in range(start, end):
            line[i] = 32
        self.dirty[row] = True
