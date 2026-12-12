"""Long video (Pro, owner 2026-12-06): a film longer than the 10-minute limit (up to LONG_VIDEO_MAX_MINUTES) is cut into <= 10-minute
parts ON THE PHONE (prepareUpload.js), every part is uploaded (in the background in the phone app) and made as a normal video, parts run
side by side (LONG_VIDEO_PARALLEL at a time), rendered on the GPU when it is set up (gpu_render.py, overflow to this server), and joined
into one video when the last part is done. Each part stays a normal video in My videos (editable on its own).

Rules: Pro plan (and admins) only; Standard voices (Nara, Moe Moe / Ko Ko) or the GPU narrator voices, never High quality (Gemini);
the GPU voices only for a recap (a full movie's characters are cast per part, so only the gender-based Standard voices stay the same
across parts); every part is charged at the normal rate + LONG_VIDEO_EXTRA_CREDITS (1) a minute (credits.rate), the usual way
(allowance first, then bought credits, no refund once a part started). The whole length must be covered BEFORE the first part is accepted.

Joining: every part becomes an MPEG-TS copy (H.264 Annex B carries its own settings, so a part drawn by the GPU's encoder and one drawn by
this server's join cleanly), then one stream copy into mp4; the subtitle files are joined with each part's real length as the offset.
Known: the phone cuts on key frames, so a second or two can be lost or repeated where two parts meet."""
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

import auth
import credits
import plans
import storage
from config import MAX_VIDEO_MINUTES, OUTPUT_DIR
from db import Job, LongVideo, Session, User, utcnow

router = APIRouter()
MAX_MINUTES = float(os.getenv("LONG_VIDEO_MAX_MINUTES", "120"))
PARALLEL = int(os.getenv("LONG_VIDEO_PARALLEL", "3"))
MIN_SECONDS = 60.0

PRO_ONLY = "Long videos are part of the Pro plan."
NO_HIGH = "Long videos use the Standard or Natural voices. Please choose one of them."
FULL_STANDARD = "A long full movie uses the Standard voices, so every character keeps the same voice in every part."
NOT_ENOUGH = "Your available credits are not enough for this whole video."


def allowed(user: User) -> bool:
    return bool(user.is_admin) or plans.plan_of(user) == "pro"


def part_seconds() -> float:
    return MAX_VIDEO_MINUTES * 60.0


class NewLong(BaseModel):
    title: str = ""
    seconds: float
    mode: str = "recap"
    output: str = "dub"
    voice_quality: str = "standard"
    voice_type: str = ""


def _kind(body: NewLong) -> str:
    import nara_tts
    import voxcpm_tts
    if body.output == "subtitles":
        return "subtitles"
    if body.voice_quality == "standard":
        return "nara" if nara_tts.is_nara_voice(body.voice_type) else "azure"
    if voxcpm_tts.is_gpu_voice(body.voice_type) and not voxcpm_tts.is_clone(body.voice_type):
        return "gpu"
    return "high"


def check_part(user: User, params: dict) -> None:
    """Called by POST /api/jobs for a part (raises the user's 4xx)."""
    if not allowed(user):
        raise HTTPException(status_code=403, detail=PRO_ONLY)
    kind = credits.kind_of(params)
    if kind == "high":
        raise HTTPException(status_code=403, detail=NO_HIGH)
    if params.get("mode") == "full" and kind == "gpu":
        raise HTTPException(status_code=400, detail=FULL_STANDARD)


@router.post("/api/long")
def create(body: NewLong, user: User = Depends(auth.current_user)):
    """Start a Long video: returns how the app must cut it. Nothing is charged here (every part is charged when it is uploaded)."""
    if not allowed(user):
        raise HTTPException(status_code=403, detail=PRO_ONLY)
    from admin import settings as _rs
    if _rs.uploads_closed():
        raise HTTPException(status_code=503, detail=_rs.UPLOAD_PAUSED)
    if body.mode not in ("recap", "full") or body.output not in ("dub", "subtitles") or body.voice_quality not in ("standard", "premium"):
        raise HTTPException(status_code=400, detail="Unknown mode, output or voice quality.")
    kind = _kind(body)
    if kind == "high":
        raise HTTPException(status_code=403, detail=NO_HIGH)
    if body.mode == "full" and kind == "gpu":
        raise HTTPException(status_code=400, detail=FULL_STANDARD)
    seconds = float(body.seconds or 0)
    if seconds <= part_seconds() + 1:
        raise HTTPException(status_code=400, detail=f"This video is not longer than {MAX_VIDEO_MINUTES:g} minutes: make it as a normal video.")
    if seconds > MAX_MINUTES * 60 + 1:
        raise HTTPException(status_code=413, detail=f"Long videos can be at most {MAX_MINUTES:g} minutes long.")
    plen = part_seconds()
    parts = math.ceil(seconds / plen)
    if seconds - (parts - 1) * plen < MIN_SECONDS and parts > 1:   # a tiny last part is folded into the one before by shorter parts
        plen = math.ceil(seconds / parts)
    rate = credits.rates_for(None)[kind] + credits.LONG_EXTRA
    need = seconds * rate   # credit-seconds for the whole film
    from db import used_seconds_month, used_seconds_today
    with Session() as s:
        fresh = s.get(User, user.id)
        daily, monthly = plans.allowance_minutes(fresh)
        free = max(0.0, min(daily * 60 - used_seconds_today(s, user.id), monthly * 60 - used_seconds_month(s, user.id)))
        if free + max(0.0, fresh.credit_seconds or 0.0) + 1e-6 < need:
            raise HTTPException(status_code=402, detail=NOT_ENOUGH)
        lv = LongVideo(id=uuid.uuid4().hex[:12], user_id=user.id, title=(body.title or "Long video").strip()[:200], parts=parts,
                       part_seconds=round(plen, 2), seconds=round(seconds, 2), status="uploading",
                       data={"mode": body.mode, "output": body.output, "kind": kind, "credit_rate": rate})
        s.add(lv)
        s.commit()
        return {"id": lv.id, "parts": parts, "part_seconds": lv.part_seconds, "credit_rate": rate,
                "est_credits": round(need / 60.0, 1)}


def claim_index(s, user: User, long_id: str, index: int) -> LongVideo:
    """POST /api/jobs for a part: the Long video must be the user's, still open, and that part not already made."""
    lv = s.get(LongVideo, long_id)
    if lv is None or lv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Unknown long video.")
    if lv.status in ("done", "cancelled", "joining"):
        raise HTTPException(status_code=409, detail="This long video is already finished.")
    if not (0 <= index < lv.parts):
        raise HTTPException(status_code=400, detail="Unknown part.")
    for j in _parts(s, lv):
        if (j.params or {}).get("long_index") == index and j.status in ("queued", "running", "done"):
            raise HTTPException(status_code=409, detail="This part was already uploaded.")
    return lv


def _parts(s, lv: LongVideo) -> list[Job]:
    since = lv.created_at - timedelta(minutes=5) if lv.created_at else None
    q = select(Job).where(Job.user_id == lv.user_id)
    if since is not None:
        q = q.where(Job.created_at >= since)
    return [j for j in s.execute(q).scalars().all() if (j.params or {}).get("long_id") == lv.id]


def _latest_per_index(jobs: list[Job]) -> dict[int, Job]:
    best: dict[int, Job] = {}
    for j in sorted(jobs, key=lambda j: j.created_at):
        best[int((j.params or {}).get("long_index", -1))] = j   # a re-upload of a failed part replaces it
    return best


# ---------- how many parts of one Long video run at once (this process) ----------
_running: dict[str, set] = {}
_lock = threading.Lock()


def try_slot(long_id: str, job_id: str) -> bool:
    with _lock:
        cur = _running.setdefault(long_id, set())
        if job_id in cur or len(cur) < PARALLEL:
            cur.add(job_id)
            return True
        return False


def release(long_id: str, job_id: str):
    with _lock:
        _running.get(long_id, set()).discard(job_id)


# ---------- joining ----------
_joining: set = set()


def _card(long_id: str) -> None:
    """The phone's lock-screen card / progress notification for the whole film (live_activity.py)."""
    try:
        import live_activity
        live_activity.long_changed(long_id)
    except Exception as exc:
        print(f"[live activity] {str(exc)[:150]}", flush=True)


def part_ended(long_id: str):
    """A part finished, failed or was cancelled (db.update_job). When every part is done, join them (in a thread)."""
    with Session() as s:
        lv = s.get(LongVideo, long_id)
        if lv is None or lv.status in ("done", "joining", "cancelled"):
            return
        best = _latest_per_index(_parts(s, lv))
        failed = sorted(i for i, j in best.items() if j.status in ("error", "cancelled"))
        if failed:
            lv.status = "error"
            lv.data = {**(lv.data or {}), "failed_parts": failed}
            lv.error = f"Part {failed[0] + 1} could not be made."
        elif len(best) == lv.parts and all(j.status == "done" for j in best.values()):
            lv.status = "joining"
        else:
            if lv.status == "uploading" and len(best) == lv.parts:
                lv.status = "processing"
            s.commit()
            return
        s.commit()
        go = lv.status == "joining" and long_id not in _joining
        if go:
            _joining.add(long_id)
    _card(long_id)
    if go:
        threading.Thread(target=_join_safe, args=(long_id,), daemon=True).start()


def _join_safe(long_id: str):
    try:
        join(long_id)
    except Exception as exc:
        print(f"[long video {long_id}] join failed: {exc}", flush=True)
        with Session() as s:
            lv = s.get(LongVideo, long_id)
            if lv:
                lv.status, lv.error = "error", f"Joining failed: {str(exc)[:1500]}"
                lv.finished_at = utcnow()
                s.commit()
        _card(long_id)
    finally:
        _joining.discard(long_id)


def _dur(path: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=120)
    return float(r.stdout.strip())


_SRT_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")


def _t(stamp: str) -> float:
    h, m, s, ms = _SRT_TIME.match(stamp.strip()).groups()
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def _stamp(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def read_srt(path: str) -> list[tuple[float, float, str]]:
    cues = []
    with open(path, encoding="utf-8") as f:
        blocks = f.read().replace("\r\n", "\n").strip().split("\n\n")
    for b in blocks:
        lines = b.split("\n")
        for i, line in enumerate(lines):
            if "-->" in line:
                a, _, c = line.partition("-->")
                cues.append((_t(a), _t(c), "\n".join(lines[i + 1:]).strip()))
                break
    return cues


def join(long_id: str):
    with Session() as s:
        lv = s.get(LongVideo, long_id)
        best = _latest_per_index(_parts(s, lv))
        files = []
        for i in range(lv.parts):
            res = ((best[i].data or {}).get("result") or {})
            if not res.get("video_file"):
                raise RuntimeError(f"part {i + 1} has no video")
            files.append((res["video_file"], res.get("subtitle_file")))
    work = tempfile.mkdtemp(prefix=f"long_{long_id}_")
    try:
        ts_list, cues, offset, total = [], [], 0.0, 0.0
        for i, (vkey, skey) in enumerate(files):
            local = os.path.join(OUTPUT_DIR, os.path.basename(vkey)) if storage.BACKEND != "s3" else storage.fetch(vkey, work)
            d = _dur(local)
            ts = os.path.join(work, f"p{i:03d}.ts")
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", local, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                                "-bsf:v", "h264_mp4toannexb", "-f", "mpegts", ts], capture_output=True, timeout=1800)
            if r.returncode != 0:
                raise RuntimeError(f"part {i + 1}: {r.stderr.decode(errors='replace')[-300:]}")
            ts_list.append(ts)
            if skey:
                sp = os.path.join(OUTPUT_DIR, os.path.basename(skey)) if storage.BACKEND != "s3" else storage.fetch(skey, work)
                if os.path.isfile(sp):
                    cues += [(a + offset, b + offset, t) for a, b, t in read_srt(sp)]
            offset += d
            total += d
        out = os.path.join(OUTPUT_DIR, f"long_{long_id}.mp4")
        tmp_out = out + ".part.mp4"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "concat:" + "|".join(ts_list), "-c", "copy",
                            "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", tmp_out], capture_output=True, timeout=3600)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode(errors="replace")[-500:])
        os.replace(tmp_out, out)
        srt = os.path.join(OUTPUT_DIR, f"long_{long_id}.srt")
        with open(srt, "w", encoding="utf-8") as f:
            for n, (a, b, t) in enumerate(cues, 1):
                f.write(f"{n}\n{_stamp(a)} --> {_stamp(b)}\n{t}\n\n")
        video_key, srt_key = storage.put_output(out), storage.put_output(srt)
        with Session() as s:
            lv = s.get(LongVideo, long_id)
            lv.status, lv.finished_at, lv.error = "done", utcnow(), None
            lv.data = {**(lv.data or {}), "video_file": video_key, "subtitle_file": srt_key, "duration": round(total, 2)}
            owner_id = lv.user_id
            s.commit()
        _card(long_id)
        try:   # "your video is ready" in the browser
            import push
            push.video_ready(None, user_id=owner_id, long_id=long_id)
        except Exception as exc:
            print(f"[push] video ready: {str(exc)[:150]}", flush=True)
        print(f"[long video {long_id}] joined {len(files)} parts, {total:.0f}s", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def after_restart():
    """Startup: parts interrupted by the restart were marked failed (main._fail_orphaned_jobs): their Long videos show the failed part
    (the app offers to upload it again); a join that was running starts again."""
    with Session() as s:
        ids = [lv.id for lv in s.execute(select(LongVideo).where(LongVideo.status.in_(("uploading", "processing", "joining")))).scalars().all()]
    for lid in ids:
        with Session() as s:
            lv = s.get(LongVideo, lid)
            if lv.status == "joining":
                lv.status = "processing"
                s.commit()
        part_ended(lid)


# ---------- the app's view ----------

def view(s, lv: LongVideo) -> dict:
    from main import _file_url, friendly_error
    best = _latest_per_index(_parts(s, lv))
    parts = []
    for i in range(lv.parts):
        j = best.get(i)
        parts.append({"index": i, "job_id": j.id if j else None, "status": j.status if j else "waiting",
                      "progress": (j.progress or 0) if j else 0, "stage": j.stage if j else None,
                      "error": friendly_error(j.error) if j is not None and j.status == "error" else None})
    weights = [min(lv.part_seconds, max(0.0, lv.seconds - i * lv.part_seconds)) for i in range(lv.parts)]
    pct = sum(w * (100 if p["status"] == "done" else (p["progress"] if p["status"] == "running" else 0)) for w, p in zip(weights, parts))
    pct = pct / max(1.0, sum(weights))
    data = lv.data or {}
    out = {"id": lv.id, "title": lv.title, "status": lv.status, "parts": parts, "part_seconds": lv.part_seconds, "seconds": lv.seconds,
           "progress": 100 if lv.status == "done" else round(min(99.0, pct * 0.97), 1), "failed_parts": data.get("failed_parts") or [],
           "created_at": lv.created_at.isoformat() if lv.created_at else None, "error": lv.error if lv.status == "error" else None}
    if lv.status == "done" and data.get("video_file") and storage.output_exists(data["video_file"]):
        out.update(video_url=_file_url(data["video_file"], False), download_url=_file_url(data["video_file"], True),
                   subtitle_url=_file_url(data["subtitle_file"], True) if data.get("subtitle_file") else None, duration=data.get("duration"))
    elif lv.status == "done":
        out["expired"] = True
    return out


def _mine(s, long_id: str, user: User) -> LongVideo:
    lv = s.get(LongVideo, long_id)
    if lv is None or lv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Unknown long video.")
    return lv


@router.get("/api/long")
def my_long_videos(user: User = Depends(auth.current_user)):
    with Session() as s:
        rows = s.execute(select(LongVideo).where(LongVideo.user_id == user.id).order_by(LongVideo.created_at.desc()).limit(20)).scalars().all()
        return {"items": [view(s, lv) for lv in rows if lv.status != "cancelled" and not (lv.data or {}).get("user_deleted")],
                "allowed": allowed(user), "max_minutes": MAX_MINUTES, "part_seconds": part_seconds(), "extra_credits": credits.LONG_EXTRA}


@router.get("/api/long/{long_id}")
def get_long(long_id: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        return view(s, _mine(s, long_id, user))


@router.post("/api/long/{long_id}/cancel")
def cancel_long(long_id: str, user: User = Depends(auth.current_user)):
    """Stop every part still waiting or running (parts that already started keep their credits, like any video)."""
    from db import update_job
    with Session() as s:
        lv = _mine(s, long_id, user)
        if lv.status in ("done", "cancelled"):
            return {"status": lv.status}
        lv.status, lv.finished_at = "cancelled", utcnow()
        jobs = [j.id for j in _parts(s, lv) if j.status in ("queued", "running")]
        s.commit()
    for jid in jobs:
        update_job(jid, status="cancelled", stage="Cancelled")
    return {"status": "cancelled"}


@router.delete("/api/long/{long_id}")
def delete_long(long_id: str, user: User = Depends(auth.current_user)):
    """Remove the joined video (the parts stay in My videos, each can be deleted there)."""
    with Session() as s:
        lv = _mine(s, long_id, user)
        if lv.status in ("uploading", "processing", "joining"):
            raise HTTPException(status_code=409, detail="This long video is still processing. Cancel it first.")
        data = dict(lv.data or {})
        for k in ("video_file", "subtitle_file"):
            if data.get(k):
                storage.delete_output(data.pop(k))
        lv.data = {**data, "user_deleted": True}
        s.commit()
    return {"deleted": True}
