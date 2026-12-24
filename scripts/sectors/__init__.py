#!/usr/bin/env python3
"""생활콕 일일 자동 발행 섹터 모듈.

수집 결과(data/collected/YYYY-MM-DD.json)를 받아 글 생성기(scripts/writers/generate.py)가
바로 쓸 수 있는 plan 후보를 만든다. 섹터마다 수집 데이터의 모양이 달라 각각 모듈로 나눈다.

- subsidy  : data.go.kr 보조금24 공공서비스 → 지원금·정책 글
- schedule : 금감원 금융상품한눈에 예·적금 금리, 38커뮤니케이션 공모주 일정 → 금융·일정 글
- trend    : korea.kr 정책뉴스·보도자료, 보건복지부 RSS, OpenDART 공시 → 트렌드 글
- fortune  : lunar-python 일진·띠별 관계 계산 → 운세 글 (수집 데이터 없이 계산)
"""
from __future__ import annotations

from . import fortune, schedule, subsidy, trend

# 하루 2~3편을 고를 때 섹터를 고르게 돌리기 위한 버킷 순서
BUCKET_ORDER = ("subsidy", "schedule", "trend", "fortune")
MODULES = (subsidy, schedule, trend, fortune)


def build_candidates(collected: dict | None, today: str, state: dict | None = None,
                     errors: list | None = None) -> list[dict]:
    """모든 섹터에서 plan 후보를 모은다. 섹터 하나가 예외로 죽어도 나머지는 계속 만든다."""
    out: list[dict] = []
    for mod in MODULES:
        try:
            out.extend(mod.build_candidates(collected or {}, today, state))
        except Exception as e:  # noqa: BLE001
            if errors is not None:
                errors.append({"module": getattr(mod, "__name__", str(mod)),
                               "error": f"{type(e).__name__}: {e}"})
            continue
    out.sort(key=lambda c: (-float(c.get("priority", 0)), c.get("plan", {}).get("slug", "")))
    return out
