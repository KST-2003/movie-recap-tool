"""Make a realistic render job WITHOUT paid calls and save exactly what recap_engine.render receives, so the render alone can be
timed on another machine (bench/render_run.py).

The app's own pipeline runs in a throwaway database: transcription is replaced by fake Burmese lines (one every ~4 s), the voice is
the fake tone, speech removal is the CPU Spleeter model, and a manual blur box covers the bottom subtitle band (as for a
Burmese-subtitled drama). When the pipeline calls recap_engine.render, the arguments and every file they point to are copied into
<bundle_dir>, and the job stops there (no local render).

Run from backend/ with its venv:  python -I ../bench/render_capture.py <video> <bundle_dir> [recap|full]"""
import json
import os
import pickle
import shutil
import sys
import tempfile
import time

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
video, bundle = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
mode = sys.argv[3] if len(sys.argv) > 3 else "recap"
os.makedirs(bundle, exist_ok=True)
tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake",
                  DUB_PROVIDER="gemini", SEPARATION_PROVIDER="spleeter", DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="1",
                  MAX_ACTIVE_JOBS_PER_USER="5", DEFAULT_DAILY_MINUTES="1000", GEMINI_API_KEY="", GOOGLE_API_KEY="",
                  AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", RUNPOD_API_KEY="")
from fastapi.testclient import TestClient  # noqa: E402

import gemini_dub  # noqa: E402
import pipeline  # noqa: E402
import recap_engine  # noqa: E402
from common import media_duration  # noqa: E402
from main import app  # noqa: E402

LINES = ["ဒီကောင်လေးက တကယ်တော့ ဒီမြို့ကို ရောက်လာတာ မကြာသေးပါဘူး။", "သူမက သူ့ကို ကြည့်ပြီး ပြုံးလိုက်ပါတယ်။",
         "ဒါပေမဲ့ သူတို့နှစ်ယောက်ကြားမှာ လျှို့ဝှက်ချက်တစ်ခု ရှိနေပါတယ်။", "နောက်တစ်နေ့ မနက်မှာတော့ အရာအားလုံး ပြောင်းလဲသွားပါတော့တယ်။"]


def fake_dub(path, target, **kw):
    dur = min(media_duration(path), kw.get("max_seconds") or 1e9)
    segs, t, k = [], 0.5, 0
    while t + 3.0 < dur:
        segs.append({"start": t, "end": t + 3.2, "source_text": "x", "translated_text": LINES[k % len(LINES)],
                     "speaker": f"S{k % 3}", "gender": "female" if k % 3 else "male"})
        t += 4.0
        k += 1
    return "ko", segs


gemini_dub.dub = fake_dub


class Captured(Exception):
    pass


def capture(video_path, segments, scenes, fx, output_path, work_dir, tag, timeout=1800, on_progress=None, voice_track=None):
    files = {}

    def keep(p):
        if not p or not isinstance(p, str) or not os.path.isfile(p):
            return p
        if p not in files:
            name = f"f{len(files)}{os.path.splitext(p)[1]}"
            shutil.copyfile(p, os.path.join(bundle, name))
            files[p] = name
        return "@" + files[p]

    segs = []
    for s in segments:
        s = dict(s)
        for k in ("audio_path", "render_audio_path"):
            if k in s:
                s[k] = keep(s[k])
        segs.append(s)
    for k in ("logo_path", "background_path", "music_path", "bg_music_path"):
        if hasattr(fx, k):
            setattr(fx, k, keep(getattr(fx, k)))
    for k, v in list(vars(fx).items()):
        if isinstance(v, str) and os.path.isfile(v):
            setattr(fx, k, keep(v))
    vt = None
    if voice_track:
        vt = (keep(voice_track[0]), voice_track[1])
    with open(os.path.join(bundle, "render_args.pkl"), "wb") as f:
        pickle.dump({"segments": segs, "scenes": scenes, "fx": fx, "voice_track": vt, "timeout": timeout,
                     "video": os.path.basename(video_path)}, f)
    print(f"CAPTURED {len(segments)} segments, {len(scenes)} scenes, {len(files)} files, output {sum(s.out_len for s in scenes):.0f}s",
          flush=True)
    raise Captured()


recap_engine.render = capture
pipeline.render = capture
client = TestClient(app)
tok = client.post("/api/auth/register", json={"email": "bench@example.com", "password": "password123"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
data = {"mode": mode, "voice_type": "su", "fit_translation": "false", "enable_flip": "false", "blur_subtitles": "true",
        "remove_watermark": "false", "background": "separate", "manual_blurs": json.dumps([[0.05, 0.84, 0.90, 0.12]])}
with open(video, "rb") as f:
    r = client.post("/api/jobs", headers=H, files={"video_file": ("in.mp4", f, "video/mp4")}, data=data)
assert r.status_code == 200, r.text
jid = r.json()["job_id"]
while True:
    j = client.get(f"/api/jobs/{jid}", headers=H).json()
    if j["status"] in ("done", "error"):
        break
    time.sleep(1)
print("job:", j["status"], (j.get("error") or "")[:200])
print("bundle ok" if os.path.isfile(os.path.join(bundle, "render_args.pkl")) else "NO CAPTURE")
