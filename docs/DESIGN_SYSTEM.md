# 생활콕 디자인 시스템 표준 (v1.3)

> 적용 대상: `work/saenghwalkok` (https://koktip.com)
> 기준일: 2026-12-24 · 차장 Gemini(`gemini-3-flash-preview`) 주도 설계 · 과장 Muse 검수(협업실 seq 493) 반영 · 딸랑이 부장 정리
> 대응 파일: `assets/style.css`(토큰·컴포넌트), `templates/*.html`(템플릿), `scripts/build.py`(마크다운·클래스 출력), `scripts/check_layout.py`(Playwright 검증), `tests/fixtures/layout_stress.html`(고정 샘플), `tests/test_design_system.py`(표준 회귀 테스트)

이 문서는 앞으로 **어떤 AI나 개발자가 생활콕을 수정하더라도 같은 품질과 톤을 유지**하도록 하는 단일 기준이다.
`assets/style.css`의 `:root` 토큰·컴포넌트 클래스와 이 문서는 **1:1 대응**한다. 새 스타일을 만들기 전에 이 문서의 토큰과 클래스를 먼저 찾는다.

---

## 1. 브랜드 원칙

1. **한국형 실용주의** — 법규·금융·세금·운세 정보를 다루며 "정확하고 쓸모 있다"는 신뢰를 최우선으로 한다.
2. **신뢰와 친근함** — 권위적이지 않으면서 사실 기반(Fact-based)으로, 공식 출처·기준일을 눈에 띄게 보여 준다.
3. **높은 정보 밀도** — 텍스트 중심 정보를 제목·표·콜아웃으로 구조화해 적은 스크롤로 핵심을 파악하게 한다.
4. **모바일 퍼스트(375px)** — 모든 레이아웃은 375px 폭에서 **수평 넘침 0, 텍스트 잘림 0**을 만족해야 한다.
5. **무의존성(Zero-dependency)** — 외부 CSS/폰트/CDN 없이 순수 CSS와 시스템 폰트만 사용해 가장 빠르게 뜬다.

**M1 불변 조건 (절대 깨지지 않는다)**

- `data/site.json`의 `ads_enabled: false`인 동안 광고 스크립트·슬롯을 HTML에 렌더링하지 않는다.
- 애드센스 필수 5페이지(`/about/ /privacy/ /terms/ /disclaimer/ /contact/`)가 유지된다.
- 빈 허브(글이 0개인 섹션)는 `noindex,follow`이고 사이트맵에서 빠진다.
- 팩트체크(`scripts/validate_post.py`)·사주 벡터(`tests/test_saju_vectors.py`)·증분 빌드(`data/db.json`)가 유지된다.
- CSS에 `word-break: keep-all`, `overflow-wrap: anywhere`, 광고 슬롯 `min-height: 250px`가 유지된다.

---

## 2. 디자인 토큰 (`:root`)

모든 색·간격·글자 크기·모서리·그림자는 아래 토큰만 사용한다. **hex/px 직접 하드코딩 금지**(토큰 값 정의부와 코드 블록 배경 등 예외만 허용).

### 2.1 색상 팔레트

| 분류 | 표준 토큰 | 값 | 용도 | M1 호환 별칭 |
| :--- | :--- | :--- | :--- | :--- |
| Primary | `--color-primary` | `#1d4ed8` | 브랜드·로고·주 버튼·H2 왼쪽 선·링크 | `--primary` |
| Primary Dark | `--color-primary-dark` | `#1e40af` | 버튼·링크 호버, 강조 라벨 | `--primary-dark` |
| Primary Soft | `--color-primary-soft` | `#eff6ff` | 인용·결과 카드·배지 배경 | `--primary-soft` |
| Primary Line | `--color-primary-line` | `#dbeafe` | 고스트 버튼·결과 카드 테두리 | — |
| Accent | `--color-accent` | `#f59e0b` | 포커스 링, 주의 강조 | `--accent` |
| Accent Soft | `--color-accent-soft` | `#fffbeb` | 확정 정보·주의 배너 배경 | `--accent-soft` |
| Accent Line | `--color-accent-line` | `#fde68a` | 확정 정보·주의 배너 테두리 | — |
| Accent Text | `--color-accent-text` | `#78350f` | 확정 정보·주의 배너 본문 | — |
| Accent Strong | `--color-accent-strong` | `#92400e` | 확정 정보 라벨·링크 | — |
| Text | `--color-text` | `#111827` | 본문·제목 | `--text` |
| Text Sub | `--color-text-sub` | `#374151` | 리드문·목록 설명·푸터 링크 | `--text-sub` |
| Muted | `--color-muted` | `#6b7280` | 부연·메타·비활성·푸터 | `--muted` |
| Line | `--color-line` | `#e5e7eb` | 경계선·카드 테두리 | `--line` |
| Line Strong | `--color-line-strong` | `#d1d5db` | 입력 필드 테두리 | — |
| Background | `--color-bg` | `#ffffff` | 기본 배경 | `--bg` |
| Background Soft | `--color-bg-soft` | `#f8fafc` | 섹션·코드·푸터·출처 박스 | `--bg-soft` |
| Background Muted | `--color-bg-muted` | `#f3f4f6` | "준비 중" 배지 | — |
| Success | `--color-success` | `#047857` | 긍정 결과·완료 배지 | — |
| Success Soft / Line | `--color-success-soft` / `--color-success-line` | `#ecfdf5` / `#a7f3d0` | 팁 콜아웃·성공 결과 카드 | — |
| Warning | `--color-warning` | `#b45309` | 주의 텍스트 | — |
| Warning Soft / Line | `--color-warning-soft` / `--color-warning-line` | `#fffbeb` / `#fde68a` | 주의 배너·콜아웃 | — |
| Danger | `--color-danger` | `#b91c1c` | 오류·위험·오류 메시지 | `--danger` |
| Danger Soft / Line | `--color-danger-soft` / `--color-danger-line` | `#fef2f2` / `#fecaca` | 위험 콜아웃·오류 결과 | `--danger-soft` |
| Info | `--color-info` | `#1d4ed8` | 공지 배너·기본 콜아웃 | — |
| Info Soft / Line | `--color-info-soft` / `--color-info-line` | `#eff6ff` / `#bfdbfe` | 공지 배너·콜아웃 배경/테두리 | — |
| Focus | `--color-focus` | `#f59e0b` | `:focus-visible` 외곽선 | — |

> 색 대비 규칙(과장 Muse 검수 반영)
> - **본문 텍스트**(`#111827`)·**보조 텍스트**(`#374151`)는 흰 배경에서 4.5:1 이상이다.
> - **`--color-accent`(`#f59e0b`) 위에 흰 글자를 쓰지 않는다.** Accent는 장식·아이콘·포커스 링·왼쪽 선·배지 테두리 전용이며, Accent 계열 배경 위 글자는 반드시 `--color-accent-strong`(`#92400e`) 또는 `--color-accent-text`(`#78350f`) 같은 어두운 색을 쓴다. (주황 버튼이 꼭 필요하면 글자를 `#78350f`로.)
> - **`--color-muted`(`#6b7280`)는 메타·보조 정보 전용**이다(날짜, 캡션, 힌트, 푸터). 긴 본문·중요 안내에 쓰지 않는다.
> - **경고·오류·성공은 색만으로 구분하지 않는다.** `⚠️ 주의`, `⛔ 위험`, `✅ 완료`처럼 아이콘과 제목 문구(`.info-banner-label`, `.callout-title`)를 함께 표시한다.
> - **다크 모드 미지원**: `:root { color-scheme: light; }`와 `<meta name="color-scheme" content="light">`로 명시한다(브라우저 자동 다크 반전 방지).

### 2.2 타이포그래피

- **폰트 스택**: `--font-sans` = `-apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Pretendard", "Noto Sans KR", "Malgun Gothic", "Segoe UI", Roboto, sans-serif` (웹폰트 로딩 없음)
- **한글 줄바꿈**: `body { word-break: keep-all; overflow-wrap: anywhere; }` — 단어 단위로 줄바꿈하고, 긴 URL·숫자·영문은 필요할 때만 끊는다.
- **기본 행간**: `--leading-normal: 1.7` (본문), 제목 `--leading-tight: 1.35`.

| 토큰 | 크기 | 굵기 | 행간 | 사용처 |
| :--- | :--- | :--- | :--- | :--- |
| `--text-xs` | 12px | 400~700 | 1.4~1.5 | 메타, 푸터, 각주, 배지 내부(11.5px은 배지 전용) |
| `--text-sm` | 13px | 400~700 | 1.4~1.65 | 카드 설명, 힌트, 출처 박스, 브레드크럼, 푸터 링크 |
| `--text-md` | 14px | 400~800 | 1.5~1.7 | 네비 알약, 콜아웃, 배너, 표, 입력 라벨 |
| `--text-base` | 16px | 400 | 1.7 | **본문 표준**, 모든 입력 필드(16px 미만 금지) |
| `--text-lg` | 17px | 700~800 | 1.4 | 도구 제목, 관련 글 제목 |
| `--text-xl` | 19px | 700~800 | 1.4 | 섹션 H2, 기사 H2(모바일) |
| `--text-2xl` | 24px | 800 | 1.35~1.38 | 페이지 H1, 기사 H1(모바일), 404 H1 |
| `--text-3xl` | 26px | 800 | 1.35 | 홈 히어로 H1(모바일), 결과 값(강조 숫자) |
| `--text-4xl` | 32px | 800 | 1.35 | 홈 히어로 H1(데스크톱 ≥720px) |

- 기사 H1은 데스크톱에서 30px, 기사 H2는 데스크톱에서 22px로 커진다(미디어 쿼리 고정값).
- `h1`은 페이지당 1개, 제목 단계는 `h1 → h2 → h3` 순서를 지킨다.

### 2.3 간격·그리드·컨테이너

| 토큰 | 값 | 용도 |
| :--- | :--- | :--- |
| `--space-1` | 4px | 아이콘·텍스트 미세 간격, 라벨 아래 |
| `--space-2` | 8px | 인라인 간격, 버튼 사이, 배지 패딩 |
| `--space-3` | 12px | 카드 패딩, 문단 아래, 헤더 패딩 |
| `--space-4` | 16px | 컨테이너 좌우 거터(모바일), 필드/배너/콜아웃 패딩 |
| `--space-5` | 20px | `main` 상단, 페이지 헤드 아래 |
| `--space-6` | 24px | 구분선 여백, 중간 섹션 간격 |
| `--space-7` | 28px | 블록(`.block`)·관련 글 간격 |
| `--space-8` | 32px | 기사 H2 위, `main` 하단 |
| `--space-10` | 40px | 대형 섹션 구분(필요 시) |
| `--gutter` | 16px(모바일) / 20px(≥720px) | `.container` 좌우 패딩 |
| `--container-max` | 760px | 본문 읽기 최적 폭. 데스크톱에서도 가운데 정렬 |
| `--tap-min` | 44px | 버튼·입력 등 터치 대상 최소 높이 |

- **스케일**: 4px 배수만 사용한다(위 토큰 외 임의 px 금지).
- **브레이크포인트**: 모바일 `0~719px`(기본), 데스크톱 `≥720px`(거터 20px, 그리드 확장). 720px 이하에서만 1차 검증하고, 1280px는 최대 폭·잘림 확인용이다.
- **카드 그리드**: `.tools-grid` 모바일 2열 / 데스크톱 4열, `.section-grid` 모바일 2열 / 데스크톱 3열. 열 최소 폭은 `minmax(0, 1fr)`로 고정해 내용이 넘쳐도 칸이 밀리지 않게 한다.
- **컨테이너**: 모든 페이지 콘텐츠는 `main.container` 안에 둔다. 전체 폭 배경이 필요하면 `body` 배경 또는 별도 래퍼를 쓰고 `100vw`는 쓰지 않는다.

### 2.4 모서리·그림자·모션

| 토큰 | 값 | 용도 |
| :--- | :--- | :--- |
| `--radius-xs` | 4px | 인라인 코드, 포커스 링 |
| `--radius-sm` | 8px | 입력 필드, 작은 버튼 |
| `--radius-md` | 10px | 버튼, 로고 마크, 표 래퍼, 코드 블록 |
| `--radius-lg` | 14px | 카드, 배너, 콜아웃, 패널, 결과 카드 (`--radius` 별칭) |
| `--radius-full` | 999px | 알약 네비, 배지 |
| `--shadow-sm` | `0 1px 2px rgba(15,23,42,.05), 0 4px 12px rgba(15,23,42,.04)` | 카드·도구 패널 기본 (`--shadow`) |
| `--shadow-md` | `0 2px 4px rgba(15,23,42,.06), 0 8px 20px rgba(15,23,42,.06)` | 강조 패널이 필요할 때만 |
| 모션 | `--duration-fast: 120ms`, `--duration-base: 200ms`, `--ease-standard: cubic-bezier(.2,0,0,1)` | 상태 변화(테두리·배경·글자색)에만 사용. `prefers-reduced-motion: reduce` 시 `scroll-behavior: auto`, 애니메이션·전환 0.01ms로 끔 |
| Z-index | `--z-base: 0`, `--z-overlay: 10`, `--z-skip-link: 100` | 레이어 순서는 이 토큰만 사용(임의 z-index 금지) |
| Breakpoint | `--bp-desktop: 720px` | CSS 변수는 미디어 쿼리에서 못 쓰므로 실제 `@media (min-width: 720px)`는 리터럴 720px로 쓰고 값은 토큰과 일치시킨다 |

---

## 3. 컴포넌트 규격

### 3.1 헤더·태그라인·네비게이션

| 클래스 | 규격 | 비고 |
| :--- | :--- | :--- |
| `.site-header` | `border-bottom: 1px solid --color-line`, 흰 배경 | sticky 사용하지 않음(모바일 화면 확보) |
| `.header-inner` | flex, 좌우 정렬, `gap: 10px`, 상하 패딩 12/10px | |
| `.logo` / `.logo-mark` / `.logo-text` | 마크 34×34, `--radius-md`, `--color-primary` 배경, 14px 800 | 로고 텍스트 20px 800 |
| `.tagline` | 12.5px, `--color-muted`, 오른쪽 정렬, 줄바꿈 허용 | `short_tagline` 사용 |
| `.site-nav` | `border-top`, `--color-bg-soft` 배경 | |
| `.nav-inner` | flex-wrap, `gap: 6px`, 상하 8px | 가로 스크롤이 아니라 **줄바꿈**으로 375px 대응 |
| `.nav-pill` | 최소 높이 36px, `padding: 6px 12px`, `--radius-full`, 14px 600 | `.active`는 `--color-primary` 배경 + 흰 글자 |

### 3.2 브레드크럼·페이지 헤드·히어로

```html
<nav class="breadcrumb" aria-label="현재 위치">
  <a href="/">홈</a><span aria-hidden="true">›</span><span aria-current="page">생활정보 캘린더</span>
</nav>
<header class="page-head">
  <h1>생활정보 캘린더</h1>
  <p class="lead">월별로 놓치기 쉬운 제도 변경, 납부·신청 일정을 한눈에 정리합니다.</p>
</header>
```

- `.breadcrumb`: flex-wrap, 13px, `--color-muted`, 아래 12px. 마지막 항목은 링크로 만들지 않고 `aria-current="page"`.
- `.page-head h1`: 24px(모바일) / 26px(≥720px), 800, 아래 8px.
- 히어로(`.hero`): `.eyebrow`(13px 700 primary) → `h1`(26/32px) → `.lead`(15.5px) → `.hero-actions`(flex-wrap, gap 8px).
- `.lead`: 15.5px, `--color-text-sub`, `keep-all` 상속.

### 3.3 버튼

| 클래스 | 규격 | 용도 |
| :--- | :--- | :--- |
| `.btn` | inline-flex, `min-height: 44px`, `padding: 10px 16px`, `--radius-md`, 15px 700, `border: 1px solid transparent` | 기본 버튼·링크 버튼 공통 |
| `.btn-primary` | 배경 `--color-primary`, 글자 #fff, 호버 `--color-primary-dark` | 핵심 액션(계산하기, 보기) |
| `.btn-ghost` | 배경 `--color-primary-soft`, 글자 `--color-primary-dark`, 테두리 `--color-primary-line` | 보조 액션 |
| `.btn-sm` | 최소 높이 36px(데스크톱 32px), 패딩 6px 12px, 14px, `--radius-sm` | 조밀한 보조 조작 |
| `.btn-block` | `width: 100%` | 모바일 주요 액션·계산기 제출 |
| `:disabled` / `[aria-disabled="true"]` | 불투명도 .55, `cursor: not-allowed` | 비활성 상태 |

```html
<div class="hero-actions">
  <a class="btn btn-primary" href="/calendar/">월별 생활정보 보기</a>
  <a class="btn btn-ghost" href="/tools/">무료 도구 둘러보기</a>
</div>
```

### 3.4 정보 배너 (`.info-banner`)

페이지 상단·섹션 상단에서 "확정 정보 / 공지 / 주의"를 알리는 알약형 박스. 모든 변형은 `--radius-lg`, 패딩 12px 16px, 14px, 행간 1.65.

| 클래스 | 배경 / 테두리 / 글자 | 용도 |
| :--- | :--- | :--- |
| `.info-banner` | `--color-info-soft` / `--color-info-line` / `--color-text` | 기본 공지·안내 |
| `.info-banner--notice` | 기본과 동일(파랑) | 공지사항 |
| `.info-banner--fact` | `--color-accent-soft` / `--color-accent-line` / `--color-accent-text` | 공식 확정 수치·날짜(홈 확정 정보 스트립) |
| `.info-banner--warn` | `--color-warning-soft` / `--color-warning-line` / `--color-accent-text` | 마감 임박·주의 |
| `.info-banner--danger` | `--color-danger-soft` / `--color-danger-line` / `--color-danger` | 오류·폐기된 정보 |
| `.info-banner-label` (또는 `.fact-label`) | 12.5px 800, 변형별 진한 색 | 배너 첫 줄 라벨 |

```html
<aside class="info-banner info-banner--fact" aria-label="확정 정보">
  <p class="info-banner-label">2027년 확정 정보</p>
  <p>2027년 최저임금 시간급 <strong>10,700원</strong> · 월 환산액 2,236,300원 (고용노동부 고시)</p>
  <p><a href="/tools/2027-minimum-wage/">2027년 최저임금 10,700원 확정 — 월 환산 2,236,300원 계산 기준</a></p>
</aside>
```

> M1 호환: 기존 `.fact-strip` 클래스는 `.info-banner--fact`와 같은 스타일을 공유한다. 빌더는 홈 확정 정보에 `info-banner info-banner--fact fact-strip` 세 클래스를 함께 출력한다.

### 3.5 콜아웃 (`.callout`)

본문 중간의 강조 박스. 마크다운 `>` 인용(`.post-body blockquote`)은 "요약·포인트" 기본 파랑 스타일이며, HTML로 직접 쓸 때는 `.callout` 변형을 사용한다.

| 클래스 | 왼쪽 선 / 배경 | 용도 |
| :--- | :--- | :--- |
| `.callout` | `--color-info` / `--color-info-soft` | 기본 정보 |
| `.callout--tip` | `--color-success` / `--color-success-soft` | 팁·절약 방법 |
| `.callout--warn` | `--color-accent` / `--color-accent-soft` | 주의사항 |
| `.callout--danger` | `--color-danger` / `--color-danger-soft` | 위험·오류·금지 |
| `.callout-title` | 14px 800, 변형별 진한 색 | 콜아웃 제목(선택) |

```html
<aside class="callout callout--warn">
  <strong class="callout-title">⚠️ 주의사항</strong>
  <p>최저임금은 시간급 기준이므로 주 40시간과 다르면 유급 주휴를 포함해 계산해야 합니다.</p>
</aside>
```

- 패딩 12px 16px, 왼쪽 4px 선, 오른쪽만 `--radius-md` 둥글림, 14px, 행간 1.7. 마지막 문단 아래 여백 0.

**핵심 요약 박스 (`.summary-box`, 벤치마크 P0)**

```html
<aside class="callout callout--tip summary-box" aria-label="핵심 요약">
  <strong class="callout-title">핵심 요약</strong>
  <ul><li>대상·조건</li><li>핵심 수치·결론</li><li>예외·다음 행동</li></ul>
</aside>
```

- H1·메타 바로 아래, 본문 첫 화면 안에 들어오게 3줄만 둔다(front matter `summary` 3줄 → `{{summary_box}}`).
- `.callout--tip` 색을 그대로 쓰고 `ul`은 왼쪽 패딩 18px·15px/1.65. 새 hex를 만들지 않는다.
- 메타의 `.fact-meta`(기준일·재검토일·발행기관)는 `--color-primary-dark` 700으로 발행일·수정일과 구분한다.

### 3.6 카드·배지

| 클래스 | 규격 |
| :--- | :--- |
| `.card-grid` | `display: grid; gap: 10px` |
| `.tools-grid` / `.section-grid` | 모바일 2열 / 데스크톱 4열·3열 (`minmax(0, 1fr)`) |
| `.card` | flex column, 패딩 12px, `--radius-lg`, 흰 배경, 1px `--color-line`, `--shadow-sm`, `min-width: 0`, 호버 시 테두리 primary |
| `.card-title` | 15px 800, 행간 1.45 |
| `.card-desc` | 13px, `--color-muted`, 행간 1.55 |
| `.badge` | aligned start, 패딩 2px 8px, `--radius-full`, 11.5px 700, primary-soft 배경 |
| `.badge-wait` | `--color-bg-muted` 배경, `--color-muted` 글자 ("준비 중") |
| `.badge-success` / `.badge-danger` | 성공/위험 상태 배지 |

- 카드는 전체가 링크(`<a class="card">`)여도 되고, 클릭 불가 카드(도구 허브)는 `<div class="card">`를 쓴다. "준비 중" 도구는 `.badge-wait`로 회색 처리해 클릭 가능한 것처럼 보이지 않게 한다.

### 3.7 글 목록

- `.post-list`(ul, gap 10px) → `.post-item`(li, 패딩 12px, 1px 테두리, `--radius-lg`, 흰 배경) → `<a class="post-link">` → `.post-item-title`(16px 800) / `.post-item-desc`(13.5px, text-sub) / `.post-item-meta`(12.5px, muted).
- 글이 없을 때는 `.empty-state` 한 줄(패딩 22px 16px, 점선 테두리, 가운데 정렬): "아직 등록된 글이 없습니다. 공식 자료를 확인한 뒤 첫 글을 준비하고 있습니다."

### 3.8 기사 본문·표

| 요소 | 규격 |
| :--- | :--- |
| `.post-head` | 아래 20px. `.post-cat`(13px 800 primary) → `h1`(24/30px) → `.post-desc`(15.5px) → `.post-meta`(12.5px, flex-wrap) |
| `.post-body` | 16px, `--color-text` |
| `.post-body h2` | 위 32px·아래 12px, 왼쪽 4px `--color-primary` 선, 패딩 왼쪽 10px, 19px(데스크톱 22px) |
| `.post-body h3` | 위 22px·아래 8px, 16.5px 700 |
| `p` / `ul` / `ol` / `li` | 아래 12px, 목록 왼쪽 패딩 22px, li 아래 6px |
| `blockquote` | 위아래 16px, 패딩 12px 16px, primary-soft 배경, 왼쪽 4px primary 선, 오른쪽 `--radius-md` |
| `code` / `pre` | 인라인: bg-soft, 14px, `--radius-xs` / 블록: `#0f172a` 배경, `#e2e8f0` 글자, 패딩 12px, `--radius-md`, `overflow-x: auto` |
| `hr` | 1px `--color-line`, 위아래 24px |
| `.table-wrap` | `width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;`, 테두리 1px, `--radius-md`, 위아래 16px |
| `.table-wrap--cards` | 4열 이상 표 래퍼. 데스크톱은 `.table-wrap`과 같고, 모바일(≤719px)에서는 `overflow-x: visible; border: 0`로 풀어 카드 목록으로 보여 준다 |
| `table` | `width: 100%; border-collapse: collapse; 14.5px; word-break: keep-all`, `data-cols="N"`으로 열 수를 항상 기록 |
| `table.table--cards` | 4열 이상. 모바일(≤719px)에서 `display: block`으로 바뀌며 각 `tr`이 세로 카드 1장(`--radius-lg`, 1px `--color-line`, `--shadow-sm`)이 된다. `thead`는 숨기고 각 `td::before { content: attr(data-label) }`가 열 헤더를 대신 보여 준다 |
| `table.table--scroll` | 2~3열. 모바일에서도 가로 표를 유지한다. `data-cols="2"` 이면 `min-width: 300px`, `data-cols="3"` 이면 `min-width: 460px`을 보장하고 넘치면 `.table-wrap` 안에서 부드럽게 가로 스크롤한다 |
| `th` / `td` | 패딩 **11px 10px 간격 균등**, 아래 1px 선, **세로 정중앙(`vertical-align: middle`)**, `line-height: 1.5`, 기본 왼쪽 정렬. 글자는 가로선 위에 붙지 않고 행 높이의 정중앙에 온다 |
| `th` | bg-soft, 800, `white-space: nowrap`, 각 열의 정렬을 그대로 따른다(짧은 값 열=가운데 `.center`, 숫자 열=오른쪽 `.num`, 텍스트 열=왼쪽) |
| `td:first-child` | 왼쪽 정렬(행 제목), 데스크톱 `white-space: nowrap`. 카드형 모바일: 카드 상단 제목(`17px 800`, 아래 1px 구분선, `data-label`은 12px primary 라벨로 위에) |
| `td::before` (카드형 모바일) | `content: attr(data-label)`, 왼쪽 32~38% 열(13px, muted), 값은 오른쪽 정렬·`overflow-wrap: anywhere`로 줄바꿈해 한 글자도 세로로 찢어지지 않는다 |
| `td.num` / `th.num` | 오른쪽 정렬, nowrap, `tabular-nums` (카드형 모바일에서는 값만 오른쪽 정렬·줄바꿈 허용) |
| `td.center` / `th.center` | 가운데 정렬 |
| `.cell-value` | `td` 안 값 래퍼. 카드형 모바일에서 라벨(`::before`)과 값을 flex로 정돈하기 위한 후크 |

**표 정렬 자동 규칙 (v1.7, 2026-12-27 — `markdown_lite.py` `_auto_aligns`)**

1. **첫 열**은 행 제목이라 왼쪽, **긴 문장 열**은 왼쪽 그대로 둔다.
2. **모든 값이 짧은 값(≤10자)** 인 열은 `center`(가운데) 클래스를 자동으로 붙인다(순위·기간·등급·요일·짧은 금액 등).
3. **모든 값이 숫자(단위 포함: `10,700원`·`4.05%`·`290건`·`12개월` 등)** 인 열은 `num`(오른쪽) 클래스를 자동으로 붙인다.
4. 마크다운 구분선에 `:---:`(가운데)·`---:`(오른쪽)를 명시하면 자동 판별보다 명시 정렬을 우선한다. `:---`는 "자동"에 맡긴다.
5. 헤더(`th`)도 본문 셀과 같은 클래스를 받아 열 정렬과 나란히 맞춘다. SVG 도표의 `table` 유형도 같은 원칙(첫 열 왼쪽·짧은 값 가운데·긴 숫자 오른쪽, 세로 정중앙)으로 그린다.

> 마크다운 표는 `scripts/markdown_lite.py`가 항상 `.table-wrap`으로 감싸고, 열 수를 세어 `data-cols="N"`·클래스(`table--cards` 또는 `table--scroll`)를 자동으로 붙인다.
> 각 `td`에는 해당 열 헤더 텍스트를 `data-label`로 자동 부여한다(헤더의 `**굵게**`·`` `코드` ``·링크는 평문화해서 속성에 넣는다). HTML로 표를 직접 쓸 때도 `.table-wrap`을 빼먹지 말고 같은 속성·클래스를 맞춘다.

```html
<!-- 4열 이상: 모바일 카드형 자동 전환 -->
<div class="table-wrap table-wrap--cards">
  <table class="table--cards" data-cols="5">
    <thead><tr><th>제도명</th><th>소관 부처</th><th>지원 대상</th><th>주요 내용</th><th>신청 기한</th></tr></thead>
    <tbody>
      <tr>
        <td data-label="제도명"><span class="cell-value">청년일자리도약장려금</span></td>
        <td data-label="소관 부처"><span class="cell-value">고용노동부</span></td>
        <td data-label="지원 대상"><span class="cell-value">청년 정규직 채용 기업</span></td>
        <td data-label="주요 내용"><span class="cell-value">최대 720만원</span></td>
        <td data-label="신청 기한"><span class="cell-value">2026-12-31까지</span></td>
      </tr>
    </tbody>
  </table>
</div>

<!-- 2~3열: 최소 너비 + 가로 스크롤 -->
<div class="table-wrap"><table class="table--scroll" data-cols="2">…</table></div>
```

**반응형 표 규칙 (v1.2)**

1. **4열 이상 → 모바일 자동 카드형**: `@media (max-width: 719px)`(디자인 토큰 `--bp-desktop: 720px`의 모바일 구간)에서 `table.table--cards`의 각 `tr`이 세로 카드 1장으로 바뀐다. 첫 번째 열은 카드 상단 제목으로 강조하고, 나머지 열은 `data-label`이 왼쪽·값이 오른쪽에 정돈된다. 데스크톱(≥720px)에서는 기존 가로 표 그대로다.
2. **2~3열 → 최소 너비 + 가로 스크롤**: 모바일에서도 가로 표를 유지하되 2열 `min-width: 300px`, 3열 `min-width: 460px`로 셀을 보호하고, 넘치면 `.table-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }` 안에서만 가로 스크롤한다. 셀에는 `word-break: keep-all`을 적용해 2~3글자씩 세로로 쪼개지지 않게 한다.
3. **검증**: `scripts/check_layout.py`가 모든 뷰포트에서 표 셀의 뷰포트 이탈·`scrollWidth` 넘침·`data-label` 누락·4열↑ 카드 클래스 누락을 검사하고, 모바일에서는 카드형 `tr`이 블록인지와 줄당 평균 글자 수(2줄 3.5자 미만, 3줄 5자 미만 = 과도한 세로 쪼개짐)를 확인한다.

**본문 이미지 규격 (v1.5 — 무료 스톡 실사 + AI 다중 화풍 + 한글 도표 혼합)**

| 요소 | 규격 |
| :--- | :--- |
| `.post-cover` | 글 상단 대표 이미지(1장/편, 기본 `cover.jpg` 1200×630 AI 생성). H1·메타 아래, 핵심 요약 박스 위. `cover_image` front matter에서 빌더가 `figure.post-cover`로 출력한다 |
| `.post-figure` | 본문 중간 사진 1~2장(`photo-1.jpg`, `photo-2.jpg` 1024×576) + 도표 1장(`diagram-1.svg`). 마크다운 이미지 지시줄 `![alt](경로 "캡션")`을 렌더러가 `figure.post-figure`로 변환한다. 사진·도표는 H2 소제목 사이에 겹치지 않게 배치한다 |
| `img` 공통 | `display: block; width: 100%; height: auto; max-width: 100%; border-radius: var(--radius-lg); border: 1px solid var(--color-line); background: var(--color-bg-soft)` — 375px에서 넘침 0 |
| CLS 방지 | 모든 이미지에 `width`·`height` 속성 + `style="aspect-ratio: w / h;"`. 대표 이미지는 `aspect-ratio: 1200 / 630; object-fit: cover;` + `fetchpriority="high"`(첫 화면), 본문 이미지는 `loading="lazy" decoding="async"` |
| 캡션·출처 | `figcaption { margin-top: var(--space-2); font-size: var(--text-sm); color: var(--color-muted); }` · `.figure-credit`(사진 출처 링크, `--color-muted` 밑줄, `overflow-wrap: anywhere` — 검수 통과한 외부 사진에만 표시, AI 생성 이미지는 출처 캡션 없음) |
| 파일·매니페스트 | `assets/images/posts/{slug}/cover.jpg`(1200×630) + `photo-1.jpg`(·`photo-2.jpg`, 1024×576) + `diagram-1.svg`(viewBox 폭 400 반응형). 메타·크기·alt·생성 경로(provider/model/prompt)·품질 검사(quality)·Gemini 비전 검수(ai_review)·SHA-256은 `assets/images/posts/manifest.json`에 등록하고 빌더·검증기가 이 파일을 읽는다. 사이트 기본 공유 이미지는 `assets/images/og-default.png` |
| `og:image` | 글 페이지는 대표 이미지의 절대 URL, 그 밖의 페이지는 `og-default.png`. `twitter:card=summary_large_image` + `og:image:width/height/alt` 동반 |
| 생성 | `scripts/media/ai_image.py`가 제목·요약·H2로 영문 프롬프트를 만들어 무료 경로로만 생성한다(Cloudflare Workers AI FLUX → Hugging Face FLUX.1-schnell Space → Pollinations 폴백). 화풍 5종(자연광 생활 실사·수채화 일러스트·플랫 일러스트·3D 아이소메트릭·미니멀 스튜디오 오브젝트)을 글 분야·슬롯별로 돌려 배정하고, `no text, no letters, no logos, no watermarks`를 붙여 글자 깨짐을 막는다 |
| 무료 스톡 실사 | `scripts/media/sources.py` `search_stock`(Openverse CC0/PDM + Wikimedia Commons CC0/PD, 키 없음). 후보를 다운로드해 해상도·품질(엔트로피·표준편차)·Gemini 비전 주제 검수(`mode=stock`, 워터마크·합성 글자·무관한 장면 탈락)·글 간 중복을 통과한 사진만 `cover-photo`/`photo-stock`으로 채택하고 실패하면 AI로 대체한다. 매니페스트 `posts[slug].mix`에 슬롯별 유형·화풍을 기록 |
| 검증 | `scripts/validate_post.py`가 글당 실제 사진(도표 제외, 대표 포함) **2~3장 + SVG 도표 1장**, alt 5자 이상, 로컬 파일·매니페스트(width/height), AI 생성 이미지의 품질(엔트로피·표준편차)과 비전 검수 기록, 외부 사진의 `topic_check=pass`, 서로 다른 글의 같은 파일(SHA-256)·같은 외부 출처 중복을 검사한다 |

```html
<figure class="post-cover">
  <img src="/assets/images/posts/2027-minimum-wage/cover.jpg" alt="2027년 최저임금 10,700원 확정을 상징하는 책상 위 동전과 화분" width="1200" height="630" style="aspect-ratio: 1200 / 630;" fetchpriority="high" decoding="async">
</figure>
<figure class="post-figure">
  <img src="/assets/images/posts/2027-minimum-wage/photo-1.jpg" alt="최저임금 인상을 상징하는 노트와 커피가 놓인 책상" width="1024" height="576" style="aspect-ratio: 1024 / 576;" loading="lazy" decoding="async">
  <figcaption>달라지는 급여 계산을 살펴보는 이미지입니다.</figcaption>
</figure>
<figure class="post-figure">
  <img src="/assets/images/posts/2027-minimum-wage/diagram-1.svg" alt="2027년 최저임금 시간급 10,700원과 월 환산액 2,236,300원 도표" width="400" height="364" style="aspect-ratio: 400 / 364;" loading="lazy" decoding="async">
  <figcaption>2027년 최저임금 확정 금액을 정리한 도표입니다.</figcaption>
</figure>
```

### 3.9 출처·면책·FAQ·관련 글

- `.source-box`: 기사 하단 공식 출처. bg-soft, 1px `--color-line`, `--radius-lg`, 패딩 12px 16px, 14px. `h2` 15px, `ul` 왼쪽 패딩 18px.
  - 항목 순서: 발표 기관 → 공식 출처 링크(`target="_blank" rel="noopener noreferrer nofollow"`) → 자료 확인일 → 재검토 예정일.
- `.disclaimer-note`: 면책 고지. 같은 박스 스타일, `p`는 13px `--color-muted`, 행간 1.65.
- `.faq-box`: `<details>/<summary>` 아코디언. `summary`는 `font-weight: 700; min-height: 32px; cursor: pointer`. 항목 사이 1px 구분선. 열린 항목의 `summary`는 `--color-primary-dark`, 질문 번호 `.faq-num`은 `--color-primary`. 본문 `## 자주 묻는 질문` 섹션은 빌더가 이 아코디언과 `FAQPage` JSON-LD로 자동 변환한다.
- `.related`: 관련 글 묶음. 위 28px, `h2` 17px, 내부는 `.post-list` 재사용.

### 3.10 계산기·도구 UI (`.tool-panel`)

앞으로 추가될 사주·실수령액·자동차세 연납·공휴일 계산기는 모두 이 규격을 따른다. 참고 템플릿: `templates/tool.html`.

```html
<section class="tool-panel" aria-labelledby="tool-title">
  <h2 class="tool-title" id="tool-title">2027 최저시급 월급 계산</h2>
  <p class="tool-desc">입력값은 서버로 전송되지 않고 브라우저에서만 계산됩니다.</p>
  <form id="tool-form" novalidate>
    <div class="field">
      <label for="hours">주 근무시간</label>
      <input class="input" id="hours" name="hours" type="number" inputmode="numeric" autocomplete="off" min="0" max="68" step="1" placeholder="예: 40" aria-describedby="hours-hint hours-error" aria-invalid="false" required>
      <p class="hint" id="hours-hint">주 소정근로 시간을 입력하세요. (최대 68시간)</p>
      <p class="error" id="hours-error" hidden>0~68 사이의 숫자를 입력해 주세요.</p>
    </div>
    <div class="tool-actions">
      <button type="submit" class="btn btn-primary btn-block">계산하기</button>
      <button type="reset" class="btn btn-ghost">초기화</button>
    </div>
  </form>
  <div class="result-card" id="tool-result" aria-live="polite" hidden>
    <p class="result-label">예상 월급</p>
    <p class="result-value" id="tool-result-value">—</p>
    <p class="result-sub">2027년 최저임금 시간급 10,700원 기준</p>
  </div>
  <p class="tool-note">참고용 계산 결과입니다. 실제 지급액은 근로계약·세금·4대보험에 따라 달라질 수 있습니다.</p>
</section>
```

| 클래스 | 규격 |
| :--- | :--- |
| `.tool-panel` | 패딩 16px, 흰 배경, 1px `--color-line`, `--radius-lg`, `--shadow-sm`, 위아래 16px |
| `.tool-title` / `.tool-desc` | 17px 800 / 13px muted, 설명 아래 16px |
| `.field` | flex column, gap 6px, 아래 16px, `min-width: 0` |
| `.field > label` / `.field-label` | 14px 700, `for`와 `id` 필수 연결 |
| `.input` / `.select` / `.textarea` | `width: 100%`, 최소 높이 44px, 패딩 10px 12px, 1px `--color-line-strong`, `--radius-sm`, **글자 16px 고정**, `:focus-visible` 3px 포커스 링 |
| `.hint` | 13px, `--color-muted`, 행간 1.5. `id`를 두고 입력의 `aria-describedby`로 연결 |
| `.error` | 13px 600, `--color-danger`. `.field.is-invalid` 또는 `aria-invalid="true"`로 표시, `aria-describedby`로 오류 문구 연결 |
| `.check-field` | 체크박스·라디오용 행. 최소 높이 44px, 체크박스 20×20px, `accent-color: var(--color-primary)` |
| `.tool-actions` | flex-wrap, gap 8px, 위 16px. 버튼은 `flex: 1 1 140px` |
| `.result-card` | 위 16px, 패딩 16px, primary-soft 배경, `--color-primary-line` 테두리, `--radius-lg` |
| `.result-label` | 13px 700, `--color-primary-dark` |
| `.result-value` | 26px 800, 자간 -0.03em, `overflow-wrap: anywhere`, `font-variant-numeric: tabular-nums` |
| `.result-sub` | 13px muted, 위 6px |
| `.result-row` | flex-wrap, 양끝 정렬, 패딩 8px 0, 위 1px 구분선, 14px. `.result-row-label` / `.result-row-value`(tabular-nums) |
| `.result-card--success` / `--danger` | 성공(초록)·위험(빨강) 결과 강조 |
| `.tool-note` | 위 12px, 13px muted, 행간 1.65 |

**도구 UI 원칙**
- 모바일(375px)에서 입력 `label`과 `input`을 **가로 2열로 배치하지 않는다**(항상 세로 스택).
- 입력창 글자는 **16px 이상**(iOS 자동 확대 방지). `.btn` 최소 높이 44px.
- 모든 입력에는 연결된 `label`(`for`/`id`)이 있고, `inputmode`(예: `numeric`, `tel`, `decimal`), `autocomplete`(예: `off`, `bday`, `email`)을 용도에 맞게 지정한다.
- 오류는 `aria-invalid="true"` + `.error` 문구 + 입력의 `aria-describedby="<hint-id> <error-id>"`로 연결한다. 처음에는 `.error`에 `hidden`을 둔다.
- 숫자 입력·결과·표 숫자에는 `font-variant-numeric: tabular-nums`를 적용해 자리수가 흔들리지 않게 한다.
- 결과 영역은 `aria-live="polite"`를 쓰되 **입력할 때마다(keystroke마다) 읽어 주지 않고 계산 완료 시점(제출·버튼 클릭)에만** 텍스트를 갱신·표시한다. 처음에는 `hidden` 상태로 둔다.
- **첫 화면 기본값 결과 카드(`.tool-summary` + `.result-card.result-card--success`)**를 제목·`tool_meta` 바로 아래에 둔다. 서버가 기본값 계산 결과(`tool_default_result`·`tool_default_sub`)를 채워 두고, JS는 계산할 때마다 `#tool-summary-value`·`#tool-summary-sub`를 갱신한다. 상세 행(`#tool-result`)은 제출 후에만 보인다.
- 제목 아래 `.tool-meta`에는 `기준일`과 `공식 출처` 링크를 둔다(링크는 `--color-primary-dark`).
- 키보드만으로 모든 입력·버튼에 `:focus-visible` 3px 외곽선이 보이게 한다(`outline: none` 금지).
- 입력값은 **서버로 전송·저장하지 않는다**(개인정보처리방침의 사주 입력값 미저장 원칙과 동일).
- 계산 결과에는 기준 연도·공식 상수·기준일과 "참고용" 문구를 함께 표시한다. 확정되지 않은 상수는 계산에 쓰지 않는다.

### 3.11 푸터

- `.site-footer`: 위 1px `--color-line`, `--color-bg-soft` 배경, 패딩 20px 0 28px, 위 12px.
- `.footer-links`: flex-wrap, gap 4px 12px, 13.5px. 각 링크는 `min-height: 32px`, `--color-text-sub`, 밑줄 없음, 호버 primary. 순서: 소개·개인정보처리방침·이용약관·면책 고지·문의.
- `.footer-note`: 12.5px `--color-muted`, 행간 1.6 — "공식 기관 발표 자료를 바탕으로 정리하는 생활정보 블로그, 투자·세무·법률 자문 아님".
- `.footer-copy`: 12.5px `--color-muted` — © 연도 사이트명 · 사이트맵 · llms.txt.

### 3.12 애드센스 슬롯 (CLS 방지 규격)

- 승인 전(`ads_enabled: false`)에는 **광고 스크립트·슬롯 요소 자체를 HTML에 출력하지 않는다**(빌더가 주석만 남김 → `.ad-slot`이 없으므로 **빈 250px 공간도 생기지 않는다**). 회귀 테스트로 `ads_enabled:false`일 때 `class="adsbygoogle ad-slot"`이 없음을 검증한다.
- 승인 후 슬롯 마크업은 `class="adsbygoogle ad-slot"`, `data-ad-client`, `data-ad-format="auto"`, `data-full-width-responsive="true"`. 광고 라벨("광고")을 슬롯 바로 위·같은 폭 안에 두고 본문을 가리지 않는다.
- CSS: `.adsbygoogle, .ad-slot { display: block; min-height: 250px; width: 100%; margin: 18px 0; }` — 광고 로드 전후 레이아웃 이동(CLS)을 막기 위해 **최소 높이 250px를 반드시 유지**한다.
- 슬롯 위치: 홈/허브 푸터 위 1개(`{{ad_slot_footer}}`), 기사 본문 헤더 아래 1개(`{{ad_slot_inline}}`). 콘텐츠 위에 과도하게 넣지 않는다.

**CLS 방지 확장 규칙**
- 모든 이미지·영상은 `width`/`height` 속성(또는 CSS `aspect-ratio`)으로 자리를 먼저 확보한다. 히어로·글 중간 이미지는 `width="..." height="..."` + `style="aspect-ratio: w / h;"`를 함께 지정한다.
- 웹폰트를 쓰지 않는 시스템 폰트 스택을 유지해 폰트 교체(FOUT/FOIT)로 인한 CLS를 원천 차단한다. 외부 웹폰트를 추가해야 한다면 `font-display: swap`과 `size-adjust`가 있는 fallback 지표를 함께 정의한다.
- 첫 화면 밖 이미지·iframe은 `loading="lazy"`, 큰 임베드는 자리 높이를 먼저 잡는다.
- 광고·배너·결과 카드는 표시 전후 높이가 변하지 않도록 `min-height` 또는 예약 영역을 둔다.

---

## 4. 모바일 375px 0-overflow 원칙

**검증 기준(고정 샘플 `tests/fixtures/layout_stress.html` 포함)**

| 검증 | 기준 |
| :--- | :--- |
| 모바일 `375×812` (iPhone SE/13 mini) | `document.documentElement.scrollWidth <= 375`, 텍스트 잘림 0, 터치 대상 화면 밖 0 |
| 컴팩트 `320×640` (WCAG 1.4.10 리플로우 = 1280px 화면 400% 확대와 동등) | `scrollWidth <= 320`, 넘침·잘림 0 |
| 200% 확대 (`--zoom`: 640×450 + CSS zoom 2) | 넘침·잘림 0 |
| 데스크톱 `1280×900` | 넘침 0, `.container` 폭 ≤ 800px(760 + 좌우 패딩 20) 가운데 정렬 |
| 키보드만 이동 | 홈에서 Tab 연속 8회: 포커스가 body로 잃지 않고 모든 요소에 `:focus-visible` 외곽선 표시 |
| 고정 샘플 | 긴 제목(40자+), 큰 숫자(자리수 15자리+), 넓은 표(8열 카드형·3열 가로 스크롤), 긴 URL·영문 토큰(100자+), 도구 폼·결과 카드 3종, 배지 4종, 배너 4종, 콜아웃 3종 |
| 표 셀 (반응형 표) | 모든 뷰포트에서 표 셀 뷰포트 이탈·`scrollWidth` 넘침 0, `data-label` 누락 0, 4열↑은 `table--cards`(모바일에서 `tr` 블록 카드), 2~3열은 최소 너비(300/460px)+`.table-wrap` 가로 스크롤, 세로 쪼개짐(2줄 평균 3.5자 미만·3줄 평균 5자 미만) 0 |

1. `document.documentElement.scrollWidth <= 뷰포트 폭` (가로 스크롤 0, 허용 오차 1px)
2. 모든 요소의 `getBoundingClientRect()`가 `[0, 뷰포트 폭]` 밖으로 나가지 않음(`.skip-link`, `.visually-hidden`은 의도적 화면 밖 배치라 제외)
3. `scrollWidth > clientWidth + 1`이면서 `overflow-x: auto/scroll`이 아닌 요소 없음(`.table-wrap`, `pre` 내부는 가로 스크롤 설계라 제외)
4. 클릭·입력 대상이 화면 밖으로 나가지 않고, 터치 높이 44px 이상(보조 링크·`.btn-sm`은 예외 규정 준수)
5. 고정 샘플은 **한국어 본문 수치 규칙**을 따라야 한다: 본문 `line-height: 1.7`, 기사 H1 `1.38`(26/30px), H2 `1.4`, `keep-all` 상속 + 긴 URL·영문·숫자열은 `overflow-wrap: anywhere`로만 예외 허용, 표 숫자 열은 `.num`(우측 정렬 + `tabular-nums`).

**금지 패턴과 대체**

| 금지 패턴 | 왜 위험한가 | 대신 쓸 것 |
| :--- | :--- | :--- |
| `width: 300px` 같은 고정 px 폭 | 375px에서 즉시 넘침 | `width: 100%; max-width: 100%`, Grid `minmax(0, 1fr)` |
| 긴 텍스트에 `white-space: nowrap` | 줄바꿈이 막혀 화면 밖으로 밀림 | 기본 `keep-all` 상속. 표 헤더·숫자 등 짧은 항목에만 nowrap |
| `100vw` 사용 | 스크롤바 폭 포함으로 가로 스크롤 유발 | `width: 100%` |
| 표를 `.table-wrap` 없이 출력 | 넓은 표가 페이지 전체를 밀어냄 | 항상 `.table-wrap`으로 감싸 `data-cols`·`data-label`을 붙인다(마크다운은 자동) |
| 4열 이상 표를 좁은 화면에 그대로 우겨 넣기 | 셀 글자가 2~3자씩 세로로 찢어져 읽을 수 없다 | `table--cards`로 모바일 자동 카드형 전환(마크다운 표는 자동) |
| `position: absolute` 장식·음수 마진 | 겹침·넘침 원인 추적 어려움 | flex/grid 정상 흐름. 접근성 유틸 `.visually-hidden`만 예외 |
| 폼 입력 `font-size < 16px` | iOS에서 포커스 시 자동 확대 | 입력 필드 16px 고정 |
| 터치 대상 44px 미만 | 오터치 | `.btn` `min-height: var(--tap-min)` |
| `!important` 남용 | 우선순위 덮어쓰기로 유지보수 붕괴 | 선택자 구조로 해결(리듀스드 모션 예외) |
| 외부 CDN 폰트·CSS·JS | 속도·개인정보·차단 위험 | 시스템 폰트 스택, 순수 CSS, 인라인 최소 JS |
| 마크다운 본문에 원문 HTML 태그 삽입 | 렌더러가 이스케이프해 글자로 노출 | 마크다운 문법(`##`, `|`, `>`, `**`) 사용 |
| 긴 URL·코드를 `pre` 밖에 노출 | 단어 중간에서 넘침 | `overflow-wrap: anywhere` 상속, 코드는 `pre`(가로 스크롤) |
| `prefers-reduced-motion` 무시 | 전정기관 민감 사용자 불편 | CSS 미디어 쿼리 유지 |

---

## 5. 접근성·성능 기준

- **색 대비**: 본문 4.5:1 이상. 색만으로 상태를 구분하지 않는다(텍스트 라벨 병행).
- **포커스**: 모든 링크·버튼·입력에 `:focus-visible` 3px `--color-focus` 외곽선. `outline: none` 금지.
- **건너뛰기 링크**: `base.html`의 `.skip-link` → `#main` 유지.
- **제목**: 페이지당 `h1` 1개, `h2 → h3` 순서. 섹션에는 `aria-labelledby`로 제목 연결.
- **랜드마크**: `header`, `nav[aria-label]`, `main#main`, `footer`, 기사 `article`, 보조 박스 `aside`.
- **언어**: `<html lang="ko">`, `og:locale=ko_KR`, `inLanguage: ko-KR` JSON-LD.
- **성능**: 외부 스크립트 0(애드센스 승인 전), 웹폰트 0, CSS 1파일, 이미지 `width/height` 또는 `aspect-ratio`로 CLS 방지, `loading="lazy"`(첫 화면 밖 이미지).
- **모션**: `@media (prefers-reduced-motion: reduce)` 유지.
- **SEO**: 기사 `Article`+`BreadcrumbList`, 허브 `CollectionPage`, 홈 `WebSite` JSON-LD. 빈 허브 noindex·사이트맵 제외 유지.

---

## 6. 새 페이지·글·카테고리·계산기 추가 체크리스트

### 6.1 템플릿 사용법 (`templates/`, `{{token}}` 단일 치환)

| 템플릿 | 쓰임 | 주요 토큰 |
| :--- | :--- | :--- |
| `base.html` | 모든 페이지 공통 껍데기(head·헤더·네비·푸터) | `title`, `description`, `canonical`, `robots`, `og_type`, `jsonld`, `nav`, `content`, `ads_head`, `ad_slot_footer`, `analytics` |
| `index.html` | 홈 `/` | `year`, `site_lead`, `fact_strip`, `tool_cards`, `latest_posts`, `section_cards` |
| `hub.html` | 섹션 허브 `/<section>/` | `section_title`, `section_desc`, `hub_body` |
| `article.html` | 글 `/<section>/<slug>/` | `title`, `description`, `date`, `updated`, `year_badge`, `fact_meta`, `summary_box`, `body_html`, `ad_slot_inline`, `source_box`, `faq_box`, `related_posts` |
| `page.html` | 고정 안내 페이지(`/about/` 등) | `title`, `updated`, `body_html` |
| `404.html` | `/404.html` | (토큰 없음, `base.html` 토큰 사용) |
| `tool.html` | **계산기·도구 페이지 표준**(미래 도구용) | `tool_title`, `tool_desc`, `tool_meta`, `tool_default_result`, `tool_default_sub`, `tool_fields`, `tool_result_sub`, `tool_note`, `tool_extra` |

- 빌더 `render_tpl()`은 `{{key}}`를 **한 번만** 치환한다. 치환된 본문 안의 `{{...}}`는 다시 해석되지 않으므로 사용자/마크다운 텍스트가 템플릿 토큰으로 오인되지 않는다.
- 템플릿에 사용자 입력·외부 텍스트를 넣을 때는 반드시 `html.escape()`(빌더의 `esc()`)를 거친다.
- 새 템플릿 파일을 추가하면 `scripts/build.py`의 `TEMPLATE_FILES`와 해당 렌더 함수를 함께 등록한다(등록하지 않으면 `global_hash`에 반영되지 않아 증분 빌드가 갱신을 건너뛴다).

### 6.2 새 글 추가

- [ ] `content/<섹션>/<slug>.md` 생성 (주소 `/<섹션>/<slug>/`). 섹션은 `calendar · subsidy · trend · schedule · fortune · tools` 중 하나.
- [ ] front matter 필수: `title`, `description`, `date`, `updated`, `year`. YMYL 섹션(`calendar·subsidy·trend·schedule·tools`)은 `source_org`, `source_url`(https), `retrieved_at`, `review_date` 추가.
- [ ] 본문: `##` 소제목 + 표(`|`) 또는 목록 중 하나 이상. `draft: true`로 두면 빌드에서 빠지고 검증에서 걸린다(발행 전 삭제).
- [ ] 공식 확인값만 사용. `data/yearly_constants.json`의 `confirmed` 값과 다르거나 `previous` 전년도 값이면 `validate_post.py`가 빌드를 멈춘다. `unconfirmed`는 `"확인 필요"`로만 쓴다.
- [ ] 마크다운 `>` 인용은 요약·포인트, `##` H2는 자동으로 왼쪽 파란 선이 붙는다. 표는 자동으로 `.table-wrap`에 감싸지고, 4열 이상은 `table--cards`(모바일 카드형)·2~3열은 `table--scroll`(최소 너비+가로 스크롤)로 렌더링된다.
- [ ] 표 셀에 `data-label`이 붙었는지, 모바일 375px에서 4열↑ 표가 카드형으로 보이는지 확인한다.
- [ ] `python3 scripts/validate_post.py` 통과 후 `build.py`.

### 6.3 새 카테고리(섹션) 추가

- [ ] `data/site.json`의 `sections`에 `{title, nav, desc}` 추가.
- [ ] `scripts/build.py`의 `SECTION_ORDER`에 키 추가(허브·네비·사이트맵·llms.txt 순서에 반영).
- [ ] `content/<새섹션>/` 폴더와 `.gitkeep` 생성.
- [ ] 허브는 글이 0개면 자동 `noindex,follow`·사이트맵 제외, 첫 글이 생기면 `index,follow`로 전환되는지 확인.
- [ ] `templates/`에서 섹션별 특수 처리가 필요한 경우 `render_hub()`의 분기만 추가하고 공통 컴포넌트 클래스를 재사용한다.

### 6.4 새 계산기(도구) 추가

- [ ] `data/site.json`의 `tools`에 `{slug, name, desc, status}` 등록("준비 중" → 오픈 시 상태 변경).
- [ ] 새 페이지(예: `/tools/<slug>/`)는 `templates/tool.html`과 `.tool-panel` 규격으로 구성하고, 결과는 `.result-card` + `aria-live="polite"`.
- [ ] 모든 입력에 `<label for>` 연결, 16px 글자, 44px 높이, 모바일 세로 1열. 오류는 `.error` + `aria-describedby`.
- [ ] 계산 로직은 클라이언트 JS만 사용(서버 전송 0). 상수는 `data/yearly_constants.json`의 확정값과 일치시키고, 기준일·출처·"참고용" 문구를 `.tool-note`에 표시.
- [ ] 버튼: 계산(`.btn-primary.btn-block`), 초기화(`.btn-ghost`), 필요 시 결과 복사 버튼(`navigator.clipboard`)과 초기 숨김(`hidden`) 처리.
- [ ] `site.json`의 도구 카드 링크(`/tools/#tool-<slug>`)와 도구 허브·홈 카드가 실제 페이지로 연결되는지 확인.
- [ ] 375px·1280px에서 overflow 0, 키보드 Tab 이동·Enter 제출·스크린리더 라벨 확인.

### 6.5 공통 완료 체크리스트 (모든 변경)

- [ ] `ads_enabled: false`일 때 광고 스크립트·슬롯이 HTML에 없는가?
- [ ] 애드센스 필수 5페이지가 그대로 생성되는가?
- [ ] CSS 토큰(`--color-*`, `--space-*`, `--text-*`)만 사용했는가? 새 하드코딩 색·px가 없는가?
- [ ] `word-break: keep-all`, `overflow-wrap: anywhere`, `.ad-slot { min-height: 250px }`가 유지되는가?
- [ ] 375×812에서 `scrollWidth <= 375`, 텍스트 잘림 0인가? 1280px에서도 넘침 0인가?
- [ ] `h1` 1개, 제목 순서, `aria-label`, `:focus-visible`가 지켜지는가?
- [ ] 빈 허브는 `noindex,follow`이고 사이트맵에서 빠지는가?
- [ ] `python3 scripts/validate_post.py` → `python3 scripts/build.py --full` → `pytest` 통과?
- [ ] 이 문서(`docs/DESIGN_SYSTEM.md`)와 `assets/style.css`의 토큰·클래스가 서로 어긋나지 않는가? (새 컴포넌트는 문서 표에 먼저 추가)

---

## 7. 검증·배포 명령

```bash
cd work/saenghwalkok
python3 scripts/validate_post.py          # 팩트체크 게이트
python3 scripts/build.py --full           # 전체 재빌드 → public/
python3 -m pytest -q                      # 테스트(디자인 시스템 회귀 포함)
python3 scripts/deploy_cloudflare.py      # Cloudflare Pages 배포 (토큰은 금고/환경변수만 사용)
```

Playwright 레이아웃 검증: `scripts/check_layout.py` — 로컬 `public/`을 임시 HTTP 서버로 띄워 `320×640`, `375×812`, `1280×900`에서 넘침·잘림을 확인하고, 고정 샘플(`tests/fixtures/layout_stress.html`)과 키보드 Tab 이동까지 검사해 JSON으로 출력한다. `--zoom`으로 200% 확대 근사도 추가한다.

```bash
python3 scripts/check_layout.py            # 320/375/1280 + 고정 샘플 + 키보드
python3 scripts/check_layout.py --zoom     # 200% 확대 근사(640×450 + zoom 2) 포함
python3 scripts/check_layout.py --shots /tmp/shots   # 화면 캡처 저장(선택)
```

- 결과 JSON 예: `{"pages": 14, "stress_fixture": true, "checks": 45, "keyboard_tab_steps": 8, "failures": 0}` — `failures`가 0이어야 통과(종료 코드 0).
- 수정 후 순서: `validate_post.py` → `build.py --full` → `pytest` → `check_layout.py --zoom` → 배포.

배포 후 확인: `https://koktip.com/` 홈, `/tools/2027-minimum-wage/`, `/contact/`, 빈 허브(`/fortune/`) HTTP 200 및 `noindex,follow`.

---

## 8. 변경 이력

| 버전 | 날짜 | 내용 |
| :--- | :--- | :--- |
| v1.0 | 2026-12-24 | 차장 Gemini 주도로 초안 설계 → 토큰(`--color-*` 등) 체계·컴포넌트 12종·375px 0-overflow 규칙·체크리스트·`tool.html` 확정. 기존 M1 시각 아이덴티티(#1d4ed8, 760px, radius 14px) 유지, 기존 클래스는 별칭/병행으로 호환. 과장 Muse 검수(seq 493) 6개 반영: 대비 규칙·계산기 접근성(`aria-invalid`/`aria-describedby`/`inputmode`/`tabular-nums`/계산 완료 시점 `aria-live`)·CLS 확장(`aspect-ratio`·`color-scheme: light`·승인 전 빈 공간 0)·한국어 본문 수치·`z-index`/모션/브레이크포인트 토큰·`320px`·200%·키보드·고정 샘플 검증 |
| v1.1 | 2026-12-24 | 벤치마크 P0 반영: `.summary-box`(H1 아래 3줄 핵심 요약)·`.post-meta .fact-meta`(기준일·재검토일·발행기관)·`.faq-box` 아코디언+`FAQPage` JSON-LD·`.tool-summary`(첫 화면 기본값 결과 카드)+`.tool-meta`(기준일·공식 출처). 홈 ‘지금 많이 찾는’ 빠른 진입 카드. 새 색·px 하드코딩 없음(기존 토큰 재사용) |
| v1.2 | 2026-12-24 | **반응형 표 템플릿**: `markdown_lite.py`가 표 열 수(`data-cols`)·열 헤더(`data-label`)·클래스(`table--cards`/`table--scroll`)를 자동 부여. 4열 이상은 모바일(≤719px)에서 행이 세로 카드로 전환(첫 열 제목 강조, 나머지 `data-label`+값), 2~3열은 최소 너비(300/460px)+`.table-wrap` 가로 스크롤. `check_layout.py` 표 셀 검증·고정 샘플·테스트 추가 |
| v1.3 | 2026-12-24 | **본문 이미지 규격 추가**: `.post-cover`(대표 이미지 1장·`fetchpriority=high`)·`.post-figure`(본문 도표·`loading=lazy`)·`.figure-credit`, `width/height`+`aspect-ratio` CLS 방지, 375px `width:100%` 0-overflow. `og:image`/`twitter:card=summary_large_image` 연결, `assets/images/posts/manifest.json` 매니페스트와 `scripts/media/` 파이프라인(CC0/PD 사진·자체 카드·SVG 도표) 문서화 |
| v1.4 | 2026-12-25 | **이미지 규격 강화**: 글당 AI 맞춤 실제 사진 2~3장(대표 `cover.jpg` 1200×630 + 본문 `photo-1/2.jpg` 1024×576) + SVG 도표 1장. 무검수 Wikimedia 자동 검색 폐지, 무료 AI 생성(`ai_image.py` — Cloudflare Workers AI FLUX → HF FLUX Space → Pollinations) + Gemini 비전 주제 검수·품질(엔트로피) 검사·중복(SHA-256/외부 출처) 차단. H2 사이 겹치지 않는 자동 배치, 매니페스트에 provider·ai_review·sha256 기록 |
| v1.5 | 2026-12-25 | **이미지 혼합 파이프라인(앞으로 새 글부터)**: 무료 스톡 실사(Openverse·Wikimedia Commons CC0/PD, `search_stock` + 품질·Gemini 비전 `mode=stock` 검수·중복 차단) + AI 다중 화풍 5종(자연광 실사·수채화·플랫·3D 아이소메트릭·스튜디오 오브젝트, 글마다 슬롯별 순환·한 글 내 중복 금지) + 한글 도표 자동 추론(`cards`/`steps`/`list`, `table` 비교표 추가). 매니페스트 `posts[slug].mix`에 유형·화풍 기록, `daily_pipeline.py` 자동 발행에 그대로 적용. 기존 발행 글 이미지는 변경하지 않음 |
| v1.7 | 2026-12-27 | **표 글자 정렬·여백 통일**: 본문 HTML 표 `th/td`를 `vertical-align: middle`·패딩 11px 10px·`line-height: 1.5`·헤더가 열 정렬을 따르도록 바꾸고, `markdown_lite.py`가 짧은 값 열=가운데·숫자 열=오른쪽(`.num`) 클래스를 자동 부여. SVG 도표 `table` 유형도 행 높이의 세로 정중앙(한글 글리프 중심 0.375em 보정)과 같은 가로 정렬 규칙으로 다시 그렸다. 도구 페이지 비교표(`.compare-table`)도 세로 정중앙·행간 1.5로 맞췄다. 3열 가로 스크롤 표 최소 너비를 420→460px로 늘려 좁은 화면에서 긴 셀이 3줄로 쪼개지는 `check_layout` narrow-wrap 4건을 해소했다 |
| v1.6 | 2026-12-27 | **제목 주제 기반 장면 선택 개편**: `scripts/media/topic_scenes.py` 주제 사전으로 제목·설명의 핵심 주제를 슬롯별 구체 사물·장소(영문)와 스톡 검색어로 직접 변환(고정 예시 저금통·머그컵 제거). 최근 글과 같은 화풍·구도·주제가 대표·본문 사진 1에 연속 배정되지 않게 `plan_mix`에 회피 로직 추가(`editorial_photo`↔`studio_object`, 구도 순환 인덱스 `composition`). 연말정산·고향사랑기부제·한파 3편의 사진 9장을 새 규칙으로 교체 |
