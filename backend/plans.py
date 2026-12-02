"""Subscription plans (owner, 2026-12-03): free | plus | pro, stored in users.plan.

Voices per plan (enforced HERE for create_job, /rerender and /preview-line; the apps only show it):
  free = Standard voices only (Azure + Nara, voice_quality=standard)
  plus = Standard + GPU voices (VoxCPM2 narrators NAR-xx and the GPU character looks)
  pro  = everything (also the Gemini voices: set A, the 30 voices and Gemini looks)
Subtitles-only output uses no voice: allowed on every plan.
A Plus video whose GPU voice fails is NOT voiced with Gemini (the video fails cleanly) unless PLUS_GEMINI_FALLBACK=1.

Free plan = ONE shared login used by many people: the account limits are huge and any number of devices may sign in (nobody is signed
out); the real limit is per DEVICE: FREE_DEVICE_SECONDS (120) of video for the device's whole life, charged inside admission_session so
simultaneous uploads cannot pass it, plus FREE_IP_SECONDS_PER_DAY (600) per caller IP per UTC day. No editor re-renders / previews.
Accounts made before plans existed (and admins) are "pro": nothing changes for them. Paid plans: payment stays manual (the admin sets
plan + months + minutes); prices (Kyat) are runtime settings shown on the profile page and the website."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from config import (DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES, FREE_ACCOUNT_DAILY_MINUTES, FREE_ACCOUNT_MONTHLY_MINUTES,
                    FREE_DEVICE_SECONDS, FREE_IP_SECONDS_PER_DAY, PLUS_GEMINI_FALLBACK)
from db import Job, User, UserDevice, utcnow

PLANS = ("free", "plus", "pro")
ALLOWED = {"free": {"none", "standard"}, "plus": {"none", "standard", "gpu"}, "pro": {"none", "standard", "gpu", "gemini"}}
NEEDS = {"gpu": "plus", "gemini": "pro"}   # the cheapest plan that has this kind of voice

NEEDS_PLUS = "This voice is part of the Plus and Pro plans. Please choose a Standard voice, or contact the admin to upgrade your plan."
NEEDS_PRO = "This voice is part of the Pro plan. Please choose another voice, or contact the admin to upgrade your plan."
FREE_NO_EDIT = "Editing a video is part of the Plus and Pro plans. Please contact the admin to upgrade your plan."
GPU_DOWN_PLUS = "The voice you chose is not available right now. Please try again a little later, or choose a Standard voice."


def plan_of(user: User | None) -> str:
    if user is None or user.is_admin:
        return "pro"
    p = getattr(user, "plan", None)
    return p if p in PLANS else "pro"


def limits_for(plan: str) -> tuple[int, int, int]:
    """(daily minutes, monthly minutes, device_limit) an admin's plan choice sets (still editable afterwards)."""
    if plan == "free":
        return FREE_ACCOUNT_DAILY_MINUTES, FREE_ACCOUNT_MONTHLY_MINUTES, 0
    return DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES, 1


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


def check(user: User, kind: str) -> None:
    """Refuse (403, user text) a voice the user's plan does not include."""
    plan = plan_of(user)
    if not allows(plan, kind):
        raise HTTPException(status_code=403, detail=NEEDS_PRO if NEEDS.get(kind) == "pro" else NEEDS_PLUS)


def check_edit(user: User, kind: str) -> None:
    """Editor re-renders and line previews: not on the free plan; otherwise the video's voice must be in the plan."""
    if plan_of(user) == "free":
        raise HTTPException(status_code=402, detail=FREE_NO_EDIT)
    check(user, kind)


def gemini_fallback_allowed(plan: str | None) -> bool:
    """May a GPU video that could not be voiced on the GPU be voiced with Gemini instead? (pro: yes; plus: only with PLUS_GEMINI_FALLBACK)."""
    return plan != "plus" or PLUS_GEMINI_FALLBACK


# ---------- free plan: seconds per device and per IP ----------

def device_used_message() -> str:
    return f"This device has used its free {FREE_DEVICE_SECONDS / 60:g} minutes. Please get a Plus or Pro plan."


IP_USED = "Free videos from this network are used up for today. Please try again tomorrow, or get a Plus or Pro plan."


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
    """Free-plan seconds charged today to videos sent from this IP (any device, any free login)."""
    rows = s.execute(select(Job.params).where(Job.created_at >= _day_start())).scalars().all()
    return sum(float((p or {}).get("free_seconds") or 0) for p in rows if (p or {}).get("free_ip") == ip)


def free_left(s, user: User, device_id: str | None, ip: str) -> dict:
    row = s.execute(select(UserDevice).where(UserDevice.user_id == user.id, UserDevice.device_id == (device_id or "unknown"))).scalar_one_or_none()
    used = float(row.free_used_seconds or 0.0) if row else 0.0
    dev = max(0.0, FREE_DEVICE_SECONDS - used)
    ip_left = max(0.0, FREE_IP_SECONDS_PER_DAY - ip_used_today(s, ip)) if FREE_IP_SECONDS_PER_DAY > 0 else dev
    return {"device_total": FREE_DEVICE_SECONDS, "device_used": round(used, 1), "device_left": round(dev, 1),
            "ip_left": round(ip_left, 1), "left": round(min(dev, ip_left), 1)}


def admit_free(s, user: User, device_id: str | None, ip: str, seconds: float, cut) -> tuple[float, dict]:
    """Inside admission_session: how much of this upload a free device may use, cut the file if needed (cut(limit) -> new length),
    and charge the device. Returns (seconds kept, params to store on the job)."""
    left = free_left(s, user, device_id, ip)
    if left["device_left"] < 1:
        raise HTTPException(status_code=402, detail=device_used_message())
    if left["ip_left"] < 1:
        raise HTTPException(status_code=402, detail=IP_USED)
    allowed = min(left["device_left"], left["ip_left"])
    extra = {}
    if seconds > allowed + 0.5:
        full = seconds
        seconds = min(cut(allowed), allowed)
        extra.update(trimmed_from=round(full, 1), trimmed_to=round(seconds, 1), trimmed_reason="free")
    row = device_row(s, user.id, device_id)
    row.free_used_seconds = float(row.free_used_seconds or 0.0) + seconds
    extra.update(free_seconds=round(seconds, 2), free_device_row=row.id, free_ip=ip)
    return seconds, extra


def public_plans() -> list[dict]:
    """What the profile page shows (no model or provider names: CLAUDE.md rule)."""
    from admin import settings as S
    return [
        {"id": "free", "price_ks": 0, "minutes_day": None, "minutes_month": None, "free_seconds": FREE_DEVICE_SECONDS,
         "voices": ["standard"], "editor": False},
        {"id": "plus", "price_ks": S.plan_price_ks("plus"), "minutes_day": DEFAULT_DAILY_MINUTES, "minutes_month": DEFAULT_MONTHLY_MINUTES,
         "voices": ["standard", "natural"], "editor": True},
        {"id": "pro", "price_ks": S.plan_price_ks("pro"), "minutes_day": DEFAULT_DAILY_MINUTES, "minutes_month": DEFAULT_MONTHLY_MINUTES,
         "voices": ["standard", "natural", "high"], "editor": True},
    ]


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
