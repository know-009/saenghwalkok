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
from shorts import kakao
from shorts import result_first
from shorts import pipeline

ROOT = config.ROOT
REPO_DIAGRAM = ROOT / "assets" / "images" / "posts" / "hometown-love-donation-2026-guide" / "diagram-1.svg"


def _raw_script(n_cuts: int = 5) -> dict:
    # cuts[0] 은 0~3초 훅(첫 문장 점수 통과) · 배너는 제목과 같은 숫자를 반복하지 않는 보완 훅
    # 2026-12-29 TTS 대본 규칙: 1컷 1문장 · 컷당 25~50자 · 아라비아 숫자+%·℃만 · 금지문자 0
    cuts = [{
        "tts_text": "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요.",
        "steps": [{"lines": ["12월 31일 마감", "1만 원 못 받으면 손해"],
                   "cue": "12월 31일", "hl": ["1만 원", "없는단어"]}],
        "chip": "배지 1", "chip_color": "red", "image": "cover",
    }]
    for i in range(1, n_cuts):
        k = i + 1
        cuts.append({
            "tts_text": f"테스트 {k}번째 문장에서는 숫자 {k}만 원을 꼭 확인하세요.",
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
    assert hc["text"] == "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요."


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
    assert hook["tts_text"] == "십이월 삼십일일 지나면 일만 원도 못 받으니 꼭 확인하세요."
    assert hook["steps"][0]["cue"] == "십이월 삼십일일"
    assert hook["steps"][0]["cue"] in hook["tts_text"]
    # 화면에 보이는 제목·배너·자막·chip 은 아라비아 숫자 그대로
    assert script["youtube_title"] == "고향사랑기부제 10만 원 내면 13만 원 돌려받는 법"
    assert script["banner"] == "12/31 마감! 놓치면 손해"
    assert hook["steps"][0]["lines"] == ["12월 31일 마감", "1만 원 못 받으면 손해"]
    assert hook["chip"] == "배지 1"
    assert script["cuts"][1]["tts_text"] == "테스트 두 번째 문장에서는 숫자 이만 원을 꼭 확인하세요."
    assert script["cuts"][1]["tts_hint"] == "테스트 2번째 문장에서는 숫자 2만 원을 꼭 확인하세요."   # Whisper 힌트는 숫자 원문
    assert hook["tts_hint"] == "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요."
    assert script["cuts"][1]["steps"][0]["cue"] == "테스트 두 번째"
    assert script["cuts"][1]["steps"][0]["lines"] == ["테스트 2번째 문장", "숫자 2만 원"]
    # 훅 점수는 숫자가 보이는 원문("12월 31일") 기준 그대로
    assert script["hook_check"]["text"] == "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요."
    assert script["hook_check"]["verdict"] >= config.HOOK_MIN_VERDICT


def test_validate_script_tts_hint_digits_when_llm_writes_korean_numerals():
    # 2026-12-29 최종 합의: 한글 수사는 게이트에서 반려(아라비아 숫자만). 숫자로 쓰면 코드가 발화형을 일관되게 만든다
    raw = _raw_script(5)
    raw["cuts"][1]["tts_text"] = "마이배민에서 십육 자리 번호를 넣으면 됩니다."
    raw["cuts"][1]["steps"] = [{"lines": ["16자리 번호 입력"], "cue": "마이배민에서", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("한글 수사" in e and "십육" in e for e in errors)
    raw["cuts"][1]["tts_text"] = "마이배민에서 16자리 번호를 넣어 확인하면 됩니다."
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert script["cuts"][1]["tts_hint"] == "마이배민에서 16자리 번호를 넣어 확인하면 됩니다."
    assert script["cuts"][1]["tts_text"] == "마이배민에서 열여섯 자리 번호를 넣어 확인하면 됩니다."


def test_speech_text_golden_rules_for_dates_months_and_ranges():
    # 2026-12-29 실측 누락 규칙 보강 — 골든 규칙 고정
    assert speech.speech_text("6월 15일") == "유월 십오일"
    assert speech.speech_text("10월 31일") == "시월 삼십일일"
    assert speech.speech_text("2026.12.29") == "이천이십육년 십이월 이십구일"
    assert speech.speech_text("12/31") == "십이월 삼십일일"
    assert speech.speech_text("5~10%") == "오 퍼센트에서 십 퍼센트"
    assert speech.speech_text("12/31") != "십이월 31일"
    # 방어 정규화: 기호·괄호·따옴표·단위·NFC·비가시 문자
    out = speech.speech_text("(월세)·5~10% '2027년' 3km 5kg 100p\u200b")
    assert "~" not in out and "/" not in out and "(" not in out and "·" not in out and "'" not in out
    assert "킬로미터" in out and "킬로그램" in out and "포인트" in out
    assert speech.speech_text(out) == out          # 멱등
    assert speech.speech_lint_issues(out) == []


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
    # 2026-12-29 최종 합의: "삼 년간" 같은 한글 수사는 반려하고, 아라비아 숫자("3년간")면 통과
    raw = _raw_script(5)
    raw["cuts"][1]["tts_text"] = "삼 년간 보험료를 미납하면 나중에 손해가 생길 수 있습니다."
    raw["cuts"][1]["steps"] = [{"lines": ["3년간 미납하면 손실"], "cue": "삼 년간", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert script is None
    assert any("한글 수사" in e and "삼" in e for e in errors)
    raw["cuts"][1]["tts_text"] = "3년간 보험료를 미납하면 나중에 손해가 생길 수 있습니다."
    raw["cuts"][1]["steps"] = [{"lines": ["3년간 미납하면 손실"], "cue": "3년간", "hl": []}]
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == []
    assert script["cuts"][1]["tts_hint"] == "3년간 보험료를 미납하면 나중에 손해가 생길 수 있습니다."
    assert script["cuts"][1]["tts_text"] == "삼년간 보험료를 미납하면 나중에 손해가 생길 수 있습니다."


def test_validate_script_tts_text_hard_rules():
    # 1컷 1문장 · 25~50자 · 금지 문자 · 숫자 토큰 ≤3 · 쉼표 ≤1 · 문장 끝 .?!
    def issues_of(text):
        raw = _raw_script(5)
        raw["cuts"][1]["tts_text"] = text
        _, errs = script_gen.validate_script(raw, _fake_post())
        return [e for e in errs if e.startswith("cuts[1]")]
    assert any("1컷 1문장" in e for e in issues_of("첫 문장입니다. 둘째 문장입니다."))
    assert any("너무 짧음" in e for e in issues_of("짧은 문장입니다."))
    assert any("너무 김" in e for e in issues_of("가" * 51 + "."))
    assert any("영문자" in e for e in issues_of("IRP 계좌로 100만 원을 넣으면 세액공제가 됩니다."))
    assert any("금지 문자" in e for e in issues_of("10만 원~20만 원 사이에서 고르면 유리합니다."))
    assert any("금지 문자" in e for e in issues_of("'생활콕'에서 확인하면 정말 편리합니다."))
    assert any("1컷 1문장" in e for e in issues_of("정말 좋습니다! 꼭 챙기세요!"))
    assert any("숫자 토큰" in e for e in issues_of("2027년 1월 1일부터 10% 오르는 제도입니다."))
    assert any("쉼표" in e for e in issues_of("서울, 부산, 대구, 인천에서 신청할 수 있습니다."))
    assert not issues_of("2027년 1월 1일부터 보험료가 오르는 제도입니다.")


def test_validate_script_enforces_total_tts_length_limit():
    # 2026-12-29 최종 합의: 아웃트로 57자 포함 총 300자(본문 243자) 상한 — 원문(tts_hint) 기준
    assert config.MAX_SCRIPT_TTS_CHARS == 300
    assert config.MAX_BODY_TTS_CHARS == 243 == config.MAX_SCRIPT_TTS_CHARS - len(config.OUTRO_TTS_TEXT)
    raw = _raw_script(6)
    base = sum(len(c["tts_text"]) for c in raw["cuts"]) + len(config.OUTRO_TTS_TEXT)
    assert base == 244
    # 56자를 본문 5컷에 나눠 넣어 정확히 300자(컷당 50자 이내·1문장 유지)
    for i, p in enumerate([11, 11, 11, 11, 12], start=1):
        raw["cuts"][i]["tts_text"] = raw["cuts"][i]["tts_text"][:-1] + "가" * p + "."
    script, errors = script_gen.validate_script(raw, _fake_post())
    assert errors == [], errors
    assert sum(len(c["tts_hint"]) for c in script["cuts"]) == 300
    # 한 글자만 더 넘어도 반려된다
    raw["cuts"][5]["tts_text"] = raw["cuts"][5]["tts_text"][:-1] + "나."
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


def test_title_issues_rejects_dry_noun_endings_and_exaggerated_clickbait():
    # 2027-01-02 근 님 승인('적용') 생콕 제목 강화 규칙 — 건조한 명사형 끝맺음·과장 낚시는 반려
    for bad in ("온누리 상품권 온라인 사용처 및 15% 혜택",
                "한파 언제까지 지속될까? 서울 영하 12도 특보 상황"):
        issues = script_gen.title_issues(bad)
        assert any("건조한 명사형" in e for e in issues), (bad, issues)
    for ending in config.TITLE_DRY_ENDINGS:
        issues = script_gen.title_issues(f"2027년 연말정산 12월 31일 {ending}")
        assert any("건조한 명사형" in e and ending in e for e in issues), (ending, issues)
    # 숫자·기한 신호가 없어도 밋밋하면 반려 — '한파주의보'의 '주의'는 신호어로 치지 않는다
    no_signal = "한파주의보 기준·한파경보 발령 조건과 해제 지역 대처 요령"
    issues = script_gen.title_issues(no_signal)
    assert any("신호어" in e for e in issues) and not any("건조한 명사형" in e for e in issues)
    # 과장·자극적 낚시 금지(허위·과장·수익화·법적 위험 0%)
    issues = script_gen.title_issues("충격! 2027년 국민연금 10% 인상 무조건 이득")
    assert any("과장·낚시" in e and "충격" in e for e in issues)
    assert any("과장·낚시" in e and "무조건" in e for e in issues)
    for term in config.TITLE_CLICKBAIT_BANNED:
        issues = script_gen.title_issues(f"2027년 {term} 연말정산 10% 꿀팁")
        assert any("과장·낚시" in e for e in issues), (term, issues)


def test_title_issues_accepts_loss_aversion_and_number_titles():
    # 손실 회피 + 숫자 제목은 통과 — 오늘 1/2 실제 게시물 기반 Before/After
    for bad, good in zip(config.TITLE_BEFORE_EXAMPLES, config.TITLE_AFTER_EXAMPLES):
        assert any("건조한 명사형" in e for e in script_gen.title_issues(bad)), bad
        assert script_gen.title_issues(good) == [], good
    assert script_gen.title_issues("12월 31일 마감! 고향사랑기부제 10만 원 내면 13만 원 돌려받는 법 #Shorts") == []
    assert script_gen.title_issues("영하 12도 한파, 보일러·수도 터지기 전에 이것만 하세요 #Shorts") == []
    # 숫자 없이 손실 회피·경고·행동 촉구 신호어만 있어도 통과
    assert script_gen.title_issues("모르고 그냥 내면 매달 손해 보는 건강보험료") == []
    assert script_gen.title_issues("연말정산 놓치면 날아가는 13월의 월급") == []
    # 질문형(?)은 건조한 명사형으로 보지 않는다
    assert script_gen.title_issues("2027년 국민연금 10% 인상, 나는 얼마나 더 낼까?") == []
    # 최근 실제 게시된 정상 제목은 오탐 0으로 통과한다
    for real in ("12월 31일 마감! 연말정산 900만 원 챙겨서 148만 원 받는 법",
                 "12월 30일 무인일 운세! 말띠와 개띠는 길하고 뱀띠는 주의할 점",
                 "정년퇴직하고 실업급여 최대 1,800만 원 받는 법 알고 계신가요?",
                 "퇴직금 IRP 연금으로 받으면 퇴직소득세 최대 50% 감면",
                 "2027년 1월 보조금24 정부지원금 모음 신청 기한 임박 혜택 6선",
                 "1월 중순 홈택스 간소화 개통! 건강보험 환급금 빼고 연말정산 챙기는 법"):
        assert script_gen.title_issues(real) == [], real


def test_prompts_include_strengthened_title_formula_and_before_after():
    for prompt in (script_gen.build_prompt(_fake_post()), kakao.build_prompt(_fake_post()),
                   result_first.build_prompt(_result_first_post())):
        assert "건조한 명사형 끝맺음 금지" in prompt
        assert "손실 회피" in prompt and "신호어" in prompt
        for bad, good in zip(config.TITLE_BEFORE_EXAMPLES, config.TITLE_AFTER_EXAMPLES):
            assert bad in prompt and good in prompt
        assert "충격" in prompt and "역대급" in prompt and "무조건" in prompt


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


def _pass_align(texts, got="ok"):
    return {"pass": True, "similarity": 1.0, "coverage": 1.0, "precision": 1.0, "min_cut_sim": 1.0,
            "cut_sims": [1.0] * len(texts), "nums_ok": True, "polarity_ok": True, "locked_ok": True,
            "omitted_count": 0, "omitted_chars": 0, "omitted_rate": 0.0, "extra_count": 0,
            "substituted_count": 0, "expected_chars": 10, "got_chars": 10,
            "cuts": [{"found_in_transcript": True, "best_sim": 1.0} for _ in texts],
            "pass_omission_zero": True, "pass_similarity": True, "warnings": [], "fail_reasons": [],
            "sec_per_char": 0.2, "dur_ok": True, "tag_leak": False, "whisper_raw": got}


def _fake_transcribe_best(align_fn=None):
    def _tb(wav, texts, *, duration=None, locked_tokens=None, pron_map=None, log=print, **kw):
        assert "prompt" not in kw                     # Whisper prompt 는 절대 보내지 않는다
        al = align_fn(texts) if align_fn else _pass_align(texts)
        return {"model": config.WHISPER_MODELS[0], "text": "ok", "words": [], "align": al}
    return _tb


# ---------------------------------------------------------------- 파이프라인(가짜 어댑터)
def test_pipeline_dry_run_with_fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "classic")   # 레거시 경로(검은 배경 자막형) 배선 테스트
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
    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best())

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


def test_whisper_transcribe_best_turbo_then_v3_without_prompt(tmp_path, monkeypatch):
    # 2026-12-29 최종 합의: prompt 없이 turbo 우선 → 게이트 탈락 시에만 v3 1회(무힌트).
    # 두 모델은 (pass, min_cut_sim, coverage, precision) 사전식으로 고른다.
    orig_transcribe = whisper.transcribe
    texts = ["십이월 삼십일일 지나면 일만 원도 못 받으니 꼭 확인하세요."]
    good = "12월 31일 지나면 1만 원도 못 받으니 꼭 확인하세요."
    calls = []

    def fake_transcribe(wav, *, model=config.WHISPER_MODELS[0], **kw):
        calls.append(model)
        assert "prompt" not in kw
        if model == "whisper-large-v3-turbo":
            return {"model": model, "text": "생활정보 확인하고 전화 주세요.", "words": [{"word": "x", "start": 0.0, "end": 1.0}]}
        return {"model": model, "text": good, "words": [{"word": "x", "start": 0.0, "end": 1.0}]}

    monkeypatch.setattr(whisper, "transcribe", fake_transcribe)
    res = whisper.transcribe_best("x.wav", texts, duration=5.0, log=lambda *a, **k: None)
    assert calls == ["whisper-large-v3-turbo", "whisper-large-v3"]
    assert res["model"] == "whisper-large-v3" and res["align"]["pass"] is True
    assert res["compare"]["models"] == calls and len(res["attempts"]) == 2

    # turbo 가 처음부터 통과하면 v3 는 부르지 않는다(Whisper 호출 절약)
    calls.clear()

    def fake_ok(wav, *, model=config.WHISPER_MODELS[0], **kw):
        calls.append(model)
        return {"model": model, "text": good, "words": []}

    monkeypatch.setattr(whisper, "transcribe", fake_ok)
    res2 = whisper.transcribe_best("x.wav", texts, duration=5.0, log=lambda *a, **k: None)
    assert calls == ["whisper-large-v3-turbo"] and res2["model"] == "whisper-large-v3-turbo"

    # transcribe 요청은 prompt 필드를 절대 보내지 않는다(빈 문자열도). language=ko · temperature=0 · word 타임스탬프
    seen = {}

    class _R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"text":"ok","duration":1.0,"words":[],"segments":[]}'

    def fake_urlopen(req, timeout=0):
        seen["body"] = req.data
        return _R()

    monkeypatch.setattr(whisper, "_urlopen", fake_urlopen)
    monkeypatch.setenv("GROQ_API_KEY", "k")
    wpath = tmp_path / "w.wav"
    wpath.write_bytes(b"RIFF....WAVE")
    whisper.transcribe = orig_transcribe  # type: ignore[assignment]
    whisper.transcribe(wpath, model="whisper-large-v3-turbo", log=lambda *a, **k: None)
    body = seen["body"]
    assert b'name="prompt"' not in body
    assert b'name="language"\r\n\r\nko' in body
    assert b'name="temperature"\r\n\r\n0' in body
    assert b'timestamp_granularities[]' in body
    assert config.WHISPER_MODELS == ("whisper-large-v3-turbo", "whisper-large-v3")


def test_pipeline_no_posts(tmp_path):
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, log=lambda *a, **k: None)
    assert report["status"] == "no_posts"


def test_reusable_wavs_checks_script_hash(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    txt = "문장 하나. <long pause> 문장 둘."
    assert pipeline._reusable_wavs(work, txt) == ([], "none", {})
    (work / "full_1.0x_try1.wav").write_bytes(b"RIFF")
    wavs, reason, src = pipeline._reusable_wavs(work, txt)   # 옛 작업 폴더(기록 없음) → 재사용
    assert reason == "ok" and len(wavs) == 1 and src == {}
    key = tts.cache_key(txt, config.TTS_MODELS[0])
    (work / "tts_source.json").write_text(json.dumps({
        "tts_key": key, "speech_ver": speech.SPEECH_VER, "model": config.TTS_MODELS[0],
        "voice": config.TTS_VOICE, "pause_mode": config.TTS_PAUSE_MODE}), encoding="utf-8")
    assert pipeline._reusable_wavs(work, txt)[1] == "ok"
    assert pipeline._reusable_wavs(work, txt + " 바뀜.")[0] == []          # 다른 대본이면 재사용 안 함
    # 캐시 키 = sha256(speech_text + speech_ver + model + voice + pause_mode)
    assert tts.cache_key(txt, config.TTS_MODELS[0]) != tts.cache_key(txt, config.TTS_MODELS[1])
    assert tts.cache_key(txt, config.TTS_MODELS[0], voice="Kore") != key
    assert tts.cache_key(txt, config.TTS_MODELS[0]) == key
    assert len(key) == 64


def test_pipeline_resume_reuses_script_and_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "classic")   # 레거시 경로(검은 배경 자막형) 배선 테스트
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
    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best())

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
    # 2026-12-29 최종 합의: 단일 part 1회 호출 · style(speechMetadata) 없음 · systemInstruction 없음
    assert config.TTS_STYLE == ""
    text = tts.build_tts_text(["첫 문장입니다.", "둘째 문장입니다."])
    payload = tts.build_tts_payload(text)
    parts = payload["contents"][0]["parts"]
    assert len(parts) == 1 and parts[0]["text"] == text == "첫 문장입니다. <long pause> 둘째 문장입니다."
    assert "speechMetadata" not in parts[0]
    assert "systemInstruction" not in payload
    assert payload["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert payload["generationConfig"]["speechConfig"]["voiceConfig"]["voice"] == config.TTS_VOICE
    # 멀티 part·style 은 받지 않는다(편 내 단일 part 1회 호출 고정)
    with pytest.raises(tts.TTSError):
        tts.build_tts_payload(["첫 문장입니다.", "둘째 문장입니다."])  # type: ignore[arg-type]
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
    # 2026-12-29 최종 합의: Whisper prompt(대본 힌트) 완전 삭제 — trim_prompt 자체가 없다
    assert not hasattr(whisper, "trim_prompt")
    assert "prompt" not in whisper.transcribe.__code__.co_varnames
    assert config.WHISPER_MODELS == ("whisper-large-v3-turbo", "whisper-large-v3")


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
    # 2026-12-29 최종 합의: auto-editor 선행 무음컷은 핵심 경로에서 끈다(SILENCE_TRIM=False)
    # 옵션으로 켤 때만 -45dB/0.15sec
    assert config.SILENCE_TRIM is False
    assert config.SILENCE_TRIM_MARGIN == "0.15sec" and "-45dB" in config.SILENCE_TRIM_EDIT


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


def test_pipeline_silence_trim_off_by_default_and_optional(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "classic")   # 레거시 경로(검은 배경 자막형) 배선 테스트
    # 2026-12-29 최종 합의: auto-editor 선행 무음컷은 기본 꺼짐(SILENCE_TRIM=False) —
    # 원본 TTS wav 를 그대로 Whisper·split_cuts 에 넘긴다. 옵션으로 켤 때만 트림이 적용된다.
    assert config.SILENCE_TRIM is False

    def run_case(on: bool):
        root = tmp_path / ("on" if on else "off")
        _make_site(root)
        script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
        script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}
        monkeypatch.setattr(pipeline.script_gen, "generate_script",
                            lambda post, comment_style_index=0, log=print: (script, script["_meta"]))

        def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
            shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
            Path(out_wav).write_bytes(b"RIFF" + b"\x00" * 64)
            return {"model": config.TTS_MODELS[0], "duration": 12.0, "elapsed": 1.0}

        monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)
        seen: dict = {"trim": 0}

        def fake_trim(wav, out_path, log=print, **kw):
            seen["trim"] += 1
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_bytes(b"TRIMMED")
            return {"applied": True, "input": str(wav), "output": str(out_path), "before_sec": 12.0,
                    "after_sec": 9.5, "removed_sec": 2.5, "reason": "ok"}

        monkeypatch.setattr(pipeline.silence, "trim_silence", fake_trim)

        def fake_whisper(wav, texts, **kw):
            seen.setdefault("whisper", []).append(str(wav))
            return {"model": config.WHISPER_MODELS[0], "text": "ok", "words": [],
                    "align": _pass_align(texts)}

        monkeypatch.setattr(pipeline.whisper, "transcribe_best", fake_whisper)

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
        monkeypatch.setattr(config, "SILENCE_TRIM", on)
        report = pipeline.run(root=root, date="2026-12-27", count=1, dry_run=True,
                              work_root=root / "work", log=lambda *a, **k: None)
        monkeypatch.setattr(config, "SILENCE_TRIM", False)
        return report, seen, root

    report, seen, root = run_case(False)
    assert report["status"] == "ok"
    res = report["results"][0]
    orig = str(root / "work" / "2026-12-27" / "a" / "full_1.0x_try1.wav")
    assert seen["trim"] == 0 and seen["whisper"] == [orig] and seen["split"] == orig
    assert res["attempts"][0].get("trim") is None and res["verify"]["silence_trim"] is None
    src = json.loads((root / "work" / "2026-12-27" / "a" / "tts_source.json").read_text(encoding="utf-8"))
    assert src["speech_ver"] == speech.SPEECH_VER and src["model"] == config.TTS_MODELS[0]
    full_text = tts.build_tts_text([c["tts_text"] for c in script_gen.validate_script(_raw_script(5), _fake_post())[0]["cuts"]])
    assert pipeline._reusable_wavs(root / "work" / "2026-12-27" / "a", full_text)[0] == [
        root / "work" / "2026-12-27" / "a" / "full_1.0x_try1.wav"]

    # 옵션으로 켜면(True) 예전처럼 Whisper·split_cuts 전에 트림된다 — 경로만 검증하는 배선 테스트
    report_on, seen_on, root_on = run_case(True)
    assert report_on["status"] == "ok" and seen_on["trim"] == 1
    trimmed_path = str(root_on / "work" / "2026-12-27" / "a" / "trimmed" / "full_1.0x_try1.wav")
    assert seen_on["whisper"] == [trimmed_path] and seen_on["split"] == trimmed_path
    assert report_on["results"][0]["verify"]["silence_trim"]["applied"] is True


# ---------------------------------------------------------------- 2026-12-29 TTS·검수 95%+ 최종 합의 회귀 테스트
def test_stored_nohint_transcripts_11_of_11_pass():
    # 저장된 무힌트 전사 11건(2026-12-29 whisper_diag.json)을 새 verify.alignment_check 로 재실행 → 11/11 PASS 유지
    fx_path = Path(__file__).resolve().parent / "fixtures" / "tts_redesign_stored_transcripts.json"
    data = json.loads(fx_path.read_text(encoding="utf-8"))
    assert len(data) == 11
    passed = 0
    for key, item in data.items():
        r = verify.alignment_check(item["tts_texts"], item["text"], duration=item["duration"])
        assert r["pass"] is True, (key, r["fail_reasons"], r["coverage"], r["precision"], r["min_cut_sim"])
        assert r["min_cut_sim"] >= 0.90 and r["coverage"] >= 0.97 and r["precision"] >= 0.85
        assert r["omitted_rate"] <= 0.01 and r["sec_per_char"] is not None and 0.13 <= r["sec_per_char"] <= 0.30
        passed += 1
    assert passed == 11
    # v3 강제 폴백(같은 라벨의 v3 전사)도 판정 일관 — v3 표본 모두 PASS
    v3 = [v for k, v in data.items() if "|whisper-large-v3|" in k]
    assert len(v3) >= 4
    for item in v3:
        assert verify.alignment_check(item["tts_texts"], item["text"], duration=item["duration"])["pass"] is True
    # 같은 라벨의 turbo↔v3 판정이 서로 일치한다
    by_label: dict = {}
    for k, v in data.items():
        by_label.setdefault(v["label"], {})[v["model"]] = v
    for label, m in by_label.items():
        if len(m) == 2:
            a = verify.alignment_check(m["whisper-large-v3-turbo"]["tts_texts"], m["whisper-large-v3-turbo"]["text"],
                                       duration=m["whisper-large-v3-turbo"]["duration"])
            b = verify.alignment_check(m["whisper-large-v3"]["tts_texts"], m["whisper-large-v3"]["text"],
                                       duration=m["whisper-large-v3"]["duration"])
            assert a["pass"] is True and b["pass"] is True, label


def test_gate_synthetic_fixtures_no_false_positive_and_fail_cases():
    # ① 오탐 0 — 숫자·날짜·달·'안내/안전'은 극성어 '안'으로 잡지 않는다
    raw = ["1,485,000원을 넣으면 2.5% 세액공제를 받습니다.", "2026.12.29부터 6월 15일과 10월 31일 안내가 있습니다."]
    spoken = [speech.speech_text(t) for t in raw]
    chk = verify.alignment_check(spoken, " ".join(speech.speech_text(t) for t in raw), duration=len(" ".join(spoken)) * 0.2)
    assert chk["polarity_ok"] is True and chk["expected_polarity"] == [] and chk["pass"] is True
    # 어절 경계 극성어 — '안내·안전'은 없다고 보고, '안'·'못'·'이상'은 잡는다
    assert verify.polarity_tokens("안내와 안전을 확인하고 안 챙기면 손해입니다") == ["안"]
    assert verify.polarity_tokens("3년 이상 밀리면 못 받고 없어집니다") == ["이상", "못", "없"]
    assert verify.polarity_tokens("정말 이상한 일입니다") == []
    # ② 극성어 1자 변조(이상→이하)는 유사도와 무관하게 즉시 FAIL
    a = ["3년 이상 밀리면 나중에 받는 연금액이 깎입니다."]
    flip = verify.alignment_check(a, "3년 이하 밀리면 나중에 받는 연금액이 깎입니다.", duration=5.0)
    assert flip["polarity_ok"] is False and flip["pass"] is False and "polarity" in flip["fail_reasons"]
    # ③ 숫자 변조(119→191) 즉시 FAIL
    b = ["밀린 보험료는 최대 119개월까지 추가 납부 가능합니다."]
    num = verify.alignment_check(b, "밀린 보험료는 최대 191개월까지 추가 납부 가능합니다.", duration=5.0)
    assert num["nums_ok"] is False and num["pass"] is False and "numbers" in num["fail_reasons"]
    # ④ <long pause> 태그 낭독 흔적('롱포즈'/'long pause') 즉시 FAIL
    for leak in ("밀린 보험료는 최대 백십구 개월까지 롱포즈 추가 납부 가능합니다.",
                 "밀린 보험료는 최대 백십구 개월까지 long pause 추가 납부 가능합니다."):
        t = verify.alignment_check(b, leak, duration=5.0)
        assert t["tag_leak"] is True and t["pass"] is False and "tag_leak" in t["fail_reasons"]
    # ⑤ 고유명사·약어 locked_tokens exact(pron_map 역매핑 허용)
    c = ["통영시 지원금은 아이알피 계좌로 받습니다."]
    ok = verify.alignment_check(c, "통영시 지원금은 아이알피 계좌로 받습니다.", duration=4.0,
                                locked_tokens=["통영시", "IRP"], pron_map={"IRP": "아이알피"})
    assert ok["locked_ok"] is True and ok["pass"] is True
    bad = verify.alignment_check(c, "통양시 지원금은 아이알피 계좌로 받습니다.", duration=4.0,
                                 locked_tokens=["통영시", "IRP"], pron_map={"IRP": "아이알피"})
    assert bad["locked_ok"] is False and bad["pass"] is False and "locked" in bad["fail_reasons"]
    # ⑥ 말속도 0.13~0.30초/정규화글자(1.0x WAV duration) 벗어나면 FAIL
    fast = verify.alignment_check(c, "통영시 지원금은 아이알피 계좌로 받습니다.", duration=0.5)
    slow = verify.alignment_check(c, "통영시 지원금은 아이알피 계좌로 받습니다.", duration=20.0)
    assert fast["dur_ok"] is False and fast["pass"] is False and slow["dur_ok"] is False
    # ⑦ 1글자 비핵심 치환은 컷 0.90~0.93 이면 통과·WARN (컷별 best-window)
    base1 = "환급 신청은 홈택스에서 하루면 끝나니 미리 준비하시면 좋습니다."
    base2 = "기간이 지나면 추가 접수가 어려우니 서둘러 신청하시기 바랍니다."
    d = ["전기요금을 아끼는 세 가지 방법", base1, base2]
    near = verify.alignment_check(d, " ".join(["전기요금을 아끼가 세 가지 방법", base1, base2]), duration=15.0)
    assert 0.90 <= near["min_cut_sim"] < 0.93 and near["pass"] is True and near["warnings"]


def test_tts_preflight_lint_hard_checks():
    script, _ = script_gen.validate_script(_raw_script(5), _fake_post())
    assert tts.preflight_lint(script["cuts"]) == []
    # 발화형에 영문자·숫자·금지 기호가 남으면 0원 린트에서 반려
    cuts = [dict(c) for c in script["cuts"]]
    cuts[0]["tts_text"] = cuts[0]["tts_text"].replace("십이월", "12월")
    assert any("숫자 잔존" in e for e in tts.preflight_lint(cuts))
    cuts2 = [dict(c) for c in script["cuts"]]
    cuts2[0]["tts_text"] = "IRP 계좌로 십만 원을 넣으면 세액공제가 됩니다."
    assert any("영문자" in e for e in tts.preflight_lint(cuts2))
    cuts3 = [dict(c) for c in script["cuts"]]
    cuts3[0]["tts_hint"] = "짧음."
    assert any("길이" in e for e in tts.preflight_lint(cuts3))
    cuts4 = [dict(c) for c in script["cuts"]]
    cuts4[1]["tts_hint"] = "1 2 3 4 숫자가 네 개나 들어간 문장입니다."
    assert any("숫자 토큰" in e for e in tts.preflight_lint(cuts4))
    # 총 길이 상한(300자)
    cuts5 = [dict(c) for c in script["cuts"]]
    cuts5[-1] = dict(cuts5[-1], tts_hint=cuts5[-1]["tts_hint"] + "가" * 100)
    assert any("전체 발화 길이" in e for e in tts.preflight_lint(cuts5))
    # <long pause> 결합 전 실행 — build_tts_text 결과에는 태그가 들어가지만 린트는 컷별 발화문만 본다
    assert "<long pause>" in tts.build_tts_text([c["tts_text"] for c in script["cuts"]])


def test_script_prompt_contains_required_tts_rules():
    prompt = script_gen.build_prompt(_fake_post())
    assert "[TTS 대본 필수 규칙]" in prompt
    for line in (
        "1) 본문 5~6컷, 각 컷은 1문장만. 컷당 25~45자(최대 50자). 아웃트로(57자) 포함 전체 300자 이내.",
        "2) 금액·날짜·비율·측정·법적 수치만 아라비아 숫자로 쓰고 %·℃ 기호는 그대로 둔다.",
        "3) 컷당 숫자 토큰은 2개 이하(3개 초과 금지), 쉼표는 1개 이하.",
        "4) 금지 문자: 영문자, 괄호()[]{} , 모든 따옴표, ~ · → / ! (문장 끝 제외), 이모지, 마크다운, <태그>.",
        "5) 문장은 반드시 마침표(.)로 끝낸다.",
    ):
        assert line in prompt
    assert "IRP→아이알피" in prompt
    assert config.MIN_TTS_TEXT_CHARS == 25 and config.MAX_TTS_TEXT_CHARS == 50
    assert config.MAX_NUMBER_TOKENS_PER_CUT == 3 and config.MAX_COMMAS_PER_CUT == 1


def _write_tone_wav_freq(path: Path, segments: list[tuple[float, float, float, float]], total: float, sr: int = 24000):
    x = np.zeros(int(total * sr), dtype=np.float32)
    for start, end, amp, freq in segments:
        n = int((end - start) * sr)
        t = np.arange(n) / sr
        x[int(start * sr):int(start * sr) + n] = amp * np.sin(2 * np.pi * freq * t)
    pcm = np.clip(np.round(x * 32767), -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 없음")
def test_split_cuts_extends_last_cut_tail_backwards_only(tmp_path):
    # 2026-12-29: tail_clip FAIL 이면 끝점을 뒤쪽으로만 0~+0.18초 연장해 재검사 → 통과해야 한다
    wav = tmp_path / "full.wav"
    _write_tone_wav(wav, [(0.0, 0.30, 0.3), (0.80, 1.60, 0.3)], total=1.90)
    whisper = {"model": "fake", "text": "가나다라 마바사아", "words": [
        {"word": "가나다라", "start": 0.02, "end": 0.28},
        {"word": "마바사아", "start": 0.82, "end": 1.08}]}
    _meta, report = verify.split_cuts(wav, whisper, _two_cuts(), tmp_path / "audio", log=lambda *a, **k: None)
    c0, c1 = report["cut_checks"]
    assert c0["pass"] is True
    assert c1["pass"] is True and c1["decay_pass"] is True and c1["decay_grade"] in ("pass", "warn")
    assert 0.0 < c1["tail_extended_sec"] <= config.TAIL_EXTEND_MAX_SEC + 1e-6
    assert c1["offset_1.0x"] + c1["tail_kept_1.0x"] <= 1.90
    assert report["all_pass"] is True
    # 다음 컷 첫 단어 시작 -0.03초 클램프 상수와 ±0.6초 경계 탐색 기본값
    assert config.TAIL_NEXT_CLAMP_SEC == 0.03 and config.BOUNDARY_SEARCH_SEC == 0.6


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 없음")
def test_splice_cut_rms_match_and_crossfade(tmp_path):
    # 단일 컷 재합성 스플라이스: RMS ±1.5dB 매칭 · 15~30ms 코사인 크로스페이드
    full = tmp_path / "full.wav"
    _write_tone_wav_freq(full, [(0.0, 0.30, 0.3, 440.0), (0.80, 1.10, 0.2, 330.0)], total=1.80)
    cut_wav = tmp_path / "cut.wav"
    _write_tone_wav_freq(cut_wav, [(0.10, 0.40, 0.02, 330.0)], total=0.60)   # 훨씬 작은 레벨로 재합성됨
    spans = [{"index": 0, "start": 0.02, "end": 0.28}, {"index": 1, "start": 0.82, "end": 1.08}]
    out = tmp_path / "spliced.wav"
    info = verify.splice_cut(full, cut_wav, 1, spans, out, log=lambda *a, **k: None)
    assert out.is_file() and info["rms_ok"] is True and abs(info["rms_diff_db"]) <= config.SPLICE_RMS_TOL_DB
    assert 15 <= info["crossfade_ms"] <= 30
    assert abs(info["rms_after_db"] - info["rms_orig_db"]) <= 1.5
    # 교체 후 슬롯 안 발화 RMS 가 원본 수준으로 맞춰졌는지 실제 파형으로 확인
    x = verify.decode_mono(out, config.FS)
    orig = verify.decode_mono(full, config.FS)
    assert len(x) > int(0.55 * config.FS)
    seg_db = verify._active_rms_db(x[int(0.55 * config.FS):int(1.05 * config.FS)], config.FS)
    orig_db = verify._active_rms_db(orig[int(0.80 * config.FS):int(1.10 * config.FS)], config.FS)
    assert abs(seg_db - orig_db) <= 1.5
    # 크로스페이드 구간에 큰 클릭(샘플 점프)이 없다
    joint = int(info["slot"][0] * config.FS)
    diffs = np.abs(np.diff(x[max(0, joint - 2000): joint + 2000]))
    assert float(diffs.max()) < 0.1


def test_render_timeline_plan_pads_video_and_audio_together():
    # 패딩 전 A/V≤0.05s · MP4 끝 0.2초 무음 패딩은 영상(nframes/FPS)·오디오(total)를 함께 연장
    assert config.END_PAD_SEC == 0.2 and config.AV_MAX_DIFF_SEC == 0.05
    meta = {"scenes": [
        {"id": "s1_hook", "tts_text": "a", "duration": 2.13, "steps": [{"start": 0.0, "end": 2.13, "lines": ["a"], "cue": "", "hl": []}]},
        {"id": "s2", "tts_text": "b", "duration": 3.47, "steps": [{"start": 0.0, "end": 3.47, "lines": ["b"], "cue": "", "hl": []}]},
    ]}
    plan = render.timeline_plan(meta)
    tl, pre, total = plan["timeline"], plan["duration_prepad"], plan["total"]
    assert total == round(pre + 0.2, 3)
    assert plan["av_diff_pre"] <= 0.05 and plan["av_diff_post"] <= 0.05
    # 영상 길이(nframes/FPS)와 오디오 길이(total) 차이(패딩 후) ≤0.05s
    assert abs(plan["nframes"] / config.FPS - total) <= 0.05
    # 자막 시각은 ffprobe 실측 duration 누적
    assert tl[0]["start"] == config.LEAD
    assert abs(tl[1]["start"] - (config.LEAD + 2.13 + config.GAP)) < 1e-6
    assert pre == round(config.LEAD + 2.13 + config.GAP + 3.47 + config.TAIL, 3)
    assert tl[1]["end"] + config.TAIL + config.END_PAD_SEC == total


# ================================================================ 카톡 대화형 2인 쇼츠(2026-12-30 기본 템플릿)
def _kakao_raw() -> dict:
    """샘플 2탄(건강보험료) 대본을 카톡 대화형 JSON 계약으로 옮긴 픽스처 — 게이트를 통과한다."""
    return {
        "youtube_title": "퇴직 후 건강보험료 0원 만드는 법! 2027년 보험료 줄이는 꿀팁",
        "description_lines": ["퇴직 후 건강보험료 0원으로 줄이는 방법", "임의계속가입 36개월 반값 조건"],
        "hashtags": ["#건강보험료", "#퇴직후건강보험", "#피부양자"],
        "topic": "퇴직 후 건강보험료",
        "comment_options": ["피부양자 등록", "임의계속가입"],
        "chat_title": "건강보험공단",
        "noti": {"title": "퇴직 후 건강보험료 0원 만드는 법", "msg": "소득 2,000만 원 이하라면 피부양자 0원!",
                 "msg_hl": "피부양자 0원", "app": "건강보험공단 · 지금", "time": "오후 7:02"},
        "turns": [
            {"speaker": "other", "tts_text": "퇴직하고 건강보험료 0원이나 반값으로 줄이는 법 알고 계셨나요?",
             "lines": ["퇴직하고 건강보험료 0원이나", "반값으로 줄이는 법", "알고 계셨나요?"], "hl": ["반값"], "em": ["0원"]},
            {"speaker": "me", "tts_text": "에이, 퇴직하면 무조건 비싸게 내는 거 아니야?",
             "lines": ["에이, 퇴직하면 무조건", "비싸게 내는 거 아니야?"], "hl": [], "em": []},
            {"speaker": "other", "tts_text": "소득 2,000만 원 이하라면 가족 피부양자로 보험료 0원이에요!",
             "lines": ["소득 2,000만 원 이하라면", "가족 피부양자로", "보험료 0원이에요!"], "hl": [], "em": ["0원"]},
            {"speaker": "me", "tts_text": "2,000만 원 넘으면 어떡해요?",
             "lines": ["2,000만 원 넘으면", "어떡해요?"], "hl": [], "em": []},
            {"speaker": "other", "tts_text": "임의계속가입 신청하면 36개월간 반값만 내면 돼요.",
             "lines": ["임의계속가입 신청하면", "36개월간 반값만 내면 돼요."], "hl": [], "em": ["36개월"]},
            {"speaker": "other", "tts_text": "단, 첫 지역보험료 납부기한에서 2개월 지나기 전에 꼭 신청하세요!",
             "lines": ["첫 지역보험료 납부기한에서", "2개월 지나기 전에 꼭 신청하세요!"], "hl": ["첫 지역보험료 납부기한"], "em": ["2개월"]},
        ],
        "outro": {"tts_text": "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.",
                  "badge": "2027년 건강보험료율", "big": "7.19% 동결!",
                  "sub": "더 자세한 조건은 프로필 생활콕에서 확인하세요"},
    }


def _kakao_post(**over) -> dict:
    return _fake_post(slug="health-insurance-after-retirement-2027", date="2026-12-30", **over)


def test_kakao_template_files_and_rules_preserved_for_rollback():
    # 2026-12-31 result_first 가 기본이 되었지만 카톡 템플릿은 롤백용으로 그대로 보존한다.
    assert config.KAKAO_SPEED == 1.32 and config.ATEMPO == 1.20   # 1.32배속(카톡) / 레거시 1.20 유지
    assert config.KAKAO_SPEAKER_VOICES == {"other": "Zephyr", "me": "Puck"}
    assert config.KAKAO_TEMPLATE_HTML.is_file()
    assert (ROOT / "scripts" / "shorts" / "kakao.py").is_file()
    for f in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf", "Pretendard-ExtraBold.ttf", "Pretendard-Black.ttf",
              "BlackHanSans-Regular.ttf"):
        assert (config.KAKAO_FONT_DIR / f).is_file(), f           # 저장소 번들 폰트(외부 다운로드 0)


def test_kakao_validate_dialogue_accepts_sample_and_normalizes():
    script, errors = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    assert errors == [] and script is not None
    assert script["template"] == "kakao" and len(script["turns"]) == 6 and len(kakao.dialogue_turns(script)) == 7
    assert [t["speaker"] for t in script["turns"]] == ["other", "me", "other", "me", "other", "other"]
    # 화면 글자는 아라비아 숫자 그대로, TTS 발화만 한글 수사로 띄어 읽기
    assert "0원" in " ".join(script["turns"][0]["lines"])
    assert script["turns"][0]["tts_text"].startswith("퇴직하고 건강보험료 영 원이나")
    assert script["turns"][0]["tts_hint"].startswith("퇴직하고 건강보험료 0원이나")
    assert script["turns"][0]["em"] == ["0원"] and script["turns"][0]["hl"] == ["반값"]
    assert script["outro"]["speaker"] == "other"                # 아웃트로 = 상대(Zephyr)
    assert script["outro"]["big"] == "7.19% 동결!"
    assert script["noti"]["msg_hl"] == "피부양자 0원"
    assert script["hook_check"]["verdict"] >= config.HOOK_MIN_VERDICT
    assert script["comment_text"].startswith(comments.GUIDE_LINE)
    assert kakao.preflight_lint(script) == []
    # 멀티스피커 호출 부품: other→'상대', me→'나'
    parts = kakao.build_multispeaker_parts(script)
    assert [lb for lb, _ in parts] == ["상대", "나", "상대", "나", "상대", "상대", "상대"]
    assert parts[0][1].startswith("퇴직하고 건강보험료 영 원이나")


def test_kakao_validate_dialogue_rejects_dialogue_rule_violations():
    raw = _kakao_raw()
    raw["turns"][0]["speaker"] = "me"                           # 첫 턴은 상대여야 함
    raw["turns"][1]["speaker"] = "me"                           # 나 연속 금지
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None
    assert any("turns[0] 은 상대(other)" in e for e in errs)
    assert any("연속" in e for e in errs)

    raw = _kakao_raw()
    raw["outro"]["tts_text"] = "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필에서 확인하세요."
    raw["outro"]["sub"] = "더 자세한 조건은 프로필에서 확인하세요"
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None and any("생활콕" in e for e in errs)

    raw = _kakao_raw()
    raw["outro"]["big"] = "9.99% 동결!"                              # tts_text 에 없는 숫자·말
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None and any("outro.big" in e for e in errs)

    # 영문 약어는 코드가 한글 발음으로 결정적 변환(IRP→아이알피) — 발화문 영문자 0
    assert kakao.repair_latin_speech("퇴직금 IRP 계좌로 ISA 이동") == "퇴직금 아이알피 계좌로 아이에스에이 이동"
    raw = _kakao_raw()
    raw["turns"][4]["tts_text"] = "퇴직금을 IRP에 넣으면 36개월간 반값만 내면 돼요."
    raw["turns"][4]["hl"] = []
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is not None and "아이알피" in _s["turns"][4]["tts_text"] and "IRP" not in _s["turns"][4]["tts_text"]
    # outro.big 의 숫자가 발화문 숫자와 같으면 표기(~·%)가 달라도 허용(배너=화면 글자)
    raw = _kakao_raw()
    raw["outro"]["tts_text"] = "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요."
    raw["outro"]["big"] = "보험료율 7.19% 동결!"
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert errs == [] and _s["outro"]["big"] == "보험료율 7.19% 동결!"

    raw = _kakao_raw()
    raw["turns"] = raw["turns"][:2]                             # 말풍선 2개뿐(최소 5개)
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None and any("최소 5개" in e for e in errs)

    raw = _kakao_raw()
    raw["turns"][2]["tts_text"] = "소득 2,000만 원 이하라면 가족 피부양자로 보험료 0원이에요! 그리고 더 있어요."
    raw["turns"][2]["tts_text"] = "소득 2,000만 원 이하라면 가족 피부양자로 보험료 0원이에요. 그리고 더 있어요."
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None and any("1컷 1문장" in e for e in errs)


def test_kakao_validate_dialogue_enforces_total_length_and_prompt_rules():
    raw = _kakao_raw()
    for t in raw["turns"]:
        t["tts_text"] = t["tts_text"][:-1] + " 정말로 꼭 확인해야 합니다" + t["tts_text"][-1]
    prompt = kakao.build_prompt(_fake_post())
    for kw in ("카카오톡 대화형", "speaker", "other", "me", "chat_title", "noti", "outro", "생활콕", "300자",
               "1컷 1문장", "hl", "em", "훅"):
        assert kw in prompt, kw
    _s, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert _s is None and any("전체 발화 길이" in e for e in errs)


def test_kakao_generate_dialogue_retries_with_feedback_until_gate_passes():
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        raw = _kakao_raw()
        if len(calls) == 1:
            raw["turns"][0]["speaker"] = "me"
        return {"ok": True, "provider": "fake", "model": "fake", "text": json.dumps(raw, ensure_ascii=False)}

    script, trace = kakao.generate_dialogue(_kakao_post(), llm_call=fake_llm, log=lambda *a, **k: None)
    assert len(calls) == 2 and trace["attempts"] == 2 and trace["errors_seen"]
    assert "이전 응답의 오류" not in calls[0] and "이전 응답의 오류" in calls[1]
    assert script["template"] == "kakao" and len(script["turns"]) == 6


def test_kakao_multispeaker_payload_and_single_call_synthesize(tmp_path, monkeypatch):
    parts = [("상대", "첫 문장입니다."), ("나", "둘째 질문이야?"), ("상대", "셋째 문장입니다.")]
    voices = {"상대": "Zephyr", "나": "Puck"}
    payload = tts.build_multispeaker_payload(parts, voices=voices)
    cparts = payload["contents"][0]["parts"]
    assert [p["speechMetadata"]["speaker"] for p in cparts] == ["상대", "나", "상대"]
    assert cparts[0]["text"] == f"첫 문장입니다. {config.TTS_PART_PAUSE}" and cparts[1]["text"].endswith(config.TTS_PART_PAUSE)
    assert cparts[2]["text"] == "셋째 문장입니다."
    swc = payload["generationConfig"]["speechConfig"]["multiSpeakerVoiceConfig"]["speakerVoiceConfigs"]
    assert swc == [{"speaker": "상대", "voiceConfig": {"voice": "Zephyr"}},
                   {"speaker": "나", "voiceConfig": {"voice": "Puck"}}]
    assert payload["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert "voiceConfig" not in payload["generationConfig"]["speechConfig"]   # 단일 voiceConfig 아님

    # synthesize_dialogue — 영상당 정확히 1회 호출·상태 카운트 1 증가
    calls = []

    class _R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"candidates": []}'

    def fake_generate(payload, *, model, key=None, timeout=0):
        calls.append(model)
        return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"inlineData": {"mimeType": "audio/wav",
                "data": base64.b64encode(b"RIFFxxxxWAVE").decode()}}]}}]}

    saved = {}
    monkeypatch.setattr(tts, "_generate", fake_generate)
    monkeypatch.setattr(tts, "save_response_wav", lambda resp, out_wav, wd: (
        saved.update(out=str(out_wav)) or {"mime": "audio/wav", "finish": "STOP", "duration": 12.0, "bytes": 100}))
    st = shorts_state.default_state()
    info = tts.synthesize_dialogue(parts, work_dir=tmp_path / "raw", out_wav=tmp_path / "full.wav", state=st,
                                   date="2026-12-30", log=lambda *a, **k: None)
    assert calls == [config.TTS_MODELS[0]] and info["mode"] == "multiSpeakerVoiceConfig"
    assert info["voices"] == {config.KAKAO_SPEAKER_LABELS["other"]: "Zephyr", config.KAKAO_SPEAKER_LABELS["me"]: "Puck"}
    assert shorts_state.tts_count(st, "2026-12-30", config.TTS_MODELS[0]) == 1

    # 429 → TTSQuotaError + 해당 모델 exhausted 표시(자동 재시도 없음)
    def quota_generate(payload, *, model, key=None, timeout=0):
        raise tts.TTSQuotaError("HTTP 429: quota")

    monkeypatch.setattr(tts, "_generate", quota_generate)
    with pytest.raises(tts.TTSQuotaError):
        tts.synthesize_dialogue(parts, work_dir=tmp_path / "raw", out_wav=tmp_path / "full.wav", state=st,
                                date="2026-12-30", log=lambda *a, **k: None)
    assert shorts_state.is_model_exhausted(st, "2026-12-30", config.TTS_MODELS[0])
    with pytest.raises(tts.TTSQuotaError):
        tts.synthesize_dialogue(parts, work_dir=tmp_path / "raw", out_wav=tmp_path / "full.wav", state=st,
                                date="2026-12-30", log=lambda *a, **k: None)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 필요(CI 기본 러너에는 없음)")
def test_kakao_timeline_audio_and_html_build(tmp_path):
    spans = [{"index": i, "start": i * 4.0, "end": i * 4.0 + 3.2} for i in range(7)]
    tl = kakao.build_timeline(spans, dur_voice_1x=29.0)
    assert tl["speed"] == 1.32 and tl["lead"] == 0.25 and tl["tail"] == 2.2
    assert tl["turns"][0]["speech_start"] == round(0.25, 3)
    assert tl["turns"][1]["speech_start"] == round(0.25 + 4.0 / 1.32, 3)
    assert tl["turns"][0]["appear"] == round(max(0.05, tl["turns"][0]["speech_start"] - 0.12), 3)
    assert tl["outro_appear"] == tl["turns"][-1]["appear"]
    assert tl["noti_in"] == list(config.KAKAO_NOTI_IN)
    assert tl["noti_out"][0] == round(max(0.6, tl["turns"][0]["speech_end"] - 0.05), 3)
    assert tl["total"] == round(0.25 + 29.0 / 1.32 + 2.2, 3)

    # 1.32x 음성(합성 톤) → 최종 오디오: 길이=total, 효과음 피크 -26dBFS 안팎
    sr = config.KAKAO_AUDIO_SR
    tone = 0.6 * np.sin(2 * np.pi * 440 * np.arange(int((29.0 / 1.32) * sr)) / sr).astype(np.float32)
    voice_wav = tmp_path / "voice.wav"
    kakao.write_wav_stereo(voice_wav, tone, sr)
    final = tmp_path / "final.wav"
    info = kakao.build_final_audio(voice_wav, tl, final, sr=sr)
    assert abs(info["seconds"] - tl["total"]) <= 0.01
    with wave.open(str(final), "rb") as w:
        assert w.getnchannels() == 2 and w.getframerate() == sr
        assert abs(w.getnframes() / sr - tl["total"]) <= 0.01
    for name in ("pop", "ding", "chime"):
        assert 0.02 < config.KAKAO_SFX_PEAKS[name] < 0.08          # 소리 작게(-26dBFS 안팎)

    # HTML — 말풍선 6개·헤더·알림·아웃트로·안읽음·타임스탬프
    script, _ = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    html_text = kakao.build_html(script, tl, "2026-12-30")
    for tok in ("__FONT_DIR__", "__ROWS_HTML__", "__NOTI_TITLE__", "__OUTRO_BIG__", "__DAYCHIP__"):
        assert tok not in html_text
    assert html_text.count('class="row') == 6 and 'id="row5"' in html_text and 'id="row6"' not in html_text
    assert "건강보험공단" in html_text and "2026년 12월 30일 수요일" in html_text
    assert '<span class="red big">0원</span>' in html_text and '<span class="hl">반값</span>' in html_text
    assert "<b>피부양자 0원</b>" in html_text
    assert '<span class="num">7.19%</span> 동결!' in html_text
    assert 'id="unread1"' in html_text and 'id="unread3"' in html_text
    assert "오후 7:03" in html_text and "오후 7:04" in html_text
    tl_js = kakao.build_tl_js(script, tl)
    assert set(tl_js["unread"].keys()) == {"1", "3"} and tl_js["unread"]["1"] == tl["turns"][2]["appear"]
    assert len(tl_js["turns"]) == 7


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 필요(CI 기본 러너에는 없음)")
def test_kakao_refine_turn_spans_snaps_to_quiet_gaps(tmp_path):
    sr = config.FS
    def tone(sec, amp=0.5):
        return amp * np.sin(2 * np.pi * 330 * np.arange(int(sec * sr)) / sr).astype(np.float32)
    x = np.concatenate([tone(2.0), np.zeros(int(0.5 * sr), np.float32), tone(2.0),
                        np.zeros(int(0.5 * sr), np.float32), tone(1.5)])
    wav = tmp_path / "full_1.0x.wav"
    verify.write_wav(wav, x, sr)
    spans = [{"index": 0, "start": 0.0, "end": 2.3}, {"index": 1, "start": 2.2, "end": 4.6},
             {"index": 2, "start": 5.0, "end": 7.0}]
    refined = kakao.refine_turn_spans(wav, spans, dur=len(x) / sr, log=lambda *a, **k: None)
    assert refined is not None and len(refined) == 3
    assert refined[0]["start"] == 0.0 and abs(refined[0]["end"] - 2.0) <= 0.05
    assert abs(refined[1]["start"] - 2.5) <= 0.05 and abs(refined[1]["end"] - 4.5) <= 0.05
    assert abs(refined[2]["start"] - 5.0) <= 0.05
    assert refined[0]["end"] <= refined[1]["start"] and refined[1]["end"] <= refined[2]["start"]
    # 긴 무음이 없으면 None(Whisper 시각을 그대로 쓰게)
    x2 = tone(4.0)
    wav2 = tmp_path / "flat.wav"
    verify.write_wav(wav2, x2, sr)
    assert kakao.refine_turn_spans(wav2, spans[:2], dur=4.0, log=lambda *a, **k: None) is None


def test_kakao_time_step_and_daychip():
    assert kakao._time_next("오후 7:02") == "오후 7:03"
    assert kakao._time_next("오전 11:59") == "오후 12:00"
    assert kakao._time_next("오후 12:30") == "오후 12:31"
    assert kakao._time_next("이상한 값") == config.KAKAO_NOTI_TIME_DEFAULT
    assert kakao.daychip_text("2026-12-30") == "2026년 12월 30일 수요일"


def test_kakao_resume_script_is_reused_without_llm(tmp_path):
    work = tmp_path / "2026-12-30" / "a"
    work.mkdir(parents=True)
    script, _ = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    (work / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    loaded = pipeline._load_resumed_script(work)
    assert loaded is not None and loaded["template"] == "kakao" and len(loaded["turns"]) == 6
    (work / "script.json").write_text(json.dumps({"template": "kakao"}), encoding="utf-8")
    assert pipeline._load_resumed_script(work) is None          # turns 없으면 재사용 안 함


def test_alignment_pron_map_unifies_hangul_and_latin_acronym_transcripts():
    # Whisper 가 TTS '아이알피'를 'IRP' 로 적어도 pron_map 쌍이 있으면 같은 표기로 통일해 통과한다(2026-12-30 IRP 실사고)
    texts = ["퇴직금을 아이알피 계좌로 받으면 세금 최대 50%까지 깎아주는 거 아셨나요?"]
    got = "퇴직금을 IRP 계좌로 받으면 세금 최대 50%까지 깎아주는 거 아셨나요?"
    no_map = verify.alignment_check(texts, got, duration=8.0)
    assert no_map["pass"] is False and no_map["min_cut_sim"] < 0.90
    ok = verify.alignment_check(texts, got, duration=8.0, locked_tokens=["IRP"], pron_map={"아이알피": "IRP"})
    assert ok["pass"] is True and ok["min_cut_sim"] == 1.0 and ok["locked_ok"] is True
    # kakao 게이트는 영문 약어를 고칠 때 pron_map·locked_tokens 를 자동으로 채운다
    raw = _kakao_raw()
    raw["turns"][4]["tts_text"] = "퇴직금을 IRP에 넣으면 36개월간 반값만 내면 돼요."
    script, errs = kakao.validate_dialogue(raw, _kakao_post())
    assert errs == [] and script["pron_map"] == {"아이알피": "IRP"} and "IRP" in script["locked_tokens"]


def test_pipeline_kakao_dry_run_with_fakes(tmp_path, monkeypatch):
    _make_site(tmp_path)
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "kakao")   # 카톡 템플릿은 롤백용 — SHORTS_TEMPLATE 로 고른다
    script, _ = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}
    monkeypatch.setattr(pipeline.kakao, "generate_dialogue",
                        lambda post, comment_style_index=0, log=print: (script, script["_meta"]))
    synth_calls = []

    def fake_dialogue_synth(parts, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        synth_calls.append(parts)
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 29.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize_dialogue", fake_dialogue_synth)
    monkeypatch.setattr(pipeline.tts, "probe_duration", lambda p: 29.0)
    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best())
    monkeypatch.setattr(pipeline.verify, "cut_spans",
                        lambda texts, words, log=print: [{"index": i, "start": i * 4.0, "end": i * 4.0 + 3.0}
                                                         for i in range(len(texts))])
    monkeypatch.setattr(pipeline.kakao, "refine_turn_spans", lambda wav, spans, dur=None, log=print: None)

    def fake_render(script, audio_info, post, out_mp4, work_dir, log=print):
        Path(out_mp4).write_bytes(b"mp4")
        tl = kakao.build_timeline(audio_info["spans"], audio_info["duration"])
        return {"mp4": str(out_mp4), "duration": tl["total"], "bytes": 3, "width": 1080, "height": 1920,
                "frames": {}, "timeline": tl, "av_diff": 0.0}

    monkeypatch.setattr(pipeline.kakao, "render_video", fake_render)
    monkeypatch.setattr(pipeline.kakao, "verify_final_audio",
                        lambda mp4, texts, tl, work, log=print, **kw: {"ok": True, "similarity": 1.0})

    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "ok" and report["selected"] == ["a"]
    res = report["results"][0]
    assert res["status"] == "rendered" and res["script"]["template"] == "kakao"
    assert res["script"]["turns"] == 7 and res["video"]["width"] == 1080
    assert res["youtube"]["title"].endswith("#Shorts")
    assert len(synth_calls) == 1 and len(synth_calls[0]) == 7          # 2인 TTS 1회 호출
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.tts_total(st, posts.quota_day_kst()) >= 1
    assert not shorts_state.is_uploaded(st, "2026-12-27", "a")
    assert (tmp_path / "work" / "2026-12-27" / "a" / "script.json").is_file()


def test_pipeline_kakao_alignment_failure_never_recalls_tts(tmp_path, monkeypatch):
    _make_site(tmp_path)
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "kakao")   # 카톡 템플릿은 롤백용 — SHORTS_TEMPLATE 로 고른다
    script, _ = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    monkeypatch.setattr(pipeline.kakao, "generate_dialogue",
                        lambda post, comment_style_index=0, log=print: (script, {"attempts": 1}))
    synth_calls = []

    def fake_dialogue_synth(parts, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        synth_calls.append(1)
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 29.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize_dialogue", fake_dialogue_synth)

    def bad_align(texts):
        al = _pass_align(texts)
        al.update({"pass": False, "coverage": 0.72, "min_cut_sim": 0.70, "fail_reasons": ["coverage", "cut_sim"]})
        return al

    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best(bad_align))
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "failed" and len(synth_calls) == 1     # TTS 재호출 없음(무료 한도 보호)
    res = report["results"][0]
    assert res["error"] == "audio_verify_failed"
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.failure_reason(st, "2026-12-27", "a") == "audio_verify_failed"
    assert shorts_state.tts_count(st, posts.quota_day_kst(), config.TTS_MODELS[0]) == 1


def test_pipeline_kakao_tts_quota_stops_cleanly(tmp_path, monkeypatch):
    _make_site(tmp_path)
    monkeypatch.setattr(config, "SHORTS_TEMPLATE", "kakao")   # 카톡 템플릿은 롤백용 — SHORTS_TEMPLATE 로 고른다
    script, _ = kakao.validate_dialogue(_kakao_raw(), _kakao_post())
    monkeypatch.setattr(pipeline.kakao, "generate_dialogue",
                        lambda post, comment_style_index=0, log=print: (script, {"attempts": 1}))

    def quota_synth(parts, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        raise tts.TTSQuotaError("HTTP 429: quota")

    monkeypatch.setattr(pipeline.tts, "synthesize_dialogue", quota_synth)
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "quota" and report["results"][0]["status"] == "quota"
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.failure_reason(st, "2026-12-27", "a") == "tts_quota"


def test_requirements_and_runtime_bootstrap_playwright_for_kakao_render():
    # GitHub App 에 workflows 파일 쓰기 권한이 없어 워크플로를 고칠 수 없으므로,
    # requirements.txt 의 playwright 설치 + 첫 렌더 때 Chromium 자동 설치(_launch_chromium)로 동작한다.
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "playwright==" in req
    src = (ROOT / "scripts" / "shorts" / "kakao.py").read_text(encoding="utf-8")
    assert "playwright" in src and "install" in src and "def _launch_chromium" in src
    assert "--with-deps" in src


# ---------------------------------------------------------------- 결과 우선 카드형(result_first, 2026-12-31 기본 템플릿)
def _result_first_raw() -> dict:
    return {
        "youtube_title": "퇴직 후 건강보험료 0원! 모르고 그냥 내면 손해 봅니다",
        "description_lines": ["퇴직 후 건강보험료 0원으로 줄이는 방법", "임의계속가입 36개월 반값 조건"],
        "hashtags": ["#건강보험료", "#퇴직후건강보험", "#피부양자"],
        "topic": "퇴직 후 건강보험료",
        "comment_options": ["피부양자 등록", "임의계속가입"],
        "hook": "퇴직 후 건강보험료, 0원으로 줄이는 조건 3가지 아셨나요?",
        "cards": {
            "topic_lines": ["퇴직 후", "건강보험료"],
            "result_label": "매달 내는 건보료", "result_value": "0원", "result_tag": "2027 기준",
            "headline": "딱 3가지만 기억하세요!", "headline_hl": "3가지",
            "chips": ["소득", "재산", "가족"],
            "source": "2027년 기준 · 출처 국민건강보험공단 피부양자 안내",
            "summary_title": "퇴직 후 건강보험료 0원 조건 3가지", "summary_title_hl": "0원",
            "kicker": "2027년 기준 · 피부양자 인정기준",
            "title": "이 3가지만 맞으면 0원", "title_hl": "0원",
            "points": [
                {"kw": "소득", "val": "연 2,000만 원 이하", "val_hl": "2,000만 원",
                 "sub": "사업·금융·연금·근로·기타소득 합산", "sub_hl": ""},
                {"kw": "재산", "val": "과표 5억 4,000만 원 이하", "val_hl": "5억 4,000만 원",
                 "sub": "시가 아닌 재산세 과표 기준", "sub_hl": ""},
                {"kw": "가족", "val": "직장가입자의 가족", "val_hl": "",
                 "sub": "배우자·직계존비속 · 90일 내 신고 시 소급", "sub_hl": "90일"},
            ],
            "note": "국민연금 같은 공적연금도 받은 금액 전부 소득에 합산",
        },
        "point_tts": ["피부양자 소득 요건은 합계 연 2,000만 원 이하이면 됩니다.",
                      "재산은 시가가 아니라 재산세 과표 5억 4,000만 원 이하가 기준입니다.",
                      "가족은 직장가입자의 배우자와 직계존비속이고 90일 안에 신고하면 소급됩니다."],
        "outro_tts": "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.",
        "locked_tokens": [], "pron_map": {},
    }


def _result_first_post(**over) -> dict:
    return _fake_post(
        slug="health-insurance-after-retirement-2027", date="2026-12-30",
        title="퇴직 후 건강보험 임의계속가입 vs 피부양자, 2027년 보험료 비교",
        body_text=("퇴직 후 건강보험료는 피부양자 0원, 소득 연 2,000만 원 이하, 재산세 과표 5억 4,000만 원 이하, "
                   "90일 내 신고, 2027년 7.19% 동결, 임의계속가입 36개월."),
        **over)


def test_result_first_is_default_template_and_kakao_preserved():
    assert config.SHORTS_TEMPLATE == "result_first"              # 결과 우선 카드형 = 기본 템플릿(2026-12-31 근 님 승인)
    assert config._DEFAULT_SHORTS_TEMPLATE == "result_first"
    assert config.RESULT_FIRST_SPEED == 1.32
    assert config.RESULT_FIRST_TOTAL_CUTS == 5 and config.RESULT_FIRST_POINT_COUNT == 3
    assert config.RESULT_FIRST_TEMPLATE_HTML.is_file()
    for f in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf", "Pretendard-ExtraBold.ttf", "Pretendard-Black.ttf"):
        assert (config.RESULT_FIRST_FONT_DIR / f).is_file(), f
    assert pipeline._is_result_first() and not pipeline._is_kakao()
    # 롤백용 카톡 템플릿 파일은 삭제하지 않고 그대로 보존한다
    assert (ROOT / "scripts" / "shorts" / "kakao.py").is_file() and config.KAKAO_TEMPLATE_HTML.is_file()


def test_result_first_validate_accepts_sample_and_normalizes():
    script, errors = result_first.validate_script(_result_first_raw(), _result_first_post())
    assert errors == [] and script is not None
    assert script["template"] == "result_first" and len(script["cuts"]) == 5
    assert [c["role"] for c in script["cuts"]] == ["hook", "point", "point", "point", "outro"]
    assert [c["id"] for c in script["cuts"]] == ["hook", "point1", "point2", "point3", "outro"]
    # 화면 글자는 아라비아 숫자 그대로, TTS 발화만 한글 수사로 띄어 읽기
    assert "0원" in script["cards"]["result_value"]
    assert script["cuts"][0]["tts_text"].startswith("퇴직 후 건강보험료, 영 원으로")
    assert script["cuts"][0]["tts_hint"].startswith("퇴직 후 건강보험료, 0원으로")
    assert script["cuts"][1]["tts_text"].startswith("피부양자 소득 요건은 합계 연 이천만 원")
    assert script["cuts"][-1]["tts_text"].endswith("프로필 생활콕에서 확인하세요.")
    assert script["cards"]["points"][0]["val_hl"] == "2,000만 원"
    assert script["hook_check"]["verdict"] >= config.HOOK_MIN_VERDICT
    assert script["comment_text"].startswith(comments.GUIDE_LINE)
    assert result_first.preflight_lint(script) == []
    assert sum(len(t) for t in result_first.tts_hints(script)) <= config.MAX_SCRIPT_TTS_CHARS


def test_result_first_validate_rejects_card_and_narration_violations():
    raw = _result_first_raw()
    raw["cards"]["points"] = raw["cards"]["points"][:2]
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("정확히 3개" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["topic_lines"] = ["퇴직 후 건강보험료", "건강보험료"]
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("topic_lines[0]" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["result_value"] = "납부예외"                    # v2 완화: 숫자 없이도 2~5자 핵심 결론어 허용
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert errs == [] and _s is not None and _s["cards"]["result_value"] == "납부예외"

    raw = _result_first_raw()
    raw["cards"]["result_value"] = "비상1단계"                    # 5자 · 448px ≤ 520px, 라벨+결과 829px ≤ 900px
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert errs == [] and _s is not None and _s["cards"]["result_value"] == "비상1단계"

    raw = _result_first_raw()
    raw["cards"]["result_value"] = "무"                          # 한 글자짜리 결과는 반려
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("너무 짧음" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["result_value"] = "납부예외신청"                # 공백 제외 6자 > 5자
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("cards.result_value" in e and "너무 김" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["headline"] = "안전을 위해 3가지만 체크하세요!"     # 공백 제외 15자 > 14자
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("cards.headline" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["title"] = "이 3가지만 확인하면 안전해요"            # 14자 이내 · 1080px 이내 → 통과
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert errs == [] and _s is not None and _s["cards"]["title"] == "이 3가지만 확인하면 안전해요"

    raw = _result_first_raw()
    raw["cards"]["chips"] = ["소득", "재산", "집"]                # points[2].kw 와 불일치
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("chips[2]" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["points"][0]["val"] = "연 3,000만 원 이하"        # 글에 없는 숫자
    raw["cards"]["points"][0]["val_hl"] = "3,000만 원"
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("3,000" in e and "글(원문)에 없음" in e for e in errs)

    raw = _result_first_raw()
    raw["cards"]["headline"] = "딱 세 가지만 기억하세요 정말 중요합니다!"   # 16자 초과
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("cards.headline" in e for e in errs)

    raw = _result_first_raw()
    raw["outro_tts"] = "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필에서 확인하세요."
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("생활콕" in e for e in errs)

    raw = _result_first_raw()
    raw["point_tts"][0] = "피부양자 소득 요건은 이렇습니다. 합계 연 2,000만 원 이하이면 됩니다."
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("point_tts[0]" in e and "1컷 1문장" in e for e in errs)

    raw = _result_first_raw()
    raw["hook"] = "퇴직 후 건강보험료 0원 조건 3가지"
    _s, errs = result_first.validate_script(raw, _result_first_post())
    assert _s is None and any("hook" in e for e in errs)         # 문장 끝 부호 없음


def test_result_first_generate_script_retries_with_feedback_until_gate_passes():
    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        raw = _result_first_raw()
        if len(calls) == 1:
            raw["cards"]["points"] = raw["cards"]["points"][:1]
        return {"ok": True, "provider": "fake", "model": "fake", "text": json.dumps(raw, ensure_ascii=False)}

    script, trace = result_first.generate_script(_result_first_post(), llm_call=fake_llm, log=lambda *a, **k: None)
    assert len(calls) == 2 and trace["attempts"] == 2 and trace["errors_seen"]
    assert "이전 응답의 오류" not in calls[0] and "이전 응답의 오류" in calls[1]
    assert "결과 우선 카드형" in calls[0] and "topic_lines" in calls[0]
    assert script["template"] == "result_first" and len(script["cuts"]) == 5


def test_result_first_resume_script_is_reused_without_llm(tmp_path):
    work = tmp_path / "2026-12-30" / "a"
    work.mkdir(parents=True)
    script, _ = result_first.validate_script(_result_first_raw(), _result_first_post())
    (work / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    loaded = pipeline._load_resumed_script(work)
    assert loaded is not None and loaded["template"] == "result_first" and len(loaded["cuts"]) == 5
    (work / "script.json").write_text(json.dumps({"template": "result_first"}), encoding="utf-8")
    assert pipeline._load_resumed_script(work) is None           # cuts 없으면 재사용 안 함


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 필요(CI 기본 러너에는 없음)")
def test_result_first_timeline_and_final_audio(tmp_path):
    spans = [{"index": i, "start": i * 5.2, "end": i * 5.2 + 4.4} for i in range(5)]
    tl = result_first.build_timeline(spans, 27.0)
    assert tl["speed"] == 1.32 and tl["lead"] == 0.30 and tl["tail"] == 1.60
    assert tl["turns"][0]["speech_start"] == 0.30
    assert tl["scene_switch"] == round(tl["turns"][0]["speech_end"] + config.RESULT_FIRST_SCENE_SWITCH_PAD, 3)
    assert len(tl["cards_active"]) == 3
    assert tl["cards_active"][0][0] == round(max(tl["scene_switch"] + 0.20, tl["turns"][1]["appear"]), 3)
    assert abs(tl["cards_active"][0][1] - (tl["turns"][1]["speech_end"] + 0.15)) < 1e-6
    assert tl["cards_active"][2][1] < tl["outro_appear"]          # 03 카드 강조가 아웃트로 앞에서 끝난다
    assert tl["outro_appear"] == tl["turns"][4]["appear"]
    assert tl["total"] == round(0.30 + 27.0 / 1.32 + 1.60, 3)

    sr = config.RESULT_FIRST_AUDIO_SR
    tone = 0.6 * np.sin(2 * np.pi * 440 * np.arange(int((27.0 / 1.32) * sr)) / sr).astype(np.float32)
    voice_wav = tmp_path / "voice.wav"
    kakao.write_wav_stereo(voice_wav, tone, sr)
    final = tmp_path / "final.wav"
    info = result_first.build_final_audio(voice_wav, tl, final, sr=sr)
    assert abs(info["seconds"] - tl["total"]) <= 0.01
    with wave.open(str(final), "rb") as w:
        assert w.getnchannels() == 2 and w.getframerate() == sr
        assert abs(w.getnframes() / sr - tl["total"]) <= 0.01
    for name in ("pop", "ding", "chime"):
        assert 0.02 < config.RESULT_FIRST_SFX_PEAKS[name] < 0.08   # 효과음은 -26dBFS 안팎으로 작게


def test_result_first_build_html_binds_cards_and_stays_safe_and_colorless():
    script, errors = result_first.validate_script(_result_first_raw(), _result_first_post())
    assert errors == []
    tl = result_first.build_timeline([{"index": i, "start": i * 5.0, "end": i * 5.0 + 4.2} for i in range(5)], 26.0)
    html_text = result_first.build_html(script, tl, _result_first_post())
    for tok in ("__FONT_DIR__", "__TOPIC_L1__", "__TOPIC_L2__", "__RESULT_LABEL__", "__RESULT_VALUE__",
                "__RESULT_TAG_HTML__", "__HEADLINE_HTML__", "__CHIPS_HTML__", "__SOURCE__",
                "__TOPBAR_TITLE_HTML__", "__KICKER__", "__TITLE_HTML__", "__CARDS_HTML__", "__NOTE__",
                "__FOOTER_HINT__"):
        assert tok not in html_text
    # 기사 데이터 자동 바인딩: 주제 2줄 · 결과 숫자 골드 카드 · 칩 3개 · 01·02·03 번호 카드 · 각주
    assert '<span class="l1" id="hL1">퇴직 후</span>' in html_text
    assert '<span class="l2" id="hL2">건강보험료</span>' in html_text
    assert '<div class="zlbl">매달 내는 건보료</div>' in html_text
    assert '<div class="zero">0원</div>' in html_text
    assert '<div class="tag">2027 기준</div>' in html_text
    assert '딱 <span class="g">3가지</span>만 기억하세요!' in html_text
    assert html_text.count('class="chip"') == 3 and html_text.count('class="card c') == 3
    assert '<div class="num">01</div>' in html_text and '<div class="num">02</div>' in html_text and '<div class="num">03</div>' in html_text
    assert '연 <span class="n">2,000만 원</span> 이하' in html_text
    assert '과표 <span class="n">5억 4,000만 원</span> 이하' in html_text
    assert '배우자·직계존비속 · <span class="n">90일</span> 내 신고 시 소급' in html_text
    assert '<span class="b">0원</span>' in html_text              # 상단바 제목 골드 강조
    assert '이 3가지만 맞으면 <span class="g">0원</span>' in html_text
    assert "koktip.com" in html_text and "국민연금 같은 공적연금도 받은 금액 전부 소득에 합산" in html_text
    assert "2027년 기준 · 출처 국민건강보험공단 피부양자 안내" in html_text
    # 빨강·파랑 정치색 0% · 카톡 말풍선 0개
    for bad in ("#d61f2b", "#1b54c9", 'class="red', 'class="blue', 'class="bub', "fee500", "b2c7d9"):
        assert bad not in html_text
    # YouTube Shorts 안전영역(우측 120px·하단 240px): 콘텐츠 컬럼 x 60~960, 하단 바 bottom 1640 ≤ 1680
    assert ".col { position: absolute; left: 60px; top: 0; width: 900px;" in html_text
    assert config.RESULT_FIRST_SAFE_RIGHT == 960 and config.RESULT_FIRST_SAFE_BOTTOM == 1680
    assert "top: 1492px" in html_text and "height: 148px" in html_text
    tl_js = result_first.build_tl_js(script, tl)
    assert tl_js["scene_switch"] == tl["scene_switch"] and len(tl_js["cards_active"]) == 3
    assert tl_js["fps"] == config.FPS and tl_js["total"] == tl["total"]
    assert tl_js["outro_appear"] == tl["outro_appear"]


_BROWSER_QA_JS = """([safeRight, safeBottom]) => {
  const res = {fonts: [], overflow: [], safe: []};
  for (const f of document.fonts) if (f.status === 'error') res.fonts.push(f.family + ':' + f.weight);
  const range = document.createRange();
  const walker = document.createTreeWalker(document.querySelector('.stage'), NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const t = n.textContent.trim(); if (!t) continue;
    const el = n.parentElement;
    if (el.closest('.bg')) continue;
    const scene = el.closest('.scene');
    if (scene && getComputedStyle(scene).visibility === 'hidden') continue;
    range.selectNodeContents(n);
    for (const q of range.getClientRects()) {
      if (q.width < 1) continue;
      if (q.right > safeRight + 0.5 || q.bottom > safeBottom + 0.5 || q.left < -0.5 || q.top < -0.5) {
        res.safe.push(t.slice(0, 24) + ' r=' + Math.round(q.right) + ' b=' + Math.round(q.bottom));
      }
    }
    if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) {
      res.overflow.push(t.slice(0, 24) + ' sw=' + el.scrollWidth + ' cw=' + el.clientWidth);
    }
  }
  return res;
}"""


def test_result_first_browser_frames_render_png_without_overflow(tmp_path):
    """HTML→PNG 2장(훅·3줄 요약): 폰트 로딩·가로 넘침 0·Shorts 안전영역 이탈 0 (Chromium 없으면 건너뜀)."""
    script, errors = result_first.validate_script(_result_first_raw(), _result_first_post())
    assert errors == []
    spans = [{"index": i, "start": i * 5.0, "end": i * 5.0 + 4.4} for i in range(5)]
    tl = result_first.build_timeline(spans, 27.0)
    html_text = result_first.build_html(script, tl, _result_first_post())
    html_path = tmp_path / "video.html"
    html_path.write_text(html_text, encoding="utf-8")
    tl_js = result_first.build_tl_js(script, tl)
    kakao._ensure_syslibs_path()
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        browser = pw.chromium.launch(args=["--font-render-hinting=none"])
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Playwright Chromium 없음: {type(e).__name__}: {str(e)[:80]}")
    try:
        pg = browser.new_page(viewport={"width": config.W, "height": config.H})
        pg.goto(html_path.resolve().as_uri())
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(200)
        pg.evaluate("(tl) => window.initTimeline(tl)", tl_js)
        for name, sec in (("hook", 1.6), ("summary", tl["scene_switch"] + 1.2)):
            pg.evaluate("(t) => window.setTime(t)", sec)
            pg.wait_for_timeout(100)
            qa = pg.evaluate(_BROWSER_QA_JS, [config.RESULT_FIRST_SAFE_RIGHT, config.RESULT_FIRST_SAFE_BOTTOM])
            assert qa["fonts"] == [] and qa["overflow"] == [] and qa["safe"] == [], (name, qa)
            out = tmp_path / f"rf_{name}.png"
            pg.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": config.W, "height": config.H})
            im = Image.open(out)
            assert im.size == (1080, 1920) and im.mode in ("RGB", "RGBA")
            im.close()
        browser.close()
        pw.stop()
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001
            pass


def test_result_first_prompt_states_relaxed_limits_and_keyword_option():
    prompt = result_first.build_prompt(_result_first_post())
    assert "result_value" in prompt and "4~5자" in prompt and "핵심 결론어" in prompt
    assert "headline" in prompt and "14자 이내" in prompt
    assert "title" in prompt and "14자 이내" in prompt
    assert "숫자 반드시 포함" not in prompt                      # 숫자 강제 해제
    assert config.RESULT_FIRST_LIMITS["result_value"]["px"] == 520
    assert config.RESULT_FIRST_LIMITS["headline"]["px"] == 1080
    assert config.RESULT_FIRST_LIMITS["title"]["px"] == 1080
    assert config.RESULT_FIRST_RESULT_CARD_TOTAL == 900


def test_result_first_browser_auto_shrinks_wide_but_gate_allowed_text(tmp_path):
    """게이트 완화로 허용한 넓은 문구(1080px 이내)가 실제 렌더에서 자동 축소돼 넘침 0으로 나오는지."""
    raw = _result_first_raw()
    raw["cards"]["result_label"] = "매달 내는 건강보험"                  # 실측 카드 합 828px > 카드 안쪽 794px → 자동 축소 대상
    raw["cards"]["result_value"] = "비상1단계"
    raw["cards"]["headline"] = "핵심 3가지를 확인하세요!"             # 896px (컬럼 900 근접)
    raw["cards"]["title"] = "이 3가지만 확인하면 안전해요"            # 1070px > 컬럼 900 → 자동 축소 대상
    script, errors = result_first.validate_script(raw, _result_first_post())
    assert errors == [] and script is not None
    spans = [{"index": i, "start": i * 5.0, "end": i * 5.0 + 4.4} for i in range(5)]
    tl = result_first.build_timeline(spans, 27.0)
    html_path = tmp_path / "video_wide.html"
    html_path.write_text(result_first.build_html(script, tl, _result_first_post()), encoding="utf-8")
    tl_js = result_first.build_tl_js(script, tl)
    kakao._ensure_syslibs_path()
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        browser = pw.chromium.launch(args=["--font-render-hinting=none"])
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Playwright Chromium 없음: {type(e).__name__}: {str(e)[:80]}")
    try:
        pg = browser.new_page(viewport={"width": config.W, "height": config.H})
        pg.goto(html_path.resolve().as_uri())
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(200)
        info = pg.evaluate("(tl) => window.initTimeline(tl)", tl_js)
        assert "sTitle" in (info.get("shrunk") or []) and "hCard" in (info.get("shrunk") or [])
        for name, sec in (("hook", 1.6), ("summary", tl["scene_switch"] + 1.2)):
            pg.evaluate("(t) => window.setTime(t)", sec)
            pg.wait_for_timeout(100)
            qa = pg.evaluate(_BROWSER_QA_JS, [config.RESULT_FIRST_SAFE_RIGHT, config.RESULT_FIRST_SAFE_BOTTOM])
            assert qa["fonts"] == [] and qa["overflow"] == [] and qa["safe"] == [], (name, qa)
        browser.close()
        pw.stop()
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001
            pass


def test_pipeline_result_first_dry_run_with_fakes(tmp_path, monkeypatch):
    _make_site(tmp_path)
    script, _ = result_first.validate_script(_result_first_raw(), _result_first_post())
    script["_meta"] = {"provider": "fake", "model": "fake", "attempts": 1}
    monkeypatch.setattr(pipeline.result_first, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, script["_meta"]))
    synth_calls = []

    def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        synth_calls.append(text)
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 27.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)
    monkeypatch.setattr(pipeline.tts, "probe_duration", lambda p: 27.0)
    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best())
    monkeypatch.setattr(pipeline.verify, "cut_spans",
                        lambda texts, words, log=print: [{"index": i, "start": i * 5.1, "end": i * 5.1 + 4.4}
                                                         for i in range(len(texts))])
    monkeypatch.setattr(pipeline.kakao, "refine_turn_spans", lambda wav, spans, dur=None, log=print: None)

    def fake_render(script, audio_info, post, out_mp4, work_dir, log=print):
        Path(out_mp4).write_bytes(b"mp4")
        tl = result_first.build_timeline(audio_info["spans"], audio_info["duration"])
        return {"mp4": str(out_mp4), "duration": tl["total"], "bytes": 3, "width": 1080, "height": 1920,
                "frames": {}, "timeline": tl, "av_diff": 0.0}

    monkeypatch.setattr(pipeline.result_first, "render_video", fake_render)
    monkeypatch.setattr(pipeline.result_first, "verify_final_audio",
                        lambda mp4, texts, tl, work, log=print, **kw: {"ok": True, "similarity": 1.0})

    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "ok" and report["selected"] == ["a"]
    res = report["results"][0]
    assert res["status"] == "rendered" and res["script"]["template"] == "result_first"
    assert res["script"]["cuts"] == 5 and res["video"]["width"] == 1080
    assert res["script"]["cards"]["result_value"] == "0원"
    assert res["youtube"]["title"].endswith("#Shorts")
    assert len(synth_calls) == 1                                 # 단일 목소리 TTS 정확히 1회 호출
    assert synth_calls[0].count(config.TTS_PART_PAUSE) == 4     # 5컷 사이 공식 쉼 태그 4번
    assert "퇴직 후 건강보험료, 영 원으로" in synth_calls[0]
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.tts_total(st, posts.quota_day_kst()) >= 1
    assert not shorts_state.is_uploaded(st, "2026-12-27", "a")
    work = tmp_path / "work" / "2026-12-27" / "a"
    assert (work / "script.json").is_file() and (work / "tts_source.json").is_file()


def test_pipeline_result_first_alignment_failure_never_recalls_tts(tmp_path, monkeypatch):
    _make_site(tmp_path)
    script, _ = result_first.validate_script(_result_first_raw(), _result_first_post())
    monkeypatch.setattr(pipeline.result_first, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, {"attempts": 1}))
    synth_calls = []

    def fake_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        synth_calls.append(1)
        shorts_state.bump_tts_call(state, date, config.TTS_MODELS[0])
        Path(out_wav).write_bytes(b"RIFF")
        return {"model": config.TTS_MODELS[0], "duration": 27.0, "elapsed": 1.0}

    monkeypatch.setattr(pipeline.tts, "synthesize", fake_synth)

    def bad_align(texts):
        al = _pass_align(texts)
        al.update({"pass": False, "coverage": 0.72, "min_cut_sim": 0.70, "fail_reasons": ["coverage", "cut_sim"]})
        return al

    monkeypatch.setattr(pipeline.whisper, "transcribe_best", _fake_transcribe_best(bad_align))
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "failed" and len(synth_calls) == 1    # TTS 재호출 없음(무료 한도 보호)
    res = report["results"][0]
    assert res["error"] == "audio_verify_failed"
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.failure_reason(st, "2026-12-27", "a") == "audio_verify_failed"
    assert shorts_state.tts_count(st, posts.quota_day_kst(), config.TTS_MODELS[0]) == 1


def test_pipeline_result_first_tts_quota_stops_cleanly(tmp_path, monkeypatch):
    _make_site(tmp_path)
    script, _ = result_first.validate_script(_result_first_raw(), _result_first_post())
    monkeypatch.setattr(pipeline.result_first, "generate_script",
                        lambda post, comment_style_index=0, log=print: (script, {"attempts": 1}))

    def quota_synth(text, *, work_dir, out_wav, state=None, date=None, log=print, **kw):
        raise tts.TTSQuotaError("HTTP 429: quota")

    monkeypatch.setattr(pipeline.tts, "synthesize", quota_synth)
    report = pipeline.run(root=tmp_path, date="2026-12-27", count=1, dry_run=True,
                          work_root=tmp_path / "work", log=lambda *a, **k: None)
    assert report["status"] == "quota" and report["results"][0]["status"] == "quota"
    st = shorts_state.load_state(tmp_path / "data" / "shorts" / "state.json")
    assert shorts_state.failure_reason(st, "2026-12-27", "a") == "tts_quota"


def test_result_first_default_needs_no_workflow_edit():
    # GitHub App 에 workflows 파일 쓰기 권한이 없어 워크플로는 못 고친다 — 코드 기본값(config)이 result_first 라서
    # 다음 자동 실행(06:30 KST)은 워크플로 수정 없이도 새 템플릿으로 돈다(env SHORTS_TEMPLATE 로만 덮어쓴다).
    assert config.SHORTS_TEMPLATE == "result_first"
    assert 'os.environ.get("SHORTS_TEMPLATE")' in (ROOT / "scripts" / "shorts" / "config.py").read_text(encoding="utf-8")
    assert pipeline._is_result_first() and not pipeline._is_kakao()
