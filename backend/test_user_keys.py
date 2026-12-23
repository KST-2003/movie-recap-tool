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
os.environ.setdefault("EDGE_TTS", "0")   # these checks are about the Azure / Nara rules: the free Edge route has its own test
import subprocess
import tempfile
from datetime import timedelta, timezone
from sqlalchemy import update

tmp = tempfile.mkdtemp()
os.environ.update(AZURE_STANDARD_VOICES="1", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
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
import plan_credits  # noqa: E402
import nara_tts  # noqa: E402
import pipeline  # noqa: E402
import text_models  # noqa: E402
import usage  # noqa: E402
import user_keys  # noqa: E402
REAL_TEST = user_keys.test   # the sections below replace user_keys.test; the last section checks the real one
from db import AuditLog, Job, Session, User, utcnow  # noqa: E402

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
        if name == "grace":   # paid plan ended 2 days ago: a Free account that is not activated (credits only, our key)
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
check(user_keys.needed(U["grace"]) and not user_keys.in_use(U["grace"]), "a paid plan past its end date is a Free account: key box only after activation (owner, 2026-12-05)")
check(not user_keys.needed(U["boss"]), "an admin does not")
me = c.get("/api/auth/me", headers=H["free"]).json()
check(me.get("gemini_key", {}).get("needed") is True and me["gemini_key"]["set"] is False, "/me tells a Free user that a key is needed and none is set")
check("gemini_key" not in c.get("/api/auth/me", headers=H["plus"]).json(), "/me of a paid user has no key section")

# ---------------------------------------------------------------- 2. activation (owner, 2026-12-03 evening)
r = upload()
check(r.status_code == 402 and r.json()["detail"] == user_keys.NOT_ACTIVATED, "a Free account the admin has not activated makes nothing")
me = c.get("/api/auth/me", headers=H["free"]).json()
check(me["gemini_key"]["activated"] is False and me["gemini_key"]["can_edit"] is False, "/me: not activated, no key box")
check(c.put("/api/gemini-key", json={"key": KEY}, headers=H["free"]).json().get("detail") == user_keys.NOT_ACTIVATED, "it cannot save a key before activation")
from admin import settings as S  # noqa: E402
S.update(free_activation_credits=300)
r = c.patch(f"/api/admin/users/{U['free'].id}", json={"free_activate": True}, headers=H["boss"])
check(r.status_code == 200 and r.json()["free_activated"] is True, "the admin activates it (after the 500 THB entry payment)")
check(abs(user("free").credit_seconds - 300 * 60) < 1e-6, "...and the activation credits from admin Settings are added (300)")
c.patch(f"/api/admin/users/{U['free'].id}", json={"free_activate": True}, headers=H["boss"])
check(abs(user("free").credit_seconds - 300 * 60) < 1e-6, "activating twice does not add the credits twice")
S.update(free_activation_credits=None)
check(S.free_activation_credits() == 10, "the activation credits default to 10")
check(c.patch(f"/api/admin/users/{U['plus'].id}", json={"free_activate": False}, headers=H["boss"]).status_code == 200, "nothing to take back on a paid account")
r = upload()
check(r.status_code == 402 and r.json()["detail"] == user_keys.NEED_KEY, "activated but no key: still nothing (never our key)")

# ---------------------------------------------------------------- 2b. saving, testing and the lock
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
check(body["locked"] is True and body["can_edit"] is False, "...and it is locked from now on")
check(KEY not in r.text and KEY not in c.get("/api/gemini-key", headers=H["free"]).text and KEY not in c.get("/api/auth/me", headers=H["free"]).text,
      "the key itself is never sent back")
u = user("free")
check(u.gemini_key_enc and KEY not in u.gemini_key_enc and user_keys.decrypt(u.gemini_key_enc) == KEY, "stored encrypted, and decrypts to the same key")
check(user_keys.used_today(u) == 1, "the test request counts toward the key's day")
OTHER = "AIzaSyOTHER-good-key-00000000000000zzzz"
r = c.put("/api/gemini-key", json={"key": OTHER}, headers=H["free"])
check(r.status_code == 403 and r.json()["detail"] == user_keys.KEY_LOCKED, "the user cannot change a locked key")
check(c.delete("/api/gemini-key", headers=H["free"]).status_code == 403, "...nor remove it")
r = c.patch(f"/api/admin/users/{U['free'].id}", json={"key_change": True}, headers=H["boss"])
check(r.status_code == 200 and r.json()["key_change"] is True, "the admin allows a key change")
user_keys.test = lambda k: (False, user_keys.ERR_INVALID)
r = c.put("/api/gemini-key", json={"key": "AIzaSyOTHER-bad-key-000000000000000zzzz"}, headers=H["free"])
check(r.status_code == 400 and user_keys.decrypt(user("free").gemini_key_enc) == KEY, "a new key that fails: the old working key stays")
user_keys.test = lambda k: (True, None)
r = c.put("/api/gemini-key", json={"key": KEY}, headers=H["free"])
check(r.status_code == 200 and r.json()["locked"] is True and user("free").gemini_key_editable is False, "a new key that passes: saved and locked again (one change)")
user_keys.test = lambda k: (False, user_keys.ERR_INVALID)
r = c.post("/api/gemini-key/test", headers=H["free"]).json()
check(r["ok"] is False and r["status"] == "failed" and r["message"] == user_keys.ERR_INVALID, "re-testing the saved key records the failure")
r = upload()
check(r.status_code == 402 and r.json()["detail"] == user_keys.KEY_FAILED, "a key that failed: nothing can be made (no fallback to our key or credits)")
v = c.get("/api/gemini-key", headers=H["free"]).json()
check(v["locked"] is True and v["can_edit"] is False, "a failed re-test does NOT unlock the key")
user_keys.test = lambda k: (True, None)
r = c.put("/api/gemini-key", json={"key": OTHER}, headers=H["free"])
check(r.status_code == 403 and r.json()["detail"] == user_keys.KEY_LOCKED, "...the user still cannot save another key")
check(c.delete("/api/gemini-key", headers=H["free"]).status_code == 403, "...nor remove the failed key (only the admin can allow a change)")
user_keys.test = lambda k: (True, None)
check(c.post("/api/gemini-key/test", headers=H["free"]).json()["status"] == "ok", "testing again after fixing it: ok")

# ---------------------------------------------------------------- 3. can the key cover the video, the daily video cap, credits
need30, need300 = user_keys.estimate(30), user_keys.estimate(300)
check(0 < need30 < need300 < 60, f"estimate grows with length (30 s: {need30}, 300 s: {need300} requests)")
r = upload()
check(r.status_code == 200, f"upload with a working key: accepted ({r.status_code} {r.text[:100]})")
with Session() as s:
    j1 = s.get(Job, r.json()["job_id"])
    check(j1.params.get("user_key") is True and j1.params.get("user_key_requests") == need30, "the video is marked as own-key and reserves its requests")
    check(j1.charged_seconds == 0 and j1.credit_seconds == 0, "a Nara video on the Free plan uses no credits")
left = c.get("/api/gemini-key", headers=H["free"]).json()
check(left["reserved"] == need30 and left["left"] == 30 - left["used_today"] - need30, f"Profile shows used + reserved + left ({left['used_today']} used, {left['reserved']} reserved, {left['left']} left)")
r = upload(sec=300)
check(r.status_code == 402 and r.json()["detail"] == user_keys.NOT_ENOUGH, "a 5-min video needing more than the key has left today: refused")
S.update(user_key_daily_requests=10000)
r = upload(voice_type="Kore")   # Moe Moe (Azure): 3 credits a minute, paid from the activation credits; the text still on the user's key
check(r.status_code == 200, f"Free plan may use Moe Moe with credits ({r.status_code} {r.text[:80]})")
with Session() as s:
    j = s.get(Job, r.json()["job_id"])
    check(j.params.get("user_key") is True and abs(j.credit_seconds - 30 * 3) < 1e-6, "...charged 1.5 credits from the bought / gift credits, text on the user's key")
r = upload(voice_quality="premium", voice_type="Kore")
check(r.status_code == 200, f"Free plan may use the High quality voice with credits ({r.status_code} {r.text[:80]})")
with Session() as s:
    check(abs(s.get(Job, r.json()["job_id"]).credit_seconds - 30 * 8) < 1e-6, "...8 credits a minute")
me = c.get("/api/auth/me", headers=H["free"]).json()
check("free_video" not in me and me["usage_by_key"] is True, "/me: no daily video-minute cap on the Free plan any more (owner, 2026-12-04)")
with Session() as s:
    s.query(User).filter_by(id=U["free"].id).update({"credit_seconds": 0.0})
    s.commit()
for i in range(4):   # 4 x 5 min = 20 min today, no credits: Nara on the own key is never capped
    r = upload(sec=300)
    with Session() as s:
        j = s.get(Job, r.json()["job_id"]) if r.status_code == 200 else None
    check(j is not None and j.credit_seconds == 0 and j.charged_seconds == 0 and not j.params.get("trimmed_reason"),
          f"Nara video {i + 1} (5 min, no credits left): accepted and free ({r.status_code} {r.text[:80]})")
r = upload(output="subtitles")
with Session() as s:
    j = s.get(Job, r.json()["job_id"]) if r.status_code == 200 else None
check(j is not None and j.credit_seconds == 0 and j.params.get("credit_rate") == 0, "subtitles only on the Free plan: free too")
r = upload(voice_type="Kore")
check(r.status_code == 402 and r.json()["detail"] == main.plans.FREE_PAID_VOICE, "Moe Moe with no credits: refused (costs us money)")
r = upload(voice_quality="premium", voice_type="Kore")
check(r.status_code == 402 and r.json()["detail"] == main.plans.FREE_PAID_VOICE, "High quality with no credits: refused")
with Session() as s:
    s.query(User).filter_by(id=U["free"].id).update({"credit_seconds": 20.0 * 3})   # 20 s of Moe Moe at 3 a minute
    s.commit()
r = upload(voice_type="Kore")
with Session() as s:
    j = s.get(Job, r.json()["job_id"]) if r.status_code == 200 else None
check(j is not None and j.params.get("trimmed_reason") == "free_day" and 18 <= j.params["video_seconds"] <= 22,
      f"credits for only 20 s of Moe Moe: the video is cut to what they cover ({j.params.get('video_seconds') if j else r.text[:80]})")
check(user("free").credit_seconds < 1, "...and the credits are used up")
S.update(user_key_daily_requests=None)
r = upload(who="trial")
check(r.status_code == 200, "the trial login still makes videos on our key")
with Session() as s:
    check(not s.get(Job, r.json()["job_id"]).params.get("user_key"), "...and its video is not marked own-key")
r = upload(who="grace")
check(r.status_code == 402 and r.json()["detail"] == user_keys.NOT_ACTIVATED, "a paid plan past its end date, no credits: refused (activate or top up)")
with Session() as s:
    s.get(User, U["grace"].id).credit_seconds = 100 * 60
    s.commit()
r = upload(who="grace")
check(r.status_code == 200, f"...with bought credits it makes videos on OUR key ({r.status_code} {r.text[:90]})")
with Session() as s:
    j = s.get(Job, r.json()["job_id"])
    check(not j.params.get("user_key") and j.credit_seconds == 30 * 2, "...not own-key, Nara at the normal 2 credits a minute")
    j.status = "done"
    s.commit()
user_keys.mark_blocked(U["free"].id)
r = upload()
check(r.status_code == 402 and r.json()["detail"] == user_keys.KEY_USED_UP, "after Google said the key's day is used up: nothing until the reset")
with Session() as s:
    s.query(User).filter_by(id=U["free"].id).update({"gemini_key_blocked_day": "2000-01-01"})
    s.commit()
r = upload()
check(r.status_code != 402 or r.json()["detail"] != user_keys.KEY_USED_UP, f"a block from an earlier day no longer counts ({r.status_code} {r.text[:90]})")
free_plan = [p for p in c.get("/api/plans", headers=H["free"]).json()["plans"] if p["id"] == "free"][0]
check(free_plan.get("usage") == "key" and free_plan["minutes_day"] is None and free_plan["rates"]["standard"] == 0 and free_plan["rates"]["subtitles"] == 0, "the plans list: Free = no daily cap, your key, Nara + subtitles free")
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
def _quota(model):
    return QuotaErr(f"429 RESOURCE_EXHAUSTED: Quota exceeded for metric generate_content_free_tier_requests, limit: 20, model: {model}, "
                    "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")


calls = []
def _one_spent(model, thinking):   # 2026-12-21: only one model's day is used up, the others still answer
    calls.append(model)
    if model == user_keys.MODELS[0]:
        raise _quota(model)
    return "ok"
r, m = text_models.generate(_one_spent, label="t")
check(r == "ok" and m == user_keys.MODELS[1] and calls == user_keys.MODELS[:2], f"one model used up: the next model answers ({calls})")
check(not user_keys.blocked(user("free")), "...and the key is NOT blocked")
check(not user("free").gemini_key_limit and user_keys.limit_for(user("free")) == 30, "...and one model's 'limit: 20' does not lower the key's limit")
calls = []
try:
    text_models.generate(lambda model, thinking: calls.append(model) or (_ for _ in ()).throw(_quota(model)), label="t")
    check(False, "should stop")
except user_keys.KeyFailed:
    check(calls == user_keys.MODELS[1:],
          f"every model used up: the video stops after one request per model still open, no waiting ({calls})")
check(user_keys.blocked(user("free")), "...and the key is blocked until the reset")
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

# ---------------------------------------------------------------- 6. editing on the Free plan needs the working key too
check(c.get("/api/admin/settings", headers=H["boss"]).json().get("free_activation_credits") == 10, "activation credits are an admin setting")

# ---------------------------------------------------------------- 7. activation is for ONE month (owner, 2026-12-04)
import plans  # noqa: E402
with Session() as s:
    s.add(User(email="monthly", password_hash=auth.hash_password(PW), daily_minutes=0, monthly_minutes=0, plan="free", credit_seconds=5 * 60))
    s.commit()
    mid = s.query(User).filter_by(email="monthly").one().id
    H["monthly"] = {"Authorization": f"Bearer {auth.make_token(s.get(User, mid))}"}
U["monthly"] = user("monthly")
r = c.patch(f"/api/admin/users/{mid}", json={"free_activate": True}, headers=H["boss"]).json()
m = user("monthly")
until = m.free_active_until if m.free_active_until.tzinfo else m.free_active_until.replace(tzinfo=timezone.utc)
check(r["free_activated"] is True and 27 <= (until - utcnow()).days <= 31, "activation lasts one month")
check(abs(m.credit_seconds - 15 * 60) < 1e-6 and abs(m.activation_credit_seconds - 10 * 60) < 1e-6, "...and adds 10 activation credits (5 bought stay)")
g = c.get("/api/gemini-key", headers=H["monthly"]).json()
check(g["activated"] and g["can_edit"] and g["active_until"] and g["activation_credits"] == 10, "/gemini-key shows the month and the activation credits")
user_keys.test = lambda k: (True, None)
check(c.put("/api/gemini-key", json={"key": KEY}, headers=H["monthly"]).status_code == 200, "the user adds a key during the month")
check(c.get("/api/auth/me", headers=H["monthly"]).json()["usage_by_key"] is True, "...and its videos run on the own key")
with Session() as s:   # spend 4 credits: activation credits go first
    s.execute(update(User).where(User.id == mid).values(**plan_credits.take_values(240)))
    s.commit()
check(abs(user("monthly").activation_credit_seconds - 6 * 60) < 1e-6, "spending uses the activation credits first")
with Session() as s:   # the month ends
    s.get(User, mid).free_active_until = utcnow() - timedelta(minutes=1)
    s.commit()
me = c.get("/api/auth/me", headers=H["monthly"]).json()
m = user("monthly")
check(m.gemini_key_enc is None and m.free_activated_at is None and m.free_active_until is None, "after the month: the key is removed and activation ends")
check(abs(m.credit_seconds - 5 * 60) < 1e-6 and m.activation_credit_seconds == 0, "...the 6 unused activation credits expire, the 5 bought stay")
check(me["gemini_key"]["activated"] is False and me["gemini_key"]["can_edit"] is False and me["usage_by_key"] is False, "...the key box is gone")
check(c.put("/api/gemini-key", json={"key": KEY}, headers=H["monthly"]).json().get("detail") == user_keys.ENDED, "...and a key cannot be added (the text says the month ended)")
with Session() as s:
    check(s.query(AuditLog).filter_by(action="free.lapse", target_id=str(mid)).count() == 1, "...written in the audit log")
r = upload(who="monthly")
check(r.status_code == 200, f"bought credits still make videos, on our key ({r.status_code} {r.text[:90]})")
with Session() as s:
    j = s.get(Job, r.json()["job_id"])
    check(not j.params.get("user_key") and abs(j.credit_seconds - 60) < 1e-6, "...at the normal rate (Nara 2 a minute)")
    j.status = "done"
    s.add(j)
    s.get(User, mid).credit_seconds = 0
    s.commit()
r = upload(who="monthly")
check(r.status_code == 402 and r.json()["detail"] == user_keys.ENDED, "no credits and the month ended: ask the admin to renew (or top up)")
c.patch(f"/api/admin/users/{mid}", json={"free_activate": True}, headers=H["boss"])
m = user("monthly")
check(user_keys.activated(m) and abs(m.credit_seconds - 10 * 60) < 1e-6 and m.gemini_key_editable, "the admin activates again: a new month, 10 credits, the key box opens")
c.patch(f"/api/admin/users/{mid}", json={"free_activate": False}, headers=H["boss"])
m = user("monthly")
check(not user_keys.activated(m) and m.credit_seconds == 0 and m.activation_credit_seconds == 0, "turning activation off takes the activation credits back")
with Session() as s:
    busy = s.get(User, mid)
    busy.free_activated_at, busy.free_active_until, busy.gemini_key_enc = utcnow(), utcnow() - timedelta(minutes=1), user_keys.encrypt(KEY)
    s.add(Job(id="busy0000mo", user_id=mid, status="running", params={"user_key": True}, data={}))
    s.commit()
check(plans.lapse_free(mid) is False and user("monthly").gemini_key_enc, "the key is not removed while an own-key video is still running")

# ---------- 8. the key test tries every own-key model before it gives up (2026-12-11: 2 of 3 models answered 503) ----------
class _Resp:
    text, candidates = "OK", [1]


def _fake_client(answers):
    asked = []

    class _Models:
        def generate_content(self, model, config=None, **kw):
            asked.append(model)
            a = answers.get(model)
            if a == "no-thinking-off":
                if getattr(config, "thinking_config", None) is not None:
                    raise Exception("400 INVALID_ARGUMENT. Request contains an invalid argument.")
                a = None
            if isinstance(a, Exception):
                raise a
            return _Resp()

    class _C:
        models = _Models()
    return (lambda key, timeout: _C()), asked


BUSY = Exception("503 UNAVAILABLE. This model is currently experiencing high demand.")
saved_client, saved_models = user_keys._client, user_keys.MODELS
user_keys.MODELS = ["m1", "m2", "m3"]
try:
    user_keys._client, asked = _fake_client({"m1": BUSY, "m3": BUSY})
    check(REAL_TEST(KEY) == (True, None) and asked == ["m1", "m2"], "first model busy, second answers: the key is accepted")
    user_keys._client, asked = _fake_client({"m1": BUSY, "m2": BUSY, "m3": BUSY})
    check(REAL_TEST(KEY) == (False, user_keys.ERR_BUSY) and asked == ["m1", "m2", "m3"], "all models busy: 'busy', after trying all three")
    user_keys._client, asked = _fake_client({"m1": Exception("400 API key not valid. Please pass a valid API key.")})
    check(REAL_TEST(KEY) == (False, user_keys.ERR_INVALID) and asked == ["m1"], "an invalid key stops at the first model")
    zero = Exception("429 RESOURCE_EXHAUSTED Quota exceeded for metric: generate_content_free_tier_requests, limit: 0, model: x")
    user_keys._client, asked = _fake_client({"m1": zero, "m2": zero, "m3": zero})
    check(REAL_TEST(KEY) == (False, user_keys.ERR_NO_FREE), "'limit: 0' everywhere: says the key gets no free requests (not 'busy')")
    user_keys._client, asked = _fake_client({"m1": zero, "m2": BUSY, "m3": zero})
    check(REAL_TEST(KEY) == (False, user_keys.ERR_BUSY), "mixed answers: the most hopeful reason (busy) is shown")
    user_keys._client, asked = _fake_client({"m1": BUSY, "m2": "no-thinking-off"})
    check(REAL_TEST(KEY) == (True, None) and asked == ["m1", "m2", "m2"], "a model refusing 'thinking off' (400) is asked again without it and accepts the key")
finally:
    user_keys._client, user_keys.MODELS = saved_client, saved_models
# ---------------------------------------------------------------- admin adds / tests a user's key (owner, 2026-12-22)
from db import AuditLog  # noqa: E402
ADMIN_KEY = "AIzaSyADMIN-added-key-00000000000000wxyz"
with Session() as s:
    s.add(User(email="helper", password_hash=auth.hash_password(PW), is_admin=True, plan="free"))
    s.add(User(email="newfree", password_hash=auth.hash_password(PW), daily_minutes=1000, monthly_minutes=100000, plan="free"))
    s.commit()
    for n in ("helper", "newfree"):
        u = s.query(User).filter_by(email=n).one()
        H[n], U[n] = {"Authorization": f"Bearer {auth.make_token(u)}"}, u
nid = U["newfree"].id
user_keys.test = lambda k: (True, None)
r = c.put(f"/api/admin/users/{nid}/gemini-key", json={"key": ADMIN_KEY}, headers=H["helper"])
check(r.status_code == 400 and "Activate" in r.text, "admin key: a Free account must be activated first")
c.patch(f"/api/admin/users/{nid}", json={"free_activate": True}, headers=H["boss"])
check(c.put(f"/api/admin/users/{nid}/gemini-key", json={"key": ADMIN_KEY}, headers=H["newfree"]).status_code == 403, "admin key: users cannot call the admin route")
user_keys.test = lambda k: (False, user_keys.ERR_INVALID)
r = c.put(f"/api/admin/users/{nid}/gemini-key", json={"key": ADMIN_KEY}, headers=H["helper"])
check(r.status_code == 400 and r.json()["detail"] == user_keys.ERR_INVALID and not user("newfree").gemini_key_enc, "admin key: a key that fails is not saved")
user_keys.test = lambda k: (True, None)
r = c.put(f"/api/admin/users/{nid}/gemini-key", json={"key": ADMIN_KEY}, headers=H["helper"])
nf = user("newfree")
check(r.status_code == 200 and r.json()["gemini_key"]["last4"] == "wxyz" and ADMIN_KEY not in r.text, "admin key: test & save works, the key is never sent back")
check(user_keys.decrypt(nf.gemini_key_enc) == ADMIN_KEY and nf.gemini_key_enc != ADMIN_KEY and user_keys.locked(nf), "admin key: stored encrypted and locked")
check(c.put("/api/gemini-key", json={"key": KEY}, headers=H["newfree"]).status_code == 403, "admin key: the user cannot replace a locked key without permission")
check(c.get("/api/gemini-key", headers=H["newfree"]).json()["set"] is True, "admin key: the user's Profile shows the key as added")
user_keys.test = lambda k: (False, user_keys.ERR_QUOTA)
r = c.post(f"/api/admin/users/{nid}/gemini-key/test", headers=H["helper"])
check(r.status_code == 200 and r.json()["ok"] is False and r.json()["message"] == user_keys.ERR_QUOTA and user("newfree").gemini_key_status == "failed", "admin key: re-test keeps the result")
with Session() as s:
    rows = [a.details for a in s.query(AuditLog).filter_by(action="user.gemini_key").all()]
check([d["action"] for d in rows] == ["save", "test"] and all(ADMIN_KEY not in str(d) for d in rows), "admin key: audited without the key")
check(c.put(f"/api/admin/users/{U['boss'].id}/gemini-key", json={"key": ADMIN_KEY}, headers=H["helper"]).status_code in (400, 403), "admin key: not for the owner / admin accounts")
check(c.put(f"/api/admin/users/{U['plus'].id}/gemini-key", json={"key": ADMIN_KEY}, headers=H["helper"]).status_code == 400, "admin key: not for paid plans")

# ---------------------------------------------------------------- the end of a Free month is shown, not "never activated" (owner, 2026-12-22)
with Session() as s:
    s.add(User(email="lapser", password_hash=auth.hash_password(PW), daily_minutes=1000, monthly_minutes=100000, plan="free"))
    s.commit()
    lu = s.query(User).filter_by(email="lapser").one()
    H["lapser"], lid = {"Authorization": f"Bearer {auth.make_token(lu)}"}, lu.id
view = lambda: c.get("/api/gemini-key", headers=H["lapser"]).json()
row = lambda: next(u for u in c.get("/api/admin/users?q=lapser", headers=H["boss"]).json()["items"] if u["id"] == lid)
check(view()["ended_at"] is None and row()["free_ended_at"] is None, "end date: none for an account never activated")
c.patch(f"/api/admin/users/{lid}", json={"free_activate": True}, headers=H["boss"])
check(view()["ended_at"] is None and row()["free_activated"] is True, "end date: none while active")
past = utcnow() - timedelta(days=1)
with Session() as s:
    s.get(User, lid).free_active_until = past
    s.commit()
check(row()["free_ended_at"] is not None and row()["free_activated"] is False, "end date: the admin sees it even before the cleanup ran")
v = view()   # the user's request runs the cleanup (plans.lapse_free)
ended = user("lapser").free_ended_at
check(ended is not None and abs((ended.replace(tzinfo=None) - past.replace(tzinfo=None)).total_seconds()) < 2 and v["ended_at"] and v["activated"] is False,
      "end date: kept after the month's cleanup (= the month's end)")
check(row()["free_ended_at"] is not None, "end date: still shown in the admin list after the cleanup")
check(user_keys.not_active_text(user("lapser")) == user_keys.ENDED, "end date: the refusal text says the month ENDED (not 'not active yet')")
c.patch(f"/api/admin/users/{lid}", json={"free_activate": True}, headers=H["boss"])
check(user("lapser").free_ended_at is None and view()["ended_at"] is None, "end date: cleared by the next activation")
c.patch(f"/api/admin/users/{lid}", json={"free_activate": False}, headers=H["boss"])
e2 = user("lapser").free_ended_at
check(e2 is not None and abs((utcnow().replace(tzinfo=None) - e2.replace(tzinfo=None)).total_seconds()) < 60, "end date: 'End now' by the admin = today")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
