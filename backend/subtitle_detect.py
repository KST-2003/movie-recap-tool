"""Find burned-in subtitles and static text watermarks so only those regions get blurred.

Text *detection* is language-agnostic, so this works for Chinese, Thai, Burmese and English alike.
Subtitles are text that sits at one vertical position but changes between frames; watermarks are
text that stays put and does not change.
"""
import os
from concurrent.futures import ThreadPoolExecutor
import time

import cv2

_ocr = None
EARLY_STOP = 6   # frames to read before giving up when none of them contains any text


def _engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def _sample_frames(path: str, count: int):
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frames = []
    for i in range(count):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int((i + 0.5) * total / count))
        ok, frame = cap.read()
        if ok:
            frames.append(frame)
    cap.release()
    return frames


class _Frames:
    """`count` frames spread over the video, read ONE AT A TIME when asked (a video without any text only ever needs 6 of them).
    Fast way: ffmpeg decodes just the KEYFRAME at that time (`-skip_frame nokey`) and scales it to `width` (a 4K keyframe ~0.3 s;
    decoding a whole group of pictures was ~3 s per frame on a small server). If the keyframes are too far apart (the first
    pictures come out identical), it switches to the exact but slower OpenCV reader."""

    def __init__(self, path: str, duration: float, count: int, width: int = 960):
        self.path, self.duration, self.count, self.width = path, duration, count, width
        self.fast, self.seen, self.cap, self.cache = True, set(), None, {}

    def _fast(self, i: int):
        import hashlib
        import subprocess
        import numpy as np
        t = (i + 0.5) * self.duration / self.count
        raw = subprocess.run(["ffmpeg", "-v", "error", "-skip_frame", "nokey", "-ss", f"{t:.3f}", "-i", self.path, "-frames:v", "1", "-an",
                              "-vf", f"scale='if(gt(iw,ih),{self.width},-2)':'if(gt(iw,ih),-2,{self.width})'", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"],
                             capture_output=True, timeout=60).stdout
        if not raw:
            return None
        self.seen.add(hashlib.md5(raw).hexdigest())
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

    def _exact(self, i: int):
        if self.cap is None:
            self.cap = cv2.VideoCapture(self.path)
        total = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, int((i + 0.5) * total / self.count))
        ok, frame = self.cap.read()
        return frame if ok else None

    def prepare(self, order: list):
        """Read the first 3 spread-out frames; if they are all the same picture the keyframes are too far apart: use the exact reader instead."""
        for i in order[:3]:
            self.get(i)
        if self.fast and len(self.seen) <= 1:   # none or all the same picture
            self.fast, self.cache = False, {}

    def get(self, i: int):
        if i in self.cache:
            return self.cache[i]
        frame = None
        if self.fast:
            try:
                frame = self._fast(i)
            except Exception:
                self.fast = False
        if frame is None:   # no keyframe found at that time (or the exact reader is on)
            frame = self._exact(i)
        self.cache[i] = frame
        return frame

    def close(self):
        if self.cap is not None:
            self.cap.release()


def _norm(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


def _recurring(boxes) -> bool:
    """True when text showed up in >= 2 different frames at about the same height (a subtitle line or a watermark does; a street sign or a
    random bit of text in one scene does not)."""
    bins: dict = {}
    for b in boxes:
        bins.setdefault(int(((b[2] + b[4]) / 2) / 0.05), set()).add(b[0])
    return any(len(frames) >= 2 for frames in bins.values())


UNREAD_MAX_H = 0.12    # an unreadable box (Burmese, Thai...) counts only when it is shaped like one subtitle line:
UNREAD_MIN_W = 0.15    # at most this tall, at least this wide (fractions of the frame) ...
UNREAD_MIN_RATIO = 4   # ... and at least this many times wider than tall


def _read_boxes(img, min_conf: float):
    """Text boxes of one picture: [(x0, y0, x1, y1, text, conf)] in fractions. The detector finds text of ANY script; the reader
    only knows Chinese / English, so a Burmese subtitle (owner 2026-12-15: users bring dramas with Burmese subtitles) comes back
    unreadable and used to be dropped, leaving it unblurred under our captions. Such a box is now kept with text None when it has
    the shape of a subtitle line; it can make a subtitle band, never a watermark (that needs the same text each time)."""
    eng = _engine()
    dets, _ = eng(img, use_det=True, use_cls=False, use_rec=False)
    h, w = img.shape[:2]
    out = []
    for pts in dets or []:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        bx0, by0, bx1, by1 = max(0, int(min(xs))), max(0, int(min(ys))), min(w, int(max(xs)) + 1), min(h, int(max(ys)) + 1)
        if bx1 - bx0 < 4 or by1 - by0 < 4:
            continue
        rec, _ = eng(img[by0:by1, bx0:bx1], use_det=False, use_cls=False, use_rec=True)
        text, conf = (rec[0][0], float(rec[0][1])) if rec else ("", 0.0)
        fx0, fy0, fx1, fy1 = bx0 / w, by0 / h, bx1 / w, by1 / h
        if conf >= min_conf and _norm(text):
            out.append((fx0, fy0, fx1, fy1, text, conf))
        elif (fy1 - fy0 <= UNREAD_MAX_H and fx1 - fx0 >= UNREAD_MIN_W
              and (fx1 - fx0) * w >= UNREAD_MIN_RATIO * (fy1 - fy0) * h):
            out.append((fx0, fy0, fx1, fy1, None, conf))
    return out


def detect_text_regions(video_path: str, duration: float, min_conf: float = 0.45) -> dict:
    """Returns {"subtitle": rect|None, "watermarks": [rect], "texts": [str]} with rects as
    (x0, y0, x1, y1) fractions of the frame."""
    count = min(16, max(6, int(duration * 2)))
    src = _Frames(video_path, duration, count)
    t_scan = time.time()

    boxes = []  # (frame_idx, x0, y0, x1, y1, text) normalised
    order = list(range(0, count, 2)) + list(range(1, count, 2))   # evenly spread first, so a video WITHOUT any text can stop early
    done = 0
    try:
        src.prepare(order)
        for n in order:
            if done >= EARLY_STOP and not _recurring(boxes):   # 6 spread-out frames and no text that comes back at the same height: no subtitle or watermark
                break
            frame = src.get(n)
            if frame is None:
                continue
            done += 1
            scale = min(1.0, 960 / max(frame.shape[:2]))   # long side 960 px: a portrait 4K frame is ~3x fewer pixels for the OCR than 960 wide
            small = cv2.resize(frame, None, fx=scale, fy=scale) if scale < 1 else frame
            for box in _read_boxes(small, min_conf):
                boxes.append((n, *box))
    finally:
        src.close()
    print(f"  text scan: {done} frames read ({'keyframes' if src.fast else 'exact'}), {len(boxes)} text boxes, {time.time() - t_scan:.1f}s", flush=True)
    if not done:
        return {"subtitle": None, "watermarks": [], "texts": []}

    # Cluster boxes by vertical centre.
    clusters: list[list] = []
    for b in sorted(boxes, key=lambda b: b[2] + b[4]):
        cy = (b[2] + b[4]) / 2
        for c in clusters:
            if abs(c["cy"] - cy) < 0.03:
                c["boxes"].append(b)
                c["cy"] = sum((x[2] + x[4]) / 2 for x in c["boxes"]) / len(c["boxes"])
                break
        else:
            clusters.append({"cy": cy, "boxes": [b]})

    n_frames = done
    bands, watermarks, texts = [], [], []
    for c in clusters:
        bs = c["boxes"]
        seen = {b[0] for b in bs}
        distinct = {_norm(b[5]) if b[5] is not None else f"?{b[0]}" for b in bs}   # an unreadable line: different in each frame
        x0, y0 = min(b[1] for b in bs), min(b[2] for b in bs)
        x1, y1 = max(b[3] for b in bs), max(b[4] for b in bs)
        width = sorted(b[3] - b[1] for b in bs)[len(bs) // 2]
        persistent = len(seen) / n_frames
        changing = len(distinct) >= max(2, 0.4 * len(bs))
        if changing and persistent >= 0.3 and width >= 0.15:
            bands.append((x0, y0, x1, y1, sorted(b[4] - b[2] for b in bs)[len(bs) // 2], seen))  # + typical text-line height + frames it was seen in
            texts += [b[5] for b in bs if b[5] is not None]
        elif not changing and persistent >= 0.7:
            # a real watermark: the SAME short text at the SAME place, read with high confidence. Wide strips, mixed
            # texts or shaky readings are texture (branches, fabric...) and must not be blurred.
            frames_of = {t: {b[0] for b in bs if b[5] is not None and _norm(b[5]) == t} for t in distinct}
            stable = [t for t, fs in frames_of.items() if len(fs) >= 0.6 * n_frames and len(t) >= 2]
            same = sum(1 for b in bs if b[5] is not None and _norm(b[5]) in stable) / len(bs)
            conf = sum(b[6] for b in bs) / len(bs)
            if x1 - x0 <= 0.45 and y1 - y0 <= 0.12 and same >= 0.7 and conf >= 0.8:
                watermarks.append((x0, y0, x1, y1))

    # Bilingual videos stack several subtitle bands: merge bands that sit close together into one
    # block and keep the largest block as the subtitle track.
    groups: list[list] = []
    for band in sorted(bands, key=lambda r: r[1]):
        if groups and band[1] - groups[-1][-1][3] < 0.08:
            groups[-1].append(band)
        else:
            groups.append([band])
    subtitle = None
    if groups:
        best = max(groups, key=lambda g: sum((r[2] - r[0]) * (r[3] - r[1]) for r in g))
        subtitle = (min(r[0] for r in best), min(r[1] for r in best),
                    max(r[2] for r in best), max(r[3] for r in best))
        line_height = sorted(r[4] for r in best)[len(best) // 2]   # fraction of the frame height
        presence = len(set().union(*(r[5] for r in best))) / max(1, n_frames)   # share of the sampled frames that show a subtitle there
    else:
        line_height = presence = None
    return {"subtitle": subtitle, "watermarks": watermarks, "texts": texts, "line_height": line_height, "presence": presence}


def to_pixels(rect, w: int, h: int, pad_x: float = 0.03, pad_y: float = 0.012):
    """Pad a fractional rect and convert to even pixel (x, y, w, h) inside the frame."""
    x0, y0, x1, y1 = rect
    x0, x1 = max(0.0, x0 - pad_x), min(1.0, x1 + pad_x)
    y0, y1 = max(0.0, y0 - pad_y), min(1.0, y1 + pad_y)
    px, py = int(x0 * w) // 2 * 2, int(y0 * h) // 2 * 2
    pw, ph = int((x1 - x0) * w) // 2 * 2, int((y1 - y0) * h) // 2 * 2
    return px, py, max(pw, 2), max(ph, 2)


def sizes_to_pixels(sizes: dict, w: int, h: int) -> dict:
    """subtitle_scan's sizes with pixel (x, y, w, h) rects, a little padding so letter edges and outlines stay covered."""
    return {"rects": [list(to_pixels(r, w, h, 0.02, 0.01)) for r in sizes["rects"]], "spans": [list(s) for s in sizes["spans"]]}


SCAN_LAYOUTS = ((8, 3), (8, 2))   # (rows, columns) of band images per detector call; a sample counts when ANY layout sees text
SCAN_THREADS = int(os.getenv("SUBTITLE_SCAN_THREADS", "4"))


def subtitle_windows(video_path: str, duration: float, rect, step: float | None = None, stack: int = 8,
                     pad: float | None = None) -> list[tuple[float, float]] | None:
    """When is there really a subtitle in the band `rect` (fractions)? Merged (start, end) windows in SOURCE seconds, or None."""
    return subtitle_scan(video_path, duration, rect, step, stack, pad)[0]


MAX_SIZES = 3   # at most this many blur-box sizes per video (each one is an extra crop + overlay in the render)


def subtitle_scan(video_path: str, duration: float, rect, step: float | None = None, stack: int = 8,
                  pad: float | None = None):
    """When is there really a subtitle in the band `rect` (fractions), and how big is it then?
    Returns (windows, sizes): windows = merged (start, end) in SOURCE seconds, or None when the scan could not run (the caller
    then blurs the band the whole time); sizes = {"rects": [(x0, y0, x1, y1) fractions], "spans": [(start, end, k)]} = the
    blur box that fits the subtitle on screen at that time (owner 2026-12-12: a 2-line subtitle got the 3-line box of the
    biggest one in the video), or None. Times outside every span keep the whole band.
    Samples the band only (ffmpeg crop, `1/step` fps), stacks `stack` band images into one picture and runs the text
    detector (no recognition) once per picture: ~0.04 s per sampled frame instead of 0.25 s."""
    import subprocess
    import numpy as np
    try:
        from common import display_size
        W, H = display_size(video_path)   # as shown (rotation applied): the crop below works on the rotated picture
        step = step or max(0.5, duration / 700.0)          # <= ~700 samples however long the video is
        pad = step * 0.75 if pad is None else pad
        x0, y0, x1, y1 = rect
        x0, x1 = max(0.0, x0 - 0.03), min(1.0, x1 + 0.03)
        y0, y1 = max(0.0, y0 - 0.012), min(1.0, y1 + 0.012)
        cw, ch = max(int((x1 - x0) * W) // 2 * 2, 16), max(int((y1 - y0) * H) // 2 * 2, 16)
        cap_w = 640                                              # keep the detector input small
        out_w = min(cw, cap_w) // 2 * 2
        out_h = max(int(ch * out_w / cw) // 2 * 2, 16)
        cmd = ["ffmpeg", "-loglevel", "error", "-i", video_path, "-an", "-vf",
               f"fps=1/{step:.4f},crop={cw}:{ch}:{int(x0 * W)}:{int(y0 * H)},scale={out_w}:{out_h}",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        raw = subprocess.run(cmd, capture_output=True, timeout=max(120, duration * 0.5)).stdout
        n = len(raw) // (out_w * out_h * 3)
        if n == 0:
            return None, None
        frames = np.frombuffer(raw[: n * out_w * out_h * 3], np.uint8).reshape(n, out_h, out_w, 3)
    except Exception as exc:
        print(f"  subtitle window scan failed ({exc})", flush=True)
        return None, None

    # Text detection on the samples. The band images are tiled into GRIDS (several columns), not one narrow column: the
    # detector enlarges a narrow picture ~3x before looking at it, which made one call cost 0.8 s (70 s for a 10-minute film,
    # measured on the server 2026-11-13). A 3-column grid is ~10x cheaper. A marginal subtitle can be missed in one layout
    # and found in another, so the scan runs TWO layouts and a sample counts when either sees text (a missed subtitle shows
    # through the blur; a little extra blur does not hurt). Checked by eye on a real film's disputed samples: the old single
    # column found 13 of 23 real subtitles with 13 false alarms, the two grids 21 of 23 with none, in 17 s instead of 70 s.
    gap = 16
    present = [False] * n
    ext = [None] * n   # per sample: (x0, y0, x1, y1) of the text found, in pixels of one band image
    eng = _engine()

    def scan(rows: int, cols: int):
        per = rows * cols

        def one(s0: int):
            group = frames[s0: s0 + per]
            canvas = np.zeros((rows * out_h + (rows - 1) * gap, cols * out_w + (cols - 1) * gap, 3), np.uint8)
            for k, fr in enumerate(group):
                r, q = k % rows, k // rows
                canvas[r * (out_h + gap): r * (out_h + gap) + out_h, q * (out_w + gap): q * (out_w + gap) + out_w] = fr
            res, _ = eng(canvas, use_det=True, use_cls=False, use_rec=False)
            hit = []
            for pts in res or []:
                ys, xs = [p[1] for p in pts], [p[0] for p in pts]
                if max(ys) - min(ys) < out_h * 0.2:
                    continue
                r = int(((max(ys) + min(ys)) / 2) // (out_h + gap))
                q = int(((max(xs) + min(xs)) / 2) // (out_w + gap))
                k = q * rows + r
                if 0 <= r < rows and 0 <= q < cols and k < len(group):
                    ox, oy = q * (out_w + gap), r * (out_h + gap)
                    hit.append((s0 + k, (max(0, min(xs) - ox), max(0, min(ys) - oy), min(out_w, max(xs) - ox), min(out_h, max(ys) - oy))))
            return hit

        with ThreadPoolExecutor(max_workers=SCAN_THREADS) as pool:   # the detector runs outside the GIL; same result as one thread
            for hit in pool.map(one, range(0, n, per)):
                for i, e in hit:
                    present[i] = True
                    ext[i] = e if ext[i] is None else (min(ext[i][0], e[0]), min(ext[i][1], e[1]), max(ext[i][2], e[2]), max(ext[i][3], e[3]))

    try:
        for rows, cols in SCAN_LAYOUTS:
            scan(rows, cols)
    except Exception as exc:
        print(f"  subtitle window scan failed ({exc})", flush=True)
        return None, None
    wins: list[list[float]] = []
    for i, ok in enumerate(present):
        if not ok:
            continue
        a, b = max(0.0, i * step - pad), min(duration, i * step + pad)
        if wins and a <= wins[-1][1] + step * 0.5:
            wins[-1][1] = b
        else:
            wins.append([a, b])
    sizes = None
    try:
        frac = [None if e is None else (x0 + e[0] / out_w * (x1 - x0), y0 + e[1] / out_h * (y1 - y0),
                                        x0 + e[2] / out_w * (x1 - x0), y0 + e[3] / out_h * (y1 - y0)) for e in ext]
        sizes = _size_spans(frac, step, pad, duration)
    except Exception as exc:   # sizes are a nicety: without them the whole band is blurred, as before
        print(f"  subtitle size scan failed ({exc})", flush=True)
    return [(round(a, 2), round(b, 2)) for a, b in wins], sizes


def _area(r) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _contains(a, b) -> bool:
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


def _size_spans(frac: list, step: float, pad: float, duration: float):
    """Group the per-sample text boxes into <= MAX_SIZES box sizes (each the union of its members) and say which size is on
    screen when. Two neighbouring samples' time ranges overlap; there the bigger box is used (or the whole band when neither
    box holds the other), so a change of subtitle between two samples never shows text outside the box."""
    q = lambda v: round(v * 100) / 100
    count: dict = {}
    for f in frac:
        if f is not None:
            b = (q(f[0]), q(f[1]), q(f[2]), q(f[3]))
            count[b] = count.get(b, 0) + 1
    groups = [[b] for b in count]
    rects = list(count)
    n = [count[b] for b in rects]
    while len(rects) > 1:
        # merge the two sizes that cost the least extra blur (extra area x time on screen): a size seen for a moment joins
        # its neighbour first; stop when few sizes are left and every merge would blur a lot of picture for nothing
        best = None
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                u = _union(rects[i], rects[j])
                extra = (_area(u) - _area(rects[i])) * n[i] + (_area(u) - _area(rects[j])) * n[j]
                rel = 1 - min(_area(rects[i]), _area(rects[j])) / max(_area(u), 1e-9)   # extra blur the smaller one would get
                if best is None or extra < best[0]:
                    best = (extra, rel, i, j, u)
        extra, rel, i, j, u = best
        if len(rects) <= MAX_SIZES and rel > 0.2:
            break
        rects[i], groups[i], n[i] = u, groups[i] + groups[j], n[i] + n[j]
        del rects[j], groups[j], n[j]
    if not rects:
        return None
    of = {b: k for k, g in enumerate(groups) for b in g}
    cls = [None if f is None else of[(q(f[0]), q(f[1]), q(f[2]), q(f[3]))] for f in frac]

    spans: list[list] = []   # [a, b, k]; k = -1: the whole band
    for i, k in enumerate(cls):
        if k is None:
            continue
        a, b = max(0.0, i * step - pad), min(duration, i * step + pad)
        if spans and a < spans[-1][1]:   # overlap with the sample before
            pa, pb, pk = spans[-1]
            if pk == k:
                spans[-1][1] = b
                continue
            if pk >= 0 and _contains(rects[pk], rects[k]):
                big = pk
            elif pk >= 0 and _contains(rects[k], rects[pk]):
                big = k
            else:
                big = -1
            spans[-1][1] = a
            spans.append([a, pb, big])
            a = pb
        spans.append([a, b, k])
    merged: list[list] = []
    for a, b, k in spans:
        if b - a < 1e-6:
            continue
        if merged and merged[-1][2] == k and a <= merged[-1][1] + 1e-6:
            merged[-1][1] = b
        else:
            merged.append([a, b, k])
    used = sorted({k for _, _, k in merged if k >= 0})
    if not used:
        return None
    ren = {k: n for n, k in enumerate(used)}
    return {"rects": [tuple(round(v, 4) for v in rects[k]) for k in used],
            "spans": [(round(a, 2), round(b, 2), ren[k]) for a, b, k in merged if k >= 0]}
