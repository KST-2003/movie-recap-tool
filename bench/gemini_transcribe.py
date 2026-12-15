"""Benchmark (PAID, owner approved 2026-12-14): time the app's own Gemini transcribe + translate on one clip and record its tokens.

Run from backend/ with its venv:  python -I ../bench/gemini_transcribe.py <video> <out.json> [mode]
Loads the app's keys the same way the repo's other test scripts do (load_dotenv); never prints them."""
import json
import os
import sys
import time

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(int(os.getenv("BENCH_DUMP_AFTER", "240")), repeat=True, file=sys.stderr)
import gemini_dub  # noqa: E402
import usage  # noqa: E402

video, out = sys.argv[1], sys.argv[2]
mode = sys.argv[3] if len(sys.argv) > 3 else "recap"
job = "bench-" + str(int(time.time()))
usage.start(job) if hasattr(usage, "start") else None
t0 = time.time()
kwargs = {"retries": 3, "mode": mode}
try:
    import inspect
    if "job_id" in inspect.signature(gemini_dub.dub).parameters:
        kwargs["job_id"] = job
except Exception:
    pass
lang, segs = gemini_dub.dub(video, "my", **kwargs)
wall = time.time() - t0
used = None
for name in ("snapshot",):
    fn = getattr(usage, name, None)
    if callable(fn):
        try:
            used = fn(job)
            break
        except Exception:
            pass
res = {"video": os.path.basename(video), "mode": mode, "model_order": gemini_dub.MODEL, "chunk_s": gemini_dub.CHUNK_SECONDS,
       "workers": gemini_dub.WORKERS, "wall_s": round(wall, 1), "source_language": lang, "lines": len(segs), "usage": used,
       "segments": segs}
with open(out, "w") as f:
    json.dump(res, f, ensure_ascii=False, indent=1, default=str)
print(json.dumps({k: v for k, v in res.items() if k != "segments"}, ensure_ascii=False, default=str))
