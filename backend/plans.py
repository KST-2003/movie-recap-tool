"""Subscription plans (owner, 2026-12-03): free | plus | pro, stored in users.plan.

Voices per plan (enforced HERE for create_job, /rerender and /preview-line; the apps only show it):
  free = every voice and feature, paid with credits (owner, 2026-12-03); Nara voices cost 0 credits on Free (credits.FREE_RATES)
  plus = Standard + GPU voices (VoxCPM2 narrators NAR-xx and the GPU character looks)
  pro  = everything (also the Gemini voices: set A, the 30 voices and Gemini looks)
Subtitles-only output uses no voice: allowed on every plan.
A Plus video whose GPU voice fails is NOT voiced with Gemini (the video fails cleanly) unless PLUS_GEMINI_FALLBACK=1.

Free plan (owner, 2026-12-04) = anyone may sign up. The admin ACTIVATES it for ONE MONTH after the 500 THB monthly payment
(user_keys.activated): the key box opens and the activation credits (admin Settings, 10) are added. While active, videos run on the
user's own Gemini key, at most free_video_minutes a day (admin Settings, 10) of VIDEO, Nara voices free. When the month ends
(lapse_free) the key is removed, the key box disappears and the unused activation credits expire. A Free account that is not active
(and a Plus / Pro account whose end date passed) can still make videos with BOUGHT credits, on our key, at the normal rates.
Plus = 2,000 credits a month, Pro = 2,300 (PLAN_CREDITS; the calendar month resets them).
TRIAL account (users.is_trial) = ONE shared login used by many people: the account limits are huge and any number of devices may sign in
(nobody is signed out); the real limit is per DEVICE: users.trial_device_seconds (set by the admin, default FREE_DEVICE_SECONDS 120) of video
for the device's whole life, charged inside admission_session so simultaneous uploads cannot pass it, plus a per-IP day cap
(max(FREE_IP_SECONDS_PER_DAY, 3 x the per-device time)). Each device sees only its own videos (main.owns). Its voices follow its plan.
Accounts made before plans existed (and admins) are "pro": nothing changes for them. Paid plans: payment stays manual (the admin sets
plan + months + minutes); prices (Thai baht) are runtime settings shown on the profile page and the website."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from config import (DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES, FREE_ACCOUNT_DAILY_MINUTES, FREE_ACCOUNT_MONTHLY_MINUTES,
                    FREE_DEVICE_SECONDS, FREE_IP_SECONDS_PER_DAY, FREE_PLAN_DAILY_MINUTES, FREE_PLAN_MONTHLY_MINUTES, PAID_PLAN_DAILY_MINUTES, PAID_PLAN_MONTHLY_MINUTES,
                    PLUS_GEMINI_FALLBACK)
import db
from db import Job, User, UserDevice, utcnow

PLANS = ("free", "plus", "pro")
ALLOWED = {"free": {"none", "standard", "gpu", "gemini"}, "plus": {"none", "standard", "gpu"}, "pro": {"none", "standard", "gpu", "gemini"}}
NEEDS = {"gpu": "plus", "gemini": "pro"}   # the cheapest plan that has this kind of voice

FREE_AZURE = "Moe Moe and Ko Ko are part of the Plus and Pro plans. On the Free plan please choose Hla Hla, Nwe Nwe, Zayar or Kaung."
NEEDS_PLUS = "This voice is part of the Plus and Pro plans. Please choose a Standard voice, or contact the admin to upgrade your plan."
NEEDS_PRO = "This voice is part of the Pro plan. Please choose another voice, or contact the admin to upgrade your plan."
FREE_NO_EDIT = "Editing a video is part of the Plus and Pro plans. Please contact the admin to upgrade your plan."
NOT_ACTIVATED = ("Your Free plan is not active. To make videos with your own Gemini API key, please contact the admin to activate it "
                 "(500 THB a month). You can also top up credits to make videos.")
FREE_DAY_USED = ("The Free plan's {m:g} video minutes for today are used and you have no credits left. Top up credits to keep going, "
                 "try again tomorrow, or contact the admin to upgrade your plan.")

import os as _os
PLAN_CREDITS = {"plus": int(_os.getenv("PLUS_MONTHLY_CREDITS", "2000")), "pro": int(_os.getenv("PRO_MONTHLY_CREDITS", "2300"))}   # a month, reset monthly
GPU_DOWN_PLUS = "The voice you chose is not available right now. Please try again a little later, or choose a Standard voice."


def plan_of(user: User | None) -> str:
    if user is None or user.is_admin:
        return "pro"
    if db.ended(user):   # the plan's end date passed: a Free account (not activated) until the admin renews it (owner, 2026-12-04)
        return "free"
    p = getattr(user, "plan", None)
    return p if p in PLANS else "pro"


def allowance_minutes(user: User) -> tuple[int, int]:
    """Daily and monthly CREDITS that apply now. Free plan (active or not) and a paid plan past its end date: none (only credits from the
    activation / top-ups; an active Free plan's daily cap is in VIDEO minutes: free_video_left). A trial keeps its shared limits."""
    if plan_of(user) == "free" and not is_shared(user):
        return 0, 0
    return user.daily_minutes, user.monthly_minutes


def lapse_free(user_id: int) -> bool:
    """The Free plan's month is over: remove the key (and its counters), close the key box, expire the unused activation credits.
    Not while one of the user's own-key videos is still waiting / running (it would lose its key half way): done on a later request.
    Returns True when something was changed."""
    with db.Session() as s:
        u = s.get(User, user_id)
        if u is None or u.free_active_until is None:
            return False
        until = u.free_active_until if u.free_active_until.tzinfo else u.free_active_until.replace(tzinfo=timezone.utc)
        if until > utcnow():
            return False
        busy = s.execute(select(Job.params).where(Job.user_id == u.id, Job.status.in_(("queued", "running")))).scalars().all()
        if any((p or {}).get("user_key") for p in busy):
            return False
        gone = min(max(0.0, u.activation_credit_seconds or 0.0), max(0.0, u.credit_seconds or 0.0))
        u.credit_seconds = max(0.0, (u.credit_seconds or 0.0) - gone)
        u.activation_credit_seconds = 0.0
        u.free_activated_at = u.free_active_until = None
        u.gemini_key_enc = u.gemini_key_last4 = u.gemini_key_status = u.gemini_key_error = u.gemini_key_checked_at = None
        u.gemini_key_day, u.gemini_key_used, u.gemini_key_blocked_day, u.gemini_key_limit = None, 0, None, None
        u.gemini_key_editable = False
        s.add(db.AuditLog(admin_id=u.id, admin_email=u.email, action="free.lapse", target_type="user", target_id=str(u.id),
                          target_label=u.email, details={"until": until.isoformat(), "credits_expired": round(gone / 60, 2)}))
        s.commit()
        print(f"[free] user {u.id}: the Free month ended, key removed, {gone / 60:.2f} activation credits expired", flush=True)
        return True


def free_video_left(s, user: User) -> float | None:
    """Free plan (own key): VIDEO seconds left today (admin Settings -> free_daily_minutes, UTC day). None for other accounts.
    Counts today's new videos (not editor re-renders); one that failed / was cancelled before it started does not count."""
    import user_keys
    from admin import settings as S
    if not user_keys.in_use(user):
        return None
    day0 = db.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = s.execute(select(Job.status, Job.params, Job.data).where(Job.user_id == user.id, Job.created_at >= day0)).all()
    used = 0.0
    for st, p, d in rows:
        p, d = p or {}, d or {}
        if p.get("edit") or (st in ("error", "cancelled") and not d.get("started_at")):
            continue
        used += float(p.get("free_day_seconds", p.get("video_seconds")) or 0)   # only the part inside the free minutes
    return max(0.0, S.free_daily_minutes() * 60 - used)


def limits_for(plan: str) -> tuple[int, int, int]:
    """(daily minutes, monthly minutes, device_limit) an admin's plan choice sets (still editable afterwards)."""
    if plan == "free":
        return 0, 0, 1   # Free: no credit allowance (credits come from the activation and top-ups)
    n = PLAN_CREDITS.get(plan, PLAN_CREDITS["plus"])
    return n, n, 1   # Plus / Pro: credits a month, no separate daily cap


def trial_limits() -> tuple[int, int, int]:
    """A trial (shared) login: huge account limits, any number of devices (the real limit is per device)."""
    return FREE_ACCOUNT_DAILY_MINUTES, FREE_ACCOUNT_MONTHLY_MINUTES, 0


def is_shared(user: User | None) -> bool:
    """A trial account: one login for many people, limited per device."""
    return bool(user is not None and user.is_trial and not user.is_admin)


def device_seconds(user: User) -> float:
    return float(getattr(user, "trial_device_seconds", None) or FREE_DEVICE_SECONDS)


def ip_seconds(user: User) -> float:
    return max(FREE_IP_SECONDS_PER_DAY, 3 * device_seconds(user)) if FREE_IP_SECONDS_PER_DAY > 0 else 0


def voice_kind(output: str | None, voice_quality: str | None, gpu: bool) -> str:
    """none (subtitles only) | standard | gpu | gemini for a new video, after create_job settled the voice."""
    if output == "subtitles":
        return "none"
    if voice_quality == "standard":
        return "standard"
    return "gpu" if gpu else "gemini"


def project_kind(params: dict, tts_model: str | None) -> str:
    """The kind of voice a finished video uses (for editing it)."""
    import voxcpm_tts
    if (params or {}).get("output") == "subtitles":
        return "none"
    if (params or {}).get("voice_quality") == "standard":
        return "standard"
    return "gpu" if voxcpm_tts.is_vox(tts_model) else "gemini"


def allows(plan: str, kind: str) -> bool:
    return kind in ALLOWED.get(plan, ALLOWED["pro"])


def check(user: User, kind: str, voice: str | None = None) -> None:
    """Refuse (403, user text) a voice the user's plan does not include. Free: every voice (paid with credits; Nara free while the own
    key is active). A trial (shared) login: Standard voices on our CPU (Nara) only, as before."""
    plan = plan_of(user)
    if plan == "free" and is_shared(user):
        if kind not in ("none", "standard"):
            raise HTTPException(status_code=403, detail=NEEDS_PLUS)
        if kind == "standard" and voice is not None:
            import nara_tts
            if not nara_tts.is_nara_voice(voice):
                raise HTTPException(status_code=403, detail=FREE_AZURE)
        return
    if not allows(plan, kind):
        raise HTTPException(status_code=403, detail=NEEDS_PRO if NEEDS.get(kind) == "pro" else NEEDS_PLUS)


def check_edit(user: User, kind: str) -> None:
    """Editor re-renders and line previews: the video's voice must be in the plan (Free: every voice, paid with credits). An active Free
    account edits on its own key, so the key must work; a Free account that is not active edits with bought credits on our key."""
    import user_keys
    if is_shared(user):   # trial (shared) login: no editing (as before)
        raise HTTPException(status_code=402, detail=FREE_NO_EDIT)
    if user_keys.in_use(user):
        if not user.gemini_key_enc:
            raise HTTPException(status_code=402, detail=user_keys.NEED_KEY)
        if not user_keys.working(user):
            raise HTTPException(status_code=402, detail=user_keys.KEY_USED_UP if user_keys.blocked(user) else user_keys.KEY_FAILED)
    check(user, kind)


def gemini_fallback_allowed(plan: str | None) -> bool:
    """May a GPU video that could not be voiced on the GPU be voiced with Gemini instead? (pro: yes; plus: only with PLUS_GEMINI_FALLBACK)."""
    return plan != "plus" or PLUS_GEMINI_FALLBACK


# ---------- trial accounts: seconds per device and per IP ----------

def device_used_message(user: User | None = None) -> str:
    mins = (device_seconds(user) if user is not None else FREE_DEVICE_SECONDS) / 60
    return f"This device has used its {mins:g} trial minutes. Please contact the admin to get a plan."


IP_USED = "Trial videos from this network are used up for today. Please try again tomorrow, or contact the admin to get a plan."


def device_row(s, user_id: int, device_id: str | None) -> UserDevice:
    did = device_id or "unknown"
    row = s.execute(select(UserDevice).where(UserDevice.user_id == user_id, UserDevice.device_id == did)).scalar_one_or_none()
    if row is None:   # a token without a device (scripts) or a device removed meanwhile: count it under its own row
        row = UserDevice(user_id=user_id, device_id=did, name="Unknown device", free_used_seconds=0.0)
        s.add(row)
        s.flush()
    return row


def _day_start() -> datetime:
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def ip_used_today(s, ip: str) -> float:
    """Trial seconds charged today to videos sent from this IP (any device, any free login)."""
    rows = s.execute(select(Job.params).where(Job.created_at >= _day_start())).scalars().all()
    return sum(float((p or {}).get("free_seconds") or 0) for p in rows if (p or {}).get("free_ip") == ip)


def free_left(s, user: User, device_id: str | None, ip: str) -> dict:
    row = s.execute(select(UserDevice).where(UserDevice.user_id == user.id, UserDevice.device_id == (device_id or "unknown"))).scalar_one_or_none()
    used = float(row.free_used_seconds or 0.0) if row else 0.0
    total = device_seconds(user)
    dev = max(0.0, total - used)
    cap = ip_seconds(user)
    ip_left = max(0.0, cap - ip_used_today(s, ip)) if cap > 0 else dev
    return {"device_total": total, "device_used": round(used, 1), "device_left": round(dev, 1),
            "ip_left": round(ip_left, 1), "left": round(min(dev, ip_left), 1)}


def admit_free(s, user: User, device_id: str | None, ip: str, seconds: float, cut) -> tuple[float, dict]:
    """Inside admission_session: how much of this upload a free device may use, cut the file if needed (cut(limit) -> new length),
    and charge the device. Returns (seconds kept, params to store on the job)."""
    left = free_left(s, user, device_id, ip)
    if left["device_left"] < 1:
        raise HTTPException(status_code=402, detail=device_used_message(user))
    if left["ip_left"] < 1:
        raise HTTPException(status_code=402, detail=IP_USED)
    allowed = min(left["device_left"], left["ip_left"])
    extra = {}
    if seconds > allowed + 0.5:
        full = seconds
        seconds = min(cut(allowed), allowed)
        extra.update(trimmed_from=round(full, 1), trimmed_to=round(seconds, 1), trimmed_reason="trial")
    row = device_row(s, user.id, device_id)
    row.free_used_seconds = float(row.free_used_seconds or 0.0) + seconds
    extra.update(free_seconds=round(seconds, 2), free_device_row=row.id, free_ip=ip, trial_device=device_id or "unknown")
    return seconds, extra


def public_rates(plan: str) -> dict:
    """Credits per minute by voice group, named for users (no model / provider names): standard = Hla Hla, Nwe Nwe, Zayar, Kaung;
    standard_plus = Moe Moe, Ko Ko; natural = narrator / character voices; high = High quality; subtitles = subtitles only."""
    import credits
    r = credits.rates_for(plan)
    return {"standard": r["nara"], "standard_plus": r["azure"], "natural": r["gpu"], "high": r["high"], "subtitles": r["subtitles"]}


def public_plans() -> list[dict]:
    """What the profile page shows (no model or provider names: CLAUDE.md rule)."""
    from admin import settings as S
    return [
        {"id": "free", "price_thb": 0, "entry_thb": S.free_entry_thb(), "usage": "key", "minutes_day": S.free_daily_minutes(), "activation_credits": S.free_activation_credits(),
         "credits_month": 0, "rates": public_rates("free"), "voices": ["standard", "natural", "high"], "editor": True},
        {"id": "plus", "price_thb": S.plan_price_thb("plus"), "options": S.plan_options("plus"), "credits_month": PLAN_CREDITS["plus"],
         "rates": public_rates("plus"), "voices": ["standard", "natural"], "editor": True},
        {"id": "pro", "price_thb": S.plan_price_thb("pro"), "options": S.plan_options("pro"), "credits_month": PLAN_CREDITS["pro"],
         "rates": public_rates("pro"), "voices": ["standard", "natural", "high"], "editor": True},
    ]


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
