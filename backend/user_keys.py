"""Free plan: the user's OWN Gemini API key pays for the video's Gemini text requests (owner, 2026-12-03).

Who: accounts whose plan is Free (stored plan "free", not a trial / shared login, not a paid plan in its grace days, not admins).
They save a key in Profile; it is tested with one tiny request before it is saved, kept ENCRYPTED (Fernet, derived from the app's
SECRET), and never sent back to the browser (only its last 4 characters).

What it pays for: every Gemini text request of that user's videos (transcribe + translate, speaker pass, fit rewrites). The voice of a
Free video is Nara on our CPU, so no voice requests. A video made with the user's key NEVER falls back to our key: the clients in
gemini_tts follow the context variable set here, and text_models tries only USER_KEY_MODELS (free-tier models) with cooldowns kept
per key (a user's empty quota never blocks our own key).

Can it cover the video: Google does not tell us a free key's quota left, so we count the requests we send with it per Pacific day
(Google's reset) in the users table and compare with USER_KEY_DAILY_REQUESTS (500, Flash-Lite's free daily limit). Before a video
starts, its requests are estimated (estimate()); videos of this user still queued / running reserve theirs. When Google answers that
the key's DAILY quota is used up, the key is blocked until the next Pacific midnight. Requests are paced at USER_KEY_RPM per minute
(free keys allow only a few per minute; pacing beats 429s).
"""
import base64
import contextvars
import hashlib
import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update

from db import Job, Session, User, utcnow

DAILY_REQUESTS = max(1, int(os.getenv("USER_KEY_DAILY_REQUESTS", "500")))   # default; admin Settings can change it (limit_for)


def limit_for(user: User) -> int:
    """Requests a day this key may send: our setting (admin Settings), lower when Google named a smaller daily limit for this key."""
    try:
        from admin import settings as S
        ours = max(1, S.user_key_daily_requests())
    except Exception:
        ours = DAILY_REQUESTS
    # Google's "per day" refusal names the limit of ONE model (2026-12-21: "limit: 20, model: gemini-3.8-flash" while the Lite models
    # still had their own requests): it is not the key's limit, so a learned number no longer lowers it (gemini_key_limit is unused).
    return ours


def learned_limit(exc: Exception) -> int | None:
    """Google's "per day" refusal names the limit ("... limit: 20, model: ..."): the real daily limit of this key for that model."""
    import re
    text = str(exc)
    if not re.search(r"per ?_?day", text, re.I):
        return None
    m = re.search(r"limit[\"']?\s*[:=]\s*[\"']?(\d+)", text, re.I)
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def remember_limit(user_id: int, exc: Exception) -> None:
    n = learned_limit(exc)
    if n:
        with Session() as s:
            s.execute(update(User).where(User.id == user_id).values(gemini_key_limit=n))
            s.commit()
RPM = max(1, int(os.getenv("USER_KEY_RPM", "10")))
MODELS = [m.strip() for m in os.getenv("USER_KEY_MODELS", "gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.6-flash").split(",") if m.strip()]
TEST_TIMEOUT_MS = int(os.getenv("USER_KEY_TEST_TIMEOUT_MS", "30000"))
TESTS_PER_USER = (int(os.getenv("USER_KEY_TESTS", "10")), 600)   # key saves / tests per user per 10 minutes
PREFIX = "userkey/"   # usage rows of requests paid with a user's key (priced 0 for us)

# --- texts the user reads (Burmese rules in frontend/src/i18n.jsx) ---
NEED_KEY = "On the Free plan, videos are made with your own Gemini API key. Please add it in Profile first."
KEY_FAILED = "Your Gemini API key did not work the last time it was tested. Please test it again or add a new one in Profile."
KEY_USED_UP = "Your Gemini API key has used today's free requests. Please try again after it resets."
NOT_ENOUGH = "Your Gemini API key does not have enough free requests left today for this video. Please choose a shorter part, or try again after it resets."
NOT_ACTIVATED = "Your Free plan is not active yet. Please contact the admin to activate it, or top up credits to make videos."
ENDED = "Your Free month has ended. Please contact the admin to renew it, or top up credits to make videos."
KEY_LOCKED = "Your Gemini API key is locked. To change or remove it, please ask the admin to allow a key change."
KEY_GONE = "Your Gemini API key was removed or changed while this video was waiting. Please add it in Profile and try again."
BAD_FORMAT = "That does not look like a Gemini API key. Copy the whole key from Google AI Studio."
ERR_INVALID = "Google says this key is not valid. Check that you copied the whole key."
ERR_DENIED = "This key cannot use Gemini. Make sure the Gemini API is enabled for it in Google AI Studio."
ERR_QUOTA = "This key works, but it has used today's free requests. It can be used again after it resets."
ERR_BUSY = "Google is busy for this key right now. Please try again in a minute."
ERR_OTHER = "We could not reach Gemini with this key. Please try again in a minute."
ERR_NO_FREE = "Google gives this key no free requests for the Gemini models we use. Make a new key in Google AI Studio, or check its project there."


TEST_ORDER = [ERR_BUSY, ERR_QUOTA, ERR_OTHER, ERR_NO_FREE, ERR_DENIED]   # which reason a failed key test shows when models differ


class KeyFailed(RuntimeError):
    """The video's own key cannot continue (daily quota used up, key invalid). Never retried with our key."""


# ---------- who needs a key ----------

def activated(user: User | None) -> bool:
    """A Free account the admin activated for this month (500 THB a month, owner 2026-12-04): only then can it add / use its own key."""
    if user is None or not getattr(user, "free_activated_at", None) or not getattr(user, "free_active_until", None):
        return False
    until = user.free_active_until if user.free_active_until.tzinfo else user.free_active_until.replace(tzinfo=timezone.utc)
    return until > datetime.now(timezone.utc)


def ended_at(user: User | None):
    """When this account's last Free month ended: the stored date, or the month's end when it has passed but was not cleaned up yet
    (plans.lapse_free runs on the user's next request). None while active or when never activated."""
    if user is None or activated(user):
        return None
    until = getattr(user, "free_active_until", None)
    if until is not None:
        return until if until.tzinfo else until.replace(tzinfo=timezone.utc)
    end = getattr(user, "free_ended_at", None)
    return (end if end.tzinfo else end.replace(tzinfo=timezone.utc)) if end else None


def not_active_text(user: User | None) -> str:
    return ENDED if ended_at(user) else NOT_ACTIVATED


def in_use(user: User | None) -> bool:
    """This account's videos run on its OWN key now: a Free account that is activated for this month."""
    return needed(user) and activated(user)


def locked(user: User) -> bool:
    """A saved key cannot be changed or removed by the user until the admin allows one change. Only keys that passed their test are ever
    saved, so a saved key stays locked even when a later re-test fails (otherwise "Test key" on a revoked key would unlock it)."""
    return bool(user.gemini_key_enc) and not bool(getattr(user, "gemini_key_editable", False))


def needed(user: User | None) -> bool:
    """A Free account now: the stored plan is Free, or a Plus / Pro plan whose end date passed (owner, 2026-12-05: it too can be activated
    for 500 THB and then uses its own key and its unfrozen plan credits). The key box opens only while activated."""
    if user is None or user.is_admin or user.is_trial:
        return False
    import plans
    return plans.plan_of(user) == "free"


# ---------- storing the key ----------

def _fernet() -> Fernet:
    import auth
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"recat-user-gemini-key:" + auth.SECRET).digest()))


def encrypt(key: str) -> str:
    return _fernet().encrypt(key.encode()).decode()


def decrypt(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None   # SECRET changed: the user has to enter the key again


def clean(key: str | None) -> str | None:
    """Trimmed key, or None when it cannot be an API key (letters, digits, - _ . only, 20-200 characters)."""
    key = (key or "").strip()
    if not (20 <= len(key) <= 200) or not all(c.isalnum() or c in "-_." for c in key):
        return None
    return key


def tag(key: str) -> str:
    """Short, non-reversible name of a key (cooldowns, logs)."""
    return "k" + hashlib.sha256(key.encode()).hexdigest()[:10]


# ---------- the key of the video being made (context variable: copied into the pipeline's worker threads) ----------

_ctx: contextvars.ContextVar[tuple[int, str] | None] = contextvars.ContextVar("user_gemini_key", default=None)


def use(user_id: int, key: str):
    _ctx.set((user_id, key))


def current() -> tuple[int, str] | None:
    return _ctx.get()


def current_key() -> str | None:
    c = _ctx.get()
    return c[1] if c else None


def cool_prefix() -> str:
    c = _ctx.get()
    return tag(c[1]) + ":" if c else ""


# ---------- daily count (Pacific day, like Google) ----------

def today() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def resets_at() -> datetime:
    """Next Pacific midnight, as UTC."""
    pac = ZoneInfo("America/Los_Angeles")
    now = datetime.now(pac)
    nxt = datetime(now.year, now.month, now.day, tzinfo=pac) + timedelta(days=1)
    return nxt.astimezone(ZoneInfo("UTC"))


def used_today(user: User) -> int:
    return int(user.gemini_key_used or 0) if user.gemini_key_day == today() else 0


def blocked(user: User) -> bool:
    return user.gemini_key_blocked_day == today()


def working(user: User) -> bool:
    """A saved key that passed its last test and is not used up today (a Free account whose key fails cannot make anything)."""
    return bool(user.gemini_key_enc) and user.gemini_key_status == "ok" and not blocked(user)


NOKEY_USED_UP = ("Without your own Gemini API key, the Free plan has {d:g} credit a day and {m:g} credits a month, and they are used up. "
                 "Add your key in Profile for {k:g} credits a day, or upgrade your plan.")


def count(user_id: int, n: int = 1) -> None:
    d = today()
    with Session() as s:
        s.execute(update(User).where(User.id == user_id, (User.gemini_key_day.is_(None)) | (User.gemini_key_day != d))
                  .values(gemini_key_day=d, gemini_key_used=0))
        s.execute(update(User).where(User.id == user_id).values(gemini_key_used=User.gemini_key_used + n))
        s.commit()


def mark_blocked(user_id: int) -> None:
    with Session() as s:
        s.execute(update(User).where(User.id == user_id).values(gemini_key_blocked_day=today()))
        s.commit()


def reserved(s, user_id: int, exclude_job: str | None = None) -> int:
    """Requests still reserved by this user's queued / running own-key videos (what they have already sent is in the daily count)."""
    total = 0
    for j in s.execute(select(Job).where(Job.user_id == user_id, Job.status.in_(("queued", "running")))).scalars():
        p = j.params or {}
        if p.get("user_key") and j.id != exclude_job:
            total += int(p.get("user_key_requests") or 0)
    return total


def left(s, user: User) -> int:
    if blocked(user):
        return 0
    return max(0, limit_for(user) - used_today(user) - reserved(s, user.id))


def estimate(seconds: float, mode: str | None = None) -> int:
    """Gemini text requests one video sends: transcription parts (75 s each), pre-fit + 2 fit rounds (~20 lines per request, a line
    every ~3 s), the whole-film speaker pass and merge (full movie), +30% for retries and refused parts that are split."""
    seconds = max(1.0, float(seconds))
    chunks = math.ceil(seconds / 75.0)
    batches = math.ceil(seconds / 3.0 / 20.0)
    n = chunks + 3 * batches + (3 if mode == "full" else 0)
    return int(math.ceil(n * 1.3)) + 2


def check_admission(s, user: User, seconds: float, mode: str | None) -> int:
    """Raise 402 (user text) unless the key is saved, works and has enough requests left today; returns the video's estimate."""
    from fastapi import HTTPException
    if not activated(user):
        raise HTTPException(status_code=402, detail=not_active_text(user))
    if not user.gemini_key_enc:
        raise HTTPException(status_code=402, detail=NEED_KEY)
    if user.gemini_key_status != "ok":
        raise HTTPException(status_code=402, detail=KEY_FAILED)
    if blocked(user):
        raise HTTPException(status_code=402, detail=KEY_USED_UP)
    need = estimate(seconds, mode)
    if left(s, user) < need:
        raise HTTPException(status_code=402, detail=NOT_ENOUGH)
    return need


# ---------- pacing (free keys allow only a few requests a minute) ----------

_lock = threading.Lock()
_recent: dict[str, deque] = {}
_sleep = time.sleep   # tests replace this


def before_request() -> None:
    """Called before every Gemini text request of an own-key video: wait for a slot in this key's per-minute window, then count it."""
    c = _ctx.get()
    if not c:
        return
    user_id, key = c
    t = tag(key)
    while True:
        with _lock:
            q = _recent.setdefault(t, deque())
            now = time.monotonic()
            while q and now - q[0] >= 60.0:
                q.popleft()
            if len(q) < RPM:
                q.append(now)
                break
            wait = 60.0 - (now - q[0]) + 0.05
        _sleep(max(0.05, wait))
    count(user_id)


_spent: dict[tuple[str, str], set[str]] = {}   # (key tag, Pacific day) -> models whose free requests are used up today


def spent_models(key: str) -> set[str]:
    with _lock:
        return set(_spent.get((tag(key), today()), ()))


def on_error(kind: str, exc: Exception, model: str | None = None) -> None:
    """text_models reports every failed request of an own-key video here. Google's free quota is PER MODEL: a model whose day is used
    up is only put aside (text_models cools it for this key) and the next model is tried; the video stops, and the key is blocked
    until the reset, only when EVERY own-key model is used up (2026-12-21: one model's "limit: 20" blocked a key whose Lite models
    still had requests). An invalid key stops the video at once."""
    c = _ctx.get()
    if not c:
        return
    low = str(exc).lower()
    if kind == "quota":
        with _lock:
            for k in [k for k in _spent if k[1] != today()]:
                del _spent[k]
            spent = _spent.setdefault((tag(c[1]), today()), set())
            spent.add(model or "?")
            all_spent = model is None or all(m in spent for m in MODELS)
        if not all_spent:
            print(f"  [user key] {model} has used its free requests for today; trying the next model", flush=True)
            return
        mark_blocked(c[0])
        raise KeyFailed("the user's Gemini key has used its free requests for today") from exc
    if "api key not valid" in low or "api_key_invalid" in low:
        with Session() as s:
            s.execute(update(User).where(User.id == c[0]).values(gemini_key_status="failed", gemini_key_error=ERR_INVALID))
            s.commit()
        raise KeyFailed("the user's Gemini key is not valid") from exc


# ---------- testing a key ----------

def _client(key: str, timeout_ms: int):
    from google import genai
    from google.genai import types
    from gemini_tts import _http_args
    return genai.Client(api_key=key, http_options=types.HttpOptions(
        timeout=timeout_ms, retry_options=types.HttpRetryOptions(attempts=1), **_http_args()))


def explain(exc: Exception) -> str:
    low = str(exc).lower()
    if "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low:
        return ERR_INVALID
    if "limit: 0" in low or "limit:0" in low:   # Google allows this key nothing on that model (free tier closed), "per day" or not
        return ERR_NO_FREE
    if "per day" in low or "perday" in low or "per_day" in low:
        return ERR_QUOTA
    if "permission_denied" in low or "403" in low or "not been used" in low or "disabled" in low:
        return ERR_DENIED
    if "429" in low or "resource_exhausted" in low or "503" in low or "unavailable" in low or "overloaded" in low:
        return ERR_BUSY
    if "400" in low and "api key" in low:
        return ERR_INVALID
    return ERR_OTHER


def test(key: str) -> tuple[bool, str | None]:
    """Tiny requests on the own-key models in order until one answers. (ok, user text when none did).

    Any answer proves the key works, so a model that is busy (503) or out of requests (429) only moves the test on to the
    next model (seen 2026-12-11: 3.1 Flash-Lite and 3.8 Flash both 503, 3.5 Flash-Lite answered; the old one-model test
    refused a working key as "busy"). An invalid key stops at once. Each request counts toward the key's day."""
    from google.genai import types
    import text_models
    client = _client(key, TEST_TIMEOUT_MS)   # keep a reference: a client that is garbage-collected closes its connection mid-request
    errors: list[str] = []
    def ask(model: str, thinking_off: bool):
        extra = text_models.thinking_off(types, True) if thinking_off else {}
        return client.models.generate_content(model=model, contents="Reply with the single word OK.",
                                              config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=16, **extra))

    for model in MODELS:
        try:
            try:
                resp = ask(model, True)
            except Exception as exc:
                if "invalid_argument" not in str(exc).lower():
                    raise
                resp = ask(model, False)   # 3.5 Flash-Lite answers "thinking off" with a bare 400: ask again without it
            if (resp.text or "").strip() or resp.candidates:   # any answer proves the key works
                return True, None
            errors.append(ERR_OTHER)
        except Exception as exc:
            print(f"[user key] test failed on {model}: {type(exc).__name__}: {str(exc)[:300]}", flush=True)   # never the key itself
            msg = explain(exc)
            if msg == ERR_INVALID:
                return False, msg
            errors.append(msg)
    for msg in TEST_ORDER:   # the most hopeful reason first: busy = try again soon
        if msg in errors:
            return False, msg
    return False, ERR_OTHER


def save(user_id: int, key: str) -> None:
    """Store a key that passed its test (encrypted) and lock it. Another key starts its own day count (Google counts per project).
    Used by Profile (the user) and the admin's Manage box (owner, 2026-12-22: users who cannot add the key themselves)."""
    with Session() as s:
        u = s.get(User, user_id)
        changed = decrypt(u.gemini_key_enc) != key
        u.gemini_key_enc, u.gemini_key_last4 = encrypt(key), key[-4:]
        u.gemini_key_status, u.gemini_key_error, u.gemini_key_checked_at = "ok", None, utcnow()
        if changed:
            u.gemini_key_day, u.gemini_key_used, u.gemini_key_blocked_day, u.gemini_key_limit = None, 0, None, None
        u.gemini_key_editable = False   # it passed: locked from now on (the admin can allow one more change)
        s.commit()
    count(user_id)   # the test request


def view(user: User) -> dict:
    """What Profile / Create show (never the key itself)."""
    with Session() as s:
        res = reserved(s, user.id)
    used = used_today(user)
    until = getattr(user, "free_active_until", None)
    act = max(0.0, min(getattr(user, "activation_credit_seconds", 0.0) or 0.0, user.credit_seconds or 0.0)) if activated(user) else 0.0
    return {"needed": needed(user), "activated": activated(user), "locked": locked(user),
            "active_until": (until if until.tzinfo else until.replace(tzinfo=timezone.utc)).isoformat() if until and activated(user) else None,
            "activation_credits": round(act / 60, 2),
            "ended_at": (lambda e: e.isoformat() if e else None)(ended_at(user)),
            "can_edit": activated(user) and not locked(user), "set": bool(user.gemini_key_enc), "last4": user.gemini_key_last4,
            "status": user.gemini_key_status, "error": user.gemini_key_error,
            "checked_at": user.gemini_key_checked_at.isoformat() if user.gemini_key_checked_at else None,
            "used_today": used, "reserved": res, "limit": limit_for(user), "google_limit": None,
            "left": 0 if blocked(user) else max(0, limit_for(user) - used - res),
            "blocked": blocked(user), "resets_at": resets_at().isoformat()}
