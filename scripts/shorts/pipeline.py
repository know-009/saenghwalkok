#!/usr/bin/env python3
"""생활콕 → 생콕(@saengkok) 쇼츠 무인 자동 파이프라인 오케스트레이터.

흐름(글 1편당):
  1) 당일 발행 리포트에서 글 선택(이미 업로드·당일 실패분 제외, 최대 1~2편)
  2) 대본 생성 — 무료 LLM 체인(writers/llm.py) → JSON 검증 → 아웃트로(구독·좋아요) 컷은 코드가 항상 덧붙임
  3) 무료 Gemini TTS(Zephyr, 1.0배속, 통짜 1회) — 429 면 flash-lite 폴백
  3-1) auto-editor 로 문장 사이 긴 무음만 컷(margin 0.12s·-38dB, 미설치·실패 시 원본 유지) — Whisper·컷 분할 전
  4) 무료 Groq Whisper 전사 → 생략 0%·유사도 검증 → 컷 분할 + 끝 0.15초 무음(≤ -40dBFS) 체크 + atempo=1.20
     (실패 시 Whisper 재전사 1회 → TTS 재생성 최대 2회 시도, 그래도 실패하면 업로드 중단)
  5) 1080×1920 검은 배경 템플릿으로 조립 → mp4
  6) YouTube 생콕 채널에 업로드(성공 ID 는 data/shorts/state.json 에 기록 → 중복 방지)

사용:
  python scripts/shorts/pipeline.py --count 3
  python scripts/shorts/pipeline.py --date 2026-12-27 --dry-run --slug hometown-love-donation-2026-guide
  python scripts/shorts/pipeline.py --pending-days 7 --retry --count 6   # 수동 일괄 재생성(사용자 피드백 뒤에만)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

_THIS = Path(__file__).resolve().parent
if str(_THIS) not in sys.path:
    sys.path.insert(0, str(_THIS))
if str(_THIS.parent) not in sys.path:
    sys.path.insert(0, str(_THIS.parent))

try:
    from . import config, posts, render, script_gen, silence, state as shorts_state, tts, verify, whisper, youtube
except ImportError:  # 스크립트로 직접 실행할 때
    import config  # type: ignore[no-redef]
    import posts  # type: ignore[no-redef]
    import render  # type: ignore[no-redef]
    import script_gen  # type: ignore[no-redef]
    import silence  # type: ignore[no-redef]
    import state as shorts_state  # type: ignore[no-redef]
    import tts  # type: ignore[no-redef]
    import verify  # type: ignore[no-redef]
    import whisper  # type: ignore[no-redef]
    import youtube  # type: ignore[no-redef]

KST = timezone(timedelta(hours=config.KST_TZ_OFFSET_HOURS))


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _align_brief(align: dict) -> dict:
    keys = ("similarity", "similarity_min", "coverage", "precision", "omitted_count", "omitted_chars",
            "omitted_rate", "substituted_expected_chars", "extra_count", "substituted_count",
            "pass_omission_zero", "pass_similarity", "pass", "expected_chars", "got_chars", "whisper_raw")
    brief = {k: align.get(k) for k in keys}
    brief["cuts_found"] = sum(1 for c in align.get("cuts", []) if c.get("found_in_transcript"))
    brief["cuts_total"] = len(align.get("cuts", []))
    return brief


def _whisper_alt_options(hint: str) -> list[tuple[tuple[str, ...], str]]:
    """첫 전사 정렬이 어긋났을 때 다시 볼 전사 조건 — 차순위 모델(같은 힌트), 힌트 없이(전체 모델)."""
    opts: list[tuple[tuple[str, ...], str]] = []
    if len(config.WHISPER_MODELS) > 1:
        opts.append((tuple(config.WHISPER_MODELS[1:]), hint))
    opts.append((tuple(config.WHISPER_MODELS), ""))
    return opts


def _is_youtube_quota_error(msg: str) -> bool:
    """YouTube Data API 무료 쿼터(10,000 units/일 ≈ 6편) 소진 응답인지."""
    low = str(msg or "").lower()
    return any(k in low for k in ("quotaexceeded", "uploadlimitexceeded", "dailylimitexceeded", "quota exceeded"))


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 글 1편 처리
def _reusable_wavs(work: Path, tts_sha: str) -> tuple[list[Path], str]:
    """--resume 시 재사용할 TTS wav 목록과 이유를 돌려준다.

    tts_source.json 에 적힌 대본 해시와 지금 대본이 다르면(대본이 새로 생성돼 덮어쓴 경우) 재사용하지 않는다.
    (실사고 2026-12-27: 재실행이 script.json 만 덮어써 기존 wav 와 짝이 맞지 않았음)
    """
    wavs = sorted(work.glob("full_1.0x_try*.wav"))[: config.AUDIO_ATTEMPTS]
    if not wavs:
        return [], "none"
    src_file = work / "tts_source.json"
    if src_file.is_file():
        try:
            src = json.loads(src_file.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            src = {}
        if src.get("tts_hash") and src["tts_hash"] != tts_sha:
            return [], "hash_mismatch"
    return wavs, "ok"


def _load_resumed_script(work: Path) -> dict | None:
    p = work / "script.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("cuts") else None
    except Exception:  # noqa: BLE001
        return None


def _load_improved_script(root: Path, date: str, slug: str, post: dict, comment_style_index: int = 0) -> dict | None:
    """자가 개선 루프가 승격한 대본(drafts/improved/shorts/<date>-<slug>.json)이 있으면 검증 후 재사용한다."""
    p = Path(root) / "drafts" / "improved" / "shorts" / f"{date}-{slug}.json"
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict):
        return None
    try:
        script, errors = script_gen.validate_script(raw, post, comment_style_index=comment_style_index)
    except Exception:  # noqa: BLE001
        return None
    if script is None or errors:
        return None
    meta = raw.get("_meta") if isinstance(raw.get("_meta"), dict) else {}
    meta = dict(meta)
    meta["improved"] = True
    script["_meta"] = meta
    return script


def process_post(plan: dict, *, state: dict, root: Path = config.ROOT, dry_run: bool = False,
                 skip_upload: bool = False, work_root: str | Path | None = None,
                 comment_style_index: int = 0, max_tts: int = config.TTS_DAILY_SOFT_CAP,
                 resume: bool = False, log=print) -> dict:
    date, section, slug = plan["date"], plan["section"], plan["slug"]
    tts_day = posts.quota_day_kst()     # 무료 TTS 한도 창(17:00 KST 리셋) 기준 — 달력 날짜가 아니라 17:00 에 시작하는 창으로 센다
    work = Path(work_root or config.WORK_DIR) / date / slug
    work.mkdir(parents=True, exist_ok=True)
    result: dict = {"date": date, "slug": slug, "section": section, "status": "failed", "started_at": now_iso()}

    try:
        post = posts.load_post(root, section, slug)
    except Exception as e:  # noqa: BLE001
        result.update(error=f"post_load: {type(e).__name__}: {e}"[:300])
        shorts_state.record_failure(state, date, slug, "post_load_failed", {"at": now_iso(), "error": result["error"]})
        return result
    result.update(title=post["title"], post_url=post["url"])

    # 1) 대본 (--resume: 같은 작업 폴더에 이미 만든 script.json 이 있으면 LLM 을 다시 부르지 않는다)
    resumed_script = _load_resumed_script(work) if resume else None
    try:
        if resumed_script is not None:
            script, smeta = resumed_script, dict(resumed_script.get("_meta") or {})
            script.setdefault("_meta", smeta)
            if "comment_text" not in script:
                c = script_gen.comments.build_comment(post, script, comment_style_index)
                script["comment"] = c
                script["comment_text"] = c["text"]
                script["comment_style"] = c["style"]
            log(f"[pipeline] {slug}: 기존 대본 재사용 ({len(script['cuts'])}컷)")
        else:
            improved = _load_improved_script(root, date, slug, post, comment_style_index)
            if improved is not None:
                script, smeta = improved, dict(improved.get("_meta") or {})
                script.setdefault("_meta", smeta)
                log(f"[pipeline] {slug}: 자가 개선 황금 대본 재사용 ({len(script['cuts'])}컷)")
            else:
                script, smeta = script_gen.generate_script(post, comment_style_index=comment_style_index, log=log)
    except Exception as e:  # noqa: BLE001
        # 대본 게이트는 통과할 때까지 최대 LLM_ATTEMPTS(5)회 재시도 후 실패(429 한도는 즉시 중단)
        # — 실패 사유는 summary.json 에 구체적으로 남기고 자동 재시도는 하지 않는다(--retry 수동만)
        result.update(error=f"script: {type(e).__name__}: {e}"[:1000])
        shorts_state.record_failure(state, date, slug, "script_failed", {"at": now_iso(), "error": result["error"]})
        return result
    _write_json(work / "script.json", script)
    result["script"] = {"cuts": len(script["cuts"]), "title": script["youtube_title"], "llm": smeta,
                        "hook": script.get("hook_check")}
    result["comment"] = {"style": script.get("comment_style"), "text": script.get("comment_text")}

    tts_texts = [c["tts_text"] for c in script["cuts"]]
    # TTS 에는 컷을 공식 인라인 쉼 태그 `<long pause>` 로 이은 발화문 1개를 보낸다
    # (예전 `\n...\n` 점줄·긴 페르소나 style 이 앞부분 누락·문장 창작을 일으켰다).
    tts_full_text = tts.build_tts_text(tts_texts)
    # Whisper 힌트는 아라비아 숫자 원문(tts_hint)으로 준다 — 힌트까지 한글 수사로 주면 Whisper 가
    # "16자리"를 "열여섯자리"처럼 고유어 수사로 바꿔 전사해 대본과 어긋날 수 있다.
    hint = " ".join(str(c.get("tts_hint") or c["tts_text"]) for c in script["cuts"])
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # 2) TTS → Whisper 검수 → 컷 분할·잘림 검수 (최대 AUDIO_ATTEMPTS 회)
    #    --resume 이고 작업 폴더에 이미 만든 TTS wav 가 있으면 TTS 를 다시 호출하지 않고 그 오디오로 검수한다.
    tts_sha = hashlib.sha256(tts_full_text.encode("utf-8")).hexdigest()[:16]
    reused_wavs: list[Path] = []
    if resume:
        reused_wavs, reuse_reason = _reusable_wavs(work, tts_sha)
        if reuse_reason == "hash_mismatch":
            log(f"[pipeline] {slug}: 기존 TTS 오디오는 다른 대본용(해시 불일치) → 재사용 안 함")
        elif reused_wavs:
            log(f"[pipeline] {slug}: 기존 TTS 오디오 {len(reused_wavs)}개 재사용 (새 TTS 호출 0회)")
    attempts: list[dict] = []
    chosen: dict | None = None
    for attempt in range(1, config.AUDIO_ATTEMPTS + 1):
        reused = reused_wavs[attempt - 1] if attempt <= len(reused_wavs) else None
        if reused is not None:
            wav = reused
            tinfo = {"model": "reused", "elapsed": 0, "duration": tts.probe_duration(wav)}
        else:
            wav = work / f"full_1.0x_try{attempt}.wav"
            try:
                tinfo = tts.synthesize(tts_full_text, work_dir=work / "tts_raw", out_wav=wav, state=state, date=tts_day,
                                       soft_cap=max_tts, log=log)
            except tts.TTSQuotaError as e:
                result.update(status="quota", error=str(e)[:300])
                shorts_state.record_failure(state, date, slug, "tts_quota", {"at": now_iso(), "error": result["error"]})
                return result
            _write_json(work / "tts_source.json", {"tts_hash": tts_sha, "wav": wav.name, "model": tinfo.get("model")})
        att: dict = {"attempt": attempt, "tts_model": tinfo["model"], "tts_elapsed": tinfo.get("elapsed"),
                     "wav_duration": tinfo.get("duration")}
        # TTS 1.0x 문장 사이 긴 무음만 정밀 제거(auto-editor) — Whisper 타이밍 추출·split_cuts 전에
        # 적용해야 전사 시각·자막 싱크가 모두 다듬어진 오디오 기준으로 맞는다.
        # 미설치·실패 시 원본 wav 그대로 사용(경고만 남김).
        wav_sync = wav
        if config.SILENCE_TRIM:
            trim = silence.trim_silence(wav, work / "trimmed" / f"full_1.0x_try{attempt}.wav", log=log)
            att["trim"] = {k: trim.get(k) for k in ("applied", "before_sec", "after_sec", "removed_sec", "reason")}
            if trim.get("applied") and trim.get("output"):
                wav_sync = Path(trim["output"])
        try:
            wres = whisper.transcribe_best(wav_sync, prompt=hint, log=log)
            align = verify.alignment_check(tts_texts, wres["text"])
            if not align["pass"]:
                # Whisper 전사 흔들림(힌트에 이끌린 환각·오전사)일 수 있으니 다른 조건으로 다시 전사해 본다:
                # ① 차순위 모델(같은 힌트) → ② 힌트 없이. 정렬 검사 자체는 그대로 엄격하게 본다.
                # (실측 2026-12-29: whisper-large-v3+힌트가 "생활정보 확인하고 전화 주세요"로 환각 → turbo+힌트는 100% 일치)
                for alt_models, alt_prompt in _whisper_alt_options(hint):
                    try:
                        wres2 = whisper.transcribe_best(wav_sync, prompt=alt_prompt, models=alt_models, log=log)
                    except whisper.WhisperError as e2:
                        log(f"[pipeline] 보조 전사 실패: {str(e2)[:160]}")
                        continue
                    align2 = verify.alignment_check(tts_texts, wres2["text"])
                    if align2["pass"] or align2["similarity"] > align["similarity"]:
                        wres, align = wres2, align2
                    if align["pass"]:
                        break
        except whisper.WhisperError as e:
            att["failure"] = "whisper: " + str(e)[:200]
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} whisper 실패: {str(e)[:200]}")
            continue
        _write_json(work / f"whisper_try{attempt}.json", wres)
        att["whisper_model"] = wres["model"]
        att["alignment"] = _align_brief(align)
        if not align["pass"]:
            att["failure"] = "alignment"
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} 생략 검수 실패: sim={align['similarity']} "
                f"omitted={align['omitted_chars']} cuts={att['alignment']['cuts_found']}/{att['alignment']['cuts_total']}")
            continue
        try:
            meta, cut_report = verify.split_cuts(wav_sync, wres, script["cuts"], audio_dir, log=log)
        except verify.VerifyError as e:
            att["failure"] = "split: " + str(e)[:200]
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} 컷 분할 실패: {str(e)[:200]}")
            continue
        _write_json(work / f"cut_verify_try{attempt}.json", cut_report)
        att["cuts"] = [{"id": c["id"], "dur": c["dur_1.2x"], "tail_db": c["tail_0.15s_rms_dbfs"],
                        "head_db": c["head_0.15s_rms_dbfs"], "decay_db": c.get("last_30ms_speech_dbfs"),
                        "pass": c.get("pass", c["tail_pass"] and c["head_pass"])}
                       for c in cut_report["cut_checks"]]
        if not cut_report["all_pass"]:
            att["failure"] = "tail_clip"
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} 끝음절 잘림 검수 실패")
            continue
        attempts.append(att)
        chosen = {"meta": meta, "cut_report": cut_report, "tts_model": tinfo["model"],
                  "whisper_model": wres["model"], "alignment": _align_brief(align), "trim": att.get("trim")}
        break

    result["attempts"] = attempts
    if chosen is None:
        result.update(error="audio_verify_failed")
        shorts_state.record_failure(state, date, slug, "audio_verify_failed",
                                    {"at": now_iso(), "attempts": [a.get("failure") for a in attempts]})
        log(f"[pipeline] {slug}: 음성 검수 실패 — 업로드 중단")
        return result

    _write_json(work / "tts_meta.json", chosen["meta"])
    _write_json(work / "verify_report.json", {"alignment": chosen["alignment"], "audio": chosen["cut_report"]})
    result["verify"] = {"alignment": chosen["alignment"], "audio_models": {
        "tts": chosen["tts_model"], "whisper": chosen["whisper_model"]}, "silence_trim": chosen.get("trim")}

    # 3) 영상 조립
    out_mp4 = work / f"{slug}_shorts.mp4"
    try:
        rinfo = render.render_video(script, chosen["meta"], post, out_mp4, work, log=log)
    except Exception as e:  # noqa: BLE001
        result.update(error=f"render: {type(e).__name__}: {e}"[:400])
        shorts_state.record_failure(state, date, slug, "render_failed", {"at": now_iso(), "error": result["error"]})
        return result
    result["video"] = {"mp4": rinfo["mp4"], "duration": rinfo["duration"], "bytes": rinfo["bytes"],
                       "width": rinfo["width"], "height": rinfo["height"], "frames": rinfo["frames"]}
    log(f"[pipeline] {slug}: 영상 완성 {rinfo['duration']}s {rinfo['bytes']}B {rinfo['width']}x{rinfo['height']}")

    # 4) 업로드 메타
    title = script_gen.finalize_title(script["youtube_title"], post)
    description = script_gen.build_description(script, post)
    tags = script_gen.build_tags(script)
    comment_text = str(script.get("comment_text") or "")
    _write_json(work / "youtube_meta.json", {"title": title, "description": description, "tags": tags,
                                              "comment_style": script.get("comment_style"),
                                              "comment_text": comment_text})
    result["youtube"] = {"title": title, "tags": tags}

    if dry_run or skip_upload:
        result.update(status="rendered")
        log(f"[pipeline] {slug}: dry-run → 업로드 생략 ({title})")
        return result

    # 5) 업로드
    try:
        token = youtube.get_access_token()["access_token"]
        up = youtube.upload_video(out_mp4, title=title, description=description, tags=tags, access_token=token)
        log(f"[pipeline] {slug}: 업로드 완료 {up['video_id']} -> {up['url']}")
        item = youtube.wait_processed(up["video_id"], token, timeout=120)
        summary = youtube.summarize_video(item)
    except youtube.YouTubeError as e:
        if _is_youtube_quota_error(str(e)):
            result.update(status="quota", error=f"youtube: {str(e)[:400]}")
            shorts_state.record_failure(state, date, slug, "youtube_quota", {"at": now_iso(), "error": result["error"]})
            log(f"[pipeline] {slug}: YouTube 무료 쿼터 소진 — 남은 글은 다음 17:30 오라클 재시도로 넘깁니다.")
            return result
        result.update(error=f"youtube: {str(e)[:400]}")
        shorts_state.record_failure(state, date, slug, "upload_failed", {"at": now_iso(), "error": result["error"]})
        return result

    # 5-1) 첫 고정 댓글 — 스코프(youtube.force-ssl)가 있어야 게시된다. 없으면 상태만 남긴다.
    comment_status, comment_id = "not_attempted", None
    if comment_text and item is not None:
        try:
            cres = youtube.post_comment(up["video_id"], comment_text, token)
            comment_id = cres.get("id")
            comment_status = "posted"
            log(f"[pipeline] {slug}: 첫 댓글 게시 완료 {comment_id}")
        except youtube.YouTubeError as e:
            low = str(e).lower()
            if "403" in low or "insufficient" in low or "scope" in low:
                comment_status = "scope_required"
                log(f"[pipeline] {slug}: 댓글 게시는 OAuth 스코프 추가 필요(설명란에는 반영됨)")
            else:
                comment_status = "failed"
                log(f"[pipeline] {slug}: 댓글 게시 실패 {str(e)[:160]}")

    shorts_state.record_upload(state, date, slug, {
        "video_id": up["video_id"], "url": up["url"], "title": title,
        "privacy": summary.get("privacy") or up.get("privacy"),
        "upload_status": summary.get("upload_status"), "duration": summary.get("duration"),
        "uploaded_at": now_iso(), "bytes": up.get("bytes"), "post_url": post["url"],
        "tts_model": chosen["tts_model"], "whisper_model": chosen["whisper_model"],
        "comment_text": comment_text, "comment_style": script.get("comment_style"),
        "comment_status": comment_status, "comment_id": comment_id,
    })
    result["comment"].update({"status": comment_status, "comment_id": comment_id})
    result.update(status="uploaded", video_id=up["video_id"], video_url=up["url"], upload_status=summary.get("upload_status"))
    return result


# ---------------------------------------------------------------- 실행
def _window_dates(date: str | None, pending_days: int) -> list[str]:
    """처리할 날짜 목록(최신순). pending_days>=2 면 date(기본 오늘)부터 거꾸로 N일 — 쇼츠 시작일 이전은 제외."""
    if pending_days and int(pending_days) > 0:
        return posts.pending_dates(date, int(pending_days)) or [date or posts.today_kst()]
    return [date or posts.today_kst()]


def pending_plans(root: str | Path | None = None, *, date: str | None = None, count: int = 1,
                  pending_days: int = 0, force: bool = False, retry: bool = False, slug: str | None = None,
                  slugs: list[str] | None = None) -> dict:
    """처리 없이 지금 선택될 글 목록만 돌려준다(빠른 건너뛰기 확인용 — 네트워크 호출 0)."""
    root = Path(root or config.ROOT)
    dates = _window_dates(date, pending_days)
    state = shorts_state.load_state(root / "data" / "shorts" / "state.json")
    plans = posts.collect_pending(root, dates, count, state, force=force, retry=retry, slug=slug, slugs=slugs)
    return {"dates": dates, "pending": len(plans),
            "plans": [{"date": p["date"], "section": p["section"], "slug": p["slug"], "title": p["title"]}
                      for p in plans]}


def run(root: str | Path | None = None, *, date: str | None = None, count: int = 1, dry_run: bool = False,
        skip_upload: bool = False, force: bool = False, retry: bool = False, slug: str | None = None,
        slugs: list[str] | None = None, work_root: str | Path | None = None,
        max_tts: int = config.TTS_DAILY_SOFT_CAP, resume: bool = False, pending_days: int = 0,
        log=print) -> dict:
    root = Path(root or config.ROOT)
    dates = _window_dates(date, pending_days)
    state_path = root / "data" / "shorts" / "state.json"
    state = shorts_state.load_state(state_path)
    count = max(1, int(count))   # 무료 TTS 한도 보호는 tts 소프트 상한(max_tts)이 이미 막는다

    report: dict = {"date": dates[0], "dates": dates, "started_at": now_iso(), "count_requested": count,
                    "selected": [], "results": []}
    plans = posts.collect_pending(root, dates, count, state, force=force, retry=retry, slug=slug, slugs=slugs)
    report["selected"] = [p["slug"] for p in plans]
    if not plans:
        report["status"] = "no_posts"
        report["finished_at"] = now_iso()
        _write_json(root / "data" / "shorts" / "runs" / dates[0] / "summary.json", report)
        log(f"[pipeline] {', '.join(dates)}: 쇼츠로 만들 새 글이 없습니다.")
        return report

    style_base = len(state.get("uploads") or {})
    for i, plan in enumerate(plans):
        res = process_post(plan, state=state, root=root, dry_run=dry_run, skip_upload=skip_upload,
                           work_root=work_root, comment_style_index=style_base + i, max_tts=max_tts,
                           resume=resume, log=log)
        report["results"].append(res)
        shorts_state.prune_tts_calls(state)
        shorts_state.save_state(state, state_path)
        _write_json(root / "data" / "shorts" / "runs" / plan["date"] / f"{plan['slug']}.json", res)
        if res["status"] == "quota":
            log("[pipeline] 무료 한도(TTS·YouTube) 소진 — 남은 글은 다음 17:30 오라클 재시도에서 이어서 처리합니다.")
            break

    statuses = [r["status"] for r in report["results"]]
    if all(s in ("uploaded", "rendered") for s in statuses):
        report["status"] = "ok"
    elif any(s in ("uploaded", "rendered") for s in statuses):
        report["status"] = "partial"
    else:
        report["status"] = "quota" if "quota" in statuses else "failed"
    report["finished_at"] = now_iso()
    _write_json(root / "data" / "shorts" / "runs" / dates[0] / "summary.json", report)
    return report


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="생활콕 → 생콕 쇼츠 무인 자동 파이프라인")
    ap.add_argument("--date", default="", help="대상 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--count", type=int, default=1, help="최대 편수(기본 1, 한도 보호는 TTS 소프트 상한·쿼터 중단이 맡는다)")
    ap.add_argument("--pending-days", type=int, default=0,
                    help="오늘(또는 --date) 포함 최근 N일을 최신순으로 훑어 미처리·밀린 글을 이어서 처리 (0=지정 날짜만)")
    ap.add_argument("--slug", default="", help="특정 슬러그만 처리")
    ap.add_argument("--slugs", default="", help="쉼표로 구분한 여러 슬러그(지정한 순서대로 처리)")
    ap.add_argument("--dry-run", action="store_true", help="대본·영상·검수까지만(업로드 안 함)")
    ap.add_argument("--skip-upload", action="store_true", help="업로드 단계 생략")
    ap.add_argument("--force", action="store_true", help="이미 업로드한 글이어도 다시 처리")
    ap.add_argument("--retry", action="store_true", help="이전에 실패한 글도 다시 시도(수동 전용 — 자동 트리거는 쓰지 않는다; 한도 소진 quota 실패는 이 플래그 없이도 다음 창에서 재시도)")
    ap.add_argument("--work-root", default="", help="작업물 출력 폴더(기본 shorts_work)")
    ap.add_argument("--max-tts", type=int, default=config.TTS_DAILY_SOFT_CAP,
                    help=f"오늘 TTS 호출 총 상한(기본 {config.TTS_DAILY_SOFT_CAP}, 무료 한도 보호)")
    ap.add_argument("--resume", action="store_true",
                    help="작업 폴더의 기존 script.json·TTS wav 를 재사용(새 LLM·TTS 호출 없이 검수·렌더·업로드만)")
    ap.add_argument("--check-only", action="store_true",
                    help="처리 없이 지금 선택될 미처리 글 개수·목록만 출력(빠른 건너뛰기용)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    t0 = time.time()
    slugs = [s.strip() for s in args.slugs.split(",") if s.strip()] or None
    if args.check_only:
        chk = pending_plans(date=args.date or None, count=args.count, pending_days=args.pending_days,
                            force=args.force, retry=args.retry, slug=args.slug or None, slugs=slugs)
        print("SHORTS_PENDING " + json.dumps(chk, ensure_ascii=False))
        return 0
    report = run(
        date=args.date or None, count=args.count, dry_run=args.dry_run, skip_upload=args.skip_upload,
        force=args.force, retry=args.retry, slug=args.slug or None, slugs=slugs,
        work_root=args.work_root or None, max_tts=args.max_tts, resume=args.resume,
        pending_days=args.pending_days,
    )
    summary = {
        "date": report["date"], "dates": report.get("dates"), "status": report["status"],
        "selected": report["selected"], "elapsed_s": round(time.time() - t0, 1),
        "results": [{k: r.get(k) for k in ("date", "slug", "status", "video_id", "video_url", "error")}
                    for r in report["results"]],
    }
    print("SHORTS_RESULT " + json.dumps(summary, ensure_ascii=False))
    # 무료 한도 소진(quota)은 17:30 KST 오라클 재실행 트리거가 이어서 처리하므로 정상 종료로 본다.
    # 검수·업로드·대본 게이트 등 한도가 아닌 실패는 자동 재시도하지 않고 exit 1 로 드러낸다.
    blocking = [r for r in report["results"] if r.get("status") not in ("uploaded", "rendered", "quota")]
    if report["status"] in ("ok", "no_posts") or not blocking:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
