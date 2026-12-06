"""Offline test: video render on the GPU worker (gpu_render.py + gpu/render/handler.py) without RunPod.
RunPod is replaced by a fake that runs the REAL worker handler in this process; the worker fetches its bundle and uploads the mp4 through the
REAL signed links (/api/gpu/...). Checks: the GPU path makes the same video as this server's own render, every failure falls back to the
local render, Cancel stops it, the policy (Long video parts / overflow), the worker image's stand-in modules.
Run: python test_gpu_render.py"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DUB_PROVIDER="gemini",
                  TTS_BULK="0", DATABASE_URL=f"sqlite:///{tmp}/t.db", DEFAULT_DAILY_MINUTES="1000", ALLOW_SIGNUP="true",
                  RUNPOD_API_KEY="test-key", RENDER_GPU_ENDPOINT_ID="ep-test", PUBLIC_API_BASE="http://testserver", RENDER_GPU="always")
from fastapi.testclient import TestClient
import gemini_dub
import gpu_render
from main import app
from db import Job, Session

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        raise SystemExit(1)


c = TestClient(app)

# ---- the worker (gpu/render/handler.py) with RunPod's SDK and the internet replaced ----
sys.modules["runpod"] = types.SimpleNamespace(serverless=types.SimpleNamespace(start=lambda *_: None))
spec = importlib.util.spec_from_file_location("render_handler", os.path.join(ROOT, "gpu", "render", "handler.py"))
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class _Resp:
    def __init__(self, r):
        self.r, self.status_code, self.text = r, r.status_code, r.text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        yield self.r.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _path(url):
    return url.replace("http://testserver", "")


net = {"get": 0, "put": 0}
worker.requests = types.SimpleNamespace(
    get=lambda url, **k: (net.__setitem__("get", net["get"] + 1), _Resp(c.get(_path(url))))[1],
    put=lambda url, data=None, **k: (net.__setitem__("put", net["put"] + 1), _Resp(c.put(_path(url), content=data.read())))[1])

runs = {"n": 0, "mode": "ok", "cancelled": []}


def fake_call(path, data=None, timeout=30):
    if path == "run":
        if data["input"].get("task") == "warmup":
            return {"id": "warm"}
        runs["n"] += 1
        jid = f"job{runs['n']}"
        if runs["mode"] == "refuse":
            raise gpu_render.Unavailable("runpod run: HTTP 503")
        out = {"ok": True} if runs["mode"] == "lie" else worker.handler({"input": data["input"]})   # "lie": says ok, uploaded nothing
        runs[jid] = out
        return {"id": jid}
    if path.startswith("status/"):
        jid = path.split("/")[1]
        if runs["mode"] == "slow":
            return {"status": "IN_PROGRESS"}
        return {"status": "COMPLETED", "output": runs[jid], "executionTime": 4321, "delayTime": 800}
    if path.startswith("cancel/"):
        runs["cancelled"].append(path.split("/")[1])
        return {}
    raise AssertionError(path)


gpu_render._call = fake_call

# ---- a real pipeline run, GPU on and off ----
video = f"{tmp}/v.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=14", "-f", "lavfi", "-i", "sine=frequency=300:duration=14",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", video], check=True)


def fake_dub(path, target, **kw):
    segs = [{"start": i * 3.5, "end": i * 3.5 + 3.0, "source_text": "x", "translated_text": "မင်္ဂလာပါ။ ဒီနေ့ အဆင်ပြေလား။"} for i in range(4)]
    return "zh", gemini_dub.finish_segments(segs, kw.get("scene_cuts") or [])


gemini_dub.dub = fake_dub
H = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "g@example.com", "password": "password123"}).json()["token"]}


def make(extra=None):
    with open(video, "rb") as f:
        r = c.post("/api/jobs", headers=H, files={"video_file": ("v.mp4", f, "video/mp4")},
                   data={"voice_type": "su", "fit_translation": "false", "resolution": "720", "aspect": "9:16", **(extra or {})})
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    while True:
        j = c.get(f"/api/jobs/{jid}", headers=H).json()
        if j["status"] in ("done", "error", "cancelled"):
            return j
        time.sleep(0.5)


def log_of(jid):
    with Session() as s:
        return "\n".join((s.get(Job, jid).data or {}).get("log") or [])


def usage_of(jid):
    with Session() as s:
        return (s.get(Job, jid).data or {}).get("usage") or {}


def frame(path, t):
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "90x160", "-"],
                          capture_output=True).stdout


def out_path(j):
    return os.path.join(os.environ["OUTPUT_DIR"], f"recap_output_{j['id']}.mp4")


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout)


g = make()
ok(g["status"] == "done", f"video made with the GPU path ({g.get('error')})")
ok(runs["n"] == 1 and net["get"] == 1 and net["put"] == 1, "the worker fetched its bundle and uploaded the result through the signed links")
ok("GPU render:" in log_of(g["id"]), "log says the GPU drew it")
u = usage_of(g["id"]).get("runpod/render") or {}
ok(abs(u.get("gpu_s", 0) - 4.321) < 0.01, f"GPU seconds recorded for the cost ({u})")
ok(not os.listdir(os.path.join(os.environ["OUTPUT_DIR"], "gpu")), "no bundle / result left in the GPU folder")

os.environ["RENDER_GPU"] = "off"
l = make()
ok(l["status"] == "done" and runs["n"] == 1, "with the GPU off the server renders it itself")
a, b = out_path(g), out_path(l)
ok(abs(dur(a) - dur(b)) < 0.1, f"same length ({dur(a):.2f} s vs {dur(b):.2f} s)")
diffs = []
for t in (0.5, 4.0, 9.0, 13.0):
    fa, fb = frame(a, t), frame(b, t)
    diffs.append(sum(abs(x - y) for x, y in zip(fa, fb)) / max(len(fa), 1))
ok(max(diffs) < 3.0, f"same picture, captions included (mean pixel difference {[round(d, 2) for d in diffs]})")
ok(g["result"].get("srt_url") == g["result"].get("srt_url") and len(g["result"]["timeline"]) == len(l["result"]["timeline"]), "same timeline / subtitles")

# ---- failures fall back to this server ----
os.environ["RENDER_GPU"] = "always"
for m in ("refuse", "lie"):
    runs["mode"] = m
    j = make()
    ok(j["status"] == "done" and "rendering on this server" in log_of(j["id"]), f"GPU failure ({m}) -> rendered on this server, video still done")
runs["mode"] = "ok"

# ---- policy ----
os.environ["RENDER_GPU"] = "auto"
ok(gpu_render.wanted(long_part=True) and not gpu_render.wanted(), "auto: Long video parts go to the GPU, a normal video not while this server is free")
with gpu_render.local_render(), gpu_render.local_render():
    ok(gpu_render.wanted(), f"auto: a normal video goes to the GPU when {gpu_render.BUSY} renders already run here")
os.environ["RENDER_GPU"] = "long"
with gpu_render.local_render(), gpu_render.local_render():
    ok(not gpu_render.wanted() and gpu_render.wanted(long_part=True), "long: only Long video parts")
os.environ["RENDER_GPU"] = "auto"
os.environ["RENDER_GPU_ENDPOINT_ID"] = ""
ok(not gpu_render.wanted(long_part=True), "no endpoint id = never")
os.environ["RENDER_GPU_ENDPOINT_ID"] = "ep-test"

# ---- cancel while the GPU works ----
os.environ["RENDER_GPU"] = "always"
runs["mode"] = "slow"


class Stop(Exception):
    pass


calls = {"n": 0}


def check():
    calls["n"] += 1
    if calls["n"] > 2:
        raise Stop()


import recap_engine
seg = [{"start": 0, "audio_path": None}]
try:
    gpu_render.render(video, [], [recap_engine.Scene(0.0, 3.0, out_len=3.0)], recap_engine.EffectOptions(source_audio=True), f"{tmp}/x.mp4", tmp, "cx", check=check)
    ok(False, "cancel should stop the GPU render")
except Stop:
    ok(runs["cancelled"], "Cancel stops the GPU job (cancel sent to RunPod)")
ok(not os.path.exists(f"{tmp}/x.mp4"), "...and writes no video")
runs["mode"] = "ok"

# ---- the worker image: our render code imports with only the two stand-ins next to it ----
img = os.path.join(tmp, "img")
os.makedirs(img)
for f in ("recap_engine.py", "common.py"):
    shutil.copy(os.path.join(HERE, f), img)
shutil.copytree(os.path.join(HERE, "fonts"), os.path.join(img, "fonts"))
shutil.copytree(os.path.join(ROOT, "gpu", "render", "stubs"), img, dirs_exist_ok=True)
r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import recap_engine; print(recap_engine.burmese_font_available(), "
                    "recap_engine.video_codec_args(20)[1])", img], capture_output=True, text=True, cwd=tmp,
                   env={"PATH": os.environ["PATH"], "VIDEO_ENCODER": "nvenc"})
ok(r.returncode == 0 and r.stdout.split() == ["True", "h264_nvenc"], f"worker image: render code imports with the stand-ins, Burmese font found, NVENC chosen ({r.stdout.strip()} {r.stderr[-300:]})")
print("ALL OK")
