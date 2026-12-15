"""Offline: on-screen subtitles as a reference for the transcription (subtitle_text.py + pipeline, 2026-12-15).
1. read_band reads drawn English subtitle lines with their times; readable() says yes for Chinese / English, no for Burmese.
2. In a real job the transcription parts get the subtitle text when the band is ready in time, and do NOT wait longer than
   SUBTITLE_HINT_WAIT when detection is slow.
Run: python test_subtitle_text.py   (needs ffmpeg; no network: Gemini and the detector are faked in part 2)"""
import os
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up",
                  OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="2", MAX_ACTIVE_JOBS_PER_USER="3",
                  SUBTITLE_HINT_WAIT="2")

import subtitle_text  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    fails += 0 if ok else 1


# ---------- 1. reading the band ----------
W, H, FPS = 960, 540, 10
LINES = [(0.5, 3.0, "The fisherman found a pearl"), (3.5, 6.0, "Nobody believed his story"), (6.5, 9.5, "Then the storm came at night")]
font = ImageFont.load_default(size=44)   # Latin letters (the Myanmar fonts draw them as boxes)
video = os.path.join(tmp, "subs.mp4")
proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                         "-i", "-", "-f", "lavfi", "-i", "sine=frequency=300:duration=10", "-shortest", "-c:v", "libx264",
                         "-pix_fmt", "yuv420p", video], stdin=subprocess.PIPE)
bg = np.full((H, W, 3), 70, np.uint8)
for i in range(10 * FPS):
    t = i / FPS
    img = Image.fromarray(bg)
    for a, b, text in LINES:
        if a <= t < b:
            d = ImageDraw.Draw(img)
            d.text(((W - d.textlength(text, font=font)) / 2, H * 0.82), text, font=font, fill="white", stroke_width=1, stroke_fill="white")
    proc.stdin.write(img.tobytes())
proc.stdin.close()
proc.wait()

band = (0.2, 0.8, 0.8, 0.92)
lines = subtitle_text.read_band(video, band, 0.0, 10.0)
texts = [ln["text"].lower().replace(" ", "") for ln in lines]
check(len(lines) == 3, f"three subtitle lines read ({[ln['text'] for ln in lines]})")
check(any("pearl" in t for t in texts) and any("storm" in t for t in texts), "the words are read")
if len(lines) == 3:
    check(all(abs(ln["start"] - a) <= 0.6 and abs(ln["end"] - b) <= 0.7 for ln, (a, b, _) in zip(lines, LINES)),
          f"times follow the screen ({[(ln['start'], ln['end']) for ln in lines]})")
part = subtitle_text.read_band(video, band, 3.2, 6.2)
check(len(part) == 1 and "believed" in part[0]["text"].lower().replace(" ", ""), "a time span reads only its own lines")
note = subtitle_text.prompt_note(part, 3.2)
check("ON-SCREEN SUBTITLES" in note and note.count("\n0.") + note.count("\n1.") >= 1, "prompt note times are relative to the part")
check(subtitle_text.prompt_note([], 0) == "", "no lines: no note")
check(subtitle_text.readable(["可始终无法改变家里的窘境", "她时常吃不上一顿饱饭", "直到女孩成人后"]), "Chinese subtitles are readable")
check(subtitle_text.readable(["The fisherman found", "Nobody believed", "Then the storm"]), "English subtitles are readable")
check(not subtitle_text.readable([]), "Burmese band (no readable text) is not")
check(not subtitle_text.readable(["$#@", "~~", "|||"]), "symbols are not")

# ---------- 2. in a real job ----------
from fastapi.testclient import TestClient  # noqa: E402

import gemini_dub  # noqa: E402
import pipeline  # noqa: E402
from main import app  # noqa: E402

pipeline.SUBTITLE_HINT_WAIT = 2.0
events = {}
DETECT = {"s": 0.3}


def fake_detect(path, duration):
    time.sleep(DETECT["s"])
    return {"subtitle": band, "line_height": 0.05, "watermarks": [], "presence": 1.0,
            "texts": ["The fisherman found", "Nobody believed", "Then the storm"]}


def fake_dub(path, target, **kw):
    hint = kw.get("hint")
    t = time.monotonic()
    events["note"] = hint(0.0, 10.0) if hint else None
    events["hint_wait"] = time.monotonic() - t
    return "en", gemini_dub.finish_segments([{"start": 0.5, "end": 3.0, "source_text": "a", "translated_text": "မင်္ဂလာပါ။"}],
                                            kw.get("scene_cuts") or [])


pipeline.detect_text_regions = fake_detect
gemini_dub.dub = fake_dub
client = TestClient(app)
tok = client.post("/api/auth/register", json={"email": "h@example.com", "password": "password123"}).json()["token"]
HD = {"Authorization": f"Bearer {tok}"}


def run_job():
    events.clear()
    with open(video, "rb") as f:
        r = client.post("/api/jobs", headers=HD, files={"video_file": ("in.mp4", f, "video/mp4")},
                        data={"voice_type": "su", "blur_subtitles": "true", "remove_watermark": "false", "fit_translation": "false"})
    job_id = r.json()["job_id"]
    for _ in range(240):
        job = client.get(f"/api/jobs/{job_id}", headers=HD).json()
        if job["status"] in ("done", "error", "cancelled"):
            return job
        time.sleep(0.5)
    return job


job = run_job()
check(job["status"] == "done", f"video finished ({job['status']}, {job.get('error')})")
check(bool(events.get("note")) and "pearl" in events["note"].lower().replace(" ", ""), "band ready in time: the part gets the subtitle text")

DETECT["s"] = 6.0   # detection slower than the cap
job = run_job()
check(job["status"] == "done", f"slow detection: video still finished ({job['status']})")
check(events.get("note") == "", "slow detection: the part goes without the subtitle text")
check(events.get("hint_wait", 99) <= pipeline.SUBTITLE_HINT_WAIT + 0.5, f"and waits no longer than the cap ({events.get('hint_wait', 0):.1f}s)")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
