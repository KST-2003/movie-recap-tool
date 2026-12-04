"""Nara videos get a longer hard limit; native speed is skipped when time is short; transcription does not wait for slow scene cuts
(owner, 2026-12-04: 10-min Free-plan full movies failed at 12 min in the Nara voice step). Offline, no Gemini."""
import time
import types

import pipeline

ok = True


def check(cond, what):
    global ok
    print(("PASS " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


# 1. limits
jid = "t1"
pipeline._job_started[jid] = time.time() - 800
check(pipeline.hard_limit(jid) == pipeline.JOB_HARD_LIMIT, "a normal video keeps the 12-minute limit")
try:
    pipeline.check_cancelled(jid)
    check(False, "...and is stopped after 800 s")
except pipeline.JobTooSlow as exc:
    check("took longer than 12 minutes" in str(exc) and "Gemini" not in str(exc), f"...stopped after 800 s, message without blaming Gemini ({exc})")
pipeline._job_limit[jid] = pipeline.NARA_HARD_LIMIT
check(pipeline.NARA_HARD_LIMIT >= 1500 and pipeline.seconds_to_limit(jid) > 600, "a Nara video gets the longer limit (30 min)")
import main
check(main.friendly_error("This video took longer than 30 minutes to make, so it was stopped.") == main.FRIENDLY_BUSY,
      "the user sees the calm 'very busy' notice")

# 2. native speed skipped when the time left cannot cover it
calls = []
pipeline.nara_tts.synthesize = lambda *a, **k: calls.append(a) or 1.0
sc = types.SimpleNamespace(audio_index=0, tempo=1.3, audio_len=1.0, native_tempo=None)
seg = {"audio_path": "x.wav", "voice": "nara:htet-myat", "translated_text": "a", "audio_dur": 300.0}
pipeline.nara_tts.is_nara_voice = lambda v: True
pipeline._job_started[jid] = time.time() - (pipeline.NARA_HARD_LIMIT - 120)   # 2 minutes left
pipeline.check_cancelled = lambda j: None
pipeline.native_speed([seg], [sc], jid, [], reserve=60)
check(not calls and sc.tempo == 1.3 and "render_audio_path" not in seg, "2 min left, ~160 s needed: native speed skipped, atempo kept")
pipeline._job_started[jid] = time.time()
pipeline.native_speed([seg], [sc], jid, [], reserve=60)
check(len(calls) == 1 and seg.get("render_audio_path"), "plenty of time: the line is voiced again at its speed")

# 3. the cut getter in gemini_dub.dub: a callable is accepted (hints now, final list at the end)
import gemini_dub
src = open(gemini_dub.__file__).read()
check("getter = scene_cuts if callable(scene_cuts)" in src and "finish_segments(segments, getter(True))" in src,
      "gemini_dub.dub takes the cuts late when they were not ready")

# 4. Standard full movies skip the whole-film speaker pass (voices by gender only)
psrc = open(pipeline.__file__).read()
check('speaker_mode = "unify" if p.get("voice_quality") == "standard" else None' in psrc and "speaker_mode=speaker_mode" in psrc
      and 'if mode == "full" and speaker_mode != "unify":' in src, "Standard full movie: per-part speaker labels, no whole-film pass")
print("ALL OK" if ok else "SOME FAILED")
raise SystemExit(0 if ok else 1)
