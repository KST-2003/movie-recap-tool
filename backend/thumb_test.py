"""Thumbnail prototype (research only): Gemini watches the video, picks moments + a Burmese title, Nano Banana Pro draws 3
9:16 posters in the style of our thumbnail-maker samples, we write the caption with our own Burmese font.

  venv/bin/python thumb_test.py samples/recap.mp4 [--caption "..."] [--no-auto-caption]
Results: ../research/thumbs/<timestamp>/ (frames, raw images, captioned images, summary.json)."""
import argparse, io, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"))
from google.genai import types
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import gemini_tts

ROOT = Path(__file__).resolve().parent.parent
STYLE = [ROOT / "frontend/public/thumb-samples" / f"s{i}.jpg" for i in (1, 3, 5)]
READ_MODEL = "gemini-3.1-flash-lite"
IMAGE_MODEL = "gemini-3-pro-image"
FONT = Path(__file__).with_name("fonts") / "NotoSansMyanmar-Bold.ttf"

PLAN_PROMPT = """You are a poster designer for Burmese movie-recap videos on social media.
Watch this whole video. Then answer ONLY with JSON:
{"story": "<3-4 sentences, English: what happens, the hook>",
 "characters": [{"name": "...", "look": "<face, hair, clothes, age>"}],
 "title_my": "<a short, catchy Burmese poster title, max 25 characters, like a drama title>",
 "concepts": [ {"idea": "<the poster's scene and mood in one sentence>",
                "frames": [<2 or 3 timestamps in seconds where the main faces are clear, sharp and large>]} ]}
Give exactly 3 different concepts (e.g. the emotional core, the danger/conflict, the relationship)."""

DRAW_PROMPT = """Create a vertical 9:16 movie-recap thumbnail poster.
STYLE: copy the look of the STYLE images exactly: dramatic cinematic poster, several characters layered as a collage, one big emotional
close-up face at the top, action or conflict in the middle, glowing light effects, rich saturated colours, sharp detail, empty space at the
bottom third reserved for a title.
PEOPLE: use the FRAME images: keep these real people's faces, hair and clothes recognisable. Do not invent other main characters.
SCENE: {idea}
Story for context: {story}
Do NOT write any text, letters, logos or watermarks anywhere in the image."""


def call(c, models, **kw):
    """Try each model, 3 rounds, waiting on busy (503 / 429 / 500) answers: Google's busy spells are common (CLAUDE.md, text_models)."""
    last = None
    for rnd in range(8):
        for m in models:
            try:
                return m, c.models.generate_content(model=m, **kw)
            except Exception as e:   # noqa: BLE001
                last = e
                if not any(k in str(e) for k in ("503", "504", "429", "500", "UNAVAILABLE", "DEADLINE", "overloaded", "disconnected")):
                    raise
                print(f"  {m} busy ({str(e)[:60]}), round {rnd + 1}")
        time.sleep(min(120, 20 * (rnd + 1)))
    raise last


def frame(video: str, t: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-q:v", "2", str(out)], check=True)
    return out


def part(path: Path) -> types.Part:
    return types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg")


def caption(img: Image.Image, text: str) -> Image.Image:
    """Gold title with dark outline + glow, bottom of the poster (samples' look)."""
    img = img.convert("RGB")
    W, H = img.size
    size = int(W * 0.13)
    while size > 20:
        font = ImageFont.truetype(str(FONT), size)
        box = ImageDraw.Draw(img).textbbox((0, 0), text, font=font, stroke_width=max(2, size // 12))
        if box[2] - box[0] <= W * 0.9:
            break
        size -= 4
    sw = max(2, size // 12)
    tw, th = box[2] - box[0], box[3] - box[1]
    x, y = (W - tw) // 2 - box[0], int(H * 0.86) - th // 2 - box[1]
    glow = Image.new("L", img.size, 0)
    ImageDraw.Draw(glow).text((x, y), text, font=font, fill=255, stroke_width=sw * 3, stroke_fill=255)
    img.paste(Image.new("RGB", img.size, (255, 140, 0)), (0, 0), glow.filter(ImageFilter.GaussianBlur(size // 5)).point(lambda v: v * 0.6))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text((x, y), text, font=font, fill=255)
    grad = Image.new("RGB", img.size)
    gd = ImageDraw.Draw(grad)
    for yy in range(y + box[1], y + box[3] + 1):
        f = (yy - (y + box[1])) / max(1, th)
        gd.line([(0, yy), (W, yy)], fill=(255, int(240 - 90 * f), int(150 - 140 * f)))
    ImageDraw.Draw(img).text((x, y), text, font=font, fill=(0, 0, 0), stroke_width=sw, stroke_fill=(60, 20, 0))
    img.paste(grad, (0, 0), mask)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--caption", default="")
    ap.add_argument("--no-auto-caption", action="store_true")
    ap.add_argument("--model", default=IMAGE_MODEL)
    ap.add_argument("--size", default="2K")
    ap.add_argument("--plan", help="plan.json of an earlier run: skip reading the video, redo only the images")
    a = ap.parse_args()
    out = ROOT / "research/thumbs" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    c = gemini_tts.get_text_client()
    log = {"video": a.video, "read_model": READ_MODEL, "image_model": a.model, "size": a.size, "usage": {}}

    t0 = time.time()
    if a.plan:
        plan = json.loads(Path(a.plan).read_text())
        plan = plan[0] if isinstance(plan, list) else plan
        log["plan"] = plan
    else:
        plan = read_video(c, a, log, out)
    title = a.caption.strip() or ("" if a.no_auto_caption else plan.get("title_my", ""))
    images(c, a, log, out, plan, title, t0)


def read_video(c, a, log, out):
    t0 = time.time()
    f = c.files.upload(file=a.video)
    while f.state.name == "PROCESSING":
        time.sleep(3)
        f = c.files.get(name=f.name)
    log["upload_s"] = round(time.time() - t0, 1)
    t1 = time.time()
    log["read_model"], r = call(c, [READ_MODEL, "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash"], contents=[f, PLAN_PROMPT], config=types.GenerateContentConfig(
        response_mime_type="application/json", media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW))
    plan = json.loads(r.text)
    plan = plan[0] if isinstance(plan, list) else plan   # Gemini sometimes wraps the object in a list
    log["read_s"] = round(time.time() - t1, 1)
    log["usage"]["read"] = r.usage_metadata.model_dump(exclude_none=True)
    log["plan"] = plan
    print(json.dumps(plan, ensure_ascii=False, indent=1))
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    return plan


def images(c, a, log, out, plan, title, t0):

    style = [part(p) for p in STYLE]

    def draw(i_concept):
        i, con = i_concept
        frames = [frame(a.video, float(t), out / f"c{i}_f{k}.jpg") for k, t in enumerate(con["frames"][:3])]
        contents = ["STYLE images:", *style, "FRAME images (the real people):", *[part(p) for p in frames],
                    DRAW_PROMPT.format(idea=con["idea"], story=plan["story"])]
        ts = time.time()
        _, res = call(c, [a.model], contents=contents, config=types.GenerateContentConfig(
            response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="9:16", image_size=a.size)))
        img = None
        for p in res.candidates[0].content.parts:
            if p.inline_data:
                img = Image.open(io.BytesIO(p.inline_data.data))
        if img is None:
            raise RuntimeError(f"concept {i}: no image ({res.candidates[0].finish_reason})")
        img.save(out / f"thumb{i}_raw.png")
        (caption(img, title) if title else img.convert("RGB")).save(out / f"thumb{i}.jpg", quality=92)
        return i, round(time.time() - ts, 1), res.usage_metadata.model_dump(exclude_none=True)

    t2 = time.time()
    with ThreadPoolExecutor(3) as ex:
        def safe(x):
            try:
                return draw(x)
            except Exception as e:   # noqa: BLE001  one failed poster must not lose the others
                print(f"thumb{x[0]} failed: {str(e)[:120]}")
                return x[0], None, {"error": str(e)[:300]}
        for i, secs, usage in ex.map(safe, enumerate(plan["concepts"][:3], 1)):
            log["usage"][f"image{i}"] = usage
            log[f"image{i}_s"] = secs
            print(f"thumb{i}: {secs}s")
    log["images_s"] = round(time.time() - t2, 1)
    log["total_s"] = round(time.time() - t0, 1)
    log["title"] = title
    (out / "summary.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
    print("done", out, log["total_s"], "s")


if __name__ == "__main__":
    sys.exit(main())
