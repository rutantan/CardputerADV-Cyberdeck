# Search engine for the index made by build_index.py.
# Runs unchanged on CPython (testing) and MicroPython (Cardputer).
#
# PC:      ./venv/bin/python search.py out "ohm law resistance"
#          ./venv/bin/python search.py out "ohm law" --show 1
#          ./venv/bin/python search.py out --title "photoel"
# Device:  import search; kb = search.KB("/sd/kiwix")
#          for docid, score, title in kb.search("ohm law"): ...
#          print(kb.text(docid))

import struct

try:
    import zlib

    def _inflate(b):
        return zlib.decompress(b)
except ImportError:  # MicroPython >= 1.21
    import deflate
    import io

    def _inflate(b):
        return deflate.DeflateIO(io.BytesIO(b), deflate.ZLIB).read()

from textproc import tokenize, norm_title, bucket, bucket_path


class KB:
    def __init__(self, root, per_term=400):
        self.root = root.rstrip("/")
        self.per_term = per_term        # postings read per query term (RAM/speed knob)
        self._docs = open(self.root + "/docs.bin", "rb")
        hdr = self._docs.read(8)
        if hdr[:4] != b"KXD1":
            raise ValueError("not a kiwix index")
        self.ndocs = struct.unpack("<I", hdr[4:8])[0]
        self._shard_no = -1
        self._shard = None

    # ---------------------------------------------------------- low level
    def _lookup(self, term):
        """-> (idf_q, npost, post_off, path) or None"""
        path = self.root + "/" + bucket_path(bucket(term))
        try:
            f = open(path, "rb")
        except OSError:
            return None
        try:
            hdr = f.read(12)
            n, tbytes = struct.unpack("<II", hdr[4:12])
            table = f.read(tbytes)
        finally:
            f.close()
        want = term.encode()
        i = 0
        for _ in range(n):
            ln = table[i]
            if table[i + 1:i + 1 + ln] == want:
                j = i + 1 + ln
                df, iq, np_, off = struct.unpack("<IHII", table[j:j + 14])
                return iq, np_, off, path
            i += 1 + ln + 14
        return None

    def record(self, docid):
        """-> (shard, dl, off, clen, article_start)"""
        self._docs.seek(8 + 16 * docid)
        return struct.unpack("<HHIII", self._docs.read(16))

    def text(self, docid):
        s, dl, off, clen, st = self.record(docid)
        if s != self._shard_no:
            if self._shard:
                self._shard.close()
            self._shard = open(self.root + "/docs/s%03d.bin" % s, "rb")
            self._shard_no = s
        self._shard.seek(off)
        return _inflate(self._shard.read(clen)).decode()

    def title(self, docid):
        t = self.text(docid)
        k = t.find("\n")
        return t if k < 0 else t[:k]

    def next_section(self, docid):
        """docid of the next section of the same article, or None."""
        if docid + 1 >= self.ndocs:
            return None
        st = self.record(docid)[4]
        return docid + 1 if self.record(docid + 1)[4] == st else None

    # ---------------------------------------------------------- search
    def search(self, query, k=5):
        terms = []
        for t in tokenize(query):
            if t not in terms:
                terms.append(t)
        score = {}
        hits = {}
        for t in terms:
            r = self._lookup(t)
            if not r:
                continue
            iq, np_, off, path = r
            take = min(np_, self.per_term)
            f = open(path, "rb")
            f.seek(off)
            buf = f.read(take * 5)
            f.close()
            for p in range(0, len(buf), 5):
                d = buf[p] | (buf[p + 1] << 8) | (buf[p + 2] << 16) | (buf[p + 3] << 24)
                score[d] = score.get(d, 0) + iq * buf[p + 4]
                hits[d] = hits.get(d, 0) + 1
        # exact title match gets the lead section on top
        tt = self.find_title(query)
        if tt is not None:
            d = tt[0]
            score[d] = score.get(d, 0) + 10 ** 9
            hits[d] = len(terms)
        # docs matching more query terms first, then BM25 score
        best = sorted(score, key=lambda d: (hits[d], score[d]), reverse=True)[:k]
        return [(d, score[d], self.title(d)) for d in best]

    # ---------------------------------------------------------- titles
    def _titles(self):
        return open(self.root + "/titles.txt", "rb")

    @staticmethod
    def _line_at(f, pos):
        f.seek(pos)
        if pos:
            f.readline()
        return f.tell(), f.readline()

    def _first_ge(self, f, key):
        """byte offset of the first line whose key >= key"""
        f.seek(0, 2)
        lo, hi = 0, f.tell()
        while lo < hi:
            mid = (lo + hi) // 2
            start, line = self._line_at(f, mid)
            if not line or line.split(b"\t", 1)[0] >= key:
                hi = mid
            else:
                lo = mid + 1
        start, line = self._line_at(f, lo)
        return start if lo else 0

    def find_title(self, text):
        """Exact (normalized) title or redirect -> (docid, title) or None"""
        key = norm_title(text).encode()
        if not key:
            return None
        f = self._titles()
        try:
            f.seek(self._first_ge(f, key))
            line = f.readline()
        finally:
            f.close()
        parts = line.rstrip(b"\n").split(b"\t")
        if len(parts) == 3 and parts[0] == key:
            return int(parts[1]), parts[2].decode()
        return None

    def titles_starting(self, prefix, n=10):
        """Autocomplete: up to n (docid, title) whose key starts with prefix"""
        key = norm_title(prefix).encode()
        out = []
        f = self._titles()
        try:
            f.seek(self._first_ge(f, key))
            while len(out) < n:
                line = f.readline()
                if not line or not line.startswith(key):
                    break
                parts = line.rstrip(b"\n").split(b"\t")
                out.append((int(parts[1]), parts[2].decode()))
        finally:
            f.close()
        return out


if __name__ == "__main__":
    import sys
    import time
    if len(sys.argv) < 3:
        print(__doc__ or "usage: search.py INDEX_DIR QUERY [--show N] | --title PREFIX")
        sys.exit(1)
    kb = KB(sys.argv[1])
    if sys.argv[2] == "--title":
        for d, t in kb.titles_starting(" ".join(sys.argv[3:])):
            print(d, t)
        sys.exit(0)
    q = sys.argv[2]
    t0 = time.time()
    res = kb.search(q)
    print("%d results in %.0f ms" % (len(res), (time.time() - t0) * 1000))
    for i, (d, s, t) in enumerate(res, 1):
        head = kb.text(d).split("\n")
        sec = head[1] if len(head) > 1 and head[1].startswith("§") else ""
        print("%d. [%d] %s %s" % (i, d, t, sec))
    if "--show" in sys.argv:
        n = int(sys.argv[sys.argv.index("--show") + 1])
        print("\n" + kb.text(res[n - 1][0]))
