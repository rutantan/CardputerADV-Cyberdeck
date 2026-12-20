# Shared text processing: MUST give identical results on PC (builder) and
# the Cardputer (copy in ../freeze/lib_Kiwix.py). Keep it plain Python: no re,
# no unicodedata here.

STOPWORDS = set((
    "a an and are as at be been but by can could did do does for from had has have he her "
    "his how i if in into is it its may me more most my no not of on or our she should so "
    "such than that the their them then there these they this those to was we were what "
    "when where which while who whom why will with would you your also about after all "
    "any because before between both each few other over same some through under until "
    "up very only own out off once here just"
).split())

MAX_TERM = 24


def stem(w):
    # Conservative plural stripper (S-stemmer). Same rules on both sides.
    n = len(w)
    if n > 4 and w.endswith("ies") and not w.endswith("eies") and not w.endswith("aies"):
        return w[:-3] + "y"
    if n > 4 and (w.endswith("sses") or w.endswith("xes") or w.endswith("ches") or w.endswith("shes")):
        return w[:-2]
    if n > 3 and w.endswith("s") and not (w.endswith("ss") or w.endswith("us") or w.endswith("is")):
        return w[:-1]
    return w


def keep(w):
    n = len(w)
    if n < 2 or n > MAX_TERM or w in STOPWORDS:
        return False
    if n > 6 and w.isdigit():
        return False
    return True


def tokenize(text):
    """Lowercase ASCII tokenizer: runs of [a-z0-9]. Non-ASCII chars split tokens.
    The PC builder ASCII-folds accents first (e.g. 'é' -> 'e') before calling the
    fast equivalent in build_index.py."""
    out = []
    cur = []
    for ch in text.lower():
        if ("a" <= ch <= "z") or ("0" <= ch <= "9"):
            cur.append(ch)
        elif cur:
            w = "".join(cur)
            cur = []
            if keep(w):
                out.append(stem(w))
    if cur:
        w = "".join(cur)
        if keep(w):
            out.append(stem(w))
    return out


def norm_title(text):
    """Key used in titles.txt: lowercase ASCII words joined by one space, no stemming."""
    out = []
    cur = []
    for ch in text.lower():
        if ("a" <= ch <= "z") or ("0" <= ch <= "9"):
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return " ".join(out)


NBUCKETS = 4096


def bucket(term):
    # FNV-1a 32-bit, masked to NBUCKETS.
    h = 0x811C9DC5
    for b in term.encode():
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h & (NBUCKETS - 1)


def bucket_path(b):
    # 16 folders x 256 files keeps FAT32 directories small.
    return "index/%x/%03x.bin" % (b >> 8, b)
