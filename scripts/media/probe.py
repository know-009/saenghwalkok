#!/usr/bin/env python3
"""사진 후보 검색·미리보기(큐레이션 보조).

검색 결과를 번호가 붙은 연락용 시트(contact sheet)로 저장해 눈으로 고를 수 있게 한다.
    python3 scripts/media/probe.py "tax receipts desk" --name receipts
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from PIL import Image, ImageDraw, ImageOps  # noqa: E402

from media import sources, thumbs  # noqa: E402


def make_sheet(cands: list[dict], out: Path, cols: int = 4, tile_w: int = 320, tile_h: int = 210) -> Path:
    rows = max(1, (len(cands) + cols - 1) // cols)
    pad = 10
    label_h = 34
    W = cols * (tile_w + pad) + pad
    H = rows * (tile_h + label_h + pad) + pad
    sheet = Image.new("RGB", (W, H), "#e5e7eb")
    d = ImageDraw.Draw(sheet)
    font = thumbs._font(20)
    for i, c in enumerate(cands):
        r, col = divmod(i, cols)
        x = pad + col * (tile_w + pad)
        y = pad + r * (tile_h + label_h + pad)
        try:
            raw = sources.download_bytes(c["thumb_url"], timeout=30)
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im = ImageOps.fit(im, (tile_w, tile_h), method=Image.LANCZOS)
            sheet.paste(im, (x, y))
        except Exception as e:  # noqa: BLE001
            d.rectangle([x, y, x + tile_w, y + tile_h], fill="#9ca3af")
            d.text((x + 8, y + 8), f"err {e}"[:40], font=font, fill="#111827")
        d.rectangle([x, y + tile_h, x + tile_w, y + tile_h + label_h], fill="#111827")
        text = f"#{i + 1} {c['width']}x{c['height']} {c['license_short']}"
        d.text((x + 6, y + tile_h + 5), text[:34], font=font, fill="#ffffff")
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="JPEG", quality=80)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Wikimedia Commons CC0/PD 사진 후보 검색")
    ap.add_argument("query")
    ap.add_argument("--name", default=None, help="출력 폴더 이름")
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--out", default="/workspace/scratch/blog_media_probe")
    ap.add_argument("--openverse", action="store_true")
    args = ap.parse_args(argv)

    cands = sources.search_commons(args.query, limit=args.limit)
    if args.openverse:
        cands += sources.search_openverse(args.query, limit=6)
    name = args.name or "".join(ch if ch.isalnum() else "_" for ch in args.query)[:40]
    outdir = Path(args.out) / name
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "candidates.json").write_text(json.dumps(cands, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[probe] query={args.query!r} 후보 {len(cands)}개 → {outdir}")
    for i, c in enumerate(cands, 1):
        print(f"  #{i} {c['title'][:60]} | {c['width']}x{c['height']} | {c['license_short']} | {c['artist'][:30]}")
    if cands:
        sheet = make_sheet(cands, outdir / "contact.jpg")
        print(f"[probe] sheet: {sheet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
