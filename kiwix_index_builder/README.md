# Kiwix index builder (for the Cyberdeck Encyclopedia app)

Turns Kiwix `.zim` files (offline Wikipedia, MedlinePlus...) into a search index that the
Cardputer reads from its SD card using only a few KB of RAM. You build the index on the PC and copy it to
`/sd/cyberdeck/kiwix/`. The **Encyclopedia** app on the Cardputer then searches and reads it.

## Files
| File | What it is |
|---|---|
| `build_from_folder.sh` | Builds one index from every `.zim` in a folder. Start here. The top of the script explains the whole process. |
| `build_index.py` | The builder (PC only). The script calls it, or you can call it with a list of `.zim` files. |
| `textproc.py` | Word splitting, stemming and hashing. **It must stay identical to the tokenizer in `../freeze/lib_Kiwix.py`**, or searches on the device will not find the words. |
| `search.py` | Searches an index on the PC, to test it before copying it to the SD card. |
| `requirements.txt` | Python packages needed: `libzim`, `lxml`. |

## 1. Install once
```bash
cd kiwix_index_builder
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```
If this folder is synced, put the venv somewhere else and pass it with `VENV=`:
```bash
VENV=/path/to/venv ./build_from_folder.sh ~/Downloads/AI
```

## 2. Get .zim files
Download them from the Kiwix library: <https://library.kiwix.org>. The **maxi** or **nopic** versions both
work, because images are skipped anyway. Examples: `wikipedia_en_physics`, `wikipedia_en_chemistry`,
`wikipedia_en_mathematics`, `medlineplus.gov_en_all`. Put them all in one folder. Symlinks to the files
are fine.

## 3. Build
```bash
./build_from_folder.sh FOLDER_WITH_ZIM_FILES [OUTPUT_FOLDER]

./build_from_folder.sh ~/Downloads/AI                 # -> ./AI_index
./build_from_folder.sh ~/Downloads/science sci        # -> ./sci
LIMIT=3000 ./build_from_folder.sh ~/Downloads/science test   # quick test: 3000 entries per file
JOBS=2 ./build_from_folder.sh ~/Downloads/science            # use 2 CPU cores (default: all)
```
- The output folder goes in the current folder, so run the script from a disk with free space.
  Expect about 20% of the total `.zim` size. Physics, chemistry and mathematics (2.2 GB of `.zim`)
  gave 263 MB.
- When an article is in more than one `.zim`, the first file in alphabetical order wins.
- The script will only overwrite a folder that holds a previous index.

## 4. Test on the PC
```bash
./venv/bin/python search.py AI_index "ohm law resistance"
./venv/bin/python search.py AI_index "ohm law" --show 1     # print the best section
./venv/bin/python search.py AI_index --title "photoel"      # titles starting with...
```

## 5. Copy to the SD card
Copy the **contents** of the output folder, so that `/sd/cyberdeck/kiwix/docs.bin` exists:
```bash
rsync -a --delete AI_index/ /media/$USER/SDCARD/cyberdeck/kiwix/
```
```
/sd/cyberdeck/kiwix/
├── meta.json        counts, sources, build date
├── docs.bin         16 bytes per section: where its text is
├── docs/s000.bin    section texts, each one zlib-compressed (64 MB files)
├── titles.txt       sorted article titles (with redirects)
└── index/0/000.bin  4096 small word-list files
    ...
```
A FAT32 card is fine: no file gets near the 4 GB limit. There is one index on the card at a time. To
combine encyclopedias, put all their `.zim` files in one folder and build them together.

## How it works
1. **Reading:** every HTML article is read with libzim. Tables, images, references and navigation
   boxes are removed, and formulas become text (V=IR, σ, ρ). Articles are split into sections of at
   most about 1800 characters, cut at headings and paragraphs. "References", "See also" and
   "External links" are left out.
2. **Index:** words are lowercased, accents removed (é → e), stop words dropped (the, of, and...) and
   plurals cut (laws → law). Words in the title and the section heading count extra. For each word,
   the best 3000 sections are stored with a BM25 score (the usual search engine ranking), best first.
   A hash of the word picks which of the 4096 `index/` files it goes in.
3. **On the Cardputer** (`../freeze/lib_Kiwix.py`): a search splits the query the same way, reads one
   small index file per word, adds up the scores and lists the best articles. Opening one
   decompresses only that section, with a 4 KB window (`ZLIB_WBITS = 12` in both builder and
   device). So RAM use stays at a few KB, whatever the size of the encyclopedia.

If you change `textproc.py`, make the same change in `../freeze/lib_Kiwix.py`, rebuild the index, and
rebuild the firmware.

## Index format (little endian)
- `docs.bin`: `KXD1`, u32 count, then 16 bytes per section: u16 shard, u16 length, u32 offset,
  u32 size, u32 first section of the article.
- `docs/sNNN.bin`: zlib-compressed section texts `Title\n§ Heading\n\nbody`.
- `titles.txt`: sorted `key<TAB>docid<TAB>Title`, read with a binary search on byte offsets.
- `index/X/XXX.bin`: `KXB1`, u32 nterms, u32 table_bytes, then the term table (u8 len, term, u32 df,
  u16 idf×1000, u32 npost, u32 offset). Postings are 5 bytes each (u32 docid, u8 BM25 impact), best
  first, at most 3000 per term.
