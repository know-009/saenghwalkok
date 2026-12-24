# 생활콕 (saenghwalkok)

생활·알뜰·세금·경제 정보를 "콕" 집어 주는 대한민국 생활정보 블로그의 정적 사이트입니다.
빌드 도구 없이 **순수 Python**으로 정적 HTML을 만들고, **Cloudflare Pages**(무료)에 배포합니다. 유지비 0원.

- 운영 주소: https://saenghwalkok.pages.dev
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
  validate_post.py      # 발행 전 팩트체크·품질 검증 (우회 플래그 없음)
  saju.py               # 사주·만세력·삼재 계산 코어 (lunar-python 고정)
  gen_fortune_data.py   # 사주·일진 클라이언트 기준표 생성기
  tool_pages.py         # 오늘의 운세·사주·꿈해몽·예적금 계산기 페이지 정의
  collectors/           # 무료 API 3종(finlife·gov24·opendart) + 무키 소스 수집기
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

python scripts/validate_post.py   # 모든 글 팩트체크 + 이미지(대표 1 + 본문 1, alt, 파일 존재)
python scripts/build.py           # 증분 빌드 → public/
python scripts/build.py --full    # 전체 재생성
python scripts/build.py --clean   # public/ 비우고 전체 빌드
python -m pytest -q               # 테스트 136개(이미지 파이프라인·디자인 시스템 회귀 포함)
python scripts/check_layout.py --zoom   # 320/375/1280 레이아웃·키보드·200%·도구 동작 검증(Playwright)
python scripts/check_media.py     # 375×812에서 모든 글 이미지 로드(naturalWidth>0)·alt 검증 + 스크린샷

# 이미지 파이프라인: 글별 대표 이미지(CC0/PD 사진 또는 자체 카드 1200×630) + 본문 SVG 도표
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

모든 글은 **대표 이미지 1장 + 본문 인포그래픽 1장(최소 2장)**을 가진다. 무료·저작권 안전(CC0/Public Domain/직접 생성)만 사용하며 API 키·유료 API를 쓰지 않는다.

- **대표 이미지**: `assets/images/posts/{slug}/cover.jpg`(실사 사진) 또는 `cover.png`(자체 생성 카드 1200×630). 사진은 Wikimedia Commons에서 `insource:"Cc-zero"`·`"PD-USGov"` 등으로 검색 후 `LicenseShortName`이 CC0/Public Domain인 파일만 골라 내려받아 1200×630으로 크롭한다(출처·라이선스는 이미지 캡션과 매니페스트에 기록). 사진이 어울리지 않거나 검색이 실패하면 Pillow 카드로 폴백한다.
- **본문 인포그래픽**: `assets/images/posts/{slug}/diagram-1.svg` — viewBox 폭 400의 반응형 SVG(통계·절차·일정·금리 순위 막대·비교 카드·목록·분류 칩). 스펙은 `data/media_specs.json`, 자동 생성 글은 제목·3줄 요약으로 자동 스펙을 만든다.
- **반영**: front matter `cover_image:` + 본문 `![alt](경로 "캡션.")` 한 줄을 멱등하게 삽입한다. 빌더가 `figure.post-cover`/`figure.post-figure`로 렌더하고 `og:image`·`twitter:card`·Article JSON-LD `image`를 대표 이미지로 연결한다. 크기·alt·출처는 `assets/images/posts/manifest.json`을 단일 기준으로 쓴다.
- **검증**: `validate_post.py`가 최소 2장·`alt` 5자 이상·로컬 경로·파일 존재·매니페스트를 검사하고, `check_layout.py`·`check_media.py`가 375px에서 넘침 0·이미지 로드(`naturalWidth>0`)를 확인한다.
- **글 생성기 연동**: `scripts/writers/generate.py`가 저장 전에 같은 파이프라인(`attach_media`)을 실행한다.

## 3단계 — GitHub Actions 무인 일일 자동 발행

매일 **06:30 KST(21:30 UTC)** GitHub Actions(`.github/workflows/daily-publish.yml`)가 피클 없이
수집 → 후보 생성 → 글 생성 → 검증 → 빌드 → 테스트 → 레이아웃 검사 → 커밋·푸시 → Cloudflare Pages 배포를 수행한다.

- 오케스트레이터: `python3 scripts/daily_pipeline.py --count 3` (수동 실행은 `gh workflow run daily-publish.yml`)
- 섹터 모듈 `scripts/sectors/`: `subsidy`(보조금24) · `schedule`(예·적금 금리, 공모주 일정) · `trend`(정책브리핑·보건복지부·DART) · `fortune`(일진·띠별 운세)
- 하루 2~3편을 섹터 버킷별로 돌려 가며 고르고, `data/daily_state.json`의 슬러그·주제 지문으로 중복 발행을 막는다(같은 날 재실행해도 멱등).
- `validate_post.py`를 통과한 글만 반영한다. 실패한 초안은 글·이미지·매니페스트를 되돌리고 상태에 기록해 다음 실행에서 제외한다.
- 통과 글이 0편이면 사이트를 다시 빌드·배포하지 않고 안전 종료한다(exit 0).
- 필요한 GitHub Actions 시크릿: `DATA_GO_KR_API_KEY`, `DART_API_KEY`, `FINLIFE_API_KEY`, `LG_EXAONE_API_KEY`, `GEMINI_API_KEY`, `CLOUDFLARE_API_TOKEN`(또는 `CLOUDFLARE_WORKERS_TOKEN`), `CLOUDFLARE_ACCOUNT_ID`(선택, 미지정 시 기본 계정).
- 실행 리포트: `data/daily_reports/YYYY-MM-DD.json`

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

- 수집 소스는 korea.kr 목록 HTML·보건복지부 RSS·Daum 실시간 트렌드·Google Trends RSS·38커뮤니케이션 HTML(내부 신호+링크만).
  원문 본문 복사 금지, 파서 스키마 스냅샷 테스트로 0건/필드 누락 시 해당 카테고리 중단.
- 지원금 마감일은 명시적 `YYYY.MM.DD`만 파싱, 없으면 '마감일 확인 필요' + 검토일 경과 시 배너·noindex.
- data.go.kr / DART / FSS 키 발급은 사장님 계정 작업(임의 가입 금지).
