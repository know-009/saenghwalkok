# 자가 개선 & 황금 포맷(Golden Template) 루프

오라클 2호기(`ai-chat-1g`, 161.33.137.133 · 1GB RAM)에서 15분마다 1건씩 순차로 돌며
생활콕 3종 콘텐츠의 초안을 **작성 AI ≠ 비평 AI(무료 AI 팀 교차)** 로 100점 채점·개선하고,
졸업한 최고점 패턴을 `golden_templates/`에 승격해 이후 새 글·쇼츠·스토리 작성이 자동으로 참조하게 하는 루프다.

## 1. 대상 3종

| 섹터 | 대상 | 입력(대기 항목) | 개선 대상 | 졸업 산출물 |
| --- | --- | --- | --- | --- |
| `blog_post` | 생활콕 게시글 (`koktip.com`) | `drafts/rejected/*/*.md`, `drafts/pending/**/*.md` (반려·대기 초안) | 제목·description·요약 3줄·본문 | `drafts/improved/blog_post/<slug>.md`(+meta) |
| `shorts` | 생콕 쇼츠 (@saengkok) | `data/shorts/state.json` 의 미업로드 실패·대기 항목 | 훅(0~3초)·대본 컷·제목·노란 배너·설명 2줄 | `drafts/improved/shorts/<date>-<slug>.json`(+meta) |
| `shorts_story` | 쇼츠 스토리 구상 (사이다 썰) | `data/autoimprove/seeds/story/*.json` | 제목·훅·컷별 나레이션/대사·반전·마무리 | `drafts/improved/shorts_story/<id>.json`(+meta) |

- 하루 2~3편 `Daily Publish`(06:30 KST)와 쇼츠 자동 파이프라인은 **건드리지 않는다**. 반려·대기 초안만 개선하며, 개선 글은 `content/`로 바로 넣지 않고 `drafts/improved/`에 둔다(발행 전 `validate_post` 재검증 필요).
- `shorts` 승격 대본은 `scripts/shorts/pipeline.py`가 대본 생성 전에 `drafts/improved/shorts/<date>-<slug>.json`을 찾아 `validate_script`로 다시 검증한 뒤 재사용한다.

## 2. 한 항목의 흐름 (100점 채점)

1. **기준선(0회전)** — 손대지 않은 원본을 비평 AI가 먼저 채점한다(`baseline_score`).
2. **작성(작성 AI)** — 황금 포맷 블록(있으면) + 원본 팩트 + 직전 비평을 받아 새 버전을 쓴다.
3. **결정적 게이트** — 팩트 가드(숫자·날짜·금액·비율·URL·고정 요소)와 형식/훅 게이트. 위반이면 비평 없이 **즉시 원복**하고 다음 회전에서 지적을 반영한다.
   - 블로그: 제목 8~80자, description 30~160자, summary 3줄(≤60자), `##` 소제목 6~14개 + `## 자주 묻는 질문`, 표/목록, 공식 출처 링크, 본문 하한(1,800/1,600자), AI 상투어·메타 문구 금지, 이미지 금지, 숫자·날짜·금액·비율 유실·추가 0(URL은 원본·front source_url 밖의 새 URL만 금지).
   - 쇼츠: `script_gen.validate_script` 전체 규칙 + 훅 점수 ≥45 + 글에 없는 숫자 추가 금지.
   - 스토리: 제목·훅·비트 6~10개·대사 컷 ≥4·반전·마무리·분량(55초 기준) + 고정 인물/숫자 유지·없는 숫자 추가 금지.
4. **비평(비평 AI, 작성 AI와 항상 다른 프로바이더)** — 5축 각 0~20점 합계 100점.
   - `tone` 사람 말투 / `naturalness` 자연스러움 / `readability` 가독성 / `interest` 흥미도 / `click` 클릭 유도
   - 함께 받는 것: `strengths`(강점), `improvements`(다음 회전 개선 지시), `fact_issues`(원본과 어긋난 사실).
5. **최고점 갱신/원복** —
   - `score > best_score` 이고 팩트 문제 없음 → 새 버전 채택(최고점 갱신).
   - 점수 하락·동점, 팩트 훼손(결정적 가드 또는 비평의 `fact_issues`) → **즉시 원복**(최고 버전 유지) 후 다음 회전에서 개선 지시를 반영.
6. **졸업** — `best_score ≥ 92` 또는 회전 수 `6` 도달 시 졸업 → 최고점 버전을 저장소에 쓰고 `golden_templates/<sector>.json`·`.md`·`index.json`에 황금 포맷을 승격한다(템플릿 버전은 졸업마다 +1).

### 무료 AI 팀 배정 (작성 AI ≠ 비평 AI)
- 기본은 **고정 교차**: 작성 = `gemini`(차장 Gemini) / 비평 = `exaone`(과장 LG EXAONE 2.5). 같은 비평 AI·같은 채점표로 비교하니 회전 간 점수 갱신 판단이 일관된다(모두 무료 API·유료 API 호출 없음).
- `AUTOIMPROVE_ROLE_FIXED=0` 으로 두 곳을 턴마다 번갈아 회전할 수 있고, `AUTOIMPROVE_ROLE_ROTATION=gemini,openrouter` 처럼 장애 시 교대 쌍을 일시 교체할 수 있다. `openrouter`(사원 OpenRouter 무료)은 폴백 전용이다(2026-12-29 실측: 빈 응답·429가 잦음).
- 호출 실패(429·503·타임아웃) 시 반대 역할 AI를 제외한 다른 프로바이더로 폴백하므로 작성·비평은 항상 다른 AI다. 교대할 프로바이더가 2곳 미만이면 실행하지 않는다. 각 호출에는 하드 마감(SIGALRM)을 걸어 느린 응답이 틱을 막지 않는다.

## 3. 모듈 구조 (`scripts/autoimprove/`, `[SECTOR: ...]` 표지판)

| 파일 | 역할 |
| --- | --- |
| `config.py` | 경로·목표 점수(92)·최대 회전(6)·채점표·프로바이더 순서 |
| `models.py` | `Critique` 등 자료구조·오류 클래스 |
| `jsonutil.py` | LLM 응답 JSON 안전 추출 |
| `facts.py` | 팩트 토큰 정규화·유지/추가 비교(팩트 가드) |
| `rubric.py` | 5축 채점 프롬프트·응답 파싱 |
| `ai.py` | 무료 프로바이더 호출·역할 교대(`role_assignment`) |
| `golden.py` | 황금 포맷 저장·색인·`prompt_block()` 로더 |
| `store.py` | 상태·작업 파일·로그(원자적 쓰기) |
| `git_sync.py` | ff-only pull, 커밋·rebase·push(재시도), 경로 되돌리기 |
| `dispatch_sync.py` | 졸업 번들 인코딩/디코딩·경로 검증·`workflow_dispatch` 호출(+러너에서 적용) |
| `loop.py` | 기준선→작성→게이트→비평→채택/원복→졸업 |
| `sectors/blog_post.py` | ① 생활콕 게시글 |
| `sectors/shorts.py` | ② 생콕 쇼츠 |
| `sectors/shorts_story.py` | ③ 쇼츠 스토리 구상 |
| `sectors/base.py` | 본문 글자 수·문장 통계 등 공통 |
| `cli.py` / `__main__.py` | `python3 -m autoimprove ...` |

### 황금 포맷 자동 참조 연결
- `golden_templates/<sector>.json`의 `prompt_block`을 새 작성 프롬프트가 자동으로 붙인다(파일이 없으면 기존과 동일).
  - `scripts/writers/generate.py` — `writing_guide()` → 초안·마감 프롬프트(`draft_prompt`, `review_prompt`)
  - `scripts/shorts/script_gen.py` — `build_prompt()` 끝에 `shorts` 황금 포맷 블록
  - `scripts/writers/story.py` — 새 썰 구상 프롬프트 `build_story_prompt()`가 `shorts_story` 황금 포맷 블록 참조
  - `scripts/shorts/pipeline.py` — 승격 대본(`drafts/improved/shorts/…`) 자동 재사용

## 4. 상태·산출물 경로

- **오라클 2호기 로컬 상태**: `/home/opc/auto-improver/state/`
  - `state.json` — 항목별 상태·점수 이력·커서(`last_item`)·`pending_push`
  - `items/<sector>/<id>/original.json · best.json · turns/turn-NN.json`
  - `logs/improver.log`, `runs/<stamp>-<action>.json`
- **저장소(졸업 시 커밋·푸시)**:
  - `golden_templates/<sector>.json · <sector>.md · index.json`
  - `drafts/improved/<sector>/<id>.*` + `.meta.json`

## 5. 오라클 2호기 운영 (1GB RAM 안전 가드)

| 항목 | 값 |
| --- | --- |
| 코드 | `/home/opc/saenghwalkok` (공개 clone, pull은 https — 쓰기 토큰 없음) |
| 실행 스크립트 | `/opt/auto-improver/run.sh` (opc, 700) |
| 환경변수 | `/opt/auto-improver/.env` (`GEMINI_API_KEY`, `LG_EXAONE_API_KEY`, `OPENROUTER_API_KEY`, opc 600) + `/opt/koktip-trigger/.env`의 `KOKTIP_GH_PAT`를 `AUTOIMPROVER_GH_PAT`로 전달 |
| 동기화 | `AUTOIMPROVER_TRANSPORT=dispatch` — 졸업 산출물을 gzip+base64url 번들로 만들어 기존 `KOKTIP_GH_PAT`(Actions R/W)으로 `auto-improve-sync.yml`을 `workflow_dispatch` → GitHub 러너가 `golden_templates/`·`drafts/improved/`를 커밋·푸시(오라클 2호기 램 0). 실패 시 `pending_sync.json`에 보관했다가 다음 틱에 재전송. |
| 서비스 | `auto-improver.service` (oneshot, `flock -n` 1건 직렬, `TimeoutStartSec=640`, `MemoryHigh=128M`, `MemoryMax=192M`, `MemorySwapMax=0`, `CPUQuota=35%`, `Nice=19`) |
| 타이머 | `auto-improver.timer` (`OnBootSec=120s`, `OnUnitActiveSec=15min`, `RandomizedDelaySec=45s`) |
| 회피 가드 | `MemAvailable < 180MB`면 이번 틱 건너뜀 · 06:20~06:50 KST 발행 시간대 건너뜀 · **17:20~17:55 KST 쇼츠 실행 시간대 건너뜀**(Gemini 무료 한도를 쇼츠에 내주기 위해) · 429는 같은 모델 재시도 없이 다음 틱으로 넘김 |
| 기존 유지 | `oci-grab.timer`(60초, 24GB 자동 생성) · 매일 06:30 KST `Daily Publish` 크론 — **손대지 않음**. 1호기(`129.203.134.252`) 주식 봇과 무관. |

```bash
# 확인
systemctl status auto-improver.timer auto-improver.service --no-pager
systemctl list-timers --all --no-pager | grep -E 'auto-improver|oci-grab'
tail -n 40 /home/opc/auto-improver/state/logs/improver.log
journalctl -u auto-improver.service -n 30 --no-pager
free -m
```

## 6. CLI · 테스트

```bash
# 테스트(네트워크 0)
cd work/saenghwalkok && TMPDIR=/tmp python3 -m pytest -q tests/test_autoimprove.py

# 대기 큐
PYTHONPATH=scripts python3 -m autoimprove --no-push --no-pull list
# 타이머 1틱(항목 1개 1회전) — 오라클 run.sh가 호출
PYTHONPATH=scripts AUTOIMPROVER_STATE_DIR=/home/opc/auto-improver/state python3 -m autoimprove run-once
# 한 항목을 졸업까지 연속 실행(수동 검증)
PYTHONPATH=scripts python3 -m autoimprove run-item --sector blog_post --id consumer-brief-2026-12-27
# 상태
PYTHONPATH=scripts python3 -m autoimprove status
```

환경변수: `AUTOIMPROVER_REPO`(저장소 루트), `AUTOIMPROVER_STATE_DIR`(상태 폴더), `AUTOIMPROVER_NO_PUSH=1`(커밋·푸시 생략), `AUTOIMPROVER_SSH_KEY`(deploy key 경로), `AUTOIMPROVE_TARGET`(기본 92), `AUTOIMPROVE_MAX_TURNS`(기본 6), `AUTOIMPROVE_ROLE_FIXED`, `AUTOIMPROVE_ROLE_ROTATION`, `AUTOIMPROVE_EXAONE_TIMEOUT`(기본 260s), `AUTOIMPROVE_GEMINI_TIMEOUT`(150s), `AUTOIMPROVE_OPENROUTER_TIMEOUT`(45s).
