# 생콕(@saengkok) 쇼츠 무인 자동 파이프라인

생활콕 블로그 글이 매일 06:30 KST `Daily Publish` 로 발행되면, 그 글 중 최대 3편으로
세로 쇼츠(1080×1920)를 만들어 유튜브 **생콕(@saengkok)** 채널에 자동 업로드한다.
아침 실행이 무료 한도(`quota`)로 멈췄거나 시도 없이 미처리로 남은 날은 **매일 17:30 KST 오라클 2호기 정각 트리거**
(`/opt/koktip-trigger/shorts-retry.sh`, GitHub `workflow_dispatch`)가 최근 2일의 미처리 글을 최신 날짜부터
`--count 3 --retry 없음`으로 딱 1회 이어서 처리한다. 품질·검수 실패(`failed`) 글은 자동 재시도하지 않는다.
**피클 크레딧 0원** — 무료 Gemini TTS · 무료 Groq Whisper · FFmpeg · Pillow · 무료 YouTube Data API 만 쓴다.

## 흐름

```
Daily Publish (성공) ─workflow_run─▶ Shorts Publish (.github/workflows/shorts-publish.yml)
매일 17:30 KST ─오라클 2호기 shorts-retry.sh (workflow_dispatch, quota·미시도일 때만 1회)─▶ 같은 워크플로우
  0. 빠른 확인  scripts/shorts/pending.py  (서드파티 0 · 네트워크 0)
       미처리 글이 0편이면 TTS·YouTube API 를 전혀 부르지 않고 0건 처리로 정상 종료(success)
       있다면 다음 단계 진행 — 17:30 트리거는 --count 3 --pending-days 2 (--retry 없음)
  1. 글 선택  scripts/shorts/posts.py
       data/daily_reports/YYYY-MM-DD.json 의 published 글 + content/*/*.md (front matter date == 해당 날짜) 합집합
       --pending-days N: 오늘(또는 --date)부터 거꾸로 N일을 최신순으로 훑어 밀린 날 글까지 채운다(2026-12-27 이전은 제외)
       이미 업로드(data/shorts/state.json uploads) · 실패분 제외(단, tts_quota·youtube_quota 는 한도 창이 바뀌면 자동 재시도), 섹션 우선순위 trend > subsidy > calendar > schedule > tools > fortune
  2. 대본  scripts/shorts/script_gen.py · comments.py
       writers/llm.py 무료 LLM 체인(review: Gemini→EXAONE→로컬)에게 JSON 대본 요청(5~6 본문 컷)
       → 검증(컷 수·자막 줄 길이·cue·이미지 키·강조 행) → 게이트에 걸리면 이전 오류를 [이전 응답의 오류]로 피드백해 통과할 때까지 최대 5회 재시도(LLM_ATTEMPTS=5). 단 429·무료 한도 소진 응답이면 같은 한도 창에서는 회복되지 않으므로 즉시 중단 — 최종 사유는 summary.json 에 기록
       → 자막 줄바꿈 보정(scripts/shorts/caption_lines.py, kiwipiepy 품사 분할 · 오프라인 0토큰):
         LLM 이 자막 한 줄을 길게 줘도 재요청 없이 어절(공백) 경계에서만 다시 나눈다. 어절 중간은 쪼개지 않으므로
         조사·어미가 줄 첫머리에 홀로 오지 않고, 종결·연결 어미(EF/EC)·문장부호·조사 뒤에서 끊는다.
         관형사·관형형(MM/ETM) 뒤·의존명사 앞·강조어(hl) 가운데는 피한다. Kiwi 모델은 프로세스당 1회 초기화해 재사용.
         kiwipiepy 가 없는 환경·예외 입력은 같은 규칙의 어절 경계 DP 폴백, 쪼갤 수 없는 한 어절은 기존처럼 반려·재요청.
       → 제목·노란 메인 배너 규칙: 제목은 일상어 클릭형(15~60자, 목표 25~40자 · 모바일 잘림선 앞 40자 안에 숫자·기한),
         배너는 0.5초 훅 한 줄(공백 제외 8~20자 · 숫자·기한·이득·경고 중 하나 필수 · ~연장·~안내·~요약·~발표·~브리핑 같은
          건조한 명사형 끝맺음 반려, 행정 용어·축약 금지, 최소 글자 34px 한 줄 폭(940px) 넘으면 잘림 반려)
       → 제목 ↔ 배너 한 쌍 검사: 제목=검색·정보 요약, 배너=0.5초 훅. 핵심 키워드가 3~4개 겹치는 것은 기억에 도움이 되므로
         정상 허용(2026-12-29 근 님 승인). 두 문장이 판박이 복붙 수준(정규화 문자열 완전 일치 또는 문장 유사도 ≥ 0.78)일 때만 반려·재생성
       → 0~3초 훅 검사(yt-script·hookscore 번안, scripts/shorts/hooks.py): cuts[0] 첫 문장을 5요소
         (구체성·시청자 지목·손실·이득·궁금증·짧음)로 채점(평균 60% + 가장 약한 요소 40%), 45점 미달이거나
         인사·예고·채널 소개로 시작하면 반려·재생성. 훅 공식 10가지(숫자·금액, 기한·마감, 손실 회피, 통념 뒤집기,
         시청자 호명, 질문, 경고, 숨은 혜택, 숫자 리스트, 공개·방법)를 프롬프트에 넣고, 통과한 점수는 script.json `hook_check` 에 남긴다
       → 위반 시 오류 메시지(훅 점수는 구체성·지목·손익·궁금·짧음 5요소 점수까지 포함)를 붙여 최대 5회까지 다시 쓰고, 그래도 실패하면 summary.json 에 사유를 남기고 중단(429 한도는 즉시 중단)
       → TTS 대본 필수 규칙(2026-12-29 최종 합의): 본문 5~6컷(권장 6컷) · 1컷 1문장 · 컷당 25~45자(하드 50자) ·
         아웃트로 57자 포함 총 ≤300자(본문 ≤243자) · 금액·날짜·비율·측정·법적 수치만 아라비아 숫자+`%`·`℃`
         (한글 수사 금지, 관용 수량사 한/두/첫/한두 허용) · 컷당 숫자 토큰 ≤3 · 쉼표 ≤1 · 문장 끝 `.`/`?`/`!` ·
         영문자·괄호·따옴표·`~·→/`·이모지·마크다운·`<태그>` 금지(영문 약어는 한글 발음 IRP→아이알피).
         위 [TTS 대본 필수 규칙] 블록을 프롬프트에 그대로 넣고, 황금 포맷 예시가 컷 수·길이에서 겹치면 위 규칙이 우선한다.
       → 숫자·길이 근본 대책(2026-12-29): LLM 은 숫자·날짜·금액·%를 아라비아 숫자 그대로만 쓰고("2027년", "10%", "3년간"),
         TTS 발음용 한글 띄어 읽기는 speech.speech_text 가 코드로 일관 변환한다(6월→유월, 10월→시월,
         2026.12.29→이천이십육년 십이월 이십구일, 12/31→십이월 삼십일일, 5~10%→오 퍼센트에서 십 퍼센트).
         한글 수사("삼 년간"·"십 퍼센트"·"열여섯 자리"·"이십이십칠년")는 게이트에서 반려한다.
         Whisper 검수 정규화(verify.norm_text → speech.canonical_numbers)는 양쪽 표기를 같은 문자열로 통일한다.
       → 아웃트로 컷은 코드가 항상 덧붙임:
          "생활정보를 빠르게 받고 싶다면 구독과 좋아요 부탁드려요! 자세한 내용은 설명란의 생활콕에서 확인하세요."
       → 첫 고정 댓글 문구 `comment_text` 를 5가지 스타일로 돌아가며 자동 생성(2줄):
          1줄 `'생활콕' 검색 또는 채널 프로필 링크에서 더 자세히 확인하세요.` + 2줄 주제 맞춤 질문 1개
          스타일 순환: experience(경험 공유) → next_topic(다음 주제 요청) → check(간단 체크·공감)
                       → choice(선택형 A vs B, 대본의 comment_options 사용) → hidden_tip(숨은 꿀팁 제보)
          같은 문구를 설명란에도 넣고, script.json·youtube_meta.json·state.json 에 저장한다.
  3. 무료 TTS  scripts/shorts/tts.py
       TTS 직전 하드 린트(0원, `<long pause>` 결합 전): 발화형에 영문자·금지 기호·숫자 잔존 0, 컷 길이·총 길이·숫자 토큰 수 검사.
       gemini-3.8-flash-tts (Zephyr) 우선 → 429/한도면 gemini-3.8-flash-lite-tts (Zephyr) 폴백
       API 호출은 편당 1회 — 컷을 공식 인라인 태그 `<long pause>` 로 이은 발화문 1개(part 1개) · 1.0배속 정속 · style 없음
       편 내 모델 혼용 금지 · 캐시 키 sha256(speech_text + speech_ver + model + voice + pause_mode) · `--resume` 재사용
       모델별 하루 한도 10회, 파이프라인 총 호출은 하루 8회 소프트 상한(data/shorts/state.json)
       ※ 무료 한도는 태평양 자정 = 17:00 KST(겨울)에 리셋 → 호출 수·소진 표시를 달력 날짜가 아니라
          17:00 KST 에 시작하는 '한도 창(quota day)' 라벨(`posts.quota_day_kst`)로 센다.
          그래서 17:30 KST 오라클 재시도가 새 창의 한도를 그대로 쓴다(아침 07:36 의 429 가 저녁까지 막지 않는다)
  3-1. 문장 사이 무음 컷  scripts/shorts/silence.py (auto-editor, Unlicense·무료)
       2026-12-29 최종 합의: auto-editor 선행 무음컷은 핵심 경로에서 끈다(`config.SILENCE_TRIM=False`).
       Gemini TTS 자연 쉼이 충분하고 `split_cuts`가 중간 쉼을 이미 버리므로 발화 머리·꼬리 절단 위험만 있다.
       옵션으로만 켠다: `--margin 0.15sec --edit audio:threshold=-45dB`(결과가 원본 40% 미만이거나 미설치·실패 시 원본 유지).
  4. 자동 검수 게이트  scripts/shorts/whisper.py · verify.py
       a) Groq Whisper **prompt 없이**(키 삭제, 빈 문자열도 안 보냄) · language=ko · temperature=0 · word 타임스탬프.
          `whisper-large-v3-turbo` 우선 → 게이트 탈락 시에만 `whisper-large-v3`(무힌트) 1회 추가,
          두 모델은 `(pass, min_cut_sim, coverage, precision)` 사전식 선택. |sim 차|>0.05 또는 핵심 토큰 불일치면 WARN.
          새 정렬 게이트(모두 만족): coverage ≥ 0.97 · precision ≥ 0.85 · 컷별 best-window 유사도 ≥ 0.90(단조 커서) ·
          숫자 토큰 순서·값 exact · 극성어(안·못·없·않·불가·제외·이상·이하·초과·미만·인상·인하·상승·하락) 어절 경계 exact ·
          locked_tokens(고유명사·약어, pron_map 역매핑 허용) exact · omitted_rate ≤ 0.01 ·
          말속도 0.13~0.30초/정규화글자(atempo 전 1.0x WAV) · `<long pause>` 태그 낭독 흔적 없음.
          (폐기: omitted_chars==0 단독 탈락 · 모든 컷 exact substring 단독 조건. 컷 0.90~0.93 비핵심 1자 치환은 WARN·통과)
       b) 컷 경계: Whisper 단어 시각으로 컷 순서·구간을 잡고, 실제 분할은 ±0.6초 창에서 가장 긴 무음 구간(≤ -42 dBFS, ≥0.08초) 중앙
       c) 컷별 앞 0.20초 · 뒤 0.30초 무음 여유(1.0x) → FFmpeg atempo=1.20 → 잘림 검수
          · 컷 앞·뒤 0.15초 평균 RMS ≤ -40 dBFS
          · 끝 30ms decay 이중 판정: ≤ -30dB PASS / -30~-26dB 는 끝 40ms 피크·감쇠 슬로프 재검사 후 통과 시 15ms 페이드아웃+WARN /
            > -26dB 또는 끝 20ms RMS > -28 dBFS 는 FAIL
          · tail_clip FAIL 이면 컷 끝점을 뒤쪽으로만 0~+0.18초 연장(다음 컷 첫 단어 시작 -0.03초 클램프) 후 재검사
       실패 분기: 탈락 원인이 결함 컷 1개로 확정(그 컷 best-window <0.90) + TTS 여지 → 그 컷만 같은 모델·보이스로 단독 재합성
       (15~30ms 코사인 크로스페이드·RMS ±1.5dB 스플라이스) → 재전사. 결함 컷 2개 이상이면 편 전체 1회 재생성. 편당 TTS 최대 2회.
       그래도 실패하면 업로드 중단(상태 기록). Whisper 재전사는 TTS 0회.
  5. 렌더  scripts/shorts/render.py · svg_raster.py
       1080×1920 · 30fps · H.264 + AAC(-14 LUFS loudnorm) + faststart
       자막 시각은 ffprobe 실측 duration 누적 · A/V 길이차 ≤0.05초(패딩 전 측정) · MP4 끝 0.2초 무음 패딩은 영상·오디오를 함께 연장
       검은 배경 #000000 + 상단 흰 pill + 노랑 배너 + 세로 정중앙 표/이미지(도표는 SVG→PNG, 표 행 강조) + 컬러 배지 + 자막 카드 + 노랑 진행바 + 푸터(생활콕 · koktip.com)
  6. 업로드  scripts/shorts/youtube.py
       YT_SAENGBAEK_* OAuth(refresh token) → videos.insert Resumable Upload, public, category 27(Education),
       selfDeclaredMadeForKids=false, 제목 끝 #Shorts, 설명 = 요약 + 첫 고정 댓글 문구 + 블로그 원문 링크 + 해시태그
       업로드 후 `commentThreads.insert` 로 첫 고정 댓글 게시를 시도한다:
         · 현재 OAuth 스코프(youtube.upload + youtube.readonly)에는 댓글 권한이 없어 403 → `comment_status: scope_required` 로 기록하고 계속
         · Google Cloud OAuth 동의 화면에 `youtube.force-ssl` 스코프를 추가해 토큰을 다시 받으면 같은 코드로 그대로 자동 게시된다
       설명란은 접기 전에 보이는 앞 두 줄이 검색 스니펫이 된다(yt-seo 번안): 요약 2줄 → 원문 링크 → 첫 고정 댓글 문구 → 해시태그
       태그는 주제어를 맨 앞에 두고 해시태그·브랜드 태그를 중복 없이 최대 10개
       성공한 video_id 는 data/shorts/state.json 에 기록 → 같은 글은 다시 안 올린다
```

## 파일

| 경로 | 역할 |
| --- | --- |
| `scripts/shorts/config.py` | 규격·한도·팔레트·폰트 탐색 |
| `scripts/shorts/posts.py` | 당일 글 선택·글/이미지/표 로딩 |
| `scripts/shorts/script_gen.py` | LLM 대본 생성·검증(제목·배너·제목↔배너 한 쌍·훅)·아웃트로(구독·좋아요) 고정 |
| `scripts/shorts/hooks.py` | 한국어 0~3초 훅 품질 검사(yt-script·hookscore 번안 — 공식 10가지 + 5요소 채점) |
| `scripts/shorts/comments.py` | 첫 고정 댓글 문구(5가지 스타일 순환 + 주제 맞춤 질문, 2줄) |
| `scripts/shorts/tts.py` | Gemini 무료 TTS 1회 호출 + 429 폴백 |
| `scripts/shorts/silence.py` | TTS 문장 사이 긴 무음 컷(auto-editor 래퍼 — 2026-12-29 부터 기본 꺼짐, 옵션) |
| `scripts/shorts/caption_lines.py` | 자막 줄바꿈 품사 기반 분할(kiwipiepy, 오프라인 0토큰, 폴백 내장) |
| `scripts/shorts/whisper.py` | Groq Whisper 전사(prompt 없음 · turbo→v3 · (pass,min_cut_sim,coverage,precision) 사전식) |
| `scripts/shorts/verify.py` | 새 정렬 게이트 + 무음 경계 분할(±0.6s) + decay 이중판정·뒤쪽 연장 + 단일 컷 스플라이스 + atempo=1.20 |
| `scripts/shorts/svg_raster.py` | 본문 도표 SVG → 4배 PNG(Pillow) |
| `scripts/shorts/render.py` | 자막·배지·프레임·오디오 믹스·mp4 조립 |
| `scripts/shorts/youtube.py` | OAuth 토큰·Resumable Upload·상태 확인·첫 댓글(commentThreads.insert)·설명 수정 (CLI 겸용) |
| `scripts/shorts/state.py` | `data/shorts/state.json` (업로드·TTS 호출 수·실패 기록) |
| `scripts/shorts/pipeline.py` | 오케스트레이터 CLI (`--pending-days` `--retry` `--check-only`) |
| `scripts/shorts/pending.py` | 미처리 글 빠른 확인(서드파티 0 — Actions 0건 즉시 종료용) |
| `scripts/shorts/install_fonts.sh` | Noto Sans CJK KR(Black/Bold/Regular) 설치 |
| `.github/workflows/shorts-publish.yml` | Daily Publish 성공 직후 + 오라클 2호기 17:30 KST 트리거(workflow_dispatch) + 수동 실행 (GitHub cron 없음) |
| `tests/test_shorts.py` | 회귀 테스트 84개(네트워크 0) |
| `data/shorts/state.json` · `data/shorts/runs/YYYY-MM-DD/*.json` | 상태·실행 리포트(커밋 대상) |
| `shorts_work/YYYY-MM-DD/<slug>/` | 작업물(mp4·wav·script.json·verify_report.json) — gitignore, Actions artifact 14일 보관 |

## 필요한 GitHub Actions 시크릿 (know-009/saenghwalkok)

| 시크릿 | 용도 |
| --- | --- |
| `GEMINI_API_KEY` | 대본 LLM(기존) + 무료 TTS |
| `LG_EXAONE_API_KEY` | 대본 LLM 폴백(기존) |
| `GROQ_API_KEY` | 무료 Whisper 검수 |
| `YT_SAENGBAEK_CLIENT_ID` · `YT_SAENGBAEK_CLIENT_SECRET` · `YT_SAENGBAEK_REFRESH_TOKEN` | 생콕(@saengkok, 채널 ID `UCIJYm0lz7ZXisqQstoMBgCw`) 업로드 OAuth |

> 이름의 `SAENGBAEK` 은 채널 개설 당시 이름이며 채널 ID 기준으로 묶여 있어 생콕으로 이름을 바꾼 뒤에도 그대로 쓴다.

## 사용법

```bash
# 오늘 발행 글 중 최대 3편 자동 처리(대본→TTS→검수→렌더→업로드)
python scripts/shorts/pipeline.py --count 3

# 17:30 KST 트리거와 같은 방식(수동 점검): 최근 2일 미처리 글을 오늘부터 거꾸로 이어서(최대 3편, --retry 없음)
python scripts/shorts/pipeline.py --pending-days 2 --count 3

# 처리 없이 미처리 글만 확인(네트워크 0) — Actions 가 0건일 때 즉시 정상 종료하는 데 쓴다
python scripts/shorts/pending.py --pending-days 7 --retry --count 6

# 업로드 없이 확인만
python scripts/shorts/pipeline.py --date 2026-12-27 --dry-run --slug some-slug

# 특정 글 여러 개를 지정 순서로(오늘 밀린 글 일괄 처리 등)
python scripts/shorts/pipeline.py --date 2026-12-27 --count 7 --retry \
  --slugs slug1,slug2,slug3 --max-tts 10
```

- `--max-tts N`: 그 한도 창의 TTS 호출 총 상한(기본 8). 무료 한도를 넘지 않게 보호하며, 실제 429 가 나면 그 모델은 그 창 소진 처리하고 다음 모델로 폴백, 둘 다 소진이면 즉시 중단한다. YouTube 무료 쿼터(quotaExceeded·uploadLimitExceeded)도 같은 `quota` 상태로 중단해 남은 글을 다음 17:30 재시도에 넘긴다.
- `--pending-days N`: 오늘(또는 `--date`)부터 거꾸로 N일을 최신순으로 훑어 밀린 글을 채운다. 쇼츠 시작일 `2026-12-27` 이전 글은 제외(`config.SHORTS_BACKLOG_SINCE`).
- `--retry`: 이전에 실패한 글도 다시 시도한다(사용자 피드백 뒤 수동 전용 — 자동 트리거는 쓰지 않는다. 한도 소진 quota 실패는 이 플래그 없이도 다음 한도 창에서 재시도).
- `--check-only`: 처리 없이 미처리 글 개수·목록만 `SHORTS_PENDING {...}` 으로 출력.
- 종료 코드: `ok`·`no_posts`·한도 소진(`quota`, 일부만 올라가 `partial` 인 경우 포함)은 **0**(다음 17:30 이어받음), 검수·업로드·대본 게이트 같은 한도 외 실패가 남으면 **1**.
- `--resume`: 작업 폴더(`shorts_work/<날짜>/<슬러그>/`)의 기존 `script.json` 敶 TTS wav 를 재사용해 새 LLM·TTS 호출 없이 검수·렌더·업로드만 다시 한다. `tts_source.json` 의 대본 해시가 다르면(대본이 새로 생성된 경우) wav 를 재사용하지 않는다.
- Actions 화면에서 `Shorts Publish` → `Run workflow` 로 날짜·편수(1~10)·`pending_days`·`retry`·`dry_run` 지정 실행 가능.
- 업로드만 따로: `python scripts/shorts/youtube.py --file x.mp4 --title "…" --description-file desc.txt --tags "a,b"`.

## 무료 한도 메모

- YouTube Data API: 10,000 units/일, `videos.insert` 1건 = 1,600 units → **하루 약 6편**(댓글 50 units 포함).
- Gemini TTS: 모델별 10회/일 전후(실측 429) → 발화문 1개를 1회 호출이라 **편당 1회**(재시도 포함 2회). 하루 8회 소프트 상한.
- 무료 한도 리셋 시각은 태평양 자정 = **17:00 KST(겨울 기준)** → 매일 **17:30 KST** 오라클 재시도가 리셋 직후 빈 한도로 밀린 글을 이어서 처리한다.
- Groq Whisper: 무료 티어 분당 요청 제한(편당 1~2회 호출).
