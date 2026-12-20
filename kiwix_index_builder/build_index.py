#!/usr/bin/env python3
"""Build a Cardputer-friendly offline search index from Kiwix .zim files.

Usage:
  ./venv/bin/python build_index.py -o out  file1.zim file2.zim ...

Output (copy the whole folder to the SD card):
  meta.json            counts and BM25 parameters
  docs.bin             16-byte record per section: shard, length, offset, size, article start
  docs/sNNN.bin        zlib-compressed section texts
  titles.txt           sorted "key<TAB>docid<TAB>Title" lines for title lookup
  index/X/XXX.bin      4096 inverted-index buckets (impact-ordered postings)
"""
import argparse
import json
import math
import os
import re
import shutil
import struct
import sys
import time
import unicodedata
import zlib
from multiprocessing import Pool
from urllib.parse import unquote

import lxml.html
from libzim.reader import Archive

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from textproc import (MAX_TERM, NBUCKETS, STOPWORDS, bucket, bucket_path,  # noqa: E402
                      norm_title, stem)

CHUNK_MAX = 1800          # chars of body per section chunk
SHARD_MAX = 64 << 20      # bytes per docs/sNNN.bin
POSTINGS_CAP = 3000       # postings kept per term (best impact first)
K1, B = 1.2, 0.75
TITLE_BOOST, HEAD_BOOST = 4, 2
ZLIB_WBITS = 12           # must stay <= the wbits ../freeze/lib_Kiwix.py passes to DeflateIO

SKIP_SECTIONS = {
    "references", "see also", "external links", "further reading", "notes", "bibliography",
    "sources", "citations", "footnotes", "notes and references", "gallery", "works cited",
    "references and notes", "explanatory notes", "general references", "primary sources",
}
DROP_XPATH = (
    "//table|//figure|//style|//script|//sup[contains(@class,'reference')]"
    "|//div[contains(@class,'navbox')]|//div[contains(@class,'reflist')]"
    "|//div[contains(@class,'hatnote')]|//div[contains(@class,'thumb')]"
    "|//*[contains(@class,'mw-references-wrap')]|//ol[contains(@class,'references')]"
    "|//*[contains(@class,'noprint')]|//*[contains(@class,'metadata')]"
    "|//*[contains(@class,'gallery')]|//*[contains(@class,'mw-editsection')]"
    "|//div[@id='mw-navigation']|//footer|//nav|//header"
)
BLOCKS = {"p", "li", "dd", "dt", "pre", "blockquote"}
HEADS = {"h2", "h3", "h4"}

# ---------------------------------------------------------------- text helpers

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ",
    "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤",
    "ge": "≥", "geq": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "sim": "~",
    "infty": "∞", "partial": "∂", "nabla": "∇", "sum": "Σ", "prod": "Π", "int": "∫",
    "oint": "∮", "sqrt": "√", "to": "→", "rightarrow": "→", "leftarrow": "←",
    "Rightarrow": "⇒", "Leftrightarrow": "⇔", "in": "∈", "notin": "∉", "subset": "⊂",
    "subseteq": "⊆", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃", "hbar": "ħ",
    "ell": "ℓ", "propto": "∝", "circ": "°", "degree": "°", "langle": "⟨", "rangle": "⟩",
    "ldots": "...", "cdots": "...", "dots": "...", "quad": " ", "qquad": " ", ",": " ",
    ";": " ", "!": "", " ": " ", "left": "", "right": "", "big": "", "Big": "",
    "bigl": "", "bigr": "", "Bigl": "", "Bigr": "", "displaystyle": "", "textstyle": "",
}
_frac = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_wrap = re.compile(r"\\(?:mathbf|mathrm|mathit|mathcal|mathbb|boldsymbol|text|textrm|textbf|operatorname|vec|hat|bar|overline|mathsf)\s*\{([^{}]*)\}")
_sqrt = re.compile(r"\\sqrt\s*\{([^{}]*)\}")
_cmd = re.compile(r"\\([A-Za-z]+|[,;! ])")


def latex_to_text(s):
    s = s.strip()
    for _ in range(4):
        s2 = _frac.sub(r"(\1)/(\2)", s)
        s2 = _wrap.sub(r"\1", s2)
        s2 = _sqrt.sub(r"√(\1)", s2)
        if s2 == s:
            break
        s = s2
    s = _cmd.sub(lambda m: GREEK.get(m.group(1), m.group(1)), s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


_ws = re.compile(r"\s+")
_tok = re.compile(r"[a-z0-9]+")


def fold(s):
    # 'é' -> 'e'; other non-ASCII stays (it just splits tokens).
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode() if not s.isascii() else s


def tokens(text):
    # Fast equivalent of textproc.tokenize() for already-folded text.
    out = []
    for w in _tok.findall(fold(text).lower()):
        n = len(w)
        if n < 2 or n > MAX_TERM or w in STOPWORDS or (n > 6 and w.isdigit()):
            continue
        out.append(stem(w))
    return out


def counts(text):
    acc = {}
    for t in tokens(text):
        acc[t] = acc.get(t, 0) + 1
    return acc


# ---------------------------------------------------------------- HTML -> sections

def block_text(el):
    # Replace math images by their LaTeX alt text before reading text.
    for m in el.iter("img"):
        alt = m.get("alt") or ""
        if alt.startswith("{\\displaystyle") or "\\" in alt:
            m.tail = latex_to_text(alt[14:-1] if alt.startswith("{\\displaystyle") else alt) + (m.tail or "")
    return _ws.sub(" ", el.text_content()).strip()


def article_sections(html):
    """Yield (heading, body) for one article."""
    doc = lxml.html.fromstring(html)
    for bad in doc.xpath(DROP_XPATH):
        bad.drop_tree()
    for m in doc.xpath("//span[contains(@class,'mwe-math-element')]"):
        imgs = m.xpath(".//img[@alt]")
        alt = imgs[0].get("alt") if imgs else ""
        if alt.startswith("{\\displaystyle"):
            alt = alt[14:-1]
        tail = m.tail
        m.clear()
        m.text = " " + latex_to_text(alt) + " "
        m.tail = tail
    body = doc.find("body")
    if body is None:
        return
    h2 = h3 = ""
    heading, parts, skipping = "", [], False

    def flush():
        text = "\n".join(parts).strip()
        parts.clear()
        if not text:
            return []
        # split long sections at paragraph boundaries
        out, cur = [], ""
        for para in text.split("\n"):
            if cur and len(cur) + len(para) > CHUNK_MAX:
                out.append(cur)
                cur = ""
            cur = (cur + "\n" + para) if cur else para
        if cur:
            out.append(cur)
        return out

    for el in body.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag in HEADS:
            for c in flush():
                if not skipping:
                    yield heading, c
            title = _ws.sub(" ", el.text_content()).strip()
            if tag == "h2":
                h2, h3 = title, ""
                heading = h2
            elif tag == "h3":
                h3 = title
                heading = h2 + " / " + h3 if h2 else h3
            else:
                heading = (h3 or h2) + " / " + title if (h3 or h2) else title
            skipping = title.lower() in SKIP_SECTIONS or (tag != "h2" and h2.lower() in SKIP_SECTIONS)
            continue
        if tag in BLOCKS:
            # skip nested blocks (e.g. <p> inside <li>): the outer one already has the text
            par = el.getparent()
            nested = False
            while par is not None:
                if par.tag in BLOCKS:
                    nested = True
                    break
                par = par.getparent()
            if nested:
                continue
            t = block_text(el)
            if t:
                parts.append(("• " + t) if tag == "li" else t)
    for c in flush():
        if not skipping:
            yield heading, c


# ---------------------------------------------------------------- workers

_zim = {}


def _archive(path):
    if path not in _zim:
        _zim[path] = Archive(path)
    return _zim[path]


_refresh = re.compile(rb"http-equiv=\"refresh\"[^>]*URL='([^'#]*)")


def work(job):
    """Process a range of entries. Returns (articles, redirects)."""
    path, start, end = job
    z = _archive(path)
    arts, redirs = [], []
    main = z.main_entry.get_item().path if z.has_main_entry else None
    for i in range(start, end):
        try:
            e = z.get_entry_by_id(i)
            if e.is_redirect:
                redirs.append((e.title, e.get_redirect_entry().path))
                continue
            it = e.get_item()
            if not it.mimetype.startswith("text/html") or it.path == main:
                continue
            raw = bytes(it.content)
            if len(raw) < 2000 and b"http-equiv=\"refresh\"" in raw:
                m = _refresh.search(raw)
                if m:
                    tgt = unquote(m.group(1).decode("utf8", "replace"))
                    if tgt.startswith("./"):
                        tgt = tgt[2:]
                    redirs.append((e.title, tgt))
                continue
            title = e.title
            secs = []
            for heading, body in article_sections(raw):
                c = counts(body)
                dl = sum(c.values())
                for t in tokens(title):
                    c[t] = c.get(t, 0) + TITLE_BOOST
                for t in tokens(heading):
                    c[t] = c.get(t, 0) + HEAD_BOOST
                secs.append((heading, body, dl, c))
            if secs:
                arts.append((it.path, title, secs))
        except Exception as ex:  # one broken page must not kill the build
            print("  skip entry %d: %s" % (i, ex), file=sys.stderr)
    return arts, redirs


# ---------------------------------------------------------------- build

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zims", nargs="+")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--limit", type=int, default=0, help="max entries per zim (testing)")
    args = ap.parse_args()

    out = args.out
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out + "/docs")
    tmp = out + ".tmp"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)

    docrecs = []          # (shard, dl, off, clen, art_start)
    titles = {}           # norm key -> (docid, display title)
    path2doc = {}         # (zim, path) -> docid
    all_redirs = []
    seen_titles = set()
    shard, shard_f, shard_size = 0, open(out + "/docs/s000.bin", "wb"), 0
    tbuf = [[] for _ in range(256)]
    tbuf_n = 0
    total_dl = 0
    t0 = time.time()

    def flush_tmp():
        nonlocal tbuf_n
        for k in range(256):
            if tbuf[k]:
                with open("%s/p%02x.tsv" % (tmp, k), "a") as f:
                    f.write("".join(tbuf[k]))
                tbuf[k] = []
        tbuf_n = 0

    with Pool(args.jobs) as pool:
        for zi, zpath in enumerate(args.zims):
            z = Archive(zpath)
            n = z.all_entry_count if not args.limit else min(args.limit, z.all_entry_count)
            step = 200
            jobs = [(zpath, s, min(s + step, n)) for s in range(0, n, step)]
            print("%s: %d entries" % (os.path.basename(zpath), n), flush=True)
            done = 0
            for arts, redirs in pool.imap(work, jobs, chunksize=1):
                done += 1
                all_redirs.extend((zi, t, p) for t, p in redirs)
                for apath, title, secs in arts:
                    if title in seen_titles:      # same article in another zim
                        continue
                    seen_titles.add(title)
                    start = len(docrecs)
                    path2doc[(zi, apath)] = start
                    key = norm_title(fold(title))
                    if key and key not in titles:
                        titles[key] = (start, title)
                    for heading, body, dl, c in secs:
                        docid = len(docrecs)
                        text = title + ("\n§ " + heading if heading else "") + "\n\n" + body
                        # 4 KB window: the device's deflate allocates 2**wbits bytes per read
                        co = zlib.compressobj(9, zlib.DEFLATED, ZLIB_WBITS)
                        blob = co.compress(text.encode("utf8")) + co.flush()
                        if shard_size + len(blob) > SHARD_MAX:
                            shard_f.close()
                            shard += 1
                            shard_f = open(out + "/docs/s%03d.bin" % shard, "wb")
                            shard_size = 0
                        docrecs.append((shard, min(dl, 65535), shard_size, len(blob), start))
                        shard_f.write(blob)
                        shard_size += len(blob)
                        total_dl += dl
                        for t, tf in c.items():
                            b = bucket(t)
                            tbuf[b >> 4].append("%s\t%d\t%d\n" % (t, docid, tf))
                            tbuf_n += 1
                    if tbuf_n > 5_000_000:
                        flush_tmp()
                if done % 50 == 0 or done == len(jobs):
                    el = time.time() - t0
                    print("  %d/%d batches, %d sections, %.0fs" % (done, len(jobs), len(docrecs), el), flush=True)
    shard_f.close()
    flush_tmp()

    # redirects -> extra title keys
    for zi, t, p in all_redirs:
        key = norm_title(fold(t))
        d = path2doc.get((zi, p))
        if key and d is not None and key not in titles:
            titles[key] = (d, t)

    ndocs = len(docrecs)
    avgdl = total_dl / max(1, ndocs)
    print("sections: %d, avg length %.1f tokens, titles %d" % (ndocs, avgdl, len(titles)), flush=True)

    with open(out + "/docs.bin", "wb") as f:
        f.write(b"KXD1" + struct.pack("<I", ndocs))
        for s, dl, off, clen, st in docrecs:
            f.write(struct.pack("<HHIII", s, dl, off, clen, st))

    with open(out + "/titles.txt", "w", encoding="utf8") as f:
        for key in sorted(titles):
            d, t = titles[key]
            f.write("%s\t%d\t%s\n" % (key, d, t.replace("\t", " ").replace("\n", " ")))

    # ---- inverted index buckets
    dls = [r[1] for r in docrecs]
    nterms_total = 0
    for k in range(256):
        p = "%s/p%02x.tsv" % (tmp, k)
        per_bucket = {}
        if os.path.exists(p):
            with open(p) as f:
                for line in f:
                    t, d, tf = line.rstrip("\n").split("\t")
                    per_bucket.setdefault(bucket(t), {}).setdefault(t, []).append((int(d), int(tf)))
            os.remove(p)
        for b in range(k << 4, (k + 1) << 4):
            terms = per_bucket.get(b, {})
            write_bucket(out + "/" + bucket_path(b), terms, dls, ndocs, avgdl)
            nterms_total += len(terms)
        if k % 32 == 31:
            print("  index %d/256" % (k + 1), flush=True)
    shutil.rmtree(tmp)

    meta = {
        "format": 1, "ndocs": ndocs, "avgdl": round(avgdl, 2), "nbuckets": NBUCKETS,
        "k1": K1, "b": B, "postings_cap": POSTINGS_CAP, "nterms": nterms_total,
        "nshards": shard + 1, "ntitles": len(titles),
        "sources": [os.path.basename(z) for z in args.zims],
        "built": time.strftime("%Y-%m-%d %H:%M"),
    }
    with open(out + "/meta.json", "w") as f:
        json.dump(meta, f, indent=1)
    print("done in %.0fs: %s" % (time.time() - t0, json.dumps(meta)))


def write_bucket(path, terms, dls, ndocs, avgdl):
    """Bucket layout (little endian):
       'KXB1' u32 nterms u32 table_bytes
       table: per term (sorted): u8 len, term, u32 df, u16 idf*1000, u32 npost, u32 post_off
       postings: npost x (u32 docid, u8 impact), best impact first
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    table, posts = [], []
    off = 0
    entries = []
    for t in sorted(terms):
        plist = terms[t]
        df = len(plist)
        idf = math.log(1 + (ndocs - df + 0.5) / (df + 0.5))
        scored = []
        for d, tf in plist:
            norm = K1 * (1 - B + B * dls[d] / avgdl)
            imp = tf * (K1 + 1) / (tf + norm) / (K1 + 1)
            scored.append((max(1, min(255, round(imp * 255))), d))
        scored.sort(key=lambda x: (-x[0], x[1]))
        scored = scored[:POSTINGS_CAP]
        blob = b"".join(struct.pack("<IB", d, i) for i, d in scored)
        entries.append((t.encode(), df, min(65535, round(idf * 1000)), len(scored), blob))
    table_bytes = sum(1 + len(tb) + 14 for tb, *_ in entries)
    base = 12 + table_bytes
    for tb, df, iq, np_, blob in entries:
        table.append(struct.pack("<B", len(tb)) + tb + struct.pack("<IHII", df, iq, np_, base + off))
        posts.append(blob)
        off += len(blob)
    with open(path, "wb") as f:
        f.write(b"KXB1" + struct.pack("<II", len(entries), table_bytes))
        f.write(b"".join(table))
        f.write(b"".join(posts))


if __name__ == "__main__":
    main()
