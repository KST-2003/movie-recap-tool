"""Offline test: Free plan videos run on the user's OWN Gemini API key (user_keys.py, 2026-12-03).
Real-life scenarios:
  1. Who needs a key: a Free account yes; a trial (shared) login, a paid plan, a paid plan in its grace days and admins no.
  2. Profile: a key that fails the test is not saved (the old one stays); a working key is saved ENCRYPTED, only its last 4 come back.
  3. Upload: no key / a failed key / a key Google blocked today / not enough requests left = refused with a user text, before anything is
     charged; with a working key the video reserves its estimated requests, and a second video counts the first one's reservation.
  4. While the video runs: every Gemini text request goes through the user's key (its own client, free-tier models only), is paced and
     counted; Google's "per day" answer stops the video at once and blocks the key until the reset; our key's cooldowns are untouched;
     the tokens are recorded as costing us nothing.
  5. The user sees a clear notice when their key stops a video.
Run: python test_user_keys.py"""
import os
import subprocess
import tempfile
from datetime import timedelta

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="",
                  MAX_ACTIVE_JOBS_PER_USER="20", TRUST_PROXY="1", MAX_VIDEO_MINUTES="10", NARA_MODEL_DIR=f"{tmp}/nara-none",
                  USER_KEY_DAILY_REQUESTS="30", USER_KEY_RPM="3", GEMINI_API_KEY="OUR-OWN-KEY-1234567890")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)
from fastapi.testclient import TestClient  # noqa: E402
import auth  # noqa: E402
import db  # noqa: E402
import gemini_tts  # noqa: E402
import jobs_queue  # noqa: E402
import main  # noqa: E402
import nara_tts  # noqa: E402
import pipeline  # noqa: E402
import text_models  # noqa: E402
import usage  # noqa: E402
import user_keys  # noqa: E402
from db import Job, Session, User, utcnow  # noqa: E402

jobs_queue.enqueue = lambda job_id: None
nara_tts.enabled = lambda: True
nara_tts.available = lambda: list(nara_tts.VOICE_IDS)
FAILS = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def make(path, seconds):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s=160x120:r=5:d={seconds}", "-f", "lavfi", "-i",
                    f"sine=frequency=300:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", path], check=True)


V = {}
for sec in (30, 300):
    make(f"{tmp}/v{sec}.mp4", sec)
    V[sec] = open(f"{tmp}/v{sec}.mp4", "rb").read()

PW = "secret-pass-1"
with Session() as s:
    for name, plan in (("free", "free"), ("trial", "free"), ("plus", "plus"), ("grace", "plus")):
        u = User(email=name, password_hash=auth.hash_password(PW), daily_minutes=1000, monthly_minutes=100000, plan=plan)
        if name == "trial":
            u.is_trial = True
        if name == "grace":   # paid plan ended 2 days ago: Free for the 7 grace days
            u.expires_at = utcnow() - timedelta(days=2)
        s.add(u)
    s.add(User(email="boss", password_hash=auth.hash_password(PW), is_admin=True, is_superadmin=True, plan="free"))
    s.commit()
    H = {u.email: {"Authorization": f"Bearer {auth.make_token(u)}"} for u in s.query(User).all()}
    U = {u.email: u for u in s.query(User).all()}
c = TestClient(main.app, raise_server_exceptions=False)
KEY = "AIzaSyTEST-user-key-0000000000000abcd"


def upload(who="free", sec=30, **form):
    data = {"voice_type": "nara:ko-banyar", "fit_translation": "false", "resolution": "720", "voice_quality": "standard", **form}
    return c.post("/api/jobs", headers=H[who], files={"video_file": ("a.mp4", V[sec], "video/mp4")}, data=data)


def user(name):
    with Session() as s:
        return s.query(User).filter_by(email=name).one()


# ---------------------------------------------------------------- 1. who needs a key
check(user_keys.needed(U["free"]), "a Free account needs its own key")
check(not user_keys.needed(U["trial"]), "a trial (shared) login does not (it uses ours)")
check(not user_keys.needed(U["plus"]), "a paid plan does not")
check(not user_keys.needed(U["grace"]), "a paid plan in its grace days (shown as Free) does not")
check(not user_keys.needed(U["boss"]), "an admin does not")
me = c.get("/api/auth/me", headers=H["free"]).json()
check(me.get("gemini_key", {}).get("needed") is True and me["gemini_key"]["set"] is False, "/me tells a Free user that a key is needed and none is set")
check("gemini_key" not in c.get("/api/auth/me", headers=H["plus"]).json(), "/me of a paid user has no key section")

# ---------------------------------------------------------------- 2. saving and testing a key
r = upload(sec=300)   # without a key (owner, 2026-12-03): our key, at most 1 credit a day / 3 a month; a 5-min Nara video = 5 credits
check(r.status_code == 402 and r.json()["detail"] == user_keys.NOKEY_USED_UP.format(d=1, m=3, k=10), "upload without a key, longer than the 1 credit a day: refused, sent to Profile")
me = c.get("/api/auth/me", headers=H["free"]).json()
check(me["free_nokey"] == {"daily": 1, "monthly": 3, "left_seconds": 60} and me["remaining_seconds"] == 60, f"/me shows the no-key allowance ({me.get('free_nokey')})")
r = upload()   # 30 s = 0.5 credit
check(r.status_code == 200, f"a 30 s video without a key: made on OUR key ({r.status_code} {r.text[:80]})")
with Session() as s:
    check(not s.get(Job, r.json()["job_id"]).params.get("user_key"), "...not marked own-key")
check(c.get("/api/auth/me", headers=H["free"]).json()["free_nokey"]["left_seconds"] == 30, "...half of today's credit is left")
check(c.put("/api/gemini-key", json={"key": "short"}, headers=H["free"]).json().get("detail") == user_keys.BAD_FORMAT, "a value that is not a key is refused")
check(c.put("/api/gemini-key", json={"key": KEY}, headers=H["plus"]).status_code == 400, "a paid user cannot save a key (not used for them)")
tested = []
user_keys.test = lambda k: (tested.append(k), (False, user_keys.ERR_INVALID))[1]
r = c.put("/api/gemini-key", json={"key": KEY}, headers=H["free"])
check(r.status_code == 400 and r.json()["detail"] == user_keys.ERR_INVALID and tested == [KEY], "a key Google calls invalid: the test's reason is shown")
check(user("free").gemini_key_enc is None, "...and it is NOT saved")
user_keys.test = lambda k: (True, None)
r = c.put("/api/gemini-key", json={"key": "  " + KEY + " "}, headers=H["free"])
body = r.json()
check(r.status_code == 200 and body["ok"] and body["last4"] == "abcd" and body["status"] == "ok", "a working key is saved; only its last 4 come back")
check(KEY not in r.text and KEY not in c.get("/api/gemini-key", headers=H["free"]).text and KEY not in c.get("/api/auth/me", headers=H["free"]).text,
      "the key itself is never sent back")
u = user("free")
check(u.gemini_key_enc and KEY not in u.gemini_key_enc and user_keys.decrypt(u.gemini_key_enc) == KEY, "stored encrypted, and decrypts to the same key")
check(user_keys.used_today(u) == 1, "the test request counts toward the key's day")
user_keys.test = lambda k: (False, user_keys.ERR_INVALID)
r = c.put("/api/gemini-key", json={"key": "AIzaSyOTHER-bad-key-000000000000000zzzz"}, headers=H["free"])
check(r.status_code == 400 and user_keys.decrypt(user("free").gemini_key_enc) == KEY, "a new key that fails: the old working key stays")
r = c.post("/api/gemini-key/test", headers=H["free"]).json()
check(r["ok"] is False and r["status"] == "failed" and r["message"] == user_keys.ERR_INVALID, "re-testing the saved key records the failure")
check(upload(sec=300).json().get("detail") == user_keys.NOKEY_USED_UP.format(d=1, m=3, k=10), "a key that failed its last test counts as no key: the small allowance on our key applies")
user_keys.test = lambda k: (True, None)
check(c.post("/api/gemini-key/test", headers=H["free"]).json()["status"] == "ok", "testing again after fixing it: ok")

# ---------------------------------------------------------------- 3. can the key cover the video
need30, need300 = user_keys.estimate(30), user_keys.estimate(300)
check(0 < need30 < need300 < 60, f"estimate grows with length (30 s: {need30}, 300 s: {need300} requests)")
r = upload()
check(r.status_code == 200, f"upload with a working key: accepted ({r.status_code} {r.text[:100]})")
with Session() as s:
    j1 = s.get(Job, r.json()["job_id"])
    check(j1.params.get("user_key") is True and j1.params.get("user_key_requests") == need30, "the video is marked as own-key and reserves its requests")
left = c.get("/api/gemini-key", headers=H["free"]).json()
check(left["reserved"] == need30 and left["left"] == 30 - 2 - need30, f"Profile shows used + reserved + left ({left['used_today']} used, {left['reserved']} reserved, {left['left']} left)")
r = upload(sec=300)
check(r.status_code == 402 and r.json()["detail"] == user_keys.NOT_ENOUGH, "a 5-min video needing more than the key has left today: refused")
with Session() as s:
    check(sum(1 for j in s.query(Job).filter_by(user_id=U["free"].id) if (j.params or {}).get("user_key")) == 1, "...nothing was created or charged for it")
r = upload(who="trial")
check(r.status_code == 200, "the trial login still makes videos on our key")
with Session() as s:
    check(not s.get(Job, r.json()["job_id"]).params.get("user_key"), "...and its video is not marked own-key")
check(upload(who="grace").status_code == 200, "a paid plan in its grace days makes videos without a key")
user_keys.mark_blocked(U["free"].id)
r = upload()
check(r.status_code == 200, "after Google said the key's day is used up: the last half credit of today runs on our key")
with Session() as s:
    check(not s.get(Job, r.json()["job_id"]).params.get("user_key"), "...not on the blocked key")
check(upload().json().get("detail") == user_keys.NOKEY_USED_UP.format(d=1, m=3, k=10), "...and the next one is refused: today's no-key credit is used")
with Session() as s:
    s.query(User).filter_by(id=U["free"].id).update({"gemini_key_blocked_day": "2000-01-01"})
    s.commit()
check(upload().status_code == 200, "a block from an earlier day no longer counts")
with Session() as s:   # Free on its own key: no minute limit at all, only the key's requests (owner, 2026-12-03)
    s.query(User).filter_by(id=U["free"].id).update({"daily_minutes": 0, "monthly_minutes": 0})
    s.commit()
from admin import settings as S  # noqa: E402
me = c.get("/api/auth/me", headers=H["free"]).json()
check(me["usage_by_key"] is True and me["daily_minutes"] == 10, "Free plan: 10 minutes a day (admin setting), the account's own minutes are ignored")
check(c.get("/api/auth/me", headers=H["plus"]).json()["usage_by_key"] is False, "a paid plan still has its own minute limits")
check(upload().status_code == 200, "a Free user with 0 account minutes still makes a 30 s video (the Free cap applies)")
S.update(free_daily_minutes=0.5, user_key_daily_requests=10000)   # the admin lowers the Free cap: 30 s a day, already used (key has plenty)
r = upload()
check(r.status_code == 402 and "credits" in r.json()["detail"], f"over the Free daily cap set in admin Settings: refused ({r.status_code} {r.json().get('detail')})")
S.update(free_daily_minutes=None, user_key_daily_requests=None)
free_plan = [p for p in c.get("/api/plans", headers=H["free"]).json()["plans"] if p["id"] == "free"][0]
check(free_plan.get("usage") == "key" and free_plan["minutes_day"] == 10, "the plans list says Free = 10 min a day + your key")
S.update(user_key_daily_requests=12)
check(c.get("/api/gemini-key", headers=H["free"]).json()["limit"] == 12, "the key's daily request budget comes from admin Settings")
S.update(user_key_daily_requests=None)

# ---------------------------------------------------------------- 4. while the video runs
# the pipeline sets the key from the database; clients, model order, pacing, counting, cost
pipeline._use_user_key(j1.id)
check(user_keys.current_key() == KEY, "the video's run uses the key saved in Profile")
cl = gemini_tts.get_text_client()
check(cl is not gemini_tts._text_client and cl._api_client.api_key == KEY, "Gemini text client = one made with the user's key, not ours")
check(gemini_tts._get_client()._api_client.api_key == KEY, "the upload / main client too")
seen, sleeps = [], []
user_keys._sleep = lambda w: sleeps.append(w) or user_keys._recent.clear()   # pretend a minute passed
before = user_keys.used_today(user("free"))
for _ in range(4):
    out, m = text_models.generate(lambda model, thinking: seen.append(model) or "ok", label="t")
check(seen == [user_keys.MODELS[0]] * 4, f"free-tier models only, first one used ({seen[0]})")
check(sleeps and user_keys.used_today(user("free")) == before + 4, f"4 requests at USER_KEY_RPM=3: paced (waited once) and all 4 counted")
usage.start("costjob")
class _U:
    prompt_token_count, candidates_token_count, thoughts_token_count, tool_use_prompt_token_count, prompt_tokens_details = 1000, 500, 0, 0, []
class _R:
    usage_metadata = _U()
usage.record_generate_content(_R(), "gemini-3.1-flash-lite")
snap = usage.snapshot("costjob")
check(list(snap) == ["userkey/gemini-3.1-flash-lite"], f"tokens recorded under userkey/ ({list(snap)})")
cost = usage.cost_thb(snap, usd_thb=35.0)
check(cost["thb"] == 0 and cost["complete"], "...priced 0 for us, and the cost counts as complete")


class QuotaErr(Exception):
    pass


QuotaErr.__module__ = "google.genai.errors"
calls = []
try:
    text_models.generate(lambda model, thinking: calls.append(model) or (_ for _ in ()).throw(
        QuotaErr("429 RESOURCE_EXHAUSTED: Quota exceeded for metric generate_requests_per_model_per_day, limit: 500")), label="t")
    check(False, "should stop")
except user_keys.KeyFailed:
    check(len(calls) == 1, "Google's 'per day' answer stops the video at once (no other model, no waiting)")
check(user_keys.blocked(user("free")), "...and the key is blocked until the reset")
check(user("free").gemini_key_limit == 500 and user_keys.limit_for(user("free")) == min(30, 500), "Google's 'limit: 500' is remembered for this key")
check(user_keys.learned_limit(Exception("429 Quota exceeded for metric: generate_content_free_tier_requests, limit: 20, model: x, quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")) == 20,
      "the real daily limit is read from Google's refusal text")
check(user_keys.learned_limit(Exception("429 limit: 15 per minute PerMinute")) is None, "a per-minute refusal is not taken as the daily limit")
user_keys._ctx.set(None)
check(not text_models._cooling(user_keys.MODELS[0]), "our own key is not cooled down by the user's quota")
check(gemini_tts.get_text_client() is gemini_tts._text_client, "outside an own-key video, our own client is used again")

# ---------------------------------------------------------------- 5. what the user reads
check(main.friendly_error("Gemini transcription failed: the user's Gemini key has used its free requests for today") == user_keys.KEY_USED_UP,
      "a video stopped by the key's daily limit says so")
check(main.friendly_error("Recap generation failed: the user's Gemini key is missing (removed or changed after upload)") == user_keys.KEY_GONE,
      "a key removed after upload says so")
with Session() as s:
    s.get(User, U["free"].id).gemini_key_enc = None
    s.commit()
try:
    pipeline._use_user_key(j1.id)
    check(False, "should stop")
except user_keys.KeyFailed:
    check(True, "a video whose key was removed while it waited fails instead of using our key")
r = c.delete("/api/gemini-key", headers=H["free"]).json()
check(r["set"] is False, "Remove key: gone")

# ---------------------------------------------------------------- 6. no key: the MONTHLY no-key cap (admin Settings)
from admin import settings as S  # noqa: E402
S.update(free_nokey_daily_minutes=10, free_nokey_monthly_minutes=1)
with Session() as s:
    nk = User(email="nokey", password_hash="x", daily_minutes=10, monthly_minutes=1000000, plan="free")
    s.add(nk); s.commit()
    H["nokey"] = {"Authorization": f"Bearer {auth.make_token(nk)}"}
codes = [upload(who="nokey").status_code for _ in range(3)]
check(codes == [200, 200, 402], f"no key, 10 a day but 1 a month: two 30 s videos, the third refused by the month cap ({codes})")
check(c.get("/api/admin/settings", headers=H["boss"]).json().get("free_nokey_monthly_minutes") == 1, "the no-key caps are admin settings")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
