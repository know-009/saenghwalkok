"""생콕(@saengkok) 쇼츠 자동 파이프라인(scripts/shorts) 회귀 테스트 — 네트워크 호출 0."""
from __future__ import annotations

import base64
import json
import re
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from shorts import caption_lines, comments, config, hooks, pending as shorts_pending, posts, render, script_gen, silence, speech, state as shorts_state, svg_raster, tts, verify, whisper, youtube
from shorts import pipeline

ROOT = config.ROOT
REPO_DIAGRAM = ROOT / "assets" / "images" / "posts" / "hometown-love-donation-2026-guide" / "diagram-1.svg"


def _raw_script(n_cuts: int = 5) -> dict:
    # cuts[0] 은 0~3초 훅(첫 문장 점수 통과) · 배너는 제목과 같은 숫자를 반복하지 않는 보완 훅
    cuts = [{
        "tts_text": "12월 31일 지나면 1만 원 못 받습니다. 아직도 안 챙기셨나요?",
        "steps": [{"lines": ["12월 31일 마감", "1만 원 못 받으면 손해"],
                   "cue": "12월 31일", "hl": ["1만 원", "없는단어"]}],
        "chip": "배지 1", "chip_color": "red", "image": "cover",
    }]
    for i in range(1, n_cuts):
        k = i + 1
        cuts.append({
            "tts_text": f"테스트 {k}번째 문장입니다. 숫자 {k}만 원을 확인하세요.",
            "steps": [{"lines": [f"테스트 {k}번째 문장", f"숫자 {k}만 원"],
                       "cue": f"테스트 {k}번째", "hl": [f"{k}만 원", "없는단어"]}],
            "chip": f"배지 {k}", "chip_color": "red" if i % 2 == 0 else "unknown",
            "image": "photo-1",
        })
    return {
        "youtube_title": "고향사랑기부제 10만 원 내면 13만 원 돌려받는 법",
        "description_lines": ["요약 1", "요약 2"],
        "hashtags": ["#테스트", "태그 둘"],
        "top_pill": "생활콕 · 핵심 3분 정리",
        "banner": "12/31 마감! 놓치면 손해",
        "cuts": cuts,
    }


def _fake_post(**over) -> dict:
    post = {
        "slug": "demo", "section": "subsidy", "title": "데모 글 제목",
        "description": "데모 글 설명", "summary": ["요약 가", "요약 나"], "date": "2026-12-27",
        "url": "https://koktip.com/subsidy/demo/", "body_text": "본문", "tables": [],
        "images": {"cover": "/x/cover.jpg", "photo-1": "/x/photo-1.jpg", "photo-2": None, "diagram": None},
        "image_notes": {"cover": "대표 사진"}, "diagram_is_table": False, "diagram_viewbox": (400.0, 0.0),
    }
    post.update(over)
    return post


# ---------------------------------------------------------------- 대본 검증
def test_validate_script_appends_outro_cta():
    script, errors = script_gen.validate_script(_raw_script(5), _fake_post())
    assert errors == []
    assert len(script["cuts"]) == 6
    last = script["cuts"][-1]
    assert last["id"] == "s6_outro" and last["role"] == "outro" and last["image"] == "outro"
    assert "구독과 좋아요 부탁드려요" in last["tts_text"]
    assert any("구독과 좋아요 부탁드려요!" in ln for st in last["steps"] for ln in st["lines"])
    assert last["steps"][0]["cue"] in last["tts_text"] and last["steps"][1]["cue"] in last["tts_text"]
    first = script["cuts"][0]
    assert first["id"] == "s1_hook" and first["role"] == "hook"
    assert first["chip_color"] == "red" and script["cuts"][1]["chip_color"] == "blue"   # 모르는 색 → 기본 blue
    assert first["steps"][0]["hl"] == ["1만 원"]                                         # 없는 강조어는 제거


def test_validate_script_rejects_too_few_cuts():
    script, errors = script_gen.validate_script(_raw_script(3), _fake_post())
    assert script is None
    assert any("최소" in e for e in errors)


def test_validate_script_rejects_long_caption_line():
    raw = _raw_script(5)
    raw["cuts"][0]["steps"][0]["lines"] = ["가" * 25]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("너무 김" in e for e in errors)


def test_validate_script_strips_llm_outro_cut():
    raw = _raw_script(6)
    raw["cuts"].append({"tts_text": "구독과 좋아요 부탁드려요!",
                        "steps": [{"lines": ["구독과 좋아요"], "cue": "구독과 좋아요"}]})
    assert len(raw["cuts"]) == 7
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert len(script["cuts"]) == 7                        # 본문 6 + 코드 아웃트로 1
    assert script["cuts"][-1]["role"] == "outro"
    assert sum(1 for c in script["cuts"] if c["role"] == "outro") == 1


def test_validate_script_diagram_highlight_rows():
    raw = _raw_script(5)
    raw["cuts"][2]["image"] = "diagram"
    raw["cuts"][2]["highlight_rows"] = [0, 1, "x", 99]
    post = _fake_post(images={"cover": "/x/cover.jpg", "photo-1": "/x/photo-1.jpg", "photo-2": None,
                              "diagram": "/x/diagram-1.svg"}, diagram_is_table=True)
    script, errors = script_gen.validate_script(raw, post)
    assert errors == []
    c = script["cuts"][2]
    assert c["image"] == "diagram" and c["highlight_rows"] == [0, 1]


def test_title_issues_rejects_admin_jargon_and_ambiguous_shorthand():
    # 2026-12-27 2호 제목('부탄가스 면제 연장') 지적 반영 — 행정 용어 직역·축약은 재생성
    bad = script_gen.title_issues("2027년 정부 정책 3가지! 부탄가스 면제 연장과 세금 혜택 #Shorts")
    assert any("축약(면제 연장)" in e for e in bad)
    both = script_gen.title_issues("부탄가스 판매부과금 면제 연장 #Shorts")
    assert any("판매부과금" in e for e in both) and any("축약(면제 연장)" in e for e in both)
    assert script_gen.title_issues("서귀포 특별재난지역 국세 납부 연장 안내")
    assert script_gen.title_issues("짧은 제목")                       # 15자 미만
    assert script_gen.title_issues("가" * 61)                        # 60자 초과
    good = "우박 피해 세금 2년 연장! 부탄가스 값 부담 덜어주는 정책 3가지 #Shorts"
    assert script_gen.title_issues(good) == []
    assert script_gen.title_issues("12월 31일 마감! 고향사랑기부제 10만 원 내면 13만 원 돌려받는 법 #Shorts") == []


def test_banner_issues_flags_jargon_and_length():
    assert script_gen.banner_issues("부탄가스 판매부과금 면제 2월까지 연장")
    assert script_gen.banner_issues("우박 피해 세금 면제 연장")
    assert script_gen.banner_issues("가" * 27)
    assert script_gen.banner_issues("12/31 마감 · 10만 원 → 13만 원") == []
    assert script_gen.banner_issues("우박 피해 세금 2년, 놓치면 손해") == []


def test_banner_issues_rejects_dry_report_endings():
    # 2026-12-27 근 님 지적: 노란 메인 배너가 보도자료 요약처럼 건조하게 끝나면 반려·재생성
    for bad in ("부탄가스 면제 2월까지 연장", "2027년 정책 브리핑", "신규 제도 안내",
                "2027년 정책 요약", "신규 대책 발표", "12월 정책 소식", "신규 혜택 공지"):
        issues = script_gen.banner_issues(bad)
        assert any("건조한 명사형" in e for e in issues), bad


def test_banner_issues_accepts_hook_examples():
    for good in config.BANNER_GOOD_EXAMPLES:
        assert script_gen.banner_issues(good) == [], good


def test_banner_issues_requires_hook_signal_and_min_length():
    issues = script_gen.banner_issues("철도 작업 안전 시스템 구축")
    assert any("시선을 끄는 요소" in e for e in issues)
    assert any("너무 짧음" in e for e in script_gen.banner_issues("10만 원"))
    # '총정리'는 훅으로 통하는 말이라 건조한 '정리' 끝맺음으로 보지 않는다
    assert script_gen.banner_issues("연말정산 놓치면 손해 총정리") == []


def test_validate_script_retries_on_dry_banner():
    raw = _raw_script(5)
    raw["banner"] = "부탄가스 면제 2월까지 연장"
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any(e.startswith("banner") and "건조한 명사형" in e for e in errors)


def test_validate_script_retries_on_awkward_title_and_banner():
    raw = _raw_script(5)
    raw["youtube_title"] = "2027년 정부 정책 3가지! 부탄가스 면제 연장과 세금 혜택"
    raw["banner"] = "부탄가스 판매부과금 면제 2월까지 연장"
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("축약(면제 연장)" in e for e in errors)
    assert any(e.startswith("banner") and "판매부과금" in e for e in errors)

    raw = _raw_script(5)
    raw["youtube_title"] = "우박 피해 세금 2년 연장! 부탄가스 값 부담 덜어주는 정책 3가지"
    raw["banner"] = "놓치면 그냥 손해! 지금 확인"
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [] and script["youtube_title"] == raw["youtube_title"]
    assert script["banner"] == "놓치면 그냥 손해! 지금 확인"


def test_validate_script_requires_title_and_banner():
    raw = _raw_script(5)
    raw.pop("youtube_title")
    raw.pop("banner")
    script, errors = script_gen.validate_script(raw, _fake_post(title="2026년 12월 27일 정부 정책 소식 — 서귀포 우박 피해 세금 연장"))
    assert script is None
    assert any("youtube_title 없음" in e for e in errors)
    assert any("banner 없음" in e for e in errors)


def test_build_prompt_has_plain_language_title_rules():
    prompt = script_gen.build_prompt(_fake_post())
    assert "초등학생도 바로 이해하는 일상어" in prompt
    assert "부탄가스 면제 연장" in prompt and "부탄가스 값 부담 덜어" in prompt
    assert "판매부과금" in prompt and "15~60자" in prompt


def test_build_prompt_has_banner_hook_rules():
    prompt = script_gen.build_prompt(_fake_post())
    assert "0.5초" in prompt and "8~20자" in prompt
    assert "건조한 행정 명사형 끝맺음 금지" in prompt
    for good in config.BANNER_GOOD_EXAMPLES:
        assert good in prompt
    for bad in config.BANNER_BAD_EXAMPLES:
        assert bad in prompt


# ---------------------------------------------------------------- 훅 품질 검증 (yt-script 번안)
def test_hook_score_accepts_good_korean_hooks():
    for good in config.HOOK_GOOD_EXAMPLES:
        sc = hooks.score_hook(good)
        assert sc["verdict"] >= config.HOOK_MIN_VERDICT, (good, sc)
        assert sc["band"] in ("WORKABLE", "STRONG")
        assert sc["formula"] != "미분류"
        assert hooks.hook_issues(good) == [], good
    # 훅 공식 예시도 스스로 통과한다(프롬프트에 예시로 나가는 문장)
    for f in hooks.HOOK_FORMULAS:
        assert hooks.hook_issues(f["example"]) == [], f


def test_hook_score_uses_weakest_link():
    # 네 요소가 강해도 하나(손실·이득)가 죽으면 점수가 깎인다 — hookscore.py 의 min 가중
    flat = hooks.score_hook("정부가 새로운 정책을 발표했습니다.")
    assert flat["verdict"] < config.HOOK_MIN_VERDICT and flat["band"] == "WEAK"
    assert flat["weakest"] in flat["properties"]
    strong = hooks.score_hook("고향사랑기부제 10만 원 내면 13만 원 돌려받는 거 아셨어요?")
    assert strong["verdict"] > flat["verdict"]
    assert [k for k, _ in hooks._PROPS] == ["specificity", "address", "stakes", "curiosity", "brevity"]


def test_hook_issues_rejects_flat_and_greeting_hooks():
    for bad in config.HOOK_BAD_EXAMPLES:
        issues = hooks.hook_issues(bad)
        assert issues, bad
        assert any(("훅 점수 미달" in e) or ("인사" in e) for e in issues)
    assert any("인사" in e for e in hooks.hook_issues("안녕하세요, 생활콕입니다."))
    # 첫 문장(0~3초 훅)만 본다
    assert hooks.first_sentence("12월 31일 지나면 1만 원 못 받습니다. 아직도 안 챙기셨나요?") == "12월 31일 지나면 1만 원 못 받습니다."
    assert hooks.hook_issues("12월 31일 지나면 1만 원 못 받습니다. 참고하세요.") == []


def test_validate_script_retries_on_flat_hook_and_records_hook_check():
    raw = _raw_script(5)
    raw["cuts"][0]["tts_text"] = "이번 영상에서는 고향사랑기부제에 대해 알아보겠습니다."
    raw["cuts"][0]["steps"] = [{"lines": ["고향사랑기부제"], "cue": "고향사랑기부제", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("훅" in e for e in errors)

    script, errors = script_gen.validate_script(_raw_script(5), _fake_post())
    assert errors == []
    hc = script["hook_check"]
    assert hc["verdict"] >= config.HOOK_MIN_VERDICT and hc["formula"] == "기한·마감"
    assert hc["text"] == "12월 31일 지나면 1만 원 못 받습니다."


# ---------------------------------------------------------------- 제목 ↔ 노란 배너 한 쌍 (yt-package 번안)
def test_hook_issues_message_includes_five_element_scores():
    # 재요청 때 LLM 이 약한 요소를 바로 고칠 수 있게 5요소 점수를 오류 메시지에 함께 알려 준다
    issues = hooks.hook_issues("아직도 상품권 그냥 쓰고 계신가요?")
    msg = " ".join(issues)
    assert "훅 점수 미달" in msg
    assert "구체성" in msg and "지목" in msg and "손익" in msg and "궁금" in msg and "짧음" in msg


def test_pairing_issues_rejects_copypaste_title_and_banner():
    # 2026-12-29 현실화: 제목·배너가 판박이 복붙 수준(정규화 문자열 완전 일치 또는 문장 유사도 0.78 이상)일 때만 반려
    title = "2027년 국민연금 10% 인상! 내 월급에서 빠져나갈 돈과 예상 수령액"
    exact = script_gen.pairing_issues(title, title)
    assert any("복붙" in e for e in exact)
    # 띄어쓰기·문장부호만 다르게 베낀 것도 '정규화 문자열 완전 일치'로 반려
    punct = script_gen.pairing_issues("12월 31일 마감! 연말정산 900만 원 챙겨서 148만 원 받는 법",
                                      "12월31일 마감 연말정산 900만원 챙겨서 148만원 받는 법")
    assert any("복붙" in e for e in punct) and any("완전 일치" in e for e in punct)
    # 문장 대부분이 같은 판박이(유사도 0.78 이상)
    near = script_gen.pairing_issues("2027년 국민연금 보험료 10% 인상! 내 월급에서 빠져나갈 돈",
                                     "2027년 국민연금 보험료 10% 인상! 월급에서 빠져나갈 돈")
    assert any("복붙" in e or "유사도" in e for e in near)
    # 제목=검색·정보 요약, 배너=감정·이득·기한 훅으로 서로 다른 문장이면 통과
    assert script_gen.pairing_issues("고향사랑기부제 10만 원 내면 13만 원 돌려받는 법", "12/31 마감! 놓치면 손해") == []
    assert script_gen.pairing_issues("우박 피해 세금 2년 연장! 부탄가스 값 부담 덜어주는 정책 3가지",
                                     "놓치면 그냥 손해! 지금 확인") == []


def test_validate_script_retries_on_copy_pasted_title_banner():
    raw = _raw_script(5)
    raw["banner"] = raw["youtube_title"]        # 제목을 그대로 복붙 → 반려·재작성 유도
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("복붙" in e for e in errors)


def test_pairing_issues_allows_shared_keywords_and_numbers():
    # 2026-12-29 근 님 승인: "배너에 들어간 글자를 한 번 더 말해주면 기억하기 좋다"
    # → 핵심 키워드 3~4개가 겹쳐도 통과(예전엔 공유 단어 3개/숫자 2개만으로 반려해 글 5회 연속 탈락)
    yearend = script_gen.pairing_issues(
        "1월 중순 홈택스 간소화 개통! 연말정산 미리 준비할 3가지",
        "1월 중순 간소화 개통, 놓치면 손해!")
    assert yearend == []                       # 겹친 핵심어: 1월·중순·간소화·개통 (4개)
    assert script_gen.pairing_issues("2026 연말정산 부모님·배우자 공제 조건",
                                     "부모님 배우자 공제 꿀팁") == []          # 핵심어 3개
    assert script_gen.pairing_issues("정부 경제 정책 3가지 핵심만 정리했습니다",
                                     "경제 정책 3가지 놓치면 손해") == []
    assert script_gen.pairing_issues("한파 특보! 영하 12도 내려가면 수도관 동파 주의하세요",
                                     "영하 12도! 아직도 옷 얇게 입나요") == []
    assert script_gen.pairing_issues("신용카드 25% 문턱, 연말정산 준비하셨나요?",
                                     "25% 넘기면 유리한 카드") == []
    assert script_gen.pairing_issues("고향사랑기부제 10만 원 내면 13만 원 돌려받는 법",
                                     "10만 원 → 13만 원") == []        # 핵심 숫자 2개 겹쳐도 복붙이 아니면 허용


def test_validate_script_allows_title_banner_with_one_shared_number():
    raw = _raw_script(5)
    raw["youtube_title"] = "한파 특보! 영하 12도 내려가면 수도관 동파 주의하세요"
    raw["banner"] = "영하 12도! 아직도 옷 얇게 입나요"
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [] and script is not None
    assert script["banner"] == "영하 12도! 아직도 옷 얇게 입나요"


def test_validate_script_tts_text_spells_numbers_but_screen_keeps_digits():
    script, errors = script_gen.validate_script(_raw_script(5), _fake_post())
    assert errors == []
    hook = script["cuts"][0]
    # TTS 대본(tts_text)만 한글 수사 띄어 읽기 — cue 는 tts_text 안에 그대로 있는 구절
    assert hook["tts_text"] == "십이월 삼십일일 지나면 일만 원 못 받습니다. 아직도 안 챙기셨나요?"
    assert hook["steps"][0]["cue"] == "십이월 삼십일일"
    assert hook["steps"][0]["cue"] in hook["tts_text"]
    # 화면에 보이는 제목·배너·자막·chip 은 아라비아 숫자 그대로
    assert script["youtube_title"] == "고향사랑기부제 10만 원 내면 13만 원 돌려받는 법"
    assert script["banner"] == "12/31 마감! 놓치면 손해"
    assert hook["steps"][0]["lines"] == ["12월 31일 마감", "1만 원 못 받으면 손해"]
    assert hook["chip"] == "배지 1"
    assert script["cuts"][1]["tts_text"] == "테스트 두 번째 문장입니다. 숫자 이만 원을 확인하세요."
    assert script["cuts"][1]["tts_hint"] == "테스트 2번째 문장입니다. 숫자 2만 원을 확인하세요."   # Whisper 힌트는 숫자 원문
    assert hook["tts_hint"] == "12월 31일 지나면 1만 원 못 받습니다. 아직도 안 챙기셨나요?"
    assert script["cuts"][1]["steps"][0]["cue"] == "테스트 두 번째"
    assert script["cuts"][1]["steps"][0]["lines"] == ["테스트 2번째 문장", "숫자 2만 원"]
    # 훅 점수는 숫자가 보이는 원문("12월 31일") 기준 그대로
    assert script["hook_check"]["text"] == "12월 31일 지나면 1만 원 못 받습니다."
    assert script["hook_check"]["verdict"] >= config.HOOK_MIN_VERDICT


def test_validate_script_tts_hint_digits_when_llm_writes_korean_numerals():
    # 2026-12-29 대책: LLM 이 한글 수사로 써도 코드가 숫자로 되돌린 뒤(tts_hint) 일관된 TTS 발음으로 다시 읽는다
    raw = _raw_script(5)
    raw["cuts"][1]["tts_text"] = "마이배민에서 십육 자리 번호를 넣으면 됩니다."
    raw["cuts"][1]["steps"] = [{"lines": ["16자리 번호 입력"], "cue": "마이배민에서", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert script["cuts"][1]["tts_hint"] == "마이배민에서 16 자리 번호를 넣으면 됩니다."        # Whisper 힌트는 숫자
    assert script["cuts"][1]["tts_text"] == "마이배민에서 열여섯 자리 번호를 넣으면 됩니다."   # 코드가 만든 일관된 TTS 발음


def test_speech_normalizes_year_and_three_years_consistently():
    # 2026-12-29 실사고: "이십이십칠년"→47년으로 읽혀 98.7% 일치였는데 탈락, "삼 년간" vs "3년간" 정규화 차이
    assert speech.hangul_to_digits("이천이십칠년 1월 1일부터") == "2027년 1월 1일부터"
    assert speech.hangul_to_digits("삼 년간 보험료를") == "3 년간 보험료를"
    assert (verify.norm_text("삼 년간") == verify.norm_text("삼년간")
            == verify.norm_text("3 년간") == verify.norm_text("3년간") == "3년간")
    assert verify.norm_text("삼개월간") == verify.norm_text("3개월간") == "3개월간"
    assert verify.norm_text("이천이십칠년") == verify.norm_text("2027년") == "2027년"
    # 낱말을 숫자로 잘못 바꾸지 않는다("이번"→2번, "조건"→1조건, "구조"→9조, "조사"→1조4, "사회"→4회)
    assert speech.canonical_numbers("이번") == "이번" and speech.canonical_numbers("조건") == "조건"
    assert speech.canonical_numbers("구조") == "구조" and speech.canonical_numbers("조사") == "조사"
    assert speech.hangul_to_digits("사랑과 사회 구조 조사 이번 조건") == "사랑과 사회 구조 조사 이번 조건"
    # 엉터리 한글 수사는 47년으로 읽지 않고 게이트에서 잡는다
    assert speech.canonical_numbers("이십이십칠년") == "이십이십칠년"
    bad = speech.hangul_numeral_issues("이십이십칠년 일월 일일부터")
    assert len(bad) == 1 and "이십이십칠년" in bad[0] and "아라비아 숫자" in bad[0]
    assert speech.hangul_numeral_issues("2027년 1월 1일부터 10% 오릅니다") == []
    # 2026-12-29 issue-brief 대본(98.7% 일치로 탈락했음)이 이제 컷 단위까지 100% 일치한다
    texts = ["이천이십칠년 일월 일일부터 국민연금 보험료율이 십 퍼센트로 오르는 거 아셨나요?",
             "삼 년간 보험료를 미납하면 복리 효과가 사라져 장기적으로 손실을 보게 됩니다.",
             "이천이십칠년 국민연금 납부 및 가입 상태 확인 체크리스트를 확인해 보세요."]
    aligned = [speech.speech_text(speech.hangul_to_digits(t)) for t in texts]
    whisper = ("2027년 1월 1일부터 국민연금 보험료율이 10 퍼센트로 오르는 거 아셨나요? "
               "3 년간 보험료를 미납하면 복리 효과가 사라져 장기적으로 손실을 보게 됩니다. "
               "2027년 국민연금 납부 및 가입 상태 확인 체크리스트를 확인해 보세요.")
    ok = verify.alignment_check(aligned, whisper)
    assert ok["pass"] is True and ok["similarity"] == 1.0 and ok["omitted_chars"] == 0
    assert all(c["found_in_transcript"] for c in ok["cuts"])


def test_validate_script_rejects_malformed_hangul_numeral():
    raw = _raw_script(5)
    raw["cuts"][1]["tts_text"] = "이십이십칠년 일월 일일부터 국민연금 보험료가 오릅니다."
    raw["cuts"][1]["steps"] = [{"lines": ["2027년 1월부터 인상"], "cue": "이십이십칠년", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("한글 수사" in e and "이십이십칠년" in e for e in errors)


def test_validate_script_converts_llm_hangul_numerals_to_digits():
    raw = _raw_script(5)
    raw["cuts"][1]["tts_text"] = "삼 년간 보험료를 미납하면 손실이 생깁니다."
    raw["cuts"][1]["steps"] = [{"lines": ["3년간 미납하면 손실"], "cue": "삼 년간", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert script["cuts"][1]["tts_hint"] == "3 년간 보험료를 미납하면 손실이 생깁니다."
    assert script["cuts"][1]["tts_text"] == "삼년간 보험료를 미납하면 손실이 생깁니다."


def test_validate_script_enforces_total_tts_length_limit():
    # 2026-12-29 실사고: 376~388자 대본에서 Gemini TTS 가 중간 문단 120~140자를 빼먹음 → 전체 300자 상한 고정
    assert config.MAX_SCRIPT_TTS_CHARS == 300
    raw = _raw_script(5)
    # 레퍼런스 대본 총 길이 220자(본문 163 + 아웃트로 57) → 300자까지 80자를 본문 4컷에 20자씩 채운다
    for i in range(1, 5):
        raw["cuts"][i]["tts_text"] = raw["cuts"][i]["tts_text"] + " " + "가" * 19
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [] and sum(len(c["tts_text"]) for c in script["cuts"]) == 300
    # 한 글자만 더 넘어도 반려된다
    raw["cuts"][4]["tts_text"] = raw["cuts"][4]["tts_text"] + "나"
    script2, errors2 = script_gen.validate_script(raw, _fake_post())
    assert script2 is None
    assert any("길이가 너무 김" in e and "300" in e for e in errors2)


def test_build_prompt_requires_digits_only_and_300_limit():
    prompt = script_gen.build_prompt(_fake_post())
    assert "아라비아 숫자" in prompt and "3년간" in prompt and "10%" in prompt
    assert "한글로 숫자를 풀어 쓰지 마세요" in prompt and "이십이십칠년" in prompt
    assert "300" in prompt and "300자" in prompt and "전체 분량 상한" in prompt


def test_title_issues_mobile_cutoff():
    # 모바일 잘림선(40자)을 넘으면서 앞 40자에 숫자·기한이 없으면 반려
    long_no_num = "가나다라마바사아자차카타파하" * 3 + "가나다라마바사아자차"
    assert config.TITLE_MOBILE_CHARS < len(long_no_num) <= config.TITLE_MAX_CHARS
    assert any("모바일" in e for e in script_gen.title_issues(long_no_num))
    # 이미 올라간 두 제목(41자)은 앞 40자 안에 숫자가 다 있어 통과
    assert script_gen.title_issues("12월 31일 마감! 고향사랑기부제 10만 원 내면 13만 원 돌려받는 법") == []
    assert script_gen.title_issues("서귀포 우박 피해 세금 2년 연장! 부탄가스 값 부담 덜어주는 정책 3가지") == []


def test_banner_issues_flags_mobile_overflow():
    wide = "가 나 다 라 마 바 사 아 자 차 카 타 파 하 가 나 다 라 마 바 사 아 자 차 파 하"
    assert script_gen._nospace_len(wide) == config.MAX_BANNER_CHARS
    assert any("잘림" in e for e in script_gen.banner_issues(wide))
    assert not any("잘림" in e for e in script_gen.banner_issues("12/31 마감 · 10만 원 → 13만 원"))


def test_build_prompt_has_hook_formula_and_pair_rules():
    prompt = script_gen.build_prompt(_fake_post())
    assert "0~3초" in prompt and "훅 공식" in prompt
    for f in hooks.HOOK_FORMULAS:
        assert f["name"] in prompt and f["example"] in prompt
    for good in config.HOOK_GOOD_EXAMPLES:
        assert good in prompt
    for bad in config.HOOK_BAD_EXAMPLES:
        assert bad in prompt
    # 2026-12-29 현실화: 핵심 키워드 겹침은 기억에 도움 → 허용, 판박이 복붙만 반려
    assert "핵심 키워드" in prompt and "판박이 복붙" in prompt
    assert "검색 스니펫" in prompt and "모바일 피드 잘림선" in prompt


def test_description_above_fold_link_and_two_line_summary():
    raw = _raw_script(5)
    raw["description_lines"] = ["요약 1", "요약 2", "요약 3"]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert script["description_lines"] == ["요약 1", "요약 2"]       # 첫 두 줄만(검색 스니펫)
    desc = script_gen.build_description(script, _fake_post())
    blocks = desc.split("\n\n")
    assert blocks[0] == "· 요약 1\n· 요약 2"
    assert blocks[1].startswith("자세한 내용") and "https://koktip.com/subsidy/demo/" in blocks[1]   # 링크가 접기 전 위쪽
    assert script["comment_text"] in desc
    assert desc.index("https://koktip.com") < desc.index(script["comment_text"])


def test_build_tags_puts_topic_first_without_duplicates():
    script = {"topic": "연말정산", "hashtags": ["#연말정산", "#세금", "#13월의월급"], "comment_text": "x"}
    tags = script_gen.build_tags(script)
    assert tags[0] == "연말정산" and tags.count("연말정산") == 1
    assert "세금" in tags and "생활콕" in tags and "Shorts" in tags
    assert len(tags) <= config.YT_MAX_TAGS


def test_finalize_title_and_description():
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
    title = script_gen.finalize_title("고향사랑기부제 10만 원 → 13만 원", _fake_post())
    assert title.endswith("#Shorts") and len(title) <= 100
    long_title = script_gen.finalize_title("가" * 150, _fake_post())
    assert len(long_title) <= 100 and long_title.endswith("#Shorts")
    desc = script_gen.build_description(script, _fake_post())
    assert "https://koktip.com/subsidy/demo/" in desc
    assert "#생활콕" in desc and "#생콕" in desc and "#Shorts" in desc
    assert "· 요약 1" in desc
    assert script["comment_text"] in desc and comments.GUIDE_LINE in desc   # 첫 고정 댓글 문구가 설명란에도 반영
    tags = script_gen.build_tags(script)
    assert "생활콕" in tags and "Shorts" in tags


# ---------------------------------------------------------------- 첫 고정 댓글 (5가지 스타일 로테이션)
def test_comment_rotation_styles():
    post = _fake_post(slug="demo", title="고향사랑기부제 10만원 내고 13만원 환급…12월 31일 전 신청 방법")
    script = {"topic": "고향사랑기부제", "hashtags": ["#고향사랑기부제"],
              "comment_options": ["10만 원만 내기", "20만 원까지 내기"]}
    seen = []
    for i, style in enumerate(comments.COMMENT_STYLES):
        c = comments.build_comment(post, script, i)
        assert c["style"] == style
        lines = c["text"].split("\n")
        assert len(lines) == 2 and lines[0] == comments.GUIDE_LINE      # 2줄 이내, 첫 줄 안내 고정
        assert "생활콕" in lines[0] and "채널 프로필 링크" in lines[0]
        assert len(lines[1]) <= comments.MAX_LINE_CHARS
        assert ("고향사랑기부제" in lines[1]) or ("10만 원만 내기" in lines[1])
        seen.append(c["text"])
    assert len(set(seen)) == len(comments.COMMENT_STYLES)
    assert len(comments.COMMENT_STYLES) >= 5
    # 5개를 돌면 처음 스타일로 돌아온다
    assert comments.build_comment(post, script, 5)["style"] == comments.COMMENT_STYLES[0]
    # 선택형(A vs B)은 대본의 선택지를 그대로 쓴다
    assert "10만 원만 내기 vs 20만 원까지 내기" in comments.build_comment(post, script, 3)["text"]


def test_comment_fallbacks_without_llm_fields():
    post = _fake_post(slug="x", title="연말정산 13월의 월급 받는 법")
    c = comments.build_comment(post, {}, 3)     # topic·options 없음
    assert c["topic"] and "연말정산" in c["text"]
    assert len(c["text"].split("\n")) == 2
    assert comments.normalize_comment_options(["같은 선택", "같은 선택"], "주제")[0] != comments.normalize_comment_options(["같은 선택", "같은 선택"], "주제")[1]


def test_validate_script_sets_comment_fields():
    raw = _raw_script(5)
    raw["topic"] = "고향사랑기부제"
    raw["comment_options"] = ["10만 원만 내기", "20만 원까지 내기"]
    script, errors = script_gen.validate_script(raw, _fake_post(), comment_style_index=2)
    assert errors == []
    assert script["comment_style"] == comments.COMMENT_STYLES[2]
    assert script["comment_text"] == script["comment"]["text"]
    assert script["comment_text"].startswith(comments.GUIDE_LINE + "\n")
    assert "고향사랑기부제" in script["comment_text"]
    assert script["comment_options"] == ["10만 원만 내기", "20만 원까지 내기"]


def test_extract_json_handles_fences():
    raw = script_gen.extract_json('```json\n{"a": 1}\n```')
    assert raw == {"a": 1}
    assert script_gen.extract_json("no json") is None


# ---------------------------------------------------------------- Whisper 생략 검증
def test_alignment_check_pass_and_fail():
    texts = ["12월 31일 전 10만 원 내면 13만 원", "아직도 안 챙기셨나요?"]
    ok = verify.alignment_check(texts, "12월 31일 전 10만 원 내면 13만 원 아직도 안 챙기셨나요?")
    assert ok["pass"] is True and ok["similarity"] == 1.0 and ok["omitted_count"] == 0
    bad = verify.alignment_check(texts, "12월 31일 전 10만 원 내면 아직도 안 챙기셨나요?")
    assert bad["pass"] is False and bad["omitted_chars"] > 0
    assert bad["cuts"][0]["found_in_transcript"] is False


def test_verify_norm_matches_digits_and_korean_numbers():
    # 대본이 한글 수사("구백만 원")여도 Whisper 가 숫자("900만 원")로 전사하면 같은 문자열로 비교된다
    assert verify.norm_text("구백만 원") == verify.norm_text("900만 원") == verify.norm_text("9,000,000원")
    assert verify.norm_text("십사 퍼센트") == verify.norm_text("14%")
    assert verify.norm_text("십이월 삼십일일") == verify.norm_text("12월 31일")
    # Whisper 가 고유어 수사로 전사해도("열여섯자리") 대본("열여섯 자리")과 같게 본다
    assert verify.norm_text("열여섯 자리") == verify.norm_text("16자리") == verify.norm_text("열여섯자리")
    ok = verify.alignment_check(["구백만 원을 채워보세요.", "십사 퍼센트 오릅니다."],
                                "900만 원을 채워보세요. 14% 오릅니다.")
    assert ok["pass"] is True and ok["similarity"] == 1.0 and ok["omitted_chars"] == 0
    ok2 = verify.alignment_check(["14% 오릅니다."], "십사 퍼센트 오릅니다.")
    assert ok2["pass"] is True
    bad = verify.alignment_check(["구백만 원을 채워보세요."], "900만 원 채워보세요.")  # '을' 누락
    assert bad["pass"] is False and bad["omitted_chars"] > 0


def test_verify_cut_spans_and_cue_accept_digit_transcript_for_korean_script():
    words = [
        {"word": "12월", "start": 0.0, "end": 0.4}, {"word": "31일", "start": 0.4, "end": 0.8},
        {"word": "지나면", "start": 0.8, "end": 1.2}, {"word": "900만", "start": 1.4, "end": 1.9},
        {"word": "원을", "start": 1.9, "end": 2.2}, {"word": "채워보세요.", "start": 2.2, "end": 2.8},
    ]
    spans = verify.cut_spans(["십이월 삼십일일 지나면", "구백만 원을 채워보세요."], words,
                             log=lambda *a, **k: None)
    assert spans[0]["start"] == 0.0 and spans[0]["end"] == 1.2
    assert spans[1]["start"] == 1.4 and spans[1]["end"] == 2.8
    stream, wspans = verify._word_stream(words)
    ws, _cur = verify._find_word_start("구백만 원", words, stream, wspans, 0, len(stream))
    assert ws == 1.4


# ---------------------------------------------------------------- TTS 발음 숫자 한글 띄어 읽기
def test_speech_number_korean_reading_examples():
    assert speech.sino_korean(14) == "십사" and speech.sino_korean(9000000) == "구백만"
    assert speech.sino_korean(1485000) == "백사십팔만오천" and speech.sino_korean(2026) == "이천이십육"
    assert [speech.native_korean(n) for n in (1, 2, 3, 10, 20, 21)] == ["한", "두", "세", "열", "스무", "스물한"]
    assert speech.speech_text("14%") == "십사 퍼센트"
    assert speech.speech_text("12도") == "십이 도"
    assert speech.speech_text("900만 원") == "구백만 원"
    assert speech.speech_text("900만원") == "구백만 원"
    assert speech.speech_text("12월 31일 마감") == "십이월 삼십일일 마감"
    assert speech.speech_text("최대 148만 5,000원") == "최대 백사십팔만 오천 원"
    assert speech.speech_text("16.5% 인상") == "십육점오 퍼센트 인상"
    assert speech.speech_text("3가지 혜택, 3개월, 2시간") == "세 가지 혜택, 삼 개월, 두 시간"
    assert speech.speech_text("16자리 번호") == "열여섯 자리 번호"      # Whisper 가 고유어로 전사하는 단위
    assert speech.speech_text("3종 세트") == "세 종 세트"
    assert speech.speech_text("총급여 8,000만 원") == "총급여 팔천만 원"
    assert speech.speech_text("1억 2,000만 원") == "일억 이천만 원"
    assert speech.speech_text("소득세법 제59조") == "소득세법 제오십구조"        # 법 조항은 '조'를 배수로 읽지 않음
    out = speech.speech_text("2026년 12월 31일 14% 900만 원")
    assert not re.search(r"\d", out)
    # 멱등 — 이미 한글 수사면 그대로 둔다
    assert speech.speech_text(out) == out
    assert speech.speech_text(speech.speech_text("14% 12도 900만 원")) == speech.speech_text("14% 12도 900만 원")


def test_speech_canonical_numbers_unifies_digits_and_korean_numerals():
    canon = speech.canonical_numbers
    assert canon("네이버") == "네이버" and canon("한국") == "한국" and canon("세금") == "세금"
    assert canon("통영이랑 남해") == "통영이랑 남해"
    assert verify.norm_text("십육 자리") == verify.norm_text("열여섯 자리") == verify.norm_text("16자리") == verify.norm_text("십육자리") == verify.norm_text("열여섯자리")
    assert verify.norm_text("백사십팔만 오천 원") == verify.norm_text("148만 5,000원") == verify.norm_text("1,485,000원")
    assert verify.norm_text("일억 이천만 원") == verify.norm_text("1억 2,000만 원") == verify.norm_text("120,000,000원")
    assert verify.norm_text("십이월 삼십일일") == verify.norm_text("12월 31일") == verify.norm_text("십이월 31일")
    assert verify.norm_text("십삼일") != verify.norm_text("십일일")        # 13일과 11일을 뭉개지 않는다


# ---------------------------------------------------------------- 컷 분할 + 잘림 체크
def _write_tone_wav(path: Path, segments: list[tuple[float, float, float]], total: float, sr: int = 24000):
    x = np.zeros(int(total * sr), dtype=np.float32)
    for start, end, amp in segments:
        t = np.arange(int((end - start) * sr)) / sr
        x[int(start * sr):int(start * sr) + len(t)] = amp * np.sin(2 * np.pi * 440 * t)
    pcm = np.clip(np.round(x * 32767), -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _two_cuts():
    return [
        {"id": "s1_hook", "tts_text": "가나다라", "steps": [{"lines": ["가나다라"], "cue": "가나다라", "hl": []}]},
        {"id": "s2", "tts_text": "마바사아", "steps": [
            {"lines": ["마바사아", "다른줄"], "cue": "마바사아", "hl": ["마바"]},
            {"lines": ["세번째줄"], "cue": "", "hl": []}]},
    ]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 없음")
def test_split_cuts_pass_with_clean_silence(tmp_path):
    wav = tmp_path / "full.wav"
    _write_tone_wav(wav, [(0.0, 0.30, 0.3), (0.80, 1.10, 0.3)], total=1.8)
    whisper = {"model": "fake", "text": "가나다라 마바사아", "words": [
        {"word": "가나다라", "start": 0.02, "end": 0.28},
        {"word": "마바사아", "start": 0.82, "end": 1.08}]}
    meta, report = verify.split_cuts(wav, whisper, _two_cuts(), tmp_path / "audio", log=lambda *a, **k: None)
    assert report["all_pass"] is True and report["all_tail_pass"] and report["all_head_pass"]
    assert [s["id"] for s in meta["scenes"]] == ["s1_hook", "s2"]
    for sc in meta["scenes"]:
        assert (tmp_path / "audio" / f"{sc['id']}.wav").is_file()
        assert sc["duration"] > 0.3
        assert len(sc["steps"]) >= 1 and sc["steps"][0]["start"] == 0.0
        assert sc["tail_0.15s_rms_dbfs"] <= config.CUT_CHECK_DB


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 없음")
def test_split_cuts_detects_clipped_tail(tmp_path):
    wav = tmp_path / "full.wav"
    # 두 번째 발화가 Whisper 단어 끝(1.08)보다 훨씬 길게(1.80까지) 이어져 끝이 잘린 상황
    _write_tone_wav(wav, [(0.0, 0.30, 0.3), (0.80, 1.80, 0.3)], total=1.8)
    whisper = {"model": "fake", "text": "가나다라 마바사아", "words": [
        {"word": "가나다라", "start": 0.02, "end": 0.28},
        {"word": "마바사아", "start": 0.82, "end": 1.08}]}
    _meta, report = verify.split_cuts(wav, whisper, _two_cuts(), tmp_path / "audio", log=lambda *a, **k: None)
    assert report["all_pass"] is False
    assert report["cut_checks"][1]["decay_pass"] is False      # 발화 끝까지 소리가 높게 이어짐 = 끝음절 잘림
    assert report["cut_checks"][1]["pass"] is False


def test_cut_spans_raises_when_text_missing():
    with pytest.raises(verify.VerifyError):
        verify.cut_spans(["전혀 다른 문장"], [{"word": "가나다", "start": 0.0, "end": 0.3}])


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 없음")
def test_split_uses_audio_silence_when_whisper_word_start_is_early(tmp_path):
    # 실측: Whisper 단어 시각이 실제 발화보다 0.5초 이르게 나와 단어 시각만으로 자르면 앞 컷 꼬리가 섞였다.
    wav = tmp_path / "full.wav"
    _write_tone_wav(wav, [(0.0, 0.30, 0.3), (0.80, 1.10, 0.3)], total=1.8)
    whisper = {"model": "fake", "text": "가나다라 마바사아", "words": [
        {"word": "가나다라", "start": 0.02, "end": 0.28},
        {"word": "마바사아", "start": 0.35, "end": 1.05}]}   # 시작 0.45초 이름
    _meta, report = verify.split_cuts(wav, whisper, _two_cuts(), tmp_path / "audio", log=lambda *a, **k: None)
    c1, c2 = report["cut_checks"]
    assert abs(c1["offset_1.0x"] - 0.30) <= 0.02
    assert abs(c2["onset_1.0x"] - 0.80) <= 0.02
    assert report["all_pass"] is True


# ---------------------------------------------------------------- SVG 도표 · 렌더
def test_svg_raster_and_table_bounds(tmp_path):
    if not REPO_DIAGRAM.is_file():
        pytest.skip("샘플 도표 없음")
    out = tmp_path / "diagram.png"
    w, h = svg_raster.rasterize_svg(REPO_DIAGRAM, out)
    assert out.is_file() and w >= 1200 and h >= 900
    img = Image.open(out).convert("RGB")
    assert img.size == (w, h)
    ex = img.getextrema()
    assert max(c[1] for c in ex) - min(c[0] for c in ex) > 100   # 흰 바탕 + 파랑 헤더 등 색 존재
    bounds = render.table_row_bounds(REPO_DIAGRAM)
    assert len(bounds) == 4
    assert all(b > a for a, b in bounds)


def test_make_diagram_images_highlight(tmp_path):
    if not REPO_DIAGRAM.is_file():
        pytest.skip("샘플 도표 없음")
    post = _fake_post(images={"cover": None, "photo-1": None, "photo-2": None, "diagram": str(REPO_DIAGRAM)},
                      diagram_is_table=True, diagram_viewbox=(400.0, 324.0))
    m = render.make_diagram_images(post, tmp_path, [(), (0,)], log=lambda *a, **k: None)
    plain, hl = m[()], m[(0,)]
    assert plain.is_file() and hl.is_file()
    a = np.asarray(Image.open(plain).convert("RGB"), dtype=np.int16)
    b = np.asarray(Image.open(hl).convert("RGB"), dtype=np.int16)
    assert a.shape == b.shape and int(np.abs(a - b).sum()) > 0


def test_render_caption_and_base_layer():
    card = render.render_caption(["생활정보 빠르게 받고 싶다면", "구독과 좋아요 부탁드려요!"], ["구독과 좋아요"])
    assert card.width <= config.CAP_MAX_W + 96 + 2
    assert card.height > 80
    base = render.make_base("생활콕 · 핵심 3분 정리", "12/31 마감 · 10만 원 → 13만 원")
    assert base.size == (config.W, config.H)
    assert base.getpixel((5, 5)) == config.BLACK
    # 노란 배너 영역(y=250)에 노랑 픽셀이 실제로 그려져 있다
    row = [base.getpixel((x, 250)) for x in range(0, config.W, 8)]
    assert any(p == config.YELLOW for p in row)


# ---------------------------------------------------------------- 상태 · 선택
def test_state_counters_and_dedupe(tmp_path):
    st = shorts_state.default_state()
    key = shorts_state.upload_key("2026-12-27", "a")
    shorts_state.record_upload(st, "2026-12-27", "a", {"video_id": "v1"})
    assert shorts_state.is_uploaded(st, "2026-12-27", "a") and key in st["uploads"]
    shorts_state.record_failure(st, "2026-12-27", "b", "audio_verify_failed", {"at": "t"})
    assert shorts_state.is_failed(st, "2026-12-27", "b")
    shorts_state.record_upload(st, "2026-12-27", "b", {"video_id": "v2"})
    assert not shorts_state.is_failed(st, "2026-12-27", "b")     # 성공하면 실패 기록 제거
    assert shorts_state.bump_tts_call(st, "2026-12-27", "m1") == 1
    assert shorts_state.bump_tts_call(st, "2026-12-27", "m2") == 1
    assert shorts_state.tts_total(st, "2026-12-27") == 2
    p = tmp_path / "state.json"
    shorts_state.save_state(st, p)
    assert shorts_state.load_state(p)["uploads"][key]["video_id"] == "v1"


def _make_site(root: Path) -> None:
    (root / "data" / "daily_reports").mkdir(parents=True)
    report = {"date": "2026-12-27", "articles": [
        {"slug": "a", "section": "subsidy", "ok": True, "status": "published", "title": "A"},
        {"slug": "b", "section": "fortune", "ok": True, "status": "published", "title": "B"},
        {"slug": "c", "section": "trend", "ok": False, "status": "failed", "title": "C"},
    ]}
    (root / "data" / "daily_reports" / "2026-12-27.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    for sec, slug in (("subsidy", "a"), ("fortune", "b")):
        d = root / "content" / sec
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{slug}.md").write_text(
            f'---\ntitle: "{slug} 제목"\ndescription: "{slug} 설명"\ndate: 2026-12-27\n---\n\n## 본문\n내용\n',
            encoding="utf-8")
        im = root / "assets" / "images" / "posts" / slug
        im.mkdir(parents=True, exist_ok=True)
        (im / "cover.jpg").write_bytes(b"jpg")


def test_select_posts_priority_and_dedupe(tmp_path):
    _make_site(tmp_path)
    st = shorts_state.default_state()
    plans = posts.select_posts(tmp_path, "2026-12-27", 2, st)
    assert [p["slug"] for p in plans] == ["a", "b"]             # 정보 글이 운세보다 먼저, 실패 글 제외
    shorts_state.record_upload(st, "2026-12-27", "a", {"video_id": "v"})
    assert [p["slug"] for p in posts.select_posts(tmp_path, "2026-12-27", 1, st)] == ["b"]
    shorts_state.record_failure(st, "2026-12-27", "b", "audio_verify_failed")
    assert posts.select_posts(tmp_path, "2026-12-27", 1, st) == []
    assert [p["slug"] for p in posts.select_posts(tmp_path, "2026-12-27", 1, st, retry=True)] == ["b"]


def test_select_posts_includes_content_scanned_today(tmp_path):
    _make_site(tmp_path)
    # 발행 리포트가 오늘 여러 번 덮여도 content/ 의 date 로 오늘 글을 놓치지 않는다
    d = tmp_path / "content" / "trend"
    d.mkdir(parents=True)
    (d / "z.md").write_text('---\ntitle: "Z 제목"\ndescription: "설명"\ndate: 2026-12-27\n---\n\n## 본문\n내용\n',
                             encoding="utf-8")
    im = tmp_path / "assets" / "images" / "posts" / "z"
    im.mkdir(parents=True)
    (im / "cover.jpg").write_bytes(b"jpg")
    st = shorts_state.default_state()
    plans = posts.select_posts(tmp_path, "2026-12-27", 3, st)
    assert [p["slug"] for p in plans] == ["z", "a", "b"]          # trend > subsidy > fortune
    only = posts.select_posts(tmp_path, "2026-12-27", 5, st, slugs=["b", "z"])
    assert [p["slug"] for p in only] == ["b", "z"]                 # 명시한 순서 준중


def test_load_post_real_article():
    md = ROOT / "content" / "subsidy" / "hometown-love-donation-2026-guide.md"
    if not md.is_file():
        pytest.skip("샘플 글 없음")
    post = posts.load_post(ROOT, "subsidy", "hometown-love-donation-2026-guide")
    assert post["url"] == "https://koktip.com/subsidy/hometown-love-donation-2026-guide/"
    assert post["images"]["cover"] and post["images"]["diagram"]
    assert post["diagram_is_table"] is True
    assert len(post["tables"][0]["rows"]) == 4
    assert "고향사랑" in post["body_text"] and "![" not in post["body_text"]


# ---------------------------------------------------------------- 무료 TTS 폴백
def test_tts_fallback_on_quota(tmp_path, monkeypatch):
    st = shorts_state.default_state()
    calls = []

    def fake_call(text, *, model, **kw):
        calls.append(model)
        if model == config.TTS_MODELS[0]:
            raise tts.TTSQuotaError("HTTP 429: quota")
        return {"candidates": []}

    def fake_save(resp, out_wav, work_dir):
        Path(out_wav).write_bytes(b"RIFF")
        return {"mime": "audio/wav", "finish": "STOP", "duration": 1.0, "bytes": 4}

    monkeypatch.setattr(tts, "call_tts", fake_call)
    monkeypatch.setattr(tts, "save_response_wav", fake_save)
    info = tts.synthesize("테스트", work_dir=tmp_path, out_wav=tmp_path / "full.wav", state=st,
                          date="2026-12-27", log=lambda *a, **k: None)
    assert info["model"] == config.TTS_MODELS[1]
    assert calls == [config.TTS_MODELS[0], config.TTS_MODELS[1]]
    assert shorts_state.is_model_exhausted(st, "2026-12-27", config.TTS_MODELS[0])
    assert shorts_state.tts_count(st, "2026-12-27", config.TTS_MODELS[0]) == 1
    assert shorts_state.tts_count(st, "2026-12-27", config.TTS_MODELS[1]) == 1


def test_tts_soft_cap_blocks_further_calls(tmp_path):
    st = shorts_state.default_state()
    st["tts_calls"] = {"2026-12-27": {config.TTS_MODELS[0]: config.TTS_DAILY_SOFT_CAP}}
    with pytest.raises(tts.TTSQuotaError):
        tts.synthesize("테스트", work_dir=tmp_path, out_wav=tmp_path / "x.wav", state=st, date="2026-12-27",
                       log=lambda *a, **k: None)


# ---------------------------------------------------------------- YouTube 업로드
class _Resp:
    def __init__(self, body: bytes = b"{}", headers: dict | None = None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_youtube_resumable_upload_requests(tmp_path, monkeypatch):
    mp4 = tmp_path / "v.mp4"
    mp4.write_bytes(b"\x00\x01VIDEO" * 16)
    seen = []

    def fake_urlopen(req, timeout=60):
        seen.append(req)
        u = req.full_url
        if "uploadType=resumable" in u:
            return _Resp(b"", {"Location": "https://upload.example/session-1"})
        if u == "https://upload.example/session-1":
            return _Resp(json.dumps({"id": "vid123", "snippet": {"title": "T"},
                                     "status": {"privacyStatus": "public", "uploadStatus": "uploaded"}}).encode())
        if "/videos?" in u:
            return _Resp(json.dumps({"items": [{"id": "vid123", "snippet": {"title": "T", "channelTitle": "생콕"},
                                                "status": {"privacyStatus": "public", "uploadStatus": "processed"},
                                                "contentDetails": {"duration": "PT30S"}}]}).encode())
        raise AssertionError("unexpected url " + u)

    monkeypatch.setattr(youtube, "_urlopen", fake_urlopen)
    # access_token 을 직접 넘겨 OAuth 환경변수 없이도(CI 포함) 업로드 요청만 검증한다
    out = youtube.upload_video(mp4, title="제목 #Shorts", description="설명", tags=["생활콕"],
                               category_id="27", privacy="public", access_token="tok")
    assert out["video_id"] == "vid123" and out["url"] == "https://youtube.com/shorts/vid123"
    assert len(seen) == 2
    init, put = seen[0], seen[1]
    assert init.method == "POST" and "part=snippet,status" in init.full_url
    assert init.headers["X-upload-content-length"] == str(mp4.stat().st_size)
    assert init.headers["Authorization"] == "Bearer tok"
    meta = json.loads(init.data.decode())
    assert meta["snippet"]["title"] == "제목 #Shorts" and meta["snippet"]["categoryId"] == "27"
    assert meta["status"]["privacyStatus"] == "public" and meta["status"]["selfDeclaredMadeForKids"] is False
    assert put.method == "PUT" and put.data == mp4.read_bytes()
    item = youtube.wait_processed("vid123", "tok", timeout=1, interval=0.01)
    assert youtube.summarize_video(item)["upload_status"] == "processed"


def test_youtube_access_token_refresh(monkeypatch):
    monkeypatch.setenv("YT_SAENGBAEK_CLIENT_ID", "cid-test")
    monkeypatch.setenv("YT_SAENGBAEK_CLIENT_SECRET", "csec-test")
    monkeypatch.setenv("YT_SAENGBAEK_REFRESH_TOKEN", "rtok-test")
    seen = []

    def fake_urlopen(req, timeout=30):
        seen.append(req)
        return _Resp(json.dumps({"access_token": "tok2", "expires_in": 3599}).encode())

    monkeypatch.setattr(youtube, "_urlopen", fake_urlopen)
    tok = youtube.get_access_token()
    assert tok["access_token"] == "tok2"
    body = seen[0].data.decode()
    assert seen[0].full_url == config.YT_TOKEN_URL
    assert "grant_type=refresh_token" in body and "refresh_token=rtok-test" in body and "client_id=cid-test" in body


def test_youtube_post_comment_request(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=30):
        seen.append(req)
        return _Resp(json.dumps({"id": "comment-1"}).encode())

    monkeypatch.setattr(youtube, "_urlopen", fake_urlopen)
    res = youtube.post_comment("vid123", "안내\n질문", "tok")
    assert res["id"] == "comment-1"
    req = seen[0]
    assert req.method == "POST" and "/commentThreads?part=snippet" in req.full_url
    assert req.headers["Authorization"] == "Bearer tok"
    body = json.loads(req.data.decode())
    assert body["snippet"]["videoId"] == "vid123"
    assert body["snippet"]["topLevelComment"]["snippet"]["textOriginal"] == "안내\n질문"


def test_youtube_update_description_request(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=30):
        seen.append(req)
        if req.get_method() == "GET":
            return _Resp(json.dumps({"items": [{"id": "vid123", "snippet": {
                "title": "제목 #Shorts", "description": "옛 설명", "categoryId": "27", "tags": ["생활콕"]}}]}).encode())
        return _Resp(json.dumps({"id": "vid123", "snippet": {"description": "새 설명"}}).encode())

    monkeypatch.setattr(youtube, "_urlopen", fake_urlopen)
    youtube.update_video_description("vid123", "새 설명\n둘째 줄", "tok")
    put = seen[1]
    assert put.method == "PUT" and "/videos?part=snippet" in put.full_url
    body = json.loads(put.data.decode())
    assert body["id"] == "vid123"
    assert body["snippet"]["description"] == "새 설명\n둘째 줄"
    assert body["snippet"]["title"] == "제목 #Shorts" and body["snippet"]["categoryId"] == "27"
    assert body["snippet"]["tags"] == ["생활콕"]


def test_youtube_requires_env(monkeypatch):
    monkeypatch.delenv("YT_SAENGBAEK_CLIENT_ID", raising=False)
    monkeypatch.delenv("YT_SAENGBAEK_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("YT_SAENGBAEK_REFRESH_TOKEN", raising=False)
    with pytest.raises(youtube.YouTubeError):
        youtube.get_access_token()


# ---------------------------------------------------------------- 파이프라인(가짜 어댑터)
def test_pipeline_dry_run_with_fakes(tmp_path, monkeypatch):
    _make_site(tmp_path)
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
    script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}

    monkeypatch.setattr(pipeline.script_gen, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, script["_meta"]))

    def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 12.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)
    monkeypatch.setattr(pipeline.whisper, "transcribe_best",
                        lambda wav, prompt="", log=print, **kw: {"model": "fake", "text": "ok", "words": []})
    monkeypatch.setattr(pipeline.verify, "alignment_check",
                        lambda texts, got, **kw: {"pass": True, "similarity": 1.0, "omitted_count": 0,
                                                  "omitted_chars": 0, "omitted_rate": 0.0, "extra_count": 0,
                                                  "substituted_count": 0, "expected_chars": 10, "got_chars": 10,
                                                  "cuts": [{"found_in_transcript": True}] * len(texts),
                                                  "pass_omission_zero": True, "pass_similarity": True,
                                                  "whisper_raw": got})

    def fake_split(wav, wres, cuts, out_dir, log=print, **kw):
        scenes = [{"id": c["id"], "tts_text": c["tts_text"], "duration": 1.0, "wav": str(Path(out_dir) / f"{c['id']}.wav"),
                   "steps": [{"lines": st["lines"], "cue": st["cue"], "hl": st["hl"], "start": 0.0, "end": 1.0}
                             for st in c["steps"]]} for c in cuts]
        rep = {"cut_checks": [{"id": c["id"], "dur_1.2x": 1.0, "tail_0.15s_rms_dbfs": -70.0,
                               "head_0.15s_rms_dbfs": -70.0, "tail_pass": True, "head_pass": True} for c in cuts],
               "all_pass": True, "all_tail_pass": True, "all_head_pass": True}
        return {"atempo": 1.2, "scenes": scenes}, rep

    monkeypatch.setattr(pipeline.verify, "split_cuts", fake_split)
    monkeypatch.setattr(pipeline.render, "render_video",
                        lambda script, meta, post, out_mp4, work_dir, log=print: {
                            "mp4": str(out_mp4), "duration": 8.0, "bytes": 100, "width": 1080, "height": 1920,
                            "frames": {}})

    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "ok"
    assert report["selected"] == ["a"]
    res = report["results"][0]
    assert res["status"] == "rendered" and res["video"]["width"] == 1080
    assert res["youtube"]["title"].endswith("#Shorts")
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert sum(int(v) for day in st["tts_calls"].values() for v in day.values()) == 1   # TTS 한도는 실행일 기준
    assert not shorts_state.is_uploaded(st, "2026-12-27", "a")
    assert (tmp_path / "data" / "shorts" / "runs" / "2026-12-27" / "summary.json").is_file()


def test_pipeline_retries_whisper_with_next_model_when_hint_transcript_hallucinates(tmp_path, monkeypatch):
    # Whisper 프롬프트 힌트에 이끌린 환각(2026-12-29 실측: large-v3+힌트 → "생활정보 확인하고 전화 주세요")이면
    # 차순위 모델(같은 힌트)로 다시 전사해 검수를 살린다. 정렬 검사 자체는 그대로 엄격하다.
    _make_site(tmp_path)
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
    script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}
    monkeypatch.setattr(pipeline.script_gen, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, script["_meta"]))

    def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 12.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)
    good = " ".join(c["tts_text"] for c in script["cuts"])
    seen = []

    def fake_whisper(wav, prompt="", models=config.WHISPER_MODELS, log=print, **kw):
        seen.append((tuple(models), prompt))
        if len(seen) == 1:
            return {"model": models[0], "text": "생활정보 확인하고 전화 주세요. 감사합니다.", "words": []}
        return {"model": models[0], "text": good, "words": []}

    monkeypatch.setattr(pipeline.whisper, "transcribe_best", fake_whisper)

    def fake_split(wav, wres, cuts, out_dir, log=print, **kw):
        scenes = [{"id": c["id"], "tts_text": c["tts_text"], "duration": 1.0, "wav": str(Path(out_dir) / f"{c['id']}.wav"),
                   "steps": [{"lines": st["lines"], "cue": st["cue"], "hl": st["hl"], "start": 0.0, "end": 1.0}
                             for st in c["steps"]]} for c in cuts]
        rep = {"cut_checks": [{"id": c["id"], "dur_1.2x": 1.0, "tail_0.15s_rms_dbfs": -70.0,
                               "head_0.15s_rms_dbfs": -70.0, "tail_pass": True, "head_pass": True} for c in cuts],
               "all_pass": True, "all_tail_pass": True, "all_head_pass": True}
        return {"atempo": 1.2, "scenes": scenes}, rep

    monkeypatch.setattr(pipeline.verify, "split_cuts", fake_split)
    monkeypatch.setattr(pipeline.render, "render_video",
                        lambda script, meta, post, out_mp4, work_dir, log=print: {
                            "mp4": str(out_mp4), "duration": 8.0, "bytes": 100, "width": 1080, "height": 1920,
                            "frames": {}})
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    res = report["results"][0]
    assert res["status"] == "rendered"
    assert len(seen) == 2
    assert seen[0][0] == config.WHISPER_MODELS and seen[1][0] == config.WHISPER_MODELS[1:] and seen[1][1]
    assert res["verify"]["audio_models"]["whisper"] == config.WHISPER_MODELS[1]


def test_pipeline_no_posts(tmp_path):
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, log=lambda *a, **k: None)
    assert report["status"] == "no_posts"


def test_reusable_wavs_checks_script_hash(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    assert pipeline._reusable_wavs(work, "abc") == ([], "none")
    (work / "full_1.0x_try1.wav").write_bytes(b"RIFF")
    wavs, reason = pipeline._reusable_wavs(work, "abc")      # 옛 작업 폴더(해시 기록 없음) → 재사용
    assert reason == "ok" and len(wavs) == 1
    (work / "tts_source.json").write_text(json.dumps({"tts_hash": "abc"}), encoding="utf-8")
    assert pipeline._reusable_wavs(work, "abc")[1] == "ok"
    assert pipeline._reusable_wavs(work, "def") == ([], "hash_mismatch")   # 다른 대본용 오디오는 재사용 안 함


def test_pipeline_resume_reuses_script_and_audio(tmp_path, monkeypatch):
    _make_site(tmp_path)
    work = tmp_path / "work"
    site = work / "2026-12-27" / "a"
    site.mkdir(parents=True)
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post(slug="a"))
    for k in ("comment_text", "comment_style", "comment"):
        script.pop(k, None)                      # 예전 버전 script.json (댓글 필드 없음) 도 보정되는지
    (site / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    (site / "full_1.0x_try1.wav").write_bytes(b"RIFF")

    def boom(*a, **k):
        raise AssertionError("resume 에서는 LLM·TTS 를 다시 부르지 않는다")

    monkeypatch.setattr(pipeline.script_gen, "generate_script", boom)
    monkeypatch.setattr(pipeline.tts, "synthesize", boom)
    monkeypatch.setattr(pipeline.tts, "probe_duration", lambda p: 12.0)
    monkeypatch.setattr(pipeline.whisper, "transcribe_best",
                        lambda wav, prompt="", log=print, **kw: {"model": "fake", "text": "ok", "words": []})
    monkeypatch.setattr(pipeline.verify, "alignment_check",
                        lambda texts, got, **kw: {"pass": True, "similarity": 1.0, "coverage": 1.0, "precision": 1.0,
                                                  "omitted_count": 0, "omitted_chars": 0, "omitted_rate": 0.0,
                                                  "extra_count": 0, "substituted_count": 0, "expected_chars": 10,
                                                  "got_chars": 10, "cuts": [{"found_in_transcript": True}] * len(texts),
                                                  "pass_omission_zero": True, "pass_similarity": True,
                                                  "whisper_raw": got})

    def fake_split(wav, wres, cuts, out_dir, log=print, **kw):
        scenes = [{"id": c["id"], "tts_text": c["tts_text"], "duration": 1.0, "wav": str(Path(out_dir) / f"{c['id']}.wav"),
                   "steps": [{"lines": st["lines"], "cue": st["cue"], "hl": st["hl"], "start": 0.0, "end": 1.0}
                             for st in c["steps"]]} for c in cuts]
        rep = {"cut_checks": [{"id": c["id"], "dur_1.2x": 1.0, "tail_0.15s_rms_dbfs": -70.0, "head_0.15s_rms_dbfs": -70.0,
                               "last_30ms_speech_dbfs": -60.0, "tail_pass": True, "head_pass": True, "decay_pass": True,
                               "pass": True} for c in cuts],
               "all_pass": True, "all_tail_pass": True, "all_head_pass": True, "all_decay_pass": True}
        return {"atempo": 1.2, "scenes": scenes}, rep

    monkeypatch.setattr(pipeline.verify, "split_cuts", fake_split)
    monkeypatch.setattr(pipeline.render, "render_video",
                        lambda script, meta, post, out_mp4, work_dir, log=print: {
                            "mp4": str(out_mp4), "duration": 8.0, "bytes": 100, "width": 1080, "height": 1920, "frames": {}})
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True, work_root=work,
                          resume=True, log=lambda *a, **k: None)
    assert report["status"] == "ok"
    res = report["results"][0]
    assert res["status"] == "rendered" and res["attempts"][0]["tts_model"] == "reused"
    assert res["comment"]["text"].startswith(comments.GUIDE_LINE)


# ---------------------------------------------------------------- TTS 응답 오디오 추출
def test_tts_extract_audio_and_save(tmp_path):
    sr = 24000
    with wave.open(str(tmp_path / "src.wav"), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.zeros(sr // 2, dtype=np.int16).tobytes())
    data = (tmp_path / "src.wav").read_bytes()
    resp = {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/wav",
                                                                  "data": base64.b64encode(data).decode()}}]},
                            "finishReason": "STOP"}]}
    mime, raw, finish = tts.extract_audio(resp)
    assert mime == "audio/wav" and raw == data and finish == "STOP"
    if shutil.which("ffmpeg"):
        info = tts.save_response_wav(resp, tmp_path / "out.wav", tmp_path / "raw")
        assert Path(tmp_path / "out.wav").is_file() and 0.4 <= info["duration"] <= 0.6
    with pytest.raises(tts.TTSError):
        tts.extract_audio({"candidates": [{"content": {"parts": []}}]})


def test_build_tts_text_joins_cuts_with_official_pause_tag():
    # 2026-12-29 헛발화 근본 수정: "\n...\n" 점줄 대신 문서에 정의된 인라인 태그 `<long pause>` 로 컷을 잇는다.
    text = tts.build_tts_text(["문장 하나.", "문장 둘!"])
    assert text == "문장 하나. <long pause> 문장 둘!"
    assert config.TTS_PART_PAUSE == "<long pause>"
    assert "\n" not in text and "..." not in text


def test_build_tts_text_spells_numbers_for_tts():
    # 예전 script.json(아라비아 숫자)으로 resume 해도 TTS 입력은 한글 띄어 읽기로 나간다
    out = tts.build_tts_text(["14% 오릅니다.", "900만 원이면 됩니다."])
    assert out == "십사 퍼센트 오릅니다. <long pause> 구백만 원이면 됩니다."
    korean = "십사 퍼센트 오릅니다."
    assert tts.build_tts_text([korean]) == korean             # 이미 한글 수사면 그대로(멱등)


def test_call_tts_payload_is_single_verbatim_part_without_long_style(monkeypatch):
    # 공식 스펙(2026-12-23): text=verbatim, 말투는 part 별 speechMetadata.style 로 짧게(기본 빈 값),
    # systemInstruction 은 TTS 미지원 → 보내지 않는다.
    assert config.TTS_STYLE == ""
    text = tts.build_tts_text(["첫 문장입니다.", "둘째 문장입니다."])
    payload = tts.build_tts_payload(text)
    parts = payload["contents"][0]["parts"]
    assert len(parts) == 1 and parts[0]["text"] == text == "첫 문장입니다. <long pause> 둘째 문장입니다."
    assert "speechMetadata" not in parts[0]
    assert "systemInstruction" not in payload
    assert payload["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert payload["generationConfig"]["speechConfig"]["voiceConfig"]["voice"] == config.TTS_VOICE
    # list 를 주면 part 여러 개로도 보낼 수 있다(공식 지원 형식)
    assert len(tts.build_tts_payload(["첫 문장입니다.", "둘째 문장입니다."])["contents"][0]["parts"]) == 2
    styled = tts.build_tts_payload("한 문장.", style="calm")
    assert styled["contents"][0]["parts"][0]["speechMetadata"] == {"style": "calm"}
    # call_tts 가 실제로 이 본문을 보내는지 요청 객체로 확인
    seen = {}

    class _R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"candidates": []}'

    def fake_urlopen(req, timeout=0):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _R()

    monkeypatch.setattr(tts, "_urlopen", fake_urlopen)
    tts.call_tts(text, model=config.TTS_MODELS[0], key="k")
    body = seen["body"]
    assert [p["text"] for p in body["contents"][0]["parts"]] == [text]
    assert "speechMetadata" not in body["contents"][0]["parts"][0]
    assert "systemInstruction" not in body


def test_whisper_trim_prompt_counts_utf8_bytes():
    # Groq Whisper prompt 제한은 글자 수가 아니라 UTF-8 바이트 기준(한글 456자=1054바이트 → 400).
    long = "가나다라마바사아자차카타" * 40
    out = whisper.trim_prompt(long, 840)
    assert 0 < len(out) and len(out.encode("utf-8")) <= 840
    assert long.startswith(out)
    assert whisper.trim_prompt("짧은 문장입니다", 840) == "짧은 문장입니다"


# ---------------------------------------------------------------- 17:15 KST 재시도 · 한도 창(quota day) · 밀린 글 이어하기
def test_quota_day_resets_at_17_kst_and_pending_dates_newest_first():
    from datetime import datetime, timedelta, timezone
    kst = timezone(timedelta(hours=9))
    # Gemini TTS·YouTube 무료 한도는 17:00 KST(태평양 자정)에 리셋 → 17:00 전은 전날 창
    assert posts.quota_day_kst(datetime(2026, 12, 28, 16, 59, tzinfo=kst)) == "2026-12-27"
    assert posts.quota_day_kst(datetime(2026, 12, 28, 17, 0, tzinfo=kst)) == "2026-12-28"
    assert posts.quota_day_kst(datetime(2026, 12, 29, 6, 30, tzinfo=kst)) == "2026-12-28"   # 아침 06:30 은 전날 17:00 에 연 창
    assert posts.quota_day_kst(datetime(2026, 12, 29, 17, 15, tzinfo=kst)) == "2026-12-29"
    # 날짜 목록은 최신순(오늘 → 어제), 쇼츠를 처음 올린 날(2026-12-27) 이전은 건드리지 않는다
    assert posts.pending_dates("2026-12-28", 7) == ["2026-12-28", "2026-12-27"]
    assert posts.pending_dates("2026-12-30", 2) == ["2026-12-30", "2026-12-29"]
    assert posts.pending_dates("2026-12-26", 7) == []
    assert posts.pending_dates("2026-12-28", 1) == ["2026-12-28"]


def _make_site_two_days(root: Path) -> None:
    _make_site(root)                       # 2026-12-27: subsidy a, fortune b
    d = root / "content" / "trend"
    d.mkdir(parents=True, exist_ok=True)
    (d / "c.md").write_text('---\ntitle: "c 제목"\ndescription: "c 설명"\ndate: 2026-12-28\n---\n\n## 본문\n내용\n',
                            encoding="utf-8")
    im = root / "assets" / "images" / "posts" / "c"
    im.mkdir(parents=True, exist_ok=True)
    (im / "cover.jpg").write_bytes(b"jpg")


def test_pipeline_pending_days_picks_today_first_then_yesterday(tmp_path, monkeypatch):
    _make_site_two_days(tmp_path)
    calls = []

    def fake_process(plan, **kw):
        calls.append((plan["date"], plan["slug"]))
        return {"date": plan["date"], "slug": plan["slug"], "status": "uploaded",
                "video_id": "v", "video_url": "u"}

    monkeypatch.setattr(pipeline, "process_post", fake_process)
    report = pipeline.run(root=tmp_path, date="2026-12-28", count=2, pending_days=2, retry=True,
                          log=lambda *a, **k: None)
    assert report["dates"] == ["2026-12-28", "2026-12-27"]        # 새 창: 오늘부터 내려간다
    assert report["selected"] == ["c", "a"]                       # 오늘(trend c) 먼저, 남는 칸으로 어제(subsidy a)
    assert calls == [("2026-12-28", "c"), ("2026-12-27", "a")]
    assert report["status"] == "ok"


def test_pipeline_pending_days_nothing_left_is_noop(tmp_path, monkeypatch):
    _make_site(tmp_path)
    st = shorts_state.default_state()
    shorts_state.record_upload(st, "2026-12-27", "a", {"video_id": "v"})
    shorts_state.record_upload(st, "2026-12-27", "b", {"video_id": "v"})
    shorts_state.save_state(st, tmp_path / "data" / "shorts" / "state.json")

    def boom(*a, **k):
        raise AssertionError("미처리 글이 없으면 TTS·업로드를 부르지 않는다")

    monkeypatch.setattr(pipeline, "process_post", boom)
    chk = shorts_pending.pending_summary(tmp_path, date="2026-12-27", count=6, pending_days=7, retry=True)
    assert chk["pending"] == 0 and chk["dates"] == ["2026-12-27"]
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=6, pending_days=7, retry=True,
                          log=lambda *a, **k: None)
    assert report["status"] == "no_posts" and report["selected"] == []


def test_pipeline_stops_on_quota_status_without_wasting_more_calls(tmp_path, monkeypatch):
    _make_site_two_days(tmp_path)
    calls = []

    def fake_process(plan, **kw):
        calls.append(plan["slug"])
        return {"date": plan["date"], "slug": plan["slug"], "status": "quota", "error": "HTTP 429"}

    monkeypatch.setattr(pipeline, "process_post", fake_process)
    report = pipeline.run(root=tmp_path, date="2026-12-28", count=6, pending_days=2, retry=True,
                          log=lambda *a, **k: None)
    assert len(report["selected"]) == 3 and calls == ["c"]         # 첫 글이 한도면 나머지는 다음 17:15 로
    assert report["status"] == "quota"


def test_pipeline_main_exit_codes_for_quota_vs_failure(tmp_path, monkeypatch, capsys):
    _make_site(tmp_path)
    monkeypatch.setattr(pipeline, "run", lambda **kw: {
        "date": "2026-12-27", "dates": ["2026-12-27"], "status": "quota", "selected": ["a"],
        "results": [{"slug": "a", "status": "quota"}]})
    assert pipeline.main(["--date", "2026-12-27", "--count", "1"]) == 0     # 한도 소진은 17:15 재시도가 이어받으므로 정상
    assert "SHORTS_RESULT" in capsys.readouterr().out
    monkeypatch.setattr(pipeline, "run", lambda **kw: {
        "date": "2026-12-27", "dates": ["2026-12-27"], "status": "failed", "selected": ["a"],
        "results": [{"slug": "a", "status": "failed", "error": "audio_verify_failed"}]})
    assert pipeline.main(["--date", "2026-12-27", "--count", "1"]) == 1     # 실제 실패는 exit 1


def test_youtube_quota_error_detection():
    assert pipeline._is_youtube_quota_error(
        '업로드 세션 시작 실패 HTTP 403: {"error":{"errors":[{"reason":"quotaExceeded"}]}}')
    assert pipeline._is_youtube_quota_error("uploadLimitExceeded")
    assert not pipeline._is_youtube_quota_error("토큰 갱신 실패 HTTP 400: invalid_grant")


def test_shorts_workflow_has_no_cron_and_fast_skip():
    # 2026-12-29: GitHub cron(17:15) 제거 — 17:30 KST 오라클 2호기 트리거가 대체한다.
    wf = ROOT / ".github" / "workflows" / "shorts-publish.yml"
    text = wf.read_text(encoding="utf-8")
    assert "schedule:" not in text and "15 8 * * *" not in text      # 중복 크론 제거
    assert "--pending-days 7 --retry --count 6" not in text            # 자동 재시도 인자 제거
    assert "scripts/shorts/pending.py" in text and "has_pending" in text  # 0건이면 API 호출 없이 정상 종료
    assert "workflow_dispatch:" in text and "workflow_run:" in text
    assert "default: \"2\"" in text                                  # 기본은 오늘+어제 미처리(quota 이어받기)
    assert "default: false" in text                                   # retry 기본 꺼짐(자동 재작성 금지)


def test_llm_attempts_retries_until_gate_passes_with_feedback():
    # 근 님 지시(12-29): "대본검사는 계속해서 만족할때까지 돌려야지" — 게이트 통과까지 최대 5회,
    # 이전 오류를 [이전 응답의 오류] 블록으로 피드백해 다시 쓴다.
    assert config.LLM_ATTEMPTS == 5
    calls = []
    bad, good = _raw_script(3), _raw_script(5)       # bad 는 컷 3개뿐 → 게이트 반려

    def fake_llm(prompt):
        calls.append(prompt)
        raw = bad if len(calls) == 1 else good
        return {"ok": True, "provider": "fake", "model": "fake", "text": json.dumps(raw, ensure_ascii=False)}

    script, trace = script_gen.generate_script(_fake_post(), llm_call=fake_llm, log=lambda *a, **k: None)
    assert len(calls) == 2
    assert trace["attempts"] == 2 and trace["errors_seen"]
    assert "이전 응답의 오류" not in calls[0]          # 첫 요청은 오류 피드백 없음
    assert "이전 응답의 오류" in calls[1]              # 두 번째 요청에 게이트 오류를 붙여 재요청
    assert "최소 5개" in calls[1]
    assert script["youtube_title"] and len(script["cuts"]) == 6


def test_llm_attempts_exhausted_stops_after_max_and_reports_errors():
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        return {"ok": True, "provider": "fake", "model": "fake", "text": "{\"cuts\": []}"}

    with pytest.raises(script_gen.ScriptGenerationError) as ei:
        script_gen.generate_script(_fake_post(), llm_call=fake_llm, log=lambda *a, **k: None)
    assert len(calls) == config.LLM_ATTEMPTS == 5      # 상한 5회까지만
    assert "5회 시도 후 중단" in str(ei.value)


def test_llm_quota_429_stops_retry_loop_immediately():
    # 429 등 무료 한도 소진이 체인 전체에서 나오면 같은 한도 창에서 재시도해도 소용없어 즉시 중단
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        return {"ok": False, "text": "", "error": "모든 프로바이더 실패",
                "attempts": [{"provider": "gemini", "error": "HTTP 429: You exceeded your current quota"},
                             {"provider": "exaone", "error": "HTTP 429: too many requests"}]}

    with pytest.raises(script_gen.ScriptGenerationError) as ei:
        script_gen.generate_script(_fake_post(), llm_call=fake_llm, log=lambda *a, **k: None)
    assert len(calls) == 1                             # 5회 루프를 돌지 않고 중단
    assert "429" in str(ei.value) and "1회 시도 후 중단" in str(ei.value)
    assert script_gen.is_llm_quota_failure(
        {"attempts": [{"error": "HTTP 429: quota"}, {"error": "rate limit exceeded"}]})
    assert not script_gen.is_llm_quota_failure(
        {"attempts": [{"error": "LG_EXAONE_API_KEY missing"}]})


def test_select_posts_quota_failure_retried_without_retry_flag(tmp_path):
    # 무료 한도(quota) 소진은 품질 실패가 아니므로 --retry 없이도 새 한도 창에서 다시 고른다.
    # 그 밖의 실패(품질·검수)는 --retry 없이는 절대 다시 고르지 않는다.
    _make_site(tmp_path)
    st = shorts_state.default_state()
    shorts_state.record_upload(st, "2026-12-27", "a", {"video_id": "v"})
    shorts_state.record_failure(st, "2026-12-27", "b", "tts_quota", {"error": "HTTP 429"})
    assert shorts_state.is_quota_failure(st, "2026-12-27", "b")
    assert [p["slug"] for p in posts.select_posts(tmp_path, "2026-12-27", 1, st)] == ["b"]
    shorts_state.record_failure(st, "2026-12-27", "b", "audio_verify_failed")
    assert not shorts_state.is_quota_failure(st, "2026-12-27", "b")
    assert posts.select_posts(tmp_path, "2026-12-27", 1, st) == []
    assert [p["slug"] for p in posts.select_posts(tmp_path, "2026-12-27", 1, st, retry=True)] == ["b"]


def test_pipeline_script_gate_failure_stops_after_max_attempts_and_writes_reason(tmp_path, monkeypatch):
    _make_site(tmp_path)
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        return {"ok": True, "provider": "fake", "model": "fake", "text": "{\"cuts\": []}"}

    monkeypatch.setattr(pipeline.script_gen, "default_llm_call", fake_llm)
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, work_root=tmp_path / "work",
                          log=lambda *a, **k: None)
    assert len(calls) == config.LLM_ATTEMPTS == 5                    # 한 글당 대본 게이트 5회까지
    assert report["status"] == "failed"
    summary = json.loads((tmp_path / "data" / "shorts" / "runs" / "2026-12-27" / "summary.json")
                         .read_text(encoding="utf-8"))
    res = summary["results"][0]
    assert res["status"] == "failed" and "5회 시도 후 중단" in res["error"]
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.failure_reason(st, "2026-12-27", "a") == "script_failed"
    # 실패 확정 글은 다음 실행(새 창)에서도 --retry 없이는 다시 고르지 않는다
    assert "a" not in [p["slug"] for p in posts.select_posts(tmp_path, "2026-12-27", 2, st)]


# ---------------------------------------------------------------- 자막 줄바꿈(kiwipiepy 품사) · TTS 무음 컷(auto-editor)
def test_caption_split_pos_keeps_eojeol_and_avoids_particle_heads():
    # 조사·어미가 줄 첫머리에 홀로 오지 않고 어절(공백) 경계에서만 나뉜다
    text = "전월세 보증금 1억 원 이하 무주택 세대주는 17퍼센트까지 환급이 가능합니다."
    lines = caption_lines.split_lines(text, max_chars=18, max_lines=2)
    assert lines is not None and len(lines) == 2
    assert " ".join(lines) == text                     # 어절 순서·글자 그대로
    assert all(caption_lines.nospace_len(ln) <= 18 for ln in lines)
    words = text.split()
    assert " ".join(lines).split() == words            # 단어 중간을 쪼개지 않음
    kiwi = caption_lines.get_kiwi()
    if kiwi is not None:
        toks = kiwi.tokenize(lines[1])
        assert not toks[0].tag.startswith(("J", "E"))   # 둘째 줄이 조사·어미로 시작하지 않음
        assert lines[1].split()[0] not in caption_lines.BARE_PARTICLE_WORDS
    # Kiwi 모델은 1회만 초기화해 재사용한다
    assert caption_lines.get_kiwi() is caption_lines.get_kiwi()


def test_caption_split_clause_endings_and_protect():
    text = "12월 31일 지나면 1만 원 못 받습니다. 아직도 안 챙기셨나요?"
    lines = caption_lines.split_lines(text, max_chars=18, max_lines=2)
    assert lines == ["12월 31일 지나면 1만 원 못 받습니다.", "아직도 안 챙기셨나요?"]
    # 강조어(protect) 가운데를 가로지르지 않는다
    text2 = "전월세 보증금 1억 원 이하 무주택 세대주는 17퍼센트까지 환급이 가능합니다."
    plain = caption_lines.split_lines(text2, 14, 3)
    kept = caption_lines.split_lines(text2, 14, 3, protect=["무주택 세대주는"])
    assert plain is not None and kept is not None
    assert sum("무주택 세대주는" in ln for ln in kept) == 1
    assert all(caption_lines.nospace_len(ln) <= 14 for ln in kept)
    assert " ".join(kept) == text2


def test_caption_split_fallback_without_kiwipiepy_and_edge_inputs(monkeypatch):
    # kiwipiepy 미설치(또는 로드 실패) 환경 → 같은 규칙의 어절 경계 DP 폴백
    monkeypatch.setattr(caption_lines, "_KIWI_LOADED", True)
    monkeypatch.setattr(caption_lines, "_KIWI", None)
    assert caption_lines.get_kiwi() is None
    text = "연금저축과 IRP 세액공제 한도를 놓치면 최대 148만 원을 손해 볼 수 있습니다."
    lines = caption_lines.split_lines(text, max_chars=18, max_lines=2)
    assert lines is not None and len(lines) == 2 and " ".join(lines) == text
    assert all(caption_lines.nospace_len(ln) <= 18 for ln in lines)
    assert lines[1].split()[0] not in caption_lines.BARE_PARTICLE_WORDS
    # 예외 입력 — 빈 문자열·공백은 [], 쪼갤 수 없는 한 어절은 None
    assert caption_lines.split_lines("", 18, 2) == [] and caption_lines.split_lines("   ", 18, 2) == []
    assert caption_lines.split_lines("가" * 25, 18, 2) is None
    assert caption_lines.split_lines("짧음", 18, 2) == ["짧음"]
    # 줄 수 제한 안에 못 넣으면 None
    assert caption_lines.split_lines("가나다 라마바 사아자 차카타 파하가 나다라", 8, 2) is None


def test_validate_script_repairs_long_caption_line_with_pos_split():
    # LLM 이 자막 한 줄을 길게 줘도(쪼갤 수 있는 어절이면) 재요청 없이 품사 기반으로 다시 나눈다
    raw = _raw_script(5)
    long_line = "연금저축과 IRP 세액공제 한도를 놓치면 최대 148만 원을 손해"
    raw["cuts"][1]["steps"] = [{"lines": [long_line], "cue": "연금저축과", "hl": ["148만 원"]}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [] and script is not None
    lines = script["cuts"][1]["steps"][0]["lines"]
    assert len(lines) == 2 and " ".join(lines) == long_line
    assert all(script_gen._nospace_len(ln) <= config.MAX_LINE_NOSPACE for ln in lines)
    assert script["cuts"][1]["steps"][0]["hl"] == ["148만 원"]
    # 이미 짧은 줄은 LLM 이 고른 줄바꿈을 그대로 둔다
    raw = _raw_script(5)
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [] and script["cuts"][0]["steps"][0]["lines"] == ["12월 31일 마감", "1만 원 못 받으면 손해"]


def test_requirements_and_workflow_install_caption_and_trim_tools():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "kiwipiepy==" in req and "auto-editor==" in req
    wf = (ROOT / ".github" / "workflows" / "shorts-publish.yml").read_text(encoding="utf-8")
    assert "pip install -r requirements.txt" in wf            # Actions 러너도 두 도구를 함께 설치한다
    assert config.SILENCE_TRIM is True and config.SILENCE_TRIM_MARGIN == "0.12sec"
    assert "-38dB" in config.SILENCE_TRIM_EDIT


def test_silence_trim_missing_binary_keeps_original(tmp_path, monkeypatch):
    wav = tmp_path / "in.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 64)
    monkeypatch.setattr(silence, "probe_duration", lambda p: 10.0)
    monkeypatch.setattr(silence, "find_auto_editor", lambda: None)
    res = silence.trim_silence(wav, tmp_path / "out.wav", log=lambda *a, **k: None)
    assert res["applied"] is False and res["reason"] == "auto_editor_missing"
    assert res["before_sec"] == 10.0 and res["output"] is None
    assert not (tmp_path / "out.wav").exists()


def test_silence_trim_runner_failure_and_no_saving_keep_original(tmp_path, monkeypatch):
    wav = tmp_path / "in.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 64)
    monkeypatch.setattr(silence, "find_auto_editor", lambda: "/bin/false")
    monkeypatch.setattr(silence, "probe_duration", lambda p: 10.0)

    class _R:
        returncode = 2
        stdout = ""
        stderr = "boom"

    monkeypatch.setattr(silence.subprocess, "run", lambda *a, **k: _R())
    res = silence.trim_silence(wav, tmp_path / "out1.wav", log=lambda *a, **k: None)
    assert res["applied"] is False and res["reason"].startswith("auto_editor_failed")

    out = tmp_path / "out2.wav"

    def fake_run(cmd, **kw):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"RIFF" + b"\x00" * 2048)   # 결과는 원본과 같은 길이
        return _R() if False else type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(silence.subprocess, "run", fake_run)
    # 입력 10.0s, 출력도 10.0s → 줄일 무음이 없어 원본 유지
    monkeypatch.setattr(silence, "probe_duration", lambda p: 10.0)
    res2 = silence.trim_silence(wav, out, log=lambda *a, **k: None)
    assert res2["applied"] is False and res2["reason"] == "no_saving"

    # 입력 10.0s, 출력 2.0s(원본의 40% 미만) → 말이 잘렸을 수 있어 원본 유지
    calls = {"n": 0}

    def probe(path):
        calls["n"] += 1
        return 10.0 if calls["n"] == 1 else 2.0

    monkeypatch.setattr(silence, "probe_duration", probe)
    res3 = silence.trim_silence(wav, out, log=lambda *a, **k: None)
    assert res3["applied"] is False and res3["reason"] == "output_too_short"


@pytest.mark.skipif(shutil.which("ffmpeg") is None or silence.find_auto_editor() is None,
                    reason="ffmpeg 또는 auto-editor 없음")
def test_silence_trim_real_wav_removes_only_long_gaps(tmp_path):
    # 말 0.4s — 긴 쉼 1.2s — 말 0.4s — 짧은 쉼 0.15s — 말 0.4s — 긴 쉼 1.2s — 말 0.4s
    wav = tmp_path / "in.wav"
    segs = [(0.0, 0.4, 0.3), (1.6, 2.0, 0.3), (2.15, 2.55, 0.3), (3.75, 4.15, 0.3)]
    _write_tone_wav(wav, segs, total=4.15)
    res = silence.trim_silence(wav, tmp_path / "trimmed" / "out.wav", log=lambda *a, **k: None)
    assert res["applied"] is True and res["reason"] == "ok"
    assert res["before_sec"] == 4.15 and res["after_sec"] < res["before_sec"] - 1.0
    # 말(톤) 네 구간은 모두 남아 있다 — 전체 발화 시간은 그대로, 사이 무음만 줄었다
    x = verify.decode_mono(res["output"], config.FS)
    fdb = verify.to_db(verify.rms_frames(x, config.FS, 10))
    loud = fdb > -38.0
    assert abs(float(loud.sum()) * 0.01 - 1.6) <= 0.1
    islands: list[list[float]] = []
    s = None
    for i, v in enumerate(loud):
        if v and s is None:
            s = i
        elif not v and s is not None:
            islands.append([s * 0.01, i * 0.01])
            s = None
    if s is not None:
        islands.append([s * 0.01, len(loud) * 0.01])
    merged: list[list[float]] = []
    for a, b in islands:
        if merged and a - merged[-1][1] < 0.08:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    assert len(merged) == 4 and all(0.3 <= b - a <= 0.5 for a, b in merged)
    gaps = [merged[i + 1][0] - merged[i][1] for i in range(3)]
    assert all(g >= 0.12 for g in gaps)                 # margin 0.12초 여유 — 말머리 안 잘림
    assert 0.2 <= gaps[0] <= 0.45 and 0.2 <= gaps[2] <= 0.45   # 긴 쉼 두 곳이 줄었다
    assert gaps[1] <= 0.3                                # 짧은 쉼(0.15s)은 그대로


def test_pipeline_trims_silence_before_whisper_and_split(tmp_path, monkeypatch):
    # 무음 컷은 Whisper 타이밍 추출 전에 적용돼 Whisper·split_cuts 모두 다듬어진 wav 를 받는다
    _make_site(tmp_path)
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
    script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}
    monkeypatch.setattr(pipeline.script_gen, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, script["_meta"]))

    def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF" + b"\x00" * 64)
        return {"model": config.TTS_MODELS[0], "duration": 12.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)

    def fake_trim(wav, out_path, log=print, **kw):
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"TRIMMED")
        return {"applied": True, "input": str(wav), "output": str(out_path), "before_sec": 12.0,
                "after_sec": 9.5, "removed_sec": 2.5, "reason": "ok"}

    monkeypatch.setattr(pipeline.silence, "trim_silence", fake_trim)
    seen: dict = {}

    def fake_whisper(wav, prompt="", log=print, **kw):
        seen.setdefault("whisper", []).append(str(wav))
        return {"model": "fake", "text": "ok", "words": []}

    monkeypatch.setattr(pipeline.whisper, "transcribe_best", fake_whisper)
    monkeypatch.setattr(pipeline.verify, "alignment_check",
                        lambda texts, got, **kw: {"pass": True, "similarity": 1.0, "coverage": 1.0, "precision": 1.0,
                                                  "omitted_count": 0, "omitted_chars": 0, "omitted_rate": 0.0,
                                                  "extra_count": 0, "substituted_count": 0, "expected_chars": 10,
                                                  "got_chars": 10, "cuts": [{"found_in_transcript": True}] * len(texts),
                                                  "pass_omission_zero": True, "pass_similarity": True, "whisper_raw": got})

    def fake_split(wav, wres, cuts, out_dir, log=print, **kw):
        seen["split"] = str(wav)
        scenes = [{"id": c["id"], "tts_text": c["tts_text"], "duration": 1.0,
                   "wav": str(Path(out_dir) / f"{c['id']}.wav"),
                   "steps": [{"lines": st["lines"], "cue": st["cue"], "hl": st["hl"], "start": 0.0, "end": 1.0}
                             for st in c["steps"]]} for c in cuts]
        rep = {"cut_checks": [{"id": c["id"], "dur_1.2x": 1.0, "tail_0.15s_rms_dbfs": -70.0, "head_0.15s_rms_dbfs": -70.0,
                               "last_30ms_speech_dbfs": -60.0, "tail_pass": True, "head_pass": True, "decay_pass": True,
                               "pass": True} for c in cuts],
               "all_pass": True, "all_tail_pass": True, "all_head_pass": True, "all_decay_pass": True}
        return {"atempo": 1.2, "scenes": scenes}, rep

    monkeypatch.setattr(pipeline.verify, "split_cuts", fake_split)
    monkeypatch.setattr(pipeline.render, "render_video",
                        lambda script, meta, post, out_mp4, work_dir, log=print: {
                            "mp4": str(out_mp4), "duration": 8.0, "bytes": 100, "width": 1080, "height": 1920, "frames": {}})

    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "ok"
    res = report["results"][0]
    trim = res["attempts"][0]["trim"]
    assert trim["applied"] is True and trim["removed_sec"] == 2.5
    trimmed_path = str(tmp_path / "work" / "2026-12-27" / "a" / "trimmed" / "full_1.0x_try1.wav")
    assert seen["whisper"] == [trimmed_path] and seen["split"] == trimmed_path
    assert res["verify"]["silence_trim"]["applied"] is True
    # 트림 결과는 재사용 대조 glob(full_1.0x_try*.wav)에 걸리지 않는다
    src = json.loads((tmp_path / "work" / "2026-12-27" / "a" / "tts_source.json").read_text(encoding="utf-8"))
    assert pipeline._reusable_wavs(tmp_path / "work" / "2026-12-27" / "a", src["tts_hash"])[0] == [
        tmp_path / "work" / "2026-12-27" / "a" / "full_1.0x_try1.wav"]
