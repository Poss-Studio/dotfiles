#!/usr/bin/dash
NOW=$(date +"%Y-%m-%d-%H%M%S")
OUT="$HOME/Pictures/grim-$NOW.png"
mkdir -p "$HOME/Pictures"
REGION=$(slurp) || exit 0
[ -n "$REGION" ] || exit 0
grim -g "$REGION" -t png "$OUT" &&
    ksnip "$OUT"
