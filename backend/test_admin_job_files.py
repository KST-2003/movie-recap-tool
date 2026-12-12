"""Offline: admin Video details gives signed links to the user's upload + logo and our result files, plus the settings for the read-only
settings screens. Run: venv/bin/python test_admin_job_files.py"""
import os, sys, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db", TTS_PROVIDER="fake",
                  DUB_PROVIDER="fake", ALLOW_SIGNUP="true", REDIS_URL="", STORAGE_BACKEND="local")
for d in ("data", "up", "out"): os.makedirs(f"{tmp}/{d}")
from fastapi.testclient import TestClient
import main
from db import Job, Session, User
bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1
c = TestClient(main.app)
def user(name):
    r = c.post("/api/auth/register", json={"email": name, "password": "password123"})
    return {"Authorization": "Bearer " + r.json()["token"]}
a, adm = user("amy@example.com"), user("boss@example.com")
src, logo = f"{tmp}/up/clip.mov", f"{tmp}/up/logo.png"
open(src, "wb").write(b"v" * 5000)
open(logo, "wb").write(b"\x89PNG" + b"0" * 50)
open(f"{tmp}/out/r.mp4", "wb").write(b"0" * 300)
open(f"{tmp}/out/r.srt", "wb").write(b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
params = {"filename": "film.mov", "mode": "story", "aspect": "9:16", "fit_mode": "crop", "pan_x": 0.3, "voice_quality": "standard", "voice_type": "nara:htet-myat",
          "logo_size": 0.2, "logo_position": "top-right", "logo_x": 0.7, "logo_y": 0.05, "enable_flip": True,
          "manual_blurs": "[[0.07,0.58,0.87,0.14]]", "caption_style": {"font": "sans", "size": 1, "color": "#FFFFFF", "position": "custom", "y": 0.66}}
with Session() as s:
    s.query(User).filter_by(email="boss@example.com").one().is_admin = True
    uid = s.query(User).filter_by(email="amy@example.com").one().id
    s.add(Job(id="j1", user_id=uid, status="done", params=params, input_key=src, logo_key=logo,
              data={"result": {"video_file": "r.mp4", "subtitle_file": "r.srt", "timeline": []}}))
    s.add(Job(id="j2", user_id=uid, status="error", params={"device_render": True}, input_key=f"{tmp}/up/gone.mp4", data={}))
    s.commit()
adm = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "boss@example.com", "password": "password123"}).json()["token"]}

ok(c.get("/api/admin/jobs/j1", headers=a).status_code == 403, "only admins read job details")
d = c.get("/api/admin/jobs/j1", headers=adm).json()
f = d["files"]
ok(all(f[k] for k in ("source_url", "logo_url", "video_url", "download_url", "subtitle_url")) and f["audio_url"] is None, "links to upload, logo, result, download, subtitles")
r = c.get(f["source_url"])
ok(r.status_code == 200 and r.headers["content-type"] == "video/quicktime" and len(r.content) == 5000, "the upload plays (right type, whole file)")
r = c.get(f["source_url"], headers={"Range": "bytes=0-99"})
ok(r.status_code == 206 and len(r.content) == 100, "the upload can be sought (range)")
ok(c.get(f["logo_url"]).headers["content-type"] == "image/png", "the logo is served as a picture")
ok(c.get(f["video_url"]).status_code in (200, 206) and "dl=1" in f["download_url"], "the result plays and has a download link")
bad_sig = f["source_url"].split("sig=")[0] + "sig=" + "0" * 64
ok(c.get(bad_sig).status_code == 403, "a forged signature is refused")
ok(c.get(f["source_url"].replace("/j1/source", "/j1/logo")).status_code == 403, "a source link does not open the logo (kind is signed)")
ok(c.get(f["source_url"].replace("/j1/", "/j2/")).status_code == 403, "a link does not open another job's upload")
exp, sig = main.auth.sign_file("src-j1-source", -5)
ok(c.get(f"/api/source-files/j1/source?exp={exp}&sig={sig}").status_code == 403, "an expired link is refused")
s0 = d["settings"]
ok(s0.get("aspect") == "9:16" and s0.get("fitMode") == "crop" and s0.get("filmMode") == "story" and s0.get("voiceType") == "nara:htet-myat" and s0.get("flip") is True,
   "settings come in the preset shape for the settings screens")
ok(s0.get("captionStyle", {}).get("position") == "custom", "the subtitle style is included")
x = d["preview_extra"]
ok(x["logoXY"] == [0.7, 0.05] and x["logoSize"] == 0.2 and x["panX"] == 0.3 and x["blurBoxes"] == [{"x": 0.07, "y": 0.58, "w": 0.87, "h": 0.14}],
   "logo place + size, pan and hand-drawn blur boxes for the preview")
ok("video_file" not in (d["result"] or {}) and "subtitle_file" not in (d["result"] or {}), "raw file names stay out of the result block")
d2 = c.get("/api/admin/jobs/j2", headers=adm).json()
ok(d2["files"]["source_url"] is None and d2["files"]["video_url"] is None and d2["preview_extra"]["logoXY"] is None, "files gone / never made = no links")
os.remove(src)
ok(c.get(f["source_url"]).status_code == 404, "an old link to a removed upload answers 404")
print("ALL OK" if not bad else f"{bad} FAILED"); sys.exit(1 if bad else 0)
