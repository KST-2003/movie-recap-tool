"""A seekable copy of a source video that has (almost) no keyframes marked.

Why (owner, 2026-12-22): a 6-minute 1920x3412 HEVC phone clip (downloaded through a TikTok saver site) marks ONLY its first frame as a
keyframe (mp4 `stss` with one entry). ffmpeg then cannot jump into the file: `-ss 50` decodes everything from 0 s to 50 s first
(measured on the live server: 5 s from the start = 4.7 s, 5 s from 50 s = 39 s; a plain stream-copy remux keeps the same index).
The server renders long results in 60 s segments, each opened with `-ss`, so every segment decoded the film from the beginning:
the 360 s video took 754 s to render on an idle 8-core server.

Fix: when the largest gap between marked keyframes is long, the job makes ONE H.264 copy with a keyframe every 2 s
(same picture size, timestamps passed through, sound copied) in a background thread while it translates and voices, and the render
reads that copy. Measured: the copy runs at about real time for this clip, and seeking in it is instant.
Normal uploads (a keyframe every few seconds) are never copied. The copy is kept next to the stored source (`<source>.seek.mp4`)
so editor re-renders reuse it; it is removed with the source (storage.delete_source / cleanup by age).
"""
from __future__ import annotations

import os
import subprocess
import threading

MAX_GAP = float(os.getenv("SEEK_COPY_MAX_GAP_SECONDS", "20"))   # longest allowed distance between keyframes before a copy is made
MIN_SECONDS = float(os.getenv("SEEK_COPY_MIN_SECONDS", "60"))   # shorter videos render in one piece: no seeking, no copy needed
ENABLED = os.getenv("SEEK_COPY", "1") != "0"
SUFFIX = ".seek.mp4"
# Quality of the copy (2026-12-22, measured on the 1920x3412 clip, 30 s): crf 18 = 72 MB / 30 s; crf 23 = 39 MB, same speed (~1x real
# time), picture still identical at 720p (SSIM 0.9992). Slower presets are smaller (veryfast 23: 8 MB) but take ~2x real time, and the
# render waits for the copy.
COPY_CRF = os.getenv("SEEK_COPY_CRF", "23")


def copy_path(src: str) -> str:
    return src + SUFFIX


def keyframe_gap(path: str, timeout: float = 120) -> tuple[float, float] | None:
    """(largest gap between keyframes incl. the end, duration) from the container's packet flags; demux only, no decoding. None = unknown."""
    try:
        res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags",
                              "-of", "csv=p=0", path], capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError):
        return None
    keys, last = [], None
    for line in res.stdout.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        try:
            t = float(parts[0])
        except ValueError:
            continue
        last = t if last is None else max(last, t)
        if "K" in parts[1]:
            keys.append(t)
    if last is None:
        return None
    if not keys:
        return last, last
    keys.sort()
    gaps = [b - a for a, b in zip(keys, keys[1:])] + [last - keys[-1], keys[0]]
    return max(gaps), last


def needs_copy(path: str) -> bool:
    if not ENABLED or not path or not os.path.isfile(path):
        return False
    gap = keyframe_gap(path)
    if gap is None:
        return False
    largest, duration = gap
    return duration >= MIN_SECONDS and largest > MAX_GAP


def make_copy(src: str, dest: str, timeout: float = 3600) -> bool:
    """H.264 copy with a keyframe every 2 s. Picture size and timestamps are kept, so every time and position in the job's plan stays
    valid. Sound is copied as it is (re-encoded to AAC if the mp4 cannot hold it). True when `dest` was written."""
    tmp = dest + ".part.mp4"
    base = ["nice", "-n", "10", "ffmpeg", "-y", "-v", "error", "-i", src, "-map", "0:v:0", "-map", "0:a:0?",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", COPY_CRF, "-pix_fmt", "yuv420p",
            "-force_key_frames", "expr:gte(t,n_forced*2)", "-fps_mode", "passthrough", "-movflags", "+faststart"]
    for audio in (["-c:a", "copy"], ["-c:a", "aac", "-b:a", "192k"]):
        try:
            res = subprocess.run(base + audio + [tmp], capture_output=True, text=True, timeout=timeout)
        except (subprocess.SubprocessError, OSError) as exc:
            print(f"  seekable copy failed ({exc}); rendering from the original", flush=True)
            break
        if res.returncode == 0 and os.path.getsize(tmp) > 0:
            os.replace(tmp, dest)
            return True
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


class Copy:
    """Started at the beginning of a job; `path()` waits for it and gives the file the render should read."""

    def __init__(self, src: str):
        self.src, self.dest = src, copy_path(src)
        self.ok = os.path.isfile(self.dest) and os.path.getsize(self.dest) > 0   # made by an earlier render of the same source
        self.thread = None
        if not self.ok:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def _run(self):
        import time
        t = time.time()
        self.ok = make_copy(self.src, self.dest)
        print(f"  seekable copy {'ready' if self.ok else 'FAILED'} in {time.time() - t:.0f}s", flush=True)

    def path(self, on_wait=None) -> str:
        if self.thread is not None and self.thread.is_alive():
            if on_wait:
                on_wait()
            self.thread.join()
        return self.dest if self.ok else self.src


def start(src: str) -> Copy | None:
    """A Copy when this source needs one (or already has one), else None. Never raises."""
    try:
        if os.path.isfile(copy_path(src)) and os.path.getsize(copy_path(src)) > 0:
            print("  this video has almost no keyframes: using its seekable copy", flush=True)
            return Copy(src)
        if needs_copy(src):
            print(f"  this video has almost no keyframes (> {MAX_GAP:.0f}s apart): making a seekable copy for the render", flush=True)
            return Copy(src)
    except Exception as exc:   # noqa: BLE001  the copy is only a speed-up
        print(f"  keyframe check failed ({exc}); rendering from the original", flush=True)
    return None


def remove(src: str | None):
    if not src:
        return
    for p in (copy_path(src), copy_path(src) + ".part.mp4"):
        try:
            os.remove(p)
        except OSError:
            pass
