"""Benchmark: wall time per pipeline stage for one real job, run through the app's own API in a throwaway database.

Transcribe + translate = REAL Gemini (paid, owner approved 2026-12-14). Voice = fake tone by default (TTS_PROVIDER=fake; Nara is timed
separately). Separation = the CPU Spleeter ONNX model (SEPARATION_PROVIDER=spleeter), never the billed GPU endpoint.
Stage times come from the `[name] DONE in Xs` lines pipeline_stage() prints.

Run from backend/ with its venv:  python -I ../bench/time_stages.py <video> <out.json> <recap|full>"""
import io
import json
import os
import re
import sys
import tempfile
import time
from contextlib import redirect_stdout

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
video, out, mode = sys.argv[1], sys.argv[2], sys.argv[3]
tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out",
                  TTS_PROVIDER=os.getenv("BENCH_TTS", "fake"), DUB_PROVIDER="gemini", SEPARATION_PROVIDER="spleeter",
                  DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="1", MAX_ACTIVE_JOBS_PER_USER="5",
                  DEFAULT_DAILY_MINUTES="1000", AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", RUNPOD_API_KEY="")
from dotenv import load_dotenv  # noqa: E402

load_dotenv()   # adds the Gemini key; never overrides the values above
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402

log = io.StringIO()


class Tee(io.TextIOBase):
    def write(self, s):
        log.write(s)
        sys.__stdout__.write(s)
        return len(s)

    def flush(self):
        sys.__stdout__.flush()


client = TestClient(app)
tok = client.post("/api/auth/register", json={"email": "bench@example.com", "password": "password123"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
data = {"mode": mode, "voice_type": os.getenv("BENCH_VOICE", "su"), "fit_translation": "true", "enable_flip": "false",
        "blur_subtitles": "true", "remove_watermark": "false", "background": "separate"}
t0 = time.time()
with redirect_stdout(Tee()):
    with open(video, "rb") as f:
        r = client.post("/api/jobs", headers=H, files={"video_file": ("in.mp4", f, "video/mp4")}, data=data)
    t_upload = time.time() - t0
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    stages_seen = []
    while True:
        j = client.get(f"/api/jobs/{jid}", headers=H).json()
        if not stages_seen or stages_seen[-1][1] != j.get("stage"):
            stages_seen.append((round(time.time() - t0, 1), j.get("stage")))
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.5)
total = time.time() - t0
stages = [(m.group(1), float(m.group(2))) for m in re.finditer(r"\] \[(.+?)\] DONE in ([\d.]+)s", log.getvalue())]
res = {"video": os.path.basename(video), "mode": mode, "status": j["status"], "error": j.get("error"), "upload_s": round(t_upload, 1),
       "total_s": round(total, 1), "run_seconds": j.get("run_seconds"), "stages": stages, "app_stage_timeline": stages_seen,
       "separation_lines": [ln for ln in log.getvalue().splitlines() if "separat" in ln.lower() or "spleeter" in ln.lower()][:10]}
with open(out, "w") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "app_stage_timeline"}, ensure_ascii=False))
