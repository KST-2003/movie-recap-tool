"""Nara Mini v1 (YeeNyunn/nara-mini-v1, Apache-2.0): four Burmese voices that run on OUR server CPU (no API, ~0 cost).

Part of the Standard voice quality next to Azure (Moe Moe / Ko Ko): the user picks one of 6 voices; a video uses ONE engine from start
to end (never Azure for some lines and Nara for others). Measured 2026-12-02 on the M2 Air: a whole 8.4-min recap (101 lines, 410 s
of speech) in 51 s with 4 threads, 71 s with 2, no failed line (research/nara_cpu_test.json).

Model files: NARA_MODEL_DIR (default <DATA_DIR>/models/nara-mini-v1) / onnx/<voice>/{encoder.onnx, decoder.onnx, voice.json}, one pair of
ONNX models per voice (~190 MB each). `python manage.py download-nara` fetches them (or copies them from a local folder). Without them
the Nara voices are simply not offered (Standard shows only Moe Moe / Ko Ko).
The text frontend (Burmese pronunciation rules, numbers, names) is VENDORED in backend/nara_frontend/ (Apache-2.0, LICENSE + NOTICE
there), so the server never runs code it downloaded. Only English words need Misaki + eSpeak (eSpeak is GPL): optional, not in our
requirements; without it Latin-letter words are left out of the speech (NARA_ENGLISH=0 forces that).

Pool / engine name of a video: MODEL ("nara/mini-v1", stored in project.tts_model). Usage is recorded per voice as "nara/<voice>"
(characters + engine-busy seconds, price 0 in usage.DEFAULT_PRICES).
Limits (env): NARA_THREADS (2) ONNX threads per synthesis, NARA_MAX_PARALLEL (1) syntheses at once in the process (a Nara video must
not starve the renders), NARA_MAX_JOBS (2) Nara videos running at once (more wait in line, see job_slot)."""
import json
import os
import re
import threading
import time
import wave

HF_REPO = "YeeNyunn/nara-mini-v1"
HF_REVISION = os.getenv("NARA_REVISION", "main")   # pin a commit hash here once a version is approved by ear
PREFIX = "nara:"          # voice id prefix in params.voice_type / project voices ("nara:shoon")
MODEL = "nara/mini-v1"    # engine name of a Nara video (project.tts_model)
USAGE_PREFIX = "nara/"    # usage rows: "nara/shoon"
SAMPLE_RATE = 24000
PIECE_CHARS = 200         # text is voiced in pieces of about this many characters (the reference script's split)
MAX_TOKENS = 508          # the model's phoneme context limit per piece
GAP_SAMPLES = 4800        # 0.2 s of silence between pieces (a long clause cut at a space / a piece over the token limit)
# Owner, 2026-12-22: "where there is ၊ the voice needs to pause for a while and pronounce like a native speaker". Clauses used to be packed
# into one 200-character piece, so ၊ only got the model's own tiny pause. Now every clause is voiced as its own phrase (its own phrase-final
# intonation) and joined with a real pause: COMMA after ၊, SENTENCE after ။ ? ! (seconds at speed 1.0; shorter when the line is sped up).
COMMA_PAUSE = float(os.getenv("NARA_COMMA_PAUSE", "0.12"))   # owner: 0.3 s was too long
SENTENCE_PAUSE = float(os.getenv("NARA_SENTENCE_PAUSE", "0.2"))   # = the old gap between pieces
MIN_CLAUSE_SYLLABLES = 2   # a shorter clause (အေး၊) is voiced with the next one: a 1-syllable phrase on its own comes out garbled
SPEED_MIN, SPEED_MAX = 0.6, 1.8
VOICE_IDS = ("shoon", "thazin", "ko-banyar", "htet-myat")
# Display names + gender. Gender is NOT stated by the model page: set from our pitch measurement (pitch.py, median F0 of the
# standard sample) and the owner's ear; see CLAUDE.md "Standard voices: Azure + Nara".
VOICES = {
    "shoon": {"name": "Hla Hla", "name_my": "လှလှ", "gender": "female"},
    "thazin": {"name": "Nwe Nwe", "name_my": "နွယ်နွယ်", "gender": "female"},
    "ko-banyar": {"name": "Zayar", "name_my": "ဇေယျာ", "gender": "male"},
    "htet-myat": {"name": "Kaung", "name_my": "ကောင်း", "gender": "male"},
}


class NaraError(RuntimeError):
    """Nara could not voice a text (bad durations / audio, model missing...). The pipeline retries, then fails the video."""


class NoSpeech(NaraError):
    """The text has nothing Nara can pronounce (only punctuation / English without the English module)."""


def model_dir() -> str:
    return os.getenv("NARA_MODEL_DIR") or os.path.join(os.getenv("DATA_DIR", "data"), "models", "nara-mini-v1")


def voice_dir(voice_id: str) -> str:
    return os.path.join(model_dir(), "onnx", voice_id)


FILES = ("encoder.onnx", "decoder.onnx", "voice.json")


def voice_present(voice_id: str) -> bool:
    return all(os.path.isfile(os.path.join(voice_dir(voice_id), f)) for f in FILES)


def _runtime_ok() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


_english_ok: bool | None = None


def english_ok() -> bool:
    """English words inside a Burmese line must be SPOKEN (owner, 2026-12-03): without the English module (misaki + eSpeak) Nara is
    not offered at all. NARA_ENGLISH=0 allows Nara without it (English words are then left out: testing only)."""
    global _english_ok
    if os.getenv("NARA_ENGLISH", "1") == "0":
        return True
    if _english_ok is None:
        try:
            from nara_frontend.english import to_tokens
            _english_ok = bool(to_tokens("OK").strip()) and to_tokens("OK").strip() != "OK"
        except Exception as exc:
            print(f"  nara: English module missing or broken ({exc}); Nara voices are not offered", flush=True)
            _english_ok = False
    return _english_ok


def available() -> list[str]:
    """Voice ids whose model files are present (empty = Nara off)."""
    if os.getenv("NARA_TTS", "1") == "0" or not _runtime_ok() or not english_ok():
        return []
    return [v for v in VOICE_IDS if voice_present(v)]


def enabled() -> bool:
    return bool(available())


def is_nara_voice(voice: str | None) -> bool:
    return bool(voice) and voice.startswith(PREFIX) and voice[len(PREFIX):] in VOICES


def is_nara(model: str | None) -> bool:
    return bool(model) and (model == MODEL or model.startswith(USAGE_PREFIX))


def voice_id(voice: str) -> str:
    v = voice[len(PREFIX):] if voice.startswith(PREFIX) else voice
    if v not in VOICES:
        raise NaraError(f"unknown Nara voice {voice!r}")
    return v


def gender_of(voice: str) -> str:
    return VOICES[voice_id(voice)]["gender"]


def default_voice(gender: str) -> str:
    """The Nara voice used for a gender when nothing else decides (full-movie option)."""
    for v in available() or VOICE_IDS:
        if VOICES[v]["gender"] == gender:
            return PREFIX + v
    return PREFIX + VOICE_IDS[0]


# ---------- text ----------

def split_speech(text: str, limit: int = PIECE_CHARS) -> list[str]:
    """Sentences / clauses packed into pieces of at most `limit` characters (the reference script's rule)."""
    units = []
    for sentence in re.split(r"(?<=[။!?…\n])\s*", text):
        for clause in re.split(r"(?<=၊)\s*", sentence):
            while len(clause) > limit:
                cut = clause.rfind(" ", 0, limit)
                if cut <= 0:
                    cut = limit
                units.append(clause[:cut])
                clause = clause[cut:].strip()
            if clause.strip():
                units.append(clause.strip())
    pieces, current = [], ""
    for unit in units:
        if current and len(current) + 1 + len(unit) > limit:
            pieces.append(current)
            current = unit
        else:
            current = f"{current} {unit}".strip()
    if current:
        pieces.append(current)
    return pieces


def _syllables(text: str) -> int:
    try:
        import duration_model
        n = duration_model.syllables(text)
    except Exception:   # noqa: BLE001
        n = 0
    return n or len(re.findall(r"[A-Za-z]+", text))


def speech_units(text: str, limit: int = PIECE_CHARS) -> list[tuple[str, float]]:
    """(piece, pause in seconds after it). One piece per clause (split at ၊ and at sentence ends); a clause longer than `limit`
    is cut at a space (short gap). The last piece has no pause."""
    out: list[tuple[str, float]] = []
    for sentence in re.split(r"(?<=[။!?…\n])\s*", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        clauses, carry = [], ""
        for clause in re.split(r"(?<=၊)\s*", sentence):
            clause = f"{carry} {clause}".strip() if carry else clause.strip()
            carry = ""
            if not clause:
                continue
            if _syllables(clause) < MIN_CLAUSE_SYLLABLES:
                carry = clause
                continue
            clauses.append(clause)
        if carry:
            if clauses:
                clauses[-1] = f"{clauses[-1]} {carry}"
            else:
                clauses.append(carry)
        for clause in clauses:
            parts = []
            while len(clause) > limit:
                cut = clause.rfind(" ", 0, limit)
                if cut <= 0:
                    cut = limit
                parts.append(clause[:cut].strip())
                clause = clause[cut:].strip()
            if clause:
                parts.append(clause)
            for i, part in enumerate(parts):
                last = i == len(parts) - 1
                pause = GAP_SAMPLES / 24000 if not last else (COMMA_PAUSE if part.endswith("၊") else SENTENCE_PAUSE)
                out.append((part, pause))
    if out:
        out[-1] = (out[-1][0], 0.0)
    return out


_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z'\-. ]*[A-Za-z]|[A-Za-z]")
_english_warned = False


def _english(text: str) -> str:
    """English words -> phonemes through Misaki/eSpeak (required: see english_ok). A failure here fails the line (retried, then the video),
    so an English word is never silently dropped. Only with NARA_ENGLISH=0 (testing) are they left out."""
    global _english_warned
    if not _LATIN_RUN.search(text):
        return text
    if os.getenv("NARA_ENGLISH", "1") != "0":
        from nara_frontend.english import to_tokens
        return to_tokens(text)
    if not _english_warned:
        print("  nara: NARA_ENGLISH=0: English words are left out", flush=True)
        _english_warned = True
    return re.sub(r"\s{2,}", " ", _LATIN_RUN.sub(" ", text)).strip()


def phonemes(piece: str, vocab: dict, lexicon: dict | None = None) -> list[int]:
    """lexicon: the full word list for this line (pronounce.lexicon_for); None = Nara's own list only."""
    from nara_frontend.nara_frontend import phonemize, prepare_names
    chars = phonemize(_english(prepare_names(piece)), lexicon)
    return [vocab[c] for c in chars if c in vocab]


# ---------- models ----------

class _Voice:
    def __init__(self, voice_id: str, threads: int):
        import numpy as np
        import onnxruntime as ort
        folder = voice_dir(voice_id)
        with open(os.path.join(folder, "voice.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.vocab = meta["vocab"]
        self.centers = np.asarray(meta["centers"])
        self.styles = [np.asarray([s], dtype=np.float32) for s in meta["styles"]]
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.encoder = ort.InferenceSession(os.path.join(folder, "encoder.onnx"), opts, providers=["CPUExecutionProvider"])
        self.decoder = ort.InferenceSession(os.path.join(folder, "decoder.onnx"), opts, providers=["CPUExecutionProvider"])


_load_lock = threading.Lock()
_voices: dict[str, _Voice] = {}
_sem_lock = threading.Lock()
_sem: threading.BoundedSemaphore | None = None
loads = 0   # how many times a voice's sessions were built (tests: must stay 1 per voice)


def threads() -> int:
    return max(int(os.getenv("NARA_THREADS", "2")), 1)


def _semaphore() -> threading.BoundedSemaphore:
    global _sem
    with _sem_lock:
        if _sem is None:
            _sem = threading.BoundedSemaphore(max(int(os.getenv("NARA_MAX_PARALLEL", "1")), 1))
        return _sem


def _get(voice_id: str) -> _Voice:
    """The voice's two ONNX sessions, built once per process (the reference script rebuilt them on every call)."""
    global loads
    v = _voices.get(voice_id)
    if v is not None:
        return v
    with _load_lock:
        if voice_id not in _voices:
            if not voice_present(voice_id):
                raise NaraError(f"Nara voice files missing for {voice_id} in {voice_dir(voice_id)}")
            t = time.time()
            _voices[voice_id] = _Voice(voice_id, threads())
            loads += 1
            print(f"  nara: loaded {voice_id} in {time.time() - t:.1f}s ({threads()} threads)", flush=True)
        return _voices[voice_id]


# A question that ENDS in one of these words gets it said longer = stressed (owner listened 2026-12-12: လား at 1.6x, clip D). Nara has no
# loudness / pitch control per word, and "?" makes no sound in its frontend, so the length of the word's sounds is the only knob.
STRESS_WORDS = [w for w in os.getenv("NARA_STRESS_WORDS", "လား").split(",") if w.strip()]
STRESS_FACTOR = float(os.getenv("NARA_STRESS_FACTOR", "1.6"))
STRESS_TAIL = 3   # the word may be followed by at most this many end-of-sentence tokens


def stress_final(d, tokens: list[int], vocab: dict):
    """Lengthen the phonemes of a STRESS_WORDS word that ends the piece. `d` = durations incl. the start / end pad tokens."""
    import numpy as np
    if STRESS_FACTOR == 1.0 or not STRESS_WORDS:
        return d
    for word in STRESS_WORDS:
        w = phonemes(word.strip(), vocab)
        n = len(w)
        if not n:
            continue
        hits = [i for i in range(len(tokens) - n + 1) if tokens[i:i + n] == w and i + n >= len(tokens) - STRESS_TAIL]
        if hits:
            i = hits[-1] + 1   # +1: the start pad
            d = np.asarray(d).copy()
            d[i:i + n] = np.maximum(1, np.rint(d[i:i + n] * STRESS_FACTOR)).astype(d.dtype)
            return d
    return d


def _piece_audio(v: _Voice, tokens: list[int], speed: float):
    import numpy as np
    index = int(np.argmin(np.abs(v.centers - len(tokens))))
    style = v.styles[index]
    durations, prosody, encoded = v.encoder.run(["durations", "prosody", "text"],
                                                {"tokens": np.asarray([[0, *tokens, 0]], dtype=np.int64), "style": style})
    d = np.asarray(durations[0])
    if d.size == 0 or d.min() < 1 or not 1 <= d.sum() <= 20000:
        raise NaraError("Nara predicted invalid durations")
    d = stress_final(d, tokens, v.vocab)
    if abs(speed - 1.0) > 1e-3:   # speed WITHOUT changing the pitch: fewer / more frames per phoneme
        d = scale_durations(d, speed)
    samples = v.decoder.run(None, {"prosody": np.repeat(prosody, d, axis=2), "text": np.repeat(encoded, d, axis=2),
                                   "style": style})[0].reshape(-1)
    if samples.size < 2400 or not np.isfinite(samples).all():
        raise NaraError("Nara produced invalid audio")
    return samples


def scale_durations(d, speed: float):
    """Frames per phoneme for `speed` (1.25 = 25 % faster). Most phonemes last only 1-2 frames (25 ms each), so dividing each one and
    rounding changes almost nothing (measured: 1.3x gave 0.92 of the length). Instead the line's TOTAL is scaled and the change is
    spread over the phonemes with error diffusion: slower = every phoneme stretched; faster = frames are taken only from phonemes
    longer than 1 frame (a phoneme is never dropped), so the fastest possible is about (frames / phonemes) x; the timeline's
    ffmpeg speed-up does the rest (pipeline.native_speed)."""
    import numpy as np
    d = np.asarray(d).astype(np.int64)
    total = int(d.sum())
    target = int(round(total / speed))
    if target >= total:   # slower: stretch every phoneme
        cum = np.rint(np.cumsum(d) * (target / total)).astype(np.int64)
        out = np.diff(np.concatenate([[0], cum]))
        return np.maximum(out, 1).astype(d.dtype)
    spare = d - 1
    remove = min(total - target, int(spare.sum()))
    if remove <= 0:
        return d.copy()
    cut = np.rint(np.cumsum(spare) * (remove / spare.sum())).astype(np.int64)
    take = np.diff(np.concatenate([[0], cut]))
    return np.maximum(d - take, 1).astype(d.dtype)


def _token_pieces(text: str, vocab: dict, lexicon: dict | None = None, pauses: list | None = None) -> list[list[int]]:
    """Phoneme ids per piece; a piece over the model's limit is split again at a space (or in half).
    pauses: filled with the silence (seconds) to put after each returned piece."""
    out = []
    todo = speech_units(text)
    while todo:
        piece, pause = todo.pop(0)
        toks = phonemes(piece, vocab, lexicon)
        if len(toks) > MAX_TOKENS:
            cut = piece.rfind(" ", 0, len(piece) // 2 + 20)
            cut = cut if cut > 0 else len(piece) // 2
            todo[0:0] = [(piece[:cut].strip(), GAP_SAMPLES / 24000), (piece[cut:].strip(), pause)]
            continue
        if toks:
            out.append(toks)
            if pauses is not None:
                pauses.append(pause)
    if pauses:
        pauses[-1] = 0.0
    return out


def render(text: str, voice: str, speed: float = 1.0, lexicon: dict | None = None):
    """-> (float32 samples in [-1, 1] at 24 kHz, seconds the engine was busy). Raises NoSpeech / NaraError.
    lexicon: the word list to read with; None = Nara's own + the owner-approved words for THIS line (pronounce.py)."""
    import numpy as np
    from nara_frontend.my_numbers import verbalize
    from spoken_burmese import spoken as said
    if lexicon is None:
        import pronounce
        lexicon = pronounce.lexicon_for(text)   # before said(): context senses are chosen for the line as written
    text = said(text)   # how Burmese is SAID (တစ်ယောက် -> တယောက်, အစ်မ -> အမ); subtitles keep the spelling
    if not (text or "").strip():
        raise NoSpeech("empty text")
    speed = min(max(float(speed or 1.0), SPEED_MIN), SPEED_MAX)
    v = _get(voice_id(voice))
    pauses: list[float] = []
    pieces = _token_pieces(verbalize(text), v.vocab, lexicon, pauses)
    if not pieces:
        raise NoSpeech(f"no pronounceable text in {text[:40]!r}")
    with _semaphore():
        t = time.time()
        audio = []
        last = len(pieces) - 1
        for i, (toks, pause) in enumerate(zip(pieces, pauses)):
            piece = _piece_audio(v, toks, speed)
            if last:   # between phrases only the pause we choose: the model's own silence at the joins is cut (the line's ends keep theirs)
                piece = _trim_silence(piece, head=i > 0, tail=i < last)
            audio.append(piece)
            if pause > 0:
                audio.append(np.zeros(max(int(pause * 24000 / speed), 1), dtype=np.float32))
        busy = time.time() - t
    return np.clip(np.concatenate(audio), -1, 1), busy


def _trim_silence(samples, head: bool, tail: bool, keep: float = 0.03, level: float = 0.02):
    """Cut quiet audio (below `level` of the piece's peak, 10 ms windows) at the start / end, keeping `keep` seconds."""
    import numpy as np
    if samples.size == 0:
        return samples
    win = 240
    n = samples.size // win
    if n < 3:
        return samples
    rms = np.sqrt((samples[:n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = np.nonzero(rms > level * max(float(np.abs(samples).max()), 1e-6))[0]
    if loud.size == 0:
        return samples
    pad = int(keep * 24000)
    a = max(0, loud[0] * win - pad) if head else 0
    b = min(samples.size, (loud[-1] + 1) * win + pad) if tail else samples.size
    return samples[a:b]


def write_wav(path: str, samples) -> None:
    import numpy as np
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


RETRIES = int(os.getenv("NARA_RETRIES", "3"))


def synthesize(text: str, path: str, voice: str, speed: float = 1.0) -> float:
    """Write a 24 kHz mono 16-bit WAV (same contract as azure_tts.synthesize) and return its length in seconds.
    Tried RETRIES times; NoSpeech is raised at once (nothing to retry)."""
    from cloud_tts import split_notes
    _, spoken = split_notes(text)   # style / emotion notes are not supported: only the spoken text
    last = None
    for attempt in range(max(RETRIES, 1)):
        try:
            samples, busy = render(spoken, voice, speed)
            write_wav(path, samples)
            try:
                import usage
                usage.add(USAGE_PREFIX + voice_id(voice), chars=len(spoken), cpu_s=busy)
            except Exception:
                pass
            return samples.size / SAMPLE_RATE
        except NoSpeech:
            raise
        except Exception as exc:   # a broken session / memory error: try again
            last = exc
            print(f"  nara: voicing failed ({str(exc)[:120]}), try {attempt + 1}/{RETRIES}", flush=True)
    raise NaraError(f"Nara could not voice a line after {RETRIES} tries: {last}")


class Engine:
    """Stands where tts_pool.Chooser stands for a Gemini / Azure video: one engine, never switches."""
    switches: list = []

    def __init__(self):
        self.switches = []
        self.models_used = {MODEL}

    def get(self) -> str:
        return MODEL

    def other(self, model):
        return None

    def failed(self, model):
        raise NaraError("the Nara voice engine has no other model to switch to")


def is_engine(chooser) -> bool:
    return isinstance(chooser, Engine)


def job_uses_nara(params: dict | None) -> bool:
    """True when this video is voiced by Nara (Standard quality + a Nara voice, or an edit of a Nara video)."""
    p = params or {}
    if p.get("output") == "subtitles":
        return False
    edit = p.get("edit") or {}
    if edit:
        return is_nara(edit.get("tts_model"))
    if p.get("voice_quality") != "standard" or not is_nara_voice(p.get("voice_type")):
        return False
    # full movie: only with the later option NARA_FULL_MOVIE=1 (main.create_job maps the voice to Moe Moe / Ko Ko otherwise)
    import azure_tts
    return (p.get("mode", "recap") != "full" or bool(p.get("nara_full")) or os.getenv("NARA_FULL_MOVIE", "0") == "1"   # nara_full: Free plan full movie
            or not azure_tts.offered())   # Moe Moe / Ko Ko not on offer: full movies are cast on Nara


# ---------- how many Nara videos run at once ----------
# A Nara video holds a slot from start to end. More Nara videos than NARA_MAX_JOBS stay "queued" (their place in line is shown) and
# are tried again every few seconds, oldest first, WITHOUT holding a worker thread (the other videos keep moving). Per process: with
# several worker processes each has its own slots (the live server runs one process).

_slots_lock = threading.Lock()
_slots: set[str] = set()


def max_jobs() -> int:
    return max(int(os.getenv("NARA_MAX_JOBS", "2")), 1)


def running_jobs() -> int:
    with _slots_lock:
        return len(_slots)


def waiting_jobs(before=None) -> list[str]:
    """Ids of queued Nara videos (oldest first), optionally only those created before `before`."""
    from sqlalchemy import select

    from db import Job, Session
    with Session() as s:
        q = select(Job.id, Job.params, Job.created_at).where(Job.status == "queued").order_by(Job.created_at)
        rows = s.execute(q).all()
    return [jid for jid, p, created in rows if job_uses_nara(p) and (before is None or created < before)]


def try_job_slot(job_id: str) -> bool:
    """Take a slot when one is free AND no older Nara video is waiting for it (first come, first served)."""
    with _slots_lock:
        if job_id in _slots:
            return True
        free = max_jobs() - len(_slots)
        if free <= 0:
            return False
        try:
            first = [j for j in waiting_jobs() if j not in _slots][:free]
        except Exception:
            first = [job_id]
        if job_id not in first:
            return False
        _slots.add(job_id)
        return True


def release_job_slot(job_id: str):
    with _slots_lock:
        _slots.discard(job_id)


def queue_info(job_id: str, created_at) -> dict:
    """Place in line for a waiting Nara video and a rough wait (average Nara run time / slots)."""
    ahead = len(waiting_jobs(before=created_at))
    free = max(max_jobs() - running_jobs(), 0)
    waiting_for = max(ahead - free + 1, 0)
    return {"queue_position": ahead + 1, "waiting_for": waiting_for}
