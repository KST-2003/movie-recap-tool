"""RunPod Serverless worker: draws one video with our own render code (backend/recap_engine.py) on the GPU worker.

Input:  {"bundle_url": signed GET link to a tar (job.json + source video + voice track [+ background, logo]),
         "upload_url": signed PUT link for the finished mp4, "crf": 23}
Output: {"ok": true, "seconds": .., "encoder": "nvenc" | "x264", "bytes": ..} or {"error": "..."}
The server keeps every decision (timeline, captions, voice track); this worker only runs ffmpeg. If the card's encoder does not work it
renders with libx264 on the worker's CPU instead (still correct, slower)."""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

import requests
import runpod

sys.path.insert(0, "/app")
_NVENC = None


def nvenc_ok() -> bool:
    global _NVENC
    if _NVENC is None:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=256x256:d=0.2", "-c:v", "h264_nvenc",
                            "-f", "null", "-"], capture_output=True, timeout=60)
        _NVENC = r.returncode == 0
        print("NVENC", "available" if _NVENC else f"NOT available: {r.stderr.decode(errors='replace')[-300:]}", flush=True)
    return _NVENC


def _safe_extract(tar: tarfile.TarFile, dest: str):
    for m in tar.getmembers():
        target = os.path.realpath(os.path.join(dest, m.name))
        if not target.startswith(os.path.realpath(dest) + os.sep) or not (m.isfile() or m.isdir()):
            raise ValueError(f"bad bundle entry {m.name!r}")
    tar.extractall(dest)


def handler(job):
    inp = job.get("input") or {}
    if inp.get("task") == "warmup":
        return {"ok": True, "nvenc": nvenc_ok()}
    t0 = time.time()
    work = tempfile.mkdtemp(prefix="render_")
    try:
        bundle = os.path.join(work, "bundle.tar")
        with requests.get(inp["bundle_url"], stream=True, timeout=(15, 120)) as r:
            r.raise_for_status()
            with open(bundle, "wb") as f:
                for chunk in r.iter_content(4 << 20):
                    f.write(chunk)
        with tarfile.open(bundle) as tar:
            _safe_extract(tar, work)
        os.remove(bundle)
        t_dl = time.time() - t0
        with open(os.path.join(work, "job.json")) as f:
            spec = json.load(f)

        os.environ["VIDEO_CRF"] = str(int(inp.get("crf") or spec.get("crf") or 23))
        os.environ["VIDEO_ENCODER"] = "nvenc" if nvenc_ok() else "x264"
        import recap_engine as re_
        here = lambda name: os.path.join(work, name) if name else None   # noqa: E731
        fx = dict(spec["fx"])
        for k in ("logo_path", "background_path"):
            fx[k] = here(fx.get(k))
        for k in ("logo_xy", "out_size", "subtitle_rect"):
            if isinstance(fx.get(k), list):
                fx[k] = tuple(fx[k])
        fx["extra_blur_rects"] = [tuple(x) if isinstance(x, list) else x for x in fx.get("extra_blur_rects") or []]
        fx["watermark_rects"] = [tuple(x) if isinstance(x, list) else x for x in fx.get("watermark_rects") or []]
        if fx.get("subtitle_windows") is not None:
            fx["subtitle_windows"] = [tuple(w) for w in fx["subtitle_windows"]]
        effects = re_.EffectOptions(**fx)
        scenes = [re_.Scene(**sc) for sc in spec["scenes"]]
        track = None
        if spec.get("voice"):
            track = (here(spec["voice"]), {int(k): tuple(v) for k, v in spec["track"].items()})
        out = os.path.join(work, "out.mp4")
        re_.render(here(spec["video"]), spec.get("segments") or [], scenes, effects, out, work, "r", timeout=3000, voice_track=track)
        t_render = time.time() - t0 - t_dl
        size = os.path.getsize(out)
        with open(out, "rb") as f:
            r = requests.put(inp["upload_url"], data=f, headers={"Content-Type": "video/mp4", "Content-Length": str(size)}, timeout=(15, 600))
        if r.status_code >= 300:
            return {"error": f"upload refused: HTTP {r.status_code} {r.text[:200]}"}
        return {"ok": True, "seconds": round(time.time() - t0, 1), "download_s": round(t_dl, 1), "render_s": round(t_render, 1),
                "encoder": os.environ["VIDEO_ENCODER"], "bytes": size}
    except Exception as exc:   # noqa: BLE001 the server falls back to its own render
        return {"error": f"{type(exc).__name__}: {str(exc)[-600:]}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    nvenc_ok()
    runpod.serverless.start({"handler": handler})
