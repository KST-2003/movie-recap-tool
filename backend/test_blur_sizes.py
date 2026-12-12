"""Offline: the subtitle blur box fits the subtitle on screen (owner 2026-12-12: a 2-line subtitle got the 3-line box).
A made-up video: 1 line (0-3 s), 3 lines (3-9 s), 2 lines (9-12 s). Run: python test_blur_sizes.py (needs ffmpeg + rapidocr)"""
import subprocess, tempfile, numpy as np, cv2
import recap_engine as re_
from subtitle_detect import detect_text_regions, subtitle_scan, sizes_to_pixels, to_pixels

fails = 0


def ok(c, m):
    global fails
    print(("PASS " if c else "FAIL ") + m)
    fails += 0 if c else 1


tmp = tempfile.mkdtemp()
W, H, FPS, DUR = 640, 360, 25, 12.0
LINES = {0: ["The first subtitle line here"], 1: ["Three lines of text now", "the middle line of it", "and the bottom line"],
         2: ["Two lines this time", "and the second line"]}
TXT2 = [["Another single line"], ["Second set of three", "lines that are also", "on the screen now"], ["Two more lines here", "for the last part"]]
LH, BOTTOM = 30, H - 20
rng = np.random.default_rng(1)
bg = cv2.GaussianBlur(rng.integers(0, 120, (H, W, 3), dtype=np.uint8), (0, 0), 3)
src = f"{tmp}/in.mp4"
p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                      "-pix_fmt", "yuv420p", "-c:v", "libx264", "-g", "25", src], stdin=subprocess.PIPE)
for i in range(int(DUR * FPS)):
    t = i / FPS
    seg = 0 if t < 3 else 1 if t < 9 else 2
    lines = (LINES if int(t) % 2 == 0 else {k: v for k, v in enumerate(TXT2)})[seg]   # a new subtitle every second
    f = np.roll(bg, i * 2, axis=1).copy()
    for n, line in enumerate(lines):
        line = f"{line} {int(t)}"   # every second a different subtitle
        y = BOTTOM - (len(lines) - 1 - n) * LH
        (tw, _), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
        cv2.putText(f, line, ((W - tw) // 2, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    p.stdin.write(f.tobytes())
p.stdin.close(); p.wait()

found = detect_text_regions(src, DUR)
ok(found["subtitle"] is not None, f"band found {found['subtitle']}")
wins, sizes = subtitle_scan(src, DUR, found["subtitle"])
ok(sizes is not None and len(sizes["rects"]) >= 2, f"several box sizes: {sizes and sizes['rects']}")
band = to_pixels(found["subtitle"], W, H)
sz = sizes_to_pixels(sizes, W, H)
fx = re_.EffectOptions(blur_subtitles=True, captions=False, subtitle_rect=band, subtitle_windows=wins, subtitle_sizes=sz)


def box_at(t):   # the blur box in use at time t
    pieces = re_.subtitle_blur_pieces(fx)
    for r, w in pieces[1:]:
        if any(a <= t <= b for a, b in w):
            return r
    return pieces[0][0] if any(a <= t <= b for a, b in (pieces[0][1] or [(0, 1e9)])) else None


top3 = BOTTOM - 2 * LH - 25   # top of the 3-line text
for t in (1.0, 2.2, 9.8, 11.0):
    r = box_at(t)
    ok(r is not None and r[1] > top3 + 15, f"t={t}: box {r} is lower than the 3-line band top (~{top3})")
for t in (4.0, 6.0, 8.2):
    r = box_at(t)
    ok(r is not None and r[1] <= top3 + 4 and r[1] + r[3] >= BOTTOM, f"t={t}: 3 lines on screen, box {r} covers them")
r1, r2 = box_at(1.0), box_at(10.0)
ok(r1 and r2 and r1[1] > r2[1], f"1 line box {r1} is smaller than the 2-line box {r2}")

out = f"{tmp}/out.mp4"
re_.render(src, [], [re_.Scene(0, DUR, out_len=DUR, out_start=0)], fx, out, tmp, "t")


def frame(path, t):
    c = cv2.VideoCapture(path); c.set(cv2.CAP_PROP_POS_MSEC, t * 1000); _, f = c.read(); c.release(); return f


def sharp(f, y0, y1):
    return cv2.Laplacian(cv2.cvtColor(f[y0:y1, 40:W - 40], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()


a, b = frame(src, 1.0), frame(out, 1.0)
above = (top3, BOTTOM - LH - 25)   # where lines 1-2 of a 3-line subtitle would be: empty at t=1
ok(sharp(b, *above) > 0.6 * sharp(a, *above), f"t=1: picture above the 1-line subtitle stays sharp ({sharp(b, *above):.0f} vs {sharp(a, *above):.0f})")
ok(sharp(b, BOTTOM - 22, BOTTOM + 6) < 0.35 * sharp(a, BOTTOM - 22, BOTTOM + 6), "t=1: the subtitle line itself is blurred")
a, b = frame(src, 6.0), frame(out, 6.0)
ok(sharp(b, top3 + 5, BOTTOM) < 0.35 * sharp(a, top3 + 5, BOTTOM), "t=6: all 3 lines blurred")
plan = re_.device_plan(re_.probe_video(src), [re_.Scene(0, DUR, out_len=DUR, out_start=0)], fx, [], DUR)
ok(len(plan["subtitle"]["parts"]) >= 2, f"phone render plan carries the box sizes ({len(plan['subtitle']['parts'])} parts)")
# no sizes (an old project): the whole band, as before
fx_old = re_.EffectOptions(blur_subtitles=True, subtitle_rect=band, subtitle_windows=wins)
ok(re_.subtitle_blur_pieces(fx_old) == [(tuple(band), wins)], "an old project without sizes blurs the whole band")
print("ALL OK" if not fails else f"{fails} FAILED")
