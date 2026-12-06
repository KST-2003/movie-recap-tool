"""iPhone Live Activity for the video being made (owner, 2026-12-06): a lock-screen / Dynamic Island card with the step, a progress bar and
the time left, also while the app is in the background or closed (the video uploads in the background since 2026-12-06).

App side: frontend/src/liveActivity.js + ios/App/App/LiveActivity (plugin) + ios/App/RecatLiveActivity (the card). The app starts the
activity when the upload starts and reports its APNs push token here (POST /api/live-activity) with the upload id (X-Upload-Id) or the job id.
While the app is open it updates the card itself; the server pushes the same state through APNs whenever the job moves (db.update_job ->
job_changed), so the card keeps moving with the app closed, and ends it when the video is ready / fails.

APNs: token-based auth (the team's .p8 key, the same one Firebase uses for normal push), HTTP/2 (httpx + h2), push type `liveactivity`, topic
`<bundle id>.push-type.liveactivity`. Settings: APNS_KEY_FILE, APNS_KEY_ID, APNS_TEAM_ID, APNS_BUNDLE_ID (default co.bronicon.recat).
Not set = tokens are still stored and the card still moves while the app is open; nothing is pushed.
The content-state keys must match RecatActivityAttributes.ContentState in the app (phase, progress, step, etaEnd, queuePos)."""
import base64
import json
import os
import queue
import threading
import time
from datetime import timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

import auth
from db import Job, LiveActivity, Session, User, utcnow

KEY_FILE = os.getenv("APNS_KEY_FILE", "").strip()
KEY_ID = os.getenv("APNS_KEY_ID", "").strip()
TEAM_ID = os.getenv("APNS_TEAM_ID", "").strip()
BUNDLE_ID = os.getenv("APNS_BUNDLE_ID", "co.bronicon.recat").strip()
HOSTS = {"production": "https://api.push.apple.com", "sandbox": "https://api.sandbox.push.apple.com"}
MIN_GAP = float(os.getenv("LIVE_ACTIVITY_MIN_GAP", "6"))        # seconds between two progress pushes to one card (the final one always goes)
STEP_GAP = 1.5                                                  # a new step may be pushed sooner
DEVICE_SHARE = 0.30                                             # same split as the app's progress bar (App.jsx DEVICE_SHARE = 30)
FINAL = ("done", "error", "cancelled")

router = APIRouter()


def configured() -> bool:
    return bool(KEY_FILE and KEY_ID and TEAM_ID) and os.path.isfile(KEY_FILE)


# ---------- what the card shows ----------
def _step(progress: int, device: bool) -> str:
    """Pipeline progress values (CLAUDE.md "Progress UI"): 3 detect, 10 translate, 35-60 voice, 62-67 fit, 68 timeline, 75-100 render."""
    if progress < 10:
        return "detect"
    if progress < 35:
        return "translate"
    if progress < 62:
        return "voice"
    if progress < 75:
        return "fit"
    return "sound" if device else "render"


_eta_rows = {"at": 0.0, "rows": []}


def _eta_end(s, job: Job) -> float | None:
    """Expected end (UNIX seconds) from eta.py, the same estimate the app shows; None when it cannot be said or the video runs late."""
    try:
        import credits
        import eta
        now = time.time()
        if now - _eta_rows["at"] > 60:
            done = s.execute(select(Job).where(Job.status == "done").order_by(Job.finished_at.desc()).limit(30)).scalars().all()
            _eta_rows.update(at=now, rows=[{"kind": eta.kind_of(j.params or {}), "seconds": credits.video_seconds(j),
                                            "run_seconds": (j.data or {}).get("run_seconds"), "started_at": (j.data or {}).get("started_at"),
                                            "stages": (j.data or {}).get("stages")} for j in done])
        data = job.data or {}
        est = eta.estimate(job.params or {}, credits.video_seconds(job), data.get("started_at"), job.progress or 0,
                           data.get("stages"), _eta_rows["rows"], now)
        if not est or est.get("over") or not est.get("eta_seconds"):
            return None
        return round(now + float(est["eta_seconds"]))
    except Exception:
        return None


def state_for(s, job: Job) -> dict:
    """The card's content state for a job. A video drawn on the phone ("Render on my device") ends with a step there: the server part is the
    first 70 % of the bar and its end asks the user to open the app."""
    params = job.params or {}
    device = bool(params.get("device_render"))
    share = (1 - DEVICE_SHARE) if device else 1.0
    p = max(0, min(100, int(job.progress or 0)))
    if job.status == "queued":
        ahead = s.execute(select(func.count()).select_from(Job).where(Job.status == "queued", Job.created_at < job.created_at)).scalar() or 0
        return {"phase": "queued", "progress": 0.02, "step": "queue", "queuePos": int(ahead) + 1}
    if job.status == "running":
        st = {"phase": "working", "progress": round(max(0.03, p / 100 * share), 3), "step": _step(p, device)}
        end = _eta_end(s, job)
        if end:
            st["etaEnd"] = end
        return st
    if job.status == "done":
        result = (job.data or {}).get("result") or {}
        if device and result.get("device_plan") and not result.get("video_file"):
            return {"phase": "device", "progress": round(share, 3), "step": "device"}
        return {"phase": "done", "progress": 1.0, "step": "done"}
    if job.status == "cancelled":
        return {"phase": "cancelled", "progress": round(p / 100 * share, 3), "step": "failed"}
    return {"phase": "failed", "progress": round(p / 100 * share, 3), "step": "failed"}


ALERTS = {
    "done": {"en": ("Your video is ready! 🍿", "Tap to watch it in Recat Studio."),
             "my": ("ဗီဒီယို အသင့်ဖြစ်ပါပြီ! 🍿", "Recat Studio တွင် ကြည့်ရန် နှိပ်ပါ။")},
    "device": {"en": ("Almost done 🎬", "Open Recat Studio to finish your video on this phone."),
               "my": ("နီးပါပြီ 🎬", "ဤဖုန်းတွင် ဗီဒီယိုကို အပြီးသတ်ရန် Recat Studio ကို ဖွင့်ပါ။")},
    "failed": {"en": ("We couldn't finish your video", "Open Recat Studio to see what happened."),
               "my": ("ဗီဒီယိုကို မပြီးစီးနိုင်ပါ", "အသေးစိတ်ကို Recat Studio တွင် ကြည့်ပါ။")},
}


def payload(state: dict, lang: str = "en") -> tuple[dict, int]:
    """(APNs body, priority). Final states end the card (it stays on the lock screen a while); progress is a quiet update."""
    now = int(time.time())
    aps = {"timestamp": now, "event": "update", "content-state": state}
    phase = state["phase"]
    if phase in ("done", "failed", "cancelled"):
        aps["event"] = "end"
        aps["dismissal-date"] = now + {"done": 4 * 3600, "failed": 1800, "cancelled": 30}[phase]
    else:
        aps["stale-date"] = now + (3600 if phase == "device" else 1800)
    alert = ALERTS.get(phase)
    if alert:
        title, body = alert.get(lang) or alert["en"]
        aps["alert"] = {"title": title, "body": body, "sound": "default"}
    return {"aps": aps}, (10 if alert else 5)


# ---------- APNs ----------
_jwt = {"token": "", "at": 0.0}
_jwt_lock = threading.Lock()
_client = None
_no_http2 = False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _provider_token(force: bool = False) -> str:
    """ES256 JWT for APNs, renewed every 40 min (Apple refuses tokens older than 1 h and ones renewed more often than every 20 min)."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    with _jwt_lock:
        if not force and _jwt["token"] and time.time() - _jwt["at"] < 2400:
            return _jwt["token"]
        with open(KEY_FILE, "rb") as f:
            key = serialization.load_pem_private_key(f.read(), password=None)
        head = _b64(json.dumps({"alg": "ES256", "kid": KEY_ID}, separators=(",", ":")).encode())
        claims = _b64(json.dumps({"iss": TEAM_ID, "iat": int(time.time())}, separators=(",", ":")).encode())
        r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        token = f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        _jwt.update(token=token, at=time.time())
        return token


def _http():
    global _client, _no_http2
    if _client is None:
        import httpx
        try:
            _client = httpx.Client(http2=True, timeout=15)
        except ImportError:   # APNs speaks HTTP/2 only: the h2 package is needed (requirements-prod.txt)
            _no_http2 = True
            raise RuntimeError("the h2 package is missing (pip install h2): Live Activity pushes are off")
    return _client


def _send(token: str, env: str, body: dict, priority: int) -> tuple[int, str]:
    """-> (HTTP status, Apple's reason). Tests replace this function."""
    for attempt in (0, 1):
        r = _http().post(f"{HOSTS.get(env, HOSTS['production'])}/3/device/{token}", content=json.dumps(body, separators=(",", ":")),
                         headers={"authorization": f"bearer {_provider_token(force=attempt == 1)}", "apns-push-type": "liveactivity",
                                  "apns-topic": f"{BUNDLE_ID}.push-type.liveactivity", "apns-priority": str(priority),
                                  "apns-expiration": str(int(time.time()) + 3600), "content-type": "application/json"})
        reason = ""
        if r.status_code != 200:
            try:
                reason = r.json().get("reason", "")
            except Exception:
                reason = r.text[:100]
        if r.status_code == 403 and reason == "ExpiredProviderToken" and attempt == 0:
            continue
        return r.status_code, reason
    return 403, "ExpiredProviderToken"


def push(row: LiveActivity, state: dict) -> str:
    """Send one state to one card: 'ok' | 'gone' (card ended / token dead) | 'failed'. Wrong environment = tried on the other one once."""
    body, prio = payload(state, row.lang or "en")
    env = row.env or "production"
    try:
        status, reason = _send(row.token, env, body, prio)
        if status == 400 and reason in ("BadDeviceToken", "BadEnvironmentKeyInToken"):
            other = "sandbox" if env == "production" else "production"
            status, reason = _send(row.token, other, body, prio)
            if status == 200:
                row.env = other
    except Exception as exc:
        print(f"[live activity] push error: {str(exc)[:150]}", flush=True)
        return "failed"
    if status == 200:
        return "ok"
    if status == 410 or reason in ("Unregistered", "ExpiredToken", "BadDeviceToken"):
        return "gone"
    print(f"[live activity] APNs said {status} {reason}", flush=True)   # never the token (it identifies the phone)
    return "failed"


# ---------- following jobs ----------
_queue: "queue.Queue[str]" = queue.Queue()
_pending: set[str] = set()
_pending_lock = threading.Lock()
_worker = None


def job_changed(job_id: str) -> None:
    """Called by db.update_job after every change. Cheap: only queues the job id; one background thread does the work (newest state wins)."""
    if not configured() or _no_http2:
        return
    global _worker
    with _pending_lock:
        if job_id in _pending:
            return
        _pending.add(job_id)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="live-activity", daemon=True)
            _worker.start()
    _queue.put(job_id)


def _run() -> None:
    while True:
        job_id = _queue.get()
        with _pending_lock:
            _pending.discard(job_id)
        try:
            follow(job_id)
        except Exception as exc:
            print(f"[live activity] {str(exc)[:150]}", flush=True)


def _due(row: LiveActivity, state: dict) -> bool:
    last = row.last_state or {}
    if state == {k: v for k, v in last.items() if k != "_"}:
        return False
    if state["phase"] in ("done", "failed", "cancelled", "device"):
        return True
    at = row.last_push_at
    if at is not None and at.tzinfo is None:   # SQLite gives naive times (stored as UTC)
        at = at.replace(tzinfo=timezone.utc)
    since = (utcnow() - at).total_seconds() if at else 1e9
    if state.get("step") != last.get("step") or state.get("phase") != last.get("phase"):
        return since >= STEP_GAP
    return since >= MIN_GAP and abs(state.get("progress", 0) - last.get("progress", 0)) >= 0.02


def follow(job_id: str, force: bool = False) -> int:
    """Push the job's current state to every open card that follows it. Returns how many pushes went out. Skipped progress pushes are not lost:
    the next change (or the final one) carries the newest state; a skipped step is retried once after the gap."""
    sent = 0
    retry = False
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None:
            return 0
        rows = s.execute(select(LiveActivity).where(LiveActivity.job_id == job_id, LiveActivity.ended_at.is_(None),
                                                    LiveActivity.token.is_not(None))).scalars().all()
        if not rows:
            return 0
        state = state_for(s, job)
        status = job.status
        for row in rows:
            if not force and not _due(row, state):
                retry = retry or state != {k: v for k, v in (row.last_state or {}).items() if k != "_"}
                continue
            result = push(row, state)
            if result == "ok":
                sent += 1
                row.last_push_at, row.last_state = utcnow(), state
                if state["phase"] in ("done", "failed", "cancelled"):
                    row.ended_at = utcnow()
            elif result == "gone":
                row.ended_at = utcnow()
        s.commit()
    if retry and status not in FINAL:   # a change that came inside the gap: try again when the gap is over
        t = threading.Timer(MIN_GAP, job_changed, args=(job_id,))
        t.daemon = True
        t.start()
    return sent


def link_upload(user_id: int, upload_id: str, job_id: str) -> None:
    """A background upload arrived as a job: the card started for that upload now follows the job."""
    try:
        with Session() as s:
            rows = s.execute(select(LiveActivity).where(LiveActivity.user_id == user_id, LiveActivity.upload_id == upload_id,
                                                        LiveActivity.ended_at.is_(None))).scalars().all()
            for row in rows:
                row.job_id = job_id
            s.commit()
        if rows:
            job_changed(job_id)
    except Exception as exc:
        print(f"[live activity] link: {str(exc)[:150]}", flush=True)


# ---------- the app's calls ----------
class Register(BaseModel):
    activity_id: str
    token: str | None = None
    env: str | None = None
    lang: str | None = None
    upload_id: str | None = None
    job_id: str | None = None


def _clean(v: str | None, n: int) -> str | None:
    v = (v or "").strip()
    return v[:n] if v and all(c.isalnum() or c in "-_" for c in v) else None


@router.post("/api/live-activity")
def register(body: Register, user: User = Depends(auth.current_user)):
    """The app started a card (or got a new push token for it): remember it and what it follows. Answers {"ok", "pushing"}."""
    aid = _clean(body.activity_id, 100)
    if not aid:
        raise HTTPException(status_code=400, detail="Unknown activity.")
    token = (body.token or "").strip().lower()
    if token and (len(token) > 400 or any(c not in "0123456789abcdef" for c in token)):
        raise HTTPException(status_code=400, detail="Bad token.")
    upload_id, job_id = _clean(body.upload_id, 64), _clean(body.job_id, 32)
    with Session() as s:
        if job_id:
            job = s.get(Job, job_id)
            if job is None or job.user_id != user.id:
                raise HTTPException(status_code=404, detail="Video not found.")
        row = s.execute(select(LiveActivity).where(LiveActivity.activity_id == aid)).scalar_one_or_none()
        if row is not None and row.user_id != user.id:   # another account on this phone now: the card is theirs
            row.user_id, row.job_id, row.upload_id, row.last_state, row.last_push_at = user.id, None, None, None, None
        if row is None:
            # one card at a time per user: older cards the app did not end are not followed any more
            for old in s.execute(select(LiveActivity).where(LiveActivity.user_id == user.id, LiveActivity.ended_at.is_(None))).scalars().all():
                old.ended_at = utcnow()
            row = LiveActivity(activity_id=aid, user_id=user.id)
            s.add(row)
        if token:
            row.token = token
        if body.env in ("production", "sandbox"):
            row.env = body.env
        if body.lang in ("en", "my"):
            row.lang = body.lang
        if upload_id:
            row.upload_id = upload_id
            if not job_id:   # the upload may already have arrived
                since = utcnow() - timedelta(days=2)
                for jid, params in s.execute(select(Job.id, Job.params).where(Job.user_id == user.id, Job.created_at >= since)
                                             .order_by(Job.created_at.desc()).limit(50)).all():
                    if (params or {}).get("client_upload_id") == upload_id:
                        job_id = jid
                        break
        if job_id:
            row.job_id = job_id
        row.ended_at = None
        row.updated_at = utcnow()
        s.commit()
        follows = row.job_id if row.token else None
    if follows:
        job_changed(follows)   # the app may go to the background right now: the card should already show the server's state
    return {"ok": True, "pushing": configured()}


class End(BaseModel):
    activity_id: str


@router.post("/api/live-activity/end")
def end(body: End, user: User = Depends(auth.current_user)):
    """The app ended the card itself (video shown, cancelled): stop pushing to it."""
    aid = _clean(body.activity_id, 100)
    with Session() as s:
        row = s.execute(select(LiveActivity).where(LiveActivity.activity_id == aid, LiveActivity.user_id == user.id)).scalar_one_or_none() if aid else None
        if row is not None and row.ended_at is None:
            row.ended_at = utcnow()
            s.commit()
    return {"ok": True}
