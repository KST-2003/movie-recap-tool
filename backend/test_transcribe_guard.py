"""Offline: the transcription tail guard (2026-12-15).
1. A request already retrying a busy model moves to the next model as soon as ANOTHER request gave up on that model
   (live 2026-12-11: 12 parts each spent ~2 min on a busy model one after the other), but keeps retrying when every model is busy.
2. Cancel stops a running transcription within seconds, and its parts make no new requests afterwards.
Run: venv/bin/python test_transcribe_guard.py   (no network: Gemini is faked)"""
import os
import subprocess
import tempfile
import threading
import time

os.environ["GEMINI_TEXT_MODELS"] = "m1,m2,m3"
import gemini_dub  # noqa: E402
import text_models as tm  # noqa: E402

fails = 0


def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    fails += 0 if cond else 1


tm._sleep = lambda s: None


class GErr(Exception):
    pass


GErr.__module__ = "google.genai.errors"

# 1a. m1 is cooling (another part gave up on it) after our first try: we move on without our own retries
tm._cool.clear()
calls = []


def first_busy_then_others_cool(model, thinking):
    calls.append(model)
    if model == "m1":
        tm._set_cool("m1", 60)   # meanwhile a parallel part used up its tries on m1
        raise GErr("503 UNAVAILABLE high demand")
    return "ok-" + model


r, m = tm.generate(first_busy_then_others_cool)
ok(m == "m2" and calls == ["m1", "m2"], f"gives up a busy model another request already gave up on ({calls})")

# 1b. every model cooling: no early give-up, the usual retries still happen (an outage must not fail videos sooner)
tm._cool.clear()
for name in ("m1", "m2", "m3"):
    tm._set_cool(name, 60)
calls = []


def busy_until_third(model, thinking):
    calls.append(model)
    if len(calls) < 3:
        raise GErr("503 UNAVAILABLE high demand")
    return "ok-" + model


r, m = tm.generate(busy_until_third)
ok(calls == ["m1", "m1", "m2"] and m == "m2", f"all models cooling: retries as before ({calls})")
tm._cool.clear()

# 2. Cancel during transcription
tmp = tempfile.mkdtemp()
video = os.path.join(tmp, "in.mp4")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=240",
                "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=240", "-shortest", "-c:v", "libx264", "-c:a", "aac", video], check=True)

requests, started = [], threading.Event()
real_piece = gemini_dub._dub_piece


def slow_piece(path, offset, target, attempts, cuts=None, mode="recap", chunk_no=0, roster=None, stop=None, hint=None):
    # a Google outage: every request of every part waits a long time, retrying until stopped
    for _ in range(200):
        if stop is not None and stop.is_set():
            raise gemini_dub.Stopped()
        requests.append(time.monotonic())
        started.set()
        time.sleep(0.2)
    return "zh", [{"start": offset, "end": offset + 1, "source_text": "x", "translated_text": "y"}]


gemini_dub._dub_piece = slow_piece
cancel_at = {}


class Cancelled(Exception):
    pass


def check():
    if started.is_set() and time.monotonic() - cancel_at.setdefault("t", time.monotonic()) > 1.0:
        raise Cancelled()


t0 = time.monotonic()
try:
    gemini_dub.dub(video, "my", check=check)
    ok(False, "cancel raised")
except Cancelled:
    took = time.monotonic() - cancel_at["t"]
    ok(took < gemini_dub.CHECK_EVERY + 2, f"cancel stops the transcription within seconds ({took:.1f}s)")
n_at_cancel = len(requests)
time.sleep(1.0)
ok(len(requests) - n_at_cancel <= 6, f"parts make no new requests after cancel ({len(requests) - n_at_cancel} after)")

# without check: still finishes normally
gemini_dub._dub_piece = lambda *a, **k: ("zh", [{"start": a[1], "end": a[1] + 1, "source_text": "x", "translated_text": "y"}])
src, segs = gemini_dub.dub(video, "my")
ok(src == "zh" and len(segs) >= 4, f"no check: transcription finishes as before ({len(segs)} lines)")
gemini_dub._dub_piece = real_piece

print("ALL OK" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
