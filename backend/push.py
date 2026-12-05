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


def message_json(token: str, title: str, body: str, push_id: int) -> dict:
    return {"message": {
        "token": token,
        "notification": {"title": title, "body": body},
        "data": {"push_id": str(push_id)},
        "android": {"priority": "high", "notification": {"channel_id": CHANNEL, "icon": "ic_stat_recat", "color": "#8B5CF6", "sound": "default"}},
        "apns": {"payload": {"aps": {"sound": "default"}}},
    }}


def _send_one(token: str, title: str, body: str, push_id: int) -> str:
    """-> 'ok' | 'dead' (token no longer valid: delete it) | 'failed'. Tests replace this function."""
    import requests
    try:
        r = _session_post(f"https://fcm.googleapis.com/v1/projects/{project_id()}/messages:send",
                          message_json(token, title, body, push_id), _access_token())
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


@router.post("/api/push/token")
def save_token(body: TokenBody, user: User = Depends(auth.current_user)):
    tok = (body.token or "").strip()
    if not tok or len(tok) > 512:
        raise HTTPException(status_code=400, detail="Bad token.")
    platform = body.platform if body.platform in ("ios", "android") else ""
    with Session() as s:
        row = s.execute(select(PushToken).where(PushToken.token == tok)).scalar_one_or_none()
        if row is None:
            row = PushToken(token=tok, user_id=user.id, created_at=utcnow())
            s.add(row)
        row.user_id, row.platform, row.device_id, row.updated_at = user.id, platform, (body.device_id or "")[:128], utcnow()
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


def _deliver(msg_id: int, tokens: list[str], title: str, body: str):
    sent = failed = 0
    dead: list[str] = []
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for tok, res in zip(tokens, pool.map(lambda t: _send_one(t, title, body, msg_id), tokens)):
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
        m = s.get(PushMessage, msg_id)
        if status == "error":
            failed = len(tokens) - sent - len(dead)   # the rest never went out
        m.sent, m.failed, m.removed, m.status, m.error = sent, failed, len(dead), status, error
        s.commit()
    print(f"[push] message {msg_id}: {sent} sent, {failed} failed, {len(dead)} dead tokens removed", flush=True)


def start_delivery(msg_id, tokens, title, body):   # tests replace this to run in the same thread
    threading.Thread(target=_deliver, args=(msg_id, tokens, title, body), daemon=True).start()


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
        q = select(PushToken.token, PushToken.user_id).join(User, User.id == PushToken.user_id).where(User.status == "active")
        if body.target != "all":
            q = q.where(PushToken.user_id.in_(ids))
        rows = s.execute(q).all()
        tokens = [r[0] for r in rows]
        users = len({r[1] for r in rows})
        if body.target == "user":
            u = s.get(User, ids[0])
            if not u:
                raise HTTPException(status_code=404, detail="That user does not exist.")
            label = u.email
        elif body.target == "batch":
            label = f"{len(ids)} user" + ("s" if len(ids) != 1 else "")
        else:
            label = "All active users"
        if not tokens:
            raise HTTPException(status_code=409, detail="None of these users has the phone app with notifications turned on.")
        m = PushMessage(title=title, body=text, target=body.target, user_ids=ids, target_label=label, users=users, devices=len(tokens),
                        status="sending", admin_id=admin.id, admin_email=admin.email, created_at=utcnow())
        s.add(m)
        s.flush()
        _audit(s, admin, "push.send", "push", m.id, title, {"target": body.target, "target_label": label, "users": users, "devices": len(tokens)})
        s.commit()
        out = _row(m)
    start_delivery(out["id"], tokens, title, text)
    return out
