#!/bin/sh
# Build the anonymous and named submission PDFs from paper/ with the pinned engine (tectonic 0.17.0).
# Each variant is compiled in a scratch copy of paper/ with its own switches.tex; paper/ itself is not changed.
set -e
PIN=0.17.0
EPOCH=1798000000
HERE=$(cd "$(dirname "$0")" && pwd)
PAPER="$HERE/../paper"
TECTONIC=${TECTONIC:-tectonic}
command -v "$TECTONIC" >/dev/null 2>&1 || { echo "submission: tectonic $PIN not found" >&2; exit 1; }
VER=$("$TECTONIC" --version | awk '{print $2}')
[ "$VER" = "$PIN" ] || { echo "submission: found tectonic $VER, need $PIN" >&2; exit 1; }

build() {
  tag=$1; anon=$2
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/s03sub.XXXXXX")
  cp -R "$PAPER"/. "$tmp"/
  rm -f "$tmp"/*.pdf "$tmp"/*.sha256
  printf '\\submissiontrue\n' > "$tmp/switches.tex"
  if [ "$anon" = 1 ]; then printf '\\anonymoustrue\n' >> "$tmp/switches.tex"; fi
  (cd "$tmp" && SOURCE_DATE_EPOCH=$EPOCH "$TECTONIC" paper.tex >/dev/null && SOURCE_DATE_EPOCH=$EPOCH "$TECTONIC" supplement.tex >/dev/null)
  cp "$tmp/paper.pdf" "$HERE/manuscript_$tag.pdf"
  cp "$tmp/supplement.pdf" "$HERE/supplement_$tag.pdf"
  rm -rf "$tmp"
}

build anonymous 1
build named 0
(cd "$HERE" && SOURCE_DATE_EPOCH=$EPOCH "$TECTONIC" cover_letter.tex >/dev/null)
(cd "$HERE" && shasum -a 256 manuscript_anonymous.pdf manuscript_named.pdf supplement_anonymous.pdf \
  supplement_named.pdf cover_letter.pdf > SHA256SUMS && cat SHA256SUMS)
