# Small SSH-2 client for MicroPython, used by toolsSSHClient
# (the firmware has no SSH, so everything is here in Python)
#
#   key exchange  curve25519-sha256 (X25519 in Python, big ints)
#   host key      ssh-ed25519 or rsa-sha2-256, the signature is checked here,
#                 the app decides if it trusts the key (checkHostKey callback)
#   cipher        aes128-ctr (CTR made from cryptolib AES-ECB, the firmware has no CTR mode)
#   mac           hmac-sha2-256
#   login         password, keyboard-interactive (one password prompt)
#   one session channel with a pty and a shell
#
# Use:
#   client = SshClient(progress)           progress(text) shows what it is doing (or None)
#   client.connect(host, port, checkHostKey)   checkHostKey(keyBlob) -> True to trust it
#   client.login(user, password)           True / False (wrong password); may be called again
#   client.openShell('vt100', cols, rows, widthPx, heightPx)
#   data = client.poll()                   bytes from the shell, b'' when nothing new
#   client.send(b'ls\r')
#   client.closed / client.closeReason     True when the server closed the connection
#   client.close()

import os
import struct
import socket
import select
import hashlib

try:
    import cryptolib
except ImportError:
    import ucryptolib as cryptolib

CLIENT_VERSION = b'SSH-2.0-Cyberdeck_1.0'
KEX_ALGORITHMS = ('curve25519-sha256', 'curve25519-sha256@libssh.org')
HOST_KEY_ALGORITHMS = ('ssh-ed25519', 'rsa-sha2-256')
CIPHER = 'aes128-ctr'
MAC = 'hmac-sha2-256'
STRICT_KEX_CLIENT = 'kex-strict-c-v00@openssh.com'   # Terrapin fix: sequence numbers restart after the key exchange
STRICT_KEX_SERVER = 'kex-strict-s-v00@openssh.com'

WINDOW_SIZE = 32768        # how much the server may send before we say we read it (RAM is small)
MAX_PACKET = 4096          # biggest data packet we accept
MAX_PACKET_LENGTH = 35000  # biggest SSH packet at all (RFC 4253)

# message numbers
MSG_DISCONNECT = 1
MSG_IGNORE = 2
MSG_UNIMPLEMENTED = 3
MSG_DEBUG = 4
MSG_SERVICE_REQUEST = 5
MSG_SERVICE_ACCEPT = 6
MSG_EXT_INFO = 7
MSG_KEXINIT = 20
MSG_NEWKEYS = 21
MSG_KEX_ECDH_INIT = 30
MSG_KEX_ECDH_REPLY = 31
MSG_USERAUTH_REQUEST = 50
MSG_USERAUTH_FAILURE = 51
MSG_USERAUTH_SUCCESS = 52
MSG_USERAUTH_BANNER = 53
MSG_USERAUTH_INFO_REQUEST = 60     # same number as PASSWD_CHANGEREQ (password method)
MSG_USERAUTH_INFO_RESPONSE = 61
MSG_GLOBAL_REQUEST = 80
MSG_REQUEST_FAILURE = 82
MSG_CHANNEL_OPEN = 90
MSG_CHANNEL_OPEN_CONFIRMATION = 91
MSG_CHANNEL_OPEN_FAILURE = 92
MSG_CHANNEL_WINDOW_ADJUST = 93
MSG_CHANNEL_DATA = 94
MSG_CHANNEL_EXTENDED_DATA = 95
MSG_CHANNEL_EOF = 96
MSG_CHANNEL_CLOSE = 97
MSG_CHANNEL_REQUEST = 98
MSG_CHANNEL_SUCCESS = 99
MSG_CHANNEL_FAILURE = 100


class SshError(Exception):
    pass


# ---------- encoding ----------
def u32(n):
    return struct.pack('>I', n)


def sshString(data):
    if isinstance(data, str):
        data = data.encode()
    return u32(len(data)) + data


def mpint(n):
    # positive numbers only (all we need): big endian, no leading zeros, a 0 byte in front if the top bit is set
    if n == 0:
        return u32(0)
    length = 1
    while n >> (8 * length):
        length += 1
    data = n.to_bytes(length, 'big')
    if data[0] & 0x80:
        data = b'\x00' + data
    return sshString(data)


class Reader:
    # reads SSH fields from a packet
    def __init__(self, data, position=0):
        self.data = data
        self.position = position

    def byte(self):
        if self.position >= len(self.data):
            raise SshError('Short packet')
        self.position += 1
        return self.data[self.position - 1]

    def boolean(self):
        return self.byte() != 0

    def u32(self):
        if self.position + 4 > len(self.data):
            raise SshError('Short packet')
        self.position += 4
        return struct.unpack('>I', self.data[self.position - 4:self.position])[0]

    def string(self):
        length = self.u32()
        if self.position + length > len(self.data):
            raise SshError('Short packet')
        self.position += length
        return bytes(self.data[self.position - length:self.position])

    def text(self):
        return decodeText(self.string())

    def nameList(self):
        text = self.text()
        return text.split(',') if text else []

    def mpint(self):
        return int.from_bytes(self.string() or b'\x00', 'big')


def decodeText(data):
    try:
        return data.decode()
    except Exception:
        return ''.join(chr(b) if 32 <= b < 127 or b == 10 else '?' for b in data)


def powMod(base, exponent, modulus):
    try:
        return pow(base, exponent, modulus)
    except Exception:          # firmware without 3 argument pow
        result = 1
        base %= modulus
        while exponent:
            if exponent & 1:
                result = result * base % modulus
            exponent >>= 1
            base = base * base % modulus
        return result


def sha256(data):
    return hashlib.sha256(data).digest()


# ---------- SHA-512 (for ed25519; hashlib on the firmware has no sha512) ----------
MASK64 = 0xFFFFFFFFFFFFFFFF
sha512Constants = None
sha512Start = None


def integerRoot(n, k):
    # biggest x with x**k <= n
    high = 1
    while high ** k <= n:
        high <<= 1
    low = high >> 1
    while low < high:
        middle = (low + high + 1) >> 1
        if middle ** k <= n:
            low = middle
        else:
            high = middle - 1
    return low


def sha512Setup():
    # the constants are the fraction bits of the square / cube roots of the first primes,
    # computed once instead of typing 88 numbers
    global sha512Constants, sha512Start
    primes = []
    candidate = 2
    while len(primes) < 80:
        if all(candidate % p for p in primes if p * p <= candidate):
            primes.append(candidate)
        candidate += 1
    sha512Constants = [integerRoot(p << 192, 3) & MASK64 for p in primes]
    sha512Start = [integerRoot(p << 128, 2) & MASK64 for p in primes[:8]]


def rotateRight64(x, n):
    return ((x >> n) | (x << (64 - n))) & MASK64


def sha512Python(data):
    if sha512Constants is None:
        sha512Setup()
    k = sha512Constants
    h = list(sha512Start)
    length = len(data)
    data = bytes(data) + b'\x80' + b'\x00' * ((111 - length) % 128) + (length * 8).to_bytes(16, 'big')
    for offset in range(0, len(data), 128):
        w = [int.from_bytes(data[offset + i * 8:offset + i * 8 + 8], 'big') for i in range(16)]
        for i in range(16, 80):
            x = w[i - 15]
            y = w[i - 2]
            s0 = rotateRight64(x, 1) ^ rotateRight64(x, 8) ^ (x >> 7)
            s1 = rotateRight64(y, 19) ^ rotateRight64(y, 61) ^ (y >> 6)
            w.append((w[i - 16] + s0 + w[i - 7] + s1) & MASK64)
        a, b, c, d, e, f, g, hh = h
        for i in range(80):
            s1 = rotateRight64(e, 14) ^ rotateRight64(e, 18) ^ rotateRight64(e, 41)
            choice = (e & f) ^ ((e ^ MASK64) & g)
            t1 = (hh + s1 + choice + k[i] + w[i]) & MASK64
            s0 = rotateRight64(a, 28) ^ rotateRight64(a, 34) ^ rotateRight64(a, 39)
            majority = (a & b) ^ (a & c) ^ (b & c)
            t2 = (s0 + majority) & MASK64
            hh = g
            g = f
            f = e
            e = (d + t1) & MASK64
            d = c
            c = b
            b = a
            a = (t1 + t2) & MASK64
        h = [(x + y) & MASK64 for x, y in zip(h, (a, b, c, d, e, f, g, hh))]
    return b''.join(x.to_bytes(8, 'big') for x in h)


def sha512(data):
    if hasattr(hashlib, 'sha512'):
        return hashlib.sha512(data).digest()
    return sha512Python(data)


# ---------- curve25519 (X25519 key exchange and ed25519 signatures) ----------
P25519 = 2 ** 255 - 19
ED_ORDER = 2 ** 252 + 27742317777372353535851937790883648493
edD = None
edD2 = None
edSqrtMinus1 = None
edBase = None


def inverse(x):
    return powMod(x, P25519 - 2, P25519)


def x25519(scalar, uBytes):
    # RFC 7748 Montgomery ladder
    p = P25519
    k = bytearray(scalar)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    k = int.from_bytes(k, 'little')
    u = int.from_bytes(uBytes, 'little') & ((1 << 255) - 1)
    x1 = u
    x2, z2, x3, z3 = 1, 0, u, 1
    swap = 0
    for t in range(254, -1, -1):
        bit = (k >> t) & 1
        if swap ^ bit:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = bit
        a = x2 + z2
        aa = a * a % p
        b = x2 - z2
        bb = b * b % p
        e = aa - bb
        c = x3 + z3
        d = x3 - z3
        da = d * a % p
        cb = c * b % p
        x3 = (da + cb) * (da + cb) % p
        z3 = x1 * ((da - cb) * (da - cb) % p) % p
        x2 = aa * bb % p
        z2 = e * (aa + 121665 * e) % p
    if swap:
        x2, z2 = x3, z3
    return (x2 * inverse(z2) % p).to_bytes(32, 'little')


def edSetup():
    global edD, edD2, edSqrtMinus1, edBase
    edD = -121665 * inverse(121666) % P25519
    edD2 = 2 * edD % P25519
    edSqrtMinus1 = powMod(2, (P25519 - 1) // 4, P25519)
    edBase = edDecode((4 * inverse(5) % P25519).to_bytes(32, 'little'))


def edDecode(data):
    # 32 bytes -> point (x, y, z, t) in extended coordinates, None if not on the curve
    p = P25519
    y = int.from_bytes(data, 'little')
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= p:
        return None
    xx = (y * y - 1) * inverse(edD * y * y + 1) % p
    x = powMod(xx, (p + 3) // 8, p)
    if (x * x - xx) % p:
        x = x * edSqrtMinus1 % p
    if (x * x - xx) % p:
        return None
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = p - x
    return (x, y, 1, x * y % p)


def edAdd(first, second):
    # works for doubling too
    p = P25519
    x1, y1, z1, t1 = first
    x2, y2, z2, t2 = second
    a = (y1 - x1) * (y2 - x2) % p
    b = (y1 + x1) * (y2 + x2) % p
    c = t1 * edD2 % p * t2 % p
    d = 2 * z1 * z2 % p
    e = b - a
    f = d - c
    g = d + c
    h = b + a
    return (e * f % p, g * h % p, f * g % p, e * h % p)


def ed25519Verify(publicKey, signature, message):
    if len(publicKey) != 32 or len(signature) != 64:
        return False
    if edBase is None:
        edSetup()
    p = P25519
    a = edDecode(publicKey)
    if a is None:
        return False
    s = int.from_bytes(signature[32:], 'little')
    if s >= ED_ORDER:
        return False
    k = int.from_bytes(sha512(signature[:32] + publicKey + message), 'little') % ED_ORDER
    # s*B - k*A must be R; both scalars in one double-and-add loop
    minusA = ((p - a[0]) % p, a[1], a[2], (p - a[3]) % p)
    both = edAdd(edBase, minusA)
    point = (0, 1, 1, 0)
    for i in range(255, -1, -1):
        point = edAdd(point, point)
        sBit = (s >> i) & 1
        kBit = (k >> i) & 1
        if sBit and kBit:
            point = edAdd(point, both)
        elif sBit:
            point = edAdd(point, edBase)
        elif kBit:
            point = edAdd(point, minusA)
    zInverse = inverse(point[2])
    x = point[0] * zInverse % p
    y = point[1] * zInverse % p
    return (y | ((x & 1) << 255)).to_bytes(32, 'little') == bytes(signature[:32])


# ---------- RSA (rsa-sha2-256 host keys) ----------
SHA256_DIGEST_INFO = b'\x30\x31\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04\x02\x01\x05\x00\x04\x20'


def rsaVerify(exponent, modulusBytes, signature, message):
    start = 0
    while start < len(modulusBytes) and modulusBytes[start] == 0:
        start += 1
    size = len(modulusBytes) - start
    modulus = int.from_bytes(modulusBytes, 'big')
    if size < 128:                             # under 1024 bits: not safe
        return False
    value = int.from_bytes(signature, 'big')
    if value >= modulus:
        return False
    decoded = powMod(value, exponent, modulus).to_bytes(size, 'big')
    expected = (b'\x00\x01' + b'\xff' * (size - 3 - len(SHA256_DIGEST_INFO) - 32) + b'\x00'
                + SHA256_DIGEST_INFO + sha256(message))
    return decoded == expected


def verifyHostKey(algorithm, keyBlob, signatureBlob, message):
    key = Reader(keyBlob)
    keyType = key.string()
    signature = Reader(signatureBlob)
    signatureType = signature.string()
    signatureData = signature.string()
    if algorithm == 'ssh-ed25519':
        if keyType != b'ssh-ed25519' or signatureType != b'ssh-ed25519':
            return False
        return ed25519Verify(key.string(), signatureData, message)
    if algorithm == 'rsa-sha2-256':
        if keyType != b'ssh-rsa' or signatureType != b'rsa-sha2-256':
            return False
        exponent = key.mpint()
        return rsaVerify(exponent, key.string(), signatureData, message)
    return False


# ---------- AES-CTR and HMAC ----------
MASK128 = (1 << 128) - 1


class AesCtr:
    def __init__(self, key, iv):
        self.aes = cryptolib.aes(key, 1)       # 1 = ECB, the counter blocks are made here
        self.counter = int.from_bytes(iv, 'big')

    def process(self, data):
        # data is always whole 16 byte blocks (SSH packets are)
        blocks = len(data) // 16
        counterBlocks = bytearray(blocks * 16)
        counter = self.counter
        for i in range(blocks):
            counterBlocks[i * 16:i * 16 + 16] = ((counter + i) & MASK128).to_bytes(16, 'big')
        self.counter = (counter + blocks) & MASK128
        keyStream = self.aes.encrypt(counterBlocks)
        # xor as big numbers: much faster than byte by byte in Python
        return (int.from_bytes(data, 'big') ^ int.from_bytes(keyStream, 'big')).to_bytes(len(data), 'big')


class HmacSha256:
    def __init__(self, key):
        key = key + b'\x00' * (64 - len(key))
        self.innerKey = bytes(b ^ 0x36 for b in key)
        self.outerKey = bytes(b ^ 0x5c for b in key)

    def mac(self, data):
        return sha256(self.outerKey + sha256(self.innerKey + data))


def chooseAlgorithm(ours, theirs, what):
    for name in ours:
        if name in theirs:
            return name
    raise SshError('No common ' + what + ': server has ' + ','.join(theirs)[:60])


# ---------- client ----------
class SshClient:
    def __init__(self, progress=None):
        self.progress = progress or (lambda text: None)
        self.sock = None
        self.poller = None
        self.buffer = b''
        self.packetHead = None          # first decrypted block of the packet being received
        self.packetTotal = 0
        self.sendSequence = 0
        self.receiveSequence = 0
        self.sendCipher = None
        self.sendMac = None
        self.receiveCipher = None
        self.receiveMac = None
        self.serverVersion = b''
        self.sessionId = None
        self.hostKey = None
        self.strictKex = False
        self.checkHostKey = None
        self.serviceAccepted = False
        self.banner = ''
        self.channelOpen = False
        self.remoteChannel = 0
        self.remoteWindow = 0
        self.remoteMaxPacket = 0
        self.received = 0               # bytes received since the last window adjust
        self.pending = []               # shell data that came while waiting for something else
        self.closed = False
        self.closeSent = False
        self.closeReason = ''
        self.exitStatus = None

    # ----- socket -----
    def sendAll(self, data):
        data = memoryview(data)
        while data:
            sent = self.sock.send(data)
            if sent is None or sent <= 0:
                raise SshError('Send failed')
            data = data[sent:]

    def fill(self):
        # wait for more bytes (the socket timeout ends the wait)
        try:
            data = self.sock.recv(4096)
        except OSError as e:
            raise SshError('No answer from server (' + str(e) + ')')
        if not data:
            raise SshError('Connection closed by server')
        self.buffer += data

    def readLine(self):
        while b'\n' not in self.buffer:
            if len(self.buffer) > 1024:
                raise SshError('Not an SSH server')
            self.fill()
        end = self.buffer.index(b'\n') + 1
        line = self.buffer[:end]
        self.buffer = self.buffer[end:]
        return line

    # ----- packets -----
    def sendPacket(self, payload):
        padding = 16 - (5 + len(payload)) % 16
        if padding < 4:
            padding += 16
        packet = struct.pack('>IB', 1 + len(payload) + padding, padding) + payload + os.urandom(padding)
        if self.sendCipher:
            mac = self.sendMac.mac(u32(self.sendSequence) + packet)
            packet = self.sendCipher.process(packet) + mac
        self.sendSequence = (self.sendSequence + 1) & 0xFFFFFFFF
        self.sendAll(packet)

    def readPacket(self):
        # a whole packet from the buffer, or None if it is not all here yet
        if self.packetHead is None:
            if len(self.buffer) < 16:
                return None
            head = self.buffer[:16]
            if self.receiveCipher:
                head = self.receiveCipher.process(head)
            length = struct.unpack('>I', head[:4])[0]
            blockSize = 16 if self.receiveCipher else 8
            if length < 12 or length > MAX_PACKET_LENGTH or (length + 4) % blockSize:
                raise SshError('Bad packet from server')
            self.packetHead = head
            self.packetTotal = 4 + length
        total = self.packetTotal
        macLength = 32 if self.receiveMac else 0
        if len(self.buffer) < total + macLength:
            return None
        rest = self.buffer[16:total]
        if rest and self.receiveCipher:
            rest = self.receiveCipher.process(rest)
        packet = self.packetHead + rest
        if self.receiveMac:
            if self.receiveMac.mac(u32(self.receiveSequence) + packet) != self.buffer[total:total + macLength]:
                raise SshError('Bad MAC (data changed on the way)')
        self.buffer = self.buffer[total + macLength:]
        self.packetHead = None
        self.receiveSequence = (self.receiveSequence + 1) & 0xFFFFFFFF
        padding = packet[4]
        if padding < 4 or 5 + padding > total:
            raise SshError('Bad packet padding')
        return packet[5:total - padding]

    def waitPacket(self):
        # next packet that matters (blocking, the socket timeout applies)
        while True:
            packet = self.readPacket()
            while packet is None:
                self.fill()
                packet = self.readPacket()
            kind = packet[0]
            if kind == MSG_DISCONNECT:
                reader = Reader(packet, 1)
                reader.u32()
                self.closed = True
                raise SshError('Server: ' + reader.text())
            if kind in (MSG_IGNORE, MSG_DEBUG, MSG_UNIMPLEMENTED):
                continue
            return packet

    # ----- connect and key exchange -----
    def connect(self, host, port, checkHostKey, timeout=15):
        self.checkHostKey = checkHostKey
        self.progress('Looking up ' + host)
        try:
            info = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
        except OSError:
            raise SshError('Host not found: ' + host)
        self.progress('Connecting to ' + host)
        self.sock = socket.socket(info[0], socket.SOCK_STREAM)
        self.sock.settimeout(timeout)
        try:
            self.sock.connect(info[-1])
        except OSError as e:
            raise SshError('Could not connect (' + str(e) + ')')
        self.sendAll(CLIENT_VERSION + b'\r\n')
        for _ in range(50):                        # servers may send other lines before the version
            line = self.readLine()
            if line.startswith(b'SSH-'):
                break
        else:
            raise SshError('Not an SSH server')
        self.serverVersion = line.rstrip(b'\r\n')
        if not (self.serverVersion.startswith(b'SSH-2.0-') or self.serverVersion.startswith(b'SSH-1.99-')):
            raise SshError('Server is not SSH 2')
        self.keyExchange(None)

    def keyExchange(self, serverKexinit):
        # first exchange (serverKexinit None) or a new one the server asked for (its KEXINIT packet)
        self.progress('Key exchange')
        kexList = KEX_ALGORITHMS + ((STRICT_KEX_CLIENT,) if self.sessionId is None else ())
        ourKexinit = (bytes([MSG_KEXINIT]) + os.urandom(16)
                      + sshString(','.join(kexList)) + sshString(','.join(HOST_KEY_ALGORITHMS))
                      + sshString(CIPHER) + sshString(CIPHER) + sshString(MAC) + sshString(MAC)
                      + sshString('none') + sshString('none') + sshString('') + sshString('')
                      + b'\x00' + u32(0))
        self.sendPacket(ourKexinit)
        if serverKexinit is None:
            serverKexinit = self.waitPacket()
            if serverKexinit[0] != MSG_KEXINIT:
                raise SshError('Expected KEXINIT, got ' + str(serverKexinit[0]))
        reader = Reader(serverKexinit, 17)
        serverKex = reader.nameList()
        serverHostKeys = reader.nameList()
        lists = [reader.nameList() for _ in range(6)]
        reader.nameList()
        reader.nameList()
        guessFollows = reader.boolean()
        kex = chooseAlgorithm(KEX_ALGORITHMS, serverKex, 'key exchange')
        hostKeyAlgorithm = chooseAlgorithm(HOST_KEY_ALGORITHMS, serverHostKeys, 'host key type')
        chooseAlgorithm((CIPHER,), lists[0], 'cipher')
        chooseAlgorithm((CIPHER,), lists[1], 'cipher')
        chooseAlgorithm((MAC,), lists[2], 'mac')
        chooseAlgorithm((MAC,), lists[3], 'mac')
        chooseAlgorithm(('none',), lists[4], 'compression')
        chooseAlgorithm(('none',), lists[5], 'compression')
        if self.sessionId is None and STRICT_KEX_SERVER in serverKex:
            self.strictKex = True
        if guessFollows and (serverKex[0] != kex or serverHostKeys[0] != hostKeyAlgorithm):
            self.waitPacket()                      # the server guessed wrong: drop its first kex packet

        secretKey = os.urandom(32)
        publicKey = x25519(secretKey, (9).to_bytes(32, 'little'))
        self.sendPacket(bytes([MSG_KEX_ECDH_INIT]) + sshString(publicKey))
        reply = self.waitPacket()
        if reply[0] != MSG_KEX_ECDH_REPLY:
            raise SshError('Expected KEX reply, got ' + str(reply[0]))
        reader = Reader(reply, 1)
        hostKey = reader.string()
        serverPublic = reader.string()
        signature = reader.string()
        if len(serverPublic) != 32:
            raise SshError('Bad server key')
        self.progress('Computing keys')
        shared = x25519(secretKey, serverPublic)
        if shared == bytes(32):
            raise SshError('Bad server key')
        k = mpint(int.from_bytes(shared, 'big'))
        exchangeHash = sha256(sshString(CLIENT_VERSION) + sshString(self.serverVersion)
                              + sshString(ourKexinit) + sshString(serverKexinit) + sshString(hostKey)
                              + sshString(publicKey) + sshString(serverPublic) + k)
        self.progress('Checking host key')
        if not verifyHostKey(hostKeyAlgorithm, hostKey, signature, exchangeHash):
            raise SshError('Host key signature is wrong')
        if self.sessionId is None:
            if not self.checkHostKey(hostKey):
                raise SshError('Host key not trusted')
            self.sessionId = exchangeHash
        elif hostKey != self.hostKey:
            raise SshError('Host key changed during rekey')
        self.hostKey = hostKey

        def derive(letter, size):
            return sha256(k + exchangeHash + letter + self.sessionId)[:size]

        self.sendPacket(bytes([MSG_NEWKEYS]))
        self.sendCipher = AesCtr(derive(b'C', 16), derive(b'A', 16))
        self.sendMac = HmacSha256(derive(b'E', 32))
        if self.strictKex:
            self.sendSequence = 0
        packet = self.waitPacket()
        if packet[0] != MSG_NEWKEYS:
            raise SshError('Expected NEWKEYS, got ' + str(packet[0]))
        self.receiveCipher = AesCtr(derive(b'D', 16), derive(b'B', 16))
        self.receiveMac = HmacSha256(derive(b'F', 32))
        if self.strictKex:
            self.receiveSequence = 0

    # ----- login -----
    def login(self, user, password):
        # True when logged in, False when the password is wrong (call again with another one)
        self.progress('Logging in as ' + user)
        if not self.serviceAccepted:
            self.sendPacket(bytes([MSG_SERVICE_REQUEST]) + sshString('ssh-userauth'))
            while True:
                packet = self.waitPacket()
                if packet[0] == MSG_SERVICE_ACCEPT:
                    break
                if packet[0] != MSG_EXT_INFO:
                    raise SshError('Login service refused')
            self.serviceAccepted = True
        start = bytes([MSG_USERAUTH_REQUEST]) + sshString(user) + sshString('ssh-connection')
        method = 'password'
        self.sendPacket(start + sshString('password') + b'\x00' + sshString(password))
        triedKeyboard = False
        answered = False
        while True:
            packet = self.waitPacket()
            kind = packet[0]
            if kind == MSG_USERAUTH_SUCCESS:
                return True
            if kind == MSG_USERAUTH_BANNER:
                self.banner += Reader(packet, 1).text()
            elif kind == MSG_USERAUTH_FAILURE:
                methods = Reader(packet, 1).nameList()
                if 'keyboard-interactive' in methods and not triedKeyboard:
                    method = 'keyboard-interactive'
                    triedKeyboard = True
                    answered = False
                    self.sendPacket(start + sshString('keyboard-interactive') + sshString('') + sshString(''))
                elif 'password' in methods or 'keyboard-interactive' in methods:
                    return False
                else:
                    raise SshError('Server does not take passwords, it wants: ' + ','.join(methods))
            elif kind == MSG_USERAUTH_INFO_REQUEST:
                if method == 'password':
                    raise SshError('The password has expired, change it on another computer')
                reader = Reader(packet, 1)
                reader.string()                    # name
                reader.string()                    # instruction
                reader.string()                    # language
                prompts = reader.u32()
                if prompts and answered:
                    raise SshError('Server asks for more than a password (2FA?)')
                if prompts:
                    answered = True
                response = bytes([MSG_USERAUTH_INFO_RESPONSE]) + u32(prompts)
                for _ in range(prompts):
                    response += sshString(password)
                self.sendPacket(response)

    # ----- shell -----
    def waitChannel(self, kinds):
        while True:
            packet = self.waitPacket()
            if packet[0] in kinds:
                return packet
            self.handle(packet, self.pending)
            if self.closed:
                raise SshError('Channel closed ' + self.closeReason)

    def openShell(self, term, columns, rows, widthPixels, heightPixels):
        self.progress('Opening shell')
        self.sendPacket(bytes([MSG_CHANNEL_OPEN]) + sshString('session') + u32(0) + u32(WINDOW_SIZE) + u32(MAX_PACKET))
        packet = self.waitChannel((MSG_CHANNEL_OPEN_CONFIRMATION, MSG_CHANNEL_OPEN_FAILURE))
        if packet[0] == MSG_CHANNEL_OPEN_FAILURE:
            raise SshError('Server refused the session')
        reader = Reader(packet, 1)
        reader.u32()
        self.remoteChannel = reader.u32()
        self.remoteWindow = reader.u32()
        self.remoteMaxPacket = max(64, reader.u32())
        self.channelOpen = True
        request = bytes([MSG_CHANNEL_REQUEST]) + u32(self.remoteChannel)
        self.sendPacket(request + sshString('pty-req') + b'\x01' + sshString(term) + u32(columns) + u32(rows)
                        + u32(widthPixels) + u32(heightPixels) + sshString(b'\x00'))
        if self.waitChannel((MSG_CHANNEL_SUCCESS, MSG_CHANNEL_FAILURE))[0] != MSG_CHANNEL_SUCCESS:
            raise SshError('Server refused the terminal (pty)')
        self.sendPacket(request + sshString('shell') + b'\x01')
        if self.waitChannel((MSG_CHANNEL_SUCCESS, MSG_CHANNEL_FAILURE))[0] != MSG_CHANNEL_SUCCESS:
            raise SshError('Server refused the shell')
        self.poller = select.poll()
        self.poller.register(self.sock, select.POLLIN)

    def handle(self, packet, output):
        # one packet while the shell is open; shell data goes to output (a list)
        kind = packet[0]
        reader = Reader(packet, 1)
        if kind == MSG_CHANNEL_DATA or kind == MSG_CHANNEL_EXTENDED_DATA:
            reader.u32()
            if kind == MSG_CHANNEL_EXTENDED_DATA:
                reader.u32()
            data = reader.string()
            output.append(data)
            self.received += len(data)
            if self.received >= WINDOW_SIZE // 2:
                self.sendPacket(bytes([MSG_CHANNEL_WINDOW_ADJUST]) + u32(self.remoteChannel) + u32(self.received))
                self.received = 0
        elif kind == MSG_CHANNEL_WINDOW_ADJUST:
            reader.u32()
            self.remoteWindow += reader.u32()
        elif kind == MSG_CHANNEL_CLOSE:
            if not self.closeSent:
                self.sendPacket(bytes([MSG_CHANNEL_CLOSE]) + u32(self.remoteChannel))
                self.closeSent = True
            self.channelOpen = False
            self.closed = True
            if self.exitStatus is not None:
                self.closeReason = '(exit ' + str(self.exitStatus) + ')'
        elif kind == MSG_CHANNEL_REQUEST:
            reader.u32()
            name = reader.string()
            wantReply = reader.boolean()
            if name == b'exit-status':
                self.exitStatus = reader.u32()
            if wantReply:
                self.sendPacket(bytes([MSG_CHANNEL_FAILURE]) + u32(self.remoteChannel))
        elif kind == MSG_GLOBAL_REQUEST:
            reader.string()
            if reader.boolean():
                self.sendPacket(bytes([MSG_REQUEST_FAILURE]))
        elif kind == MSG_KEXINIT:
            self.keyExchange(packet)               # the server wants new keys
        # anything else (EOF, SUCCESS...) needs nothing

    def poll(self, maxPackets=16):
        # shell data that arrived (b'' if none); does not wait
        output = self.pending
        self.pending = []
        if self.closed:
            return b''.join(output)
        try:
            while len(self.buffer) < 16384 and self.poller.poll(0):
                data = self.sock.recv(4096)
                if not data:
                    self.closed = True
                    self.closeReason = 'by server'
                    break
                self.buffer += data
            for _ in range(maxPackets):
                packet = self.readPacket()
                if packet is None:
                    break
                if packet[0] == MSG_DISCONNECT:
                    reader = Reader(packet, 1)
                    reader.u32()
                    self.closed = True
                    self.closeReason = reader.text()
                    break
                self.handle(packet, output)
        except OSError as e:
            self.closed = True
            self.closeReason = str(e)
        return b''.join(output)

    def hasMoreData(self):
        return len(self.buffer) >= 16

    def send(self, data):
        if self.closed or not self.channelOpen:
            return
        if isinstance(data, str):
            data = data.encode()
        size = min(self.remoteMaxPacket, 1024)
        try:
            while data:
                chunk = data[:size]
                data = data[size:]
                self.sendPacket(bytes([MSG_CHANNEL_DATA]) + u32(self.remoteChannel) + sshString(chunk))
                self.remoteWindow -= len(chunk)
        except OSError as e:
            self.closed = True
            self.closeReason = str(e)

    def close(self):
        if self.sock is None:
            return
        try:
            if self.sendCipher:
                if self.channelOpen and not self.closeSent:
                    self.sendPacket(bytes([MSG_CHANNEL_CLOSE]) + u32(self.remoteChannel))
                self.sendPacket(bytes([MSG_DISCONNECT]) + u32(11) + sshString('bye') + sshString(''))
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass
        self.sock = None
        self.closed = True
