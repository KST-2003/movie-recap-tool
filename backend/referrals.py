"""Referral codes: an admin makes a code and gives it to people they bring in; an account that uses the code is counted as that admin's.
No reward is attached (yet): it only tells the owner which admin brought which users.

A code reaches an account in two ways:
  - the admin types it in "Add user" (or later in Manage) when making the login, or
  - the user enters it once in the user app (account box -> "Referral code").
Admins see their own codes and the accounts that used them; the superadmin sees every admin's codes and totals.
Codes are never deleted once used (switched off instead), so the history stays.

Normal users have codes too (2026-12-01): every user may get ONE personal invite code (`POST /api/referral/mine`, made on first ask,
stored in the same table with admin_id = the user's id; "admin_id" means OWNER). A friend uses it like an admin's code. Only the
superadmin sees user-owned codes in the admin app (marked "user"); a user sees their own code and how many accounts used it."""
import re
import secrets
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

import auth
import ratelimit
from db import ReferralCode, Session, User, utcnow

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O/1/I/L: easy to read out or type from a message
CODE_PREFIX = "RC-"
CODE_RE = re.compile(r"^RC-[A-Z0-9]{4,12}$")
MAX_CODES_PER_ADMIN = 50
INVALID = "That referral code is not valid."
ALREADY = "Your account already has a referral code."
OWN = "You cannot use your own invite code."
PERSONAL_NOTE = "personal invite code"

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin/referral-codes")


def _iso(dt):
    if not dt:
        return None
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).isoformat()


def normalize(code: str | None) -> str:
    """Users type codes in any case, with spaces or without the prefix: 'rc k7m2 pq9x', 'K7M2PQ9X' -> 'RC-K7M2PQ9X'."""
    alnum = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    if len(alnum) == 10 and alnum.startswith("RC"):
        alnum = alnum[2:]
    return CODE_PREFIX + alnum if alnum else ""


def make_code(s) -> str:
    while True:
        code = CODE_PREFIX + "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        if not s.execute(select(ReferralCode.id).where(ReferralCode.code == code)).first():
            return code


def find_active(s, code: str | None):
    """The active code row for what was typed, or None. Custom codes have any length 4-12, so 'RC-KYAW' / 'rckyaw' / 'kyaw' all find RC-KYAW
    (and a custom code that itself starts with RC, e.g. RC-RCMOVIE, is still found when typed in full)."""
    alnum = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    tries = [CODE_PREFIX + alnum] + ([CODE_PREFIX + alnum[2:]] if alnum.startswith("RC") else [])
    tries = [t for t in tries if CODE_RE.match(t)]
    if not tries:
        return None
    rows = s.execute(select(ReferralCode).where(ReferralCode.code.in_(tries), ReferralCode.active.is_(True))).scalars().all()
    return next((r for t in tries for r in rows if r.code == t), None)


CUSTOM_BAD = "A code is 4 to 12 letters or numbers, e.g. KYAW2026."
TAKEN = "That code is already taken. Please choose another."


def custom_code(text: str) -> str:
    """An admin's own code: 'kyaw2026', 'RC-KYAW2026', 'Kyaw 2026' -> 'RC-KYAW2026'. 400 when it is not 4-12 letters / numbers."""
    t = (text or "").strip().upper()
    if t.startswith(("RC-", "RC ")):
        t = t[3:]
    t = re.sub(r"[\s-]", "", t)
    if not re.fullmatch(r"[A-Z0-9]{4,12}", t):
        raise HTTPException(status_code=400, detail=CUSTOM_BAD)
    return CODE_PREFIX + t


def attach(user: User, row: ReferralCode) -> None:
    user.referral_code_id = row.id
    user.referred_at = utcnow()


def info(row: ReferralCode | None) -> dict | None:
    if row is None:
        return None
    return {"code_id": row.id, "code": row.code, "admin_id": row.admin_id, "admin_label": row.admin_label, "note": row.note}


def info_map(s, users) -> dict[int, dict]:
    """{user id: referral info} for the given users (only those that have a code)."""
    ids = {u.referral_code_id for u in users if u.referral_code_id}
    if not ids:
        return {}
    rows = {r.id: r for r in s.execute(select(ReferralCode).where(ReferralCode.id.in_(ids))).scalars().all()}
    return {u.id: info(rows.get(u.referral_code_id)) for u in users if u.referral_code_id in rows}


def visible_to(viewer: User, ref: dict | None) -> dict | None:
    """The superadmin sees every account's referral; an admin only those that came with one of THEIR codes."""
    if ref is None:
        return None
    return ref if viewer.is_superadmin or ref.get("admin_id") == viewer.id else None


def code_of(user: User) -> str | None:
    """For /api/auth/me: the code the user's account carries (the user sees only the code, not who owns it)."""
    if not user.referral_code_id:
        return None
    with Session() as s:
        row = s.get(ReferralCode, user.referral_code_id)
        return row.code if row else None


# ---------- user side ----------

class UseCode(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)


@router.post("/api/referral")
def use_code(body: UseCode, user: User = Depends(auth.current_user)):
    if user.is_admin:
        raise HTTPException(status_code=400, detail="Admin accounts do not use referral codes.")
    ratelimit.referral_attempt(user.id)   # 10 tries an hour: codes cannot be guessed by trying
    from admin.routes import _audit_self
    with Session() as s:
        u = s.get(User, user.id)
        if u.referral_code_id:
            raise HTTPException(status_code=409, detail=ALREADY)
        row = find_active(s, body.code)
        if row is None:
            raise HTTPException(status_code=400, detail=INVALID)
        if row.admin_id == u.id:
            raise HTTPException(status_code=400, detail=OWN)
        attach(u, row)
        _audit_self(s, u, "referral.use", {"code": row.code, "admin": row.admin_label})
        s.commit()
        return {"referral_code": row.code}


def use_on_login(s, user: User, code: str) -> None:
    """The optional "Referral code" field of the login page (owner, 2026-12-01: users only log in with the username + password the
    admin gave them, so the code is typed there). Only for an account that has no code yet: an account that already has one ignores
    the field (it may be typed again on another device). Raises 400 for a wrong or own code, so the login is not completed."""
    ratelimit.referral_attempt(user.id)
    row = find_active(s, code)
    if row is None:
        raise HTTPException(status_code=400, detail=INVALID)
    if row.admin_id == user.id:
        raise HTTPException(status_code=400, detail=OWN)
    from admin.routes import _audit_self
    attach(user, row)
    _audit_self(s, user, "referral.use", {"code": row.code, "owner": row.admin_label, "at_login": True})


def _mine(s, user_id: int):
    return s.execute(select(ReferralCode).where(ReferralCode.admin_id == user_id).order_by(ReferralCode.id)).scalars().first()


def my_invite(user: User) -> dict | None:
    """For /api/auth/me: the user's own invite code and how many accounts used it (None until they asked for one)."""
    if user.is_admin:
        return None
    with Session() as s:
        row = _mine(s, user.id)
        if row is None:
            return None
        n = s.execute(select(func.count()).select_from(User).where(User.referral_code_id == row.id)).scalar_one()
        return {"code": row.code, "joined": int(n), "active": bool(row.active)}


@router.post("/api/referral/mine")
def get_my_code(user: User = Depends(auth.current_user)):
    """A normal user's personal invite code: made the first time they ask, the same code afterwards."""
    if user.is_admin:
        raise HTTPException(status_code=400, detail="Admins make their codes on the admin page.")
    from admin.routes import _audit_self
    with Session() as s:
        if _mine(s, user.id) is None:
            row = ReferralCode(code=make_code(s), admin_id=user.id, admin_label=user.email, note=PERSONAL_NOTE, active=True)
            s.add(row)
            s.flush()
            _audit_self(s, s.get(User, user.id), "referral.create", {"code": row.code, "personal": True})
            s.commit()
    return my_invite(user)


# ---------- admin side ----------

def _require_admin(user: User = Depends(auth.current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admins only.")
    return user


def _row(r: ReferralCode, users: int, users_month: int) -> dict:
    return {"id": r.id, "code": r.code, "admin_id": r.admin_id, "admin_label": r.admin_label, "note": r.note, "active": bool(r.active),
            "created_at": _iso(r.created_at), "users": users, "users_month": users_month}


def _counts(s, ids):
    if not ids:
        return {}, {}
    month = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = dict(s.execute(select(User.referral_code_id, func.count()).where(User.referral_code_id.in_(ids)).group_by(User.referral_code_id)).all())
    recent = dict(s.execute(select(User.referral_code_id, func.count()).where(User.referral_code_id.in_(ids), User.referred_at >= month)
                            .group_by(User.referral_code_id)).all())
    return total, recent


def _own_or_super(admin: User, row: ReferralCode | None) -> ReferralCode:
    if row is None or (row.admin_id != admin.id and not admin.is_superadmin):
        raise HTTPException(status_code=404, detail="Unknown referral code.")
    return row


@admin_router.get("")
def list_codes(admin_id: int | None = None, admin: User = Depends(_require_admin)):
    """An admin: their own codes. The superadmin: every code (or one admin's with ?admin_id=) + a summary per admin."""
    with Session() as s:
        q = select(ReferralCode).order_by(ReferralCode.id.desc())
        if not admin.is_superadmin:
            q = q.where(ReferralCode.admin_id == admin.id)
        elif admin_id is not None:
            q = q.where(ReferralCode.admin_id == admin_id)
        rows = s.execute(q).scalars().all()
        total, recent = _counts(s, [r.id for r in rows])
        items = [_row(r, int(total.get(r.id, 0)), int(recent.get(r.id, 0))) for r in rows]
        owners = {r[0]: bool(r[1]) for r in s.execute(select(User.id, User.is_admin).where(User.id.in_({r.admin_id for r in rows}))).all()} if rows else {}
        for r, it in zip(rows, items):   # owner_is_user: a normal user's personal invite code (owner deleted: known from the code's note)
            it["owner_is_user"] = (not owners[r.admin_id]) if r.admin_id in owners else r.note == PERSONAL_NOTE
        out = {"items": items, "can_see_all": bool(admin.is_superadmin), "max_codes": MAX_CODES_PER_ADMIN}
        if admin.is_superadmin:
            summary: dict[int, dict] = {}
            for it in items:
                a = summary.setdefault(it["admin_id"], {"admin_id": it["admin_id"], "admin_label": it["admin_label"], "codes": 0, "users": 0, "users_month": 0,
                                                       "owner_is_user": it["owner_is_user"]})
                a["codes"] += 1
                a["users"] += it["users"]
                a["users_month"] += it["users_month"]
            live = dict(s.execute(select(User.id, User.email).where(User.id.in_(list(summary)))).all()) if summary else {}
            for a in summary.values():
                a["admin_label"] = live.get(a["admin_id"], a["admin_label"])
                a["admin_deleted"] = a["admin_id"] not in live
            out["by_admin"] = sorted(summary.values(), key=lambda a: (-a["users"], a["admin_label"] or ""))
            out["referred_total"] = int(s.execute(select(func.count()).select_from(User).where(User.referral_code_id.is_not(None))).scalar_one())
            out["users_total"] = int(s.execute(select(func.count()).select_from(User).where(User.is_admin.is_(False))).scalar_one())
            out["admins"] = [{"id": i, "label": e} for i, e in s.execute(select(User.id, User.email).where(User.is_admin.is_(True)).order_by(User.email)).all()]
        return out


class NewCode(BaseModel):
    note: str | None = Field(None, max_length=120)
    code: str | None = Field(None, max_length=40)   # optional: the admin's own code (empty = a random one)
    admin_id: int | None = None                      # superadmin only: make the code FOR this admin (owner, 2026-12-01)


@admin_router.post("")
def create_code(body: NewCode, admin: User = Depends(_require_admin)):
    from admin.routes import _audit
    with Session() as s:
        owner = admin
        if body.admin_id is not None and body.admin_id != admin.id:
            if not admin.is_superadmin:
                raise HTTPException(status_code=403, detail="Only the owner can make codes for other admins.")
            owner = s.get(User, body.admin_id)
            if owner is None or not owner.is_admin:
                raise HTTPException(status_code=400, detail="Codes can only be given to admin accounts.")
        have = s.execute(select(func.count()).select_from(ReferralCode).where(ReferralCode.admin_id == owner.id)).scalar_one()
        if have >= MAX_CODES_PER_ADMIN:
            raise HTTPException(status_code=400, detail=f"You can have at most {MAX_CODES_PER_ADMIN} referral codes.")
        if (body.code or "").strip():
            code = custom_code(body.code)
            if s.execute(select(ReferralCode.id).where(ReferralCode.code == code)).first():
                raise HTTPException(status_code=409, detail=TAKEN)
        else:
            code = make_code(s)
        row = ReferralCode(code=code, admin_id=owner.id, admin_label=owner.email, note=(body.note or "").strip() or None, active=True)
        s.add(row)
        s.flush()
        _audit(s, admin, "referral.create", "referral", row.id, row.code, {"note": row.note, **({"for_admin": owner.email} if owner.id != admin.id else {})})
        s.commit()
        return _row(row, 0, 0)


class CodePatch(BaseModel):
    note: str | None = Field(None, max_length=120)
    active: bool | None = None


@admin_router.patch("/{code_id}")
def update_code(code_id: int, body: CodePatch, admin: User = Depends(_require_admin)):
    from admin.routes import _audit
    with Session() as s:
        row = _own_or_super(admin, s.get(ReferralCode, code_id))
        changes = {}
        if body.note is not None and (body.note.strip() or None) != row.note:
            changes["note"] = {"from": row.note, "to": body.note.strip() or None}
            row.note = body.note.strip() or None
        if body.active is not None and body.active != bool(row.active):
            changes["active"] = {"from": bool(row.active), "to": body.active}
            row.active = body.active
        if changes:
            _audit(s, admin, "referral.update", "referral", row.id, row.code, changes)
        s.commit()
        total, recent = _counts(s, [row.id])
        return _row(row, int(total.get(row.id, 0)), int(recent.get(row.id, 0)))


@admin_router.delete("/{code_id}")
def delete_code(code_id: int, admin: User = Depends(_require_admin)):
    """Only a code nobody used yet (a mistake); a used code is switched off instead, so the record stays."""
    from admin.routes import _audit
    with Session() as s:
        row = _own_or_super(admin, s.get(ReferralCode, code_id))
        if s.execute(select(User.id).where(User.referral_code_id == row.id).limit(1)).first():
            raise HTTPException(status_code=400, detail="This code has been used, so it cannot be deleted. Switch it off instead.")
        _audit(s, admin, "referral.delete", "referral", row.id, row.code, {"note": row.note})
        s.delete(row)
        s.commit()
        return {"ok": True}


@admin_router.get("/{code_id}/users")
def code_users(code_id: int, admin: User = Depends(_require_admin)):
    with Session() as s:
        row = _own_or_super(admin, s.get(ReferralCode, code_id))
        users = s.execute(select(User).where(User.referral_code_id == row.id).order_by(User.referred_at.desc())).scalars().all()
        return {"code": _row(row, len(users), 0), "users": [
            {"id": u.id, "email": u.email, "status": u.status, "is_trial": bool(u.is_trial), "created_at": _iso(u.created_at),
             "referred_at": _iso(u.referred_at)} for u in users]}
