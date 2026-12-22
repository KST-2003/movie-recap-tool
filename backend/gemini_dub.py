"""Gemini-based transcribe + translate. Long audio is cut at silences and processed in parallel."""
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from gemini_tts import get_text_client as _get_client
import text_models

MODEL = text_models.primary()   # first choice; backups in text_models.models() (GEMINI_TEXT_MODELS)
# 50 s (was 75): a real 215 s film was cut 0-102 s (music left no silence near 75 s) and Gemini stopped writing lines after
# 67 s of that long part, in two runs: 36 lines. With 50 s parts the same film gave 60 lines and nothing was missing (2026-12-01).
CHUNK_SECONDS = float(os.getenv("GEMINI_DUB_CHUNK_SECONDS", "50"))
THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "0"))  # 0 = no hidden reasoning: several times faster
WORKERS = int(os.getenv("GEMINI_DUB_WORKERS", "6"))
CHECK_EVERY = 3.0   # seconds between check() calls while the parts run
LANGUAGE_NAMES = {"my": "Burmese (Myanmar)", "en": "English", "th": "Thai", "zh": "Chinese"}

SCHEMA = {
    "type": "object",
    "properties": {
        "source_language": {"type": "string"},
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "source_text": {"type": "string"},
                    "translated_text": {"type": "string"},
                },
                "required": ["start", "end", "source_text", "translated_text"],
            },
        },
    },
    "required": ["segments"],
}


def _run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=timeout)


def _duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return float(out.stdout.strip())


def _silence_midpoints(path: str) -> list[float]:
    proc = subprocess.run(
        ["ffmpeg", "-i", path, "-af", "silencedetect=noise=-30dB:d=0.2", "-f", "null", "-"],
        capture_output=True, text=True, timeout=300,
    )
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    return [(a + b) / 2 for a, b in zip(starts, ends)]


def _plan_chunks(path: str, total: float) -> list[tuple[float, float]]:
    """Cut points at silences near every CHUNK_SECONDS so no sentence is split in half."""
    if total <= CHUNK_SECONDS * 1.3:
        return [(0.0, total)]
    silences = _silence_midpoints(path)
    # Never cut close to the end: a silence 0.4 s before the end of a 65 s video once made a 0.4 s last piece, Gemini answered
    # "file or media data is empty, corrupted, or malformed" and the retries used up a Free user's key (2026-12-21, job 223ce923bba6).
    tail = CHUNK_SECONDS * 0.3
    cuts, cur = [], 0.0
    while total - cur > CHUNK_SECONDS * 1.3:
        target = cur + CHUNK_SECONDS
        window = [s for s in silences if cur + CHUNK_SECONDS * 0.6 <= s <= min(cur + CHUNK_SECONDS * 1.4, total - tail)]
        cur = min(window, key=lambda s: abs(s - target)) if window else target
        cuts.append(cur)
    bounds = [0.0] + cuts + [total]
    if len(bounds) > 2 and bounds[-1] - bounds[-2] < tail:   # safety net: a short last piece joins the one before
        del bounds[-2]
    return list(zip(bounds[:-1], bounds[1:]))


EMOTIONS = {  # emotion tag from the transcript -> how the TTS is asked to speak ("Say <adverb>: ...")
    "neutral": None, "happy": "cheerfully", "sad": "sadly", "angry": "angrily", "fearful": "fearfully",
    "surprised": "with surprise", "excited": "excitedly", "tender": "softly and warmly", "whisper": "in a whisper",
}
SCHEMA_FULL = json.loads(json.dumps(SCHEMA))
_props = SCHEMA_FULL["properties"]["segments"]["items"]["properties"]
_props.update({
    "speaker": {"type": "string"},      # S1, S2 ... the same person keeps the same label inside this audio
    "gender": {"type": "string", "enum": ["male", "female", "unknown"]},
    "age": {"type": "string", "enum": ["child", "young", "adult", "elderly"]},
    "voice": {"type": "string"},        # 3-6 words on how this voice sounds (deep, raspy, bright ...): used to match speakers across parts
    "emotion": {"type": "string", "enum": list(EMOTIONS)},
})
SCHEMA_FULL["properties"]["segments"]["items"]["required"] += ["speaker", "gender", "emotion"]

CPS = float(os.getenv("BURMESE_CPS", "10"))  # Burmese characters a TTS voice reads per second (calibrate with real clips)
MAX_CUT_HINTS = 120
# Tone for the Burmese narration. Override with DUB_STYLE_NOTE in .env to tune it without touching code.
DEFAULT_STYLE = (
    "Write like a popular Myanmar movie-recap storyteller: spoken, colloquial Burmese (sentence endings like "
    "တယ် / ပါတယ်, not literary သည် / ၏), warm, vivid and gripping, as if telling the story to a friend. "
    "Use natural connecting words (then, but, suddenly, because of that) so the lines flow into each other."
)
STYLE_NOTE = os.getenv("DUB_STYLE_NOTE", DEFAULT_STYLE)
# Style anchors: lines from an APPROVED human translation of a Thai recap (owner's reference video, 2026-11-19). They show the register we want: compact,
# vivid, everyday storyteller Burmese that keeps every detail. A real run with them kept Gemini's meaning and made the wording closer to the approved text.
# DUB_STYLE_EXAMPLES in .env replaces them (an empty value switches the examples off).
DEFAULT_EXAMPLES = (
    "สองพี่น้องพยายามทำลายโอกาสตัวเองในงานเลี้ยงดูตัว -> ညီအစ်မနှစ်ယောက်က ကြင်ဖက်ရွေးပွဲမှာ အခွင့်အရေးပျက်အောင် လုပ်ကြတယ်။\n"
    "โดยน้องสาวฉีกกินขาหมูอย่างเอร็ดอร่อย ขณะที่พี่สาวคอยตักอาหารใส่จานให้ไม่หยุด -> ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။\n"
    "พวกเธอคิดว่ายิ่งมารยาทบนโต๊ะอาหารแย่เท่าไหร่ ก็ยิ่งไม่มีใครอยากเลือกพวกเธอมากเท่านั้น -> စားသောက်ပုံယဉ်ကျေးမှု ဆိုးလေလေ ဘယ်သူမှ မရွေးလေလေ ဖြစ်မယ်လို့ သူတို့တွေ ထင်ထားကြတယ်။"
)
STYLE_EXAMPLES = os.getenv("DUB_STYLE_EXAMPLES", DEFAULT_EXAMPLES)


FULL_TONE = (
    "Translate for a Burmese audience that will HEAR this as a dubbed film: natural, neutral, everyday spoken Burmese "
    "that a real person would say in exactly this situation, with the right politeness level for who is talking to whom "
    "(keep each pair of characters consistent in how they address each other). Translate the MEANING and the intent, "
    "never word by word: no stiff literal phrases, no calques of foreign idioms, slang, insults or metaphors. Ask yourself: "
    "'how would a native Burmese speaker say this in this scene?' and write that. Examples of what NOT to do: rendering "
    "'it is miserable / I am struggling' as a bare literal word like ဆင်းရဲတယ်, rendering 'these people' as a cold label "
    "like ဒီလူတွေ, or rendering 'struggling like a dog' word for word as ခွေးလိုရုန်းရ - nobody talks like that. Say what is "
    "meant in plain natural Burmese instead. Keep strong language realistic but not crude. Each character speaks in the "
    "first person, as themselves (there is no narrator)."
)


def _cut_hint(cuts):
    if not cuts:
        return ""
    shown = ", ".join(f"{c:.1f}" for c in cuts[:MAX_CUT_HINTS])
    return f"\nSCENE CUTS in the picture, at these seconds from the start of this audio: {shown}."


def _roster_text(roster: dict) -> str:
    people = "; ".join(f"{sid} = {v.get('gender', '?')}, {v.get('age', 'adult')}, {v.get('voice', '')}" for sid, v in roster.items())
    return ("SPEAKERS: this audio is one part of a longer film. The speakers of the WHOLE film are: " + people + ". Label every "
            "segment with the id of the person who says it, judging by how the voice sounds (use ONLY these ids; use OTHER only "
            "if a voice is clearly none of them). The same person must always get the same id. ")


def _prompt_full(target: str, cuts: list[float] | None = None, roster: dict | None = None) -> str:
    return (
        "This audio is from a film or series with several characters speaking. Transcribe all spoken dialogue into "
        "segments with precise start/end times in seconds from the start of this audio, then translate each segment "
        "into " + target + " for a dubbed voice-over. Skip music, sound effects and silence. Segments must not overlap "
        "and must be in chronological order. Also report the source language as an ISO code.\n"
        + (_roster_text(roster) if roster else
           "SPEAKERS: give every segment a speaker label (S1, S2, ...): the same person always keeps the same label inside "
           "this audio and different people get different labels, even when they sound alike. Also give the speaker's "
           "gender, age group and a 3-6 word description of how their voice sounds. ")
        + "Also give the emotion of each line (neutral, happy, sad, angry, fearful, surprised, excited, tender, "
        "whisper); use neutral unless the emotion is clearly audible.\n"
        "MEANING FIRST: keep every fact, name, number and intention; never invent, skip or soften meaning. Names stay "
        "consistent. Each translated_text is a complete sentence (or clause) that makes sense in the conversation. Never "
        "cut a sentence in the middle; split overly long sentences at natural pauses.\n"
        f"TRANSLATION STYLE: {FULL_TONE}\n"
        "LENGTH: the line is spoken inside its own time slot (end - start). Match the source speech length: about "
        f"{CPS:g} characters per second of slot, at most {CPS * 1.3:g}; shorter wording is fine, dropping meaning is not.\n"
        "PUNCTUATION: a period (။) after every sentence and commas at natural breath points (the voice pauses on them)."
        + _cut_hint(cuts)
    )


def _prompt(target: str, cuts: list[float] | None = None, mode: str = "recap", roster: dict | None = None) -> str:
    if mode == "full":
        return _prompt_full(target, cuts, roster)
    text = (
        "This audio is the narration of a fast-cut recap video (the picture changes every 1-3 seconds). "
        "Transcribe all spoken dialogue into segments with precise start/end times in seconds from the start of "
        "this audio, then translate each segment into " + target + " for a voice-over. Skip music and silence. "
        "Segments must not overlap and must be in chronological order. Also report the source language as an ISO code.\n"
        "MEANING FIRST: translate what is actually said. Keep every key fact, action, name, number and cause/effect; "
        "never invent, skip or change the meaning, and do not soften or exaggerate it. Names must stay consistent "
        "across all segments. Each translated_text must be a complete, grammatical sentence (or clause) that makes "
        "sense on its own and also reads naturally after the previous line. Never cut a sentence in the middle.\n"
        f"TONE: {STYLE_NOTE}\n"
        + (("STYLE EXAMPLES from an approved human translation of another recap (source -> Burmese). Match THIS voice: compact, vivid, everyday storyteller "
            "Burmese that keeps every detail (the examples show the register only; translate the real audio, never copy them):\n" + STYLE_EXAMPLES + "\n") if STYLE_EXAMPLES.strip() else "")
        +         "SEGMENTS AND LENGTH: a segment is one natural phrase or clause of about 1.5-3 seconds, ending at a pause or sentence end (do not merge "
        "several sentences into one long segment). Translate EVERYTHING that is said; do NOT shorten or summarise to fit the time. The voice is "
        "sped up and the picture slowed a little later, and a separate step trims only if a line is really too long. So choose compact, natural wording "
        "(no filler, no padding, no repeated words), aiming at roughly "
        f"{CPS * 1.5:g} characters per second of the segment, but never at the cost of a fact, a name, an adjective, a number or a cause/effect: "
        "meaning wins over length. A sentence may continue over several segments (the next segment can start mid-sentence), like a good subtitle file.\n"
        "NATURAL WORDS: use the everyday word a native speaker would say out loud; avoid bookish connectors (ကာ, သဖြင့်, ၍), rare literary words and word-for-word "
        "translations of Thai / Chinese phrases.\n"
        "BOUNDARIES: end a segment at a natural pause or sentence end, preferring a moment that coincides with a "
        "scene cut. Never merge several sentences into one long segment.\n"
        "PUNCTUATION: use proper punctuation: a period (။) at the end of each sentence and commas at natural breath "
        "points, because the TTS voice pauses on them."
    )
    return text + _cut_hint(cuts)


class Stopped(Exception):
    """The caller's check() stopped the transcription (Cancel / the video's time limit): parts still running make no new requests."""


TINY_PIECE_SECONDS = 3.0   # an unreadable piece shorter than this is left out instead of failing the video


class _Blocked(RuntimeError):
    """Gemini answered with nothing (blocked / cut off) every time for this piece of audio."""


def _safety_settings(types):
    """Film dialogue (fights, crime, romance) must not be refused: switch the adjustable safety filters off."""
    cats = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT",
            "HARM_CATEGORY_DANGEROUS_CONTENT")
    return [types.SafetySetting(category=c, threshold="BLOCK_NONE") for c in cats]


def _dub_chunk(audio_path: str, offset: float, target: str, attempts: int, cuts: list[float] | None = None,
               mode: str = "recap", chunk_no=0, depth: int = 0, skipped: list | None = None,
               roster: dict | None = None, stop: threading.Event | None = None, hint=None) -> tuple[str | None, list[dict]]:
    """One piece of audio -> (language, segments). If Gemini keeps refusing it (empty answer), the piece is cut in two
    and each half is tried again (up to 2 levels, down to ~25 s); a piece that is still refused is skipped and reported
    in `skipped` ((start, end) seconds) instead of failing the whole video."""
    try:
        return _dub_piece(audio_path, offset, target, attempts, cuts, mode, chunk_no, roster, stop, hint)
    except text_models.BadMedia as exc:
        # Gemini cannot read this audio at all. Asking again (or another model) gives the same answer and only spends requests.
        length = _duration(audio_path)
        if length < TINY_PIECE_SECONDS:   # a sliver of audio (no speech fits in it): drop it quietly
            print(f"  part {offset:.1f}-{offset + length:.1f}s too short for Gemini ({length:.2f}s); left out", flush=True)
            return None, []
        raise RuntimeError(f"Gemini transcription failed: Gemini could not read the audio of part {chunk_no} ({exc})") from exc
    except _Blocked as exc:
        length = _duration(audio_path)
        if depth >= 2 or length < 25:
            print(f"  part {offset:.0f}-{offset + length:.0f}s refused by Gemini ({exc}); skipped", flush=True)
            if skipped is not None:
                skipped.append((offset, offset + length))
            return None, []
        print(f"  part {offset:.0f}-{offset + length:.0f}s refused by Gemini; trying it as two halves", flush=True)
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            for k, (a, b) in enumerate([(0.0, length / 2), (length / 2, length)]):
                piece = os.path.join(tmp, f"half{k}.mp3")
                _run(["ffmpeg", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", audio_path, "-c", "copy", piece])
                results.append(_dub_chunk(piece, offset + a, target, attempts,
                                          [c - a for c in cuts or [] if a <= c < b], mode, f"{chunk_no}{'ab'[k]}",
                                          depth + 1, skipped, roster, stop, hint))
        return next((lang for lang, _ in results if lang), None), [s for _, segs in results for s in segs]


def _dub_piece(audio_path: str, offset: float, target: str, attempts: int,
               cuts: list[float] | None = None, mode: str = "recap", chunk_no=0,
               roster: dict | None = None, stop: threading.Event | None = None, hint=None) -> tuple[str | None, list[dict]]:
    from google.genai import types
    if stop is not None and stop.is_set():
        raise Stopped()
    schema = SCHEMA_FULL if mode == "full" else SCHEMA
    if mode == "full" and roster:   # speaker must be one of the film's known ids (or OTHER)
        schema = json.loads(json.dumps(SCHEMA_FULL))
        schema["properties"]["segments"]["items"]["properties"]["speaker"] = {"type": "string", "enum": list(roster) + ["OTHER"]}

    client = _get_client()
    uploaded = client.files.upload(file=audio_path, config={"mime_type": "audio/mpeg"})
    try:
        note = ""
        if hint is not None:   # the burned-in subtitles of this part, read while Google processes the upload (subtitle_text.py)
            try:
                note = hint(offset, offset + _duration(audio_path)) or ""
            except Exception as exc:   # a hint is a nicety: never fail a part for it
                print(f"  part {chunk_no}: subtitle text not used ({exc})", flush=True)
        deadline = time.monotonic() + 600
        while getattr(uploaded.state, "name", str(uploaded.state)) == "PROCESSING":
            if time.monotonic() > deadline:
                raise TimeoutError("Gemini file processing timed out.")
            time.sleep(1)
            uploaded = client.files.get(name=uploaded.name)
        contents = [uploaded, _prompt(target, cuts, mode, roster) + note]

        def ask(model, thinking):
            if stop is not None and stop.is_set():   # the video was cancelled / stopped: no more requests for it
                raise Stopped()
            response = client.models.generate_content(
                model=model, contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=schema,
                    temperature=0.2, safety_settings=_safety_settings(types), **text_models.thinking_off(types, thinking)),
            )
            raw = response.text
            if not raw or not raw.strip():   # blocked / cut off / empty answer: say why, then ask again
                cand = (getattr(response, "candidates", None) or [None])[0]
                why = getattr(cand, "finish_reason", None) or getattr(getattr(response, "prompt_feedback", None), "block_reason", None)
                raise ValueError(f"empty answer from Gemini (reason: {why})")
            return json.loads(raw)

        try:
            data, _ = text_models.generate(ask, label=f"transcription part {chunk_no}", tries=max(2, min(attempts, 3)))
        except text_models.EmptyAnswer as exc:
            raise _Blocked(str(exc)) from exc
        except text_models.BadMedia:
            raise
        except RuntimeError as exc:
            raise RuntimeError(f"Gemini transcription failed: {exc}") from exc
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass
    segments = []
    for s in data.get("segments", []):
        text = (s.get("translated_text") or "").strip()
        if note and text and target.startswith("Burmese") and text[-1] not in "။၊?!":
            # with the subtitle text (no punctuation) Gemini leaves ~1 in 4 mid-sentence lines without the comma it writes otherwise;
            # sentence ends keep their ။, so a bare end is a clause that goes on: the voice pauses on ၊ (2026-12-15, clip A)
            text += "၊"
        start, end = float(s["start"]) + offset, float(s["end"]) + offset
        if text and end > start:
            seg = {"start": start, "end": end, "source_text": s.get("source_text", ""), "translated_text": text}
            if mode == "full":
                label = (s.get("speaker") or "S1").strip()
                seg.update(speaker=label if roster else f"{chunk_no}:{label}",
                           gender=s.get("gender") or "unknown", age=s.get("age") or "adult",
                           voice_desc=s.get("voice", ""), emotion=s.get("emotion") or "neutral")
            segments.append(seg)
    return data.get("source_language"), segments


def dub(video_path: str, target_language: str, timeout_seconds: int = 600,
        retries: int | None = None, scene_cuts=None,
        mode: str = "recap", skipped: list | None = None, max_seconds: float | None = None,
        speaker_mode: str | None = None, check=None, hint=None) -> tuple[str | None, list[dict]]:
    """Transcribe the speech, translate it, and return (source_language, segments) with timings in seconds.
    check: called every few seconds while the parts run (pipeline: Cancel / the video's time limit); whatever it raises stops the
    transcription at once (before 2026-12-15 a Cancel waited until every part had answered, up to 15 min in a Google outage).
    hint: hint(start, end) -> prompt text with the on-screen subtitles of that span ("" = none); see subtitle_text.py.
    max_seconds: read at most this much of the file (the billed length + a little). The header length can lie (security audit 2026-11-19,
    finding 2); main.enforce_real_length already cuts uploads to the billed length, this keeps Gemini from ever hearing more than was billed."""
    target = LANGUAGE_NAMES.get(target_language, target_language)
    attempts = retries or int(os.getenv("GEMINI_DUB_RETRIES", "6"))
    with tempfile.TemporaryDirectory() as tmp:
        audio = os.path.join(tmp, "audio.mp3")
        limit = ["-t", f"{max_seconds:.3f}"] if max_seconds and max_seconds > 0 else []   # input option: stops reading the file there
        _run(["ffmpeg", "-y", *limit, "-i", video_path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", audio])
        chunks = _plan_chunks(audio, _duration(audio))
        paths = []
        for n, (a, b) in enumerate(chunks):
            if len(chunks) == 1:
                paths.append((audio, 0.0, b))
                continue
            p = os.path.join(tmp, f"chunk{n}.mp3")
            _run(["ffmpeg", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", audio, "-c", "copy", p])
            paths.append((p, a, b))
        print(f"  transcribing {len(paths)} chunk(s) in parallel", flush=True)
        diar = roster = None
        speaker_mode = speaker_mode or SPEAKER_MODE
        if mode == "full" and speaker_mode != "unify":
            # ONE request hears the whole film first and lists who speaks (the roster); every chunk then labels its lines with
            # those ids, so a character keeps the same id from the first minute to the last.
            try:
                diar = diarize_full(audio, min(attempts, 3))
                roster = diar[0] or None
            except Exception as exc:
                print(f"  whole-film speaker pass failed ({exc}); using per-part speaker labels instead", flush=True)
        # scene_cuts may be a getter (pipeline: the cut detection still runs beside us): ask it now for the chunk hints and with
        # final=True for the snapping at the end, so a slow cut scan never holds up the transcription.
        getter = scene_cuts if callable(scene_cuts) else (lambda final=False: scene_cuts or [])
        hint_cuts = getter()
        stop = threading.Event()
        pool = ThreadPoolExecutor(max_workers=min(WORKERS, len(paths)))
        futures = [pool.submit(_dub_chunk, path, a, target, attempts, [c - a for c in hint_cuts if a <= c < b],
                               mode, n, 0, skipped, roster, stop, hint)
                   for n, (path, a, b) in enumerate(paths)]
        try:
            pending = set(futures)
            while pending:
                _, pending = wait(pending, timeout=CHECK_EVERY, return_when=FIRST_COMPLETED)
                if check is not None:
                    check()
            results = [f.result() for f in futures]
        except BaseException:
            stop.set()   # running parts stop before their next request; queued parts never start
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown(wait=True)

    source = next((lang for lang, _ in results if lang), None)
    segments = sorted((s for _, segs in results for s in segs), key=lambda s: s["start"])
    if not segments:
        raise RuntimeError("Gemini returned no translated timed transcript segments.")
    if mode == "full":
        if diar and diar[1] and roster:
            apply_diarization(segments, *diar, trust_labels=True)
        else:
            unify_speakers(segments)
    return source, finish_segments(segments, getter(True))


SPEAKER_MODE = os.getenv("SPEAKER_MODE", "roster")   # roster (whole-film pass first) | unify (per-part labels merged afterwards)

SCHEMA_DIAR = {
    "type": "object",
    "properties": {
        "speakers": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"},
            "gender": {"type": "string", "enum": ["male", "female", "unknown"]},
            "age": {"type": "string", "enum": ["child", "young", "adult", "elderly"]},
            "voice": {"type": "string"}}, "required": ["id", "gender"]}},
        "turns": {"type": "array", "items": {"type": "object", "properties": {
            "start": {"type": "number"}, "end": {"type": "number"}, "speaker": {"type": "string"}},
            "required": ["start", "end", "speaker"]}},
    },
    "required": ["speakers", "turns"],
}


def diarize_full(audio_path: str, attempts: int = 3) -> tuple[dict, list[dict]]:
    """Who speaks when, over the WHOLE film in one request (so the same person keeps one label from start to end).
    Returns ({id: {gender, age, voice}}, [{start, end, speaker}])."""
    from google.genai import types

    client = _get_client()
    uploaded = client.files.upload(file=audio_path, config={"mime_type": "audio/mpeg"})
    try:
        deadline = time.monotonic() + 600
        while getattr(uploaded.state, "name", str(uploaded.state)) == "PROCESSING":
            if time.monotonic() > deadline:
                raise TimeoutError("Gemini file processing timed out.")
            time.sleep(1)
            uploaded = client.files.get(name=uploaded.name)
        prompt = (
            "Listen to this whole audio track from a film. Identify every distinct person who speaks (a narrator voice-over "
            "counts as its own speaker). Give each person a short id (P1, P2, ...) that stays the SAME for the ENTIRE audio: "
            "when the same person speaks again minutes later, in another scene, or in a different mood, they get the same id; "
            "two different people never share an id. Decide by how each voice sounds (pitch, timbre, accent, age). "
            "In `speakers`, list each id once with gender, age group and 3-6 words describing the voice. In `turns`, list "
            "every speech turn in chronological order with start and end in seconds from the start of the audio; start a new "
            "turn whenever the speaker changes. Ignore music and sound effects. Do not transcribe the words.")
        def ask(model, thinking):
            response = client.models.generate_content(
                model=model, contents=[uploaded, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=SCHEMA_DIAR, temperature=0.0,
                    safety_settings=_safety_settings(types), **text_models.thinking_off(types, thinking)))
            data = json.loads(response.text or "")
            speakers = {s["id"]: {"gender": s.get("gender", "unknown"), "age": s.get("age", "adult"),
                                  "voice": s.get("voice", "")} for s in data.get("speakers", []) if s.get("id")}
            turns = sorted(({"start": float(t["start"]), "end": float(t["end"]), "speaker": t["speaker"]}
                            for t in data.get("turns", []) if t.get("speaker") and float(t["end"]) > float(t["start"])),
                           key=lambda t: t["start"])
            if not turns:
                raise ValueError("no speaker turns in the answer")
            return speakers, turns

        (speakers, turns), _ = text_models.generate(ask, label="speaker pass", tries=max(1, min(attempts, 2)), rounds=2)
        print(f"  whole-film speaker pass: {len(speakers)} speakers, {len(turns)} turns", flush=True)
        return speakers, turns
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass


def apply_diarization(segments: list[dict], speakers: dict, turns: list[dict], trust_labels: bool = False):
    """Give every translated line the speaker whose turn overlaps it most (nearest turn when none overlaps), then rename the
    speakers A, B, ... by number of lines (A = most) and fold tiny ones into a major same-gender character."""
    prev = None
    for sg in segments:
        if trust_labels and sg.get("speaker") in speakers:   # the chunk already labelled it with a roster id
            prev = sg["speaker"]
            known = speakers[sg["speaker"]]
            if known.get("gender") in ("male", "female"):
                sg["gender"] = known["gender"]
            if known.get("age"):
                sg["age"] = known["age"]
            continue
        a, b = sg["start"], sg["end"]
        score: dict[str, float] = {}
        for t in turns:
            if t["start"] >= b:
                break
            over = min(b, t["end"]) - max(a, t["start"])
            if over > 0:
                score[t["speaker"]] = score.get(t["speaker"], 0.0) + over
        if score:
            sid = max(score, key=score.get)
        else:
            mid = (a + b) / 2
            near = min(turns, key=lambda t: abs((t["start"] + t["end"]) / 2 - mid))
            sid = near["speaker"] if abs((near["start"] + near["end"]) / 2 - mid) < 4 else (prev or near["speaker"])
        sg["speaker"] = prev = sid
        known = speakers.get(sid, {})
        if known.get("gender") in ("male", "female"):
            sg["gender"] = known["gender"]
        if known.get("age"):
            sg["age"] = known["age"]
    counts: dict[str, int] = {}
    for sg in segments:
        counts[sg["speaker"]] = counts.get(sg["speaker"], 0) + 1
    names = {sid: (chr(65 + i) if i < 26 else f"C{i}") for i, sid in enumerate(sorted(counts, key=lambda s: -counts[s]))}
    for sg in segments:
        sg["speaker"] = names[sg["speaker"]]
    merge_minor_speakers(segments)
    final = {n: sum(1 for s in segments if s["speaker"] == n) for n in sorted({s["speaker"] for s in segments})}
    print(f"  characters (whole-film pass): {len(final)}, lines per character: {final}", flush=True)


def unify_speakers(segments: list[dict]):
    """Speaker labels were given per chunk ("2:S1"). Merge them into whole-film characters "A", "B", ... : one cheap text
    request that sees every chunk's speakers (gender, age, voice, sample lines). Falls back to gender+age grouping."""
    keys: dict[str, dict] = {}
    for sg in segments:
        k = keys.setdefault(sg["speaker"], {"n": 0, "gender": {}, "age": sg.get("age"), "voice": sg.get("voice_desc", ""), "lines": []})
        k["n"] += 1
        k["gender"][sg["gender"]] = k["gender"].get(sg["gender"], 0) + 1
        if len(k["lines"]) < 2:
            k["lines"].append((sg.get("source_text") or "")[:60])
    mapping: dict[str, str] = {}
    if len({k.split(":")[0] for k in keys}) > 1 and len(keys) > 1:
        try:
            from google.genai import types
            from gemini_tts import get_text_client
            desc = "\n".join(f"{key} | gender {max(v['gender'], key=v['gender'].get)} | {v['age']} | voice: {v['voice']} | "
                             f"{v['n']} lines | e.g. {' / '.join(v['lines'])}" for key, v in keys.items())
            ask = ("These speakers were detected separately in consecutive parts of ONE film (key = part:label). Decide which "
                   "keys are the same character (same gender and a matching voice description, consistent with the sample "
                   "lines) and give each distinct character a short id (A, B, C, ...). Keys from the SAME part with different "
                   "labels are always different characters. Main characters appear in several parts, so PREFER merging keys of the "
                   "same gender with a similar voice and age; a film rarely has more than about 8 speaking characters.\n" + desc)
            def call(model, thinking):
                resp = get_text_client().models.generate_content(
                    model=model, contents=ask,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json", temperature=0.0, **text_models.thinking_off(types, thinking),
                        response_schema={"type": "array", "items": {"type": "object", "properties": {
                            "key": {"type": "string"}, "character": {"type": "string"}}, "required": ["key", "character"]}}))
                return json.loads(resp.text or "[]")
            answer, _ = text_models.generate(call, label="speaker merge", rounds=1)
            mapping = {m["key"]: str(m["character"]).strip() for m in answer if m.get("key") in keys}
        except Exception as exc:
            print(f"  speaker merge failed ({exc}); grouping by gender and age instead", flush=True)
    if len(mapping) != len(keys):  # no answer, or incomplete: group by gender + age
        mapping = {key: f"{max(v['gender'], key=v['gender'].get)}-{v['age']}" for key, v in keys.items()}
    order = sorted({c for c in mapping.values()}, key=lambda c: -sum(v["n"] for k, v in keys.items() if mapping[k] == c))
    names = {c: chr(65 + i) if i < 26 else f"C{i}" for i, c in enumerate(order)}   # A = most lines
    for sg in segments:
        sg["speaker"] = names[mapping[sg["speaker"]]]
    genders: dict[str, dict] = {}
    for sg in segments:
        g = genders.setdefault(sg["speaker"], {})
        g[sg["gender"]] = g.get(sg["gender"], 0) + 1
    for sg in segments:   # one gender per character (the most frequent known one)
        known = {k: v for k, v in genders[sg["speaker"]].items() if k != "unknown"}
        sg["gender"] = max(known, key=known.get) if known else "unknown"
    merge_minor_speakers(segments)
    counts = {n: sum(1 for s in segments if s["speaker"] == n) for n in sorted({s["speaker"] for s in segments})}
    print(f"  speakers: {len(names)} characters, lines per character: {counts}", flush=True)


MIN_CHARACTER_LINES = 3
MAX_CHARACTERS = 8


def merge_minor_speakers(segments: list[dict]):
    """A character with only a line or two is most likely a main character that was mislabelled in one part of the film.
    Fold such characters (and any beyond MAX_CHARACTERS) into the same-gender major character that speaks closest in time,
    so the film keeps a handful of stable voices instead of one new voice per mislabel."""
    lines: dict[str, int] = {}
    for sg in segments:
        lines[sg["speaker"]] = lines.get(sg["speaker"], 0) + 1
    ranked = sorted(lines, key=lambda s: -lines[s])
    majors = [s for s in ranked[:MAX_CHARACTERS] if lines[s] >= MIN_CHARACTER_LINES] or ranked[:1]
    gender_of = {}
    for sg in segments:
        if sg["gender"] in ("male", "female"):
            gender_of.setdefault(sg["speaker"], sg["gender"])
    # A character with <= 3 lines whose every line sits between two lines of the SAME other character is a mislabel inside
    # that character's run (e.g. the hero reading a system panel aloud): fold it in, even across genders.
    if os.getenv("SANDWICH_MERGE", "1") == "1":
        for sid in [s for s in ranked if lines[s] <= 3]:
            owners = set()
            for k, sg in enumerate(segments):
                if sg["speaker"] != sid:
                    continue
                before = next((segments[j]["speaker"] for j in range(k - 1, -1, -1) if segments[j]["speaker"] != sid), None)
                after = next((segments[j]["speaker"] for j in range(k + 1, len(segments)) if segments[j]["speaker"] != sid), None)
                owners.add(before if before == after else None)
            if len(owners) == 1 and None not in owners and next(iter(owners)) in majors:
                owner = next(iter(owners))
                print(f"  character {sid} ({lines[sid]} lines) only speaks inside {owner}'s lines: treated as {owner}", flush=True)
                for sg in segments:
                    if sg["speaker"] == sid:
                        sg["speaker"] = owner
                        sg["gender"] = gender_of.get(owner, sg["gender"])
                lines[owner] += lines.pop(sid)
                ranked.remove(sid)
    for sid in [s for s in ranked if s not in majors]:
        g = gender_of.get(sid)
        pool = [m for m in majors if g is None or gender_of.get(m) in (None, g)]
        if not pool:   # never merge across genders: a lone woman stays her own character even with few lines
            continue
        for sg in segments:
            if sg["speaker"] != sid:
                continue
            near = min((o for o in segments if o["speaker"] in pool), key=lambda o: abs(o["start"] - sg["start"]))
            sg["speaker"] = near["speaker"]


def finish_segments(segments: list[dict], cuts: list[float]) -> list[dict]:
    """Snap segment starts/ends onto scene cuts (so a voice line begins with its scene), then measure
    characters-per-second and flag lines that are probably too long for their slot."""
    from scene_cuts import snap

    prev_end = 0.0
    for sg in segments:
        start, end = snap(sg["start"], cuts), snap(sg["end"], cuts)
        if start >= prev_end - 0.05 and end > start + 0.2:
            sg["start"], sg["end"] = max(start, prev_end), end
        prev_end = sg["end"]
    flagged = 0
    for sg in segments:
        sg["cps"] = round(len(sg["translated_text"]) / max(sg["end"] - sg["start"], 0.2), 1)
        sg["too_long"] = sg["cps"] > CPS * 1.35  # more than the voice can be sped up to
        flagged += sg["too_long"]
    print(f"  {len(segments)} segments, {flagged} flagged too long for their slot (> {CPS * 1.35:.0f} chars/s)", flush=True)
    return segments
