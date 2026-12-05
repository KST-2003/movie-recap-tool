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
ok(credits.rate({"voice_quality": "standard", "voice_type": "nara:shoon"}) == 2, "Standard Nara voice = 2 credits a minute")
ok(credits.rate({"voice_quality": "standard", "voice_type": "nara:shoon", "plan": "free", "user_key": True}) == 0, "Free plan on its own key: Nara voice = 0 credits")
ok(credits.rate({"voice_quality": "standard", "voice_type": "nara:shoon", "plan": "free"}) == 2, "Free plan NOT active (our key, bought credits): Nara = 2 credits")
ok(credits.rate({"voice_quality": "standard", "voice_type": "Kore"}) == 3, "Standard Azure voice (Moe Moe) = 3 credits a minute")
ok(credits.rate({"voice_quality": "premium", "voice_type": "Kore"}) == 8, "High quality (Gemini) = 8 credits a minute")
ok(credits.rate({"voice_quality": "premium", "voice_type": "Kore", "plan": "free"}) == 8, "Free plan: High quality = 8 credits a minute")
ok(credits.rate({"voice_quality": "premium", "voice_type": "NAR-01", "gpu_voice": True}) == 4, "Natural voice (GPU) = 4 credits a minute")
ok(credits.rate({"output": "subtitles", "voice_quality": "premium"}) == 1, "subtitles only = 1 credit a minute")
ok(credits.rate({"edit": {"tts_model": "azure/neural"}}) == 3 and credits.rate({"edit": {"tts_model": "gemini-3.8-flash-tts"}}) == 8, "edits follow their voice engine")
ok(credits.rate({"voice_quality": "standard", "nara_full": True, "plan": "free", "edit": {"tts_model": "azure/neural"}}) == 3, "Free edit switching a Nara video to Azure costs the Azure rate")
ok(credits.units(270, {"voice_quality": "premium"}) == 2160, "4 min 30 s High video = 36 credits (2160 credit-seconds)")


class J:
    def __init__(self, params, charged, credit=0.0):
        self.params, self.charged_seconds, self.credit_seconds = params, charged, credit


ok(credits.video_seconds(J({"video_seconds": 120.0}, 240.0)) == 120, "real length comes from params.video_seconds")
ok(credits.video_seconds(J({}, 90.0, 30.0)) == 120, "older videos (1 credit a minute): length = what was charged")
# speech removal: paid plans pay a flat 2 credits for Demucs on our GPU, the Free plan gets Spleeter on our CPU for nothing (2026-12-05)
import voxcpm_tts  # noqa: E402
voxcpm_tts.separation_enabled = lambda: True
full = {"mode": "full", "voice_quality": "standard", "nara_full": True, "background": "separate"}
ok(credits.separation_units({**full, "plan": "pro"}) == 120, "Pro full movie with speech removal: +2 credits (GPU)")
ok(credits.separation_units({**full, "plan": "free", "user_key": True}) == 0, "Free plan: speech removal costs no credits (Spleeter)")
ok(credits.separation_units({**full, "plan": "plus", "background": "original"}) == 0, "no speech removal: nothing extra")
ok(credits.separation_units({**full, "plan": "plus", "output": "subtitles"}) == 0, "subtitles only: nothing extra")
ok(credits.separation_units({**full, "plan": "plus", "edit": {"tts_model": "nara/mini-v1"}}) == 0, "editor re-render reuses the cached result: nothing extra")
ok(credits.separation_units({"plan": "pro", "mode": "recap", "keep_background": True}) == 120, "recap 'keep background' = speech removal: +2 credits")
voxcpm_tts.separation_enabled = lambda: False
ok(credits.separation_units({**full, "plan": "pro"}) == 0, "GPU switched off (Spleeter used): nothing extra")

import audio_tools  # noqa: E402
voxcpm_tts.separation_enabled = lambda: True
gpu_calls = []
def _gpu(src, out, timeout=600.0):
    gpu_calls.append(src); return out
voxcpm_tts.separate = _gpu
audio_tools._spleeter_models = lambda: (None, None)   # no Spleeter here: the Free call must fail WITHOUT touching the GPU
try:
    audio_tools.separate_background("x.mp4", "/tmp", "t", use_gpu=False)
except Exception:   # no Spleeter / Demucs on this machine for a fake file: only "the GPU was not called" matters
    pass
ok(gpu_calls == [], "use_gpu=False (Free plan) never calls the GPU")
ok(audio_tools.separate_background("x.mp4", "/tmp", "t").endswith("t_gpu.wav") and len(gpu_calls) == 1, "paid plan: Demucs on the GPU")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
