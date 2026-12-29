#!/usr/bin/env python3
"""쇼츠 스토리 구상 작성 — 새 썰/시리즈 줄거리를 쓸 때 황금 포맷(golden_templates/shorts_story.json)을 자동 참조한다.

자가 개선 루프가 졸업시킨 최고점 구성(제목·훅·컷 흐름·반전·대사 리듬)을 프롬프트에 붙여
새 스토리도 같은 황금 포맷 기준으로 쓰게 한다. 표준 라이브러리만 사용.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from autoimprove import golden  # noqa: E402
from autoimprove.jsonutil import extract_json_object  # noqa: E402

STORY_SCHEMA = (
    '{"title": "제목(10~45자)", "hook": "0~3초 첫 문장(70자 이하)", "logline": "한 줄 소재", '
    '"beats": [{"no": 1, "scene": "장면", "narration": "나레이션", "dialogue": "대사(없으면 빈 문자열)"}], '
    '"twist": "반전 1~2문장", "ending": "통쾌한 마무리 한 줄", "hashtags": ["#사이다썰"]}'
)


def build_story_prompt(seed: dict, golden_block: str | None = None, root=None) -> str:
    """새 스토리 구상 프롬프트 — 황금 포맷 블록을 자동으로 붙인다."""
    if golden_block is None:
        golden_block = golden.prompt_block("shorts_story", root)
    canon = seed.get("canon") or {}
    fmt = seed.get("format") or {"target_seconds": 55, "cut_count": 8}
    gb = f"\n{golden_block}\n" if golden_block else ""
    draft = seed.get("draft")
    draft_block = f"\n[참고 초안]\n{json.dumps(draft, ensure_ascii=False)}\n" if draft else ""
    return f"""너는 유튜브 쇼츠 채널 '생콕(@saengkok)'의 썰 시리즈 전문 스토리 작가다.
아래 소재로 [{seed.get('series') or '사이다 썰'}] 새 에피소드의 스토리 구상을 써라.
{gb}
[소재]
{seed.get('premise') or ''}

[고정 설정 — 바꾸지 않는다]
- 인물: {', '.join(str(x) for x in (canon.get('characters') or []))}
- 꼭 지킬 말: {', '.join(str(x) for x in (canon.get('must_keep') or []))}
- 사실: {' / '.join(str(x) for x in (canon.get('facts') or []))}
- 원본에 없는 숫자·날짜·인물을 새로 만들지 않는다.

[형식]
- beats {fmt.get('cut_count', 8)}컷 안팎(6~10개), 약 {fmt.get('target_seconds', 55)}초 분량, 대사가 있는 컷 4개 이상.
- 구성: 초반 갈등 → 불편·오해 → 단서 → 반전 → 사이다 마무리.
{draft_block}
출력은 아래 키만 가진 JSON 하나만(코드 펜스·설명 금지):
{STORY_SCHEMA}"""


def generate_story(seed: dict, llm_call=None, root=None) -> tuple:
    """새 스토리 구상 1편 생성 → (story dict, errors list). llm_call(prompt) -> {"ok","text",...}."""
    from writers import llm as writers_llm
    call = llm_call or (lambda prompt: writers_llm.call("draft", prompt, max_tokens=4000))
    prompt = build_story_prompt(seed, root=root)
    res = call(prompt) or {}
    if not res.get("ok"):
        return None, [f"LLM 호출 실패: {str(res.get('error') or res.get('attempts'))[:200]}"]
    obj = extract_json_object(res.get("text") or "")
    if not isinstance(obj, dict):
        return None, ["응답이 JSON 객체가 아님"]
    try:
        from autoimprove.sectors import shorts_story
        item = {"sector": "shorts_story", "id": str(seed.get("id") or "new"),
                "series": seed.get("series"), "premise": seed.get("premise") or "",
                "canon": seed.get("canon") or {}, "format": seed.get("format") or {},
                "original": seed.get("draft") or {}}
        cand = shorts_story.parse_candidate(json.dumps(obj, ensure_ascii=False), item)
        return cand, shorts_story.gate(cand, item)
    except Exception as e:  # noqa: BLE001
        return None, [f"{type(e).__name__}: {str(e)[:200]}"]
