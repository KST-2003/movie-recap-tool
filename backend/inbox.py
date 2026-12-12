"""Notifications page + free credit gifts (owner, 2026-12-12).

User side: Profile -> Notifications lists the user's notifications (admin messages sent from the admin Push page, credit gifts). Unread ones
show as a number badge (`GET /api/notifications/unread`); opening the page marks them read. A gift has a Claim button until it expires:
claiming adds its credits to the user's BOUGHT credits (users.credit_seconds, 1 credit = 60) once, and the app shows a celebration.

Admin side (/api/admin/gifts): give N credits to all users / a filtered group / chosen users, with a title, a description and a claim
deadline (hours or days). Optional push: the phones / browsers get a notification that opens the Notifications page. Every gift and every
claim is in the audit log (gift.give, gift.claim)."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, update

import auth
from admin.routes import _audit, _iso, require_admin
from db import GiftBatch, Notification, PushToken, Session, User, utcnow

MAX_TITLE, MAX_BODY = 100, 500
MAX_CREDITS = 10000
MAX_HOURS = 90 * 24
MAX_SELECTED = 500
LIST_LIMIT = 100
PLANS = ("free", "plus", "pro")

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin/gifts", dependencies=[Depends(require_admin)])


def _aware(dt):
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt   # SQLite gives naive UTC times


def add_messages(s, user_ids: list[int] | None, kind: str, title: str, body: str, *, credits: int = 0, expires_at=None,
                 gift_id: int | None = None, push_message_id: int | None = None) -> int:
    """One Notification per user (None = every active user). The caller commits. -> how many."""
    if user_ids is None:
        user_ids = list(s.execute(select(User.id).where(User.status == "active")).scalars().all())
    now = utcnow()
    s.add_all([Notification(user_id=uid, kind=kind, title=title, body=body, credits=credits, expires_at=expires_at, gift_id=gift_id,
                            push_message_id=push_message_id, created_at=now) for uid in dict.fromkeys(user_ids)])
    return len(set(user_ids))


def _item(n: Notification, now) -> dict:
    exp = _aware(n.expires_at)
    state = None
    if n.kind == "gift":
        state = "claimed" if n.claimed_at else ("expired" if exp and exp <= now else "open")
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "credits": n.credits or 0, "expires_at": _iso(n.expires_at),
            "claimed_at": _iso(n.claimed_at), "read": n.read_at is not None, "state": state, "created_at": _iso(n.created_at)}


# ---------- user ----------

def _unread(s, user_id: int) -> int:
    return s.execute(select(func.count(Notification.id)).where(Notification.user_id == user_id, Notification.read_at.is_(None))).scalar_one()


@router.get("/api/notifications/unread")
def unread(user: User = Depends(auth.current_user)):
    with Session() as s:
        return {"count": _unread(s, user.id)}


@router.get("/api/notifications")
def list_mine(user: User = Depends(auth.current_user)):
    now = utcnow()
    with Session() as s:
        rows = s.execute(select(Notification).where(Notification.user_id == user.id)
                         .order_by(Notification.id.desc()).limit(LIST_LIMIT)).scalars().all()
        return {"items": [_item(n, now) for n in rows], "unread": _unread(s, user.id)}


class ReadBody(BaseModel):
    ids: list[int] | None = None   # None = all


@router.post("/api/notifications/read")
def mark_read(body: ReadBody, user: User = Depends(auth.current_user)):
    with Session() as s:
        q = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
        if body.ids is not None:
            q = q.where(Notification.id.in_(body.ids[:500]))
        s.execute(q.values(read_at=utcnow()))
        s.commit()
        return {"unread": _unread(s, user.id)}


@router.post("/api/notifications/{nid}/claim")
def claim(nid: int, user: User = Depends(auth.current_user)):
    now = utcnow()
    with Session() as s:
        n = s.get(Notification, nid)
        if n is None or n.user_id != user.id or n.kind != "gift":
            raise HTTPException(status_code=404, detail="This gift was not found.")
        if n.claimed_at:
            raise HTTPException(status_code=409, detail="You already claimed this gift.")
        if _aware(n.expires_at) and _aware(n.expires_at) <= now:
            raise HTTPException(status_code=410, detail="This gift has expired.")
        # one claim only, even with two taps at once: the row is marked first, and only the request that marked it adds the credits
        done = s.execute(update(Notification).where(Notification.id == nid, Notification.claimed_at.is_(None))
                         .values(claimed_at=now, read_at=func.coalesce(Notification.read_at, now))).rowcount
        if done != 1:
            raise HTTPException(status_code=409, detail="You already claimed this gift.")
        u = s.get(User, user.id)
        credits = int(n.credits or 0)
        u.credit_seconds = max(0.0, u.credit_seconds or 0.0) + credits * 60
        _audit(s, u, "gift.claim", "user", u.id, f"+{credits} credits", {"notification": nid, "gift": n.gift_id})
        s.commit()
        return {"ok": True, "credits": credits, "bought_credits": round(u.credit_seconds / 60, 1)}


# ---------- admin ----------

class Filter(BaseModel):
    plan: str = ""                 # free | plus | pro | "" = any
    q: str = ""                    # part of the login name
    joined_days: int = 0           # accounts made in the last N days (0 = any)
    with_app: bool = False         # only users with notifications on (phone app or browser)


class GiftBody(BaseModel):
    title: str
    body: str
    credits: int
    expires_hours: int = 72
    target: str = "all"            # all | filter | selected
    filter: Filter = Filter()
    user_ids: list[int] = []
    push: bool = False


def _recipients(s, body_target: str, f: Filter, ids: list[int], viewer: User) -> list[int]:
    """Active accounts. All / filter leave out trial logins (shared) and the owner account; chosen users may be anyone active."""
    q = select(User.id).where(User.status == "active")
    if body_target == "selected":
        return list(s.execute(q.where(User.id.in_(ids))).scalars().all())
    q = q.where(User.is_trial.is_(False), User.is_superadmin.is_(False))
    if body_target == "filter":
        if f.plan:
            if f.plan not in PLANS:
                raise HTTPException(status_code=400, detail="Unknown plan.")
            q = q.where(User.plan == f.plan)
        if f.q.strip():
            q = q.where(User.email.like(f"%{f.q.strip().lower()}%"))
        if f.joined_days > 0:
            q = q.where(User.created_at >= utcnow() - timedelta(days=min(f.joined_days, 3650)))
        if f.with_app:
            q = q.where(User.id.in_(select(PushToken.user_id)))
    return list(s.execute(q).scalars().all())


def _check(b: GiftBody):
    if b.target not in ("all", "filter", "selected"):
        raise HTTPException(status_code=400, detail="Choose who gets it.")
    if b.target == "selected" and not b.user_ids:
        raise HTTPException(status_code=400, detail="Choose at least one user.")
    if len(b.user_ids) > MAX_SELECTED:
        raise HTTPException(status_code=400, detail=f"At most {MAX_SELECTED} chosen users at once. Use a filter for more.")


class PreviewBody(BaseModel):
    target: str = "all"
    filter: Filter = Filter()
    user_ids: list[int] = []


@admin_router.post("/preview")
def preview(body: PreviewBody, admin: User = Depends(require_admin)):
    """How many users a gift would reach (and a few of their names)."""
    g = GiftBody(title="x", body="x", credits=1, target=body.target, filter=body.filter, user_ids=body.user_ids)
    _check(g)
    with Session() as s:
        ids = _recipients(s, g.target, g.filter, g.user_ids, admin)
        sample = s.execute(select(User.email).where(User.id.in_(ids[:8]))).scalars().all() if ids else []
        devices = s.execute(select(func.count(func.distinct(PushToken.user_id))).where(PushToken.user_id.in_(ids))).scalar_one() if ids else 0
        return {"users": len(ids), "sample": sample, "with_notifications": devices}


def _batch_row(s, b: GiftBatch) -> dict:
    claimed = s.execute(select(func.count(Notification.id)).where(Notification.gift_id == b.id, Notification.claimed_at.is_not(None))).scalar_one()
    return {"id": b.id, "title": b.title, "body": b.body, "credits": b.credits, "expires_at": _iso(b.expires_at), "target": b.target,
            "target_label": b.target_label or "", "users": b.users or 0, "claimed": claimed, "push": bool(b.push),
            "push_message_id": b.push_message_id, "admin_email": b.admin_email or "", "created_at": _iso(b.created_at),
            "expired": _aware(b.expires_at) <= utcnow()}


@admin_router.get("")
def list_gifts(page: int = 1, per_page: int = 10):
    per_page, page = max(1, min(50, per_page)), max(1, page)
    with Session() as s:
        total = s.execute(select(func.count(GiftBatch.id))).scalar_one()
        rows = s.execute(select(GiftBatch).order_by(GiftBatch.id.desc()).offset((page - 1) * per_page).limit(per_page)).scalars().all()
        import push
        return {"total": total, "page": page, "per_page": per_page, "push_configured": push.configured(), "items": [_batch_row(s, b) for b in rows]}


@admin_router.get("/{gid}")
def gift_detail(gid: int):
    with Session() as s:
        b = s.get(GiftBatch, gid)
        if not b:
            raise HTTPException(status_code=404, detail="Not found.")
        out = _batch_row(s, b)
        rows = s.execute(select(User.email, Notification.claimed_at).join(User, User.id == Notification.user_id)
                         .where(Notification.gift_id == gid).order_by(Notification.claimed_at.is_(None), User.email).limit(500)).all()
        out["recipients"] = [{"email": e, "claimed_at": _iso(c)} for e, c in rows]
        return out


@admin_router.post("")
def give(body: GiftBody, admin: User = Depends(require_admin)):
    title, text = (body.title or "").strip(), (body.body or "").strip()
    if not title or not text:
        raise HTTPException(status_code=400, detail="Write a title and a description.")
    if len(title) > MAX_TITLE or len(text) > MAX_BODY:
        raise HTTPException(status_code=400, detail=f"The title can be {MAX_TITLE} characters and the description {MAX_BODY}.")
    if not 1 <= body.credits <= MAX_CREDITS:
        raise HTTPException(status_code=400, detail=f"Give between 1 and {MAX_CREDITS} credits.")
    if not 1 <= body.expires_hours <= MAX_HOURS:
        raise HTTPException(status_code=400, detail="The gift can be claimed for 1 hour up to 90 days.")
    _check(body)
    import push
    if body.push and not push.configured():
        raise HTTPException(status_code=503, detail=push.NOT_SET)
    with Session() as s:
        ids = _recipients(s, body.target, body.filter, list(dict.fromkeys(int(i) for i in body.user_ids)), admin)
        if not ids:
            raise HTTPException(status_code=409, detail="No user matches. Change the filter or the chosen users.")
        if body.target == "selected":
            label = s.execute(select(User.email).where(User.id == ids[0])).scalar_one() if len(ids) == 1 else f"{len(ids)} users"
        elif body.target == "filter":
            f = body.filter
            parts = [f"plan {f.plan}" if f.plan else "", f"name has '{f.q.strip()}'" if f.q.strip() else "",
                     f"joined in {f.joined_days} days" if f.joined_days > 0 else "", "notifications on" if f.with_app else ""]
            label = f"{len(ids)} users ({', '.join(p for p in parts if p) or 'all'})"
        else:
            label = "All active users"
        expires = utcnow() + timedelta(hours=body.expires_hours)
        g = GiftBatch(title=title, body=text, credits=body.credits, expires_at=expires, target=body.target, target_label=label[:255], users=len(ids),
                      push=body.push, admin_id=admin.id, admin_email=admin.email, created_at=utcnow())
        s.add(g)
        s.flush()
        add_messages(s, ids, "gift", title, text, credits=body.credits, expires_at=expires, gift_id=g.id)
        toks = []
        if body.push:
            m, toks = push.queue_message(s, admin, title, text, "batch", ids if body.target == "selected" else [], f"Gift: {label}"[:255], ids, {})
            g.push_message_id = m.id
        _audit(s, admin, "gift.give", "gift", g.id, f"{body.credits} credits: {title}",
               {"target": body.target, "target_label": label, "users": len(ids), "credits": body.credits, "expires_at": _iso(expires), "push": body.push})
        s.commit()
        out = _batch_row(s, g)
    if toks:
        push.start_delivery(out["push_message_id"], toks, title, text,
                            {"open": "notifications", "kind": "gift", "ttl": body.expires_hours * 3600})
    return out
