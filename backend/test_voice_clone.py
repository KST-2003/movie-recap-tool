"""Offline test of voice clone (voice_clones.py) with a FAKE RunPod API: saving a voice (consent, length, limits, GPU off), the sample made on the
GPU, a recap voiced in the user's own voice (clip sent once per job, not per line), the rules (recap / High quality only, own voices only,
never another voice when the GPU fails), edits, delete (refused while in use, files gone) and account delete. Run: python test_voice_clone.py"""
import base64
import os
import subprocess
import tempfile
import time

tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up",
                  OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="2", MAX_ACTIVE_JOBS_PER_USER="5",
                  RUNPOD_API_KEY="test-key", VOXCPM_ENDPOINT_ID="ep1", PUBLIC_API_BASE="", SEPARATION_PROVIDER="off")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)

from fastapi.testclient import TestClient  # noqa: E402

import gemini_dub  # noqa: E402
import pipeline  # noqa: E402
import voice_clones  # noqa: E402
import voxcpm_tts  # noqa: E402
from db import Job, Session, VoiceClone  # noqa: E402
from main import app  # noqa: E402

passed = 0


def ok(cond, msg):
    global passed
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)
    passed += 1


client = TestClient(app)
RP = {"jobs": {}, "runs": [], "fail": False, "n": 0}


def ogg(seconds: float) -> bytes:
    out = f"{tmp}/clip_{time.time_ns()}.ogg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds:.2f}",
                    "-ar", "48000", "-c:a", "libopus", out], check=True)
    return open(out, "rb").read()


def fake_call(path, data=None, timeout=30.0):
    kind, _, rest = path.partition("/")
    if kind == "run":
        RP["n"] += 1
        jid = f"j{RP['n']}"
        RP["jobs"][jid] = data["input"]
        RP["runs"].append(data["input"])
        return {"id": jid, "status": "IN_QUEUE"}
    if kind == "cancel":
        return {}
    if kind == "status":
        inp = RP["jobs"][rest]
        if RP["fail"]:
            return {"id": rest, "status": "FAILED", "error": "worker crashed"}
        if inp.get("task") == "warmup":
            return {"id": rest, "status": "COMPLETED", "output": {"ready": True}}
        clips = [{"id": ln["id"], "audio_b64": base64.b64encode(ogg(0.8 + len(ln["text"]) * 0.01)).decode(), "seconds": 1.0}
                 for ln in inp["lines"]]
        return {"id": rest, "status": "COMPLETED", "executionTime": 3000, "delayTime": 500,
                "output": {"clips": clips, "gpu_seconds": 2.5, "voices_per_line": True}}
    raise AssertionError(path)


voxcpm_tts._call = fake_call
voice_clones.start_sample = lambda uid: voice_clones._make_sample(uid)   # same thread: the test reads the result at once


def register(name):
    return {"Authorization": "Bearer " + client.post("/api/auth/register", json={"email": name, "password": "password123"}).json()["token"]}


H, H2 = register("aye@example.com"), register("bo@example.com")


def recording(seconds: float, name: str) -> str:
    path = f"{tmp}/{name}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.8", "-f", "lavfi", "-i",
                    f"sine=frequency=220:duration={seconds}", "-filter_complex", "[0][1]concat=n=2:v=0:a=1", path], check=True)
    return path


def add(h, path, **data):
    with open(path, "rb") as f:
        return client.post("/api/voice-clones", headers=h, files={"audio": (os.path.basename(path), f, "audio/webm")},
                           data={"name": "My voice", "gender": "male", "consent": "true", **data})


# ---------- 1. saving a voice ----------
good, short = recording(9, "good.m4a"), recording(3, "short.m4a")
lst = client.get("/api/voice-clones", headers=H).json()
ok(lst["items"] == [] and lst["enabled"] and lst["max"] == 3 and "ဇာတ်လမ်း" in lst["read_text"], "empty list, GPU on, sentence to read")
ok(client.get("/api/voice-clones").status_code == 401, "list needs a login")
ok(add(H, good, consent="false").status_code == 400, "no consent tick: refused")
ok(add(H, short).json()["detail"] == voice_clones.TOO_SHORT, "under 6 s of speech: refused")
bad = f"{tmp}/bad.webm"
open(bad, "wb").write(b"not audio at all")
ok(add(H, bad).json()["detail"] == voice_clones.UNREADABLE, "a file that is not sound: refused")
os.environ["VOXCPM"] = "0"
ok(add(H, good).status_code == 503, "GPU switched off: 503, nothing saved")
del os.environ["VOXCPM"]
runs = len(RP["runs"])
r = add(H, good)
ok(r.status_code == 200 and r.json()["id"].startswith("clone:"), f"a 9 s recording is saved ({r.text[:120]})")
voice = r.json()["id"]
uid = voice.split(":")[1]
with Session() as s:
    row = s.query(VoiceClone).filter_by(uid=uid).one()
    ref = os.path.join(voice_clones.DIR, row.ref_file)
    ok(row.status == "ready" and row.consent_at is not None and row.sample_file, "sample made on the GPU, consent time stored")
ok(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0", ref],
                  capture_output=True, text=True).stdout.strip() == "24000,1", "kept as 24 kHz mono")
ok(abs(row.ref_seconds - 9) < 0.6, f"leading silence trimmed ({row.ref_seconds} s)")
sample_run = RP["runs"][runs]
ok(sample_run["voice"].get("wav_b64") and sample_run["voice"]["text"] and "voice" not in sample_run["lines"][0],
   "the clip itself is sent as the job's voice")
ok(client.get(f"/api/voice-clones/{uid}/sample", headers=H).status_code == 200, "the sample can be played")
ok(client.get(f"/api/voice-clones/{uid}/sample", headers=H2).status_code == 404, "...not by another user")
for i in range(2):
    add(H, good, name=f"v{i}")
ok(add(H, good).json()["detail"] == voice_clones.TOO_MANY, "a 4th voice: refused")
RP["fail"] = True
r = add(H2, good, gender="female")
RP["fail"] = False
with Session() as s:
    ok(s.query(VoiceClone).filter_by(uid=r.json()["id"].split(":")[1]).one().status == "failed", "GPU failing on the sample: voice marked failed")
failed_voice = r.json()["id"]

# ---------- 2. a recap in the user's own voice ----------
video = f"{tmp}/in.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=25:d=12", "-f", "lavfi", "-i",
                "sine=frequency=300:duration=12", "-shortest", "-pix_fmt", "yuv420p", video], check=True)
TEXT = "မင်္ဂလာပါ။ ဒီနေ့ အဆင်ပြေလား။"
fake = [{"start": 0.1, "end": 3.0, "source_text": "a", "translated_text": TEXT},
        {"start": 3.2, "end": 6.0, "source_text": "b", "translated_text": "အံ့သြစရာ ကောင်းတယ်။"},
        {"start": 6.2, "end": 11.5, "source_text": "c", "translated_text": TEXT + " " + TEXT}]
gemini_dub.dub = lambda path, target, **kw: ("zh", gemini_dub.finish_segments([dict(s) for s in fake], kw.get("scene_cuts") or []))
synth_calls = []
real_synth = pipeline.synthesize
pipeline.synthesize = lambda text, voice, path, chooser=None, style=None, ladder=True: (synth_calls.append((text, voice)), real_synth(text, voice, path))[1]


def upload(h=H, **data):
    with open(video, "rb") as f:
        return client.post("/api/jobs", headers=h, files={"video_file": ("in.mp4", f, "video/mp4")},
                           data={"fit_translation": "false", "blur_subtitles": "false", "remove_watermark": "false", **data})


def wait(job_id, h=H):
    for _ in range(240):
        j = client.get(f"/api/jobs/{job_id}", headers=h).json()
        if j["status"] in ("done", "error", "failed", "cancelled"):
            return j
        time.sleep(0.5)
    raise TimeoutError


ok(upload(voice_type=voice, voice_quality="standard").json()["detail"] == voice_clones.RECAP_ONLY, "Standard quality + own voice: refused")
ok(upload(voice_type=voice, voice_quality="premium", mode="full").json()["detail"] == voice_clones.RECAP_ONLY, "full movie + own voice: refused")
ok(upload(h=H2, voice_type=voice, voice_quality="premium").status_code == 400, "another user's voice: refused")
ok(upload(h=H2, voice_type=failed_voice, voice_quality="premium").json()["detail"] == voice_clones.NOT_READY, "a voice whose sample failed: refused")
os.environ["VOXCPM"] = "0"
ok(upload(voice_type=voice, voice_quality="premium").status_code == 503, "GPU off at upload: 503 (never another voice)")
del os.environ["VOXCPM"]
runs = len(RP["runs"])
r = upload(voice_type=voice, voice_quality="premium")
ok(r.status_code == 200, f"recap with the own voice accepted ({r.text[:120]})")
jid = r.json()["job_id"]
with Session() as s:
    p = s.get(Job, jid).params
ok(p["voice_clone"] and p["gpu_voice"] and p["reserved_model"] == voxcpm_tts.MODEL, "admitted on the GPU, marked as the user's voice")
job = wait(jid)
ok(job["status"] == "done", f"video finished ({job.get('error')})")
voice_runs = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(voice_runs) == 1 and isinstance(voice_runs[0]["voice"], dict) and all("voice" not in ln for ln in voice_runs[0]["lines"]),
   "all lines in ONE GPU job, the clip sent once (not per line)")
ok(synth_calls == [], "no other voice engine was used")
proj = job["result"]["project"]
ok(proj["voice"] == voice and proj["tts_model"] == voxcpm_tts.MODEL, "project keeps the own voice")

# ---------- 3. edits, and no fallback ----------
lines = [{"start": s["start"], "text": s["text"]} for s in proj["segments"]]
lines[1]["text"] = "စာကြောင်းအသစ်။"
runs = len(RP["runs"])
r = client.post(f"/api/jobs/{jid}/rerender", headers=H, json={"segments": lines})
ok(r.status_code == 200, f"edit accepted ({r.text[:120]})")
ok(wait(r.json()["job_id"])["status"] == "done", "edit finished")
vr = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(vr) == 1 and len(vr[0]["lines"]) == 1 and isinstance(vr[0]["voice"], dict), "only the changed line re-voiced, in the own voice")
lines[0]["text"] = "နောက်ထပ် ပြင်ဆင်မှု။"
RP["fail"] = True
r = client.post(f"/api/jobs/{jid}/rerender", headers=H, json={"segments": lines})
j = wait(r.json()["job_id"])
RP["fail"] = False
ok(j["status"] in ("error", "failed") and synth_calls == [], f"GPU failing: the video fails, no other voice is used ({j['status']})")

# ---------- 4. delete ----------
with Session() as s:
    s.get(Job, jid).status = "running"
    s.commit()
ok(client.delete(f"/api/voice-clones/{uid}", headers=H).status_code == 409, "delete refused while a video with the voice runs")
with Session() as s:
    s.get(Job, jid).status = "done"
    s.commit()
ok(client.delete(f"/api/voice-clones/{uid}", headers=H2).status_code == 404, "another user cannot delete it")
ok(client.delete(f"/api/voice-clones/{uid}", headers=H).status_code == 200 and not os.path.exists(ref), "deleted, recording gone")
ok(upload(voice_type=voice, voice_quality="premium").status_code == 400, "a deleted voice cannot be used")

# ---------- 5. account delete removes the recordings ----------
other = client.get("/api/voice-clones", headers=H).json()["items"]
with Session() as s:
    files = [os.path.join(voice_clones.DIR, s.query(VoiceClone).filter_by(uid=v["id"].split(":")[1]).one().ref_file) for v in other]
r = client.request("DELETE", "/api/account", headers=H, json={"password": "password123"})
ok(r.status_code == 200, f"account deleted ({r.text[:100]})")
with Session() as s:
    ok(s.query(VoiceClone).count() == 1 and not any(os.path.exists(f) for f in files), "its voices and recordings are gone (other user's kept)")

print(f"ALL OK ({passed} checks)")
