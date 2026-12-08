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


def _fcm_ready() -> bool:
    try:
        import push as fcm
        return fcm.configured()
    except Exception:
        return False


def _send_fcm(row: LiveActivity, state: dict) -> tuple[int, str]:
    """Android: a high-priority Firebase DATA message; the app's messaging service (RecatMessagingService.java) draws / updates the progress
    notification from it, also when the app is closed. -> (HTTP status, Google's error status). Tests replace this function."""
    import push as fcm
    import requests
    final = state["phase"] in ("done", "failed", "cancelled")
    msg = {"message": {"token": row.token,
                       "data": {"type": "recat_progress", "state": json.dumps(state, separators=(",", ":")), "title": row.title or "",
                                "lang": row.lang or "en", "kind": row.kind or "recap", "sent": str(int(time.time()))},
                       "android": {"priority": "high", "ttl": "600s" if not final else "86400s",
                                   "collapse_key": "recat_progress"}}}
    try:
        r = fcm._session_post(f"https://fcm.googleapis.com/v1/projects/{fcm.project_id()}/messages:send", msg, fcm._access_token())
    except requests.RequestException as e:
        return 0, str(e)[:100]
    if r.status_code == 200:
        return 200, ""
    try:
        err = r.json().get("error", {})
        reason = err.get("status", "") + " " + " ".join(d.get("errorCode", "") for d in err.get("details", []) if isinstance(d, dict))
    except Exception:
        reason = r.text[:100]
    return r.status_code, reason.strip()


def push(row: LiveActivity, state: dict) -> str:
    """Send one state to one card: 'ok' | 'gone' (card ended / token dead) | 'failed'. iPhone: APNs (wrong environment = tried on the
    other one once). Android (env "fcm"): Firebase data message."""
    if (row.env or "") == "fcm":
        if not _fcm_ready():
            return "failed"
        try:
            status, reason = _send_fcm(row, state)
        except Exception as exc:
            print(f"[live activity] fcm error: {str(exc)[:150]}", flush=True)
            return "failed"
        if status == 200:
            return "ok"
        if "UNREGISTERED" in reason or (status == 400 and "INVALID_ARGUMENT" in reason and "token" in reason.lower()) or status == 404:
            return "gone"
        print(f"[live activity] FCM said {status} {reason[:80]}", flush=True)
        return "failed"
    if not configured() or _no_http2:
        return "failed"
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


# ---------- following jobs and Long videos ----------
_queue: "queue.Queue[str]" = queue.Queue()
_pending: set[str] = set()
_pending_lock = threading.Lock()
_worker = None


def _enabled() -> bool:
    return (configured() and not _no_http2) or _fcm_ready()


def _enqueue(key: str) -> None:
    if not _enabled():
        return
    global _worker
    with _pending_lock:
        if key in _pending:
            return
        _pending.add(key)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="live-activity", daemon=True)
            _worker.start()
    _queue.put(key)


def job_changed(job_id: str) -> None:
    """Called by db.update_job after every change. Cheap: only queues the job id; one background thread does the work (newest state wins)."""
    _enqueue("job:" + job_id)


def long_changed(long_id: str) -> None:
    """Called by long_video.py when a Long video starts joining, is ready, fails or is cancelled."""
    _enqueue("long:" + long_id)


def _run() -> None:
    while True:
        key = _queue.get()
        with _pending_lock:
            _pending.discard(key)
        try:
            kind, _, ident = key.partition(":")
            follow_long(ident) if kind == "long" else follow(ident)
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
    if state.get("step") != last.get("step") or state.get("phase") != last.get("phase") or state.get("part") != last.get("part"):
        return since >= STEP_GAP
    return since >= MIN_GAP and abs(state.get("progress", 0) - last.get("progress", 0)) >= 0.02


def _deliver(s, rows, state: dict, force: bool) -> tuple[int, bool]:
    """Push one state to the given cards. -> (pushes sent, a change was held back by the gap)."""
    sent, held = 0, False
    for row in rows:
        if not force and not _due(row, state):
            held = held or state != {k: v for k, v in (row.last_state or {}).items() if k != "_"}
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
    return sent, held


def _retry_later(fn, ident: str) -> None:
    t = threading.Timer(MIN_GAP, fn, args=(ident,))
    t.daemon = True
    t.start()


def _open_rows(s, **where):
    q = select(LiveActivity).where(LiveActivity.ended_at.is_(None), LiveActivity.token.is_not(None))
    for k, v in where.items():
        q = q.where(getattr(LiveActivity, k) == v)
    return s.execute(q).scalars().all()


def follow(job_id: str, force: bool = False) -> int:
    """Push the job's current state to every open card that follows it. Returns how many pushes went out. Skipped progress pushes are not lost:
    the next change (or the final one) carries the newest state; a skipped step is retried once after the gap. A part of a Long video also
    moves the card of the whole film."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None:
            return 0
        long_id = (job.params or {}).get("long_id")
        rows = _open_rows(s, job_id=job_id)
        sent, held, status = 0, False, job.status
        if rows:
            sent, held = _deliver(s, rows, state_for(s, job), force)
    if held and status not in FINAL:   # a change that came inside the gap: try again when the gap is over
        _retry_later(job_changed, job_id)
    if long_id:
        sent += follow_long(long_id, force)
    return sent


def long_state(s, lv) -> dict:
    """The card for a whole Long video: one bar over all parts (weighted by length, like long_video.view), "Part n of N" while they are made,
    then joining, then ready."""
    import long_video
    if lv.status == "done":
        return {"phase": "done", "progress": 1.0, "step": "done", "parts": lv.parts}
    if lv.status == "cancelled":
        return {"phase": "cancelled", "progress": 0.0, "step": "failed", "parts": lv.parts}
    if lv.status == "error":
        return {"phase": "failed", "progress": 0.0, "step": "failed", "parts": lv.parts}
    best = long_video._latest_per_index(long_video._parts(s, lv))
    weights = [min(lv.part_seconds, max(0.0, lv.seconds - i * lv.part_seconds)) for i in range(lv.parts)]
    done = 0
    pct = 0.0
    for i, w in enumerate(weights):
        j = best.get(i)
        if j is not None and j.status == "done":
            done += 1
            pct += w
        elif j is not None and j.status == "running":
            pct += w * (j.progress or 0) / 100
    progress = round(min(0.97, max(0.03, 0.97 * pct / max(1.0, sum(weights)))), 3)
    if lv.status == "joining":
        return {"phase": "working", "progress": max(progress, 0.97), "step": "join", "parts": lv.parts}
    if not best:
        return {"phase": "uploading", "progress": 0.02, "step": "upload", "parts": lv.parts, "part": 1}
    return {"phase": "working", "progress": progress, "step": "parts", "parts": lv.parts, "part": min(lv.parts, done + 1)}


def follow_long(long_id: str, force: bool = False) -> int:
    from db import LongVideo
    with Session() as s:
        lv = s.get(LongVideo, long_id)
        if lv is None:
            return 0
        rows = _open_rows(s, long_id=long_id)
        if not rows:
            return 0
        status = lv.status
        sent, held = _deliver(s, rows, long_state(s, lv), force)
    if held and status not in ("done", "error", "cancelled"):
        _retry_later(long_changed, long_id)
    return sent


def link_upload(user_id: int, upload_id: str, job_id: str) -> None:
    """A background upload arrived as a job: the card started for that upload now follows the job (not for Long video parts: their card
    follows the whole film)."""
    try:
        with Session() as s:
            rows = s.execute(select(LiveActivity).where(LiveActivity.user_id == user_id, LiveActivity.upload_id == upload_id,
                                                        LiveActivity.long_id.is_(None), LiveActivity.ended_at.is_(None))).scalars().all()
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
    long_id: str | None = None
    title: str | None = None
    kind: str | None = None


def _clean(v: str | None, n: int) -> str | None:
    v = (v or "").strip()
    return v[:n] if v and all(c.isalnum() or c in "-_" for c in v) else None


@router.post("/api/live-activity")
def register(body: Register, user: User = Depends(auth.current_user)):
    """The app started a card (or got a new push token for it): remember it and what it follows. Answers {"ok", "pushing"}."""
    aid = _clean(body.activity_id, 100)
    if not aid:
        raise HTTPException(status_code=400, detail="Unknown activity.")
    fcm = body.env == "fcm"   # Android: the app's Firebase token (same one push.py uses); iPhone: the activity's APNs token (hex)
    token = (body.token or "").strip() if fcm else (body.token or "").strip().lower()
    allowed = "0123456789abcdefABCDEFGHIJKLMNOPQRSTUVWXYZghijklmnopqrstuvwxyz:_-" if fcm else "0123456789abcdef"
    if token and (len(token) > 400 or any(c not in allowed for c in token)):
        raise HTTPException(status_code=400, detail="Bad token.")
    upload_id, job_id, long_id = _clean(body.upload_id, 64), _clean(body.job_id, 32), _clean(body.long_id, 32)
    with Session() as s:
        if job_id:
            job = s.get(Job, job_id)
            if job is None or job.user_id != user.id:
                raise HTTPException(status_code=404, detail="Video not found.")
        if long_id:
            from db import LongVideo
            lv = s.get(LongVideo, long_id)
            if lv is None or lv.user_id != user.id:
                raise HTTPException(status_code=404, detail="Video not found.")
        row = s.execute(select(LiveActivity).where(LiveActivity.activity_id == aid)).scalar_one_or_none()
        if row is not None and row.user_id != user.id:   # another account on this phone now: the card is theirs
            row.user_id, row.job_id, row.upload_id, row.long_id, row.last_state, row.last_push_at = user.id, None, None, None, None, None
        if row is None:
            # one card at a time per user: older cards the app did not end are not followed any more
            for old in s.execute(select(LiveActivity).where(LiveActivity.user_id == user.id, LiveActivity.ended_at.is_(None))).scalars().all():
                old.ended_at = utcnow()
            row = LiveActivity(activity_id=aid, user_id=user.id)
            s.add(row)
        if token:
            row.token = token
        if body.env in ("production", "sandbox", "fcm"):
            row.env = body.env
        if body.title:
            row.title = body.title.strip()[:80]
        if body.kind in ("recap", "full", "story", "subtitles", "edit", "long"):
            row.kind = body.kind
        if body.lang in ("en", "my"):
            row.lang = body.lang
        if long_id:
            row.long_id, row.job_id = long_id, None
        if upload_id and not row.long_id:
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
        follows = (row.job_id, row.long_id) if row.token else (None, None)
    if follows[0]:
        job_changed(follows[0])   # the app may go to the background right now: the card should already show the server's state
    if follows[1]:
        long_changed(follows[1])
    return {"ok": True, "pushing": configured() if not fcm else _fcm_ready()}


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


@router.post("/api/live-activity/state")
def card_state(body: End, user: User = Depends(auth.current_user)):
    """What the card should show now (owner, 2026-12-08: an Android card stayed on "Recording the voice-over" after the video was done).
    The app asks when it is opened again and fixes the card: {"state", "title", "kind"} for the job / Long video it follows,
    {"pending": true} while a background upload has not arrived yet, {"ended": true} when nothing is followed (the app removes the card)."""
    aid = _clean(body.activity_id, 100)
    from db import LongVideo
    with Session() as s:
        row = s.execute(select(LiveActivity).where(LiveActivity.activity_id == aid)).scalar_one_or_none() if aid else None
        if row is None or row.user_id != user.id:
            return {"ended": True}
        out = {"title": row.title or "", "kind": row.kind or "recap"}
        if row.long_id:
            lv = s.get(LongVideo, row.long_id)
            return {**out, "state": long_state(s, lv)} if lv is not None else {"ended": True}
        if row.job_id:
            job = s.get(Job, row.job_id)
            return {**out, "state": state_for(s, job)} if job is not None else {"ended": True}
        if row.upload_id and row.ended_at is None and row.updated_at:
            at = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=timezone.utc)
            if (utcnow() - at).total_seconds() < 2 * 86400:
                return {**out, "pending": True}
        return {"ended": True}
