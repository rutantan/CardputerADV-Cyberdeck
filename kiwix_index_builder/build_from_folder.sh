#!/usr/bin/env bash
# =============================================================================
#  Build the Cardputer offline encyclopedia index from every .zim file in a folder
#
#  Usage:
#    ./build_from_folder.sh FOLDER_WITH_ZIM_FILES [OUTPUT_FOLDER]
#
#  Examples:
#    ./build_from_folder.sh ~/Downloads/science            -> index in ./science_index
#    ./build_from_folder.sh ~/Downloads/science sci        -> index in ./sci
#    LIMIT=3000 ./build_from_folder.sh ~/Downloads/science test   (quick test, 3000 entries per file)
#    JOBS=2 ./build_from_folder.sh ~/Downloads/science            (use 2 CPU cores, default: all)
#
#  Then copy the CONTENTS of the output folder to the SD card, so that
#  /sd/cyberdeck/kiwix/docs.bin exists, e.g.:
#    rsync -a --delete sci/ /media/$USER/SDCARD/cyberdeck/kiwix/
#
# -----------------------------------------------------------------------------
#  How it works
#
#  1. Reading (build_index.py, on the PC)
#     Each .zim file (Kiwix: Wikipedia, MedlinePlus...) holds web pages. Every HTML
#     article is read with libzim, its tables, images, references and navigation boxes
#     are removed, and formulas become text (V=IR, σ, ρ). The article is split into
#     sections of at most ~1800 characters, cut at its headings and paragraphs; the
#     sections "References", "See also", "External links"... are left out.
#     Redirects (other names of an article) are kept as extra titles.
#     An article that is in more than one .zim file is kept once: from the first file
#     in alphabetical order.
#
#  2. Search index (also build_index.py)
#     The words of every section are lowercased, accents removed (é -> e), stop words
#     (the, of, and...) dropped and plurals cut (laws -> law). Words in the article
#     title and section heading count extra. For every word the best 3000 sections
#     are stored with a BM25 score (the usual search engine ranking), best first.
#
#  3. Output folder (copy it to the SD card)
#       meta.json        counts, sources, build date
#       docs.bin         16 bytes per section: where its text is
#       docs/sNNN.bin    the section texts, each one zlib-compressed (64 MB files)
#       titles.txt       sorted article titles, for "go to title" and autocomplete
#       index/X/XXX.bin  4096 small files with the word lists (a word is always in the
#                        same file, chosen by a hash of the word)
#     About 20% of the .zim size: physics + chemistry + mathematics (2.2 GB of .zim)
#     gave 263 MB.
#
#  4. On the Cardputer (../freeze/lib_Kiwix.py and the Encyclopedia app
#     ../freeze/appsKiwix.py, frozen in the Cyberdeck firmware)
#     A search splits the query into words the same way, reads the one small index
#     file of each word (a few KB), adds up the scores of the sections and shows the
#     best 5 (one per article). Opening a result reads and decompresses only that
#     section (4 KB of RAM). So the device needs only a few KB of RAM, whatever the
#     size of the encyclopedia.
#     Type searches in plain letters: "schrodinger" finds "Schrödinger".
#
#  Needs: a Python venv with libzim and lxml, by default ./venv next to this script:
#    python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
#  or one somewhere else (e.g. on a disk that is not synced):
#    VENV=/path/to/venv ./build_from_folder.sh FOLDER
#  Keep textproc.py and the tokenizer in lib_Kiwix.py identical (see README.md).
#  FAT32 SD cards are fine: no file gets near the 4 GB limit.
# =============================================================================
set -euo pipefail

SCRIPT_FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${VENV:-$SCRIPT_FOLDER/venv}"
PYTHON="$VENV/bin/python"

fail() { echo "ERROR: $*" >&2; exit 1; }

[[ $# -ge 1 ]] || { sed -n '3,12p' "$0"; exit 1; }
ZIM_FOLDER="${1%/}"
OUTPUT_FOLDER="${2:-$(basename "$ZIM_FOLDER")_index}"
JOBS="${JOBS:-$(nproc)}"
LIMIT="${LIMIT:-0}"

[[ -d "$ZIM_FOLDER" ]] || fail "folder not found: $ZIM_FOLDER"
[[ -x "$PYTHON" ]] || fail "no venv in $VENV (see 'Needs' at the top of this script)"
"$PYTHON" -c "import libzim, lxml" 2>/dev/null || fail "libzim or lxml missing in the venv: $VENV/bin/pip install libzim lxml"

# every .zim in the folder (not in subfolders; links to .zim files too), alphabetical order
ZIM_FILES=()
while IFS= read -r -d '' ZIM_FILE; do
  ZIM_FILES+=("$ZIM_FILE")
done < <(find "$ZIM_FOLDER" -maxdepth 1 -xtype f -iname '*.zim' -print0 | sort -z)
[[ ${#ZIM_FILES[@]} -gt 0 ]] || fail "no .zim files in $ZIM_FOLDER"

# the builder deletes the output folder first: only allow that for an earlier index
# (an interrupted build leaves only some of these: meta.json docs.bin docs titles.txt index)
if [[ -e "$OUTPUT_FOLDER" ]]; then
  [[ -d "$OUTPUT_FOLDER" ]] || fail "$OUTPUT_FOLDER is a file; choose another output folder"
  OTHER_FILES="$(ls -A "$OUTPUT_FOLDER" | grep -vxE 'meta\.json|docs\.bin|docs|titles\.txt|index' || true)"
  [[ -z "$OTHER_FILES" ]] || \
    fail "$OUTPUT_FOLDER has files that are not from this script ($(echo $OTHER_FILES | cut -c1-60)); choose another output folder"
  [[ -z "$(ls -A "$OUTPUT_FOLDER")" ]] || echo "Replacing the index in $OUTPUT_FOLDER"
fi

LIMIT_TEXT=""
[[ "$LIMIT" != 0 ]] && LIMIT_TEXT=", first $LIMIT entries of each"
echo "Building $OUTPUT_FOLDER from ${#ZIM_FILES[@]} .zim file(s) ($JOBS jobs$LIMIT_TEXT):"
TOTAL_ZIM_BYTES=0
for ZIM_FILE in "${ZIM_FILES[@]}"; do
  SIZE=$(stat -L -c %s "$ZIM_FILE")          # -L: size of the file a link points to
  TOTAL_ZIM_BYTES=$(( TOTAL_ZIM_BYTES + SIZE ))
  printf "  %8d MB  %s\n" $(( SIZE / 1048576 )) "$(basename "$ZIM_FILE")"
done

# room for the index (~20% of the .zim files) plus the temporary word lists (~same again)
OUTPUT_PARENT="$(dirname "$(realpath -m "$OUTPUT_FOLDER")")"
mkdir -p "$OUTPUT_PARENT"
FREE_BYTES=$(( $(df -Pk "$OUTPUT_PARENT" | awk 'NR==2 {print $4}') * 1024 ))
NEEDED_BYTES=$(( TOTAL_ZIM_BYTES * 2 / 5 ))
(( FREE_BYTES > NEEDED_BYTES )) || \
  fail "about $(( NEEDED_BYTES / 1048576 )) MB needed in $OUTPUT_PARENT, only $(( FREE_BYTES / 1048576 )) MB free"

ARGUMENTS=(-o "$OUTPUT_FOLDER" -j "$JOBS")
[[ "$LIMIT" != 0 ]] && ARGUMENTS+=(--limit "$LIMIT")
START_SECONDS=$SECONDS
"$PYTHON" "$SCRIPT_FOLDER/build_index.py" "${ARGUMENTS[@]}" "${ZIM_FILES[@]}"

echo
echo "Index ready in $OUTPUT_FOLDER ($(du -sh "$OUTPUT_FOLDER" | cut -f1), $(( (SECONDS - START_SECONDS) / 60 )) min)"
echo "Test it on the PC:"
echo "  $PYTHON $SCRIPT_FOLDER/search.py $OUTPUT_FOLDER \"ohm law\""
echo "Copy its contents to the SD card as /sd/cyberdeck/kiwix/, e.g.:"
echo "  rsync -a --delete $OUTPUT_FOLDER/ /media/\$USER/SDCARD/cyberdeck/kiwix/"
