"""Admin API for the dashboard (/api/admin/*). Every route needs a logged-in user with is_admin = True
(make one with `python manage.py create-user EMAIL PASSWORD --admin`)."""
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import credits
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

import auth
from config import (ALLOW_SIGNUP, DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES, MAX_ACTIVE_JOBS_PER_USER, MAX_UPLOAD_MB, MAX_VIDEO_MINUTES,
                    QUEUE_MODE)
import alerts
import plans
import plan_credits
import user_keys as user_keys_mod
import referrals
import capacity
import usage as usage_log
from . import settings as runtime_settings
import storage
from db import STATUSES as USER_STATUSES, add_months, ended, expired, AuditLog, ReferralCode, user_role, Job, Session, TopupRequest, UnlockRequest, User, UserDevice, month_start, set_status, update_job, used_seconds_month, used_seconds_today, utcnow

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATUSES = ("queued", "running", "done", "error", "cancelled")
AUDIT_ACTIONS = ("user.create", "user.update", "user.device", "topup.approve", "topup.reject", "credit.adjust", "job.cancel", "settings.update",
                 "user.delete", "user.self_delete", "user.google", "plan.end", "push.send", "post.create", "post.update", "post.delete", "preset.create", "preset.update", "preset.delete",
                 "unlock.approve", "unlock.reject", "referral.create", "referral.update", "referral.delete", "referral.use", "free.lapse",
                 "pronunciation.decide", "pronunciation.add", "user.gemini_key")
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._@+-]{2,63}$")
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O/1/l/I: easy to read out or type from a message


def require_admin(user: User = Depends(auth.current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admins only.")
    return user


def require_superadmin(user: User = Depends(auth.current_user)) -> User:
    if not (user.is_admin and user.is_superadmin):
        raise HTTPException(status_code=403, detail="Only the owner (superadmin) can do this.")
    return user


def _guard_target(actor: User, target: User):
    """Admins manage users and other admins (reset password, devices, limits, status); only the owner's own account is off limits to them."""
    if target.id != actor.id and target.is_superadmin and not actor.is_superadmin:
        raise HTTPException(status_code=403, detail="Only the owner (superadmin) can change the owner account.")


router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])
SUPER = [Depends(require_superadmin)]


def _audit(s, admin: User, action: str, target_type: str, target_id, target_label: str | None = None, details: dict | None = None):
    """Add an audit row to the session `s`; the caller commits it together with the change itself."""
    s.add(AuditLog(admin_id=admin.id, admin_email=admin.email, action=action, target_type=target_type,
                   target_id=str(target_id), target_label=target_label, details=details or {}))


def _day_start():
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def _end_free_month(user) -> float:
    """Close a Free account's month (admin turns activation off / re-activates after a lapse): the key is removed and the unused activation
    credits expire. Returns the credit-seconds that expired. Same as plans.lapse_free, inside the caller's session."""
    gone = min(max(0.0, user.activation_credit_seconds or 0.0), max(0.0, user.credit_seconds or 0.0))
    user.credit_seconds = max(0.0, (user.credit_seconds or 0.0) - gone)
    user.activation_credit_seconds = 0.0
    plan_credits.freeze(user)   # leftover plan credits are kept, frozen, until the next activation / renewal (owner, 2026-12-05)
    user.free_ended_at = user_keys_mod.ended_at(user) or utcnow()
    user.free_activated_at = user.free_active_until = None
    user.gemini_key_enc = user.gemini_key_last4 = user.gemini_key_status = user.gemini_key_error = user.gemini_key_checked_at = None
    user.gemini_key_day, user.gemini_key_used, user.gemini_key_blocked_day, user.gemini_key_limit = None, 0, None, None
    user.gemini_key_editable = False
    return gone


def _free_active(u) -> bool:
    import user_keys
    return user_keys.activated(u)


def _iso(dt):
    """ISO time marked as UTC (SQLite hands back naive datetimes, which a browser would read as local time)."""
    if not dt:
        return None
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).isoformat()


# ---------- overview ----------

GPU_IDLE_SECONDS = float(os.getenv("GPU_IDLE_SECONDS", "60"))   # = the endpoint's idle timeout (RunPod -> endpoint -> Edit)


@router.get("/gpu")
def gpu_stats(days: int = 14):
    """GPU voice (RunPod) per day, from each video's recorded usage: videos by voice set, cold starts, waits, GPU seconds and an
    ESTIMATED bill = run time + cold start-ups (their wait) + one idle period per cold start (each started worker idles once
    before it stops). Compare with RunPod -> Billing; the real idle time depends on how close videos come."""
    import voxcpm_tts
    days = min(max(days, 1), 90)
    first = _day_start() - timedelta(days=days - 1)
    table, rate = usage_log.prices(), runtime_settings.usd_thb()
    price = ((table.get(voxcpm_tts.MODEL) or {}).get("gpu_s") or 0.0) / 1e6   # USD per GPU second
    zero = {"set_a": 0, "set_b": 0, "recap_gpu": 0, "fallbacks": 0, "gpu_jobs": 0, "cold": 0, "wait_s": 0.0, "wait_max": 0.0,
            "run_s": 0.0, "cold_wait_s": 0.0, "demucs_jobs": 0}
    series = {(first + timedelta(days=i)).date().isoformat(): dict(zero) for i in range(days)}
    with Session() as s:
        rows = s.execute(select(Job.created_at, Job.status, Job.params, Job.data).where(Job.created_at >= first)).all()
    for created, status, params, data in rows:
        d = series.get(created.date().isoformat())
        if d is None:
            continue
        p, data = params or {}, data or {}
        u = data.get("usage") or {}
        planned = voxcpm_tts.is_vox(p.get("reserved_model"))
        if planned:
            d["recap_gpu" if p.get("mode") != "full" else "set_b"] += 1
            proj = ((data.get("result") or {}).get("project") or {})
            if status == "done" and proj and not voxcpm_tts.is_vox(proj.get("tts_model")):
                d["fallbacks"] += 1
        elif p.get("mode") == "full" and p.get("voice_quality") != "standard" and p.get("output") != "subtitles" and not p.get("edit"):
            d["set_a"] += 1
        for model in (voxcpm_tts.MODEL, voxcpm_tts.DEMUCS):
            g = u.get(model) or {}
            d["gpu_jobs"] += g.get("calls", 0)
            d["demucs_jobs"] += g.get("calls", 0) if model == voxcpm_tts.DEMUCS else 0
            d["cold"] += g.get("cold", 0)
            d["wait_s"] += g.get("wait_s", 0.0)
            d["wait_max"] = max(d["wait_max"], g.get("wait_max", 0.0))
            d["run_s"] += g.get("gpu_s", 0.0)
            d["cold_wait_s"] += g.get("cold_wait_s", 0.0)
    out = []
    for day, d in series.items():
        billed = d["run_s"] + d["cold_wait_s"] + d["cold"] * GPU_IDLE_SECONDS
        out.append({"day": day, **{k: round(v, 1) if isinstance(v, float) else v for k, v in d.items()},
                    "gpu_videos": d["set_b"] + d["recap_gpu"], "billed_s": round(billed, 1), "est_thb": round(billed * price * rate, 2)})
    tot = {k: sum(x[k] for x in out) for k in ("set_a", "set_b", "recap_gpu", "fallbacks", "gpu_jobs", "cold", "run_s", "billed_s", "est_thb", "gpu_videos", "demucs_jobs")}
    tot["wait_avg"] = round(sum(x["wait_s"] for x in out) / tot["gpu_jobs"], 1) if tot["gpu_jobs"] else 0.0
    tot["wait_max"] = max((x["wait_max"] for x in out), default=0.0)
    tot["thb_per_gpu_video"] = round(tot["est_thb"] / tot["gpu_videos"], 2) if tot["gpu_videos"] else None
    return {"enabled": voxcpm_tts.enabled(), "idle_seconds": GPU_IDLE_SECONDS, "usd_per_gpu_second": price, "usd_thb": rate,
            "series": out, "total": {k: round(v, 2) if isinstance(v, float) else v for k, v in tot.items()}}


@router.post("/users/seen")
def users_seen(admin: User = Depends(require_admin)):
    """The admin opened the Users page: the new-user badge starts counting from now (per admin account, so it works on every device)."""
    with Session() as s:
        u = s.get(User, admin.id)
        u.users_seen_at = datetime.now(timezone.utc)
        s.commit()
    return {"ok": True}


@router.get("/overview")
def overview(days: int = 14, viewer: User = Depends(require_admin)):
    days = min(max(days, 1), 90)
    today = _day_start()
    first = today - timedelta(days=days - 1)
    with Session() as s:
        total_users = s.execute(select(func.count()).select_from(User)).scalar_one()
        topups_pending = s.execute(select(func.count()).select_from(TopupRequest).where(TopupRequest.status == "pending")).scalar_one()
        unlock_pending = s.execute(select(func.count()).select_from(UnlockRequest).where(UnlockRequest.status == "pending")).scalar_one()
        seen = s.execute(select(User.users_seen_at).where(User.id == viewer.id)).scalar_one_or_none()
        if seen is None:   # never opened Users since the badge exists: count from now on, not every old account
            s.execute(update(User).where(User.id == viewer.id).values(users_seen_at=datetime.now(timezone.utc))); s.commit()
            new_users = 0
        else:
            new_users = s.execute(select(func.count()).select_from(User).where(User.created_at > seen, User.is_admin.is_(False))).scalar_one()
        active_users = s.execute(select(func.count()).select_from(User).where(User.is_active.is_(True))).scalar_one()
        counts_today = dict(s.execute(select(Job.status, func.count()).where(Job.created_at >= today).group_by(Job.status)).all())
        queued = s.execute(select(func.count()).select_from(Job).where(Job.status == "queued")).scalar_one()
        running = s.execute(select(func.count()).select_from(Job).where(Job.status == "running")).scalar_one()
        users_today = s.execute(select(func.count(func.distinct(Job.user_id))).where(Job.created_at >= today)).scalar_one()
        minutes_today = used_seconds_today(s) / 60
        rows = s.execute(select(Job.created_at, Job.status, Job.charged_seconds).where(Job.created_at >= first)).all()
        capacity_status = capacity.status(s)
    series = {(first + timedelta(days=i)).date().isoformat(): {"jobs": 0, "errors": 0, "minutes": 0.0} for i in range(days)}
    for created, status, charged in rows:
        point = series.get(created.date().isoformat())
        if point is None:
            continue
        point["jobs"] += 1
        point["errors"] += status == "error"
        point["minutes"] += (charged or 0) / 60
    cap = runtime_settings.global_daily_minutes()
    return {
        "topups_pending": topups_pending,
        "unlock_pending": unlock_pending,
        "new_users": new_users,
        "users": {"total": total_users, "active": active_users, "active_today": users_today},
        "jobs_today": {"total": sum(counts_today.values()), **{k: counts_today.get(k, 0) for k in STATUSES}},
        "queue": {"queued": queued, "running": running, "mode": QUEUE_MODE},
        "minutes_today": round(minutes_today, 1),
        "global_daily_minutes": cap,
        "maintenance": runtime_settings.maintenance(),
        "upload_pause": runtime_settings.upload_pause(),
        "capacity": capacity_status, "alerts": alerts.active(),
        "series": [{"day": d, "jobs": v["jobs"], "errors": v["errors"], "minutes": round(v["minutes"], 1)} for d, v in series.items()],
    }


# ---------- users ----------

def make_password() -> str:
    """A readable one-time password like 'Xk7m-Pq2n-Rt9w' (the admin tells it to the user; it is never stored in plain text)."""
    raw = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def make_username(s) -> str:
    while True:
        name = "user" + "".join(secrets.choice("0123456789") for _ in range(6))
        if not s.execute(select(User.id).where(User.email == name)).first():
            return name


def _device_row(d: UserDevice, total: float | None = None) -> dict:
    return {"id": d.id, "name": d.name, "browser": d.browser, "os": d.os, "ip": d.ip, "first_ip": d.first_ip,
            "first_seen": _iso(d.first_seen), "last_seen": _iso(d.last_seen),
            "free_used_seconds": round(float(d.free_used_seconds or 0.0), 1), "free_total_seconds": total or plans.FREE_DEVICE_SECONDS}


def _user_row(u: User, used_seconds: float, month_seconds: float = 0.0, devices: list | None = None, referral: dict | None = None) -> dict:
    devices = sorted(devices or [], key=lambda d: d.last_seen or d.first_seen, reverse=True)
    last = devices[0] if devices else None
    return {"id": u.id, "email": u.email, "daily_minutes": u.daily_minutes, "monthly_minutes": u.monthly_minutes,
            "is_admin": u.is_admin, "is_superadmin": u.is_superadmin, "role": user_role(u), "is_trial": bool(u.is_trial), "trial_device_minutes": round(plans.device_seconds(u) / 60, 2),
            "free_activated": _free_active(u), "free_activated_at": _iso(u.free_activated_at), "free_active_until": _iso(u.free_active_until), "free_ended_at": _iso(user_keys_mod.ended_at(u)), "key_change": bool(u.gemini_key_editable),
            "gemini_key": ({"set": True, "last4": u.gemini_key_last4, "status": u.gemini_key_status} if u.gemini_key_enc else None), "plan": "pro" if u.is_admin else (u.plan if u.plan in plans.PLANS else "pro"), "is_active": u.is_active, "status": u.status, "status_reason": u.status_reason,
            "expires_at": _iso(u.expires_at), "expired": expired(u), "plan_ended": bool(ended(u) and not u.is_trial),
            "device_limit": u.device_limit, "device_count": len(devices), "credit_minutes": round(max(0.0, u.credit_seconds or 0.0) / 60, 1), **plan_credits.view(u),
            "last_seen": _iso(last.last_seen) if last else None, "last_ip": last.ip if last else None,
            "last_device": last.name if last else None, "last_browser": last.browser if last else None, "last_os": last.os if last else None,
            "created_at": _iso(u.created_at), "used_minutes_today": round(used_seconds / 60, 1),
            "used_minutes_month": round(month_seconds / 60, 1), "referral": referral,
            "has_referral": bool(u.referral_code_id), "google_email": u.google_email if u.google_sub else None}   # true even when `referral` is hidden from this admin (another admin's code)


@router.get("/users")
def list_users(q: str = "", page: int = 1, per_page: int = 25, status: str = "", referred_by: int | None = None, referral_code_id: int | None = None,
               viewer: User = Depends(require_admin)):
    per_page = min(max(per_page, 1), 100)
    page = max(page, 1)
    if status and status not in USER_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    today = _day_start()
    with Session() as s:
        query = select(User)
        count = select(func.count()).select_from(User)
        if not viewer.is_superadmin:   # the owner account is invisible to admins
            query, count = query.where(User.is_superadmin.is_(False)), count.where(User.is_superadmin.is_(False))
        if q.strip():
            like = f"%{q.strip().lower()}%"
            query, count = query.where(User.email.like(like)), count.where(User.email.like(like))
        if status:
            query, count = query.where(User.status == status), count.where(User.status == status)
        if referred_by is not None or referral_code_id is not None:   # accounts brought in by one admin / one code (an admin: only their own)
            if referred_by is not None and referred_by != viewer.id and not viewer.is_superadmin:
                raise HTTPException(status_code=403, detail="You can only see the accounts that came with your own codes.")
            codes = select(ReferralCode.id)
            if referred_by is not None:
                codes = codes.where(ReferralCode.admin_id == referred_by)
            if referral_code_id is not None:
                codes = codes.where(ReferralCode.id == referral_code_id)
            if not viewer.is_superadmin:
                codes = codes.where(ReferralCode.admin_id == viewer.id)
            query, count = query.where(User.referral_code_id.in_(codes)), count.where(User.referral_code_id.in_(codes))
        total = s.execute(count).scalar_one()
        users = s.execute(query.order_by(User.id.desc()).offset((page - 1) * per_page).limit(per_page)).scalars().all()
        due = [u for u in users if plan_credits.needs_settle(u)]   # a plan that ended while its user was away: freeze its leftover now
        for u in due:
            plan_credits.settle_paid_end(s, u, actor=viewer)
        if due:
            s.commit()
        ids = [u.id for u in users]
        used = dict(s.execute(select(Job.user_id, func.coalesce(func.sum(Job.charged_seconds), 0.0))
                              .where(Job.created_at >= today, Job.user_id.in_(ids))
                              .group_by(Job.user_id)).all()) if users else {}
        month_used = dict(s.execute(select(Job.user_id, func.coalesce(func.sum(Job.charged_seconds), 0.0))
                                    .where(Job.created_at >= month_start(), Job.user_id.in_(ids))
                                    .group_by(Job.user_id)).all()) if users else {}
        devices: dict[int, list] = {}
        for d in (s.execute(select(UserDevice).where(UserDevice.user_id.in_(ids))).scalars().all() if users else []):
            devices.setdefault(d.user_id, []).append(d)
        refs = referrals.info_map(s, users)
    return {"total": total, "page": page, "per_page": per_page,
            "items": [_user_row(u, float(used.get(u.id, 0.0)), float(month_used.get(u.id, 0.0)), devices.get(u.id),
                                referrals.visible_to(viewer, refs.get(u.id))) for u in users],
            "default_daily_minutes": DEFAULT_DAILY_MINUTES, "default_monthly_minutes": DEFAULT_MONTHLY_MINUTES, "statuses": list(USER_STATUSES)}


MMT = timedelta(hours=6, minutes=30)   # times in the user detail are shown in Myanmar time (users are in Myanmar)


@router.get("/users/{user_id}/detail")
def user_detail(user_id: int, viewer: User = Depends(require_admin)):
    """Everything about one account on one page (owner, 2026-12-06): the account row, credits, what it made (videos by kind,
    thumbnails, Long videos, voice clones), money paid, and WHEN it is used (per day, hour of day and weekday in Myanmar time)."""
    from db import LongVideo, Thumbnail, VoiceClone
    now = utcnow()
    with Session() as s:
        u = s.get(User, user_id)
        if not u or (u.is_superadmin and not viewer.is_superadmin):
            raise HTTPException(status_code=404, detail="User not found.")
        devices = s.execute(select(UserDevice).where(UserDevice.user_id == u.id)).scalars().all()
        refs = referrals.info_map(s, [u])
        row = _user_row(u, used_seconds_today(s, u.id), used_seconds_month(s, u.id), devices, referrals.visible_to(viewer, refs.get(u.id)))
        jobs = s.execute(select(Job).where(Job.user_id == u.id).order_by(Job.created_at)).scalars().all()
        thumbs = s.execute(select(Thumbnail).where(Thumbnail.user_id == u.id)).scalars().all()
        longs = s.execute(select(LongVideo).where(LongVideo.user_id == u.id)).scalars().all()
        clones = s.execute(select(VoiceClone).where(VoiceClone.user_id == u.id)).scalars().all()
        topups = s.execute(select(TopupRequest).where(TopupRequest.user_id == u.id).order_by(TopupRequest.created_at.desc())).scalars().all()
        audit = s.execute(select(AuditLog).where(AuditLog.target_type == "user", AuditLog.target_id == str(u.id))
                          .order_by(AuditLog.created_at.desc()).limit(15)).scalars().all()
    table, rate = usage_log.prices(), runtime_settings.usd_thb()
    aware = lambda t: t.replace(tzinfo=timezone.utc) if t and t.tzinfo is None else t
    by_status, by_kind, by_voice = {}, {}, {}
    days, hours, weekdays = {}, [0] * 24, [0] * 7
    video_s = credits_s = cost = runs = 0.0
    n_runs = 0
    month0, day0 = month_start(), _day_start()
    month_credits = today_credits = 0.0
    for j in jobs:
        p, d = j.params or {}, j.data or {}
        by_status[j.status] = by_status.get(j.status, 0) + 1
        kind = "edit" if p.get("edit") else ("subtitles" if p.get("output") == "subtitles" else (p.get("mode") or "recap"))
        by_kind[kind] = by_kind.get(kind, 0) + 1
        voice = p.get("voice_quality") or "premium"
        if p.get("output") != "subtitles":
            by_voice[voice] = by_voice.get(voice, 0) + 1
        c = ((j.charged_seconds or 0) + (j.credit_seconds or 0)) / 60
        credits_s += c
        created = aware(j.created_at)
        if created and created >= month0:
            month_credits += c
        if created and created >= day0:
            today_credits += c
        vs = credits.video_seconds(j) if j.status == "done" else 0.0
        video_s += vs
        if d.get("usage"):
            cost += usage_log.cost_thb(d["usage"], table, rate)["thb"]
        if j.status == "done" and d.get("run_seconds"):
            runs += float(d["run_seconds"]); n_runs += 1
        if created:
            local = created + MMT
            key = local.date().isoformat()
            day = days.setdefault(key, {"videos": 0, "minutes": 0.0, "credits": 0.0})
            day["videos"] += 1; day["minutes"] += vs / 60; day["credits"] += c
            hours[local.hour] += 1
            weekdays[local.weekday()] += 1
    for t in thumbs:   # thumbnails count in the activity too
        created = aware(t.created_at)
        c = ((t.charged_seconds or 0) + (t.credit_seconds or 0)) / 60
        credits_s += c
        if created:
            local = created + MMT
            hours[local.hour] += 1; weekdays[local.weekday()] += 1
            day = days.setdefault(local.date().isoformat(), {"videos": 0, "minutes": 0.0, "credits": 0.0})
            day["credits"] += c
            if created >= month0: month_credits += c
            if created >= day0: today_credits += c
    today_local = (now + MMT).date()
    series = []
    for i in range(29, -1, -1):
        key = (today_local - timedelta(days=i)).isoformat()
        v = days.get(key, {"videos": 0, "minutes": 0.0, "credits": 0.0})
        series.append({"day": key, "videos": v["videos"], "minutes": round(v["minutes"], 1), "credits": round(v["credits"], 1)})
    approved = [t for t in topups if t.status == "approved"]
    first = aware(jobs[0].created_at) if jobs else None
    last = aware(jobs[-1].created_at) if jobs else None
    return {
        "user": row,
        "credits": {"bought_left": row.get("credit_minutes"), "used_total": round(credits_s, 1), "used_month": round(month_credits, 1),
                    "used_today": round(today_credits, 1), "daily_limit": u.daily_minutes, "monthly_limit": u.monthly_minutes},
        "videos": {"total": len(jobs), "by_status": by_status, "by_kind": by_kind, "by_voice": by_voice,
                   "video_minutes": round(video_s / 60, 1), "avg_run_seconds": round(runs / n_runs) if n_runs else None,
                   "first_at": _iso(first), "last_at": _iso(last), "active_days": len([k for k, v in days.items() if v["videos"]])},
        "thumbnails": {"total": len(thumbs), "done": sum(1 for t in thumbs if t.status == "done")},
        "long_videos": {"total": len(longs), "done": sum(1 for x in longs if x.status == "done")},
        "voice_clones": [{"name": c.name, "gender": c.gender, "status": c.status} for c in clones],
        "money": {"cost_thb": round(cost, 2) if viewer.is_superadmin else None,   # our API cost: owner only
                  "paid_thb": round(sum(t.amount_thb or 0 for t in approved), 2), "topups": len(approved),
                  "credits_bought": sum(t.minutes or 0 for t in approved), "pending_topups": sum(1 for t in topups if t.status == "pending")},
        "activity": {"days": series, "hours": hours, "weekdays": weekdays, "timezone": "Myanmar time, UTC+6:30"},
        "devices": [{"name": d.name, "browser": d.browser, "os": d.os, "ip": d.ip, "first_seen": _iso(d.first_seen), "last_seen": _iso(d.last_seen)}
                    for d in sorted(devices, key=lambda d: d.last_seen or d.first_seen, reverse=True)],
        "audit": [{"at": _iso(a.created_at), "by": a.admin_email, "action": a.action, "details": a.details} for a in audit],
    }


class NewUser(BaseModel):
    username: str | None = None          # empty = generated (user123456)
    email: str | None = None             # older name of the same field
    password: str | None = None          # empty = generated
    daily_minutes: int = Field(DEFAULT_DAILY_MINUTES, ge=0, le=100000)
    monthly_minutes: int = Field(DEFAULT_MONTHLY_MINUTES, ge=0, le=3000000)
    is_admin: bool = False               # older name of role == "admin"
    role: str | None = None              # "user" | "admin" (superadmin cannot be created here)
    device_limit: int = Field(1, ge=0, le=20)   # 1 = one device only, 0 = any number of devices (the admin chooses per account)
    months: int = Field(0, ge=0, le=120)        # how long the login works from now (1, 3, 6, 12 ...); 0 = no end date
    trial: bool = False                         # trial account = one login shared by many people: any number of devices, minutes PER DEVICE
    trial_device_minutes: float | None = Field(None, ge=0.25, le=600)   # trial: minutes each device may use (default 2)
    referral_code: str | None = Field(None, max_length=40)   # the admin referral code the new user came with (optional)
    plan: str | None = None                     # free | plus | pro (plans.py); empty = pro (what every account was before plans existed)


@router.post("/users")
def create_user(body: NewUser, admin: User = Depends(require_admin)):
    role = body.role or ("admin" if body.is_admin else "user")
    if role not in ("user", "admin"):
        raise HTTPException(status_code=400, detail="Role must be user or admin.")
    if role == "admin" and not admin.is_superadmin:
        raise HTTPException(status_code=403, detail="Only the owner (superadmin) can create admins.")
    password = body.password or make_password()
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    with Session() as s:
        name = (body.username or body.email or "").strip().lower() or make_username(s)
        if not USERNAME_RE.match(name):
            raise HTTPException(status_code=400, detail="Username: 3-64 characters, letters, numbers and . _ - @ + only.")
        if s.execute(select(User).where(User.email == name)).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="That username is already taken.")
        trial = bool(body.trial) and role == "user"
        plan = (body.plan or ("free" if trial else "pro")) if role == "user" else "pro"
        if plan not in plans.PLANS:
            raise HTTPException(status_code=400, detail="Plan must be free, plus or pro.")
        if trial:   # the shared trial login: any number of devices, huge account limits (the real limit is per device)
            body.daily_minutes, body.monthly_minutes, body.device_limit = plans.trial_limits()
        elif role == "user":   # limits the admin did not type come from the plan (Free 10 / 10, Plus / Pro 100 / 2000)
            d, m, dev = plans.limits_for(plan)
            sent = body.model_fields_set
            body.daily_minutes = body.daily_minutes if "daily_minutes" in sent else d
            body.monthly_minutes = body.monthly_minutes if "monthly_minutes" in sent else m
            body.device_limit = body.device_limit if "device_limit" in sent else dev
        device_seconds = round((body.trial_device_minutes or plans.FREE_DEVICE_SECONDS / 60) * 60)
        ref = None
        if (body.referral_code or "").strip() and role == "user":
            ref = referrals.find_active(s, body.referral_code)
            if ref is None:
                raise HTTPException(status_code=400, detail=referrals.INVALID)
        user = User(email=name, password_hash=auth.hash_password(password), daily_minutes=body.daily_minutes, monthly_minutes=body.monthly_minutes,
                    is_admin=role == "admin", is_trial=trial, device_limit=0 if trial else body.device_limit, plan=plan, trial_device_seconds=device_seconds,
                    expires_at=add_months(utcnow(), body.months) if body.months and role == "user" else None)   # admins have no end date
        if ref is not None:
            referrals.attach(user, ref)
        s.add(user)
        s.flush()
        _audit(s, admin, "user.create", "user", user.id, user.email, {"daily_minutes": user.daily_minutes, "monthly_minutes": user.monthly_minutes,
                                                                      "is_admin": user.is_admin, "is_trial": user.is_trial, "device_limit": user.device_limit,
                                                                      **({"trial_device_seconds": user.trial_device_seconds} if trial else {}),
                                                                      "plan": user.plan, "months": body.months if user.expires_at else 0, "expires_at": _iso(user.expires_at),
                                                                      **({"referral_code": ref.code, "referred_by": ref.admin_label} if ref else {})})
        s.commit()
        return {**_user_row(user, 0.0, referral=referrals.visible_to(admin, referrals.info(ref))), "password": password}   # the only time the password can be seen: only its hash is stored


class UserPatch(BaseModel):
    daily_minutes: int | None = Field(None, ge=0, le=100000)
    monthly_minutes: int | None = Field(None, ge=0, le=3000000)
    is_active: bool | None = None            # older switch: false = deactivated
    status: str | None = None                # active | paused | deactivated | banned
    status_reason: str | None = Field(None, max_length=300)
    device_limit: int | None = Field(None, ge=0, le=20)
    is_trial: bool | None = None         # true = make it a trial (shared) account: any number of devices, minutes per device; false = a full account
    trial_device_minutes: float | None = Field(None, ge=0.25, le=600)   # trial: minutes each device may use
    is_admin: bool | None = None         # older name of role
    role: str | None = None              # "user" | "admin"
    password: str | None = None
    extend_months: int | None = Field(None, ge=1, le=120)   # add months: from the end date, or from now when there is none / it has passed
    no_expiry: bool | None = None            # true = remove the end date (the login never ends)
    referral_code: str | None = Field(None, max_length=40)   # attach a code; "" = remove it. Admins may only add one to an account that has none; the owner may change / remove
    plan: str | None = None                  # free | plus | pro: a plan change sets that plan's default limits unless the admin sent others
    free_activate: bool | None = None        # Free plan: true = activate (after the 500 THB entry payment: opens the key box, adds the activation credits); false = take it back
    key_change: bool | None = None           # Free plan: true = the user may save a new Gemini key once (a key that passed its test is locked otherwise)


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, admin: User = Depends(require_admin)):
    new_status = body.status or (None if body.is_active is None else ("active" if body.is_active else "deactivated"))
    if new_status is not None and new_status not in USER_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    if body.role is not None and body.role not in ("user", "admin"):
        raise HTTPException(status_code=400, detail="Role must be user or admin.")
    new_admin = (body.role == "admin") if body.role is not None else body.is_admin
    if user_id == admin.id and (new_status not in (None, "active") or new_admin is False):
        raise HTTPException(status_code=400, detail="You cannot disable or demote your own account.")
    if new_admin is not None and not admin.is_superadmin:
        raise HTTPException(status_code=403, detail="Only the owner (superadmin) can change roles.")
    if body.password is not None and len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    cancel = []
    with Session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        _guard_target(admin, user)
        if new_admin is False and user.is_superadmin:
            raise HTTPException(status_code=400, detail="The superadmin role cannot be removed here.")
        changes = {}
        if plan_credits.needs_settle(user):   # its plan ended earlier: freeze that plan's leftover before anything changes
            plan_credits.settle_paid_end(s, user, actor=admin)
        body.is_admin = new_admin
        if body.is_trial is not None:
            if body.is_trial and (user.is_admin or new_admin):
                raise HTTPException(status_code=400, detail="An admin account cannot be a trial account.")
            if body.is_trial != bool(user.is_trial):
                changes["is_trial"] = {"from": bool(user.is_trial), "to": body.is_trial}
                user.is_trial = body.is_trial
                if body.is_trial:   # trial = shared login: any number of devices, huge account limits (the limit is per device)
                    body.daily_minutes, body.monthly_minutes, body.device_limit = plans.trial_limits()
                else:               # back to a full account: its plan's limits unless the admin typed others
                    d, m, dev = plans.limits_for(body.plan or user.plan or "pro")
                    body.daily_minutes = body.daily_minutes if body.daily_minutes is not None else d
                    body.monthly_minutes = body.monthly_minutes if body.monthly_minutes is not None else m
                    body.device_limit = body.device_limit if body.device_limit is not None else dev
        if body.trial_device_minutes is not None and user.is_trial:
            secs = round(body.trial_device_minutes * 60)
            if secs != (user.trial_device_seconds or 0):
                changes["trial_device_seconds"] = {"from": user.trial_device_seconds, "to": secs}
                user.trial_device_seconds = secs
        if body.plan is not None and body.plan != (user.plan or "pro"):
            if body.plan not in plans.PLANS:
                raise HTTPException(status_code=400, detail="Plan must be free, plus or pro.")
            if user.is_admin or new_admin:
                raise HTTPException(status_code=400, detail="Admin accounts have no plan.")
            changes["plan"] = {"from": user.plan or "pro", "to": body.plan}
            if body.plan == "free" and (user.plan or "pro") in ("plus", "pro") and not user.is_trial and not ended(user):
                plan_credits.settle_paid_end(s, user, end=utcnow(), actor=admin)   # moved to Free before its end: same as the plan ending now
            daily, monthly, devices = plans.limits_for(body.plan)
            if not user.is_trial:   # the new plan's default limits unless the admin typed others (a trial keeps its shared limits)
                body.daily_minutes = body.daily_minutes if body.daily_minutes is not None else daily
                body.monthly_minutes = body.monthly_minutes if body.monthly_minutes is not None else monthly
                body.device_limit = body.device_limit if body.device_limit is not None else devices
            user.plan = body.plan
        for field in ("daily_minutes", "monthly_minutes", "is_admin", "device_limit"):
            new = getattr(body, field)
            if new is not None and new != getattr(user, field):
                changes[field] = {"from": getattr(user, field), "to": new}
                setattr(user, field, new)
        if new_status is not None:
            reason = body.status_reason if body.status_reason is not None else (user.status_reason if new_status != "active" else None)
            if new_status != user.status:
                changes["status"] = {"from": user.status, "to": new_status}
            if (reason or "").strip() != (user.status_reason or ""):
                changes["status_reason"] = {"from": user.status_reason, "to": (reason or "").strip() or None}
            set_status(user, new_status, reason)
            if new_status == "banned":   # a banned user's videos stop too
                cancel = [j.id for j in s.execute(select(Job).where(Job.user_id == user.id, Job.status.in_(("queued", "running")))).scalars().all()]
        if body.no_expiry or body.extend_months:
            old = user.expires_at if (user.expires_at is None or user.expires_at.tzinfo) else user.expires_at.replace(tzinfo=timezone.utc)
            new = None if body.no_expiry else add_months(max(old, utcnow()) if old else utcnow(), body.extend_months)
            if new != old:
                changes["expires_at"] = {"from": _iso(old), "to": _iso(new), **({"months": body.extend_months} if new else {})}
                user.expires_at = new
        if body.referral_code is not None:
            old_ref = s.get(ReferralCode, user.referral_code_id) if user.referral_code_id else None
            wanted = referrals.normalize(body.referral_code)
            if wanted != (old_ref.code if old_ref else ""):
                if user.is_admin:
                    raise HTTPException(status_code=400, detail="Admin accounts do not use referral codes.")
                if user.referral_code_id and not admin.is_superadmin:
                    raise HTTPException(status_code=403, detail="Only the owner (superadmin) can change or remove a referral code that is already set.")
                if wanted:
                    ref = referrals.find_active(s, wanted)
                    if ref is None:
                        raise HTTPException(status_code=400, detail=referrals.INVALID)
                    referrals.attach(user, ref)
                else:
                    user.referral_code_id, user.referred_at = None, None
                changes["referral_code"] = {"from": old_ref.code if old_ref else None, "to": wanted or None}
        if body.free_activate is not None:
            if user.is_admin or user.is_trial:
                raise HTTPException(status_code=400, detail="Only a Free plan account is activated.")
            import user_keys
            if body.free_activate and not user_keys.activated(user):
                if user.free_active_until is not None:   # the previous month ended but was not cleaned up yet: its key and credits go first
                    _end_free_month(user)
                now = utcnow()
                user.free_ended_at = None
                user.free_activated_at, user.free_active_until = now, add_months(now, 1)   # ONE month (500 THB a month, owner 2026-12-04)
                user.gemini_key_editable = not bool(user.gemini_key_enc)   # first key: the user may save it; an existing key stays locked
                add = round(max(0.0, runtime_settings.free_activation_credits()) * 60, 3)   # credit-seconds (credits.py), expire with the month
                user.credit_seconds = max(0.0, user.credit_seconds or 0.0) + add
                user.activation_credit_seconds = add
                changes["free_activated"] = {"from": False, "to": True, "until": user.free_active_until.isoformat(),
                                             **({"credits_added": add / 60} if add else {})}
            elif body.free_activate is False and user.free_activated_at is not None:
                gone = _end_free_month(user)
                changes["free_activated"] = {"from": True, "to": False, "credits_expired": round(gone / 60, 2)}
        if body.key_change is not None and bool(body.key_change) != bool(user.gemini_key_editable):
            changes["key_change"] = {"from": bool(user.gemini_key_editable), "to": bool(body.key_change)}
            user.gemini_key_editable = bool(body.key_change)
        if body.password is not None:
            user.password_hash = auth.hash_password(body.password)
            user.password_login = True   # the user now has a password: Google can be disconnected (google_login.py)
            changes["password_reset"] = True   # the password itself is never stored in the log
        if (user.held_credit_seconds or 0) > 0 and not user.is_admin and not user.is_trial and (
                user_keys_mod.activated(user) or ((user.plan or "pro") in ("plus", "pro") and not ended(user))):
            changes["credits_unfrozen"] = round(plan_credits.unfreeze(user) / 60, 2)   # Free plan activated or plan renewed: usable again
        if changes:
            _audit(s, admin, "user.update", "user", user.id, user.email, changes)
        s.commit()
        devices = s.execute(select(UserDevice).where(UserDevice.user_id == user.id)).scalars().all()
        row = _user_row(user, used_seconds_today(s, user.id), used_seconds_month(s, user.id), devices,
                        referrals.visible_to(admin, referrals.info_map(s, [user]).get(user.id)))
    for jid in cancel:
        update_job(jid, status="cancelled", stage="Cancelled by admin")
    return row


def _audit_self(s, user: User, action: str, details: dict):
    """Audit row for something a user did to their OWN account (the actor is the user, not an admin)."""
    s.add(AuditLog(admin_id=user.id, admin_email=user.email, action=action, target_type="user", target_id=str(user.id), target_label=user.email, details=details))


def purge_user_data(s, user: User, busy_message: str):
    """Delete everything that belongs to `user` EXCEPT the account row itself (the caller audits, deletes the row and commits): videos, top-up
    requests, devices, the user's own presets. Returns (jobs, topups, files, slips); give the file lists to remove_user_files AFTER the commit."""
    from db import Preset
    jobs = s.execute(select(Job).where(Job.user_id == user.id)).scalars().all()
    if any(j.status in ("queued", "running") for j in jobs):
        raise HTTPException(status_code=409, detail=busy_message)
    files = set()
    for j in jobs:
        result = (j.data or {}).get("result") or {}
        files |= {("out", k) for k in (result.get("video_file"), result.get("audio_file"), result.get("subtitle_file")) if k}
        files |= {("src", k) for k in (j.input_key, j.logo_key) if k}
        s.delete(j)
    topups = s.execute(select(TopupRequest).where(TopupRequest.user_id == user.id)).scalars().all()
    slips = [t.slip_file for t in topups if t.slip_file]
    for t in topups:
        s.delete(t)
    for d in s.execute(select(UserDevice).where(UserDevice.user_id == user.id)).scalars().all():
        s.delete(d)
    for u in s.execute(select(UnlockRequest).where(UnlockRequest.user_id == user.id)).scalars().all():
        s.delete(u)
    for pr in s.execute(select(Preset).where(Preset.user_id == user.id)).scalars().all():
        s.delete(pr)
    from db import LiveActivity, PushToken, VoiceClone
    from db import TextAudio
    for ta in s.execute(select(TextAudio).where(TextAudio.user_id == user.id)).scalars().all():
        files |= {("out", k) for k in ((ta.data or {}).get("files") or {}).values() if k}
        s.delete(ta)
    for pt in s.execute(select(PushToken).where(PushToken.user_id == user.id)).scalars().all():
        s.delete(pt)
    for la in s.execute(select(LiveActivity).where(LiveActivity.user_id == user.id)).scalars().all():
        s.delete(la)
    from db import Notification
    for nt in s.execute(select(Notification).where(Notification.user_id == user.id)).scalars().all():
        s.delete(nt)
    clones = s.execute(select(VoiceClone).where(VoiceClone.user_id == user.id)).scalars().all()
    for vc in clones:
        s.delete(vc)
    if clones:   # the user's voice recordings go at once (personal data; nothing else needs them)
        import voice_clones
        voice_clones.remove_files(clones)
    return jobs, topups, files, slips


def remove_user_files(files, slips, user_id):
    """After the commit: a failed file delete must not keep the account alive."""
    import os
    import topup
    for kind, key in files:
        try:
            (storage.delete_output if kind == "out" else storage.delete_source)(key)
        except Exception as exc:
            print(f"[account] delete user {user_id}: could not delete {key}: {exc}", flush=True)
    for name in slips:
        try:
            os.remove(os.path.join(topup.SLIP_DIR, os.path.basename(name)))
        except OSError:
            pass


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: User = Depends(require_admin)):
    """Delete an account for good. Only a SUSPENDED one: its time has ended, or its status is suspended (paused) / deactivated / banned,
    so nobody loses a working login by one wrong click. Removes the user's videos and their files, devices, top-up requests and slips.
    The audit log keeps what was deleted (and earlier top-up approvals keep their amounts there)."""
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")
    with Session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        _guard_target(admin, user)
        if user.is_superadmin:
            raise HTTPException(status_code=400, detail="The owner account cannot be deleted.")
        if user.is_admin and not admin.is_superadmin:
            raise HTTPException(status_code=403, detail="Only the owner (superadmin) can delete an admin account.")
        if user.status == "active" and not expired(user):
            raise HTTPException(status_code=400, detail="Suspend this account first, then delete it.")
        jobs, topups, files, slips = purge_user_data(s, user, "This user still has a video in progress. Cancel it first.")
        _audit(s, admin, "user.delete", "user", user.id, user.email, {
            "status": user.status, "expired": expired(user), "role": user_role(user), "videos": len(jobs), "topups": len(topups),
            "bought_minutes_left": round(max(0.0, user.credit_seconds or 0.0) / 60, 1), "created_at": _iso(user.created_at), "expires_at": _iso(user.expires_at)})
        s.delete(user)
        s.commit()
    remove_user_files(files, slips, user_id)
    return {"deleted": True}


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, admin: User = Depends(require_admin)):
    """Make a new password for the user. Only the admin can do this; every old session of the user stops working."""
    with Session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        _guard_target(admin, user)
        password = make_password()
        user.password_hash = auth.hash_password(password)
        user.password_login = True   # the user now has a password: Google can be disconnected (google_login.py)
        _audit(s, admin, "user.update", "user", user.id, user.email, {"password_reset": True})
        s.commit()
    return {"username": user.email, "password": password}


@router.get("/users/{user_id}/devices")
def user_devices(user_id: int):
    with Session() as s:
        owner = s.get(User, user_id)
        if owner is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        rows = s.execute(select(UserDevice).where(UserDevice.user_id == user_id).order_by(UserDevice.last_seen.desc())).scalars().all()
        total = plans.device_seconds(owner)
    return {"items": [_device_row(d, total) for d in rows], "trial": bool(owner.is_trial)}


@router.delete("/users/{user_id}/devices/{device_pk}")
def remove_device(user_id: int, device_pk: int, admin: User = Depends(require_admin)):
    """Free a slot: that device is signed out and the next device to log in takes its place."""
    with Session() as s:
        user, d = s.get(User, user_id), s.get(UserDevice, device_pk)
        if user is None or d is None or d.user_id != user_id:
            raise HTTPException(status_code=404, detail="Unknown device")
        _guard_target(admin, user)
        _audit(s, admin, "user.device", "user", user.id, user.email, {"removed": d.name, "ip": d.ip})
        s.delete(d)
        s.commit()
    return {"removed": True}


@router.post("/users/{user_id}/devices/{device_pk}/reset-free")
def reset_device_free(user_id: int, device_pk: int, admin: User = Depends(require_admin)):
    """Trial account: give one device its seconds back (e.g. a video failed because of us)."""
    with Session() as s:
        user, d = s.get(User, user_id), s.get(UserDevice, device_pk)
        if user is None or d is None or d.user_id != user_id:
            raise HTTPException(status_code=404, detail="Unknown device")
        _guard_target(admin, user)
        _audit(s, admin, "user.device", "user", user.id, user.email, {"free_reset": d.name, "seconds": round(float(d.free_used_seconds or 0.0), 1)})
        d.free_used_seconds = 0.0
        s.commit()
        return _device_row(d, plans.device_seconds(user))


@router.delete("/users/{user_id}/devices")
def remove_all_devices(user_id: int, admin: User = Depends(require_admin)):
    with Session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        _guard_target(admin, user)
        rows = s.execute(select(UserDevice).where(UserDevice.user_id == user_id)).scalars().all()
        for d in rows:
            s.delete(d)
        _audit(s, admin, "user.device", "user", user.id, user.email, {"removed": f"all ({len(rows)})"})
        s.commit()
    return {"removed": len(rows)}


# ---------- jobs ----------

JOB_KINDS = ("recap", "full", "story", "subtitles", "edit", "thumbnails")


def _kind_filter(kind: str):
    """SQL condition for one kind of video (stored in the job's params, so it works on SQLite and Postgres JSON)."""
    from sqlalchemy import and_, or_
    mode, output, edit = Job.params["mode"].as_string(), Job.params["output"].as_string(), Job.params["edit"].as_boolean()
    not_edit = or_(edit.is_(None), edit.is_(False))
    not_subs = or_(output.is_(None), output != "subtitles")
    if kind == "edit":
        return edit.is_(True)
    if kind == "subtitles":
        return and_(not_edit, output == "subtitles")
    if kind == "recap":
        return and_(not_edit, not_subs, or_(mode.is_(None), mode == "recap"))
    return and_(not_edit, not_subs, mode == kind)   # full | story


def _job_kind(p: dict) -> str:
    return "edit" if p.get("edit") else ("subtitles" if p.get("output") == "subtitles" else (p.get("mode") or "recap"))


@router.get("/jobs")
def list_jobs(status: str = "", user_id: int | None = None, page: int = 1, per_page: int = 25, q: str = "", kind: str = "",
              viewer: User = Depends(require_admin)):
    """Videos (and, with kind=thumbnails, Thumbnail Maker requests) of everyone, newest first. q = part of a username;
    kind = recap | full | story | subtitles | edit | thumbnails."""
    per_page = min(max(per_page, 1), 100)
    page = max(page, 1)
    if status and status not in STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    if kind and kind not in JOB_KINDS:
        raise HTTPException(status_code=400, detail="Unknown kind.")
    table, rate = usage_log.prices(), runtime_settings.usd_thb()
    like = f"%{q.strip().lower()}%" if q.strip() else None
    if kind == "thumbnails":
        from db import Thumbnail
        import thumbnails as thumbs_mod
        with Session() as s:
            query = select(Thumbnail, User.email).join(User, User.id == Thumbnail.user_id)
            count = select(func.count()).select_from(Thumbnail).join(User, User.id == Thumbnail.user_id)
            for cond in ([Thumbnail.status == status] if status else []) + ([Thumbnail.user_id == user_id] if user_id is not None else []) + ([User.email.like(like)] if like else []):
                query, count = query.where(cond), count.where(cond)
            total = s.execute(count).scalar_one()
            rows = s.execute(query.order_by(Thumbnail.created_at.desc()).offset((page - 1) * per_page).limit(per_page)).all()
        items = []
        for t, email in rows:
            d = t.data or {}
            cost = usage_log.cost_thb(d.get("usage"), table, rate) if d.get("usage") else None
            v = thumbs_mod._view(t)
            items.append({"id": t.id, "kind": "thumbnails", "user_id": t.user_id, "email": email, "status": t.status, "stage": t.stage,
                          "progress": v["progress"], "error": t.error, "mode": "thumbnails", "output": None, "video_minutes": None,
                          "credits": v["credits"], "run_seconds": d.get("seconds"), "cost_thb": round(cost["thb"], 2) if cost else None,
                          "cost_complete": cost["complete"] if cost else None, "title": v.get("title"), "caption": t.caption,
                          "prompt": d.get("prompt") or "", "files": v["files"], "log": (d.get("log") or [])[-40:],
                          "created_at": _iso(t.created_at), "finished_at": None})
        return {"total": total, "page": page, "per_page": per_page, "items": items}
    with Session() as s:
        query = select(Job, User.email).join(User, User.id == Job.user_id)
        count = select(func.count()).select_from(Job).join(User, User.id == Job.user_id)
        conds = []
        if status:
            conds.append(Job.status == status)
        if user_id is not None:
            conds.append(Job.user_id == user_id)
        if like:
            conds.append(User.email.like(like))
        if kind:
            conds.append(_kind_filter(kind))
        for cond in conds:
            query, count = query.where(cond), count.where(cond)
        total = s.execute(count).scalar_one()
        rows = s.execute(query.order_by(Job.created_at.desc()).offset((page - 1) * per_page).limit(per_page)).all()
    items = []
    for job, email in rows:
        params, data = job.params or {}, job.data or {}
        cost = usage_log.cost_thb(data.get("usage"), table, rate) if data.get("usage") else None
        items.append({"cost_thb": round(cost["thb"], 2) if cost else None, "cost_complete": cost["complete"] if cost else None, "id": job.id, "kind": _job_kind(params),
                      "user_id": job.user_id, "email": email, "status": job.status, "stage": job.stage,
                      "progress": job.progress, "error": job.error, "mode": params.get("mode"), "output": params.get("output"),
                      "video_minutes": round(credits.video_seconds(job) / 60, 1), "credits": round(((job.charged_seconds or 0) + (job.credit_seconds or 0)) / 60, 1),
                      "run_seconds": data.get("run_seconds"),
                      "user_saw_error": len(data.get("client_errors") or []),   # the app showed the user an error notice (even if Done here)
                      "device_failed": bool((data.get("device_render") or {}).get("ok") is False),
                      "copy_of": params.get("fallback_source"),
                      "created_at": _iso(job.created_at), "finished_at": _iso(job.finished_at)})
    return {"total": total, "page": page, "per_page": per_page, "items": items}


@router.get("/jobs/{job_id}")
def job_detail(job_id: str):
    """Everything about one video for the owner: the full error, where it failed, the stage history and EVERY option the user chose."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Unknown job")
        owner = s.get(User, job.user_id)
        params, data = dict(job.params or {}), dict(job.data or {})
        result = dict(data.get("result") or {})
        project = result.pop("project", None)
        result.pop("transcript", None)
        result.pop("timeline", None)
        result.pop("device_plan", None)
        files = _job_files(job, data.get("result") or {})
        # the phone side (2026-12-13): what the user was SHOWN, how the phone's own render went, and the device video <-> server copy
        copy = s.execute(select(Job).where(Job.user_id == job.user_id, Job.input_key == job.input_key, Job.id != job.id,
                                                          func.json_extract(Job.params, "$.fallback_source") == job.id)).scalars().first()
        src_id = params.get("fallback_source")
        src = s.get(Job, src_id) if src_id else None
        phone = {"client_errors": data.get("client_errors") or [], "device_render": data.get("device_render"),
                 "server_copy": {"id": copy.id, "status": copy.status, "client_errors": (copy.data or {}).get("client_errors") or []} if copy else None,
                 "copy_of": {"id": src.id, "status": src.status, "client_errors": (src.data or {}).get("client_errors") or [],
                             "device_render": (src.data or {}).get("device_render")} if src else None}
        for k in ("video_file", "subtitle_file", "audio_file"):
            result.pop(k, None)
        table, rate = usage_log.prices(), runtime_settings.usd_thb()
        cost = usage_log.cost_thb(data.get("usage"), table, rate) if data.get("usage") else None
        return {
            "id": job.id, "status": job.status, "stage": job.stage, "progress": job.progress,
            "user": {"id": job.user_id, "email": owner.email if owner else None, "status": getattr(owner, "status", None)},
            "error": job.error, "error_detail": data.get("error_detail"), "log": data.get("log") or [], "failed_stage": data.get("failed_stage"), "stages": data.get("stages") or [],
            "params": params,
            "charged_minutes": round((job.charged_seconds or 0) / 60, 2), "bought_minutes": round((job.credit_seconds or 0) / 60, 2),
            "run_seconds": data.get("run_seconds"), "created_at": _iso(job.created_at), "finished_at": _iso(job.finished_at),
            "cost_thb": round(cost["thb"], 2) if cost else None, "cost_complete": cost["complete"] if cost else None, "usage": data.get("usage"),
            "result": result or None, "result_lines": len(project["lines"]) if isinstance(project, dict) and isinstance(project.get("lines"), list) else None,
            "source_kept": storage.source_exists(job.input_key), "has_logo": bool(job.logo_key),
            "voice_check": project.get("voice_check") if isinstance(project, dict) else None,   # Nara heard-back scores (VOICE_CHECK=1)
            "files": files, "settings": _settings(params), "preview_extra": _preview_extra(params), "phone": phone,
        }


def _job_files(job: Job, result: dict) -> dict:
    """Signed, expiring links to what the user uploaded (video, logo) and what we made (video, subtitles, device-render sound), so the owner can
    watch both and judge the result. A link is None when that file is gone (14-day keeping time, deleted by the user, never made)."""
    import main   # late import: main imports this module
    out = {"source_url": main.source_file_url(job, "source"), "logo_url": main.source_file_url(job, "logo")}
    for key, name, dl in (("video_file", "video_url", False), ("video_file", "download_url", True), ("subtitle_file", "subtitle_url", True), ("audio_file", "audio_url", False)):
        f = result.get(key)
        out[name] = main._file_url(f, dl) if f and storage.output_exists(f) else None
    return out


def _settings(params: dict) -> dict:
    import presets   # late import: presets imports this module
    return presets.settings_from_params(params)


def _preview_extra(params: dict) -> dict:
    """What a preset does not store but the preview needs to show THIS video as the user set it up: logo place + size, hand-drawn blur boxes, pan."""
    p = params or {}
    num = lambda v, d: float(v) if isinstance(v, (int, float)) else d
    out = {"logoSize": num(p.get("logo_size"), 0.15), "logoPosition": p.get("logo_position") or "top-right", "logoOnTop": bool(p.get("logo_above_subtitle")),
           "panX": num(p.get("pan_x"), 0.5), "panY": num(p.get("pan_y"), 0.5), "blurBoxes": [], "logoXY": None}
    lx, ly = num(p.get("logo_x"), -1), num(p.get("logo_y"), -1)
    if lx >= 0 and ly >= 0:
        out["logoXY"] = [lx, ly]
    boxes = p.get("manual_blurs")
    if isinstance(boxes, str):
        try:
            import json
            boxes = json.loads(boxes)
        except ValueError:
            boxes = []
    for b in boxes if isinstance(boxes, list) else []:
        if isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
            out["blurBoxes"].append({"x": b[0], "y": b[1], "w": b[2], "h": b[3]})
    return out


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, admin: User = Depends(require_admin)):
    with Session() as s:
        job = s.get(Job, job_id)
        owner = s.get(User, job.user_id) if job else None
        if job is None:
            raise HTTPException(status_code=404, detail="Unknown job")
        if job.status not in ("queued", "running"):
            raise HTTPException(status_code=409, detail=f"The job is already {job.status}.")
        _audit(s, admin, "job.cancel", "job", job.id, owner.email if owner else None, {"status": {"from": job.status, "to": "cancelled"}})
        s.commit()
    update_job(job_id, status="cancelled", stage="Cancelled by admin")
    return {"status": "cancelled"}


# ---------- voice (TTS) model pool ----------

@router.get("/tts")
def tts_status(refresh: bool = False):
    import gemini_tts
    import tts_pool
    from . import google_quota
    pool = tts_pool.models()
    verified = google_quota.verify_models(refresh)
    cloud = google_quota.cloud([name for name, _, _ in pool], refresh)
    seen = gemini_tts.limits_seen()
    items = []
    import azure_tts
    import cloud_tts
    for name, rpm, rpd in pool:
        via_cloud = cloud_tts.is_cloud(name) or azure_tts.is_azure(name)   # not AI Studio models: no "exists for your key" check
        google = None if via_cloud else verified["models"].get(name)
        learned = seen.get(name)
        items.append({
            "model": name, "provider": "azure" if azure_tts.is_azure(name) else ("cloud" if via_cloud else "ai_studio"), "per_minute": rpm, "per_day": rpd, "used_today": tts_pool.used_today(name),
            "remaining": tts_pool.remaining(name), "blocked_seconds": round(gemini_tts.blocked_for(name)),
            # 1. exists for this API key? (None = could not check)
            "google": None if (verified["error"] or via_cloud) else ({"exists": True, **google} if google else {"exists": False}),
            # 2. limit stated in Google's own 429 error text the last time this model was refused
            "seen_limit": {"per_day": learned.get("per_day"), "per_minute": learned.get("per_minute"), "metric": learned.get("metric"),
                           "seen_at": _iso(datetime.fromtimestamp(learned["seen_at"], timezone.utc)) if learned.get("seen_at") else None} if learned else None,
            # 3. real limits and usage from Google Cloud (None when not set up)
            "cloud": cloud["models"].get(name) if cloud["configured"] else None})
    return {"models": items, "all_blocked": tts_pool.all_blocked(), "day": tts_pool._today(),
            "verify_error": verified["error"],
            "cloud": {"configured": cloud["configured"], "project": cloud["project"], "error": cloud["error"],
                      "limits_ok": cloud["limits_ok"], "usage_ok": cloud["usage_ok"]}}


@router.get("/google-quota")
def google_quota_raw(refresh: bool = False):
    """Everything Google Cloud returned about the Gemini API quotas (unmatched), to check the model matching by eye."""
    from . import google_quota
    return google_quota.raw(refresh)


# ---------- runtime settings ----------

def _settings_view() -> dict:
    return {**runtime_settings.view(),
            # read-only: set in backend/.env
            "allow_signup": ALLOW_SIGNUP, "default_daily_minutes": DEFAULT_DAILY_MINUTES, "max_video_minutes": MAX_VIDEO_MINUTES,
            "max_upload_mb": MAX_UPLOAD_MB, "max_active_jobs_per_user": MAX_ACTIVE_JOBS_PER_USER, "queue_mode": QUEUE_MODE,
            "prices": usage_log.prices(), "storage": storage.disk_usage() if storage.BACKEND == "local" else None}


def _cost_period(period: str):
    """'30d' (default) | 'all' | 'YYYY-MM' (calendar month, UTC) -> (start, end or None, normalised period)."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", period or "")
    if m and 1 <= int(m.group(2)) <= 12:
        start = datetime(int(m.group(1)), int(m.group(2)), 1, tzinfo=timezone.utc)
        return start, add_months(start, 1), period
    if period == "all":
        return datetime(2000, 1, 1, tzinfo=timezone.utc), None, "all"
    return utcnow() - timedelta(days=30), None, "30d"


def _cost_months(s) -> list[str]:
    """Months (newest first) from the first video until now, for the period picker."""
    first = s.execute(select(func.min(Job.created_at))).scalar()
    if not first:
        return []
    now, out = utcnow(), []
    y, mo = first.year, first.month
    while (y, mo) <= (now.year, now.month):
        out.append(f"{y:04d}-{mo:02d}")
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return out[::-1]


@router.get("/costs", dependencies=SUPER)
def costs(period: str = "30d"):
    """Real cost from token counts for a period ('30d', 'all' or a UTC month 'YYYY-MM'): per model, per recent video, the measured
    THB per video minute, and the price table."""
    since, until, period = _cost_period(period)
    table, rate = usage_log.prices(), runtime_settings.usd_thb()
    per_model: dict[str, dict] = {}
    standard: dict[str, dict] = {}   # Standard voice -> videos, minutes, characters (Azure vs Nara: what Nara saves)
    by_minute: dict[str, dict] = {}   # model -> tokens + video minutes of NEW videos only (re-renders have no minutes), for "THB per video minute"
    recent = []
    with Session() as s:
        q = select(Job.id, Job.status, Job.charged_seconds, Job.credit_seconds, Job.created_at, Job.params, Job.data).where(Job.created_at >= since)
        if until is not None:
            q = q.where(Job.created_at < until)
        rows = s.execute(q.order_by(Job.created_at.desc())).all()
        measured = capacity.measured_cost_per_minute(s)
        months = _cost_months(s)
    for jid, status, charged, credit, created, params, data in rows:
        u = (data or {}).get("usage")
        if not u:
            continue
        p = params or {}   # video minutes of NEW videos (an edit has none); the charge itself is in credits (credits.py)
        minutes = 0.0 if p.get("edit") else (float(p["video_seconds"]) if p.get("video_seconds") is not None else (charged or 0) + (credit or 0)) / 60
        for model, v in u.items():
            m = per_model.setdefault(model, {"model": model, "calls": 0, "in": 0, "audio_in": 0, "out": 0, "audio_out": 0, "chars": 0, "est": 0})
            for k in ("calls", "in", "audio_in", "out", "audio_out", "chars", "est"):
                m[k] += v.get(k, 0)
            for k in ("gpu_s", "cpu_s"):   # GPU seconds (RunPod), seconds our own CPU voice (Nara) was busy
                if v.get(k):
                    m[k] = round(m.get(k, 0.0) + v[k], 1)
            if minutes > 0:
                b = by_minute.setdefault(model, {"min": 0.0, "usage": {k: 0 for k in ("in", "audio_in", "out", "audio_out", "chars")}})
                b["min"] += minutes
                for k in b["usage"]:
                    b["usage"][k] += v.get(k, 0)
        if (params or {}).get("voice_quality") == "standard" and (params or {}).get("output", "dub") != "subtitles":
            _count_standard(standard, params, u, minutes)
        if len(recent) < 20:
            c = usage_log.cost_thb(u, table, rate)
            recent.append({"id": jid, "created_at": _iso(created), "status": status, "minutes": round(minutes, 1),
                           "edit": bool((params or {}).get("edit")), "cost_thb": round(c["thb"], 2), "complete": c["complete"],
                           "estimated": c["estimated"], "unpriced": c["unpriced"]})
    models = []
    for model, m in sorted(per_model.items(), key=lambda kv: -kv[1]["calls"]):
        c = usage_log.cost_thb({model: m}, table, rate)
        b = by_minute.get(model)
        per_min = usage_log.cost_thb({model: b["usage"]}, table, rate)["thb"] / b["min"] if b else None   # this model's cost / minutes of the videos that used it
        models.append({**m, "thb": round(c["thb"], 2), "priced": c["complete"], "thb_per_video_min": round(per_min, 3) if per_min is not None else None})
    for model in table:   # models with a price but no usage yet are still editable
        if model not in per_model:
            models.append({"model": model, "calls": 0, "in": 0, "audio_in": 0, "out": 0, "audio_out": 0, "chars": 0, "est": 0, "thb": 0.0, "priced": True, "thb_per_video_min": None})
    return {"usd_thb": rate, "prices": table, "assumed": sorted(usage_log.ASSUMED), "models": models, "recent": recent,
            "measured_cost_per_minute": round(measured, 3) if measured else None,
            "configured_cost_per_minute": runtime_settings.cost_per_minute_thb(), "period": period, "months": months,
            "videos": sum(1 for r in rows if (r[6] or {}).get("usage")),
            "standard_voices": _standard_view(standard, table, rate),
            "total_thb": round(sum(m["thb"] for m in models), 2), "total_thb_30d": round(sum(m["thb"] for m in models), 2)}


def _count_standard(acc: dict, params: dict, u: dict, minutes: float):
    """One Standard video in the per-voice table: which voice (engine), its video minutes (new videos only: edits have none) and the
    characters its engine voiced."""
    import standard_voices
    nara = {k: v for k, v in u.items() if k.startswith("nara/")}
    azure = u.get("azure/neural") or {}
    azure_free = dict(u.get("azure/neural-free") or {})   # the same voices from the free (F0) resource or Edge: no charge
    azure_free["chars"] = azure_free.get("chars", 0) + (u.get("azure/edge") or {}).get("chars", 0)
    if nara:
        key, engine = standard_voices.name_of("nara:" + max(nara, key=lambda k: nara[k].get("chars", 0))[5:]), "nara"
        chars = sum(v.get("chars", 0) for v in nara.values())
        cpu = sum(v.get("cpu_s", 0.0) for v in nara.values())
    elif azure or azure_free:
        key = "Moe Moe + Ko Ko (full movie)" if params.get("mode") == "full" else standard_voices.name_of(params.get("voice_type"))
        engine, chars, cpu = "azure", azure.get("chars", 0) + azure_free.get("chars", 0), 0.0
    else:
        return
    a = acc.setdefault(key, {"voice": key, "engine": engine, "videos": 0, "minutes": 0.0, "chars": 0, "cpu_s": 0.0, "free_chars": 0})
    a["free_chars"] += azure_free.get("chars", 0) if engine == "azure" else 0
    a["videos"] += 1 if minutes > 0 else 0
    a["minutes"] = round(a["minutes"] + minutes, 1)
    a["chars"] += chars
    a["cpu_s"] = round(a["cpu_s"] + cpu, 1)


def _standard_view(acc: dict, table: dict, rate: float) -> dict:
    """Per-voice rows + what the Nara characters would have cost on Azure (the saving)."""
    azure_price = (table.get("azure/neural") or {}).get("chars", 0.0)
    rows = sorted(acc.values(), key=lambda r: (r["engine"] != "azure", -r["minutes"]))
    for r in rows:
        r["thb"] = round((r["chars"] - r.get("free_chars", 0)) * azure_price / 1e6 * rate, 2) if r["engine"] == "azure" else 0.0
    nara_chars = sum(r["chars"] for r in rows if r["engine"] == "nara")
    return {"rows": rows, "nara_minutes": round(sum(r["minutes"] for r in rows if r["engine"] == "nara"), 1),
            "azure_minutes": round(sum(r["minutes"] for r in rows if r["engine"] == "azure"), 1),
            "azure_thb_saved": round(nara_chars * azure_price / 1e6 * rate, 2), "azure_free": _azure_free_view()}


def _azure_free_view() -> dict:
    """The free (F0) Azure Speech resource: set up or not, characters used this month (our count) of the limit, blocked by Azure."""
    import azure_tts
    d = azure_tts.free_state()
    return {"enabled": bool(azure_tts.free_key()), "month": d["month"], "chars": d["chars"], "limit": azure_tts.FREE_MONTHLY_CHARS,
            "blocked": bool(d.get("blocked"))}


@router.get("/settings", dependencies=SUPER)
def get_settings():
    return _settings_view()


class SettingsPatch(BaseModel):
    maintenance: bool | None = None
    upload_pause: bool | None = None   # only new uploads stop (the app stays open); see settings.upload_pause
    global_daily_minutes: float | None = Field(None, ge=0, le=10_000_000)   # 0 = unlimited
    budget_enabled: bool | None = None
    budget_thb: float | None = Field(None, ge=0, le=100_000_000)             # what is left in the Google billing account
    cost_per_minute_thb: float | None = Field(None, gt=0, le=10_000)
    cost_per_minute_standard_thb: float | None = Field(None, gt=0, le=10_000)   # Standard (Azure) voice videos
    min_free_minutes: float | None = Field(None, ge=0, le=1_000_000)
    usd_thb: float | None = Field(None, gt=0, le=10_000)
    price_per_minute_thb: float | None = Field(None, gt=0, le=10_000)   # what the user pays for one video minute
    topup_packs: list[int] | None = Field(None, min_length=1, max_length=8)   # pack sizes in credits
    topup_pack_prices: dict[str, float] | None = None   # THB per pack, keyed by its credits ("75": 150)
    payment_note: str | None = Field(None, max_length=500)           # shown next to the QR (account name, what to write on the slip...)
    contact_url: str | None = Field(None, max_length=300)   # "Contact the admin" link in the user app (Telegram channel); "" = none
    thumbnail_credits: float | None = Field(None, ge=0, le=10_000)   # credits per Thumbnail Maker request (3 posters)
    free_entry_thb: int | None = Field(None, ge=0, le=1_000_000)   # Free plan: monthly payment, Thai baht (activation = one month)
    plus_price_thb: int | None = Field(None, ge=0, le=100_000_000)   # Plus plan, Thai baht per month (shown to users)
    pro_price_thb: int | None = Field(None, ge=0, le=100_000_000)    # Pro plan
    plus_price_2m_thb: int | None = Field(None, ge=0, le=100_000_000)   # price for 2 / 3 months at once (0 = not offered)
    plus_price_3m_thb: int | None = Field(None, ge=0, le=100_000_000)
    pro_price_2m_thb: int | None = Field(None, ge=0, le=100_000_000)
    pro_price_3m_thb: int | None = Field(None, ge=0, le=100_000_000)
    keep_result_days: float | None = Field(None, ge=1, le=3650)   # how long finished videos are kept
    free_daily_minutes: float | None = Field(None, ge=0, le=1440)   # Free plan (own key): video minutes a day
    user_key_daily_requests: int | None = Field(None, ge=1, le=100000)   # Free plan: requests a day we let one own key send
    free_activation_credits: float | None = Field(None, ge=0, le=100000)   # Free plan: credits added when the admin activates an account
    free_nokey_daily_minutes: float | None = Field(None, ge=0, le=1440)    # Free plan without own key: credits a day on our key
    free_nokey_monthly_minutes: float | None = Field(None, ge=0, le=44640)  # ... and a month
    keep_source_days: float | None = Field(None, ge=1, le=3650)   # how long uploaded sources / voice clips are kept (editing needs them)
    video_crf: int | None = Field(None, ge=16, le=30)   # x264 quality of new renders (lower = sharper, bigger, slower)
    prices: dict[str, dict[str, float]] | None = None   # {model: {"in","audio_in","out","audio_out"}} USD per 1M tokens


def _check_prices(prices: dict):
    for model, p in prices.items():
        if not model or len(model) > 100 or set(p) - {"in", "audio_in", "out", "audio_out", "chars", "gpu_s", "cpu_s"} or any(v < 0 or v > 1000 for v in p.values()):
            raise HTTPException(status_code=400, detail="Prices must be USD per 1M tokens between 0 and 1000.")


@router.put("/settings", dependencies=SUPER)
def put_settings(body: SettingsPatch, admin: User = Depends(require_admin)):
    before = _settings_view()
    wanted = {k: v for k, v in body.model_dump().items() if v is not None}
    if "topup_packs" in wanted:
        if any(m < 1 or m > 100000 for m in wanted["topup_packs"]):
            raise HTTPException(status_code=400, detail="Pack sizes must be between 1 and 100000 minutes.")
        wanted["topup_packs"] = sorted(set(wanted["topup_packs"]))
    if "topup_pack_prices" in wanted:
        try:
            prices = {str(int(k)): round(float(v), 2) for k, v in wanted["topup_pack_prices"].items()}
        except ValueError:
            raise HTTPException(status_code=400, detail="Pack prices must be numbers.")
        if any(v <= 0 or v > 1_000_000 for v in prices.values()) or len(prices) > 8:
            raise HTTPException(status_code=400, detail="Pack prices must be between 0 and 1,000,000 THB.")
        wanted["topup_pack_prices"] = prices
    if "contact_url" in wanted:
        url = wanted["contact_url"].strip()
        if url.startswith("@"):   # a Telegram @name
            url = "https://t.me/" + url[1:]
        if url and not re.match(r"^(https://|tg://)[^\s<>\"']+$", url):
            raise HTTPException(status_code=400, detail="The contact link must start with https:// (for example https://t.me/yourchannel).")
        wanted["contact_url"] = url
    if "prices" in wanted:
        _check_prices(wanted["prices"])
        wanted["prices"] = {**usage_log.prices(), **wanted["prices"]}   # edits are merged into the table
    if wanted:
        runtime_settings.update(**wanted)
    changes = {k: {"from": before[k], "to": v} for k, v in wanted.items() if v != before[k]}
    if changes:
        with Session() as s:
            _audit(s, admin, "settings.update", "settings", "runtime", None, changes)
            s.commit()
    return _settings_view()


# ---------- pay as you go: pricing, payment QR, slips, credit ----------

@router.get("/pricing", dependencies=SUPER)
def pricing():
    """How the price per minute compares with what a video minute really costs us (measured, else the configured estimate)."""
    import topup
    price = runtime_settings.price_per_minute_thb()
    with Session() as s:
        cost = {q: capacity.measured_cost_per_minute(s, q) or capacity.configured_cost(q) for q in ("premium", "standard")}
        measured = {q: capacity.measured_cost_per_minute(s, q) is not None for q in ("premium", "standard")}
    margin = {q: round((price - c) / price * 100, 1) if price > 0 else None for q, c in cost.items()}
    return {"price_per_minute": price, "packs": topup.packs(), "cost_per_minute": {q: round(c, 2) for q, c in cost.items()}, "cost_measured": measured,
            "margin_percent": margin, "payment_note": runtime_settings.payment_note(), "qr_url": topup.link(runtime_settings.payment_qr_file())}


@router.post("/payment-qr", dependencies=SUPER)
def upload_qr(file: UploadFile = File(...), admin: User = Depends(require_admin)):
    import os
    import uuid
    import topup
    from config import DATA_DIR
    data, kind = topup.read_image(file, 3, allow_pdf=False)
    name = f"payment_qr_{uuid.uuid4().hex[:8]}.{kind}"
    with open(os.path.join(DATA_DIR, name), "wb") as f:
        f.write(data)
    old = runtime_settings.payment_qr_file()
    runtime_settings.update(payment_qr_file=name)
    if old and old != name:
        try:
            os.remove(os.path.join(DATA_DIR, old))
        except OSError:
            pass
    with Session() as s:
        _audit(s, admin, "settings.update", "settings", "runtime", None, {"payment_qr": {"from": bool(old), "to": True}})
        s.commit()
    return pricing()


@router.delete("/payment-qr", dependencies=SUPER)
def delete_qr(admin: User = Depends(require_admin)):
    import os
    from config import DATA_DIR
    old = runtime_settings.payment_qr_file()
    if old:
        runtime_settings.update(payment_qr_file=None)
        try:
            os.remove(os.path.join(DATA_DIR, old))
        except OSError:
            pass
        with Session() as s:
            _audit(s, admin, "settings.update", "settings", "runtime", None, {"payment_qr": {"from": True, "to": False}})
            s.commit()
    return pricing()


TOPUP_STATUSES = ("pending", "approved", "rejected")


@router.get("/topups")
def list_topups(status: str = "", page: int = 1, per_page: int = 25):
    import topup
    per_page, page = min(max(per_page, 1), 100), max(page, 1)
    if status and status not in TOPUP_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    with Session() as s:
        q, c = select(TopupRequest, User.email).join(User, User.id == TopupRequest.user_id), select(func.count()).select_from(TopupRequest)
        if status:
            q, c = q.where(TopupRequest.status == status), c.where(TopupRequest.status == status)
        total = s.execute(c).scalar_one()
        rows = s.execute(q.order_by(TopupRequest.id.desc()).offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page, "per_page": per_page,
            "items": [{**topup.request_row(r), "user_id": r.user_id, "email": email, "slip_url": topup.link(r.slip_file), "decided_by": r.decided_by,
                       "price_per_minute": r.price_per_minute} for r, email in rows]}


def _decide(topup_id: int, admin: User, approve: bool, reason: str = ""):
    import topup
    with Session() as s:
        row = s.get(TopupRequest, topup_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown top-up.")
        user = s.get(User, row.user_id)
        # only a pending request can be decided, and only once (two admins clicking together cannot add the minutes twice)
        taken = s.execute(TopupRequest.__table__.update().where(TopupRequest.id == topup_id, TopupRequest.status == "pending")
                          .values(status="approved" if approve else "rejected", decided_at=utcnow(), decided_by=admin.email,
                                  admin_note=None if approve else (reason.strip()[:300] or None))).rowcount
        if not taken:
            raise HTTPException(status_code=409, detail="This top-up was already decided.")
        if approve:
            user.credit_seconds = (user.credit_seconds or 0.0) + row.minutes * 60
        _audit(s, admin, "topup.approve" if approve else "topup.reject", "user", user.id, user.email,
               {"minutes": row.minutes, "amount_thb": row.amount_thb, **({} if approve else {"reason": reason.strip()[:300]})})
        s.commit()
        s.refresh(row)
        return {**topup.request_row(row), "email": user.email, "credit_minutes": round(max(0.0, user.credit_seconds or 0.0) / 60, 1)}


@router.post("/topups/{topup_id}/approve")
def approve_topup(topup_id: int, admin: User = Depends(require_admin)):
    return _decide(topup_id, admin, True)


class Reject(BaseModel):
    reason: str = Field("", max_length=300)


@router.post("/topups/{topup_id}/reject")
def reject_topup(topup_id: int, body: Reject, admin: User = Depends(require_admin)):
    return _decide(topup_id, admin, False, body.reason)


@router.get("/unlock-requests")
def list_unlock_requests(status: str = "", page: int = 1, per_page: int = 25):
    """Users paused after repeated failed videos who ask to continue. Each row shows the user's last failed videos so you can tell a user problem from OUR fault."""
    from db import failure_wait_seconds
    per_page, page = min(max(per_page, 1), 100), max(page, 1)
    if status and status not in TOPUP_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    with Session() as s:
        q, c = select(UnlockRequest, User.email).join(User, User.id == UnlockRequest.user_id), select(func.count()).select_from(UnlockRequest)
        if status:
            q, c = q.where(UnlockRequest.status == status), c.where(UnlockRequest.status == status)
        total = s.execute(c).scalar_one()
        rows = s.execute(q.order_by(UnlockRequest.id.desc()).offset((page - 1) * per_page).limit(per_page)).all()
        items = []
        for r, email in rows:
            fails = s.execute(select(Job).where(Job.user_id == r.user_id, Job.status.in_(("error", "cancelled")))
                              .order_by(Job.finished_at.desc()).limit(5)).scalars().all()
            items.append({"id": r.id, "user_id": r.user_id, "email": email, "status": r.status, "note": r.note, "admin_note": r.admin_note,
                          "created_at": r.created_at, "decided_at": r.decided_at, "decided_by": r.decided_by,
                          "still_paused": r.status == "pending" and failure_wait_seconds(s, r.user_id) > 0,
                          "failures": [{"id": j.id, "status": j.status, "error": (j.error or "")[:200], "finished_at": j.finished_at} for j in fails]})
    return {"total": total, "page": page, "per_page": per_page, "items": items}


def _decide_unlock(req_id: int, admin: User, approve: bool, reason: str = ""):
    with Session() as s:
        row = s.get(UnlockRequest, req_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown request.")
        user = s.get(User, row.user_id)
        taken = s.execute(UnlockRequest.__table__.update().where(UnlockRequest.id == req_id, UnlockRequest.status == "pending")
                          .values(status="approved" if approve else "rejected", decided_at=utcnow(), decided_by=admin.email,
                                  admin_note=None if approve else (reason.strip()[:300] or None))).rowcount
        if not taken:
            raise HTTPException(status_code=409, detail="This request was already decided.")
        if approve and user is not None:
            user.fail_reset_at = utcnow()   # the failed videos before now stop counting: uploads are open again at once
        _audit(s, admin, "unlock.approve" if approve else "unlock.reject", "user", row.user_id, row.user_label,
               {} if approve else {"reason": reason.strip()[:300]})
        s.commit()
        return {"id": req_id, "status": "approved" if approve else "rejected"}


@router.post("/unlock-requests/{req_id}/approve")
def approve_unlock(req_id: int, admin: User = Depends(require_admin)):
    return _decide_unlock(req_id, admin, True)


@router.post("/unlock-requests/{req_id}/reject")
def reject_unlock(req_id: int, body: Reject, admin: User = Depends(require_admin)):
    return _decide_unlock(req_id, admin, False, body.reason)


class CreditAdjust(BaseModel):
    minutes: float = Field(ge=-1_000_000, le=1_000_000)   # + adds bought minutes, - takes some back (never below 0)
    note: str = Field("", max_length=300)


@router.post("/users/{user_id}/credit")
def adjust_credit(user_id: int, body: CreditAdjust, admin: User = Depends(require_admin)):
    """Top up by hand (for example after a payment you checked outside the slip flow), or correct a balance."""
    if body.minutes == 0:
        raise HTTPException(status_code=400, detail="Enter a number of minutes.")
    with Session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        before = plan_credits.bought_seconds(user)   # this box changes BOUGHT credits only (plan / activation credits are kept apart)
        delta = max(body.minutes * 60, -before)
        user.credit_seconds = max(0.0, (user.credit_seconds or 0.0) + delta)
        _audit(s, admin, "credit.adjust", "user", user.id, user.email, {"minutes": body.minutes, "note": body.note.strip()[:300],
                                                                          "balance": {"from": round(before / 60, 1), "to": round((before + delta) / 60, 1)}})
        s.commit()
        return {"credit_minutes": round(user.credit_seconds / 60, 1), **plan_credits.view(user)}


# ---------- Free plan: an admin adds / tests a user's Gemini key (owner, 2026-12-22: for users who cannot do it themselves) ----------

class AdminKeyBody(BaseModel):
    key: str = Field(max_length=300)


def _key_target(user_id: int, admin: User) -> User:
    with Session() as s:
        user = s.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Unknown user")
    _guard_target(admin, user)
    if not user_keys_mod.needed(user):
        raise HTTPException(status_code=400, detail="Only Free plan accounts use their own Gemini API key.")
    if not user_keys_mod.activated(user):
        raise HTTPException(status_code=400, detail="Activate this Free account first.")
    import ratelimit
    wait = ratelimit._store.take(f"gemini-key:admin:{admin.id}", 30, 600)
    if wait:
        raise HTTPException(status_code=429, detail="Too many key tests. Please wait a few minutes and try again.", headers={"Retry-After": str(wait)})
    return user


@router.put("/users/{user_id}/gemini-key")
def admin_save_key(user_id: int, body: AdminKeyBody, admin: User = Depends(require_admin)):
    """Test the key with one tiny request and save it for the user (locked, like a key the user saved). A key that fails is not saved."""
    user = _key_target(user_id, admin)
    key = user_keys_mod.clean(body.key)
    if not key:
        raise HTTPException(status_code=400, detail=user_keys_mod.BAD_FORMAT)
    ok, message = user_keys_mod.test(key)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    before = user.gemini_key_last4
    user_keys_mod.save(user.id, key)
    with Session() as s:
        _audit(s, admin, "user.gemini_key", "user", user.id, user.email, {"action": "save", "last4": {"from": before, "to": key[-4:]}})
        s.commit()
        u = s.get(User, user.id)
        return {"ok": True, "gemini_key": {"set": True, "last4": u.gemini_key_last4, "status": u.gemini_key_status}, "key_change": False,
                **user_keys_mod.view(u)}


@router.post("/users/{user_id}/gemini-key/test")
def admin_test_key(user_id: int, admin: User = Depends(require_admin)):
    """Test the user's saved key again (one tiny request) and keep the result."""
    user = _key_target(user_id, admin)
    key = user_keys_mod.decrypt(user.gemini_key_enc)
    if not key:
        raise HTTPException(status_code=400, detail="This user has no key yet.")
    ok, message = user_keys_mod.test(key)
    with Session() as s:
        u = s.get(User, user.id)
        u.gemini_key_status, u.gemini_key_error, u.gemini_key_checked_at = ("ok" if ok else "failed"), message, utcnow()
        if ok and u.gemini_key_blocked_day:
            u.gemini_key_blocked_day = None
        _audit(s, admin, "user.gemini_key", "user", u.id, u.email, {"action": "test", "ok": ok})
        s.commit()
        if message != user_keys_mod.ERR_INVALID:
            user_keys_mod.count(u.id)
        return {"ok": ok, "message": message, "gemini_key": {"set": True, "last4": u.gemini_key_last4, "status": u.gemini_key_status},
                **user_keys_mod.view(u)}


# ---------- audit log ----------

@router.get("/audit")
def list_audit(action: str = "", admin_id: int | None = None, page: int = 1, per_page: int = 25):
    per_page = min(max(per_page, 1), 100)
    page = max(page, 1)
    if action and action not in AUDIT_ACTIONS:
        raise HTTPException(status_code=400, detail="Unknown action.")
    with Session() as s:
        query, count = select(AuditLog), select(func.count()).select_from(AuditLog)
        if action:
            query, count = query.where(AuditLog.action == action), count.where(AuditLog.action == action)
        if admin_id is not None:
            query, count = query.where(AuditLog.admin_id == admin_id), count.where(AuditLog.admin_id == admin_id)
        total = s.execute(count).scalar_one()
        rows = s.execute(query.order_by(AuditLog.id.desc()).offset((page - 1) * per_page).limit(per_page)).scalars().all()
    return {"total": total, "page": page, "per_page": per_page, "actions": list(AUDIT_ACTIONS),
            "items": [{"id": r.id, "created_at": _iso(r.created_at), "admin_id": r.admin_id, "admin_email": r.admin_email,
                       "action": r.action, "target_type": r.target_type, "target_id": r.target_id,
                       "target_label": r.target_label, "details": r.details or {}} for r in rows]}


# ---------- credit prices per function (owner, 2026-12-05): admin -> Credit prices / Original prices ----------

class CreditPrices(BaseModel):
    values: dict[str, float | None]   # key (credits.DEFAULTS) -> new value; None = back to the default


@router.get("/credit-prices", dependencies=SUPER)
def credit_prices():
    import credit_catalog
    return credit_catalog.view()


@router.put("/credit-prices", dependencies=SUPER)
def set_credit_prices(body: CreditPrices, admin: User = Depends(require_admin)):
    import credit_catalog
    import credits
    current = dict(runtime_settings.credit_prices())
    changes = {}
    for key, value in body.values.items():
        if key not in credits.DEFAULTS:
            raise HTTPException(status_code=400, detail=f"Unknown price: {key}")
        before = credits.price(key)
        if value is None:
            current.pop(key, None)
        else:
            top = credits.LIMITS.get(key, 10_000.0)
            if not (0 <= float(value) <= top):
                raise HTTPException(status_code=400, detail=f"{key} must be between 0 and {top:g}.")
            v = round(float(value), 2)
            if key == "free_rerenders":
                v = float(int(v))
            current[key] = v
        after = current.get(key, credits._default(key))
        if after != before:
            changes[key] = {"from": before, "to": after}
    runtime_settings.update(credit_prices=current)
    if changes:
        with Session() as s:
            _audit(s, admin, "settings.update", "settings", "credit_prices", None, {"credit_prices": changes})
            s.commit()
    return credit_catalog.view()
