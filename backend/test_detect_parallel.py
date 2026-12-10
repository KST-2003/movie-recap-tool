"""Offline: subtitle detection runs alongside transcription (not before it), and its result still reaches the finished video.
Run: python test_detect_parallel.py   (needs ffmpeg; fake voice, fake transcript, fake detector)"""
import os
import subprocess
import sys
import tempfile
import threading
import time

tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up",
                  OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="2", MAX_ACTIVE_JOBS_PER_USER="3")

from fastapi.testclient import TestClient  # noqa: E402

import gemini_dub  # noqa: E402
import pipeline  # noqa: E402
from main import app  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    fails += 0 if ok else 1


video = f"{tmp}/in.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=6", "-f", "lavfi",
                "-i", "sine=frequency=300:duration=6", "-shortest", "-pix_fmt", "yuv420p", video], check=True)

events = {}
DETECT_S = 1.5


def fake_detect(path, duration):
    events["detect_start"] = time.monotonic()
    events["detect_thread"] = threading.current_thread().name
    time.sleep(DETECT_S)
    events["detect_end"] = time.monotonic()
    # subtitle = corners x1, y1, x2, y2 (as detect_text_regions returns them)
    return {"subtitle": (0.1, 0.78, 0.9, 0.86), "line_height": 0.05, "watermarks": [], "presence": 1.0}


def fake_dub(path, target, **kw):
    events["dub_start"] = time.monotonic()
    events["dub_thread"] = threading.current_thread().name
    time.sleep(DETECT_S)
    return "zh", gemini_dub.finish_segments([{"start": 0.2, "end": 5.5, "source_text": "a",
                                              "translated_text": "မင်္ဂလာပါ။ ဒီနေ့ အဆင်ပြေလား။"}], kw.get("scene_cuts") or [])


pipeline.detect_text_regions = fake_detect
gemini_dub.dub = fake_dub

client = TestClient(app)
tok = client.post("/api/auth/register", json={"email": "p@example.com", "password": "password123"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
with open(video, "rb") as f:
    r = client.post("/api/jobs", headers=H, files={"video_file": ("in.mp4", f, "video/mp4")},
                    data={"voice_type": "su", "blur_subtitles": "true", "remove_watermark": "false", "fit_translation": "false"})
job_id = r.json()["job_id"]
for _ in range(240):
    job = client.get(f"/api/jobs/{job_id}", headers=H).json()
    if job["status"] in ("done", "error", "cancelled"):
        break
    time.sleep(0.5)

check(job["status"] == "done", f"video finished ({job['status']}, {job.get('error')})")
check("dub_start" in events and "detect_start" in events, "detection and transcription both ran")
if "dub_start" in events and "detect_end" in events:
    check(events["dub_start"] < events["detect_end"], "transcription started before detection ended (they overlap)")
    check(events["detect_thread"] != events["dub_thread"], "detection ran on its own thread")
fx = ((job.get("result") or {}).get("project") or {}).get("fx") or {}
check(bool(fx.get("subtitle_rect")), f"detected subtitle band reached the project ({fx.get('subtitle_rect')})")
check(bool(fx.get("caption_px")), "caption size from the detected line height reached the project")
from db import Session, Job  # noqa: E402
with Session() as s:
    row = s.get(Job, job_id)
    log = "\n".join((row.data or {}).get("log") or [])
check("[Subtitle Detection] START" in log, "detection log lines are kept with the video")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
