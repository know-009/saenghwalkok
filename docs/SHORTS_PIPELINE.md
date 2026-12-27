# 생콕(@saengkok) 쇼츠 무인 자동 파이프라인

생활콕 블로그 글이 매일 06:30 KST `Daily Publish` 로 발행되면, 그 글 중 최대 1~2편으로
세로 쇼츠(1080×1920)를 만들어 유튜브 **생콕(@saengkok)** 채널에 자동 업로드한다.
**피클 크레딧 0원** — 무료 Gemini TTS · 무료 Groq Whisper · FFmpeg · Pillow · 무료 YouTube Data API 만 쓴다.

## 흐름

```
Daily Publish (성공) ─workflow_run─▶ Shorts Publish (.github/workflows/shorts-publish.yml)
  1. 당일 발행 글 선택  scripts/shorts/posts.py
       data/daily_reports/YYYY-MM-DD.json 의 published 글 + content/*/*.md (front matter date == 오늘) 합집합
       이미 업로드(data/shorts/state.json uploads) · 당일 실패분 제외, 섹션 우선순위 trend > subsidy > calendar > schedule > tools > fortune
  2. 대본  scripts/shorts/script_gen.py · comments.py
       writers/llm.py 무료 LLM 체인(review: Gemini→EXAONE→로컬)에게 JSON 대본 요청(5~6 본문 컷)
       → 검증(컷 수·자막 줄 길이·cue·이미지 키·강조 행) → 실패 시 1회 재요청
       → 제목·노란 메인 배너 규칙: 제목은 일상어 클릭형(15~60자, 목표 25~40자 · 모바일 잘림선 앞 40자 안에 숫자·기한),
         배너는 0.5초 훅 한 줄(공백 제외 8~20자 · 숫자·기한·이득·경고 중 하나 필수 · ~연장·~안내·~요약·~발표·~브리핑 같은
          건조한 명사형 끝맺음 반려, 행정 용어·축약 금지, 최소 글자 34px 한 줄 폭(940px) 넘으면 잘림 반려)
       → 제목 ↔ 배너 한 쌍 검사(yt-package 번안): 제목=검색·정보 요약, 배너=감정·이득·기한 훅. 같은 말·같은 숫자 반복 금지
         (조사·불용어를 뺀 공유 내용어 2개 이상 또는 숫자 겹침 → 반려·재생성)
       → 0~3초 훅 검사(yt-script·hookscore 번안, scripts/shorts/hooks.py): cuts[0] 첫 문장을 5요소
         (구체성·시청자 지목·손실·이득·궁금증·짧음)로 채점(평균 60% + 가장 약한 요소 40%), 45점 미달이거나
         인사·예고·채널 소개로 시작하면 반려·재생성. 훅 공식 10가지(숫자·금액, 기한·마감, 손실 회피, 통념 뒤집기,
         시청자 호명, 질문, 경고, 숨은 혜택, 숫자 리스트, 공개·방법)를 프롬프트에 넣고, 통과한 점수는 script.json `hook_check` 에 남긴다
       → 위반 시 재생성(최대 2회)
       → 아웃트로 컷은 코드가 항상 덧붙임:
          "생활정보를 빠르게 받고 싶다면 구독과 좋아요 부탁드려요! 자세한 내용은 설명란의 생활콕에서 확인하세요."
       → 첫 고정 댓글 문구 `comment_text` 를 5가지 스타일로 돌아가며 자동 생성(2줄):
          1줄 `'생활콕' 검색 또는 채널 프로필 링크에서 더 자세히 확인하세요.` + 2줄 주제 맞춤 질문 1개
          스타일 순환: experience(경험 공유) → next_topic(다음 주제 요청) → check(간단 체크·공감)
                       → choice(선택형 A vs B, 대본의 comment_options 사용) → hidden_tip(숨은 꿀팁 제보)
          같은 문구를 설명란에도 넣고, script.json·youtube_meta.json·state.json 에 저장한다.
  3. 무료 TTS  scripts/shorts/tts.py
       gemini-3.8-flash-tts (Zephyr) 우선 → 429/한도면 gemini-3.8-flash-lite-tts (Zephyr) 폴백
       전체 컷을 "\n...\n" 쉼으로 이어 통짜 1회 호출 · 1.0배속 정속 · 스타일 고정
       모델별 하루 한도 10회, 파이프라인 총 호출은 하루 8회 소프트 상한(data/shorts/state.json)
  4. 자동 검수 게이트  scripts/shorts/whisper.py · verify.py
       a) Groq whisper-large-v3 (1.0배속 원본) 전사 → 문자 단위 정렬:
          생략 글자 0개 · 컷 문장 전부 존재 · 대본 덮은 비율(coverage) ≥ 0.97 · precision ≥ 0.80
          (Whisper 가 문장을 중복·환각으로 덧붙여도 대본이 전부 전사됐으면 탈락시키지 않음)
          ※ Groq prompt 제한은 글자 수가 아니라 UTF-8 바이트(896B) — 840B 로 자르고, 400 이면 prompt 없이 재시도
       b) 컷 경계: Whisper 단어 시각으로 컷 순서·구간을 잡고, 실제 분할은 오디오의 가장 긴 무음 구간(≤ -42 dBFS) 중앙
          (Whisper 단어 시각이 0.1~0.5초 틀어져도 실패하지 않게)
       c) 컷별 앞 0.20초 · 뒤 0.30초 무음 여유(1.0x) → FFmpeg atempo=1.20 → 잘림 검수
          · 컷 앞·뒤 0.15초 평균 RMS ≤ -40 dBFS (1.2배속에서도 0.15초 무음 여유가 남는지)
          · 발화 끝 30ms 평균 레벨 ≤ -30 dBFS (끝음절이 높은 소리 그대로 잘리지 않고 자연 감쇠로 끝나는지)
          · 컷 뒤 자연 감쇠 꼬리는 -48dB 아래로 떨어질 때까지 최대 0.15초까지 유지
       실패하면 Whisper 재전사 1회 → TTS 재생성(최대 2회 시도) → 그래도 실패하면 업로드 중단(상태 기록)
  5. 렌더  scripts/shorts/render.py · svg_raster.py
       1080×1920 · 30fps · H.264 + AAC(-14 LUFS loudnorm) + faststart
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
| `scripts/shorts/whisper.py` | Groq Whisper 전사(단어 타임스탬프) |
| `scripts/shorts/verify.py` | 생략 0%·유사도 검증, 무음 경계 분할, atempo=1.20, 잘림 검사 |
| `scripts/shorts/svg_raster.py` | 본문 도표 SVG → 4배 PNG(Pillow) |
| `scripts/shorts/render.py` | 자막·배지·프레임·오디오 믹스·mp4 조립 |
| `scripts/shorts/youtube.py` | OAuth 토큰·Resumable Upload·상태 확인·첫 댓글(commentThreads.insert)·설명 수정 (CLI 겸용) |
| `scripts/shorts/state.py` | `data/shorts/state.json` (업로드·TTS 호출 수·실패 기록) |
| `scripts/shorts/pipeline.py` | 오케스트레이터 CLI |
| `scripts/shorts/install_fonts.sh` | Noto Sans CJK KR(Black/Bold/Regular) 설치 |
| `.github/workflows/shorts-publish.yml` | Daily Publish 성공 직후 자동 실행 + 수동 실행 |
| `tests/test_shorts.py` | 회귀 테스트 57개(네트워크 0) |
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
# 오늘 발행 글 중 1편 자동 처리(대본→TTS→검수→렌더→업로드)
python scripts/shorts/pipeline.py --count 1

# 업로드 없이 확인만
python scripts/shorts/pipeline.py --date 2026-12-27 --dry-run --slug some-slug

# 특정 글 여러 개를 지정 순서로(오늘 밀린 글 일괄 처리 등)
python scripts/shorts/pipeline.py --date 2026-12-27 --count 7 --retry \
  --slugs slug1,slug2,slug3 --max-tts 10
```

- `--max-tts N`: 그날 TTS 호출 총 상한(기본 8). 무료 한도를 넘지 않게 보호하며, 실제 429 가 나면 그 모델은 그날 소진 처리하고 다음 모델로 폴백, 둘 다 소진이면 즉시 중단한다.
- `--resume`: 작업 폴더(`shorts_work/<날짜>/<슬러그>/`)의 기존 `script.json` 敶 TTS wav 를 재사용해 새 LLM·TTS 호출 없이 검수·렌더·업로드만 다시 한다. `tts_source.json` 의 대본 해시가 다르면(대본이 새로 생성된 경우) wav 를 재사용하지 않는다.
- Actions 화면에서 `Shorts Publish` → `Run workflow` 로 날짜·편수·dry-run 지정 실행 가능.
- 업로드만 따로: `python scripts/shorts/youtube.py --file x.mp4 --title "…" --description-file desc.txt --tags "a,b"`.

## 무료 한도 메모

- YouTube Data API: 10,000 units/일, `videos.insert` 1건 = 1,600 units → **하루 약 6편**.
- Gemini TTS: 모델별 10회/일 전후(실측 429) → 통짜 1회 호출이라 **편당 1회**(재시도 포함 2회). 하루 1~2편이면 여유.
- Groq Whisper: 무료 티어 분당 요청 제한(편당 1~2회 호출).
