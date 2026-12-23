"""Nara speed rule (owner 2026-12-23): voice at most 1.15x, picture at most 0.9x slower, longer lines rewritten shorter in simple words.
Offline. Run: venv/bin/python test_nara_speed.py"""
import os
import sys
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def ok(cond, name):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)


import config  # noqa: E402
import fit_text  # noqa: E402
import pipeline  # noqa: E402

ok(config.NARA_MAX_SPEEDUP == 1.15 and config.NARA_MIN_VIDEO_SPEED == 0.9, "defaults: Nara voice 1.15x, picture 0.9x")
keep, target = pipeline.fit_stretch({"allow_voice_speedup": True, "max_voice_speedup": 1.15, "min_video_speed": 0.9})
ok(abs(keep - 1.15 / 0.9) < 1e-9, f"a Nara line up to {keep:.2f}x its scene is kept (no rewrite)")
ok(1.0 < target < keep, f"a longer Nara line is rewritten to about {target:.2f}x its scene")
ok(pipeline._plan(1.4, 1.0, 1.0, stretch=(keep, target)) == ("shorten", target), "1.4x line: shortened")
ok(pipeline._plan(1.25, 1.0, 1.0, lengthen=False, stretch=(keep, target)) is None, "1.25x line: kept (1.15x voice + 0.9x picture)")

seen = {}
fit_text._rewrite_chunk = lambda chunk, lang, simple=False: (seen.update(simple=simple), {})[1]
fit_text.rewrite_many([{"id": 1}], "my", simple=True)
ok(seen.get("simple") is True, "the simple-words flag reaches the rewrite request")
ok("simple, common words" in fit_text.SIMPLE_NOTE, "the rewrite asks for simple, common words")

import main  # noqa: E402,F401
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")).read()
ok("max_voice_speedup = min(max_voice_speedup, NARA_MAX_SPEEDUP)" in src and "min_video_speed = max(min_video_speed, NARA_MIN_VIDEO_SPEED)" in src,
   "uploads with a Nara voice get both caps")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
