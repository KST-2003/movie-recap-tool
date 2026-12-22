"""Offline checks for the 2026-12-21 failure (job 223ce923bba6): a 65 s video with silence at its very end was cut into a 0.4 s last
piece, Gemini answered "media empty, corrupted, or malformed", and the retries used up a Free user's own key.
Run: venv/bin/python test_tail_chunk.py"""
import os
os.environ["GEMINI_TEXT_MODELS"] = "m1,m2,m3"
os.environ.setdefault("GEMINI_DUB_CHUNK_SECONDS", "50")
import gemini_dub as gd
import text_models as tm

fails = 0
def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1

tm._sleep = lambda s: None
class GErr(Exception): pass
GErr.__module__ = "google.genai.errors"
MEDIA = GErr("400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Unable to process input: the file or media data is empty, corrupted, or malformed.'}}")
C = gd.CHUNK_SECONDS

# 1. chunk planner: never a short last piece
def plan(total, silences):
    gd._silence_midpoints = lambda path: silences
    return gd._plan_chunks("x.mp3", total)

p = plan(65.37, [65.0])
ok(p[-1][1] - p[-1][0] >= C * 0.3 and p[-1][1] == 65.37, f"silence 0.4 s before the end is not a cut ({p})")
p = plan(65.37, [48.0, 65.0])
ok(p == [(0.0, 48.0), (48.0, 65.37)], f"a silence near the target is still used ({p})")
for total in (66, 70, 100, 140, 200, 333.3, 600):
    for sil in ([], [total - 0.3], [total - 5, total - 1], [i * 7.0 for i in range(1, int(total / 7))]):
        p = plan(total, sil)
        short = [b - a for a, b in p if b - a < C * 0.3]
        ok(not short and p[0][0] == 0 and p[-1][1] == total and all(p[i][1] == p[i + 1][0] for i in range(len(p) - 1)),
           f"{total}s, {len(sil)} silences: no piece under {C * 0.3:g}s, pieces join ({[round(b - a, 1) for a, b in p]})")
p = plan(30, [29.9])
ok(p == [(0.0, 30)], "a short video is one piece")

# 2. an unreadable input is not retried on every model
tm._cool.clear(); calls = []
def bad(model, thinking):
    calls.append(model); raise MEDIA
try:
    tm.generate(bad, label="t"); ok(False, "media error raises")
except tm.BadMedia:
    ok(calls == ["m1"], f"media error: ONE request, no other model / round ({calls})")
ok(tm.kind(MEDIA) == "media", "kind = media")
ok(tm.kind(GErr("400 INVALID_ARGUMENT something")) == "other", "other 400s still go to the next model")
ok(not tm._cooling("m1"), "the model is not put aside for an unreadable input")

# 3. a tiny unreadable piece is left out, a long one fails the video at once
def piece_raises(*a, **k):
    raise tm.BadMedia("t: unreadable")
gd._dub_piece = piece_raises
gd._duration = lambda path: 0.37
skipped = []
r = gd._dub_chunk("tail.mp3", 65.0, "Burmese", 3, skipped=skipped)
ok(r == (None, []) and skipped == [], f"0.4 s unreadable piece left out quietly ({r})")
gd._duration = lambda path: 40.0
try:
    gd._dub_chunk("long.mp3", 0.0, "Burmese", 3, skipped=[]); ok(False, "long unreadable piece fails")
except RuntimeError as exc:
    ok("could not read the audio" in str(exc), f"long unreadable piece fails at once ({exc})")

print("ALL OK" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
