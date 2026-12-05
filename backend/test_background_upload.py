"""Offline test: background uploads from the phone app (native uploader plugin, X-Upload-Id header).
The plugin reports only the HTTP status, so the app asks GET /api/uploads/<id> which job the upload became (or why it was refused);
a resent upload with the same id must not make a second video. Run: python test_background_upload.py"""
import os, subprocess, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", DEFAULT_DAILY_MINUTES="1000", ALLOW_SIGNUP="true")
from fastapi.testclient import TestClient
import gemini_dub
from main import app
from db import Job, Session


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: raise SystemExit(1)


video = f"{tmp}/v.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=6", "-f", "lavfi", "-i", "sine=frequency=300:duration=6",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", video], check=True)


def fake_dub(path, target, **kw):
    segs = [{"start": 0.0, "end": 3.0, "source_text": "x", "translated_text": "မင်္ဂလာပါ။"}]
    return "zh", gemini_dub.finish_segments(segs, kw.get("scene_cuts") or [])


gemini_dub.dub = fake_dub
c = TestClient(app)
H = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "a@example.com", "password": "password123"}).json()["token"]}
H2 = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "b@example.com", "password": "password123"}).json()["token"]}
FORM = {"voice_type": "su", "fit_translation": "false", "resolution": "720"}


def post(uid, data=FORM):
    with open(video, "rb") as f:
        return c.post("/api/jobs", headers={**H, "X-Upload-Id": uid}, files={"video_file": ("v.mp4", f, "video/mp4")}, data=data)


def wait(jid):
    while c.get(f"/api/jobs/{jid}", headers=H).json()["status"] in ("queued", "running"):
        time.sleep(0.5)


r = post("up-111111111111")
ok(r.status_code == 200, f"background upload accepted ({r.status_code})")
jid = r.json()["job_id"]
ok(c.get("/api/uploads/up-111111111111", headers=H).json() == {"job_id": jid}, "GET /api/uploads/<id> names the job the upload became")
used = c.get("/api/auth/me", headers=H).json()["remaining_seconds"]
r2 = post("up-111111111111")
ok(r2.status_code == 200 and r2.json()["job_id"] == jid, "the same upload sent again (plugin retry) answers the same job")
with Session() as s:
    n = s.query(Job).filter(Job.user_id == 1).count()
ok(n == 1, f"...and makes no second video ({n} job)")
ok(c.get("/api/auth/me", headers=H).json()["remaining_seconds"] == used, "...and charges nothing more")
ok(c.get("/api/uploads/up-111111111111", headers=H2).json() == {"pending": True}, "another user cannot see whose job it is")

r3 = post("up-222222222222", {**FORM, "voice_quality": "nope"})
ok(r3.status_code == 400 and r3.json().get("detail") == "Unknown voice quality.", "a refused upload still answers the normal error")
got = c.get("/api/uploads/up-222222222222", headers=H).json()
ok(got == {"status": 400, "detail": "Unknown voice quality."}, f"...and the app can read the refusal text afterwards: {got}")

ok(c.get("/api/uploads/up-333333333333", headers=H).json() == {"pending": True}, "an upload that has not arrived yet is pending")
ok(c.get("/api/uploads/bad!", headers=H).status_code in (400, 404), "a malformed id is refused")
ok(c.get("/api/uploads/up-111111111111").status_code == 401, "login needed")

with open(video, "rb") as f:
    r4 = c.post("/api/jobs", headers={**H, "X-Upload-Id": "x"}, files={"video_file": ("v.mp4", f, "video/mp4")}, data=FORM)
ok(r4.status_code == 200 and r4.json()["job_id"] != jid, "an invalid header is ignored: a normal upload")
with Session() as s:
    ok("client_upload_id" not in (s.get(Job, r4.json()["job_id"]).params or {}), "...and stores no upload id")
    ok(s.get(Job, jid).params.get("client_upload_id") == "up-111111111111", "the upload id is kept on the job")
for j in (jid, r4.json()["job_id"]):
    wait(j)
print("ALL OK")
