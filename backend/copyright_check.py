"""Copyright check of a finished video (owner, 2026-12-05): a RISK ESTIMATE before the creator posts it on YouTube / TikTok / Facebook.

Nobody outside can query the platforms' own systems (YouTube Content ID, Facebook Rights Manager, TikTok), so this is an estimate
made of three parts:
1. MUSIC: the finished video's sound is cut into short pieces and each piece is sent to ACRCloud's music recognition
   (`/v1/identify`, a paid account: ACRCLOUD_HOST, ACRCLOUD_ACCESS_KEY, ACRCLOUD_ACCESS_SECRET). Known songs come back with title,
   artist and the place in our video. Without the keys this part says "not checked" (the rest still runs).
2. PICTURE: ~8 frames go to Gemini (text_models chain) which lists visible TV-station logos, other platforms' watermarks, channel
   names and brand logos.
3. SETTINGS: how the video was made (original soundtrack kept or removed, original subtitles / watermark blurred).

Result: low | medium | high + reasons, stored in table `copyright_checks` (data JSON). Credits: admin Credit prices
`copyright_check` / `free_copyright_check` (per check), allowance first then bought credits, like a thumbnail request; given back when
the check fails. The footage itself (the film) can still be claimed by its owner: the app always says so."""
import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update

import auth
import plan_credits
import plans
import storage
import usage
from admin import settings as S
from db import CopyrightCheck, Job, Session, User, admission_session, used_seconds_month, used_seconds_today, utcnow

router = APIRouter()

ACR_HOST = os.getenv("ACRCLOUD_HOST", "").strip()            # e.g. identify-ap-southeast-1.acrcloud.com (from the ACRCloud console)
ACR_KEY = os.getenv("ACRCLOUD_ACCESS_KEY", "").strip()
ACR_SECRET = os.getenv("ACRCLOUD_ACCESS_SECRET", "").strip()
SEGMENT = float(os.getenv("ACRCLOUD_SEGMENT_SECONDS", "10"))   # length of one piece sent for recognition
STEP = float(os.getenv("ACRCLOUD_STEP_SECONDS", "20"))         # a piece every this many seconds (20 = half the video is listened to)
MAX_SEGMENTS = int(os.getenv("ACRCLOUD_MAX_SEGMENTS", "60"))   # requests per check at most (cost cap)
PARALLEL = int(os.getenv("ACRCLOUD_PARALLEL", "4"))
MIN_SCORE = float(os.getenv("ACRCLOUD_MIN_SCORE", "70"))       # weaker matches are ignored
FRAMES = int(os.getenv("COPYRIGHT_FRAMES", "8"))

NOT_ENOUGH = "Your available credits are not enough for a copyright check. Please top up credits."
BUSY = "A copyright check is already running. Please wait for it to finish."
NO_FILES = "This video is no longer on the server, so it cannot be checked."
NOT_DONE = "This video is not finished."
FAILED = "We couldn't check this video right now. Your credits were given back. Please try again later."

_pool = ThreadPoolExecutor(max_workers=int(os.getenv("COPYRIGHT_WORKERS", "2")), thread_name_prefix="copyright")


def music_available() -> bool:
    return bool(ACR_HOST and ACR_KEY and ACR_SECRET)


def credits_per_check(plan: str | None = None) -> float:
    import credits
    return credits.price("free_copyright_check" if plan == "free" else "copyright_check")


# ---------- 1. music (ACRCloud) ----------

def _sign(timestamp: str) -> str:
    text = "\n".join(["POST", "/v1/identify", ACR_KEY, "audio", "1", timestamp])
    return base64.b64encode(hmac.new(ACR_SECRET.encode(), text.encode(), hashlib.sha1).digest()).decode()


class AcrError(Exception):
    pass


def identify(sample: bytes) -> list[dict]:
    """One piece of sound -> the songs ACRCloud recognised ([] = none). Raises AcrError for account / service problems."""
    ts = str(int(time.time()))
    data = {"access_key": ACR_KEY, "data_type": "audio", "signature_version": "1", "signature": _sign(ts),
            "sample_bytes": str(len(sample)), "timestamp": ts}
    last = None
    for attempt in range(3):
        try:
            r = httpx.post(f"https://{ACR_HOST}/v1/identify", data=data, files={"sample": ("s.wav", sample, "audio/wav")}, timeout=30)
            body = r.json()
        except Exception as exc:   # noqa: BLE001 network / bad answer: retry
            last = exc
            time.sleep(1 + attempt * 2)
            continue
        code = int((body.get("status") or {}).get("code", -1))
        if code == 0:
            return list(((body.get("metadata") or {}).get("music")) or [])
        if code == 1001:   # no result
            return []
        if code in (3015, 3003) and attempt < 2:   # too many requests per second / limit: wait and retry
            time.sleep(2 + attempt * 3)
            last = AcrError(f"ACRCloud {code}: {(body.get('status') or {}).get('msg')}")
            continue
        if code == 2004:   # could not make a fingerprint (silence)
            return []
        raise AcrError(f"ACRCloud {code}: {(body.get('status') or {}).get('msg')}")
    raise AcrError(f"ACRCloud not reachable: {last}")


def _duration(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, timeout=60).stdout.strip()
    try:
        return float(out or 0)
    except ValueError:
        return 0.0


def _piece(src: str, start: float, length: float) -> bytes:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", src, "-vn", "-ac", "1", "-ar", "8000",
                        "-f", "wav", "-"], capture_output=True, timeout=120)
    return r.stdout if r.returncode == 0 else b""


def segments(total: float) -> list[float]:
    if total <= 0:
        return []
    if total <= SEGMENT:
        return [0.0]
    starts, t = [], 0.0
    while t < total - 2 and len(starts) < MAX_SEGMENTS:
        starts.append(round(t, 2))
        t += STEP
    if len(starts) >= MAX_SEGMENTS:   # long video: spread the allowed pieces evenly instead of only the beginning
        step = (total - SEGMENT) / max(1, MAX_SEGMENTS - 1)
        starts = [round(i * step, 2) for i in range(MAX_SEGMENTS)]
    return starts


def merge_hits(hits: list[tuple[float, dict]]) -> list[dict]:
    """(piece start, ACRCloud music entry) -> one row per song with the time range(s) it was heard in our video."""
    songs: dict[str, dict] = {}
    for start, m in sorted(hits, key=lambda h: h[0]):
        if float(m.get("score") or 0) < MIN_SCORE:
            continue
        key = m.get("acrid") or f"{m.get('title')}|{(m.get('artists') or [{}])[0].get('name')}"
        row = songs.setdefault(key, {"title": (m.get("title") or "").strip(), "artist": ", ".join(a.get("name", "") for a in (m.get("artists") or []) if a.get("name")),
                                     "album": ((m.get("album") or {}).get("name") or ""), "label": m.get("label") or "",
                                     "score": 0, "ranges": []})
        row["score"] = max(row["score"], int(float(m.get("score") or 0)))
        end = start + SEGMENT
        if row["ranges"] and start <= row["ranges"][-1][1] + STEP + 0.5:
            row["ranges"][-1][1] = round(end, 1)
        else:
            row["ranges"].append([round(start, 1), round(end, 1)])
    return sorted(songs.values(), key=lambda r: r["ranges"][0][0])


def check_music(audio: str, log) -> dict:
    if not music_available():
        return {"checked": False, "reason": "not_configured", "songs": []}
    total = _duration(audio)
    starts = segments(total)
    log(f"music: {len(starts)} pieces of {SEGMENT:g} s over {total:.0f} s")
    hits: list[tuple[float, dict]] = []
    errors: list[str] = []
    lock = threading.Lock()

    def one(st):
        sample = _piece(audio, st, min(SEGMENT, max(1.0, total - st)))
        if not sample:
            return
        try:
            found = identify(sample)
        except AcrError as exc:
            with lock:
                errors.append(str(exc))
            return
        finally:
            usage.add("acrcloud/identify")
        with lock:
            hits.extend((st, m) for m in found)

    with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
        list(ex.map(one, starts))
    if errors and len(errors) >= max(1, len(starts) // 2):
        raise AcrError(errors[0])
    return {"checked": True, "pieces": len(starts), "listened_seconds": round(len(starts) * SEGMENT, 1), "total_seconds": round(total, 1),
            "songs": merge_hits(hits), "errors": len(errors)}


# ---------- 2. picture (Gemini) ----------

FRAME_PROMPT = """These are frames from a short video that a creator wants to post on YouTube, TikTok and Facebook.
List ONLY things in the picture that could cause a copyright or content-ID claim:
- tv_logo: a TV station or streaming service logo (e.g. a channel bug in a corner)
- platform_watermark: another platform's watermark or user name (TikTok, Douyin, RedNote / Xiaohongshu, Kuaishou, Bilibili, YouTube, iQIYI ...)
- channel_name: a creator's channel name or handle written on the picture
- brand_logo: a clearly visible brand or product logo
Ignore the Burmese subtitles (those are ours), blurred areas and ordinary background text.
Answer JSON: {"items": [{"frame": <frame number>, "kind": "tv_logo|platform_watermark|channel_name|brand_logo", "what": "<short name or text>", "where": "top-left|top-right|bottom-left|bottom-right|center|top|bottom"}]}
An empty list when there is nothing. Do not guess: only list what is clearly visible."""


def _frames(video: str, work: str, total: float) -> list[tuple[float, str]]:
    out = []
    for i in range(FRAMES):
        t = total * (0.05 + 0.9 * i / max(1, FRAMES - 1))
        p = os.path.join(work, f"f{i}.jpg")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", p],
                           capture_output=True, timeout=60)
        if r.returncode == 0 and os.path.exists(p) and os.path.getsize(p) > 0:
            out.append((t, p))
    return out


def check_picture(video: str, work: str, log) -> dict:
    from google.genai import types
    import gemini_tts
    import text_models
    frames = _frames(video, work, _duration(video))
    if not frames:
        return {"checked": False, "reason": "no_frames", "items": []}
    parts = []
    for i, (t, p) in enumerate(frames):
        parts += [f"FRAME {i} (at {int(t // 60)}:{int(t % 60):02d})", types.Part.from_bytes(data=Path(p).read_bytes(), mime_type="image/jpeg")]
    parts.append(FRAME_PROMPT)
    client = gemini_tts.get_text_client()

    def call(model, thinking):
        r = client.models.generate_content(model=model, contents=parts, config=types.GenerateContentConfig(
            response_mime_type="application/json", **text_models.thinking_off(types, thinking)))
        if not (r.text or "").strip():
            raise ValueError("empty answer")
        ans = json.loads(r.text)
        ans = ans[0] if isinstance(ans, list) and ans and isinstance(ans[0], dict) else ans
        return ans if isinstance(ans, dict) else {"items": ans if isinstance(ans, list) else []}

    ans, model = text_models.generate(call, label="Copyright frames")
    kinds = {"tv_logo", "platform_watermark", "channel_name", "brand_logo"}
    items, seen = [], set()
    for it in ans.get("items") or []:
        if not isinstance(it, dict) or it.get("kind") not in kinds:
            continue
        try:
            idx = int(it.get("frame"))
        except (TypeError, ValueError):
            idx = -1
        what = " ".join(str(it.get("what") or "").split())[:80]
        key = (it["kind"], what.lower())
        if key in seen:
            continue
        seen.add(key)
        at = frames[idx][0] if 0 <= idx < len(frames) else None
        items.append({"kind": it["kind"], "what": what, "where": str(it.get("where") or "")[:20], "at": round(at, 1) if at is not None else None})
    log(f"picture: {len(frames)} frames, {len(items)} findings ({model})")
    return {"checked": True, "frames": len(frames), "items": items}


# ---------- 3. settings ----------

def original_sound(params: dict) -> str:
    """What is left of the source's own sound in the finished video: all | under_voice | music_effects | none."""
    if params.get("output") == "subtitles":
        return "all"
    mode = params.get("mode", "recap")
    bg = params.get("background") or ("separate" if params.get("keep_background") else
                                      (os.getenv("FULL_MODE_BACKGROUND", "separate") if mode == "full" else "off"))
    return {"original": "under_voice", "separate": "music_effects"}.get(bg, "none")


def check_settings(params: dict) -> list[dict]:
    notes = []
    snd = original_sound(params)
    if snd == "all":
        notes.append({"id": "sound_all", "level": "high"})
    elif snd == "under_voice":
        notes.append({"id": "sound_under_voice", "level": "medium"})
    elif snd == "music_effects":
        notes.append({"id": "sound_music", "level": "medium"})
    if not params.get("blur_subtitles", True):
        notes.append({"id": "subtitles_not_blurred", "level": "low"})
    return notes


# ---------- result ----------

def assess(music: dict, picture: dict, settings: list[dict]) -> dict:
    reasons = []
    level = "low"

    def bump(lv):
        nonlocal level
        order = {"low": 0, "medium": 1, "high": 2}
        if order[lv] > order[level]:
            level = lv

    if music.get("songs"):
        bump("high")
        reasons.append("songs")
    elif not music.get("checked"):
        reasons.append("music_not_checked")
    for it in picture.get("items") or []:
        bump("high" if it["kind"] in ("tv_logo", "platform_watermark") else "medium")
    if picture.get("items"):
        reasons.append("picture")
    for n in settings:
        bump(n["level"] if n["level"] != "low" else "low")
        reasons.append(n["id"])
    return {"level": level, "reasons": reasons}


# ---------- runner ----------

def _set(cid: str, **kw):
    with Session() as s:
        c = s.get(CopyrightCheck, cid)
        if c is None:
            return
        data = kw.pop("data", None)
        for k, v in kw.items():
            setattr(c, k, v)
        if data:
            c.data = {**(c.data or {}), **data}
        s.commit()


def _refund(cid: str):
    with Session() as s:
        c = s.get(CopyrightCheck, cid)
        if c is None:
            return
        if c.credit_seconds:
            s.execute(update(User).where(User.id == c.user_id).values(credit_seconds=User.credit_seconds + c.credit_seconds))
        c.charged_seconds = 0.0
        c.credit_seconds = 0.0
        s.commit()


def _files(job: Job) -> tuple[str | None, str | None]:
    """(stored key of the finished picture or None, stored key of the finished sound): what the creator will post."""
    result = (job.data or {}).get("result") or {}
    video = result.get("video_file") if result.get("video_file") and storage.output_exists(result["video_file"]) else None
    audio = result.get("audio_file") if result.get("audio_file") and storage.output_exists(result["audio_file"]) else None
    return video, audio or video


def run(cid: str, job_id: str):
    usage.install()
    usage.start(cid)
    work = tempfile.mkdtemp(prefix=f"copyright_{cid}_")
    lines: list[str] = []
    fetched: list[str] = []

    def log(msg):
        lines.append(f"{time.strftime('%H:%M:%S')} {msg}")
        print(f"[copyright {cid}] {msg}", flush=True)

    t0 = time.time()
    try:
        _set(cid, status="running", data={"progress": 5})
        with Session() as s:
            job = s.get(Job, job_id)
            params = dict(job.params or {})
            vkey, akey = _files(job)
        if not akey:
            raise RuntimeError("files gone")

        def local(key):
            p = storage.fetch(key)
            if p != key:
                fetched.append(p)
            from config import OUTPUT_DIR
            return p if os.path.isabs(p) else os.path.join(OUTPUT_DIR, p)

        audio = local(akey)
        video = local(vkey) if vkey else None
        settings = check_settings(params)
        picture: dict = {"checked": False, "reason": "no_video", "items": []}
        if video:
            try:
                picture = check_picture(video, work, log)
            except Exception as exc:   # noqa: BLE001 the picture part is optional: the music part is what matters most
                log(f"picture check failed: {exc}")
                picture = {"checked": False, "reason": "error", "items": []}
        _set(cid, data={"progress": 40})
        music = check_music(audio, log)
        verdict = assess(music, picture, settings)
        _set(cid, status="done", finished_at=utcnow(),
             data={"progress": 100, "music": music, "picture": picture, "settings": settings, **verdict,
                   "original_sound": original_sound(params), "seconds": round(time.time() - t0, 1),
                   "log": lines[-60:], "usage": usage.snapshot(cid)})
        log(f"done: {verdict['level']} in {time.time() - t0:.0f} s")
    except Exception as exc:   # noqa: BLE001
        log(f"failed: {exc}")
        _refund(cid)
        _set(cid, status="error", error=str(exc)[:2000], finished_at=utcnow(),
             data={"log": lines[-60:], "usage": usage.snapshot(cid), "seconds": round(time.time() - t0, 1)})
    finally:
        usage.forget(cid)
        shutil.rmtree(work, ignore_errors=True)
        for p in fetched:
            storage.delete_local(p)


def cleanup_orphans():
    """Checks left queued / running by a previous process: failed + refunded."""
    with Session() as s:
        ids = [c.id for c in s.execute(select(CopyrightCheck).where(CopyrightCheck.status.in_(("queued", "running")))).scalars()]
    for cid in ids:
        _refund(cid)
        _set(cid, status="error", error="server restarted", finished_at=utcnow())


# ---------- API ----------

def _view(c: CopyrightCheck | None, plan: str | None) -> dict:
    base = {"credits": credits_per_check(plan), "music_available": music_available()}
    if c is None:
        return {**base, "status": "none"}
    d = c.data or {}
    out = {**base, "id": c.id, "status": c.status, "progress": d.get("progress", 0),
           "created_at": c.created_at.isoformat() if c.created_at else None}
    if c.status == "done":
        out.update({k: d.get(k) for k in ("level", "reasons", "music", "picture", "settings", "original_sound")})
        for k in ("music",):   # never show provider internals to users
            if out.get(k):
                out[k] = {kk: vv for kk, vv in out[k].items() if kk not in ("errors",)}
    elif c.status == "error":
        out["error"] = FAILED
    return out


def _own_job(job_id: str, user: User) -> Job:
    import main   # late import: main imports this module
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not main.owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
        s.expunge(job)
        return job


@router.get("/api/jobs/{job_id}/copyright-check")
def latest(job_id: str, user: User = Depends(auth.current_user)):
    _own_job(job_id, user)
    with Session() as s:
        c = s.execute(select(CopyrightCheck).where(CopyrightCheck.job_id == job_id).order_by(CopyrightCheck.created_at.desc())).scalars().first()
        return _view(c, plans.plan_of(user))


@router.post("/api/jobs/{job_id}/copyright-check")
def start(job_id: str, user: User = Depends(auth.current_user)):
    if S.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
    job = _own_job(job_id, user)
    if job.status != "done":
        raise HTTPException(status_code=409, detail=NOT_DONE)
    if not _files(job)[1]:
        raise HTTPException(status_code=410, detail=NO_FILES)
    cid = uuid.uuid4().hex[:12]
    with admission_session() as s:
        busy = s.execute(select(CopyrightCheck.id).where(CopyrightCheck.user_id == user.id,
                                                        CopyrightCheck.status.in_(("queued", "running")))).first()
        if busy is not None:
            raise HTTPException(status_code=429, detail=BUSY)
        u = s.get(User, user.id)
        cost = credits_per_check(plans.plan_of(u)) * 60.0   # credit-seconds
        daily, monthly = plans.allowance_minutes(u)
        free = max(0.0, min(daily * 60 - used_seconds_today(s, user.id), monthly * 60 - used_seconds_month(s, user.id)))
        credit_part = max(0.0, cost - free)
        if credit_part > 0:
            taken = s.execute(update(User).where(User.id == user.id, User.credit_seconds >= credit_part - 1e-6)
                              .values(**plan_credits.take_values(credit_part))).rowcount
            if not taken:
                raise HTTPException(status_code=402, detail=NOT_ENOUGH)
        s.add(CopyrightCheck(id=cid, job_id=job_id, user_id=user.id, status="queued", data={"progress": 0},
                             charged_seconds=cost - credit_part, credit_seconds=credit_part))
    _pool.submit(run, cid, job_id)
    with Session() as s:
        return _view(s.get(CopyrightCheck, cid), plans.plan_of(user))
