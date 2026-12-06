"""Offline test: Story Recap as a video job in the app (mode=story). Gemini and the voice are faked (story_recap.FakeLLM + the fake TTS
tone), so no network. Checks: the upload rules (Nara voice only, voice-over + subtitles, server render, length 1-5 min), the run through
the normal job (progress, result video + subtitles, no editor project), and Cancel. Run: python test_story_app.py"""
import os, subprocess, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", DEFAULT_DAILY_MINUTES="1000", ALLOW_SIGNUP="true")
from fastapi.testclient import TestClient
import standard_voices
import story_recap
NARA = [{"id": "nara:ko-banyar", "name": "Zayar", "name_my": "ဇေယျာ", "engine": "nara", "gender": "male", "sample_url": ""},
        {"id": "nara:shoon", "name": "Hla Hla", "name_my": "လှလှ", "engine": "nara", "gender": "female", "sample_url": ""}]
standard_voices.nara_list = lambda: NARA            # no Nara model files in a test
standard_voices.usable = lambda v: True
story_recap.RealLLM = story_recap.FakeLLM           # fake Gemini answers
story_recap.StoryRun._resolve_voice = lambda self, v: "Kore"   # the fake voice (tones)
from main import app
from db import Job, Session


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: raise SystemExit(1)


video = f"{tmp}/v.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=40", "-f", "lavfi", "-i", "sine=frequency=300:duration=40",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", video], check=True)
c = TestClient(app)
H = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "a@example.com", "password": "password123"}).json()["token"]}


def post(data):
    with open(video, "rb") as f:
        return c.post("/api/jobs", headers=H, files={"video_file": ("v.mp4", f, "video/mp4")}, data=data)


def wait(jid, limit=300):
    t = time.time()
    while (j := c.get(f"/api/jobs/{jid}", headers=H).json())["status"] in ("queued", "running"):
        if time.time() - t > limit:
            raise SystemExit("FAIL timed out")
        time.sleep(0.5)
    return j


r = post({"mode": "story", "voice_type": "Charon", "voice_quality": "premium", "output": "subtitles", "device_render": "true", "story_minutes": "9"})
ok(r.status_code == 200, f"story upload accepted ({r.status_code} {r.text[:120]})")
jid = r.json()["job_id"]
with Session() as s:
    p = s.get(Job, jid).params
ok(p["mode"] == "story" and p["voice_type"] == "nara:ko-banyar", f"a male Gemini pick becomes the male Nara voice ({p['voice_type']})")
ok(p["voice_quality"] == "standard" and p["output"] == "dub" and p["device_render"] is False, "Standard, voice-over + subtitles, drawn by the server")
ok(p["story_minutes"] == 5.0, f"target length clamped to 5 min ({p['story_minutes']})")
seen = set()
t = time.time()
while (j := c.get(f"/api/jobs/{jid}", headers=H).json())["status"] in ("queued", "running") and time.time() - t < 300:
    seen.add(j.get("stage"))
    time.sleep(0.2)
j = wait(jid)
ok(j["status"] == "done", f"story video finished ({j['status']} {j.get('error')})")
ok(any(s and "story" in s.lower() or s in ("Watching the video", "Writing the narration", "Voiceover") for s in seen), f"story stages shown: {sorted(x for x in seen if x)}")
ok(bool((j.get("result") or {}).get("video_url")), "result video link given")
with Session() as s:
    res = (s.get(Job, jid).data or {}).get("result") or {}
ok(res.get("project") is None and res.get("video_file") and res.get("subtitle_file"), "result: video + subtitles, no editor project")
ok(len(res.get("story", {}).get("lines", [])) > 0, f"narration lines kept ({len(res['story']['lines'])})")
ok(not os.path.exists(f"{tmp}/out/story_{jid}"), "work folder removed")
out = f"{tmp}/out/{res['video_file']}" if not os.path.isabs(res["video_file"]) else res["video_file"]
if os.path.exists(out):
    d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out], capture_output=True, text=True).stdout or 0)
    ok(d > 3, f"output video has a real length ({d:.1f}s)")

r = post({"mode": "story", "voice_type": "Kore", "story_minutes": "2"})
jid2 = r.json()["job_id"]
time.sleep(0.5)
c.post(f"/api/jobs/{jid2}/cancel", headers=H)
j2 = wait(jid2)
ok(j2["status"] == "cancelled", f"a story video can be cancelled ({j2['status']})")
with Session() as s:
    ok(s.get(Job, jid2).params["voice_type"] == "nara:shoon", "a female pick becomes the female Nara voice")

ok(post({"mode": "nope"}).status_code == 400, "an unknown mode is still refused")
standard_voices.nara_list = lambda: []
r = post({"mode": "story"})
ok(r.status_code == 503, f"no Nara voices on the server: story refused ({r.status_code})")
print("ALL OK")
