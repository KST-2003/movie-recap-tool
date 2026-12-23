"""Offline test: plans (free | plus | pro) and the shared free login's per-device seconds (plans.py, 2026-12-03).
Real-life scenarios:
  1. Voices per plan on a new video: free = Standard only, plus = Standard + GPU narrators, pro = everything; subtitles-only is always allowed.
  2. Editing: free cannot re-render or preview; plus cannot edit a Gemini-voiced video; pro can.
  3. The shared free login: 5 phones sign in, nobody is signed out; each phone has its own 120 s; a 200 s upload is cut to 120 s and the
     result says so; the next upload from that phone is refused with the "used its free 2 minutes" text.
  4. Six uploads fired at the same moment from ONE phone cannot use more than 120 s together.
  5. Per-IP cap: many phones behind one network stop at FREE_IP_SECONDS_PER_DAY.
  6. A free video that never started gives its seconds back; one that started keeps them. The admin can reset a phone's free time.
  7. Accounts made before plans existed are pro; admin plan picker sets limits; audit carries the plan.
  8. A Plus video whose GPU voice fails stops (friendly "couldn't finish" notice) instead of using the Pro-only voices.
Run: python test_plans.py"""
import os
os.environ.setdefault("EDGE_TTS", "0")   # these checks are about the Azure / Nara rules: the free Edge route has its own test
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

tmp = tempfile.mkdtemp()
os.environ.update(AZURE_SPEECH_KEY="k", AZURE_SPEECH_REGION="southeastasia", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out",
                  TTS_PROVIDER="fake", DUB_PROVIDER="gemini", TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", GCP_PROJECT_ID="",
                  GCP_SERVICE_ACCOUNT_FILE="", MAX_ACTIVE_JOBS_PER_USER="20", ALLOW_SIGNUP="true", TRUST_PROXY="1",
                  RUNPOD_API_KEY="test-key", VOXCPM_ENDPOINT_ID="ep1", FREE_DEVICE_SECONDS="120", FREE_IP_SECONDS_PER_DAY="600",
                  MAX_VIDEO_MINUTES="10", NARA_MODEL_DIR=f"{tmp}/nara-none")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)
from fastapi.testclient import TestClient  # noqa: E402
import auth  # noqa: E402
import jobs_queue  # noqa: E402
import main  # noqa: E402
import pipeline  # noqa: E402
import plans  # noqa: E402
from db import AuditLog, Job, Session, User, UserDevice, update_job  # noqa: E402

jobs_queue.enqueue = lambda job_id: None   # nothing really runs: the test is about admission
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
for sec in (30, 60, 200):
    make(f"{tmp}/v{sec}.mp4", sec)
    V[sec] = open(f"{tmp}/v{sec}.mp4", "rb").read()

PW = "secret-pass-1"
with Session() as s:
    for name, plan in (("old", None), ("fr", "free"), ("ff", "free"), ("pl", "plus"), ("pr", "pro")):
        u = User(email=name, password_hash=auth.hash_password(PW), daily_minutes=1000, monthly_minutes=100000)
        if plan:
            u.plan, u.device_limit = plan, 1
        if name == "fr":   # the shared TRIAL login (2026-12-03: per-device minutes moved from the Free plan to trial accounts)
            u.is_trial, u.device_limit, u.trial_device_seconds = True, 0, 120
        if name == "ff":   # a normal Free-plan account: 10 / 10 minutes, one device, its own working Gemini key (user_keys.py)
            u.daily_minutes, u.monthly_minutes = 10, 10
            import user_keys
            u.gemini_key_enc, u.gemini_key_last4, u.gemini_key_status = user_keys.encrypt("AIzaSyTEST-plans-key-00000000000000abcd"), "abcd", "ok"
            from db import utcnow as _now; u.free_activated_at = _now(); u.free_active_until = _now() + __import__("datetime").timedelta(days=30)   # activated by the admin (500 THB entry payment)
        s.add(u)
    s.add(User(email="boss", password_hash=auth.hash_password(PW), is_admin=True, is_superadmin=True, daily_minutes=1000, monthly_minutes=100000))
    s.commit()
    H = {u.email: {"Authorization": f"Bearer {auth.make_token(u)}"} for u in s.query(User).all()}
c = TestClient(main.app, raise_server_exceptions=False)
import nara_tts  # noqa: E402
nara_tts.enabled = lambda: True                       # no model files here: pretend the 4 Nara voices are installed
nara_tts.available = lambda: list(nara_tts.VOICE_IDS)
NARA = "nara:ko-banyar"


def login(name, device, ip="10.0.0.1"):
    r = c.post("/api/auth/login", json={"email": name, "password": PW, "device_id": device}, headers={"X-Forwarded-For": ip})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Forwarded-For": ip}


def upload(headers, sec=30, **form):
    data = {"voice_type": NARA, "fit_translation": "false", "resolution": "720", "voice_quality": "standard", **form}
    return c.post("/api/jobs", headers=headers, files={"video_file": ("a.mp4", V[sec], "video/mp4")}, data=data)


# ---------------------------------------------------------------- 1. voices per plan on a new video
check(upload(H["old"], voice_quality="premium").status_code == 200, "an account made before plans (no plan set) behaves as pro: Gemini voice allowed")
with Session() as s:
    check(s.query(User).filter_by(email="old").one().plan == "pro", "the new column's default for existing accounts is pro")
fr = login("fr", "phone-aaaa-0001")
check(upload(fr, voice_quality="premium").status_code == 403, "trial (Free on our key): a Gemini (High quality) voice is refused")
check(upload(fr, voice_quality="premium", voice_type="NAR-01").status_code == 403, "trial (Free on our key): a GPU narrator is refused")
r = upload(H["pl"], voice_quality="premium")
check(r.status_code == 403 and "Pro plan" in r.json()["detail"], "plus: a Gemini voice is refused with the Pro text")
check(upload(H["pl"], voice_quality="premium", voice_type="NAR-01").status_code == 200, "plus: a GPU narrator is allowed")
check(upload(H["pl"]).status_code == 200, "plus: a Standard voice is allowed")
check(upload(H["pr"], voice_quality="premium").status_code == 200, "pro: a Gemini voice is allowed")
check(upload(H["pr"], voice_quality="premium", voice_type="NAR-01").status_code == 200, "pro: a GPU narrator is allowed")
os.environ["VOXCPM"] = "0"
r = upload(H["pl"], voice_quality="premium", voice_type="NAR-01")
check(r.status_code == 503, "plus: GPU switched off -> refused at upload instead of a Gemini voice")
check(upload(H["pr"], voice_quality="premium", voice_type="NAR-01").status_code == 200, "pro: GPU switched off -> the Gemini standby voice is fine")
del os.environ["VOXCPM"]

# Moe Moe / Ko Ko removed for now (owner, 2026-12-14; default AZURE_STANDARD_VOICES=0): an old "Kore" / "Charon" is voiced by Nara
import standard_voices  # noqa: E402
check(not any(v["id"] in ("Kore", "Charon") for v in standard_voices.voices()), "Moe Moe / Ko Ko are not in the Standard picker")
r = upload(H["ff"], voice_type="Charon")
with Session() as s:
    j = s.get(Job, r.json()["job_id"]) if r.status_code == 200 else None
    check(j is not None and j.params["voice_type"].startswith("nara:") and j.params["credit_rate"] == 0,
          f"free without credits: an old Ko Ko pick becomes a male Nara voice, 0 credits ({r.status_code} {j and j.params['voice_type']})")
os.environ["AZURE_STANDARD_VOICES"] = "1"   # the checks below are the rules for when Moe Moe / Ko Ko come back

# Free plan (own key, owner 2026-12-03 evening): every voice, paid with credits; Nara costs none
r = upload(H["ff"], voice_type="Kore")
check(r.status_code == 402 and "credits" in r.json()["detail"], "free without credits: Moe Moe (3 credits a minute) is refused for credits")
check(upload(H["ff"], voice_quality="premium").status_code == 402, "free without credits: High quality (8 a minute) too")
with Session() as s:
    s.query(User).filter_by(email="ff").update({"credit_seconds": 60.0 * 60})   # 60 credits (gift / top-up)
    s.commit()
check(upload(H["ff"], voice_type="Charon").status_code == 200, "free with credits: Ko Ko (Azure) is allowed")
check(upload(H["ff"], voice_quality="premium").status_code == 200, "free with credits: High quality is allowed")
check(upload(fr, voice_type="Kore").status_code == 403, "trial (Free on our key): Moe Moe stays refused")
r = upload(H["ff"])
check(r.status_code == 200, f"free: a Nara voice is allowed ({r.status_code} {r.text[:120]})")
check(upload(H["pl"], voice_type="Kore").status_code == 200, "plus: Moe Moe stays allowed")
del os.environ["AZURE_STANDARD_VOICES"]
with Session() as s:
    j = s.get(Job, r.json()["job_id"])
    check(j.charged_seconds == 0 and j.credit_seconds == 0 and "free_seconds" not in j.params, "free: a Nara video uses no credits, no per-device seconds")
r = upload(H["ff"], 30, mode="full")
with Session() as s:
    j = s.get(Job, r.json()["job_id"]) if r.status_code == 200 else None
check(j is not None and j.params.get("nara_full") and nara_tts.job_uses_nara(j.params), "free: a full movie is voiced with Nara, not Moe Moe / Ko Ko")
check("free" not in c.get("/api/auth/me", headers=H["ff"]).json(), "free account: no per-device time in /me")
fa = login("ff", "ff-phone-1")
fb = login("ff", "ff-phone-2")
check(c.get("/api/auth/me", headers=fa).status_code == 401 and c.get("/api/auth/me", headers=fb).status_code == 200,
      "free account with 1 device: the newest login signs the older device out (like every full account)")

# ---------------------------------------------------------------- 2. editing per plan
def done_job(user_email, params, tts_model, device=None):
    with Session() as s:
        uid = s.query(User).filter_by(email=user_email).one().id
        jid = os.urandom(6).hex()
        project = {"segments": [{"id": 1, "start": 0, "end": 2, "translated_text": "မင်္ဂလာပါ။", "voice": params.get("voice_type", "Kore")}],
                   "tts_model": tts_model, "voice_model": {}}
        if device:
            params = {**params, "trial_device": device}
        s.add(Job(id=jid, user_id=uid, status="done", params=params, data={"result": {"project": project}}, input_key=f"{tmp}/v30.mp4"))
        s.commit()
    return jid


for who, kind_params, model, want_block, label in (
        ("fr", {"voice_quality": "standard", "output": "dub"}, "azure/neural", True, "free: re-render of its own Standard video is refused"),
        ("pl", {"voice_quality": "premium", "output": "dub"}, "gemini-3.8-flash-tts", True, "plus: re-render of a Gemini-voiced video is refused"),
        ("pl", {"voice_quality": "premium", "output": "dub", "voice_type": "NAR-01"}, "voxcpm/voxcpm2", False, "plus: re-render of a GPU video passes the plan check"),
        ("pr", {"voice_quality": "premium", "output": "dub"}, "gemini-3.8-flash-tts", False, "pro: re-render of a Gemini video passes the plan check")):
    h = fr if who == "fr" else H[who]
    jid = done_job(who, kind_params, model, "phone-aaaa-0001" if who == "fr" else None)
    r = c.post(f"/api/jobs/{jid}/rerender", headers=h, json={"segments": [{"id": 1, "start": 0, "text": "မင်္ဂလာပါ။"}]})
    blocked = r.status_code in (402, 403)
    check(blocked == want_block, f"{label} (status {r.status_code})")
    p = c.post(f"/api/jobs/{jid}/preview-line", headers=h, json={"text": "မင်္ဂလာပါ။", "voice": "Kore"})
    pblocked = p.status_code in (402, 403)
    if who != "pl" or model != "voxcpm/voxcpm2":
        check(pblocked == want_block, f"preview-line too: {label} (status {p.status_code})")
    else:
        check(pblocked, f"plus: previewing a Gemini voice on a GPU video is refused (status {p.status_code})")

# ---------------------------------------------------------------- 3. the shared free login: devices + 120 s each
phones = [login("fr", f"phone-bbbb-{i:04d}", ip=f"10.1.0.{i}") for i in range(5)]
with Session() as s:
    uid = s.query(User).filter_by(email="fr").one().id
    check(s.query(UserDevice).filter_by(user_id=uid).count() == 6, "free login: 6 devices signed in, nobody signed out")
check(c.get("/api/auth/me", headers=fr).status_code == 200, "free login: the first phone is still signed in after 5 more logins")
r = c.get("/api/auth/me", headers=phones[0]).json()
check(r.get("plan") == "free" and r.get("free", {}).get("device_left") == 120, "me: plan free + 120 s left on a new phone")
r = upload(phones[0], 200)
check(r.status_code == 200, "free: a 200 s upload is accepted ...")
with Session() as s:
    job = s.get(Job, r.json()["job_id"])
    p = job.params
    check(abs(p.get("trimmed_to", 0) - 120) < 1.5 and p.get("trimmed_from", 0) > 190, f"... and cut to 120 s (trimmed_to={p.get('trimmed_to')})")
    check(abs(p.get("free_seconds", 0) - p["trimmed_to"]) < 0.01 and job.charged_seconds == 0, "the device is charged the cut length (Nara on Free: no credits)")
check(c.get("/api/auth/me", headers=phones[0]).json()["free"]["device_left"] < 1, "me: nothing left on that phone")
r = upload(phones[0], 30)
check(r.status_code == 402 and "2 trial minutes" in r.json()["detail"], "trial: the next upload from that phone is refused (402, 2 trial minutes)")
check(upload(phones[1], 60).status_code == 200 and upload(phones[1], 60).status_code == 200, "a second phone has its own 120 s (2 x 60 s)")
check(upload(phones[1], 30).status_code == 402, "... and then it is used up too")
mine = c.get("/api/jobs", headers=phones[0]).json()["items"]
other = c.get("/api/jobs", headers=phones[1]).json()["items"]
check(mine and other and not ({x["id"] for x in mine} & {x["id"] for x in other}), "trial: each phone sees only its own videos in My videos")
check(c.get(f"/api/jobs/{mine[0]['id']}", headers=phones[1]).status_code == 404, "trial: another phone cannot open this phone's video")
check(c.get(f"/api/jobs/{mine[0]['id']}", headers=phones[0]).status_code == 200, "trial: the phone that made it can open it")
jid = done_job("fr", {"voice_quality": "standard", "output": "dub"}, "azure/neural", "phone-bbbb-0002")
check(c.post(f"/api/jobs/{jid}/rerender", headers=phones[2], json={"segments": [{"id": 1, "start": 0, "text": "မင်္ဂလာပါ။"}]}).status_code == 402, "free: no editor re-render")

# ---------------------------------------------------------------- 4. six uploads at once from one phone
ph = phones[2]
with ThreadPoolExecutor(6) as ex:
    codes = list(ex.map(lambda _: upload(ph, 60).status_code, range(6)))
with Session() as s:
    dev = s.query(UserDevice).filter_by(user_id=uid, device_id="phone-bbbb-0002").one()
    used = dev.free_used_seconds
check(used <= 120.5, f"6 simultaneous uploads from one phone used {used:.1f} s (<= 120), codes {sorted(codes)}")
check(codes.count(200) == 2, "exactly 2 of the 6 x 60 s uploads got in")

# ---------------------------------------------------------------- 5. per-IP cap (600 s a day)
net = [login("fr", f"phone-cccc-{i:04d}", ip="10.9.9.9") for i in range(7)]
got = sum(1 for h in net if upload(h, 200).status_code == 200)   # each cut to 120 s: 5 x 120 = 600
check(got == 5, f"one network: 5 phones x 120 s = the 600 s day cap, then refused (got {got})")
r = upload(net[6], 30)
check(r.status_code == 402 and "network" in r.json()["detail"], "the 6th phone on that network gets the network text")

# ---------------------------------------------------------------- 6. refunds + admin reset
h = login("fr", "phone-dddd-0001", ip="10.2.0.1")
jid = upload(h, 60).json()["job_id"]
update_job(jid, status="cancelled")   # still queued: never started
check(c.get("/api/auth/me", headers=h).json()["free"]["device_left"] == 120, "a cancelled video that never started gives the phone its seconds back")
jid = upload(h, 60).json()["job_id"]
update_job(jid, status="running")
update_job(jid, status="error", error="x")
check(abs(c.get("/api/auth/me", headers=h).json()["free"]["device_left"] - 60) < 1, "a video that started and failed keeps its seconds")
with Session() as s:
    dev = s.query(UserDevice).filter_by(user_id=uid, device_id="phone-dddd-0001").one()
devs = c.get(f"/api/admin/users/{uid}/devices", headers=H["boss"]).json()["items"]
check(any(d["id"] == dev.id and d["free_used_seconds"] > 59 for d in devs), "admin device list shows free_used_seconds")
r = c.post(f"/api/admin/users/{uid}/devices/{dev.id}/reset-free", headers=H["boss"])
check(r.status_code == 200 and r.json()["free_used_seconds"] == 0, "admin resets one phone's free time")
check(c.get("/api/auth/me", headers=h).json()["free"]["device_left"] == 120, "... and the phone has 120 s again")

# ---------------------------------------------------------------- 7. admin plan picker + audit
r = c.post("/api/admin/users", headers=H["boss"], json={"username": "newplus", "plan": "plus", "months": 1})
check(r.status_code == 200 and r.json()["plan"] == "plus" and r.json()["expires_at"], "admin creates a Plus user for 1 month")
r = c.post("/api/admin/users", headers=H["boss"], json={"username": "newfree", "plan": "free", "daily_minutes": 10, "monthly_minutes": 10, "device_limit": 1})
check(r.status_code == 200 and r.json()["device_limit"] == 1 and r.json()["daily_minutes"] == 10 and r.json()["monthly_minutes"] == 10,
      "a free account keeps the limits and device limit the admin typed (10 / 10 / 1)")
r2 = c.post("/api/admin/users", headers=H["boss"], json={"username": "newtrial", "trial": True, "trial_device_minutes": 5})
check(r2.status_code == 200 and r2.json()["is_trial"] and r2.json()["device_limit"] == 0 and r2.json()["trial_device_minutes"] == 5
      and r2.json()["plan"] == "free", "a trial account: any number of devices, 5 minutes per device, Free voices")
tid = r2.json()["id"]
r2 = c.patch(f"/api/admin/users/{tid}", headers=H["boss"], json={"trial_device_minutes": 3})
check(r2.status_code == 200 and r2.json()["trial_device_minutes"] == 3, "admin changes a trial's minutes per device")
with Session() as s:
    check(s.get(User, tid).trial_device_seconds == 180, "... stored as 180 s")
nid = r.json()["id"]
r = c.patch(f"/api/admin/users/{nid}", headers=H["boss"], json={"plan": "pro", "extend_months": 3})
check(r.status_code == 200, "admin upgrades free -> pro + 3 months")
with Session() as s:
    u = s.get(User, nid)
    check(u.plan == "pro" and u.device_limit == 1 and u.daily_minutes == plans.limits_for("pro")[0] and u.expires_at, "upgrade sets the paid plan's limits and end date")
    a = s.query(AuditLog).filter(AuditLog.action == "user.update", AuditLog.target_id == str(nid)).all()
    check(any((x.details or {}).get("plan") == {"from": "free", "to": "pro"} for x in a), "audit user.update carries the plan change")
    a = s.query(AuditLog).filter(AuditLog.action == "user.create").all()
    check(any((x.details or {}).get("plan") == "plus" for x in a), "audit user.create carries the plan")
check(c.post("/api/admin/users", headers=H["boss"], json={"username": "bad", "plan": "gold"}).status_code == 400, "unknown plan refused")
r = c.get("/api/admin/users", headers=H["boss"]).json()
check(all("plan" in u for u in r["items"]), "admin users list carries the plan tag")
r = c.get("/api/plans", headers=H["pl"]).json()
check(r["current"] == "plus" and [p["id"] for p in r["plans"]] == ["free", "plus", "pro"], "/api/plans lists the 3 plans")
text = str(r).lower()
check(not any(w in text for w in ("gemini", "azure", "voxcpm", "runpod", "nara", "google")), "/api/plans names no model / provider")
check(r["plans"][1]["price_thb"] == 2500 and r["plans"][2]["price_thb"] == 3000 and r["plans"][0]["entry_thb"] == 500, "default prices 2,500 / 3,000 THB a month, Free 500 THB once")
r = c.put("/api/admin/settings", headers=H["boss"], json={"plus_price_thb": 2600})
check(r.status_code == 200 and c.get("/api/plans", headers=H["pl"]).json()["plans"][1]["price_thb"] == 2600, "the Plus price is editable in Settings")

# ---------------------------------------------------------------- 8. Plus GPU failure: no Gemini fallback
try:
    pipeline._plan_gemini_fallback_or_fail({"plan": "plus"}, "endpoint timed out")
    check(False, "plus GPU failure raises")
except pipeline.PlanVoiceFailed as exc:
    check(main.friendly_error(str(exc)) == main.FRIENDLY_FAILED, "plus GPU failure -> the calm 'couldn't finish' notice (not 'busy')")
try:
    pipeline._plan_gemini_fallback_or_fail({"plan": "pro"}, "x")
    check(True, "pro GPU failure may fall back")
except pipeline.PlanVoiceFailed:
    check(False, "pro GPU failure may fall back")
plans.PLUS_GEMINI_FALLBACK = True
try:
    pipeline._plan_gemini_fallback_or_fail({"plan": "plus"}, "x")
    check(True, "PLUS_GEMINI_FALLBACK=1 lets a Plus video fall back")
except pipeline.PlanVoiceFailed:
    check(False, "PLUS_GEMINI_FALLBACK=1 lets a Plus video fall back")

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED:\n  " + "\n  ".join(FAILS))
raise SystemExit(1 if FAILS else 0)
