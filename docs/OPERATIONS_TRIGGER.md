# 매일 06:30 KST 정각 발행 트리거 (오라클 2호기)

GitHub 기본 `schedule` 크론은 수십 분씩 밀리고 정확한 시각을 보장하지 않는다.
그래서 오라클 2호기(`ai-chat-1g`, `161.33.137.133`)의 user crontab이
매일 **06:30:00 KST 정각**에 `workflow_dispatch`를 호출해 `daily-publish.yml`을 시작한다.

## 구성 (오라클 2호기)

| 항목 | 경로 / 값 |
| --- | --- |
| 트리거 스크립트 | `/opt/koktip-trigger/trigger.sh` (root:root, 755) |
| 크론 (opc 사용자) | `CRON_TZ=Asia/Seoul` · `30 6 * * *` → 로그 append |
| 실행 로그 | `/home/opc/koktip-trigger/trigger.log` |
| 토큰 파일 | `/opt/koktip-trigger/.env` (`KOKTIP_GH_PAT=...`, opc:opc 600) |

- 스크립트는 `curl` 한 번만 호출하는 1회성 스크립트다(상주 프로세스 없음, RAM 점유 0).
- 호출 대상: `POST https://api.github.com/repos/know-009/saenghwalkok/actions/workflows/daily-publish.yml/dispatches` (`{"ref":"main"}`), 성공은 HTTP 204.
- 토큰은 argv에 노출하지 않고 curl 설정을 표준입력으로 넘긴다. 로그에는 HTTP 코드·응답 본문만 남는다.

## 토큰 (최소 권한 Fine-grained PAT)

- 소유: `know-009` 계정, 저장소 접근은 `know-009/saenghwalkok` 하나만.
- 권한: **Actions — Read and write** (Metadata는 자동 read-only). Contents/Workflows 권한은 주지 않는다.
- 금고(keeplink vault) 이름: `KOKTIP_GH_PAT`. 값을 문서·로그·채팅에 남기지 않는다.
- 2026-12-25 오라클 2호기 `/opt/koktip-trigger/.env`(opc:opc 600)에 설치 완료.

## 확인 방법

```bash
# 오라클 2호기에서
crontab -l                                        # CRON_TZ=Asia/Seoul, 30 6 * * *
TZ=Asia/Seoul date
sudo ls -l /opt/koktip-trigger/trigger.sh /opt/koktip-trigger/.env
/opt/koktip-trigger/trigger.sh --check            # GET 확인만(부작용 없음) → CHECK OK http=200
tail -n 20 /home/opc/koktip-trigger/trigger.log
```

- `trigger.sh --check`는 토큰·워크플로 상태만 조회한다(dispatch 없음).
- 2026-12-25 검증: `--check` → `CHECK OK http=200 workflow=Daily Publish state=active`,
  같은 토큰·같은 dispatch 엔드포인트로 `ci.yml` 204 접수·run 생성 확인, `daily-publish.yml` 실전 dispatch 204 접수(run 51676436386) 후 즉시 취소해 부작용 없음 확인.

`trigger.log`에 `OK workflow_dispatch accepted (HTTP 204)`이 찍히면 정상 접수되고,
GitHub Actions의 Daily Publish 실행 목록에 새 run이 나타난다.

## 매일 17:30 KST 쇼츠 재실행 트리거 (오라클 2호기)

2026-12-29부터 GitHub cron(17:15)은 제거하고, 오라클 2호기 crontab이 매일 **17:30 KST 정각**
`/opt/koktip-trigger/shorts-retry.sh`를 실행해 `shorts-publish.yml`을 필요할 때만 딱 1번 `workflow_dispatch`한다(같은 토큰 `KOKTIP_GH_PAT`).

- 동작: `main`의 `data/shorts/state.json`·`data/shorts/runs/<오늘>/summary.json`을 읽어(부작용 없는 GET)
  1. 오늘 쇼츠가 모두 `uploaded`(summary `ok`)면 종료
  2. 품질·규칙·검수 실패(`failed`·`script_failed`·`audio_verify_failed` 등)가 있으면 종료 — 자동 재작업 금지
  3. 아침 실행이 `quota`(무료 한도 소진)로 멈췄거나 시도 없이 미처리면 1회 dispatch(`count=3`, `pending_days=2`, `retry=false`)
  4. 같은 날 이미 트리거한 이력(`/home/opc/koktip-trigger/shorts-retry.state`)이 있으면 중복 dispatch 금지
- 크론 (opc 사용자): `CRON_TZ=Asia/Seoul` · `30 17 * * * /opt/koktip-trigger/shorts-retry.sh >> /home/opc/koktip-trigger/shorts-retry.log 2>&1`
- 쇼츠 실행 시간대(17:20~17:55 KST)에는 오라클 자가 개선 루프(`/opt/auto-improver/run.sh`)가 건너뛰어 Gemini 무료 한도를 뺏지 않는다.

