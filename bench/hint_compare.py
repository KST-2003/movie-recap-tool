"""Benchmark: transcription WITH the on-screen subtitle text (subtitle_text.py) vs the saved run without it. PAID (Gemini text,
owner approved 2026-12-14 / 2026-12-15).

Runs detect_text_regions, then gemini_dub.dub(hint=...) the way the pipeline does, and compares the source text with the OCR
transcript (bench/results/ocr_r_rec2.json): character difference with / without the hint.
Run from backend/ with its venv:  python -I ../bench/hint_compare.py <video> <ocr.json> <gem_without.json> <out.json>"""
import difflib
import json
import os
import re
import sys
import time

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
import gemini_dub  # noqa: E402
import subtitle_detect  # noqa: E402
import subtitle_text  # noqa: E402
from common import media_duration  # noqa: E402

video, ocr_json, without_json, out = sys.argv[1:5]
dur = media_duration(video)
t0 = time.time()
found = subtitle_detect.detect_text_regions(video, dur)
t_detect = time.time() - t0
print("band", found["subtitle"], "readable", subtitle_text.readable(found["texts"]), f"detect {t_detect:.1f}s", flush=True)
reads = []


def hint(a, b):
    t = time.time()
    lines = subtitle_text.read_band(video, found["subtitle"], a, b)
    reads.append({"from": a, "to": b, "lines": len(lines), "s": round(time.time() - t, 2)})
    return subtitle_text.prompt_note(lines, a)


t1 = time.time()
src, segs = gemini_dub.dub(video, "my", retries=3, hint=hint)
t_dub = time.time() - t1

CLEAN = re.compile(r"[\s，,。.、·\-_|！!？?：:；;“”\"'（）()…]")


def chars(texts):
    return CLEAN.sub("", "".join(texts))


ref = chars(s["text"] for s in json.load(open(ocr_json))["segments"])
before = chars(s["source_text"] for s in json.load(open(without_json))["segments"])
after = chars(s["source_text"] for s in segs)


def diff(a, b):
    return round(100 * (1 - difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()), 2)


res = {"video": os.path.basename(video), "detect_s": round(t_detect, 1), "dub_s": round(t_dub, 1), "reads": reads,
       "diff_vs_ocr_without_hint_pct": diff(ref, before), "diff_vs_ocr_with_hint_pct": diff(ref, after),
       "lines": len(segs), "segments": segs}
with open(out, "w") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "segments"}, ensure_ascii=False))
