"""Offline tests of Story Recap (story_recap.py): time clamping + snapping, ordered non-overlapping beat ranges, the story timeline
(lengths, speed limits, freeze cap), short phrase captions, a render with the picture sped UP (>1x) incl. the background sound, and a
dry run that resumes / redoes steps. No network: fake Gemini (FakeLLM) and the fake voice (tones).
Run: python test_story_recap.py"""
import json
import os
import subprocess
import tempfile

import numpy as np

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db",
                  TTS_PROVIDER="fake", GEMINI_API_KEY="", GOOGLE_API_KEY="", ANTHROPIC_API_KEY="", AZURE_SPEECH_KEY="",
                  AZURE_FREE_SPEECH_KEY="", RUNPOD_API_KEY="", GCP_PROJECT_ID="")
import recap_engine as r  # noqa: E402
import story_recap as s  # noqa: E402

n_ok = 0


def ok(cond, msg):
    global n_ok
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)
    n_ok += 1


# ---------- times ----------
ok(s.parse_time("01:05.5") == 65.5 and s.parse_time("1:02:03") == 3723 and s.parse_time(7) == 7.0 and s.parse_time("12.5s") == 12.5,
   "MM:SS, H:MM:SS, numbers and '12.5s' are read as seconds")
cuts = [4.0, 10.0, 20.0]
ok(s.clamp_snap(-3, 30, cuts) == 0.0 and s.clamp_snap(99, 30, cuts) == 30.0, "times are clamped to the clip")
ok(s.clamp_snap(10.2, 30, cuts) == 10.0 and s.clamp_snap(10.5, 30, cuts) == 10.5, "a time within 0.3 s of a cut snaps onto it, others stay")
sc = s.clean_scenes([{"start": "00:12", "end": "00:15", "importance": 9}, {"start": "00:03.9", "end": "00:05", "importance": 0},
                     {"start": "00:20", "end": "00:20.1"}], 30, cuts, offset=0)
ok([(x["start"], x["end"]) for x in sc] == [(4.0, 5.0), (12.0, 15.0)], "scenes sorted, snapped, tiny scene dropped")
ok(sc[0]["importance"] == 1 and sc[1]["importance"] == 5, "importance kept within 1..5")
sc = s.clean_scenes([{"start": "00:10", "end": "00:20"}], 400, [], offset=300)
ok(sc[0]["start"] == 310 and sc[0]["end"] == 320, "a later part's times get the part's offset")

# ---------- beats: ordered, separate, 2..8 s ----------
raw = [{"start": 20, "end": 40, "role": "ending"}, {"start": 3, "end": 6, "role": "hook"}, {"start": 5, "end": 9, "role": "setup"},
       {"start": 15.0, "end": 15.5, "role": "twist"}, {"start": 29.8, "end": 35}, {"start": -5, "end": 1}]
beats = s.normalize_beats(raw, 32, cuts)
ok(all(a["end"] <= b["start"] + 1e-9 for a, b in zip(beats, beats[1:])), "beat ranges are in time order and never overlap")
ok(all(0 <= b["start"] < b["end"] <= 32 for b in beats), "beat ranges stay inside the clip")
ok(all(b["end"] - b["start"] <= s.MAX_RANGE + 1e-6 for b in beats), "no range is longer than 8 s")
ok(all(b["end"] - b["start"] >= 1.5 - 1e-6 for b in beats), "no range is shorter than 1.5 s (too-short ones dropped)")
ok([b["beat"] for b in beats] == list(range(len(beats))), "beats are renumbered in order")
twist = [b for b in beats if b.get("role") == "twist"]
ok(twist and twist[0]["end"] - twist[0]["start"] >= 2.0 - 1e-6, "a 0.5 s beat is widened to 2 s")

# ---------- the story timeline ----------
B = [{"start": 0.0, "end": 4.0, "text": "a"}, {"start": 10.0, "end": 14.0, "text": "b"}, {"start": 14.0, "end": 18.0, "text": "c"},
     {"start": 25.0, "end": 27.0, "text": "d"}, {"start": 27.0, "end": 28.0, "text": "e"}]
voice = [3.0, 9.0, 6.6, 6.0, 5.0]      # at tempo 1.5: 2.0, 6.0, 4.4, 4.0, 3.33 s
scenes, warns = s.plan_story_timeline(B, voice, 29.0, tempo=1.5, gap=0.25, max_tempo=1.8)
for i, x in enumerate(scenes):
    ok(x.audio_len * x.tempo >= voice[i] - 0.01, f"line {i}: the whole voice is played ({x.audio_len:.2f}s at {x.tempo}x)")
    ok(x.out_len + 1e-6 >= x.audio_len + 0.0, f"line {i}: the scene is at least as long as its voice ({x.out_len:.2f} >= {x.audio_len:.2f})")
    ok(0.85 - 1e-6 <= x.video_speed <= 1.20 + 1e-6, f"line {i}: picture speed {x.video_speed} within 0.85..1.20")
    ok(x.freeze <= 1.0 + 1e-6, f"line {i}: freeze {x.freeze:.2f}s <= 1 s")
    ok(abs((x.src_end - x.src_start) / x.video_speed + x.freeze - x.out_len) < 0.01, f"line {i}: range / speed + freeze = scene length")
ok(all(a.src_end <= b.src_start + 1e-6 for a, b in zip(scenes, scenes[1:])), "timeline ranges are ordered and never overlap")
ok(abs(scenes[0].src_end - 2.25) < 0.01 and scenes[0].video_speed == 1.0, "too much footage: the range is trimmed (start kept)")
ok(abs(scenes[1].src_end - 14.0) < 0.01 and scenes[1].src_start < 10.0 and scenes[1].src_start >= scenes[0].src_end,
   "too little footage, next beat right after: the range grows backwards into unused footage, never into a neighbour")
ok(scenes[2].src_end > 18.0 and scenes[2].src_end <= 25.0, "too little footage: the range grows forward up to the next beat")
gaps = [b.out_start - (a.out_start + a.audio_len) for a, b in zip(scenes, scenes[1:])]
ok(max(gaps) < 0.4, f"dead air between lines under 0.4 s (max {max(gaps):.2f})")
ok(any("sped up" in w for w in warns) and scenes[4].tempo > 1.5 and scenes[4].freeze <= 1.0 + 1e-6,
   "a line that cannot fit with slow-down + 1 s freeze gets a faster voice (+ a warning)")
huge, w2 = s.plan_story_timeline([{"start": 0.0, "end": 2.0}], [9.0], 2.0, tempo=1.5, gap=0.25, max_tempo=1.8)
ok(huge[0].out_len + 1e-6 >= huge[0].audio_len and huge[0].audio_len >= 9.0 / 1.8 - 0.01 and w2 and "shorten" in w2[0],
   "a voice far too long for its footage is never cut: the frame is held longer and a warning says to shorten the line")
fast, _ = s.plan_story_timeline([{"start": 0.0, "end": 8.0}], [3.0], 10.0, tempo=1.5, gap=0.25)
ok(abs(fast[0].src_end - 2.25) < 0.01 and fast[0].video_speed == 1.0, "a short voice over a long range: range trimmed, not sped past 1.2")
squeeze, _ = s.plan_story_timeline([{"start": 0.0, "end": 3.0}, {"start": 3.0, "end": 6.0}], [3.0, 3.0], 6.0, tempo=1.5, gap=0.25)
ok(all(x.video_speed <= 1.2 + 1e-6 for x in squeeze), "picture never faster than 1.2x")

# ---------- internal ids must not be spoken ----------
leaks = s.id_leaks([{"beat": 0, "text": "C5 က ရန်လိုနေတယ်။ C12 လည်း"}, {"beat": 1, "text": "ABC1 မဟုတ်ဘူး၊ ဒါပေမဲ့ သူမ"}])
ok(sorted(i["claim"] for i in leaks) == ["C12", "C5"] and all(i["beat"] == 0 for i in leaks), "a spoken C<n> id becomes a fact-check issue")

lab = s.cast_labels({"characters": [{"id": "C1", "label_my": "အစ်မဖြစ်သူ"}, {"id": "C2", "label_my": "ညီမလေး"}]},
                   [{"id": "C2", "label": "ညီမငယ်"}, {"id": "C3", "label": "သူဌေးသား"}], {"C3": "ကျော်ကျော်"})
ok(lab == {"C1": "အစ်မဖြစ်သူ", "C2": "ညီမငယ်", "C3": "ကျော်ကျော်"}, "cast labels: --names beat the script's cast, which beats the notes")
ln = [{"beat": 0, "text": "C3 က C1 ကို ကြည့်နေတယ်။ C9 လည်း"}]
ok(s.replace_ids(ln, lab) == 2 and ln[0]["text"].startswith("ကျော်ကျော် က အစ်မဖြစ်သူ") and "C9" in ln[0]["text"],
   "spoken ids are replaced by the labels without a request; an unknown id stays (then flagged)")
lw = s.latin_words([{"beat": 0, "text": "etiquette သင်တန်း 6 လ"}, {"beat": 1, "text": "၆ လ သင်တန်း"}])
ok(len(lw) == 1 and lw[0]["claim"] == "etiquette", "English words in a Burmese line are flagged (digits are fine)")

ok(s.spoken("ညီအစ်မနှစ်ယောက် အစ်မဖြစ်သူ") == "ညီအမနှစ်ယောက် အမဖြစ်သူ", "the voice says အစ်မ as အမ (owner's table, approved row)")
labs = {"C1": "ညီမလေး", "C2": "အစ်မဖြစ်သူ"}
ii = s.intro_issues([{"beat": 0, "text": "သူတို့နှစ်ယောက် ရောက်လာတယ်။ ညီမလေးက"}], labs)
ok(len(ii) == 1 and ii[0]["beat"] == 0, "a pronoun before anyone is introduced is flagged")
ok(not s.intro_issues([{"beat": 0, "text": "ညီအစ်မနှစ်ယောက်ထဲက ညီမလေးက ရောက်လာတယ်။ သူတို့"}], labs), "introduced first, then a pronoun: fine")
ok(not s.intro_issues([{"beat": 0, "text": "သူမှ မသိဘူး။"}], labs), "သူမှ is not the pronoun သူမ")
runs = s.intro_issues([{"beat": k, "text": t} for k, t in enumerate(["ညီမလေး a", "သူတို့ b", "သူတို့ c", "သူတို့ d", "ညီမလေး e"])], labs)
ok([r["beat"] for r in runs] == [3], "a third line in a row starting with the same word is flagged")

# ---------- fit: only lines the edit cannot hold are shortened ----------
fb = [{"start": 0.0, "end": 3.0}, {"start": 5.0, "end": 8.0}, {"start": 8.0, "end": 10.0}]
ok(abs(s.fit_room(fb, 0, 20) - (5.0 / 0.85 + 1)) < 0.01, "room of a line = free footage up to its neighbours / slowest speed + 1 s freeze")
ok(abs(s.fit_room(fb, 2, 20) - (12.0 / 0.85 + 1)) < 0.01, "the last line may use the rest of the clip")

# ---------- phrase captions ----------
line = "ဒီည သူမ အိမ်ပြန်လာတယ်။ ဒါပေမဲ့ တံခါးက ပွင့်နေပြီး အထဲမှာ တစ်ယောက်ယောက် စောင့်နေတာကို သူမ မသိသေးပါဘူး။"
ph = r.split_phrases(line, 7.0)
ok("".join(ph).replace(" ", "") == line.replace(" ", ""), "phrases put back together give the line unchanged")
per = [7.0 * len(p) / len(line) for p in ph]
ok(len(ph) >= 3 and all(0.6 <= x <= 2.9 for x in per), f"phrases are about 1-2.5 s each ({[round(x, 1) for x in per]})")
long_word = "အမြဲတမ်းစိတ်ပူနေတဲ့အမေကတော့သားဖြစ်သူကိုရှာဖို့ညလုံးပေါက်ထွက်သွားတယ်"
ph = r.split_phrases(long_word, 6.0)
narrow = r.split_phrases(line, 7.0, fits=lambda t: len(t) <= 14)
ok(all(len(p) <= 14 for p in narrow) and "".join(narrow).replace(" ", "") == line.replace(" ", ""),
   "with a one-line width test every phrase fits (shorter than 1 s if it must), text unchanged")
bad = [p for p in ph[1:] if p[0] in "်္" or p[0] in "ါာိီုူေဲံ့းျြွှ"]
ok(len(ph) >= 2 and not bad, f"a line without spaces is cut only where a syllable starts ({ph})")
for k, p in enumerate(ph[1:], 1):
    ok(not ph[k - 1].endswith("္"), "never cut inside a stacked consonant")
ok(r.split_phrases("တိုတယ်။", 1.2) == ["တိုတယ်။"], "a short line stays one caption")
scs = [r.Scene(0, 3, audio_index=0, text=line, out_len=7.25, audio_len=7.0, out_start=0.0)]
ok(len(r.caption_cues(scs, 1.0)) == 2 and len(r.caption_cues(scs, 1.0, phrases=True)) >= 3,
   "recap / full modes keep sentence captions; story mode (phrases=True) gets short phrases")

# ---------- render: picture sped UP + background sound stay in sync ----------
W, H, FPS, LEN = 160, 284, 25, 9
src = f"{tmp}/src.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={FPS}:d={LEN}",
                "-f", "lavfi", "-i", f"aevalsrc='sin(2*PI*if(lt(t,4),440,880)*t)':s=44100:d={LEN}",
                "-vf", "geq=lum='20+20*T':cb=128:cr=128", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", "yuv420p",
                "-c:a", "pcm_s16le", f"{tmp}/src.mov"], check=True)
src = f"{tmp}/src.mov"
bg = f"{tmp}/bg.wav"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", bg], check=True)
S = r.Scene
plan = [S(0.0, 2.0, out_len=2.0), S(2.0, 5.0, video_speed=1.2, out_len=2.5), S(6.0, 8.0, out_len=2.0)]
t = 0.0
for x in plan:
    x.out_start = t
    t += x.out_len
out = f"{tmp}/fast.mp4"
r._render_single(src, [], plan, r.EffectOptions(captions=False, background_path=bg, background_volume=1.0), out, tmp, "fast")
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                           capture_output=True, text=True).stdout)
ok(abs(dur - t) < 0.1, f"sped-up render: length {dur:.2f}s = planned {t:.2f}s")
rawv = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-vf", "scale=16:16", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
                      capture_output=True).stdout
frames = np.frombuffer(rawv, dtype=np.uint8).reshape(-1, 384)[:, :256].mean(axis=1)
src_t = lambda ot: (frames[min(int(round(ot * FPS)), len(frames) - 1)] - 20) / 20  # noqa: E731
ok(abs(src_t(3.25) - 3.5) < 0.15, f"output 3.25 s shows source {src_t(3.25):.2f} s (want 3.5: the 1.2x scene)")
ok(abs(src_t(4.4) - 4.88) < 0.15, f"output 4.4 s shows source {src_t(4.4):.2f} s (want 4.88, end of the 1.2x scene)")
ok(abs(src_t(5.0) - 6.5) < 0.15, f"after the dropped source 5-6 s the next beat plays from 6 s (output 5.0 s = source {src_t(5.0):.2f}, want 6.5)")
ok(not any(5.05 < (v - 20) / 20 < 5.95 for v in frames), "no frame of the dropped footage (source 5-6 s) is shown")
rawa = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-ac", "1", "-ar", "44100", "-f", "f32le", "-"], capture_output=True).stdout
pcm = np.frombuffer(rawa, dtype=np.float32)


def freq(at):
    seg = pcm[int(at * 44100): int(at * 44100) + 4096]
    return np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))) * 44100 / len(seg)


# source switches 440 -> 880 Hz at 4.0 s = output 2.0 + (4.0 - 2.0) / 1.2 = 3.67 s (without the fix: 4.0 s)
ok(abs(freq(3.45) - 440 * 1.2) < 40 or abs(freq(3.45) - 440) < 40, f"background before the switch: {freq(3.45):.0f} Hz")
ok(abs(freq(3.78) - 880) < 80 or abs(freq(3.78) - 880 * 1.2) < 80, f"background follows the faster picture: 880 Hz already at 3.78 s ({freq(3.78):.0f} Hz)")

# ---------- dry run: whole pipeline, resume, redo ----------
clip = f"{tmp}/clip.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=24", "-f", "lavfi", "-i",
                "sine=f=300:d=24", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", clip], check=True)
outdir = f"{tmp}/story"
run = s.StoryRun(clip, outdir, minutes=0.4, dry_run=True, log=lambda *_: None)
summ = run.run()
for f in ("prepare.json", "analysis.json", "plan.json", "script.json", "script.md", "check.json", "voice.json", "fit.json",
          "timeline.json", "render.json", "recap.mp4", "recap.srt", "summary.json"):
    ok(os.path.exists(os.path.join(outdir, f)), f"dry run wrote {f}")
ok(set(run.times) == set(s.STEPS), "first run did every step")
chk = json.load(open(f"{outdir}/check.json"))
ok(len(chk["rounds"]) == 2 and chk["rounds"][0]["issues"] and not chk["doubtful"], "fact check: flagged line rewritten, second round clean")
sj = json.load(open(f"{outdir}/script.json"))
cj0 = json.load(open(f"{outdir}/check.json"))
ok(sj["hook"] and not sj["lines"][0]["text"].startswith(sj["hook"]), "the script keeps the hook apart")
ok(cj0["hook"] and cj0["lines"][0]["text"].startswith(cj0["hook"]) and cj0["lines"][0]["gloss"].startswith("[hook]"),
   "after the check the hook is said before the first line")
fj = json.load(open(f"{outdir}/fit.json"))
ok(all(m["mode"] == "shorten" for r_ in fj["rounds"] for m in r_["missed"]), "the fit never pads a short line (shorten only)")
ok(chk["ids_replaced"] == 1 and "C2" not in json.dumps(chk["lines"], ensure_ascii=False), "the spoken id in the script was replaced by its label")
ok(json.load(open(f"{outdir}/script.json"))["cast"]["C2"] == "သူဌေးသား", "script.json keeps the cast labels")
rj = json.load(open(f"{outdir}/render.json"))
ok(rj["captions_one_line"] == rj["captions"], f"every caption fits on ONE line ({rj['captions_one_line']} of {rj['captions']})")
ok(summ["result"]["max_gap"] < 0.4, "dry-run video has no dead air over 0.4 s")
again = s.StoryRun(clip, outdir, minutes=0.4, dry_run=True, log=lambda *_: None)
again.run()
ok(again.times == {}, "re-run: every finished step is kept, nothing redone")
redo = s.StoryRun(clip, outdir, minutes=0.4, dry_run=True, redo="fit", log=lambda *_: None)
redo.run()
ok(set(redo.times) == {"fit", "edit", "render"}, f"--redo fit redoes fit and the steps after it only ({sorted(redo.times)})")
md = open(f"{outdir}/script.md", encoding="utf-8").read()
ok("| Burmese | English gloss |" in md and "00:" in md, "script.md shows time, Burmese line and gloss")
print(f"ALL OK ({n_ok} checks)")
