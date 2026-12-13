"""Offline test of the 2026-12-08 fixes (Recat-video-generation-issues-2026-12-08.md): short video names (issue 5), one Library row per device
video that the server finished (issue 7), and the card-state check the app makes when it is opened again (issue 3). python test_live_fixes.py"""
import os
import tempfile
from datetime import datetime, timezone

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import main  # noqa: E402
from db import Job, LiveActivity, Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# 1. short names
when = datetime(2026, 12, 8, 10, 18, tzinfo=timezone.utc)   # 16:48 in Myanmar
for name, want in [("8943878b-334c-4e4e-9060-149433dc3abc.mp4", "Video 8 Dec 16:48"),
                   ("recat_1765187234_8943878b-334c-4e4e-9060-149433dc3abc", "Video 8 Dec 16:48"),
                   ("VID_20261208_164812.mp4", "Video 8 Dec 16:48"), ("1000123456.mp4", "Video 8 Dec 16:48"),
                   ("The Billionaire Secret Sister EP 1.mov", "The Billionaire Secret Sister EP 1"),
                   ("recat_1765_My_drama_ep2.mp4", "My drama ep2"), ("Video from a link", "Video from a link")]:
    got = main.nice_title(name, when)
    ok(got == want, f"nice_title({name!r}) = {got!r}")
ok(len(main.nice_title("A real but very long drama title that keeps going on and on.mp4", when)) == 40, "long names cut to 40 characters")

c = TestClient(main.app)
with Session() as s:
    s.add(User(email="aye", password_hash=auth.hash_password("password123"), plan="pro"))
    s.add(User(email="bo", password_hash=auth.hash_password("password123"), plan="pro"))
    s.commit()
    ids = {u.email: u.id for u in s.query(User).all()}


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": f"dev-{name}-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


U1, U2 = login("aye"), login("bo")
out = os.path.join(tmp, "copy.mp4")
open(out, "wb").write(b"x")
with Session() as s:
    # a device video the phone never drew, and the server's free copy of it
    s.add(Job(id="orig1", user_id=ids["aye"], status="done", params={"filename": "8943878b-334c-4e4e-9060-149433dc3abc.mp4", "device_render": True},
              data={"result": {"device_plan": {"scenes": []}, "project": {"segments": [{"id": 1}]}}}, created_at=when))
    s.add(Job(id="copy1", user_id=ids["aye"], status="running", params={"filename": "8943878b-334c-4e4e-9060-149433dc3abc.mp4", "edit": True,
                                                                           "fallback_source": "orig1"}, data={}))
    s.add(Job(id="other", user_id=ids["aye"], status="done", params={"filename": "My drama.mp4"}, data={"result": {}}))
    s.commit()

# 2. Library: one row for the device video, it tells the copy is being made, then opens the copy
items = c.get("/api/jobs", headers=U1).json()["items"]
ids_shown = [i["id"] for i in items]
ok("copy1" not in ids_shown and "orig1" in ids_shown, f"the server's copy is not a second row ({ids_shown})")
row = next(i for i in items if i["id"] == "orig1")
ok(row["finished_by"] == "copy1" and row["finished_status"] == "running", "the row says the server is finishing it")
ok(row["title"] == "Video 8 Dec 16:48", f"Library title is short ({row['title']})")
with Session() as s:
    j = s.get(Job, "copy1")
    j.status = "done"
    j.data = {"result": {"video_file": "copy.mp4", "subtitle_file": "copy.srt"}}
    s.commit()
row = next(i for i in c.get("/api/jobs", headers=U1).json()["items"] if i["id"] == "orig1")
ok(row["finished_status"] == "done" and row["video_available"], "when the copy is done the row can be opened (opens the copy)")
ok(c.get("/api/jobs/orig1", headers=U1).json()["title"] == "Video 8 Dec 16:48", "the job view carries the short title")

# 2b. the free fallback asked again (the phone lost the first answer) returns the copy already made, never an error
main.jobs_queue.enqueue = lambda *a, **k: None
with Session() as s:
    j = s.get(Job, "orig1")
    j.input_key = "in-orig1"
    j.data = {"result": {"device_plan": {"scenes": []}, "project": {"segments": [{"id": 1, "start": 0.0, "text": "a", "source_text": "a"}],
                                                                     "fx": {}, "source_duration": 5.0}}}
    s.get(Job, "copy1").input_key = "in-orig1"
    s.commit()
r = c.post("/api/jobs/orig1/rerender", headers=U1, json={"segments": [{"id": 1, "start": 0.0, "text": "a", "source_text": "a"}], "device_render": False, "fallback": True})
ok(r.status_code == 200 and r.json().get("job_id") == "copy1", f"a repeated fallback returns the existing copy ({r.status_code} {r.text[:150]})")

# 3. card state for an app opened again
with Session() as s:
    s.add(LiveActivity(activity_id="and-1", user_id=ids["aye"], token="t", env="fcm", job_id="copy1", title="Video 8 Dec 16:48", kind="recap"))
    s.add(LiveActivity(activity_id="and-2", user_id=ids["aye"], token="t", env="fcm", upload_id="up-1"))
    s.add(LiveActivity(activity_id="and-3", user_id=ids["aye"], token="t", env="fcm"))
    s.commit()
r = c.post("/api/live-activity/state", headers=U1, json={"activity_id": "and-1"}).json()
ok(r.get("state", {}).get("phase") == "done" and r["title"] == "Video 8 Dec 16:48", f"a finished video: the card is told 'done' ({r})")
with Session() as s:
    s.get(Job, "copy1").status = "running"
    s.get(Job, "copy1").progress = 50
    s.commit()
r = c.post("/api/live-activity/state", headers=U1, json={"activity_id": "and-1"}).json()
ok(r.get("state", {}).get("phase") == "working" and r["state"]["step"] == "voice", f"a running video: its real step ({r.get('state')})")
r = c.post("/api/live-activity/state", headers=U1, json={"activity_id": "and-2"}).json()
ok(r.get("pending") is True, "a background upload still on its way: keep the card")
r = c.post("/api/live-activity/state", headers=U1, json={"activity_id": "and-3"}).json()
ok(r.get("ended") is True, "a card that follows nothing: the app removes it")
r = c.post("/api/live-activity/state", headers=U2, json={"activity_id": "and-1"}).json()
ok(r.get("ended") is True and "state" not in r, "another account learns nothing about the card")

# 4. the upload's short name is stored
import subprocess  # noqa: E402
video = os.path.join(tmp, "v.mp4")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=160x284:r=10:d=3", "-f", "lavfi", "-i", "sine=d=3",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", video], check=True)
main.jobs_queue.enqueue = lambda *a, **k: None if hasattr(main, "jobs_queue") else None
with open(video, "rb") as f:
    r = c.post("/api/jobs", headers=U2, files={"video_file": ("recat_1765_8943878b-334c-4e4e-9060-149433dc3abc", f, "video/mp4")},
               data={"output": "subtitles", "video_title": "Video 8 Dec 16:48"})
if r.status_code == 200:
    with Session() as s:
        ok(s.get(Job, r.json()["job_id"]).params["filename"] == "Video 8 Dec 16:48", "the app's short name is stored")
else:
    ok(False, f"upload accepted ({r.status_code} {r.text[:150]})")

# 5. what the app SHOWED the user is reported, kept on the job, alerted once, and visible to the admin with the device video <-> copy link
sent = []
main._notify_admins_of_client_error = lambda *a: sent.append(a)
main.threading.Thread = lambda target, args, daemon=True: type("T", (), {"start": lambda self: target(*args)})()
r = c.post("/api/client-errors", headers=U1, json={"job_id": "copy1", "shown": "We could not complete this just now.", "cause": "ERR_NETWORK | Network Error",
                                                   "where": "fallback"})
ok(r.status_code == 200, f"error report accepted ({r.status_code})")
r = c.post("/api/client-errors", headers=U1, json={"job_id": "copy1", "shown": "again", "where": "follow"})
with Session() as s:
    errs = (s.get(Job, "copy1").data or {}).get("client_errors") or []
ok(len(errs) == 2 and errs[0]["where"] == "fallback" and errs[0]["job_status"] in ("running", "done"), f"kept on the job ({errs})")
ok(len(sent) == 1, f"the owner is alerted once per video ({len(sent)})")
ok(c.post("/api/client-errors", headers=U2, json={"job_id": "copy1", "shown": "x"}).status_code == 404, "another account cannot write on this video")
ok(c.post("/api/client-errors", headers=U1, json={"shown": "x" * 401}).status_code == 422, "the text length is limited")
# the phone can get its own upload again (to draw it on the phone), nobody else can
with Session() as s:
    j = s.get(Job, "orig1"); src = os.path.join(tmp, "src.mp4"); open(src, "wb").write(b"v"); j.input_key = src
    s.get(Job, "copy1").input_key = src
    s.commit()
r = c.get("/api/jobs/orig1/source-link", headers=U1)
ok(r.status_code == 200 and r.json()["url"].startswith("/api/source-files/orig1/source"), f"own upload link ({r.status_code} {r.text[:120]})")
ok(r.status_code == 200 and c.get(r.json()["url"]).status_code == 200, "the link downloads the upload")
ok(c.get("/api/jobs/orig1/source-link", headers=U2).status_code == 404, "not another account's upload")
# admin Video details: Phone side
with Session() as s:
    s.query(User).filter(User.email == "bo").update({"is_admin": True}); s.commit()
d = c.get("/api/admin/jobs/orig1", headers=U2).json()
ok((d.get("phone") or {}).get("server_copy", {}).get("id") == "copy1" and len(d["phone"]["server_copy"]["client_errors"]) == 2,
   f"the device video shows its server copy and the errors shown on it ({d.get('phone')})")
d = c.get("/api/admin/jobs/copy1", headers=U2).json()
ok((d.get("phone") or {}).get("copy_of", {}).get("id") == "orig1" and len(d["phone"]["client_errors"]) == 2, "the copy links back to the device video")
items = c.get("/api/admin/jobs", headers=U2).json()["items"]
row = next(i for i in items if i["id"] == "copy1")
ok(row["user_saw_error"] == 2 and row["copy_of"] == "orig1", f"the admin list marks it ({row.get('user_saw_error')}, {row.get('copy_of')})")

print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
