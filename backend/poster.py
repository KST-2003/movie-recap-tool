"""Real-face posters (owner, 2026-12-04: "the faces must be the same as in the movie").
Image models redraw faces as other people, so the people are NOT drawn: we cut the real actors out of the video frames and lay them over a
background the image model drew without people, in the samples' layout (one big face on top, characters in the middle, glow, dark bottom for
the title). Faces: OpenCV YuNet (thumbnails.detect_faces). Cut-out: MODNet portrait matting (Apache-2.0, 25 MB ONNX, CPU, ~0.3 s a crop)."""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

MODNET = Path(__file__).with_name("face_model") / "modnet.onnx"
W, H = 1080, 1920
_sess = None
_lock = threading.RLock()


def available() -> bool:
    return MODNET.exists()


def _session():
    global _sess
    with _lock:
        if _sess is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = 2
            _sess = ort.InferenceSession(str(MODNET), o, providers=["CPUExecutionProvider"])
    return _sess


def cutout(img: Image.Image) -> Image.Image:
    """RGBA: the person(s) of the picture kept, the background transparent."""
    img = img.convert("RGB")
    w, h = img.size
    k = 512 / min(w, h)
    rw, rh = max(32, int(round(w * k / 32)) * 32), max(32, int(round(h * k / 32)) * 32)
    x = (np.asarray(img.resize((rw, rh), Image.BILINEAR), dtype=np.float32) - 127.5) / 127.5
    x = x.transpose(2, 0, 1)[None]
    with _lock:
        matte = _session().run(None, {"input": x})[0][0, 0]
    a = Image.fromarray((np.clip(matte, 0, 1) * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)
    out = img.copy()
    out.putalpha(a)
    return out


def _text_boxes(img: Image.Image) -> list[tuple[int, int, int, int]]:
    """Burned-in text (subtitles in ANY script, channel watermarks): (left, top, right, bottom) boxes. Detection only: the reading step
    knows Chinese / English and silently dropped Burmese subtitle lines it could not read (seen on a real poster, 2026-12-04)."""
    try:
        import subtitle_detect
        im = img.convert("RGB")
        k = 1280 / max(im.size)
        k = min(k, 2.0)   # small crops are enlarged (small subtitle text), big frames shrunk
        if abs(k - 1) > 0.05:
            im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))))
        det = subtitle_detect._engine()(np.asarray(im)[:, :, ::-1], use_det=True, use_cls=False, use_rec=False)[0]
        out = []
        for box in det or []:
            xs, ys = [p[0] / k for p in box], [p[1] / k for p in box]
            out.append((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))))
        return out
    except Exception:   # noqa: BLE001
        return []


def _remove_marks(img: Image.Image, boxes) -> Image.Image:
    """Paint small text (a channel name over a face, a corner badge) away with OpenCV inpainting."""
    try:
        import cv2
        arr = np.asarray(img.convert("RGB"))[:, :, ::-1].copy()
        mask = np.zeros(arr.shape[:2], dtype=np.uint8)
        for l, t, r, b in boxes:
            pad = max(3, (b - t) // 3)
            cv2.rectangle(mask, (max(0, l - pad), max(0, t - pad)), (r + pad, b + pad), 255, -1)
        if not mask.any():
            return img
        fixed = cv2.inpaint(arr, mask, 5, cv2.INPAINT_TELEA)
        return Image.fromarray(fixed[:, :, ::-1])
    except Exception:   # noqa: BLE001
        return img


def _is_subtitle(b, width: int) -> bool:
    """A line of dialogue text (wide), not a small channel name."""
    return (b[2] - b[0]) >= width * 0.16 or (b[2] - b[0]) >= 3.5 * (b[3] - b[1]) and (b[2] - b[0]) >= width * 0.1


def prepare(frame: Image.Image, face, kind: str) -> Image.Image | None:
    """One graded cut-out person (RGBA), or None when the movie's subtitle would still be in it (the caller then uses another frame:
    subtitles are never blurred or kept, owner 2026-12-04)."""
    img = _region(frame, face, kind)
    if any(_is_subtitle(b, img.width) for b in _text_boxes(img)):
        return None
    return _grade(cutout(img))


def _region(frame: Image.Image, face, kind: str) -> Image.Image:
    img = _crop(frame, face, kind)
    boxes = _text_boxes(img)
    below = int((face[1] - _crop_top(frame, face, kind)) + face[3])
    tops = [t for _l, t, _r, _b in boxes if t > below]   # text under the faces = the video's own subtitle: end the cut above it
    if tops and min(tops) > img.height * 0.35:
        img = img.crop((0, 0, img.width, max(1, min(tops) - 6)))
    # watermarks left inside the cut: never paint over a face (inpainting smudges it), only text elsewhere
    ox, oy = _crop_left(frame, face, kind), _crop_top(frame, face, kind)
    faces = [(face[0] - ox, face[1] - oy, face[0] - ox + face[2], face[1] - oy + face[3])]
    def on_face(b):
        return any(b[0] < f[2] and b[2] > f[0] and b[1] < f[3] + (f[3] - f[1]) * 0.3 and b[3] > f[1] - (f[3] - f[1]) * 0.3 for f in faces)
    return _remove_marks(img, [b for b in boxes if b[3] < img.height and not on_face(b) and not _is_subtitle(b, img.width)])


def _crop_left(frame: Image.Image, face, kind: str) -> int:
    fx, fw = face[0], face[2]
    if kind == "group":
        return int(max(0, fx - 0.9 * face[4]))
    return int(max(0, fx - (0.75 if kind == "head" else 1.4) * fw))


def similar(a: Image.Image, b: Image.Image) -> bool:
    """Two frames of nearly the same shot (one would show the same people twice)."""
    x = np.asarray(a.convert("L").resize((32, 32)), dtype=np.float32)
    y = np.asarray(b.convert("L").resize((32, 32)), dtype=np.float32)
    return float(np.abs(x - y).mean()) < 18


def _crop_top(frame: Image.Image, face, kind: str) -> int:
    fy, fh = face[1], face[3]
    one = face[4] if kind == "group" else fh
    return int(max(0, fy - (0.7 * one if kind != "head" else 0.75 * fh)))


def _crop(frame: Image.Image, face, kind: str) -> Image.Image:
    fx, fy, fw, fh = face[:4]
    if kind == "group":   # several faces: their box + a body's width around it
        one = face[4]
        return frame.crop((int(max(0, fx - 0.9 * one)), int(max(0, fy - 0.7 * one)), int(min(frame.width, fx + fw + 0.9 * one)),
                           int(min(frame.height, fy + fh + 2.4 * one))))
    if kind == "head":   # hair to shoulders, square-ish
        l, t, r, b = fx - 0.75 * fw, fy - 0.75 * fh, fx + 1.75 * fw, fy + 1.9 * fh
    else:                # upper body
        l, t, r, b = fx - 1.4 * fw, fy - 0.7 * fh, fx + 2.4 * fw, fy + 3.1 * fh   # stops above the usual subtitle line
    return frame.crop((int(max(0, l)), int(max(0, t)), int(min(frame.width, r)), int(min(frame.height, b))))


def _feather(img: Image.Image, edge: float = 0.1) -> Image.Image:
    """Soft fade at all four crop edges, so a person (or a background the cut-out kept) never shows a straight line."""
    a = np.asarray(img.getchannel("A"), dtype=np.float32)
    h, w = a.shape
    ex, ey = max(1, int(w * edge)), max(1, int(h * edge))
    rx = np.ones(w, dtype=np.float32)
    rx[:ex], rx[-ex:] = np.linspace(0, 1, ex) ** 1.5, np.linspace(1, 0, ex) ** 1.5
    ry = np.ones(h, dtype=np.float32)
    ry[:ey], ry[-ey:] = np.linspace(0, 1, ey) ** 1.5, np.linspace(1, 0, ey) ** 1.5
    img = img.copy()
    img.putalpha(Image.fromarray((a * rx[None, :] * ry[:, None]).astype(np.uint8)))
    return img


def group_faces(faces: list[tuple]) -> tuple:
    """Two or more faces of ONE frame become one box around them (one cut-out, not the same frame twice)."""
    x0 = min(f[0] for f in faces); y0 = min(f[1] for f in faces)
    x1 = max(f[0] + f[2] for f in faces); y1 = max(f[1] + f[3] for f in faces)
    fw = max(f[2] for f in faces)
    return (x0, y0, x1 - x0, max(y1 - y0, max(f[3] for f in faces)), fw, "group")


def _grade(img: Image.Image) -> Image.Image:
    a = img.getchannel("A")
    rgb = ImageEnhance.Contrast(ImageEnhance.Color(img.convert("RGB")).enhance(1.12)).enhance(1.08)
    rgb.putalpha(a)
    return rgb


def _fade_bottom(img: Image.Image, start: float) -> Image.Image:
    """Let the lower part of a cut-out melt into the background (no hard edge where the crop ends)."""
    a = np.asarray(img.getchannel("A"), dtype=np.float32)
    h = a.shape[0]
    ramp = np.ones(h, dtype=np.float32)
    s = int(h * start)
    ramp[s:] = np.linspace(1, 0, h - s) if h > s else 1
    img = img.copy()
    img.putalpha(Image.fromarray((a * ramp[:, None]).astype(np.uint8)))
    return img


def _fit(img: Image.Image, width: int | None = None, height: int | None = None) -> Image.Image:
    k = (width / img.width) if width else (height / img.height)
    return img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)


def _paste_glow(canvas: Image.Image, cut: Image.Image, x: int, y: int, colour=(255, 140, 40), strength=0.85):
    glow = cut.getchannel("A").filter(ImageFilter.GaussianBlur(max(6, cut.width // 30)))
    layer = Image.new("RGBA", cut.size, colour + (0,))
    layer.putalpha(glow.point(lambda v: int(v * strength)))
    canvas.alpha_composite(layer, (x, y))
    canvas.alpha_composite(cut, (x, y))


def compose(background: Image.Image, head: Image.Image, bodies: list[Image.Image]) -> Image.Image:
    """background: the drawn scene (no people). head: prepare(..., "head") for the big face on top. bodies: up to 2 prepare(...) cut-outs for
    the middle. Returns a 1080x1920 RGB poster; the bottom ~18 % is darkened for the title (thumbnails.add_title)."""
    bg = background.convert("RGB")
    k = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * k + 0.5), int(bg.height * k + 0.5)), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    canvas = bg.convert("RGBA")

    # 1. the big face on top, melting into the scene
    head = _feather(head, 0.12)
    head = _fade_bottom(_fit(head, width=int(W * 0.86)), 0.62)
    if head.height > int(H * 0.52):
        head = _fade_bottom(_fit(head, height=int(H * 0.52)), 0.62)
    canvas.alpha_composite(head, ((W - head.width) // 2, 0))

    # 2. the characters in the middle, with a warm rim glow (the samples' look)
    bodies = [_fade_bottom(_feather(b), 0.72) for b in bodies[:2]]
    if len(bodies) == 1:
        b = _fit(bodies[0], height=int(H * 0.46))
        if b.width > W * 0.8:
            b = _fit(b, width=int(W * 0.8))
        _paste_glow(canvas, b, (W - b.width) // 2, int(H * 0.82) - b.height)
    elif len(bodies) == 2:
        cols = [(255, 140, 40), (90, 160, 255)]
        for i, b in enumerate(bodies):
            b = _fit(b, height=int(H * 0.44))
            if b.width > W * 0.58:
                b = _fit(b, width=int(W * 0.58))
            x = int(W * 0.02) if i == 0 else W - b.width - int(W * 0.02)
            _paste_glow(canvas, b, x, int(H * 0.83) - b.height, cols[i])

    # 3. dark bottom for the title
    shade = np.zeros((H, W), dtype=np.float32)
    s = int(H * 0.7)
    shade[s:] = np.linspace(0, 0.92, H - s)[:, None]
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dark.putalpha(Image.fromarray((shade * 255).astype(np.uint8)))
    canvas.alpha_composite(dark)
    return canvas.convert("RGB")
