"""Moe Moe / Ko Ko (my-MM-NilarNeural / my-MM-ThihaNeural) through Microsoft Edge's read-aloud service, via the `edge-tts` package.

Owner, 2026-12-23: a free voice that pronounces Burmese like a native speaker (Nara still misreads words). No key and no charge, but it
is NOT an official API: Microsoft can limit or stop it at any time, and its terms do not cover use in a paid product. So it is only the
route for these two voices while it is on (owner, 2026-12-23: never fall back to paid Azure). When it fails FAIL_LIMIT times in a row,
the voices are hidden / refused for COOL_DOWN seconds (healthy()), then offered again. EDGE_TTS=0 turns it off (then paid Azure
voices them again, only if AZURE_STANDARD_VOICES=1). Output: Edge gives 24 kHz mono MP3; it is converted to a 24 kHz mono WAV like the Azure clips."""
import asyncio
import os
import subprocess
import tempfile


import threading
import time

FAIL_LIMIT = int(os.getenv("EDGE_FAIL_LIMIT", "3"))          # failures in a row (all lines, all videos) before the voices are hidden
COOL_DOWN = float(os.getenv("EDGE_COOL_DOWN_SECONDS", "600"))  # how long they stay hidden
_state = {"fails": 0, "down_until": 0.0}
_lock = threading.Lock()


def healthy() -> bool:
    with _lock:
        if _state["down_until"] and time.time() >= _state["down_until"]:
            _state.update(fails=0, down_until=0.0)   # cool-down over: offer again (the next line tells us if it still fails)
        return not _state["down_until"]


def _note(ok: bool) -> None:
    with _lock:
        if ok:
            _state.update(fails=0, down_until=0.0)
            return
        _state["fails"] += 1
        if _state["fails"] >= FAIL_LIMIT and not _state["down_until"]:
            _state["down_until"] = time.time() + COOL_DOWN
            print(f"  edge voice failed {_state['fails']} times in a row: Moe Moe / Ko Ko hidden for {COOL_DOWN:.0f}s", flush=True)


def enabled() -> bool:
    if os.getenv("EDGE_TTS", "1") == "0":
        return False
    try:
        import edge_tts  # noqa: F401
        return True
    except Exception:
        return False


async def _fetch(text: str, voice: str, mp3: str):
    import edge_tts
    await edge_tts.Communicate(text, voice).save(mp3)


def synthesize(text: str, path: str, voice: str, timeout: float = 60.0) -> None:
    """Write `path` (24 kHz mono WAV). Raises on any failure (no audio, timeout, refused)."""
    fd, mp3 = tempfile.mkstemp(suffix=".mp3", dir=os.path.dirname(os.path.abspath(path)) or None)
    os.close(fd)
    try:
        try:
            asyncio.run(asyncio.wait_for(_fetch(text, voice, mp3), timeout))
            if os.path.getsize(mp3) < 500:
                raise RuntimeError("edge tts returned no audio")
        except Exception:
            _note(False)
            raise
        _note(True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3, "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", path],
                       check=True, capture_output=True, timeout=60)
    finally:
        if os.path.exists(mp3):
            os.remove(mp3)
