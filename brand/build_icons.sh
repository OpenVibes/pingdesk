#!/usr/bin/env bash
# Render Pingdesk icons in every size the landing page and web app need from brand/icon.svg.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/brand/icon.svg"
APP="$ROOT/pingdesk/web/app"
LANDING="$ROOT/pingdesk/web/landing"

mkdir -p "$APP" "$LANDING"

render() {
  local size="$1"
  local out="$2"
  if command -v inkscape >/dev/null 2>&1; then
    inkscape "$SRC" --export-type=png --export-filename="$out" -w "$size" -h "$size" >/dev/null 2>&1
  elif command -v magick >/dev/null 2>&1; then
    magick -background none -density 384 "$SRC" -resize "${size}x${size}" "$out"
  else
    echo "Need inkscape or magick to render PNG icons." >&2
    exit 1
  fi
}

cp "$SRC" "$APP/icon.svg"
cp "$SRC" "$LANDING/icon.svg"

render 32  "$APP/favicon.png"
render 180 "$APP/apple-touch-icon.png"
render 192 "$APP/icon-192.png"
render 256 "$APP/icon-256.png"
render 512 "$APP/icon-512.png"

cp "$APP/favicon.png" "$LANDING/favicon.png"
cp "$APP/apple-touch-icon.png" "$LANDING/apple-touch-icon.png"
cp "$APP/icon-256.png" "$LANDING/icon-256.png"

echo "Rendered Pingdesk icons into $APP and $LANDING"
