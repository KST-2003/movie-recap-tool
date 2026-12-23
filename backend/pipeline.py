"""The dubbing pipeline. Runs inside a queue worker (or an in-process thread in dev), never inside a request."""
import hashlib
import traceback
import shutil
import math
import mimetypes
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from contextlib import contextmanager
from datetime import datetime, timezone

import requests

import bulk_tts
import duration_model
import tts_pool
import voxcpm_tts
import nara_tts
import casting
import looks
import pitch
import gemini_dub
import gpu_render
import gemini_tts
import local_dub
import seekfix
import storage
from common import audio_ext, dub_provider, media_duration, tts_provider
# Transcription parts wait at most this long (from the start of transcription) for the subtitle band, to read the burned-in subtitles
# as a reference for the words (subtitle_text.py; owner 2026-12-15: about 20 s at most). 0 = never use them.
SUBTITLE_HINT_WAIT = float(os.getenv("SUBTITLE_HINT_WAIT", "20"))
ALWAYS_SUBTITLE_SHARE = float(os.getenv("ALWAYS_SUBTITLE_SHARE", "0.9"))   # subtitle in >= this share of sampled frames = blur the band all the time (no window scan)
FULL_MODE_BACKGROUND = os.getenv("FULL_MODE_BACKGROUND", "separate")   # full-movie original sound: separate (Demucs, slow, CPU heavy) | original (whole track lowered, fast) | off
import bg_music
from audio_tools import cleanup_separation, make_soft_tone, mix_music, separate_background
from config import LOGOS_DIR, OUTPUT_DIR, RECAP_MAX_SPEEDUP, UPLOAD_DIR
import joblog
import usage
import db
from db import Job, Session, update_job
import fit_text
from fit_text import available as fit_available
from scene_cuts import detect_cuts
from recap_engine import (BREATH, fit_picture, burmese_font_available, caption_style, _render_single, render_audio, device_plan, caption_cues, EffectOptions, SyncOptions, has_audio, plan_source_timing, plan_timeline, probe_video,
                          render, write_srt)
from subtitle_detect import detect_text_regions, sizes_to_pixels, subtitle_scan, to_pixels
import subtitle_text


class ElevenLabsRateLimited(RuntimeError):
    pass


@contextmanager
def pipeline_stage(name: str):
    started = time.monotonic()
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"[{timestamp}] [{name}] START", flush=True)
    try:
        yield
    except Exception as exc:
        elapsed = time.monotonic() - started
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(
            f"[{timestamp}] [{name}] FAILED after {elapsed:.2f}s: {exc}",
            flush=True,
        )
        raise
    else:
        elapsed = time.monotonic() - started
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(f"[{timestamp}] [{name}] DONE in {elapsed:.2f}s", flush=True)


def elevenlabs_dub(video_path: str, target_language: str) -> tuple[str | None, list[dict]]:
    """Use ElevenLabs Dubbing v2 to transcribe, translate, and return timed text segments."""
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY is not set in the FastAPI server environment.")

    api_base = "https://api.elevenlabs.io/v1/dubbing"
    headers = {"xi-api-key": api_key}
    timeout_seconds = int(os.getenv("ELEVENLABS_DUBBING_TIMEOUT_SECONDS", "900"))
    deadline = time.monotonic() + timeout_seconds

    with pipeline_stage("ElevenLabs Dubbing Project"):
        with open(video_path, "rb") as source_file:
            response = requests.post(
                f"{api_base}/project",
                headers=headers,
                data={"model_id": "dubbing_v2", "target_language": target_language},
                files={
                    "file": (
                        os.path.basename(video_path),
                        source_file,
                        mimetypes.guess_type(video_path)[0] or "application/octet-stream",
                    )
                },
                timeout=(15, 180),
            )
        if response.status_code == 429:
            raise ElevenLabsRateLimited("ElevenLabs rate-limited this dubbing request (HTTP 429).")
        response.raise_for_status()
        project = response.json()

    project_id = project["project_id"]
    language_ids = project.get("language_ids") or []
    language_id = language_ids[0] if language_ids else None

    with pipeline_stage("ElevenLabs Dubbing Preparation"):
        while time.monotonic() < deadline:
            if project.get("status") == "failed":
                raise RuntimeError(f"ElevenLabs could not prepare the source: {project.get('error')}")
            if project.get("status") == "ready":
                break
            time.sleep(2)
            response = requests.get(
                f"{api_base}/project/{project_id}", headers=headers, timeout=(10, 30)
            )
            response.raise_for_status()
            project = response.json()
            language_ids = project.get("language_ids") or language_ids
            if not language_id and language_ids:
                language_id = language_ids[0]
        else:
            raise TimeoutError(f"ElevenLabs source preparation exceeded {timeout_seconds} seconds.")

    if not language_id:
        raise RuntimeError("ElevenLabs project became ready without a Burmese language target.")

    with pipeline_stage("ElevenLabs Burmese Dubbing"):
        while time.monotonic() < deadline:
            response = requests.get(
                f"{api_base}/project/{project_id}/language/{language_id}",
                headers=headers,
                timeout=(10, 30),
            )
            response.raise_for_status()
            language_target = response.json()
            status = language_target.get("status")
            if status == "failed":
                raise RuntimeError(f"ElevenLabs dubbing failed: {language_target.get('error')}")
            if status == "completed":
                break
            time.sleep(2)
        else:
            raise TimeoutError(f"ElevenLabs dubbing exceeded {timeout_seconds} seconds.")

    with pipeline_stage("ElevenLabs Timed Transcript"):
        response = requests.get(
            f"{api_base}/project/{project_id}/language/{language_id}/transcript",
            headers=headers,
            timeout=(10, 30),
        )
        response.raise_for_status()
        transcript = response.json()
        segments = [
            {
                "start": float(segment["start_s"]),
                "end": float(segment["end_s"]),
                "source_text": segment.get("source_text", ""),
                "translated_text": segment.get("translation", ""),
            }
            for segment in transcript.get("segments", [])
            if segment.get("translation") and segment.get("end_s", 0) > segment.get("start_s", 0)
        ]

    if not segments:
        raise RuntimeError("ElevenLabs returned no translated timed transcript segments.")

    with pipeline_stage("ElevenLabs Burmese Transcript"):
        for segment in segments:
            timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            print(
                f"[{timestamp}] [Burmese {segment['start']:.2f}s–{segment['end']:.2f}s] "
                f"{segment['translated_text']}",
                flush=True,
            )
    return project.get("source_language") or transcript.get("source_language"), segments

TTS_WORKERS = int(os.getenv("TTS_WORKERS", "8"))
TTS_BULK = os.getenv("TTS_BULK", "1").lower() in ("1", "true")  # several sentences per TTS request; set TTS_BULK=0 to turn off


def clip_voice(voice: str, path: str | None = None, model: str | None = None) -> str:
    """Voice part of a clip's cache name. A clip made by Azure (another voice than the Gemini voice of the same name) gets its own
    key, so Gemini and Azure clips are never mixed in one video through the cache."""
    import azure_tts
    model = model or (tts_pool.model_of(path) if path else None)
    if nara_tts.is_nara_voice(voice):
        return voice   # "nara:<voice>" is already unique to the Nara engine
    if voxcpm_tts.is_vox(model):
        return f"{voice}|voxcpm"   # a GPU narrator clip (never reused by a Gemini / Azure video)
    # Azure has two voices: every Gemini voice name maps to Moe Moe (female) or Ko Ko (male), so the key uses the AZURE voice
    # (Puck and Charon lines with the same text are the same clip, and a Standard editor that offers only 2 voices hits the cache).
    return f"{azure_tts.azure_voice(voice)}|azure" if azure_tts.is_azure(model) else voice


def clip_name(text: str, voice: str, style: str | None = None) -> str:
    """Cache name of a voice clip: same text + voice (+ delivery style) = same clip, so an edit only re-voices changed lines.
    Nara lines also carry the pronunciation dictionary's readings of their words (pronounce.clip_tag): approving a word re-voices
    the lines that contain it on the next edit."""
    if nara_tts.is_nara_voice(voice):
        try:
            import pronounce
            voice = voice + pronounce.clip_tag(text)
        except Exception as exc:   # noqa: BLE001
            print(f"  pronunciation tag skipped: {str(exc)[:80]}", flush=True)
    return hashlib.sha1(f"{voice}|{text}{'|' + style if style else ''}".encode()).hexdigest() + audio_ext()


class JobTooSlow(RuntimeError):
    """The job passed its hard time limit: must stop (never swallowed by the 'skip optional step' handlers)."""


class LineBlocked(RuntimeError):
    """Every way of voicing this line (without emotion, other model, milder wording) was refused by the voice service."""


class JobCancelled(Exception):
    """The user pressed Cancel: stop quietly (nothing is saved, nothing is charged)."""


VOICE_SWITCH_WARNING = ("The voice service ran out of requests half way through, so the second part of this video uses a slightly different voice. "
                        "For one voice all the way, try again later, or pick the voice again in the editor and re-render.")


def set_job(job_id: str, **fields):
    usage.flush(job_id)   # keep the saved token totals fresh (throttled)
    if not update_job(job_id, **fields):
        raise JobCancelled(job_id)


JOB_HARD_LIMIT = float(os.getenv("JOB_HARD_LIMIT_SECONDS", "720"))   # a job that runs longer than this fails cleanly
# Nara videos are voiced on OUR CPU (~3x real time on the live server): a 10-min full movie needs ~13-18 min in all, so they get a longer
# limit (no money is spent while they run; owner, 2026-12-04, after 10-min Free-plan videos failed at 12 min in the voice step).
NARA_HARD_LIMIT = float(os.getenv("NARA_HARD_LIMIT_SECONDS", "1800"))
_job_started: dict[str, float] = {}
_job_limit: dict[str, float] = {}


def hard_limit(job_id: str) -> float:
    return _job_limit.get(job_id, JOB_HARD_LIMIT)


def seconds_to_limit(job_id: str) -> float:
    started = _job_started.get(job_id)
    return hard_limit(job_id) - (time.time() - started) if started else float("inf")


def check_cancelled(job_id: str):
    """Cheap DB look so long loops stop spending TTS/CPU after Cancel (or once the hard time limit has passed)."""
    started = _job_started.get(job_id)
    if started and time.time() - started > hard_limit(job_id):
        raise JobTooSlow(f"This video took longer than {hard_limit(job_id) / 60:.0f} minutes to make, so it was stopped. "
                         "Please try again later, or try a shorter video.")
    with Session() as sess:
        job = sess.get(Job, job_id)
        if job is not None and job.status == "cancelled":
            raise JobCancelled(job_id)


def synthesize(text: str, voice: str, path: str, chooser=None, style: str | None = None, ladder: bool = True):
    if nara_tts.is_engine(chooser) or nara_tts.is_nara_voice(voice):   # our own CPU voice (Standard): no styles, no ladder
        return nara_tts.synthesize(text, path, voice)
    if tts_provider() == "fake":  # no API: tones about as long as speech would be (tests / load tests)
        parts = [t for t in text.split("\n\n") if t.strip()] or [text]
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for t in parts:
            cmd += ["-f", "lavfi", "-i", f"sine=frequency=220:duration={max(0.8, duration_model.predict(t)):.2f}"]
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5"] if t is not parts[-1] else []
        n_in = len(parts) * 2 - 1
        fc = "".join(f"[{i}:a]aresample=24000,aformat=channel_layouts=mono[a{i}];" for i in range(n_in))
        fc += "".join(f"[a{i}]" for i in range(n_in)) + f"concat=n={n_in}:v=0:a=1[out]"
        subprocess.run(cmd + ["-filter_complex", fc, "-map", "[out]", path], check=True)
        return media_duration(path)
    if voxcpm_tts.is_engine(chooser):   # one line on the GPU (editor preview of a GPU video)
        return voxcpm_tts.voice_one(text, voice, path)
    voice = voxcpm_tts.fallback_voice(voice)   # a GPU narrator reaching Gemini / Azure = the voice of the same gender
    if tts_provider() == "gemini":
        # "su" is the UI's default Burmese voice slot; map it to the configured Gemini voice.
        chooser = chooser or tts_pool.Chooser(1)
        look = looks.resolve(voice) if looks.is_look(voice) else None   # character look = base voice + performance notes
        v = look[0] if look else (None if voice == "su" else voice)
        if look:
            style = None   # the look decides the delivery; an emotion direction on top would be read aloud / fight it
        # What to try when the voice service refuses a text (policy): 1) without the emotion direction, 2) on another model
        # (policies differ), 3) with milder wording. A group of lines (ladder=False) just fails so its lines are tried one by one.
        plan = [("cur", text, style, True)]
        if ladder:
            plan += ([("cur", text, None, True)] if style else []) + [("alt", text, None, True), ("cur", None, None, True)]
            if look:
                plan.append(("cur", text, None, False))   # last: the refusal may come from the look's wording -> plain base voice
        last = None
        for kind, variant, st, use_look in plan:
            if variant is None:   # milder wording (one text request)
                try:
                    variant = fit_text.soften(text, "my")
                except Exception:
                    variant = text
                if variant.strip() == text.strip():
                    continue
            while True:
                model = chooser.get() if kind == "cur" else chooser.other(chooser.get())
                if model is None:
                    break
                try:
                    spoken = looks.compose(look[1], variant) if look and use_look else (looks.compose_emotion(st, variant) if st else variant)
                    gemini_tts.synthesize_to_file(spoken, path, v, model=model)
                    return media_duration(path)
                except gemini_tts.QuotaExceeded:
                    if kind == "cur":
                        chooser.failed(model)   # switches to the next model, or raises QuotaExceeded when none is left
                        continue
                    break
                except gemini_tts.ContentBlocked as exc:
                    last = exc
                    print(f"  voice service refused a line ({kind} model{', with emotion' if st else ''}); trying the next way", flush=True)
                    break
        if not ladder:
            raise last or RuntimeError("voice request refused")
        raise LineBlocked(str(last))
    response = requests.post(
        os.getenv("ELEVENLABS_TTS_URL", "http://127.0.0.1:8001/api/tts"),
        json={"text": text, "voice": voice},
        timeout=(5, 180),
    )
    if response.status_code >= 400:
        try:
            body = response.json()
            reason = f"{body.get('upstreamStatus', '')} {body.get('detail') or body.get('error')}".strip()
        except ValueError:
            reason = response.text[:300]
        raise RuntimeError(f"Voice-over failed ({response.status_code}): {reason}")
    if not response.headers.get("content-type", "").startswith("audio/"):
        raise RuntimeError("ElevenLabs TTS endpoint returned a non-audio response.")
    with open(path, "wb") as audio_file:
        audio_file.write(response.content)
    return media_duration(path)


FIT_FILL = float(os.getenv("FIT_FILL_RATIO", "0.85"))   # a voice shorter than this share of the original speech gets lengthened
FIT_MIN_GAP = float(os.getenv("FIT_MIN_GAP_SECONDS", "0.5"))  # ...but only if that leaves at least this much dead air
FIT_ROUNDS = int(os.getenv("FIT_ROUNDS", "2"))
FIT_LAST_ROUND_MIN = int(os.getenv("FIT_LAST_ROUND_MIN", "3"))   # a fit round (any, also the first) for this few lines costs ~30 s and one LLM call: skipped
# Drawn Burmese text is ~1.45x taller than its font size (stacked letters): 0.8 makes our captions ~15% taller than the
# original subtitle's text box ("slightly bigger"). Tune with CAPTION_SIZE_FACTOR after looking at a result.
CAPTION_SIZE_FACTOR = float(os.getenv("CAPTION_SIZE_FACTOR", "0.8"))
# A direction ("Say fearfully:") the TTS READS ALOUD adds ~0.7-1.2 s of English to the clip: a styled clip longer than
# predicted * RATIO + EXTRA is treated as that and re-voiced plainly (was 1.5x + 1.0 s, which let short lines through).
READ_ALOUD_RATIO = float(os.getenv("READ_ALOUD_RATIO", "1.25"))
READ_ALOUD_EXTRA = float(os.getenv("READ_ALOUD_EXTRA", "0.45"))
# An emotional line may rise this far above the voice's normal pitch before it is voiced again plainly. Was 1.28 (+4 semitones):
# real test 2026-11-13, "angrily" lifts male voices 1.4-1.9x and 5-6 of 8 such lines were thrown away (2 requests each); the owner
# listened: same person, acceptable. 2.0 still catches a voice that jumps a whole octave. Downward stays 0.78.
EMOTION_PITCH_HI = float(os.getenv("EMOTION_PITCH_HI", "2.0"))
EMOTION_MAX = int(os.getenv("EMOTION_MAX_LINES", "12"))   # emotional lines are voiced one per request: cap them (quota + time)
# Time budget: a video should be finished in about its own length + a fixed allowance (hard cap JOB_BUDGET_MAX seconds). The optional
# polishing steps (pre-fit, fit rounds) only start if enough budget is left AFTER reserving time for the render.
# 2026-11-15: a real 208 s video had BOTH fitting steps skipped (budget 187 s = 0.9 x length; detection 48 s + translation 59 s had
# used 107 s and 62 s were reserved for a render the server did not even do: device render) -> 48 of 63 voice lines too long, video
# slowed / frozen, although the user had ticked "Tighten long translations". Short videos pay the same fixed costs (detection,
# translation round trip) as long ones, so the budget now has a fixed part and a floor, and a device render reserves only the sound.
JOB_BUDGET_MAX = float(os.getenv("JOB_BUDGET_MAX_SECONDS", "540"))
JOB_BUDGET_EXTRA = float(os.getenv("JOB_BUDGET_EXTRA_SECONDS", "120"))   # fixed allowance on top of 0.9 x length
JOB_BUDGET_MIN = float(os.getenv("JOB_BUDGET_MIN_SECONDS", "300"))       # even a 30 s clip may use this much
SOUND_SECONDS_PER_VIDEO_SECOND = float(os.getenv("SOUND_SECONDS_PER_VIDEO_SECOND", "0.13"))   # device render: measured 70 s / 600 s and 19 s / 208 s on the Contabo server
RENDER_SECONDS_PER_VIDEO_SECOND = float(os.getenv("RENDER_SECONDS_PER_VIDEO_SECOND", "0.2"))   # measured 0.14 on an M2 Air


def plan_batches(texts: list[str], voices: list[str], styles: list) -> list[list[int]]:
    """Which lines go into which TTS request: lines of the same voice share requests (several sentences each);
    lines with an emotion direction are voiced one per request (the direction applies to a single line)."""
    plain = [i for i in range(len(texts)) if not styles[i]]
    batches: list[list[int]] = []
    for v in dict.fromkeys(voices[i] for i in plain):
        idxs = [i for i in plain if voices[i] == v]
        sub = bulk_tts.make_batches([texts[i] for i in idxs]) if TTS_BULK else [[k] for k in range(len(idxs))]
        batches += [[idxs[k] for k in b] for b in sub]
    return batches + [[i] for i in range(len(texts)) if styles[i]]


BULK_HALVE_MIN = int(os.getenv("TTS_BULK_HALVE_MIN", "4"))   # a failed batch of at least this many lines is retried as two halves


def voice_many(texts: list[str], paths: list[str], voice, model: dict, job_id: str, progress=None,
               chooser=None, styles: list | None = None, blocked: list | None = None) -> list[float]:
    """Voice many lines with as few requests as possible (several lines per request when TTS_BULK is on; a group
    whose audio can't be split reliably is retried as two smaller groups, then line by line). `voice` is one voice or
    a list (one per line); `styles` = emotion directions per line (None = plain) - a style the TTS reads aloud
    instead of acting is detected by the clip length and dropped (written back into `styles`). Returns the durations."""
    n = len(texts)
    voices = list(voice) if isinstance(voice, (list, tuple)) else [voice] * n
    if voxcpm_tts.is_engine(chooser):   # GPU narrator: every line in one go (raises voxcpm_tts.Unavailable)
        durs = voxcpm_tts.voice_all(texts, voices, paths, check=(lambda: check_cancelled(job_id)) if job_id else None, progress=progress)
        for i in range(n):
            storage.put_clip(paths[i], clip_name(texts[i], clip_voice(voices[i], paths[i])))
        return durs
    if n and (nara_tts.is_engine(chooser) or all(nara_tts.is_nara_voice(v) for v in voices)):
        return _voice_nara(texts, paths, voices, job_id, progress, blocked)
    if styles is None:
        styles = [None] * n
    for i in range(n):
        if looks.is_look(voices[i]):
            styles[i] = None
    durs = [0.0] * n

    def single(i: int):
        check_cancelled(job_id)
        try:
            durs[i] = synthesize(texts[i], voices[i], paths[i], chooser, styles[i])
        except (JobCancelled, gemini_tts.QuotaExceeded):
            raise
        except Exception as exc:   # refused every way, or failed after retries: a silent clip of the expected length, subtitle still shows
            print(f"  line refused by the voice service, left silent: {texts[i][:40]}... ({exc})", flush=True)
            durs[i] = max(duration_model.predict(texts[i], model), 0.8)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={durs[i]:.2f}",
                            paths[i]], check=True)
            if blocked is not None:
                blocked.append(i)
            if progress:
                progress(1)
            return
        if styles[i] and durs[i] > duration_model.predict(texts[i], model) * READ_ALOUD_RATIO + READ_ALOUD_EXTRA:
            print(f"  emotion '{styles[i]}' was probably read aloud ({durs[i]:.1f}s); voicing the line plainly", flush=True)
            styles[i] = None
            durs[i] = synthesize(texts[i], voices[i], paths[i], chooser, None)
        elif styles[i] and tts_provider() == "gemini":   # an emotion direction can pull the voice to another pitch (male -> female)
            try:
                bad, got, ref = pitch.drifted(paths[i], voices[i], hi=EMOTION_PITCH_HI)
            except Exception:
                bad = False
            if bad:
                print(f"  emotion '{styles[i]}' moved the voice {voices[i]} from {ref:.0f} Hz to {got:.0f} Hz; voicing the line plainly", flush=True)
                styles[i] = None
                durs[i] = synthesize(texts[i], voices[i], paths[i], chooser, None)
        storage.put_clip(paths[i], clip_name(texts[i], clip_voice(voices[i], paths[i]), styles[i]))
        if progress:
            progress(1)

    def group(idx: list[int]):
        check_cancelled(job_id)
        if len(idx) > 1:
            v = voices[idx[0]]
            try:
                ok = bulk_tts.synthesize_batch([texts[i] for i in idx], v, [paths[i] for i in idx],
                                               lambda text, path: synthesize(text, v, path, chooser, ladder=False), OUTPUT_DIR, model)
                if ok:
                    used_model = chooser.get() if chooser else None   # the cut-out clips never went through gemini_tts: tag them with the model
                    for i in idx:
                        if used_model:
                            tts_pool.note_model(paths[i], used_model)   # (else an Azure clip was cached under a Gemini key and every edit re-voiced the film)
                        durs[i] = media_duration(paths[i])
                        storage.put_clip(paths[i], clip_name(texts[i], clip_voice(voices[i], paths[i])))
                    if progress:
                        progress(len(idx))
                    return
                print(f"  bulk voice split not trusted for {len(idx)} lines; trying two smaller groups", flush=True)
                half = len(idx) // 2
                group(idx[:half])
                group(idx[half:])
                return
            except (JobCancelled, gemini_tts.QuotaExceeded):
                raise   # cancelled, or the daily limit is used up: more requests would only be refused
            except Exception as exc:
                # One failed batch used to cost one request PER LINE (12 requests against a 9-per-minute limit: a real 10-min video
                # lost over a minute and its fit step, 2026-11-12). Halve instead: the bad line is isolated in a few requests.
                if len(idx) >= BULK_HALVE_MIN:
                    print(f"  bulk voice failed for {len(idx)} lines ({str(exc)[:160]}); trying two smaller groups", flush=True)
                    half = len(idx) // 2
                    group(idx[:half])
                    group(idx[half:])
                    return
                print(f"  bulk voice failed ({str(exc)[:160]}); using one request each", flush=True)
        for i in idx:
            single(i)

    with ThreadPoolExecutor(max_workers=TTS_WORKERS) as pool:
        list(pool.map(group, plan_batches(texts, voices, styles)))
    return durs


NARA_SILENT_SECONDS = 0.4


def _voice_nara(texts, paths, voices, job_id, progress=None, blocked=None) -> list[float]:
    """Nara (our CPU): one line at a time per free engine slot (nara_tts limits the whole process). A line that still fails after
    nara_tts' retries FAILS THE VIDEO (no silent Azure fallback: the voice would change). Only a line with nothing to pronounce
    (punctuation, English without the English module) becomes a short silent clip, reported like a refused line."""
    durs = [0.0] * len(texts)
    try:   # words said by meaning (ကျွန်မ "I" vs "slave"): one small Gemini request for the lines that have one (pronounce.py)
        import pronounce
        pronounce.resolve_senses(list(texts))
    except Exception as exc:   # noqa: BLE001  (never stops the voice: the default reading is used)
        print(f"  pronunciation senses skipped: {str(exc)[:100]}", flush=True)

    def one(i: int):
        if job_id:
            check_cancelled(job_id)
        try:
            durs[i] = nara_tts.synthesize(texts[i], paths[i], voices[i])
            if job_id in _checkers:   # optional heard-back check (VOICE_CHECK=1): scored in the background, score only
                _checkers[job_id].add(paths[i], texts[i])
        except nara_tts.NoSpeech:
            print(f"  nara: nothing to pronounce in {texts[i][:40]!r}; left silent", flush=True)
            durs[i] = NARA_SILENT_SECONDS
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={durs[i]:.2f}",
                            paths[i]], check=True)
            if blocked is not None:
                blocked.append(i)
        else:
            storage.put_clip(paths[i], clip_name(texts[i], clip_voice(voices[i], paths[i])))
        if progress:
            progress(1)

    with ThreadPoolExecutor(max_workers=max(int(os.getenv("NARA_MAX_PARALLEL", "1")), 1)) as pool:
        list(pool.map(one, range(len(texts))))
    return durs


class PlanVoiceFailed(RuntimeError):
    """A Plus video's GPU voice failed and the plan does not include the Gemini voices (plans.gemini_fallback_allowed)."""


def _plan_gemini_fallback_or_fail(p: dict, why: str):
    import plans
    if voxcpm_tts.is_clone(p.get("voice_type")):   # the user's own voice: another voice would break the promise
        print(f"  GPU voice failed ({why}); a video in the user's own voice has no fallback voice, so it stops here", flush=True)
        raise PlanVoiceFailed(f"GPU voice failed for a video in the user's own voice ({why[:120]}); no fallback voice")
    if not plans.gemini_fallback_allowed(p.get("plan")):
        print(f"  GPU voice failed ({why}); the {p.get('plan')} plan has no fallback voice, so the video stops here", flush=True)
        raise PlanVoiceFailed(f"GPU voice failed for a {p.get('plan')} plan video ({why[:120]}); no fallback voice on this plan")


_checkers: dict = {}   # job id -> voice_check.Checker while a Nara video with VOICE_CHECK=1 is voiced


def _voice_check_results(job_id: str, segments: list[dict]) -> dict | None:
    """Collect the heard-back scores of this video's final clips (per line + summary), or None when the check is off."""
    ck = _checkers.pop(job_id, None)
    if ck is None:
        return None
    import voice_check
    by_path = ck.results()
    per_line = {}
    for i, sg in enumerate(segments):
        r = by_path.get(sg.get("audio_path") or "")
        if r is not None:
            per_line[i] = r
            sg["voice_check"] = r.get("score")
    out = voice_check.summary(per_line)
    print(f"  voice check: {out['scored']} lines scored, mean {out['mean']}, {len(out['low'])} below {out['threshold']}", flush=True)
    return out


NARA_NATIVE_SPEED = os.getenv("NARA_NATIVE_SPEED", "1") != "0"
CUTS_WAIT_SECONDS = float(os.getenv("CUTS_WAIT_SECONDS", "15"))      # transcription waits at most this long for the scene cuts
CUTS_FINAL_WAIT = float(os.getenv("CUTS_FINAL_WAIT_SECONDS", "120"))  # ...and the final snapping at most this long


def native_speed(segments: list[dict], scenes: list, job_id: str, temp_paths: list[str], reserve: float = 0.0,
                 min_video_speed: float = 0.7):
    """Nara videos: a line the timeline speeds up (or the editor slows down) is voiced again AT that speed (fewer frames per phoneme:
    the pitch stays natural, unlike ffmpeg's atempo). The new clip is used for the render only (`render_audio_path`); the project
    keeps the normal clip and length (editor, cache). What the engine cannot reach (about 1.35-1.5x) is left to atempo (sc.tempo =
    the rest). Lines are voiced NARA_MAX_PARALLEL at a time (the engine's own slot limits the whole process)."""
    t = time.time()
    todo = []
    for sc in scenes:
        i = sc.audio_index
        if i is None or abs(sc.tempo - 1.0) < 0.02:
            continue
        sg = segments[i]
        if sg.get("silent") or not sg.get("audio_path") or not nara_tts.is_nara_voice(sg.get("voice")):
            continue
        todo.append((sc, sg, os.path.join(OUTPUT_DIR, f"voice_{job_id}_{i + 1}_x{audio_ext()}")))

    def one(item):
        sc, sg, path = item
        check_cancelled(job_id)
        try:
            return nara_tts.synthesize(sg["translated_text"], path, sg["voice"], speed=sc.tempo)
        except JobCancelled:
            raise
        except Exception as exc:   # the normal clip + atempo still work: never fail the video here
            print(f"  nara: native speed failed for line {sc.audio_index + 1} ({exc}); using the normal speed-up", flush=True)
            return None

    # Time check: re-voicing costs about the clips' length / ~3 (measured on the live server). Too close to the hard limit (the render
    # still has to come) = skip it and let atempo do the speed-up (the voice pitch stays, it just sounds a little more processed).
    need = sum(float(sg.get("audio_dur") or 0) for _, sg, _ in todo) / 3.0 + reserve
    if todo and need > seconds_to_limit(job_id):
        print(f"  nara: native speed skipped for {len(todo)} line(s): not enough time left (needs ~{need:.0f}s with the render); "
              "the normal speed-up is used", flush=True)
        return
    with ThreadPoolExecutor(max_workers=max(int(os.getenv("NARA_MAX_PARALLEL", "1")), 1)) as pool:
        durs = list(pool.map(one, todo))
    n = retimed = 0
    for (sc, sg, path), dur in zip(todo, durs):
        if dur is None:
            continue
        temp_paths.append(path)
        want = sc.audio_len   # what the timeline planned for this line
        sg["render_audio_path"] = path
        sc.native_tempo = sc.tempo
        rest = dur / want if want > 0 else 1.0   # what atempo still has to do (1.0 when the engine reached the speed)
        if rest < 0.99:
            # the engine voiced it FASTER than planned: the voice is never slowed back down (owner 2026-12-15: no voice under 1x);
            # the picture is fitted to the shorter voice instead (less slow-motion / freeze, or sped up a little)
            sc.tempo = 1.0
            fit_picture(sc, dur, min_video_speed)
            retimed += 1
        else:
            sc.tempo = min(rest, 2.0) if rest >= 1.01 else 1.0
        n += 1
    if retimed:   # some scenes got shorter: move every scene after them
        out = 0.0
        for sc in scenes:
            sc.out_start = out
            out += sc.out_len
    if n:
        print(f"  nara: {n} line(s) voiced again at their timeline speed in {time.time() - t:.0f}s"
              + (f"; {retimed} came out shorter, so their picture was fitted to them" if retimed else ""), flush=True)


def _voice_engine(p) -> str:
    """Name of the engine that voices this job, for the stage label / log (was always the TTS provider, so Azure showed as "gemini")."""
    if tts_provider() == "fake":
        return "fake"
    if nara_tts.job_uses_nara(p):
        return "nara"
    if p.get("voice_quality") == "standard":
        return "azure"
    return "gpu" if p.get("gpu_voice") else "gemini"


def _cast_nara(segments: list[dict], speakers: dict, chosen: str):
    """Full movie on Standard + Nara (option NARA_FULL_MOVIE=1): every character gets a Nara voice of its gender; the main character keeps
    the user's Nara voice when the gender fits (like the Azure mapping: all women share one voice, all men one)."""
    from voices import MALE
    main = next(iter(speakers), None)
    for sid, sp in speakers.items():
        g = sp.get("gender") if sp.get("gender") in ("male", "female") else ("male" if sp.get("voice") in MALE else "female")
        if sid == main and nara_tts.is_nara_voice(chosen) and nara_tts.gender_of(chosen) == g:
            sp["voice"] = chosen
        else:
            sp["voice"] = chosen if nara_tts.is_nara_voice(chosen) and nara_tts.gender_of(chosen) == g else nara_tts.default_voice(g)
    for sg in segments:
        sp = speakers.get(sg.get("speaker"))
        if sp:
            sg["voice"] = sp["voice"]


def _slot_bounds(segments, i, video_duration):
    sg = segments[i]
    nxt = segments[i + 1]["start"] if i + 1 < len(segments) else video_duration
    slot = max(nxt - sg["start"], 0.4)
    speech = min(sg["end"] - sg["start"], slot) if sg.get("end") else slot
    return max(slot - BREATH, 0.4), max(speech - BREATH, 0.4)   # (must not run into next line, as long as the speaker)


MAX_SPEEDUP_CAP = float(os.getenv("MAX_SPEEDUP_CAP", "1.8"))   # hard limit of the voice speed-up (the form default is 1.6)
FIT_STRETCH_SHARE = float(os.getenv("FIT_STRETCH_SHARE", "0.75"))   # how much of the voice speed-up room a rewrite may count on (0 = old rule: fit the scene at normal speed)


def fit_stretch(p) -> tuple[float, float]:
    """(keep, target) as multiples of a scene's length. The timeline can play a voice up to max_voice_speedup faster AND slow the picture down to
    min_video_speed (then freeze), so a line that reads in <= keep = speed-up / slowest-video x its scene needs NO rewrite (1.6 / 0.85 = 1.88);
    a longer one is shortened to target. Before 2026-11-18 every line was cut to fit at normal speed (keep 1.0, target 0.95) which threw away meaning the
    speed-up and slow-down could have carried; the first fix counted only the speed-up (target 1.16) and was still too hard (the owner's Thai test video).
    FIT_STRETCH_SHARE = how much of the room above 1.0 a rewrite may use (0 = old rule)."""
    if not p.get("allow_voice_speedup"):
        return 1.0, 0.95
    top = min(max(p.get("max_voice_speedup") or 1.0, 1.0), MAX_SPEEDUP_CAP)
    slow = min(max(p.get("min_video_speed") or 1.0, 0.7), 1.0)
    keep = max(1.0, top / slow)
    return keep, 0.95 + (keep - 1.0) * max(FIT_STRETCH_SHARE, 0.0) if keep > 1.0 else 0.95


def _m(model: dict, sg: dict) -> dict:
    """The duration model for ONE line: the job's model scaled by the speed of the line's voice (GPU voices differ up to +-25 %)."""
    f = voxcpm_tts.speed_factor(sg.get("voice"))
    return model if f == 1.0 else {"a": model["a"] * f, "b": model["b"] * f}


def _plan(dur, upper, want, lengthen=True, stretch=(1.0, 0.95)):
    keep, target = stretch
    if dur > upper * (keep * 1.03 if keep > 1.0 else 1.05):
        return "shorten", upper * target
    if lengthen and dur < want * FIT_FILL and want - dur >= FIT_MIN_GAP:
        return "lengthen", want
    return None


_simple_words: set = set()   # job ids voiced by Nara: their rewrites ask for simple, common words Nara reads correctly (owner 2026-12-23)


def _rewrite_lines(segments, todo, model, language, job_id, time_left=None):
    """todo: {index: (mode, target seconds)}. Asks the LLM for all of them in bulk (~20 lines per request) and checks
    every answer with the duration model; answers that miss the target are re-asked once (text only, no voice).
    Returns {index: new text}."""
    def target_chars(text, seconds, m):
        syll = max((seconds - m["b"]) / m["a"], 1.0)
        return max(4, int(syll * len(text) / max(duration_model.syllables(text), 1)))

    current = {i: segments[i]["translated_text"] for i in todo}
    pending = dict(todo)
    for _ask in range(2):
        items = [{"id": i, "source": segments[i].get("source_text", ""), "current": current[i], "mode": mode,
                  "target_chars": target_chars(current[i], tgt, _m(model, segments[i]))} for i, (mode, tgt) in pending.items()]
        result = fit_text.rewrite_many(items, language, simple=job_id in _simple_words)
        check_cancelled(job_id)
        pending = {}
        for i, (mode, tgt) in todo.items():
            new = result.get(i)
            if not new:
                continue
            current[i] = new
            pred = duration_model.predict(new, _m(model, segments[i]))
            if abs(pred - tgt) > 0.15 * tgt:
                pending[i] = ("shorten" if pred > tgt else "lengthen", tgt)
        if not pending or (time_left and time_left() < 60):
            break
    return current


def prefit_segments(segments, video_duration, job_id, target_language, model, time_left=None, stretch=(1.0, 0.95)):
    """BEFORE any voice is made: shorten lines the duration model predicts will overrun their scene. Most lines
    then need only one voice request instead of two. (Lengthening waits for real voice lengths: too risky to guess.)"""
    todo = {}
    for i, sg in enumerate(segments):
        upper, want = _slot_bounds(segments, i, video_duration)
        plan = _plan(duration_model.predict(sg["translated_text"], _m(model, sg)), upper, want, lengthen=False, stretch=stretch)
        if plan:
            todo[i] = plan
    print(f"  pre-fit: {len(todo)} of {len(segments)} lines predicted too long for their scene", flush=True)
    if not todo:
        return
    if time_left and time_left() < 45:
        print("  pre-fit skipped: time budget", flush=True)
        return
    new = _rewrite_lines(segments, todo, model, target_language, job_id, time_left)
    kept = 0
    for i in todo:
        if new[i] != segments[i]["translated_text"] and duration_model.predict(new[i], _m(model, segments[i])) < duration_model.predict(
                segments[i]["translated_text"], _m(model, segments[i])):
            segments[i]["translated_text"] = new[i]
            kept += 1
    print(f"  pre-fit: {kept} lines shortened before voicing", flush=True)


def fit_segments_to_slots(segments, video_duration, job_id, voice, target_language, temp_paths, model, time_left=None,
                          chooser=None, stretch=(1.0, 0.95)):
    """AFTER voicing, with real lengths: make each voice line last about as long as the original speech of its scene,
    by rewriting the SCRIPT: too long -> shortened, too short -> lengthened with faithful detail (no dead air).
    Voice speed is only the last resort and is handled by the timeline. Dead air the SOURCE really has is kept.

    Built for speed: lines go to the LLM in bulk, each rewrite is checked with the duration model before any voice is
    paid for, and accepted rewrites are voiced together in batched TTS requests."""
    for round_no in range(FIT_ROUNDS):
        todo = {}
        for i in range(len(segments)):
            if segments[i].get("silent"):
                continue
            upper, want = _slot_bounds(segments, i, video_duration)
            plan = _plan(segments[i]["audio_dur"], upper, want, stretch=stretch)
            if plan:
                todo[i] = plan
        if not todo:
            break
        if len(todo) <= FIT_LAST_ROUND_MIN:   # round 1 too since 2026-12-11 (a 99 s video spent 27 s rewriting ONE line)
            print(f"  fit round {round_no + 1} skipped: only {len(todo)} line(s) left (the timeline speeds them up)", flush=True)
            break
        if time_left and time_left() < 75:  # a round needs roughly 20 s of LLM + 30 s of voice
            print(f"  fit round {round_no + 1} skipped: time budget (the timeline will speed up / slow down instead)", flush=True)
            break
        set_job(job_id, stage=f"Fitting lines to their scenes (round {round_no + 1}/{FIT_ROUNDS}): {len(todo)} lines",
                progress=62 + round_no * 3)
        print(f"  fit round {round_no + 1}: {len(todo)} of {len(segments)} lines need rewriting", flush=True)
        current = _rewrite_lines(segments, todo, model, target_language, job_id, time_left)
        voiced = []   # only voice rewrites the model expects to be an improvement
        for i, (mode, tgt) in todo.items():
            if current[i] == segments[i]["translated_text"]:
                continue
            pred = duration_model.predict(current[i], _m(model, segments[i]))
            if (mode == "shorten" and pred < segments[i]["audio_dur"]) or (
                    mode == "lengthen" and pred > segments[i]["audio_dur"]):
                voiced.append(i)
        if not voiced:
            break
        paths = []
        for i in voiced:
            root, ext = os.path.splitext(segments[i]["audio_path"])
            path = f"{root}_fit{round_no}{ext}"
            temp_paths.append(path)
            paths.append(path)
        done = [0]

        def prog(n, total=len(voiced), r=round_no):
            done[0] += n
            set_job(job_id, stage=f"Voicing rewritten lines {done[0]}/{total}", progress=63 + r * 3)
        fit_styles = [segments[i].get("style") for i in voiced]
        durs = voice_many([current[i] for i in voiced], paths, [segments[i]["voice"] for i in voiced], model, job_id,
                          prog, chooser, fit_styles)
        changed = 0
        for i, path, new_dur, new_style in zip(voiced, paths, durs, fit_styles):
            mode, _tgt = todo[i]
            upper, want = _slot_bounds(segments, i, video_duration)
            dur = segments[i]["audio_dur"]
            better = (new_dur < dur) if mode == "shorten" else (
                new_dur > dur and new_dur <= upper * 1.05 and abs(new_dur - want) < abs(dur - want))
            if better:
                segments[i].update(translated_text=current[i], audio_path=path, audio_dur=new_dur, style=new_style)
                changed += 1
        print(f"  fit round {round_no + 1}: {changed} of {len(voiced)} rewrites kept", flush=True)


_ASPECTS = {"9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "16:9": (16, 9)}


def _out_size(aspect: str, info: dict, resolution: int = 1080):
    """Final frame (w, h): short side = min(resolution, source short side) (no upscaling; resolution 720 = faster render, 1080 = sharper).
    None = keep the source as it is. "Original" keeps the shape; a 4K phone clip would otherwise need ~1 GB of RAM and minutes per second of video."""
    resolution = 720 if int(resolution or 1080) == 720 else 1080
    if aspect not in _ASPECTS:
        short_side = min(info["width"], info["height"])
        if short_side <= resolution:
            return None
        k = resolution / short_side
        return (max(2, round(info["width"] * k) // 2 * 2), max(2, round(info["height"] * k) // 2 * 2))
    a, b = _ASPECTS[aspect]
    short = max(360, min(resolution, min(info["width"], info["height"]))) // 2 * 2
    if a <= b:
        w, h = short, round(short * b / a)
    else:
        w, h = round(short * a / b), short
    size = (w // 2 * 2, h // 2 * 2)
    return None if size == (info["width"], info["height"]) else size


def _manual_blur_pixels(rects, size: tuple) -> list:
    """User-drawn blur boxes (fractions of the OUTPUT frame) -> even pixel rects (x, y, w, h)."""
    W, H = size
    out = []
    for x, y, w, h in rects or []:
        px, py = int(x * W) // 2 * 2, int(y * H) // 2 * 2
        pw, ph = max(int(w * W) // 2 * 2, 8), max(int(h * H) // 2 * 2, 8)
        out.append((px, py, min(pw, W - px), min(ph, H - py)))
    return out


def run_job(job_id: str, video_path: str, logo_path: str | None, p: dict):
    output_filename = f"recap_output_{job_id}.mp4"
    srt_filename = f"recap_output_{job_id}.srt"
    output_path = os.path.join(OUTPUT_DIR, output_filename)
    t0 = time.time()
    _job_started[job_id] = t0
    if p.get("output", "dub") != "subtitles" and (nara_tts.job_uses_nara(p) or p.get("nara_full")
                                                  or nara_tts.is_nara(str((p.get("edit") or {}).get("tts_model") or ""))):
        _job_limit[job_id] = max(NARA_HARD_LIMIT, JOB_HARD_LIMIT)
        _simple_words.add(job_id)   # Nara: shortened lines use simple everyday words (fit_text simple=True)
    if p.get("mode") == "story":   # Story Recap: Gemini watches the clip and writes its own narrated recap (story_recap.py)
        return _run_story(job_id, video_path, p, output_path, os.path.join(OUTPUT_DIR, srt_filename), t0)
    temp_paths: list[str] = []
    mode = p.get("mode", "recap")               # "recap" (one narrator voice) | "full" (characters, emotions, original sound)
    dub = p.get("output", "dub") != "subtitles"  # False: keep the original audio, only add Burmese subtitles
    bg_state: dict = {}
    bg_thread = None
    seek_copy = None
    try:
        info = probe_video(video_path)
        video_duration = media_duration(video_path)
        # A source with almost no keyframes makes every 60 s render segment decode the film from the start (754 s render for 360 s,
        # 2026-12-22): make a seekable copy in the background while the job translates / voices (seekfix.py). Device renders draw the
        # picture on the phone, so they only get it when they fall back to the server (that re-render starts it).
        if not p.get("device_render"):
            seek_copy = seekfix.start(video_path)
        fx_kwargs = {}
        budget = min(max(video_duration * 0.9 + JOB_BUDGET_EXTRA, JOB_BUDGET_MIN), JOB_BUDGET_MAX)
        if job_id in _job_limit:   # Nara: the voice runs on our CPU (~3x real time) and the limit is longer: keep time for pre-fit
            budget = max(budget, min(hard_limit(job_id) * 0.55, budget + video_duration * 0.5))
        render_reserve = ((SOUND_SECONDS_PER_VIDEO_SECOND * video_duration + 10.0) if p.get("device_render")
                          else (RENDER_SECONDS_PER_VIDEO_SECOND * video_duration + 20.0))

        def time_left() -> float:
            """Seconds the optional steps may still spend, with the render time already set aside."""
            return budget - (time.time() - t0) - render_reserve
        edit = p.get("edit")  # set when the user edited a finished job in the editor: reuse its transcript + detection
        cuts_pool = cuts_future = None
        detect_future = None   # subtitle detection, running alongside transcription (joined before the render)
        band_ready = threading.Event()   # set once detect_text_regions has answered (or failed): the transcription may read the band
        band_box: dict = {}
        if not edit:  # scene cuts run alongside subtitle detection; they steer the transcript's segment boundaries
            cuts_pool = ThreadPoolExecutor(max_workers=1)
            cuts_future = cuts_pool.submit(detect_cuts, video_path)

        # 1. Where are the source subtitles / watermarks? Only those regions get blurred.
        if edit:
            fx = edit.get("fx") or {}
            if fx.get("subtitle_rect"):
                fx_kwargs["subtitle_rect"] = tuple(fx["subtitle_rect"])
            if fx.get("subtitle_windows") is not None:
                fx_kwargs["subtitle_windows"] = [tuple(w) for w in fx["subtitle_windows"]]
            if fx.get("subtitle_sizes"):
                fx_kwargs["subtitle_sizes"] = fx["subtitle_sizes"]
            fx_kwargs["watermark_rects"] = [tuple(r) for r in fx.get("watermark_rects", [])]
            if fx.get("caption_px"):
                fx_kwargs["caption_px"] = int(fx["caption_px"])
        elif p["blur_subtitles"] or p["remove_watermark"]:
            set_job(job_id, stage="Detecting subtitles", progress=3)

            def _detect() -> dict:
                # Runs alongside transcription (2026-12-11: it used to block it, ~30 s on a 99 s video). Nothing before the render reads
                # these values; they are joined into fx_kwargs just before EffectOptions is built.
                fx_kwargs: dict = {}
                with pipeline_stage("Subtitle Detection"):
                    _detect_into(fx_kwargs)
                return fx_kwargs

            def _detect_into(fx_kwargs: dict) -> None:
                try:
                    try:
                        found = detect_text_regions(video_path, video_duration)
                        band_box["found"] = found
                    finally:
                        band_ready.set()
                    if found["subtitle"]:
                        fx_kwargs["subtitle_rect"] = to_pixels(found["subtitle"], info["width"], info["height"])
                        if found.get("line_height"):   # our captions: only slightly bigger than the original ones
                            fx_kwargs["caption_px"] = int(found["line_height"] * info["height"] * CAPTION_SIZE_FACTOR)
                    fx_kwargs["watermark_rects"] = [
                        to_pixels(r, info["width"], info["height"], 0.01, 0.005) for r in found["watermarks"]
                    ]
                    if found["subtitle"] and p["blur_subtitles"]:
                        # WHEN a subtitle is really there, and HOW BIG it is then (the box fits a 2-line subtitle, not the
                        # biggest one of the video: owner 2026-12-12). A subtitle in (nearly) every sampled frame keeps the
                        # band on the whole time (the windows would be one big window anyway), but its sizes are still used.
                        wins, sizes = subtitle_scan(video_path, video_duration, found["subtitle"])
                        always = (found.get("presence") or 0) >= ALWAYS_SUBTITLE_SHARE
                        if wins is not None and not always:
                            fx_kwargs["subtitle_windows"] = wins
                            print(f"  subtitle on screen in {len(wins)} windows ({sum(b - a for a, b in wins):.0f}s of {video_duration:.0f}s)", flush=True)
                        elif always:
                            print(f"  subtitle seen in {found['presence']:.0%} of the sampled frames: blurring it the whole video", flush=True)
                        if sizes:
                            fx_kwargs["subtitle_sizes"] = sizes_to_pixels(sizes, info["width"], info["height"])
                            print(f"  subtitle blur box sizes: {[list(r) for r in fx_kwargs['subtitle_sizes']['rects']]} (band {list(fx_kwargs['subtitle_rect'])})", flush=True)
                    print(f"  subtitles: {found['subtitle']}  watermarks: {len(found['watermarks'])}", flush=True)
                except Exception as exc:  # OCR unavailable: fall back to the classic lower-third strip
                    print(f"  detection failed ({exc}); using fixed lower-third", flush=True)
                    fx_kwargs["subtitle_rect"] = (0, int(info["height"] * 0.72) // 2 * 2,
                                                  info["width"] // 2 * 2, int(info["height"] * 0.25) // 2 * 2)

            detect_pool = ThreadPoolExecutor(max_workers=1)   # submit copies the job's context: log lines stay with this video
            detect_future = detect_pool.submit(_detect)
            detect_pool.shutdown(wait=False)
        if detect_future is None:
            set_job(job_id, subtitles_detected=bool(fx_kwargs.get("subtitle_rect")))

        # 2. Keep the original music/effects (voice removed) — runs alongside dubbing.
        src_has_audio = has_audio(video_path)
        bg_choice = p.get("background") or ("separate" if p.get("keep_background") else (FULL_MODE_BACKGROUND if mode == "full" else "off"))
        if not dub or not src_has_audio:
            bg_choice = "off"
        warn: list[str] = []
        if p.get("trimmed_from") and not edit:   # the upload was longer than allowed: main.create_job kept only the beginning
            warn.append(f"This video was {round(p['trimmed_from'] / 60, 1):g} minutes long, so only the first "
                        f"{round(p.get('trimmed_to', 0) / 60, 1):g} minutes were used.")
        if p.get("length_mismatch") and not edit:   # the file's header said one length, its content was longer: main.enforce_real_length cut it to the billed length
            clock = lambda sec: f"{int(sec) // 60}:{int(sec) % 60:02d}"
            warn.append(f"This video file says it is {clock(p['length_mismatch']['declared'])} long but contains about "
                        f"{clock(p['length_mismatch']['real'])}, so only the first {clock(p['length_mismatch']['declared'])} were used.")
        # The separated music/effects of a video are cached (an editor re-render of the same video must not run Demucs again).
        bg_cache = os.path.join(OUTPUT_DIR, f"bgcache_{p.get('bg_source_job') or job_id}.wav")
        if bg_choice == "separate" and os.path.isfile(bg_cache):
            bg_state["path"] = bg_cache
        elif bg_choice == "separate":
            def _separate():
                usage.start(job_id)   # the GPU seconds of a speech removal are part of this video's cost
                try:
                    # Free plan: Spleeter on our CPU (costs us nothing); paid plans: Demucs on our GPU (owner, 2026-12-05)
                    free_plan = p.get("plan") == "free"
                    if free_plan:
                        print("  speech removal on this server (Free plan: Spleeter, no GPU)", flush=True)
                    found_path = separate_background(video_path, OUTPUT_DIR, job_id, use_gpu=not free_plan)
                    shutil.copyfile(found_path, bg_cache)
                    bg_state["path"] = bg_cache
                    if not found_path.endswith("_gpu.wav"):
                        _refund_separation("the GPU was not available, Spleeter was used")
                except Exception as exc:
                    bg_state["error"] = str(exc)
                    _refund_separation("speech removal failed")

            def _refund_separation(why):
                # a paid video pays for Demucs on the GPU (credits.separation_units); a fallback gives those credits back (owner, 2026-12-05)
                if p.get("separation_kind") == "gpu" and p.get("separation_credits"):
                    given = db.refund_part(job_id, float(p["separation_credits"]) * 60.0, "separation")
                    if given:
                        print(f"  speech removal: {given / 60:g} credit(s) given back ({why})", flush=True)
            bg_thread = threading.Thread(target=_separate, daemon=True)
            bg_thread.start()

        # 3. Transcribe + translate (an edited job brings its own transcript).
        set_job(job_id, stage="Transcribing and translating", progress=10)
        scene_cut_times: list[float] = []
        skipped_parts: list[tuple[float, float]] = []   # audio Gemini refused to transcribe even in small pieces
        cuts_wanted = None
        if cuts_future:
            # The cuts only steer the transcript (prompt hints + snapping). Decoding a 10-min film took ~2 min on the live server and
            # transcription used to wait for it: now it waits at most CUTS_WAIT_SECONDS; the chunks take whatever is ready when they are
            # sent and the final snapping waits for the rest (it is usually done by then).
            def cuts_wanted(final: bool = False) -> list[float]:
                try:
                    return cuts_future.result(timeout=CUTS_FINAL_WAIT if final else 0)
                except Exception:
                    return []
            try:
                scene_cut_times = cuts_future.result(timeout=CUTS_WAIT_SECONDS)
                print(f"  {len(scene_cut_times)} scene cuts found", flush=True)
                cuts_wanted = None   # ready in time: the plain list, as before
            except FuturesTimeout:
                print(f"  scene cuts still running after {CUTS_WAIT_SECONDS:.0f}s: transcribing without waiting", flush=True)
            except Exception as exc:
                print(f"  scene cut detection failed ({exc}); continuing without", flush=True)
                cuts_wanted = None
            cuts_pool.shutdown(wait=False)
        if edit:
            detected_source_language = edit.get("source_language")
            segments = [{"start": float(e["start"]), "translated_text": e["text"].strip(),
                         "source_text": e.get("source_text", ""), "tempo": e.get("tempo"),
                         "speaker": e.get("speaker"), "emotion": e.get("emotion"), "style": e.get("style"),
                         "gender": ((edit.get("speakers") or {}).get(e.get("speaker")) or {}).get("gender")}
                        for e in edit["segments"] if (e.get("text") or "").strip()]
            for k, sg in enumerate(segments):   # a line added in the editor speaks with the previous line's character
                if not sg["speaker"] and mode == "full":
                    sg["speaker"] = segments[k - 1]["speaker"] if k else None
            if not segments:
                raise RuntimeError("The edited project has no lines.")
        with pipeline_stage("Transcribe + Translate"):
            primary = dub_provider()
            hint_until = time.monotonic() + SUBTITLE_HINT_WAIT
            hint_said: set = set()

            def subtitle_hint(start: float, end: float) -> str:
                """The burned-in subtitles between start and end, as a prompt note (subtitle_text.py), or "" (no band yet / none / not
                Chinese or English). Waits for the band at most until SUBTITLE_HINT_WAIT seconds after transcription started."""
                if not band_ready.wait(timeout=max(0.0, hint_until - time.monotonic())):
                    if "late" not in hint_said:
                        hint_said.add("late")
                        print(f"  subtitle band not ready {SUBTITLE_HINT_WAIT:.0f}s into transcription: parts go without the subtitle text", flush=True)
                    return ""
                found = band_box.get("found") or {}
                if not found.get("subtitle") or not subtitle_text.readable(found.get("texts")):
                    if found.get("subtitle") and "unreadable" not in hint_said:
                        hint_said.add("unreadable")
                        print("  subtitle band is not Chinese / English: transcribing from the audio only", flush=True)
                    return ""
                t = time.time()
                lines = subtitle_text.read_band(video_path, found["subtitle"], start, end)
                print(f"  subtitle text {start:.0f}-{end:.0f}s: {len(lines)} lines read in {time.time() - t:.1f}s", flush=True)
                return subtitle_text.prompt_note(lines, start)

            hint = subtitle_hint if (SUBTITLE_HINT_WAIT > 0 and detect_future is not None) else None
            runners = {
                "local": lambda: local_dub.dub(video_path, p["target_language"]),
                "elevenlabs": lambda: elevenlabs_dub(video_path, p["target_language"]),
                "gemini": lambda: gemini_dub.dub(video_path, p["target_language"], retries=3, scene_cuts=cuts_wanted or scene_cut_times,
                                                 skipped=skipped_parts, max_seconds=video_duration + 2.0,
                                                 check=lambda: check_cancelled(job_id), hint=hint),
            }
            # Standard voices (Moe Moe / Ko Ko, Nara) are chosen by GENDER only: the whole-film "who speaks" pass (one request over the
            # whole audio BEFORE the parts, 1-2 min on a 10-min film) buys nothing there, so per-part labels merged afterwards are used
            # (owner, 2026-12-04). High quality keeps the roster (one voice per character must stay the same all film).
            speaker_mode = "unify" if p.get("voice_quality") == "standard" else None
            if mode == "full":
                runners["gemini"] = lambda: gemini_dub.dub(video_path, p["target_language"], retries=3,
                                                           scene_cuts=cuts_wanted or scene_cut_times, mode="full", skipped=skipped_parts,
                                                           max_seconds=video_duration + 2.0, speaker_mode=speaker_mode,
                                                           check=lambda: check_cancelled(job_id), hint=hint)
                primary = "gemini"   # only the Gemini path knows speakers, emotions and the natural-Burmese rules
            order = [primary] + [n for n in ("elevenlabs", "gemini", "local") if n != primary]  # local last: slow, weakest Burmese
            if os.getenv("DUB_FALLBACK", "").lower() not in ("1", "true"):
                order = [primary]  # fail fast: ElevenLabs costs credits and the local model takes many minutes
            if not os.getenv("ELEVENLABS_API_KEY"):
                order = [n for n in order if n != "elevenlabs"]
            if edit:
                order = []
            for i, name in enumerate(order):
                try:
                    detected_source_language, segments = runners[name]()
                    break
                except (JobCancelled, JobTooSlow):   # Cancel / time limit: never try another provider
                    raise
                except Exception as exc:
                    if i == len(order) - 1:
                        raise
                    print(f"  {name} transcribe/translate failed ({exc}); trying {order[i + 1]}", flush=True)
        segments.sort(key=lambda s: s["start"])
        if cuts_wanted and not scene_cut_times:   # the cuts finished during transcription (the project keeps them for the editor)
            scene_cut_times = cuts_wanted()
            print(f"  {len(scene_cut_times)} scene cuts found (during transcription)", flush=True)

        if dub and voxcpm_tts.is_vox(p.get("reserved_model")) and not edit:
            # THE wake-up of a new video (not at upload: transcription takes 1-3 min, longer than a short idle timeout, so a worker
            # woken then idled, billed, and slept again: real runs 2026-12-01 waited 75-90 s for a cold start). The cold start
            # (~60 s) now overlaps casting + pre-fit.
            voxcpm_tts.wake(min_gap=30)
        # 3b. Casting (before pre-fit, which predicts each line with its own voice's speed): every line gets its voice.
        # Full movie: one fixed voice per character (the most talkative one gets
        # the voice the user picked); lines with a clear emotion get a delivery direction (capped: one request each).
        speakers = None
        chooser = None
        if mode == "full" and dub:
            known = {sid: v["voice"] for sid, v in ((edit or {}).get("speakers") or {}).items()}
            suggested = {} if (edit or tts_provider() != "gemini" or os.getenv("LLM_CASTING", "1") == "0" or p.get("voice_quality") == "standard") \
                else casting.llm_choice(segments)   # one text request; editor re-renders keep the voices they have. Set B uses only
                                                    # its look picks (creatures, animals, baby: casting._assign_narrators)
            speakers = casting.assign_voices(segments, p["voice_type"], known, suggested)
            if p.get("voice_quality") == "standard" and not edit and nara_tts.job_uses_nara(p):
                _cast_nara(segments, speakers, p["voice_type"])   # NARA_FULL_MOVIE=1 (later option): characters by gender on Nara
            print("  casting: " + ", ".join(f"{sid}={v['voice']} ({v['lines']} lines)" for sid, v in speakers.items()), flush=True)
            if p.get("emotion", True) and tts_provider() in ("gemini", "fake") and not edit:
                cand = [i for i, sg in enumerate(segments) if gemini_dub.EMOTIONS.get(sg.get("emotion") or "neutral")
                        and not looks.is_look(sg.get("voice"))]
                if len(cand) > EMOTION_MAX:
                    cand = [cand[int(k * len(cand) / EMOTION_MAX)] for k in range(EMOTION_MAX)]
                for i in cand:
                    segments[i]["style"] = gemini_dub.EMOTIONS[segments[i]["emotion"]]
                print(f"  emotions: {len(cand)} lines get a delivery direction", flush=True)
        else:
            for sg in segments:
                sg["voice"] = p["voice_type"]

        # 3c. Shorten lines that will not fit their scene BEFORE paying for any voice.
        voice_model = dict(edit["voice_model"]) if edit and edit.get("voice_model") else (
            dict(voxcpm_tts.GPU_MODEL) if voxcpm_tts.is_vox(p.get("reserved_model")) else duration_model.default_for(p.get("voice_quality"), p.get("voice_type")))
        stretch = fit_stretch(p)
        if p["fit_translation"] and fit_available() and not edit and dub:
            set_job(job_id, stage="Shortening long lines to fit their scenes", progress=31)
            if voxcpm_tts.is_vox(p.get("reserved_model")):
                voxcpm_tts.wake(min_gap=30)   # keeps the worker warm through a long casting / pre-fit step
            with pipeline_stage("Pre-fit Translation"):
                try:
                    prefit_segments(segments, video_duration, job_id, p["target_language"], voice_model, time_left, stretch)
                except (JobCancelled, JobTooSlow, gemini_tts.QuotaExceeded):
                    raise
                except Exception as exc:   # optional polishing: the film is still made without it
                    print(f"  pre-fit failed ({exc}); continuing without it", flush=True)

        if dub:
            # 4. Voice-over.
            with pipeline_stage(f"Voiceover ({_voice_engine(p)})"):
                if tts_provider() == "gemini" and not nara_tts.job_uses_nara(p):
                    gemini_tts._get_client()  # create the shared client before worker threads start
                done = [0]

                def _progress(count: int):
                    done[0] += count
                    set_job(job_id, stage=f"Voice-over {done[0]}/{len(segments)}",
                            progress=35 + int(25 * done[0] / len(segments)))

                set_job(job_id, stage=f"Voice-over 0/{len(segments)}", progress=35)  # show the new step right away
                # GPU narrator voice (VoxCPM2) for videos admitted with it (capacity.decide) and edits of such videos.
                gpu_model = (edit or {}).get("tts_model") if edit else p.get("reserved_model")
                gpu = voxcpm_tts.is_vox(gpu_model) and voxcpm_tts.enabled() \
                    and all(voxcpm_tts.is_gpu_voice(sg["voice"]) for sg in segments)
                if voxcpm_tts.is_vox(gpu_model) and not gpu:
                    _plan_gemini_fallback_or_fail(p, "the GPU voice is switched off")

                def _lookup(cache_model):
                    done[0] = 0
                    todo, paths = [], {}   # lines that really need the voice: unchanged lines come from the clip cache
                    for i, sg in enumerate(segments):
                        path = os.path.join(OUTPUT_DIR, f"voice_{job_id}_{i + 1}{audio_ext()}")
                        if path not in temp_paths:
                            temp_paths.append(path)
                        if storage.fetch_clip(clip_name(sg["translated_text"], clip_voice(sg["voice"], model=cache_model), sg.get("style")), path):
                            sg["audio_path"], sg["audio_dur"] = path, media_duration(path)
                            _progress(1)
                        else:
                            todo.append(i)
                            paths[i] = path
                    print(f"  voice-over: {len(todo)} lines to voice ({len(segments) - len(todo)} from cache)", flush=True)
                    return todo, paths

                blocked_idx: list[int] = []
                chooser = None
                nara_job = nara_tts.job_uses_nara(p)
                if nara_job and not nara_tts.enabled():
                    raise RuntimeError("The Standard voice engine (Nara) is not available on this server right now.")
                if nara_job and not edit:
                    import voice_check
                    if voice_check.enabled():
                        _checkers[job_id] = voice_check.Checker()
                if gpu:
                    todo, paths = _lookup(voxcpm_tts.MODEL)
                    t_texts = [segments[i]["translated_text"] for i in todo]
                    t_voices = [segments[i]["voice"] for i in todo]
                    t_styles = [None] * len(todo)
                    try:
                        chooser = voxcpm_tts.Engine()
                        durs = voice_many(t_texts, [paths[i] for i in todo], t_voices, voice_model, job_id, _progress, chooser, t_styles) if todo else []
                    except voxcpm_tts.Unavailable as exc:   # the WHOLE video falls back (one voice from start to end)
                        _plan_gemini_fallback_or_fail(p, str(exc))
                        print(f"  GPU voice not available ({exc}); voicing the whole video with the standby voice", flush=True)
                        gpu, chooser = False, None
                        for sg in segments:
                            sg["voice"] = voxcpm_tts.fallback_voice(sg["voice"])
                        for sp in (speakers or {}).values():   # full movie (Voice set B): the characters keep their gender
                            sp["voice"] = voxcpm_tts.fallback_voice(sp["voice"])
                        p["voice_type"] = voxcpm_tts.fallback_voice(p["voice_type"])
                        if edit:
                            edit = {**edit, "tts_model": None}
                if not gpu:
                    todo, paths = _lookup((edit or {}).get("tts_model"))
                    t_texts = [segments[i]["translated_text"] for i in todo]
                    t_voices = [segments[i]["voice"] for i in todo]
                    t_styles = [segments[i].get("style") for i in todo]
                    groups = len(plan_batches(t_texts, t_voices, t_styles))
                    reserved = p.get("reserved_model") if not voxcpm_tts.is_vox(p.get("reserved_model")) else None
                    if nara_job:   # our CPU voice: one engine, no request quota, never another engine mid-video
                        chooser = nara_tts.Engine()
                    else:
                        chooser = (tts_pool.Chooser(groups + max(4, groups // 3), (edit or {}).get("tts_model") or reserved or None, job_id, p.get("voice_quality"))
                                   if tts_provider() == "gemini" and todo else None)   # + room for the fit rewrites
                    durs = voice_many(t_texts, [paths[i] for i in todo], t_voices, voice_model, job_id, _progress, chooser, t_styles,
                                      blocked_idx)
                for i, d, st in zip(todo, durs, t_styles):
                    segments[i]["audio_path"], segments[i]["audio_dur"], segments[i]["style"] = paths[i], d, st
                for k in blocked_idx:   # silent lines: not cached, not fitted, reported
                    segments[todo[k]]["silent"] = True
                    segments[todo[k]]["style"] = None
                if len(blocked_idx) > max(5, 0.25 * len(todo)):
                    raise RuntimeError(f"The voice service failed or refused {len(blocked_idx)} of {len(todo)} lines, so the "
                                       "film would be mostly silent. Please try again later.")
                if blocked_idx:
                    when = ", ".join(f"{segments[todo[k]]['start']:.0f}s" for k in blocked_idx[:8])
                    warn.append(f"The voice service refused {len(blocked_idx)} line(s) for policy reasons, so they stay silent "
                                f"(subtitles still show), at: {when}. Reword them in the editor and re-render.")

            # 5. Make each line fit its scene.
            if p["fit_translation"] and fit_available() and not edit and dub:
                set_job(job_id, stage="Fitting translation to scene timing", progress=62)
                with pipeline_stage("Fit Translation To Timing"):
                    voice_model = duration_model.fit([(sg["translated_text"], sg["audio_dur"] / voxcpm_tts.speed_factor(sg.get("voice")))
                                                       for sg in segments], voice_model)
                    print(f"  voice duration model: {voice_model['a']:.3f}s/syllable + {voice_model['b']:.2f}s", flush=True)
                    try:
                        fit_segments_to_slots(segments, video_duration, job_id, p["voice_type"], p["target_language"],
                                              temp_paths, voice_model, time_left, chooser, stretch)
                    except (JobCancelled, JobTooSlow, gemini_tts.QuotaExceeded):
                        raise
                    except Exception as exc:   # optional polishing: keep the lines as they are
                        print(f"  fitting failed ({exc}); continuing without further fitting", flush=True)

            for sg in segments:  # keep rewritten (fitted) clips too
                if "_fit" in sg["audio_path"]:
                    storage.put_clip(sg["audio_path"], clip_name(sg["translated_text"], clip_voice(sg["voice"], sg["audio_path"]), sg.get("style")))

        else:   # subtitles only: no voice, the video keeps its own sound and timing
            for k, sg in enumerate(segments):
                nxt = segments[k + 1]["start"] if k + 1 < len(segments) else video_duration
                sg["audio_path"] = ""
                sg["audio_dur"] = round(max(min((sg.get("end") or nxt) - sg["start"], nxt - sg["start"]), 0.2), 2)

        voice_check_summary = _voice_check_results(job_id, segments) if dub else None
        # 6. Sync timeline + render.
        set_job(job_id, stage="Building sync timeline", progress=68)
        scenes = plan_source_timing(segments, video_duration) if not dub else plan_timeline(
            segments,
            video_duration,
            SyncOptions(
                allow_speedup=p["allow_voice_speedup"],
                max_speedup=min(max(p["max_voice_speedup"], 1.0), MAX_SPEEDUP_CAP, RECAP_MAX_SPEEDUP if mode == "recap" else MAX_SPEEDUP_CAP),
                min_video_speed=min(max(p["min_video_speed"], 0.5), 1.0),
                min_manual_tempo=1.0 if mode == "recap" else 0.7,   # recap: the editor never slows a voice below 1x (owner 2026-12-15)
            ),
        )
        if dub and nara_tts.is_engine(chooser) and NARA_NATIVE_SPEED:
            set_job(job_id, stage="Adjusting voice speed", progress=69)
            with pipeline_stage("Nara native speed"):
                native_speed(segments, scenes, job_id, temp_paths, reserve=render_reserve,
                             min_video_speed=min(max(p["min_video_speed"], 0.5), 1.0))
        for scene in scenes:
            if scene.audio_index is not None:
                print(f"  src {scene.src_start:.2f}-{scene.src_end:.2f}s -> out {scene.out_start:.2f}s "
                      f"+{scene.out_len:.2f}s [{scene.action}]", flush=True)

        bg_path, duck = bg_state.get("path"), False
        if bg_choice == "original":   # keep the film's own music and sounds, lowered while the characters speak
            bg_path, duck = video_path, True
        if bg_thread:
            set_job(job_id, stage="Separating background music", progress=70)
            bg_thread.join(timeout=max(budget - (time.time() - t0) - 0.5 * render_reserve, 30.0))
            if "path" not in bg_state:
                why = bg_state.get("error") or "it was still running when the time budget ran out"
                print(f"  background separation failed: {why}", flush=True)
                if mode == "full":   # the film's own sound, lowered under the voice, is better than silence
                    bg_choice, bg_path, duck = "original", video_path, True
                    warn.append("The original speech could not be removed from the film's sound in time, so the original "
                                "audio is kept quietly under the Burmese voice instead.")

        if detect_future is not None:   # started before transcription; usually long finished by now
            check_cancelled(job_id)
            fx_kwargs.update(detect_future.result())
            set_job(job_id, subtitles_detected=bool(fx_kwargs.get("subtitle_rect")))
        out_size = _out_size(p.get("aspect", "original"), info, p.get("resolution", 1080))
        effects = EffectOptions(
            blur_subtitles=p["blur_subtitles"],
            blur_watermark=p["remove_watermark"],
            flip_h=p["enable_flip"],
            flip_v=p["flip_vertical"],
            speed=p["video_speed"],
            brightness=min(max(p["brightness"], -1.0), 1.0),
            contrast=min(max(p["contrast"], 0.0), 2.0),
            saturation=min(max(p["saturation"], 0.0), 3.0),
            logo_path=logo_path,
            logo_width_frac=min(max(p["logo_size"], 0.05), 0.5),
            logo_position=p["logo_position"],
            logo_above_captions=bool(p.get("logo_above_subtitle")),
            logo_xy=((p["logo_x"], p["logo_y"]) if p.get("logo_x", -1) >= 0 and p.get("logo_y", -1) >= 0 else None),
            extra_blur_rects=_manual_blur_pixels(p.get("manual_blurs"), out_size or (info["width"], info["height"])),
            out_size=out_size, fit_mode=p.get("fit_mode", "blur"),
            pan_x=float(p.get("pan_x", 0.5)), pan_y=float(p.get("pan_y", 0.5)),
            zoom=float(p.get("zoom") or 1.0), auto_zoom=bool(p.get("auto_zoom")),
            border_frac=float(p.get("border") or 0.0), border_color=str(p.get("border_color") or "#ffffff"),
            captions=p["enable_subtitles"],
            caption_style=p.get("caption_style"),
            background_path=bg_state.get("path") if not duck else bg_path,
            duck_background=duck,
            background_volume=float(p["bg_volume"]) if p.get("bg_volume") is not None else (0.3 if duck else 0.8),
            source_audio=(not dub and src_has_audio),
            **fx_kwargs,
        )
        check_cancelled(job_id)
        device = bool(p.get("device_render"))
        # device render: the server only builds the sound here; the picture is drawn on the user's device afterwards
        render_stage = "Preparing the sound" if device else "Rendering video"
        set_job(job_id, stage=render_stage, progress=75)
        if p.get("enable_subtitles", True) and not burmese_font_available():   # without it every Burmese letter is drawn as an empty box
            print("  WARNING: no Burmese font found on this server: the subtitles will be drawn as boxes (set BURMESE_FONT_PATH or add backend/fonts)", flush=True)
            warn.append("The Burmese subtitle font is missing on the server, so the subtitles may show as boxes. The owner has been informed.")

        def render_progress(done: int, total: int):   # one step per finished segment, so the time-left estimate follows the render
            set_job(job_id, stage=render_stage, progress=75 + int(23 * done / max(total, 1)))

        with pipeline_stage("Voice track (device render)" if device else "FFmpeg Render"):
            if device:   # the phone draws the picture: the server only mixes the sound, in the same filter graph as a full render
                audio_path = os.path.join(OUTPUT_DIR, f"{job_id}_voice.m4a")
                result = render_audio(video_path, segments, scenes, effects, audio_path, OUTPUT_DIR, job_id, on_progress=render_progress)
                device_plan_data = device_plan(info, scenes, effects, result["cues"], result["duration"])
            else:
                result = None
                render_src = seek_copy.path(on_wait=lambda: set_job(job_id, stage="Preparing the video", progress=75)) if seek_copy else video_path
                if render_src != video_path:
                    set_job(job_id, stage=render_stage, progress=75)
                if gpu_render.wanted(long_part=bool(p.get("long_id"))):   # Long video parts, or overflow when this server is busy
                    set_job(job_id, stage=render_stage, progress=76)
                    try:
                        result = gpu_render.render(render_src, segments, scenes, effects, output_path, OUTPUT_DIR, job_id,
                                                   check=lambda: check_cancelled(job_id))
                    except gpu_render.Unavailable as exc:
                        print(f"  GPU render not used ({exc}); rendering on this server", flush=True)
                        set_job(job_id, stage=render_stage, progress=76)
                if result is None:
                    with gpu_render.local_render():
                        result = render(render_src, segments, scenes, effects, output_path, OUTPUT_DIR, job_id, on_progress=render_progress)
            music_file = bg_music.path_of(p.get("bg_music"))
            if music_file:   # the user's background music (CC0 library), under the finished sound: server and device renders alike
                try:
                    mix_music(audio_path if device else output_path, music_file, volume=bg_music.clean_volume(p.get("bg_music_volume", bg_music.DEFAULT_VOLUME)),
                              loop=True, duration=result["duration"])
                except Exception as exc:   # noqa: BLE001 never fail a video for its music
                    print(f"  background music failed ({exc}); continuing without", flush=True)
                    warn.append("The background music could not be added to this video.")
            elif p.get("soft_music") and not device:   # optional quiet pad under everything
                try:
                    tone = os.path.join(OUTPUT_DIR, f"{job_id}_tone.wav")
                    temp_paths.append(tone)
                    make_soft_tone(tone, result["duration"])
                    mix_music(output_path, tone)
                except Exception as exc:
                    print(f"  soft music failed ({exc}); continuing without", flush=True)
        if device:   # stored only now: the background music above is mixed into this file first (s3 removes the local copy)
            audio_key = storage.put_output(audio_path)
        srt_path = os.path.join(OUTPUT_DIR, srt_filename)
        write_srt(result["cues"], srt_path)
        video_key = None if device else storage.put_output(output_path)  # s3: uploads and removes the local copy
        srt_key = storage.put_output(srt_path)

        voice_model = duration_model.fit([(sg["translated_text"], sg["audio_dur"] / voxcpm_tts.speed_factor(sg.get("voice")))
                                                       for sg in segments], voice_model)
        by_index = {sc.audio_index: sc for sc in scenes if sc.audio_index is not None}
        if chooser is not None and chooser.switches and VOICE_SWITCH_WARNING not in warn:
            warn.append(VOICE_SWITCH_WARNING)   # shown with the result (English + Burmese): the voice changed mid-video
        project = {
            "voice_model": voice_model,
            "voice": p["voice_type"],
            "tts_model": chooser.get() if chooser else (edit or {}).get("tts_model"),
            "source_language": detected_source_language,
            "source_duration": video_duration,
            "max_voice_speedup": p["max_voice_speedup"],
            "cuts": scene_cut_times or (edit or {}).get("cuts", []),
            "mode": mode,
            "output": "dub" if dub else "subtitles",
            "speakers": speakers,
            **({"voice_check": voice_check_summary} if voice_check_summary else {}),
            "fx": {"subtitle_rect": list(fx_kwargs["subtitle_rect"]) if fx_kwargs.get("subtitle_rect") else None,
                   "caption_px": fx_kwargs.get("caption_px"),
                   "watermark_rects": [list(r) for r in fx_kwargs.get("watermark_rects", [])],
                   "subtitle_windows": [list(w) for w in fx_kwargs["subtitle_windows"]] if fx_kwargs.get("subtitle_windows") is not None else None,
                   "subtitle_sizes": fx_kwargs.get("subtitle_sizes"),
                   "bg_volume": effects.background_volume, "bg_ducked": bool(duck),
                   "caption_style": caption_style(p.get("caption_style"))},
            "segments": [
                {"id": i, "start": round(sg["start"], 2), "text": sg["translated_text"],
                 "source_text": sg.get("source_text", ""), "tempo": sg.get("tempo"),
                 "speaker": sg.get("speaker") if mode == "full" else None, "emotion": sg.get("emotion"),
                 "style": sg.get("style"),
                 "audio_dur": round(sg["audio_dur"], 2),
                 **({"voice_check": sg["voice_check"]} if sg.get("voice_check") is not None else {}),
                 **({"slot": round(sc.src_end - sc.src_start, 2), "out_start": round(sc.out_start, 2),
                     "out_len": round(sc.out_len, 2), "action": sc.action, "applied_tempo": round(sc.tempo * sc.native_tempo, 2)}
                    if (sc := by_index.get(i)) else {})}
                for i, sg in enumerate(segments)
            ],
        }
        print(f"[job {job_id}] finished in {time.time() - t0:.0f}s for a {video_duration:.0f}s video (budget {budget:.0f}s)", flush=True)
        set_job(
            job_id,
            status="done",
            stage="Done",
            progress=100,
            run_seconds=round(time.time() - t0, 1),
            result={
                "source_language": detected_source_language,
                "target_language": p["target_language"],
                "source_duration": video_duration,
                "output_duration": result["duration"],
                "subtitles_detected": bool(fx_kwargs.get("subtitle_rect")),
                "background_kept": "path" in bg_state or bg_choice == "original",
                "warnings": warn + ([f"Gemini refused to transcribe {len(skipped_parts)} short part(s) of this video "
                              f"({', '.join(f'{a:.0f}-{b:.0f}s' for a, b in skipped_parts[:6])}); those parts have no "
                              "translation. Add lines there in the editor."] if skipped_parts else []),
                "transcript": " ".join(s["translated_text"] for s in segments),
                "timeline": [
                    {"source_start": sc.src_start, "source_end": sc.src_end, "output_start": sc.out_start,
                     "output_length": sc.out_len, "action": sc.action, "text": sc.text}
                    for sc in scenes
                ],
                "project": project,         # what the editor loads
                "video_file": video_key,   # the API turns these into signed URLs when the client asks
                **({"device_plan": device_plan_data, "audio_file": audio_key} if device else {}),
                "subtitle_file": srt_key,
            },
        )
    except JobCancelled:
        print(f"[job {job_id}] cancelled by the user", flush=True)
    except gemini_tts.QuotaExceeded as exc:
        print(f"[job {job_id}] stopped: {exc}", flush=True)
        update_job(job_id, status="error", error=str(exc))
    except ElevenLabsRateLimited:
        update_job(job_id, status="error", error="ElevenLabs rate-limited this dubbing request. Please retry later.")
    except Exception as exc:
        print(f"[job {job_id}] FAILED: {exc}", flush=True)
        update_job(job_id, status="error", error=f"Recap generation failed: {exc}", error_detail=traceback.format_exc()[-8000:])
    finally:
        _job_started.pop(job_id, None)
        _job_limit.pop(job_id, None)
        _simple_words.discard(job_id)
        if bg_thread:
            bg_thread.join(timeout=5)
            cleanup_separation(OUTPUT_DIR, job_id)
        for temp_path in temp_paths:
            if os.path.exists(temp_path):
                os.remove(temp_path)





STORY_STEPS = {   # story_recap step -> (progress %, stage text the app shows)
    "prepare": (3, "Reading the video"), "watch": (10, "Watching the video"), "plan": (30, "Planning the story"),
    "script": (38, "Writing the narration"), "check": (46, "Checking the facts"), "voice": (55, "Voiceover"),
    "fit": (70, "Fitting the voice to the scenes"), "edit": (76, "Editing the scenes"), "render": (80, "Rendering video"),
}


def _run_story(job_id: str, video_path: str, p: dict, output_path: str, srt_path: str, t0: float):
    """Story Recap (owner, 2026-12-06): a raw drama clip -> an edited Burmese narrated recap. The whole run is story_recap.StoryRun
    (the command-line prototype), in this job's own work folder; Nara voice only, server render, no editor project."""
    import json
    import story_recap
    work = os.path.join(OUTPUT_DIR, f"story_{job_id}")
    def on_step(name):
        pct, stage = STORY_STEPS.get(name, (None, None))
        if pct is not None:
            set_job(job_id, stage=stage, progress=pct)   # raises JobCancelled / JobTooSlow like every other step
    try:
        run = story_recap.StoryRun(video_path, work, minutes=float(p.get("story_minutes") or 2), voice=p.get("voice_type") or "su",
                                   resolution=int(p.get("resolution") or 720), job_id=job_id, on_step=on_step,
                                   log=lambda m: print(f"  {m}", flush=True))
        summary = run.run()
        r = summary["result"]
        shutil.copyfile(r["video"], output_path)
        shutil.copyfile(r["srt"], srt_path)
        video_key, srt_key = storage.put_output(output_path), storage.put_output(srt_path)
        lines = []
        try:
            with open(os.path.join(work, "fit.json"), encoding="utf-8") as f:
                lines = [l.get("text", "") for l in json.load(f).get("lines", [])]
        except Exception:
            pass
        warn = []
        if p.get("trimmed_from"):
            warn.append(f"This video was {round(p['trimmed_from'] / 60, 1):g} minutes long, so only the first "
                        f"{round(p.get('trimmed_to', 0) / 60, 1):g} minutes were used.")
        print(f"[job {job_id}] story recap finished in {time.time() - t0:.0f}s: {r['seconds']}s, {r['lines']} lines, "
              f"{summary.get('requests')} text requests", flush=True)
        set_job(job_id, status="done", stage="Done", progress=100, run_seconds=round(time.time() - t0, 1), result={
            "source_duration": summary.get("result", {}).get("source_seconds") or p.get("video_seconds"),
            "output_duration": r["seconds"], "target_language": p.get("target_language", "my"),
            "warnings": warn, "transcript": " ".join(lines), "story": {"lines": lines, "doubtful": len(summary.get("doubtful_lines") or [])},
            "project": None, "video_file": video_key, "subtitle_file": srt_key,
        })
    except JobCancelled:
        print(f"[job {job_id}] cancelled by the user", flush=True)
    except SystemExit as exc:   # the prototype stops with SystemExit (no Nara voice, clip too long): a normal failed video here
        print(f"[job {job_id}] FAILED: {exc}", flush=True)
        update_job(job_id, status="error", error=f"Story recap failed: {exc}")
    except Exception as exc:
        print(f"[job {job_id}] FAILED: {exc}", flush=True)
        update_job(job_id, status="error", error=f"Story recap failed: {exc}", error_detail=traceback.format_exc()[-8000:])
    finally:
        _job_started.pop(job_id, None)
        _job_limit.pop(job_id, None)
        _simple_words.discard(job_id)
        shutil.rmtree(work, ignore_errors=True)


def run_job_by_id(job_id: str):
    """Queue entry point: load the job from the database, fetch its files, run, clean up."""
    with Session() as sess:
        job = sess.get(Job, job_id)
        if job is None:
            return
        params, input_key, logo_key, status = dict(job.params or {}), job.input_key, job.logo_key, job.status
    long_id = params.get("long_id")   # parts of a Long video: at most LONG_VIDEO_PARALLEL of one film at a time
    if long_id:
        import long_video
        if status != "queued":
            return
        if not long_video.try_slot(long_id, job_id):
            threading.Timer(NARA_RETRY_SECONDS, _requeue, (job_id,)).start()
            return
        if long_video.PARALLEL and params.get("long_index") == 0:
            gpu_render.wake()   # the GPU's start-up runs while the first parts are translated
    try:
        _run_with_slots(job_id, params, input_key, logo_key, status)
    finally:
        if long_id:
            long_video.release(long_id, job_id)


def _run_with_slots(job_id: str, params: dict, input_key, logo_key, status):
    nara_slot = nara_tts.job_uses_nara(params)
    if nara_slot:
        if status != "queued":   # cancelled (or already started by another try) while waiting for a Nara slot
            return
        if not nara_tts.try_job_slot(job_id):   # all Nara slots busy: stay queued, try again soon WITHOUT holding this worker
            threading.Timer(NARA_RETRY_SECONDS, _requeue, (job_id,)).start()
            return
    try:
        try:
            set_job(job_id, status="running", stage="Starting", progress=1, started_at=time.time())
        except JobCancelled:  # cancelled while waiting in the queue
            return
        _run_job_by_id(job_id, params, input_key, logo_key)
    finally:
        _checkers.pop(job_id, None)   # a failed video's voice check is dropped
        if nara_slot:
            nara_tts.release_job_slot(job_id)


NARA_RETRY_SECONDS = float(os.getenv("NARA_RETRY_SECONDS", "5"))


def _requeue(job_id: str):
    import jobs_queue
    try:
        jobs_queue.enqueue(job_id)
    except Exception as exc:
        print(f"[job {job_id}] could not be put back in line: {exc}", flush=True)


def _use_user_key(job_id: str):
    import user_keys
    from db import Session as _S, Job as _J, User as _U
    with _S() as s:
        job = s.get(_J, job_id)
        owner = s.get(_U, job.user_id) if job else None
        key = user_keys.decrypt(owner.gemini_key_enc) if owner else None
    if not key:
        raise user_keys.KeyFailed("the user's Gemini key is missing (removed or changed after upload)")
    user_keys.use(owner.id, key)
    print("  Gemini text on the user's own key (Free plan)", flush=True)


def _run_job_by_id(job_id: str, params: dict, input_key, logo_key):
    video_path = logo_path = None
    usage.install()
    joblog.install()   # keep what is printed for this video, shown in the admin's video details
    usage.start(job_id)   # every Gemini / Claude answer from here on is counted for this video
    try:
        if params.get("user_key"):   # Free plan: this video's Gemini text requests go on the user's OWN key (user_keys.py), never ours
            _use_user_key(job_id)
        video_path = storage.fetch(input_key)
        logo_path = storage.fetch(logo_key, LOGOS_DIR) if logo_key else None
        run_job(job_id, video_path, logo_path, params)
    except Exception as exc:  # e.g. the upload could not be fetched
        print(f"[job {job_id}] FAILED before start: {exc}", flush=True)
        update_job(job_id, status="error", error=f"Recap generation failed: {exc}", error_detail=traceback.format_exc()[-8000:])
    finally:
        usage.flush(job_id, force=True)   # also for failed / cancelled videos: their tokens were paid
        usage.forget(job_id)
        try:
            from db import save_log
            save_log(job_id)
        except Exception:
            pass
        # Keep the stored source until the retention window ends (storage.cleanup / bucket lifecycle rule):
        # the editor re-renders from it. Only the temporary local copies fetched from s3 are removed.
        if storage.BACKEND == "s3":
            for path in (video_path, logo_path):
                storage.delete_local(path)
            seekfix.remove(video_path)   # its seekable copy, if one was made, sits next to the temporary download


def preview_line(text: str, voice: str, style: str | None, model: dict, preferred_model: str | None = None, quality: str | None = None) -> str:
    """Voice ONE line right now (editor preview). The clip goes into the same cache the render uses
    (key = voice + text + style), so pressing Apply afterwards does not pay for it again. Returns the clip's local path."""
    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "preview" + audio_ext())
    if storage.fetch_clip(clip_name(text, clip_voice(voice, model=preferred_model), style), path):
        return path
    if nara_tts.is_nara_voice(voice):
        chooser = nara_tts.Engine()   # our CPU voice (Standard): the same engine as the video
    elif voxcpm_tts.is_vox(preferred_model) and voxcpm_tts.is_gpu_voice(voice):
        chooser = voxcpm_tts.Engine()   # a GPU-voiced video: preview in the same voice (fails while the GPU is down)
    else:
        chooser = tts_pool.Chooser(1, preferred_model if not voxcpm_tts.is_vox(preferred_model) else None, quality=quality) \
            if tts_provider() == "gemini" else None
    styles = [style]
    voice_many([text], [path], [voice], model, "", None, chooser, styles)
    if styles[0] != style:   # the direction was read aloud / bent the pitch and was dropped: also cache the plain clip under the old key
        storage.put_clip(path, clip_name(text, clip_voice(voice, path), style))
    return path
