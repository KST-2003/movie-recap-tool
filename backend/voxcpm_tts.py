"""VoxCPM2 on our RunPod Serverless GPU endpoint: the High-quality NARRATOR voice (recap mode) and Demucs speech removal.

Why: Gemini TTS costs ~3.5 THB per 10-min video and allows ~100 requests a day per model; the endpoint voiced 444 s of speech in ~20 s for
~0.15 THB (L4, measured 2026-11-30) with no daily request limit. The owner approved 9 narrator voices (NAR-01..09, take 2), baked into the
endpoint image. Gemini / Azure stay the FALLBACK for the WHOLE video (never mixed inside one video): when the endpoint is not set up, fails,
or is not done in time, the pipeline voices every line with Gemini as before (narrator -> Gemini voice of the same gender).

The endpoint (research/runpod/serverless/handler.py) takes one job per batch of lines: input {task: "voice", voice: "NAR-02",
lines: [{id, text, seed}], mode: "A", format: "ogg"} -> output {clips: [{id, audio_b64, seconds}], gpu_seconds, ...}. It respells words
VoxCPM2 misreads (သြ -> ဩ) itself. {task: "warmup"} starts a worker (cold start ~55 s) while Gemini translates. {task: "separate",
audio_url, upload_url} runs Demucs on a signed link to our server and PUTs the music + effects back (gpu_files.py).

Settings (server .env only, never in git): RUNPOD_API_KEY (Serverless Read + Write, limited to the endpoint), VOXCPM_ENDPOINT_ID,
VOXCPM=0 turns it off, VOXCPM_TIMEOUT (seconds a voice step may wait, default 240), VOXCPM_CHUNK_LINES (lines per job, 200: a whole film, all characters, in one job).
Cost: GPU seconds are recorded per video as "gpu_s" (usage.py, price = USD per 1M GPU-seconds, RTX 4090 $0.000372/s)."""
import base64
import spoken_burmese
import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request

PREFIX = "voxcpm/"
MODEL = "voxcpm/voxcpm2"          # tts_model / clip-cache key / usage row of a VoxCPM2 video
DEMUCS = "voxcpm/demucs"          # usage row of a GPU speech removal
API = "https://api.runpod.ai/v2"

# The 9 narrators the owner approved (2026-11-30, take 2). gender + the Gemini voice used when the endpoint cannot voice the video.
NARRATORS = {
    "NAR-01": ("male", "Charon", "Narrator"),
    "NAR-02": ("female", "Kore", "Narrator"),
    "NAR-03": ("male", "Puck", "Fast & young"),
    "NAR-04": ("male", "Algenib", "Suspense"),
    "NAR-05": ("female", "Sulafat", "Emotional"),
    "NAR-06": ("male", "Fenrir", "Comedy"),
    "NAR-07": ("male", "Orus", "Documentary"),
    "NAR-08": ("female", "Achernar", "Bedtime story"),
    "NAR-09": ("male", "Alnilam", "Trailer"),
}


# Extra character voices for Voice set B (2026-12-01): Gemini character looks cloned on the GPU, the clip the owner marked Good
# is the reference (baked in the endpoint as LK-<id>). In the app they keep the look's voice string `look:<id>`, so casting,
# the editor and the Gemini fallback (Gemini plays looks itself) work as in set A. No accepted take: child_boy, robot, sleepy, announcer.
GPU_LOOKS = {"baby", "child_girl", "teen_boy", "teen_girl", "old_man", "old_woman", "wise_elder", "monster", "giant", "demon",
             "dragon", "goblin", "zombie", "ghost", "witch", "fairy", "alien", "ai", "cat", "dog", "small_animal", "bird", "fox",
             "bear", "villain", "hero", "whisper", "drunk"}


def is_gpu_look(voice: str | None) -> bool:
    return isinstance(voice, str) and voice.startswith("look:") and voice[5:] in GPU_LOOKS


def is_clone(voice: str | None) -> bool:
    """A user's own voice (voice_clones.py, `clone:<uid>`): its reference clip is sent with every job."""
    import voice_clones
    return voice_clones.is_clone(voice)


def is_gpu_voice(voice: str | None) -> bool:
    """A voice the GPU endpoint can speak: a narrator, an accepted character look or a user's own voice."""
    return is_narrator(voice) or is_gpu_look(voice) or is_clone(voice)


def endpoint_voice(voice: str):
    if is_clone(voice):
        import voice_clones
        try:
            return voice_clones.endpoint_ref(voice)
        except (LookupError, OSError) as e:
            raise Unavailable(f"the user's voice cannot be read ({e})")
    return f"LK-{voice[5:]}" if is_gpu_look(voice) else voice


def gpu_looks() -> list[dict]:
    import looks
    return [{"id": f"look:{i}", "gender": looks.gender_of(f"look:{i}"), "label": label, "group": grp,
             "sample_url": f"/api/narrator-samples/LK-{i}.m4a"} for i, grp, label, _, _ in looks.LOOKS if i in GPU_LOOKS]


# Speaking speed of each GPU voice relative to the average one (measured 2026-12-01: 20 real lines x 37 voices; 1.10 = takes 10 %
# longer). Pre-fit and the fit rounds use it, so a fast voice's lines are not cut too short and a slow voice's are not left too long.
GPU_MODEL = {"a": 0.180, "b": 0.37}   # average GPU voice: seconds per syllable + per clip
SPEED = {"NAR-01": 0.77, "NAR-02": 0.95, "NAR-03": 0.78, "NAR-04": 1.03, "NAR-05": 1.08, "NAR-06": 0.85, "NAR-07": 0.92, "NAR-08": 1.09, "NAR-09": 0.99, "look:ai": 1.00, "look:alien": 0.93, "look:baby": 1.17, "look:bear": 1.00, "look:bird": 1.03, "look:cat": 1.02, "look:child_girl": 1.12, "look:demon": 1.13, "look:dog": 1.06, "look:dragon": 1.14, "look:drunk": 1.02, "look:fairy": 1.06, "look:fox": 0.96, "look:ghost": 0.96, "look:giant": 0.99, "look:goblin": 1.18, "look:hero": 0.94, "look:monster": 0.97, "look:old_man": 1.13, "look:old_woman": 0.96, "look:small_animal": 0.95, "look:teen_boy": 0.90, "look:teen_girl": 0.95, "look:villain": 1.01, "look:whisper": 1.07, "look:wise_elder": 0.89, "look:witch": 0.87, "look:zombie": 1.14}


def speed_factor(voice: str | None) -> float:
    return SPEED.get(voice, 1.0)


class Unavailable(RuntimeError):
    """The endpoint could not voice / separate this time (not set up, error, timeout): use the fallback."""


def key() -> str:
    return os.getenv("RUNPOD_API_KEY", "").strip()


def endpoint_id() -> str:
    return os.getenv("VOXCPM_ENDPOINT_ID", "").strip()


def enabled() -> bool:
    return os.getenv("VOXCPM", "1") != "0" and bool(key()) and bool(endpoint_id())


def is_vox(model: str | None) -> bool:
    return bool(model) and model.startswith(PREFIX)


def is_narrator(voice: str | None) -> bool:
    return voice in NARRATORS


def gender_of(voice: str | None) -> str | None:
    if is_gpu_look(voice):
        import looks
        return looks.gender_of(voice)
    if is_clone(voice):
        import voice_clones
        return voice_clones.gender_of(voice)
    return NARRATORS[voice][0] if voice in NARRATORS else None


def fallback_voice(voice: str | None) -> str | None:
    """Narrator -> Gemini voice of the same gender (Azure maps that again by gender). Any other voice is returned unchanged."""
    if is_clone(voice):   # only for display / old paths: a clone video never falls back (pipeline fails it instead)
        return "Charon" if gender_of(voice) == "male" else "Kore"
    return NARRATORS[voice][1] if voice in NARRATORS else voice


def narrators() -> list[dict]:
    return [{"id": k, "gender": g, "label": label, "sample_url": f"/api/narrator-samples/{k}.m4a"} for k, (g, _, label) in NARRATORS.items()]


def usable_for(mode: str | None, output: str | None, quality: str | None, voice: str | None) -> bool:
    """High quality with a narrator voice picked: recap (one narrator) or full movie with Voice set B (characters cast from the
    narrators, no emotion: casting.assign_voices). Picking a Gemini voice in a full movie = Voice set A."""
    if is_clone(voice):
        return enabled() and output != "subtitles" and quality != "standard" and mode == "recap"
    return enabled() and output != "subtitles" and quality != "standard" and is_narrator(voice)


class Engine:
    """Stands where a tts_pool.Chooser stands (pipeline.voice_many routes a whole batch to the endpoint when it sees one)."""
    def __init__(self):
        self.models_used = {MODEL}
        self.switches = []

    def get(self) -> str:
        return MODEL


def is_engine(chooser) -> bool:
    return isinstance(chooser, Engine)


# ---------- HTTP ----------

def _call(path: str, data: dict | None = None, timeout: float = 30.0) -> dict:
    req = urllib.request.Request(f"{API}/{endpoint_id()}/{path}", data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {key()}", "Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        raise Unavailable(f"runpod {path.split('/')[0]}: HTTP {exc.code} {exc.read()[:200]!r}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise Unavailable(f"runpod {path.split('/')[0]}: {exc}") from None


def _cancel(job_id: str):
    try:
        _call(f"cancel/{job_id}", {}, timeout=10)
    except Exception:
        pass


def _wait(job_ids: list[str], deadline: float, check=None, on_done=None) -> dict[str, dict]:
    """Poll until every job is COMPLETED (-> {id: status}); any failure / the deadline cancels the rest and raises Unavailable."""
    done: dict[str, dict] = {}
    try:
        while len(done) < len(job_ids):
            if check:
                check()   # pipeline.check_cancelled: Cancel / hard time limit
            if time.time() > deadline:
                raise Unavailable(f"the GPU was not done in time ({len(done)}/{len(job_ids)} parts finished)")
            for jid in job_ids:
                if jid in done:
                    continue
                st = _call(f"status/{jid}", timeout=20)
                s = st.get("status")
                if s == "COMPLETED":
                    out = st.get("output") or {}
                    if isinstance(out, dict) and out.get("error"):
                        raise Unavailable(f"endpoint error: {str(out['error'])[:200]}")
                    done[jid] = st
                    if on_done:
                        on_done(st)
                elif s in ("FAILED", "CANCELLED", "TIMED_OUT"):
                    raise Unavailable(f"job {s.lower()}: {str(st.get('error'))[:200]}")
            if len(done) < len(job_ids):
                time.sleep(1.5)
        return done
    except BaseException:
        for jid in job_ids:
            if jid not in done:
                _cancel(jid)
        raise


COLD_WAIT_SECONDS = 10.0   # a job that waited longer for a worker counts as a cold start (a warm worker answers in < 1 s)


def _record(model: str, st: dict):
    """GPU seconds of one finished job -> this video's cost (worker run time; the cold-start part of delayTime is not counted)."""
    try:
        import usage
        wait = float(st.get("delayTime") or 0) / 1000.0
        usage.add(model, gpu_s=float(st.get("executionTime") or 0) / 1000.0, wait_s=wait, cold=wait > COLD_WAIT_SECONDS)
    except Exception:
        pass


_last_wake = [0.0]
_wake_lock = threading.Lock()


def wake(min_gap: float = 60.0):
    """Start a GPU worker in the background (a cold start takes ~55 s; the translation runs meanwhile). At most once per `min_gap`."""
    if not enabled():
        return
    with _wake_lock:
        if time.time() - _last_wake[0] < min_gap:
            return
        _last_wake[0] = time.time()

    def go():
        try:
            r = _call("run", {"input": {"task": "warmup"}}, timeout=15)
            print(f"  GPU wake-up sent (job {r.get('id')})", flush=True)
        except Exception as exc:
            print(f"  GPU wake-up failed: {exc}", flush=True)
    threading.Thread(target=go, daemon=True).start()


# ---------- voice ----------

# One job carries every character (voice per line, endpoint 2026-12-01): one worker wakes / waits per film instead of one per
# character (each waiting worker is billed for its idle timeout). 200 lines of Opus fit easily in a job's answer.
CHUNK = int(os.getenv("VOXCPM_CHUNK_LINES", "200"))
TIMEOUT = float(os.getenv("VOXCPM_TIMEOUT", "240"))


def _seed(text: str) -> int:
    return int(hashlib.sha1(text.encode()).hexdigest()[:6], 16) + 1   # same text = same take (a re-voiced line sounds the same)


def _to_wav(ogg: bytes, path: str):
    """The endpoint sends 48 kHz Opus; the pipeline's clips are 24 kHz mono (same as Gemini / Azure).
    Silence at both ends is trimmed (VoxCPM2 leaves 0.1-0.25 s each side, measured 2026-12-01), keeping 50 ms / 80 ms, so the
    clip length = the speech and lines fit their scenes better."""
    trim = ("silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.05,areverse,"
            "silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.08,areverse")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "pipe:0", "-af", trim, "-ac", "1", "-ar", "24000", path],
                       input=ogg, capture_output=True)
    if not r.returncode:
        try:
            from common import media_duration
            if media_duration(path) < 0.15:   # nothing above the threshold (a whisper / a broken clip): keep it untrimmed
                r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "24000", path],
                                   input=ogg, capture_output=True)
        except Exception:
            pass
    else:
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "24000", path],
                           input=ogg, capture_output=True)
    if r.returncode:
        raise Unavailable(f"could not decode a clip: {r.stderr.decode(errors='replace')[-200:]}")


def voice_all(texts: list[str], voices, paths: list[str], check=None, progress=None, timeout: float | None = None) -> list[float]:
    """Voice every line on the GPU (one job per CHUNK lines of one voice, sent together). Returns the clip lengths.
    Raises Unavailable (nothing is half-used: the caller re-voices ALL lines with the fallback)."""
    if not enabled():
        raise Unavailable("the GPU voice is not set up")
    n = len(texts)
    if not n:
        return []
    voices = list(voices) if isinstance(voices, (list, tuple)) else [voices] * n
    if any(not is_gpu_voice(v) for v in voices):
        raise Unavailable("not a GPU voice")
    groups = [list(range(k, min(k + CHUNK, n))) for k in range(0, n, CHUNK)]
    started = time.time()
    jobs: dict[str, list[int]] = {}
    for g in groups:
        # a line names its own voice only when it differs from the job's (a user's voice is a whole clip: sent once per job, not per line)
        body = {"input": {"task": "voice", "voice": endpoint_voice(voices[g[0]]), "mode": "A", "format": "ogg",
                          "lines": [{"id": str(i), "text": spoken_burmese.spoken(texts[i]), "seed": _seed(texts[i]),
                                     **({"voice": endpoint_voice(voices[i])} if voices[i] != voices[g[0]] or not is_clone(voices[i]) else {})}
                                    for i in g]}}
        r = _call("run", body, timeout=30)
        if not r.get("id"):
            for jid in jobs:
                _cancel(jid)
            raise Unavailable(f"runpod run: no job id ({str(r)[:120]})")
        jobs[r["id"]] = g
    durs = [0.0] * n
    lock = threading.Lock()

    def finished(st: dict):
        _record(MODEL, st)
        print(f"  GPU job: waited {float(st.get('delayTime') or 0) / 1000:.1f}s for a worker (cold start if > ~10 s), "
              f"ran {float(st.get('executionTime') or 0) / 1000:.1f}s, worker {st.get('workerId')}", flush=True)
        out = st.get("output") or {}
        if len({voices[i] for i in jobs[st["id"]]}) > 1 and not out.get("voices_per_line"):
            raise Unavailable("the endpoint ignores per-line voices (older image): every character would get one voice")
        clips = (st.get("output") or {}).get("clips") or []
        got = {str(c.get("id")): c for c in clips}
        for i in jobs[st["id"]]:
            c = got.get(str(i))
            if not c or not c.get("audio_b64"):
                raise Unavailable(f"line {i} came back without audio")
            _to_wav(base64.b64decode(c["audio_b64"]), paths[i])
            import tts_pool
            tts_pool.note_model(paths[i], MODEL)
            from common import media_duration
            durs[i] = media_duration(paths[i])
        with lock:
            if progress:
                progress(len(jobs[st["id"]]))

    _wait(list(jobs), started + (timeout or TIMEOUT), check, finished)
    print(f"  GPU voice: {n} lines in {time.time() - started:.1f}s ({len(jobs)} job(s))", flush=True)
    return durs


def voice_one(text: str, voice: str, path: str, timeout: float = 120.0) -> float:
    return voice_all([text], [voice], [path], timeout=timeout)[0]


# ---------- Demucs speech removal ----------

def separation_enabled() -> bool:
    """Needs a public address of our API (the GPU downloads the sound from it and uploads the result to it)."""
    return enabled() and os.getenv("GPU_SEPARATION", "1") != "0" and bool(os.getenv("PUBLIC_API_BASE", "").strip())


def separate(src_path: str, out_wav: str, timeout: float = 600.0) -> str:
    """Music + effects of `src_path` (speech removed by Demucs on the GPU) -> `out_wav` (44.1 kHz stereo). Raises Unavailable."""
    if not separation_enabled():
        raise Unavailable("GPU separation is not set up")
    import gpu_files
    token = gpu_files.new_token()
    src = gpu_files.path_for(token, "in")
    res = gpu_files.path_for(token, "out")
    try:
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src_path, "-vn", "-ac", "2", "-ar", "48000",
                            "-c:a", "libopus", "-b:a", "160k", "-f", "ogg", src], capture_output=True, timeout=300)
        if r.returncode:
            raise Unavailable(f"could not extract the sound: {r.stderr.decode(errors='replace')[-200:]}")
        started = time.time()
        job = _call("run", {"input": {"task": "separate", "audio_url": gpu_files.url(token, "in"),
                                      "upload_url": gpu_files.url(token, "out")}}, timeout=30)
        if not job.get("id"):
            raise Unavailable(f"runpod run: no job id ({str(job)[:120]})")
        st = _wait([job["id"]], started + timeout)[job["id"]]
        _record(DEMUCS, st)
        if not os.path.isfile(res) or os.path.getsize(res) < 1000:
            raise Unavailable("the GPU finished but no result was uploaded")
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", res, "-ac", "2", "-ar", "44100", out_wav],
                           capture_output=True, timeout=300)
        if r.returncode:
            raise Unavailable(f"could not decode the result: {r.stderr.decode(errors='replace')[-200:]}")
        print(f"  GPU speech removal (Demucs): {time.time() - started:.1f}s", flush=True)
        return out_wav
    finally:
        for p in (src, res):
            try:
                os.remove(p)
            except OSError:
                pass

