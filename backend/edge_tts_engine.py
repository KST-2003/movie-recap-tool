"""Moe Moe / Ko Ko (my-MM-NilarNeural / my-MM-ThihaNeural) through Microsoft Edge's read-aloud service, via the `edge-tts` package.

Owner, 2026-12-23: a free voice that pronounces Burmese like a native speaker (Nara still misreads words). No key and no charge, but it
is NOT an official API: Microsoft can limit or stop it at any time, and its terms do not cover use in a paid product. So it is only the
FIRST try for a line (azure_tts.synthesize): any failure falls through to the F0 / paid Azure resources (same voices, same sound).
EDGE_TTS=0 turns it off. Output: Edge gives 24 kHz mono MP3; it is converted to a 24 kHz mono WAV like the Azure clips."""
import asyncio
import os
import subprocess
import tempfile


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
        asyncio.run(asyncio.wait_for(_fetch(text, voice, mp3), timeout))
        if os.path.getsize(mp3) < 500:
            raise RuntimeError("edge tts returned no audio")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3, "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", path],
                       check=True, capture_output=True, timeout=60)
    finally:
        if os.path.exists(mp3):
            os.remove(mp3)
