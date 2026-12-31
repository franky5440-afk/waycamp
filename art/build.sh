#!/bin/bash
# 重建 widget/claude-usage.widget/assets/：需要 Blender 與含 libwebp 的 ffmpeg。
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export BLENDER="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
FFMPEG="${FFMPEG:-/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg}"
OUT="widget/claude-usage.widget/assets"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export TMP
render() {
  mkdir -p "$TMP/$2"
  "$BLENDER" -b --factory-startup --python-exit-code 1 -P art/render_assets.py -- "$TMP/$2" "$1" "$2" >"$TMP/$1-$2.log" 2>&1 \
    || { grep -hB4 "Error:" "$TMP/$1-$2.log" >&2; return 1; }
}
export -f render
# 一次四個：每個 Blender 都會吃滿 GPU，再多也不會快
{ for part in bg people; do for tone in day dusk night midnight; do echo "$part $tone"; done; done; echo "fire dusk"; echo "town dusk"; } \
  | xargs -P 4 -L 1 bash -c 'render "$0" "$1"'
mkdir -p "$OUT"
FFMPEG="$FFMPEG" python3 -I art/pack_assets.py "$TMP" "$OUT"
