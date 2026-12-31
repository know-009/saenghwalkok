#!/usr/bin/env python3
"""생활콕 → 생콕(@saengkok) 쇼츠 무인 자동 파이프라인 오케스트레이터.

흐름(글 1편당):
  1) 당일 발행 리포트에서 글 선택(이미 업로드·당일 실패분 제외, 최대 1~2편)
  2) 대본 생성 — 무료 LLM 체인(writers/llm.py) → JSON 검증 → 아웃트로(구독·좋아요) 컷은 코드가 항상 덧붙임
  3) 무료 Gemini TTS(Zephyr, 1.0배속, 단일 part 1회, ` <long pause> `) — 429 면 flash-lite 폴백
     (편 내 모델 혼용 금지. TTS 결함 확정 컷 1개만 단독 재합성·스플라이스, 2컷 이상이면 편 전체 1회 재생성)
     auto-editor 선행 무음컷은 기본 꺼짐(SILENCE_TRIM=False)
  4) 무료 Groq Whisper 전사(prompt 없음, turbo→v3) → 새 정렬 게이트(coverage·precision·컷별 유사도·
     숫자/극성어/locked exact·말속도·태그) → 컷 분할(±0.6s·decay 이중판정·뒤쪽 연장) + atempo=1.20
     (실패 시 게이트 단계마다 원인별 분기 — Whisper 재전사는 TTS 0회)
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
    from . import config, kakao, posts, render, result_first, script_gen, silence, speech, state as shorts_state, tts, verify, whisper, youtube
except ImportError:  # 스크립트로 직접 실행할 때
    import config  # type: ignore[no-redef]
    import kakao  # type: ignore[no-redef]
    import posts  # type: ignore[no-redef]
    import render  # type: ignore[no-redef]
    import result_first  # type: ignore[no-redef]
    import script_gen  # type: ignore[no-redef]
    import silence  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]
    import state as shorts_state  # type: ignore[no-redef]
    import tts  # type: ignore[no-redef]
    import verify  # type: ignore[no-redef]
    import whisper  # type: ignore[no-redef]
    import youtube  # type: ignore[no-redef]

KST = timezone(timedelta(hours=config.KST_TZ_OFFSET_HOURS))


def _is_kakao() -> bool:
    """카톡 대화형 2인 템플릿으로 처리할지 — config.SHORTS_TEMPLATE 로 고른다(롤백용 보존)."""
    return str(getattr(config, "SHORTS_TEMPLATE", "classic")).strip().lower() == "kakao"


def _is_result_first() -> bool:
    """기본 템플릿(결과 우선 카드형 · 2026-12-31 근 님 승인)으로 처리할지 — config.SHORTS_TEMPLATE 로 고른다."""
    return str(getattr(config, "SHORTS_TEMPLATE", "classic")).strip().lower() == "result_first"


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _align_brief(align: dict) -> dict:
    keys = ("similarity", "similarity_min", "coverage", "precision", "omitted_count", "omitted_chars",
            "omitted_rate", "substituted_expected_chars", "extra_count", "substituted_count",
            "pass_omission_zero", "pass_similarity", "pass", "expected_chars", "got_chars", "whisper_raw",
            "min_cut_sim", "cut_sims", "nums_ok", "polarity_ok", "locked_ok", "locked_missing",
            "sec_per_char", "dur_ok", "tag_leak", "warnings", "fail_reasons", "expected_numbers",
            "got_numbers", "expected_polarity", "got_polarity")
    brief = {k: align.get(k) for k in keys}
    brief["cuts_found"] = sum(1 for c in align.get("cuts", []) if c.get("found_in_transcript"))
    brief["cuts_total"] = len(align.get("cuts", []))
    return brief


def _reusable_wavs(work: Path, tts_full_text: str) -> tuple[list[Path], str, dict]:
    """--resume 시 재사용할 TTS wav 목록·이유·소스 메타를 돌려준다.

    캐시 키 = sha256(speech_text + speech_ver + model + voice + pause_mode).
    tts_source.json 에 적힌 캐시 키와 지금 대본의 키가 다르면(대본·모델·버전이 바뀐 경우) 재사용하지 않는다.
    (실사고 2026-12-27: 재실행이 script.json 만 덮어써 기존 wav 와 짝이 맞지 않았음)
    """
    wavs = sorted(work.glob("full_1.0x_try*.wav"))[: config.AUDIO_ATTEMPTS]
    src: dict = {}
    if not wavs:
        return [], "none", src
    src_file = work / "tts_source.json"
    if src_file.is_file():
        try:
            src = json.loads(src_file.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            src = {}
        if not isinstance(src, dict):
            src = {}
        if src.get("tts_key") and src.get("model"):
            expected = tts.cache_key(tts_full_text, str(src["model"]))
            if src["tts_key"] != expected:
                return [], "hash_mismatch", src
        elif src.get("tts_hash"):
            legacy = hashlib.sha256(tts_full_text.encode("utf-8")).hexdigest()[:16]
            if src["tts_hash"] != legacy:
                return [], "hash_mismatch", src
    return wavs, "ok", src


def _is_youtube_quota_error(msg: str) -> bool:
    """YouTube Data API 무료 쿼터(10,000 units/일 ≈ 6편) 소진 응답인지."""
    low = str(msg or "").lower()
    return any(k in low for k in ("quotaexceeded", "uploadlimitexceeded", "dailylimitexceeded", "quota exceeded"))


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 글 1편 처리
def _load_resumed_script(work: Path) -> dict | None:
    p = work / "script.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict):
        return None
    if data.get("template") == "result_first" and data.get("cuts"):
        return data                                   # 결과 우선 카드형 대본 — --resume 시 LLM 재호출 없이 재사용
    if data.get("cuts"):
        return data                                   # classic(자막형) 대본
    if data.get("template") == "kakao" and data.get("turns"):
        return data                                   # 카톡 대화형 대본 — --resume 시 LLM 재호출 없이 재사용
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


def process_post_classic(plan: dict, *, state: dict, root: Path = config.ROOT, dry_run: bool = False,
                         skip_upload: bool = False, work_root: str | Path | None = None,
                         comment_style_index: int = 0, max_tts: int = config.TTS_DAILY_SOFT_CAP,
                         resume: bool = False, log=print) -> dict:
    """레거시 검은 배경 자막형 템플릿(SHORTS_TEMPLATE="classic") — 참고용 경로."""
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
    # TTS 직전 하드 린트(0원, `<long pause>` 결합 전) — 영문자·금지 기호·숫자 잔존·길이·숫자 토큰
    lint_errors = tts.preflight_lint(script["cuts"])
    if lint_errors:
        result.update(error="tts_lint: " + "; ".join(lint_errors)[:600])
        shorts_state.record_failure(state, date, slug, "tts_text_lint",
                                    {"at": now_iso(), "error": result["error"]})
        log(f"[pipeline] {slug}: TTS 직전 린트 실패 — TTS 호출 0회: {lint_errors[:3]}")
        return result
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # 2) TTS → 무힌트 Whisper(turbo→v3) → 새 정렬 게이트 → 컷 분할·잘림 검수
    #    편당 TTS 최대 2회(기본 1회 + 원인 확정 시 1회: 결함 컷 1개 단독 재합성 또는 전체 1회 재생성).
    #    --resume 이면 캐시 키가 맞는 기존 wav 를 재사용한다(TTS 0회).
    reused_wavs: list[Path] = []
    src_meta: dict = {}
    if resume:
        reused_wavs, reuse_reason, src_meta = _reusable_wavs(work, tts_full_text)
        if reuse_reason == "hash_mismatch":
            log(f"[pipeline] {slug}: 기존 TTS 오디오는 다른 대본·모델용(캐시 키 불일치) → 재사용 안 함")
        elif reused_wavs:
            log(f"[pipeline] {slug}: 기존 TTS 오디오 {len(reused_wavs)}개 재사용 (새 TTS 호출 0회)")
    attempts: list[dict] = []
    chosen: dict | None = None
    tts_calls = 0
    episode_model: str | None = (src_meta.get("model") if reused_wavs else None)
    locked_tokens = script.get("locked_tokens") or []
    pron_map = script.get("pron_map") or {}
    speech_ver_ok = bool(reused_wavs) and (not src_meta or src_meta.get("speech_ver") in (None, speech.SPEECH_VER))

    def _run_whisper(wav_path: Path, dur: float | None):
        res = whisper.transcribe_best(wav_path, tts_texts, duration=dur, locked_tokens=locked_tokens,
                                      pron_map=pron_map, log=log)
        al = res.get("align")
        if al is None:   # 테스트용 가짜 어댑터 호환
            al = verify.alignment_check(tts_texts, res.get("text", ""), duration=dur,
                                        locked_tokens=locked_tokens, pron_map=pron_map)
            res["align"] = al
        return res, al

    def _hybrid_cut(cut_idx: int, wav_src: Path, wres_src: dict, tag: str) -> dict:
        """결함 확정 컷 1개만 같은 모델·보이스로 단독 재합성 → 코사인 크로스페이드·RMS 매칭 스플라이스."""
        cut_text = speech.speech_text(str(script["cuts"][cut_idx]["tts_text"]))
        cut_wav = work / f"cut_resynth_{cut_idx}_{tag}.wav"
        cinfo = tts.synthesize(cut_text, work_dir=work / "tts_raw_cut", out_wav=cut_wav, state=state,
                               date=tts_day, models=(episode_model,), soft_cap=max_tts, log=log)
        spans = verify.cut_spans(tts_texts, wres_src.get("words") or [], log=log)
        spliced = work / f"full_1.0x_try{attempt}_{tag}_spliced.wav"
        sinfo = verify.splice_cut(wav_src, cut_wav, cut_idx, spans, spliced, log=log)
        dur2 = verify.probe_duration(spliced)
        wres2, align2 = _run_whisper(spliced, dur2)
        return {"cut_index": cut_idx, "cut_model": cinfo.get("model"), "splice": sinfo,
                "wav": spliced, "wres": wres2, "align": align2, "dur": dur2}

    def _cut_brief(cut_report: dict) -> list[dict]:
        return [{"id": c["id"], "dur": c["dur_1.2x"], "tail_db": c["tail_0.15s_rms_dbfs"],
                 "head_db": c["head_0.15s_rms_dbfs"], "decay_db": c.get("last_30ms_speech_dbfs"),
                 "decay_grade": c.get("decay_grade"), "tail_extended_sec": c.get("tail_extended_sec"),
                 "pass": c.get("pass", c["tail_pass"] and c["head_pass"])}
                for c in cut_report["cut_checks"]]

    for attempt in range(1, config.AUDIO_ATTEMPTS + 1):
        reused = reused_wavs[attempt - 1] if attempt <= len(reused_wavs) else None
        if reused is not None and not speech_ver_ok:
            reused = None                        # 발화 규칙 버전이 다르면 캐시 재사용 안 함
        if reused is not None:
            wav = reused
            tinfo = {"model": episode_model or "reused", "elapsed": 0, "duration": tts.probe_duration(wav)}
            episode_model = tinfo["model"]
        else:
            if tts_calls >= config.AUDIO_ATTEMPTS:
                break
            wav = work / f"full_1.0x_try{attempt}.wav"
            try:
                tinfo = tts.synthesize(tts_full_text, work_dir=work / "tts_raw", out_wav=wav, state=state, date=tts_day,
                                       soft_cap=max_tts, log=log)
            except tts.TTSQuotaError as e:
                result.update(status="quota", error=str(e)[:300])
                shorts_state.record_failure(state, date, slug, "tts_quota", {"at": now_iso(), "error": result["error"]})
                return result
            tts_calls += 1
            episode_model = tinfo.get("model") or config.TTS_MODELS[0]
            _write_json(work / "tts_source.json", {
                "tts_hash": hashlib.sha256(tts_full_text.encode("utf-8")).hexdigest()[:16],
                "tts_key": tts.cache_key(tts_full_text, episode_model),
                "speech_ver": speech.SPEECH_VER, "model": episode_model, "voice": config.TTS_VOICE,
                "pause_mode": config.TTS_PAUSE_MODE, "wav": wav.name})
        att: dict = {"attempt": attempt, "tts_model": tinfo["model"], "tts_elapsed": tinfo.get("elapsed"),
                     "wav_duration": tinfo.get("duration")}
        wav_sync = wav
        if config.SILENCE_TRIM:
            trim = silence.trim_silence(wav, work / "trimmed" / f"full_1.0x_try{attempt}.wav", log=log)
            att["trim"] = {k: trim.get(k) for k in ("applied", "before_sec", "after_sec", "removed_sec", "reason")}
            if trim.get("applied") and trim.get("output"):
                wav_sync = Path(trim["output"])
        wav_dur = tinfo.get("duration") or verify.probe_duration(wav_sync)
        try:
            wres, align = _run_whisper(wav_sync, wav_dur)
        except whisper.WhisperError as e:
            att["failure"] = "whisper: " + str(e)[:200]
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} whisper 실패: {str(e)[:200]}")
            continue
        _write_json(work / f"whisper_try{attempt}.json", wres)
        att["whisper_model"] = wres.get("model")
        if wres.get("compare"):
            att["whisper_compare"] = wres["compare"]
        att["alignment"] = _align_brief(align)

        if not align["pass"]:
            # 결함 컷이 딱 1개로 확정 + TTS 여지(최대 2회) → 그 컷만 같은 모델로 단독 재합성·스플라이스
            defective = verify.defective_cuts(align)
            hybrid_ok = False
            if len(defective) == 1 and tts_calls < config.AUDIO_ATTEMPTS and wres.get("words"):
                try:
                    hy = _hybrid_cut(defective[0], wav_sync, wres, f"a{attempt}")
                    tts_calls += 1
                    att["hybrid"] = {"cut_index": defective[0], "cut_model": hy["cut_model"],
                                     "splice": hy["splice"], "pass": bool(hy["align"]["pass"])}
                    if hy["align"]["pass"]:
                        wres, align, wav_sync, wav_dur = hy["wres"], hy["align"], hy["wav"], hy["dur"]
                        att["whisper_model"] = wres.get("model")
                        att["alignment"] = _align_brief(align)
                        _write_json(work / f"whisper_try{attempt}_spliced.json", wres)
                        hybrid_ok = True
                    else:
                        att["hybrid"]["fail_reasons"] = hy["align"].get("fail_reasons")
                except tts.TTSQuotaError as e:
                    # 재합성 429 → 편 전체를 다른 모델(lite)로 전환해 1회 재생성하거나 보류
                    log(f"[pipeline] {slug}: 결함 컷 재합성 429/한도 — 편 전체 모델 전환 시도: {str(e)[:120]}")
                    alt_models = tuple(m for m in config.TTS_MODELS if m != episode_model)
                    if tts_calls < config.AUDIO_ATTEMPTS and alt_models:
                        try:
                            wav = work / f"full_1.0x_try{attempt}_altmodel.wav"
                            tinfo = tts.synthesize(tts_full_text, work_dir=work / "tts_raw", out_wav=wav,
                                                   state=state, date=tts_day, models=alt_models, soft_cap=max_tts, log=log)
                            tts_calls += 1
                            episode_model = tinfo.get("model") or alt_models[0]
                            wav_sync = wav
                            wav_dur = tinfo.get("duration") or verify.probe_duration(wav_sync)
                            wres, align = _run_whisper(wav_sync, wav_dur)
                            att["tts_model_alt"] = episode_model
                            att["whisper_model"] = wres.get("model")
                            att["alignment"] = _align_brief(align)
                            _write_json(work / f"whisper_try{attempt}_altmodel.json", wres)
                        except tts.TTSQuotaError as e2:
                            result.update(status="quota", error=str(e2)[:300])
                            shorts_state.record_failure(state, date, slug, "tts_quota",
                                                        {"at": now_iso(), "error": result["error"]})
                            return result
                except Exception as e:  # noqa: BLE001
                    att["hybrid_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                    log(f"[pipeline] 하이브리드 복구 실패: {att['hybrid_error']}")
            if not align["pass"] and not hybrid_ok:
                att["failure"] = "alignment"
                attempts.append(att)
                log(f"[pipeline] attempt {attempt} 정렬 게이트 실패: cov={align.get('coverage')} "
                    f"prec={align.get('precision')} min_cut={align.get('min_cut_sim')} "
                    f"nums={align.get('nums_ok')} pol={align.get('polarity_ok')} locked={align.get('locked_ok')} "
                    f"rate={align.get('sec_per_char')} reasons={align.get('fail_reasons')}")
                continue

        # 게이트 통과(또는 하이브리드 복구) → 컷 분할·잘림 검수
        try:
            meta, cut_report = verify.split_cuts(wav_sync, wres, script["cuts"], audio_dir, log=log)
        except verify.VerifyError as e:
            att["failure"] = "split: " + str(e)[:200]
            attempts.append(att)
            log(f"[pipeline] attempt {attempt} 컷 분할 실패: {str(e)[:200]}")
            continue
        _write_json(work / f"cut_verify_try{attempt}.json", cut_report)
        att["cuts"] = _cut_brief(cut_report)
        if not cut_report["all_pass"]:
            failed_idx = [i for i, c in enumerate(cut_report["cut_checks"]) if not c.get("pass", False)]
            if len(failed_idx) == 1 and tts_calls < config.AUDIO_ATTEMPTS and wres.get("words"):
                try:
                    hy = _hybrid_cut(failed_idx[0], wav_sync, wres, f"b{attempt}")
                    tts_calls += 1
                    att["hybrid"] = {"cut_index": failed_idx[0], "cut_model": hy["cut_model"],
                                     "splice": hy["splice"], "pass": bool(hy["align"]["pass"]), "after": "tail_clip"}
                    if hy["align"]["pass"]:
                        try:
                            meta2, cut_report2 = verify.split_cuts(hy["wav"], hy["wres"], script["cuts"], audio_dir, log=log)
                            if cut_report2["all_pass"]:
                                wres, align, wav_sync = hy["wres"], hy["align"], hy["wav"]
                                meta, cut_report = meta2, cut_report2
                                att["alignment"] = _align_brief(align)
                                att["whisper_model"] = wres.get("model")
                                _write_json(work / f"cut_verify_try{attempt}_spliced.json", cut_report)
                                att["cuts"] = _cut_brief(cut_report)
                        except verify.VerifyError:
                            pass
                except tts.TTSQuotaError as e:
                    log(f"[pipeline] {slug}: tail_clip 컷 재합성 429: {str(e)[:120]}")
                except Exception as e:  # noqa: BLE001
                    att["hybrid_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                    log(f"[pipeline] tail_clip 하이브리드 실패: {att['hybrid_error']}")
            if not cut_report["all_pass"]:
                att["failure"] = "tail_clip"
                attempts.append(att)
                log(f"[pipeline] attempt {attempt} 끝음절 잘림 검수 실패")
                continue
        attempts.append(att)
        chosen = {"meta": meta, "cut_report": cut_report,
                  "tts_model": att.get("tts_model_alt") or tinfo["model"],
                  "whisper_model": wres.get("model"), "alignment": _align_brief(align),
                  "trim": att.get("trim"), "warnings": align.get("warnings") or [],
                  "whisper_compare": wres.get("compare")}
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
        "tts": chosen["tts_model"], "whisper": chosen["whisper_model"]}, "silence_trim": chosen.get("trim"),
        "warnings": chosen.get("warnings") or [], "whisper_compare": chosen.get("whisper_compare")}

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

    # 4) 업로드 메타 → 5) 업로드 → 첫 댓글 → 상태 기록
    return _upload_stage(work, script, post, out_mp4, state, date, slug, result, dry_run=dry_run,
                         skip_upload=skip_upload, tts_model=chosen["tts_model"],
                         whisper_model=chosen["whisper_model"], log=log)


def _upload_stage(work: Path, script: dict, post: dict, out_mp4: str | Path, state: dict, date: str, slug: str,
                  result: dict, *, dry_run: bool, skip_upload: bool, tts_model: str | None,
                  whisper_model: str | None, log=print) -> dict:
    """4) 업로드 메타 → 5) YouTube 업로드 → 5-1) 첫 고정 댓글 → 상태 기록 (classic·kakao 공용)."""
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
        "tts_model": tts_model, "whisper_model": whisper_model,
        "comment_text": comment_text, "comment_style": script.get("comment_style"),
        "comment_status": comment_status, "comment_id": comment_id,
        "template": script.get("template") or "classic",
    })
    result["comment"].update({"status": comment_status, "comment_id": comment_id})
    result.update(status="uploaded", video_id=up["video_id"], video_url=up["url"], upload_status=summary.get("upload_status"))
    return result


# ---------------------------------------------------------------- 카톡 대화형 2인 쇼츠(기본 템플릿)
def _kakao_reusable_wav(work: Path, cache_text: str) -> tuple[Path | None, str, dict]:
    """--resume 시 재사용할 1.0x WAV — 캐시 키가 지금 대본과 맞을 때만(아니면 새 호출)."""
    wav = work / "full_1.0x.wav"
    if not wav.is_file():
        return None, "none", {}
    src: dict = {}
    src_file = work / "tts_source.json"
    if src_file.is_file():
        try:
            loaded = json.loads(src_file.read_text(encoding="utf-8"))
            src = loaded if isinstance(loaded, dict) else {}
        except Exception:  # noqa: BLE001
            src = {}
    model = str(src.get("model") or config.TTS_MODELS[0])
    if src.get("tts_key") and src["tts_key"] != tts.cache_key(cache_text, model, voice=kakao.voice_tag(),
                                                           pause_mode=kakao.pause_mode()):
        return None, "hash_mismatch", src
    if src.get("speech_ver") not in (None, speech.SPEECH_VER):
        return None, "hash_mismatch", src
    return wav, "ok", src


def process_post_kakao(plan: dict, *, state: dict, root: Path = config.ROOT, dry_run: bool = False,
                       skip_upload: bool = False, work_root: str | Path | None = None,
                       comment_style_index: int = 0, max_tts: int = config.TTS_DAILY_SOFT_CAP,
                       resume: bool = False, log=print) -> dict:
    """카톡 대화형 2인 쇼츠(기본 템플릿) — 대본 → 2인 TTS 1회 호출 → 무힌트 Whisper 게이트 → 렌더 → 업로드.

    TTS 호출은 영상당 정확히 1회. 정렬 게이트·렌더가 실패해도 TTS 를 다시 부르지 않는다(무료 한도 보호 —
    실패 사유는 상태에 남기고 자동 재시도하지 않는다). 429 한도 소진은 상태 quota 로 멈춘다.
    """
    date, section, slug = plan["date"], plan["section"], plan["slug"]
    tts_day = posts.quota_day_kst()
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

    # 1) 카톡 대화체 대본 (--resume: 같은 작업 폴더의 script.json 재사용)
    resumed_script = _load_resumed_script(work) if resume else None
    if resumed_script is not None and resumed_script.get("template") == "kakao" and resumed_script.get("turns"):
        script = resumed_script
        smeta = dict(script.get("_meta") or {})
        script.setdefault("_meta", smeta)
        if "comment_text" not in script:
            c = script_gen.comments.build_comment(post, script, comment_style_index)
            script["comment"] = c
            script["comment_text"] = c["text"]
            script["comment_style"] = c["style"]
        log(f"[pipeline] {slug}: 기존 카톡 대본 재사용 ({len(script['turns'])}턴+아웃트로)")
    else:
        try:
            script, smeta = kakao.generate_dialogue(post, comment_style_index=comment_style_index, log=log)
        except Exception as e:  # noqa: BLE001
            result.update(error=f"script: {type(e).__name__}: {e}"[:1000])
            shorts_state.record_failure(state, date, slug, "script_failed", {"at": now_iso(), "error": result["error"]})
            return result
    _write_json(work / "script.json", script)
    result["script"] = {"template": "kakao", "turns": len(kakao.dialogue_turns(script)),
                        "title": script["youtube_title"], "llm": smeta, "hook": script.get("hook_check")}
    result["comment"] = {"style": script.get("comment_style"), "text": script.get("comment_text")}

    texts = kakao.tts_texts(script)
    hints = kakao.tts_hints(script)
    lint_errors = kakao.preflight_lint(script)
    if lint_errors:
        result.update(error="tts_lint: " + "; ".join(lint_errors)[:600])
        shorts_state.record_failure(state, date, slug, "tts_text_lint", {"at": now_iso(), "error": result["error"]})
        log(f"[pipeline] {slug}: TTS 직전 린트 실패 — TTS 호출 0회: {lint_errors[:3]}")
        return result
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # 2) 2인 다중화자 TTS 1회 호출 (상대=Zephyr, 나=Puck) — 429 면 즉시 중단
    wav = work / "full_1.0x.wav"
    cache_text = tts.build_tts_text(texts)
    src_meta: dict = {}
    reused = False
    if resume:
        wav_r, reason, src_meta = _kakao_reusable_wav(work, cache_text)
        if reason == "hash_mismatch":
            log(f"[pipeline] {slug}: 기존 TTS 오디오는 다른 대본용(캐시 키 불일치) → 재사용 안 함")
        elif wav_r is not None:
            wav, reused = wav_r, True
            log(f"[pipeline] {slug}: 기존 2인 TTS 오디오 재사용 (새 TTS 호출 0회)")
    if reused:
        model_used = str(src_meta.get("model") or config.TTS_MODELS[0])
        tinfo = {"model": model_used, "elapsed": 0, "duration": tts.probe_duration(wav), "reused": True}
    else:
        try:
            tinfo = tts.synthesize_dialogue(kakao.build_multispeaker_parts(script), work_dir=work / "tts_raw",
                                            out_wav=wav, state=state, date=tts_day, soft_cap=max_tts, log=log)
        except tts.TTSQuotaError as e:
            result.update(status="quota", error=str(e)[:300])
            shorts_state.record_failure(state, date, slug, "tts_quota", {"at": now_iso(), "error": result["error"]})
            return result
        except tts.TTSError as e:
            result.update(error=f"tts: {str(e)[:300]}")
            shorts_state.record_failure(state, date, slug, "tts_failed", {"at": now_iso(), "error": result["error"]})
            log(f"[pipeline] {slug}: TTS 실패 — {str(e)[:200]}")
            return result
        model_used = str(tinfo.get("model") or config.TTS_MODELS[0])
        _write_json(work / "tts_source.json", {
            "tts_key": tts.cache_key(cache_text, model_used, voice=kakao.voice_tag(), pause_mode=kakao.pause_mode()),
            "speech_ver": speech.SPEECH_VER, "model": model_used, "voice": kakao.voice_tag(),
            "pause_mode": kakao.pause_mode(), "wav": wav.name})
    dur = float(tinfo.get("duration") or verify.probe_duration(wav))

    # 3) 무힌트 Whisper 정렬 게이트(8fe4239 — turbo→v3, prompt 없음) — 실패해도 TTS 재호출 없음
    try:
        wres = whisper.transcribe_best(wav, texts, duration=dur, locked_tokens=script.get("locked_tokens") or [],
                                       pron_map=script.get("pron_map") or {}, log=log)
    except whisper.WhisperError as e:
        result.update(error=f"whisper: {str(e)[:300]}")
        shorts_state.record_failure(state, date, slug, "audio_verify_failed", {"at": now_iso(), "error": result["error"]})
        return result
    _write_json(work / "whisper.json", wres)
    align = wres.get("align") or verify.alignment_check(texts, wres.get("text", ""), duration=dur,
                                                        locked_tokens=script.get("locked_tokens") or [],
                                                        pron_map=script.get("pron_map") or {})
    if not align.get("pass"):
        result.update(error="audio_verify_failed", verify={"alignment": _align_brief(align)})
        shorts_state.record_failure(state, date, slug, "audio_verify_failed",
                                    {"at": now_iso(), "fail_reasons": align.get("fail_reasons"),
                                     "min_cut_sim": align.get("min_cut_sim"), "coverage": align.get("coverage")})
        log(f"[pipeline] {slug}: 음성 정렬 게이트 실패 — TTS 재호출 없이 중단: {align.get('fail_reasons')}")
        return result

    try:
        whisper_spans = verify.cut_spans(texts, wres.get("words") or [], log=log)
        refined = kakao.refine_turn_spans(wav, whisper_spans, dur=dur, log=log)
        spans_used = refined or whisper_spans
    except verify.VerifyError as e:
        result.update(error=f"spans: {str(e)[:300]}")
        shorts_state.record_failure(state, date, slug, "audio_verify_failed", {"at": now_iso(), "error": result["error"]})
        return result

    # 4) 영상 조립 — atempo 1.32 · 효과음 · HTML(Playwright) · mp4
    out_mp4 = work / f"{slug}_shorts.mp4"
    try:
        rinfo = kakao.render_video(script, {"wav": str(wav), "duration": dur, "spans": spans_used},
                                   post, out_mp4, work, log=log)
    except Exception as e:  # noqa: BLE001
        result.update(error=f"render: {type(e).__name__}: {e}"[:400])
        shorts_state.record_failure(state, date, slug, "render_failed", {"at": now_iso(), "error": result["error"]})
        return result
    result["video"] = {"mp4": rinfo["mp4"], "duration": rinfo["duration"], "bytes": rinfo["bytes"],
                       "width": rinfo["width"], "height": rinfo["height"], "frames": rinfo["frames"],
                       "av_diff": rinfo.get("av_diff")}
    log(f"[pipeline] {slug}: 영상 완성 {rinfo['duration']}s {rinfo['bytes']}B {rinfo['width']}x{rinfo['height']}")

    # 4-1) 최종 MP4 오디오 무힌트 재확인(정보용 — 실패해도 업로드는 막지 않는다)
    try:
        final_chk = kakao.verify_final_audio(out_mp4, texts, rinfo["timeline"], work,
                                             locked_tokens=script.get("locked_tokens") or [],
                                             pron_map=script.get("pron_map") or {}, log=log)
    except Exception as e:  # noqa: BLE001
        final_chk = {"ok": None, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    result["verify"] = {"template": "kakao", "alignment": _align_brief(align), "spans": spans_used,
                        "spans_whisper": whisper_spans, "timeline": rinfo["timeline"],
                        "audio_models": {"tts": tinfo["model"], "whisper": wres.get("model")},
                        "final": final_chk, "warnings": align.get("warnings") or [],
                        "whisper_compare": wres.get("compare"), "hints": hints}
    _write_json(work / "verify_report.json", result["verify"])

    # 5) 업로드 메타 → 업로드 → 첫 댓글 → 상태 기록
    return _upload_stage(work, script, post, out_mp4, state, date, slug, result, dry_run=dry_run,
                         skip_upload=skip_upload, tts_model=tinfo["model"],
                         whisper_model=wres.get("model"), log=log)


# ---------------------------------------------------------------- 결과 우선 카드형 쇼츠(기본 템플릿 · 2026-12-31 근 님 승인)
def _result_first_reusable_wav(work: Path, cache_text: str) -> tuple[Path | None, str, dict]:
    """--resume 시 재사용할 1.0x WAV — 캐시 키가 지금 대본과 맞을 때만(아니면 새 호출)."""
    wav = work / "full_1.0x.wav"
    if not wav.is_file():
        return None, "none", {}
    src: dict = {}
    src_file = work / "tts_source.json"
    if src_file.is_file():
        try:
            loaded = json.loads(src_file.read_text(encoding="utf-8"))
            src = loaded if isinstance(loaded, dict) else {}
        except Exception:  # noqa: BLE001
            src = {}
    model = str(src.get("model") or config.TTS_MODELS[0])
    if src.get("tts_key") and src["tts_key"] != tts.cache_key(cache_text, model, voice=result_first.voice_tag(),
                                                           pause_mode=result_first.pause_mode()):
        return None, "hash_mismatch", src
    if src.get("speech_ver") not in (None, speech.SPEECH_VER):
        return None, "hash_mismatch", src
    return wav, "ok", src


def process_post_result_first(plan: dict, *, state: dict, root: Path = config.ROOT, dry_run: bool = False,
                              skip_upload: bool = False, work_root: str | Path | None = None,
                              comment_style_index: int = 0, max_tts: int = config.TTS_DAILY_SOFT_CAP,
                              resume: bool = False, log=print) -> dict:
    """결과 우선 카드형 쇼츠(기본 템플릿) — 대본 → 단일 Zephyr TTS 1회 → 무힌트 Whisper 게이트 → 렌더 → 업로드.

    화면 2장(훅 → 3줄 요약), 나레이션 5컷(hook + 포인트 3 + outro). TTS 호출은 편당 1회(무료 한도 보호 —
    정렬 게이트·렌더가 실패해도 TTS 를 다시 부르지 않는다. 실패 사유는 상태에 남기고 자동 재시도하지 않는다).
    """
    date, section, slug = plan["date"], plan["section"], plan["slug"]
    tts_day = posts.quota_day_kst()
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

    # 1) 결과 우선 카드형 대본 (--resume: 같은 작업 폴더의 script.json 재사용)
    resumed_script = _load_resumed_script(work) if resume else None
    if resumed_script is not None and resumed_script.get("template") == "result_first" and resumed_script.get("cuts"):
        script = resumed_script
        smeta = dict(script.get("_meta") or {})
        script.setdefault("_meta", smeta)
        if "comment_text" not in script:
            c = script_gen.comments.build_comment(post, script, comment_style_index)
            script["comment"] = c
            script["comment_text"] = c["text"]
            script["comment_style"] = c["style"]
        log(f"[pipeline] {slug}: 기존 결과 우선 대본 재사용 ({len(script['cuts'])}컷)")
    else:
        try:
            script, smeta = result_first.generate_script(post, comment_style_index=comment_style_index, log=log)
        except Exception as e:  # noqa: BLE001
            result.update(error=f"script: {type(e).__name__}: {e}"[:1000])
            shorts_state.record_failure(state, date, slug, "script_failed", {"at": now_iso(), "error": result["error"]})
            return result
    _write_json(work / "script.json", script)
    result["script"] = {"template": "result_first", "cuts": len(result_first.cuts_of(script)),
                        "title": script["youtube_title"], "llm": smeta, "hook": script.get("hook_check"),
                        "cards": {k: script["cards"].get(k) for k in ("topic_lines", "result_label", "result_value",
                                                                       "headline", "title", "chips")}}
    result["comment"] = {"style": script.get("comment_style"), "text": script.get("comment_text")}

    texts = result_first.tts_texts(script)
    hints = result_first.tts_hints(script)
    lint_errors = result_first.preflight_lint(script)
    if lint_errors:
        result.update(error="tts_lint: " + "; ".join(lint_errors)[:600])
        shorts_state.record_failure(state, date, slug, "tts_text_lint", {"at": now_iso(), "error": result["error"]})
        log(f"[pipeline] {slug}: TTS 직전 린트 실패 — TTS 호출 0회: {lint_errors[:3]}")
        return result
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # 2) 단일 목소리(Zephyr) TTS 1회 호출 — 5컷을 공식 쉼 태그로 이은 발화문 1개 · 429 면 다음 모델 폴백/중단
    wav = work / "full_1.0x.wav"
    tts_full_text = tts.build_tts_text(texts)
    src_meta: dict = {}
    reused = False
    if resume:
        wav_r, reason, src_meta = _result_first_reusable_wav(work, tts_full_text)
        if reason == "hash_mismatch":
            log(f"[pipeline] {slug}: 기존 TTS 오디오는 다른 대본용(캐시 키 불일치) → 재사용 안 함")
        elif wav_r is not None:
            wav, reused = wav_r, True
            log(f"[pipeline] {slug}: 기존 TTS 오디오 재사용 (새 TTS 호출 0회)")
    if reused:
        model_used = str(src_meta.get("model") or config.TTS_MODELS[0])
        tinfo = {"model": model_used, "elapsed": 0, "duration": tts.probe_duration(wav), "reused": True}
    else:
        try:
            tinfo = tts.synthesize(tts_full_text, work_dir=work / "tts_raw", out_wav=wav, state=state, date=tts_day,
                                   soft_cap=max_tts, log=log)
        except tts.TTSQuotaError as e:
            result.update(status="quota", error=str(e)[:300])
            shorts_state.record_failure(state, date, slug, "tts_quota", {"at": now_iso(), "error": result["error"]})
            return result
        except tts.TTSError as e:
            result.update(error=f"tts: {str(e)[:300]}")
            shorts_state.record_failure(state, date, slug, "tts_failed", {"at": now_iso(), "error": result["error"]})
            log(f"[pipeline] {slug}: TTS 실패 — {str(e)[:200]}")
            return result
        model_used = str(tinfo.get("model") or config.TTS_MODELS[0])
        _write_json(work / "tts_source.json", {
            "tts_key": tts.cache_key(tts_full_text, model_used, voice=result_first.voice_tag(),
                                     pause_mode=result_first.pause_mode()),
            "speech_ver": speech.SPEECH_VER, "model": model_used, "voice": result_first.voice_tag(),
            "pause_mode": result_first.pause_mode(), "wav": wav.name})
    dur = float(tinfo.get("duration") or verify.probe_duration(wav))

    # 3) 무힌트 Whisper 정렬 게이트(turbo→v3, prompt 없음) — 실패해도 TTS 재호출 없음
    try:
        wres = whisper.transcribe_best(wav, texts, duration=dur, locked_tokens=script.get("locked_tokens") or [],
                                       pron_map=script.get("pron_map") or {}, log=log)
    except whisper.WhisperError as e:
        result.update(error=f"whisper: {str(e)[:300]}")
        shorts_state.record_failure(state, date, slug, "audio_verify_failed", {"at": now_iso(), "error": result["error"]})
        return result
    _write_json(work / "whisper.json", wres)
    align = wres.get("align") or verify.alignment_check(texts, wres.get("text", ""), duration=dur,
                                                        locked_tokens=script.get("locked_tokens") or [],
                                                        pron_map=script.get("pron_map") or {})
    if not align.get("pass"):
        result.update(error="audio_verify_failed", verify={"alignment": _align_brief(align)})
        shorts_state.record_failure(state, date, slug, "audio_verify_failed",
                                    {"at": now_iso(), "fail_reasons": align.get("fail_reasons"),
                                     "min_cut_sim": align.get("min_cut_sim"), "coverage": align.get("coverage")})
        log(f"[pipeline] {slug}: 음성 정렬 게이트 실패 — TTS 재호출 없이 중단: {align.get('fail_reasons')}")
        return result

    try:
        whisper_spans = verify.cut_spans(texts, wres.get("words") or [], log=log)
        refined = kakao.refine_turn_spans(wav, whisper_spans, dur=dur, log=log)
        spans_used = refined or whisper_spans
    except verify.VerifyError as e:
        result.update(error=f"spans: {str(e)[:300]}")
        shorts_state.record_failure(state, date, slug, "audio_verify_failed", {"at": now_iso(), "error": result["error"]})
        return result

    # 4) 영상 조립 — atempo 1.32 · 효과음 · HTML(Playwright: 훅 → 3줄 요약) · mp4
    out_mp4 = work / f"{slug}_shorts.mp4"
    try:
        rinfo = result_first.render_video(script, {"wav": str(wav), "duration": dur, "spans": spans_used},
                                          post, out_mp4, work, log=log)
    except Exception as e:  # noqa: BLE001
        result.update(error=f"render: {type(e).__name__}: {e}"[:400])
        shorts_state.record_failure(state, date, slug, "render_failed", {"at": now_iso(), "error": result["error"]})
        return result
    result["video"] = {"mp4": rinfo["mp4"], "duration": rinfo["duration"], "bytes": rinfo["bytes"],
                       "width": rinfo["width"], "height": rinfo["height"], "frames": rinfo["frames"],
                       "av_diff": rinfo.get("av_diff")}
    log(f"[pipeline] {slug}: 영상 완성 {rinfo['duration']}s {rinfo['bytes']}B {rinfo['width']}x{rinfo['height']}")

    # 4-1) 최종 MP4 오디오 무힌트 재확인(정보용 — 실패해도 업로드는 막지 않는다)
    try:
        final_chk = result_first.verify_final_audio(out_mp4, texts, rinfo["timeline"], work,
                                                    locked_tokens=script.get("locked_tokens") or [],
                                                    pron_map=script.get("pron_map") or {}, log=log)
    except Exception as e:  # noqa: BLE001
        final_chk = {"ok": None, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    result["verify"] = {"template": "result_first", "alignment": _align_brief(align), "spans": spans_used,
                        "spans_whisper": whisper_spans, "timeline": rinfo["timeline"],
                        "audio_models": {"tts": tinfo["model"], "whisper": wres.get("model")},
                        "final": final_chk, "warnings": align.get("warnings") or [],
                        "whisper_compare": wres.get("compare"), "hints": hints}
    _write_json(work / "verify_report.json", result["verify"])

    # 5) 업로드 메타 → 업로드 → 첫 댓글 → 상태 기록
    return _upload_stage(work, script, post, out_mp4, state, date, slug, result, dry_run=dry_run,
                         skip_upload=skip_upload, tts_model=tinfo["model"],
                         whisper_model=wres.get("model"), log=log)


def process_post(plan: dict, *, state: dict, root: Path = config.ROOT, dry_run: bool = False,
                 skip_upload: bool = False, work_root: str | Path | None = None,
                 comment_style_index: int = 0, max_tts: int = config.TTS_DAILY_SOFT_CAP,
                 resume: bool = False, log=print) -> dict:
    """SHORTS_TEMPLATE 로 템플릿을 고른다: result_first(기본) · kakao(롤백용) · classic(레거시)."""
    if _is_result_first():
        return process_post_result_first(plan, state=state, root=root, dry_run=dry_run, skip_upload=skip_upload,
                                         work_root=work_root, comment_style_index=comment_style_index,
                                         max_tts=max_tts, resume=resume, log=log)
    if _is_kakao():
        return process_post_kakao(plan, state=state, root=root, dry_run=dry_run, skip_upload=skip_upload,
                                  work_root=work_root, comment_style_index=comment_style_index,
                                  max_tts=max_tts, resume=resume, log=log)
    return process_post_classic(plan, state=state, root=root, dry_run=dry_run, skip_upload=skip_upload,
                                work_root=work_root, comment_style_index=comment_style_index,
                                max_tts=max_tts, resume=resume, log=log)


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
