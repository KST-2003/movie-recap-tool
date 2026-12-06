"""Voice clone (owner, 2026-12-06): a user's OWN voice as the narrator of a recap, voiced by VoxCPM2 on our GPU endpoint.

The user records (or uploads) 6-15 s of their voice reading READ_TEXT and ticks a consent box ("this is my voice, or I have the speaker's
permission"). We keep the clip (24 kHz mono WAV, private, DATA_DIR/voice_clones/) and send it WITH every GPU job that uses it (the endpoint
accepts {"wav_b64", "text"} as a voice and caches its encoding per worker), so no new endpoint image is needed. Mode "A" (copy the voice)
is what the narrators use; the reference text is not read in that mode but the endpoint requires one.

Voice string in the app: `clone:<uid>` (random uid). Recap mode only (one narrator); High quality; charged at the GPU (Natural) rate.
A clone video NEVER falls back to another voice (that would break the promise): GPU down / failing = the video fails (pipeline).
At most MAX_PER_USER voices per user. After saving, a sample line is voiced on the GPU in the background (status pending -> ready | failed).
Routes: GET/POST /api/voice-clones, DELETE /api/voice-clones/{uid}, GET /api/voice-clones/{uid}/sample (login needed; the app fetches it
as a blob). Deleting is refused while a queued / running video uses the voice. Account delete removes the files (purge_user_data)."""
import base64
import os
import secrets
import subprocess
import tempfile
import threading

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

import auth
from config import DATA_DIR
from db import Job, Session, User, VoiceClone, utcnow

DIR = os.path.join(DATA_DIR, "voice_clones")
MAX_PER_USER = int(os.getenv("VOICE_CLONE_MAX", "3"))
MIN_SECONDS, MAX_SECONDS = 6.0, 15.0          # speech kept after trimming silence (VoxCPM2 references are short: the narrators' are 4 s)
MAX_UPLOAD_MB = 25
PREFIX = "clone:"
# The sentence shown to read (Burmese, like the narrators' references). Any Burmese speech works in mode A; reading it gives a clean clip.
READ_TEXT = ("ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့ဩစရာတွေ အများကြီး ဖြစ်လာပါတယ်။ "
             "ဇာတ်ကောင်တွေရဲ့ ဘဝက ဘယ်လိုပြောင်းလဲသွားလဲဆိုတာ အတူတူ ကြည့်လိုက်ကြရအောင်။")
SAMPLE_TEXT = "မင်္ဂလာပါ။ ဒါက ကျွန်တော်တို့ရဲ့ ဇာတ်လမ်းအကျဉ်းချုပ်ပါ။ ဆက်ကြည့်ပေးကြပါဦး။"

CONSENT_NEEDED = "Please confirm that this is your own voice, or that you have the speaker's permission."
TOO_SHORT = "The recording is too short. Please record at least 6 seconds of clear speech."
UNREADABLE = "This file could not be read as sound. Please record again or upload an audio file."
TOO_MANY = f"You can keep {MAX_PER_USER} voices. Delete one to add a new one."
GPU_OFF = "Your own voice is not available right now. Please try again a little later."
IN_USE = "A video that uses this voice is still being made. Delete the voice after it has finished."
NOT_FOUND = "This voice was not found."
NOT_READY = "Your voice is not ready yet. Please wait until its sample has been made, or add it again."
RECAP_ONLY = "Your own voice can narrate Recap videos (one narrator). For a full movie, choose other voices."

router = APIRouter()
_refs: dict[str, tuple[str, str]] = {}        # uid -> (wav base64, text): read once per process
_lock = threading.Lock()


def is_clone(voice) -> bool:
    return isinstance(voice, str) and voice.startswith(PREFIX) and voice[len(PREFIX):].isalnum() and 0 < len(voice) - len(PREFIX) <= 16


def _uid(voice: str) -> str:
    return voice[len(PREFIX):]


def _row(s, voice: str) -> VoiceClone | None:
    if not is_clone(voice):
        return None
    return s.execute(select(VoiceClone).where(VoiceClone.uid == _uid(voice))).scalar_one_or_none()


def endpoint_ref(voice: str) -> dict:
    """The voice as the endpoint takes it: {"wav_b64", "text"} (cached; the endpoint hashes it, so every job reuses one encoding)."""
    uid = _uid(voice)
    with _lock:
        hit = _refs.get(uid)
    if hit is None:
        with Session() as s:
            row = _row(s, voice)
            if row is None:
                raise LookupError(f"voice {voice} no longer exists")
            path, text = os.path.join(DIR, row.ref_file), row.ref_text
        with open(path, "rb") as f:
            hit = (base64.b64encode(f.read()).decode(), text)
        with _lock:
            _refs[uid] = hit
    return {"wav_b64": hit[0], "text": hit[1]}


def gender_of(voice: str) -> str | None:
    with Session() as s:
        row = _row(s, voice)
        return row.gender if row else None


def label_of(voice: str) -> str | None:
    with Session() as s:
        row = _row(s, voice)
        return row.name if row else None


def usable(user: User, voice: str) -> None:
    """Refuse (4xx with a user text) a clone voice this user may not use for a new video / edit."""
    with Session() as s:
        row = _row(s, voice)
        if row is None or row.user_id != user.id:
            raise HTTPException(status_code=400, detail=NOT_FOUND)
        if row.status != "ready":
            raise HTTPException(status_code=400, detail=NOT_READY)


def _view(row: VoiceClone) -> dict:
    return {"id": PREFIX + row.uid, "name": row.name, "gender": row.gender, "status": row.status, "error": row.error or "",
            "seconds": row.ref_seconds, "has_sample": bool(row.sample_file), "created_at": row.created_at.isoformat() if row.created_at else None}


def prepare_clip(src: str, out: str) -> float:
    """Any audio / video file -> 24 kHz mono 16-bit WAV of the speech: silence trimmed at both ends, loudness evened, cut to MAX_SECONDS.
    Returns its length. Raises ValueError with a user text."""
    af = ("highpass=f=70,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,areverse,"
          "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15,areverse,loudnorm=I=-20:TP=-2")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-protocol_whitelist", "file,pipe", "-i", src, "-vn", "-af", af,
                        "-t", str(MAX_SECONDS), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", out], capture_output=True, timeout=120)
    if r.returncode or not os.path.exists(out):
        raise ValueError(UNREADABLE)
    from common import media_duration
    try:
        secs = media_duration(out)
    except Exception:
        raise ValueError(UNREADABLE)
    if secs < MIN_SECONDS:
        raise ValueError(TOO_SHORT)
    return round(secs, 2)


def _make_sample(uid: str):
    """Voice SAMPLE_TEXT in the new voice on the GPU (also proves the clip works there). Runs in a thread."""
    import voxcpm_tts
    status, error, sample = "failed", None, None
    try:
        with tempfile.TemporaryDirectory() as d:
            wav = os.path.join(d, "s.wav")
            voxcpm_tts.voice_one(SAMPLE_TEXT, PREFIX + uid, wav, timeout=float(os.getenv("VOICE_CLONE_SAMPLE_TIMEOUT", "420")))
            sample = f"{uid}_sample.m4a"
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-c:a", "aac", "-b:a", "96k", os.path.join(DIR, sample)],
                               capture_output=True)
            if r.returncode:
                raise RuntimeError(r.stderr.decode(errors="replace")[-200:])
        status = "ready"
    except Exception as e:   # GPU busy / off / bad clip: the user can delete and try again
        error, sample = str(e)[:300], None
        print(f"[voice clone] sample for {uid} failed: {error}", flush=True)
    with Session() as s:
        row = s.execute(select(VoiceClone).where(VoiceClone.uid == uid)).scalar_one_or_none()
        if row is not None:
            row.status, row.error, row.sample_file = status, error, sample
            s.commit()


def start_sample(uid: str):   # tests replace this
    threading.Thread(target=_make_sample, args=(uid,), daemon=True).start()


def remove_files(rows: list[VoiceClone]):
    for row in rows:
        with _lock:
            _refs.pop(row.uid, None)
        for f in (row.ref_file, row.sample_file):
            if f:
                try:
                    os.remove(os.path.join(DIR, f))
                except OSError:
                    pass


# ---------- routes ----------

@router.get("/api/voice-clones")
def list_clones(user: User = Depends(auth.current_user)):
    import voxcpm_tts
    with Session() as s:
        rows = s.execute(select(VoiceClone).where(VoiceClone.user_id == user.id).order_by(VoiceClone.id)).scalars().all()
        items = [_view(r) for r in rows]
    return {"items": items, "max": MAX_PER_USER, "enabled": voxcpm_tts.enabled(), "read_text": READ_TEXT,
            "min_seconds": MIN_SECONDS, "max_seconds": MAX_SECONDS}


@router.post("/api/voice-clones")
def add_clone(request: Request, audio: UploadFile = File(...), name: str = Form(...), gender: str = Form(...), consent: bool = Form(False),
              user: User = Depends(auth.current_user)):
    import plans
    import voxcpm_tts
    if plans.is_shared(user):
        raise HTTPException(status_code=403, detail=plans.NEEDS_PLUS)
    from admin import settings as _rs
    if _rs.uploads_closed():
        raise HTTPException(status_code=503, detail=_rs.UPLOAD_PAUSED)
    if not consent:
        raise HTTPException(status_code=400, detail=CONSENT_NEEDED)
    name = " ".join((name or "").split())[:60]
    if not name:
        raise HTTPException(status_code=400, detail="Please give your voice a name.")
    if gender not in ("female", "male"):
        raise HTTPException(status_code=400, detail="Please choose female or male.")
    if not voxcpm_tts.enabled():
        raise HTTPException(status_code=503, detail=GPU_OFF)
    with Session() as s:
        if len(s.execute(select(VoiceClone.id).where(VoiceClone.user_id == user.id)).all()) >= MAX_PER_USER:
            raise HTTPException(status_code=400, detail=TOO_MANY)
    os.makedirs(DIR, exist_ok=True)
    uid = secrets.token_hex(6)
    ref = f"{uid}.wav"
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in")
        size = 0
        with open(src, "wb") as f:
            while True:
                chunk = audio.file.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_MB << 20:
                    raise HTTPException(status_code=413, detail=f"The file is too big (at most {MAX_UPLOAD_MB} MB).")
                f.write(chunk)
        try:
            secs = prepare_clip(src, os.path.join(DIR, ref))
        except ValueError as e:
            try:
                os.remove(os.path.join(DIR, ref))
            except OSError:
                pass
            raise HTTPException(status_code=400, detail=str(e))
    ip = getattr(request.state, "client_ip", None) or (request.client.host if request.client else "")
    with Session() as s:
        row = VoiceClone(uid=uid, user_id=user.id, name=name, gender=gender, ref_file=ref, ref_text=READ_TEXT, ref_seconds=secs,
                         status="pending", consent_at=utcnow(), consent_ip=(ip or "")[:64], created_at=utcnow())
        s.add(row)
        s.commit()
        out = _view(row)
    start_sample(uid)
    return out


def _owned(s, user: User, uid: str) -> VoiceClone:
    row = s.execute(select(VoiceClone).where(VoiceClone.uid == uid, VoiceClone.user_id == user.id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return row


@router.delete("/api/voice-clones/{uid}")
def delete_clone(uid: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        row = _owned(s, user, uid)
        busy = s.execute(select(Job).where(Job.user_id == user.id, Job.status.in_(("queued", "running")))).scalars().all()
        if any((j.params or {}).get("voice_type") == PREFIX + uid for j in busy):
            raise HTTPException(status_code=409, detail=IN_USE)
        s.delete(row)
        s.commit()
        remove_files([row])
    return {"ok": True}


@router.get("/api/voice-clones/{uid}/sample")
def clone_sample(uid: str, kind: str = "sample", user: User = Depends(auth.current_user)):
    """kind=sample: the GPU sample line; kind=ref: the user's own recording (to hear what was saved)."""
    with Session() as s:
        row = _owned(s, user, uid)
        name = row.sample_file if kind == "sample" else row.ref_file
    if not name or not os.path.exists(os.path.join(DIR, name)):
        raise HTTPException(status_code=404, detail="No sample yet.")
    return FileResponse(os.path.join(DIR, name), media_type="audio/mp4" if name.endswith(".m4a") else "audio/wav",
                        headers={"Cache-Control": "private, max-age=3600"})
