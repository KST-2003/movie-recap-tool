"""Thumbnail Maker (owner, 2026-12-04): 3 movie-poster thumbnails (9:16) from the user's video, in the style of our samples
(frontend/public/thumb-samples), with an optional Burmese title.

Steps (one background thread per request, same inline pool idea as videos; no Redis on the live server):
1. our server picks candidate frames: one per window over the video, the sharpest of a few (OpenCV Laplacian), at most CANDIDATES;
2. Gemini (text_models backup chain, Flash-Lite first) gets those small frames + the AUDIO only (cheap: no full video) and answers the
   story, a Burmese title and 3 poster ideas, each naming 2-3 candidate frames;
3. the picture is drawn WITHOUT text: our RunPod GPU first when THUMB_GPU_ENDPOINT_ID is set (gpu/thumbs/handler.py), else / on any GPU
   failure the Gemini image models in THUMB_IMAGE_MODELS order (Nano Banana Pro first), each tried several times (Google's image
   models are often "busy");
4. our server writes the title with Pillow + our Burmese fonts (image models misspell Myanmar script). Empty caption + auto off = no title.

Cost: credits per request = admin Settings -> thumbnail_credits (default 10), taken like a video's (allowance, then bought credits);
a request that fails before any picture is made gives its credits back. Tokens are recorded per request (usage.py) in data.usage."""
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select, update

import auth
import plans
import plan_credits
import storage
import usage
from admin import settings as S
from config import MAX_UPLOAD_MB, OUTPUT_DIR, UPLOAD_DIR
from db import Session, Thumbnail, User, admission_session, used_seconds_month, used_seconds_today, utcnow

router = APIRouter()

MAX_SECONDS = float(os.getenv("THUMB_MAX_SECONDS", str(30 * 60)))   # owner: videos up to 30 minutes
CANDIDATES = int(os.getenv("THUMB_CANDIDATES", "16"))
WORKERS = int(os.getenv("THUMB_WORKERS", "3"))
IMAGE_MODELS = [m.strip() for m in os.getenv("THUMB_IMAGE_MODELS", "gemini-3-pro-image,gemini-3.1-flash-image,gemini-3.1-flash-lite-image").split(",") if m.strip()]
IMAGE_SIZE = {"gemini-3-pro-image": "2K", "gemini-3.1-flash-image": "1K", "gemini-3.1-flash-lite-image": "1K"}
IMAGE_TRIES = int(os.getenv("THUMB_IMAGE_TRIES", "3"))   # per model, waits 10 / 20 s between
STYLE_DIR = Path(os.getenv("THUMB_STYLE_DIR", str(Path(__file__).resolve().parent / "thumb_style")))
FONT = Path(__file__).with_name("fonts") / "NotoSansMyanmar-Bold.ttf"
GPU_MODEL = "runpod/thumbs"
REAL_FACES = os.getenv("THUMB_REAL_FACES", "1") != "0"   # real actors cut out of the video over a drawn background (poster.py)
GPU_STYLE_REFS = int(os.getenv("THUMB_GPU_STYLE_REFS", "1"))   # style samples sent to FLUX (their faces compete with the actors')

_pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="thumb")

PLAN_PROMPT = """You design thumbnails for Burmese movie-recap videos on social media.
You get CANDIDATE frames from one video (numbered from 0, in time order) and its AUDIO.
Answer ONLY with JSON:
{"story": "<3-4 sentences in English: what happens, the hook>",
 "title_my": "<a short, catchy poster title in BURMESE (Myanmar script only, never Thai, Chinese or English), at most 25 characters, like a drama title>",
 "wish_en": "<the user's request below translated into clear English for an image model; empty when there is none>",
 "concepts": [{"idea": "<the poster's scene and mood in one sentence, in English>",
               "setting": "<the PLACE and atmosphere only, no people, in English, e.g. a candle-lit banquet hall at night>", "frames": [<2 or 3 candidate numbers where the main faces are clear>],
               "faces": [{"frame": <candidate number>, "box": [ymin, xmin, ymax, xmax], "who": "<short description>"}]}]}
"faces": the 1-3 MAIN characters this poster shows, each ONE clear, large, sharp, front-facing face from the candidates, box in 0-1000 of that
frame (face and hair only). Use the same people as the story's leads.
Give exactly 3 different concepts (for example the emotional core, the danger or conflict, the relationship).{wish}"""

DRAW_PROMPT = """Create a vertical 9:16 movie-recap thumbnail poster.
STYLE: copy the look of the STYLE images: dramatic cinematic poster, several characters layered as a collage, one big emotional
close-up face at the top, action or conflict in the middle, glowing light effects, rich saturated colours, sharp detail, empty space at
the bottom quarter reserved for a title.
PEOPLE: use the FRAME images: keep these real people's faces, hair and clothes recognisable. Do not invent other main characters.
SCENE: {idea}
Story for context: {story}
Do NOT write any text, letters, numbers, logos or watermarks anywhere in the image.{wish}"""

GPU_PROMPT = """A vertical 9:16 dramatic cinematic movie poster: several characters layered as a collage, one big emotional close-up face
at the top, action or conflict in the middle, glowing light effects, rich saturated colours, sharp detail, dark empty space in the bottom
quarter for a title.
The people MUST be exactly the people in the first {nf} reference image(s): same faces, same face shape, eyes, nose, mouth, hairstyle, skin,
age and clothes. Do not change or beautify their faces. Do not add other main characters.
{style_note}SCENE: {idea}
Story: {story}
No text, letters, numbers, logos or watermarks.{wish}"""

BG_PROMPT = """A vertical 9:16 dramatic cinematic movie-poster BACKGROUND with NO people at all: no faces, no characters, no figures, no crowd.
Only the place and atmosphere of this scene: {setting}. Dramatic lighting, glowing light rays, sparks and particles, rich saturated colours,
depth and haze, brighter in the middle, darker at the edges and very dark at the bottom. Real actors will be added on top later.
No text, letters, logos or watermarks.{wish}"""

NOT_ENOUGH = "Your available credits are not enough for thumbnails. Please top up credits to make them."
TOO_LONG = "Thumbnails can be made from videos up to 30 minutes long."
UNAVAILABLE = "Thumbnails are not available at the moment. Please try again later."
# Gemini image models draw only when THUMB_GEMINI_DRAW=1 (owner, 2026-12-04: GPU only for now; Gemini kept for later). GPU down = UNAVAILABLE.
GEMINI_DRAW = os.getenv("THUMB_GEMINI_DRAW", "0") == "1"
FAILED = "We couldn't make thumbnails from this video right now. Your credits were given back. Please try again later."


def credits_per_request(plan: str | None = None) -> float:
    """Credits one request costs: admin -> Credit prices (`thumbnail`, `free_thumbnail` on the Free plan)."""
    import credits
    return credits.price("free_thumbnail" if plan == "free" else "thumbnail")


# ---------- frames, audio ----------

def _duration(path: str) -> float:
    from common import real_media_duration
    d = real_media_duration(path)
    if not d:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        d = float(out or 0)
    return float(d or 0)


def _grab(video: str, t: float, out: str, width: int | None = None) -> bool:
    vf = ["-vf", f"scale={width}:-2"] if width else []
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, t):.2f}", "-i", video, "-frames:v", "1", *vf, "-q:v", "3", out],
                       capture_output=True, timeout=60)
    return r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0


FACE_MODEL = Path(__file__).with_name("face_model") / "face_detection_yunet_2023mar.onnx"   # OpenCV Zoo YuNet, MIT, 230 KB
_face_lock = threading.Lock()


def detect_faces(path: str) -> list[tuple[int, int, int, int, float]]:
    """Exact faces (x, y, w, h, score) in a full-size frame, biggest first; [] when the detector is missing or finds none."""
    try:
        import cv2
        img = cv2.imread(path)
        if img is None or not FACE_MODEL.exists():
            return []
        h, w = img.shape[:2]
        k = min(1.0, 1280 / max(h, w))   # the detector is fast on ~1280 px; boxes are scaled back
        small = cv2.resize(img, (int(w * k), int(h * k))) if k < 1 else img
        with _face_lock:
            det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (small.shape[1], small.shape[0]), 0.75)
            _, faces = det.detect(small)
        out = [(int(f[0] / k), int(f[1] / k), int(f[2] / k), int(f[3] / k), float(f[-1])) for f in (faces if faces is not None else [])]
        return sorted([f for f in out if f[2] >= 40 and f[3] >= 40], key=lambda f: -f[2] * f[3])
    except Exception:   # noqa: BLE001
        return []


def _face_crop(frame: str, box: list[float] | None, out: str) -> bool:
    """Crop one WHOLE face (hair to chin, centred) at >= 512 px. The face comes from the detector: the one nearest to Gemini's rough box
    (Gemini says WHO, its coordinates are often off), else the biggest. Without the detector Gemini's box is used as before."""
    try:
        from PIL import Image
        img = Image.open(frame).convert("RGB")
        W, H = img.size
        faces = detect_faces(frame)
        if faces:
            if box:
                y0, x0, y1, x1 = [max(0.0, min(1000.0, v)) / 1000 for v in box]
                gx, gy = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H
                fx, fy, fw, fh, _ = min(faces, key=lambda f: (f[0] + f[2] / 2 - gx) ** 2 + (f[1] + f[3] / 2 - gy) ** 2)
            else:
                fx, fy, fw, fh, _ = faces[0]
            cx, cy, side = fx + fw / 2, fy + fh / 2 - 0.12 * fh, max(fw, fh) * 2.0   # room for hair above, chin and neck below
        elif box:
            y0, x0, y1, x1 = [max(0.0, min(1000.0, v)) / 1000 for v in box]
            cx, cy, side = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H, max((x1 - x0) * W, (y1 - y0) * H) * 1.6
        else:
            return False
        if side < 40:
            return False
        side = min(side, W, H)
        l = int(max(0, min(W - side, cx - side / 2)))
        t = int(max(0, min(H - side, cy - side / 2)))
        crop = img.crop((l, t, int(l + side), int(t + side)))
        if min(crop.size) < 40:
            return False
        if max(crop.size) < 512:
            k = 512 / max(crop.size)
            crop = crop.resize((int(crop.width * k), int(crop.height * k)), Image.LANCZOS)
        crop.save(out, quality=94)
        return True
    except Exception:   # noqa: BLE001
        return False


def _sharpness(path: str) -> float:
    try:
        import cv2
        img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            return 0.0
        return float(cv2.Laplacian(img, cv2.CV_64F).var()) * (0.3 if img.mean() < 25 else 1.0)   # dark frames rarely make a poster
    except Exception:
        return 1.0


def candidates(video: str, seconds: float, work: str) -> list[tuple[float, str]]:
    """[(time, small jpg)] in time order: per window the sharpest of 3 tries (skips the first / last 3%: titles, credits)."""
    start, end = seconds * 0.03, seconds * 0.97
    n = max(4, min(CANDIDATES, int(seconds // 6) or 4))
    step = (end - start) / n
    out = []
    for i in range(n):
        best = None
        for k, f in enumerate((0.25, 0.5, 0.75)):
            t = start + step * (i + f)
            p = os.path.join(work, f"cand{i}_{k}.jpg")
            if _grab(video, t, p, width=480):
                score = _sharpness(p)
                if best is None or score > best[0]:
                    best = (score, t, p)
        if best:
            out.append((best[1], best[2]))
    return out


def _audio(video: str, work: str) -> str | None:
    p = os.path.join(work, "audio.mp3")   # mono 16 kHz 24 kbit/s: ~5 MB for 30 min, inside one request
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "24k", "-t", str(MAX_SECONDS), p],
                       capture_output=True, timeout=300)
    return p if r.returncode == 0 and os.path.exists(p) and os.path.getsize(p) > 1000 else None


# ---------- Gemini: read ----------

def is_burmese(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha() or "\u1000" <= ch <= "\u109f"]
    return bool(letters) and all("\u1000" <= ch <= "\u109f" or "\uaa60" <= ch <= "\uaa7f" for ch in letters)


def burmese_title(story: str) -> str:
    """One small text request for a Burmese title; '' when it still fails (the poster then has no title)."""
    from google.genai import types
    import gemini_tts
    import text_models
    client = gemini_tts.get_text_client()

    def call(model, thinking):
        r = client.models.generate_content(model=model, contents=[
            "Write ONE short, catchy movie-poster title in Burmese (Myanmar script only), at most 25 characters, for this story. "
            "Answer with the title only.\n\n" + story], config=types.GenerateContentConfig(**text_models.thinking_off(types, thinking)))
        t = " ".join((r.text or "").strip().strip('"').split())[:40]
        if not is_burmese(t):
            raise ValueError("not Burmese")
        return t
    try:
        return text_models.generate(call, label="Thumbnail title")[0]
    except Exception:   # noqa: BLE001
        return ""


def read_plan(cands: list[tuple[float, str]], audio: str | None, wish: str = "") -> tuple[dict, str]:
    from google.genai import types
    import gemini_tts
    import text_models
    client = gemini_tts.get_text_client()
    parts = []
    for i, (t, p) in enumerate(cands):
        parts += [f"CANDIDATE {i} (at {int(t // 60)}:{int(t % 60):02d})", types.Part.from_bytes(data=Path(p).read_bytes(), mime_type="image/jpeg")]
    if audio:
        parts += ["AUDIO of the whole video:", types.Part.from_bytes(data=Path(audio).read_bytes(), mime_type="audio/mp3")]
    parts.append(PLAN_PROMPT.replace("{wish}", f"\nTHE USER ASKS FOR (follow it in every concept; it may be in Burmese): {wish}" if wish else ""))

    def call(model, thinking):
        r = client.models.generate_content(model=model, contents=parts, config=types.GenerateContentConfig(
            response_mime_type="application/json", media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
            **text_models.thinking_off(types, thinking)))
        if not (r.text or "").strip():
            raise ValueError("empty answer")
        plan = json.loads(r.text)
        plan = plan[0] if isinstance(plan, list) and plan else plan
        if not isinstance(plan, dict) or not plan.get("concepts"):
            raise ValueError("no concepts")
        return plan

    plan, model = text_models.generate(call, label="Thumbnail plan")
    n = len(cands)
    concepts = []
    for c in (plan.get("concepts") or [])[:3]:
        idx = [int(i) for i in (c.get("frames") or []) if str(i).lstrip("-").isdigit() and 0 <= int(i) < n][:3]
        faces = []
        for f in (c.get("faces") or [])[:3]:
            try:
                fi, box = int(f.get("frame")), [float(v) for v in f.get("box")][:4]
            except Exception:   # noqa: BLE001
                continue
            if 0 <= fi < n and len(box) == 4 and box[2] > box[0] and box[3] > box[1]:
                faces.append({"frame": fi, "box": box})
        concepts.append({"idea": str(c.get("idea") or "")[:400], "setting": str(c.get("setting") or "")[:300],
                         "frames": idx or [random.randrange(n)], "faces": faces})
    while len(concepts) < 3:   # always 3 posters
        concepts.append({"idea": "the most dramatic moment of the story", "frames": random.sample(range(n), min(2, n))})
    plan["concepts"] = concepts
    return plan, model


# ---------- drawing ----------

class GpuUnavailable(RuntimeError):
    """The GPU could not draw and Gemini drawing is switched off: the user is told to try again later."""


def can_draw() -> bool:
    return gpu_enabled() or GEMINI_DRAW


class DrawFailed(RuntimeError):
    pass


def _style_parts():
    from google.genai import types
    files = sorted(STYLE_DIR.glob("*.jpg"))[:3]
    return [types.Part.from_bytes(data=f.read_bytes(), mime_type="image/jpeg") for f in files]


def _gemini_draw(frames: list[str], idea: str, story: str, log, wish: str = "") -> tuple[bytes, str]:
    from google.genai import types
    import gemini_tts
    client = gemini_tts.get_text_client()
    contents = ["STYLE images:", *_style_parts(), "FRAME images (the real people):",
                *[types.Part.from_bytes(data=Path(p).read_bytes(), mime_type="image/jpeg") for p in frames],
                DRAW_PROMPT.format(idea=idea, story=story, wish=_wish_line(wish))]
    last = None
    for model in IMAGE_MODELS:
        for attempt in range(IMAGE_TRIES):
            try:
                r = client.models.generate_content(model=model, contents=contents, config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="9:16", image_size=IMAGE_SIZE.get(model, "1K"))))
                for p in (r.candidates[0].content.parts if r.candidates and r.candidates[0].content else []) or []:
                    if getattr(p, "inline_data", None) and p.inline_data.data:
                        return p.inline_data.data, model
                last = DrawFailed(f"{model}: no picture ({r.candidates[0].finish_reason if r.candidates else 'no answer'})")
                break   # refused content: another try of the same model rarely helps
            except Exception as exc:   # noqa: BLE001
                last = exc
                txt = str(exc)
                log(f"{model} try {attempt + 1}: {txt[:120]}")
                if not any(k in txt for k in ("503", "504", "429", "500", "UNAVAILABLE", "DEADLINE", "overloaded", "disconnected")):
                    break
                time.sleep(10 * (attempt + 1))
    raise DrawFailed(f"every image model failed: {last}")


def gpu_enabled() -> bool:
    return bool(os.getenv("THUMB_GPU_ENDPOINT_ID", "").strip() and os.getenv("RUNPOD_API_KEY", "").strip()) and os.getenv("THUMB_GPU", "1") != "0"


def _wish_line(wish: str) -> str:
    return f"\nTHE USER ASKS FOR: {wish}" if wish else ""


def _gpu_draw(frames: list[str], idea: str, story: str, log, wish: str = "", faces: list[str] | None = None) -> bytes:
    """Our RunPod endpoint (gpu/thumbs/handler.py): JSON in (base64 frames + style + prompt), base64 PNG out."""
    import base64
    people = (faces or [])[:3] or frames[:2]   # close face crops keep identity far better than whole frames
    style = [base64.b64encode(f.read_bytes()).decode() for f in sorted(STYLE_DIR.glob("*.jpg"))[:GPU_STYLE_REFS]]
    note = "The last reference image shows ONLY the colour, light and layout to copy: never use its people or faces.\n" if style else ""
    return _gpu_run({"prompt": GPU_PROMPT.format(nf=len(people), style_note=note, idea=idea, story=story, wish=_wish_line(wish)),
                     "frames": [base64.b64encode(Path(p).read_bytes()).decode() for p in people],
                     "style": style, "raw_prompt": True, "width": 768, "height": 1344}, log)


def _gpu_run(inp: dict, log) -> bytes:
    import base64
    import urllib.request
    eid, key = os.getenv("THUMB_GPU_ENDPOINT_ID", "").strip(), os.getenv("RUNPOD_API_KEY", "").strip()
    body = {"input": inp}
    req = urllib.request.Request(f"https://api.runpod.ai/v2/{eid}/runsync", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    limit = float(os.getenv("THUMB_GPU_TIMEOUT", "480"))   # a cold start (worker boots, model loads) took ~5-6 min the first time
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=120) as r:
        st = json.load(r)
    while st.get("status") in ("IN_QUEUE", "IN_PROGRESS") and st.get("id") and time.time() - t0 < limit:
        time.sleep(4)   # runsync returns after ~90 s with the job still queued: keep asking for its status
        q = urllib.request.Request(f"https://api.runpod.ai/v2/{eid}/status/{st['id']}", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(q, timeout=60) as r:
                st = json.load(r)
        except Exception as exc:   # noqa: BLE001  one failed status call is not a failed job
            log(f"GPU status check failed: {str(exc)[:80]}")
    if st.get("status") in ("IN_QUEUE", "IN_PROGRESS") and st.get("id"):
        cancel = urllib.request.Request(f"https://api.runpod.ai/v2/{eid}/cancel/{st['id']}", data=b"", headers={"Authorization": f"Bearer {key}"}, method="POST")
        try:
            urllib.request.urlopen(cancel, timeout=20).close()
        except Exception:   # noqa: BLE001
            pass
    out = st.get("output") or {}
    if st.get("status") != "COMPLETED" or not isinstance(out, dict) or not out.get("image"):
        raise DrawFailed(f"GPU: {st.get('status')} {str(out.get('error') if isinstance(out, dict) else out)[:200]}")
    usage.add(GPU_MODEL, gpu_s=float(st.get("executionTime") or 0) / 1000.0, wait_s=float(st.get("delayTime") or 0) / 1000.0,
              cold=float(st.get("delayTime") or 0) > 10000)
    return base64.b64decode(out["image"])


def draw_background(setting: str, wish: str, log) -> tuple[bytes, str]:
    """The scene WITHOUT people (the real actors are laid over it by poster.compose)."""
    prompt = BG_PROMPT.format(setting=setting, wish=_wish_line(wish))
    if gpu_enabled():
        try:
            return _gpu_run({"prompt": prompt, "frames": [], "style": [], "raw_prompt": True, "width": 768, "height": 1344}, log), GPU_MODEL
        except Exception as exc:   # noqa: BLE001
            if not GEMINI_DRAW:
                raise GpuUnavailable(f"GPU background failed: {str(exc)[:200]}") from exc
            log(f"GPU background failed, using Gemini: {str(exc)[:160]}")
    if not GEMINI_DRAW:
        raise GpuUnavailable("the GPU is switched off")
    return _gemini_background(prompt, log)


def _gemini_background(prompt: str, log) -> tuple[bytes, str]:
    from google.genai import types
    import gemini_tts
    client = gemini_tts.get_text_client()
    last = None
    for model in IMAGE_MODELS[1:] or IMAGE_MODELS:   # a background needs no Pro model
        for attempt in range(IMAGE_TRIES):
            try:
                r = client.models.generate_content(model=model, contents=[prompt], config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="9:16", image_size="1K")))
                for p in (r.candidates[0].content.parts if r.candidates and r.candidates[0].content else []) or []:
                    if getattr(p, "inline_data", None) and p.inline_data.data:
                        return p.inline_data.data, model
                last = DrawFailed(f"{model}: no picture")
                break
            except Exception as exc:   # noqa: BLE001
                last = exc
                if not any(k in str(exc) for k in ("503", "504", "429", "500", "UNAVAILABLE", "DEADLINE", "overloaded", "disconnected")):
                    break
                time.sleep(10 * (attempt + 1))
    raise DrawFailed(f"no background could be drawn: {last}")


def cast_for_poster(concept: dict, cands: list, video: str, work: str, tag: str):
    """Real people for one poster: (head cut-out for the big face on top, [up to 2 cut-outs for the middle]).
    Faces come from the detector on full-size frames: first the moments Gemini chose for this poster (its rough boxes only say which face is
    meant), then the other candidate moments. A cut that would still carry the movie's subtitle is never used: the next frame is tried.
    Returns None when no clean face is found (then the poster is drawn the old way)."""
    from PIL import Image
    import poster
    chosen = [f["frame"] for f in concept.get("faces") or []]
    chosen += [i for i in concept.get("frames") or [] if i not in chosen]
    order = chosen + [i for i in range(len(cands)) if i not in chosen]
    boxes = {f["frame"]: f["box"] for f in concept.get("faces") or []}

    def frame(ci):
        full = os.path.join(work, f"{tag}_full{ci}.jpg")
        if not os.path.exists(full) and not _grab(video, cands[ci][0], full):
            return None, []
        return Image.open(full).convert("RGB"), detect_faces(full)

    def pick(img, faces, box):
        if not box:
            return faces[0]
        y0, x0, y1, x1 = [max(0.0, min(1000.0, v)) / 1000 for v in box]
        gx, gy = (x0 + x1) / 2 * img.width, (y0 + y1) / 2 * img.height
        return min(faces, key=lambda f: (f[0] + f[2] / 2 - gx) ** 2 + (f[1] + f[3] / 2 - gy) ** 2)

    seen = {}

    def moments():   # frames are read lazily (at most 12 per poster), only until the poster has its people
        for ci in order[:12]:
            if ci not in seen:
                img, faces = frame(ci)
                seen[ci] = (img, faces) if img is not None and faces else None
            if seen[ci]:
                yield ci, seen[ci]

    # 1. the big face on top: the chosen face of the first clean moment
    head, head_frame = None, None
    for ci, (img, faces) in moments():
        cut = poster.prepare(img, pick(img, faces, boxes.get(ci)), "head")
        if cut is not None:
            head, head_frame = cut, ci
            break
    if head is None:
        return None
    # 2. up to 2 other clean shots for the middle (faces of one frame grouped; near-identical shots skipped)
    bodies, used = [], []
    for ci, (img, faces) in moments():
        if ci == head_frame or any(poster.similar(img, u) for u in used):
            continue
        group = faces[:3]
        cut = poster.prepare(img, poster.group_faces(group) if len(group) > 1 else group[0], "group" if len(group) > 1 else "body")
        if cut is not None:
            bodies.append(cut)
            used.append(img)
            if len(bodies) == 2:
                break
    if not bodies:   # only one usable moment: its people go in the middle too
        img, faces = seen[head_frame]
        group = faces[:3]
        cut = poster.prepare(img, poster.group_faces(group) if len(group) > 1 else group[0], "group" if len(group) > 1 else "body")
        bodies = [cut] if cut is not None else []
    return head, bodies


def wake_gpu():
    """Start a GPU worker while Gemini watches the video (a cold start takes minutes); never blocks, never fails the request."""
    if not gpu_enabled():
        return
    def go():
        import urllib.request
        eid, key = os.getenv("THUMB_GPU_ENDPOINT_ID", "").strip(), os.getenv("RUNPOD_API_KEY", "").strip()
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://api.runpod.ai/v2/{eid}/run", data=json.dumps({"input": {"task": "warmup"}}).encode(),
                                   headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST"), timeout=20).close()
        except Exception:   # noqa: BLE001
            pass
    threading.Thread(target=go, daemon=True).start()


def draw(frames: list[str], idea: str, story: str, log, wish: str = "", faces: list[str] | None = None) -> tuple[bytes, str]:
    if gpu_enabled():
        try:
            return _gpu_draw(frames, idea, story, log, wish, faces), GPU_MODEL
        except Exception as exc:   # noqa: BLE001  any GPU problem: Google draws it (only when switched on)
            if not GEMINI_DRAW:
                raise GpuUnavailable(f"GPU failed: {str(exc)[:200]}") from exc
            log(f"GPU failed, using Gemini: {str(exc)[:160]}")
    if not GEMINI_DRAW:
        raise GpuUnavailable("the GPU is switched off")
    return _gemini_draw((faces or [])[:2] + frames, idea, story, log, wish)


def add_title(img, text: str):
    """Gold title with dark outline + orange glow in the bottom part of the poster (the samples' look)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    img = img.convert("RGB")
    W, H = img.size
    size = int(W * 0.13)
    while True:
        font = ImageFont.truetype(str(FONT), size)
        sw = max(2, size // 12)
        box = ImageDraw.Draw(img).textbbox((0, 0), text, font=font, stroke_width=sw)
        if box[2] - box[0] <= W * 0.9 or size <= 18:
            break
        size -= 4
    tw, th = box[2] - box[0], box[3] - box[1]
    x, y = (W - tw) // 2 - box[0], int(H * 0.86) - th // 2 - box[1]
    glow = Image.new("L", img.size, 0)
    ImageDraw.Draw(glow).text((x, y), text, font=font, fill=255, stroke_width=sw * 3, stroke_fill=255)
    img.paste(Image.new("RGB", img.size, (255, 140, 0)), (0, 0), glow.filter(ImageFilter.GaussianBlur(max(2, size // 5))).point(lambda v: int(v * 0.6)))
    ImageDraw.Draw(img).text((x, y), text, font=font, fill=(0, 0, 0), stroke_width=sw, stroke_fill=(60, 20, 0))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text((x, y), text, font=font, fill=255)
    grad = Image.new("RGB", img.size)
    gd = ImageDraw.Draw(grad)
    top, bottom = y + box[1], y + box[3]
    for yy in range(max(0, top), min(H, bottom + 1)):
        f = (yy - top) / max(1, th)
        gd.line([(0, yy), (W, yy)], fill=(255, int(240 - 90 * f), int(150 - 140 * f)))
    img.paste(grad, (0, 0), mask)
    return img


# ---------- the job ----------

def _set(tid: str, **kw):
    with Session() as s:
        t = s.get(Thumbnail, tid)
        if t is None:
            return
        data = kw.pop("data", None)
        for k, v in kw.items():
            setattr(t, k, v)
        if data:
            t.data = {**(t.data or {}), **data}
        s.commit()


def _refund(tid: str):
    """Nothing was made: give the credits back (bought part to the balance; the allowance part by zeroing the row)."""
    with Session() as s:
        t = s.get(Thumbnail, tid)
        if t is None:
            return
        if t.credit_seconds:
            s.execute(update(User).where(User.id == t.user_id).values(credit_seconds=User.credit_seconds + t.credit_seconds))
        t.charged_seconds = 0.0
        t.credit_seconds = 0.0
        s.commit()


def run(tid: str, video: str, caption: str, auto: bool, wish: str = ""):
    usage.install()
    usage.start(tid)
    work = tempfile.mkdtemp(prefix=f"thumb_{tid}_")
    lines: list[str] = []

    def log(msg):
        lines.append(f"{time.strftime('%H:%M:%S')} {msg}")
        print(f"[thumb {tid}] {msg}", flush=True)

    t0 = time.time()
    made: list[str] = []
    done_pct = [0.0]
    plock = threading.Lock()

    def prog(add: float = 0.0, to: float | None = None, **kw):   # percent shown to the user (data.progress), only ever goes up
        with plock:
            done_pct[0] = max(done_pct[0], to if to is not None else done_pct[0] + add)
            _set(tid, data={"progress": round(min(99.0, done_pct[0]), 1)}, **kw)
    try:
        _set(tid, status="running", stage="Watching your video")
        prog(to=3)
        wake_gpu()
        seconds = min(_duration(video), MAX_SECONDS)
        cands = candidates(video, seconds, work)
        prog(to=15)
        if not cands:
            raise RuntimeError("no frames could be read from the video")
        audio = _audio(video, work)
        log(f"{len(cands)} candidate frames, audio {'yes' if audio else 'no'}, {seconds:.0f} s")
        prog(to=20, stage="Understanding the story")
        plan, read_model = read_plan(cands, audio, wish)
        if wish:   # FLUX understands English best: draw with Gemini's translation (the user may write Burmese)
            wish = " ".join(str(plan.get("wish_en") or "").split())[:300] or wish
            log(f"user prompt for drawing: {wish!r}")
        title = caption.strip()[:60]
        if not title and auto:
            title = str(plan.get("title_my") or "").strip()[:40]
            if not is_burmese(title):   # it once came back in Khmer + Thai: our Burmese font draws those as boxes
                log(f"title not in Burmese ({title!r}), asking again")
                title = burmese_title(str(plan.get("story") or ""))
        log(f"plan by {read_model}; title {title!r}")
        _set(tid, stage="Drawing your thumbnails", data={"plan": plan, "title": title, "read_model": read_model})
        prog(to=40)   # each of the 3 posters then adds 20 (people found 6, background drawn 11, finished 3)

        def one(i_c):
            i, c = i_c
            frames = []
            for k, ci in enumerate(c["frames"]):   # full-size frames of the chosen moments for the faces
                p = os.path.join(work, f"poster{i}_f{k}.jpg")
                if _grab(video, cands[ci][0], p):
                    frames.append(p)
            if not frames:
                frames = [cands[c["frames"][0]][1]]
            if REAL_FACES:
                try:
                    import poster
                    cast = cast_for_poster(c, cands, video, work, f"p{i}") if poster.available() else None
                except Exception as exc:   # noqa: BLE001
                    cast, _ = None, log(f"poster {i}: face search failed: {str(exc)[:120]}")
                prog(6)
                if cast:
                    from PIL import Image
                    png, model = draw_background(c.get("setting") or c["idea"], wish, log)
                    prog(11)
                    img = poster.compose(Image.open(io.BytesIO(png)), cast[0], cast[1])   # head cut-out, middle cut-outs
                    if title:
                        img = add_title(img, title)
                    os.makedirs(OUTPUT_DIR, exist_ok=True)
                    out = os.path.join(OUTPUT_DIR, f"thumb_{tid}_{i}.jpg")
                    img.convert("RGB").save(out, quality=92)
                    key = storage.put_output(out)
                    log(f"poster {i}: real faces ({1 + len(cast[1])} cut-outs) on a {model} background")
                    prog(3)
                    return i, key, model
                log(f"poster {i}: no face found, drawing the people")
            faces, grabbed = [], {}
            for k, f in enumerate(c.get("faces") or []):
                full = grabbed.get(f["frame"])
                if not full:
                    full = os.path.join(work, f"cand{f['frame']}_full.jpg")
                    if not _grab(video, cands[f["frame"]][0], full):
                        continue
                    grabbed[f["frame"]] = full
                out = os.path.join(work, f"poster{i}_face{k}.jpg")
                if _face_crop(full, f["box"], out):
                    faces.append(out)
            png, model = draw(frames, c["idea"], str(plan.get("story") or ""), log, wish, faces)
            prog(14 if not REAL_FACES else 11)
            from PIL import Image
            img = Image.open(io.BytesIO(png))
            if title:
                img = add_title(img, title)
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            out = os.path.join(OUTPUT_DIR, f"thumb_{tid}_{i}.jpg")
            img.convert("RGB").save(out, quality=92)
            key = storage.put_output(out)
            log(f"poster {i}: {model}, {len(faces)} face crop(s)")
            return i, key, model

        results, gpu_down = {}, []
        with ThreadPoolExecutor(3) as ex:
            futs = [ex.submit(one, x) for x in enumerate(plan["concepts"][:3], 1)]
            for f in futs:
                try:
                    i, key, model = f.result()
                    results[i] = {"key": key, "model": model}
                    made.append(key)
                except Exception as exc:   # noqa: BLE001  one failed poster must not lose the others
                    if isinstance(exc, GpuUnavailable):
                        gpu_down.append(exc)
                    log(f"a poster failed: {str(exc)[:200]}")
        if not results:
            if gpu_down:
                raise gpu_down[0]
            raise RuntimeError("no poster could be drawn")
        files = [results[i] for i in sorted(results)]
        _set(tid, status="done", stage="Done", finished_at=utcnow(),
             data={"progress": 100, "files": files, "seconds": round(time.time() - t0, 1), "log": lines[-80:], "usage": usage.snapshot(tid)})
    except Exception as exc:   # noqa: BLE001
        log(f"failed: {exc}")
        _refund(tid)
        _set(tid, status="error", stage="Failed", error=str(exc)[:2000], finished_at=utcnow(),
             data={"unavailable": isinstance(exc, GpuUnavailable), "log": lines[-80:], "usage": usage.snapshot(tid), "seconds": round(time.time() - t0, 1)})
    finally:
        usage.forget(tid)
        shutil.rmtree(work, ignore_errors=True)
        try:
            os.remove(video)
        except OSError:
            pass


def cleanup_orphans():
    """At startup: requests left running by the previous process are failed and refunded (the thread died with it)."""
    with Session() as s:
        ids = [t.id for t in s.execute(select(Thumbnail).where(Thumbnail.status.in_(("queued", "running")))).scalars()]
    for tid in ids:
        _refund(tid)
        _set(tid, status="error", stage="Failed", error="the server restarted", finished_at=utcnow())


# ---------- API ----------

def _view(t: Thumbnail) -> dict:
    from main import _file_url
    d = t.data or {}
    files = []
    for f in d.get("files") or []:
        if storage.output_exists(f["key"]):
            files.append({"url": _file_url(f["key"], False), "download_url": _file_url(f["key"], True)})
    return {"id": t.id, "status": t.status, "stage": t.stage, "progress": 100 if t.status == "done" else (d.get("progress") or 0), "title": d.get("title"), "caption": t.caption, "auto_caption": t.auto_caption, "prompt": d.get("prompt") or "",
            "files": files, "error": (UNAVAILABLE if d.get("unavailable") else FAILED) if t.status == "error" else None,
            "credits": round(((t.charged_seconds or 0) + (t.credit_seconds or 0)) / 60, 2),
            "created_at": t.created_at.isoformat() if t.created_at else None}


@router.get("/api/thumbnails")
def list_mine(user: User = Depends(auth.current_user)):
    with Session() as s:
        rows = s.execute(select(Thumbnail).where(Thumbnail.user_id == user.id).order_by(Thumbnail.created_at.desc()).limit(40)).scalars().all()
        return {"credits": credits_per_request(plans.plan_of(user)), "max_minutes": MAX_SECONDS / 60, "items": [_view(t) for t in rows]}


@router.get("/api/thumbnails/{tid}")
def get_one(tid: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        t = s.get(Thumbnail, tid)
        if t is None or t.user_id != user.id:
            raise HTTPException(status_code=404, detail="Not found.")
        return _view(t)


@router.post("/api/thumbnails")
def create(video: UploadFile = File(...), caption: str = Form(""), auto_caption: bool = Form(True), prompt: str = Form(""),
           user: User = Depends(auth.current_user)):
    if S.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
    if S.upload_pause():
        raise HTTPException(status_code=503, detail=S.UPLOAD_PAUSED)
    if not can_draw():
        raise HTTPException(status_code=503, detail=UNAVAILABLE)
    wish = " ".join((prompt or "").split())[:300]
    with Session() as s:
        busy = s.execute(select(Thumbnail).where(Thumbnail.user_id == user.id, Thumbnail.status.in_(("queued", "running")))).scalars().first()
    if busy is not None:
        raise HTTPException(status_code=429, detail="Your thumbnails are still being made. Please wait for them to finish.")
    tid = uuid.uuid4().hex[:12]
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    path = os.path.join(UPLOAD_DIR, f"thumbsrc_{tid}{Path(video.filename or 'v.mp4').suffix[:8] or '.mp4'}")
    size = 0
    try:
        with open(path, "wb") as f:
            while chunk := video.file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(status_code=413, detail=f"Files can be at most {MAX_UPLOAD_MB} MB.")
                f.write(chunk)
        seconds = _duration(path)
        if seconds <= 0:
            raise HTTPException(status_code=400, detail="This video file could not be read. Please try another file.")
        if seconds > MAX_SECONDS + 5:
            raise HTTPException(status_code=400, detail=TOO_LONG)
        with admission_session() as s:
            u = s.get(User, user.id)
            cost = credits_per_request(plans.plan_of(u)) * 60.0   # credit-seconds
            daily, monthly = plans.allowance_minutes(u)
            free = max(0.0, min(daily * 60 - used_seconds_today(s, user.id), monthly * 60 - used_seconds_month(s, user.id)))
            credit_part = max(0.0, cost - free)
            if credit_part > 0:
                taken = s.execute(update(User).where(User.id == user.id, User.credit_seconds >= credit_part - 1e-6)
                                  .values(**plan_credits.take_values(credit_part))).rowcount
                if not taken:
                    raise HTTPException(status_code=402, detail=NOT_ENOUGH)
            s.add(Thumbnail(id=tid, user_id=user.id, status="queued", stage="Queued", caption=caption.strip()[:200],
                            auto_caption=bool(auto_caption), data={"prompt": wish}, charged_seconds=cost - credit_part, credit_seconds=credit_part))
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    _pool.submit(run, tid, path, caption, bool(auto_caption), wish)
    with Session() as s:
        return _view(s.get(Thumbnail, tid))
