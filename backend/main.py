import json
import shutil
from config import (NARA_MAX_SPEEDUP, NARA_MIN_VIDEO_SPEED, ALLOW_SIGNUP, FREE_SIGNUP, FULL_MODE_MAX_SPEEDUP, RECAP_MAX_SPEEDUP, CORS_ORIGINS, DEFAULT_DAILY_MINUTES, FREE_RERENDERS, RERENDER_PERCENT,
                    LOGOS_DIR, LINK_MAX_MB, MAX_ACTIVE_JOBS_PER_USER, MAX_UPLOAD_MB, MAX_VIDEO_MINUTES,
                    OUTPUT_DIR, SIGNED_URL_SECONDS, UPLOAD_DIR)

import os
import subprocess
import re
import threading
import time
import uuid

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete, func, select, update

import alerts
import auth
import plans
import plan_credits
import ratelimit
import google_login
import apple_login
import text_audio
from admin import router as admin_router, settings as runtime_settings
import capacity
import eta
import link_fetch
import recap_engine
import usage as usage_log   # (main.py has an endpoint function called usage)
import jobs_queue
import looks
import storage
import topup
import ranged
import reviews
import unlock
import thumbnails
import voice_clones
import bg_music as bg_music_mod  # noqa: E402  (background music library, CC0)
import user_keys
import credits
from common import media_duration, real_media_duration, tts_provider
from guard import RequestGuard
from db import ended as db_ended
from db import AuditLog, Job, LongVideo, PreviewRequest, Session, User, admission_session, active_jobs, failure_wait_seconds, keeps_minutes, month_start, refund_credit, user_role, used_seconds_month, used_seconds_today, utcnow
from voices import VOICES, VOICE_NAMES

import logging


class _QuietPolling(logging.Filter):
    """The page polls /api/jobs/<id> every 1.5 s; those lines bury everything useful in the terminal."""
    def filter(self, record):
        msg = record.getMessage()
        return not ("GET /api/jobs/" in msg and '" 200' in msg)


logging.getLogger("uvicorn.access").addFilter(_QuietPolling())

usage_log.install()
app = FastAPI(title="Movie Recap Tool Backend", version="3.0.0")
app.add_middleware(RequestGuard)   # body limits + login before upload bodies (guard.py). Added BEFORE CORS: the last one added is outermost, so CORS wraps it
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,  # bearer tokens, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin_router)
app.include_router(topup.router)
import gpu_files  # noqa: E402  (signed links the GPU endpoint uses for speech removal)
app.include_router(gpu_files.router)
import long_video  # noqa: E402  (Pro Long video: parts made side by side, then joined)
app.include_router(long_video.router)
import voxcpm_tts  # noqa: E402  (VoxCPM2 narrator voice on the GPU endpoint)
import push  # noqa: E402  (push notifications sent from the admin dashboard)
import inbox  # noqa: E402  (Notifications page + credit gifts)
import live_activity  # noqa: E402  (iPhone Live Activity: progress of the video being made on the lock screen)
app.include_router(push.admin_router)
app.include_router(push.router)
app.include_router(inbox.router)
app.include_router(inbox.admin_router)
app.include_router(live_activity.router)
import posts  # noqa: E402  (banners made in the admin dashboard)
app.include_router(posts.admin_router)
app.include_router(posts.router)
import ota  # noqa: E402  (OTA web-bundle updates for the phone app)
app.include_router(ota.router)
import presets  # noqa: E402  (saved settings for a new video: users' own + admin-made)
app.include_router(presets.admin_router)
app.include_router(presets.router)
app.include_router(reviews.router)
app.include_router(unlock.router)
app.include_router(thumbnails.router)
app.include_router(text_audio.router)
app.include_router(voice_clones.router)
app.include_router(bg_music_mod.router)
app.include_router(reviews.admin_router)
import referrals  # noqa: E402  (admins' referral codes: which admin brought which user)
app.include_router(referrals.router)
app.include_router(referrals.admin_router)
import pronounce_admin  # noqa: E402  (Nara pronunciation dictionary: Gemini suggests, the owner decides by ear)
app.include_router(pronounce_admin.router)

SAMPLES_DIR = "voice_samples"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------- housekeeping ----------

def _cleanup_loop():
    while True:
        try:
            removed = storage.cleanup()
            if removed:
                print(f"[cleanup] removed {removed} old file(s)", flush=True)
        except Exception as exc:
            print(f"[cleanup] failed: {exc}", flush=True)
        time.sleep(3600)


def _fail_orphaned_jobs():
    """Jobs run in this process when there is no Redis queue, so a restart kills them. Without this they stay
    'running' forever and count against the user's active-job limit."""
    from config import QUEUE_MODE
    if QUEUE_MODE != "inline":
        return  # with RQ the jobs live in Redis and the workers keep running
    with Session() as s:
        stuck = s.execute(select(Job).where(Job.status.in_(("queued", "running")))).scalars().all()
        for job in stuck:
            if keeps_minutes(job.status == "queued"):   # a video that had started keeps its minutes (owner's rule)
                job.charged_seconds = 0.0
                refund_credit(s, job)
            job.status, job.stage = "error", "Interrupted"
            job.error = "The server was restarted while this video was processing. Please upload it again."
        s.commit()
        if stuck:
            print(f"[startup] marked {len(stuck)} interrupted job(s) as failed", flush=True)


@app.on_event("startup")
def _startup():
    _fail_orphaned_jobs()
    try:
        long_video.after_restart()
    except Exception as exc:   # noqa: BLE001
        print(f"[startup] long videos: {exc}", flush=True)
    try:
        thumbnails.cleanup_orphans()
        text_audio.cleanup_orphans()
    except Exception as exc:   # noqa: BLE001
        print(f"[startup] thumbnails cleanup: {exc}", flush=True)
    try:
        import pronounce
        added = pronounce.seed()
        if added:
            print(f"[startup] pronunciation: {added} word(s) added from the owner's file", flush=True)
        threading.Thread(target=pronounce.scan_loop, daemon=True).start()
    except Exception as exc:   # noqa: BLE001
        print(f"[startup] pronunciation: {exc}", flush=True)
    if storage.BACKEND == "local":
        threading.Thread(target=_cleanup_loop, daemon=True).start()


@app.get("/")
def read_root():
    return {"message": "Movie Recap Tool API", "version": app.version}


@app.get("/health")
def health():
    return {"ok": True}


# ---------- accounts ----------

class Credentials(BaseModel):
    email: str                     # the login name ("username"; older accounts use an email address)
    password: str
    device_id: str | None = None   # random id the browser keeps; used for the "one device per login" rule
    referral_code: str | None = Field(None, max_length=40)   # optional code typed on the login page (an admin's or a friend's invite code)


def _credit_rates(user: User) -> dict:
    """Credits per video minute for THIS user (admin -> Credit prices included) + what speech removal adds to a new video, so the app can
    show an estimate before Generate. Same rules as credits.rate / credits.separation_units (Free rates only on the own key or a trial login)."""
    free = plans.plan_of(user) == "free"
    own = free and (user_keys.in_use(user) or bool(user.is_trial))
    if free:
        sep = credits.price("free_separation")
    else:
        sep = credits.price("separation") if voxcpm_tts.separation_enabled() else 0.0
    return {**credits.rates_for("free" if own else None), "separation": sep}


def _quota(user: User) -> dict:
    with Session() as s:
        used = used_seconds_today(s, user.id)
        month_used = used_seconds_month(s, user.id)
        blocked = failure_wait_seconds(s, user.id)
        unlock_state = unlock.state_for(s, user)
    daily_min, monthly_min = plans.allowance_minutes(user)   # Free plan's minutes during the grace days after the end date
    day_left = max(0, daily_min * 60 - used)
    month_left = max(0, monthly_min * 60 - month_used)
    credit = max(0.0, user.credit_seconds or 0.0)
    return {"daily_minutes": daily_min, "used_seconds": round(used), "remaining_seconds": round(min(day_left, month_left) + credit),
            "allowance_remaining_seconds": round(min(day_left, month_left)), "credit_seconds": round(credit),
            "monthly_minutes": monthly_min, "month_used_seconds": round(month_used),
            "month_remaining_seconds": round(month_left), "day_remaining_seconds": round(day_left),
            "upload_blocked_seconds": 0 if user.is_admin else round(blocked),
            "usage_by_key": user_keys.in_use(user),   # active Free plan: videos on the own key, credits only from activation / top-ups
            "credit_rates": _credit_rates(user),   # the Create page shows "uses about N credits" before Generate
            "max_upload_mb": MAX_UPLOAD_MB, "max_video_seconds": MAX_VIDEO_MINUTES * 60,   # the app trims / shrinks a video to these before uploading
            "referral_code": None if user.is_admin else referrals.code_of(user),
            "my_invite": referrals.my_invite(user),
            "unlock_request": unlock_state,
            **plan_credits.view(user),   # bought / activation / plan credits and the frozen plan credits (plan_credits.py)
            "expires_at": None if (user.is_admin or user.expires_at is None) else (user.expires_at if user.expires_at.tzinfo else user.expires_at.replace(tzinfo=timezone.utc)).isoformat()}


@app.post("/api/auth/register")
def register(body: Credentials, request: Request):
    ratelimit.register_attempt(auth.client_ip(request))   # its own budget (ratelimit.py), separate from the login budgets
    if not ALLOW_SIGNUP:
        raise HTTPException(status_code=403, detail="Sign-ups are closed.")
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 255:
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    if len(body.password) > ratelimit.MAX_PASSWORD_CHARS:
        raise HTTPException(status_code=400, detail=f"Password can be at most {ratelimit.MAX_PASSWORD_CHARS} characters.")
    with Session() as s:
        if s.execute(select(User).where(User.email == email)).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="That email is already registered.")
        user = User(email=email, password_hash=auth.hash_password(body.password), daily_minutes=DEFAULT_DAILY_MINUTES)
        s.add(user)
        s.flush()
        device_id = auth.clean_device_id(body.device_id)
        auth.register_device(s, user, device_id, request)
        s.commit()
    return {"token": auth.make_token(user, device_id), "device_id": device_id, "email": email, "is_admin": False, **_quota(user)}


class SignUp(BaseModel):
    username: str = Field(..., max_length=64)
    password: str
    device_id: str | None = None
    referral_code: str | None = Field(None, max_length=40)


USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._@+-]{2,63}$")   # same rule as admin-made logins


@app.get("/api/auth/options")
def auth_options():
    """What the login page offers (no login needed)."""
    return {"free_signup": FREE_SIGNUP, "google_client_id": google_login.WEB_CLIENT_ID or None,   # no ID = no Google button
            "google_ios_client_id": (google_login.IOS_CLIENT_ID or None) if google_login.WEB_CLIENT_ID else None,
            "apple_signin": apple_login.enabled(), "apple_web_client_id": (apple_login.SERVICES_ID or None) if apple_login.enabled() else None, "contact_url": runtime_settings.contact_url() or None}


@app.post("/api/auth/signup")
def signup(body: SignUp, request: Request):
    """"Create account" on the login page (owner, 2026-12-03): anyone can make a FREE-plan account. Its videos run on the user's own
    Gemini key (user_keys.py), Standard voices on our CPU only, no editor; an admin upgrades it to Plus / Pro. No end date, one device
    (newest login wins). No password reset by email: a forgotten password is reset by the admin."""
    ratelimit.register_attempt(auth.client_ip(request))   # 10 new accounts an hour per address
    if not FREE_SIGNUP:
        raise HTTPException(status_code=403, detail="Sign-ups are closed.")
    if runtime_settings.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
    name = body.username.strip().lower()
    if not USERNAME_RE.match(name):
        raise HTTPException(status_code=400, detail="Username: 3-64 characters, letters, numbers and . _ - @ + only.")
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    if len(body.password) > ratelimit.MAX_PASSWORD_CHARS:
        raise HTTPException(status_code=400, detail=f"Password can be at most {ratelimit.MAX_PASSWORD_CHARS} characters.")
    with Session() as s:
        if s.execute(select(User).where(User.email == name)).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="That username is already taken.")
        ref = None
        if (body.referral_code or "").strip():
            ref = referrals.find_active(s, body.referral_code)
            if ref is None:
                raise HTTPException(status_code=400, detail=referrals.INVALID)
        daily, monthly, devices = plans.limits_for("free")
        user = User(email=name, password_hash=auth.hash_password(body.password), daily_minutes=daily, monthly_minutes=monthly,
                    device_limit=devices, plan="free")
        if ref is not None:
            referrals.attach(user, ref)
        s.add(user)
        s.flush()
        device_id = auth.clean_device_id(body.device_id)
        auth.register_device(s, user, device_id, request)
        s.commit()
        print(f"[signup] new Free account {name} (user {user.id})", flush=True)
    return {"token": auth.make_token(user, device_id), "device_id": device_id, "email": user.email, "is_admin": False, "is_superadmin": False,
            "role": "user", "is_trial": False, **_quota(user), **_plan_view(user, device_id, auth.client_ip(request))}


class GoogleBody(BaseModel):
    id_token: str = Field(..., max_length=4096)
    device_id: str | None = None
    referral_code: str | None = Field(None, max_length=40)


@app.post("/api/auth/google")
def google_auth(body: GoogleBody, request: Request):
    """Sign up or log in with Google (google_login.py has the rules). Same answer as /api/auth/login (+ new_account)."""
    ip = auth.client_ip(request)
    wait = ratelimit._store.take(f"google:ip:{ip}", *google_login.PER_IP)
    if wait:
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a few minutes and try again.", headers={"Retry-After": str(wait)})
    g = google_login.verify(body.id_token)
    created = False
    with Session() as s:
        user = s.execute(select(User).where(User.google_sub == g["sub"])).scalar_one_or_none()
        if user is None:
            if s.execute(select(User).where(User.email == g["email"])).scalar_one_or_none():   # never linked by email (takeover)
                raise HTTPException(status_code=409, detail=google_login.EMAIL_EXISTS)
            ratelimit.register_attempt(ip)   # the same budget as "Create account"
            if not FREE_SIGNUP:
                raise HTTPException(status_code=403, detail="Sign-ups are closed.")
            if runtime_settings.maintenance():
                raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
            ref = None
            if (body.referral_code or "").strip():
                ref = referrals.find_active(s, body.referral_code)
                if ref is None:
                    raise HTTPException(status_code=400, detail=referrals.INVALID)
            daily, monthly, devices = plans.limits_for("free")
            user = User(email=g["email"][:255], password_hash=google_login.random_password_hash(), daily_minutes=daily, monthly_minutes=monthly,
                        device_limit=devices, plan="free", google_sub=g["sub"], google_email=g["email"], password_login=False)
            if ref is not None:
                referrals.attach(user, ref)
            s.add(user)
            s.flush()
            created = True
            print(f"[signup] new Free account {user.email} with Google (user {user.id})", flush=True)
        else:
            if user.is_admin:   # admin accounts sign in with their password only
                raise HTTPException(status_code=403, detail="Admin accounts sign in with their username and password.")
            if user.status != "active":
                raise HTTPException(status_code=403, detail=auth.STATUS_MESSAGES.get(user.status, "Account unavailable."))
            if auth.expired(user):
                raise HTTPException(status_code=403, detail=auth.EXPIRED_MESSAGE)
            if (body.referral_code or "").strip() and not user.referral_code_id:
                referrals.use_on_login(s, user, body.referral_code)
            user.google_email = g["email"]
        device_id = auth.clean_device_id(body.device_id)
        auth.register_device(s, user, device_id, request)
        s.commit()
    return {"token": auth.make_token(user, device_id), "device_id": device_id, "email": user.email, "is_admin": False, "is_superadmin": False,
            "role": "user", "is_trial": bool(user.is_trial), "new_account": created,
            **_quota(user), **_plan_view(user, device_id, auth.client_ip(request))}


@app.post("/api/auth/apple")
def apple_auth(body: GoogleBody, request: Request):
    """Sign up or log in with Apple (apple_login.py). Same rules and answer as /api/auth/google: found by apple_sub, never by email."""
    ip = auth.client_ip(request)
    wait = ratelimit._store.take(f"apple:ip:{ip}", *apple_login.PER_IP)
    if wait:
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a few minutes and try again.", headers={"Retry-After": str(wait)})
    a = apple_login.verify(body.id_token)
    created = False
    with Session() as s:
        user = s.execute(select(User).where(User.apple_sub == a["sub"])).scalar_one_or_none()
        if user is None:
            name = apple_login.login_name(a["sub"], a["email"])
            if s.execute(select(User).where(User.email == name)).scalar_one_or_none():   # never linked by email (takeover)
                raise HTTPException(status_code=409, detail=apple_login.EMAIL_EXISTS)
            ratelimit.register_attempt(ip)
            if not FREE_SIGNUP:
                raise HTTPException(status_code=403, detail="Sign-ups are closed.")
            if runtime_settings.maintenance():
                raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
            ref = None
            if (body.referral_code or "").strip():
                ref = referrals.find_active(s, body.referral_code)
                if ref is None:
                    raise HTTPException(status_code=400, detail=referrals.INVALID)
            daily, monthly, devices = plans.limits_for("free")
            user = User(email=name, password_hash=google_login.random_password_hash(), daily_minutes=daily, monthly_minutes=monthly,
                        device_limit=devices, plan="free", apple_sub=a["sub"], apple_email=a["email"] or None, password_login=False)
            if ref is not None:
                referrals.attach(user, ref)
            s.add(user)
            s.flush()
            created = True
            print(f"[signup] new Free account {user.email} with Apple (user {user.id})", flush=True)
        else:
            if user.is_admin:
                raise HTTPException(status_code=403, detail="Admin accounts sign in with their username and password.")
            if user.status != "active":
                raise HTTPException(status_code=403, detail=auth.STATUS_MESSAGES.get(user.status, "Account unavailable."))
            if auth.expired(user):
                raise HTTPException(status_code=403, detail=auth.EXPIRED_MESSAGE)
            if (body.referral_code or "").strip() and not user.referral_code_id:
                referrals.use_on_login(s, user, body.referral_code)
            if a["email"]:
                user.apple_email = a["email"]
        device_id = auth.clean_device_id(body.device_id)
        auth.register_device(s, user, device_id, request)
        s.commit()
    return {"token": auth.make_token(user, device_id), "device_id": device_id, "email": user.email, "is_admin": False, "is_superadmin": False,
            "role": "user", "is_trial": bool(user.is_trial), "new_account": created,
            **_quota(user), **_plan_view(user, device_id, auth.client_ip(request))}


class GoogleLinkBody(BaseModel):
    id_token: str = Field(..., max_length=4096)


@app.post("/api/auth/google/link")
def google_link(body: GoogleLinkBody, user: User = Depends(auth.current_user)):
    """Connect Google to the signed-in account (Profile), so it can also log in with Google."""
    if user.is_admin or user.is_trial:
        raise HTTPException(status_code=400, detail="This account cannot use Google sign-in.")
    wait = ratelimit._store.take(f"google:user:{user.id}", 10, 900)
    if wait:
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a few minutes and try again.", headers={"Retry-After": str(wait)})
    g = google_login.verify(body.id_token)
    with Session() as s:
        other = s.execute(select(User).where(User.google_sub == g["sub"])).scalar_one_or_none()
        if other is not None and other.id != user.id:
            raise HTTPException(status_code=409, detail=google_login.TAKEN)
        u = s.get(User, user.id)
        u.google_sub, u.google_email = g["sub"], g["email"]
        s.add(AuditLog(admin_id=u.id, admin_email=u.email, action="user.google", target_type="user", target_id=str(u.id), target_label=u.email,
                       details={"connected": True, "google_email": g["email"]}))
        s.commit()
        return _google_view(u)


@app.delete("/api/auth/google/link")
def google_unlink(user: User = Depends(auth.current_user)):
    with Session() as s:
        u = s.get(User, user.id)
        if not u.google_sub:
            return _google_view(u)
        if not u.password_login:
            raise HTTPException(status_code=409, detail=google_login.LAST_METHOD)
        s.add(AuditLog(admin_id=u.id, admin_email=u.email, action="user.google", target_type="user", target_id=str(u.id), target_label=u.email,
                       details={"connected": False, "google_email": u.google_email}))
        u.google_sub = u.google_email = None
        s.commit()
        return _google_view(u)


def _google_view(user: User) -> dict:
    return {"connected": bool(user.google_sub), "email": user.google_email if user.google_sub else None, "has_password": bool(user.password_login)}


@app.post("/api/auth/login")
def login(body: Credentials, request: Request):
    keys = ratelimit.login_attempt(auth.client_ip(request), body.email)   # counted BEFORE the password is checked: 429 when a budget is used up
    with Session() as s:
        user = s.execute(select(User).where(User.email == body.email.strip().lower())).scalar_one_or_none()
        if len(body.password) > ratelimit.MAX_PASSWORD_CHARS:   # no account has such a password: refuse without the slow hash
            raise HTTPException(status_code=401, detail="Wrong username or password.")
        if user is None:
            auth.verify_password(body.password, auth.DUMMY_HASH)   # as much work as a real check, so the time does not reveal which names exist
            raise HTTPException(status_code=401, detail="Wrong username or password.")
        if not auth.verify_password(body.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Wrong username or password.")
        ratelimit.login_succeeded(keys)   # the password was right: the attempt is given back and the account's counters are cleared
        if user.status != "active":   # the password was right, so it is safe to say why the login does not work
            raise HTTPException(status_code=403, detail=auth.STATUS_MESSAGES.get(user.status, "Account unavailable."))
        if auth.expired(user):
            raise HTTPException(status_code=403, detail=auth.EXPIRED_MESSAGE)
        if (body.referral_code or "").strip() and not user.is_admin and not user.referral_code_id:
            referrals.use_on_login(s, user, body.referral_code)   # wrong / own code: 400 and no login (the user clears or fixes the field)
        device_id = auth.clean_device_id(body.device_id)
        auth.register_device(s, user, device_id, request)   # may refuse: this login is limited to N devices
        s.commit()
    return {"token": auth.make_token(user, device_id), "device_id": device_id, "email": user.email, "is_admin": user.is_admin, "is_superadmin": user.is_superadmin, "role": user_role(user), "is_trial": bool(user.is_trial),
            **_quota(user), **_plan_view(user, device_id, auth.client_ip(request))}


@app.get("/api/auth/me")
def me(request: Request, user: User = Depends(auth.current_user)):
    return {"id": user.id, "email": user.email, "is_admin": user.is_admin, "is_superadmin": user.is_superadmin, "role": user_role(user), "is_trial": bool(user.is_trial),
            **_quota(user), **_plan_view(user, getattr(request.state, "device_id", None), auth.client_ip(request))}


def owns(job: Job | None, user: User) -> bool:
    """The job is this user's. A trial account is ONE login shared by many people: each device sees only the videos made on it."""
    if job is None or job.user_id != user.id:
        return False
    if not plans.is_shared(user):
        return True
    return (job.params or {}).get("trial_device") == getattr(user, "request_device", None)


def _plan_view(user: User, device_id: str | None, ip: str) -> dict:
    """The user's plan and, on a trial (shared) account, the seconds left on THIS device (and on this network today)."""
    plan = plans.plan_of(user)
    out = {"plan": plan}
    if not user.is_admin and not user.is_trial:
        out["google"] = _google_view(user)   # Profile: connect / disconnect Google; accounts made with Google have no password of their own
    if db_ended(user) and not plans.is_shared(user):   # the paid plan's end date passed: a Free account (not activated) until renewed
        out.update({"plan_ended": True, "paid_plan": user.plan or "pro"})
    if plans.is_shared(user):   # trial (shared) login: seconds per device ("free" = the device's time left)
        with Session() as s:
            out["free"] = plans.free_left(s, user, device_id, ip)
    if user_keys.needed(user):   # Free plan: videos run on the user's own Gemini key
        out["gemini_key"] = user_keys.view(user)
    return out


# ---------- Free plan: the user's own Gemini API key (user_keys.py) ----------

class GeminiKeyBody(BaseModel):
    key: str = Field(max_length=300)


def _key_user(user: User) -> None:
    if not user_keys.needed(user):
        raise HTTPException(status_code=400, detail="Only the Free plan uses your own Gemini API key.")
    if not user_keys.activated(user):
        raise HTTPException(status_code=403, detail=user_keys.not_active_text(user))
    wait = ratelimit._store.take(f"gemini-key:user:{user.id}", *user_keys.TESTS_PER_USER)
    if wait:
        raise HTTPException(status_code=429, detail="Too many key tests. Please wait a few minutes and try again.", headers={"Retry-After": str(wait)})


@app.get("/api/gemini-key")
def gemini_key_view(user: User = Depends(auth.current_user)):
    return user_keys.view(user)


@app.put("/api/gemini-key")
def gemini_key_save(body: GeminiKeyBody, user: User = Depends(auth.current_user)):
    """Test the key with one tiny request; save it (encrypted) only when it works. A key that fails is not saved (the old one stays)."""
    _key_user(user)
    if user_keys.locked(user):   # a key that passed its test stays until the admin allows a change
        raise HTTPException(status_code=403, detail=user_keys.KEY_LOCKED)
    key = user_keys.clean(body.key)
    if not key:
        raise HTTPException(status_code=400, detail=user_keys.BAD_FORMAT)
    ok, message = user_keys.test(key)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    user_keys.save(user.id, key)
    with Session() as s:
        return {"ok": True, **user_keys.view(s.get(User, user.id))}


@app.post("/api/gemini-key/test")
def gemini_key_test(user: User = Depends(auth.current_user)):
    """Test the saved key again (one tiny request) and keep the result."""
    _key_user(user)
    key = user_keys.decrypt(user.gemini_key_enc)
    if not key:
        raise HTTPException(status_code=400, detail=user_keys.NEED_KEY)
    ok, message = user_keys.test(key)
    with Session() as s:
        u = s.get(User, user.id)
        u.gemini_key_status, u.gemini_key_error, u.gemini_key_checked_at = ("ok" if ok else "failed"), message, utcnow()
        if ok and u.gemini_key_blocked_day:   # it answers again: Google's quota came back (e.g. reset earlier than we thought)
            u.gemini_key_blocked_day = None
        s.commit()
    if message != user_keys.ERR_INVALID:
        user_keys.count(user.id)
    with Session() as s:
        return {"ok": ok, "message": message, **user_keys.view(s.get(User, user.id))}


@app.delete("/api/gemini-key")
def gemini_key_remove(user: User = Depends(auth.current_user)):
    if user_keys.locked(user):
        raise HTTPException(status_code=403, detail=user_keys.KEY_LOCKED)
    with Session() as s:
        u = s.get(User, user.id)
        u.gemini_key_enc = u.gemini_key_last4 = u.gemini_key_status = u.gemini_key_error = None
        u.gemini_key_checked_at = None
        s.commit()
        return user_keys.view(u)


@app.get("/api/plans")
def plan_list(user: User = Depends(auth.current_user)):
    """The plans + credit packs the profile page shows (prices in Thai baht; payment is manual: the admin sets the plan)."""
    import topup
    return {"current": plans.plan_of(user), "plans": plans.public_plans(), "packs": topup.packs(), "contact_url": runtime_settings.contact_url() or None}



class DeleteAccountBody(BaseModel):
    password: str = Field("", max_length=200)
    confirm: bool = False   # accounts made with Google have no password of their own: they confirm instead (google_login.py)


@app.delete("/api/account")
def delete_my_account(body: DeleteAccountBody, user: User = Depends(auth.current_user)):
    """The user deletes their OWN account for good (required by the App Store and Google Play): needs the password, refused while a video is
    being made. Removes the account, videos and their files, devices, presets, top-up requests and slips; reviews stay but lose the login name.
    Bought minutes that are left are lost (no refund). Admin accounts are deleted by the owner, not here."""
    from admin.routes import purge_user_data, remove_user_files, _audit_self
    from db import Review
    check = ratelimit.password_check_attempt(user.id)   # a stolen session must not be able to guess the password here (5 tries / 15 min)
    with Session() as s:
        u = s.get(User, user.id)
        if u is None:
            raise HTTPException(status_code=404, detail="Unknown user")
        if u.is_admin or u.is_superadmin:
            raise HTTPException(status_code=400, detail="Admin accounts are deleted by the owner. Please contact them.")
        if not u.password_login:
            if not body.confirm:
                raise HTTPException(status_code=400, detail="Please confirm that you want to delete your account.")
        elif len(body.password) > ratelimit.MAX_PASSWORD_CHARS or not auth.verify_password(body.password, u.password_hash):
            raise HTTPException(status_code=403, detail="That password is not correct.")
        ratelimit.password_check_ok(check)
        jobs, topups, files, slips = purge_user_data(s, u, "A video is still being made. Cancel it or wait until it finishes, then delete your account.")
        for r in s.execute(select(Review).where(Review.user_id == u.id)).scalars().all():
            r.user_label = "(deleted account)"
        _audit_self(s, u, "user.self_delete", {"videos": len(jobs), "topups": len(topups), "bought_minutes_left": round(max(0.0, u.credit_seconds or 0.0) / 60, 1)})
        s.delete(u)
        s.commit()
    remove_user_files(files, slips, user.id)
    return {"deleted": True}

@app.get("/api/usage")
def usage(user: User = Depends(auth.current_user)):
    """The signed-in user's own usage: totals, 30 days of minutes, and their recent videos (for their dashboard)."""
    now = utcnow()
    days = 30
    first = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    with Session() as s:
        rows = s.execute(select(Job).where(Job.user_id == user.id, Job.created_at >= min(first, month_start()))
                         .order_by(Job.created_at.desc())).scalars().all()
        recent = s.execute(select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(20)).scalars().all()
        recent = [j for j in recent if owns(j, user)]   # trial (shared) login: this device's videos only
        total_videos = s.execute(select(func.count()).select_from(Job).where(Job.user_id == user.id, Job.status == "done")).scalar_one()
    per_day: dict[str, float] = {}
    by_kind = {"recap": 0.0, "full": 0.0, "subtitles": 0.0}
    month_videos = 0
    for j in rows:
        created = j.created_at if j.created_at.tzinfo else j.created_at.replace(tzinfo=timezone.utc)
        if created >= first:
            key = created.strftime("%Y-%m-%d")
            per_day[key] = per_day.get(key, 0.0) + (j.charged_seconds or 0.0) / 60
        if created >= month_start() and (j.charged_seconds or 0) > 0:
            month_videos += 1
            p = j.params or {}
            kind = "subtitles" if p.get("output") == "subtitles" else ("full" if p.get("mode") == "full" else "recap")
            by_kind[kind] += (j.charged_seconds or 0.0) / 60
    series = [{"date": (first + timedelta(days=i)).strftime("%Y-%m-%d"),
               "minutes": round(per_day.get((first + timedelta(days=i)).strftime("%Y-%m-%d"), 0.0), 1)} for i in range(days)]
    nxt_day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    nxt_month = (month_start() + timedelta(days=32)).replace(day=1)
    return {
        **_quota(user), "days": series, "minutes_by_kind": {k: round(v, 1) for k, v in by_kind.items()},
        "month_videos": month_videos, "total_videos": total_videos,
        "resets": {"day": nxt_day.isoformat(), "month": nxt_month.isoformat()},
        "recent": [{"id": j.id, "created_at": (j.created_at if j.created_at.tzinfo else j.created_at.replace(tzinfo=timezone.utc)).isoformat(), "status": j.status,
                    "minutes": round((j.charged_seconds or 0.0) / 60, 1),
                    "kind": "edit" if (j.params or {}).get("edit") else ("subtitles" if (j.params or {}).get("output") == "subtitles"
                                                                          else ("full" if (j.params or {}).get("mode") == "full" else "recap")),
                    "aspect": (j.params or {}).get("aspect", "original")} for j in recent],
    }


# ---------- voices (public) ----------

@app.get("/api/voices")
def list_voices():
    """Voice catalogue with pre-generated sample URLs (only voices whose sample file exists)."""
    return [
        {**v, "sample_url": f"/api/voice-samples/{v['name']}.wav"}
        for v in VOICES if os.path.exists(os.path.join(SAMPLES_DIR, f"{v['name']}.wav"))
    ]


@app.get("/api/voice-samples/{filename}")
def voice_sample(filename: str):
    name = filename.removesuffix(".wav")
    path = os.path.join(SAMPLES_DIR, f"{name}.wav")
    if name not in VOICE_NAMES or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Sample not found.")
    return FileResponse(path, media_type="audio/wav", filename=f"{name}-sample.wav",
                        headers={"Cache-Control": "public, max-age=604800"})


LOOK_SAMPLES_DIR = "look_samples"


@app.get("/api/voice-quality")
def voice_quality_options():
    """Which voice qualities can be chosen: premium (Gemini) always, standard when Azure or Nara (our CPU) is set up.
    standard_voices = the Standard picker (2 Azure + up to 4 Nara voices, only engines that work here)."""
    import audio_tools
    import standard_voices
    return {"premium": True, "standard": standard_voices.available(), "standard_voices": standard_voices.voices(),
            "standard_full_nara": standard_voices.full_movie_nara(), "separation": audio_tools.separation_available(),
            "narrators": voxcpm_tts.narrators() if voxcpm_tts.enabled() else [],
            "gpu_looks": voxcpm_tts.gpu_looks() if voxcpm_tts.enabled() else [],
            "voice_clone": voxcpm_tts.enabled()}   # the user's own voice can narrate a recap   # extra set-B character voices   # High-quality recap voices on the GPU (empty = old 30-voice picker)


@app.get("/api/narrator-samples/{voice}.m4a")
def narrator_sample(voice: str):
    """Sample of a GPU narrator voice (its reference clip, made once from the voice library; files in narrator_samples/)."""
    if not (voxcpm_tts.is_narrator(voice) or (voice.startswith("LK-") and voice[3:] in voxcpm_tts.GPU_LOOKS)):
        raise HTTPException(status_code=404, detail="No sample.")
    return FileResponse(os.path.join("narrator_samples", f"{voice}.m4a"), media_type="audio/mp4",
                        headers={"Cache-Control": "public, max-age=604800"})


@app.post("/api/voice/warm")
def warm_voice(user: User = Depends(auth.current_user)):
    """Old app versions call this when a video file is chosen. It no longer wakes the GPU (2026-12-01): a worker woken that early
    sat idle (billed) through upload + transcription and was asleep again when the voice started. The pipeline wakes it when
    transcription ends instead."""
    return {"ok": True}


@app.get("/api/azure-samples/{gender}.wav")
def azure_sample(gender: str):
    """A short sample of the Standard voice (made once, then kept)."""
    import azure_tts
    if gender not in ("female", "male") or not azure_tts.enabled():
        raise HTTPException(status_code=404, detail="No sample.")
    path = os.path.join(SAMPLES_DIR, f"azure-{gender}.wav")
    if not os.path.isfile(path):
        from voices import SAMPLE_TEXT
        os.makedirs(SAMPLES_DIR, exist_ok=True)
        try:
            azure_tts.synthesize(SAMPLE_TEXT, path, "Charon" if gender == "male" else "Kore")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Sample failed: {str(exc)[:120]}")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/standard-samples/{voice}.wav")
def standard_sample(voice: str):
    """Sample of a Nara voice (Standard, our CPU): the same demo sentence as every other sample, made once and kept
    (generate_nara_samples.py makes them all ahead of time)."""
    import nara_tts
    if voice not in nara_tts.available():
        raise HTTPException(status_code=404, detail="No sample.")
    path = os.path.join(SAMPLES_DIR, f"nara-{voice}.wav")
    if not os.path.isfile(path):
        from voices import SAMPLE_TEXT
        os.makedirs(SAMPLES_DIR, exist_ok=True)
        try:
            nara_tts.synthesize(SAMPLE_TEXT, path, nara_tts.PREFIX + voice)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Sample failed: {str(exc)[:120]}")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/looks")
def list_looks():
    """Character looks (baby, monster, animal...) whose sample exists: base voice + performance instruction."""
    from looks import LOOKS
    return [{"id": i, "group": g, "label": lab, "voice": v, "sample_url": f"/api/look-samples/{i}.wav"}
            for i, g, lab, v, _ in LOOKS if os.path.exists(os.path.join(LOOK_SAMPLES_DIR, f"{i}.wav"))]


@app.get("/api/look-samples/{filename}")
def look_sample(filename: str):
    from looks import LOOK_IDS
    name = filename.removesuffix(".wav")
    path = os.path.join(LOOK_SAMPLES_DIR, f"{name}.wav")
    if name not in LOOK_IDS or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Sample not found.")
    return FileResponse(path, media_type="audio/wav", filename=f"{name}-sample.wav",
                        headers={"Cache-Control": "public, max-age=604800"})


# ---------- jobs ----------

def save_upload(upload: UploadFile, directory: str, max_mb: int) -> str:
    """Store an upload under a unique name; refuse files over the size limit."""
    ext = os.path.splitext(os.path.basename(upload.filename or ""))[1][:10]
    path = os.path.join(directory, f"{uuid.uuid4().hex}{ext}")
    limit, size = max_mb * 1024 * 1024, 0
    try:
        with open(path, "wb") as buffer:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"File is larger than {max_mb} MB.")
                buffer.write(chunk)
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    return path


def keep_first_seconds(path: str, limit: float) -> float:
    """Cut an upload down to its first `limit` seconds IN PLACE (stream copy: fast, no quality loss). Returns the new length.
    Only the first picture and sound track are kept (phone clips carry data tracks the copy cannot always write)."""
    root, ext = os.path.splitext(path)
    tmp = f"{root}_cut{ext or '.mp4'}"
    try:
        res = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-t", f"{limit:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
                              "-c", "copy", "-avoid_negative_ts", "make_zero", tmp], capture_output=True, text=True, timeout=600)
        if res.returncode != 0 or not os.path.isfile(tmp):
            raise RuntimeError(res.stderr.strip()[-300:] or "ffmpeg wrote nothing")
        seconds = media_duration(tmp)
        if not 1 <= seconds <= limit + 5:
            raise RuntimeError(f"unexpected length after the cut: {seconds:.1f}s")
        os.replace(tmp, path)
        return seconds
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


LENGTH_TOLERANCE, LENGTH_SLACK = 1.05, 2.0          # a real file may run a little past its header length (rounding, estimated lengths): 5 % + 2 s
LENGTH_REFUSE_FACTOR, LENGTH_REFUSE_SLACK = 2.0, 5.0   # more than twice the header length (+ 5 s) is not an honest mismatch


def enforce_real_length(path: str, declared: float) -> tuple[float, dict | None]:
    """Never process more than we bill (security audit 2026-11-19, finding 2). `declared` is the length from the file's header, which the
    uploader controls (a Matroska/WebM header can say 1 s over 30 s of content); minutes, caps and capacity checks all use it. The real length
    is read from the packets (`common.real_media_duration`):
      - within tolerance of the header: nothing to do;
      - far longer (more than twice the header length): refused, a header that wrong is almost certainly deliberate;
      - somewhat longer, or the length could not be read: the file is cut in place to the billed length (stream copy), so everything after
        this point (transcription, voice, render, editor re-renders) sees exactly what was billed. A moderate mismatch is reported to the
        user as a warning (`length_mismatch` in the job params -> pipeline warning).
    Returns (seconds to bill, {"declared", "real"} or None)."""
    real = real_media_duration(path)
    if real is not None and real <= declared * LENGTH_TOLERANCE + LENGTH_SLACK:
        return declared, None
    if real is not None and real > declared * LENGTH_REFUSE_FACTOR + LENGTH_REFUSE_SLACK:
        print(f"  refused an upload whose header says {declared:.1f}s but whose content is {real:.1f}s", flush=True)
        raise HTTPException(status_code=400, detail="This video file looks damaged: its length does not match its content. "
                                                    "Please export it again and upload the new file.")
    try:
        kept = keep_first_seconds(path, declared)
    except Exception as exc:
        print(f"  could not cut an upload to its billed length ({declared:.1f}s, real {real}): {exc}", flush=True)
        raise HTTPException(status_code=400, detail="That file doesn't look like a valid video.")
    return kept, ({"declared": round(declared, 1), "real": round(real, 1)} if real is not None else None)


def _clean_device_check(raw: str) -> dict | None:
    """The app's device-render test result sent with an upload: only known keys, short values (it is shown to admins, never trusted)."""
    try:
        d = json.loads(raw) if raw else None
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict):
        return None
    out = {}
    if d.get("state") in ("on", "unticked", "unsupported", "checking"):
        out["state"] = d["state"]
    if isinstance(d.get("reason"), str) and d["reason"]:
        out["reason"] = d["reason"][:120]
    for k in ("fps", "cores", "memory"):
        if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool):
            out[k] = round(float(d[k]), 1)
    return out or None


def _clean_caption_style(raw: str) -> dict | None:
    """Subtitle style sent with the upload (JSON text) -> a normalised style, or None for the default. A broken value is ignored
    (the video is made with the default look) rather than refusing the whole upload."""
    if not (raw or "").strip():
        return None
    try:
        body = CaptionStyle(**json.loads(raw))
    except Exception:
        return None
    return recap_engine.caption_style({k: v for k, v in body.model_dump().items() if v is not None})


def _clean_blurs(raw: str) -> list:
    """Parse the preview's blur boxes; keep at most 6 sane [x, y, w, h] fractions."""
    try:
        rects = json.loads(raw) if raw else []
        out = []
        for r in rects[:6]:
            x, y, w, h = (min(max(float(v), 0.0), 1.0) for v in r)
            if w > 0.01 and h > 0.01:
                out.append([x, y, min(w, 1 - x), min(h, 1 - y)])
        return out
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid blur boxes.")


class LinkBody(BaseModel):
    url: str = Field(..., min_length=8, max_length=2000)


_link_calls: dict[int, list] = {}
LINK_FETCHES_PER_MINUTE = int(os.getenv("LINK_FETCHES_PER_MINUTE", "6"))


@app.post("/api/link/fetch")
def link_fetch_video(body: LinkBody, user: User = Depends(auth.current_user)):
    """Fetch the video of a RedNote / YouTube / TikTok link to the server (instead of the user uploading the file). The browser then downloads
    it for the preview / on-device render and sends `link_id` with POST /api/jobs."""
    if runtime_settings.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new videos. Please try again later.")
    if runtime_settings.upload_pause() and not runtime_settings.maintenance():
        raise HTTPException(status_code=503, detail=runtime_settings.UPLOAD_PAUSED)
    now = time.time()
    calls = [t for t in _link_calls.get(user.id, []) if now - t < 60]
    if len(calls) >= LINK_FETCHES_PER_MINUTE:
        raise HTTPException(status_code=429, detail="Too many links in a short time. Please wait a minute.")
    _link_calls[user.id] = calls + [now]
    link_fetch.sweep(UPLOAD_DIR)
    try:
        got = link_fetch.fetch(body.url, UPLOAD_DIR, user.id, LINK_MAX_MB, MAX_VIDEO_MINUTES * 60)
    except link_fetch.LinkError as exc:
        print(f"[link] user {user.id}: refused ({exc})", flush=True)
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        seconds = media_duration(got["path"])
    except Exception:
        os.remove(got["path"])
        raise HTTPException(status_code=400, detail=f"{got['site']} did not give a playable video. Please upload the video file instead.")
    print(f"[link] user {user.id}: fetched from {got['site']} {got['size'] / 1e6:.1f} MB, {seconds:.0f}s", flush=True)
    return {"id": got["id"], "seconds": seconds, "size": got["size"], "title": got["title"], "site": got["site"]}


@app.get("/api/link/{link_id}/file")
def link_file(link_id: str, user: User = Depends(auth.current_user)):
    """The fetched video itself, for the user who fetched it (preview and on-device render need the file in the browser)."""
    path = link_fetch.path_of(UPLOAD_DIR, user.id, link_id)
    if not path:
        raise HTTPException(status_code=404, detail="The video from the link is no longer kept. Please paste the link again.")
    return FileResponse(path, media_type="video/mp4")


# ---------- background uploads from the phone app (owner, 2026-12-06) ----------
# The native uploader plugin (@capgo/capacitor-uploader) keeps sending the video while the app is in the background or closed, but it only
# reports the HTTP status, not the answer. So the app sends a random id in the header X-Upload-Id; the job stores it (params.client_upload_id)
# and GET /api/uploads/<id> tells the app which job it became, or the refusal text (kept in memory: one API process).
_UPLOAD_ID_OK = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_upload_refusals: dict[str, tuple[float, int, str]] = {}   # upload id -> (time, status, detail)


def _upload_id(request: Request) -> str:
    v = (request.headers.get("x-upload-id") or "").strip()
    return v if _UPLOAD_ID_OK.match(v) else ""


def _job_for_upload(user_id: int, upload_id: str) -> str | None:
    since = utcnow() - timedelta(days=2)
    with Session() as s:
        rows = s.execute(select(Job.id, Job.params).where(Job.user_id == user_id, Job.created_at >= since)
                         .order_by(Job.created_at.desc()).limit(50)).all()
    return next((jid for jid, p in rows if (p or {}).get("client_upload_id") == upload_id), None)


@app.exception_handler(HTTPException)
async def _remember_upload_refusal(request: Request, exc: HTTPException):
    """A refused background upload: keep the user text for GET /api/uploads/<id>, then answer as FastAPI always does."""
    from fastapi.exception_handlers import http_exception_handler
    if request.method == "POST" and request.url.path == "/api/jobs":
        uid = _upload_id(request)
        if uid:
            now = time.time()
            for k in [k for k, v in _upload_refusals.items() if now - v[0] > 86400]:
                _upload_refusals.pop(k, None)
            if len(_upload_refusals) < 20000:
                _upload_refusals[uid] = (now, exc.status_code, exc.detail if isinstance(exc.detail, str) else "")
    return await http_exception_handler(request, exc)


@app.get("/api/uploads/{upload_id}")
def upload_result(upload_id: str, user: User = Depends(auth.current_user)):
    """What became of a background upload: {"job_id"} | {"status", "detail"} (refused) | {"pending": true} (not arrived yet / unknown)."""
    if not _UPLOAD_ID_OK.match(upload_id):
        raise HTTPException(status_code=400, detail="Unknown upload.")
    jid = _job_for_upload(user.id, upload_id)
    if jid:
        return {"job_id": jid}
    hit = _upload_refusals.get(upload_id)
    if hit:
        return {"status": hit[1], "detail": hit[2]}
    return {"pending": True}


_ID_LIKE = re.compile(r"^(?:[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}.*|[0-9a-f_-]{20,}|\d{6,}|(?:vid|img|mov|video|pxl|screen[_ ]?recording|rpreplay[_ -]?final)[_ -]?[\d_ -]{4,}.*|(?:document|msf|primary|raw)[:%].*)$", re.I)


def nice_title(name: str, when=None) -> str:
    """A short name for Library and the progress notification (owner, 2026-12-08). Phones often give a document id
    ("8943878b-334c-4e4e-...") or a camera name ("VID_20261208_164812"), and the background upload added "recat_<time>_":
    those become "Video 8 Dec 16:48" (Myanmar time); a real name keeps its words, without the extension, at most 40 characters."""
    base = os.path.basename(str(name or "")).strip()
    base = re.sub(r"^recat_\d+_", "", base)
    base = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", base).strip(" ._-")
    words = re.sub(r"[_]+", " ", base).strip()
    if not words or _ID_LIKE.match(base) or _ID_LIKE.match(words):
        t = (when or datetime.now(timezone.utc)) + timedelta(hours=6, minutes=30)
        return f"Video {t.day} {t.strftime('%b')} {t.strftime('%H:%M')}"
    return words if len(words) <= 40 else words[:39].rstrip() + "…"


@app.post("/api/jobs")
def create_job(
    request: Request,
    user: User = Depends(auth.current_user),
    video_file: UploadFile = File(None),
    link_title: str = Form(""),           # the post's title, shown in "My videos"
    video_title: str = Form(""),          # short name the app made from the file name (nice_title rules), shown in Library + notifications
    link_id: str = Form(""),              # instead of a file: a video fetched from a RedNote / YouTube / TikTok link (POST /api/link/fetch)
    custom_logo: UploadFile = File(None),
    voice_type: str = Form("su"),
    target_language: str = Form("my"),
    # sync policy
    allow_voice_speedup: bool = Form(True),
    max_voice_speedup: float = Form(1.4),   # recap cap 1.4 (owner 2026-12-15, was 1.6);   # was 1.35: a real test (2026-11-19) heard Azure back at 0.99 even at 1.7x; cutting meaning to avoid speed-up was the worse trade
    min_video_speed: float = Form(0.85),
    fit_translation: bool = Form(True),
    keep_background: bool = Form(False),
    # product modes
    mode: str = Form("recap"),            # recap: one narrator voice | full: characters with their own voices + emotions
    output: str = Form("dub"),            # dub: Burmese voice-over | subtitles: keep the original sound, Burmese subtitles only
    voice_quality: str = Form("premium"), # premium: Gemini voices (30, emotion) | standard: Azure Neural (2 Burmese voices, cheaper, more usage)
    background: str = Form(""),           # "", original (lowered under the voice), separate (Demucs), off
    soft_music: bool = Form(False),       # optional quiet generated pad under everything
    bg_music: str = Form(""),             # background music from the CC0 library (bg_music.py), "" = none
    bg_music_volume: float = Form(-1.0),  # its gain 0..1 (-1 = the default)
    emotion: bool = Form(True),           # full mode: voice lines with a delivery direction (angry, sad, ...)
    # effects
    blur_subtitles: bool = Form(True),
    enable_subtitles: bool = Form(True),
    remove_watermark: bool = Form(False),
    enable_flip: bool = Form(False),
    flip_vertical: bool = Form(False),
    video_speed: float = Form(1.0),
    brightness: float = Form(0.0),
    contrast: float = Form(1.0),
    saturation: float = Form(1.0),
    logo_position: str = Form("top-right"),
    logo_size: float = Form(0.15),
    logo_above_subtitle: bool = Form(False),   # layer order: the logo is drawn over the subtitle where they overlap (default: subtitle on top)
    logo_x: float = Form(-1.0),           # dragged logo position: left edge as a fraction of video width (-1 = use logo_position)
    logo_y: float = Form(-1.0),           # top edge as a fraction of video height
    device_render: bool = Form(False),    # the phone draws the picture (WebCodecs); the server only returns a plan + the sound
    device_check: str = Form(""),        # JSON from the app: why device render is on / off (state, reason, fps, cores, memory); admin only
    resolution: int = Form(720),          # output size: 720 (faster render, recommended) | 1080 = short side in pixels
    aspect: str = Form("original"),       # final frame: original | 9:16 | 1:1 | 4:5 | 16:9
    fit_mode: str = Form("blur"),         # blur: whole picture over a blurred copy | crop: fill the frame
    pan_x: float = Form(0.5),             # crop mode: which part is kept (0..1)
    pan_y: float = Form(0.5),
    caption_style: str = Form(""),        # JSON subtitle style chosen in the preview before generating (same fields as /rerender)
    manual_blurs: str = Form(""),         # JSON [[x,y,w,h],...] fractions of the frame, blurred for the whole video
    zoom: float = Form(1.0),              # 1..2: zoom the picture about its centre
    auto_zoom: bool = Form(False),        # gentle slow zoom in / out over the whole video
    border: float = Form(0.0),            # coloured frame: thickness as a share of the frame's short side (0..0.08)
    border_color: str = Form("#ffffff"),
    long_id: str = Form(""),              # a part of a Pro Long video (long_video.py): which one and where it sits
    long_index: int = Form(-1),
    story_minutes: float = Form(2.0),     # Story Recap: how long the narrated recap should be (minutes)
):
    upload_id = _upload_id(request)   # phone app background upload (native plugin): the app finds its job by this id afterwards
    if upload_id:
        known = _job_for_upload(user.id, upload_id)
        if known:   # the plugin sent the same upload again (retry after a dropped connection): same video, not a second one
            return {"job_id": known}
    if runtime_settings.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new videos. Please try again later.")
    if runtime_settings.upload_pause() and not long_id:   # parts of a Long video already started may finish uploading
        raise HTTPException(status_code=503, detail=runtime_settings.UPLOAD_PAUSED)
    linked = link_fetch.path_of(UPLOAD_DIR, user.id, link_id) if link_id else None
    if link_id and not linked:
        raise HTTPException(status_code=400, detail="The video from the link is no longer kept. Please paste the link again.")
    if not video_file and not linked:
        raise HTTPException(status_code=400, detail="No video file provided.")
    if mode == "story":   # Story Recap (owner, 2026-12-06): our Nara voices only, voice-over + subtitles, drawn by the server, never a Long video part
        import nara_tts as _nt
        import standard_voices as _sv
        naras = _sv.nara_list()
        if not naras:
            raise HTTPException(status_code=503, detail="Story recap is not available right now. Please try again later.")
        if long_id:
            raise HTTPException(status_code=400, detail="Story recap takes videos up to the normal length.")
        if not _nt.is_nara_voice(voice_type) or not any(v["id"] == voice_type for v in naras):
            from voices import VOICES as _GV
            want = next((v.get("gender") for v in _GV if v["name"] == voice_type), "female")   # keep the gender the user chose
            voice_type = next((v["id"] for v in naras if v["gender"] == want), naras[0]["id"])
        output, voice_quality, emotion, device_render, background = "dub", "standard", False, False, ""
        story_minutes = min(max(float(story_minutes or 2.0), 1.0), 5.0)
    if mode not in ("recap", "full", "story") or output not in ("dub", "subtitles") or background not in ("", "original", "separate", "off"):
        raise HTTPException(status_code=400, detail="Unknown mode, output or background option.")
    if voice_quality not in ("premium", "standard"):
        raise HTTPException(status_code=400, detail="Unknown voice quality.")
    import azure_tts
    import nara_tts
    import standard_voices
    if voxcpm_tts.is_clone(voice_type) and output == "dub" and (voice_quality == "standard" or mode != "recap"):
        raise HTTPException(status_code=400, detail=voice_clones.RECAP_ONLY)   # the user's own voice narrates High-quality recaps only
    if voice_quality == "standard":
        if nara_tts.is_nara_voice(voice_type) and mode == "full" and not standard_voices.full_movie_nara() and plans.plan_of(user) != "free":
            # full movie on Standard = Moe Moe / Ko Ko by character gender (Nara for full movies is a later option, NARA_FULL_MOVIE)
            voice_type = "Charon" if nara_tts.gender_of(voice_type) == "male" else "Kore"
        if not nara_tts.is_nara_voice(voice_type) and not azure_tts.offered() and standard_voices.nara_for(voice_type):
            voice_type = standard_voices.nara_for(voice_type)   # Moe Moe / Ko Ko removed for now: an old "Kore" / "Charon" becomes Nara
        if output == "dub" and not standard_voices.usable(voice_type):
            raise HTTPException(status_code=400, detail="The Standard voice is not available right now.")
        emotion = False   # Azure / Nara have no emotion directions
    elif nara_tts.is_nara_voice(voice_type):   # a Nara voice is Standard only: High quality takes the Gemini voice of its gender
        voice_type = "Charon" if nara_tts.gender_of(voice_type) == "male" else "Kore"
    if aspect not in ("original", "9:16", "1:1", "4:5", "16:9") or fit_mode not in ("blur", "crop"):
        raise HTTPException(status_code=400, detail="Unknown video format.")
    if resolution not in (720, 1080):
        raise HTTPException(status_code=400, detail="Unknown video size.")
    if output == "dub" and not (voice_quality == "standard" and nara_tts.is_nara_voice(voice_type)):   # Nara needs no Gemini quota
        _refuse_if_voice_limit()
    if mode == "full":   # dialogue must sound natural: longer lines are rewritten shorter instead of read very fast
        max_voice_speedup = min(max_voice_speedup, FULL_MODE_MAX_SPEEDUP)
    elif mode == "recap":   # owner 2026-12-15: narration at most 1.4x (was 1.6)
        max_voice_speedup = min(max_voice_speedup, RECAP_MAX_SPEEDUP)
    if voice_quality == "standard" and output == "dub" and nara_tts.is_nara_voice(voice_type):
        # owner 2026-12-23: Nara swallows syllables when sped up. Voice at most 1.15x, then the picture at most 0.9x slower; a line that still
        # does not fit is rewritten shorter in simple words (pipeline fit_stretch reads these two numbers, so the rewrite target follows)
        max_voice_speedup = min(max_voice_speedup, NARA_MAX_SPEEDUP)
        min_video_speed = max(min_video_speed, NARA_MIN_VIDEO_SPEED)
    if voxcpm_tts.is_clone(voice_type) and output == "dub":   # the user's own voice (voice_clones.py)
        voice_clones.usable(user, voice_type)
        if not voxcpm_tts.enabled():
            raise HTTPException(status_code=503, detail=voice_clones.GPU_OFF)   # never voiced with another voice instead
    elif voxcpm_tts.is_clone(voice_type):
        voice_type = "Kore"   # subtitles only: no voice is used
    use_gpu_voice = voxcpm_tts.usable_for(mode, output, voice_quality, voice_type)
    plan = plans.plan_of(user)
    if plan == "plus" and output == "dub" and voice_quality != "standard" and voxcpm_tts.is_narrator(voice_type) and not use_gpu_voice:
        if not plans.gemini_fallback_allowed(plan):   # the GPU voice is off: a Plus video is never voiced with the Pro-only voices instead
            raise HTTPException(status_code=503, detail=plans.GPU_DOWN_PLUS)
    elif plan != "pro":
        plans.check(user, plans.voice_kind(output, voice_quality, use_gpu_voice), voice_type)   # the plan's voices only (403 with a user text)
    if voxcpm_tts.is_narrator(voice_type) and not use_gpu_voice:
        voice_type = voxcpm_tts.fallback_voice(voice_type)   # full movie / Standard / GPU off: the Gemini voice of the same gender
    if tts_provider() == "gemini" and voice_type != "su" and voice_type not in VOICE_NAMES and not use_gpu_voice \
            and not nara_tts.is_nara_voice(voice_type):
        raise HTTPException(status_code=400, detail=f"Unknown voice: {voice_type}")
    if tts_provider() == "elevenlabs" and voice_type != "su":
        raise HTTPException(status_code=400, detail=f"Unsupported voice selection: {voice_type}")
    params = {"voice_type": voice_type, "target_language": target_language,
              "allow_voice_speedup": allow_voice_speedup, "max_voice_speedup": max_voice_speedup,
              "min_video_speed": min_video_speed, "fit_translation": fit_translation,
              "keep_background": keep_background, "mode": mode, "output": output, "voice_quality": voice_quality, "background": background,
              "soft_music": soft_music, "bg_music": bg_music_mod.clean(bg_music),
              "bg_music_volume": bg_music_mod.clean_volume(bg_music_volume) if bg_music_volume >= 0 else bg_music_mod.DEFAULT_VOLUME, "emotion": emotion and not use_gpu_voice, "blur_subtitles": blur_subtitles,
              "enable_subtitles": enable_subtitles, "remove_watermark": remove_watermark,
              "enable_flip": enable_flip, "flip_vertical": flip_vertical, "video_speed": video_speed,
              "brightness": brightness, "contrast": contrast, "saturation": saturation,
              "logo_position": logo_position, "logo_size": logo_size, "logo_above_subtitle": logo_above_subtitle,
              "logo_x": logo_x, "logo_y": logo_y, "manual_blurs": _clean_blurs(manual_blurs),
              "caption_style": _clean_caption_style(caption_style),
              "device_render": device_render, "resolution": resolution, "aspect": aspect, "fit_mode": fit_mode, "pan_x": pan_x, "pan_y": pan_y,
              "zoom": round(min(max(zoom, 1.0), 2.0), 3), "auto_zoom": bool(auto_zoom), "border": round(min(max(border, 0.0), 0.08), 4),
              "border_color": border_color if re.fullmatch(r"#[0-9a-fA-F]{6}", border_color or "") else "#ffffff",
              "filename": nice_title(video_title or (os.path.basename(video_file.filename or "") if video_file else (link_title.strip() or "Video from a link"))),
              "from_link": bool(linked and not video_file), "plan": plan, "gpu_voice": bool(use_gpu_voice),
              "voice_clone": voxcpm_tts.is_clone(voice_type),   # shown in "My videos"
              # Moe Moe / Ko Ko voiced through the free Edge route: priced like Nara (credits.kind_of; owner 2026-12-23)
              "edge": bool(voice_quality == "standard" and output == "dub" and not nara_tts.is_nara_voice(voice_type) and azure_tts.edge_on()),
              **({"story_minutes": round(story_minutes, 1)} if mode == "story" else {})}
    check = _clean_device_check(device_check)
    if check:
        params["device_check"] = check
    long_title = None
    if long_id:   # a part of a Long video: Pro only, Standard / Natural voices, drawn by the server (GPU when set up), normal rate + 1
        long_video.check_part(user, params)
        with Session() as s:
            lv = long_video.claim_index(s, user, long_id, long_index)
            long_title = f"{lv.title} · {long_index + 1}/{lv.parts}"[:120]
        params = {**params, "long_id": long_id, "long_index": long_index, "device_render": False, "filename": long_title}
    if plan == "free" and mode == "full" and voice_quality == "standard" and output == "dub":
        params["nara_full"] = True   # Free plan: a full movie is voiced on our CPU (Nara) too, never with Moe Moe / Ko Ko
    device_id, ip = getattr(request.state, "device_id", None), auth.client_ip(request)

    with Session() as s:
        _refuse_if_failing(s, user)
        if plans.is_shared(user):   # trial: say it before the whole file is uploaded (checked again, and charged, in the admission step)
            left = plans.free_left(s, user, device_id, ip)
            if left["device_left"] < 1:
                raise HTTPException(status_code=402, detail=plans.device_used_message(user))
            if left["ip_left"] < 1:
                raise HTTPException(status_code=402, detail=plans.IP_USED)
        if not long_id and active_jobs(s, user.id) >= MAX_ACTIVE_JOBS_PER_USER:
            raise HTTPException(status_code=429, detail="You already have videos processing. Wait for one to finish.")
        fresh = s.get(User, user.id)
        if user_keys.in_use(fresh):   # active Free plan: a working own key (no daily minute cap since 2026-12-04)
            user_keys.check_admission(s, fresh, 1.0, mode)
        elif plans.plan_of(fresh) == "free" and not plans.is_shared(fresh) and (fresh.credit_seconds or 0) < 1:
            raise HTTPException(status_code=402, detail=user_keys.not_active_text(fresh))   # not active, no credits: activate or top up

    if video_file:
        video_path = save_upload(video_file, UPLOAD_DIR, MAX_UPLOAD_MB)
    else:   # a copy: the fetched file stays for the keeping time (a refused upload can be tried again without fetching)
        video_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}.mp4")
        shutil.copyfile(linked, video_path)
    logo_path = save_upload(custom_logo, LOGOS_DIR, 20) if custom_logo else None
    try:
        try:
            seconds = media_duration(video_path)
        except Exception:
            raise HTTPException(status_code=400, detail="That file doesn't look like a valid video.")
        if seconds > MAX_VIDEO_MINUTES * 60 + 1:   # longer than allowed: keep the first minutes instead of refusing (the result says so)
            full = seconds
            try:
                seconds = keep_first_seconds(video_path, MAX_VIDEO_MINUTES * 60)
            except Exception as exc:
                print(f"  could not shorten a {full:.0f}s upload: {exc}", flush=True)
                raise HTTPException(status_code=413, detail=f"Videos can be at most {MAX_VIDEO_MINUTES:g} minutes long.")
            params = {**params, "trimmed_from": round(full, 1), "trimmed_to": round(seconds, 1)}
        seconds, mismatch = enforce_real_length(video_path, seconds)   # bill and process the same length (the header can lie)
        if mismatch:
            params = {**params, "length_mismatch": mismatch}
        job_id = uuid.uuid4().hex[:12]
        with admission_session() as s:
            if long_id:
                long_video.claim_index(s, user, long_id, long_index)   # again inside the lock: two uploads of the same part
            elif active_jobs(s, user.id) >= MAX_ACTIVE_JOBS_PER_USER:
                raise HTTPException(status_code=429, detail="You already have videos processing. Wait for one to finish.")
            user = s.get(User, user.id)
            if plans.is_shared(user):   # trial: per-device lifetime seconds + per-IP day cap, charged in this same locked step (plans.py)
                seconds, extra = plans.admit_free(s, user, device_id, ip, seconds, lambda lim: keep_first_seconds(video_path, lim))
                if params.get("trimmed_from") and extra.get("trimmed_from"):
                    extra["trimmed_from"] = params["trimmed_from"]   # the length the user uploaded, also when the 10-minute cut came first
                params = {**params, **extra}
            if user_keys.in_use(user):   # active Free plan: every video runs on the user's own Gemini key (never ours)
                # No daily minute cap (owner, 2026-12-04): Nara voices and subtitles only cost us nothing (credits.FREE_RATES = 0).
                # Features that cost us money (Moe Moe / Ko Ko, natural, High quality) are paid with credits (activation 10 + bought).
                params = {**params, "user_key": True}
                rate_now = credits.rate(params)
                flat = credits.separation_units(params)   # Free: speech removal (Spleeter) is 0 unless the admin set a price
                if flat > max(0.0, user.credit_seconds or 0.0) + 1e-6:
                    raise HTTPException(status_code=402, detail=(
                        "Your available credits are not enough for this video. Please top up credits to make it."))
                if rate_now > 0:
                    have = max(0.0, (user.credit_seconds or 0.0) - flat)
                    allowed = have / rate_now
                    if allowed < 1:
                        raise HTTPException(status_code=402, detail=plans.FREE_PAID_VOICE)
                    if seconds > allowed + 1:   # cut to what the credits cover (the result says so)
                        full = params.get("trimmed_from") or seconds
                        seconds = keep_first_seconds(video_path, allowed)
                        params = {**params, "trimmed_from": round(full, 1), "trimmed_to": round(seconds, 1), "trimmed_reason": "free_day"}
                params = {**params, "user_key_requests": user_keys.check_admission(s, user, seconds, mode)}
            month_used, used = used_seconds_month(s, user.id), used_seconds_today(s, user.id)
            daily_min, monthly_min = plans.allowance_minutes(user)   # credits a day / a month (credits.py)
            cost = credits.units(seconds, params)   # credit-seconds: length x the credits per minute of this voice
            sep_cost = credits.separation_units(params)   # speech removal: a flat price per video (admin -> Credit prices)
            if params.get("trimmed_reason") == "free_day":   # cut to the credits left: the cut ends on a packet, a hair longer
                cost = min(cost, max(0.0, (user.credit_seconds or 0.0) - sep_cost))
            if sep_cost:
                cost += sep_cost
                params = {**params, "separation_credits": round(sep_cost / 60.0, 2), "separation_kind": credits.separation_kind(params)}
            params = {**params, "video_seconds": round(seconds, 2), "credit_rate": credits.rate(params)}
            free = max(0.0, min(daily_min * 60 - used, monthly_min * 60 - month_used))   # allowance left right now
            credit_part = max(0.0, cost - free)   # what the allowance cannot cover is paid with bought credits
            if credit_part > 0:
                have = max(0.0, s.get(User, user.id).credit_seconds or 0.0)
                if have + 1e-6 < credit_part:
                    if plans.plan_of(user) == "free" and not user_keys.in_use(user) and not plans.is_shared(user) and have < 1:
                        raise HTTPException(status_code=402, detail=user_keys.not_active_text(user))
                    raise HTTPException(status_code=402, detail=(
                        "Your available credits are not enough for this video. Please top up credits to make it."))
            cap = runtime_settings.global_daily_minutes()
            if cap and used_seconds_today(s, None, True) + cost > cap * 60:
                raise HTTPException(status_code=503, detail="We've reached today's capacity. Please try again tomorrow.")
            verdict = capacity.decide(s, seconds, params.get("output"), params.get("voice_quality"), gpu_voice=use_gpu_voice,
                                      nara_voice=nara_tts.job_uses_nara(params))
            if not verdict["ok"]:
                capacity.refuse(verdict["reason"], params.get("voice_quality"))
            params = {**params, "reserved_model": verdict["model"], "reserved_requests": verdict["requests"]}
            input_key = storage.put(video_path, "uploads")
            logo_key = storage.put(logo_path, "logos") if logo_path else None
            if credit_part > 0:   # take the bought minutes in the same step (a second upload at the same moment cannot spend them twice)
                taken = s.execute(update(User).where(User.id == user.id, User.credit_seconds >= credit_part - 1e-6)
                                  .values(**plan_credits.take_values(credit_part))).rowcount
                if not taken:
                    raise HTTPException(status_code=402, detail="Your available credits are not enough for this video. Please top up credits to make it.")
            if upload_id:
                params = {**params, "client_upload_id": upload_id}
            s.add(Job(id=job_id, user_id=user.id, status="queued", params=params, data={},
                      input_key=input_key, logo_key=logo_key, charged_seconds=cost - credit_part, credit_seconds=credit_part))
            if long_id:
                lv = s.get(LongVideo, long_id)
                if lv.status == "error":   # a failed part uploaded again
                    lv.status, lv.error = "processing", None
                    lv.data = {k: v for k, v in (lv.data or {}).items() if k != "failed_parts"}
    except Exception:
        for p in (video_path, logo_path):
            if p and os.path.exists(p):
                os.remove(p)
        raise
    jobs_queue.enqueue(job_id)
    if upload_id:   # the iPhone Live Activity started before the upload now follows this job (live_activity.py)
        live_activity.link_upload(user.id, upload_id, job_id)
    return {"job_id": job_id}


def _refuse_if_failing(s, user: User):
    """Several failed / cancelled videos that already spent paid tokens in a short time: wait a few hours (our API bill is paid either way)."""
    if user.is_admin:
        return
    wait = failure_wait_seconds(s, user.id)
    if wait > 0:
        alerts.raise_alert(f"failures:{user.id}", f"User {user.email} tried to upload while paused after repeated failed or cancelled videos.")
        h, m = int(wait // 3600), int(wait % 3600 // 60) + 1
        raise HTTPException(status_code=429, detail=f"Too many videos failed or were cancelled recently. You can start a new video in about {h} h {m} min. You can also ask the admin to review it." if h else
                            f"Too many videos failed or were cancelled recently. You can start a new video in about {m} min. You can also ask the admin to review it.")


def _refuse_if_voice_limit():
    """Don't accept work (and spend minutes + other quotas) while Gemini's daily voice limit is used up."""
    if tts_provider() == "gemini":
        import tts_pool
        if tts_pool.all_blocked():
            raise HTTPException(status_code=503, detail=tts_pool.blocked_message())


def _file_url(key: str, download: bool) -> str:
    name = os.path.basename(key)
    if storage.BACKEND == "s3":
        return storage.presigned_url(key, name if download else None)
    exp, sig = auth.sign_file(name, SIGNED_URL_SECONDS)
    return f"/api/files/{name}?exp={exp}&sig={sig}" + ("&dl=1" if download else "")


WORKERS = int(os.getenv("QUEUE_WORKERS", os.getenv("RECAP_WORKERS", "2")))  # jobs that run at the same time
DEFAULT_JOB_SECONDS = 300.0


def _queue_info(job: Job) -> dict:
    """Place in line and a rough wait for a queued job: average run time of recent jobs / parallel workers.
    A Nara (Standard, our CPU) video waits for a Nara slot instead: its place among the waiting Nara videos."""
    import nara_tts
    if nara_tts.job_uses_nara(job.params):
        q = nara_tts.queue_info(job.id, job.created_at)
        with Session() as s:
            recent = s.execute(select(Job.data, Job.params).where(Job.status == "done").order_by(Job.finished_at.desc()).limit(60)).all()
        runs = [d["run_seconds"] for d, p in recent if d and d.get("run_seconds") and nara_tts.job_uses_nara(p)][:20]
        avg = sum(runs) / len(runs) if runs else DEFAULT_JOB_SECONDS
        return {"queue_position": q["queue_position"], "eta_seconds": int(q["waiting_for"] * avg / nara_tts.max_jobs())}
    with Session() as s:
        ahead = s.execute(select(func.count()).select_from(Job).where(
            Job.status == "queued", Job.created_at < job.created_at)).scalar_one()
        running = s.execute(select(func.count()).select_from(Job).where(Job.status == "running")).scalar_one()
        recent = s.execute(select(Job.data).where(Job.status == "done").order_by(Job.finished_at.desc()).limit(20)).scalars().all()
    runs = [d["run_seconds"] for d in recent if d and d.get("run_seconds")]
    avg = sum(runs) / len(runs) if runs else DEFAULT_JOB_SECONDS
    free = max(WORKERS - running, 0)
    waiting_for = max(ahead - free + 1, 0)
    return {"queue_position": ahead + 1, "eta_seconds": int(waiting_for * avg / WORKERS)}


FRIENDLY_BUSY = "Our service is very busy right now, so we couldn't finish this video. Please try again a little later."
FRIENDLY_FAILED = "We couldn't finish this video this time. Our team has been notified. Please try again a little later."
_BUSY_WORDS = ("quota", "rate", "429", "busy", "took longer than", "capacity", "exhausted", "too slow", "time limit", "timed out", "overloaded", "unavailable", "503")


def friendly_error(raw: str | None) -> str | None:
    """What the USER sees for a failed video: a calm notice, never raw errors or numbers. The admin sees the full text (job detail)."""
    if not raw:
        return None
    low = raw.lower()
    if "no fallback voice on this plan" in low:   # pipeline.PlanVoiceFailed: always the calm "couldn't finish" notice
        return FRIENDLY_FAILED
    if "user's gemini key" in low:   # Free plan, the user's own key (user_keys.KeyFailed): say what to do
        import user_keys
        if "missing" in low:
            return user_keys.KEY_GONE
        if "not valid" in low:
            return user_keys.KEY_FAILED
        return user_keys.KEY_USED_UP
    return FRIENDLY_BUSY if any(w in low for w in _BUSY_WORDS) else FRIENDLY_FAILED


_eta_history = {"at": 0.0, "rows": []}


def _time_left(job: Job) -> dict:
    """Rough time left for a running video (`eta.py`): {"eta_seconds", "eta_over"} or nothing when it cannot be said yet."""
    now = time.time()
    if now - _eta_history["at"] > 30:   # recent finished videos, re-read at most every 30 s (this view is polled every 1.5 s)
        with Session() as s:
            done = s.execute(select(Job).where(Job.status == "done").order_by(Job.finished_at.desc()).limit(30)).scalars().all()
        _eta_history.update(at=now, rows=[
            {"kind": eta.kind_of(j.params or {}), "seconds": credits.video_seconds(j),
             "run_seconds": (j.data or {}).get("run_seconds"), "started_at": (j.data or {}).get("started_at"),
             "stages": (j.data or {}).get("stages")} for j in done])
    data = job.data or {}
    try:
        est = eta.estimate(job.params or {}, credits.video_seconds(job), data.get("started_at"),
                           job.progress or 0, data.get("stages"), _eta_history["rows"], now)
    except Exception:   # an estimate must never break the job view
        est = None
    return {"eta_seconds": est["eta_seconds"], "eta_over": est["over"]} if est else {}


_ADMIN_ONLY = ("result", "started_at", "run_seconds", "error_detail", "log", "stages", "failed_stage", "usage", "device_render")


def _job_view(job: Job) -> dict:
    created = job.created_at if (job.created_at is None or job.created_at.tzinfo) else job.created_at.replace(tzinfo=timezone.utc)
    view = {"id": job.id, "status": job.status, "stage": job.stage, "progress": job.progress,
            "title": nice_title((job.params or {}).get("filename") or "", created),
            "error": friendly_error(job.error) if job.status == "error" else job.error,
            **{k: v for k, v in (job.data or {}).items() if k not in _ADMIN_ONLY}}
    if job.status == "queued":
        view.update(_queue_info(job))
    elif job.status == "running":
        view.update(_time_left(job))
    view["review_wanted"] = reviews.wanted(job)   # the app then offers the optional star rating under the result
    result = (job.data or {}).get("result")
    if result:
        result = dict(result)
        if result.get("device_plan"):   # made on the user's phone: the picture does not exist on the server, only the sound + plan
            have_audio = bool(result.get("audio_file")) and storage.output_exists(result["audio_file"])
            have_video = bool(result.get("video_file")) and storage.output_exists(result["video_file"])   # the copy the device uploaded
            if have_audio:
                result["audio_url"] = _file_url(result["audio_file"], False)
            if have_video:
                result["video_url"] = _file_url(result["video_file"], False)
                result["download_url"] = _file_url(result["video_file"], True)
            if have_audio or have_video:
                result["subtitle_url"] = _file_url(result["subtitle_file"], True)
            else:
                result["expired"] = True
        elif result.get("video_file") and storage.output_exists(result["video_file"]):
            result["video_url"] = _file_url(result["video_file"], False)
            result["download_url"] = _file_url(result["video_file"], True)
            result["subtitle_url"] = _file_url(result["subtitle_file"], True)
        else:
            result["expired"] = True  # files are deleted after the retention window (admin setting)
        view["result"] = result
    return view


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        job = s.get(Job, job_id)
    if job is None or not owns(job, user):
        raise HTTPException(status_code=404, detail="Unknown job")
    return _job_view(job)


def _history_row(job: Job) -> dict:
    params, data = job.params or {}, job.data or {}
    result = data.get("result") or {}
    project = result.get("project") or {}
    video_ok = bool(result.get("video_file")) and storage.output_exists(result["video_file"])
    finished = job.finished_at or job.created_at
    finished = finished if finished.tzinfo else finished.replace(tzinfo=timezone.utc)
    kind = "edit" if params.get("edit") else ("subtitles" if params.get("output") == "subtitles" else params.get("mode", "recap"))
    created = job.created_at if job.created_at.tzinfo else job.created_at.replace(tzinfo=timezone.utc)
    return {"id": job.id, "status": job.status, "title": nice_title(params.get("filename") or "", created), "kind": kind, "aspect": params.get("aspect", "original"),
            "minutes": round(float(project.get("source_duration") or (job.charged_seconds or 0)) / 60, 1),
            "created_at": (job.created_at if job.created_at.tzinfo else job.created_at.replace(tzinfo=timezone.utc)).isoformat(), "video_available": video_ok,
            "can_edit": bool(video_ok and project and storage.source_exists(job.input_key)),
            # made on the user's device: the video may (also) be in that browser's storage; "editable" does not need the server copy
            "device": bool(result.get("device_plan")), "editable": bool(project and storage.source_exists(job.input_key)),
            "expires_at": (finished + timedelta(days=runtime_settings.keep_result_days())).isoformat() if video_ok else None,
            "error": friendly_error(job.error) if job.status == "error" else None}


@app.get("/api/jobs")
def my_videos(page: int = 1, per_page: int = 20, user: User = Depends(auth.current_user)):
    """The user's own video history: kept as a list for ever (small); the video file itself only for the keeping time."""
    per_page, page = min(max(per_page, 1), 50), max(page, 1)
    with Session() as s:
        jobs = s.execute(select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(1000)).scalars().all()
    jobs = [j for j in jobs if not (j.data or {}).get("user_deleted") and j.status != "cancelled"]   # a cancelled video has nothing to show
    jobs = [j for j in jobs if owns(j, user)]   # trial (shared) login: this device's videos only
    # A device video the phone never drew is finished by the server as a free copy (rerender `fallback`): the list shows ONE row, the
    # original, which opens the copy (owner, 2026-12-08: "Get my video" stayed after the copy was done and would start another render).
    copies = {}
    for j in jobs:
        src = (j.params or {}).get("fallback_source")
        if src and src not in copies:   # newest first
            copies[src] = j
    jobs = [j for j in jobs if not ((j.params or {}).get("fallback_source") in {x.id for x in jobs})]
    items = []
    for j in jobs[(page - 1) * per_page: page * per_page]:
        row = _history_row(j)
        copy = copies.get(j.id)
        if copy is not None:
            c = _history_row(copy)
            row.update(finished_by=copy.id, finished_status=copy.status, video_available=c["video_available"] or row["video_available"],
                       can_edit=c["can_edit"], expires_at=c["expires_at"] or row["expires_at"])
        items.append(row)
    return {"total": len(jobs), "page": page, "per_page": per_page,
            "keep_result_days": runtime_settings.keep_result_days(), "keep_source_days": runtime_settings.keep_source_days(),
            "items": items}


@app.delete("/api/jobs/{job_id}")
def delete_my_video(job_id: str, user: User = Depends(auth.current_user)):
    """Remove a video from the user's history and delete its files now (saves storage). The minutes it used stay counted."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
        if job.status in ("queued", "running"):
            raise HTTPException(status_code=409, detail="This video is still processing. Cancel it first.")
        result = (job.data or {}).get("result") or {}
        for key in (result.get("video_file"), result.get("audio_file"), result.get("subtitle_file")):
            if key:
                storage.delete_output(key)
        data = {**(job.data or {}), "user_deleted": True}
        data.pop("result", None)   # also drops the stored script (private text)
        job.data = data
        shared = s.execute(select(Job).where(Job.input_key == job.input_key, Job.id != job.id)).scalars().all()
        if not any(not (j.data or {}).get("user_deleted") for j in shared):   # edits share the source: delete it with the last one
            storage.delete_source(job.input_key)
            if job.logo_key:
                storage.delete_source(job.logo_key)
        s.commit()
    return {"deleted": True}


SOURCE_KINDS = {"source": "input_key", "logo": "logo_key"}
_SOURCE_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
                 ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


def source_file_url(job: Job, kind: str) -> str | None:
    """A signed, expiring link to a job's stored UPLOAD (kind "source") or logo, for the admin's Video details (a <video> cannot send the login).
    Only the admin job detail hands these out. None when the file is gone (keeping time over, deleted by the user)."""
    key = getattr(job, SOURCE_KINDS[kind], None)
    if not storage.source_exists(key):
        return None
    if storage.BACKEND == "s3":
        return storage.presigned_url(key)
    exp, sig = auth.sign_file(f"src-{job.id}-{kind}", SIGNED_URL_SECONDS)
    return f"/api/source-files/{job.id}/{kind}?exp={exp}&sig={sig}"


@app.get("/api/source-files/{job_id}/{kind}")
def get_source_file(request: Request, job_id: str, kind: str, exp: int, sig: str):
    if kind not in SOURCE_KINDS or not auth.check_signature(f"src-{job_id}-{kind}", exp, sig):
        raise HTTPException(status_code=403, detail="Link expired. Reload the page to get a new one.")
    with Session() as s:
        job = s.get(Job, job_id)
        key = getattr(job, SOURCE_KINDS[kind], None) if job else None
    if not key or not os.path.isfile(key):
        raise HTTPException(status_code=404, detail="File not found: it was removed after the keeping time.")
    media_type = _SOURCE_TYPES.get(os.path.splitext(key)[1].lower(), "application/octet-stream")
    return ranged.file_response(request, key, media_type, None)


@app.get("/api/files/{filename}")
def get_file(request: Request, filename: str, exp: int, sig: str, dl: int = 0):
    name = os.path.basename(filename)
    if not auth.check_signature(name, exp, sig):
        raise HTTPException(status_code=403, detail="Link expired. Reload the page to get a new one.")
    path = os.path.join(OUTPUT_DIR, name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found: this video was removed after the keeping time.")
    media_type = {".srt": "application/x-subrip", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                  ".webp": "image/webp"}.get(os.path.splitext(name)[1].lower(), "video/mp4")
    return ranged.file_response(request, path, media_type, name if dl else None)   # ranges: the player must be able to jump around


def premium_busy(seconds: float | None = None) -> bool:
    """True only when the high-quality (Gemini) voice could NOT take a video of this length right now: no Gemini model has enough
    free voice requests left today (counting videos already queued / running). Same rule as the upload's admission check
    (capacity.decide), so the app greys out "High quality" exactly when an upload with it would be refused. Unknown length = 1 minute."""
    secs = min(max(float(seconds or 60), 1.0), MAX_VIDEO_MINUTES * 60)
    need = capacity.est_requests(secs, "dub")
    if voxcpm_tts.enabled():
        return False   # recap High quality is voiced on the GPU (no daily request limit); full movies fall back to the upload's own check
    try:
        return need > 0 and capacity.tts_pool.admit(need, "premium") is None
    except Exception:
        return False   # never block the choice because the check itself failed: the upload's own check still applies


@app.get("/api/queue")
def queue_status(seconds: float | None = None, user: User = Depends(auth.current_user)):
    """Would a video started now have to wait? The app then offers to render the picture on the user's phone instead."""
    with Session() as s:
        running = s.execute(select(func.count()).select_from(Job).where(Job.status == "running")).scalar_one()
        queued = s.execute(select(func.count()).select_from(Job).where(Job.status == "queued")).scalar_one()
        recent = s.execute(select(Job.data).where(Job.status == "done").order_by(Job.finished_at.desc()).limit(20)).scalars().all()
    runs = [d["run_seconds"] for d in recent if d and d.get("run_seconds")]
    avg = sum(runs) / len(runs) if runs else DEFAULT_JOB_SECONDS
    waiting = max(queued + running - WORKERS + 1, 0)
    wait = int(waiting * avg / WORKERS)
    return {"busy": wait >= 60, "wait_seconds": wait, "queued": queued, "running": running,
            "maintenance": bool(runtime_settings.maintenance()),
            "upload_pause": bool(runtime_settings.upload_pause()),   # the Create page shows an "Under maintenance" notice and Generate is off   # the Create page then shows "Under maintenance" instead of the form
            "premium_busy": premium_busy(seconds)}   # High quality voice full for a video this long: the app disables that choice


class DeviceLog(BaseModel):
    ok: bool
    seconds: float | None = None
    speed: float | None = None
    error: str | None = Field(None, max_length=400)
    fell_back: bool = False
    info: dict | None = None             # small device facts: cores, memory hint, test fps, user agent


@app.post("/api/jobs/{job_id}/device-log")
def device_log(job_id: str, body: DeviceLog, user: User = Depends(auth.current_user)):
    """How the on-device render went (to measure the success rate per device before making it the default)."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
        data = dict(job.data or {})
        info = {k: (str(v)[:200] if not isinstance(v, (int, float, bool)) else v) for k, v in (body.info or {}).items()}
        data["device_render"] = {**body.model_dump(exclude={"info"}), "info": info, "at": time.time()}
        job.data = data
        s.commit()
    print(f"[job {job_id}] device render {'OK' if body.ok else 'FAILED'}: {body.seconds}s speed {body.speed} {body.error or ''} {info}", flush=True)
    return {"ok": True}


class ClientError(BaseModel):
    job_id: str | None = Field(None, max_length=40)
    shown: str = Field(max_length=400)                 # the notice the user saw (English text, before translation)
    cause: str | None = Field(None, max_length=300)    # the real reason the app had (network error, HTTP status, message)
    status: int | None = None
    where: str | None = Field(None, max_length=40)     # which step: upload, follow, fallback, open, edit, device


CLIENT_ERRORS_KEEP = 10
_client_error_alerted: dict[int, float] = {}   # user id -> last owner alert (at most one per user per 10 minutes)


def _notify_admins_of_client_error(user_email: str, job_id: str | None, shown: str, cause: str, job_status: str | None):
    """The owner hears about it: admin Overview alert (+ chat webhook, once an hour) and a push to admin accounts' phones."""
    tail = f" (video {job_id}, status on the server: {job_status})" if job_id else ""
    alerts.raise_alert("client_error", f"{user_email} was shown an error{tail}: {shown[:120]} | cause: {cause[:120]}")
    try:
        import push
        with Session() as s:
            admin_ids = list(s.execute(select(User.id).where(User.is_admin.is_(True))).scalars())
        title = "A user saw an error" + (" (video is DONE on the server)" if job_status == "done" else "")
        for aid in admin_ids:
            push.notify_user(aid, title, f"{user_email}: {shown[:80]}", {})
    except Exception as exc:   # never break the app's report
        print(f"[client-error] admin push failed: {str(exc)[:150]}", flush=True)


@app.post("/api/client-errors")
def client_error(body: ClientError, user: User = Depends(auth.current_user)):
    """The app tells the server every error notice it SHOWED the user (2026-12-13: the phone said "could not complete" while the server
    finished the video, and the admin only saw "Done"). Kept on the job (newest 10) for admin Video details; the owner is alerted."""
    job_status = None
    first = True
    if body.job_id:
        with Session() as s:
            job = s.get(Job, body.job_id)
            if job is None or not owns(job, user):
                raise HTTPException(status_code=404, detail="Unknown job")
            data = dict(job.data or {})
            errs = list(data.get("client_errors") or [])
            first = not errs
            errs.append({"at": time.time(), "shown": body.shown, "cause": (body.cause or "")[:300], "status": body.status,
                         "where": body.where or "", "job_status": job.status})
            data["client_errors"] = errs[-CLIENT_ERRORS_KEEP:]
            job.data = data
            job_status = job.status
            s.commit()
    print(f"[client-error] user {user.id} job {body.job_id} ({job_status}) where={body.where} shown={body.shown[:100]!r} cause={(body.cause or '')[:150]!r}", flush=True)
    now = time.time()
    if first and now - _client_error_alerted.get(user.id, 0) > 600:   # one alert per video, at most one per user per 10 min
        _client_error_alerted[user.id] = now
        threading.Thread(target=_notify_admins_of_client_error, args=(user.email, body.job_id, body.shown, body.cause or "", job_status),
                         daemon=True).start()
    return {"ok": True}


@app.get("/api/jobs/{job_id}/source-link")
def source_link(job_id: str, user: User = Depends(auth.current_user)):
    """A short-lived link to the user's OWN upload, so a phone that lost the original file can draw the video again (free; Library
    "Make it on my phone")."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
    url = source_file_url(job, "source")
    if not url:
        raise HTTPException(status_code=410, detail="The source video was removed after its keeping time. Upload it again.")
    return {"url": url, "logo_url": source_file_url(job, "logo") if job.logo_key else None}


DEVICE_VIDEO_MAX_MB = int(os.getenv("DEVICE_VIDEO_MAX_MB", "600"))


@app.post("/api/jobs/{job_id}/device-video")
def device_video(job_id: str, video: UploadFile = File(...), user: User = Depends(auth.current_user)):
    """The finished video of a device render, uploaded by the device that drew it, so "My videos" can open it from any device
    for the keeping time. Accepted only for the user's own finished device-render job, and only when it really is a video of
    about the planned length (it is served back to that user only)."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
        plan = ((job.data or {}).get("result") or {}).get("device_plan")
        if job.status != "done" or not plan:
            raise HTTPException(status_code=409, detail="This video was not made on a device.")
    path = save_upload(video, OUTPUT_DIR, DEVICE_VIDEO_MAX_MB)
    final = os.path.join(OUTPUT_DIR, f"recap_output_{job_id}.mp4")
    try:
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name:format=duration",
                                "-of", "json", path], capture_output=True, text=True, timeout=60)
        info = json.loads(probe.stdout or "{}")
        codec = ((info.get("streams") or [{}])[0]).get("codec_name")
        seconds = float((info.get("format") or {}).get("duration") or 0)
        want = float(plan.get("duration") or 0)
        if codec != "h264" or seconds <= 0 or abs(seconds - want) > max(3.0, 0.03 * want):
            raise HTTPException(status_code=400, detail="This file is not the finished video.")
        os.replace(path, final)
    except HTTPException:
        storage.delete_local(path)
        raise
    except Exception:
        storage.delete_local(path)
        raise HTTPException(status_code=400, detail="This file is not the finished video.")
    key = storage.put_output(final)
    with Session() as s:
        job = s.get(Job, job_id)
        data = dict(job.data or {})
        if data.get("user_deleted") or not data.get("result"):   # deleted while the upload was running
            storage.delete_output(key)
            raise HTTPException(status_code=404, detail="Unknown job")
        data["result"] = {**data["result"], "video_file": key}
        job.data = data
        s.commit()
    print(f"[job {job_id}] device-made video stored on the server ({seconds:.0f}s)", flush=True)
    return {"ok": True}


# ---------- editor: re-render a finished job with edited lines ----------

class EditLine(BaseModel):
    id: int | None = None                            # id of the project line this edit comes from (None = new line)
    speaker: str | None = Field(None, max_length=8)   # full mode: which character speaks (None = same as before / previous line)
    start: float = Field(ge=0)                       # source-video time where this line's scene begins
    text: str = Field(max_length=800)
    source_text: str = Field("", max_length=2000)
    tempo: float | None = Field(None, ge=0.7, le=1.6)  # fixed voice speed for this line (None = automatic)


class CaptionStyle(BaseModel):
    """Subtitle look chosen in the editor; every field optional (missing = the default look). Checked again by recap_engine.caption_style."""
    font: str | None = Field(default=None, max_length=20)
    size: float | None = Field(default=None, ge=0.6, le=1.8)            # x the automatic size
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    outline: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6})?$")   # "" = no outline
    bg: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    bg_opacity: float | None = Field(default=None, ge=0.0, le=1.0)      # 0 = no box
    position: str | None = Field(default=None, max_length=10)           # auto | bottom | middle | top | custom
    y: float | None = Field(default=None, ge=0.0, le=1.0)               # custom: height of the subtitle's middle (0 = top of the frame)


class RerenderBody(BaseModel):
    segments: list[EditLine] = Field(min_length=1, max_length=600)
    voice_type: str | None = None
    speaker_voices: dict[str, str] | None = None     # full mode: new voice per character
    # "finishing" settings, chosen after the first result: None = keep what the job had
    blur_subtitles: bool | None = None
    enable_subtitles: bool | None = None
    remove_watermark: bool | None = None
    enable_flip: bool | None = None
    device_render: bool | None = None                # True: the phone draws the picture again; False: the server renders (fallback)
    bg_volume: float | None = Field(default=None, ge=0.0, le=1.5)   # level of the film's own music/effects under the voice
    caption_style: CaptionStyle | None = None        # subtitle font / size / colours / position; None = keep
    blur_windows: list[list[float]] | None = Field(default=None, max_length=400)   # [[start, end]] SOURCE seconds when the subtitle blur is ON (the editor's blur track); [] = never
    fallback: bool = False                           # the app re-renders on the server because the user's device failed: always free, not counted


def rerender_quote(s, user_id: int, job: Job, project: dict, params: dict | None = None) -> dict:
    """What the next editor re-render of this video costs: the first FREE_RERENDERS are free, then RERENDER_PERCENT % of the video's minutes
    (rounded up, at least 1 minute). Counted per source video; the server fallback of a failed device render is not counted."""
    import math
    rows = s.execute(select(Job).where(Job.user_id == user_id, Job.input_key == job.input_key)).scalars().all()
    used = sum(1 for j in rows if (j.params or {}).get("edit") and not (j.params or {}).get("fallback")
               and (j.status in ("queued", "running", "done") or (j.data or {}).get("started_at")))
    free_total = int(credits.price("free_rerenders"))   # admin -> Credit prices (defaults: 3 free, then 40 %)
    percent = credits.price("rerender_percent")
    free_left = max(0, free_total - used)
    minutes = float(project.get("source_duration") or 0) / 60.0
    rate = credits.rate(params if params is not None else job.params)   # params = the edit (it may switch the voice engine)
    cost_cr = 0 if (free_left > 0 or rate <= 0 or percent <= 0) else max(1, math.ceil(percent / 100.0 * minutes * rate - 1e-9))   # credits
    return {"used": used, "free_total": free_total, "free_left": free_left, "cost_seconds": cost_cr * 60, "cost_credits": cost_cr,
            "cost_minutes": cost_cr, "percent": percent}


@app.get("/api/jobs/{job_id}/edit-price")
def edit_price(job_id: str, user: User = Depends(auth.current_user)):
    """What "Apply changes & re-render" will cost right now (shown on the editor's button)."""
    with Session() as s:
        job = s.get(Job, job_id)
        project = ((job.data or {}).get("result") or {}).get("project") if job and owns(job, user) else None
        if not project:
            raise HTTPException(status_code=404, detail="Unknown job")
        return rerender_quote(s, user.id, job, project)


def _fallback_copy(s, user_id: str, job: Job) -> str | None:
    """The server's free copy of a device video, if it was already started. The fallback is once per video and asking again is safe:
    2026-12-13 iOS cut the app's request while it was in the background, the server had started the copy and finished it, but the app
    said "could not complete". The phone now asks again and gets this copy (never a second one, never an error)."""
    rows = s.execute(select(Job.id, Job.params).where(Job.user_id == user_id, Job.input_key == job.input_key)
                     .order_by(Job.created_at)).all()
    return next((pid for pid, p in rows if (p or {}).get("fallback_source") == job.id), None)


@app.post("/api/jobs/{job_id}/rerender")
def rerender(job_id: str, body: RerenderBody, user: User = Depends(auth.current_user)):
    """New job from a finished one: same source video and settings, edited lines. Unchanged lines reuse their
    cached voice clips, so only edited lines cost a TTS request."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or not owns(job, user):
            raise HTTPException(status_code=404, detail="Unknown job")
        if body.fallback and (copy_id := _fallback_copy(s, user.id, job)):
            return {"job_id": copy_id}   # asked again (the first answer was lost): the copy already made, before any other check
    if runtime_settings.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
    with Session() as s:
        if active_jobs(s, user.id) >= MAX_ACTIVE_JOBS_PER_USER:
            raise HTTPException(status_code=429, detail="You already have videos processing. Wait for one to finish.")
    project = ((job.data or {}).get("result") or {}).get("project")
    if (job.params or {}).get("output", "dub") == "dub":
        _refuse_if_voice_limit()
    if job.status != "done" or not project:
        raise HTTPException(status_code=400, detail="This video can't be edited (finish it first, or it was made before the editor existed).")
    plans.check_edit(user, plans.project_kind(job.params or {}, project.get("tts_model")))   # free: no edits; the video's voice must be in the plan
    if storage.BACKEND == "local" and not os.path.isfile(job.input_key):
        raise HTTPException(status_code=410, detail="The source video was removed after its keeping time, so it can't be edited any more. Upload it again.")
    storage.touch(job.input_key)   # editing counts as using it: the keeping time starts again
    voice = body.voice_type or project["voice"]
    gpu_project = voxcpm_tts.is_vox(project.get("tts_model"))   # a GPU-voiced video keeps narrator voices (Voice set B / recap narrator)
    if voxcpm_tts.is_narrator(voice) and not gpu_project:
        voice = voxcpm_tts.fallback_voice(voice)
    if voxcpm_tts.is_clone(voice):   # the user's own voice: only on a GPU recap video, only a voice of this user that is ready
        if not gpu_project or (job.params or {}).get("mode") == "full":
            raise HTTPException(status_code=400, detail="This voice is not available for this video.")
        voice_clones.usable(user, voice)
    import nara_tts
    import standard_voices
    if nara_tts.is_nara_voice(voice) and ((job.params or {}).get("voice_quality") != "standard" or not nara_tts.enabled()):
        raise HTTPException(status_code=400, detail="This voice is not available for this video.")
    if tts_provider() == "gemini" and voice != "su" and voice not in VOICE_NAMES and not voxcpm_tts.is_narrator(voice) \
            and not nara_tts.is_nara_voice(voice) and not voxcpm_tts.is_clone(voice):
        raise HTTPException(status_code=400, detail=f"Unknown voice: {voice}")
    limit = float(project["source_duration"])
    lines = sorted((l for l in body.segments if l.text.strip()), key=lambda l: l.start)
    if not lines or lines[-1].start > limit:
        raise HTTPException(status_code=400, detail="Line times must be inside the video.")
    if body.fallback:
        result = (job.data or {}).get("result") or {}
        expected = [EditLine(id=g.get("id"), start=g["start"], text=g["text"],
                             source_text=g.get("source_text") or "", tempo=g.get("tempo") or None,
                             speaker=g.get("speaker") or None).model_dump() for g in project["segments"]]
        unchanged = [line.model_dump() for line in body.segments] == expected
        overrides = (body.voice_type, body.speaker_voices, body.blur_subtitles, body.enable_subtitles,
                     body.remove_watermark, body.enable_flip, body.bg_volume, body.caption_style, body.blur_windows)
        if not result.get("device_plan") or body.device_render is not False or not unchanged or any(v is not None for v in overrides):
            raise HTTPException(status_code=400, detail="A free fallback is only available for an unchanged device-rendered video.")
    params = dict(job.params or {})
    params["plan"] = plans.plan_of(user)   # the plan NOW decides e.g. whether a GPU failure may fall back (pipeline)
    if user_keys.in_use(user):   # the edit runs on the user's own key only while the Free plan is active; otherwise on ours, with credits
        params["user_key"] = True
    else:
        params.pop("user_key", None)
    params.pop("user_key_requests", None)
    for k in ("free_seconds", "free_device_row", "free_ip", "trimmed_reason"):   # trial_device stays: the edit belongs to the same device
        params.pop(k, None)   # an edit charges no free-device seconds (the free plan cannot edit at all)
    params.pop("fallback", None)
    params.pop("fallback_source", None)
    params["voice_type"] = voice
    for key in ("blur_subtitles", "enable_subtitles", "remove_watermark", "enable_flip", "bg_volume", "device_render"):
        if getattr(body, key) is not None:
            params[key] = getattr(body, key)
    if body.caption_style is not None:
        params["caption_style"] = recap_engine.caption_style({**(params.get("caption_style") or {}), **{k: v for k, v in body.caption_style.model_dump().items() if v is not None}})
    params.pop("reserved_model", None); params.pop("reserved_requests", None)   # the first run's voice reservation is not this job's
    params["bg_source_job"] = params.get("bg_source_job") or job_id   # re-renders reuse this video's separated background
    old = {sg["id"]: sg for sg in project["segments"]}
    speakers = {k: dict(v) for k, v in (project.get("speakers") or {}).items()}
    std_project = params.get("voice_quality") == "standard" and not gpu_project
    for sid, v in (body.speaker_voices or {}).items():
        if sid not in speakers:
            continue
        if gpu_project:
            ok_voice = voxcpm_tts.is_gpu_voice(v)
        elif str(v).startswith(nara_tts.PREFIX):   # Nara voices only on a Standard video, and only while the server has them
            ok_voice = std_project and nara_tts.is_nara_voice(v) and standard_voices.usable(v)
        else:
            ok_voice = looks.valid(v)
        if not ok_voice:
            if str(v).startswith(nara_tts.PREFIX):   # a Nara voice that cannot be used here: say so (never voice it with something else)
                raise HTTPException(status_code=400, detail="This voice is not available for this video.")
            continue   # as before: a voice that does not fit this video is ignored (e.g. a Gemini name on a GPU video)
        speakers[sid]["voice"] = v
    engine = _edit_engine(project.get("tts_model"), voice, params)
    if std_project and speakers:   # a full movie: every character's voice must be of ONE engine (never Nara and Azure in one video)
        kinds = {standard_voices.engine_of(sp.get("voice")) for sp in speakers.values()}
        if len(kinds) > 1:
            raise HTTPException(status_code=400, detail="One video uses one kind of voice: choose all voices from Hla Hla, Nwe Nwe, Zayar, "
                                                        "Kaung, or all from Moe Moe, Ko Ko.")
        engine = _edit_engine(project.get("tts_model"), next(iter(speakers.values())).get("voice") or voice, params)
    edit_lines = []
    for l in lines:
        d = l.model_dump()
        src = old.get(l.id) if l.id is not None else None
        if src:   # carry what the editor doesn't send: character, emotion, delivery style (a changed text keeps the same style)
            d["speaker"] = d.get("speaker") or src.get("speaker")
            d["emotion"], d["style"] = src.get("emotion"), src.get("style")
        edit_lines.append(d)
    fx = dict(project["fx"])
    if body.blur_windows is not None:   # the blur track of the editor: the band stays where it was found, only WHEN it is blurred changes
        top = float(project.get("source_duration") or 0) + 1.0
        wins = sorted((max(0.0, a), min(b, top)) for a, b in (w[:2] for w in body.blur_windows if len(w) >= 2) if b > a and a < top)
        merged: list[list[float]] = []
        for a, b in wins:
            if merged and a <= merged[-1][1] + 0.05:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([round(a, 2), round(b, 2)])
        fx["subtitle_windows"] = [[round(a, 2), round(b, 2)] for a, b in merged]
    if params.get("long_id"):   # an edit of one part of a Long video is its own video (the joined film is not changed)
        params["long_part_of"] = params.pop("long_id")
        params.pop("long_index", None)
    params["edit"] = {"segments": edit_lines, "speakers": speakers or None, "fx": fx,
                      "source_language": project.get("source_language"),
                      "cuts": project.get("cuts", []), "voice_model": project.get("voice_model"),
                      "tts_model": engine}
    new_id = uuid.uuid4().hex[:12]
    if body.fallback:
        params["fallback"] = True
        params["fallback_source"] = job_id
    with admission_session() as s:
        if body.fallback and (copy_id := _fallback_copy(s, user.id, job)):
            return {"job_id": copy_id}   # two requests at the same moment: the second gets the first one's copy
        if active_jobs(s, user.id) >= MAX_ACTIVE_JOBS_PER_USER:
            raise HTTPException(status_code=429, detail="You already have videos processing. Wait for one to finish.")
        user = s.get(User, user.id)
        cost = 0.0 if body.fallback else float(rerender_quote(s, user.id, job, project, params)["cost_seconds"])
        charged = credit_part = 0.0
        if cost > 0:   # after the free re-renders: allowance first, then bought minutes (same order as a new video)
            used, month_used = used_seconds_today(s, user.id), used_seconds_month(s, user.id)
            daily_min, monthly_min = plans.allowance_minutes(user)
            free = max(0.0, min(daily_min * 60 - used, monthly_min * 60 - month_used))
            credit_part = max(0.0, cost - free)
            charged = cost - credit_part
            if credit_part > 0:
                taken = s.execute(update(User).where(User.id == user.id, User.credit_seconds >= credit_part - 1e-6)
                                  .values(**plan_credits.take_values(credit_part))).rowcount
                if not taken:
                    raise HTTPException(status_code=402, detail="Your available credits are not enough for this edit. Please top up credits to make it.")
        params["video_seconds"] = round(float(project.get("source_duration") or 0), 2)   # the real length (the charge is in credits)
        s.add(Job(id=new_id, user_id=user.id, status="queued", params=params, data={},
                  input_key=job.input_key, logo_key=job.logo_key, charged_seconds=charged, credit_seconds=credit_part))
    if voxcpm_tts.is_vox(project.get("tts_model")):
        voxcpm_tts.wake()   # changed lines are voiced on the GPU: start a worker now
    jobs_queue.enqueue(new_id)
    return {"job_id": new_id}


def _edit_engine(tts_model: str | None, voice: str, params: dict) -> str | None:
    """The engine an edit is voiced with. A Standard video may switch between Azure and Nara in the editor (the WHOLE video changes
    voice then, never part of it): the cache key follows the new engine so no clip of the other engine is reused."""
    import azure_tts
    import nara_tts
    if params.get("voice_quality") != "standard" or voxcpm_tts.is_vox(tts_model):
        return tts_model
    if nara_tts.is_nara_voice(voice):
        return nara_tts.MODEL
    return azure_tts.MODEL if nara_tts.is_nara(tts_model) else tts_model


class PreviewBody(BaseModel):
    id: int | None = None                  # project line (its emotion direction is used, so Apply reuses the clip)
    text: str = Field(max_length=800)
    voice: str = Field(max_length=40)      # voice name to hear it in (e.g. the voice of the character you picked)


@app.post("/api/jobs/{job_id}/preview-line")
def preview_line(job_id: str, body: PreviewBody, user: User = Depends(auth.current_user)):
    """Hear ONE line in a chosen voice before pressing Apply: one TTS request, cached for the render. The per-minute limit is kept in the
    database (PreviewRequest), so it is shared by all API processes."""
    import nara_tts
    if not looks.valid(body.voice) and not (nara_tts.is_nara_voice(body.voice) and nara_tts.enabled()) \
            and not voxcpm_tts.is_clone(body.voice):
        raise HTTPException(status_code=400, detail=f"Unknown voice: {body.voice}")
    if voxcpm_tts.is_clone(body.voice):
        voice_clones.usable(user, body.voice)
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="This line has no text.")
    with admission_session() as s:
        job = s.get(Job, job_id)
        project = ((job.data or {}).get("result") or {}).get("project") if job and owns(job, user) else None
        if not project:
            raise HTTPException(status_code=404, detail="Unknown job")
        kind = plans.project_kind(job.params or {}, project.get("tts_model"))
        plans.check_edit(user, kind)   # free: no previews; the video's voice must be in the plan
        if kind == "gpu" and plans.plan_of(user) != "pro" and not voxcpm_tts.is_gpu_voice(body.voice):
            raise HTTPException(status_code=403, detail=plans.NEEDS_PRO)   # a Plus GPU video: only GPU voices (a Gemini voice would be Pro)
        cutoff = utcnow() - timedelta(seconds=60)
        s.execute(delete(PreviewRequest).where(PreviewRequest.created_at < cutoff))
        count = s.execute(select(func.count()).select_from(PreviewRequest).where(PreviewRequest.user_id == user.id)).scalar_one()
        if count >= 12:
            raise HTTPException(status_code=429, detail="Too many previews. Wait a moment.")
        s.add(PreviewRequest(user_id=user.id))
    _refuse_if_voice_limit()
    src = next((sg for sg in project["segments"] if sg["id"] == body.id), None) if body.id is not None else None
    import pipeline
    try:
        path = pipeline.preview_line(body.text.strip(), body.voice, (src or {}).get("style"), project.get("voice_model") or {},
                                     _edit_engine(project.get("tts_model"), body.voice, job.params or {}), (job.params or {}).get("voice_quality"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice preview failed: {str(exc)[:160]}")
    return FileResponse(path, media_type="audio/wav")


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(auth.current_user)):
    """Stop a queued or running job. The worker notices at its next step and quits. Minutes come back only if the video had not
    started yet (db.keeps_minutes)."""
    from db import update_job
    with Session() as s:
        job = s.get(Job, job_id)
    if job is None or not owns(job, user):
        raise HTTPException(status_code=404, detail="Unknown job")
    if job.status in ("queued", "running"):
        update_job(job_id, status="cancelled", stage="Cancelled")
    return {"status": "cancelled" if job.status in ("queued", "running") else job.status}
