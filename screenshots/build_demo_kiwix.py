#!/usr/bin/env python3
# build_demo_kiwix.py - writes a tiny Encyclopedia index (demo_sd/cyberdeck/kiwix) for the
# screenshots, from the short articles below instead of a .zim file. It uses the same functions
# as kiwix_index_builder/build_index.py, so the files have the device's format.

import json
import os
import shutil
import struct
import sys
import types
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'kiwix_index_builder'))
# build_index imports these at the top; they are only needed to read .zim files
for name in ('lxml', 'lxml.html', 'libzim', 'libzim.reader'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules['libzim.reader'].Archive = None
import build_index as bi                                       # noqa: E402

OUT = os.path.join(HERE, 'demo_sd', 'cyberdeck', 'kiwix')

# (title, [(section heading, text), ...]) - written for the screenshots
ARTICLES = [
    ("Ohm's law", [
        ("", "Ohm's law states that the current through a conductor between two points is "
             "directly proportional to the voltage across the two points. With the resistance R "
             "as the constant of proportionality it is written V = I × R, where V is the voltage "
             "in volts, I the current in amperes and R the resistance in ohms."),
        ("History", "The law is named after the German physicist Georg Ohm, who in 1827 "
                    "described measurements of applied voltage and current through simple "
                    "electrical circuits made of wires of different lengths."),
        ("Power", "The power turned into heat in a resistor is P = V × I = I² × R. A 100 Ω "
                  "resistor with 5 V across it carries 50 mA and dissipates 0.25 W."),
    ]),
    ("Resistor", [
        ("", "A resistor is a passive two-terminal electrical component that implements "
             "electrical resistance as a circuit element. Resistors reduce current flow, adjust "
             "signal levels, divide voltages and bias active elements."),
        ("Colour code", "Through-hole resistors are marked with coloured bands: black 0, brown 1, "
                        "red 2, orange 3, yellow 4, green 5, blue 6, violet 7, grey 8, white 9."),
    ]),
    ("Voltage divider", [
        ("", "A voltage divider is a passive linear circuit that produces an output voltage "
             "that is a fraction of its input voltage. Two resistors in series give "
             "Vout = Vin × R2 / (R1 + R2)."),
    ]),
    ("Morse code", [
        ("", "Morse code is a method of encoding text characters as sequences of two signal "
             "durations, called dots and dashes. It is named after Samuel Morse, one of the "
             "inventors of the telegraph."),
        ("Distress signal", "SOS, three dots, three dashes and three dots, is the international "
                            "distress signal. It is sent as one continuous sequence."),
    ]),
    ("Water purification", [
        ("", "Water purification is the process of removing undesirable chemicals, biological "
             "contaminants, suspended solids and gases from water. Boiling water for one minute "
             "kills most pathogens; at altitudes above 2000 m boil it for three minutes."),
    ]),
]


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT + '/docs')
    docrecs, titles, postings, total_dl = [], {}, {}, 0
    with open(OUT + '/docs/s000.bin', 'wb') as shard:
        offset = 0
        for title, sections in ARTICLES:
            start = len(docrecs)
            titles[bi.norm_title(bi.fold(title))] = (start, title)
            for heading, body in sections:
                docid = len(docrecs)
                c = bi.counts(body)
                dl = sum(c.values())
                for t in bi.tokens(title):
                    c[t] = c.get(t, 0) + bi.TITLE_BOOST
                for t in bi.tokens(heading):
                    c[t] = c.get(t, 0) + bi.HEAD_BOOST
                text = title + ('\n§ ' + heading if heading else '') + '\n\n' + body
                co = zlib.compressobj(9, zlib.DEFLATED, bi.ZLIB_WBITS)
                blob = co.compress(text.encode('utf8')) + co.flush()
                docrecs.append((0, dl, offset, len(blob), start))
                shard.write(blob)
                offset += len(blob)
                total_dl += dl
                for t, tf in c.items():
                    postings.setdefault(bi.bucket(t), {}).setdefault(t, []).append((docid, tf))
    ndocs = len(docrecs)
    avgdl = total_dl / ndocs
    with open(OUT + '/docs.bin', 'wb') as f:
        f.write(b'KXD1' + struct.pack('<I', ndocs))
        for s, dl, off, clen, st in docrecs:
            f.write(struct.pack('<HHIII', s, dl, off, clen, st))
    with open(OUT + '/titles.txt', 'w', encoding='utf8') as f:
        for key in sorted(titles):
            f.write('%s\t%d\t%s\n' % (key, titles[key][0], titles[key][1]))
    dls = [r[1] for r in docrecs]
    for b in range(bi.NBUCKETS):          # the device opens a bucket for every search word
        if b in postings:
            bi.write_bucket(OUT + '/' + bi.bucket_path(b), postings[b], dls, ndocs, avgdl)
    with open(OUT + '/meta.json', 'w') as f:
        json.dump({'format': 1, 'ndocs': ndocs, 'avgdl': round(avgdl, 2), 'nbuckets': bi.NBUCKETS,
                   'k1': bi.K1, 'b': bi.B, 'postings_cap': bi.POSTINGS_CAP, 'nshards': 1,
                   'ntitles': len(titles), 'sources': ['demo'], 'built': 'demo'}, f, indent=1)
    print('demo index:', ndocs, 'sections in', OUT)


if __name__ == '__main__':
    main()
