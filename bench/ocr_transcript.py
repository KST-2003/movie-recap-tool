"""Benchmark: read burned-in subtitles as a timed transcript (no network, no paid call).

1. subtitle_detect.detect_text_regions finds the subtitle band (existing code).
2. ffmpeg crops only that band at FPS frames per second (small images, fast).
3. RapidOCR (detection + recognition) reads each band image.
4. Consecutive reads that are the same line (similarity >= SAME) are merged; start = first frame, end = last frame + 1/FPS.

Run from backend/ with its venv:  python -I ../bench/ocr_transcript.py <video> <out.json> [fps]
"""
import difflib
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import numpy as np  # noqa: E402

import subtitle_detect  # noqa: E402
from common import display_size, media_duration  # noqa: E402

SAME = 0.6
REC_ONLY = os.getenv("OCR_REC_ONLY", "1") == "1"
MIN_SCORE = float(os.getenv("OCR_MIN_SCORE", "0.8"))


def band_frames(path, rect, fps, W, H):
    x0, y0, x1, y1 = rect
    pad = 0.01
    x = int(max(0, x0 - 0.05) * W)
    w = int(min(1, x1 + 0.05) * W) - x
    y = int(max(0, y0 - pad) * H)
    h = int(min(1, y1 + pad) * H) - y
    w -= w % 2
    h -= h % 2
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps={fps},crop={w}:{h}:{x}:{y}",
                             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    size = w * h * 3
    i = 0
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        yield i / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        i += 1
    proc.wait()


def main():
    video, out = sys.argv[1], sys.argv[2]
    fps = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    dur = media_duration(video)
    W, H = display_size(video)
    t0 = time.time()
    regions = subtitle_detect.detect_text_regions(video, dur)
    t_detect = time.time() - t0
    rect = regions.get("subtitle")
    if not rect:
        print("no subtitle band found", regions)
        return
    ocr = subtitle_detect._engine()
    t1 = time.time()
    reads, frames, ocr_calls, prev, prev_text = [], 0, 0, None, ""
    gate = os.getenv("OCR_GATE", "1") == "1"   # skip OCR when the band looks the same as the last read frame
    for t, img in band_frames(video, rect, fps, W, H):
        frames += 1
        small = img[::4, ::4].mean(axis=2)
        if gate and prev is not None and np.abs(small - prev).mean() < float(os.getenv("OCR_DIFF", "6")):
            reads.append((t, prev_text))
            continue
        prev = small
        ocr_calls += 1
        if REC_ONLY:   # the band is one known strip: skip text detection (~20x faster), keep confident reads only
            res, _ = ocr(img, use_det=False, use_cls=False)
            text = "".join(r[0] for r in (res or []) if r[1] >= MIN_SCORE)
        else:
            res, _ = ocr(img)
            text = "".join(r[1] for r in (res or []) if r[2] >= 0.5)
        text = text.strip(" ，,。.、·-_|").strip()
        prev_text = text
        reads.append((t, text))
    t_ocr = time.time() - t1
    segs = []
    for t, text in reads:
        if not text:
            if segs and segs[-1].get("open"):
                segs[-1]["open"] = False
            continue
        last = segs[-1] if segs else None
        if last and last.get("open") and difflib.SequenceMatcher(None, last["text"], text).ratio() >= SAME:
            last["end"] = t + 1 / fps
            last["reads"].append(text)
        else:
            if last:
                last["open"] = False
            segs.append({"start": t, "end": t + 1 / fps, "text": text, "reads": [text], "open": True})
    for s in segs:   # keep the most common read of each line (OCR flickers between frames)
        s["text"] = max(set(s["reads"]), key=s["reads"].count)
        s.pop("open")
        s.pop("reads")
    result = {"video": os.path.basename(video), "duration": dur, "fps": fps, "band": rect, "frames": frames, "ocr_calls": ocr_calls, "rec_only": REC_ONLY,
              "detect_s": round(t_detect, 2), "ocr_s": round(t_ocr, 2), "x_realtime": round(dur / (t_detect + t_ocr), 1),
              "lines": len(segs), "segments": segs}
    with open(out, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in result.items() if k != "segments"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
