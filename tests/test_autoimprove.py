"""자가 개선 & 황금 포맷 루프(scripts/autoimprove) 회귀 테스트 — 네트워크 호출 0."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from autoimprove import ai, config, facts, git_sync, golden, jsonutil, rubric, store
from autoimprove import loop as ai_loop
from autoimprove.loop import Deps, build_queue, run_item_to_graduation, run_once
from autoimprove.sectors import blog_post, shorts as shorts_sector, shorts_story

AXES = ("tone", "naturalness", "readability", "interest", "click")


# ================================================================ 공용 픽스처 도우미
def _scores_text(total: int, strengths=None, improvements=None, fact_issues=None) -> str:
    base, rem = divmod(int(total), 5)
    scores = {}
    for i, k in enumerate(AXES):
        scores[k] = min(20, base + (1 if i < rem else 0))
    return json.dumps({
        "scores": scores,
        "strengths": strengths or ["구체적인 수치를 앞세웠어요"],
        "improvements": improvements or ["문장을 더 짧게 끊어 보세요"],
        "fact_issues": fact_issues or [],
    }, ensure_ascii=False)


def _is_critic(prompt: str) -> bool:
    return "품질 심사위원" in prompt


class FakeAI:
    """프롬프트 종류(작성/비평)에 따라 정해진 응답을 주는 가짜 무료 AI 팀."""

    def __init__(self, writer_fn, critic_fn):
        self.writer_fn = writer_fn
        self.critic_fn = critic_fn
        self.calls = []   # {"provider", "critic", "prompt"}

    def __call__(self, provider, prompt, max_tokens):
        critic = _is_critic(prompt)
        self.calls.append({"provider": provider, "critic": critic, "prompt": prompt})
        fn = self.critic_fn if critic else self.writer_fn
        text = fn(provider, prompt)
        if isinstance(text, Exception):
            raise text
        return {"provider": provider, "model": "fake", "text": text}


# ---------------------------------------------------------------- 블로그 글 픽스처
BLOG_SLUG = "demo-brief-2026-12-29"


def _blog_body(extra: str = "") -> str:
    secs = [
        ("지원 대상과 자격 요건",
         "이번 지원금은 울산에 주소를 둔 주민이면 누구나 신청할 수 있어요. 세대주가 아니어도 본인 명의로 신청하면 "
         "10,000원을 받을 수 있습니다. 대상 여부는 주민센터 창구에서 신분증만 보여 주면 바로 확인돼요. "
         "다른 지원금과 겹쳐도 이번 지원금은 중복 수령이 가능하다고 안내되어 있습니다. "
         "다만 체납이 있거나 허위로 신청한 사실이 뒤에 드러나면 환수 대상이 될 수 있으니 주의해야 해요. "
         "가족 대리 신청은 위임장과 신분증 사본을 함께 내면 처리됩니다. "
         "헷갈리는 부분은 가까운 읍면동 행정복지센터에 먼저 전화로 물어보는 편이 가장 빠릅니다."),
        ("신청 기간과 방법",
         "신청 기간은 2026-12-31까지이고 주말과 공휴일은 접수하지 않아요. 온라인 창구와 현장 창구 가운데 편한 곳을 "
         "골라 쓰면 됩니다. 온라인에서는 본인 인증을 마친 뒤 간단한 입력만 하면 접수가 끝나요. 현장에서는 번호표를 받고 "
         "차례를 기다려야 하니 여유 있게 방문하는 편이 좋습니다. 기간이 지나면 추가 접수가 어렵기 때문에 서두르는 게 "
         "안전해요. 접수증은 나중에 확인할 때 필요하니 사진으로 남겨 두는 편을 권합니다. "
         "가족이 대신 접수할 때는 신분증 사본과 위임장을 챙겨 가야 해요."),
        ("지원 금액과 지급 시기",
         "지원 금액은 1인당 10,000원이고 신청한 달의 다음 달 열흘 안에 계좌로 들어와요. 계좌 정보가 잘못 적혀 있으면 "
         "지급이 밀릴 수 있으니 통장 사본을 보며 번호를 다시 확인해야 합니다. 입금이 늦어질 때는 신청 번호를 가지고 "
         "담당 부서에 문의하면 진행 상태를 알려 줘요. 현금으로는 지급하지 않고 본인 명의 계좌로만 보내 드립니다. "
         "미성년자는 법정대리인 동의를 받아야 하고, 대리 수령은 원칙적으로 받지 않아요. "
         "지급 결과는 문자로도 안내되니 휴대폰 번호를 정확히 적어 주세요."),
        ("올해 달라진 점",
         "올해는 신청 절차가 훨씬 간단해져서 서류를 세 가지나 낼 필요가 없어요. 예전에는 방문만 받았지만 지금은 "
         "온라인 접수도 열려 있습니다. 이자율이 3%에서 더 낮아진 상품도 함께 안내되고 있으니 비교해 보면 좋아요. "
         "달라진 기준을 모르고 예전 서류만 챙겨 가면 다시 오는 일이 생길 수 있어요. "
         "보호자 동의서 양식도 새로 바뀌었으니 미리 내려받아 적어 가는 편이 빠릅니다. "
         "작년에 신청했다고 올해도 자동으로 되는 것은 아니니 다시 신청해야 해요."),
        ("자주 헷갈리는 경우",
         "이사를 앞두고 주소가 바뀐 분들은 전입신고를 먼저 마치는 게 좋아요. 주민등록상 주소와 실제 사는 곳이 다르면 "
         "접수가 막힐 수 있습니다. 학생이나 군 복무 중인 분도 본인 명의 계좌가 있으면 신청할 수 있어요. "
         "사업자로 등록된 분은 별도 창구로 안내되니 처음부터 담당자에게 알려 주세요. "
         "재신청은 한 번만 가능하고, 취소 뒤 다시 신청할 때는 현장 창구만 받습니다. "
         "이미 다른 이름으로 받은 적이 있으면 중복 여부를 먼저 확인해야 해요."),
        ("확인 서류와 준비물",
         "현장에 갈 때는 신분증과 통장 사본을 챙기고, 대리 신청이면 위임장까지 챙겨야 해요. 서류는 스마트폰 사진으로 "
         "대신 내도 된다고 안내되어 있습니다. 이름과 주민번호가 잘 보이게 찍어야 담당자가 바로 확인할 수 있어요. "
         "도장은 없어도 되고 서명으로 대신할 수 있습니다. 접수처가 붐비는 시간은 오전 열 시 무렵이니 조금 일찍 가거나 "
         "점심 뒤에 가는 편이 낫습니다. 서류를 빠뜨렸을 때는 당일 안에 다시 채워 내면 되고, 다음 날에도 접수가 이어져요."),
        ("문의처와 확인 방법",
         "궁금한 내용은 [공식 안내](https://example.go.kr/notice)에서 확인할 수 있어요. 공식 페이지에는 신청서 양식과 "
         "자주 묻는 질문이 함께 올라와 있습니다. 전화 문의는 평일 업무 시간에만 받고 있어요. 안내를 받을 때는 신청 "
         "번호를 함께 알려 주면 확인이 빨라집니다. 페이지가 열리지 않으면 잠시 뒤 다시 들어가 보거나 가까운 창구에 "
         "직접 물어보세요. 잘못된 안내를 받았다면 상담 기록을 남겨 두면 나중에 도움이 됩니다."),
        ("주의사항과 환수",
         "허위로 신청하거나 다른 사람의 명의를 빌려 받으면 지원금을 돌려내야 하고 추가 불이익을 받을 수 있어요. "
         "문자로 링크를 보내며 계좌 비밀번호를 묻는 곳은 모두 사기이니 절대 알려 주지 마세요. 신청 결과는 문자로 "
         "먼저 오고, 안내 링크는 공식 페이지 주소와 글자 하나까지 같은지 확인해야 합니다. "
         "가족이나 지인에게 대신 신청을 부탁할 때도 본인 확인 절차를 건너뛰지 말아야 해요. "
         "확인되지 않은 소문만 믿고 움직이면 시간을 잃기 쉬우니 공식 창구 안내를 기준으로 삼으세요."),
    ]
    lines = []
    for head, text in secs:
        lines.append(f"## {head}")
        lines.append("")
        lines.append(text + (" " + extra if extra else ""))
        lines.append("")
    lines.append("## 자주 묻는 질문")
    lines.append("")
    lines.append("### Q1. 신청 기간이 지나면 못 받나요?")
    lines.append("")
    lines.append("기간이 지나면 접수가 어렵고 추가 접수 여부도 확인이 필요해요.")
    lines.append("")
    lines.append("### Q2. 계좌가 없어도 되나요?")
    lines.append("")
    lines.append("본인 명의 계좌가 있어야 지급이 되니 먼저 통장을 준비해 주세요.")
    lines.append("")
    lines.append("### Q3. 대리 신청은 어떻게 하나요?")
    lines.append("")
    lines.append("위임장과 신분증 사본을 챙겨 현장 창구에 가면 대리 접수가 됩니다.")
    lines.append("")
    lines.append("| 구분 | 내용 |")
    lines.append("| --- | --- |")
    lines.append("| 지원 금액 | 1인당 10,000원 |")
    lines.append("| 신청 기간 | 2026-12-31까지 |")
    lines.append("")
    lines.append("- 신분증 챙기기")
    lines.append("- 통장 사본 준비하기")
    return "\n".join(lines)


def _blog_candidate(extra: str = "", title: str = None, body: str = None) -> dict:
    return {
        "title": title or "울산 주민 10,000원 지원금 신청 방법과 기간",
        "description": "울산 주민이라면 2026-12-31까지 10,000원 지원금을 신청할 수 있어요. 대상과 방법을 간단히 정리했어요.",
        "summary": [
            "울산에 주소를 둔 주민이면 신청할 수 있어요",
            "10,000원을 2026-12-31까지 신청하면 받을 수 있어요",
            "주민센터에 신분증과 통장 사본을 챙겨 가면 돼요",
        ],
        "body": body if body is not None else _blog_body(extra),
    }


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    for sub in ("drafts/rejected/2026-12-29", "data/autoimprove/seeds/story", "data/shorts",
                "content/trend", "assets/images/posts/demo-short", "golden_templates", "drafts/improved"):
        (repo / sub).mkdir(parents=True, exist_ok=True)
    # ① 블로그 반려 초안
    md = "---\n" + f'title: "데모 지원금 안내"\n' \
         f'description: "울산 주민 지원금을 정리한 원고예요."\n' \
         f"date: 2026-12-29\nupdated: 2026-12-29\nyear: 2026\nsummary:\n" \
         f'  - "울산에 사는 주민이 대상이에요"\n' \
         f'  - "10,000원을 신청할 수 있어요"\n' \
         f'  - "주민센터에서 확인할 수 있어요"\n' \
         f"source_url: https://example.go.kr/notice\n---\n\n{_blog_body()}\n"
    (repo / "drafts/rejected/2026-12-29" / f"{BLOG_SLUG}.md").write_text(md, encoding="utf-8")
    (repo / "drafts/rejected/2026-12-29" / f"{BLOG_SLUG}.meta.json").write_text(json.dumps(
        {"status": "rejected", "slug": BLOG_SLUG, "section": "trend", "date": "2026-12-29",
         "title": "데모 지원금 안내", "reason": "분량 미달", "has_draft": True}, ensure_ascii=False), encoding="utf-8")

    # ② 쇼츠 글 + 실패 기록
    short_md = ("---\ntitle: \"고향사랑기부제 모집 안내\"\ndescription: \"데모 글 설명입니다\"\n"
                "date: 2026-12-29\nupdated: 2026-12-29\nyear: 2026\nsummary:\n"
                "  - \"요약 가\"\n  - \"요약 나\"\n---\n\n"
                "고향사랑기부제로 10만 원을 내면 13만 원을 돌려받습니다. 12월 31일 마감이며 1만 원도 챙기세요. 12/31 마감.\n")
    (repo / "content/trend/demo-short.md").write_text(short_md, encoding="utf-8")
    for name in ("cover.jpg", "photo-1.jpg"):
        (repo / "assets/images/posts/demo-short" / name).write_bytes(b"\xff\xd8\xff")
    (repo / "data/shorts/state.json").write_text(json.dumps({
        "version": 1,
        "uploads": {},
        "failures": {"2026-12-29:demo-short": {"at": "2026-12-29T07:00:00+09:00",
                                                 "error": "script: ScriptGenerationError: 데모 실패", "reason": "script_failed"}},
    }, ensure_ascii=False), encoding="utf-8")

    # ③ 스토리 씨앗
    seed = {
        "id": "ssul-demo-2026", "series": "사이다 썰",
        "premise": "결혼 3년 차 주부 지은이 명절마다 받던 가족 카드의 비밀을 알게 된다.",
        "canon": {
            "characters": ["지은(32·주부)", "시어머니", "도현", "시누이"],
            "must_keep": ["지은", "시어머니", "도현", "가족 카드", "3년", "50만 원"],
            "facts": ["지은은 결혼 3년 차 주부다.", "명절마다 시어머니가 가족 카드를 건넨다.",
                      "카드 명세서에서 매달 50만 원이 시누이 학원비로 나가는 것을 지은이 발견한다.",
                      "지은은 도현에게 보여 주고 카드를 돌려준다."],
        },
        "format": {"target_seconds": 55, "cut_count": 8, "hook_seconds": 3},
        "draft": {
            "title": "명절마다 받던 가족 카드의 비밀",
            "hook": "시어머니가 건네는 가족 카드에는 비밀이 있었습니다.",
            "logline": "결혼 3년 차 주부 지은이 가족 카드의 정체를 알게 되는 이야기.",
            "beats": [
                {"no": 1, "scene": "명절 저녁", "narration": "결혼 3년 차 주부 지은은 명절마다 카드를 받습니다.", "dialogue": "장 좀 봐라."},
                {"no": 2, "scene": "마트", "narration": "카드로 장을 보면 알림이 시어머니 휴대폰으로 갑니다.", "dialogue": ""},
                {"no": 3, "scene": "거실", "narration": "지은은 명세서를 펼쳐 봅니다.", "dialogue": ""},
                {"no": 4, "scene": "명세서", "narration": "매달 50만 원이 빠져나가고 있었습니다.", "dialogue": "이게 뭐지?"},
                {"no": 5, "scene": "시누이 방", "narration": "그 돈은 시누이 학원비로 나가고 있었습니다.", "dialogue": ""},
                {"no": 6, "scene": "침실", "narration": "지은은 남편 도현에게 명세서를 보여 줍니다.", "dialogue": "이거 우리 카드 맞아요?"},
                {"no": 7, "scene": "식탁", "narration": "지은은 시어머니 앞에서 카드를 내려놓습니다.", "dialogue": "이 카드 못 써요."},
                {"no": 8, "scene": "시어머니", "narration": "시어머니는 아무 말도 하지 못했습니다.", "dialogue": "그게…"},
            ],
            "twist": "가족 카드는 장을 보라고 준 게 아니라 시누이 학원비를 빼 가는 통로였습니다.",
            "ending": "그 뒤로 지은은 카드를 두 번 다시 받지 않았습니다.",
            "hashtags": ["#사이다썰", "#명절썰"],
        },
    }
    (repo / "data/autoimprove/seeds/story/ssul-demo-2026.json").write_text(
        json.dumps(seed, ensure_ascii=False, indent=1), encoding="utf-8")
    return repo


STORY_ID = "ssul-demo-2026"
SHORT_DATE, SHORT_SLUG = "2026-12-29", "demo-short"


def _short_raw_script() -> dict:
    # 2026-12-29 TTS 대본 규칙: 1컷 1문장 · 컷당 25~50자 · 아라비아 숫자만
    cuts = [{
        "tts_text": "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요.",
        "steps": [{"lines": ["12월 31일 마감", "1만 원 못 받으면 손해"], "cue": "12월 31일", "hl": ["1만 원"]}],
        "chip": "마감 임박", "chip_color": "red", "image": "cover",
    }]
    for _ in range(1, 5):
        cuts.append({
            "tts_text": "고향사랑기부제로 10만 원을 내면 13만 원을 돌려받을 수 있습니다.",
            "steps": [{"lines": ["10만 원 내면", "13만 원 돌려받아요"], "cue": "고향사랑기부제로", "hl": ["13만 원"]}],
            "chip": "혜택 확인", "chip_color": "blue", "image": "photo-1",
        })
    return {
        "youtube_title": "고향사랑기부제 10만 원 내면 13만 원 돌려받는 법",
        "description_lines": ["고향사랑기부제 혜택 정리", "마감 전에 확인하세요"],
        "hashtags": ["#고향사랑기부제", "#혜택"],
        "top_pill": "고향사랑기부제 · 핵심 정리",
        "banner": "12/31 마감! 놓치면 손해",
        "cuts": cuts,
    }


def _story_candidate(mutate: str = "") -> dict:
    # 테스트용 독립 초안(씨앗과 같은 고정 요소) — mutate로 일부만 바꿔 시험한다
    beats = [
        {"no": 1, "scene": "명절 저녁 식탁", "narration": "결혼 3년 차 주부 지은은 명절마다 시어머니에게 가족 카드를 받습니다.", "dialogue": "이번 장은 네가 봐라."},
        {"no": 2, "scene": "마트 계산대", "narration": "가족 카드로 장을 보면 결제 알림이 시어머니 휴대폰으로 갑니다.", "dialogue": ""},
        {"no": 3, "scene": "집 거실", "narration": "지은은 명세서를 펼쳐 보고 눈을 크게 뜹니다.", "dialogue": ""},
        {"no": 4, "scene": "명세서 클로즈업", "narration": "매달 50만 원이 빠져나가고 있었습니다.", "dialogue": "이게 뭐지?"},
        {"no": 5, "scene": "시누이 방 앞", "narration": "그 돈은 시누이 학원비로 나가고 있었습니다.", "dialogue": ""},
        {"no": 6, "scene": "침실", "narration": "지은은 남편 도현에게 명세서를 보여 줍니다.", "dialogue": "이거 우리 카드 맞아요?"},
        {"no": 7, "scene": "다음 명절 식탁", "narration": "지은은 시어머니 앞에서 카드를 내려놓습니다.", "dialogue": "이 카드, 제가 못 써요."},
        {"no": 8, "scene": "시어머니의 굳은 표정", "narration": "시어머니는 아무 말도 하지 못했습니다.", "dialogue": "그, 그게…"},
    ]
    cand = {
        "title": "명절마다 받던 가족 카드, 명세서를 보고 알게 된 사실",
        "hook": "시어머니가 건네는 가족 카드에는 숨겨진 비밀이 있었습니다.",
        "logline": "결혼 3년 차 주부 지은이 명절마다 쓰던 가족 카드의 정체를 알게 되는 이야기.",
        "beats": beats,
        "twist": "가족 카드는 장을 보라고 준 게 아니라 지은의 통장에서 시누이 학원비를 빼 가는 통로였습니다.",
        "ending": "그 명절 뒤로 지은은 카드를 두 번 다시 받지 않았습니다.",
        "hashtags": ["#사이다썰", "#명절썰"],
    }
    if mutate == "drop_must_keep":
        cand["beats"][5]["narration"] = "지은은 남편에게 명세서를 보여 줍니다."
        cand["beats"][5]["dialogue"] = "이거 우리 카드 맞아요?"
        # '도현'이 어디에도 없게
        cand["logline"] = "결혼 3년 차 주부 지은이 가족 카드의 정체를 알게 되는 이야기."
    elif mutate == "new_number":
        cand["beats"][3]["narration"] = "매달 70만 원이 빠져나가고 있었습니다."
    return cand


# ================================================================ 단위 테스트
def test_extract_json_object_handles_fences_think_and_trailing():
    text = "<think>고민</think>```json\n{\"a\": 1, \"b\": [1,2,],}\n```\n감사합니다"
    obj = jsonutil.extract_json_object(text)
    assert obj == {"a": 1, "b": [1, 2]}
    assert jsonutil.extract_json_object("JSON 아님") is None


def test_fact_tokens_normalize_notation_and_detect_damage():
    assert facts.extract_fact_tokens("2026년 12월 31일") == facts.extract_fact_tokens("2026-12-31")
    assert facts.extract_fact_tokens("10,000원") == facts.extract_fact_tokens("1만 원")
    diff = facts.compare_facts("2026년 12월 27일 10,000원 14% 1억 2,000만 원",
                               "2026-12-27 1만 원 14% 1억 2,000만 원")
    assert diff["lost"] == [] and diff["added"] == []
    v = facts.fact_violations("2026년 12월 27일 10,000원 14%", "2027년 1월 5일 9,000원 15%", must_keep=["한파"])
    assert any("유실" in x for x in v) and any("추가" in x for x in v) and any("고정 요소 누락" in x for x in v)
    d = facts.compare_facts("https://a.go.kr/x https://b.go.kr/y", "https://a.go.kr/x https://c.go.kr/z")
    assert d["lost_urls"] == ["https://b.go.kr/y"] and d["added_urls"] == ["https://c.go.kr/z"]


def test_rubric_parse_computes_total_and_clamps():
    c = rubric.parse_critique(_scores_text(93, fact_issues=["수치 불일치"]))
    assert c.total == 93.0 and c.scores["tone"] == 19 and c.fact_issues == ["수치 불일치"]
    c2 = rubric.parse_critique(json.dumps({"scores": {k: 999 for k in AXES}}))
    assert c2.total == 100.0
    with pytest.raises(Exception):
        rubric.parse_critique("점수 없음")


def test_role_assignment_cross_pair_and_rotation(monkeypatch):
    # 기본: 고정 교차 — 작성 gemini / 비평 exaone (같은 잣대로 점수 비교)
    for t in range(1, 8):
        assert ai.role_assignment(t, ["exaone", "gemini", "openrouter"]) == ("gemini", "exaone")
        w, c = ai.role_assignment(t, ["gemini", "exaone"])
        assert w != c
    # 회전 모드(AUTOIMPROVE_ROLE_FIXED=0): 두 곳을 번갈아 쓰되 OpenRouter는 폴백 전용
    monkeypatch.setenv("AUTOIMPROVE_ROLE_FIXED", "0")
    assert ai.role_assignment(1, ["exaone", "gemini", "openrouter"]) == ("gemini", "exaone")
    assert ai.role_assignment(2, ["exaone", "gemini", "openrouter"]) == ("exaone", "gemini")
    assert ai.role_assignment(3, ["exaone", "gemini", "openrouter"]) == ("gemini", "exaone")
    for t in range(1, 12):
        w, c = ai.role_assignment(t, ["exaone", "gemini", "openrouter"])
        assert w != c and "openrouter" not in (w, c)
    w2, c2 = ai.role_assignment(1, ["exaone", "openrouter"])
    assert {w2, c2} == {"exaone", "openrouter"}
    with pytest.raises(Exception):
        ai.role_assignment(1, ["gemini"])


def test_golden_template_save_version_and_prompt_block(tmp_path):
    root = tmp_path / "repo"
    assert golden.prompt_block("blog_post", root) == ""
    tpl = {"sector": "blog_post", "source_item": "x", "baseline_score": 70, "best_score": 93.0,
           "turns": 4, "target_met": True, "graduated_at": "2026-12-29T14:00:00+09:00",
           "pattern": {"title_example": "예시 제목", "structure": ["도입", "FAQ"]},
           "prompt_block": "- 제목 예시: 예시 제목", "example": "본문 예시"}
    p = golden.save_template(root, "blog_post", tpl)
    assert p.is_file() and (root / "golden_templates/blog_post.md").is_file()
    saved = golden.load_template(root, "blog_post")
    assert saved["version"] == 1 and saved["sector_label"] == "생활콕 게시글"
    block = golden.prompt_block("blog_post", root)
    assert "황금 포맷 기준" in block and "93.0점" in block and "예시 제목" in block
    idx = golden.load_index(root)
    assert idx["sectors"]["blog_post"]["best_score"] == 93.0
    saved2 = golden.save_template(root, "blog_post", tpl)
    assert golden.load_template(root, "blog_post")["version"] == 2 and saved2.is_file()
    md = (root / "golden_templates/blog_post.md").read_text(encoding="utf-8")
    assert "## 패턴" in md and "프롬프트 블록" in md


def test_store_state_roundtrip(tmp_path):
    sd = tmp_path / "state"
    st = store.new_state()
    st["items"]["blog_post:a"] = {"status": "pending"}
    store.save_state(st, sd)
    st2 = store.load_state(sd)
    assert st2["items"]["blog_post:a"]["status"] == "pending"
    store.save_item_file(sd, "blog_post", "a:b", "best.json", {"x": 1})
    assert store.load_item_file(sd, "blog_post", "a:b", "best.json") == {"x": 1}
    store.log_line(sd, "hello")
    assert "hello" in (sd / "logs" / "improver.log").read_text(encoding="utf-8")


def test_real_repo_sources_are_discoverable():
    root = config.ROOT
    blog_refs = blog_post.list_items(root)
    assert any(r["id"] == "consumer-brief-2026-12-27" for r in blog_refs)
    item = blog_post.load_item(root, next(r for r in blog_refs if r["id"] == "consumer-brief-2026-12-27"))
    violations = blog_post.gate(item["original"], item)
    assert any("공식 출처" in v or "분량" in v for v in violations)  # 반려 사유가 게이트에도 잡힌다
    short_refs = shorts_sector.list_items(root)
    assert any(r["slug"] == "cold-wave-warning-2026-12-27" for r in short_refs)
    story_refs = shorts_story.list_items(root)
    ids = {r["id"] for r in story_refs}
    assert {"ssul-family-card-2026", "ssul-salary-50-2026"} <= ids
    for r in story_refs:  # 실제 씨앗 초안은 자체 게이트를 통과해야 한다
        it = shorts_story.load_item(root, r)
        assert shorts_story.gate(it["original"], it) == []


# ================================================================ 루프: 블로그(생활콕 게시글)
def _blog_flow(handler_writer, handler_critic, tmp_path):
    repo = _make_repo(tmp_path)
    sd = tmp_path / "state"
    fake = FakeAI(handler_writer, handler_critic)
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake, available=["exaone", "gemini", "openrouter"],
                push=False, pull=False)
    return repo, sd, fake, deps


def test_loop_blog_accept_revert_factdamage_then_graduate(tmp_path):
    writer_turn = {"n": 0}

    def writer(provider, prompt):
        writer_turn["n"] += 1
        n = writer_turn["n"]
        if n == 2:   # 점수 하락 → 원복돼야 하는 후보
            return json.dumps(_blog_candidate(extra="조금만 덧붙인 문장이에요."), ensure_ascii=False)
        if n == 3:   # 팩트 훼손(숫자 변경) → 게이트에서 즉시 원복
            bad = _blog_candidate()
            bad["body"] = bad["body"].replace("10,000원", "9,000원")
            return json.dumps(bad, ensure_ascii=False)
        return json.dumps(_blog_candidate(extra="확인 절차를 조금 더 친절하게 풀어 썼어요."), ensure_ascii=False)

    critic_scores = iter([60, 78, 70, 93])

    def critic(provider, prompt):
        if "현재 최고" in prompt or "후보" in prompt:
            pass
        return _scores_text(next(critic_scores), improvements=[f"개선 지시 {writer_turn['n']}"])

    repo, sd, fake, deps = _blog_flow(writer, critic, tmp_path)
    res = run_item_to_graduation(deps, "blog_post", BLOG_SLUG)
    assert res["status"] == "graduated" and res["best_score"] == 93.0
    assert res["baseline_score"] == 60.0 and res["turn"] == 4
    reasons = [h["reason"] for h in res["history"]]
    assert reasons == ["accepted", "score_not_higher", "fact_damage", "accepted"]
    assert res["history"][1]["accepted"] is False
    assert any("팩트 훼손" in v for v in res["history"][2]["gate_violations"])
    # 작성 AI ≠ 비평 AI (모든 호출)
    writer_calls = [c for c in fake.calls if not c["critic"]]
    critic_calls = [c for c in fake.calls if c["critic"]]
    assert len(writer_calls) == 4 and len(critic_calls) == 4   # 기준선 1 + 턴 3회(팩트훼손 턴은 비평 생략)
    for h in res["history"]:
        assert h["writer"] != h["critic"]
    assert critic_calls[0]["provider"] != writer_calls[0]["provider"]
    # 황금 포맷 승격 · 개선 초안 산출물
    tpl = golden.load_template(repo, "blog_post")
    assert tpl["best_score"] == 93.0 and tpl["target_met"] is True and tpl["turns"] == 4
    assert "황금 포맷 기준" in golden.prompt_block("blog_post", repo)
    improved = repo / "drafts/improved/blog_post" / f"{BLOG_SLUG}.md"
    assert improved.is_file() and "autoimprove_score: 93.0" in improved.read_text(encoding="utf-8")
    meta = json.loads((repo / "drafts/improved/blog_post" / f"{BLOG_SLUG}.meta.json").read_text(encoding="utf-8"))
    assert meta["best_score"] == 93.0 and meta["template"] == "golden_templates/blog_post.json"
    # 상태 파일: 졸업 표시 · 최고점 원복 확인(하락 후보는 best로 저장되지 않음)
    state = store.load_state(sd)
    e = state["items"][f"blog_post:{BLOG_SLUG}"]
    assert e["status"] == "graduated" and e["best_turn"] == 4 and e["best_score"] == 93.0
    best = store.load_item_file(sd, "blog_post", BLOG_SLUG, "best.json")
    assert best["description"].startswith("울산 주민이라면")


def test_loop_critic_fact_issues_causes_revert(tmp_path):
    def writer(provider, prompt):
        return json.dumps(_blog_candidate(extra="문장을 다듬었어요."), ensure_ascii=False)

    scores = iter([64, 88, 90, 95])
    facts_issue_turn = {"n": 0}

    def critic(provider, prompt):
        facts_issue_turn["n"] += 1
        # 기준선(1) → 통과(88) → 비평이 팩트 지적(원복) → 마지막 95점 채택
        return _scores_text(next(scores), fact_issues=(["원본과 다른 수치가 있어요"] if facts_issue_turn["n"] == 3 else []))

    repo, sd, fake, deps = _blog_flow(writer, critic, tmp_path)
    res = run_item_to_graduation(deps, "blog_post", BLOG_SLUG)
    reasons = [h["reason"] for h in res["history"]]
    assert reasons == ["accepted", "fact_damage", "accepted"]
    assert res["best_score"] == 95.0 and res["status"] == "graduated"


def test_loop_max_turns_graduation_when_never_improves(tmp_path):
    def writer(provider, prompt):
        # FAQ를 빼먹은 게이트 실패 후보만 반환 → 6회전 끝에 최고점(기준선)으로 졸업
        bad = _blog_candidate()
        bad["body"] = bad["body"].replace("## 자주 묻는 질문", "## 궁금한 점")
        return json.dumps(bad, ensure_ascii=False)

    def critic(provider, prompt):
        return _scores_text(55)

    repo, sd, fake, deps = _blog_flow(writer, critic, tmp_path)
    res = run_item_to_graduation(deps, "blog_post", BLOG_SLUG)
    assert res["status"] == "graduated" and res["turn"] == config.MAX_TURNS
    assert res["best_score"] == 55.0 and res["history"][0]["reason"] == "gate_failed"
    # 게이트로 반려된 직전 후보를 다음 회전의 출발 초안으로 다시 준다(진전 유지)
    writer_prompts = [c["prompt"] for c in fake.calls if not c["critic"]]
    assert "궁금한 점" not in writer_prompts[0]
    assert any("궁금한 점" in p for p in writer_prompts[1:])
    tpl = golden.load_template(repo, "blog_post")
    assert tpl["target_met"] is False and tpl["turns"] == 6


def test_loop_writer_fallback_never_equals_critic(tmp_path):
    def writer(provider, prompt):
        if provider == "gemini":   # 1회전 작성자(gemini) 한도 실패 → 폴백
            return RuntimeError("HTTP 429 한도")
        return json.dumps(_blog_candidate(extra="폴백 작성 문장이에요."), ensure_ascii=False)

    scores = iter([62, 93])

    def critic(provider, prompt):
        if provider == "gemini":
            return RuntimeError("비평에 작성 AI가 오면 안 됨")
        return _scores_text(next(scores))

    repo, sd, fake, deps = _blog_flow(writer, critic, tmp_path)
    res = run_item_to_graduation(deps, "blog_post", BLOG_SLUG)
    assert res["status"] == "graduated" and res["best_score"] == 93.0
    h = res["history"][0]
    assert h["writer"] == "openrouter" and h["critic"] == "exaone"   # 작성 gemini 실패 → 비평(exaone)을 피해 openrouter로 폴백
    assert h["writer"] != h["critic"]


# ================================================================ 루프: 생콕 쇼츠
def test_short_sector_loop_graduation_and_pipeline_reuse(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    sd = tmp_path / "state"

    def writer(provider, prompt):
        return json.dumps(_short_raw_script(), ensure_ascii=False)

    scores = iter([58, 84, 93])

    def critic(provider, prompt):
        return _scores_text(next(scores))

    fake = FakeAI(writer, critic)
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake,
                available=["exaone", "gemini", "openrouter"], push=False, pull=False)
    res = run_item_to_graduation(deps, "shorts", f"{SHORT_DATE}-{SHORT_SLUG}")
    assert res["status"] == "graduated" and res["best_score"] == 93.0
    sp = repo / "drafts/improved/shorts" / f"{SHORT_DATE}-{SHORT_SLUG}.json"
    assert sp.is_file()
    saved = json.loads(sp.read_text(encoding="utf-8"))
    assert saved["_meta"]["provider"] == "autoimprover" and len(saved["cuts"]) == 5
    assert "youtube_title" in saved and "banner" in saved
    tpl = golden.load_template(repo, "shorts")
    assert tpl["best_score"] == 93.0 and tpl["pattern"]["hook_score"] >= 45

    # 실제 shorts/pipeline.py가 승격 대본을 검증 후 재사용한다
    from shorts import pipeline as shorts_pipeline, posts as shorts_posts
    post = shorts_posts.load_post(repo, "trend", SHORT_SLUG)
    post["images"] = {k: (Path(v).name if v else None) for k, v in post["images"].items()}
    loaded = shorts_pipeline._load_improved_script(repo, SHORT_DATE, SHORT_SLUG, post)
    assert loaded is not None and loaded["_meta"].get("improved") is True
    assert loaded["youtube_title"] == saved["youtube_title"] and loaded["cuts"][-1]["role"] == "outro"


def test_short_gate_rejects_invented_number(tmp_path):
    repo = _make_repo(tmp_path)
    ref = next(r for r in shorts_sector.list_items(repo) if r["slug"] == SHORT_SLUG)
    item = shorts_sector.load_item(repo, ref)
    raw = _short_raw_script()
    raw["cuts"][2]["tts_text"] = "고향사랑기부제는 99만 원을 내면 13만 원 혜택을 받으니 꼭 확인하세요."
    raw["cuts"][2]["steps"][0]["lines"] = ["99만 원 내면", "13만 원 돌려받아요"]
    cand = shorts_sector.parse_candidate(json.dumps(raw, ensure_ascii=False), item)
    v = shorts_sector.gate(cand, item)
    assert any("원본에 없는 숫자" in x for x in v)
    # 정상 후보는 통과
    ok = shorts_sector.parse_candidate(json.dumps(_short_raw_script(), ensure_ascii=False), item)
    assert shorts_sector.gate(ok, item) == []


def test_short_gate_enforces_300_limit_and_hangul_numeral_rules(tmp_path):
    # 2026-12-29 생콕 쇼츠 근본 대책 동기화: auto-improve 황금 포맷 루프도 script_gen 과 같은 게이트를 따른다
    from shorts import config as shorts_config
    repo = _make_repo(tmp_path)
    ref = next(r for r in shorts_sector.list_items(repo) if r["slug"] == SHORT_SLUG)
    item = shorts_sector.load_item(repo, ref)

    # ① 300자 상한 — 기준 대본(241자)의 모든 컷을 50자까지 늘려 아웃트로 포함 300자를 넘기면 validate_script·gate 가 반려
    raw = _short_raw_script()
    for c in raw["cuts"]:
        c["tts_text"] = c["tts_text"][:-1] + "가" * (50 - len(c["tts_text"])) + "."
    over = shorts_sector.parse_candidate(json.dumps(raw, ensure_ascii=False), item)
    assert over["_valid"] is False
    v = shorts_sector.gate(over, item)
    assert any(str(shorts_config.MAX_SCRIPT_TTS_CHARS) in x and "길이가 너무 김" in x for x in v)

    # ② 게이트 함수 자체도 300자 넘는 검증된 대본을 한 번 더 막는다(outro 포함 합계 — 원문 tts_hint 기준)
    ok = shorts_sector.parse_candidate(json.dumps(_short_raw_script(), ensure_ascii=False), item)
    assert shorts_sector.gate(ok, item) == []
    tampered = dict(ok)
    big = dict(ok["cuts"][-1])
    big["tts_text"] = big["tts_text"] + "가" * 70
    big["tts_hint"] = big.get("tts_hint", "") + "가" * 70
    tampered["cuts"] = list(ok["cuts"][:-1]) + [big]
    assert any("길이가 너무 김" in x for x in shorts_sector.gate(tampered, item))

    # ③ 한글 수사("이십이십칠년"·"창간")는 대본 게이트에서 반려
    bad = _short_raw_script()
    bad["cuts"][2]["tts_text"] = "이십이십칠년 일월 일일부터 국민연금 보험료가 오릅니다."
    bad["cuts"][2]["steps"] = [{"lines": ["2027년 1월부터 인상"], "cue": "이십이십칠년", "hl": []}]
    rej = shorts_sector.parse_candidate(json.dumps(bad, ensure_ascii=False), item)
    assert rej["_valid"] is False
    assert any("한글 수사" in x and "이십이십칠년" in x for x in shorts_sector.gate(rej, item))

    # ④ 작성 프롬프트에도 같은 규칙(아라비아 숫자·300자 상한·1컷 1문장)이 들어간다
    prompt = shorts_sector.writer_prompt(item, ok, [], "", 1)
    assert "아라비아 숫자" in prompt and "300" in prompt and "한글로 숫자를 풀어 쓰지 마세요" in prompt
    assert "[TTS 대본 필수 규칙]" in prompt and "1컷 1문장" in prompt


# ================================================================ 루프: 쇼츠 스토리 구상
def test_story_sector_loop_and_golden(tmp_path):
    repo = _make_repo(tmp_path)
    sd = tmp_path / "state"

    def writer(provider, prompt):
        return json.dumps(_story_candidate(), ensure_ascii=False)

    scores = iter([61, 86, 93])

    def critic(provider, prompt):
        return _scores_text(next(scores))

    fake = FakeAI(writer, critic)
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake,
                available=["exaone", "gemini", "openrouter"], push=False, pull=False)
    res = run_item_to_graduation(deps, "shorts_story", STORY_ID)
    assert res["status"] == "graduated" and res["best_score"] == 93.0
    assert (repo / "drafts/improved/shorts_story" / f"{STORY_ID}.json").is_file()
    tpl = golden.load_template(repo, "shorts_story")
    assert tpl["pattern"]["dialogue_rhythm"]["beats"] == 8
    assert tpl["pattern"]["hook_example"].startswith("시어머니가")


def test_story_gate_catches_missing_anchor_and_new_number(tmp_path):
    repo = _make_repo(tmp_path)
    ref = next(r for r in shorts_story.list_items(repo) if r["id"] == STORY_ID)
    item = shorts_story.load_item(repo, ref)
    ok = shorts_story.parse_candidate(json.dumps(_story_candidate(), ensure_ascii=False), item)
    assert shorts_story.gate(ok, item) == []
    dropped = shorts_story.parse_candidate(json.dumps(_story_candidate("drop_must_keep"), ensure_ascii=False), item)
    assert any("고정 요소 누락" in v for v in shorts_story.gate(dropped, item))
    added = shorts_story.parse_candidate(json.dumps(_story_candidate("new_number"), ensure_ascii=False), item)
    v = shorts_story.gate(added, item)
    assert any("원본에 없는 숫자" in x for x in v) and any("유실" in x for x in v)


def test_golden_templates_are_auto_referenced_by_writers(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    def _tpl(sector, text):
        return {"sector": sector, "source_item": "x", "baseline_score": 70, "best_score": 93.0,
                "turns": 2, "target_met": True, "graduated_at": "2026-12-29T15:00:00+09:00",
                "pattern": {"title_example": text}, "prompt_block": f"- 제목 예시: {text}", "example": "본문"}
    golden.save_template(repo, "blog_post", _tpl("blog_post", "울산 주민 10,000원 지원금"))
    golden.save_template(repo, "shorts", _tpl("shorts", "쇼츠 제목 예시"))
    golden.save_template(repo, "shorts_story", _tpl("shorts_story", "스토리 제목 예시"))
    monkeypatch.setenv("AUTOIMPROVER_REPO", str(repo))

    from writers import generate as writers_generate, story as writers_story
    from shorts import script_gen
    plan = {"slug": "demo", "section": "trend", "title": "데모", "description": "설명", "date": "2026-12-29",
            "updated": "2026-12-29", "year": 2026, "facts": []}
    d = writers_generate.draft_prompt(plan)
    r = writers_generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"})
    assert "황금 포맷 기준" in d and "울산 주민 10,000원 지원금" in d
    assert "황금 포맷 기준" in r

    post = {
        "slug": "demo", "section": "trend", "date": "2026-12-29", "url": "https://koktip.com/trend/demo/",
        "title": "데모 글 제목", "description": "데모 글 설명",
        "summary": ["요약 가", "요약 나"],
        "body_text": "본문", "tables": [],
        "images": {"cover": "c.jpg", "photo-1": "p1.jpg", "photo-2": None, "diagram": None},
        "image_notes": {}, "diagram_is_table": False, "diagram_viewbox": (400.0, 0.0),
    }
    sp = script_gen.build_prompt(post)
    assert "황금 포맷 기준" in sp and "쇼츠 제목 예시" in sp

    seed = {"id": "new", "series": "사이다 썰", "premise": "소재", "canon": {"must_keep": ["지은"]},
            "format": {"target_seconds": 55, "cut_count": 8}}
    stp = writers_story.build_story_prompt(seed)
    assert "황금 포맷 기준" in stp and "스토리 제목 예시" in stp


# ================================================================ 큐 · 실행 순서
def test_queue_interleaves_three_sectors_and_run_once_rotates(tmp_path):
    repo = _make_repo(tmp_path)
    # 블로그 초안 하나 더
    p = repo / "drafts/rejected/2026-12-28"
    p.mkdir(parents=True, exist_ok=True)
    (p / "second-brief-2026-12-28.md").write_text(
        (repo / "drafts/rejected/2026-12-29" / f"{BLOG_SLUG}.md").read_text(encoding="utf-8"), encoding="utf-8")
    sd = tmp_path / "state"
    state = store.load_state(sd)
    order = build_queue(repo, state)
    assert [k.split(":")[0] for k in order[:3]] == ["blog_post", "shorts", "shorts_story"]
    assert order[3].split(":")[0] == "blog_post" and len(order) == 4

    def writer(provider, prompt):
        return {"blog_post": json.dumps(_blog_candidate(), ensure_ascii=False),
                "shorts": json.dumps(_short_raw_script(), ensure_ascii=False),
                "shorts_story": json.dumps(_story_candidate(), ensure_ascii=False)}.get(
            "blog_post" if "편집장이다" in prompt else "shorts" if "대본 작가" in prompt else "shorts_story")

    fake = FakeAI(writer, lambda provider, prompt: _scores_text(60))
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake,
                available=["exaone", "gemini", "openrouter"], push=False, pull=False)
    r1 = run_once(deps)
    r2 = run_once(deps)
    r3 = run_once(deps)
    assert {r1["sector"], r2["sector"], r3["sector"]} == {"blog_post", "shorts", "shorts_story"}
    assert r1["action"] == r2["action"] == r3["action"] == "turn"


def test_run_once_idle_when_everything_graduated(tmp_path):
    repo = _make_repo(tmp_path)
    sd = tmp_path / "state"
    state = store.new_state()
    order = build_queue(repo, state)
    for k in order:
        state["items"][k]["status"] = "graduated"
    store.save_state(state, sd)
    fake = FakeAI(lambda p, q: "{}", lambda p, q: _scores_text(60))
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake, available=["exaone", "gemini"], push=False, pull=False)
    res = run_once(deps)
    assert res["action"] == "idle"


# ================================================================ git 동기화(오프라인)
def test_git_commit_and_push_to_local_bare_remote(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    subprocess.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    subprocess.run(["git", "-C", str(seed), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(seed), "config", "user.name", "t"], check=True)
    (seed / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(seed), "add", "."], check=True)
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", str(bare), "main"], check=True)

    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "checkout", "-q", "main"], check=True)

    (clone / "golden_templates").mkdir(exist_ok=True)
    (clone / "golden_templates" / "blog_post.json").write_text('{"sector":"blog_post"}', encoding="utf-8")
    res = git_sync.commit_and_push(clone, "test commit", ["golden_templates/blog_post.json"])
    assert res["ok"] is True
    log = subprocess.run(["git", "-C", str(bare), "log", "--oneline", "-1", "main"],
                         capture_output=True, text=True, check=True).stdout
    assert "test commit" in log
    # 원격에 다른 커밋이 먼저 올라와도 rebase 후 밀어 올린다
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "main", str(bare), str(other)], check=True)
    subprocess.run(["git", "-C", str(other), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(other), "config", "user.name", "t"], check=True)
    (other / "x.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "add", "."], check=True)
    subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "remote move"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "HEAD:main"], check=True)
    (clone / "golden_templates" / "shorts.json").write_text('{"sector":"shorts"}', encoding="utf-8")
    res2 = git_sync.commit_and_push(clone, "second commit", ["golden_templates/shorts.json"])
    assert res2["ok"] is True
    files = subprocess.run(["git", "-C", str(bare), "ls-tree", "-r", "--name-only", "main", "golden_templates"],
                           capture_output=True, text=True, check=True).stdout
    assert "golden_templates/shorts.json" in files and "golden_templates/blog_post.json" in files
    assert git_sync.repo_pull(clone)["ok"] is True


# ================================================================ dispatch 동기화(오라클 2호기)
def test_dispatch_bundle_roundtrip_and_path_guard(tmp_path):
    from autoimprove import dispatch_sync
    files = {"golden_templates/blog_post.json": '{"a":1}', "drafts/improved/blog_post/x.md": "# x"}
    b64 = dispatch_sync.encode_bundle(files, "메시지 테스트")
    assert len(b64) < 60000
    written = dispatch_sync.apply_bundle(b64, tmp_path)
    assert set(written) == set(files)
    assert (tmp_path / "golden_templates/blog_post.json").read_text(encoding="utf-8") == '{"a":1}'
    assert dispatch_sync.bundle_message(b64) == "메시지 테스트"
    with pytest.raises(ValueError):
        dispatch_sync.apply_bundle(dispatch_sync.encode_bundle({"scripts/evil.py": "x"}, "m"), tmp_path)
    with pytest.raises(ValueError):
        dispatch_sync.apply_bundle(dispatch_sync.encode_bundle({"golden_templates/../x": "x"}, "m"), tmp_path)


def test_loop_dispatch_transport_sends_bundle_and_retries(tmp_path, monkeypatch):
    from autoimprove import dispatch_sync
    repo = _make_repo(tmp_path)
    sd = tmp_path / "state"
    sent = []
    ok_flag = {"ok": False}

    def fake_dispatch(payload, token, **kw):
        sent.append({"payload": payload, "token": token})
        return {"ok": ok_flag["ok"], "status": 204 if ok_flag["ok"] else 500}

    monkeypatch.setattr(dispatch_sync, "dispatch_bundle", fake_dispatch)

    def writer(provider, prompt):
        return json.dumps(_blog_candidate(extra="문장을 부드럽게 다듬었어요."), ensure_ascii=False)

    scores = iter([62, 93])
    fake = FakeAI(writer, lambda provider, prompt: _scores_text(next(scores)))
    deps = Deps(repo_root=repo, state_dir=sd, ai_call=fake, available=["exaone", "gemini", "openrouter"],
                push=True, pull=False, transport="dispatch", gh_pat="fake-pat")
    res = run_item_to_graduation(deps, "blog_post", BLOG_SLUG)
    assert res["status"] == "graduated"
    # dispatch 실패 → 졸업 상태 유지 + pending_push + pending_sync.json 보관
    st = store.load_state(sd)
    assert st["pending_push"] is True
    assert (sd / "pending_sync.json").is_file()
    assert sent and sent[-1]["token"] == "fake-pat"
    bundle = dispatch_sync.decode_bundle(sent[-1]["payload"])
    assert "golden_templates/blog_post.json" in bundle["files"]
    assert "golden_templates/blog_post.md" in bundle["files"]
    assert "golden_templates/index.json" in bundle["files"]
    assert f"drafts/improved/blog_post/{BLOG_SLUG}.md" in bundle["files"]
    assert all(not k.startswith("/") for k in bundle["files"])   # 저장소 상대경로만
    assert "졸업" in bundle["message"]

    # 다음 틱 시작 시 pending 번들을 재전송 → 성공하면 해제·파일 삭제
    ok_flag["ok"] = True
    state = store.load_state(sd)
    for k, e in state["items"].items():
        if k != f"blog_post:{BLOG_SLUG}":
            e["status"] = "graduated"
    store.save_state(state, sd)
    r = run_once(deps)
    assert r["action"] == "idle"
    st2 = store.load_state(sd)
    assert st2["pending_push"] is False and not (sd / "pending_sync.json").exists()
    assert len(sent) == 2 and sent[-1]["payload"] == sent[0]["payload"]


def test_dispatch_event_payload_cli(tmp_path, monkeypatch):
    from autoimprove import dispatch_sync
    files = {"golden_templates/shorts.json": '{"s":1}'}
    b64 = dispatch_sync.encode_bundle(files, "이벤트 메시지")
    ev = tmp_path / "event.json"
    ev.write_text(json.dumps({"inputs": {"payload": b64}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev))
    assert dispatch_sync._event_payload() == b64
    out = tmp_path / "repo"
    out.mkdir()
    assert dispatch_sync.main(["apply-event", "--repo", str(out)]) == 0
    assert (out / "golden_templates/shorts.json").read_text(encoding="utf-8") == '{"s":1}'
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "missing.json"))
    with pytest.raises(SystemExit):
        dispatch_sync._event_payload()


def test_fact_sign_hint_for_negative_temperature():
    # '영하 12도' 와 '-12℃' 는 같은 팩트 토큰으로 정규화된다
    assert facts.extract_fact_tokens("영하 12도 이하") == facts.extract_fact_tokens("아침 최저 -12℃ 이하")
    v = facts.fact_violations("아침 최저기온 -12℃ 이하", "아침 최저기온 12도 이하")
    joined = " ".join(v)
    assert "12도" in joined and "영하 12도" in joined
    assert facts.sign_hints("영하 12도", [("deg", 12)]) == ["12도 → 원본은 영하 12도(-12도), 부호·조건어를 빼지 말고 그대로"]


def test_role_rotation_env_override(monkeypatch):
    monkeypatch.setenv("AUTOIMPROVE_ROLE_ROTATION", "gemini,openrouter")
    assert ai.role_assignment(1, ["gemini", "exaone", "openrouter"]) == ("gemini", "openrouter")
    assert config.role_rotation() == ("gemini", "openrouter")
