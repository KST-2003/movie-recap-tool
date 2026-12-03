"""Offline test: credits instead of minutes (credits.py, 2026-12-03). A video costs length x credits per minute of its voice:
Nara 1, Azure 2, High (Gemini / GPU) 2, subtitles only 0.5; allowances count credits; the real video length stays in params.video_seconds."""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db")
import credits  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


import nara_tts  # noqa: E402
nara_tts.is_nara_voice = lambda v: str(v or "").startswith("nara:")
ok(credits.rate({"voice_quality": "standard", "voice_type": "nara:shoon"}) == 1, "Standard Nara voice = 1 credit a minute")
ok(credits.rate({"voice_quality": "standard", "voice_type": "Kore"}) == 2, "Standard Azure voice (Moe Moe) = 2 credits a minute")
ok(credits.rate({"voice_quality": "premium", "voice_type": "Kore"}) == 2, "High quality (Gemini) = 2 credits a minute")
ok(credits.rate({"voice_quality": "premium", "voice_type": "NAR-01"}) == 2, "High quality (GPU) = 2 credits a minute")
ok(credits.rate({"output": "subtitles", "voice_quality": "premium"}) == 0.5, "subtitles only = 0.5 credit a minute")
ok(credits.rate({"edit": {"tts_model": "azure/neural"}}) == 2 and credits.rate({"edit": {"tts_model": "gemini-3.8-flash-tts"}}) == 2, "edits keep the video's rate")
ok(credits.units(270, {"voice_quality": "premium"}) == 540, "4 min 30 s High video = 9 credits (540 credit-seconds)")


class J:
    def __init__(self, params, charged, credit=0.0):
        self.params, self.charged_seconds, self.credit_seconds = params, charged, credit


ok(credits.video_seconds(J({"video_seconds": 120.0}, 240.0)) == 120, "real length comes from params.video_seconds")
ok(credits.video_seconds(J({}, 90.0, 30.0)) == 120, "older videos (1 credit a minute): length = what was charged")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
