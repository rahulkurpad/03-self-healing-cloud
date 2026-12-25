#!/bin/sh
# Build paper/paper.pdf with the pinned engine (tectonic 0.17.0) and a fixed SOURCE_DATE_EPOCH, then record its hash.
# Without the pinned engine the step is skipped with a notice (exit 0); REQUIRE_PDF=1 turns that into an error.
set -e
PIN=0.17.0
EPOCH=1798000000
cd "$(dirname "$0")/../paper"
TECTONIC=${TECTONIC:-tectonic}

skip() {
  echo "paper: $1; paper/paper.pdf was not rebuilt." >&2
  if [ -n "$REQUIRE_PDF" ]; then exit 1; fi
  exit 0
}

command -v "$TECTONIC" >/dev/null 2>&1 || skip "tectonic $PIN not found"
VER=$("$TECTONIC" --version | awk '{print $2}')
[ "$VER" = "$PIN" ] || skip "found tectonic $VER, need $PIN"

SOURCE_DATE_EPOCH=$EPOCH "$TECTONIC" paper.tex
SOURCE_DATE_EPOCH=$EPOCH "$TECTONIC" supplement.tex
shasum -a 256 paper.pdf supplement.pdf > paper.pdf.sha256
cat paper.pdf.sha256
