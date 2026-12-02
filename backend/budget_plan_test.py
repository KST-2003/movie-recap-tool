"""Budget plan, end to end: the REAL pipeline (detection, transcribe+translate, fit, voice, render) on a real video with
  text  = gemini-3.1-flash-lite (transcribe/translate AND the fit rewrites; 3.8 Flash only as a backup if Flash-Lite is down)
  voice = Standard (Azure Neural: my-MM-NilarNeural / my-MM-ThihaNeural)
Runs in a throw-away data folder (never touches data/app.db). Usage: venv/bin/python budget_plan_test.py [video] [voice_type]
Writes research/budget_plan/<stamp>/: result.mp4, summary.json (time, usage per model, THB per video minute now / Jan 2027)."""
import glob, json, os, shutil, subprocess, sys, tempfile, time

VIDEO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "samples/recap.mp4")
VOICE = sys.argv[2] if len(sys.argv) > 2 else "su"
tmp = tempfile.mkdtemp(prefix="budget_")
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db",
                  MAX_VIDEO_MINUTES="30", DEFAULT_DAILY_MINUTES="1000", ALLOW_SIGNUP="true",
                  GEMINI_TEXT_MODELS="gemini-3.1-flash-lite,gemini-3.8-flash", GEMINI_DUB_MODEL="gemini-3.1-flash-lite",
                  ANTHROPIC_API_KEY="")   # empty: the fit rewrites go to Gemini Flash-Lite instead of Claude
from dotenv import load_dotenv
load_dotenv()   # keeps the values above (dotenv never overrides), adds the Gemini / Azure keys
from fastapi.testclient import TestClient
from main import app
import usage
from db import Session, Job

dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", VIDEO], capture_output=True, text=True).stdout)
OUT = os.path.join("..", "research", "budget_plan", time.strftime("%Y%m%d-%H%M%S"))
os.makedirs(OUT, exist_ok=True)
client = TestClient(app)
reg = client.post("/api/auth/register", json={"email": "budget@example.com", "password": "password123"})
if reg.status_code != 200:
    sys.exit(f"could not make the test account: {reg.status_code} {reg.text}")
tok = reg.json()["token"]
H = {"Authorization": f"Bearer {tok}"}
print(f"video {VIDEO} ({dur:.0f}s), voice_quality=standard, voice_type={VOICE}", flush=True)
t0 = time.time()
with open(VIDEO, "rb") as f:
    r = client.post("/api/jobs", headers=H, files={"video_file": (os.path.basename(VIDEO), f, "video/mp4")},
                    data={"voice_type": VOICE, "voice_quality": "standard", "mode": "recap"})
if r.status_code != 200:
    sys.exit(f"upload refused: {r.status_code} {r.text}")
job_id = r.json()["job_id"]
last = None
while True:
    j = client.get(f"/api/jobs/{job_id}", headers=H).json()
    if (j.get("stage"), j.get("progress")) != last:
        last = (j.get("stage"), j.get("progress"))
        print(f"  {time.time() - t0:5.0f}s  {j.get('progress')}%  {j.get('stage')}", flush=True)
    if j["status"] in ("done", "error", "cancelled"):
        break
    time.sleep(3)
total = time.time() - t0
time.sleep(2)
with Session() as s:
    job = s.get(Job, job_id)
    data = dict(job.data or {})
u = data.get("usage") or {}
JAN = {"gemini-3.8-flash": {"in": 1.50, "out": 7.50}}
table = usage.prices(); table.update({k: {**table.get(k, {}), **v} for k, v in JAN.items()})
now, jan = usage.cost_thb(u), usage.cost_thb(u, table=table)
per_model = {m: round(usage.cost_thb({m: v})["thb"], 3) for m, v in u.items()}
mins = dur / 60
summary = {"video": VIDEO, "duration_s": round(dur, 1), "status": j["status"], "error": j.get("error"), "wall_seconds": round(total),
           "usage": u, "thb_by_model": per_model, "thb_total_now": round(now["thb"], 3), "thb_total_jan2027": round(jan["thb"], 3),
           "thb_per_video_min_now": round(now["thb"] / mins, 3), "thb_per_video_min_jan2027": round(jan["thb"] / mins, 3),
           "unpriced": now["unpriced"], "stages": data.get("stages"), "error_detail": data.get("error_detail"), "failed_stage": data.get("failed_stage")}
outs = glob.glob(f"{tmp}/out/**/*.mp4", recursive=True)
if outs:
    shutil.copy(max(outs, key=os.path.getmtime), os.path.join(OUT, "result.mp4"))
    summary["result"] = os.path.join(OUT, "result.mp4")
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps({k: v for k, v in summary.items() if k not in ("usage", "stages")}, ensure_ascii=False, indent=1, default=str), flush=True)
print(f"\nDONE -> {OUT}", flush=True)
