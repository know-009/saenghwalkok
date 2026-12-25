#!/usr/bin/env python3
"""사주·만세력·일진 클라이언트 데이터 생성기 (한국 표준시 KST 기준).

- 범위: 양력 1900-01-01 ~ 2050-12-31 (지원 범위 밖은 브라우저에서 거부)
- 날짜별로 4바이트를 저장한다(일수만큼 이어 붙여 base64로 인코딩):
    1) 음력 월(1~12) | 윤달이면 0x80
    2) 음력 일(1~30)
    3) 연주(60갑자 인덱스, 절기 기준 — 00:00 KST 기준값)
    4) 월주(60갑자 인덱스, 절기 기준 — 00:00 KST 기준값)
  일주(60갑자)는 율리우스일 공식 (JDN + 49) % 60 로 계산하므로 따로 저장하지 않는다.
- 음력 월·일과 절기 시각은 `kst_lunar`(KST 보정)를 쓴다. lunar-python 의 천문 함수는
  베이징 시간(UTC+8) 기준이라 시각을 KST(+1시간)로 옮겨 날짜를 정한다.
  (예: 2027-02-07 이 음력 2027-01-01, 2027-02-06 은 음력 2026-12-30)
- 절기(입춘 등)로 연주·월주가 바뀌는 날은 transitions에 전환 시각(분)과 전환 후 값을 기록한다.
- 결과: data/saju_table.json (커밋 대상, 빌드는 이 파일을 검증 후 public/data/로 복사)

사용법: python3 scripts/gen_fortune_data.py
"""
from __future__ import annotations

import base64
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "saju_table.json"
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import kst_lunar  # noqa: E402

STEMS = kst_lunar.STEMS
BRANCHES = kst_lunar.BRANCHES
GANZHI = kst_lunar.GANZHI
START = date(1900, 1, 1)
END = date(2050, 12, 31)
JDN_OFFSET = kst_lunar.JDN_OFFSET
SOURCE = "lunar-python==1.5.0+KST(UTC+9)"


def generate() -> dict:
    buf = bytearray()
    transitions: list[dict] = []
    d = START
    idx = 0
    while d <= END:
        lunar_year, raw_month, lunar_day = kst_lunar.solar_to_lunar(d.year, d.month, d.day)
        del lunar_year
        leap = raw_month < 0
        lm = abs(raw_month)
        year_idx, month_idx = kst_lunar.pillar_indexes(datetime(d.year, d.month, d.day, 0, 0))
        buf.append(lm | (0x80 if leap else 0))
        buf.append(lunar_day)
        buf.append(year_idx)
        buf.append(month_idx)
        tr = kst_lunar.pillar_transition_on(d)
        if tr:
            minute, yp, mp = tr
            transitions.append({"i": idx, "minute": minute, "year": yp, "month": mp})
        d += timedelta(days=1)
        idx += 1
    days = idx
    return {
        "version": 2,
        "source": SOURCE,
        "tz": "Asia/Seoul",
        "utc_offset_hours": kst_lunar.UTC_OFFSET_HOURS,
        "start": START.isoformat(),
        "end": END.isoformat(),
        "days": days,
        "jdn_offset": JDN_OFFSET,
        "ganzhi": GANZHI,
        "data": base64.b64encode(bytes(buf)).decode("ascii"),
        "transitions": transitions,
    }


def main() -> int:
    table = generate()
    OUT.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(
        f"[fortune-data] wrote {OUT.relative_to(ROOT)} days={table['days']} "
        f"bytes={OUT.stat().st_size} transitions={len(table['transitions'])} tz={table['tz']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
