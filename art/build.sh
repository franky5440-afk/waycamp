#!/bin/bash
# 重建 widget/claude-usage.widget/assets/：需要 Blender 與含 libwebp 的 ffmpeg。
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
BLENDER="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
FFMPEG="${FFMPEG:-/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg}"
OUT="widget/claude-usage.widget/assets"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
pids=()
for part in bg fire people town; do
  "$BLENDER" -b --factory-startup --python-exit-code 1 -P art/render_assets.py -- "$TMP" "$part" >"$TMP/$part.log" 2>&1 &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "$pid" || { grep -hB4 "Error:" "$TMP"/*.log >&2; exit 1; }; done
mkdir -p "$OUT"
FFMPEG="$FFMPEG" python3 -I art/pack_assets.py "$TMP" "$OUT"
