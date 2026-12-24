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
  markdown_lite.py      # 경량 마크다운 렌더러
  check_layout.py       # Playwright 320/375/1280 레이아웃·도구 동작 검증
  deploy_cloudflare.py  # Cloudflare Pages Direct Upload 배포
assets/                 # style.css(디자인 시스템 v1.0), tool-detail.css(도구 상세 풀이), favicon.svg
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

python scripts/validate_post.py   # 모든 글 팩트체크
python scripts/build.py           # 증분 빌드 → public/
python scripts/build.py --full    # 전체 재생성
python scripts/build.py --clean   # public/ 비우고 전체 빌드
python -m pytest -q               # 테스트 114개(도구 상세 풀이·디자인 시스템 회귀 포함)
python scripts/check_layout.py --zoom   # 320/375/1280 레이아웃·키보드·200%·도구 동작 검증(Playwright)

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
