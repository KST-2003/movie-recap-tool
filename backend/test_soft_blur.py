"""Soft-edged subtitle blur (owner 2026-12-15): the box is fully blurred, the blur fades out over a feather OUTSIDE it, the
picture further away is untouched, and the one-frame mask holds for the whole video. Offline: ffmpeg only.
Run: python test_soft_blur.py"""
import os
import subprocess
import tempfile

import numpy as np

import recap_engine as re_

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


W, H, DUR = 320, 240, 6
work = tempfile.mkdtemp()
src = os.path.join(work, "src.mp4")
# a black and white checkerboard (sharp everywhere, so any blur shows), 6 s
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=10:d={DUR}",
                "-vf", "geq=lum='if(mod(floor(X/8)+floor(Y/8),2),235,16)':cb=128:cr=128", "-pix_fmt", "yuv420p",
                "-c:v", "libx264", "-qp", "0", src], check=True)


def frames(graph: str, label: str) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-filter_complex", graph, "-map", f"[{label}]",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W)


def contrast(img, x0, y0, x1, y1) -> float:
    return float(img[y0:y1, x0:x1].std())


box = (80, 160, 160, 40)   # x, y, w, h
F = re_.feather_px(box[3])
ok(F == 16, f"feather for a 40 px box is 16 px (got {F})")
ok(re_.feather_px(400) == 36 and re_.feather_px(10) == 8, "feather is kept between 8 and 36 px")
ok(abs(re_.blur_sigma(568, 72) - 27.36) < 0.01 and re_.blur_sigma(30, 10) == 6.0 and re_.blur_sigma(900, 300) == 40.0, "strong blur: 0.38 x the smaller side, 6..40 px")

orig = frames("[0:v]null[o]", "o")
soft = frames(re_._blur_region(box, "0:v", "bs", frame=(W, H)), "bs_o")
ok(len(soft) == len(orig) == DUR * 10, f"every frame comes out ({len(soft)})")
x, y, w, h = box
for name, k in (("first", 0), ("last", len(soft) - 1)):
    f, o = soft[k], orig[k]
    ok(contrast(f, x + 8, y + 8, x + w - 8, y + h - 8) < contrast(o, x + 8, y + 8, x + w - 8, y + h - 8) * 0.2,
       f"{name} frame: the box itself is blurred")
    ok(np.array_equal(f[: y - F - 4], o[: y - F - 4]), f"{name} frame: the picture well above the box is untouched")
    # just outside the box (inside the feather): partly blurred, less than the box, more than untouched
    band = contrast(f, x + 8, y - F + 2, x + w - 8, y - 2)
    ok(contrast(f, x + 8, y + 8, x + w - 8, y + h - 8) < band < contrast(o, x + 8, y - F + 2, x + w - 8, y - 2),
       f"{name} frame: the edge fades (contrast {band:.0f} between the box and the untouched picture)")

# a box touching the frame edge: the grown box is clipped to the frame, the graph still runs
edge = frames(re_._blur_region((0, 200, W, 40), "0:v", "be", frame=(W, H)), "be_o")
ok(len(edge) == DUR * 10 and contrast(edge[-1], 10, 210, W - 10, H - 4) < 30, "a box at the frame edge works and is blurred")

# windows: blurred only while the subtitle is on screen
timed = frames(re_._blur_region(box, "0:v", "bt", [(2.0, 3.0)], frame=(W, H)), "bt_o")
ok(np.array_equal(timed[5], orig[5]) and not np.array_equal(timed[25], orig[25]), "timed blur only inside its window")

# several box sizes (subtitle_blur_pieces): one blur, each piece soft
pieces = [((40, 150, 240, 60), [(0.0, 2.0)]), ((100, 160, 120, 40), [(2.0, 6.0)])]
multi = frames(re_._blur_pieces(pieces, "0:v", "bp", (W, H)), "bp_o")
ok(len(multi) == DUR * 10, "several box sizes render")
ok(contrast(multi[50], 50, 160, 90, 200) > contrast(multi[5], 50, 160, 90, 200) * 3,
   "the smaller box leaves the rest of the band sharp in its own time")

# the old hard box is still there for hand-drawn boxes (no frame given)
hard = re_._blur_region(box, "0:v", "bh")
ok("boxblur" in hard and "alphamerge" not in hard, "hand-drawn boxes keep the hard box")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
