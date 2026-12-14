"""Offline test: Pro Long video (long_video.py). Parts are short here (MAX_VIDEO_MINUTES=0.25 = 15 s parts) and voiced with the fake TTS.
Checks: who may start one, voice rules, credits (normal rate + 1 a minute, whole length checked first), parts run side by side but at
most LONG_VIDEO_PARALLEL, a failed part makes the film "error" and an upload of it again finishes it, the join (length, picture of every
part, subtitles shifted by each part's length), counting as ONE active video, cancel, an edit of a part does not touch the film.
Run: python test_long_video.py"""
import os
import subprocess
import tempfile
import time

tmp = tempfile.mkdtemp()
os.environ.update(AZURE_STANDARD_VOICES="1", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", DEFAULT_DAILY_MINUTES="1000", DEFAULT_MONTHLY_MINUTES="100000",
                  ALLOW_SIGNUP="true", MAX_VIDEO_MINUTES="0.25", LONG_VIDEO_PARALLEL="2", RECAP_WORKERS="6",
                  AZURE_SPEECH_KEY="k", AZURE_SPEECH_REGION="southeastasia", RENDER_GPU="off")
from fastapi.testclient import TestClient
import gemini_dub
import long_video
from db import Job, LongVideo, Session, User
from main import app


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        raise SystemExit(1)


c = TestClient(app)
COLORS = ["red", "green", "blue"]


def clip(path, color, seconds):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=25:d={seconds}", "-f", "lavfi",
                    "-i", f"sine=frequency=300:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", path], check=True)


parts = []
for i, (col, sec) in enumerate(zip(COLORS, (13, 13, 13))):
    p = f"{tmp}/part{i}.mp4"
    clip(p, col, sec)
    parts.append(p)

state = {"fail_index": None, "running": 0, "max_running": 0}


def fake_dub(path, target, **kw):
    state["running"] += 1
    state["max_running"] = max(state["max_running"], state["running"])
    try:
        time.sleep(1.0)
        n = len([j for j in os.listdir(os.environ["UPLOAD_DIR"])])   # noqa: F841
        if state["fail_index"] is not None and state.get("fail_path") == __import__("hashlib").md5(open(path, "rb").read()).hexdigest():
            raise RuntimeError("translation failed on purpose")
        segs = [{"start": 1.0, "end": 4.0, "source_text": "x", "translated_text": "မင်္ဂလာပါ။"},
                {"start": 5.0, "end": 8.0, "source_text": "y", "translated_text": "ဒီနေ့ အဆင်ပြေလား။"}]
        return "zh", gemini_dub.finish_segments(segs, kw.get("scene_cuts") or [])
    finally:
        state["running"] -= 1


gemini_dub.dub = fake_dub


def login(email, plan="pro"):
    tok = c.post("/api/auth/register", json={"email": email, "password": "password123"}).json()["token"]
    with Session() as s:
        u = s.execute(__import__("sqlalchemy").select(User).where(User.email == email)).scalar_one()
        u.plan, u.credit_seconds = plan, 0.0
        s.commit()
        uid = u.id
    return {"Authorization": "Bearer " + tok}, uid


H, uid = login("pro@example.com")
std = {"mode": "recap", "output": "dub", "voice_quality": "standard", "voice_type": "Kore"}

# ---- who and what ----
Hp, _ = login("plus@example.com", "plus")
ok(c.post("/api/long", headers=Hp, json={"title": "Film", "seconds": 39, **std}).status_code == 403, "Plus: refused (Pro only)")
ok(c.post("/api/long", headers=H, json={"title": "Film", "seconds": 39, **std, "voice_quality": "premium", "voice_type": "Kore"}).status_code == 403,
   "High quality voice refused")
ok(c.post("/api/long", headers=H, json={"title": "Film", "seconds": 12, **std}).status_code == 400, "not longer than one part: make a normal video")
ok(c.post("/api/long", headers=H, json={"title": "Film", "seconds": 121 * 60, **std}).status_code == 413, "over 120 minutes refused")
with Session() as s:
    s.get(User, uid).monthly_minutes = 1   # 1 credit a month: far too little
    s.commit()
ok(c.post("/api/long", headers=H, json={"title": "Film", "seconds": 39, **std}).status_code == 402, "whole length checked against the credits first")
with Session() as s:
    s.get(User, uid).monthly_minutes = 100000
    s.commit()

r = c.post("/api/long", headers=H, json={"title": "My film", "seconds": 39, **std})
ok(r.status_code == 200, f"Long video started ({r.text})")
lv = r.json()
ok(lv["parts"] == 3 and abs(lv["part_seconds"] - 13) < 0.01, f"39 s -> 3 even parts of 13 s (no tiny last part) ({lv})")
ok(abs(lv["credit_rate"] - 4.0) < 1e-9, "Moe Moe / Ko Ko: 3 + 1 = 4 credits a minute")


def upload(index, path, long_id=lv["id"], headers=H, extra=None):
    with open(path, "rb") as f:
        return c.post("/api/jobs", headers=headers, files={"video_file": (f"p{index}.mp4", f, "video/mp4")},
                      data={"voice_type": "Kore", "voice_quality": "standard", "fit_translation": "false", "aspect": "original",
                            "long_id": long_id, "long_index": str(index), "device_render": "true", **(extra or {})})


def wait_long(lid, statuses=("done", "error", "cancelled"), limit=180):
    end = time.time() + limit
    while time.time() < end:
        v = c.get(f"/api/long/{lid}", headers=H).json()
        if v["status"] in statuses:
            return v
        time.sleep(0.5)
    raise SystemExit(f"timeout: {v}")


# a normal video uploaded at the same time would be blocked by 3 parts if each counted: they count as one
first = upload(0, parts[0])
ok(first.status_code == 200, f"part 1 accepted ({first.text})")
ok(upload(0, parts[0]).status_code == 409, "the same part twice: refused")
state["fail_index"] = 2
state["fail_path"] = __import__("hashlib").md5(open(parts[2], "rb").read()).hexdigest()
for i in (1, 2):
    rr = upload(i, parts[i])
    ok(rr.status_code == 200, f"part {i + 1} accepted ({rr.text})")
with Session() as s:
    from db import active_jobs
    ok(active_jobs(s, uid) <= 1, "the parts of one Long video count as ONE active video")
    jobs = [j for j in s.execute(__import__("sqlalchemy").select(Job).where(Job.user_id == uid)).scalars().all()]
    p0 = next(j for j in jobs if j.params.get("long_index") == 0)
    ok(p0.params.get("device_render") is False, "parts are drawn on the server, never on the device")
    ok(abs(p0.params["credit_rate"] - 4.0) < 1e-9 and abs((p0.charged_seconds + p0.credit_seconds) - 13 * 4) < 0.5,
       f"part charged at the normal rate + 1 ({p0.charged_seconds + p0.credit_seconds:.1f} credit-seconds for 13 s)")
    ok(p0.params["filename"] == "My film · 1/3", "part named after the film")

v = wait_long(lv["id"])
ok(v["status"] == "error" and v["failed_parts"] == [2], f"a failed part makes the film 'error' and names the part ({v['status']}, {v['failed_parts']})")
ok(state["max_running"] <= 2, f"at most LONG_VIDEO_PARALLEL parts at once (max seen {state['max_running']})")
state["fail_index"] = None
rr = upload(2, parts[2])
ok(rr.status_code == 200, "the failed part can be uploaded again")
v = wait_long(lv["id"])
ok(v["status"] == "done" and v.get("video_url"), f"all parts done -> joined ({v['status']} {v.get('error')})")

out = os.path.join(os.environ["OUTPUT_DIR"], f"long_{lv['id']}.mp4")
d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out], capture_output=True, text=True).stdout)
ok(abs(d - 39) < 2.0, f"joined length ~ the film ({d:.2f} s)")


def colour_at(t):
    px = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-i", out, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1x1", "-"],
                        capture_output=True).stdout
    return max(range(3), key=lambda k: px[k])   # 0 red, 1 green, 2 blue


ok([colour_at(t) for t in (0.5, 19.0, 35.0)] == [0, 1, 2], "each part's picture in its place (red, green, blue)")
cues = long_video.read_srt(os.path.join(os.environ["OUTPUT_DIR"], f"long_{lv['id']}.srt"))
starts = sorted(a for a, b, t in cues)
ok(len(cues) >= 6 and any(a >= 13 for a in starts) and any(a >= 26 for a in starts), f"subtitles of every part, shifted by its place ({[round(a, 1) for a in starts]})")
lst = c.get("/api/long", headers=H).json()
ok(lst["allowed"] and lst["items"][0]["id"] == lv["id"], "listed for the user")

# ---- an edit of one part does not change the film ----
with Session() as s:
    pj = next(j for j in s.execute(__import__("sqlalchemy").select(Job).where(Job.user_id == uid)).scalars().all()
              if (j.params or {}).get("long_index") == 0 and j.status == "done")
    proj = pj.data["result"]["project"]
r = c.post(f"/api/jobs/{pj.id}/rerender", headers=H, json={"segments": [{"start": l["start"], "text": l["text"] + " ပါ"} for l in proj["segments"]]})
ok(r.status_code == 200, f"a part can be edited ({r.text[:120]})")
with Session() as s:
    e = s.get(Job, r.json()["job_id"])
    ok(not e.params.get("long_id") and e.params.get("long_part_of") == lv["id"], "the edit is its own video (not part of the film)")

# ---- cancel ----
r2 = c.post("/api/long", headers=H, json={"title": "Second", "seconds": 39, **std}).json()
upload(0, parts[0], long_id=r2["id"])
ok(c.post(f"/api/long/{r2['id']}/cancel", headers=H).json()["status"] == "cancelled", "a Long video can be cancelled")
ok(upload(1, parts[1], long_id=r2["id"]).status_code == 409, "no more parts after cancel")
with Session() as s:
    ok(s.get(LongVideo, r2["id"]).status == "cancelled", "stays cancelled")
print("ALL OK")
