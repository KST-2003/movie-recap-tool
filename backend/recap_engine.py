"""Timeline-based sync engine for dubbed recap videos.

The dubbed audio drives the timeline: each source scene is stretched (slowed or
frozen) until its translated voice-over fits, so audio, video and captions stay
aligned no matter how long the translation runs.
"""
import json
import math
import os
import threading
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

from PIL import Image, ImageDraw, ImageFont

from admin import settings as runtime_settings

BREATH = 0.10  # silence kept after each voice clip so clips never run together
MIN_SCENE = 0.05

# NotoSansMyanmar.ttc index of the Bold face; the other candidates are single-face files.
FONT_CANDIDATES = [
    (os.getenv("BURMESE_FONT_PATH", ""), 0),
    ("/System/Library/Fonts/NotoSansMyanmar.ttc", 1),
    ("/System/Library/Fonts/Supplemental/Myanmar Sangam MN.ttc", 0),
    (os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "NotoSansMyanmar-Bold.ttf"), 0),   # shipped with the app (SIL OFL, see fonts/NOTICE.txt): a Linux server has no Burmese font and the captions came out as empty boxes
    ("/usr/share/fonts/truetype/noto/NotoSansMyanmar-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf", 0),
    ("C:/Windows/Fonts/mmrtext.ttf", 0),
]

# ---------- subtitle style (chosen in the editor) ----------
_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
# id -> font file shipped in backend/fonts (all SIL OFL, see fonts/NOTICE.txt). The same files are served to the browser
# (frontend/public/fonts) so the on-device render and the editor's sample use the same letters. "sans" = the look before styles existed.
CAPTION_FONTS = {"sans": "NotoSansMyanmar-Bold.ttf", "sans-regular": "NotoSansMyanmar-Regular.ttf",
                 "serif": "NotoSerifMyanmar-Bold.ttf", "padauk": "Padauk-Bold.ttf"}
CAPTION_POSITIONS = ("auto", "bottom", "middle", "top", "custom")   # custom = dragged: `y` is the height of the subtitle's middle; auto = where the original subtitle was (or near the bottom)
DEFAULT_CAPTION_STYLE = {"font": "sans", "size": 1.0, "color": "#FFEB3B", "outline": "#000000",
                         "bg": "#000000", "bg_opacity": 0.59, "position": "auto", "y": 0.85}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def caption_style(raw: dict | None) -> dict:
    """A complete, safe style from whatever was stored / sent: unknown or broken values fall back to the default look."""
    st = dict(DEFAULT_CAPTION_STYLE)
    raw = raw if isinstance(raw, dict) else {}
    if raw.get("font") in CAPTION_FONTS:
        st["font"] = raw["font"]
    if raw.get("position") in CAPTION_POSITIONS:
        st["position"] = raw["position"]
    for key in ("color", "bg"):
        if isinstance(raw.get(key), str) and _HEX.match(raw[key]):
            st[key] = raw[key].upper()
    if "outline" in raw:   # "" = no outline
        st["outline"] = raw["outline"].upper() if isinstance(raw["outline"], str) and _HEX.match(raw["outline"]) else ""
    try:
        if raw.get("size") is not None:
            st["size"] = round(min(max(float(raw["size"]), 0.6), 1.8), 2)
        if raw.get("bg_opacity") is not None:
            st["bg_opacity"] = round(min(max(float(raw["bg_opacity"]), 0.0), 1.0), 2)
        if raw.get("y") is not None:
            st["y"] = round(min(max(float(raw["y"]), 0.05), 0.95), 3)
    except (TypeError, ValueError):
        pass
    return st


def _rgb(hex_colour: str) -> tuple:
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


MAX_CAPTION_LINES = 2   # a subtitle is never drawn on more than 2 lines: the font shrinks instead (keep equal to deviceRenderPlan.js)


def caption_font_px(width: int, size_px: int | None, style: dict) -> int:
    """Font size of the captions in px: the automatic size (from the original subtitle, else 5% of the width) x the style's size."""
    size = max(int(width * 0.05), 18)
    if size_px:  # match the original subtitle (slightly bigger), within sane bounds
        size = int(min(max(size_px, width * 0.035), width * 0.075))
    return int(min(max(size * style["size"], 12), width * 0.14))


def caption_box(fx: "EffectOptions", W: int, H: int, reframed: bool) -> tuple[int, int, str]:
    """(height, top, vertical alignment) of the strip of the output frame the captions are drawn in."""
    st = caption_style(fx.caption_style)
    cap_h = int(H * min(0.22 * max(1.0, st["size"]), 0.45))
    if st["position"] == "top":
        return cap_h, int(H * 0.05), "top"
    if st["position"] == "middle":
        return cap_h, (H - cap_h) // 2, "middle"
    if st["position"] == "custom":   # dragged in the preview: the subtitle's middle sits at y (fraction of the height), kept inside the frame
        return cap_h, max(0, min(int(H * st["y"]) - cap_h // 2, H - cap_h)), "middle"
    if st["position"] == "auto" and fx.subtitle_rect and not reframed:  # sit exactly where the blurred source subtitles were
        cy = min(fx.subtitle_rect[1] + fx.subtitle_rect[3] + int(H * 0.01), H)
        return cap_h, max(0, min(cy - cap_h, H - cap_h)), "bottom"
    return cap_h, H - cap_h - int(H * 0.04), "bottom"


@dataclass
class SyncOptions:
    allow_speedup: bool = False  # speed up voice (up to max_speedup) before slowing video
    max_speedup: float = 1.15
    min_video_speed: float = 0.7  # slowest the video may play before freezing the last frame
    min_manual_tempo: float = 0.7  # slowest voice speed the editor may set for a line (recap: 1.0, owner 2026-12-15)


@dataclass
class EffectOptions:
    blur_subtitles: bool = False
    blur_watermark: bool = False
    flip_h: bool = False
    flip_v: bool = False
    speed: float = 1.0
    brightness: float = 0.0  # -1..1
    contrast: float = 1.0  # 0..2
    saturation: float = 1.0  # 0..3
    logo_path: str | None = None
    logo_width_frac: float = 0.15
    logo_position: str = "top-right"
    logo_above_captions: bool = False  # layer order: False = subtitle on top of the logo (default), True = logo on top of the subtitle
    logo_xy: tuple | None = None  # dragged position (left, top) as fractions of the frame; overrides logo_position
    extra_blur_rects: list = field(default_factory=list)  # user-drawn boxes, pixel rects IN THE OUTPUT FRAME, blurred the whole video
    out_size: tuple | None = None  # (width, height) of the final frame; None = same as the source
    fit_mode: str = "blur"         # blur: whole picture over a blurred copy | crop: fill the frame, pan_x/pan_y pick the part kept
    pan_x: float = 0.5
    pan_y: float = 0.5
    captions: bool = True
    subtitle_rect: tuple | None = None  # pixel (x, y, w, h) of detected source subtitles; None = nothing to blur
    watermark_rects: list = field(default_factory=list)  # detected static-text watermarks, pixel rects
    subtitle_windows: list | None = None  # [(start, end)] SOURCE seconds when the source subtitle is really on screen; None = blur the band all the time
    subtitle_sizes: dict | None = None  # {"rects": [pixel (x, y, w, h)], "spans": [(start, end, k)] SOURCE seconds}: the smaller box that fits the subtitle then; outside the spans the whole band
    background_path: str | None = None  # separated music/effects track to keep under the new voice
    background_volume: float = 0.35
    duck_background: bool = False     # lower the background track while the new voice speaks (sidechain compression)
    source_audio: bool = False        # no dubbing: keep the video's own audio (subtitles-only mode)
    caption_px: int | None = None     # caption font size in px (set from the original subtitle height); None = default
    caption_style: dict | None = None  # font / size / colours / position chosen in the editor (see caption_style()); None = default look
    zoom: float = 1.0                 # 1..2: the finished picture zoomed about its centre (owner, 2026-12-04)
    auto_zoom: bool = False           # slow gentle zoom in and out over the whole video (zoom_at)
    border_frac: float = 0.0          # coloured frame over the picture's edges, thickness as a share of the frame's short side (0..0.08)
    border_color: str = "#ffffff"
    caption_phrases: bool = False     # story mode: short captions, one phrase (~1-2.5 s) at a time instead of one sentence


@dataclass
class Scene:
    src_start: float
    src_end: float
    video_speed: float = 1.0
    freeze: float = 0.0
    out_len: float = 0.0
    audio_index: int | None = None  # index into the segment list
    tempo: float = 1.0
    audio_len: float = 0.0  # voice length after tempo
    native_tempo: float = 1.0  # speed already voiced INTO the clip (Nara, pipeline.native_speed); `tempo` is then only the rest
    text: str = ""
    out_start: float = 0.0
    action: str = "natural"


def plan_timeline(segments: list[dict], video_duration: float, opts: SyncOptions) -> list[Scene]:
    """segments: dicts with start, translated_text, audio_dur (sorted or not)."""
    order = sorted(range(len(segments)), key=lambda i: segments[i]["start"])
    starts, kept = [], []
    for i in order:
        s = min(max(0.0, segments[i]["start"]), video_duration)
        if starts and s <= starts[-1] + MIN_SCENE:
            continue  # collapse near-duplicate starts; keep the earlier segment
        starts.append(s)
        kept.append(i)

    scenes: list[Scene] = []
    if not kept or starts[0] > MIN_SCENE:
        lead_end = starts[0] if kept else video_duration
        scenes.append(Scene(0.0, lead_end, out_len=lead_end))
    elif kept:
        starts[0] = 0.0

    for n, i in enumerate(kept):
        src_start = starts[n]
        src_end = starts[n + 1] if n + 1 < len(kept) else video_duration
        slot = max(src_end - src_start, MIN_SCENE)
        dur = float(segments[i]["audio_dur"])
        sc = Scene(src_start, src_end, audio_index=i, text=segments[i]["translated_text"])

        tempo = 1.0
        manual = segments[i].get("tempo")  # editor override: fixed voice speed for this line
        if manual:
            tempo = min(max(float(manual), opts.min_manual_tempo, 0.7), 1.6)
        elif opts.allow_speedup and dur + BREATH > slot:
            tempo = min(opts.max_speedup, dur / max(slot - BREATH, 0.1))
            tempo = max(tempo, 1.0)
        audio_len = dur / tempo
        need = audio_len + BREATH

        speed, new_len, freeze = 1.0, slot, 0.0
        if need > slot:
            speed = max(opts.min_video_speed, slot / need)
            new_len = slot / speed
            if need > new_len:
                freeze = need - new_len
        sc.tempo, sc.audio_len = tempo, audio_len
        sc.video_speed, sc.freeze = speed, freeze
        sc.out_len = new_len + freeze
        sc.action = "natural" if need <= slot else ("slow" if freeze == 0 else "slow+freeze")
        if tempo > 1.0:
            sc.action = "speedup" if need <= slot / speed else sc.action + "+speedup"
        scenes.append(sc)

    t = 0.0
    for sc in scenes:
        sc.out_start = t
        t += sc.out_len
    return scenes


MAX_PICTURE_SPEEDUP = float(os.getenv("MAX_PICTURE_SPEEDUP", "1.25"))   # fit_picture may play the picture at most this much faster


def fit_picture(sc: Scene, audio_len: float, min_video_speed: float = 0.7) -> Scene:
    """Re-plan ONE scene's picture for a voice of `audio_len` seconds (after the tempo), keeping the voice as it is: the picture plays
    slower (down to min_video_speed, then freezes) when the voice is longer, FASTER (up to MAX_PICTURE_SPEEDUP) when it is shorter.
    Used when a voice must not be slowed down to fill its scene (owner 2026-12-15). out_start of the later scenes is the caller's job."""
    slot = max(sc.src_end - sc.src_start, MIN_SCENE)
    need = audio_len + BREATH
    speed = min(max(slot / need, min_video_speed), MAX_PICTURE_SPEEDUP)
    new_len = slot / speed
    freeze = max(0.0, need - new_len)
    sc.audio_len, sc.video_speed, sc.freeze, sc.out_len = audio_len, speed, freeze, new_len + freeze
    sc.action = ("faster picture" if speed > 1.0 else "natural" if need <= slot else ("slow" if freeze == 0 else "slow+freeze"))
    if sc.tempo > 1.0 or sc.native_tempo > 1.0:
        sc.action += "+speedup"
    return sc


# ---------- captions ----------

FALLBACK_FONTS = [
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _load_fallback(size: int):
    for path in FALLBACK_FONTS:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _is_myanmar(ch: str) -> bool:
    return "\u1000" <= ch <= "\u109f" or "\ua9e0" <= ch <= "\ua9ff" or "\uaa60" <= ch <= "\uaa7f"


def _runs(text: str):
    """Split into (text, is_myanmar) runs; spaces and punctuation stay with the preceding run."""
    runs: list[list] = []
    for ch in text:
        kind = _is_myanmar(ch) if ch.isalnum() or _is_myanmar(ch) else (runs[-1][1] if runs else True)
        if runs and runs[-1][1] == kind:
            runs[-1][0] += ch
        else:
            runs.append([ch, kind])
    return [(t, k) for t, k in runs]


class Fonts:
    """Myanmar face with a Latin/digit fallback; the Myanmar font has no Latin glyphs."""

    def __init__(self, size: int, font_id: str = "sans"):
        self.size = size
        self.main = _load_font(size, font_id)
        self.alt = _load_fallback(size)
        try:
            self.ascent, self.descent = self.main.getmetrics()
        except AttributeError:
            self.ascent, self.descent = size, size // 4

    def width(self, draw, text: str) -> float:
        return sum(draw.textlength(t, font=self.main if my else self.alt) for t, my in _runs(text))

    def draw(self, draw, x: float, baseline: float, text: str, fill=(255, 235, 59, 255), stroke=(0, 0, 0, 255)):
        for t, my in _runs(text):
            font = self.main if my else self.alt
            draw.text((x, baseline), t, font=font, anchor="ls", fill=fill,
                      **({"stroke_width": max(1, self.size // 22), "stroke_fill": stroke} if stroke else {}))
            x += draw.textlength(t, font=font)


def burmese_font_available() -> bool:
    return any(path and os.path.isfile(path) for path, _ in FONT_CANDIDATES)


def _load_font(size: int, font_id: str = "sans"):
    chosen = [(os.path.join(_FONT_DIR, CAPTION_FONTS[font_id]), 0)] if font_id != "sans" and font_id in CAPTION_FONTS else []
    for path, index in chosen + FONT_CANDIDATES:
        if path and os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size, index=index, layout_engine=ImageFont.Layout.RAQM)
            except Exception:
                try:
                    return ImageFont.truetype(path, size, index=index)
                except Exception:
                    continue
    return ImageFont.load_default()


def _is_base(ch: str) -> bool:
    # Safe break points inside unspaced Burmese: before a consonant/independent vowel, never before a mark.
    return "\u1000" <= ch <= "\u1021" or ch in " \u104a\u104b"


def _wrap(draw, text: str, fonts: "Fonts", max_w: int) -> list[str]:
    def width(s):
        return fonts.width(draw, s)

    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if width(trial) <= max_w:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if width(word) <= max_w:
            cur = word
            continue
        for ch in word:  # unspaced run longer than a line: break on base letters
            if width(cur + ch) > max_w and cur and _is_base(ch):
                lines.append(cur)
                cur = ""
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def render_caption(text: str, path: str, width: int, height: int, max_lines: int = MAX_CAPTION_LINES, size_px: int | None = None,
                   style: dict | None = None, valign: str = "bottom"):
    st = caption_style(style)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    size = caption_font_px(width, size_px, st)
    max_w = int(width * 0.88)
    fill, stroke = (*_rgb(st["color"]), 255), ((*_rgb(st["outline"]), 255) if st["outline"] else None)
    box = (*_rgb(st["bg"]), int(round(st["bg_opacity"] * 255)))
    while True:
        fonts = Fonts(size, st["font"])
        lines = _wrap(draw, text, fonts, max_w)
        line_h = int((fonts.ascent + fonts.descent) * 1.12) + 6
        if (len(lines) <= max_lines and len(lines) * line_h <= height - 16) or size <= 10:
            break
        size -= 2
    total_h = len(lines) * line_h
    y = 8 if valign == "top" else ((height - total_h) // 2 if valign == "middle" else height - total_h - 8)
    y = max(y, 0)
    for line in lines:
        tw = fonts.width(draw, line)
        x = (width - tw) / 2
        if box[3]:
            draw.rounded_rectangle([x - 14, y + 2, x + tw + 14, y + line_h - 2], radius=8, fill=box)
        fonts.draw(draw, x, y + 3 + fonts.ascent * 1.06, line, fill=fill, stroke=stroke)
        y += line_h
    img.save(path)


def _split_sentences(text: str, min_chars: int = 12) -> list[str]:
    """Split on sentence enders (Burmese ။, . ! ? and CJK equivalents); fold tiny pieces into a neighbour."""
    parts = [p.strip() for p in re.findall(r"[^။.!?！？。]+[။.!?！？。]*", text) if p.strip()]
    merged: list[str] = []
    for part in parts:
        if merged and len(merged[-1]) < min_chars:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    if len(merged) > 1 and len(merged[-1]) < min_chars:
        tail = merged.pop()
        merged[-1] = f"{merged[-1]} {tail}"
    return merged or [text.strip()]


# ---------- short phrase captions (story mode) ----------

_MM_STOPS = "။၊"


def _mm_syllable_start(text: str, j: int) -> bool:
    """True when a Burmese syllable starts at text[j], so a caption may break before it: a consonant / independent vowel that is not
    the lower half of a stack (after virama U+1039) and not a killed final (before asat U+103A or virama)."""
    c = text[j]
    if not (0x1000 <= ord(c) <= 0x1021 or 0x1023 <= ord(c) <= 0x102A):
        return False
    if j > 0 and text[j - 1] == "\u1039":
        return False
    return not (j + 1 < len(text) and text[j + 1] in "\u103a\u1039")


def _cut_long_piece(piece: str, max_chars: int, fits=None) -> list[str]:
    """Split a piece with no spaces at syllable starts (never inside a stacked or killed consonant), about max_chars each
    (and, with `fits`, never wider than one caption line)."""
    def syllable(j):   # the whole syllable starting at j (a 3-char look-ahead let a long one like လိုက် overflow the line)
        k = j + 1
        while k < len(piece) and not _mm_syllable_start(piece, k):
            k += 1
        return piece[j:k]

    out, cur = [], ""
    for j, ch in enumerate(piece):
        if cur and _mm_syllable_start(piece, j) and (len(cur) >= max_chars or (fits and not fits(cur + syllable(j)))):
            out.append(cur)
            cur = ""
        cur += ch
    if cur:
        out.append(cur)
    if len(out) > 1 and len(out[-1]) < max_chars // 3 and (fits is None or fits(out[-2] + out[-1])):   # no tiny last piece
        tail = out.pop()   # pop FIRST: `out[-2] += out.pop()` wrote to the wrong item (a piece doubled, another lost) - fixed 2026-12-12
        out[-1] += tail
    return out


def split_phrases(text: str, seconds: float, min_s: float = 1.0, max_s: float = 2.5, fits=None) -> list[str]:
    """Cut one spoken line into caption phrases of about min_s..max_s seconds of speech (time shared by characters). Breaks prefer
    Burmese punctuation (။ ၊), then spaces, then syllable starts; text is never changed or reordered. `fits(phrase)` (optional) = the
    phrase fits on ONE caption line: phrases are then also cut by width, even when that makes them shorter than min_s."""
    text = " ".join(text.split())
    if not text or (seconds <= max_s and (fits is None or fits(text))):
        return [text] if text else []
    cps = len(text) / seconds
    max_chars = max(4, int(cps * max_s))
    min_chars = max(2, int(cps * min_s))
    words = []   # space-separated words, a word ending with ။ / ၊ marks a strong break
    for w in text.split(" "):
        words += _cut_long_piece(w, max_chars, fits) if (len(w) > max_chars or (fits and not fits(w))) else [w]
    out, cur = [], ""
    for w in words:
        joined = f"{cur} {w}" if cur else w
        if cur and (len(joined) > max_chars or (fits and not fits(joined))):
            out.append(cur)
            cur = w
        else:
            cur = joined
        if cur and cur[-1] in _MM_STOPS and len(cur) >= min_chars:
            out.append(cur)
            cur = ""
    if cur:
        if out and len(cur) < min_chars // 2 and len(out[-1]) + len(cur) + 1 <= max_chars * 1.15 and (fits is None or fits(f"{out[-1]} {cur}")):
            out[-1] = f"{out[-1]} {cur}"
        else:
            out.append(cur)
    return out


def phrase_fit(fx: "EffectOptions", W: int, SW: int, SH: int, H: int):
    """Story mode: a test 'does this phrase fit on ONE caption line' with the font and size the render will use (same maths as
    render_caption: usable width 88 % of the frame)."""
    from PIL import Image, ImageDraw
    st = caption_style(fx.caption_style)
    cap_px = fx.caption_px
    if cap_px and (W, H) != (SW, SH):
        cap_px = max(12, int(cap_px * (max if fx.fit_mode == "crop" else min)(W / SW, H / SH)))
    fonts = Fonts(caption_font_px(W, cap_px, st), st["font"])
    draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    limit = W * 0.88 - fonts.size * 0.6   # room for the box padding / outline
    return lambda text: fonts.width(draw, text) <= limit


def caption_fit(fx: "EffectOptions", W: int, SW: int, SH: int, H: int):
    """A test 'is this sentence drawn at the NORMAL size' = it fits on MAX_CAPTION_LINES lines in the caption strip without the font
    shrinking (same maths as render_caption). Owner 2026-12-12: a long sentence shrank to small text on 2 lines; it is now cut into
    several captions shown one after another instead."""
    from PIL import Image, ImageDraw
    st = caption_style(fx.caption_style)
    cap_px = fx.caption_px
    if cap_px and (W, H) != (SW, SH):
        cap_px = max(12, int(cap_px * (max if fx.fit_mode == "crop" else min)(W / SW, H / SH)))
    fonts = Fonts(caption_font_px(W, cap_px, st), st["font"])
    draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    cap_h = int(H * min(0.22 * max(1.0, st["size"]), 0.45))   # = caption_box height
    line_h = int((fonts.ascent + fonts.descent) * 1.12) + 6
    lines_room = max(1, min(MAX_CAPTION_LINES, (cap_h - 16) // max(1, line_h)))
    max_w = int(W * 0.88)
    return lambda text: len(_wrap(draw, text, fonts, max_w)) <= lines_room


def split_to_fit(text: str, fits) -> list[str]:
    """Cut a sentence that `fits` refuses into the fewest pieces that each fit, of about even length. Breaks prefer spaces (after
    ။ ၊ first), else Burmese syllable starts; text is never changed or reordered."""
    text = " ".join(text.split())
    if not text or fits(text):
        return [text] if text else []

    def greedy(max_chars: int) -> list[str]:
        words = []
        for w in text.split(" "):
            words += _cut_long_piece(w, max_chars, fits) if (len(w) > max_chars or not fits(w)) else [w]
        out, cur = [], ""
        for w in words:
            joined = f"{cur} {w}" if cur else w
            if cur and (len(joined) > max_chars or not fits(joined)):
                out.append(cur)
                cur = w
            else:
                cur = joined
        if cur:
            out.append(cur)
        return out

    base = greedy(len(text))   # fewest pieces, but the last one may be a short tail
    n = len(base)
    for k in (1.0, 1.1, 1.2, 1.35, 1.5):   # same count, even lengths (no 1-word tail alone on screen)
        even = greedy(max(4, int(len(text) / n * k) + 1))
        if len(even) == n:
            return even
    return base


def caption_cues(scenes: list[Scene], speed: float, phrases: bool = False, fits=None) -> list[tuple[float, float, str]]:
    """One cue per sentence (phrases=True: one per short phrase, story mode); each scene's speech time is shared out by length.
    Sentence mode with `fits` (caption_fit): a sentence too long for the normal size becomes several cues."""
    cues = []
    for sc in scenes:
        if sc.audio_index is None or not sc.text.strip():
            continue
        start = sc.out_start / speed
        end = (sc.out_start + sc.audio_len + BREATH / 2) / speed
        sentences = split_phrases(sc.text, end - start, fits=fits) if phrases else _split_sentences(sc.text)
        if fits and not phrases:
            sentences = [piece for s in sentences for piece in split_to_fit(s, fits)]
        total = sum(len(x) for x in sentences) or 1
        t = start
        for n, sentence in enumerate(sentences):
            e = end if n == len(sentences) - 1 else t + (end - start) * len(sentence) / total
            cues.append((t, e, sentence))
            t = e
    return cues


def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(cues, path: str):
    with open(path, "w", encoding="utf-8") as f:
        for n, (a, b, text) in enumerate(cues, 1):
            f.write(f"{n}\n{_srt_time(a)} --> {_srt_time(b)}\n{text}\n\n")


def build_caption_track(cues, total_len: float, work_dir: str, tag: str, width: int, height: int,
                        size_px: int | None = None, style: dict | None = None, valign: str = "bottom") -> str:
    """One concat-demuxer playlist of caption PNGs, so FFmpeg needs a single overlay input."""
    blank = os.path.join(work_dir, f"{tag}_blank.png")
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(blank)
    lines, t, files = [], 0.0, [blank]
    for n, (a, b, text) in enumerate(cues):
        a, b = max(a, t), min(b, total_len)
        if b - a < 0.02:
            continue
        if a - t > 0.001:
            lines += [f"file '{blank}'", f"duration {a - t:.3f}"]
        png = os.path.join(work_dir, f"{tag}_cap_{n}.png")
        render_caption(text, png, width, height, size_px=size_px, style=style, valign=valign)
        files.append(png)
        lines += [f"file '{png}'", f"duration {b - a:.3f}"]
        t = b
    lines += [f"file '{blank}'", f"duration {max(total_len - t, 0.04):.3f}", f"file '{blank}'"]
    playlist = os.path.join(work_dir, f"{tag}_captions.txt")
    with open(playlist, "w") as f:
        f.write("\n".join(lines))
    return playlist, files


# ---------- render ----------

def has_audio(path: str) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=index",
                          "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30)
    return bool(out.stdout.strip())


def plan_source_timing(segments: list[dict], video_duration: float) -> list[Scene]:
    """Subtitles-only mode: the video keeps its own timing (no slow-down, no freeze). One scene per line; the caption
    is shown while the original speaker talks (end - start from the transcript)."""
    order = sorted(range(len(segments)), key=lambda i: segments[i]["start"])
    starts, kept = [], []
    for i in order:
        s = min(max(0.0, segments[i]["start"]), video_duration)
        if starts and s <= starts[-1] + MIN_SCENE:
            continue
        starts.append(s)
        kept.append(i)
    scenes: list[Scene] = []
    if not kept or starts[0] > MIN_SCENE:
        lead = starts[0] if kept else video_duration
        scenes.append(Scene(0.0, lead, out_len=lead))
    elif kept:
        starts[0] = 0.0
    for n, i in enumerate(kept):
        a = starts[n]
        b = starts[n + 1] if n + 1 < len(kept) else video_duration
        slot = max(b - a, MIN_SCENE)
        speech = (segments[i].get("end") or (a + slot * 0.9)) - segments[i]["start"]
        sc = Scene(a, b, audio_index=i, text=segments[i]["translated_text"], out_len=slot)
        sc.audio_len = min(max(speech, 0.8), max(slot - 0.05, 0.3))
        sc.action = "source"
        scenes.append(sc)
    t = 0.0
    for sc in scenes:
        sc.out_start = t
        t += sc.out_len
    return scenes


def probe_video(path: str) -> dict:
    from common import display_size
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=r_frame_rate:format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True, timeout=30).stdout
    info = json.loads(out)
    num, den = info["streams"][0]["r_frame_rate"].split("/")
    width, height = display_size(path)   # as shown (a rotated phone clip is portrait), the size the filters see
    return {"width": width, "height": height,
            "fps": float(num) / float(den or 1), "duration": float(info["format"]["duration"])}


def ffmpeg_error(stderr: bytes) -> str:
    """The useful part of ffmpeg's error output: its long version / build banner is dropped, the end (the real reason) is kept."""
    lines = [l for l in stderr.decode(errors="replace").splitlines()
             if l.strip() and not l.startswith(("ffmpeg version", "  built with", "  configuration:", "  lib"))]
    return ("ffmpeg: " + "\n".join(lines))[-1500:]


_FFMPEG_MAJOR: int | None = None


def ffmpeg_major() -> int:
    """Major version of the ffmpeg on this machine (cached); 99 when it cannot be read (a git build: assume new)."""
    global _FFMPEG_MAJOR
    if _FFMPEG_MAJOR is None:
        try:
            first = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10).stdout.splitlines()[0]
            m = re.search(r"version n?(\d+)\.", first)
            _FFMPEG_MAJOR = int(m.group(1)) if m else 99
        except Exception:
            _FFMPEG_MAJOR = 99
    return _FFMPEG_MAJOR


def filter_script_args(path: str) -> list:
    """Read the filter graph from a file. ffmpeg 7+ spells it `-/filter_complex file`; ffmpeg 6 (Ubuntu 24.04) only knows `-filter_complex_script file`."""
    return ["-/filter_complex", path] if ffmpeg_major() >= 7 else ["-filter_complex_script", path]


def _blur_region(rect, src: str, name: str, windows: list | None = None, frame: tuple | None = None) -> str:
    """Blur `rect`; with `windows` [(a, b)] only while the stream time t is inside one of them. With `frame` (W, H) the
    blur has soft edges (owner 2026-12-15, see _soft_box); without it the old hard-edged box (hand-drawn boxes)."""
    if frame:
        return _blur_pieces([(tuple(rect), windows)], src, name, frame)
    x, y, w, h = rect
    r = max(1, min(int(min(w, h) / 4) - 1, 30))  # chroma planes are half size
    return (f"[{src}]split=2[{name}_m][{name}_s];"
            f"[{name}_s]crop={w}:{h}:{x}:{y},boxblur={r}:2[{name}_b];"
            f"[{name}_m][{name}_b]overlay={x}:{y}{_enable(windows)}[{name}_o]")


def _enable(windows) -> str:
    return "" if windows is None else ":enable='" + ("+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in windows) or "0") + "'"


SOFT_BLUR = os.getenv("SOFT_BLUR", "1") != "0"   # 0 = the old hard-edged boxes


def feather_px(h: int) -> int:
    """How far the soft edge reaches OUTSIDE the box, in pixels (even). Keep equal to deviceRenderPlan.js featherOf."""
    return max(8, min(int(h * 0.4), 36)) // 2 * 2   # owner 2026-12-16: softer, longer fade (was 0.3 h, 6..28)


def blur_sigma(w: int, h: int) -> float:
    """Gaussian strength, in pixels. Owner 2026-12-16: min(w, h) / 5 (14 px on a 72 px subtitle line) still let the original
    letters show through; now about a third of the line height, so the text becomes flat colour. Keep equal to deviceRenderPlan.js."""
    return max(6.0, min(min(w, h) * BLUR_STRENGTH, 40.0))


BLUR_STRENGTH = float(os.getenv("BLUR_STRENGTH", "0.38"))   # sigma as a share of the box's smaller side


def _soft_box(x: int, y: int, w: int, h: int, F: int, W: int, H: int):
    """The box grown by the feather F on every side, kept inside the W x H frame (even numbers). Returns (x0, y0, x1, y1)."""
    x0, y0 = max(0, x - F) // 2 * 2, max(0, y - F) // 2 * 2
    x1, y1 = min(W, x + w + F) // 2 * 2, min(H, y + h + F) // 2 * 2
    return x0, y0, x1, y1


def _soft_mask(x: int, y: int, w: int, h: int, F: int, box, label: str) -> str:
    """A one-frame grey mask for the grown box: white over the box itself (fully blurred there, so no letter edge shows),
    fading to black over F pixels outside it, with rounded corners. alphamerge repeats its last frame for the whole video."""
    PW, PH = w + 2 * F, h + 2 * F
    x0, y0, x1, y1 = box
    return (f"color=c=white:s={w + F}x{h + F}:r=1:d=1,format=gray,"
            f"pad={PW}:{PH}:{F // 2}:{F // 2}:color=black,gblur=sigma={F / 5:.2f},"
            f"crop={x1 - x0}:{y1 - y0}:{x0 - (x - F)}:{y0 - (y - F)}[{label}]")


_ALWAYS = [(0.0, 1e6)]


def _intersect(a: list, b: list) -> list:
    out, i, j = [], 0, 0
    a, b = sorted(a), sorted(b)
    while i < len(a) and j < len(b):
        lo, hi = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if hi > lo:
            out.append((lo, hi))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def _subtract(a: list, b: list) -> list:
    out = []
    for lo, hi in sorted(a):
        cur = lo
        for c, d in sorted(b):
            if d <= cur or c >= hi:
                continue
            if c > cur:
                out.append((cur, c))
            cur = max(cur, d)
        if cur < hi:
            out.append((cur, hi))
    return out


def subtitle_blur_pieces(fx, src_offset: float = 0.0) -> list:
    """The source-subtitle blur as [(pixel rect, windows | None)] in stream time (source seconds - src_offset). Without sizes:
    the whole band in its windows (None = all the time). With sizes (owner 2026-12-12): each smaller box where the subtitle
    on screen fits it, the whole band at every other time inside the windows. Boxes are kept inside the band."""
    base = None if fx.subtitle_windows is None else [(max(a - src_offset, 0.0), b - src_offset) for a, b in fx.subtitle_windows if b - src_offset > 0]
    sizes = fx.subtitle_sizes or {}
    rects, spans = sizes.get("rects") or [], sizes.get("spans") or []
    if not rects or not spans:
        return [(tuple(fx.subtitle_rect), base)]
    X, Y, W, H = fx.subtitle_rect
    on = _ALWAYS if base is None else base
    all_spans = [(a - src_offset, b - src_offset) for a, b, _ in spans if b - src_offset > 0]
    pieces = [(tuple(fx.subtitle_rect), _subtract(on, all_spans))]
    for k, (x, y, w, h) in enumerate(rects):
        x0, y0 = max(X, int(x)) // 2 * 2, max(Y, int(y)) // 2 * 2
        x1, y1 = min(X + W, int(x + w)), min(Y + H, int(y + h))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        mine = [(max(a - src_offset, 0.0), b - src_offset) for a, b, kk in spans if kk == k and b - src_offset > 0]
        wins = _intersect(on, mine)
        if wins:
            pieces.append(((x0, y0, (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2), wins))
    return pieces


def _blur_pieces(pieces: list, src: str, name: str, frame: tuple | None = None) -> str:
    """Blur the band (pieces[0][0]) ONCE, then show each piece's part of it only inside that piece's windows. One blur
    however many box sizes: the extra sizes cost a crop + overlay each, not another blur. With `frame` (W, H) and SOFT_BLUR
    each piece has soft edges: the blur reaches a feather past the box and fades out there (owner 2026-12-15: the hard
    rectangle looked like a block stuck on the video)."""
    X, Y, W, H = pieces[0][0]
    n = len(pieces)
    if not (frame and SOFT_BLUR):
        if n == 1:
            return _blur_region(pieces[0][0], src, name, pieces[0][1])
        r = max(1, min(int(min(W, H) / 4) - 1, 30))
        g = [f"[{src}]split=2[{name}_m][{name}_s]", f"[{name}_s]crop={W}:{H}:{X}:{Y},boxblur={r}:2,split={n}" + "".join(f"[{name}_b{i}]" for i in range(n))]
        cur = f"{name}_m"
        for i, ((x, y, w, h), wins) in enumerate(pieces):
            g.append(f"[{name}_b{i}]crop={w}:{h}:{x - X}:{y - Y}[{name}_c{i}]")
            out = f"{name}_o" if i == n - 1 else f"{name}_v{i}"
            g.append(f"[{cur}][{name}_c{i}]overlay={x}:{y}{_enable(wins)}[{out}]")
            cur = out
        return ";".join(g)
    FW, FH = frame
    F = feather_px(H)
    sigma = blur_sigma(W, H)
    # blur a WIDER area than shown (2 sigma more on every side), so the blur at the box edges mixes in the real picture
    # around it instead of the crop's own border: the soft edge then blends into the video
    bx0, by0, bx1, by1 = _soft_box(X, Y, W, H, F + int(2 * sigma) // 2 * 2, FW, FH)
    g = [f"[{src}]split=2[{name}_m][{name}_s]",
         f"[{name}_s]crop={bx1 - bx0}:{by1 - by0}:{bx0}:{by0},gblur=sigma={sigma:.1f}:steps=3,format=yuva420p,split={n}"
         + "".join(f"[{name}_b{i}]" for i in range(n))]
    cur = f"{name}_m"
    for i, ((x, y, w, h), wins) in enumerate(pieces):
        box = _soft_box(x, y, w, h, F, FW, FH)
        x0, y0, x1, y1 = box[0], box[1], min(box[2], bx1), min(box[3], by1)
        x0, y0 = max(x0, bx0), max(y0, by0)
        box = (x0, y0, x1, y1)
        g.append(_soft_mask(x, y, w, h, F, box, f"{name}_k{i}"))
        g.append(f"[{name}_b{i}]crop={x1 - x0}:{y1 - y0}:{x0 - bx0}:{y0 - by0}[{name}_c{i}]")
        g.append(f"[{name}_c{i}][{name}_k{i}]alphamerge[{name}_a{i}]")
        out = f"{name}_o" if i == n - 1 else f"{name}_v{i}"
        g.append(f"[{cur}][{name}_a{i}]overlay={x0}:{y0}{_enable(wins)}[{out}]")
        cur = out
    return ";".join(g)


AUTO_ZOOM_AMOUNT, AUTO_ZOOM_PERIOD = 0.04, 16.0   # auto zoom: 1 -> 1.08 -> 1 every 16 s (keep equal to deviceRenderPlan.js)


def zoom_level(fx) -> float:
    return min(max(float(getattr(fx, "zoom", 1.0) or 1.0), 1.0), 2.0)


def zoom_at(fx, t: float) -> float:
    z = zoom_level(fx)
    return z * (1 + AUTO_ZOOM_AMOUNT * (1 - math.cos(2 * math.pi * t / AUTO_ZOOM_PERIOD))) if getattr(fx, "auto_zoom", False) else z


def border_px(fx, W: int, H: int) -> int:
    return int(round(min(max(float(getattr(fx, "border_frac", 0) or 0), 0.0), 0.08) * min(W, H)))


def _zoom_filter(fx, W: int, H: int, fps: float, t_offset: float) -> str | None:
    """Zoom of the finished frame about its centre. Auto zoom uses perspective (sub-pixel, no shaking) with the frame number:
    t = in / fps + t_offset = output seconds before the global speed, continuous across render segments."""
    z = zoom_level(fx)
    if getattr(fx, "auto_zoom", False):
        zexp = f"{z:.4f}*(1+{AUTO_ZOOM_AMOUNT}*(1-cos(2*PI*(in/{fps:.4f}+{t_offset:.3f})/{AUTO_ZOOM_PERIOD})))"
        d = f"(1-1/({zexp}))/2"
        return (f"perspective=x0='W*{d}':y0='H*{d}':x1='W-W*{d}':y1='H*{d}':x2='W*{d}':y2='H-H*{d}':"
                f"x3='W-W*{d}':y3='H-H*{d}':interpolation=linear:eval=frame")
    if z > 1.0005:
        zw, zh = max(W, int(round(W * z / 2)) * 2), max(H, int(round(H * z / 2)) * 2)
        return f"scale={zw}:{zh}:flags=bicubic,crop={W}:{H}:{(zw - W) // 2}:{(zh - H) // 2},setsar=1"
    return None


def subtitle_rect_in_output(fx, SW: int, SH: int, W: int, H: int) -> tuple | None:
    """Where the source subtitle band lands in the OUTPUT frame (after reframe + flip), as (x, y, w, h) pixels."""
    if not fx.subtitle_rect:
        return None
    x, y, w, h = fx.subtitle_rect
    if (W, H) != (SW, SH):
        if abs(W * SH - H * SW) <= 2 * max(SW, SH):
            kx, ky, ox, oy = W / SW, H / SH, 0.0, 0.0
        elif fx.fit_mode == "crop":
            kx = ky = max(W / SW, H / SH)
            ox = -(SW * kx - W) * min(max(fx.pan_x, 0.0), 1.0)
            oy = -(SH * ky - H) * min(max(fx.pan_y, 0.0), 1.0)
        else:
            kx = ky = min(W / SW, H / SH)
            ox, oy = (W - SW * kx) / 2, (H - SH * ky) / 2
        x, y, w, h = x * kx + ox, y * ky + oy, w * kx, h * ky
    if fx.flip_h:
        x = W - x - w
    if getattr(fx, "flip_v", False):
        y = H - y - h
    z = zoom_level(fx)
    if z > 1.0005:   # the base zoom moves it away from the centre (auto zoom adds at most 8 %: ignored here)
        x, y, w, h = W / 2 + (x - W / 2) * z, H / 2 + (y - H / 2) * z, w * z, h * z
    return x, y, w, h


def manual_blur_timed(fx, SW: int, SH: int, W: int, H: int) -> list[bool]:
    """Per user-drawn blur box: True when it covers the source subtitle and so follows the subtitle blur's time windows (the
    editor's Blur track) instead of staying on for the whole video. A user who draws a box over the subtitle before uploading
    expects the Blur track to switch it too (real case 2026-11-12: the band was timed correctly, the hand-drawn box over the same
    place stayed on all the time and looked like the track did nothing). Boxes elsewhere (a watermark, a logo) stay always on."""
    sub = subtitle_rect_in_output(fx, SW, SH, W, H) if (fx.blur_subtitles and fx.subtitle_windows is not None) else None
    out = []
    for x, y, w, h in fx.extra_blur_rects:
        hit = False
        if sub:
            ix = min(x + w, sub[0] + sub[2]) - max(x, sub[0])
            iy = min(y + h, sub[1] + sub[3]) - max(y, sub[1])
            hit = ix > 0 and iy > 0 and ix * iy >= 0.25 * min(w * h, sub[2] * sub[3])
        out.append(hit)
    return out


def _windows_in_output(windows: list, scenes: list) -> list:
    """Source-time windows -> the output times at which those source moments are shown (through slow-downs and freezes)."""
    res, out = [], 0.0
    for sc in scenes:
        for a, b in windows:
            lo, hi = max(a, sc.src_start), min(b, sc.src_end)
            if hi > lo:
                t0 = out + (lo - sc.src_start) / sc.video_speed
                t1 = out + sc.out_len if b >= sc.src_end - 0.05 else out + (hi - sc.src_start) / sc.video_speed
                if res and t0 - res[-1][1] < 0.05:
                    res[-1][1] = max(res[-1][1], t1)
                else:
                    res.append([t0, min(t1, out + sc.out_len)])
        out += sc.out_len
    return res


_LOGO_POS = {
    "top-right": "W-w-30:30", "top-left": "30:30",
    "bottom-right": "W-w-30:H-h-30", "bottom-left": "30:H-h-30", "center": "(W-w)/2:(H-h)/2",
}


def build_voice_track(segments: list[dict], scenes: list[Scene], work_dir: str, tag: str) -> tuple[str, dict[int, tuple[float, float]]] | None:
    """Put every voice clip the scenes use into ONE wav (44.1 kHz mono, clips back to back) and return (path, {segment index: (start, length)}).
    Why: giving ffmpeg one `-i` per clip means ~1 demuxer + decoder per clip (186 inputs on a 10-minute film = hundreds of threads: it hit the
    service's task limit and the render died with "pthread_create() failed"). With one file the filter graph just trims it.
    Each clip is decoded to raw PCM by ffmpeg, so the length (and so the offset) is exact by construction. None = nothing to put in."""
    import wave
    used = []
    for sc in scenes:
        if sc.audio_index is not None and sc.audio_index not in used and segments[sc.audio_index].get("audio_path"):
            used.append(sc.audio_index)
    if not used:
        return None
    rate = 44100

    def decode(i: int) -> bytes:
        clip = segments[i].get("render_audio_path") or segments[i]["audio_path"]   # Nara: the clip voiced at its timeline speed
        res = subprocess.run(["ffmpeg", "-v", "error", "-threads", "1", "-i", clip, "-f", "s16le", "-ar", str(rate), "-ac", "1", "-"],
                             capture_output=True, timeout=120)
        if res.returncode != 0:
            raise RuntimeError(ffmpeg_error(res.stderr))
        return res.stdout

    with ThreadPoolExecutor(max_workers=3) as pool:
        pcm = list(pool.map(decode, used))
    path = os.path.join(os.path.abspath(work_dir), f"{tag}_voice.wav")
    offsets, pos = {}, 0
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for i, data in zip(used, pcm):
            n = len(data) // 2
            offsets[i] = (pos / rate, n / rate)
            w.writeframes(data[: n * 2])
            pos += n
    return path, offsets


def _retime_chain(src: str, scenes: list, fps: float) -> str:
    """The picture of all scenes as ONE linear filter chain -> [vcat]: frames outside the scenes are dropped, every kept frame gets
    its output time (scene start in the output + position inside the scene / video speed), and `fps` repeats the last frame
    through a freeze. Replaces one `trim` branch per scene joined by `concat`: with that layout ffmpeg 6 on a many-core machine
    decoded far ahead of the encoder and kept every frame (2.6 GB per 60 s segment at 720p, 20+ GB with the caption overlay:
    killed by the kernel on the 8-core server). This chain holds a few frames only (281 MB for the same segment)."""
    keep, when, out = [], [], 0.0
    for sc in scenes:
        a, b = sc.src_start, sc.src_end
        if keep and abs(keep[-1][1] - a) < 0.0005:
            keep[-1][1] = b          # scenes that touch in the source: one range
        else:
            keep.append([a, b])
        last = max(sc.out_len - 0.5 / fps, 0.0)   # never run into the next scene's time
        when.append(f"gte(T,{a:.5f})*lt(T,{b:.5f})*({out:.5f}+min((T-{a:.5f})/{sc.video_speed:.5f},{last:.5f}))")
        out += sc.out_len
    sel = "+".join(f"gte(t,{a:.5f})*lt(t,{b:.5f})" for a, b in keep)
    tail = max(scenes[-1].freeze, 0.0) + 1.0   # the last scene's freeze has no later frame to wait for; the output -t cuts the rest
    return (f"[{src}]trim=end={scenes[-1].src_end + 0.5 / fps:.5f},select='{sel}',setpts='({'+'.join(when)})/TB',fps={fps:.3f}:start_time=0,"
            f"tpad=stop_mode=clone:stop_duration={tail:.3f}[vcat]")


def video_codec_args(crf: int) -> list[str]:
    """H.264 encoder: libx264 on our CPU servers; the GPU render worker (gpu/render) sets VIDEO_ENCODER=nvenc and uses the card's encoder
    at about the same quality (constant quality = our CRF). Both make yuv420p H.264, so parts of a Long video join with a stream copy."""
    if os.getenv("VIDEO_ENCODER", "").lower() == "nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-rc", "vbr", "-cq", str(int(crf)), "-b:v", "0",
                "-profile:v", "high", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(int(crf)), "-pix_fmt", "yuv420p"]


def _render_single(video_path: str, segments: list[dict], scenes: list[Scene], fx: EffectOptions,
                   output_path: str, work_dir: str, tag: str, timeout: int = 1800,
                   src_offset: float = 0.0, threads: int | None = None, audio_only: bool = False,
                   voice_track: tuple | None = None, t_offset: float = 0.0) -> dict:
    """audio_only: build ONLY the final audio track (voice-over + background, retimed like the video) as AAC in `output_path` (.m4a).
    Used by the on-device render: the phone draws the picture, the server makes the sound with the same filter graph."""
    work_dir = os.path.abspath(work_dir)
    info = probe_video(video_path)
    SW, SH, fps = info["width"], info["height"], min(max(info["fps"], 1), 60)
    W, H = fx.out_size or (SW, SH)   # everything after the reframe step works in the output frame
    reframed = (W, H) != (SW, SH)
    speed = min(max(fx.speed, 0.5), 2.0)
    total_len = sum(s.out_len for s in scenes) / speed

    cmd = ["ffmpeg", "-y"] + (["-ss", f"{src_offset:.3f}"] if src_offset else []) + ["-i", video_path]
    audio_inputs: dict[int, tuple[int, float, float]] = {}   # segment index -> (input number, start, length) inside the voice track
    nxt = 1
    own_track = None
    if not fx.source_audio:
        track = voice_track if voice_track is not None else build_voice_track(segments, scenes, work_dir, tag)
        if voice_track is None and track:
            own_track = track[0]
        if track:
            cmd += ["-i", track[0]]
            for i, (start, length) in track[1].items():
                audio_inputs[i] = (nxt, start, length)
            nxt += 1
    logo_idx = None
    if fx.logo_path and os.path.exists(fx.logo_path) and not audio_only:
        cmd += ["-i", fx.logo_path]
        logo_idx = nxt
        nxt += 1

    bg_idx = None
    if fx.background_path and os.path.exists(fx.background_path):
        cmd += (["-ss", f"{src_offset:.3f}"] if src_offset else []) + ["-i", fx.background_path]
        bg_idx = nxt
        nxt += 1

    fits = (phrase_fit if fx.caption_phrases else caption_fit)(fx, W, SW, SH, H)
    cue_list = caption_cues(scenes, speed, fx.caption_phrases, fits)
    cap_idx, cap_files = None, []
    if fx.captions and cue_list and not audio_only:
        cap_h, cap_top, cap_valign = caption_box(fx, W, H, reframed)
        cap_px = fx.caption_px
        if cap_px and reframed:   # the picture is scaled by this factor, so the caption keeps its size relative to it
            cap_px = max(12, int(cap_px * (max if fx.fit_mode == "crop" else min)(W / SW, H / SH)))
        playlist, cap_files = build_caption_track(cue_list, total_len, work_dir, tag, W, cap_h, cap_px,
                                                  style=fx.caption_style, valign=cap_valign)
        cmd += ["-f", "concat", "-safe", "0", "-i", playlist]
        cap_idx = nxt
        nxt += 1

    f = []
    # 1. Retime every scene to its voice-over, then join.
    afmt = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=" + ("stereo" if fx.source_audio else "mono")
    labels = []
    # Source subtitle blurred only while it is on screen: blur the SOURCE stream (source time) before it is cut into scenes.
    # With box sizes (they are in source time too) it always runs here.
    pre_blur = bool(fx.blur_subtitles and fx.subtitle_rect and (fx.subtitle_windows is not None or fx.subtitle_sizes)) and not audio_only
    local = [(max(a - src_offset, 0.0), b - src_offset) for a, b in fx.subtitle_windows or [] if b - src_offset > 0]
    if pre_blur:
        f.append(_blur_pieces(subtitle_blur_pieces(fx, src_offset), "0:v", "bs", (SW, SH)))
    if not audio_only:
        f.append(_retime_chain("bs_o" if pre_blur else "0:v", scenes, fps))
    for n, sc in enumerate(scenes):
        if fx.source_audio:   # subtitles only: the picture and its own sound stay in sync, untouched
            a = (f"[0:a]atrim=start={sc.src_start:.3f}:end={sc.src_end:.3f},asetpts=PTS-STARTPTS,aresample=44100,"
                 f"{afmt},apad=whole_dur={sc.out_len:.3f},atrim=end={sc.out_len:.3f}")
        elif sc.audio_index is None or sc.audio_index not in audio_inputs:
            a = f"anullsrc=r=44100:cl=mono,atrim=end={sc.out_len:.3f}"
        else:
            vi, vstart, vlen = audio_inputs[sc.audio_index]
            a = f"[{vi}:a]atrim=start={vstart:.6f}:end={vstart + vlen:.6f},asetpts=PTS-STARTPTS,aresample=44100"
            if abs(sc.tempo - 1.0) > 0.001:
                a += f",atempo={sc.tempo:.4f}"
            a += f",{afmt},apad=whole_dur={sc.out_len:.3f},atrim=end={sc.out_len:.3f}"
        f.append(f"{a},{afmt},asetpts=PTS-STARTPTS[a{n}]")
        labels.append(f"[a{n}]")
        if bg_idx is not None:
            b = (f"[{bg_idx}:a]atrim=start={sc.src_start:.3f}:end={sc.src_end:.3f},asetpts=PTS-STARTPTS")
            if abs(sc.video_speed - 1.0) > 0.001:   # slowed (< 1) or, in story mode, sped up (> 1): the background follows the picture
                b += f",atempo={sc.video_speed:.4f}"
            b += (f",aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
                  f"apad=whole_dur={sc.out_len:.3f},atrim=end={sc.out_len:.3f},asetpts=PTS-STARTPTS[b{n}]")
            f.append(b)
    f.append(f"{''.join(labels)}concat=n={len(scenes)}:v=0:a=1[acat]")
    acat = "acat"
    if bg_idx is not None:
        f.append(f"{''.join(f'[b{n}]' for n in range(len(scenes)))}concat=n={len(scenes)}:v=0:a=1[bgcat]")
        f.append("[acat]aformat=channel_layouts=stereo[vo]")
        f.append(f"[bgcat]volume={fx.background_volume:.3f}[bgq]")
        if fx.duck_background:   # the background dips whenever the voice speaks, then comes back
            f.append("[vo]asplit=2[vo1][vo2]")
            f.append("[bgq][vo1]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=500[bgd]")
            f.append("[vo2]volume=1.25[vo2l]")   # the Burmese voice a little louder than the (ducked) original
            f.append("[vo2l][bgd]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.97[acat2]")
        else:
            f.append("[vo][bgq]amix=inputs=2:normalize=0:duration=first[acat2]")
        acat = "acat2"
    cur = "vcat"

    def chain(expr: str, name: str):
        nonlocal cur
        f.append(f"[{cur}]{expr}[{name}]")
        cur = name

    # 2. Effects, then captions last so they are never flipped, graded or sped up.
    if audio_only:   # no picture: write the sound only, same graph as the full render
        acur = acat
        if speed != 1.0:
            f.append(f"[{acat}]atempo={speed:.4f}[asp]")
            acur = "asp"
        script = os.path.join(work_dir, f"{tag}_filter.txt")
        with open(script, "w") as fh:
            fh.write(";\n".join(f))
        try:
            codec = ["-c:a", "pcm_s16le", "-ar", "44100"] if output_path.endswith(".wav") else ["-c:a", "aac", "-b:a", "128k"]
            res = subprocess.run(cmd + [*filter_script_args(script), "-map", f"[{acur}]", "-vn", *codec,
                                        "-t", f"{total_len:.3f}", output_path], capture_output=True, timeout=timeout)
        finally:
            if os.path.exists(script):
                os.remove(script)
        if res.returncode != 0:
            raise RuntimeError(ffmpeg_error(res.stderr))
        return {"duration": total_len, "cues": cue_list}
    if fx.blur_subtitles and fx.subtitle_rect and not pre_blur:
        f.append(_blur_region(fx.subtitle_rect, cur, "bs", frame=(SW, SH)))
        cur = "bs_o"
    if fx.blur_watermark:
        for k, rect in enumerate(fx.watermark_rects):
            f.append(_blur_region(rect, cur, f"bw{k}", frame=(SW, SH)))
            cur = f"bw{k}_o"
        f.append(f"[{cur}]split=2[w_main][w_src];"
                 f"[w_src]crop=trunc(iw*0.25):trunc(ih*0.12):trunc(iw*0.75):trunc(ih*0.88),boxblur=20:10[w_blur];"
                 f"[w_main][w_blur]overlay=W-w:H-h[wm1]")
        cur = "wm1"
    if reframed:
        if abs(W * SH - H * SW) <= 2 * max(SW, SH):   # same shape, only smaller (a 4K upload in "Original" format): plain scale, no bars, no blurred copy
            chain(f"scale={W}:{H}:flags=bicubic,setsar=1", "rf")
        elif fx.fit_mode == "crop":
            px, py = min(max(fx.pan_x, 0.0), 1.0), min(max(fx.pan_y, 0.0), 1.0)
            chain(f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:x='(iw-{W})*{px:.4f}':y='(ih-{H})*{py:.4f}',setsar=1", "rf")
        else:
            sw, sh = max(16, int(W / 8) // 2 * 2), max(16, int(H / 8) // 2 * 2)   # blur a small copy, then scale up: same look, ~5x faster than blurring full size
            f.append(f"[{cur}]split=2[rf_a][rf_b];"
                     f"[rf_a]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},boxblur=3:2,scale={W}:{H}:flags=bilinear[rf_bg];"
                     f"[rf_b]scale={W}:{H}:force_original_aspect_ratio=decrease[rf_fg];"
                     f"[rf_bg][rf_fg]overlay=(W-w)/2:(H-h)/2,setsar=1[rf]")
            cur = "rf"
    if fx.flip_h:
        chain("hflip", "fh")
    if fx.flip_v:
        chain("vflip", "fv")
    zf = _zoom_filter(fx, W, H, fps, t_offset)
    if zf:   # after reframe + flip, before the hand-drawn blur boxes (they were drawn on the zoomed preview)
        chain(zf, "zm")
    timed = manual_blur_timed(fx, SW, SH, W, H)
    out_windows = _windows_in_output(local, scenes) if any(timed) else None   # this stream is already retimed: output seconds
    for k, rect in enumerate(fx.extra_blur_rects):   # drawn on the preview of the final frame, so after reframe + flip
        f.append(_blur_region(rect, cur, f"bm{k}", out_windows if timed[k] else None))
        cur = f"bm{k}_o"
    if (fx.brightness, fx.contrast, fx.saturation) != (0.0, 1.0, 1.0):
        chain(f"eq=brightness={fx.brightness:.3f}:contrast={fx.contrast:.3f}:saturation={fx.saturation:.3f}", "gr")
    bpx = border_px(fx, W, H)
    if bpx:   # coloured frame over the edges, under the logo and subtitle
        col = fx.border_color if re.fullmatch(r"#[0-9a-fA-F]{6}", fx.border_color or "") else "#ffffff"
        chain(f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{col[1:]}@1:t={bpx}", "bd")
    if speed != 1.0:
        chain(f"setpts=PTS/{speed:.4f}", "sp")
    def draw_logo():
        nonlocal cur
        if logo_idx is None:
            return
        pos = _LOGO_POS.get(fx.logo_position, _LOGO_POS["top-right"])
        if fx.logo_xy:
            pos = f"{fx.logo_xy[0] * W:.0f}:{fx.logo_xy[1] * H:.0f}"
        f.append(f"[{logo_idx}:v]scale=trunc({W}*{fx.logo_width_frac:.3f}/2)*2:-2[lg]")
        f.append(f"[{cur}][lg]overlay={pos}[wl]")
        cur = "wl"

    def draw_captions():
        nonlocal cur
        if cap_idx is None:
            return
        f.append(f"[{cap_idx}:v]format=rgba[cp]")
        f.append(f"[{cur}][cp]overlay=0:{cap_top}:eof_action=pass:format=auto[wc]")
        cur = "wc"

    # Layers, bottom to top: picture, hand-drawn blur boxes, then logo and subtitle (subtitle on top unless the user swapped them).
    for step in ((draw_captions, draw_logo) if fx.logo_above_captions else (draw_logo, draw_captions)):
        step()
    acur = acat
    if speed != 1.0:
        f.append(f"[{acat}]atempo={speed:.4f}[asp]")
        acur = "asp"

    script = os.path.join(work_dir, f"{tag}_filter.txt")
    with open(script, "w") as fh:
        fh.write(";\n".join(f))
    cmd += [*filter_script_args(script), "-map", f"[{cur}]", "-map", f"[{acur}]",
            "-r", f"{fps:.3f}", *video_codec_args(runtime_settings.video_crf())]
    if threads:
        cmd += ["-threads", str(threads)]
    cmd += ["-c:a", "aac", "-t", f"{total_len:.3f}", "-movflags", "+faststart", output_path]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout)
    finally:
        for p in cap_files + [script, os.path.join(work_dir, f"{tag}_captions.txt")] + ([own_track] if own_track else []):
            if os.path.exists(p):
                os.remove(p)
    if res.returncode != 0:
        raise RuntimeError(ffmpeg_error(res.stderr))
    return {"duration": total_len, "cues": cue_list}


# ---------- on-device render plan ----------

def device_plan(info: dict, scenes: list[Scene], fx: EffectOptions, cues: list, total_len: float) -> dict:
    """Everything a PHONE needs to draw the picture itself (the server only makes the sound): timeline, effects, caption look.
    Positions of source things are fractions of the DISPLAYED source picture; manual blur boxes are pixels of the output frame."""
    SW, SH = info["width"], info["height"]
    W, H = fx.out_size or (SW, SH)
    reframed = (W, H) != (SW, SH)
    speed = min(max(fx.speed, 0.5), 2.0)
    norm = lambda r: [r[0] / SW, r[1] / SH, r[2] / SW, r[3] / SH]
    blur_rects = []
    if fx.blur_watermark:
        blur_rects = [norm(r) for r in fx.watermark_rects] + [[0.75, 0.88, 0.25, 0.12]]
    st = caption_style(fx.caption_style)
    cap_h, cap_y, cap_valign = caption_box(fx, W, H, reframed)
    cap_px = fx.caption_px
    if cap_px and reframed:
        cap_px = max(12, int(cap_px * (max if fx.fit_mode == "crop" else min)(W / SW, H / SH)))
    size = caption_font_px(W, cap_px, st)
    return {
        "version": 1, "duration": total_len, "fps": min(max(info["fps"], 1), 30),
        "out": [W, H], "source": [SW, SH], "fit_mode": fx.fit_mode, "pan": [fx.pan_x, fx.pan_y],
        "flip_h": bool(fx.flip_h), "speed": speed,
        "zoom": zoom_level(fx), "auto_zoom": bool(fx.auto_zoom),
        "border": {"px": border_px(fx, W, H), "color": fx.border_color} if border_px(fx, W, H) else None,
        "grade": {"brightness": fx.brightness, "contrast": fx.contrast, "saturation": fx.saturation},
        "scenes": [[sc.src_start, sc.src_end, sc.video_speed, sc.out_start, sc.out_len] for sc in scenes],
        "blur_rects": blur_rects,
        "blur_strength": BLUR_STRENGTH,   # sigma share of the box side (owner 2026-12-16); the app uses the same
        "soft_blur": SOFT_BLUR,   # soft-edged blur boxes (owner 2026-12-15); the app draws hard boxes when False
        "subtitle": ({"rect": norm(fx.subtitle_rect),
                      "windows": [list(w) for w in fx.subtitle_windows] if fx.subtitle_windows is not None else None,
                      # smaller boxes that fit the subtitle on screen: [rect, [[a, b], ...]] (source seconds); else the whole rect
                      "parts": [[norm(r), [[round(a, 2), round(b, 2)] for a, b in w]] for r, w in subtitle_blur_pieces(fx)[1:]]}
                     if fx.blur_subtitles and fx.subtitle_rect else None),
        "manual_blurs": [list(r) for r in fx.extra_blur_rects],
        "manual_timed": manual_blur_timed(fx, SW, SH, W, H),   # True = follows subtitle.windows (a box drawn over the subtitle)
        "caption": {"size": size, "bottom": cap_y + cap_h - 8, "max_w": int(W * 0.88),   # `bottom` kept for older app builds
                    "top": cap_y, "height": cap_h, "valign": cap_valign,
                    "style": {k: st[k] for k in ("font", "color", "outline", "bg", "bg_opacity")}},
        "cues": [[round(a, 3), round(b, 3), t] for a, b, t in cues],
        "logo": ({"pos": fx.logo_position, "xy": list(fx.logo_xy) if fx.logo_xy else None, "width": fx.logo_width_frac,
                  "above": bool(fx.logo_above_captions)}
                 if fx.logo_path else None),
    }


# ---------- parallel render ----------

# A long film is rendered as several SHORT SEGMENTS (a few dozen scenes each), one after another, then joined.
# Why: one ffmpeg for the whole film keeps growing in memory (~200 MB per minute on the 1-CPU server, 1.3 GB+ at 5 of 10 minutes, then it
# stalled at the service's memory limit). A segment only holds its own scenes, so peak memory no longer depends on the film's length.
SEGMENT_MIN_SECONDS = float(os.getenv("RENDER_SEGMENT_MIN_SECONDS", "60"))   # shorter results are rendered in one piece
SEGMENT_SECONDS = float(os.getenv("RENDER_SEGMENT_SECONDS", "60"))           # target output length of one segment
SEGMENT_MAX_SCENES = int(os.getenv("RENDER_SEGMENT_MAX_SCENES", "40"))       # ...and at most this many scenes
RENDER_WORKERS = int(os.getenv("RENDER_WORKERS", "1"))                       # segments rendered at the same time (raise only on a big server)


def _split_scenes(scenes: list[Scene], max_seconds: float, max_scenes: int) -> list[list[Scene]]:
    """Consecutive groups of scenes: each at most `max_scenes` scenes and about `max_seconds` of output."""
    groups, cur, acc = [], [], 0.0
    for sc in scenes:
        if cur and (len(cur) >= max_scenes or acc + sc.out_len > max_seconds):
            groups.append(cur)
            cur, acc = [], 0.0
        cur.append(sc)
        acc += sc.out_len
    if cur:
        groups.append(cur)
    return groups


AUDIO_WORKERS = int(os.getenv("RENDER_AUDIO_WORKERS", "4"))   # sound segments built at the same time (each is one light ffmpeg)


def render_audio(video_path: str, segments: list[dict], scenes: list[Scene], fx: EffectOptions,
                 output_path: str, work_dir: str, tag: str, timeout: int = 1800, on_progress=None) -> dict:
    """The final sound only (on-device render), built in short scene groups like the picture, then joined and encoded once.
    One ffmpeg for a whole 10-minute film had 400+ `atrim` branches (voice + background per scene), each reading the whole
    track: 1.6x real time (6 minutes) and 1.8 GB on a real 204-scene film. The groups are written as WAV (exact lengths, so the
    joins cannot drift the way separately encoded AAC pieces would) and the result is encoded to AAC in one pass."""
    speed = min(max(fx.speed, 0.5), 2.0)
    total_len = sum(s.out_len for s in scenes) / speed
    groups = _split_scenes(scenes, SEGMENT_SECONDS * speed, SEGMENT_MAX_SCENES)
    if len(groups) < 2:
        return _render_single(video_path, segments, scenes, fx, output_path, work_dir, tag, timeout, audio_only=True)

    work_dir = os.path.abspath(work_dir)
    parts = [os.path.join(work_dir, f"{tag}_a{k}.wav") for k in range(len(groups))]
    track = None if fx.source_audio else build_voice_track(segments, scenes, work_dir, tag)
    tick = _ticker(on_progress, len(groups))

    def job(k: int):
        group = groups[k]
        offset, out0 = group[0].src_start, group[0].out_start
        local = [replace(sc, src_start=sc.src_start - offset, src_end=sc.src_end - offset,
                         out_start=sc.out_start - out0) for sc in group]
        _render_single(video_path, segments, local, fx, parts[k], work_dir, f"{tag}_a{k}", timeout,
                       src_offset=offset, audio_only=True, voice_track=track or ())
        tick()

    playlist = os.path.join(work_dir, f"{tag}_aparts.txt")
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(AUDIO_WORKERS, len(groups)))) as pool:
            list(pool.map(job, range(len(groups))))
        with open(playlist, "w") as fh:
            fh.write("\n".join(f"file '{p}'" for p in parts))
        res = subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", playlist, "-vn", "-c:a", "aac", "-b:a", "128k",
                              "-t", f"{total_len:.3f}", output_path], capture_output=True, timeout=timeout)
        if res.returncode != 0:
            raise RuntimeError(ffmpeg_error(res.stderr))
    finally:
        for p in parts + [playlist] + ([track[0]] if track else []):
            if os.path.exists(p):
                os.remove(p)
    return {"duration": total_len, "cues": _all_cues(video_path, scenes, speed, fx)}


def _all_cues(video_path: str, scenes: list[Scene], speed: float, fx: "EffectOptions") -> list:
    """The whole video's caption cues (for the .srt), split the same way the render drew them."""
    info = probe_video(video_path)
    W, H = fx.out_size or (info["width"], info["height"])
    fits = (phrase_fit if fx.caption_phrases else caption_fit)(fx, W, info["width"], info["height"], H)
    return caption_cues(scenes, speed, fx.caption_phrases, fits)


def _ticker(on_progress, total: int):
    """Call after each finished segment: reports (done, total) to `on_progress` (job progress; it may raise to cancel the render)."""
    done, lock = [0], threading.Lock()

    def tick():
        with lock:
            done[0] += 1
            n = done[0]
        if on_progress:
            on_progress(n, total)
    return tick


def render(video_path: str, segments: list[dict], scenes: list[Scene], fx: EffectOptions,
           output_path: str, work_dir: str, tag: str, timeout: int = 1800, on_progress=None, voice_track: tuple | None = None) -> dict:
    """Render the dub. A long result is cut into short scene groups (segments), each rendered by its own ffmpeg, then joined.
    voice_track: an already built (path, {segment index: (start, length)}) (the GPU worker gets it ready-made, gpu_render.py)."""
    speed = min(max(fx.speed, 0.5), 2.0)
    total_len = sum(s.out_len for s in scenes) / speed
    groups = _split_scenes(scenes, SEGMENT_SECONDS * speed, SEGMENT_MAX_SCENES)
    if total_len < SEGMENT_MIN_SECONDS or len(groups) < 2:
        return _render_single(video_path, segments, scenes, fx, output_path, work_dir, tag, timeout, voice_track=voice_track)

    work_dir = os.path.abspath(work_dir)
    workers = max(1, min(RENDER_WORKERS, len(groups)))
    threads = max(2, (os.cpu_count() or 2) // workers)
    chunk_paths = [os.path.join(work_dir, f"{tag}_c{k}.mp4") for k in range(len(groups))]
    own = voice_track is None
    track = None if fx.source_audio else (voice_track if not own else build_voice_track(segments, scenes, work_dir, tag))   # ONE voice file shared by all segments
    tick = _ticker(on_progress, len(groups))

    def job(k: int):
        group = groups[k]
        offset, out0 = group[0].src_start, group[0].out_start
        local = [replace(sc, src_start=sc.src_start - offset, src_end=sc.src_end - offset,
                         out_start=sc.out_start - out0) for sc in group]
        res = _render_single(video_path, segments, local, fx, chunk_paths[k], work_dir, f"{tag}_c{k}",
                             timeout, src_offset=offset, threads=threads, voice_track=track or (), t_offset=out0)
        tick()
        return res

    playlist = os.path.join(work_dir, f"{tag}_chunks.txt")
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(job, range(len(groups))))
        with open(playlist, "w") as fh:
            fh.write("\n".join(f"file '{p}'" for p in chunk_paths))
        res = subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", playlist, "-c:v", "copy", "-c:a", "aac",
             "-b:a", "160k", "-movflags", "+faststart", output_path],
            capture_output=True, timeout=timeout)
        if res.returncode != 0:
            raise RuntimeError(ffmpeg_error(res.stderr))
    finally:
        for p in chunk_paths + [playlist] + ([track[0]] if track and own else []):
            if os.path.exists(p):
                os.remove(p)
    return {"duration": total_len, "cues": _all_cues(video_path, scenes, speed, fx)}
