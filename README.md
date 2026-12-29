# 생활콕 (saenghwalkok)

생활·알뜰·세금·경제 정보를 "콕" 집어 주는 대한민국 생활정보 블로그의 정적 사이트입니다.
빌드 도구 없이 **순수 Python**으로 정적 HTML을 만들고, **Cloudflare Pages**(무료)에 배포합니다. 유지비 0원.

- 운영 주소: https://koktip.com (Cloudflare Pages 프로젝트 `saenghwalkok`)
- GitHub: https://github.com/know-009/saenghwalkok (저장소 생성 대기)
- 현재 단계: **M2 — 무료 도구·수집 파이프라인·초기 콘텐츠 구축**

## 폴더 구조

```text
content/
  calendar/  subsidy/  trend/  schedule/  fortune/  tools/   # 글(마크다운, 폴더명 = 섹션)
  _pages/                                                   # 고정 안내 페이지(소개·개인정보처리방침·이용약관·면책·문의)
data/
  site.json             # 사이트 설정(이름·주소·메뉴·도구 목록·광고 스위치·문의처)
  media_specs.json      # 글별 이미지 큐레이션 스펙(대표 사진·인포그래픽 항목)
  yearly_constants.json # 연도별 공식 상수(팩트체크 기준 데이터)
  dream_keywords.json   # 꿈해몽 시드 키워드(보편 상징 24종, 상황별 세부 해몽·현실 조언 포함)
  fortune_interpretations.json # 사주 오행·일간 10종·띠 성향·삼재, 일진 해설·띠별 등급 문구
  saju_table.json       # 1900~2050 일진·음력·사주 기준표(lunar-python 1.5.0 생성)
  collected/            # 수집기 실측 결과(YYYY-MM-DD.json, 키 값 없음)
  db.json               # 증분 빌드용 페이지 지문(fingerprint) 저장소
templates/              # base · index · hub · article · page · tool · 404 (순수 {{token}} 치환)
scripts/
  build.py              # 정적 빌드 엔진(증분 빌드 + 도구 페이지)
  validate_post.py      # 발행 전 팩트체크·품질 검증 (우회 플래그 없음, 본문 유사도 중복 차단 포함)
  check_links.py        # 빌드 산출물 내부 링크·이미지·앵커 검사 (wjdp/htmltest v0.17.0 래퍼, 외부 요청 0)
  check_seo.py          # 빌드 산출물 SEO·JSON-LD·사이트맵 1:1 정합 검사 (표준 라이브러리만)
  saju.py               # 사주·만세력·삼재 계산 코어 (lunar-python 고정)
  gen_fortune_data.py   # 사주·일진 클라이언트 기준표 생성기
  tool_pages.py         # 오늘의 운세·사주·꿈해몽·예적금 계산기 페이지 정의
  collectors/           # 무료 API 3종(finlife·gov24·opendart) + 무키 소스 수집기(keyless·expanded·issue_trends)
  writers/              # 글쓰기 2단계 파이프라인(EXAONE 초안 → Gemini 검수 → validate_post)
  media/                # 이미지 파이프라인: 사진 검색(sources)·썸네일 카드(thumbs)·SVG 도표(diagrams)·매니페스트(manifest)·총괄(pipeline)
  markdown_lite.py      # 경량 마크다운 렌더러(이미지 지시줄 → 반응형 figure)
  check_layout.py       # Playwright 320/375/1280 레이아웃·도구 동작 검증
  check_media.py        # Playwright 375×812 이미지 로드(naturalWidth>0)·alt 검증 + 스크린샷
  deploy_cloudflare.py  # Cloudflare Pages Direct Upload 배포
assets/                 # style.css(디자인 시스템 v1.3), tool-detail.css, favicon.svg
assets/images/          # 글별 대표 이미지·도표(assets/images/posts/{slug}/), 매니페스트, og-default.png
assets/fonts/           # 자체 카드용 한글 폰트 BlackHanSans(OFL) + 라이선스
docs/DESIGN_SYSTEM.md   # 디자인 시스템 표준(색·타이포·컴포넌트·금지 패턴·체크리스트)
docs/WRITING_GUIDE.md   # 고정 5단 뼈대·모바일 가독성·2단계 작성 표준
drafts/rejected/YYYY-MM-DD/  # 반려 초안(.md) + plan·사유 메타(.meta.json) — 빌드·배포 제외, 승인 후 재가공용
public/                 # 빌드 산출물 (.gitignore, 배포 대상)
tests/                  # 사주 고정 벡터 · 팩트체크 · 빌드 · 디자인 시스템 회귀 테스트 (fixtures/layout_stress.html)
```

## 디자인 시스템

- 기준 문서: [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md) — 색·타이포·간격 토큰, 컴포넌트 규격, 375px 0-overflow 원칙, 금지 패턴, 새 글·카테고리·계산기 체크리스트.
- `assets/style.css`의 `:root` 토큰과 컴포넌트 클래스가 문서와 1:1 대응합니다. 새 스타일은 토큰과 기존 클래스를 먼저 재사용하세요.
- 계산기 표준 레이아웃은 `templates/tool.html`을 사용합니다.

## 명령어

```bash
pip install -r requirements.txt

python scripts/validate_post.py   # 모든 글 팩트체크 + 이미지(대표 1 + 본문 1, alt, 파일 존재) + 본문 유사도 중복(≥85)
python scripts/build.py           # 증분 빌드 → public/
python scripts/build.py --full    # 전체 재생성
python scripts/build.py --clean   # public/ 비우고 전체 빌드
python scripts/check_links.py     # public/ 내부 링크·이미지·앵커 검사 (htmltest, 0.05초)
python scripts/check_seo.py       # public/ SEO·JSON-LD·사이트맵 정합 검사 (0.13초)
python -m pytest -q               # 테스트 341개(이미지 파이프라인·디자인 시스템·사이트 검사 회귀 포함)
python scripts/check_layout.py --zoom   # 320/375/1280 레이아웃·키보드·200%·도구 동작 검증(Playwright)
python scripts/check_media.py     # 375×812에서 모든 글 이미지 로드(naturalWidth>0)·alt 검증 + 스크린샷

# 이미지 파이프라인: 글별 AI 맞춤 사진 2~3장(대표 1200×630 + 본문 1024×576 1~2장) + SVG 도표 1장
python scripts/media/pipeline.py --all          # content/ 모든 글에 생성·삽입(멱등)
python scripts/media/pipeline.py --stats        # 적용 현황·용량
python scripts/media/pipeline.py --og-default   # 사이트 기본 og 카드 생성

# 수집기 실측(키는 환경변수로만. 값 출력·저장 금지)
DATA_GO_KR_API_KEY="$DATA_GO_KR_API_KEY" DART_API_KEY="$DART_API_KEY" FINLIFE_API_KEY="$FINLIFE_API_KEY" \
  python scripts/collectors/run_all.py

# 글쓰기 2단계 파이프라인(EXAONE 초안 → Gemini 검수 → validate_post)
LG_EXAONE_API_KEY="$LG_EXAONE_API_KEY" GEMINI_API_KEY="$GEMINI_API_KEY" \
  python scripts/writers/generate.py --all
```

배포(로컬 환경의 금고 토큰 사용, 토큰 값은 출력·파일 저장 금지):

```bash
python scripts/deploy_cloudflare.py --dir public --project saenghwalkok
```

## 이미지 파이프라인 (scripts/media)

모든 글은 **주제 맞춤 AI 실제 사진 2~3장(대표 1 + 본문 1~2) + SVG 도표 1장**을 가진다. 유료 API·카드 등록 없이 무료 경로만 쓰고, 생성마다 품질 검사와 Gemini 비전 주제 검수를 통과해야 한다.

- **대표 이미지**: `assets/images/posts/{slug}/cover.jpg`(1200×630) — 글 제목·설명·3줄 요약·H2 소제목으로 영문 프롬프트를 만들어 무료 AI로 생성한다(`scripts/media/ai_image.py`: Cloudflare Workers AI FLUX → Hugging Face FLUX.1-schnell Space → Pollinations 폴백, 앞이 실패하면 다음으로). 프롬프트에 `no text, no letters, no logos, no watermarks`를 붙이고, 글자 깨짐·주제 불일치가 나오면 검수 사유를 반영해 프롬프트를 다시 기획해 최대 4회 재생성한다. Pollinations 결과물의 우하단 워터마크 띠는 잘라낸다.
- **본문 사진**: `photo-1.jpg`(·`photo-2.jpg`, 1024×576) — 본문 H2가 7개 이상이면 2장, 아니면 1장. 도표와 겹치지 않는 H2 앞에 자동 삽입한다.
- **무검수 외부 사진 금지**: 예전 `SECTION_DEFAULT_QUERIES` 자동 Wikimedia 검색은 삭제했다. 2026-12-25부터 새 키는 **무료 스톡 실사 + AI 다중 화풍 + 한글 도표** 혼합이다: `sources.search_stock`(Openverse CC0/PDM + Wikimedia Commons CC0/PD)이 후보를 검색하고, 다운로드→해상도·품질→Gemini 비전 주제 검수(`mode=stock`, 워터마크·합성 글자 탈락)→글 간 중복을 통과한 사진만 대표(`cover-photo`)로 쓰고 실패하면 AI로 대체한다(실패 시 본문 `photo-1`도 스톡 시도). AI는 화풍 5종(자연광 실사·수채화·플랫 일러스트·3D 아이소메트릭·스튜디오 오브젝트)을 글마다 돌려 한 글 안에서 겹치지 않게 하고, 도표는 요약 수치가 있으면 요약 카드(`cards`), 절차 글이면 단계(`steps`)로 자동 선택하며 비교표(`table`) 유형도 있다. `data/media_specs.json`의 `file` 수동 지정 대표 사진도 같은 검수를 통과해야 한다.
- **제목 주제 기반 장면 선택(2026-12-27)**: `scripts/media/topic_scenes.py`가 글 제목·설명의 핵심 주제어를 먼저 찾아 슬롯(대표·본문1·본문2)마다 **서로 다른** 구체 사물·장소와 스톡 검색어로 바꾼다(예: 연말정산 → 영수증·서류철·계산기, 고향사랑기부제 → 지역 농산물 바구니·시골 마을·특산품 선물 상자, 한파 → 눈 내리는 거리·실외 온도계·수도관 보온재). 예전 고정 예시(저금통·머그컵 등)는 `STOCK_DEFAULT_QUERIES`·`ai_image.py` 기획 프롬프트에서 제거했다. `plan_mix`·`media_plan_for`는 최근 발행 글(`recent_usage`)과 같은 화풍·구도·주제가 대표·본문 사진 1에 연속 배정되지 않게 한다(대표 AI 화풍은 `editorial_photo`↔`studio_object` 번갈아, 본문 사진 1 화풍·구도도 회피).
- **본문 인포그래픽**: `assets/images/posts/{slug}/diagram-1.svg` — viewBox 폭 400의 반응형 SVG(통계·절차·일정·금리 순위 막대·비교 카드·목록·분류 칩). 스펙은 `data/media_specs.json`, 자동 생성 글은 제목·3줄 요약으로 자동 스펙을 만든다.
- **반영**: front matter `cover_image:` + 본문 `![alt](경로 "캡션.")` 이미지 줄들을 멱등하게 삽입한다. 빌더가 `figure.post-cover`/`figure.post-figure`로 렌더하고 `og:image`·`twitter:card`·Article JSON-LD `image`를 대표 이미지로 연결한다. 크기·alt·생성 경로(provider/model/prompt)·품질(quality)·비전 검수(ai_review)·SHA-256은 `assets/images/posts/manifest.json`을 단일 기준으로 쓴다.
- **검증 게이트**(`validate_post.py`): 실제 사진(대표 포함, SVG 도표 제외) 최소 2장~최대 3장 + 도표 1장, `alt` 5자 이상, 로컬 경로·파일 존재·매니페스트. AI 생성 이미지는 엔트로피·표준편차·파일 크기(단색·깨짐 차단)와 Gemini 비전 검수 기록 필수, 서로 다른 글에 같은 파일(SHA-256)·같은 외부 출처가 중복되면 실패. `check_layout.py`·`check_media.py`가 375px에서 넘침 0·이미지 로드(`naturalWidth>0`)를 확인한다.
- **글 생성기 연동**: `scripts/writers/generate.py`가 저장 전에 같은 파이프라인(`attach_media`)을 실행한다. GitHub Actions에서는 `GEMINI_API_KEY`(기획·검수)와 선택 `CLOUDFLARE_AI_TOKEN`(Workers AI 우선)만 있으면 나머지는 키 없이도 동작한다.
- **LLM JSON 계약 선검증(2026-12-27)**: `generate.py`의 `parse_llm_json`이 반환 직전 `ARTICLE_SCHEMA`(제목 8~80자 · 설명 30~160자 · summary 정확히 3줄(각 1~60자) · body 1,500~8,000자에 `## ` 소제목 시작)를 jsonschema 4.26.0으로 1회 검증한다. 구조 위반이면 `attach_media`(AI 이미지 생성) 전에 `ArticleSchemaError`로 즉시 JSON 재시도(`_parse_with_json_retry`)를 한다.
- **본문 유사도 중복 차단(2026-12-27)**: `validate_post.py`가 기발행 `content/` 글과 본문을 정규화해 rapidfuzz 4.0.1 `token_set_ratio ≥ 85.0`이면 반려한다(자기 자신 파일 제외, 제목이 아닌 본문 기준 — 일일 연재 제목은 90점대라 제목 판정은 오탐 위험).
- **빌드 후 링크·SEO 검사(2026-12-27)**: `scripts/check_links.py`(wjdp/htmltest v0.17.0, `/workspace/.local/bin/htmltest` · `$HTMLTEST` · PATH 순 탐색, 미설치 환경은 안내 후 건너뜀)와 `scripts/check_seo.py`(표준 라이브러리)가 `public/`의 깨진 내부 링크·이미지·앵커, canonical·description·h1·OG·JSON-LD·사이트맵 1:1을 확인한다. `work/tests/run_sector.py --sector lint`와 `pytest`에 연동되어 있다.

## 3단계 — GitHub Actions 무인 일일 자동 발행

매일 **06:30 KST(21:30 UTC)** GitHub Actions(`.github/workflows/daily-publish.yml`)가 피클 없이
수집 → 후보 생성 → 글 생성 → 검증 → 빌드 → 테스트 → 레이아웃 검사 → 커밋·푸시 → Cloudflare Pages 배포를 수행한다.

- 오케스트레이터: `python3 scripts/daily_pipeline.py --count 3` (수동 실행은 `gh workflow run daily-publish.yml`)
- 섹터 모듈 `scripts/sectors/`: `subsidy`(보조금24) · `schedule`(예·적금 금리, 공모주 일정) · `trend`(정책브리핑·보건복지부·DART + 확장 공식 기관 금융·세금/일자리·지원/소비자·생활/부동산·복지 브리핑 + **검색 유입용 생활·경제 이슈 브리프**) · `fortune`(일진·띠별 운세)
- 하루 2~3편을 섹터 버킷별로 돌려 가며 고르고, `data/daily_state.json`의 슬러그·주제 지문으로 중복 발행을 막는다(같은 날 재실행해도 멱등). 하루 2편 이상일 때는 **검색 유입용 trend 글 1편을 매일 먼저 확보**한 뒤 나머지 칸을 다른 버킷에서 회전 선택한다.
- `validate_post.py`를 통과한 글만 반영한다. 반려된 후보는 즉시 포기하지 않고 `available` 예비 후보(버킷 균형 순서)에서 아직 시도하지 않은 다음 후보로 자동 폴백해 목표 편수(`count`)를 채운다. 최대 시도는 `count + 3`편(또는 예비 후보 소진)까지이며 `topic_duplicate`·`slug_exists`·당일 `failures` 중복 규칙은 그대로 유지한다.
- 반려된 초안은 라이브 경로(`content/`·`assets/`·매니페스트)에서 치우기 전에 **`drafts/rejected/{YYYY-MM-DD}/{slug}.md`**(반려 마크다운 초안) + **`{slug}.meta.json`**(plan JSON·반려 사유·검증 오류·시각)으로 보관한다. `drafts/`는 `build.py`가 읽지 않으므로 라이브 사이트에 절대 노출되지 않고, 애드센스 승인 후 사람이나 AI가 다듬어 추가 발행(유입 늘리기)하는 예비 원고로 쓰인다. 당일 실패 기록은 `data/daily_state.json`의 `failures`에 그대로 남는다.
- 통과 글이 0편이어도 반려 초안이 있으면 `drafts/`를 커밋해 보관한다(사이트 재빌드·배포는 하지 않고 안전 종료, exit 0).
- 필요한 GitHub Actions 시크릿: `DATA_GO_KR_API_KEY`, `DART_API_KEY`, `FINLIFE_API_KEY`, `LG_EXAONE_API_KEY`, `GEMINI_API_KEY`, `CLOUDFLARE_API_TOKEN`(또는 `CLOUDFLARE_WORKERS_TOKEN`), `CLOUDFLARE_ACCOUNT_ID`(선택, 미지정 시 기본 계정).
- 실행 리포트: `data/daily_reports/YYYY-MM-DD.json`

## 생콕(@saengkok) 쇼츠 무인 자동 업로드

매일 06:30 KST `Daily Publish` 가 성공하면 바로 이어서 `.github/workflows/shorts-publish.yml`(`Shorts Publish`)이 돌아,
당일 발행 글 중 최대 3편으로 1080×1920 세로 쇼츠를 만들어 유튜브 **생콕(@saengkok)** 채널에 업로드한다(피클 크레딧 0원).
아침 실행이 무료 한도(`quota`)로 멈췄거나 아예 시도되지 않은 미처리로 남은 날은 **매일 17:30 KST 오라클 2호기 정각 트리거**(`/opt/koktip-trigger/shorts-retry.sh` → `workflow_dispatch`, GitHub cron 없음)가
`--count 3 --pending-days 2 --retry 없음` 딱 1회로 이어서 처리하고, 이미 다 올라갔거나 품질·검수 실패(`failed`)로 멈춘 날은 돌리지 않는다.
**대본 재시도(2026-12-29 지시)**: 대본 검사는 게이트를 통과할 때까지 이전 오류를 피드백해 최대 5회(`LLM_ATTEMPTS=5`)까지 다시 씁니다. 단, LLM 응답이 429 등 무료 한도 소진이면 같은 한도 창에서는 회복되지 않으므로 즉시 중단합니다. TTS·영상·업로드 단계의 무료 한도 보호(일일 소프트 상한·당일 연속 재작업 금지, 17:30 오라클 트리거는 `quota`만 자동 재시도)는 그대로 유지합니다. 최종 실패 사유는 `summary.json`에 남고, 자동 트리거는 `--retry`를 쓰지 않습니다. 미처리 글이 0편이면 API 호출 없이 0건 처리로 정상 종료한다.

- 오케스트레이터: `python3 scripts/shorts/pipeline.py --count 3` (상세: [`docs/SHORTS_PIPELINE.md`](docs/SHORTS_PIPELINE.md))
- 흐름(2026-12-29 TTS·검수 95%+ 최종 합의 반영): 당일 글 선택 → 무료 LLM 대본(본문 5~6컷·1컷 1문장·컷당 25~45자 하드 50자·아웃트로 포함 총 300자 이내, 아라비아 숫자+%·℃만, 금지문자 0 — 아웃트로 `구독과 좋아요` 문구는 코드가 고정으로 덧붙임 · 긴 자막 줄은 `kiwipiepy` 품사 기반 줄바꿈 보정) → speech_text 결정적 발화형 변환(유월/시월·날짜·범위·방어 정규화) + TTS 직전 하드 린트(0원, `<long pause>` 결합 전) → 무료 Gemini TTS(Zephyr, 1.0배속, 단일 part 1회 호출 ` <long pause> `, style 없음, 429면 flash-lite 폴백 · 편 내 모델 혼용 금지) → auto-editor 선행 무음컷은 기본 꺼짐(`SILENCE_TRIM=False`) → Groq Whisper **prompt 없이**(turbo→게이트 탈락 시에만 v3 1회) → 새 정렬 게이트(coverage≥0.97·precision≥0.85·컷별 best-window≥0.90·숫자/극성어/고유명사 exact·omitted≤1%·말속도 0.13~0.30초/글자·태그 낭독 0) → 컷 분할(경계 ±0.6초·끝 30ms decay 이중판정·tail_clip 뒤쪽 0~+0.18초 연장) → 결함 컷 1개만 같은 모델로 단독 재합성·스플라이스(15~30ms 코사인 크로스페이드·RMS ±1.5dB), 2컷 이상이면 편 전체 1회 재생성 → 1.2배속·-14 LUFS 조립 → 검은 배경 템플릿 렌더(끝 0.2초 무음 패딩은 영상·오디오 동시, A/V≤0.05초) → YouTube 업로드 → 첫 고정 댓글 문구(5가지 스타일 순환, 설명란에도 반영; 댓글 게시는 `youtube.force-ssl` 스코프 추가 시 자동).
- 업로드 이력·TTS 호출 수·실패 기록은 `data/shorts/state.json`, 실행 리포트는 `data/shorts/runs/YYYY-MM-DD/`. 같은 글은 두 번 올리지 않는다.
- 필요한 Actions 시크릿: `GROQ_API_KEY`, `YT_SAENGBAEK_CLIENT_ID`, `YT_SAENGBAEK_CLIENT_SECRET`, `YT_SAENGBAEK_REFRESH_TOKEN`(+ 기존 `GEMINI_API_KEY`, `LG_EXAONE_API_KEY`).

## 글 쓰기 규칙

- 파일: `content/<섹션>/<slug>.md`, 주소: `/<섹션>/<slug>/`
- front matter(필수): `title`, `description`, `date`, `updated`, `year`,
  YMYL 섹션(calendar·subsidy·trend·schedule·tools)은 `source_org`, `source_url`(https), `retrieved_at`, `review_date` 추가.
- 본문: `##` 소제목 + 표(`|`) 또는 목록 중 하나 이상 필수.
- `draft: true` 글은 빌드에서 제외되며, 검증에서 걸립니다(발행 전에 지우세요).
- 금지: AI 상투 문구 20개, 이전 연도 값(예: 2027년 글에 2026년 최저임금 10,320원),
  `unconfirmed` 상수 주변의 임의 숫자, 확정 상수와 다른 숫자.

## 팩트체크 (yearly_constants.json)

항목 형식: `key, year, value, unit, effective_from, source_url, source_org, confirmed(confirmed|scheduled|unconfirmed), retrieved_at, supersedes, notes, keywords[], related_values[], previous{}`

- `confirmed: "confirmed"` 값은 숫자, `unconfirmed` 값은 문자열 `"확인 필요"`만 허용.
- `previous`에 전년도 값을 적어 두면 해당 연도 글에서 그 값이 발견될 때 `validate_post.py`가 차단합니다.
- **연간 롤오버**: 매년 11월경 `confirmed == "unconfirmed"` 항목을 모아 GitHub Issue 체크리스트로 만들고,
  공식 고시를 확인한 뒤 값·`retrieved_at`을 갱신합니다. (M2에서 Actions로 자동화 예정)

### 2027년 현재 상태

| 구분 | 항목 |
|---|---|
| 확정 | 최저임금 시간급 10,700원 · 월 환산액 2,236,300원 (고용노동부 고시 제2026-60호, 2026-08-05) |
| 확인 필요 | 기준중위소득, 건강보험료율, 장기요양보험료율, 국민연금 보험료율, 근로장려금, 자녀장려금, 소득세 6% 구간, 자동차세 연납 할인율, 주택청약 제도, 정책대출 |

## 애드센스

- 필수 페이지 `/about/ /privacy/ /terms/ /disclaimer/ /contact/` 생성됨.
- **승인 전 광고 비활성**: `data/site.json`의 `ads_enabled: false` → 광고 스크립트·슬롯이 HTML에 렌더링되지 않음.
  승인 후 `ads_enabled: true`, `adsense_client: "ca-pub-..."`로 바꾸면 전 페이지에 자동 적용.
- 광고 슬롯은 CSS로 `min-height: 250px` 고정(CLS 방지).
- 개인정보처리방침에 사주 등 계산 도구 입력값 **서버 미전송·미저장** 명시.

## M1 범위와 게이트 (협업실 seq 487 / 489)

- [x] 순수 Python 정적 생성 + `data/db.json` 증분 빌드 (변경분만 재생성)
- [x] 모바일 375px CSS: `word-break: keep-all`, `overflow-wrap: anywhere`, 광고 슬롯 고정 높이
- [x] `robots.txt`, `sitemap.xml`, `llms.txt`, JSON-LD(WebSite·Article·BreadcrumbList·CollectionPage)
- [x] 애드센스 필수 5페이지 + 승인 전 광고 비활성
- [x] `yearly_constants.json` + `validate_post.py` (우회 플래그 없음)
- [x] 사주 정확성 게이트: `lunar-python==1.5.0` 고정, 연도 가드(1900~2050 거부), 고정 테스트 벡터
- [x] Cloudflare Pages `saenghwalkok` 배포
- [ ] GitHub 공개 저장소 `know-009/saenghwalkok` 생성·푸시 — GitHub App 토큰 권한(`createRepository`) 부족으로 보류
- [x] 문의 이메일 주소 — `data/site.json`의 `contact.email`(rhrms789@gmail.com)이 /contact/에 표시됨

## M2 이후 참고

- 수집 소스(2026-12-25 확장, 모두 무료·무키 또는 기존 무료키):
  - 기존: korea.kr 목록 HTML·보건복지부 RSS·Daum 실시간 트렌드·Google Trends RSS·38커뮤니케이션 HTML·보조금24·DART·금융상품한눈에
  - 확장 RSS(16): 한국은행 보도자료(전체·통화정책·경제통계·금통위 의결), 고용노동부(알려드립니다·정책자료·입법·행정예고), 중소벤처기업부(보도자료·사업공고), 행정안전부, 재정경제부, 식품의약품안전처, 소비자24(비교공감·일반비교정보·식품 리콜), 국토교통부(쿠키 유지 요청)
  - 확장 HTML 목록(13): 금융위원회·금융감독원(보도자료·소비자경보)·국세청·공정거래위원회·산업통상부·한국소비자원·국민건강보험공단·국민연금공단·국가데이터처(통계청)·울산광역시·기업마당·K-Startup
  - 검색 유입: Google News KR 토픽 RSS(BUSINESS·TECHNOLOGY·HEALTH·SCIENCE) + Google News KR 검색 RSS(키워드별 최근 7일 교차 검색). 연예·가십·정치·사건사고·스포츠·루머는 제외하고 생활·알뜰·세금·경제·소비자·금융·IT 해결법 키워드만 채택.
  - 원문 본문 복사 금지, 제목·날짜·매체·링크(내부 신호)만 기록. 파서 스키마 스냅샷 테스트로 0건/필드 누락 시 해당 카테고리 중단.
- 지원금 마감일은 명시적 `YYYY.MM.DD`만 파싱, 없으면 '마감일 확인 필요' + 검토일 경과 시 배너·noindex.
- data.go.kr / DART / FSS 키 발급은 사장님 계정 작업(임의 가입 금지).

## IndexNow 자동 색인 핑

- 키: `data/indexnow.json` (공개 소유권 확인 키, 32자 hex — 비밀값 아님). 빌드가 `/{key}.txt`를 사이트 루트에 자동 생성한다(`build.py: indexnow_key_text`).
- 발행 즉시 핑: `scripts/daily_pipeline.py`가 발행 성공 글 URL + 갱신된 섹션 허브 + 홈을 `https://api.indexnow.org/indexnow`로 전송하고 결과를 리포트 `indexnow` 항목에 남긴다(실패·타임아웃은 삼키고 파이프라인은 계속).
- Actions에서는 `INDEXNOW_DEFER=1`로 파이프라인 단계에서 URL만 기록하고, Cloudflare Pages 배포 직후 `Ping IndexNow for new and updated URLs` 스텝(`python scripts/indexnow.py --report data/daily_reports/YYYY-MM-DD.json`, `continue-on-error: true`)이 실제 전송을 맡는다.
- 수동 실행: `python scripts/indexnow.py --urls https://koktip.com/...` / `--report <리포트>` / `--dry-run`.

## 방문자 트래커 (koktip-tracker Worker + KV)

- 페이지: 모든 페이지 head의 `{{analytics}}`에 1KB 미만 비동기 스크립트(`tracker_fragment`)가 들어가고, **koktip.com(www 포함)에서만** `sendBeacon`(없으면 `fetch keepalive`)으로 경로·유입 referrer만 보낸다. 쿠키·IP·지문 저장 없음.
- 설정: `data/site.json`의 `analytics.tracker_url`, `analytics.tracker_hosts`.
- Worker: Cloudflare Worker `koktip-tracker` (`https://koktip-tracker.rhrms789.workers.dev`), 소스 `scripts/tracker/koktip-tracker.worker.js`, 저장소는 Workers KV 네임스페이스 `koktip-tracker`(D1 권한이 없어 KV로 폴백).
  - `POST /hit` — 방문 1건 집계(일별·글별 조회수, 유입 호스트, 180초 TTL 실시간 접속자 해시)
  - `GET /stats?days=7` — 오늘/기간/전체 조회수, 실시간 접속자, 일별 추이, 인기 글, 유입 경로
- 관리 화면: 미니앱 `mini-apps/koktip-admin/`(생활콕 관리) — 라이브 상태·최근 발행 글·방문자·검색/수익화 체크리스트.
