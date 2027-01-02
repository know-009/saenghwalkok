#!/usr/bin/env python3
"""생활콕 쇼츠 파이프라인 공용 설정 — 경로·규격·무료 한도·템플릿 상수.

비밀값(API 키·토큰)은 여기 두지 않는다. 모두 환경변수로만 읽는다.
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------- 경로
ROOT = Path(__file__).resolve().parents[2]          # work/saenghwalkok
SCRIPTS_DIR = ROOT / "scripts"
ASSETS_DIR = ROOT / "assets"
IMAGES_DIR = ASSETS_DIR / "images" / "posts"
CONTENT_DIR = ROOT / "content"
DATA_DIR = ROOT / "data"
DAILY_REPORTS_DIR = DATA_DIR / "daily_reports"
SHORTS_DIR = DATA_DIR / "shorts"
SHORTS_STATE = SHORTS_DIR / "state.json"
SHORTS_RUNS = SHORTS_DIR / "runs"
WORK_DIR = ROOT / "shorts_work"                      # 영상 작업물(.gitignore 대상, Actions artifact)

SITE_URL = "https://koktip.com"
CHANNEL_HANDLE = "@saengkok"
BRAND_NAME = "생활콕"
BRAND_DOMAIN = "koktip.com"

# ---------------------------------------------------------------- 쇼츠 템플릿
# 2026-12-31 근 님 승인(#78095): "v2 결론 우선(주제 1순위 → 결과 2순위) + 3줄 요약" 템플릿을 기본으로 쓴다.
#   "result_first" — 결과 우선 카드형(기본): 훅 화면(초대형 주제 → 골드 필 결과 카드 → 칩 3개) → 요약 화면
#                    (01·02·03 번호 카드 3줄 + 각주 + koktip.com). 단일 Zephyr 나레이션 5컷·1.32배속
#                    (scripts/shorts/result_first.py · result_first_template.html)
#   "kakao"        — 카톡 대화형: Zephyr(상대 흰 말풍선) + Puck(나 노랑 말풍선) 2인 다중화자, 1.32배속,
#                    상단 고정 헤더·알림 오버레이·팝/딩/차임 효과음·하단 아웃트로 배너 (scripts/shorts/kakao.py — 롤백용 보존)
#   "classic"      — 기존 검은 배경 자막형(참고용 레거시 경로 — scripts/shorts/render.py)
# 환경변수 SHORTS_TEMPLATE 로 잠시 되돌릴 수 있다(예: SHORTS_TEMPLATE=kakao).
_DEFAULT_SHORTS_TEMPLATE = "result_first"
SHORTS_TEMPLATE = (os.environ.get("SHORTS_TEMPLATE") or _DEFAULT_SHORTS_TEMPLATE).strip().lower()

# ---------------------------------------------------------------- 영상 규격
W, H, FPS = 1080, 1920, 30
LEAD, GAP, TAIL = 0.30, 0.16, 0.70
MAX_SHORTS_SECONDS = 179.0                          # YouTube Shorts 상한(3분) — 넘으면 업로드 전 차단

# 프레임(가운데 표/이미지) 영역 — 상단 배지(chip) 전용 줄 포함(검증된 템플릿 배치)
FX, FY, FW, FH = 60, 406, 960, 720
FRAME_ASPECT = FW / FH

# 자막 카드
CAP_ZONE_CENTER_Y = 1300
CAP_MAX_W = 888
CAP_MAX_FONT = 84
CAP_MIN_FONT = 46

# ---------------------------------------------------------------- 팔레트 (검은 배경 국룰)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 212, 59)
BLUE = (47, 107, 255)
NAVY = (11, 27, 58)
CAP_FILL = (8, 8, 10)
CAP_OUTLINE = (255, 255, 255, 95)
PROG_TRACK = (54, 54, 60)
FOOT_DIM = (150, 150, 158)
FOOT_LIGHT = (236, 236, 242)

CHIP_COLORS = {
    "red": (220, 38, 38),
    "blue": (47, 107, 255),
    "amber": (217, 119, 6),
    "green": (22, 128, 90),
    "pink": (190, 70, 120),
    "purple": (124, 58, 237),
    "teal": (13, 148, 136),
    "orange": (234, 88, 12),
    "slate": (71, 85, 105),
}

# ---------------------------------------------------------------- 카톡 대화형(기본 템플릿) 규격 — 샘플 2탄(shorts_kakao_sample_v2) 검증값
KAKAO_SPEED = 1.32                 # 1.0x 원본 → atempo 1.32 (전체 음성 1회 변환)
KAKAO_LEAD = 0.25                  # 영상 앞 무음 여유(1.32x 기준 초)
KAKAO_TAIL = 2.20                  # 아웃트로 배너를 읽을 뒤 여유
KAKAO_ANTICIPATE = 0.12            # 말풍선은 말 시작 살짝 전에 팝인
KAKAO_NOTI_IN = (0.03, 0.52)       # 알림 배너가 내려오는 구간
KAKAO_NOTI_OUT_BEFORE = 0.05       # 1턴 발화 끝 0.05초 전부터 알림 배너가 위로 사라진다
KAKAO_NOTI_OUT_SEC = 0.38          # 알림 배너가 사라지는 데 걸리는 시간
# 2인 화자 — other(상대: 정보·알림·아웃트로·흰 말풍선)=Zephyr, me(나: 질문·리액션·노랑 말풍선)=Puck
KAKAO_SPEAKER_VOICES = {"other": "Zephyr", "me": "Puck"}
KAKAO_SPEAKER_LABELS = {"other": "상대", "me": "나"}   # multiSpeakerVoiceConfig speaker 라벨
KAKAO_MIN_BODY_TURNS = 5           # 말풍선 5~6개 + 아웃트로 1턴 = 총 6~7턴
KAKAO_MAX_BODY_TURNS = 6
KAKAO_TURN_MIN_CHARS = 20          # other(상대) 턴 최소 길이
KAKAO_ME_TURN_MIN_CHARS = 8        # me(나) 짧은 질문·리액션 최소 길이
KAKAO_TURN_MAX_CHARS = 50          # 컷 하드 상한(기존 MAX_TTS_TEXT_CHARS 와 동일)
KAKAO_MAX_BUBBLE_LINES = 3         # 노랑 말풍선은 2줄, 흰 말풍선은 1~3줄
KAKAO_BUBBLE_LINE_CHARS = 16       # 말풍선 한 줄(공백 제외 글자 수)
KAKAO_MAX_HL = 2                   # 노란 형광 강조어/말풍선
KAKAO_MAX_EM = 1                   # 빨간 큰 글씨 강조(숫자·금액) 1개
KAKAO_OUTRO_MAX_CHARS = 62         # 아웃트로 턴 발화 상한(핵심 숫자 한 줄 + 프로필 생활콕 안내)
KAKAO_OUTRO_MUST_CONTAIN = "생활콕"
KAKAO_OUTRO_SUB_DEFAULT = "프로필 생활콕에서 확인하세요"
KAKAO_OUTRO_SUB_MAX_CHARS = 26
KAKAO_CHAT_TITLE_LEN = (2, 12)     # 카톡 헤더 상대 이름 길이
KAKAO_CHAT_BADGE = "3"             # 카톡 헤더 안읽음 수(디자인 고정)
KAKAO_NOTI_TITLE_MAX_CHARS = 20    # 알림 제목 공백 제외 글자 수(알림 박스 한 줄 780px·_approx_px 로 실폭 검사)
KAKAO_NOTI_MSG_MAX_CHARS = 26      # 알림 내용 공백 제외 글자 수(실폭 780px 검사가 실질 상한)
# 발화문에 남은 영문 약어를 코드가 한글 발음으로 결정적 변환(LLM 이 IRP·ISA 를 영문으로 쓰는 실수 방지)
KAKAO_LATIN_REPAIR = {
    "IRP": "아이알피", "ISA": "아이에스에이", "ETF": "이티에프", "AI": "에이아이", "TV": "티브이",
    "SMS": "에스엠에스", "GDP": "지디피", "CPI": "씨피아이", "OK": "오케이", "APP": "앱",
}
KAKAO_NOTI_APP_MAX_CHARS = 26
KAKAO_NOTI_TIME_DEFAULT = "오후 7:02"
KAKAO_SFX_PEAKS = {"pop": 0.050, "ding": 0.055, "chime": 0.050}   # 모두 -26dBFS 안팎
KAKAO_VOICE_PEAK_DB = -1.5         # 최종 음성 피크 정리
KAKAO_AUDIO_SR = 48000
KAKAO_RENDER_CRF = 19
KAKAO_RENDER_QUALITY = 93          # 프레임 JPEG 품질
KAKAO_FINAL_DELTA_SEC = 0.25       # 최종 MP4 무힌트 Whisper 턴 onset 델타 허용(±초)
KAKAO_VERIFY_FRAMES = ((0.9, "verify_hook"), (None, "verify_body"), (None, "verify_outro"))
KAKAO_TEMPLATE_HTML = Path(__file__).resolve().parent / "kakao_template.html"
KAKAO_FONT_DIR = ASSETS_DIR / "fonts" / "shorts"

# ---------------------------------------------------------------- 결과 우선 카드형(result_first, 기본 템플릿) 규격
# 2026-12-31 근 님 확정 시안(work/saengkok_result_first/templates/01_hook.html·02_summary.html)을 운영 모듈로 옮긴 것.
# 화면 2장(훅 → 3줄 요약), 단일 Zephyr 나레이션 5컷(hook + 포인트 3 + outro), 1.32배속.
# 빨강·파랑 정치색 0% · 카톡 말풍선 0개 · YouTube Shorts 안전영역(우측 120px·하단 240px: 콘텐츠 x 60~960, y ≤ 1680) 준수.
RESULT_FIRST_SPEED = 1.32           # 1.0x 원본 → atempo 1.32 (카톡과 같은 속도)
RESULT_FIRST_LEAD = 0.30            # 영상 앞 무음 여유(1.32x 기준 초)
RESULT_FIRST_TAIL = 1.60            # 요약 화면 마지막 카드·각주를 읽을 뒤 여유
RESULT_FIRST_ANTICIPATE = 0.10      # 요약 카드 강조는 말 시작 살짝 전에 켠다
RESULT_FIRST_SCENE_SWITCH_PAD = 0.35   # 훅 컷 발화가 끝난 뒤 요약 화면으로 넘어가기까지
RESULT_FIRST_POINT_COUNT = 3        # 01·02·03 번호 카드 3장 고정
RESULT_FIRST_TOTAL_CUTS = 5         # hook 1 + 포인트 3 + outro 1
RESULT_FIRST_HOOK_MIN_CHARS = 20    # 훅 컷 최소 길이(기존 KAKAO_TURN_MIN_CHARS 와 동일)
RESULT_FIRST_CUT_MAX_CHARS = 50     # 컷 하드 상한(기존 MAX_TTS_TEXT_CHARS 와 동일)
RESULT_FIRST_OUTRO_MAX_CHARS = 62   # 아웃트로 컷 발화 상한
RESULT_FIRST_OUTRO_MUST_CONTAIN = "생활콕"
RESULT_FIRST_PILL = "생콕 · 핵심 10초 요약"          # 훅 상단 브랜드 필(고정)
RESULT_FIRST_CTA = "30초 안에 바로 정리"            # 훅 하단 안내(고정)
RESULT_FIRST_FOOTER_HINT = "저장해 두고 필요할 때 바로 확인하세요"   # 요약 하단 바(고정)
RESULT_FIRST_SAFE_RIGHT = 960      # YouTube Shorts 우측 120px 회피(콘텐츠 컬럼 x 60~960)
RESULT_FIRST_SAFE_BOTTOM = 1680    # YouTube Shorts 하단 240px 회피
RESULT_FIRST_AUDIO_SR = 48000
RESULT_FIRST_VOICE_PEAK_DB = -1.5
RESULT_FIRST_SFX_PEAKS = {"pop": 0.046, "ding": 0.052, "chime": 0.050}   # 모두 -26dBFS 안팎
RESULT_FIRST_RENDER_CRF = 19
RESULT_FIRST_RENDER_QUALITY = 93   # 프레임 JPEG 품질
RESULT_FIRST_FINAL_DELTA_SEC = 0.25
RESULT_FIRST_TEMPLATE_HTML = Path(__file__).resolve().parent / "result_first_template.html"
RESULT_FIRST_FONT_DIR = ASSETS_DIR / "fonts" / "shorts"
# 화면 글자 한도 — 시안 실측(Chromium) 기준의 보수적 어림값(_approx_px: 한글 0.90em·숫자/영문 0.58em·공백 0.30em)
# 으로 "한 줄 안에 잘리지 않고 들어가는가"를 LLM 응답 검증 단계에서 미리 막는다.
# 2026-12-31 v2 게이트 완화(근 님 승인): 글자수는 프롬프트에 명시한 현실 한도(result_value 4~5자·
# headline 14자·title 14자)에 맞추고, px 한도는 "잘리지 않는 현실선"까지 넓혔다. 컬럼(900px)을
# 살짝 넘는 값(예: headline·title 1080px)은 렌더 순간 템플릿 JS(`fitText`)가 폰트를 자동 축소해
# 클립·안전영역 이탈을 막는다(축소율 최소 72%). 그래서 px 한도는 "자동 축소로 감당 가능한 상한"이다.
RESULT_FIRST_LIMITS = {
    "topic_line": {"px": 900, "nospace": 7, "size": 134, "ls": -4},      # 히어로 주제 2줄(134px) — 7자 실측 820px
    "result_label": {"px": 420, "nospace": 10, "size": 46, "ls": -1},   # 골드 카드 왼쪽 라벨 — 10자 실측 405px
    "result_value": {"px": 520, "nospace": 5, "size": 112, "ls": -5},  # 골드 카드 결과·숫자 — 5자 실측 484px
    "result_tag": {"px": 280, "nospace": 9, "size": 34, "ls": -1},      # 골드 카드 위 배지 — 9자 실측 267px
    "headline": {"px": 1080, "nospace": 14, "size": 88, "ls": -3},      # 결론 다음 한 줄 — 14자 실측 1070px
    "chip": {"px": 210, "nospace": 4, "size": 58, "ls": -1},           # 미리보기 칩 3개(실측 4글자 196px + 원 60 + 간격 16 ≤ 286)
    "source": {"px": 880, "nospace": 34, "size": 30, "ls": 0.2},       # 훅 하단 출처
    "summary_title": {"px": 640, "nospace": 24, "size": 34, "ls": -0.8},  # 요약 상단바 제목
    "kicker": {"px": 800, "nospace": 24, "size": 34, "ls": 1},         # 요약 헤더 위 라벨
    "title": {"px": 1080, "nospace": 14, "size": 92, "ls": -4},        # 요약 헤더 한 줄 — 14자(숫자 포함) 실측 ~1070px
    "kw": {"px": 200, "nospace": 5, "size": 31, "ls": 0},              # 번호 카드 키워드
    "val": {"px": 640, "nospace": 18, "size": 60, "ls": -2},           # 번호 카드 핵심 값
    "sub": {"px": 640, "nospace": 30, "size": 30, "ls": -0.3},         # 번호 카드 보조 설명
    "note": {"px": 860, "nospace": 30, "size": 31, "ls": -0.3},        # 각주
}
# 라벨+구분선(3)+간격(34×2)+결과값 합의 완화 상한 — 골드 카드(820px)를 넘는 값은 템플릿 JS 가 폰트를 자동 축소한다
RESULT_FIRST_RESULT_CARD_TOTAL = 900

# ---------------------------------------------------------------- 무료 TTS (Gemini)
# 일일 무료 한도: 모델별 10회. API 호출 1회(컷을 공식 쉼 태그로 이은 발화문 1개)가 기준이고 재시도까지 합쳐 하루 총 8회로 스스로 제한한다.
#
# 공식 스펙(Gemini 3.8 TTS, 2026-12-23 갱신 문서 기준) — 2026-12-29 헛발화 근본 수정:
# - `parts[].text` 는 '그대로 읽을 발화문(verbatim transcript)'이다. 지속되는 말투·속도 지시는 part 별
#   `speechMetadata.style` 로만 짧게 준다. `systemInstruction`·temperature 등은 TTS 모델에서 지원하지 않는다.
# - style 에 나이·성별·페르소나·메타 지시("~하게 읽어라")를 길게 넣으면 목소리가 흔들리고 문장을 지어내기
#   쉽다(공식 권장: 빈 style 로 먼저 테스트, 필요하면 짧은 한 줄만). → 기본 빈 style.
# - 쉼은 문서에 정의된 인라인 태그(`<long pause>` 등, 비영어 대본도 태그는 영어)로 넣는다. 예전 `\n...\n` 은
#   공식 쉼 표기가 아니라 한 덩어리 발화문 안의 점줄이었고, 이게 모델이 앞부분을 건너뛰거나 없는 마무리 멘트를
#   지어내게 한 원인이었다(2026-12-29 issue-brief 실사고).
# - 컷을 여러 part 로 나눠 보내는 것은 공식 문서상 화자 말투 전환용이다. 단일 화자 낭독에서 실측해 보니
#   앞 컷이 빠지고 마지막 컷을 반복하는 등 오히려 깨졌다(flash-lite-tts 1회 실험) → part 1개 + 공식 인라인 쉼 태그.
TTS_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
TTS_VOICE = "Zephyr"
TTS_STYLE = ""                     # 빈 값이면 speechMetadata 를 아예 보내지 않는다(공식 권장 평범한 낭독) — 2026-12-29 최종 합의: style 없음
TTS_PART_PAUSE = "<long pause>"    # 컷 사이에 넣는 공식 인라인 쉼 태그 — 컷 경계 무음 확보
TTS_PAUSE_MODE = "long_pause"       # 캐시 키(sha256(speech_text+speech_ver+model+voice+pause_mode))에 들어가는 모드
TTS_DAILY_LIMIT = 10
TTS_DAILY_SOFT_CAP = 8
TTS_DAILY_EMERGENCY = 2             # 소프트 상한 8회 중 수동 비상용으로 남겨 두는 횟수(문서·리포트용)
TTS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TTS_TIMEOUT = 280
# 무료 한도 창(quota day): Gemini TTS·YouTube Data API 무료 한도는 태평양 자정 = 약 17:00 KST(겨울 PST)에 리셋된다.
# 12-27 실측: 17:00~20:07 사이 한도 소진 → 다음 날 07:36 실행도 같은 창이라 429.
# 그래서 TTS 호출 수·소진 표시는 달력 날짜가 아니라 17:00 KST 에 시작하는 '한도 창' 라벨로 센다. (오라클 2호기 17:30 KST 재실행 트리거가 새 창을 쓴다)
TTS_QUOTA_RESET_HOUR_KST = 17

# ---------------------------------------------------------------- 오디오 후처리
# TTS 1.0x 원본의 문장 사이 긴 무음만 자동 컷(auto-editor, scripts/shorts/silence.py) —
# 반드시 Whisper 타이밍 추출·컷 분할 전에 적용한다(둘 다 다듬어진 wav 기준 → 자막 싱크 유지).
# margin 0.12초 여유 → 문장 사이 무음이 최소 0.24초 남아 find_cut_boundaries 요구(0.08초) 충족.
SILENCE_TRIM = False              # 2026-12-29 최종 합의: auto-editor 선행 무음컷을 핵심 경로에서 끈다(발화 머리·꼬리 절단 위험)
SILENCE_TRIM_MARGIN = "0.15sec"    # 옵션으로만 켤 때의 기본값(Design 1-6)
SILENCE_TRIM_EDIT = "audio:threshold=-45dB"
SILENCE_TRIM_TIMEOUT = 120
SILENCE_TRIM_MIN_RATIO = 0.4     # 결과가 원본의 40% 미만이면 말이 잘렸을 수 있어 원본 유지

ATEMPO = 1.20
LEAD_SIL = 0.20          # 1.0x 기준 앞 무음 여유
# 1.0x 기준 뒤 무음 여유. atempo=1.20 은 길이를 1/1.2 로 줄이고 WSOLA 특성상 앞뒤 여유도 30~50ms 더먹는다.
# 1.2배속 컷에서도 진짜 앞 0.15초 무음 여유가 남도록 넉넉히 0.30초를 둔다(실사고 2026-12-27: 0.22초는 0.12초로 줄어
# 끝음절 감쇠가 끝 0.15초 창에 걸려 −38 dB 로 탈락).
TRAIL_SIL = 0.30
TAIL_KEEP = 0.05
THR_SPEECH_DB = -50.0
ANCHOR_DB = -42.0
CUT_CHECK_SEC = 0.15
CUT_CHECK_DB = -40.0     # 컷 앞·뒤 0.15초 평균 RMS 가 이 값 이하여야 통과
DECAY_CHECK_DB = -30.0   # 발화 끝 30ms 평균 레벨이 이 값 이하이면 PASS
DECAY_WARN_DB = -26.0    # -30 < decay <= -26 이면 끝 40ms 피크·감쇠 슬로프 재검사 → 통과 시 15ms 페이드아웃 + WARN
DECAY_END20_DB = -28.0   # 끝 20ms RMS 가 이 값보다 높으면 FAIL
BOUNDARY_SEARCH_SEC = 0.6   # Whisper 예상 경계 ±0.6초 창에서만 무음 경계 탐색(컷 내부 쉼 오분할 방지)
MIN_GAP_SEC = 0.08
TAIL_EXTEND_MAX_SEC = 0.18  # tail_clip FAIL 시 컷 끝점을 뒤쪽으로만 0~+0.18초 연장 재검사
TAIL_NEXT_CLAMP_SEC = 0.03  # 연장 하한: 다음 컷 첫 단어 시작 -0.03초(다음 컷 침범 방지)
FADE_WARN_MS = 15        # -30~-26dB 경계 WARN 통과 시 15ms 페이드아웃
SPLICE_XFADE_MS = (18, 28)   # 하이브리드 단일 컷 재합성 스플라이스 코사인 크로스페이드 15~30ms
SPLICE_RMS_TOL_DB = 1.5      # 스플라이스 RMS 매칭 허용 오차 ±1.5dB
END_PAD_SEC = 0.2        # MP4 끝 무음 패딩 0.2초 — 영상·오디오를 함께 연장
AV_MAX_DIFF_SEC = 0.05   # 렌더 A/V 길이차 상한(패딩 전 측정)
FS = 24000
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"
MIX_SR = 44100
MIX_LEVEL_DB = -15.9

# ---------------------------------------------------------------- Groq Whisper (무료)
GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
WHISPER_MODELS = ("whisper-large-v3-turbo", "whisper-large-v3")   # 2026-12-29: turbo 우선 → 게이트 탈락 시에만 v3(무힌트) 1회
WHISPER_TIMEOUT = 180
# Whisper prompt 는 보내지 않는다(키 삭제, 빈 문자열도 안 보냄) — 12-28~29 실패 대부분의 최대 원인
ALIGN_SIMILARITY_MIN = 0.97
ALIGN_COVERAGE_MIN = 0.97
ALIGN_PRECISION_MIN = 0.85
ALIGN_CUT_SIM_MIN = 0.90
ALIGN_CUT_SIM_WARN = 0.93
ALIGN_OMITTED_RATE_MAX = 0.01
SPEECH_RATE_MIN = 0.13     # 초 / 정규화 글자 (atempo 전 1.0x WAV 기준)
SPEECH_RATE_MAX = 0.30
WHISPER_COMPARE_DELTA = 0.05   # 두 모델 전사 유사도 차가 이보다 크거나 핵심 토큰 불일치면 자동 합격 대신 WARN
AUDIO_ATTEMPTS = 2        # 편당 최대 TTS 호출 2회(기본 1회 + 원인 확정 시 1회: 단일 컷 재합성 또는 전체 재생성)

# ---------------------------------------------------------------- LLM 대본
LLM_CHAIN = "review"      # writers.llm.call("review", ...) → gemini → exaone → local
LLM_MAX_TOKENS = 6000
LLM_ATTEMPTS = 5        # 2026-12-29 근 님 지시("대본검사는 계속해서 만족할때까지 돌려야지"): 대본(텍스트 LLM)
#                         단계에서 게이트(훅 점수·제목↔배너 중복·금지어·형식)에 걸리면 이전 오류를
#                         피드백으로 붙여 통과할 때까지 최대 5회까지 다시 쓴다(무료 텍스트 LLM 체인).
#                         TTS·영상·업로드 단계의 무료 한도 보호(일일 소프트 상한·당일 연속 재작업 금지)는
#                         기존 그대로 — 이 상수는 대본 생성에만 적용된다.
LLM_QUOTA_STREAK_LIMIT = 2   # 429·한도 소진 오류가 연속 2회 나오면 무한 루프 없이 즉시 중단(무료 한도 보호)
QUOTA_FAILURE_REASONS = ("tts_quota", "youtube_quota")   # 품질 실패가 아닌 무료 한도 소진 — 다음 한도 창에서만 자동 재시도
MIN_BODY_CUTS, MAX_BODY_CUTS = 5, 6     # 아웃트로 컷은 코드가 항상 덧붙임 → 총 6~7컷(권장 본문 6컷)
MAX_LINE_NOSPACE = 18                   # 자막 한 줄(공백 제외 글자 수) — 56px 최소 폰트에서도 안 넘침
MAX_LINES_PER_STEP = 2
MAX_STEPS_PER_CUT = 3
MAX_TTS_TEXT_CHARS = 50                 # 2026-12-29 최종 합의: 컷당 25~45자(하드 50자)
MIN_TTS_TEXT_CHARS = 25
TTS_TARGET_CHARS = (25, 45)
MAX_NUMBER_TOKENS_PER_CUT = 3           # 컷당 숫자 토큰 2개 이하 권장, 3개 초과 금지
MAX_COMMAS_PER_CUT = 1                  # 쉼표는 컷당 1개 이하
# 2026-12-29 생콕 쇼츠 대본 전체 발화 길이 상한 — 모든 cuts 의 tts_text 합계(아웃트로 포함) 300자 이내.
# 1.2배속 약 35~40초 분량이다. 이보다 길면 Gemini TTS 가 중간 문단을 빼먹은 실사고(12-29: 376~388자 대본에서
# 120~140자 누락)가 있어, 게이트에서 300자를 넘으면 반려하고 LLM 이 다시 쓰도록 한다(최대 LLM_ATTEMPTS 회).
MAX_SCRIPT_TTS_CHARS = 300
MAX_BANNER_CHARS = 26
MAX_PILL_CHARS = 26
MAX_CHIP_CHARS = 14
MAX_TITLE_CHARS = 100                 # YouTube 제목 상한(100자, #Shorts 포함)

# ---------------------------------------------------------------- 제목·배너 문구 규칙
# 2026-12-27 근 님 지적: 2호 제목 '2027년 정부 정책 3가지! 부탄가스 면제 연장과 세금 혜택'처럼
# 행정 용어를 그대로 줄인 조각('부탄가스 면제 연장')은 무슨 뜻인지 바로 안 보여 클릭이 안 된다.
# → 초등학생도 바로 이해하는 일상어 + 궁금증/혜택 중심 클릭형 제목. (#Shorts 제외, 공백 포함)
TITLE_MIN_CHARS = 15                  # 검증 하한
TITLE_MAX_CHARS = 60                  # 검증 상한(넘으면 LLM 재생성)
TITLE_TARGET_CHARS = (25, 40)         # 프롬프트에 안내하는 목표 길이(모바일 잘림선 40자 안)
TITLE_MOBILE_CHARS = 40               # 유튜브 모바일 피드에서 제목이 잘리기 시작하는 지점(yt-package/title.py 번안)
# 2027-01-02 근 님 승인('적용'): 생콕 쇼츠 제목 강화 규칙 — 건조한 명사형 끝맺음 금지.
# 보도자료식 '~안내·~확인·~정리·~상황·~혜택…'으로 밋밋하게 끝나는 제목은 반려·재생성한다.
TITLE_DRY_ENDINGS = (
    "안내", "확인", "정리", "총정리", "상황", "방법", "정보", "소식", "브리핑", "혜택",
    "요약", "발표", "공지",
)
# 제목(숫자·기한 포함)에 반드시 하나는 있어야 하는 손실 회피·경고·행동 촉구 신호어(허위·과장 0%).
# 숫자(0~9)·물음표·느낌표·기한(~까지·~전에)은 title_issues 에서 따로 확인한다.
TITLE_HOOK_SIGNALS = (
    "손해", "놓치", "못 받", "못받", "날아", "깎", "터지", "터져", "아깝", "아까",
    "주의", "경고", "위험", "조심", "마감", "임박", "서둘러", "기한",
    "모르", "그냥", "안 하면", "안하면", "꼭", "이것만", "왜", "어떻게",
    "아셨", "알고", "챙기", "챙겨", "돌려받", "아끼", "아껴", "줄이", "피하", "막는",
    "버는", "버실", "숨은", "반전", "함정", "실수", "비밀",
)
# 과장·자극적 낚시(수익화·법적 위험 표현) 금지 — 제목에 나오면 반려·재생성
TITLE_CLICKBAIT_BANNED = (
    "충격", "역대급", "미친", "무조건", "100% 보장", "100%보장", "100퍼센트 보장", "100% 효과",
    "대박", "완치", "만병통치", "치료 보장", "치료보장", "치료 효과", "부작용 없",
    "수익 보장", "원금 보장", "확정 수익", "폭등 확정", "폭락 확정",
)
# 제목 Before/After 예시 — 2027-01-02 실제 게시물 기반(프롬프트에 그대로 들어간다)
TITLE_BEFORE_EXAMPLES = (
    "온누리 상품권 온라인 사용처 및 15% 혜택",
    "한파 언제까지 지속될까? 서울 영하 12도 특보 상황",
)
TITLE_AFTER_EXAMPLES = (
    "온누리상품권, 모르고 그냥 쓰면 15% 손해 봅니다",
    "영하 12도 한파, 보일러·수도 터지기 전에 이것만 하세요",
)
# 행정 용어 직역·용어 나열 — 제목·배너에 그대로 나오면 재생성
PLAIN_LANGUAGE_BANNED_TERMS = (
    "판매부과금", "부과금", "특별재난지역", "고용부담금", "기초액", "세정지원",
    "징수유예", "납부유예", "부담금운용심의위원회", "기획예산처", "행정안전부", "국토교통부",
    "재난안전관리본부", "관광특구", "인파관리", "통합시스템", "단가 인상 억제",
)
# 주어·대상이 빠져 뜻이 안 통하는 축약(예: '부탄가스 면제 연장') — 제목·배너에 나오면 재생성
AMBIGUOUS_SHORTHAND_PHRASES = ("면제 연장", "지원 확대", "혜택 확대", "제도 개선", "기준 인상")

# ---------------------------------------------------------------- 노란 메인 배너(0.5초 훅) 규칙
# 2026-12-27 근 님 요청: "내일부터는 영상 메인에 올라가는 제목도 신경 써줘. 이 제목이 사람들의 이목을 끌어야 해"
# (2호 노란 배너 '부탄가스 면제 2월까지 연장' 지적). 보도자료식 요약이 아니라 스크롤을 멈추게 하는 훅 한 줄.
BANNER_TARGET_CHARS = (8, 20)         # 프롬프트에 안내하는 목표 길이(공백 제외, 최대는 MAX_BANNER_CHARS)
BANNER_MIN_CHARS = 6                  # 검증 하한(공백 제외 — 너무 짧으면 무슨 내용인지 안 보임)
BANNER_GOOD_EXAMPLES = (
    "12/31 마감! 놓치면 손해",
    "안 챙기면 손해! 연말정산 3가지",
    "전기세·난방비 아끼는 숨은 혜택",
    "내년부터 바뀌는 돈 되는 정책 3가지",
)
BANNER_BAD_EXAMPLES = (
    "부탄가스 면제 2월까지 연장",
    "2027년 정책 브리핑",
    "신규 제도 안내",
)
# 건조한 보도자료식 명사형 끝맺음 — 배너가 이렇게 끝나면 반려·재생성
BANNER_DRY_ENDINGS = ("연장", "안내", "요약", "발표", "브리핑", "소식", "공지")
# 배너에 반드시 하나는 있어야 하는 시선 끄는 요소(숫자·? ! → 는 banner_issues 에서 따로 확인)
BANNER_HOOK_CUES = (
    "마감", "오늘", "내일", "지금", "놓치", "서둘러", "무료", "혜택", "할인", "절약",
    "아끼", "아낄", "아껴", "돈", "환급", "돌려", "받는", "받을", "지원금", "숨은", "손해",
    "달라", "바뀌", "꿀팁", "방법", "가지",
)

# ---------------------------------------------------------------- 노란 배너 한 줄 폭(모바일 잘림 방지)
# render.make_base 의 노란 배너 그리기 규격과 같은 값 — 최소 글자 크기에서도 한 줄(940px)에 들어가야 한다.
BANNER_FONT_MAX, BANNER_MIN_FONT = 60, 34
BANNER_MAX_W = W - 140

# ---------------------------------------------------------------- 훅(0~3초 첫 문장) 품질 규칙
# youtube-agent-skill(Jakeschincariol) 의 yt-script 훅 공식·hookscore.py 를 생활콕용으로 번안.
# 첫 컷의 첫 문장이 밋밋·건조하면 점수 미달(HOOK_MIN_VERDICT)로 반려·재생성한다.
HOOK_MIN_VERDICT = 45                 # 점수 미달 반려선(WORKABLE 하한 — 5요소 중 셋 이상이 살아야 넘음)
HOOK_STRONG_VERDICT = 70              # 강한 훅 기준
HOOK_BREVITY_CHARS = (10, 28)         # 0~3초에 읽히는 첫 문장 목표 길이(공백 제외)
HOOK_GOOD_EXAMPLES = (
    "12월 31일 지나면 못 받는 돈이 있습니다.",
    "고향사랑기부제 10만 원 내면 13만 원 돌려받는 거 아셨어요?",
    "월소득 200만 원 이하라면 이 지원금 꼭 받으세요.",
    "전기세 아끼는 숨은 혜택, 아직도 안 쓰고 계셨나요?",
)
HOOK_BAD_EXAMPLES = (
    "이번 영상에서는 고향사랑기부제에 대해 알아보겠습니다.",
    "오늘은 2026년 12월 27일 정부 정책 소식을 전해드리겠습니다.",
    "정부가 새로운 정책을 발표했습니다.",
    "안녕하세요, 생활콕입니다.",
)

# ---------------------------------------------------------------- 제목 ↔ 노란 배너 한 쌍 규칙
# youtube-agent-skill 의 yt-package/title.py 번안: 제목과 배너는 한 쌍이며 같은 문장을 복사하면 한 칸을 버린다.
# 2026-12-29 근 님 승인("오히려 배너에 들어간 글자를 한 번 더 말해주면 기억하기 좋다"):
# 제목·배너에 같은 핵심 키워드(1월·중순·간소화·개통·연말정산 …)가 3~4개 겹치는 것은 정상 허용한다.
# 두 문장이 아예 판박이 복붙 수준(정규화 문자열 완전 일치 또는 문장 유사도가 이 값 이상)일 때만 반려한다.
# (예전 기준: 공유 내용어 3개·숫자 2개 겹치면 반려 → 핵심 키워드까지 막아 글 5회 연속 탈락)
PAIR_SIMILARITY_MAX = 0.78          # 이 값 이상이면 판박이 복붙으로 반려(0.75~0.80 범위에서 선택)
PAIR_STOPWORDS = (
    "여러분", "우리", "이번", "오늘", "내일", "지금", "당장", "꼭", "더", "안", "못", "잘", "좀", "딱", "막",
    "이런", "그런", "저런", "모든", "어떤", "가장", "정말", "진짜", "아주", "매우", "너무", "다들", "혹시",
    "하는", "하면", "해서", "되어", "되는", "되면", "있는", "없는", "있으면", "없으면", "내면", "받는", "받을",
    "받으면", "위해", "위한", "통해", "대한", "관한", "따라", "경우", "때문", "그리고", "하지만", "그래서",
    "그러면", "또는", "법", "방법", "정리", "총정리", "소식", "안내", "확인", "꿀팁", "가지", "이", "그", "저",
    "것", "수", "때", "등", "및", "분", "사람", "이거", "그거", "저거",
)

# 아웃트로 컷 — 구독·좋아요 유도 멘트(2026-12-27 근 님 요청) 필수 포함
OUTRO_CTA_TEXT = "생활정보를 빠르게 받고 싶다면 구독과 좋아요 부탁드려요!"
OUTRO_TAIL_TEXT = "자세한 내용은 설명란의 생활콕에서 확인하세요."
OUTRO_TTS_TEXT = OUTRO_CTA_TEXT + " " + OUTRO_TAIL_TEXT
MAX_BODY_TTS_CHARS = MAX_SCRIPT_TTS_CHARS - len(OUTRO_TTS_TEXT)   # 본문 상한 243자(아웃트로 57자 포함 300자)
OUTRO_STEPS = [
    {"lines": ["생활정보 빠르게 받고 싶다면", "구독과 좋아요 부탁드려요!"],
     "cue": "생활정보를 빠르게", "hl": ["구독과 좋아요"]},
    {"lines": ["자세한 내용은 설명란", "'생활콕'에서 확인하세요"],
     "cue": "자세한 내용은", "hl": ["생활콕"]},
]

# ---------------------------------------------------------------- YouTube (생콕 @saengkok)
YT_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_API = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YT_CATEGORY_ID = "27"     # Education (무료 쇼츠 기본값)
YT_PRIVACY = "public"
YT_BASE_HASHTAGS = ("#생활콕", "#생콕", "#Shorts")
YT_MAX_TAGS_CHARS = 400
YT_MAX_TAGS = 10                      # 검색 태그 최대 개수(yt-seo: 열다섯 이하면 충분, 촘촘할 필요 없음)
YT_SECRET_NAMES = ("YT_SAENGBAEK_CLIENT_ID", "YT_SAENGBAEK_CLIENT_SECRET", "YT_SAENGBAEK_REFRESH_TOKEN")

# 글 섹션 선호 순위(작을수록 먼저 쇼츠로) — 운세 글은 정보 글 뒤로
SECTION_PRIORITY = {"trend": 0, "subsidy": 1, "calendar": 2, "schedule": 3, "tools": 4, "fortune": 9}

# 쇼츠를 처음 올린 날 — 밀린 글 일괄 재시도(--pending-days)는 이 날짜보다 앞선 글은 만들지 않는다(채널 개설 전 글).
SHORTS_BACKLOG_SINCE = "2026-12-27"
# 오라클 2호기 17:30 KST 재실행 트리거가 훑는 기간(오늘 포함 최근 N일)과 하루에 시도할 최대 편수
# (아침 실행이 quota 로 멈췄거나 시도 없이 미처리일 때만 1회 — 실패 확정 글은 재시도하지 않는다)
SHORTS_RETRY_PENDING_DAYS = 2
SHORTS_RETRY_MAX_COUNT = 3

KST_TZ_OFFSET_HOURS = 9


# ---------------------------------------------------------------- 폰트
FONT_FILES = {
    "black": ["NotoSansCJKkr-Black.otf"],
    "bold": ["NotoSansCJKkr-Bold.otf"],
    "regular": ["NotoSansCJKkr-Regular.ttf", "NotoSansCJKkr-Regular.otf"],
}
FONT_REPO_FALLBACK = ASSETS_DIR / "fonts" / "BlackHanSans-Regular.ttf"   # 저장소 내 OFL 한글 폰트(최후 폴백)


def font_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = (os.environ.get("SHORTS_FONT_DIR") or "").strip()
    if env:
        dirs.append(Path(env))
    dirs.append(ASSETS_DIR / "fonts" / "shorts")
    # 로컬 개발 편의(샘플 제작 폴더) — 저장소 밖이라 없으면 건너뜀
    dirs.append(ROOT.parent.parent / "scratch" / "koktip_shorts_sample" / "fonts")
    dirs.append(Path("/usr/share/fonts/opentype/noto"))
    return dirs


def resolve_font(weight: str) -> str:
    """weight: black|bold|regular. 노토 산스 한글 폰트가 없으면 저장소 BlackHanSans 로 폴백."""
    names = FONT_FILES.get(weight) or FONT_FILES["bold"]
    for d in font_dirs():
        for n in names:
            p = d / n
            if p.is_file() and p.stat().st_size > 1000:
                return str(p)
    if FONT_REPO_FALLBACK.is_file():
        return str(FONT_REPO_FALLBACK)
    raise FileNotFoundError(
        "한글 폰트를 찾지 못했습니다. SHORTS_FONT_DIR 에 NotoSansCJKkr-{Black,Bold,Regular} 를 설치하세요 "
        "(scripts/shorts/install_fonts.sh)."
    )
