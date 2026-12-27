#!/usr/bin/env bash
# 생콕 쇼츠 렌더용 한글 폰트(Noto Sans CJK KR — OFL) 설치 스크립트.
# 사용: bash scripts/shorts/install_fonts.sh [설치폴더]
#   기본 설치폴더: $SHORTS_FONT_DIR 또는 ~/.cache/koktip-shorts-fonts
# GitHub Actions 에서는 actions/cache 로 이 폴더를 캐시한다.
set -euo pipefail

DEST="${1:-${SHORTS_FONT_DIR:-$HOME/.cache/koktip-shorts-fonts}}"
BASE_URL="https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/OTF/Korean"
FILES=(
  "NotoSansCJKkr-Black.otf"
  "NotoSansCJKkr-Bold.otf"
  "NotoSansCJKkr-Regular.otf"
)

mkdir -p "$DEST"
for f in "${FILES[@]}"; do
  if [ -s "$DEST/$f" ]; then
    echo "[fonts] cached: $DEST/$f"
    continue
  fi
  echo "[fonts] download: $f"
  curl -fsSL --retry 3 --retry-delay 2 -o "$DEST/$f.part" "$BASE_URL/$f"
  mv "$DEST/$f.part" "$DEST/$f"
done
ls -la "$DEST"
