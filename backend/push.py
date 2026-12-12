"""Push notifications (owner, 2026-12-05): admins send a title + message from the admin dashboard to the phone app.

Phones: the app (frontend/src/push.js, plugin @capacitor-firebase/messaging) asks for permission, gets a Firebase Cloud Messaging (FCM) token
and saves it here (POST /api/push/token); it removes it on log out (DELETE). One token = one installed app; it belongs to whoever is logged in
on that phone (the row moves when another user logs in there). iPhone and Android both go through FCM, so there is ONE sender.

Sending: FCM HTTP v1 (`messages:send`, one request per phone, 8 at a time) with a service-account key of the Firebase project
(FCM_SERVICE_ACCOUNT_FILE; the project id is read from the key). Not set = the admin page says so and sending answers 503.
Dead tokens (app uninstalled, Google says UNREGISTERED / invalid token) are deleted while sending.
Admin: /api/admin/push (list + counts, send, one message's detail); every send is in the audit log (push.send). Any admin may send."""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

import auth
from admin.routes import _audit, _iso, require_admin
from db import PushMessage, PushToken, Session, User, utcnow

KEY_FILE = os.getenv("FCM_SERVICE_ACCOUNT_FILE", "").strip()
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
WORKERS = int(os.getenv("PUSH_WORKERS", "8"))
CHANNEL = "recat"                 # Android notification channel (made by the app, push.js)
MAX_TITLE, MAX_BODY, MAX_USERS = 100, 500, 500
NOT_SET = "Push notifications are not set up on the server yet (Firebase key missing)."

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin/push", dependencies=[Depends(require_admin)])

_creds = None
_creds_lock = threading.Lock()
_session = None


def configured() -> bool:
    return bool(KEY_FILE) and os.path.isfile(KEY_FILE)


def project_id() -> str:
    with open(KEY_FILE) as f:
        return json.load(f)["project_id"]


def _access_token() -> str:
    """OAuth token for FCM from the service-account key (google-auth, refreshed when it expires)."""
    global _creds, _session
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    import requests
    with _creds_lock:
        if _creds is None:
            _creds = service_account.Credentials.from_service_account_file(KEY_FILE, scopes=[SCOPE])
            _session = requests.Session()
        if not _creds.valid:
            _creds.refresh(Request(session=_session))
        return _creds.token


TTL_NEWS, TTL_VIDEO = 3 * 86400, 86400   # how long a browser push waits for a closed browser (owner 2026-12-12): news 3 days, video ready 1 day


def message_json(token: str, title: str, body: str, push_id: int, platform: str = "", data: dict | None = None) -> dict:
    """FCM message. `data` = extra keys for the app (open: notifications | job, job_id, kind, ttl). Browsers ("web") get a data-only
    message that our service worker (frontend/public/recat-push-sw.js) shows itself; it waits at most `ttl` seconds for a closed
    browser, and a newer one of the same kind replaces an older one not delivered yet (Topic)."""
    extra = dict(data or {})
    ttl = int(extra.pop("ttl", TTL_NEWS))
    payload = {"push_id": str(push_id), **{k: str(v) for k, v in extra.items() if v is not None}}
    if platform == "web":
        return {"message": {
            "token": token,
            "data": {**payload, "title": title, "body": body},
            "webpush": {"headers": {"TTL": str(max(60, min(ttl, 28 * 86400))), "Urgency": "high", "Topic": (payload.get("kind") or "news")[:32]}},
        }}
    return {"message": {
        "token": token,
        "notification": {"title": title, "body": body},
        "data": payload,
        "android": {"priority": "high", "notification": {"channel_id": CHANNEL, "icon": "ic_stat_recat", "color": "#8B5CF6", "sound": "default"}},
        "apns": {"payload": {"aps": {"sound": "default"}}},
    }}


def _send_one(token: str, title: str, body: str, push_id: int, platform: str = "", data: dict | None = None) -> str:
    """-> 'ok' | 'dead' (token no longer valid: delete it) | 'failed'. Tests replace this function."""
    import requests
    try:
        r = _session_post(f"https://fcm.googleapis.com/v1/projects/{project_id()}/messages:send",
                          message_json(token, title, body, push_id, platform, data), _access_token())
    except requests.RequestException as e:
        print(f"[push] send error: {str(e)[:150]}", flush=True)
        return "failed"
    if r.status_code == 200:
        return "ok"
    text = r.text[:300]
    if r.status_code == 404 or "UNREGISTERED" in text or ("INVALID_ARGUMENT" in text and "token" in text.lower()):
        return "dead"
    print(f"[push] FCM {r.status_code}: {text}", flush=True)
    return "failed"


def _session_post(url, payload, token):
    return _session.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=20)


# ---------- phones ----------

class TokenBody(BaseModel):
    token: str
    platform: str = ""
    device_id: str = ""
    lang: str = ""


WEB_CONFIG = os.getenv("FIREBASE_WEB_CONFIG", "").strip()   # the Firebase console's web app config (JSON); not secret
WEB_VAPID = os.getenv("FIREBASE_VAPID_KEY", "").strip()     # Cloud Messaging -> Web Push certificates -> public key


@router.get("/api/push/web-config")
def web_config():
    """Browser push (the website and its service worker read this): off until both values are in the server's .env."""
    try:
        cfg = json.loads(WEB_CONFIG) if WEB_CONFIG else None
    except ValueError:
        cfg = None
    ok = bool(cfg and cfg.get("apiKey") and cfg.get("appId") and cfg.get("messagingSenderId") and WEB_VAPID and configured())
    return {"enabled": ok, "config": cfg if ok else None, "vapid_key": WEB_VAPID if ok else None}


@router.post("/api/push/token")
def save_token(body: TokenBody, user: User = Depends(auth.current_user)):
    tok = (body.token or "").strip()
    if not tok or len(tok) > 512:
        raise HTTPException(status_code=400, detail="Bad token.")
    platform = body.platform if body.platform in ("ios", "android", "web") else ""
    with Session() as s:
        row = s.execute(select(PushToken).where(PushToken.token == tok)).scalar_one_or_none()
        if row is None:
            row = PushToken(token=tok, user_id=user.id, created_at=utcnow())
            s.add(row)
        row.user_id, row.platform, row.device_id, row.updated_at = user.id, platform, (body.device_id or "")[:128], utcnow()
        row.lang = body.lang if body.lang in ("en", "my") else (row.lang or None)
        s.commit()
    return {"ok": True}


@router.delete("/api/push/token")
def drop_token(body: TokenBody, user: User = Depends(auth.current_user)):
    with Session() as s:
        row = s.execute(select(PushToken).where(PushToken.token == (body.token or "").strip(), PushToken.user_id == user.id)).scalar_one_or_none()
        if row:
            s.delete(row)
            s.commit()
    return {"ok": True}


# ---------- admin ----------

class SendBody(BaseModel):
    title: str
    body: str
    target: str = "all"            # all | user | batch
    user_ids: list[int] = []


def _row(m: PushMessage) -> dict:
    return {"id": m.id, "title": m.title, "body": m.body, "target": m.target, "target_label": m.target_label or "", "users": m.users or 0,
            "devices": m.devices or 0, "sent": m.sent or 0, "failed": m.failed or 0, "removed": m.removed or 0, "status": m.status,
            "error": m.error or "", "admin_email": m.admin_email or "", "created_at": _iso(m.created_at)}


@admin_router.get("")
def list_messages(page: int = 1, per_page: int = 10):
    per_page = max(1, min(50, per_page))
    page = max(1, page)
    with Session() as s:
        total = s.execute(select(func.count(PushMessage.id))).scalar_one()
        items = s.execute(select(PushMessage).order_by(PushMessage.id.desc()).offset((page - 1) * per_page).limit(per_page)).scalars().all()
        devices = s.execute(select(func.count(PushToken.id))).scalar_one()
        users = s.execute(select(func.count(func.distinct(PushToken.user_id)))).scalar_one()
        return {"configured": configured(), "devices": devices, "users_with_devices": users, "total": total, "page": page, "per_page": per_page,
                "items": [_row(m) for m in items]}


@admin_router.get("/{msg_id}")
def get_message(msg_id: int):
    with Session() as s:
        m = s.get(PushMessage, msg_id)
        if not m:
            raise HTTPException(status_code=404, detail="Not found.")
        out = _row(m)
        ids = list(m.user_ids or [])[:MAX_USERS]
        out["recipients"] = [u.email for u in s.execute(select(User).where(User.id.in_(ids))).scalars().all()] if ids else []
        return out


def _deliver(msg_id: int | None, tokens: list, title: str, body: str, data: dict | None = None):
    """Send to every (token, platform) (a plain token = a phone). msg_id None = not an admin message (video ready): nothing to count."""
    sent = failed = 0
    dead: list[str] = []
    pairs = [(t, "") if isinstance(t, str) else tuple(t) for t in tokens]
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for (tok, _), res in zip(pairs, pool.map(lambda p: _send_one(p[0], title, body, msg_id or 0, p[1], data), pairs)):
                if res == "ok":
                    sent += 1
                elif res == "dead":
                    dead.append(tok)
                else:
                    failed += 1
        status, error = "done", None
    except Exception as e:   # e.g. the key file cannot be read
        status, error = "error", str(e)[:500]
        print(f"[push] message {msg_id} failed: {error}", flush=True)
    with Session() as s:
        if dead:
            for row in s.execute(select(PushToken).where(PushToken.token.in_(dead))).scalars().all():
                s.delete(row)
        m = s.get(PushMessage, msg_id) if msg_id else None
        if status == "error":
            failed = len(pairs) - sent - len(dead)   # the rest never went out
        if m:
            m.sent, m.failed, m.removed, m.status, m.error = sent, failed, len(dead), status, error
        s.commit()
    if msg_id:
        print(f"[push] message {msg_id}: {sent} sent, {failed} failed, {len(dead)} dead tokens removed", flush=True)


def start_delivery(msg_id, tokens, title, body, data=None):   # tests replace this to run in the same thread
    threading.Thread(target=_deliver, args=(msg_id, tokens, title, body, data), daemon=True).start()


def tokens_for(s, user_ids: list[int] | None, platforms: tuple | None = None) -> list[tuple[str, str]]:
    """(token, platform) of active users (None = every active user), optionally only some platforms."""
    q = select(PushToken.token, PushToken.platform).join(User, User.id == PushToken.user_id).where(User.status == "active")
    if user_ids is not None:
        q = q.where(PushToken.user_id.in_(user_ids))
    if platforms is not None:
        q = q.where(PushToken.platform.in_(platforms))
    return [(t, p or "") for t, p in s.execute(q).all()]


def notify_user(user_id: int, title: str, body: str, data: dict, platforms: tuple | None = None) -> int:
    """A push to one user's devices outside the admin page (video ready). Never raises; -> devices tried."""
    if not configured():
        return 0
    try:
        with Session() as s:
            toks = tokens_for(s, [user_id], platforms)
        if toks:
            start_delivery(None, toks, title, body, data)
        return len(toks)
    except Exception as exc:
        print(f"[push] notify failed: {str(exc)[:150]}", flush=True)
        return 0


READY = {"en": ("Your video is ready! 🍿", "Tap to watch it in Recat Studio."),
         "my": ("ဗီဒီယို အသင့်ဖြစ်ပါပြီ! 🍿", "Recat Studio တွင် ကြည့်ရန် နှိပ်ပါ။")}


def video_ready(job, user_id: int | None = None, long_id: str | None = None) -> int:
    """A finished video -> a push to the user's BROWSERS (phones already get it on the Live Activity / progress card). A video still
    to be drawn on the device is not ready yet. Never raises; -> browsers tried."""
    if not configured():
        return 0
    try:
        if job is not None:
            result = (job.data or {}).get("result") or {}
            if (job.params or {}).get("device_render") and result.get("device_plan") and not result.get("video_file"):
                return 0
            user_id = job.user_id
        with Session() as s:
            rows = s.execute(select(PushToken.token, PushToken.lang).join(User, User.id == PushToken.user_id)
                             .where(PushToken.user_id == user_id, PushToken.platform == "web", User.status == "active")).all()
        data = {"open": "job", "kind": "video", "ttl": TTL_VIDEO, **({"job_id": job.id} if job is not None else {"long_id": long_id})}
        for lang in {r[1] if r[1] in READY else "en" for r in rows}:
            toks = [(t, "web") for t, l in rows if (l if l in READY else "en") == lang]
            start_delivery(None, toks, *READY[lang], data)
        return len(rows)
    except Exception as exc:
        print(f"[push] video ready failed: {str(exc)[:150]}", flush=True)
        return 0


def queue_message(s, admin: User, title: str, text: str, target: str, ids: list[int], label: str, recipients: list[int] | None,
                  data: dict) -> tuple[PushMessage, list]:
    """Save an admin message (history) for these recipients (None = every active user) and return it with the tokens to send to.
    The caller commits, then calls start_delivery."""
    toks = tokens_for(s, recipients)
    users = len(set(s.execute(select(PushToken.user_id).where(PushToken.token.in_([t for t, _ in toks]))).scalars().all())) if toks else 0
    m = PushMessage(title=title, body=text, target=target, user_ids=ids, target_label=label, users=users, devices=len(toks),
                    status="sending" if toks else "done", admin_id=admin.id, admin_email=admin.email, created_at=utcnow())
    s.add(m)
    s.flush()
    return m, toks


@admin_router.post("")
def send(body: SendBody, admin: User = Depends(require_admin)):
    title, text = (body.title or "").strip(), (body.body or "").strip()
    if not title or not text:
        raise HTTPException(status_code=400, detail="Write a title and a message.")
    if len(title) > MAX_TITLE or len(text) > MAX_BODY:
        raise HTTPException(status_code=400, detail=f"The title can be {MAX_TITLE} characters and the message {MAX_BODY}.")
    if body.target not in ("all", "user", "batch"):
        raise HTTPException(status_code=400, detail="Choose who gets it.")
    ids = list(dict.fromkeys(int(i) for i in body.user_ids))
    if body.target == "user" and len(ids) != 1:
        raise HTTPException(status_code=400, detail="Choose one user.")
    if body.target == "batch" and not ids:
        raise HTTPException(status_code=400, detail="Choose at least one user.")
    if len(ids) > MAX_USERS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_USERS} users at once. Use 'All active users' for more.")
    if not configured():
        raise HTTPException(status_code=503, detail=NOT_SET)
    with Session() as s:
        if body.target == "user":
            u = s.get(User, ids[0])
            if not u:
                raise HTTPException(status_code=404, detail="That user does not exist.")
            label = u.email
        elif body.target == "batch":
            label = f"{len(ids)} user" + ("s" if len(ids) != 1 else "")
        else:
            label = "All active users"
        recipients = None if body.target == "all" else ids
        m, toks = queue_message(s, admin, title, text, body.target, ids, label, recipients, {})
        import inbox   # it also lands in each user's Notifications page (badge), with or without a phone
        inbox.add_messages(s, recipients, "message", title, text, push_message_id=m.id)
        _audit(s, admin, "push.send", "push", m.id, title, {"target": body.target, "target_label": label, "users": m.users, "devices": len(toks)})
        s.commit()
        out = _row(m)
    if toks:
        start_delivery(out["id"], toks, title, text, {"open": "notifications", "kind": "news", "ttl": TTL_NEWS})
    return out
