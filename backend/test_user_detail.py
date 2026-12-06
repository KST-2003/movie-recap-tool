"""Offline: admin user detail page (GET /api/admin/users/{id}/detail) and the "pause uploads" switch (settings upload_pause).
Run: python test_user_detail.py"""
import os, tempfile, subprocess
from datetime import datetime, timedelta, timezone
tmp = tempfile.mkdtemp()
os.environ.update(AZURE_SPEECH_KEY="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake",
                  DATABASE_URL=f"sqlite:///{tmp}/t.db", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", DEFAULT_DAILY_MINUTES="1000")
from fastapi.testclient import TestClient  # noqa: E402
import auth  # noqa: E402
from db import Job, Session, TopupRequest, User  # noqa: E402
from main import app  # noqa: E402

c = TestClient(app)
def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond: raise SystemExit(1)

with Session() as s:
    s.add_all([User(email="boss@x.com", password_hash=auth.hash_password("password1"), is_admin=True, is_superadmin=True),
               User(email="adm@x.com", password_hash=auth.hash_password("password1"), is_admin=True),
               User(email="u@x.com", password_hash=auth.hash_password("password1"), daily_minutes=1000, monthly_minutes=10000)]); s.commit()
    uid = s.query(User).filter_by(email="u@x.com").one().id
    boss = s.query(User).filter_by(email="boss@x.com").one().id
    now = datetime.now(timezone.utc)
    s.add(Job(id="j1", user_id=uid, status="done", charged_seconds=120, params={"mode": "recap", "voice_quality": "standard", "video_seconds": 60},
              data={"run_seconds": 90}, created_at=now - timedelta(days=2)))
    s.add(Job(id="j2", user_id=uid, status="error", charged_seconds=60, params={"mode": "full", "voice_quality": "premium", "video_seconds": 30}, data={}, created_at=now))
    s.add(Job(id="j3", user_id=uid, status="done", params={"mode": "recap", "edit": True, "output": "subtitles", "video_seconds": 60}, data={}, created_at=now))
    s.add(TopupRequest(user_id=uid, minutes=75, price_per_minute=2, amount_thb=150, status="approved"))
    s.add(TopupRequest(user_id=uid, minutes=400, price_per_minute=2, amount_thb=750, status="pending"))
    s.commit()
tok = lambda e: {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": e, "password": "password1"}).json()["token"]}  # noqa: E731
B, A, U = tok("boss@x.com"), tok("adm@x.com"), tok("u@x.com")

r = c.get(f"/api/admin/users/{uid}/detail", headers=A)
ok(r.status_code == 200, f"admin opens the user detail ({r.status_code})")
d = r.json()
ok(d["user"]["email"] == "u@x.com", "account row included")
ok(d["videos"]["total"] == 3 and d["videos"]["by_status"] == {"done": 2, "error": 1}, f"videos by status {d['videos']['by_status']}")
ok(d["videos"]["by_kind"] == {"recap": 1, "full": 1, "edit": 1}, f"videos by kind {d['videos']['by_kind']}")
ok(d["videos"]["video_minutes"] == 2.0, f"minutes of finished video ({d['videos']['video_minutes']})")
ok(d["credits"]["used_total"] == 3.0, f"credits used ({d['credits']['used_total']})")
ok(d["money"]["paid_thb"] == 150 and d["money"]["credits_bought"] == 75 and d["money"]["pending_topups"] == 1, "top-ups: paid, bought, pending")
ok(d["money"]["cost_thb"] is None, "our API cost hidden from a normal admin")
ok(len(d["activity"]["days"]) == 30 and sum(x["videos"] for x in d["activity"]["days"]) == 3, "30-day series counts the 3 videos")
ok(sum(d["activity"]["hours"]) == 3 and sum(d["activity"]["weekdays"]) == 3, "hour and weekday charts")
ok(d["videos"]["avg_run_seconds"] == 90, "average run time")
ok(c.get(f"/api/admin/users/{uid}/detail", headers=B).json()["money"]["cost_thb"] == 0, "superadmin sees the cost")
ok(c.get(f"/api/admin/users/{boss}/detail", headers=A).status_code == 404, "an admin cannot open the owner's account")
ok(c.get(f"/api/admin/users/{uid}/detail", headers=U).status_code in (401, 403), "a normal user cannot")
ok(c.get("/api/admin/users/99999/detail", headers=A).status_code == 404, "unknown user = 404")

# ---- pause uploads
video = f"{tmp}/v.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=3", "-f", "lavfi", "-i", "sine=d=3",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", video], check=True)
def upload():
    with open(video, "rb") as f:
        return c.post("/api/jobs", headers=U, files={"video_file": ("v.mp4", f, "video/mp4")}, data={"voice_quality": "premium"})
ok(c.put("/api/admin/settings", headers=A, json={"upload_pause": True}).status_code == 403, "only the superadmin changes the switch")
r = c.put("/api/admin/settings", headers=B, json={"upload_pause": True})
ok(r.status_code == 200 and r.json()["upload_pause"] is True and r.json()["maintenance"] is False, "pause uploads on, maintenance stays off")
q = c.get("/api/queue", headers=U).json()
ok(q["upload_pause"] is True and q["maintenance"] is False, "the app is told (queue answer)")
r = upload()
ok(r.status_code == 503 and r.json()["detail"] == "Under maintenance. Please try again later.", f"upload refused with the notice ({r.status_code})")
ok(c.post("/api/link/fetch", headers=U, json={"url": "https://youtu.be/abc"}).status_code == 503, "link fetch refused")
ok(c.get("/api/jobs", headers=U).status_code == 200 and c.get("/api/auth/me", headers=U).status_code == 200, "the rest of the app still works")
ok(c.get("/api/admin/overview", headers=A).json()["upload_pause"] is True, "admin overview shows it")
c.put("/api/admin/settings", headers=B, json={"upload_pause": False})
ok(upload().status_code == 200, "switch off: uploads work again")

# ---- admin Jobs page: search by username, filter by kind
from db import Thumbnail  # noqa: E402
with Session() as s:
    s.add(Job(id="j4", user_id=uid, status="done", params={"mode": "story"}, data={}))
    s.add(Thumbnail(id="t1", user_id=uid, status="done", caption="hi", data={}))
    s.commit()
J = lambda qs: c.get(f"/api/admin/jobs?{qs}", headers=A).json()  # noqa: E731
ok({i["id"] for i in J("q=u@x")["items"]} >= {"j1", "j2", "j3", "j4"} and J("q=nobody")["total"] == 0, "search by username")
ok([i["id"] for i in J("kind=recap")["items"] if i["id"].startswith("j")] == ["j1"] or {i["id"] for i in J("kind=recap")["items"]} >= {"j1"}, "recap filter")
ok({i["id"] for i in J("kind=recap")["items"]}.isdisjoint({"j2", "j3", "j4"}), "recap filter leaves out full / edit / story")
ok({i["id"] for i in J("kind=full")["items"]} == {"j2"}, "full movie filter")
ok({i["id"] for i in J("kind=story")["items"]} == {"j4"}, "story filter")
ok({i["id"] for i in J("kind=edit")["items"]} == {"j3"}, "edit filter")
ok({i["id"] for i in J("kind=subtitles")["items"]} == set(), "edits with subtitles count as edits, not subtitles")
t = J("kind=thumbnails&q=u@")
ok(t["total"] == 1 and t["items"][0]["kind"] == "thumbnails" and t["items"][0]["caption"] == "hi", "thumbnails listed")
ok(c.get("/api/admin/jobs?kind=nope", headers=A).status_code == 400, "unknown kind refused")
print("ALL OK")
