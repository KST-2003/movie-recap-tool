"""Offline test of the GPU narrator voice (VoxCPM2 on RunPod) and GPU speech removal (Demucs), with a FAKE RunPod API.
Covers: upload rules (narrator -> GPU only for High-quality recap), whole job voiced on the GPU (no other voice requests), editor
re-render re-voices only the changed line on the GPU, whole-video fallback when the GPU fails, GPU cost per video, signed sound links
for speech removal (download / upload once / bad signature), Spleeter fallback. Run: python test_voxcpm.py   (needs ffmpeg)"""
import base64
import os
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse

tmp = tempfile.mkdtemp()
os.environ.update(ALLOW_SIGNUP="true", AZURE_SPEECH_KEY="", AZURE_SPEECH_REGION="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up",
                  OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", RECAP_WORKERS="2", MAX_ACTIVE_JOBS_PER_USER="5",
                  RUNPOD_API_KEY="test-key", VOXCPM_ENDPOINT_ID="ep1", PUBLIC_API_BASE="https://example.test", SEPARATION_PROVIDER="auto")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)

from fastapi.testclient import TestClient  # noqa: E402

import audio_tools  # noqa: E402
import gemini_dub  # noqa: E402
import gpu_files  # noqa: E402
import pipeline  # noqa: E402
import usage  # noqa: E402
import voxcpm_tts  # noqa: E402
from db import Job, Session  # noqa: E402
from main import app  # noqa: E402

passed = 0


def ok(cond, msg):
    global passed
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)
    passed += 1


client = TestClient(app)

# ---------- fake RunPod ----------
RP = {"jobs": {}, "runs": [], "cancelled": [], "fail": False, "n": 0}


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
        RP["cancelled"].append(rest)
        return {}
    if kind == "status":
        inp = RP["jobs"][rest]
        if RP["fail"]:
            return {"id": rest, "status": "FAILED", "error": "worker crashed"}
        if inp.get("task") == "separate":   # what the GPU worker does: fetch the sound by its link, upload the music by its link
            g = client.get(urlparse(inp["audio_url"]).path + "?" + urlparse(inp["audio_url"]).query)
            assert g.status_code == 200, g.text
            u = urlparse(inp["upload_url"])
            r = client.put(u.path + "?" + u.query, content=ogg(2.0))
            assert r.status_code == 200, r.text
            return {"id": rest, "status": "COMPLETED", "executionTime": 2000, "output": {"seconds": 2.0, "gpu_seconds": 1.1}}
        clips = [{"id": ln["id"], "audio_b64": base64.b64encode(ogg(0.8 + len(ln["text"]) * 0.01)).decode(), "seconds": 1.0}
                 for ln in inp["lines"]]
        return {"id": rest, "status": "COMPLETED", "executionTime": 3000, "delayTime": 500,
                "output": {"clips": clips, "gpu_seconds": 2.5, **({"voices_per_line": True} if RP.get("per_line", True) else {})}}
    raise AssertionError(path)


voxcpm_tts._call = fake_call

# ---------- 1. rules ----------
ok(len(voxcpm_tts.narrators()) == 9 and voxcpm_tts.fallback_voice("NAR-02") == "Kore" and voxcpm_tts.fallback_voice("Puck") == "Puck",
   "9 narrators; a narrator falls back to the Gemini voice of the same gender, other voices unchanged")
ok(voxcpm_tts.usable_for("recap", "dub", "premium", "NAR-01") and voxcpm_tts.usable_for("full", "dub", "premium", "NAR-01")
   and not voxcpm_tts.usable_for("recap", "dub", "standard", "NAR-01") and not voxcpm_tts.usable_for("recap", "subtitles", "premium", "NAR-01")
   and not voxcpm_tts.usable_for("recap", "dub", "premium", "Kore"), "GPU voice for High-quality voice-overs with a narrator (recap, or full movie = set B)")
ok(pipeline.clip_voice("NAR-01", model=voxcpm_tts.MODEL) == "NAR-01|voxcpm", "GPU clips have their own cache key")
os.environ["VOXCPM"] = "0"
ok(not voxcpm_tts.enabled() and not voxcpm_tts.usable_for("recap", "dub", "premium", "NAR-01"), "VOXCPM=0 turns it off")
del os.environ["VOXCPM"]

tok = client.post("/api/auth/register", json={"email": "t@example.com", "password": "password123"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
vq = client.get("/api/voice-quality").json()
ok([n["id"] for n in vq["narrators"]] == [f"NAR-0{i}" for i in range(1, 10)], "/api/voice-quality lists the narrators")
ok(client.get("/api/narrator-samples/NAR-05.m4a").status_code == 200 and client.get("/api/narrator-samples/Kore.m4a").status_code == 404,
   "narrator samples are served, other names are not")
runs = len(RP["runs"])
ok(client.post("/api/voice/warm", headers=H).status_code == 200 and RP["runs"][runs:] == [], "choosing a file no longer wakes the GPU (idle time was billed)")
ok(client.post("/api/voice/warm").status_code == 401, "wake-up needs a login")

# ---------- 2. a whole job voiced on the GPU ----------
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


def upload(**data):
    with open(video, "rb") as f:
        return client.post("/api/jobs", headers=H, files={"video_file": ("in.mp4", f, "video/mp4")},
                           data={"fit_translation": "false", "blur_subtitles": "false", "remove_watermark": "false", **data})


def wait(job_id):
    for _ in range(240):
        j = client.get(f"/api/jobs/{job_id}", headers=H).json()
        if j["status"] in ("done", "error", "failed", "cancelled"):
            return j
        time.sleep(0.5)
    raise TimeoutError


def params(job_id):
    with Session() as s:
        return s.get(Job, job_id).params


def job_usage(job_id):
    with Session() as s:
        return (s.get(Job, job_id).data or {}).get("usage") or {}


voxcpm_tts._last_wake[0] = 0.0
runs = len(RP["runs"])
r = upload(voice_type="NAR-02", voice_quality="premium")
ok(r.status_code == 200, f"upload with a narrator accepted ({r.status_code} {r.text[:100]})")
jid = r.json()["job_id"]
p = params(jid)
ok(p["voice_type"] == "NAR-02" and p["reserved_model"] == voxcpm_tts.MODEL and p["reserved_requests"] == 0,
   "admitted on the GPU voice (no daily voice requests reserved)")
job = wait(jid)
ok(job["status"] == "done", f"GPU job finished ({job.get('error')})")
voice_runs = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(voice_runs) == 1 and len(voice_runs[0]["lines"]) == 3 and voice_runs[0]["voice"] == "NAR-02" and voice_runs[0]["mode"] == "A",
   "all 3 lines went to the GPU in ONE job, in the narrator's voice")
tasks = [x.get("task") for x in RP["runs"][runs:]]
ok(tasks.count("warmup") == 1 and tasks.index("warmup") < tasks.index("voice"), f"the GPU is woken ONCE, after transcription, before the voice ({tasks})")
ok(synth_calls == [], "no Gemini / Azure / fake voice request was made")
proj = job["result"]["project"]
ok(proj["tts_model"] == voxcpm_tts.MODEL and proj["voice"] == "NAR-02", "project remembers the GPU voice (edits stay on it)")
ok(all(s["audio_dur"] > 0.7 for s in proj["segments"]), "clip lengths come from the returned audio")
u = job_usage(jid)
ok(u.get(voxcpm_tts.MODEL, {}).get("gpu_s") == 3.0, f"GPU seconds recorded for the video's cost ({u})")
thb = usage.cost_thb({voxcpm_tts.MODEL: {"gpu_s": 20.0}}, usd_thb=35.0)["thb"]
ok(abs(thb - 20 * 0.000372 * 35) < 1e-6, f"20 GPU seconds cost {thb:.3f} THB at the RTX 4090 price")

# ---------- 3. editor re-render: only the changed line on the GPU ----------
runs = len(RP["runs"])
lines = [{"start": s["start"], "text": s["text"]} for s in proj["segments"]]
lines[1]["text"] = "စာကြောင်းအသစ်။"
r = client.post(f"/api/jobs/{jid}/rerender", headers=H, json={"segments": lines})
ok(r.status_code == 200, f"re-render accepted ({r.text[:100]})")
job2 = wait(r.json()["job_id"])
ok(job2["status"] == "done", f"re-render finished ({job2.get('error')})")
voice_runs = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(voice_runs) == 1 and [ln["text"] for ln in voice_runs[0]["lines"]] == ["စာကြောင်းအသစ်။"], "only the edited line was voiced (others from the cache)")
ok(job2["result"]["project"]["tts_model"] == voxcpm_tts.MODEL and synth_calls == [], "the edit stays on the GPU voice")

# ---------- 4. full movie, Voice set B: characters cast from the narrators, all on the GPU, no emotion ----------
import casting  # noqa: E402
segs = [{"speaker": "A", "gender": "female"}] * 3 + [{"speaker": "B", "gender": "male"}] * 2 + [{"speaker": "C", "gender": "female"}] \
    + [{"speaker": s, "gender": "female"} for s in "DEF"]
segs = [dict(x) for x in segs]
cast = casting.assign_voices(segs, "NAR-05")
ok(cast["A"]["voice"] == "NAR-05" and cast["B"]["voice"] == "NAR-01" and cast["C"]["voice"] == "NAR-02" and cast["D"]["voice"] == "NAR-08",
   f"main character gets the picked narrator, the others free narrators of their gender ({ {k: v['voice'] for k, v in cast.items()} })")
ok(all(voxcpm_tts.is_narrator(v["voice"]) and voxcpm_tts.NARRATORS[v["voice"]][0] == "female" for k, v in cast.items() if k in "ACDEF"),
   "more women than female narrators: female narrators are reused, never a male one")
cast = casting.assign_voices([dict(x) for x in segs], "NAR-01")
ok(cast["A"]["voice"] == "NAR-02" and cast["B"]["voice"] == "NAR-01", "a picked male narrator goes to the first male character")
# extra set-B voices: Gemini looks cloned on the GPU (casting pick first, then age, then narrators)
segs = [{"speaker": "A", "gender": "male"}] * 4 + [{"speaker": "B", "gender": "male", "age": "elderly"}] * 3 \
    + [{"speaker": "C", "gender": "female", "age": "elderly"}] * 2 + [{"speaker": "D", "gender": "male"}] * 2 \
    + [{"speaker": "E", "gender": "male"}] + [{"speaker": "F", "gender": "female", "age": "child"}]
cast = casting.assign_voices([dict(x) for x in segs], "NAR-01", None, {"D": "look:dragon", "E": "look:robot", "B": "Charon"})
got = {k: v["voice"] for k, v in cast.items()}
ok(got == {"A": "NAR-01", "B": "look:old_man", "C": "look:old_woman", "D": "look:dragon", "E": "NAR-03", "F": "look:child_girl"},
   f"set B: old / child characters get age voices, Gemini's creature pick is used, a look without a GPU voice (robot) and a "
   f"plain Gemini pick are not ({got})")
ok(voxcpm_tts.endpoint_voice("look:old_man") == "LK-old_man" and voxcpm_tts.endpoint_voice("NAR-02") == "NAR-02"
   and voxcpm_tts.is_gpu_voice("look:cat") and not voxcpm_tts.is_gpu_voice("look:robot") and not voxcpm_tts.is_gpu_voice("Puck")
   and voxcpm_tts.gender_of("look:witch") == "female" and voxcpm_tts.fallback_voice("look:witch") == "look:witch",
   "look voices: endpoint id LK-<id>, gender from the look, Gemini plays the same look when the GPU is down")
gl = voxcpm_tts.gpu_looks()
ok(len(gl) == 28 and all(os.path.exists(os.path.join("narrator_samples", u["sample_url"].rsplit("/", 1)[1])) for u in gl)
   and client.get(gl[0]["sample_url"]).status_code == 200 and client.get("/api/narrator-samples/LK-robot.m4a").status_code == 404,
   "28 GPU look voices, each with a sample; a look without a GPU voice has none")
ok(len(client.get("/api/voice-quality").json().get("gpu_looks") or []) == 28, "the app gets the GPU look voices")
# per-voice speaking speed: the same line is predicted shorter for a fast narrator, longer for a slow one
import duration_model  # noqa: E402
t = "ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့ဩစရာတွေ ဖြစ်လာတယ်။"
fast, slow = (duration_model.predict(t, pipeline._m(voxcpm_tts.GPU_MODEL, {"voice": v})) for v in ("NAR-01", "look:goblin"))
ok(fast < duration_model.predict(t, voxcpm_tts.GPU_MODEL) < slow and pipeline._m(voxcpm_tts.GPU_MODEL, {"voice": "Puck"}) == voxcpm_tts.GPU_MODEL,
   f"line length predicted per GPU voice ({fast:.2f}s NAR-01 < {slow:.2f}s goblin; Gemini voices unchanged)")
calls = []
real_rewrite = pipeline._rewrite_lines
pipeline._rewrite_lines = lambda segs, todo, *a, **k: calls.append(dict(todo)) or {i: segs[i]["translated_text"] for i in todo}
sgs = [{"start": k * 3.0, "end": k * 3.0 + 2.5, "translated_text": t, "voice": v} for k, v in enumerate(["NAR-01", "look:goblin"])]
pipeline.prefit_segments(sgs, 6.0, "x", "my", voxcpm_tts.GPU_MODEL, None, (1.3, 1.2))
pipeline._rewrite_lines = real_rewrite
ok(calls and list(calls[0]) == [1], f"pre-fit shortens the slow voice's line, keeps the fast narrator's ({calls})")
ok(pipeline.FIT_LAST_ROUND_MIN == 3, "a later fit round for 3 lines or fewer is skipped")
for k, sg in enumerate(fake):
    sg.update(speaker="AB"[k % 2], gender=("female", "male")[k % 2], emotion="angry")
    sg["translated_text"] = f"ဇာတ်ကား စာကြောင်း {k + 1} ပါ။"
r = upload(voice_type="NAR-02", voice_quality="premium", mode="full", emotion="true")
pf = params(r.json()["job_id"])
ok(r.status_code == 200 and pf["voice_type"] == "NAR-02" and pf["reserved_model"] == voxcpm_tts.MODEL and pf["emotion"] is False,
   "full movie with a narrator (Voice set B) is admitted on the GPU, emotion off")
ok(pf["max_voice_speedup"] == 1.3 and params(jid)["max_voice_speedup"] == 1.4, "full movie voice speed-up at most 1.3x, recap at most 1.4x")
runs = len(RP["runs"]); synth_calls.clear()
jf = wait(r.json()["job_id"])
ok(jf["status"] == "done", f"full movie on the GPU finished ({jf.get('error')})")
vr = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(vr) == 1 and sorted({ln["voice"] for ln in vr[0]["lines"]}) == ["NAR-01", "NAR-02"] and synth_calls == [],
   f"ONE GPU job for the whole film, each line with its character's voice, no Gemini ({[x['voice'] for x in vr]})")
ok(all(not ln.get("style") for x in vr for ln in x["lines"]), "no emotion directions sent to the GPU")
pp = jf["result"]["project"]
ok(pp["tts_model"] == voxcpm_tts.MODEL and {k: v["voice"] for k, v in pp["speakers"].items()} == {"A": "NAR-02", "B": "NAR-01"},
   f"project keeps the narrator per character ({ {k: v['voice'] for k, v in pp['speakers'].items()} })")
# editor: give character B another narrator; a Gemini voice is ignored on a GPU video
lines = [{"start": s["start"], "text": s["text"], "speaker": s.get("speaker")} for s in pp["segments"]]
runs = len(RP["runs"])
r = client.post(f"/api/jobs/{jf['job_id'] if 'job_id' in jf else r.json()['job_id']}/rerender", headers=H,
                json={"segments": lines, "speaker_voices": {"B": "NAR-04", "A": "Puck"}})
ok(r.status_code == 200, f"re-render with a new narrator accepted ({r.text[:120]})")
je = wait(r.json()["job_id"])
ok(je["status"] == "done" and {k: v["voice"] for k, v in je["result"]["project"]["speakers"].items()} == {"A": "NAR-02", "B": "NAR-04"},
   "B now has NAR-04, A kept its narrator (a Gemini voice is not allowed on a GPU video)")
vr = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(len(vr) == 1 and {ln["voice"] for ln in vr[0]["lines"]} == {"NAR-04"}, "only B's lines were re-voiced")
r = client.post(f"/api/jobs/{je['job_id'] if 'job_id' in je else r.json()['job_id']}/rerender", headers=H,
                json={"segments": lines, "speaker_voices": {"B": "look:old_man"}})
runs = len(RP["runs"])
jl = wait(r.json()["job_id"])
vr = [x for x in RP["runs"][runs:] if x.get("task") == "voice"]
ok(jl["status"] == "done" and jl["result"]["project"]["speakers"]["B"]["voice"] == "look:old_man"
   and len(vr) == 1 and {ln["voice"] for ln in vr[0]["lines"]} == {"LK-old_man"} and synth_calls == [],
   f"editor: B -> the old-man look, sent to the GPU as LK-old_man ({[x.get('voice') for x in vr]})")
# an older endpoint image would ignore the per-line voices: the app notices and the whole film falls back
RP["per_line"] = False
for k, sg in enumerate(fake):
    sg.update(speaker="AB"[k % 2], gender=("female", "male")[k % 2])
    sg["translated_text"] = f"အဟောင်း စာကြောင်း {k + 1} ပါ။"
synth_calls.clear()
r = upload(voice_type="NAR-02", voice_quality="premium", mode="full")
jo = wait(r.json()["job_id"])
RP["per_line"] = True
ok(jo["status"] == "done" and {v for _, v in synth_calls} == {"Kore", "Charon"} and jo["result"]["project"]["tts_model"] != voxcpm_tts.MODEL,
   f"endpoint without per-line voices -> whole film on the standby voices, characters keep their gender ({set(v for _, v in synth_calls)})")
for sg in fake:
    for k in ("speaker", "gender", "emotion"):
        sg.pop(k, None)
r = upload(voice_type="Charon", voice_quality="premium", mode="full")
ok(r.status_code == 200 and params(r.json()["job_id"])["reserved_model"] != voxcpm_tts.MODEL, "full movie with a set-A voice stays on the old voices")
wait(r.json()["job_id"])
r = upload(voice_type="NAR-01", voice_quality="premium", output="subtitles")
ok(r.status_code == 200 and params(r.json()["job_id"])["reserved_model"] != voxcpm_tts.MODEL, "subtitles only never uses the GPU")
wait(r.json()["job_id"])

# ---------- 5. GPU fails -> the WHOLE video falls back ----------
RP["fail"] = True
for k, sg in enumerate(fake):   # new sentences (the old ones are in the clip cache and would need no voice at all)
    sg["translated_text"] = f"စာကြောင်း နံပါတ် {k + 1} ဖြစ်ပါတယ်။"
synth_calls.clear()
cancelled = len(RP["cancelled"])
r = upload(voice_type="NAR-02", voice_quality="premium")
job3 = wait(r.json()["job_id"])
RP["fail"] = False
ok(job3["status"] == "done", f"the video still finished ({job3.get('error')})")
ok(len(synth_calls) == 3 and all(v == "Kore" for _, v in synth_calls), f"all 3 lines voiced by the standby voice Kore ({synth_calls})")
p3 = job3["result"]["project"]
ok(p3["voice"] == "Kore" and p3["tts_model"] != voxcpm_tts.MODEL, "the project records the standby voice (edits do not try the GPU)")

# ---------- 6. GPU speech removal through signed links ----------
runs = len(RP["runs"])
res = audio_tools.separate_background(video, f"{tmp}/out", "sep1")
ok(os.path.isfile(res) and res.endswith("_gpu.wav"), "speech removed on the GPU, result decoded to wav")
sep = [x for x in RP["runs"][runs:] if x.get("task") == "separate"]
ok(len(sep) == 1 and sep[0]["audio_url"].startswith("https://example.test/api/gpu/") and ".in?" in sep[0]["audio_url"],
   "the GPU got a signed link to the sound on our public address")
ok(os.listdir(gpu_files.DIR) == [], "the sound and the result are removed afterwards")
u = urlparse(sep[0]["upload_url"])
ok(client.put(u.path + "?" + u.query, content=b"x" * 2000).status_code == 404, "an old upload link cannot be used again")
tok2 = gpu_files.new_token()
open(gpu_files.path_for(tok2, "in"), "wb").write(b"sound")
good = urlparse(gpu_files.url(tok2, "in"))
ok(client.get(good.path + "?" + good.query).status_code == 200, "a valid download link works")
ok(client.get(good.path + "?" + good.query.replace("sig=", "sig=0")).status_code == 403, "a changed signature is refused")
up = urlparse(gpu_files.url(tok2, "out"))
ok(client.get(up.path + "?" + up.query).status_code == 403, "an upload link cannot download")
ok(client.put(up.path + "?" + up.query, content=b"y" * 3000).status_code == 200, "the GPU may upload once")
ok(client.put(up.path + "?" + up.query, content=b"y" * 3000).status_code == 409, "a second upload is refused")
ok(client.put("/api/gpu/" + "0" * 32 + ".out?exp=1&sig=x", content=b"z").status_code == 403, "an expired link is refused")
RP["fail"] = True
called = []
audio_tools._run_spleeter = lambda src, result, models: (called.append(1), subprocess.run(
    ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1", result], check=True))
audio_tools._spleeter_models = lambda: ("a.onnx", "b.onnx")
try:
    res = audio_tools.separate_background(video, f"{tmp}/out", "sep2")
    ok(called == [1] and res.endswith("_spleeter.wav"), "GPU down -> this server's Spleeter is used")
except RuntimeError as exc:   # onnxruntime not installed here: the fallback was still tried after the GPU
    ok("Spleeter" in str(exc) or "model" in str(exc), f"GPU down -> fell through to the local models ({exc})")
RP["fail"] = False

# ---------- admin GPU card: waits, cold starts, estimated bill ----------
import usage  # noqa: E402
from db import User  # noqa: E402
with Session() as s:
    s.query(User).filter(User.email == "t@example.com").update({"is_admin": True}); s.commit()
with Session() as s:
    gj = next(j.id for j in s.query(Job).all() if (j.params or {}).get("reserved_model") == voxcpm_tts.MODEL)
usage.add(voxcpm_tts.MODEL, job_id=gj, gpu_s=20.0, wait_s=75.0, cold=True)
usage.flush(gj, force=True)
g = client.get("/api/admin/gpu?days=2", headers=H).json()
t = g["total"]
ok(t["gpu_videos"] >= 3 and t["set_b"] >= 1 and t["recap_gpu"] >= 1 and t["cold"] >= 1 and t["wait_max"] >= 75.0
   and t["billed_s"] >= t["run_s"] + 75.0 + g["idle_seconds"] and t["est_thb"] > 0,
   f"admin GPU card: videos per set, cold starts, longest wait, estimated bill incl. start-up + idle ({t})")
ok(client.get("/api/admin/gpu").status_code == 401, "GPU card needs an admin login")

print(f"ALL OK ({passed} checks)")
sys.exit(0)
