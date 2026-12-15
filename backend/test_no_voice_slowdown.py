"""Offline: recap voice speed rules (owner 2026-12-15).
1. The voice is sped up at most 1.4x in recap (was 1.6x); full movie keeps 1.3x.
2. A voice is never slowed below 1x automatically: when Nara voices a sped-up line SHORTER than the timeline planned, the voice stays
   as it is and the picture is fitted to it (less slow-motion / freeze, or a little faster), and every later scene moves up.
Run: python test_no_voice_slowdown.py   (no network, no voice model: Nara is faked)"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", OUTPUT_DIR=f"{tmp}/out", UPLOAD_DIR=f"{tmp}/up", DATABASE_URL=f"sqlite:///{tmp}/t.db")

import config  # noqa: E402
import nara_tts  # noqa: E402
import pipeline  # noqa: E402
import recap_engine as re_  # noqa: E402

fails = 0


def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    fails += 0 if cond else 1


ok(config.RECAP_MAX_SPEEDUP == 1.4 and config.FULL_MODE_MAX_SPEEDUP == 1.3, "caps: recap 1.4x, full movie 1.3x")

# the timeline never asks more than the cap
opts = re_.SyncOptions(allow_speedup=True, max_speedup=config.RECAP_MAX_SPEEDUP, min_video_speed=0.85)
segs = [{"start": 0.0, "translated_text": "a", "audio_dur": 6.0}, {"start": 3.0, "translated_text": "b", "audio_dur": 1.0}]
scenes = re_.plan_timeline(segs, 8.0, opts)
voiced = [s for s in scenes if s.audio_index is not None]
ok(abs(voiced[0].tempo - 1.4) < 1e-6, f"a long line is sped up to 1.4x, not more ({voiced[0].tempo:.2f})")
ok(all(s.tempo >= 1.0 for s in voiced), "the timeline never slows a voice")

# fit_picture: shorter voice -> the picture loses its slow-motion / freeze first, then plays faster (capped)
sc = re_.Scene(0.0, 3.0, video_speed=0.85, freeze=0.5, out_len=4.03, audio_index=0, tempo=1.0)
re_.fit_picture(sc, 2.5, 0.85)
ok(sc.video_speed == 1.0 or abs(sc.video_speed - 3.0 / 2.6) < 1e-6, f"voice 2.5s in a 3s scene: picture {sc.video_speed:.3f}x")
ok(sc.freeze == 0 and abs(sc.out_len - 2.6) < 1e-6, f"no freeze, scene as long as the voice + breath ({sc.out_len:.2f}s)")
sc = re_.Scene(0.0, 3.0, audio_index=0)
re_.fit_picture(sc, 1.0, 0.85)
ok(abs(sc.video_speed - re_.MAX_PICTURE_SPEEDUP) < 1e-6, f"a much shorter voice: picture at most {re_.MAX_PICTURE_SPEEDUP}x ({sc.video_speed:.2f})")
sc = re_.Scene(0.0, 3.0, audio_index=0)
re_.fit_picture(sc, 4.0, 0.85)
ok(abs(sc.video_speed - 0.85) < 1e-6 and sc.freeze > 0, "a longer voice: slower picture, then freeze (as before)")

# native_speed: Nara voices the line shorter than planned -> tempo stays 1.0, picture fitted, later scenes move
opts = re_.SyncOptions(allow_speedup=True, max_speedup=1.4, min_video_speed=0.85)
segs = [{"start": 0.0, "translated_text": "ပထမ", "audio_dur": 4.0, "audio_path": "a.wav", "voice": "nara-female"},
        {"start": 3.0, "translated_text": "ဒုတိယ", "audio_dur": 2.0, "audio_path": "b.wav", "voice": "nara-female"}]
scenes = re_.plan_timeline(segs, 6.0, opts)
first, second = [s for s in scenes if s.audio_index is not None]
planned_tempo, planned_out, second_start = first.tempo, first.out_len, second.out_start
ok(planned_tempo > 1.0, f"line 1 planned faster ({planned_tempo:.2f}x)")
real_is_nara, real_synth = nara_tts.is_nara_voice, nara_tts.synthesize
nara_tts.is_nara_voice = lambda v: True
nara_tts.synthesize = lambda text, path, voice, speed=1.0: 2.2   # the engine read it in 2.2s, the plan wanted 4.0 / tempo
pipeline.check_cancelled = lambda job_id: None
pipeline.seconds_to_limit = lambda job_id: 9999.0
pipeline.native_speed(segs, scenes, "t", [], min_video_speed=0.85)
nara_tts.is_nara_voice, nara_tts.synthesize = real_is_nara, real_synth
ok(first.tempo == 1.0, f"the shorter clip is NOT slowed down (rest tempo {first.tempo})")
ok(abs(first.audio_len - 2.2) < 1e-6 and first.out_len < planned_out, f"its scene got shorter ({planned_out:.2f}s -> {first.out_len:.2f}s)")
ok(first.out_len >= first.audio_len + re_.BREATH - 1e-6, "the voice still fits in its scene")
ok(abs(second.out_start - (first.out_start + first.out_len)) < 1e-6 and second.out_start < second_start,
   f"the next scene moved up ({second_start:.2f}s -> {second.out_start:.2f}s)")

# the editor's fixed line speed: recap stops at 1x, full movie keeps the slower choices
seg = [{"start": 0.0, "translated_text": "a", "audio_dur": 1.0, "tempo": 0.8}]
rec = re_.plan_timeline(seg, 3.0, re_.SyncOptions(allow_speedup=True, max_speedup=1.4, min_manual_tempo=1.0))
full = re_.plan_timeline(seg, 3.0, re_.SyncOptions(allow_speedup=True, max_speedup=1.3))
ok([s.tempo for s in rec if s.audio_index is not None] == [1.0], "recap: an editor speed of 0.8x plays at 1x")
ok([s.tempo for s in full if s.audio_index is not None] == [0.8], "full movie: the editor's 0.8x is kept")
ok("min_manual_tempo=1.0 if mode == \"recap\"" in open(pipeline.__file__).read(), "the pipeline sets the recap floor")

print("ALL OK" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
