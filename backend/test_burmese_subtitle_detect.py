"""Offline: burned-in BURMESE subtitles are found for the blur (owner 2026-12-15: users bring dramas that already have Burmese
subtitles; the reader only knows Chinese / English, so these lines used to be dropped and stayed visible under our captions).
Run: python test_burmese_subtitle_detect.py   (needs ffmpeg; draws its own video, no network)"""
import os
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import subtitle_detect

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    fails += 0 if ok else 1


W, H, FPS, SECONDS = 960, 540, 10, 32
LINES = ["ငါကတော့ နင်တို့ ဘယ်မှာ အလုပ်လုပ်ရမလဲ", "အကုန် အလွတ်ကျက်ထားတယ်", "မနက်ဖြန် ပြန်လာခဲ့မယ်နော်",
         "ဒီနေ့ အရမ်း ပင်ပန်းတယ်", "သူက ဘာလို့ မလာတာလဲ", "ကျွန်တော် မသိဘူး ဗျ", "စိတ်မပူပါနဲ့ အဆင်ပြေမှာပါ",
         "ထမင်း စားပြီးပြီလား"]
font = ImageFont.truetype(os.path.join(os.path.dirname(__file__), "fonts", "NotoSansMyanmar-Bold.ttf"), 34)
rng = np.random.default_rng(1)
backgrounds = [(rng.random((H // 20, W // 20, 3)) * 140 + 40).astype(np.uint8).repeat(20, 0).repeat(20, 1) for _ in range(4)]


def write(path: str, with_text: bool):
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-g", str(FPS), "-pix_fmt", "yuv420p", path],
                            stdin=subprocess.PIPE)
    for i in range(SECONDS * FPS):
        t = i / FPS
        img = Image.fromarray(backgrounds[int(t // 8) % 4])
        if with_text and (t % 4) < 3.2:   # a line on screen most of the time, a short gap between lines
            d = ImageDraw.Draw(img)
            text = LINES[int(t // 4) % len(LINES)]
            w = d.textlength(text, font=font)
            d.text(((W - w) / 2, H * 0.84), text, font=font, fill="white", stroke_width=3, stroke_fill="black")
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    proc.wait()


tmp = tempfile.mkdtemp()
with_subs, without = os.path.join(tmp, "subs.mp4"), os.path.join(tmp, "plain.mp4")
write(with_subs, True)
write(without, False)

found = subtitle_detect.detect_text_regions(with_subs, SECONDS)
sub = found["subtitle"]
check(sub is not None, f"Burmese subtitle band found ({sub})")
if sub:
    check(0.78 <= sub[1] <= 0.88 and 0.88 <= sub[3] <= 0.98, "band sits where the lines were drawn (84-93% of the height)")
    check(sub[2] - sub[0] >= 0.3, "band is wide enough to cover the lines")
check(not found["watermarks"], "changing Burmese lines are not taken for a watermark")
check(found["texts"] == [] or all(t for t in found["texts"]), "unreadable lines add no empty texts")

plain = subtitle_detect.detect_text_regions(without, SECONDS)
check(plain["subtitle"] is None and not plain["watermarks"], "a video without text gets no blur")

print("ALL OK" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
