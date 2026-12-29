# [SECTOR: autoimprove/loop] 자가 개선 1턴 실행 — 기준선 채점 → 작성 → 비평 → 최고점 갱신/원복 → 졸업·황금 포맷 승격.
from __future__ import annotations

from pathlib import Path

from . import ai, config, dispatch_sync, git_sync, golden, rubric, store
from .models import CandidateError, ScoreParseError, TransientError
from .sectors import all_sectors, get_sector


class Deps:
    """루프 실행 의존성 묶음(테스트에서는 ai_call·available·push를 바꿔 끼운다)."""

    def __init__(self, repo_root=None, state_dir=None, ai_call=None, available=None,
                 push=None, pull=None, log=None, transport=None, gh_pat=None):
        self.repo_root = Path(repo_root or config.repo_root())
        self.state_dir = Path(state_dir or config.state_dir())
        self.ai_call = ai_call or ai.call_provider
        self.available = list(available) if available is not None else ai.configured_providers()
        self.push = config.push_enabled() if push is None else bool(push)
        self.pull = self.push if pull is None else bool(pull)
        self.transport = (transport or config.transport()).strip().lower()
        self.gh_pat = config.gh_pat() if gh_pat is None else str(gh_pat or "")
        self.log = log or (lambda msg: None)

    def write_log(self, msg: str) -> None:
        try:
            store.log_line(self.state_dir, msg)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.log(msg)
        except Exception:  # noqa: BLE001
            pass


# ================================================================ 큐
def new_item_entry(sector: str, ref: dict) -> dict:
    now = store.now_kst_iso()
    return {
        "key": f"{sector}:{ref['id']}", "sector": sector, "id": ref["id"],
        "title": ref.get("title") or ref["id"], "ref": ref,
        "status": "pending", "turn": 0,
        "baseline_score": None, "baseline_critique": None,
        "best_score": None, "best_turn": 0, "best_critique": None,
        "feedback": [], "history": [],
        "graduated_at": None, "template_path": None,
        "last_error": None, "push_error": None, "updated_at": now,
    }


def build_queue(repo_root, state: dict) -> list:
    """3종 섹터의 항목을 모아 상태에 등록하고, 섹터를 번갈아 도는 순서(order)를 돌려준다."""
    sector_keys: dict = {}
    found = set()
    for mod in all_sectors():
        keys = []
        refs = mod.list_items(repo_root)
        for ref in refs:
            key = f"{mod.SECTOR}:{ref['id']}"
            if key in found:
                continue
            found.add(key)
            keys.append(key)
            entry = state["items"].get(key)
            if entry is None:
                state["items"][key] = new_item_entry(mod.SECTOR, ref)
            else:
                entry["ref"] = ref
                entry["title"] = ref.get("title") or entry.get("title")
        sector_keys[mod.SECTOR] = keys
    # 섹터 라운드로빈: blog → shorts → story → blog ...
    order = []
    lists = [list(sector_keys.get(s, [])) for s in ("blog_post", "shorts", "shorts_story")]
    while any(lists):
        for lst in lists:
            if lst:
                order.append(lst.pop(0))
    return order


def pick_next(state: dict, order: list, sector: str | None = None, item_id: str | None = None):
    if sector and item_id:
        key = f"{sector}:{item_id}"
        entry = state["items"].get(key)
        if entry and entry.get("status") != "graduated":
            return key
        return None
    if sector:
        for key in order:
            entry = state["items"].get(key) or {}
            if entry.get("sector") == sector and entry.get("status") != "graduated":
                return key
        return None
    if not order:
        return None
    last = state.get("last_item")
    start = 0
    if last in order:
        start = order.index(last) + 1
    n = len(order)
    for i in range(n):
        key = order[(start + i) % n]
        if (state["items"].get(key) or {}).get("status") != "graduated":
            return key
    return None


# ================================================================ LLM 호출(주입 가능)
def _call_deps(deps: Deps, primary: str, avoid: str, prompt: str, max_tokens: int):
    """primary 우선, 실패하면 avoid(반대 역할 AI)를 뺀 다른 프로바이더로 폴백."""
    order = [primary] + [p for p in deps.available if p != primary and p != avoid]
    errors = []
    for p in order:
        try:
            res = deps.ai_call(p, prompt, max_tokens) or {}
            txt = str(res.get("text") or "").strip()
            if txt:
                return p, res
            errors.append(f"{p}: 빈 응답")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{p}: {str(e)[:160]}")
    raise TransientError("무료 AI 호출 실패 — " + " | ".join(errors)[:500])


def _scored_critique(deps: Deps, label: str, cand_text: str, source_text: str, focus: str,
                     critic: str, avoid: str):
    """비평 호출 + 파싱(파싱 실패는 같은 프로바이더로 1회 재시도)."""
    prompt = rubric.build_critic_prompt(label, cand_text, source_text, focus)
    last_err = None
    for _attempt in range(2):
        used, res = _call_deps(deps, critic, avoid, prompt, config.CRITIC_MAX_TOKENS)
        try:
            crit = rubric.parse_critique(res.get("text") or "")
            return used, crit
        except ScoreParseError as e:
            last_err = e
            critic = used
    raise TransientError(f"비평 응답 파싱 실패: {str(last_err)[:200]}")


# ================================================================ 초기화 · 기준선
def ensure_initialized(deps: Deps, state: dict, key: str):
    entry = state["items"][key]
    sector, item_id = entry["sector"], entry["id"]
    mod = get_sector(sector)
    item = store.load_item_file(deps.state_dir, sector, item_id, "original.json")
    if item is None:
        item = mod.load_item(deps.repo_root, entry["ref"])
        store.save_item_file(deps.state_dir, sector, item_id, "original.json", item)
    if entry["status"] in ("active", "graduated"):
        return item

    # ── 0회전 기준선: 손대지 않은 원본을 비평 AI가 먼저 채점한다
    writer0, critic0 = ai.role_assignment(1, deps.available)
    baseline = mod.baseline_candidate(item)
    used, crit = _scored_critique(deps, config.SECTOR_LABELS.get(sector, sector),
                                  mod.candidate_text(baseline), mod.item_text(item),
                                  mod.critic_focus(), critic0, writer0)
    entry["baseline_score"] = crit.total
    entry["baseline_critique"] = crit.to_dict()
    entry["best_score"] = crit.total
    entry["best_turn"] = 0
    entry["best_critique"] = crit.to_dict()
    entry["status"] = "active"
    entry["updated_at"] = store.now_kst_iso()
    store.save_item_file(deps.state_dir, sector, item_id, "best.json", baseline)
    deps.write_log(f"BASELINE {key} score={crit.total} critic={used} "
                   f"{mod.status_line(baseline) if hasattr(mod, 'status_line') else ''}")
    return item


# ================================================================ 한 턴
def _save_turn_file(deps: Deps, entry: dict, record: dict, candidate=None, critique=None):
    name = f"turns/turn-{int(record.get('turn') or 0):02d}.json"
    store.save_item_file(deps.state_dir, entry["sector"], entry["id"], name,
                         {"record": record, "candidate": candidate, "critique": critique})


def _maybe_graduate(deps: Deps, state: dict, key: str, item: dict, entry: dict) -> bool:
    best = float(entry.get("best_score") or 0.0)
    if best >= config.TARGET_SCORE or int(entry.get("turn") or 0) >= config.MAX_TURNS:
        graduate(deps, state, key, item, entry)
        return True
    return False


def _writer_start(deps: Deps, entry: dict, best: dict) -> dict:
    """작성 AI의 출발 초안 — 직전 회전이 게이트/팩트로 반려됐으면 그 후보를 다시 쓰게 한다.

    매번 최고 본에서 처음부터 다시 쓰면 진전이 지워져 규칙을 왕복해 깸한다.
    반려 후보에서 '지적된 것만 고치고 나머지는 유지'하게 해 수렴을 돕는다.
    """
    hist = entry.get("history") or []
    if hist and not hist[-1].get("accepted") and hist[-1].get("reason") in ("gate_failed", "fact_damage"):
        t = hist[-1].get("turn")
        if t:
            data = store.load_item_file(deps.state_dir, entry["sector"], entry["id"],
                                        f"turns/turn-{int(t):02d}.json", None)
            cand = (data or {}).get("candidate") if isinstance(data, dict) else None
            if isinstance(cand, dict) and cand:
                return cand
    return best


def run_turn(deps: Deps, state: dict, key: str, item: dict, entry: dict) -> dict:
    sector, item_id = entry["sector"], entry["id"]
    mod = get_sector(sector)
    label = config.SECTOR_LABELS.get(sector, sector)
    turn = int(entry.get("turn") or 0) + 1
    writer, critic = ai.role_assignment(turn, deps.available)
    best = store.load_item_file(deps.state_dir, sector, item_id, "best.json") or mod.baseline_candidate(item)
    start = _writer_start(deps, entry, best)
    gblock = golden.prompt_block(sector, deps.repo_root)
    prompt = mod.writer_prompt(item, start, entry.get("feedback") or [], gblock, turn)

    # 1) 작성 AI 호출 (작성 AI ≠ 비평 AI)
    try:
        used_writer, wres = _call_deps(deps, writer, critic, prompt, config.WRITER_MAX_TOKENS)
    except TransientError as e:
        entry["last_error"] = str(e)[:400]
        return {"action": "error", "key": key, "turn": turn, "error": entry["last_error"]}

    record = {"turn": turn, "writer": used_writer, "critic": critic, "accepted": False,
              "reason": "", "score": None, "previous_best": entry.get("best_score"),
              "gate_violations": [], "fact_issues": [], "strengths": [], "improvements": [],
              "at": store.now_kst_iso()}

    # 2) 후보 해석
    try:
        cand = mod.parse_candidate(wres.get("text") or "", item)
    except CandidateError as e:
        record["reason"] = "parse_error"
        record["error"] = str(e)[:300]
        entry["turn"] = turn
        entry["feedback"] = [f"출력이 약속한 JSON 형식·스키마와 달랐다({str(e)[:120]}). 지정한 키만 가진 JSON 객체 하나만 출력하라."]
        entry["history"].append(record)
        entry["last_error"] = record["error"]
        entry["updated_at"] = store.now_kst_iso()
        _save_turn_file(deps, entry, record)
        deps.write_log(f"TURN {key} t{turn} {used_writer}→{critic} REJECT parse_error: {record['error'][:160]}")
        graduated = _maybe_graduate(deps, state, key, item, entry)
        return _turn_result(key, entry, record, graduated)

    # 3) 결정적 게이트(팩트 가드·형식·훅 점수)
    violations = mod.gate(cand, item)
    if violations:
        is_fact = any(str(v).startswith("팩트 훼손") or str(v).startswith("고정 요소") for v in violations)
        record.update({
            "reason": "fact_damage" if is_fact else "gate_failed",
            "gate_violations": [str(v)[:240] for v in violations[:12]],
            "candidate_summary": _safe_status(mod, cand),
        })
        entry["turn"] = turn
        # 직전 2회전에서 고쳤던 규칙을 다시 깨는 왕복을 막기 위해 이전 지적도 한 줄로 함께 넘긴다
        prev_notes = []
        for rec in (entry.get("history") or [])[-2:]:
            for p in (rec.get("gate_violations") or []) + (rec.get("improvements") or []):
                s = str(p)[:160]
                if s and s not in prev_notes and all(str(v)[:160] not in s for v in violations):
                    prev_notes.append(s)
        fb_lines = [str(v)[:240] for v in violations[:8]]
        if prev_notes:
            fb_lines.append("이전 회전에서 지적했던 것도 다시 깨지 말 것: " + " / ".join(prev_notes[:3]))
        fb_lines.append("위 항목을 모두 고쳐 다시 쓰라. 원본의 숫자·날짜·조건은 그대로 두고 문장만 다듬어라.")
        entry["feedback"] = fb_lines
        entry["history"].append(record)
        entry["last_error"] = " / ".join(record["gate_violations"])[:300]
        entry["updated_at"] = store.now_kst_iso()
        _save_turn_file(deps, entry, record, candidate=_json_safe(cand))
        deps.write_log(f"TURN {key} t{turn} {used_writer}→{critic} REVERT {record['reason']}: "
                       f"{'; '.join(record['gate_violations'][:2])[:200]}")
        graduated = _maybe_graduate(deps, state, key, item, entry)
        return _turn_result(key, entry, record, graduated)

    # 4) 비평 AI 채점 (작성 AI ≠ 비평 AI)
    try:
        used_critic, crit = _scored_critique(deps, label, mod.candidate_text(cand), mod.item_text(item),
                                             mod.critic_focus(), critic, used_writer)
    except TransientError as e:
        entry["last_error"] = str(e)[:400]
        return {"action": "error", "key": key, "turn": turn, "error": entry["last_error"]}

    record["critic"] = used_critic
    record["score"] = crit.total
    record["scores"] = dict(crit.scores)
    record["strengths"] = [str(x)[:200] for x in crit.strengths[:5]]
    record["improvements"] = [str(x)[:200] for x in crit.improvements[:5]]
    record["fact_issues"] = [str(x)[:200] for x in crit.fact_issues[:5]]
    record["candidate_summary"] = _safe_status(mod, cand)

    prev_best = float(entry.get("best_score") or 0.0)
    if crit.fact_issues:
        record["reason"] = "fact_damage"
        record["fact_issues_detail"] = record["fact_issues"]
        entry["feedback"] = (["비평 AI가 팩트 문제를 지적했다: " + " / ".join(record["fact_issues"][:3])]
                             + record["improvements"][:4])
        entry["turn"] = turn
        entry["history"].append(record)
        entry["last_error"] = ("팩트 지적: " + " / ".join(record["fact_issues"][:2]))[:300]
        entry["updated_at"] = store.now_kst_iso()
        _save_turn_file(deps, entry, record, candidate=_json_safe(cand), critique=crit.to_dict())
        deps.write_log(f"TURN {key} t{turn} {used_writer}→{used_critic} REVERT fact_damage(비평): "
                       f"{record['fact_issues'][0][:160]}")
        graduated = _maybe_graduate(deps, state, key, item, entry)
        return _turn_result(key, entry, record, graduated)

    if crit.total > prev_best:
        # 최고점 갱신 — 새 버전 채택
        record["accepted"] = True
        record["reason"] = "accepted"
        entry["best_score"] = crit.total
        entry["best_turn"] = turn
        entry["best_critique"] = crit.to_dict()
        entry["feedback"] = ([f"현재 최고 {crit.total}점. 더 올리려면:"] + record["improvements"][:4])
        store.save_item_file(deps.state_dir, sector, item_id, "best.json", _json_safe(cand))
        deps.write_log(f"TURN {key} t{turn} {used_writer}→{used_critic} ACCEPT score={crit.total} "
                       f"(prev {prev_best}) {record.get('candidate_summary', '')}")
    else:
        # 점수 하락/동점 — 즉시 원복(최고 버전 유지)
        record["accepted"] = False
        record["reason"] = "score_not_higher"
        entry["feedback"] = ([f"직전 후보는 {crit.total}점으로 현재 최고 {prev_best}점을 넘지 못해 원복했다."]
                             + record["improvements"][:4])
        deps.write_log(f"TURN {key} t{turn} {used_writer}→{used_critic} REVERT score={crit.total} <= best {prev_best}")

    entry["turn"] = turn
    entry["history"].append(record)
    entry["last_error"] = None
    entry["updated_at"] = store.now_kst_iso()
    _save_turn_file(deps, entry, record,
                    candidate=_json_safe(cand) if record["accepted"] else None,
                    critique=crit.to_dict())
    graduated = _maybe_graduate(deps, state, key, item, entry)
    return _turn_result(key, entry, record, graduated)


def _json_safe(cand: dict) -> dict:
    """내부 표시 키(_valid, _gate_errors)를 뺀 사본."""
    return {k: v for k, v in (cand or {}).items() if not str(k).startswith("_")}


def _safe_status(mod, cand: dict) -> str:
    try:
        fn = getattr(mod, "status_line", None)
        return str(fn(cand))[:200] if fn else ""
    except Exception:  # noqa: BLE001
        return ""


def _turn_result(key: str, entry: dict, record: dict, graduated: bool) -> dict:
    return {
        "action": "turn", "key": key, "sector": entry["sector"], "id": entry["id"],
        "turn": record.get("turn"), "writer": record.get("writer"), "critic": record.get("critic"),
        "score": record.get("score"), "previous_best": record.get("previous_best"),
        "best_score": entry.get("best_score"), "accepted": bool(record.get("accepted")),
        "reason": record.get("reason"), "gate_violations": (record.get("gate_violations") or [])[:5],
        "fact_issues": (record.get("fact_issues") or [])[:5],
        "baseline_score": entry.get("baseline_score"),
        "graduated": bool(graduated), "graduated_at": entry.get("graduated_at"),
        "template_path": entry.get("template_path"),
    }


# ================================================================ 동기화(dispatch 번들) — 오라클 2호기
def _pending_path(deps: Deps) -> Path:
    return deps.state_dir / "pending_sync.json"


def _collect_sync_files(repo_root, paths: list) -> dict:
    out = {}
    for rel in paths or []:
        rel = str(rel).replace("\\", "/")
        if not rel.startswith(dispatch_sync.ALLOWED_PREFIXES):
            continue
        p = Path(repo_root) / rel
        if p.is_file():
            out[rel] = p.read_text(encoding="utf-8")
    return out


def _save_pending_bundle(deps: Deps, files: dict, message: str) -> dict:
    """실패한 번들은 기존 pending과 합쳐 둔다(다음 틱에 이어서 재시도)."""
    old = store.read_json(_pending_path(deps), None)
    merged = dict((old or {}).get("files") or {}) if isinstance(old, dict) else {}
    merged.update(files or {})
    store.write_json(_pending_path(deps), {"files": merged, "message": message})
    return merged


def _try_dispatch(deps: Deps, files: dict, message: str) -> dict:
    payload = dispatch_sync.encode_bundle(files, message)
    res = dispatch_sync.dispatch_bundle(payload, token=deps.gh_pat)
    res.setdefault("chars", len(payload))
    return res


def _retry_pending_dispatch(deps: Deps, state: dict) -> dict:
    pend = store.read_json(_pending_path(deps), None)
    if not isinstance(pend, dict) or not pend.get("files"):
        state["pending_push"] = False
        return {"ok": True, "note": "pending 없음"}
    res = _try_dispatch(deps, pend["files"], str(pend.get("message") or "auto-improve sync (retry)"))
    if res.get("ok"):
        try:
            _pending_path(deps).unlink()
        except FileNotFoundError:
            pass
        git_sync.reset_paths(deps.repo_root)
        state["pending_push"] = False
    return res


# ================================================================ 졸업 · 황금 포맷 승격
def graduate(deps: Deps, state: dict, key: str, item: dict, entry: dict) -> dict:
    sector, item_id = entry["sector"], entry["id"]
    mod = get_sector(sector)
    best = store.load_item_file(deps.state_dir, sector, item_id, "best.json") or mod.baseline_candidate(item)
    now = store.now_kst_iso()
    meta = {
        "baseline_score": entry.get("baseline_score"), "best_score": entry.get("best_score"),
        "turns": int(entry.get("turn") or 0),
        "target_met": float(entry.get("best_score") or 0.0) >= config.TARGET_SCORE,
        "graduated_at": now,
    }
    bc = entry.get("best_critique") or {}
    template = mod.golden_template(best, item, meta, list(bc.get("strengths") or []),
                                   list(bc.get("improvements") or []))
    paths = list(mod.write_outputs(deps.repo_root, item, best, template, meta))
    tpl_path = golden.save_template(deps.repo_root, sector, template)
    paths += [
        tpl_path.relative_to(deps.repo_root).as_posix(),
        (Path(config.GOLDEN_DIR) / f"{sector}.md").as_posix(),
        golden.index_path(deps.repo_root).relative_to(deps.repo_root).as_posix(),
    ]
    entry["status"] = "graduated"
    entry["graduated_at"] = now
    entry["template_path"] = tpl_path.relative_to(deps.repo_root).as_posix()
    entry["updated_at"] = now

    push_info = None
    if deps.push:
        msg = (f"auto-improve({sector}): '{item_id}' 졸업 — {entry.get('baseline_score')}→"
               f"{entry.get('best_score')}점, {entry.get('turn')}회전, 황금 포맷 승격")
        if deps.transport == "dispatch":
            files = _collect_sync_files(deps.repo_root, paths)
            merged = _save_pending_bundle(deps, files, msg)
            push_info = _try_dispatch(deps, merged, msg)
            if push_info.get("ok"):
                try:
                    _pending_path(deps).unlink()
                except FileNotFoundError:
                    pass
                git_sync.reset_paths(deps.repo_root)
                state["pending_push"] = False
                entry["push_error"] = None
            else:
                state["pending_push"] = True
                entry["push_error"] = str(push_info.get("error") or "dispatch failed")[:300]
                deps.write_log(f"DISPATCH FAIL {key}: {entry['push_error']}")
        else:
            push_info = git_sync.commit_and_push(deps.repo_root, msg, paths)
            if push_info.get("ok"):
                state["pending_push"] = False
                entry["push_error"] = None
            else:
                state["pending_push"] = True
                entry["push_error"] = str(push_info.get("error") or "push failed")[:300]
                deps.write_log(f"PUSH FAIL {key}: {entry['push_error']}")
    deps.write_log(f"GRADUATE {key} score={entry.get('best_score')} turns={entry.get('turn')} "
                   f"target_met={meta['target_met']} template={entry['template_path']} push={push_info}")
    return {"template_path": entry["template_path"], "push": push_info}


# ================================================================ 1회 실행 (타이머 1틱)
def run_once(deps: Deps, sector: str | None = None, item_id: str | None = None, pull: bool = False) -> dict:
    state = store.load_state(deps.state_dir)
    if pull and deps.pull:
        pr = git_sync.repo_pull(deps.repo_root)
        deps.write_log(f"PULL {pr}")
    if state.get("pending_push") and deps.push:
        if deps.transport == "dispatch":
            pr = _retry_pending_dispatch(deps, state)
            deps.write_log(f"PENDING_DISPATCH {'ok' if pr.get('ok') else 'fail'} {pr}")
        else:
            pr = git_sync.push_pending(deps.repo_root)
            if pr.get("ok"):
                state["pending_push"] = False
                deps.write_log(f"PENDING_PUSH ok {pr}")
            else:
                deps.write_log(f"PENDING_PUSH fail {pr}")

    order = build_queue(deps.repo_root, state)
    key = pick_next(state, order, sector=sector, item_id=item_id)
    if not key:
        state["last_item"] = None
        store.save_state(state, deps.state_dir)
        res = {"action": "idle", "message": "개선할 항목이 없습니다(모두 졸업 또는 대상 없음)"}
        store.append_run_record(deps.state_dir, res)
        return res

    entry = state["items"][key]
    try:
        item = ensure_initialized(deps, state, key)
    except TransientError as e:
        entry["last_error"] = str(e)[:400]
        state["last_item"] = key
        store.save_state(state, deps.state_dir)
        res = {"action": "error", "key": key, "error": entry["last_error"]}
        deps.write_log(f"ERROR init {key}: {entry['last_error']}")
        store.append_run_record(deps.state_dir, res)
        return res

    # 기준선만으로 목표 달성한 경우 바로 졸업
    if float(entry.get("best_score") or 0.0) >= config.TARGET_SCORE or int(entry.get("turn") or 0) >= config.MAX_TURNS:
        graduate(deps, state, key, item, entry)
        state["last_item"] = key
        store.save_state(state, deps.state_dir)
        res = {"action": "graduated", "key": key, "sector": entry["sector"], "id": entry["id"],
               "turn": entry.get("turn"), "best_score": entry.get("best_score"),
               "baseline_score": entry.get("baseline_score"), "graduated": True}
        store.append_run_record(deps.state_dir, res)
        return res

    res = run_turn(deps, state, key, item, entry)
    state["last_item"] = key
    store.save_state(state, deps.state_dir)
    if res.get("action") == "error":
        deps.write_log(f"ERROR turn {key}: {res.get('error')}")
    store.append_run_record(deps.state_dir, res)
    return res


def run_item_to_graduation(deps: Deps, sector: str, item_id: str, max_iters: int = 12) -> dict:
    """수동 검증용: 한 항목을 졸업할 때까지(또는 max_iters) 연속으로 돌린다."""
    key = f"{sector}:{item_id}"
    last = None
    for _ in range(int(max_iters)):
        state = store.load_state(deps.state_dir)
        build_queue(deps.repo_root, state)   # 새 항목 등록 + 상태 갱신
        entry = state["items"].get(key)
        if not entry:
            return {"action": "not_found", "key": key}
        if entry.get("status") == "graduated":
            break
        last = run_once(deps, sector=sector, item_id=item_id)
        if last.get("action") == "error":
            break
        if last.get("graduated"):
            break
    state = store.load_state(deps.state_dir)
    entry = state["items"].get(key) or {}
    return {"action": "done", "key": key, "status": entry.get("status"),
            "turn": entry.get("turn"), "baseline_score": entry.get("baseline_score"),
            "best_score": entry.get("best_score"), "graduated_at": entry.get("graduated_at"),
            "template_path": entry.get("template_path"), "last": last,
            "history": entry.get("history") or []}
