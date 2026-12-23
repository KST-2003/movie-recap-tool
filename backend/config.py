"""Shared settings (read from the environment / backend/.env)."""
import os

from dotenv import load_dotenv

load_dotenv()

DATA_DIR = os.getenv("DATA_DIR", "data")
UPLOAD_DIR = os.path.join(os.getenv("UPLOAD_DIR", "uploads"))
LOGOS_DIR = os.path.join(UPLOAD_DIR, "logos")
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "outputs")
for _d in (DATA_DIR, UPLOAD_DIR, LOGOS_DIR, OUTPUT_DIR):
    os.makedirs(_d, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR}/app.db")
REDIS_URL = os.getenv("REDIS_URL", "")
QUEUE_MODE = os.getenv("QUEUE_MODE", "rq" if REDIS_URL else "inline")  # inline = in-process threads (dev)

# Accounts and limits
ALLOW_SIGNUP = os.getenv("ALLOW_SIGNUP", "false").lower() == "true"   # accounts are made by the admin; true only for open sign-up
FREE_SIGNUP = os.getenv("FREE_SIGNUP", "true").lower() == "true"   # "Create account" on the login page: a Free-plan account on the user's own Gemini key (owner, 2026-12-03)
DEFAULT_DAILY_MINUTES = int(os.getenv("DEFAULT_DAILY_MINUTES", "100"))   # per user, per UTC day
DEFAULT_MONTHLY_MINUTES = int(os.getenv("DEFAULT_MONTHLY_MINUTES", "2000"))   # per user, per UTC calendar month
FULL_MODE_MAX_SPEEDUP = float(os.getenv("FULL_MODE_MAX_SPEEDUP", "1.3"))   # full movie dialogue: voice at most 1.3x faster (owner 2026-12-01)
NARA_MAX_SPEEDUP = float(os.getenv("NARA_MAX_SPEEDUP", "1.15"))          # Nara voice: at most 1.15x (owner 2026-12-23: faster swallows syllables)
NARA_MIN_VIDEO_SPEED = float(os.getenv("NARA_MIN_VIDEO_SPEED", "0.9"))    # ...then the picture slows to 0.9x at most; longer lines are rewritten shorter
RECAP_MAX_SPEEDUP = float(os.getenv("RECAP_MAX_SPEEDUP", "1.4"))           # recap narration: at most 1.4x (owner 2026-12-15; was 1.6)
MAX_VIDEO_MINUTES = float(os.getenv("MAX_VIDEO_MINUTES", "10"))         # per video: a longer upload is cut to its first minutes (main.keep_first_seconds)
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "200"))   # user uploads (owner, 2026-12-03: 200 MB; the app trims / shrinks bigger files first)
LINK_MAX_MB = int(os.getenv("LINK_MAX_MB", "1024"))   # videos the SERVER downloads from a RedNote / YouTube link (not uploaded by the user)
MAX_ACTIVE_JOBS_PER_USER = int(os.getenv("MAX_ACTIVE_JOBS_PER_USER", "2"))
FREE_RERENDERS = int(os.getenv("FREE_RERENDERS", "3"))                   # editor re-renders of ONE video that cost nothing
RERENDER_PERCENT = float(os.getenv("RERENDER_PERCENT", "40"))          # after those: this % of the video's minutes per re-render (rounded up, at least 1 minute)
GLOBAL_DAILY_MINUTES = float(os.getenv("GLOBAL_DAILY_MINUTES", "0"))    # 0 = unlimited; protects the API bill
MAINTENANCE_MODE = os.getenv("MAINTENANCE_MODE", "").lower() in ("1", "true")  # kill switch for new jobs

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001").split(",") if o.strip()]
# Capacitor serves the bundled app from these origins, even when production overrides CORS_ORIGINS.
for _origin in ("https://localhost", "capacitor://localhost"):
    if _origin not in CORS_ORIGINS:
        CORS_ORIGINS.append(_origin)
KEEP_RESULT_DAYS = float(os.getenv("KEEP_RESULT_DAYS", "14"))   # finished videos (+ subtitle files); the admin can change it at runtime
KEEP_SOURCE_DAYS = float(os.getenv("KEEP_SOURCE_DAYS", "14"))    # uploaded source videos, voice clips, work files (needed for editing / re-rendering)
TRUST_PROXY = os.getenv("TRUST_PROXY", "").lower() in ("1", "true")   # behind Nginx: take the visitor IP from X-Forwarded-For
SIGNED_URL_SECONDS = int(os.getenv("SIGNED_URL_SECONDS", "3600"))
# Failed / cancelled videos: minutes are NOT given back once the video has started (owner's rule 2026-11-14: the tokens are paid).
# 1 = the old behaviour (always refunded). A video cancelled while still waiting in line is refunded either way.
# Plans (plans.py): free = Standard voice only, per-DEVICE lifetime seconds; plus = Standard + GPU voices; pro = everything.
FREE_DEVICE_SECONDS = float(os.getenv("FREE_DEVICE_SECONDS", "120"))          # trial account: default video seconds per device (the admin sets it per account)
FREE_IP_SECONDS_PER_DAY = float(os.getenv("FREE_IP_SECONDS_PER_DAY", "600"))  # trial accounts: video seconds per caller IP per UTC day (at least 3 x the per-device time)
PAID_PLAN_DAILY_MINUTES = int(os.getenv("PAID_PLAN_DAILY_MINUTES", "100"))    # Plus / Pro (owner, 2026-12-03): default minutes a day / a month
PAID_PLAN_MONTHLY_MINUTES = int(os.getenv("PAID_PLAN_MONTHLY_MINUTES", "2000"))
FREE_PLAN_DAILY_MINUTES = int(os.getenv("FREE_PLAN_DAILY_MINUTES", "10"))      # Free plan (a normal account): default minutes a day / a month
FREE_PLAN_MONTHLY_MINUTES = int(os.getenv("FREE_PLAN_MONTHLY_MINUTES", "10"))
PLUS_GEMINI_FALLBACK = os.getenv("PLUS_GEMINI_FALLBACK", "0").strip().lower() in ("1", "true", "yes")   # a Plus GPU video may fall back to Gemini
FREE_ACCOUNT_DAILY_MINUTES = int(os.getenv("FREE_ACCOUNT_DAILY_MINUTES", "100000"))     # a trial (shared) login's ACCOUNT limits (the real limit is per device)
FREE_ACCOUNT_MONTHLY_MINUTES = int(os.getenv("FREE_ACCOUNT_MONTHLY_MINUTES", "1000000"))
REFUND_UNFINISHED = os.getenv("REFUND_UNFINISHED", "0").strip().lower() in ("1", "true", "yes")
