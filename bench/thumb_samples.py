"""Sample thumbnails: pick strong frames from a clip, draw a Burmese title ourselves (no image model, no paid call).

Frame score = sharpness (Laplacian variance) x brightness fit x (1 + biggest face share), faces from OpenCV's bundled Haar cascade.
Frames too close in time to an earlier pick are skipped so the 3 samples differ. The source subtitle band (from subtitle_detect) is
covered by the title block, so the original Chinese line never shows.
Title: Noto Sans Myanmar Bold (OFL-1.1), shaped by Pillow + libraqm, thick dark stroke so it reads at phone size.

Run from backend/ with its venv:  python -I ../bench/thumb_samples.py <video> <out_dir> "<Burmese title>" ["<second line>"]"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features  # noqa: E402

from common import media_duration  # noqa: E402

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "fonts", "NotoSansMyanmar-Bold.ttf")


def frame_at(video, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-f", "image2pipe",
                          "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def pick(video, n=3, step=2.0):
    dur = media_duration(video)
    faces = (cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
             if hasattr(cv2, "CascadeClassifier") else None)   # our opencv build has no cascades: score without faces
    scored = []
    for t in np.arange(1.0, dur - 1, step):
        img = frame_at(video, t)
        small = cv2.resize(img, (360, int(360 * img.shape[0] / img.shape[1])))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
        bright = 1.0 - abs(gray.mean() - 115) / 115
        fs = faces.detectMultiScale(gray, 1.15, 5, minSize=(30, 30)) if faces is not None else []
        face = max((w * h for _, _, w, h in fs), default=0) / gray.size
        scored.append((sharp * max(bright, 0.1) * (1 + 6 * min(face, 0.25)), t, face))
    scored.sort(reverse=True)
    out = []
    for s, t, face in scored:
        if all(abs(t - u) > dur / (n * 2) for _, u, _ in out):
            out.append((s, t, face))
        if len(out) == n:
            break
    return out


def fit_cover(img: Image.Image, W, H):
    """Fill W x H: the picture scaled to cover, plus (for a different shape) a blurred copy behind it."""
    r = max(W / img.width, H / img.height)
    bg = img.resize((int(img.width * r), int(img.height * r))).filter(ImageFilter.GaussianBlur(30))
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    r2 = min(W / img.width, H / img.height) if abs(img.width / img.height - W / H) > 0.3 else r
    fg = img.resize((int(img.width * r2), int(img.height * r2)))
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return bg


def draw_title(canvas: Image.Image, lines, colors=((255, 214, 0), (255, 255, 255))):
    W, H = canvas.size
    d = ImageDraw.Draw(canvas)
    size = int(min(W, H) * (0.13 if W > H else 0.11))
    font = ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.RAQM)
    boxes = [d.textbbox((0, 0), ln, font=font, stroke_width=size // 9) for ln in lines]
    while max(b[2] - b[0] for b in boxes) > W * 0.92 and size > 20:   # shrink until the longest line fits
        size = int(size * 0.92)
        font = ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.RAQM)
        boxes = [d.textbbox((0, 0), ln, font=font, stroke_width=size // 9) for ln in lines]
    line_h = [b[3] - b[1] for b in boxes]
    total = sum(line_h) + int(size * 0.25) * (len(lines) - 1)
    y = int(H * (0.70 if H > W else 0.62)) - total // 2
    shade = Image.new("RGBA", canvas.size, (0, 0, 0, 0))   # dark band behind the title (also hides the source subtitle band)
    ImageDraw.Draw(shade).rectangle((0, y - size // 3, W, y + total + size // 3), fill=(0, 0, 0, 150))
    canvas.alpha_composite(shade)
    d = ImageDraw.Draw(canvas)
    for k, (ln, b) in enumerate(zip(lines, boxes)):
        x = (W - (b[2] - b[0])) // 2 - b[0]
        d.text((x, y - b[1]), ln, font=font, fill=colors[k % len(colors)], stroke_width=size // 9, stroke_fill=(0, 0, 0))
        y += line_h[k] + int(size * 0.25)


def main():
    video, out_dir, *title = sys.argv[1:]
    os.makedirs(out_dir, exist_ok=True)
    assert features.check("raqm"), "Pillow without libraqm cannot shape Burmese"
    picks = pick(video)
    for k, (s, t, face) in enumerate(picks, 1):
        img = Image.fromarray(cv2.cvtColor(frame_at(video, t), cv2.COLOR_BGR2RGB))
        for name, (W, H) in (("9x16", (1080, 1920)), ("16x9", (1280, 720))):
            c = fit_cover(img, W, H).convert("RGBA")
            draw_title(c, title)
            path = os.path.join(out_dir, f"thumb{k}_{name}.jpg")
            c.convert("RGB").save(path, quality=90)
        print(f"thumb{k}: t={t:.1f}s score={s:.0f} face={face:.3f}")


if __name__ == "__main__":
    main()
