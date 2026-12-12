"""Story Recap mode, phase 1 (command-line prototype; owner, 2026-12-06).

A raw drama / film clip (characters talking, no narrator) -> an edited Burmese NARRATED recap: Gemini watches picture + sound, understands
the story, a recap is planned beat by beat, a storyteller script is written and fact-checked, voiced, and the clip is cut to the voice.
Today's Recap / Full modes are NOT used or changed by this file (they translate speech that is already there).

Steps (each saves its result as JSON in the output folder; a re-run skips finished steps, `redo` forces one step and every step after it):
  prepare  -> prepare.json   probe, scene cuts, a small proxy (480p + audio) for upload
  watch    -> analysis.json  characters, scenes (time, place, who, what, emotion, importance, skip), story; parts of ~5 min share characters
  plan     -> plan.json      beats (hook / setup / escalation / twist / ending), one contiguous source range each, in time order, no overlap
  script   -> script.json + script.md   one Burmese narration line per beat (+ English gloss)
  check    -> check.json     second request: unsupported claims -> those lines rewritten (max 2 rounds); what is still doubtful
  voice    -> voice.json     pipeline.voice_many with a Nara voice (our CPU, no voice cost), clip cache, lengths per line
  fit      -> fit.json       lines whose voice (after tempo) misses its range by > 20% are rewritten (fit_text.rewrite_many) and re-voiced
  edit     -> timeline.json  plan_story_timeline: recap_engine.Scene per line; the voice sets the length
  render   -> recap.mp4 + recap.srt + render.json   recap_engine.render (server path), source subtitles blurred, short phrase captions

Every Gemini call goes through an `LLM` object: `RealLLM` (Gemini) or `FakeLLM` (dry run: canned answers, no network)."""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict

import duration_model
import recap_engine
import scene_cuts
from common import media_duration, tts_provider
from config import MAX_VIDEO_MINUTES

STEPS = ["prepare", "watch", "plan", "script", "check", "voice", "fit", "edit", "render"]
ROLES = ["hook", "setup", "escalation", "twist", "ending"]

PART_SECONDS = float(os.getenv("STORY_PART_SECONDS", "300"))       # clips longer than this are watched in parts (one shared character list)
PROXY_HEIGHT = int(os.getenv("STORY_PROXY_HEIGHT", "480"))
WATCH_FPS = float(os.getenv("STORY_WATCH_FPS", "0.5"))              # frames per second Gemini samples (0.5 = half the video tokens of 1)
VOICE_TEMPO = float(os.getenv("STORY_VOICE_TEMPO", "1.5"))
LINE_GAP = float(os.getenv("STORY_LINE_GAP", "0.25"))               # silence after each line (dead air must stay under 0.4 s)
MIN_RANGE, MAX_RANGE = 2.0, 8.0                                     # a beat's source range, seconds
MIN_SPEED, MAX_SPEED = 0.85, 1.20                                   # picture speed limits when fitting a range to its voice
MAX_FREEZE = 1.0
FIT_MISS = 0.20                                                     # rewrite a line whose voice misses its range by more than this
FIT_ROUNDS = int(os.getenv("STORY_FIT_ROUNDS", "1"))
CHECK_ROUNDS = int(os.getenv("STORY_CHECK_ROUNDS", "1"))             # fix rounds after the fact check (owner: cheap first)
BEAT_SECONDS = float(os.getenv("STORY_BEAT_SECONDS", "3"))          # narration per beat: Gemini writes ~3 s lines whatever it is asked (runs 2-3)
# Burmese characters (no spaces) each Nara voice reads per second at 1.0x (voice_bakeoff.py, 2026-12-06); x the story tempo = line budget
NARA_CPS = {"nara:shoon": 14.7, "nara:thazin": 14.3, "nara:ko-banyar": 17.3, "nara:htet-myat": 14.6}
STORY_CPS = float(os.getenv("STORY_CPS", "0"))                      # override of the characters per second the script is written for
REFERENCE_CPS = 22.0                                                # the recap the owner likes (TikTok auto captions, rough)

DEFAULT_STYLE = """\
- Third-person storyteller in SPOKEN Burmese: sentence endings တယ် / ပါတယ် / ခဲ့တယ် / နေတယ်; never literary သည် / ၏ / ၍ / သဖြင့်.
- Start inside the action. No greeting, no "in this video", no "hello everyone".
- Within the first 15 seconds give the viewer a reason to keep watching (e.g. a danger the characters do not know about yet, a secret,
  a question), but only if the clip really shows it.
- Every line adds something NEW (an action, a reason, a consequence); never repeat the point of the line before.
- Short cause-and-effect sentences linked with natural spoken words (ဒါပေမဲ့, ပြီးတော့, အဲ့ဒီညမှာ, ဒါကြောင့်, ရုတ်တရက်).
- Say what the viewer cannot tell from the picture: why it matters, what someone wants, what is at risk.
- Describe what is on screen WHILE it is on screen (each line belongs to its beat's footage).
- Tension may be raised by wording, NEVER by inventing events, names, relationships or motives that the notes do not support.
- End with the outcome and one reflective or cliffhanger line, only if the clip supports it.
- Keep every name exactly the same each time. A character with no known name is described (ကောင်လေး, အမျိုးသမီးကြီး, ရဲအရာရှိ,
  အစ်မဖြစ်သူ, သူဌေးသား). NEVER write the notes' internal ids (C1, C2 ...) in the narration.
- Introduce people BEFORE using pronouns: the first time someone appears (also in the hook), say who they are with their label or a
  group word (e.g. ညီအစ်မနှစ်ယောက်, အစ်မဖြစ်သူနဲ့ ညီမလေး). Only after that use pronouns (သူတို့, သူမ, သူ), and mix them with the
  labels like a storyteller: never start several lines in a row with the same word, never the same pronoun every line.
- Burmese words only: no English words in the lines (say "etiquette class" as အပြုအမူ သင်တန်း); numbers in Burmese words or digits.
- Write original lines. Never copy another creator's script or the film's own subtitles word for word."""
STYLE_NOTE = os.getenv("STORY_STYLE_NOTE", DEFAULT_STYLE)


# ---------- small helpers (tested in test_story_recap.py) ----------

def parse_time(v) -> float:
    """Seconds from a number or a 'MM:SS(.s)' / 'H:MM:SS' string (Gemini reasons about video in MM:SS)."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip().rstrip("s")
    if not s:
        return 0.0
    try:
        parts = [float(x) for x in s.split(":")]
    except ValueError:
        m = re.search(r"[\d.]+", s)
        return float(m.group()) if m else 0.0
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def mmss(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def clamp_snap(t: float, duration: float, cuts: list[float], tolerance: float = 0.3) -> float:
    """A time from Gemini: kept inside the clip, then moved onto a scene cut within `tolerance` seconds."""
    t = min(max(float(t), 0.0), duration)
    return round(min(max(scene_cuts.snap(t, cuts, tolerance), 0.0), duration), 3)


def clean_scenes(scenes: list[dict], duration: float, cuts: list[float], offset: float = 0.0) -> list[dict]:
    """Gemini's scene list -> times as seconds of the WHOLE clip (part offset added), clamped + snapped, end > start, sorted."""
    out = []
    for sc in scenes:
        a = clamp_snap(parse_time(sc.get("start")) + offset, duration, cuts)
        b = clamp_snap(parse_time(sc.get("end")) + offset, duration, cuts)
        if b - a < 0.3:
            continue
        row = dict(sc)
        row.update(start=a, end=b, importance=int(min(max(int(sc["importance"] if sc.get("importance") is not None else 3), 1), 5)), skip=bool(sc.get("skip")))
        out.append(row)
    return sorted(out, key=lambda r: r["start"])


def normalize_beats(beats: list[dict], duration: float, cuts: list[float],
                    min_len: float = MIN_RANGE, max_len: float = MAX_RANGE) -> list[dict]:
    """The planner's beats -> ranges the timeline can use: clamped + snapped, MIN..MAX long, in time order and never overlapping
    (recap_engine._retime_chain and the segmented render need ordered, separate source ranges). Beats that end up too short are dropped."""
    rows = []
    for b in beats:
        a = clamp_snap(parse_time(b.get("start")), duration, cuts)
        e = clamp_snap(parse_time(b.get("end")), duration, cuts)
        if e < a:
            a, e = e, a
        if e - a > max_len:                       # keep the middle: the important moment is usually not at the very edge
            mid = (a + e) / 2
            a, e = mid - max_len / 2, mid + max_len / 2
        if e - a < min_len:                       # widen around the middle, inside the clip
            mid = (a + e) / 2
            a = max(0.0, min(mid - min_len / 2, duration - min_len))
            e = min(duration, a + min_len)
        r = dict(b)
        r.update(start=round(a, 3), end=round(e, 3))
        rows.append(r)
    rows.sort(key=lambda r: (r["start"], r["end"]))
    out = []
    for r in rows:
        if out and r["start"] < out[-1]["end"]:
            r["start"] = out[-1]["end"]
        if r["end"] - r["start"] < min(min_len, 1.5):
            continue
        out.append(r)
    for n, r in enumerate(out):
        r["beat"] = n
    return out


def fit_room(beats: list[dict], k: int, duration: float) -> float:
    """Most seconds line k can last without speeding its voice past the story tempo: all footage between its neighbours' ranges,
    played at the slowest allowed speed, plus the 1 s freeze."""
    lo = beats[k - 1]["end"] if k > 0 else 0.0
    hi = beats[k + 1]["start"] if k + 1 < len(beats) else duration
    return max(hi - lo, beats[k]["end"] - beats[k]["start"]) / MIN_SPEED + MAX_FREEZE


def plan_story_timeline(beats: list[dict], voice_lens: list[float], duration: float, tempo: float = VOICE_TEMPO,
                        gap: float = LINE_GAP, min_speed: float = MIN_SPEED, max_speed: float = MAX_SPEED,
                        max_freeze: float = MAX_FREEZE, max_tempo: float = 1.8) -> tuple[list[recap_engine.Scene], list[str]]:
    """One recap_engine.Scene per line; the VOICE sets the length (voice / tempo + gap). In order of preference:
    1) trim the source range, or extend it into the unused footage around it (never into a neighbour's range),
    2) play the picture faster / slower within min_speed..max_speed,
    3) freeze the last frame, at most max_freeze seconds,
    4) still too long: that line's voice is sped up further (up to max_tempo), with a warning,
    5) still too long: the frame is held longer than max_freeze (the narration is never cut), with a warning.
    Footage between beats is dropped. Returns (scenes with out_start set, warnings)."""
    scenes, warns = [], []
    lo = 0.0
    for i, b in enumerate(beats):
        hi = beats[i + 1]["start"] if i + 1 < len(beats) else duration
        a, e = max(float(b["start"]), lo), min(float(b["end"]), hi)
        line_tempo = tempo
        audio = voice_lens[i] / line_tempo
        need = audio + gap
        if e - a > need:                              # too much footage: keep the start of the range
            e = a + need
        elif e - a < need:                            # too little: extend the end, then the start, into free footage
            e = min(hi, a + need)
            if e - a < need:
                a = max(lo, e - need)
        rng = max(e - a, 0.05)
        speed = min(max(rng / need, min_speed), max_speed)
        shown = rng / speed
        if shown > need + 1e-6:                       # footage left even at the fastest allowed speed: cut it
            rng = need * speed
            e = a + rng
            shown = need
        freeze = 0.0
        if shown < need - 1e-6:
            freeze = min(need - shown, max_freeze)
            if shown + freeze < need - 1e-6:          # last resort: a faster voice for this line
                line_tempo = min(max_tempo, voice_lens[i] / max(shown + freeze - gap, 0.1))
                audio = voice_lens[i] / line_tempo
                need = audio + gap
                if shown + freeze < need - 1e-6:      # never cut the narration: hold the frame longer and say so
                    freeze = need - shown
                    warns.append(f"line {i}: voice {voice_lens[i]:.1f}s does not fit {rng:.1f}s of footage even at {line_tempo:.2f}x; "
                                 f"the last frame is held {freeze:.1f}s (more than {max_freeze:.0f}s): shorten this line")
                else:
                    warns.append(f"line {i}: voice sped up to {line_tempo:.2f}x to fit its footage")
        out_len = shown + freeze
        sc = recap_engine.Scene(src_start=round(a, 3), src_end=round(e, 3), video_speed=round(speed, 4), freeze=round(freeze, 3),
                                out_len=round(out_len, 3), audio_index=i, tempo=round(line_tempo, 4),
                                audio_len=round(min(audio, out_len), 3), text=b.get("text", ""))
        sc.action = "story"
        scenes.append(sc)
        lo = e
    t = 0.0
    for sc in scenes:
        sc.out_start = round(t, 3)
        t += sc.out_len
    return scenes, warns


def nonspace_chars(text: str) -> int:
    return sum(1 for c in text if not c.isspace())


# ---------- the language model: real Gemini or canned answers ----------

ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "characters": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "looks": {"type": "string"}, "role": {"type": "string"},
            "relations": {"type": "string"}, "name": {"type": "string"}, "label_my": {"type": "string"}},
            "required": ["id", "looks", "role", "label_my"]}},
        "scenes": {"type": "array", "items": {"type": "object", "properties": {
            "start": {"type": "string"}, "end": {"type": "string"}, "place": {"type": "string"},
            "who": {"type": "array", "items": {"type": "string"}}, "action": {"type": "string"},
            "dialogue_meaning": {"type": "string"}, "emotion": {"type": "string"},
            "importance": {"type": "integer"}, "skip": {"type": "boolean"}},
            "required": ["start", "end", "action", "importance", "skip"]}},
        "story": {"type": "object", "properties": {
            "summary": {"type": "string"}, "conflict": {"type": "string"},
            "turning_points": {"type": "array", "items": {"type": "string"}}, "ending": {"type": "string"}}},
    },
    "required": ["characters", "scenes", "story"],
}
PLAN_SCHEMA = {"type": "object", "properties": {"beats": {"type": "array", "items": {"type": "object", "properties": {
    "role": {"type": "string", "enum": ROLES}, "start": {"type": "number"}, "end": {"type": "number"},
    "evidence": {"type": "string"}, "point": {"type": "string"}}, "required": ["role", "start", "end", "evidence", "point"]}}},
    "required": ["beats"]}
SCRIPT_SCHEMA = {"type": "object", "properties": {
    "cast": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}, "label": {"type": "string"}},
                                        "required": ["id", "label"]}},
    "lines": {"type": "array", "items": {"type": "object", "properties": {
        "beat": {"type": "integer"}, "text": {"type": "string"}, "gloss": {"type": "string"}}, "required": ["beat", "text", "gloss"]}},
    "hook": {"type": "string"}},
    "required": ["cast", "hook", "lines"]}
CHECK_SCHEMA = {"type": "object", "properties": {"issues": {"type": "array", "items": {"type": "object", "properties": {
    "beat": {"type": "integer"}, "claim": {"type": "string"}, "problem": {"type": "string"}}, "required": ["beat", "claim", "problem"]}}},
    "required": ["issues"]}


ID_RE = re.compile(r"(?<![A-Za-z])C\d+(?!\d)")


LATIN_RE = re.compile(r"[A-Za-z]{2,}")
HOOK_BEAT = 1000          # the hook's line number while it is checked on its own
PRONOUN_RE = re.compile(r"သူတို့|သူမ(?![\u102b-\u103e])")
# What the voice must SAY differently from how it is written (captions keep the spelling): now one table for every mode and
# voice, spoken_burmese.py (the owner's pronunciation/burmese_written_to_spoken_pairs.jsonl; it includes အစ်မ -> အမ).
def spoken(text: str) -> str:
    import spoken_burmese
    return spoken_burmese.spoken(text)


def intro_issues(lines: list[dict], labels: dict) -> list[dict]:
    """The first line must say who the people are before calling them သူတို့ / သူမ; a run of 3+ lines starting with the same
    word sounds flat. Both found without a request; fixed in the check's rewrite round."""
    out = []
    if lines:
        t = lines[0]["text"]
        m = PRONOUN_RE.search(t)
        first_label = min((t.find(v) for v in labels.values() if v and v in t), default=-1)
        if m and (first_label < 0 or m.start() < first_label):
            out.append({"beat": lines[0]["beat"], "claim": m.group(),
                        "problem": "a pronoun before the people were introduced; first say who they are (e.g. ညီအစ်မနှစ်ယောက်)"})
    run = 1
    for a, b in zip(lines, lines[1:]):
        wa, wb = (a["text"].split() or [""])[0], (b["text"].split() or [""])[0]
        run = run + 1 if wa and wa == wb else 1
        if run >= 3:
            out.append({"beat": b["beat"], "claim": wb, "problem": "the third line in a row starting with the same word; vary it"})
    return out


def cast_labels(analysis: dict, cast: list | None, names: dict) -> dict:
    """id -> the Burmese label the narration uses: the owner's --names first, then the script's cast, then the notes' label_my."""
    out = {c["id"]: c.get("label_my", "").strip() for c in analysis.get("characters", []) if c.get("id") and c.get("label_my", "").strip()}
    out.update({c["id"]: c["label"].strip() for c in (cast or []) if c.get("id") and str(c.get("label", "")).strip()})
    out.update({k: str(v).strip() for k, v in (names or {}).items() if str(v).strip()})
    return out


def replace_ids(lines: list[dict], labels: dict) -> int:
    """Put the Burmese label in place of a spoken internal id (C3 -> သူဌေးသား). No request. Returns how many were replaced."""
    n = 0
    for l in lines:
        def sub(m):
            nonlocal n
            if m.group() in labels:
                n += 1
                return labels[m.group()]
            return m.group()
        l["text"] = ID_RE.sub(sub, l["text"])
    return n


def latin_words(lines: list[dict]) -> list[dict]:
    """Lines with English words (the voice reads them in English; owner wants Burmese only)."""
    return [{"beat": l["beat"], "claim": " ".join(sorted(set(LATIN_RE.findall(l["text"])))),
             "problem": "English words in a Burmese line; say it in Burmese"} for l in lines if LATIN_RE.search(l["text"])]


def id_leaks(lines: list[dict]) -> list[dict]:
    """Lines that speak an internal character id (C1, C2 ...): Gemini did this on the first real run. Added to the fact-check issues."""
    return [{"beat": l["beat"], "claim": m, "problem": "an internal character id is spoken; describe the person or use the given name"}
            for l in lines for m in sorted(set(ID_RE.findall(l["text"])))]


def _names_text(names: dict) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in names.items()) if names else "(none given: use names only if the notes say a name was said or shown)"


def _watch_prompt(part: tuple[float, float], total: float, cuts: list[float], known: list[dict]) -> str:
    rel = [round(c - part[0], 1) for c in cuts if part[0] <= c < part[1]][:120]
    known_txt = json.dumps(known, ensure_ascii=False) if known else "none yet"
    return (
        "You are a film editor preparing a story recap. Watch this video clip (picture AND sound; the dialogue may be Chinese, Thai or "
        "English, and on-screen subtitles may help) and describe what really happens.\n"
        f"This file is part of a longer clip ({mmss(part[0])} to {mmss(part[1])} of {mmss(total)}); give every time as MM:SS counted from "
        "the start of THIS file.\n"
        f"Hard picture cuts in this file (seconds): {rel or 'none found'}. Scene boundaries usually fall on them.\n"
        f"Characters already known from earlier parts (keep their ids, add new ones as C<n>): {known_txt}\n\n"
        "Return:\n"
        "- characters: id (C1, C2, ...), looks (how to recognise them on screen), role in the story, relations to others, name ONLY if it is "
        "actually spoken or shown (else empty), label_my: a short spoken-Burmese way a narrator would call this person, unique in this "
        "clip (e.g. အစ်မဖြစ်သူ, ညီမလေး, သူဌေးသား, မွေးစားညီမ, အိမ်ဖော်ကြီး).\n"
        f"- scenes: in time order, covering the whole file, SHORT moments of about 3 to 12 seconds each (a new scene at every new shot, "
        f"action or line of dialogue that matters; never one scene for a whole conversation); this file should give about "
        f"{max(6, round((part[1] - part[0]) / 6))} scenes. For each: start, end, place, who (ids), action (visible actions), dialogue_meaning "
        "(what is said and what it means, in English, short), emotion, importance 1 (filler) to 5 (key plot moment), skip=true for intro / "
        "logo / credits / ads / recap of an earlier episode.\n"
        "- story: summary, conflict, turning_points, ending (of THIS file).\n"
        "Describe only what is shown or said. Do not guess motives that are not shown; say 'unclear' instead.")


def _plan_prompt(analysis: dict, duration: float, target: float, n_beats: int, few: int = 0) -> str:
    again = (f"Your last plan had only {few} beats, far too few for {target:.0f} s of narration. " if few else "")
    return (again +
        "Plan a gripping narrated recap of a film clip from the scene notes below. Pick beats in this order of story roles: one hook, setup, "
        "escalation, twist (if the clip has one), ending. For each beat choose ONE contiguous source range of about 2 to 8 seconds of the "
        "clip (start and end in SECONDS from the clip start) whose picture best shows that moment, and write `evidence` (what is visible "
        "and said in that range, from the notes) and `point` (what this beat must tell the viewer).\n"
        f"Clip length: {duration:.1f} s. Target recap length: about {target:.0f} s of narration, so return EXACTLY {n_beats} beats "
        f"(never fewer than {max(3, n_beats - 2)}): 1 hook, 2-4 setup, most of them escalation, a twist only if the clip has one, 1-2 ending. "
        "A long scene can give several beats (different moments inside it).\n"
        "Rules: beats in TIME ORDER, ranges never overlap, no beat from scenes marked skip, no teaser from later in the clip, every key "
        "turning point and the ending must have a beat. Use only facts in the notes. Every beat tells something NEW: never two beats "
        "with the same point (e.g. several beats of one person watching); if the clip runs out of new events, return fewer beats, "
        "a shorter recap is better than a repeated one.\n\nNOTES:\n" + json.dumps(analysis, ensure_ascii=False))


def _script_prompt(analysis: dict, beats: list[dict], names: dict, cps: float) -> str:
    rows = [{"beat": b["beat"], "role": b.get("role"), "target_chars": int(BEAT_SECONDS * cps),
             "evidence": b.get("evidence"), "point": b.get("point")} for b in beats]
    return (
        "Write the Burmese narration for a story-recap video. First fill `cast`: for EVERY character id, the one Burmese way the narration "
        "calls them (a NAME below if given, else the notes' label_my, else a short unique description such as အစ်မဖြစ်သူ / ညီမလေး / "
        "သူဌေးသား). Use exactly that label every time the person is meant, so the viewer always knows who is who; never 'the woman' / "
        "'another woman' when two women are on screen. Then one line per beat, written from the WHOLE plan so the story flows from line "
        "to line. Each line is spoken over that beat's footage; aim for about `target_chars` characters (the voice plays fast, so a "
        "line that is much shorter leaves the picture without narration).\n"
        "Also write `hook`: ONE short spoken Burmese opening sentence (about 40-70 characters) that is said BEFORE the first line, written "
        "after reading the whole story: tease what is at stake or how far things will go (a secret, a danger, a deal that changes their "
        "lives, who will fall for whom), without giving the ending away, and ONLY with facts from the notes. No greeting. Examples of the "
        "shape (not the content): 'ဒီညစာစားပွဲက သူတို့ဘဝကို တစ်ခါတည်း ပြောင်းလဲသွားစေမယ်ဆိုတာ ဘယ်သူမှ မသိခဲ့ကြဘူး။' / "
        "'ငွေသန်းချီ ကမ်းလှမ်းချက်တစ်ခုနောက်မှာ ဘာတွေ ဖုံးကွယ်ထားလဲ။'\n"
        f"STYLE:\n{STYLE_NOTE}\n\nNAMES (use exactly these; ids map to the characters in the notes):\n{_names_text(names)}\n\n"
        "For every line also give `gloss`: a short English meaning of the line (for the editor to check).\n\n"
        "STORY NOTES:\n" + json.dumps({"characters": analysis.get("characters"), "story": analysis.get("story")}, ensure_ascii=False)
        + "\n\nBEATS:\n" + json.dumps(rows, ensure_ascii=False))


def _check_prompt(lines: list[dict], beats: list[dict], analysis: dict) -> str:
    rows = [{"beat": l["beat"], "line": l["text"], "gloss": l.get("gloss"), "evidence": beats[l["beat"]].get("evidence"),
             "point": beats[l["beat"]].get("point")} for l in lines]
    return (
        "Fact-check a Burmese recap narration against the notes about the video. For EVERY line compare it with its evidence and the scene "
        "notes. List each claim that is not supported: wrong person, invented name, invented relationship or motive, an event that is not "
        "shown, wrong order, an exaggeration that changes what happened. Dramatic wording is fine when the fact is right. Do not list style "
        "issues. An empty list means every line is supported.\n\nNOTES:\n"
        + json.dumps({"characters": analysis.get("characters"), "scenes": analysis.get("scenes"), "story": analysis.get("story")},
                     ensure_ascii=False) + "\n\nLINES:\n" + json.dumps(rows, ensure_ascii=False))


def _fix_prompt(lines: list[dict], issues: list[dict], beats: list[dict], names: dict) -> str:
    """`names` here = the cast labels (id -> Burmese label) so a rewritten line calls people the same way as the rest."""
    todo = sorted({i["beat"] for i in issues})
    rows = [{"beat": b, "line": next(l["text"] for l in lines if l["beat"] == b), "evidence": beats[b].get("evidence"),
             "problems": [f"{i['claim']}: {i['problem']}" for i in issues if i["beat"] == b]} for b in todo]
    return (
        "Rewrite these Burmese recap lines so every claim is supported by the evidence; keep the storyteller style, about the same length, "
        "and the same names. Remove or soften what is not supported, never invent a replacement fact.\n"
        f"STYLE:\n{STYLE_NOTE}\n\nNAMES:\n{_names_text(names)}\n\nLINES:\n" + json.dumps(rows, ensure_ascii=False)
        + "\n\nReturn every listed beat with `text` and an English `gloss`.")


class RealLLM:
    """Gemini through text_models.generate (backup models, busy / quota handling) and the Files API for the video."""

    def __init__(self):
        from gemini_tts import get_text_client
        self.client = get_text_client()
        self.requests = 0
        model = os.getenv("STORY_MODEL", "").strip()
        import text_models
        self.order = ([model] + [m for m in text_models.models() if m != model]) if model else None

    def _json(self, contents, schema, label, temperature=0.4, media_low=False):
        from google.genai import types
        import gemini_dub
        import text_models

        def call(model, thinking):
            self.requests += 1
            cfg = dict(response_mime_type="application/json", response_schema=schema, temperature=temperature,
                       safety_settings=gemini_dub._safety_settings(types), **text_models.thinking_off(types, thinking))
            if media_low:
                cfg["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_LOW
            resp = self.client.models.generate_content(model=model, contents=contents, config=types.GenerateContentConfig(**cfg))
            raw = resp.text or ""
            if not raw.strip():
                raise ValueError("empty answer from Gemini")
            return json.loads(raw)
        return text_models.generate(call, label=label, order=self.order)[0]

    def watch(self, path: str, part: tuple, total: float, cuts: list[float], known: list[dict]) -> dict:
        from google.genai import types
        up = self.client.files.upload(file=path, config={"mime_type": "video/mp4"})
        try:
            deadline = time.monotonic() + 900
            while getattr(up.state, "name", str(up.state)) != "ACTIVE":
                if getattr(up.state, "name", "") == "FAILED" or time.monotonic() > deadline:
                    raise RuntimeError("Gemini could not process the video file.")
                time.sleep(3)
                up = self.client.files.get(name=up.name)
            video = types.Part(file_data=types.FileData(file_uri=up.uri, mime_type=up.mime_type),
                               video_metadata=types.VideoMetadata(fps=WATCH_FPS))
            return self._json([video, _watch_prompt(part, total, cuts, known)], ANALYSIS_SCHEMA, f"story watch {mmss(part[0])}",
                              temperature=0.2, media_low=True)
        finally:
            try:
                self.client.files.delete(name=up.name)
            except Exception:
                pass

    def plan(self, analysis, duration, target, n_beats, few=0):
        return self._json(_plan_prompt(analysis, duration, target, n_beats, few), PLAN_SCHEMA, "story plan")["beats"]

    def script(self, analysis, beats, names, cps):
        return self._json(_script_prompt(analysis, beats, names, cps), SCRIPT_SCHEMA, "story script", temperature=0.7)

    def check(self, lines, beats, analysis):
        return self._json(_check_prompt(lines, beats, analysis), CHECK_SCHEMA, "story fact check", temperature=0.0)["issues"]

    def fix(self, lines, issues, beats, names):
        schema = {"type": "object", "properties": {"lines": SCRIPT_SCHEMA["properties"]["lines"]}, "required": ["lines"]}
        return self._json(_fix_prompt(lines, issues, beats, names), schema, "story fix", temperature=0.4)["lines"]

    def rewrite(self, items):
        import fit_text
        self.requests += max(1, math.ceil(len(items) / fit_text.BATCH_LINES))
        return fit_text.rewrite_many(items, "my")


FAKE_WORDS = ["ဒီည", "သူမ", "အိမ်ပြန်လာတယ်။", "ဒါပေမဲ့", "တံခါးက", "ပွင့်နေတယ်။", "အထဲမှာ", "တစ်ယောက်ယောက်", "စောင့်နေတယ်။",
              "သူ", "ဘာမှ", "မသိသေးဘူး။", "ရုတ်တရက်", "ဖုန်းမြည်လာတယ်။"]


def fake_line(chars: int, seed: int = 0) -> str:
    words, n = [], seed
    while sum(len(w) + 1 for w in words) < chars:
        words.append(FAKE_WORDS[n % len(FAKE_WORDS)])
        n += 1
    return " ".join(words) or FAKE_WORDS[0]


class FakeLLM:
    """Dry run: deterministic answers shaped like Gemini's (no network). The first fact check flags one line, so the fix path runs."""

    def __init__(self):
        self.requests = 0
        self.checked = 0

    def watch(self, path, part, total, cuts, known):
        self.requests += 1
        length = part[1] - part[0]
        marks = [0.0] + [c - part[0] for c in cuts if part[0] < c < part[1]] + [length]
        if len(marks) < 4:
            marks = [length * k / 6 for k in range(7)]
        scenes = [{"start": mmss(a), "end": mmss(b), "place": "room", "who": ["C1"] if k % 2 else ["C1", "C2"],
                   "action": f"action {k}", "dialogue_meaning": f"talk {k}", "emotion": "tense", "importance": 1 + (k * 3) % 5,
                   "skip": k == 0 and part[0] == 0} for k, (a, b) in enumerate(zip(marks, marks[1:])) if b - a > 0.5]
        chars = known or [{"id": "C1", "looks": "young woman, red coat", "role": "lead", "relations": "sister of C2", "name": ""},
                          {"id": "C2", "looks": "older man", "role": "rival", "relations": "", "name": ""}]
        return {"characters": chars, "scenes": scenes,
                "story": {"summary": "fake summary", "conflict": "fake conflict", "turning_points": ["tp"], "ending": "fake end"}}

    def plan(self, analysis, duration, target, n_beats, few=0):
        self.requests += 1
        scenes = sorted((s for s in analysis["scenes"] if not s["skip"]), key=lambda s: (-s["importance"], s["start"]))[:n_beats]
        scenes.sort(key=lambda s: s["start"])
        roles = ["hook"] + ["setup"] * 2 + ["escalation"] * max(0, len(scenes) - 5) + ["twist", "ending"]
        return [{"role": roles[min(k, len(roles) - 1)] if k < len(scenes) - 1 else "ending", "start": s["start"],
                 "end": min(s["end"], s["start"] + 9), "evidence": s["action"], "point": s["dialogue_meaning"]} for k, s in enumerate(scenes)]

    def script(self, analysis, beats, names, cps):
        self.requests += 1
        lines = [{"beat": b["beat"], "text": fake_line(int((b["end"] - b["start"]) * cps * (0.6 + 0.3 * (b["beat"] % 3))), b["beat"]),
                  "gloss": f"line {b['beat']}"} for b in beats]
        if lines:
            lines[-1]["text"] += " C2 ကတော့"      # a spoken id, replaced by the cast label without a request
        return {"cast": [{"id": "C1", "label": "အစ်မဖြစ်သူ"}, {"id": "C2", "label": "သူဌေးသား"}], "lines": lines,
                "hook": "ဒီညက အစ်မဖြစ်သူရဲ့ ဘဝကို ပြောင်းလဲသွားစေမယ်။"}

    def check(self, lines, beats, analysis):
        self.requests += 1
        self.checked += 1
        return [{"beat": lines[0]["beat"], "claim": "invented motive", "problem": "not shown"}] if self.checked == 1 and lines else []

    def fix(self, lines, issues, beats, names):
        self.requests += 1
        return [{"beat": i["beat"], "text": next(l["text"] for l in lines if l["beat"] == i["beat"]) + " ပါတယ်။", "gloss": "fixed"}
                for i in issues]

    def rewrite(self, items):
        self.requests += 1
        return {it["id"]: fake_line(int(it["target_chars"]), it["id"]) for it in items}


# ---------- the run ----------

class StoryRun:
    def __init__(self, clip: str, out_dir: str, minutes: float = 3.0, voice: str = "su",
                 names: dict | None = None, soft_tone: bool = False, dry_run: bool = False, redo: str | None = None,
                 resolution: int = 720, log=print, job_id: str | None = None, on_step=None):
        self.clip, self.out = os.path.abspath(clip), os.path.abspath(out_dir)
        self.minutes, self.quality, self.names = minutes, "standard", names or {}   # Nara voices only (owner, 2026-12-06)
        self.soft_tone, self.dry_run, self.resolution, self.log = soft_tone, dry_run, resolution, log
        os.makedirs(self.out, exist_ok=True)
        self.work = os.path.join(self.out, "_work")
        os.makedirs(self.work, exist_ok=True)
        self.redo_from = STEPS.index(redo) if redo else len(STEPS)
        self.llm = FakeLLM() if dry_run else RealLLM()
        self.voice = self._resolve_voice(voice)
        import pipeline
        # In the app (job_id set: a video job, owner 2026-12-06) Cancel and the time limit work as for any video and the tokens are counted on
        # the job; on the command line there is no job row, so the cancel check is switched off for this process only.
        self.job_id, self.on_step = job_id, on_step
        if not job_id:
            pipeline.check_cancelled = lambda *_a, **_k: None
        self.tempo = min(VOICE_TEMPO, pipeline.MAX_SPEEDUP_CAP)
        self.times: dict[str, float] = {}
        self.run_id = job_id or ("story_" + hashlib.sha1(self.clip.encode()).hexdigest()[:10])

    # -- voices --
    def _resolve_voice(self, voice: str) -> str:
        """Story mode is voiced ONLY with the Nara voices (our CPU, no voice cost; owner, 2026-12-06: no Azure, no Gemini voice).
        'su' = the first one. Accepts the id (nara:ko-banyar, ko-banyar) or the display name (Zayar, Hla Hla), also by its start."""
        if self.dry_run:
            return "Kore"   # the fake voice: tones (the Nara engine is not called in a dry run)
        import nara_tts
        import standard_voices
        cands = [(v["id"], v["name"]) for v in standard_voices.nara_list()]
        if not cands:
            raise SystemExit(f"No Nara voice models found in {nara_tts.model_dir()} (set NARA_MODEL_DIR, or run "
                             "python manage.py download-nara).")
        if not voice or voice == "su":
            return cands[0][0]
        key = voice.lower().replace(" ", "")
        exact = [i for i, n in cands if key in (i.lower(), n.lower().replace(" ", ""), i.lower().split(":")[-1])]
        if exact:
            return exact[0]
        start = [i for i, n in cands if n.lower().replace(" ", "").startswith(key) or i.lower().split(":")[-1].startswith(key)]
        if len(start) == 1:
            return start[0]
        raise SystemExit(f"Unknown voice '{voice}'. Story mode uses the Nara voices: " + ", ".join(f"{n} ({i})" for i, n in cands))

    # -- bookkeeping --
    def path(self, name: str) -> str:
        return os.path.join(self.out, name)

    def load(self, step: str, name: str):
        p = self.path(name)
        if STEPS.index(step) < self.redo_from and os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        return None

    def save(self, name: str, data):
        tmp = self.path(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path(name))
        return data

    def step(self, name: str, file: str, fn):
        got = self.load(name, file)
        if got is not None:
            self.log(f"[{name}] done before, kept ({file})")
            return got
        t0 = time.time()
        self.log(f"[{name}] ...")
        if self.on_step:
            self.on_step(name)   # the app: progress + stage text (raises when the video was cancelled / took too long)
        data = fn()
        self.times[name] = round(time.time() - t0, 1)
        self.log(f"[{name}] {self.times[name]}s")
        return self.save(file, data)

    # -- steps --
    def prepare(self) -> dict:
        info = recap_engine.probe_video(self.clip)
        dur = float(info["duration"])
        limit = MAX_VIDEO_MINUTES * 60
        if dur > limit + 1:
            raise SystemExit(f"The clip is {dur / 60:.1f} min; story mode takes at most {MAX_VIDEO_MINUTES:g} min (MAX_VIDEO_MINUTES).")
        cuts = scene_cuts.detect_cuts(self.clip)
        proxy = os.path.join(self.work, "proxy.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", self.clip, "-vf", f"scale=-2:'min({PROXY_HEIGHT},ih)'",
                        "-r", "12", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "64k", "-ac", "1",
                        "-movflags", "+faststart", proxy], check=True, timeout=1800)
        return {"clip": self.clip, "duration": dur, "width": info["width"], "height": info["height"], "fps": info["fps"],
                "cuts": cuts, "proxy": proxy, "proxy_mb": round(os.path.getsize(proxy) / 1e6, 2)}

    def watch(self, prep: dict) -> dict:
        dur, cuts = prep["duration"], prep["cuts"]
        n = max(1, math.ceil(dur / PART_SECONDS - 0.15))      # a 5:20 clip stays one part
        bounds = [(dur * k / n, dur * (k + 1) / n) for k in range(n)]
        characters: list[dict] = []
        scenes, stories = [], []
        for k, (a, b) in enumerate(bounds):
            if n == 1:
                part_path = prep["proxy"]
            else:
                part_path = os.path.join(self.work, f"proxy_part{k}.mp4")
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a:.3f}", "-i", prep["proxy"], "-t", f"{b - a:.3f}",
                                "-c", "copy", part_path], check=True, timeout=600)
            self.log(f"  watching part {k + 1}/{n} ({mmss(a)}-{mmss(b)})")
            got = self.llm.watch(part_path, (a, b), dur, cuts, characters)
            known = {c["id"] for c in characters}
            characters += [c for c in got.get("characters", []) if c.get("id") and c["id"] not in known]
            for c in got.get("characters", []):            # a later part may learn a name
                for old in characters:
                    if old["id"] == c.get("id") and c.get("name") and not old.get("name"):
                        old["name"] = c["name"]
            scenes += clean_scenes(got.get("scenes", []), dur, cuts, offset=a)
            stories.append(got.get("story", {}))
        story = stories[0] if len(stories) == 1 else {
            "summary": " ".join(s.get("summary", "") for s in stories), "conflict": stories[0].get("conflict", ""),
            "turning_points": [t for s in stories for t in s.get("turning_points", [])], "ending": stories[-1].get("ending", "")}
        return {"characters": characters, "scenes": sorted(scenes, key=lambda s: s["start"]), "story": story, "parts": len(bounds)}

    def plan(self, prep: dict, analysis: dict) -> dict:
        target = self.minutes * 60
        # one beat per 3 s of target, but never more beats than the clip has scenes (a thin ending was stretched into 4 repeats)
        events = sum(1 for sc in analysis.get("scenes", []) if not sc.get("skip"))
        n_beats = max(4, min(round(target / BEAT_SECONDS), events or 10**6))
        raw = self.llm.plan(analysis, prep["duration"], target, n_beats)
        beats = normalize_beats(raw, prep["duration"], prep["cuts"])
        asked_again = False
        if len(beats) < 0.6 * n_beats:      # the first real run got 5 of 15: ask once more, saying so
            self.log(f"  only {len(beats)} of {n_beats} beats: asking once more")
            raw2 = self.llm.plan(analysis, prep["duration"], target, n_beats, few=len(beats))
            beats2 = normalize_beats(raw2, prep["duration"], prep["cuts"])
            asked_again = True
            if len(beats2) > len(beats):
                raw, beats = raw2, beats2
        return {"target_seconds": target, "asked_beats": n_beats, "beats": beats, "dropped": len(raw) - len(beats), "asked_again": asked_again}

    def script(self, analysis: dict, plan: dict) -> dict:
        beats = plan["beats"]
        cps = STORY_CPS or NARA_CPS.get(self.voice, 14.5) * self.tempo
        answer = self.llm.script(analysis, beats, self.names, cps)
        got = {int(l["beat"]): l for l in answer["lines"] if str(l.get("text", "")).strip()}
        lines = [{"beat": b["beat"], "text": got[b["beat"]]["text"].strip(), "gloss": got[b["beat"]].get("gloss", "")}
                 for b in beats if b["beat"] in got]
        hook = " ".join(str(answer.get("hook") or "").split())   # kept apart until after the check (a fix never rewrites it with line 1)
        missing = [b["beat"] for b in beats if b["beat"] not in got]
        return {"lines": lines, "missing_beats": missing, "cast": cast_labels(analysis, answer.get("cast"), self.names), "cps": round(cps, 1),
                "hook": hook}

    def check(self, analysis: dict, plan: dict, script: dict) -> dict:
        beats = {b["beat"]: b for b in plan["beats"]}
        lines = [dict(l) for l in script["lines"]]
        if script.get("hook"):   # checked and fixed as its own line, said before the first line
            beats[HOOK_BEAT] = {"beat": HOOK_BEAT, "evidence": str(analysis.get("story", ""))[:1500],
                                "point": "hook: a teaser said before the first line; it must introduce who the people are and use only facts"}
            lines.insert(0, {"beat": HOOK_BEAT, "text": script["hook"], "gloss": "[hook]"})
        replaced = replace_ids(lines, script.get("cast") or cast_labels(analysis, None, self.names))
        rounds, issues = [], []
        for r in range(CHECK_ROUNDS + 1):
            issues = [i for i in self.llm.check(lines, beats, analysis)
                      if int(i.get("beat", -1)) in beats] + id_leaks(lines) + latin_words(lines) + \
                     intro_issues(lines, script.get("cast") or {})
            for i in issues:
                i["beat"] = int(i["beat"])
            rounds.append({"round": r, "issues": issues})
            if not issues or r == CHECK_ROUNDS:
                break
            fixed = {int(l["beat"]): l for l in self.llm.fix(lines, issues, beats,
                                                             script.get("cast") or self.names)
                     if str(l.get("text", "")).strip()}
            for l in lines:
                if l["beat"] in fixed:
                    l.update(text=fixed[l["beat"]]["text"].strip(), gloss=fixed[l["beat"]].get("gloss", l["gloss"]), fixed=True)
        hook = ""
        if lines and lines[0]["beat"] == HOOK_BEAT:   # said before the first line, over the first beat's footage (the edit extends it)
            hook = lines.pop(0)["text"]
            if lines:
                lines[0] = dict(lines[0], text=f"{hook} {lines[0]['text']}", gloss="[hook] " + lines[0]["gloss"])
        return {"lines": lines, "rounds": rounds, "doubtful": issues, "ids_replaced": replaced, "hook": hook}

    def _voice_lines(self, texts: list[str], tag: str) -> list[dict]:
        """Voice texts (clip cache by text + voice, so an unchanged line is never voiced twice). -> [{path, seconds}]"""
        import pipeline
        import storage
        clips = os.path.join(self.work, "clips")
        os.makedirs(clips, exist_ok=True)
        chooser = None     # Nara (or the fake voice in a dry run): no voice-service model to choose
        # captions keep the written text; every voice engine says it the spoken way itself (spoken_burmese.py, applied once there)
        names = [pipeline.clip_name(t, pipeline.clip_voice(self.voice)) for t in texts]
        paths = [os.path.join(clips, n) for n in names]
        todo = [i for i, p in enumerate(paths) if not (os.path.exists(p) or storage.fetch_clip(names[i], p))]
        if todo:
            self.log(f"  voicing {len(todo)} of {len(texts)} lines ({tag}, voice {self.voice})")
            pipeline.voice_many([texts[i] for i in todo], [paths[i] for i in todo], self.voice,
                                duration_model.default_for(self.quality, self.voice), self.job_id, chooser=chooser)
        return [{"path": p, "seconds": round(media_duration(p), 3)} for p in paths]

    def voice_step(self, checked: dict) -> dict:
        lines = checked["lines"]
        got = self._voice_lines([l["text"] for l in lines], "first pass")
        return {"voice": self.voice, "tempo": self.tempo, "lines": [dict(l, **g) for l, g in zip(lines, got)]}

    def fit(self, plan: dict, voiced: dict) -> dict:
        beats = {b["beat"]: b for b in plan["beats"]}
        lines = [dict(l) for l in voiced["lines"]]
        report = []
        order = [beats[l["beat"]] for l in lines]
        duration = max((b["end"] for b in plan["beats"]), default=0.0)
        for r in range(FIT_ROUNDS):
            items = []
            for k, l in enumerate(lines):
                b = order[k]
                eff = l["seconds"] / self.tempo + LINE_GAP
                room = fit_room(order, k, duration)
                # Story mode: a SHORT line is fine (the edit trims its footage, no dead air, no padding: runs 2-3 padded 20 of 22 lines).
                # Only a line the edit cannot hold (all free footage around it at the slowest speed + the 1 s freeze) is shortened.
                if eff > room * (1 + FIT_MISS):
                    items.append({"id": k, "source": b.get("evidence", ""), "current": l["text"], "mode": "shorten",
                                  "target_chars": max(6, int(len(l["text"]) * room / eff))})
            report.append({"round": r, "missed": [{"line": it["id"], "mode": it["mode"]} for it in items]})
            if not items:
                break
            new = self.llm.rewrite(items)
            changed = [k for k, t in new.items() if t.strip() and t.strip() != lines[k]["text"]]
            if not changed:
                break
            for k in changed:
                lines[k]["text"] = new[k].strip()
            got = self._voice_lines([lines[k]["text"] for k in changed], f"fit round {r + 1}")
            for k, g in zip(changed, got):
                lines[k].update(g, refit=True)
        return {"lines": lines, "rounds": report}

    def edit(self, prep: dict, plan: dict, fitted: dict) -> dict:
        beats = {b["beat"]: b for b in plan["beats"]}
        rows = [dict(beats[l["beat"]], text=l["text"]) for l in fitted["lines"]]
        import pipeline
        scenes, warns = plan_story_timeline(rows, [l["seconds"] for l in fitted["lines"]], prep["duration"], self.tempo,
                                            max_tempo=pipeline.MAX_SPEEDUP_CAP)
        return {"scenes": [asdict(s) for s in scenes], "warnings": warns}

    def render(self, prep: dict, fitted: dict, timeline: dict) -> dict:
        import pipeline
        from subtitle_detect import detect_text_regions, sizes_to_pixels, subtitle_scan, to_pixels
        scenes = [recap_engine.Scene(**s) for s in timeline["scenes"]]
        info = recap_engine.probe_video(self.clip)
        fx = dict(blur_subtitles=True, captions=True, caption_phrases=True, out_size=pipeline._out_size("original", info, self.resolution))
        try:
            found = detect_text_regions(self.clip, prep["duration"])
            fx["watermark_rects"] = [to_pixels(r, info["width"], info["height"], 0.01, 0.005) for r in found.get("watermarks", [])]
            if found["subtitle"]:
                fx["subtitle_rect"] = to_pixels(found["subtitle"], info["width"], info["height"])
                if found.get("line_height"):
                    fx["caption_px"] = int(found["line_height"] * info["height"] * pipeline.CAPTION_SIZE_FACTOR)
                wins, sizes = subtitle_scan(self.clip, prep["duration"], found["subtitle"])
                if wins is not None and (found.get("presence") or 0) < pipeline.ALWAYS_SUBTITLE_SHARE:
                    fx["subtitle_windows"] = wins
                if sizes:   # the blur box fits the subtitle on screen (owner 2026-12-12)
                    fx["subtitle_sizes"] = sizes_to_pixels(sizes, info["width"], info["height"])
            self.log(f"  source subtitles: {found['subtitle']}, watermarks blurred: {len(fx['watermark_rects'])}")
        except Exception as exc:
            self.log(f"  subtitle detection failed ({exc}); no blur")
        segments = [{"start": s.src_start, "translated_text": l["text"], "audio_path": l["path"], "audio_dur": l["seconds"]}
                    for s, l in zip(scenes, fitted["lines"])]
        out_mp4, out_srt = self.path("recap.mp4"), self.path("recap.srt")
        eff = recap_engine.EffectOptions(**fx)
        res = recap_engine.render(self.clip, segments, scenes, eff, out_mp4, self.work, "story")
        W, H = eff.out_size or (info["width"], info["height"])
        fits = recap_engine.phrase_fit(eff, W, info["width"], info["height"], H)
        recap_engine.write_srt(res["cues"], out_srt)
        if self.soft_tone:
            from audio_tools import make_soft_tone, mix_music
            tone = os.path.join(self.work, "tone.wav")
            make_soft_tone(tone, res["duration"])
            mix_music(out_mp4, tone)
        total = res["duration"]
        speech = sum(s.audio_len for s in scenes)
        chars = sum(nonspace_chars(l["text"]) for l in fitted["lines"])
        gaps = [round(b.out_start - (a.out_start + a.audio_len), 3) for a, b in zip(scenes, scenes[1:])]
        return {"video": out_mp4, "srt": out_srt, "seconds": round(total, 2), "lines": len(scenes), "captions": len(res["cues"]),
                "chars_per_second_speech": round(chars / max(speech, 0.1), 1), "chars_per_second_video": round(chars / max(total, 0.1), 1),
                "reference_chars_per_second": REFERENCE_CPS, "max_gap": max(gaps, default=0.0),
                "sped_up_picture": sum(1 for s in scenes if s.video_speed > 1.001), "slowed_picture": sum(1 for s in scenes if s.video_speed < 0.999),
                "frozen": sum(1 for s in scenes if s.freeze > 0.01), "subtitle_blur": bool(fx.get("subtitle_rect")), "watermarks_blurred": len(fx.get("watermark_rects", [])),
                "captions_one_line": sum(1 for c in res["cues"] if fits(c[2])), "longest_caption_s": round(max((b - a for a, b, _ in res["cues"]), default=0), 2)}

    def write_script_md(self, plan: dict, lines: list[dict], title: str = "Script"):
        beats = {b["beat"]: b for b in plan["beats"]}
        rows = [f"# {title}\n", "| # | Role | Source | Burmese | English gloss |", "|---|---|---|---|---|"]
        for l in lines:
            b = beats[l["beat"]]
            rows.append(f"| {l['beat']} | {b.get('role', '')} | {mmss(b['start'])}-{mmss(b['end'])} | {l['text']} | {l.get('gloss', '')} |")
        with open(self.path("script.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")

    def run(self) -> dict:
        import usage
        usage.install()
        if not self.job_id:   # in the app the job's own usage record is already running
            usage.start(self.run_id)
        t0 = time.time()
        prep = self.step("prepare", "prepare.json", self.prepare)
        analysis = self.step("watch", "analysis.json", lambda: self.watch(prep))
        plan = self.step("plan", "plan.json", lambda: self.plan(prep, analysis))
        script = self.step("script", "script.json", lambda: self.script(analysis, plan))
        self.write_script_md(plan, script["lines"])
        checked = self.step("check", "check.json", lambda: self.check(analysis, plan, script))
        self.write_script_md(plan, checked["lines"], "Script (after the fact check)")
        voiced = self.step("voice", "voice.json", lambda: self.voice_step(checked))
        fitted = self.step("fit", "fit.json", lambda: self.fit(plan, voiced))
        self.write_script_md(plan, fitted["lines"], "Script (final, as voiced)")
        timeline = self.step("edit", "timeline.json", lambda: self.edit(prep, plan, fitted))
        rendered = self.step("render", "render.json", lambda: self.render(prep, fitted, timeline))
        used = usage.snapshot(self.run_id)
        try:
            cost = usage.cost_thb(used)
        except Exception as exc:
            cost = {"error": str(exc)}
        summary = {"run_seconds": round(time.time() - t0, 1), "step_seconds": self.times, "requests": getattr(self.llm, "requests", 0),
                   "dry_run": self.dry_run, "voice": self.voice, "quality": self.quality, "tempo": self.tempo,
                   "doubtful_lines": checked.get("doubtful", []), "timeline_warnings": timeline.get("warnings", []),
                   "result": rendered, "usage": used, "cost": cost}
        return self.save("summary.json", summary)
