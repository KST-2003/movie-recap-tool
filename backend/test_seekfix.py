"""Offline test for seekfix.py (seekable copy of sources with almost no keyframes). Needs ffmpeg. Run: python test_seekfix.py"""
import os
import subprocess
import tempfile
import time

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
import seekfix

FAILS = []


def check(ok, name):
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    if not ok:
        FAILS.append(name)


def clip(path, seconds, gop):
    """testsrc2 (moving picture with a clock) + a tone; gop=None = only the first frame is a keyframe."""
    x = ["-x264-params", "keyint=infinite:scenecut=0:min-keyint=1"] if gop is None else ["-g", str(gop), "-sc_threshold", "0"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=320x568:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast", *x,
                    "-c:a", "aac", "-shortest", path], check=True)


def frame(path, t):
    return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                          capture_output=True, check=True).stdout


def seek_time(path, t):
    s = time.time()
    frame(path, t)
    return time.time() - s


d = tempfile.mkdtemp()
bad, good, short = os.path.join(d, "bad.mp4"), os.path.join(d, "good.mp4"), os.path.join(d, "short.mp4")
clip(bad, 90, None)
clip(good, 90, 60)
clip(short, 30, None)

g = seekfix.keyframe_gap(bad)
check(g is not None and g[0] > 80 and abs(g[1] - 90) < 1, f"one keyframe only: the gap is the whole video ({g})")
check(seekfix.needs_copy(bad), "a long video with one keyframe needs a copy")
check(not seekfix.needs_copy(good), "a normal video (keyframe every 2 s) is never copied")
check(not seekfix.needs_copy(short), "a video under 60 s (rendered in one piece) is never copied")
check(seekfix.start(good) is None, "start(): nothing happens for a normal video")

c = seekfix.start(bad)
check(c is not None, "start(): a copy is started for the bad video")
waited = []
out = c.path(on_wait=lambda: waited.append(1))
check(out == seekfix.copy_path(bad) and os.path.isfile(out), "path() waits and returns the copy")
g2 = seekfix.keyframe_gap(out)
check(g2 is not None and g2[0] <= 2.1, f"the copy has a keyframe every 2 s ({g2[0] if g2 else None})")
check(abs(g2[1] - 90) < 0.2, "the copy has the same length")
probe = lambda p, e: subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", f"stream={e}", "-of", "csv=p=0", p],
                                    capture_output=True, text=True).stdout.strip()
check(probe(out, "width,height") == probe(bad, "width,height"), "the copy has the same picture size")
has_audio = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", out],
                           capture_output=True, text=True).stdout.strip()
check(has_audio == "aac", "the sound is kept")
same = []
for t in (0.5, 37.2, 80.0):
    a, b = frame(bad, t), frame(out, t)
    diff = sum(abs(x - y) for x, y in zip(a, b)) / max(len(a), 1)
    same.append(diff)
check(all(x < 3 for x in same), f"the copy shows the same picture at the same moments (mean diff {[round(x, 2) for x in same]})")
check(seek_time(out, 80) < seek_time(bad, 80), "seeking in the copy is faster than in the original")

again = seekfix.start(bad)
check(again is not None and again.thread is None and again.path() == out, "a second render of the same source reuses the copy")

import storage
storage.delete_source(bad)
check(not os.path.exists(out) and not os.path.exists(bad), "deleting the source deletes its copy")

orphan = os.path.join(storage.UPLOAD_DIR, "gone.mp4" + seekfix.SUFFIX)
os.makedirs(storage.UPLOAD_DIR, exist_ok=True)
open(orphan, "wb").write(b"x")
keep = os.path.join(storage.UPLOAD_DIR, "here.mp4")
open(keep, "wb").write(b"x")
open(keep + seekfix.SUFFIX, "wb").write(b"x")
storage.cleanup(result_days=30, source_days=30)
check(not os.path.exists(orphan) and os.path.exists(keep + seekfix.SUFFIX), "clean-up removes a copy whose source is gone, keeps the others")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
