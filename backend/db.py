"""Users and jobs (SQLite by default; set DATABASE_URL=postgresql+psycopg://... for production)."""
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, func, inspect, select, text
from sqlalchemy.orm import declarative_base, sessionmaker

from config import DATABASE_URL, DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES

_kwargs = {"connect_args": {"check_same_thread": False, "timeout": 30}} if DATABASE_URL.startswith("sqlite") else {"pool_pre_ping": True, "pool_size": 10}
engine = create_engine(DATABASE_URL, **_kwargs)
Session = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()


@contextmanager
def admission_session():
    """Serialize quota checks and reservations across all application processes."""
    with Session() as s:
        dialect = s.get_bind().dialect.name
        if dialect == "sqlite":
            s.connection().exec_driver_sql("BEGIN IMMEDIATE")
        elif dialect == "postgresql":
            s.execute(text("SELECT pg_advisory_xact_lock(713820451)"))
        else:
            raise RuntimeError(f"Unsupported database for quota locking: {dialect}")
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    daily_minutes = Column(Integer, default=DEFAULT_DAILY_MINUTES, nullable=False)
    monthly_minutes = Column(Integer, default=DEFAULT_MONTHLY_MINUTES, nullable=False)
    is_admin = Column(Boolean, default=False, nullable=False)       # can open the admin dashboard (admin AND superadmin)
    is_superadmin = Column(Boolean, default=False, nullable=False)  # the owner: also settings, prices, payment QR, roles (always has is_admin too)
    is_active = Column(Boolean, default=True, nullable=False)   # always == (status == "active"): kept for older code
    status = Column(String(16), default="active", nullable=False)   # active | paused | deactivated | banned
    status_reason = Column(String(300))                              # shown to the owner only
    credit_seconds = Column(Float, default=0.0, nullable=False)     # BOUGHT video seconds (top-ups): used only after the daily / monthly allowance is used up
    device_limit = Column(Integer, default=0, nullable=False)       # how many different devices may use the login; 0 = any number
    users_seen_at = Column(DateTime(timezone=True))                 # admins: when they last opened the admin Users page (new-user badge counts accounts made after it)
    fail_reset_at = Column(DateTime(timezone=True))                 # an admin approved an unlock request at this time: failed videos before it no longer count toward the pause
    is_trial = Column(Boolean, default=False, nullable=False)       # trial account = a login shared by many people: any number of devices, video seconds PER DEVICE (plans.py)
    trial_device_seconds = Column(Integer, default=120, nullable=False)   # trial: video seconds each device may use (lifetime); the admin sets it
    expires_at = Column(DateTime(timezone=True))                    # the login works until then (months chosen by the admin); empty = no end date
    referral_code_id = Column(Integer, index=True)                  # the admin's referral code this account came with (referrals.py); empty = none
    referred_at = Column(DateTime(timezone=True))                   # when the code was attached
    plan = Column(String(8), default="pro", nullable=False)          # free | plus | pro (plans.py); accounts made before plans existed are "pro"
    # Free plan: the user's own Gemini API key (user_keys.py): encrypted, last 4 shown, test result, requests sent today (Pacific day)
    gemini_key_enc = Column(Text)
    gemini_key_last4 = Column(String(8))
    gemini_key_status = Column(String(8))            # ok | failed
    gemini_key_error = Column(String(300))           # the user text of the last failed test
    gemini_key_checked_at = Column(DateTime(timezone=True))
    gemini_key_day = Column(String(10))              # Pacific date of gemini_key_used
    gemini_key_used = Column(Integer, default=0, nullable=False)
    gemini_key_blocked_day = Column(String(10))      # Google said the daily quota is used up (Pacific date)
    gemini_key_limit = Column(Integer)               # the daily request limit Google named for this key in a "per day" refusal (learned)
    # Free plan activation (owner, 2026-12-03): a new Free account makes nothing until the admin activates it (after the 500 THB entry
    # payment). Activation opens the key box and adds the activation credits; a key that passed its test is LOCKED (the user cannot
    # change or remove it) until the admin allows one change (gemini_key_editable).
    free_activated_at = Column(DateTime(timezone=True))
    # Owner, 2026-12-04: activation is for ONE MONTH (500 THB a month): free_active_until = activation + 1 month. After it the key is
    # removed, the key box disappears and the unused activation credits expire (plans.lapse_free); the admin activates again after the
    # next payment. activation_credit_seconds = the part of credit_seconds that came from the activation (spent first, expires with it).
    free_active_until = Column(DateTime(timezone=True))
    # Owner, 2026-12-22: when the last Free month ENDED (lapsed or ended by an admin), so admin + app can say "ended on <date>" instead of
    # looking like an account that was never activated. Cleared by the next activation.
    free_ended_at = Column(DateTime(timezone=True))
    activation_credit_seconds = Column(Float, default=0.0, nullable=False)
    # Owner, 2026-12-05: plan credits are kept apart from bought credits (plan_credits.py). When a Plus / Pro plan ends, the credits
    # it had left that month are FROZEN in held_credit_seconds (kept, never deleted, shown to the admin, not usable). Activating the Free
    # plan (500 THB) or renewing a plan unfreezes them: they move into credit_seconds, tracked by plan_credit_seconds (spent after the
    # activation credits, before bought credits), and freeze again when that month / plan ends. Bought credits never freeze or expire.
    held_credit_seconds = Column(Float, default=0.0, nullable=False)
    plan_credit_seconds = Column(Float, default=0.0, nullable=False)
    plan_settled_end = Column(DateTime(timezone=True))   # the end date whose leftover plan credits were already frozen (done once)
    gemini_key_editable = Column(Boolean, default=False, nullable=False)
    # Sign in with Google (google_login.py, owner 2026-12-05): Google's user id (found by it, never by email), the Google email, and
    # whether the user has a password of their own (False for accounts made with Google: they cannot disconnect Google).
    google_sub = Column(String(64))   # unique index uq_users_google_sub (made below, also on old databases)
    google_email = Column(String(255))
    apple_sub = Column(String(64))     # Sign in with Apple (apple_login.py); unique index uq_users_apple_sub
    apple_email = Column(String(255))
    password_login = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)


def user_role(user: "User") -> str:
    """superadmin (owner) > admin (dashboard without settings) > user."""
    return "superadmin" if user.is_superadmin else "admin" if user.is_admin else "user"


STATUSES = ("active", "paused", "deactivated", "banned")
TRIAL_MESSAGE = "This is a trial account, so videos cannot be made with it. Please ask the admin to upgrade your account."
EXPIRED_MESSAGE = "This trial account has ended. Please contact the admin."


def add_months(start: datetime, months: int) -> datetime:
    """Calendar months later, same day and time (31 Jan + 1 month = the last day of February)."""
    import calendar
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return start.replace(year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1]))


# Owner, 2026-12-04 (replaces the 7 grace days + suspension): when a Plus / Pro plan's end date passes, the account simply becomes a
# Free account that is NOT activated (plans.plan_of): no plan credits, no own key; bought credits keep working on our key. Nothing is
# suspended or deleted; renewing (Manage -> add months) brings the paid plan back at once. Only a TRIAL (shared) login is closed at its end.


def _end(user: "User") -> datetime | None:
    if user.expires_at is None or user.is_admin:
        return None
    return user.expires_at if user.expires_at.tzinfo else user.expires_at.replace(tzinfo=timezone.utc)


def ended(user: "User", now: datetime | None = None) -> bool:
    """The paid time is over (grace or after). Admins never expire; an account without an end date never does."""
    end = _end(user)
    return end is not None and end <= (now or utcnow())


def expired(user: "User", now: datetime | None = None) -> bool:
    """Login refused: only a trial (shared) login whose end date passed. Other accounts never close at their end date (see above)."""
    return bool(user.is_trial) and ended(user, now)


def set_status(user: "User", status: str, reason: str | None = None):
    user.status = status
    user.is_active = status == "active"
    user.status_reason = (reason or "").strip()[:300] or None


class UserDevice(Base):
    """A browser/phone that signed in with a login. With device_limit = N, a login can have at most N of these; a new login signs out the least recently used one (the admin can also remove them)."""
    __tablename__ = "user_devices"
    __table_args__ = (UniqueConstraint("user_id", "device_id", name="uq_user_device"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    device_id = Column(String(64), nullable=False)      # random id the browser keeps in localStorage ("unknown" when a client sends none)
    name = Column(String(120))                          # e.g. "Chrome on Windows" (from the User-Agent: a website cannot read a real device name)
    browser = Column(String(40))
    os = Column(String(40))
    ip = Column(String(64))                             # last IP
    first_ip = Column(String(64))
    first_seen = Column(DateTime(timezone=True), default=utcnow)
    last_seen = Column(DateTime(timezone=True), default=utcnow)
    free_used_seconds = Column(Float, default=0.0, nullable=False)   # trial account: video seconds this device has used (lifetime, plans.py)


class Job(Base):
    __tablename__ = "jobs"
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    status = Column(String(16), default="queued", index=True)   # queued | running | done | error | cancelled
    stage = Column(String(120), default="Queued")
    progress = Column(Integer, default=0)
    error = Column(String(2000))
    params = Column(JSON, default=dict)
    data = Column(JSON, default=dict)          # result + misc fields reported to the client
    input_key = Column(String(500))            # storage key of the uploaded video
    logo_key = Column(String(500))
    charged_seconds = Column(Float, default=0.0)   # counted against the user's allowance; kept when a started video fails / is cancelled (keeps_minutes)
    credit_seconds = Column(Float, default=0.0)    # the part of this video paid with the user's bought minutes; same rule
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at = Column(DateTime(timezone=True))


class PreviewRequest(Base):
    """Shared, short-lived record of billable voice previews."""
    __tablename__ = "preview_requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)


class AuditLog(Base):
    """Who changed what in the admin dashboard (written by admin.py in the same transaction as the change)."""
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    admin_id = Column(Integer, index=True)
    admin_email = Column(String(255))      # copied, so the entry stays readable if the account changes
    action = Column(String(40), index=True)   # user.create | user.update | job.cancel | settings.update
    target_type = Column(String(20))       # user | job | settings
    target_id = Column(String(64))
    target_label = Column(String(255))     # e.g. the user's email
    details = Column(JSON, default=dict)   # {field: {"from": old, "to": new}} or small facts; never passwords


class Post(Base):
    """A banner shown to users in the app (made by an admin): picture + optional text / link, a status and an optional schedule."""
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    title = Column(String(120), nullable=False)
    body = Column(String(600))
    link_url = Column(String(500))
    image_file = Column(String(200))                   # file name inside DATA_DIR/posts
    status = Column(String(12), default="draft", index=True, nullable=False)   # draft | published | off
    placement = Column(String(12), default="create", nullable=False)   # where users see it: create | tools | both (2026-12-08)
    starts_at = Column(DateTime(timezone=True))        # shown from (empty = at once)
    ends_at = Column(DateTime(timezone=True))          # shown until (empty = until turned off)
    created_by = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow)


class VoiceClone(Base):
    """A user's own voice for the GPU narrator (voice_clones.py): a short reference clip of the user speaking, recorded or uploaded with a
    consent tick. Voice string in jobs = `clone:<uid>` (random, never reused, so clip-cache keys of a deleted voice never match a new one)."""
    __tablename__ = "voice_clones"
    id = Column(Integer, primary_key=True)
    uid = Column(String(16), unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name = Column(String(60), nullable=False)
    gender = Column(String(8), nullable=False)          # female | male (fit model, standby rules)
    ref_file = Column(String(80), nullable=False)       # DATA_DIR/voice_clones/<file>.wav, 24 kHz mono, <= 15 s
    ref_text = Column(String(400), nullable=False)      # what the user was asked to read
    ref_seconds = Column(Float)
    sample_file = Column(String(80))                    # DATA_DIR/voice_clones/<uid>_sample.m4a, made on the GPU once
    status = Column(String(12), nullable=False, default="pending")   # pending (sample being made) | ready | failed
    error = Column(String(300))
    consent_at = Column(DateTime(timezone=True))
    consent_ip = Column(String(64))
    created_at = Column(DateTime(timezone=True), default=utcnow)


class LiveActivity(Base):
    """An iPhone Live Activity (lock screen / Dynamic Island card) showing a video being made (live_activity.py, 2026-12-06).
    The app reports the activity's APNs push token; the server pushes progress to it while the app is in the background or closed."""
    __tablename__ = "live_activities"
    id = Column(Integer, primary_key=True)
    activity_id = Column(String(100), unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token = Column(String(400))
    env = Column(String(12), default="production")   # production | sandbox (Xcode builds)
    lang = Column(String(4), default="en")
    upload_id = Column(String(64), index=True)
    job_id = Column(String(32), index=True)
    long_id = Column(String(32), index=True)          # a Pro Long video: the card follows the whole film, not one part
    title = Column(String(80))                        # Android draws the notification from the push: title + kind travel with it
    kind = Column(String(12))
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow)
    ended_at = Column(DateTime(timezone=True))
    last_push_at = Column(DateTime(timezone=True))
    last_state = Column(JSON)


class PushToken(Base):
    """A phone that can get push notifications (push.py): the Firebase (FCM) token of one installed app, for the user logged in on it.
    The token is unique: when another user logs in on the same phone, the row moves to that user."""
    __tablename__ = "push_tokens"
    id = Column(Integer, primary_key=True)
    token = Column(String(512), unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    platform = Column(String(12))                     # ios | android | web (a browser, owner 2026-12-12)
    lang = Column(String(4))                          # en | my: the language of "video ready" pushes to this device
    device_id = Column(String(128))
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class PushMessage(Base):
    """A notification an admin sent from the admin dashboard (push.py)."""
    __tablename__ = "push_messages"
    id = Column(Integer, primary_key=True)
    title = Column(String(100), nullable=False)
    body = Column(String(500), nullable=False)
    target = Column(String(12), nullable=False)        # all | user | batch
    user_ids = Column(JSON, default=list)              # chosen users (user / batch)
    target_label = Column(String(255))                 # login name for "user", count text for "batch"
    users = Column(Integer, default=0)                 # users who had at least one phone
    devices = Column(Integer, default=0)               # phones it was sent to
    sent = Column(Integer, default=0)                  # accepted by Google
    failed = Column(Integer, default=0)
    removed = Column(Integer, default=0)               # dead tokens deleted while sending
    status = Column(String(12), default="sending")     # sending | done | error
    error = Column(String(500))
    admin_id = Column(Integer)
    admin_email = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class GiftBatch(Base):
    """Free credits an admin gave (inbox.py, owner 2026-12-12): one row per "Give" press; each user gets a Notification to claim it."""
    __tablename__ = "gift_batches"
    id = Column(Integer, primary_key=True)
    title = Column(String(100), nullable=False)
    body = Column(String(500), nullable=False)
    credits = Column(Integer, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)   # not claimed by then = gone
    target = Column(String(12), nullable=False)        # all | filter | selected
    target_label = Column(String(255))
    users = Column(Integer, default=0)
    push = Column(Boolean, default=False)              # a push notification was sent with it
    push_message_id = Column(Integer)
    admin_id = Column(Integer)
    admin_email = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class Notification(Base):
    """One item in a user's Notifications page (inbox.py): an admin message (kind "message") or a credit gift to claim (kind "gift")."""
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    kind = Column(String(12), nullable=False)          # message | gift
    title = Column(String(100), nullable=False)
    body = Column(String(500), nullable=False)
    credits = Column(Integer, default=0)               # gift: credits added to the user's bought credits when claimed
    expires_at = Column(DateTime(timezone=True))       # gift: claim before this
    claimed_at = Column(DateTime(timezone=True))
    read_at = Column(DateTime(timezone=True))
    gift_id = Column(Integer, index=True)
    push_message_id = Column(Integer, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class LongVideo(Base):
    """A Pro "Long video" (long_video.py): a film longer than the 10-minute limit, cut into parts on the phone. Each part is a normal
    Job (params.long_id / long_index, charged on its own); when every part is done they are joined into one video stored here."""
    __tablename__ = "long_videos"
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    title = Column(String(200), default="")
    parts = Column(Integer, nullable=False)
    part_seconds = Column(Float, nullable=False)   # length of every part but the last, as the app cut them
    seconds = Column(Float, nullable=False)        # the whole film's length
    status = Column(String(16), default="uploading", index=True)   # uploading | processing | joining | done | error | cancelled
    data = Column(JSON, default=dict)              # settings summary, result files, failed parts, join time
    error = Column(String(2000))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at = Column(DateTime(timezone=True))


class Thumbnail(Base):
    """A Thumbnail Maker request (thumbnails.py): 3 movie-poster thumbnails from one video. Its credits count in the same daily /
    monthly totals as videos (used_seconds_today / _month), so the allowance and bought credits work the same way."""
    __tablename__ = "thumbnails"
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    status = Column(String(16), default="queued", index=True)   # queued | running | done | error
    stage = Column(String(120), default="Queued")
    caption = Column(String(200))            # what the user typed ("" = none / the generated one)
    auto_caption = Column(Boolean, default=True, nullable=False)
    data = Column(JSON, default=dict)        # plan, title, files, drawer, usage, log
    error = Column(String(2000))
    charged_seconds = Column(Float, default=0.0)   # credit-seconds from the allowance (60 = 1 credit)
    credit_seconds = Column(Float, default=0.0)    # credit-seconds from bought credits
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at = Column(DateTime(timezone=True))


class TextAudio(Base):
    """A Text to audio request (text_audio.py): text read aloud by a Nara voice -> MP3, or a story video. Its credits count in the same
    daily / monthly totals as videos and thumbnails."""
    __tablename__ = "text_audios"
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    status = Column(String(16), default="queued", index=True)   # queued | running | done | error
    stage = Column(String(120), default="Queued")
    data = Column(JSON, default=dict)        # kind, voice, speed, aspect, music, title, chars, files, log
    error = Column(String(2000))
    charged_seconds = Column(Float, default=0.0)
    credit_seconds = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at = Column(DateTime(timezone=True))


class Preset(Base):
    """Saved settings for a new video. A user's own preset (user_id set, private, at most MAX_USER_PRESETS) or one made by an admin
    for everybody (user_id empty, `status` published = users can pick it)."""
    __tablename__ = "presets"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, index=True)              # empty = made by an admin for all users
    name = Column(String(60), nullable=False)
    settings = Column(JSON, nullable=False)            # whitelisted form settings (presets.clean_settings)
    status = Column(String(12), default="published", index=True, nullable=False)   # admin presets only: draft | published
    created_by = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow)


class Review(Base):
    """A user's optional rating of one finished video (1-5 stars + words). Read by admins only. Kept when the video's files expire."""
    __tablename__ = "reviews"
    id = Column(Integer, primary_key=True)
    job_id = Column(String(32), unique=True, index=True, nullable=False)
    user_id = Column(Integer, index=True, nullable=False)
    user_label = Column(String(255))                   # the login name when it was written (still readable after the account is deleted)
    stars = Column(Integer, nullable=False)
    text = Column(String(1000))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class TopupRequest(Base):
    """A user asks for bought minutes and sends the payment slip; the admin checks the slip and approves (the minutes are added) or rejects."""
    __tablename__ = "topup_requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    minutes = Column(Integer, nullable=False)
    price_per_minute = Column(Float, nullable=False)   # the price when the request was made (a later price change does not touch it)
    amount_thb = Column(Float, nullable=False)
    status = Column(String(12), default="pending", index=True, nullable=False)   # pending | approved | rejected
    slip_file = Column(String(200))                    # file name inside DATA_DIR/slips
    note = Column(String(300))                         # from the user
    admin_note = Column(String(300))                   # rejection reason
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    decided_at = Column(DateTime(timezone=True))
    decided_by = Column(String(255))


class ReferralCode(Base):
    """A code an admin hands out; an account that uses it is counted as brought in by that admin (no reward yet, only for knowing)."""
    __tablename__ = "referral_codes"
    id = Column(Integer, primary_key=True)
    code = Column(String(16), unique=True, index=True, nullable=False)   # e.g. "RC-K7M2PQ9X", stored upper case
    admin_id = Column(Integer, index=True, nullable=False)              # the admin who owns it (may be deleted later: admin_label stays)
    admin_label = Column(String(255))                                   # the admin's login name when the code was made
    note = Column(String(120))                                          # the admin's own note ("Facebook group", "Mandalay shop")
    active = Column(Boolean, default=True, nullable=False)              # false = no NEW accounts can use it; accounts already counted stay
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class UnlockRequest(Base):
    """A user whose uploads are paused (5 failed / cancelled videos in a row) asks an admin to review and let them continue before the wait ends."""
    __tablename__ = "unlock_requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    user_label = Column(String(255))
    status = Column(String(12), default="pending", index=True, nullable=False)   # pending | approved | rejected
    note = Column(String(300))                         # from the user
    admin_note = Column(String(300))                   # the reason of a rejection (the user sees it)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    decided_at = Column(DateTime(timezone=True))
    decided_by = Column(String(255))


class Pronunciation(Base):
    """How the Nara voice should SAY a Burmese word (pronounce.py). Gemini suggests, the owner decides by ear in the admin
    "Pronunciation" page; only "approved" readings (and the right sense of a "context" word) reach the voice."""
    __tablename__ = "pronunciations"
    id = Column(Integer, primary_key=True)
    word = Column(String(120), unique=True, index=True, nullable=False)
    said = Column(String(400))                 # the suggested / chosen reading in Nara's sound codes ("p-ə g-aɴ-˧")
    nara = Column(String(400))                 # what Nara said by itself when it was suggested
    verdict = Column(String(12), default="pending", index=True, nullable=False)   # pending | approved | rejected | either | context | voice_issue
    senses = Column(JSON)                      # context words: [{"meaning": "...", "said": "..."}]; the first is the default
    phrase = Column(String(300))               # a short real phrase with the word (for the clips)
    uses = Column(Integer, default=0, nullable=False)   # times seen in scanned video scripts (review order)
    source = Column(String(12))                # seed (owner's file) | gemini (daily scan) | owner (added in admin)
    note = Column(String(500))
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    decided_at = Column(DateTime(timezone=True))
    decided_by = Column(String(255))


Base.metadata.create_all(engine)

# Small migration for databases created before the monthly allowance existed (create_all never alters tables).
if "monthly_minutes" not in {c["name"] for c in inspect(engine).get_columns("users")}:
    with engine.begin() as _conn:
        _conn.execute(text(f"ALTER TABLE users ADD COLUMN monthly_minutes INTEGER NOT NULL DEFAULT {int(DEFAULT_MONTHLY_MINUTES)}"))

_user_cols = {c["name"] for c in inspect(engine).get_columns("users")}
for _col, _ddl in (("is_superadmin", "is_superadmin BOOLEAN NOT NULL DEFAULT 0" if DATABASE_URL.startswith("sqlite") else "is_superadmin BOOLEAN NOT NULL DEFAULT FALSE"),
                   ("status", "status VARCHAR(16) NOT NULL DEFAULT 'active'"), ("status_reason", "status_reason VARCHAR(300)"),
                   ("device_limit", "device_limit INTEGER NOT NULL DEFAULT 0"), ("expires_at", "expires_at TIMESTAMP"), ("fail_reset_at", "fail_reset_at TIMESTAMP"),
                   ("is_trial", "is_trial BOOLEAN NOT NULL DEFAULT 0" if DATABASE_URL.startswith("sqlite") else "is_trial BOOLEAN NOT NULL DEFAULT FALSE"),
                   ("referral_code_id", "referral_code_id INTEGER"), ("referred_at", "referred_at TIMESTAMP"),
                   ("plan", "plan VARCHAR(8) NOT NULL DEFAULT 'pro'"),
                   ("trial_device_seconds", "trial_device_seconds INTEGER NOT NULL DEFAULT 120"),
                   ("gemini_key_enc", "gemini_key_enc TEXT"), ("gemini_key_last4", "gemini_key_last4 VARCHAR(8)"),
                   ("gemini_key_status", "gemini_key_status VARCHAR(8)"), ("gemini_key_error", "gemini_key_error VARCHAR(300)"),
                   ("gemini_key_checked_at", "gemini_key_checked_at TIMESTAMP"), ("gemini_key_day", "gemini_key_day VARCHAR(10)"),
                   ("gemini_key_used", "gemini_key_used INTEGER NOT NULL DEFAULT 0"), ("gemini_key_blocked_day", "gemini_key_blocked_day VARCHAR(10)"), ("gemini_key_limit", "gemini_key_limit INTEGER"),
                   ("free_activated_at", "free_activated_at TIMESTAMP"), ("gemini_key_editable", "gemini_key_editable BOOLEAN NOT NULL DEFAULT FALSE"),
                   ("free_active_until", "free_active_until TIMESTAMP"), ("activation_credit_seconds", "activation_credit_seconds FLOAT NOT NULL DEFAULT 0"),
                   ("free_ended_at", "free_ended_at TIMESTAMP"),
                   ("held_credit_seconds", "held_credit_seconds FLOAT NOT NULL DEFAULT 0"), ("plan_credit_seconds", "plan_credit_seconds FLOAT NOT NULL DEFAULT 0"),
                   ("plan_settled_end", "plan_settled_end TIMESTAMP"), ("users_seen_at", "users_seen_at TIMESTAMP"),
                   ("google_sub", "google_sub VARCHAR(64)"), ("google_email", "google_email VARCHAR(255)"),
                   ("apple_sub", "apple_sub VARCHAR(64)"), ("apple_email", "apple_email VARCHAR(255)"),
                   ("password_login", "password_login BOOLEAN NOT NULL DEFAULT 1" if DATABASE_URL.startswith("sqlite") else "password_login BOOLEAN NOT NULL DEFAULT TRUE")):
    if _col not in _user_cols:
        with engine.begin() as _conn:
            _conn.execute(text(f"ALTER TABLE users ADD COLUMN {_ddl}"))
            if _col == "free_activated_at":   # Free accounts that already had a working key keep working (they were set up before activation existed)
                _conn.execute(text("UPDATE users SET free_activated_at = created_at WHERE plan = 'free' AND gemini_key_enc IS NOT NULL"))
            if _col == "free_active_until":   # accounts activated before the monthly rule: one month from their activation
                for _uid, _at in _conn.execute(text("SELECT id, free_activated_at FROM users WHERE free_activated_at IS NOT NULL")).all():
                    _at = datetime.fromisoformat(str(_at)) if not isinstance(_at, datetime) else _at
                    _conn.execute(text("UPDATE users SET free_active_until = :u WHERE id = :i"), {"u": add_months(_at, 1), "i": _uid})
            if _col == "free_ended_at":   # months that lapsed before this column: their end date from the audit log (free.lapse)
                try:
                    _lapses = _conn.execute(text("SELECT target_id, details FROM audit_log WHERE action = 'free.lapse' ORDER BY id")).all()
                except Exception:   # noqa: BLE001  (no audit table yet)
                    _lapses = []
                for _tid, _det in _lapses:
                    try:
                        _d = _det if isinstance(_det, dict) else json.loads(_det or "{}")
                        _until = datetime.fromisoformat(_d["until"])
                        _conn.execute(text("UPDATE users SET free_ended_at = :u WHERE id = :i AND free_activated_at IS NULL"),
                                      {"u": _until, "i": int(_tid)})
                    except Exception:   # noqa: BLE001  (a row we cannot read: that account just shows "Not activated")
                        pass
            if _col == "status":   # accounts disabled before statuses existed become "deactivated"
                _conn.execute(text("UPDATE users SET status = 'deactivated' WHERE is_active = 0 OR is_active = false" if not DATABASE_URL.startswith("sqlite")
                                   else "UPDATE users SET status = 'deactivated' WHERE is_active = 0"))

with engine.begin() as _conn:   # one Google account = one user (NULLs may repeat on SQLite and Postgres)
    _conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_users_google_sub ON users (google_sub)"))
    _conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_users_apple_sub ON users (apple_sub)"))

if "free_used_seconds" not in {c["name"] for c in inspect(engine).get_columns("user_devices")}:
    with engine.begin() as _conn:
        _conn.execute(text("ALTER TABLE user_devices ADD COLUMN free_used_seconds FLOAT NOT NULL DEFAULT 0"))

if "credit_seconds" not in {c["name"] for c in inspect(engine).get_columns("users")}:
    with engine.begin() as _conn:
        _conn.execute(text("ALTER TABLE users ADD COLUMN credit_seconds FLOAT NOT NULL DEFAULT 0"))
if "credit_seconds" not in {c["name"] for c in inspect(engine).get_columns("jobs")}:
    with engine.begin() as _conn:
        _conn.execute(text("ALTER TABLE jobs ADD COLUMN credit_seconds FLOAT DEFAULT 0"))

_la_cols = {c["name"] for c in inspect(engine).get_columns("live_activities")}
for _col, _ddl in (("long_id", "long_id VARCHAR(32)"), ("title", "title VARCHAR(80)"), ("kind", "kind VARCHAR(12)")):
    if _col not in _la_cols:
        with engine.begin() as _conn:
            _conn.execute(text(f"ALTER TABLE live_activities ADD COLUMN {_ddl}"))

if "lang" not in {c["name"] for c in inspect(engine).get_columns("push_tokens")}:
    with engine.begin() as _conn:
        _conn.execute(text("ALTER TABLE push_tokens ADD COLUMN lang VARCHAR(4)"))

if "placement" not in {c["name"] for c in inspect(engine).get_columns("posts")}:
    with engine.begin() as _conn:
        _conn.execute(text("ALTER TABLE posts ADD COLUMN placement VARCHAR(12) NOT NULL DEFAULT 'create'"))

_COLUMNS = {"status", "stage", "progress", "error"}


def update_job(job_id: str, **fields) -> bool:
    """Used by the pipeline; known columns are stored directly, everything else lands in Job.data.
    Returns False (and changes nothing) when the job was cancelled by the user in the meantime."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None:
            return False
        if job.status == "cancelled" and fields.get("status") != "cancelled":
            return False
        extra = {}
        prev_stage, prev_progress = job.stage, job.progress
        never_started = job.status == "queued"   # still waiting in line: no paid work was done for it
        for k, v in fields.items():
            if k in _COLUMNS:
                setattr(job, k, (v[:2000] if k == "error" and isinstance(v, str) else v))
            else:
                extra[k] = v
        data = dict(job.data or {})
        now = utcnow().isoformat(timespec="seconds")
        if fields.get("stage") and fields["stage"] != prev_stage:   # what the video was doing and when: shows where a failure happened
            data["stages"] = (data.get("stages") or [])[-59:] + [{"stage": fields["stage"], "progress": fields.get("progress", job.progress), "at": now}]
        if fields.get("status") == "error":
            data["failed_stage"] = {"stage": prev_stage, "progress": prev_progress, "at": now}
        try:   # the video's console log (joblog.py): saved at most every 5 s, always when the video ends
            import joblog
            ended = fields.get("status") in ("done", "error", "cancelled")
            lines = joblog.pending(job_id, force=ended)
            if lines is not None:
                data["log"] = lines
        except Exception:
            pass
        if extra or "stages" in data or "failed_stage" in data or "log" in data:
            job.data = {**data, **extra}
        if fields.get("status") in ("done", "error", "cancelled"):
            job.finished_at = utcnow()
        if fields.get("status") in ("error", "cancelled") and keeps_minutes(never_started):
            job.charged_seconds = 0.0
            refund_credit(s, job)
        s.commit()
        if job.status in ("queued", "running", "done", "error", "cancelled"):   # iPhone Live Activity (live_activity.py): never blocks the job
            try:
                import live_activity
                live_activity.job_changed(job_id)
            except Exception as exc:
                print(f"[live activity] {str(exc)[:150]}", flush=True)
        if fields.get("status") == "done" and not (job.params or {}).get("long_id"):   # "your video is ready" in the browser (push.py)
            try:
                import push
                push.video_ready(job)
            except Exception as exc:
                print(f"[push] video ready: {str(exc)[:150]}", flush=True)
        if fields.get("status") in ("done", "error", "cancelled") and (job.params or {}).get("long_id"):   # a part of a Long video ended
            try:
                import long_video
                long_video.part_ended((job.params or {})["long_id"])
            except Exception as exc:
                print(f"[long video] could not check the parts: {exc}", flush=True)
        if fields.get("status") in ("error", "cancelled") and failure_wait_seconds(s, job.user_id) > 0:   # this failure completed the run: tell the owner
            owner = s.get(User, job.user_id)
            try:
                import alerts
                alerts.raise_alert(f"failures:{job.user_id}", f"User {owner.email if owner else job.user_id} has {FAIL_STREAK} failed or cancelled videos in a row and is paused for {FAIL_BLOCK_HOURS:g} hours.")
            except Exception:
                pass
        return True


def save_log(job_id: str) -> None:
    """Save the video's console log now (called when a video ends, after its last lines were printed)."""
    import joblog
    lines = joblog.pending(job_id, force=True)
    if lines is not None:
        with Session() as s:
            job = s.get(Job, job_id)
            if job is not None:
                job.data = {**(job.data or {}), "log": lines}
                s.commit()
    joblog.forget(job_id)


def keeps_minutes(never_started: bool) -> bool:
    """Does a failed / cancelled video give its minutes BACK to the user? Owner's rule (2026-11-14): NO once the video has started
    (the tokens are paid, Google refunds nothing); yes only when it never left the waiting line. `REFUND_UNFINISHED=1` brings
    the old behaviour back (every failed / cancelled video refunded). An admin can still give minutes back by hand."""
    from config import REFUND_UNFINISHED
    return REFUND_UNFINISHED or never_started


def refund_credit(s, job: "Job") -> None:
    """Give a failed / cancelled video's bought minutes back to the user (once: the job's credit is zeroed). Also gives a free-plan
    device its seconds back (same rule: only when the caller decided the video is refunded, db.keeps_minutes)."""
    if job.credit_seconds:
        user = s.get(User, job.user_id)
        if user is not None:
            user.credit_seconds = (user.credit_seconds or 0.0) + job.credit_seconds
        job.credit_seconds = 0.0
    p = dict(job.params or {})
    if p.get("free_seconds"):
        dev = s.get(UserDevice, p.get("free_device_row")) if p.get("free_device_row") else None
        if dev is not None:
            dev.free_used_seconds = max(0.0, (dev.free_used_seconds or 0.0) - float(p["free_seconds"]))
        p["free_seconds"] = 0.0   # also no longer counts toward the per-IP day cap
        job.params = p


def refund_part(job_id: str, amount: float, why: str) -> float:
    """Give back PART of a video's charge (credit-seconds), once per `why` (e.g. "separation": the GPU speech removal it paid for fell back
    to Spleeter, owner 2026-12-05). Bought credits come back first, the rest is taken off the allowance charge. -> what was given back."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None or amount <= 0:
            return 0.0
        p = dict(job.params or {})
        done = dict(p.get("refunded_parts") or {})
        if why in done:
            return 0.0
        left = float(amount)
        bought = min(left, float(job.credit_seconds or 0.0))
        if bought > 0:
            user = s.get(User, job.user_id)
            if user is not None:
                user.credit_seconds = (user.credit_seconds or 0.0) + bought
            job.credit_seconds = float(job.credit_seconds or 0.0) - bought
            left -= bought
        allowance = min(left, float(job.charged_seconds or 0.0))
        job.charged_seconds = float(job.charged_seconds or 0.0) - allowance
        given = bought + allowance
        done[why] = round(given, 2)
        p["refunded_parts"] = done
        job.params = p
        s.commit()
        return given


def add_usage(job_id: str, usage: dict) -> None:
    """Save a job's token totals (usage.py) in Job.data["usage"]. Works for cancelled jobs too (their tokens were still paid)."""
    with Session() as s:
        job = s.get(Job, job_id)
        if job is not None:
            job.data = {**(job.data or {}), "usage": usage}
            s.commit()


def used_seconds_today(s, user_id: int | None = None, with_credit: bool = False) -> float:
    """Allowance seconds used today. with_credit also counts bought minutes (for the global ceiling, which protects the API bill)."""
    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(Job.charged_seconds + (func.coalesce(Job.credit_seconds, 0.0) if with_credit else 0.0)), 0.0)).where(Job.created_at >= start)
    t = select(func.coalesce(func.sum(Thumbnail.charged_seconds + (func.coalesce(Thumbnail.credit_seconds, 0.0) if with_credit else 0.0)), 0.0)).where(Thumbnail.created_at >= start)
    a = select(func.coalesce(func.sum(TextAudio.charged_seconds + (func.coalesce(TextAudio.credit_seconds, 0.0) if with_credit else 0.0)), 0.0)).where(TextAudio.created_at >= start)
    if user_id is not None:
        q = q.where(Job.user_id == user_id)
        t = t.where(Thumbnail.user_id == user_id)
        a = a.where(TextAudio.user_id == user_id)
    return float(s.execute(q).scalar_one()) + float(s.execute(t).scalar_one()) + float(s.execute(a).scalar_one())


def month_start():
    return utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def used_seconds_month(s, user_id: int | None = None) -> float:
    q = select(func.coalesce(func.sum(Job.charged_seconds), 0.0)).where(Job.created_at >= month_start())
    t = select(func.coalesce(func.sum(Thumbnail.charged_seconds), 0.0)).where(Thumbnail.created_at >= month_start())
    a = select(func.coalesce(func.sum(TextAudio.charged_seconds), 0.0)).where(TextAudio.created_at >= month_start())
    if user_id is not None:
        q = q.where(Job.user_id == user_id)
        t = t.where(Thumbnail.user_id == user_id)
        a = a.where(TextAudio.user_id == user_id)
    return float(s.execute(q).scalar_one()) + float(s.execute(t).scalar_one()) + float(s.execute(a).scalar_one())   # thumbnails use the same credits


FAIL_STREAK = int(os.getenv("FAIL_STREAK", "5"))            # this many failed / cancelled videos IN A ROW (a finished video resets it) ...
FAIL_BLOCK_HOURS = float(os.getenv("FAIL_BLOCK_HOURS", "3"))  # ... = no new video until this long after the last one


def failure_wait_seconds(s, user_id: int) -> float:
    """Seconds this user must wait before starting another video (0 = free to go). Failed / cancelled videos are refunded to the user,
    but Google does not refund us, so a long unbroken run of them (spam, or something badly wrong) pauses the account for a few hours."""
    q = select(Job.status, Job.finished_at).where(Job.user_id == user_id, Job.status.in_(("done", "error", "cancelled")))
    reset = s.execute(select(User.fail_reset_at).where(User.id == user_id)).scalar_one_or_none()
    if reset is not None:   # an admin approved an unlock request: only videos that ended after it count
        q = q.where(Job.finished_at > reset)
    rows = s.execute(q.order_by(Job.finished_at.desc()).limit(max(FAIL_STREAK, 1))).all()
    if FAIL_STREAK <= 0 or len(rows) < FAIL_STREAK or any(r[0] == "done" for r in rows):
        return 0.0
    last = rows[0][1]
    last = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
    return max(0.0, (last + timedelta(hours=FAIL_BLOCK_HOURS) - utcnow()).total_seconds())


def active_jobs(s, user_id: int) -> int:
    """Videos queued / running for this user. The parts of a Pro Long video count as ONE video together (they run side by side)."""
    rows = s.execute(select(Job.params).where(Job.user_id == user_id, Job.status.in_(("queued", "running")))).scalars().all()
    longs = {(p or {}).get("long_id") for p in rows if (p or {}).get("long_id")}
    return sum(1 for p in rows if not (p or {}).get("long_id")) + len(longs)
