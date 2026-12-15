"""Read a video's burned-in subtitles as text, to help the transcription (owner, 2026-12-15).

Gemini mishears names and similar-sounding words (clip A: 渔船 "fishing boat" heard as 愚蠢 "stupid"; ~5.5% of its source characters
differed from the subtitles). When the picture already shows the line in Chinese / English, each transcription part gets the subtitle
text of its own time span as a reference in the prompt; the timings still come from the audio.

How: the band found by subtitle_detect.detect_text_regions is cropped by ffmpeg at READ_FPS frames per second and only the reader runs
(no text detection: ~15 ms per frame instead of ~320 ms); consecutive reads of the same line are merged and the most common read kept.
Only for scripts the reader knows (Chinese, English): a Burmese / Thai band gives no text and no hint.
"""
import difflib
import os
import subprocess

import numpy as np

READ_FPS = float(os.getenv("SUBTITLE_HINT_FPS", "2"))
MIN_SCORE = 0.8      # reads below this are dropped (blur, half-faded line, a script the reader does not know)
SAME_LINE = 0.6      # two reads at least this similar are the same subtitle line
MAX_LINES = 80       # per transcription part (a 50 s part has ~15-30)
_STRIP = " ，,。.、·-_|"


def _known_char(ch: str) -> bool:
    return "一" <= ch <= "鿿" or "㐀" <= ch <= "䶿" or ("a" <= ch.lower() <= "z") or ch.isdigit()


def readable(texts) -> bool:
    """Did detection read the subtitle band as Chinese / English (so the reader can give a useful transcript)?"""
    chars = [ch for t in texts or [] for ch in t if not ch.isspace()]
    good = [t for t in texts or [] if len(t.strip()) >= 2]
    return len(good) >= 3 and len(chars) >= 10 and sum(map(_known_char, chars)) >= 0.7 * len(chars)


def _band_frames(path: str, rect, start: float, end: float, W: int, H: int):
    x0, y0, x1, y1 = rect
    x = int(max(0.0, x0 - 0.05) * W)
    w = int(min(1.0, x1 + 0.05) * W) - x
    y = int(max(0.0, y0 - 0.01) * H)
    h = int(min(1.0, y1 + 0.01) * H) - y
    w, h = w - w % 2, h - h % 2
    if w < 16 or h < 8:
        return
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{max(0.1, end - start):.3f}", "-i", path, "-an",
                             "-vf", f"fps={READ_FPS},crop={w}:{h}:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = w * h * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield start + i / READ_FPS, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        proc.stdout.close()
        proc.wait()


def read_band(path: str, rect, start: float, end: float) -> list[dict]:
    """[{start, end, text}] in SOURCE seconds: the subtitle lines shown between start and end in the band `rect` (fractions)."""
    from common import display_size
    from subtitle_detect import _engine
    W, H = display_size(path)
    eng = _engine()
    reads = []
    for t, img in _band_frames(path, rect, start, end, W, H):
        res, _ = eng(img, use_det=False, use_cls=False)
        text = "".join(r[0] for r in (res or []) if r[1] >= MIN_SCORE).strip(_STRIP).strip()
        if text and sum(map(_known_char, text)) < 0.7 * len(text.replace(" ", "")):
            text = ""   # mostly symbols the reader guessed: not a line
        reads.append((t, text))
    lines: list[dict] = []
    open_line = False
    for t, text in reads:
        if not text:
            open_line = False
            continue
        last = lines[-1] if lines else None
        if last and open_line and difflib.SequenceMatcher(None, last["reads"][-1], text).ratio() >= SAME_LINE:
            last["end"] = t + 1 / READ_FPS
            last["reads"].append(text)
        else:
            lines.append({"start": t, "end": t + 1 / READ_FPS, "reads": [text]})
            open_line = True
    out = []
    for ln in lines:
        if len(ln["reads"]) < 2 and len(lines) > 1:   # seen in one frame only: a flicker or a half-faded line
            continue
        out.append({"start": round(ln["start"], 1), "end": round(ln["end"], 1),
                    "text": max(set(ln["reads"]), key=ln["reads"].count)})
    return out[:MAX_LINES]


def prompt_note(lines: list[dict], offset: float) -> str:
    """The prompt paragraph for one transcription part (times relative to the part's audio)."""
    if not lines:
        return ""
    rows = "\n".join(f"{max(0.0, ln['start'] - offset):.1f}-{max(0.0, ln['end'] - offset):.1f}: {ln['text']}" for ln in lines)
    return ("\nON-SCREEN SUBTITLES: the video shows burned-in subtitles in the source language. A text reader saw these lines "
            "(seconds from the start of this audio: text). They give the exact words spoken, including names, but may contain reading "
            "mistakes and may start or end a little before or after the speech. Use them to get the words and names right: when the "
            "audio is unclear or sounds like a similar word, trust the subtitle. Still take every start/end time from the AUDIO, "
            "transcribe speech that has no subtitle, and ignore subtitle lines nobody says. The subtitles say nothing about segments or "
            "punctuation: keep the SEGMENTS, LENGTH and PUNCTUATION rules above (a segment may cover several subtitle lines, and every "
            "translated_text still ends with ။ or ၊).\n" + rows + "\n")
