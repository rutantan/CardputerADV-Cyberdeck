# Offline encyclopedia search on the SD card (index made from Kiwix .zim files)
# The index is built on the PC by kiwix_index_builder/build_index.py and copied to
# KIWIX_FOLDER. The tokenizer below (stem, keepWord, tokenize, normTitle, bucket) MUST stay
# identical to kiwix_index_builder/textproc.py, or searches won't find the words.
#
#   import lib_Kiwix
#   kb = lib_Kiwix.KnowledgeBase()
#   for docId, score, title in kb.search('ohm law'): ...
#   text = kb.text(docId)          # 'Title\n§ Section\n\nbody...'
#   kb.nextSection(docId)          # next part of the same article, or None
#   kb.titlesStarting('fouri')     # autocomplete [(docId, title), ...]
#   kb.close()

import struct
import io
import gc

try:
    import deflate                      # MicroPython

    def inflate(data):
        return deflate.DeflateIO(io.BytesIO(data), deflate.ZLIB, ZLIB_WBITS).read()
except ImportError:                     # CPython, for testing on the PC
    import zlib

    def inflate(data):
        return zlib.decompress(data)

KIWIX_FOLDER = '/sd/cyberdeck/kiwix'
ZLIB_WBITS = 12             # 4 KB window, same as the builder: RAM used per text read
POSTINGS_PER_WORD = 400     # postings read per search word: less = less RAM, faster
EXACT_TITLE_BONUS = 10 ** 9


# ---------- tokenizer (identical to textproc.py) ----------
STOPWORDS = set((
    "a an and are as at be been but by can could did do does for from had has have he her "
    "his how i if in into is it its may me more most my no not of on or our she should so "
    "such than that the their them then there these they this those to was we were what "
    "when where which while who whom why will with would you your also about after all "
    "any because before between both each few other over same some through under until "
    "up very only own out off once here just"
).split())

MAX_TERM = 24
NBUCKETS = 4096


def stem(word):
    n = len(word)
    if n > 4 and word.endswith("ies") and not word.endswith("eies") and not word.endswith("aies"):
        return word[:-3] + "y"
    if n > 4 and (word.endswith("sses") or word.endswith("xes") or word.endswith("ches") or word.endswith("shes")):
        return word[:-2]
    if n > 3 and word.endswith("s") and not (word.endswith("ss") or word.endswith("us") or word.endswith("is")):
        return word[:-1]
    return word


def keepWord(word):
    n = len(word)
    if n < 2 or n > MAX_TERM or word in STOPWORDS:
        return False
    if n > 6 and word.isdigit():
        return False
    return True


def splitWords(text):
    # lowercase runs of a-z / 0-9
    words = []
    current = []
    for character in text.lower():
        if ("a" <= character <= "z") or ("0" <= character <= "9"):
            current.append(character)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def tokenize(text):
    return [stem(word) for word in splitWords(text) if keepWord(word)]


def normTitle(text):
    return " ".join(splitWords(text))


def bucket(term):
    # FNV-1a 32 bit
    h = 0x811C9DC5
    for b in term.encode():
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h & (NBUCKETS - 1)


def bucketPath(b):
    return "index/%x/%03x.bin" % (b >> 8, b)


# ---------- display ----------
# ASCII stand-ins, used by forFont() for characters the font file does not have
SYMBOLS = {
    'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta',
    'η': 'eta', 'θ': 'theta', 'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu', 'ν': 'nu',
    'ξ': 'xi', 'π': 'pi', 'ρ': 'rho', 'σ': 'sigma', 'ς': 'sigma', 'τ': 'tau', 'υ': 'upsilon',
    'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega', 'Γ': 'Gamma', 'Δ': 'Delta',
    'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi', 'Σ': 'Sigma', 'Φ': 'Phi', 'Ψ': 'Psi',
    'Ω': 'Omega', 'ħ': 'hbar', 'ℓ': 'l', 'µ': 'mu', 'Å': 'A',
    '•': '*', '·': '*', '×': 'x', '÷': '/', '±': '+/-', '∓': '-/+', '−': '-', '–': '-',
    '—': '-', '≤': '<=', '≥': '>=', '≠': '!=', '≈': '~', '≡': '==', '∞': 'inf', '∂': 'd',
    '∇': 'nabla', '∫': 'integral', '∮': 'integral', '√': 'sqrt', '→': '->', '←': '<-',
    '⇒': '=>', '⇔': '<=>', '∈': ' in ', '∉': ' not in ', '⊂': ' subset ', '⊆': ' subset ',
    '∪': 'U', '∩': '^', '∀': 'for all ', '∃': 'exists ', '∝': ' prop. to ', '°': 'deg',
    '⟨': '<', '⟩': '>', '‘': "'", '’': "'", '“': '"', '”': '"', '…': '...', '§': '#',
    '²': '^2', '³': '^3', '¹': '^1', '⁰': '^0', '⁻': '^-', '½': '1/2', '¼': '1/4',
    'á': 'a', 'à': 'a', 'â': 'a', 'ä': 'a', 'ã': 'a', 'å': 'a', 'é': 'e', 'è': 'e',
    'ê': 'e', 'ë': 'e', 'í': 'i', 'ì': 'i', 'î': 'i', 'ï': 'i', 'ó': 'o', 'ò': 'o',
    'ô': 'o', 'ö': 'o', 'õ': 'o', 'ø': 'o', 'ú': 'u', 'ù': 'u', 'û': 'u', 'ü': 'u',
    'ñ': 'n', 'ç': 'c', 'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'Ö': 'O',
    'Ü': 'U', 'Ñ': 'N', 'Ç': 'C', 'ß': 'ss', ' ': ' ',
}


READER_FONT = '/flash/res/font/DejaVuSansCd12.vlw'

# characters that are dropped (invisible) or replaced when the font can't draw them
INVISIBLE = (0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)
FONT_FALLBACK = {
    '‑': '-', '‐': '-', 'ℓ': 'l', '∮': '∫', '⁄': '/', '‖': '||', 'ƒ': 'f',
    'ˈ': "'", 'ˌ': ',', 'ː': ':', ' ': ' ', ' ': ' ', ' ': ' ', ' ': ' ',
}


def fontCharacters(vlwPath=READER_FONT):
    # sorted [(first, last), ...] of the code points a VLW font file can draw
    f = open(vlwPath, 'rb')
    try:
        count = struct.unpack('>i', f.read(24)[:4])[0]
        codes = []
        for _ in range(count):
            codes.append(struct.unpack('>i', f.read(28)[:4])[0])
    finally:
        f.close()
    codes.sort()
    ranges = []
    for code in codes:
        if ranges and code == ranges[-1][1] + 1:
            ranges[-1][1] = code
        else:
            ranges.append([code, code])
    return ranges


def inRanges(code, ranges):
    low, high = 0, len(ranges) - 1
    while low <= high:
        middle = (low + high) // 2
        first, last = ranges[middle]
        if code < first:
            high = middle - 1
        elif code > last:
            low = middle + 1
        else:
            return True
    return False


def forFont(text, ranges):
    # keep what the font draws, drop invisible marks, replace the rest
    # ranges comes from fontCharacters(); characters below 0x20 ('\n') are kept
    out = []
    for character in text:
        code = ord(character)
        if code < 0x7F or inRanges(code, ranges):
            out.append(character)
        elif code in INVISIBLE or 0x300 <= code <= 0x36F:     # combining accents too
            continue
        elif character in FONT_FALLBACK:
            out.append(FONT_FALLBACK[character])
        else:
            out.append(SYMBOLS.get(character, '?'))
    return ''.join(out)


# ---------- index ----------
class KnowledgeBase:
    def __init__(self, folder=KIWIX_FOLDER, postingsPerWord=POSTINGS_PER_WORD):
        # raises OSError when there is no index in folder
        self.folder = folder.rstrip('/')
        self.postingsPerWord = postingsPerWord
        self.docsFile = open(self.folder + '/docs.bin', 'rb')
        header = self.docsFile.read(8)
        if header[:4] != b'KXD1':
            self.docsFile.close()
            raise OSError('not a kiwix index: ' + self.folder)
        self.sectionCount = struct.unpack('<I', header[4:8])[0]
        self.shardNumber = -1
        self.shardFile = None

    def close(self):
        self.docsFile.close()
        if self.shardFile:
            self.shardFile.close()
            self.shardFile = None
            self.shardNumber = -1

    # ---------- sections ----------
    def record(self, docId):
        # (shard, length, offset, size, first section of the article)
        self.docsFile.seek(8 + 16 * docId)
        return struct.unpack('<HHIII', self.docsFile.read(16))

    def text(self, docId):
        shard, length, offset, size, articleStart = self.record(docId)
        if shard != self.shardNumber:
            if self.shardFile:
                self.shardFile.close()
            self.shardFile = open(self.folder + '/docs/s%03d.bin' % shard, 'rb')
            self.shardNumber = shard
        self.shardFile.seek(offset)
        return inflate(self.shardFile.read(size)).decode()

    def title(self, docId):
        text = self.text(docId)
        end = text.find('\n')
        return text if end < 0 else text[:end]

    def nextSection(self, docId):
        if docId + 1 >= self.sectionCount:
            return None
        return docId + 1 if self.record(docId + 1)[4] == self.record(docId)[4] else None

    def previousSection(self, docId):
        if docId <= 0:
            return None
        return docId - 1 if self.record(docId - 1)[4] == self.record(docId)[4] else None

    def articleStart(self, docId):
        return self.record(docId)[4]

    # ---------- search ----------
    def lookupWord(self, term):
        # (idf*1000, postings count, postings offset, bucket path) or None
        path = self.folder + '/' + bucketPath(bucket(term))
        try:
            f = open(path, 'rb')
        except OSError:
            return None
        try:
            count, tableBytes = struct.unpack('<II', f.read(12)[4:12])
            table = f.read(tableBytes)
        finally:
            f.close()
        wanted = term.encode()
        i = 0
        for _ in range(count):
            n = table[i]
            if table[i + 1:i + 1 + n] == wanted:
                j = i + 1 + n
                df, idf, postings, offset = struct.unpack('<IHII', table[j:j + 14])
                return idf, postings, offset, path
            i += 1 + n + 14
        return None

    def search(self, query, results=5):
        # [(docId, score, title)], best first
        terms = []
        for term in tokenize(query):
            if term not in terms:
                terms.append(term)
        scores = {}
        hits = {}
        for term in terms:
            found = self.lookupWord(term)
            if not found:
                continue
            idf, postings, offset, path = found
            gc.collect()
            f = open(path, 'rb')
            f.seek(offset)
            data = f.read(min(postings, self.postingsPerWord) * 5)
            f.close()
            for p in range(0, len(data), 5):
                d = data[p] | (data[p + 1] << 8) | (data[p + 2] << 16) | (data[p + 3] << 24)
                scores[d] = scores.get(d, 0) + idf * data[p + 4]
                hits[d] = hits.get(d, 0) + 1
            data = None
        exact = self.findTitle(query)
        if exact is not None:
            d = exact[0]
            scores[d] = scores.get(d, 0) + EXACT_TITLE_BONUS
            hits[d] = len(terms) + 1
        # sections with more of the words first, then by score
        ranked = sorted(scores, key=lambda d: (hits[d], scores[d]), reverse=True)
        # keep only the best section of each article
        best = []
        articles = []
        for d in ranked:
            start = self.record(d)[4]
            if start in articles:
                continue
            articles.append(start)
            best.append((d, scores[d]))
            if len(best) >= results:
                break
        ranked = scores = hits = None
        gc.collect()
        return [(d, score, self.title(d)) for d, score in best]

    # ---------- titles ----------
    def firstLineAtOrAfter(self, f, key):
        # byte offset of the first titles.txt line whose key >= key (binary search)
        f.seek(0, 2)
        low, high = 0, f.tell()
        while low < high:
            middle = (low + high) // 2
            f.seek(middle)
            if middle:
                f.readline()
            line = f.readline()
            if not line or line.split(b'\t', 1)[0] >= key:
                high = middle
            else:
                low = middle + 1
        f.seek(low)
        if low:
            f.readline()
        return f.tell()

    def findTitle(self, text):
        # exact article title or redirect -> (docId, title) or None
        key = normTitle(text).encode()
        if not key:
            return None
        f = open(self.folder + '/titles.txt', 'rb')
        try:
            f.seek(self.firstLineAtOrAfter(f, key))
            parts = f.readline().rstrip(b'\n').split(b'\t')
        finally:
            f.close()
        if len(parts) == 3 and parts[0] == key:
            return int(parts[1]), parts[2].decode()
        return None

    def titlesStarting(self, prefix, count=10):
        key = normTitle(prefix).encode()
        out = []
        f = open(self.folder + '/titles.txt', 'rb')
        try:
            f.seek(self.firstLineAtOrAfter(f, key))
            while len(out) < count:
                line = f.readline()
                if not line or not line.startswith(key):
                    break
                parts = line.rstrip(b'\n').split(b'\t')
                out.append((int(parts[1]), parts[2].decode()))
        finally:
            f.close()
        return out
