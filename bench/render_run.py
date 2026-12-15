"""Time recap_engine.render alone on a captured job (bench/render_capture.py), with RENDER_WORKERS set per run.

Run on the server in a scratch folder, with the app's venv and code, never touching the app's data / outputs:
  RENDER_WORKERS=2 DATA_DIR=/tmp/render-bench/data OUTPUT_DIR=/tmp/render-bench/out \
    /opt/movie-recap/venv/bin/python -I render_run.py /opt/movie-recap/app /tmp/render-bench/bundle /tmp/render-bench/video.mp4 tag"""
import os
import pickle
import resource
import sys
import time

app_dir, bundle, video, tag = sys.argv[1:5]
sys.path.insert(0, app_dir)
import recap_engine  # noqa: E402

PRESET = os.getenv("BENCH_PRESET", "")   # bench only: swap libx264's preset (the app hard-codes veryfast)
if PRESET:
    _orig = recap_engine.video_codec_args
    recap_engine.video_codec_args = lambda crf: [PRESET if a == "veryfast" else a for a in _orig(crf)]

with open(os.path.join(bundle, "render_args.pkl"), "rb") as f:
    d = pickle.load(f)


def real(p):
    return os.path.join(bundle, p[1:]) if isinstance(p, str) and p.startswith("@") else p


for s in d["segments"]:
    for k in ("audio_path", "render_audio_path"):
        if k in s:
            s[k] = real(s[k])
fx = d["fx"]
for k, v in list(vars(fx).items()):
    setattr(fx, k, real(v))
vt = (real(d["voice_track"][0]), d["voice_track"][1]) if d["voice_track"] else None
work = os.path.join(os.path.dirname(bundle), f"work_{tag}")
os.makedirs(work, exist_ok=True)
out = os.path.join(work, "out.mp4")
t0 = time.time()
recap_engine.render(video, d["segments"], d["scenes"], fx, out, work, tag, timeout=3600, voice_track=vt)
wall = time.time() - t0
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
print(f"RESULT tag={tag} preset={PRESET or 'veryfast'} workers={recap_engine.RENDER_WORKERS} wall={wall:.1f}s cpu_children={ru.ru_utime + ru.ru_stime:.0f}s "
      f"maxrss_child={ru.ru_maxrss / 1024:.0f}MB out={os.path.getsize(out) / 1e6:.1f}MB", flush=True)
