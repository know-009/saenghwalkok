#!/usr/bin/env python3
"""사주·만세력·일진 클라이언트 데이터 생성기 (lunar-python 1.5.0 기준).

- 범위: 양력 1900-01-01 ~ 2050-12-31 (지원 범위 밖은 브라우저에서 거부)
- 날짜별로 4바이트를 저장한다(일수만큼 이어 붙여 base64로 인코딩):
    1) 음력 월(1~12) | 윤달이면 0x80
    2) 음력 일(1~30)
    3) 연주(60갑자 인덱스, 절기 기준 — 00:00 기준값)
    4) 월주(60갑자 인덱스, 절기 기준 — 00:00 기준값)
  일주(60갑자)는 율리우스일 공식 (JDN + 49) % 60 로 계산하므로 따로 저장하지 않는다.
- 절기(입춘 등)로 연주·월주가 바뀌는 날은 transitions에 전환 시각(분)과 전환 후 값을 기록한다.
- 결과: data/saju_table.json (커밋 대상, 빌드는 이 파일을 검증 후 public/data/로 복사)

사용법: python3 scripts/gen_fortune_data.py
"""
from __future__ import annotations

import base64
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from lunar_python import Solar

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "saju_table.json"
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import saju  # noqa: E402

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
GANZHI = [STEMS[i % 10] + BRANCHES[i % 12] for i in range(60)]
GANZHI_IDX = {g: i for i, g in enumerate(GANZHI)}
START = date(1900, 1, 1)
END = date(2050, 12, 31)
JDN_OFFSET = 49


def _pillars_at(y: int, m: int, d: int, hh: int, mm: int) -> tuple[int, int]:
    l = Solar.fromYmdHms(y, m, d, hh, mm, 0).getLunar()
    ec = l.getEightChar()
    return GANZHI_IDX[ec.getYear()], GANZHI_IDX[ec.getMonth()]


def _find_transition(y: int, m: int, d: int, base: tuple[int, int], late: tuple[int, int]) -> dict | None:
    """00:00~23:59 사이에 연주/월주가 바뀌면 그 시각(분)을 이진 탐색으로 찾는다."""
    lo, hi = 0, 1439
    while lo < hi:
        mid = (lo + hi) // 2
        cur = _pillars_at(y, m, d, mid // 60, mid % 60)
        if cur == base:
            lo = mid + 1
        else:
            hi = mid
    cur = _pillars_at(y, m, d, lo // 60, lo % 60)
    if cur == base:
        return None
    return {"minute": lo, "year": cur[0], "month": cur[1]}


def generate() -> dict:
    buf = bytearray()
    transitions: list[dict] = []
    d = START
    idx = 0
    while d <= END:
        l = Solar.fromYmd(d.year, d.month, d.day).getLunar()
        raw_month = l.getMonth()
        leap = raw_month < 0
        lm = abs(raw_month)
        ld = l.getDay()
        base = _pillars_at(d.year, d.month, d.day, 0, 0)
        late = _pillars_at(d.year, d.month, d.day, 23, 59)
        buf.append(lm | (0x80 if leap else 0))
        buf.append(ld)
        buf.append(base[0])
        buf.append(base[1])
        if late != base:
            tr = _find_transition(d.year, d.month, d.day, base, late)
            if tr:
                transitions.append({"i": idx, **tr})
        d += timedelta(days=1)
        idx += 1
    days = idx
    return {
        "version": 1,
        "source": "lunar-python==1.5.0",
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
        f"bytes={OUT.stat().st_size} transitions={len(table['transitions'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
