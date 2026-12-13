"""Text to audio (owner, 2026-12-07): the user pastes text or uploads a text file and gets it read aloud by our free Nara voices
(nara_tts.py, on our CPU, no API bill). Two results:
- "audio": one MP3 (voice, optional background music) + an .srt of the sentences;
- "video": a story video = moving Recat background (animated gradient, drifting glows, the cat), background music, the sentences as big
  subtitles in the middle, the voice. 9:16 or 16:9.

Flow (one thread per request, own small pool, like thumbnails.py): text -> chunks (sentences, long ones cut at ၊ / spaces / syllables) ->
each chunk voiced by Nara (the Nara semaphore limits CPU for all Nara work together) -> joined with short pauses (exact cue times) ->
MP3, or ffmpeg video: background + ONE caption input (PNG pictures through the concat demuxer, so hundreds of sentences = 1 input) + voice
+ looped music.

Credits: per minute of the finished voice (estimated from the text at the start, taken like a thumbnail: allowance, then bought credits):
admin -> Credit prices `text_audio` (paid plans, default 1) / `free_text_audio` (Free plan, default 0). Nothing made = credits back.
Files: .txt / .md / .srt (timestamps dropped) / .docx (Word) / .pdf (text PDFs; a scanned picture PDF has no text to read), at most MAX_CHARS.

2026-12-08 (owner): the AUDIO is free; the story VIDEO costs credits and is drawn on the user's phone (storyRender.js): the server makes the
voice (+ music) as AAC and the sentence timings, the phone draws the background (Recat, code animations or a loop video from story_loops/) and
the subtitles in the user's colour / size. Voice tones (standard, storytelling, drama, horror, comedy) = sound effects on the Nara voice
(TONES): Nara itself has no emotions."""
import io
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select, update

import auth
import nara_tts
import plans
import plan_credits
import storage
from admin import settings as S
from config import OUTPUT_DIR
from db import Session, TextAudio, User, admission_session, used_seconds_month, used_seconds_today, utcnow

router = APIRouter()

MAX_CHARS = int(os.getenv("TEXT_AUDIO_MAX_CHARS", "110000"))   # ~120 min of voice at normal speed (owner 2026-12-13; was 12,000 = ~13 min)
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PDF_BYTES = 15 * 1024 * 1024
LOOPS = Path(__file__).resolve().parent / "story_loops"   # loop videos for story backgrounds (prepare_loops.py makes them from docs/*loop*.mp4)
LOOP_NAMES = {"jungle": ("Jungle", "တောအုပ်"), "fullmoon": ("Full moon", "လပြည့်ည"), "darkwoods": ("Dark woods", "မှောင်မိုက်သောတော"),
              "winter": ("Winter night", "ဆောင်းည")}
# voice tones: (time stretch the effect causes, ffmpeg audio filter on the 24 kHz voice). Nara has no emotions, so a tone = pitch, pace and space.
SR = 24000
TONES = {
    "standard": (1.0, ""),
    "story": (0.95, "atempo=0.95,equalizer=f=220:t=q:w=1:g=2"),
    "drama": (0.92, "atempo=0.92,equalizer=f=160:t=q:w=1:g=3,aecho=0.8:0.85:70:0.2"),
    "horror": (0.9, f"asetrate={int(SR * 0.88)},aresample={SR},atempo={0.9 / 0.88:.4f},lowpass=f=6500,aecho=0.8:0.9:140|280:0.35|0.18"),
    "comedy": (1.08, f"asetrate={int(SR * 1.1)},aresample={SR},atempo={1.08 / 1.1:.4f},equalizer=f=3000:t=q:w=1:g=2"),
}
WORKERS = int(os.getenv("TEXT_AUDIO_WORKERS", "2"))
VOICE_THREADS = int(os.getenv("TEXT_AUDIO_VOICE_THREADS", "6"))   # chunks sent to Nara at once (its own semaphore still limits CPU)
CPS = {"shoon": 14.7, "thazin": 14.3, "ko-banyar": 17.3, "htet-myat": 14.6}   # measured characters per second at 1.0x (story_recap)
CHUNK_CHARS = 130            # a caption / voice chunk: about two caption lines
PAUSE = 0.35                 # seconds between sentences
PARAGRAPH_PAUSE = 0.8        # ... between paragraphs
ASSETS = Path(__file__).resolve().parent / "story_assets"
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (1080, 1080)}
FPS = 24

FAILED = "We couldn't make this audio right now. Your credits were given back. Please try again later."
NOT_ENOUGH = "Your credits are not enough for this text. Please top up credits or use a shorter text."
TOO_LONG = f"The text can be at most {MAX_CHARS:,} characters. Please use a shorter text."
EMPTY = "Please type or upload some text to read aloud."
BAD_FILE = "This file could not be read. Please upload a .txt, .docx or .pdf file, or paste the text."
NO_PDF_TEXT = "This PDF has no text we can read (it may be scanned pictures). Please copy the text and paste it instead."
OFF = "Text to audio is not available right now. Please try again later."

_pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="tta")


# ---------- reading the text ----------

def read_file(name: str, data: bytes) -> str:
    """Plain text from an uploaded file (.txt .md .srt .docx). Raises ValueError when it cannot be read."""
    ext = Path(name or "").suffix.lower()
    if ext == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        xml = re.sub(r"<w:tab/>", " ", xml)
        xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
        text = re.sub(r"<[^>]+>", "", xml)
        import html
        return html.unescape(text)
    if ext in ("", ".txt", ".md", ".srt", ".text"):
        for enc in ("utf-8-sig", "utf-16"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("not text")
        if ext == ".srt":   # keep only the subtitle lines
            text = "\n".join(l for l in text.splitlines() if l.strip() and not re.match(r"^\d+$", l.strip()) and "-->" not in l)
        return text
    if ext == ".pdf":
        from pypdf import PdfReader
        pages = PdfReader(io.BytesIO(data)).pages
        text = "\n\n".join((p.extract_text() or "").strip() for p in pages[:300])
        if not text.strip():
            raise ValueError("no text in the pdf")   # a scanned PDF (pictures only)
        return text
    raise ValueError("unsupported file")


def clean(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("​", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _cut(piece: str, limit: int) -> list[str]:
    """A sentence longer than `limit`: cut at ၊ / commas, then spaces, then Burmese syllable starts."""
    if len(piece) <= limit:
        return [piece]
    parts = [p for p in re.split(r"(?<=[၊,，、;])\s*", piece) if p.strip()]
    if len(parts) > 1:
        out, cur = [], ""
        for p in parts:
            if cur and len(cur) + len(p) + 1 > limit:
                out.append(cur)
                cur = ""
            cur = f"{cur} {p}".strip() if cur else p.strip()
        if cur:
            out.append(cur)
        return [x for o in out for x in _cut(o, limit)] if any(len(o) > limit for o in out) else out
    words = piece.split()
    if len(words) > 1:
        out, cur = [], ""
        for w in words:
            if cur and len(cur) + len(w) + 1 > limit:
                out.append(cur)
                cur = ""
            cur = f"{cur} {w}".strip()
        if cur:
            out.append(cur)
        return [x for o in out for x in _cut(o, limit)] if any(len(o) > limit for o in out) else out
    from recap_engine import _cut_long_piece
    return _cut_long_piece(piece, limit)


def chunks(text: str) -> list[tuple[str, bool]]:
    """-> [(chunk text, starts a new paragraph)]."""
    out: list[tuple[str, bool]] = []
    for para in [p for p in re.split(r"\n\s*\n|\n", clean(text)) if p.strip()]:
        sentences = [s.strip() for s in re.findall(r"[^။.!?！？。]+[။.!?！？。]*", para) if s.strip()] or [para.strip()]
        merged: list[str] = []
        for s in sentences:   # tiny sentences join the one before
            if merged and (len(merged[-1]) < 12 or len(s) < 6) and len(merged[-1]) + len(s) < CHUNK_CHARS:
                merged[-1] = f"{merged[-1]} {s}"
            else:
                merged.append(s)
        first = True
        for s in merged:
            for piece in _cut(s, CHUNK_CHARS):
                if re.search(r"\w", piece):
                    out.append((piece, first))
                    first = False
    return out


def estimate_seconds(text: str, voice: str, speed: float) -> float:
    vid = nara_tts.voice_id(voice)
    n = len(clean(text))
    pieces = len(chunks(text)) or 1
    return n / (CPS.get(vid, 14.7) * speed) + pieces * PAUSE


def credit_rate(plan: str | None, kind: str = "video") -> float:
    """Credits per minute: the audio is free (owner, 2026-12-08), the story video costs admin -> Credit prices `text_audio` / `free_text_audio`."""
    if kind != "video":
        return 0.0
    import credits
    return credits.price("free_text_audio" if plan == "free" else "text_audio")


def cost_seconds(seconds: float, plan: str | None, kind: str = "video") -> float:
    """Credit-seconds (60 = 1 credit) for `seconds` of voice."""
    units = credit_rate(plan, kind) * seconds / 60.0
    return math.ceil(units * 10) / 10 * 60.0   # rounded up to 0.1 credit


# ---------- making it ----------

def _set(tid: str, **kw):
    with Session() as s:
        t = s.get(TextAudio, tid)
        if t is None:
            return
        data = kw.pop("data", None)
        for k, v in kw.items():
            setattr(t, k, v)
        if data:
            t.data = {**(t.data or {}), **data}
        s.commit()


def _refund(tid: str):
    with Session() as s:
        t = s.get(TextAudio, tid)
        if t is None:
            return
        if t.credit_seconds:
            s.execute(update(User).where(User.id == t.user_id).values(credit_seconds=User.credit_seconds + t.credit_seconds))
        t.charged_seconds = 0.0
        t.credit_seconds = 0.0
        s.commit()


def _ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(cues, path: str):
    with open(path, "w", encoding="utf-8") as f:
        for i, (a, b, text) in enumerate(cues, 1):
            f.write(f"{i}\n{_ts(a)} --> {_ts(b)}\n{text}\n\n")


def voice_all(pieces, voice: str, speed: float, work: str, on_progress=None):
    """Voice every chunk -> (samples of the whole read, cues [(start, end, text)])."""
    import numpy as np
    clips: list = [None] * len(pieces)
    done = [0]
    lock = threading.Lock()

    def one(i):
        text = pieces[i][0]
        try:
            samples, _busy = nara_tts.render(text, voice, speed)
            try:
                import usage
                usage.add(nara_tts.USAGE_PREFIX + nara_tts.voice_id(voice), chars=len(text), cpu_s=_busy)
            except Exception:
                pass
        except nara_tts.NoSpeech:
            samples = np.zeros(int(0.3 * nara_tts.SAMPLE_RATE), dtype=np.float32)
        clips[i] = samples
        with lock:
            done[0] += 1
            if on_progress:
                on_progress(done[0] / len(pieces))

    with ThreadPoolExecutor(max(1, VOICE_THREADS)) as ex:
        list(ex.map(one, range(len(pieces))))
    sr = nara_tts.SAMPLE_RATE
    out, cues, t = [], [], 0.25
    out.append(np.zeros(int(0.25 * sr), dtype=np.float32))
    for i, ((text, new_para), clip) in enumerate(zip(pieces, clips)):
        if i:
            gap = PARAGRAPH_PAUSE if new_para else PAUSE
            out.append(np.zeros(int(gap * sr), dtype=np.float32))
            t += gap
        cues.append((t, t + clip.size / sr, text))
        out.append(clip.astype(np.float32))
        t += clip.size / sr
    out.append(np.zeros(int(0.6 * sr), dtype=np.float32))
    return np.concatenate(out), cues


def _run(cmd, log, timeout=3600):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        log("ffmpeg: " + (r.stderr or "")[-600:])
        raise RuntimeError("ffmpeg failed")


def _music_args(music: str | None, volume: float, seconds: float):
    """Extra ffmpeg inputs + the audio filter that lays the looped track under the voice (voice = input 0 of the audio part)."""
    import bg_music
    path = bg_music.path_of(music)
    if not path:
        return None
    fade_out = max(seconds - 3, 0)
    return path, f"volume={max(min(volume, 1.0), 0.0):.3f},afade=t=in:d=2,afade=t=out:st={fade_out:.2f}:d=3"


def make_audio(voice_wav: str, seconds: float, music, volume, out: str, log):
    m = _music_args(music, volume, seconds)
    if m:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", voice_wav, "-stream_loop", "-1", "-i", m[0], "-filter_complex",
               f"[1:a]{m[1]}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]", "-map", "[a]",
               "-t", f"{seconds:.2f}", "-c:a", "libmp3lame", "-b:a", "160k", out]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", voice_wav, "-c:a", "libmp3lame", "-b:a", "160k", out]
    _run(cmd, log)


def _glow(path: str, size: int, rgb):
    """A soft round glow (transparent PNG) for the background."""
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([size * 0.2, size * 0.2, size * 0.8, size * 0.8], fill=(*rgb, 150))
    img.filter(ImageFilter.GaussianBlur(size * 0.12)).save(path)


def _title_png(text: str, path: str, W: int):
    from recap_engine import render_caption
    render_caption(text, path, W, int(W * 0.22), max_lines=2, size_px=int(W * 0.055),
                   style={"color": "#FFD976", "outline": "#1C0B38", "bg_opacity": 0}, valign="top")


def make_video(voice_wav: str, seconds: float, cues, aspect: str, music, volume, title: str, out: str, work: str, log, on_progress=None):
    from PIL import Image
    from recap_engine import render_caption
    W, H = SIZES.get(aspect, SIZES["9:16"])
    # captions: one PNG per cue + a blank one for the pauses, played by the concat demuxer (1 ffmpeg input)
    cap_h = int(H * (0.42 if H > W else 0.5))
    blank = os.path.join(work, "blank.png")
    Image.new("RGBA", (W, cap_h), (0, 0, 0, 0)).save(blank)
    style = {"color": "#FFFFFF", "outline": "#2B1252", "bg": "#1C0B38", "bg_opacity": 0.35, "size": 1.0}
    font_px = int(min(W, H) * 0.06)
    lines, t = [], 0.0
    for i, (a, b, text) in enumerate(cues):
        png = os.path.join(work, f"c{i:05d}.png")
        render_caption(text, png, W, cap_h, max_lines=4, size_px=font_px, style=style, valign="middle")
        if a > t:
            lines += [f"file '{blank}'", f"duration {a - t:.3f}"]
        nxt = cues[i + 1][0] if i + 1 < len(cues) else seconds
        end = max(b, min(nxt, b + 0.25))   # keep the sentence a moment after the voice
        lines += [f"file '{png}'", f"duration {end - a:.3f}"]
        t = end
    if t < seconds:
        lines += [f"file '{blank}'", f"duration {seconds - t:.3f}"]
    lines.append(f"file '{blank}'")   # the concat demuxer needs the last file twice for its duration to count
    caplist = os.path.join(work, "captions.txt")
    with open(caplist, "w") as f:
        f.write("\n".join(lines) + "\n")
    # background pieces
    g1, g2 = os.path.join(work, "g1.png"), os.path.join(work, "g2.png")
    gs = int(max(W, H) * 0.9)
    _glow(g1, gs, (255, 182, 217))
    _glow(g2, gs, (139, 92, 246))
    cat = str(ASSETS / "recat.png")
    cat_w = int(min(W, H) * 0.24)
    inputs = ["-f", "lavfi", "-i", f"gradients=s={W // 4}x{H // 4}:c0=0x1C0B38:c1=0x3A1A6E:c2=0x6D3FD1:c3=0x2B1252:n=4:speed=0.006:rate={FPS}:duration={seconds:.2f}",
              "-loop", "1", "-framerate", str(FPS), "-i", g1, "-loop", "1", "-framerate", str(FPS), "-i", g2,
              "-loop", "1", "-framerate", str(FPS), "-i", cat,
              "-f", "concat", "-safe", "0", "-i", caplist,
              "-i", voice_wav]
    cap_y = (H - cap_h) // 2 + (int(H * 0.06) if H > W else 0)
    fc = [f"[0:v]scale={W}:{H}:flags=bicubic,format=yuv420p[bg]",
          f"[1:v]format=rgba,colorchannelmixer=aa=0.55[ga]", f"[2:v]format=rgba,colorchannelmixer=aa=0.6[gb]",
          f"[bg][ga]overlay=x='(W-w)/2+W*0.35*sin(t/9)':y='H*0.05+H*0.2*cos(t/11)':shortest=1[b1]",
          f"[b1][gb]overlay=x='(W-w)/2-W*0.3*cos(t/13)':y='H*0.45+H*0.18*sin(t/8)':shortest=1[b2]",
          f"[3:v]scale={cat_w}:-1,format=rgba[cat]",
          f"[b2][cat]overlay=x='(W-w)/2':y='{int(H * (0.06 if H > W else 0.04))}+12*sin(t*1.6)':shortest=1[b3]",
          f"[4:v]format=rgba[cap]", f"[b3][cap]overlay=x=0:y={cap_y}:eof_action=repeat[b4]"]
    last = "b4"
    n_in = 6
    if title:
        tp = os.path.join(work, "title.png")
        _title_png(title, tp, W)
        inputs += ["-loop", "1", "-framerate", str(FPS), "-i", tp]
        fc.append(f"[{n_in}:v]format=rgba[tt]")
        fc.append(f"[{last}][tt]overlay=x=0:y={int(H * (0.06 if H > W else 0.04)) + int(cat_w * 1.02)}:shortest=1[b5]")
        last = "b5"
        n_in += 1
    fc.append(f"[{last}]format=yuv420p[v]")
    m = _music_args(music, volume, seconds)
    if m:
        inputs += ["-stream_loop", "-1", "-i", m[0]]
        fc.append(f"[{n_in}:a]{m[1]}[m]")
        fc.append("[5:a][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        amap = "[a]"
    else:
        amap = "5:a"
    script = os.path.join(work, "graph.txt")
    with open(script, "w") as f:
        f.write(";\n".join(fc))
    from recap_engine import filter_script_args
    cmd = ["ffmpeg", "-y", "-v", "error", "-progress", "pipe:1", "-nostats", *inputs, *filter_script_args(script), "-map", "[v]", "-map", amap,
           "-t", f"{seconds:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in p.stdout:
        if line.startswith("out_time_us=") and on_progress:
            try:
                on_progress(min(1.0, int(line.split("=")[1]) / 1e6 / max(seconds, 1)))
            except ValueError:
                pass
    err = p.stderr.read()
    if p.wait() != 0:
        log("ffmpeg: " + err[-800:])
        raise RuntimeError("ffmpeg failed")


def apply_tone(wav: str, tone: str, log) -> float:
    """Applies the voice tone in place. -> the time scale it caused (cue times are multiplied by it)."""
    stretch, filt = TONES.get(tone, TONES["standard"])
    if not filt:
        return 1.0
    out = wav + ".tone.wav"
    _run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af", filt, "-ar", str(SR), "-ac", "1", out], log)
    os.replace(out, wav)
    return 1.0 / stretch


def make_device_sound(voice_wav: str, seconds: float, music, volume, out: str, log):
    """The story video's sound for the phone (it copies these AAC packets into the video it draws): voice + looped music, AAC in .m4a."""
    m = _music_args(music, volume, seconds)
    if m:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", voice_wav, "-stream_loop", "-1", "-i", m[0], "-filter_complex",
               f"[1:a]{m[1]}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]", "-map", "[a]"]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", voice_wav, "-map", "0:a"]
    _run(cmd + ["-t", f"{seconds:.2f}", "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], log)


def run(tid: str, text: str, voice: str, speed: float, kind: str, aspect: str, music: str | None, volume: float, title: str,
        tone: str = "standard", render: str = "device"):
    work = tempfile.mkdtemp(prefix=f"tta_{tid}_")
    lines: list[str] = []

    def log(msg):
        lines.append(f"{time.strftime('%H:%M:%S')} {msg}")
        print(f"[text-audio {tid}] {msg}", flush=True)

    t0 = time.time()
    try:
        _set(tid, status="running", stage="Reading the text aloud", data={"progress": 3})
        pieces = chunks(text)
        log(f"{len(pieces)} pieces, {len(text)} characters, voice {voice}, speed {speed}, {kind}")
        voice_share = 0.75 if kind == "video" else 0.9
        last = [0.0]

        def vp(f):
            pct = round(3 + f * (voice_share * 100 - 3))
            if pct - last[0] >= 2:
                last[0] = pct
                _set(tid, data={"progress": pct})

        samples, cues = voice_all(pieces, voice, speed, work, vp)
        seconds = samples.size / nara_tts.SAMPLE_RATE
        wav = os.path.join(work, "voice.wav")
        nara_tts.write_wav(wav, samples)
        scale = apply_tone(wav, tone, log)
        if scale != 1.0:   # cue times follow the stretch; the length is read back (an echo adds a short tail)
            cues = [(a * scale, b * scale, t) for a, b, t in cues]
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", wav], capture_output=True, text=True)
            try:
                seconds = float(r.stdout.strip())
            except ValueError:
                seconds *= scale
        log(f"voiced {seconds:.1f} s in {time.time() - t0:.0f} s, tone {tone}")
        base = f"tta_{tid}"
        srt = os.path.join(OUTPUT_DIR, base + ".srt")
        write_srt(cues, srt)
        files = {"srt": storage.put_output(srt)}
        if kind == "video" and render == "device":   # the phone draws it (storyRender.js): sound + timings only
            _set(tid, stage="Preparing the sound", data={"progress": 92})
            out = os.path.join(OUTPUT_DIR, base + "_sound.m4a")
            make_device_sound(wav, seconds, music, volume, out, log)
            files["sound"] = storage.put_output(out)
            log(f"sound ready in {time.time() - t0:.0f} s (the phone draws the video)")
            _set(tid, status="done", stage="Done", finished_at=utcnow(),
                 data={"progress": 100, "files": files, "seconds": round(seconds, 1), "took": round(time.time() - t0, 1), "log": lines[-60:],
                       "cues": [[round(a, 3), round(b, 3), t] for a, b, t in cues], "device": True})
            return
        if kind == "video":
            _set(tid, stage="Making the video", data={"progress": round(voice_share * 100)})
            out = os.path.join(OUTPUT_DIR, base + ".mp4")
            last[0] = 0

            def rp(f):
                pct = round(voice_share * 100 + f * (99 - voice_share * 100))
                if pct - last[0] >= 2:
                    last[0] = pct
                    _set(tid, data={"progress": pct})

            make_video(wav, seconds, cues, aspect, music, volume, title, out, work, log, rp)
            files["video"] = storage.put_output(out)
        else:
            _set(tid, stage="Saving the audio", data={"progress": 92})
            out = os.path.join(OUTPUT_DIR, base + ".mp3")
            make_audio(wav, seconds, music, volume, out, log)
            files["audio"] = storage.put_output(out)
        log(f"done in {time.time() - t0:.0f} s")
        _set(tid, status="done", stage="Done", finished_at=utcnow(),
             data={"progress": 100, "files": files, "seconds": round(seconds, 1), "took": round(time.time() - t0, 1), "log": lines[-60:]})
    except Exception as exc:   # noqa: BLE001
        log(f"failed: {exc}")
        _refund(tid)
        _set(tid, status="error", stage="Failed", error=str(exc)[:2000], finished_at=utcnow(), data={"log": lines[-60:]})
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cleanup_orphans():
    with Session() as s:
        ids = [t.id for t in s.execute(select(TextAudio).where(TextAudio.status.in_(("queued", "running")))).scalars()]
    for tid in ids:
        _refund(tid)
        _set(tid, status="error", stage="Failed", error="the server restarted", finished_at=utcnow())


# ---------- API ----------

def _view(t: TextAudio) -> dict:
    from main import _file_url
    d = t.data or {}
    files = {}
    for k, key in (d.get("files") or {}).items():
        if storage.output_exists(key):
            files[k] = {"url": _file_url(key, False), "download_url": _file_url(key, True)}
    return {"id": t.id, "status": t.status, "stage": t.stage, "progress": 100 if t.status == "done" else (d.get("progress") or 0),
            "kind": d.get("kind"), "voice": d.get("voice"), "title": d.get("title") or "", "preview": d.get("preview") or "",
            "chars": d.get("chars"), "seconds": d.get("seconds"), "files": files, "error": FAILED if t.status == "error" else None,
            "device": bool(d.get("device")), "cues": d.get("cues") if d.get("device") else None, "aspect": d.get("aspect"),
            "look": d.get("look") or {}, "tone": d.get("tone") or "standard",
            "credits": round(((t.charged_seconds or 0) + (t.credit_seconds or 0)) / 60, 2),
            "created_at": t.created_at.isoformat() if t.created_at else None}


@router.get("/api/text-audio")
def list_mine(user: User = Depends(auth.current_user)):
    with Session() as s:
        rows = s.execute(select(TextAudio).where(TextAudio.user_id == user.id).order_by(TextAudio.created_at.desc()).limit(30)).scalars().all()
        return {"available": nara_tts.enabled(), "voices": [f"{nara_tts.PREFIX}{v}" for v in nara_tts.available()],
                "credits_per_minute": credit_rate(plans.plan_of(user)), "audio_credits_per_minute": 0, "max_chars": MAX_CHARS,
                "tones": list(TONES), "loops": loops(), "items": [_view(t) for t in rows]}


def loops() -> list[dict]:
    """Loop videos for story backgrounds: every story_loops/<id>.mp4 (+ a .jpg poster)."""
    out = []
    for f in sorted(LOOPS.glob("*.mp4")) if LOOPS.is_dir() else []:
        en, mm = LOOP_NAMES.get(f.stem, (f.stem.replace("_", " ").replace("-", " ").title(), f.stem))
        out.append({"id": f.stem, "name": en, "name_my": mm, "url": f"/api/story-loops/{f.name}",
                    "poster": f"/api/story-loops/{f.stem}.jpg" if (LOOPS / f"{f.stem}.jpg").exists() else None})
    return out


@router.get("/api/story-loops/{name}")
def loop_file(name: str, request: Request):
    """A loop video / its poster, open without login (an <img> / the phone's decoder cannot send it), with ranges."""
    if not re.fullmatch(r"[a-z0-9_-]{1,40}\.(mp4|jpg)", name or "") or not (LOOPS / name).is_file():
        raise HTTPException(status_code=404, detail="Not found.")
    import ranged
    resp = ranged.file_response(request, str(LOOPS / name), "video/mp4" if name.endswith(".mp4") else "image/jpeg", None)
    resp.headers["Cache-Control"] = "public, max-age=604800"
    return resp


@router.get("/api/text-audio/{tid}")
def get_one(tid: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        t = s.get(TextAudio, tid)
        if t is None or t.user_id != user.id:
            raise HTTPException(status_code=404, detail="Not found.")
        return _view(t)


@router.delete("/api/text-audio/{tid}")
def delete_one(tid: str, user: User = Depends(auth.current_user)):
    with Session() as s:
        t = s.get(TextAudio, tid)
        if t is None or t.user_id != user.id:
            raise HTTPException(status_code=404, detail="Not found.")
        if t.status in ("queued", "running"):
            raise HTTPException(status_code=409, detail="This one is still being made.")
        for key in (t.data or {}).get("files", {}).values():
            storage.delete_output(key)
        s.delete(t)
        s.commit()
    return {"ok": True}


@router.post("/api/text-audio/read")
def read_upload(file: UploadFile = File(...), user: User = Depends(auth.current_user)):
    """Turn an uploaded file into text for the text box (nothing is stored)."""
    pdf = (file.filename or "").lower().endswith(".pdf")
    limit = MAX_PDF_BYTES if pdf else MAX_FILE_BYTES
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail="PDF files can be at most 15 MB." if pdf else "Text files can be at most 2 MB.")
    try:
        text = clean(read_file(file.filename or "", data))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=NO_PDF_TEXT if "no text" in str(exc) else BAD_FILE)
    except Exception:
        raise HTTPException(status_code=400, detail=BAD_FILE)
    if not text:
        raise HTTPException(status_code=400, detail=EMPTY)
    return {"text": text[:MAX_CHARS + 2000], "chars": len(text), "too_long": len(text) > MAX_CHARS}


@router.post("/api/text-audio")
def create(text: str = Form(""), voice: str = Form("nara:shoon"), speed: float = Form(1.0), kind: str = Form("audio"),
           aspect: str = Form("9:16"), music: str = Form(""), music_volume: float = Form(0.18), title: str = Form(""),
           tone: str = Form("standard"), look: str = Form(""), render: str = Form("device"),
           user: User = Depends(auth.current_user)):
    if S.maintenance():
        raise HTTPException(status_code=503, detail="We're temporarily not accepting new work. Please try again later.")
    if S.upload_pause():
        raise HTTPException(status_code=503, detail=S.UPLOAD_PAUSED)
    if not nara_tts.enabled():
        raise HTTPException(status_code=503, detail=OFF)
    text = clean(text)
    if not text or not chunks(text):
        raise HTTPException(status_code=400, detail=EMPTY)
    if len(text) > MAX_CHARS:
        raise HTTPException(status_code=400, detail=TOO_LONG)
    if not voice.startswith(nara_tts.PREFIX):
        voice = nara_tts.PREFIX + voice
    try:
        vid = nara_tts.voice_id(voice)
    except Exception:
        raise HTTPException(status_code=400, detail="Please choose one of the voices.")
    if vid not in nara_tts.available():
        raise HTTPException(status_code=400, detail="Please choose one of the voices.")
    kind = "video" if kind == "video" else "audio"
    aspect = aspect if aspect in SIZES else "9:16"
    speed = min(max(float(speed or 1.0), 0.8), 1.4)
    volume = min(max(float(music_volume or 0), 0.0), 1.0)
    title = " ".join((title or "").split())[:80]
    tone = tone if tone in TONES else "standard"
    render = "server" if render == "server" else "device"
    try:   # the story video's look (background, subtitle colour / size / place), kept for the phone that draws it
        import json
        raw = json.loads(look) if look else {}
        look_v = {k: raw[k] for k in ("bg", "color", "size", "pos", "box", "font") if k in raw and isinstance(raw[k], (str, int, float, bool))}
        if "y" in raw and isinstance(raw["y"], (int, float)) and not isinstance(raw["y"], bool):
            look_v["y"] = round(min(max(float(raw["y"]), 0.05), 0.95), 3)
    except Exception:
        look_v = {}
    with Session() as s:
        busy = s.execute(select(TextAudio).where(TextAudio.user_id == user.id, TextAudio.status.in_(("queued", "running")))).scalars().first()
    if busy is not None:
        raise HTTPException(status_code=429, detail="Your last text is still being read. Please wait for it to finish.")
    tid = uuid.uuid4().hex[:12]
    est = estimate_seconds(text, voice, speed)
    with admission_session() as s:
        u = s.get(User, user.id)
        cost = cost_seconds(est, plans.plan_of(u), kind)
        daily, monthly = plans.allowance_minutes(u)
        free = max(0.0, min(daily * 60 - used_seconds_today(s, user.id), monthly * 60 - used_seconds_month(s, user.id)))
        credit_part = max(0.0, cost - free)
        if credit_part > 0:
            taken = s.execute(update(User).where(User.id == user.id, User.credit_seconds >= credit_part - 1e-6)
                              .values(**plan_credits.take_values(credit_part))).rowcount
            if not taken:
                raise HTTPException(status_code=402, detail=NOT_ENOUGH)
        s.add(TextAudio(id=tid, user_id=user.id, status="queued", stage="Queued", charged_seconds=cost - credit_part, credit_seconds=credit_part,
                        data={"kind": kind, "voice": voice, "speed": speed, "aspect": aspect, "music": music or None, "title": title,
                              "tone": tone, "look": look_v,
                              "chars": len(text), "estimate": round(est, 1), "preview": text[:120]}))
    print(f"[text-audio {tid}] user {user.id}: {kind}, {len(text)} chars, {voice}, ~{est:.0f} s, {cost / 60:.1f} credits", flush=True)
    _pool.submit(run, tid, text, voice, speed, kind, aspect, music or None, volume, title, tone, render)
    with Session() as s:
        return _view(s.get(TextAudio, tid))
