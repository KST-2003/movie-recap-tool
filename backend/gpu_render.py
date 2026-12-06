"""Video render on our RunPod GPU endpoint (worker: gpu/render) instead of this server's CPU (owner, 2026-12-06).

Used for every part of a Long video (long_video.py) and, for normal server renders, only as OVERFLOW: when this process already runs
RENDER_GPU_BUSY renders itself. The server keeps every decision (timeline, captions, voice track): it packs the source video, the finished
voice track, the background / logo and the render settings into one tar, the worker downloads it through a signed link (gpu_files.py),
runs the SAME recap_engine.render with the card's H.264 encoder and uploads the mp4 back. Any failure (endpoint missing, busy, timeout,
bad result) raises Unavailable and the caller renders on this server as before, so a video never fails because of the GPU.

Cost: RunPod bills the worker's run time + its idle time; recorded as "runpod/render" gpu_s (usage.py, RTX 4090 rate).
Settings: RENDER_GPU_ENDPOINT_ID (none = off), RENDER_GPU=auto|always|long|off, RENDER_GPU_BUSY (2), RENDER_GPU_TIMEOUT (2400 s)."""
import json
import os
import shutil
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import asdict

API = "https://api.runpod.ai/v2"
MODEL = "runpod/render"
BUSY = int(os.getenv("RENDER_GPU_BUSY", "2"))
TIMEOUT = float(os.getenv("RENDER_GPU_TIMEOUT", "2400"))


class Unavailable(Exception):
    pass


def endpoint_id() -> str:
    return os.getenv("RENDER_GPU_ENDPOINT_ID", "").strip()


def mode() -> str:
    m = os.getenv("RENDER_GPU", "auto").strip().lower()
    return m if m in ("auto", "always", "long", "off") else "auto"


def enabled() -> bool:
    return (mode() != "off" and bool(endpoint_id()) and bool(os.getenv("RUNPOD_API_KEY", "").strip())
            and bool(os.getenv("PUBLIC_API_BASE", "").strip()))


# ---------- how busy this server is (renders of THIS process; one API process on Contabo) ----------
_local = [0]
_lock = threading.Lock()


@contextmanager
def local_render():
    """Wrap a render done on this server, so `wanted` knows how many run at the moment."""
    with _lock:
        _local[0] += 1
    try:
        yield
    finally:
        with _lock:
            _local[0] -= 1


def local_renders() -> int:
    return _local[0]


def wanted(long_part: bool = False) -> bool:
    """Should this render go to the GPU? Long video parts: yes (auto / long / always). Normal videos: only with `always`, or `auto` when
    this server already renders RENDER_GPU_BUSY videos."""
    if not enabled():
        return False
    m = mode()
    if m == "always":
        return True
    if long_part:
        return m in ("auto", "long")
    return m == "auto" and local_renders() >= BUSY


# ---------- RunPod ----------

def _call(path: str, data: dict | None = None, timeout: float = 30.0) -> dict:
    req = urllib.request.Request(f"{API}/{endpoint_id()}/{path}", data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {os.getenv('RUNPOD_API_KEY', '').strip()}", "Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        raise Unavailable(f"runpod {path.split('/')[0]}: HTTP {exc.code} {exc.read()[:200]!r}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise Unavailable(f"runpod {path.split('/')[0]}: {exc}") from None


def _cancel(job_id: str):
    try:
        _call(f"cancel/{job_id}", {}, timeout=10)
    except Exception:
        pass


_last_wake = [0.0]


def wake(min_gap: float = 60.0):
    """Start a worker early (a cold start is 1-2 minutes): sent when a Long video's first part starts. Never raises."""
    if not enabled() or time.time() - _last_wake[0] < min_gap:
        return
    _last_wake[0] = time.time()
    try:
        _call("run", {"input": {"task": "warmup"}}, timeout=10)
    except Exception:
        pass


# ---------- the render ----------

def _bundle(path: str, video_path: str, track, fx, scenes, crf: int) -> None:
    """tar = job.json + the files it names (plain names, no folders)."""
    files: dict[str, str] = {}
    ext = os.path.splitext(video_path)[1].lower() or ".mp4"
    files["video" + ext] = video_path
    spec_fx = asdict(fx)
    for key, name in (("logo_path", "logo"), ("background_path", "background")):
        src = spec_fx.get(key)
        if src and os.path.isfile(src):
            n = name + (os.path.splitext(src)[1].lower() or ".bin")
            files[n] = src
            spec_fx[key] = n
        else:
            spec_fx[key] = None
    spec = {"video": "video" + ext, "crf": crf, "fx": spec_fx, "scenes": [asdict(s) for s in scenes], "segments": []}
    if track:
        files["voice.wav"] = track[0]
        spec["voice"] = "voice.wav"
        spec["track"] = {str(k): list(v) for k, v in track[1].items()}
    tmp = path + ".tmp"
    with tarfile.open(tmp, "w") as tar:   # no compression: the video is already compressed
        data = json.dumps(spec).encode()
        info = tarfile.TarInfo("job.json")
        info.size = len(data)
        import io
        tar.addfile(info, io.BytesIO(data))
        for name, src in files.items():
            tar.add(src, arcname=name)
    os.replace(tmp, path)


def _duration(path: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def render(video_path: str, segments: list[dict], scenes, fx, output_path: str, work_dir: str, tag: str,
           check=None, on_progress=None, crf: int | None = None) -> dict:
    """Same answer as recap_engine.render ({duration, cues}), drawn on the GPU. Raises Unavailable (nothing written to output_path)."""
    import gpu_files
    import recap_engine
    if not enabled():
        raise Unavailable("the GPU render is not set up")
    if crf is None:
        from admin import settings as runtime_settings
        crf = runtime_settings.video_crf()
    speed = min(max(fx.speed, 0.5), 2.0)
    total_len = sum(s.out_len for s in scenes) / speed
    track = None if fx.source_audio else recap_engine.build_voice_track(segments, scenes, work_dir, f"{tag}_gpu")
    token = gpu_files.new_token()
    bundle, result = gpu_files.path_for(token, "in"), gpu_files.path_for(token, "out")
    started = time.time()
    job_id = None
    try:
        _bundle(bundle, video_path, track, fx, scenes, int(crf))
        size_mb = os.path.getsize(bundle) / 1e6
        life = int(TIMEOUT) + 600   # the links must outlive a queued + slow render
        job = _call("run", {"input": {"task": "render", "bundle_url": gpu_files.url(token, "in", life),
                                      "upload_url": gpu_files.url(token, "out", life), "crf": int(crf)}}, timeout=30)
        job_id = job.get("id")
        if not job_id:
            raise Unavailable(f"runpod run: no job id ({str(job)[:120]})")
        deadline = started + TIMEOUT
        st = {}
        while True:
            if check:
                check()   # Cancel / the video's hard time limit
            if time.time() > deadline:
                raise Unavailable("the GPU did not finish the render in time")
            st = _call(f"status/{job_id}", timeout=20)
            s = st.get("status")
            if s == "COMPLETED":
                break
            if s in ("FAILED", "CANCELLED", "TIMED_OUT"):
                raise Unavailable(f"GPU render {s.lower()}: {str(st.get('error'))[:200]}")
            if on_progress and s == "IN_PROGRESS":
                on_progress(1, 3)
            time.sleep(3)
        job_id = None   # finished: nothing to cancel
        out = st.get("output") or {}
        try:
            import usage
            wait = float(st.get("delayTime") or 0) / 1000.0
            usage.add(MODEL, gpu_s=float(st.get("executionTime") or 0) / 1000.0, wait_s=wait, cold=wait > 10)
        except Exception:
            pass
        if not isinstance(out, dict) or out.get("error") or not out.get("ok"):
            raise Unavailable(f"GPU render error: {str(out.get('error') if isinstance(out, dict) else out)[:300]}")
        if not os.path.isfile(result) or abs(_duration(result) - total_len) > max(1.5, 0.02 * total_len):
            raise Unavailable("the GPU render came back missing or with the wrong length")
        shutil.move(result, output_path)
        print(f"  GPU render: {total_len:.0f}s of video in {time.time() - started:.0f}s (bundle {size_mb:.0f} MB, "
              f"waited {float(st.get('delayTime') or 0) / 1000:.0f}s, worker {out.get('render_s')}s render, encoder {out.get('encoder')})", flush=True)
        return {"duration": total_len, "cues": recap_engine._all_cues(video_path, scenes, speed, fx), "gpu": True}
    finally:
        if job_id:
            _cancel(job_id)
        for p in (bundle, bundle + ".tmp", result) + ((track[0],) if track else ()):
            try:
                os.remove(p)
            except OSError:
                pass
