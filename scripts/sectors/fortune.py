#!/usr/bin/env python3
"""운세 섹터 — KST 기준 일진·띠별 관계 계산으로 오늘의 운세 plan 생성(수집 데이터 불필요).

일진(60갑자)은 날짜만의 함수라 시간대와 무관하지만, 날짜·음력·띠·절기는 반드시
`saju`(scripts/kst_lunar.py KST 보정)를 거친다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .common import DEFAULT_CONSTRAINTS, clean, clip_mid, make_plan, parse_day, weekday_ko

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

ZODIAC_ORDER = ["쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지"]
BRANCH_HANJA = ["子", "丑", "寅", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥"]
SAMHAP = [[8, 0, 4], [5, 9, 1], [2, 6, 10], [11, 3, 7]]
YUKHAP = [[0, 1], [2, 11], [3, 10], [4, 9], [5, 8], [6, 7]]
HYEONG = [[2, 5], [5, 8], [8, 2], [1, 10], [10, 7], [7, 1], [0, 3], [3, 0], [4, 4], [6, 6], [9, 9], [11, 11]]
PA = [[0, 9], [9, 0], [3, 6], [6, 3], [4, 1], [1, 4], [7, 10], [10, 7], [2, 11], [11, 2], [5, 8], [8, 5]]
HAE = [[0, 7], [7, 0], [1, 6], [6, 1], [2, 5], [5, 2], [3, 4], [4, 3], [8, 11], [11, 8], [9, 10], [10, 9]]


def _has_pair(lst, a, b):
    return any((x == a and y == b) or (x == b and y == a) for x, y in lst)


def relation_of(z: int, dbr: int) -> tuple[str, int]:
    if z == dbr:
        return "같은 띠", 1
    if (z + 6) % 12 == dbr:
        return "충", -2
    for group in SAMHAP:
        if z in group and dbr in group:
            return "삼합", 2
    if _has_pair(YUKHAP, z, dbr):
        return "육합", 2
    if _has_pair(HYEONG, z, dbr):
        return "형", -1
    if _has_pair(PA, z, dbr):
        return "파", -1
    if _has_pair(HAE, z, dbr):
        return "해", -1
    return "무난", 0


def _ganji_relation_key(se: str, be: str, interp: dict) -> str:
    if se == be:
        return "결집"
    if (interp.get("generates") or {}).get(se) == be:
        return "발산"
    if (interp.get("generates") or {}).get(be) == se:
        return "받침"
    if (interp.get("controls") or {}).get(se) == be:
        return "주도"
    return "제어"


def build_candidates(collected: dict, today: str, state: dict | None = None) -> list[dict]:
    d = parse_day(today)
    if not d:
        return []
    import saju  # KST(한국 표준시) 보정 사주·일진 계산 코어

    interp = json.loads((ROOT / "data" / "fortune_interpretations.json").read_text(encoding="utf-8"))
    day_gz = saju.get_day_ganzhi(d.year, d.month, d.day)
    stem, branch = day_gz[0], day_gz[1]
    stem_info = interp["stems"][stem]
    branch_info = interp["branches"][branch]
    se, be = stem_info["element"], branch_info["element"]
    rel = interp["ganji_relations"][_ganji_relation_key(se, be, interp)]
    acts = interp["day_stem_actions"][se]
    elem = interp["elements"][se]
    belem = interp["elements"][be]

    facts = [
        f"{today}({weekday_ko(today)}요일)의 일진은 {day_gz}일이다. 천간은 {stem}, 지지는 {branch}이다.",
        f"천간 {stem}: {stem_info['title']} · {se}({elem.get('hanja', '')}) {stem_info.get('polarity', '')}. {stem_info.get('summary', '')}",
        f"지지 {branch}: {branch_info.get('hours', '')}의 기운 · {be}({belem.get('hanja', '')}). {branch_info.get('summary', '')}",
        f"오늘의 분위기({_ganji_relation_key(se, be, interp)}): {rel.get('mood', '')}",
        f"추천 행동: {rel.get('do', '')} {acts.get('do', '')}",
        f"조심할 점: {rel.get('avoid', '')} {acts.get('avoid', '')}",
        f"행운 요소: 천간 {se} 기준 색 {elem.get('color', '')}, 숫자 {elem.get('numbers', '')}, 방향 {elem.get('direction', '')}. "
        f"보조로 지지 {be} 기준 색 {belem.get('color', '')}, 숫자 {belem.get('numbers', '')}, 방향 {belem.get('direction', '')}도 참고할 수 있다.",
        f"천간 {se} 활용 조언: {elem.get('advice', '')} 지지 {be} 활용 조언: {belem.get('advice', '')}",
    ]
    for idx, z in enumerate(ZODIAC_ORDER):
        label, score = relation_of(idx, BRANCH_HANJA.index(branch))
        lv = interp["daily_levels"][str(score)]
        phrase = interp["relations"].get(label, interp["relations"].get("무난", ""))
        zinfo = (interp.get("zodiacs") or {}).get(z) or {}
        facts.append(clip_mid(
            f"{z}띠({BRANCH_HANJA[idx]}): {label} · {lv['label']}. {phrase} "
            f"총운 {lv['total']} 일·학업 {lv['study']} 재물 {lv['money']} 대인 {lv['people']} "
            f"기본 성향 {zinfo.get('personality', '')}", 360))
    facts.append("운세는 재미와 참고용이며 의학·재무·법률 결정의 근거가 아니다.")

    slug = f"daily-fortune-{today}"
    title = f"{d.year}년 {d.month}월 {d.day}일 오늘의 일진·띠별 운세 — {day_gz}일"
    description = (
        f"{today} {weekday_ko(today)}요일 일진은 {day_gz}일입니다. "
        f"천간 {stem}·지지 {branch}의 기운과 12띠별 관계, 행운 요소를 재미와 참고용으로 정리했어요."
    )
    faq = [
        "오늘 일진은 어떤 날인가요?",
        "오늘 기운이 좋은 띠는 어디인가요?",
        "오늘 행운의 색과 방향은 무엇인가요?",
        "띠별 운세는 어떻게 봐야 하나요?",
    ]
    plan = make_plan(
        slug=slug, section="fortune", title=title, description=description, today=today, year=d.year,
        source_org="생활콕 사주·만세력 계산(한국 표준시 KST 기준)", source_url="",
        review_days=1, facts=facts,
        outline=["① 한눈에 결론: 오늘 일진과 12띠별 흐름을 먼저 정리해요.",
                 "② 오늘의 일진 표(날짜·천간·지지·기운)",
                 "③ 천간과 지지의 기운 해설",
                 "④ 오늘의 관계와 분위기",
                 "⑤ 추천 행동과 조심할 점",
                 "⑥ 12띠별 운세 표(띠·관계·등급·총운)",
                 "⑦ 띠별 맞춤 조언",
                 "⑧ 행운 요소와 활용 안내",
                 "⑨ FAQ 4개"],
        faq=faq,
        notes=("반드시 해요체로 통일하세요. 본문은 FAQ를 제외하고 원고 기준 2,400~3,000자 분량으로 채워야 합니다 "
               "(검증은 공백 포함 2,000자 이상). "
               "## 소제목은 본문 7~8개 + FAQ 1개(총 8~9개)로 나누고, 각 소제목 사이 글자 수가 300~420자(450자 초과 금지) 안에 들도록 하세요. "
               "12띠별 관계·등급과 총운·일·학업·재물·대인운은 12띠 운세 표에 간결하게 담고, "
               "표 아래 띠별 맞춤 조언은 2~3문장씩으로 풀어 설명하세요. "
               "오늘의 일진 해설 → 천간·지지 기운 → 관계와 추천 행동·조심할 점 → 12띠별 운세 표 "
               "→ 띠별 조언 → 행운 요소 → 활용 안내 순서로 충실히 쓰세요. "
               "재미·참고용이며 전문 상담이나 의학·재무 결정의 근거가 아니라고 안내하고, "
               "팩트 카드에 없는 날짜·수치를 만들지 마세요."),
        constraints=DEFAULT_CONSTRAINTS + [
            "이 글은 운세 섹션이므로 해요체로 쓰고 평서형(~다.) 종결을 쓰지 마세요.",
            "운세·꿈해몽은 재미·참고용이라는 안내를 본문에 넣으세요.",
            "본문(FAQ 제외·공백 포함) 2,000자 하한을 넘기도록 원고 기준 2,400~3,000자 분량으로 쓰세요.",
        ],
        extra={"target_chars": [2400, 3000]},
    )
    return [{"bucket": "fortune", "topic_key": f"fortune:{today}", "priority": 42.0, "plan": plan}]
