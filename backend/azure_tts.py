"""Azure Neural TTS: the pool's LAST fallback, for RECAP videos only (one narrator).
Burmese has just two Azure voices (my-MM-NilarNeural female, my-MM-ThihaNeural male), so a Gemini voice is mapped by gender
(Kore -> Moe Moe, Charon -> Ko Ko). No emotion / character directions (they are dropped), so it is never used for full movies (see
tts_pool: mode). Chosen because it is accepted for recap (owner listened, 2026-11-10: clear, constant voice) and has very high
throughput (default 200 requests/s on S0; checked: 12 parallel requests in 1.4 s, heard-back clarity 0.98-1.00).
Needs AZURE_SPEECH_KEY + AZURE_SPEECH_REGION (server side only; never in the frontend or git). AZURE_TTS=0 turns it off.
Pool name: "azure/neural". Billed per CHARACTER (usage.py "chars")."""
import json
import os
import threading
import time
from collections import deque
from xml.sax.saxutils import escape

import requests

PREFIX = "azure/"
MODEL = "azure/neural"
FEMALE_VOICE = os.getenv("AZURE_VOICE_FEMALE", "my-MM-NilarNeural")
MALE_VOICE = os.getenv("AZURE_VOICE_MALE", "my-MM-ThihaNeural")


EDGE_MODEL = "azure/edge"   # the same two voices through Microsoft Edge's read-aloud service (edge_tts.py): no key, no charge
FREE_MODEL = "azure/neural-free"   # the same voices from a FREE (F0) Speech resource: 0 cost, counted separately

# Azure's free Speech tier (F0, owner 2026-12-03): a SECOND Speech resource with 0.5 M free characters a month, but only ~20 requests
# a minute. It is tried FIRST for every line while it has characters and room this minute; anything else goes to the paid (S0)
# resource at once, so videos are never slower. Same voices, same output: lines from both resources sound the same.
# Our own count (AZURE_FREE_MONTHLY_CHARS, a margin under 500,000) resets on the 1st (UTC); Azure's quota refusal blocks it until then.
FREE_MONTHLY_CHARS = int(os.getenv("AZURE_FREE_MONTHLY_CHARS", "480000"))
FREE_RPM = int(os.getenv("AZURE_FREE_RPM", "18"))
_free_lock = threading.Lock()
_free_recent: deque = deque()


def free_key() -> str:
    return os.getenv("AZURE_FREE_SPEECH_KEY", "").strip()


def free_region() -> str:
    return os.getenv("AZURE_FREE_SPEECH_REGION", "").strip() or region()


def _free_file() -> str:
    from config import DATA_DIR
    return os.path.join(DATA_DIR, "azure_free_usage.json")


def _month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def free_state() -> dict:
    try:
        with open(_free_file()) as f:
            d = json.load(f)
    except Exception:
        d = {}
    if d.get("month") != _month():
        d = {"month": _month(), "chars": 0, "blocked": False}
    return d


def _save_free(d: dict) -> None:
    tmp = _free_file() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, _free_file())


def _take_free(chars: int) -> bool:
    """Reserve this line on the free resource (characters this month + a slot this minute); False = use the paid one."""
    if not free_key():
        return False
    with _free_lock:
        d = free_state()
        if d.get("blocked") or d["chars"] + chars > FREE_MONTHLY_CHARS:
            return False
        now = time.monotonic()
        while _free_recent and now - _free_recent[0] > 60:
            _free_recent.popleft()
        if len(_free_recent) >= FREE_RPM:
            return False
        _free_recent.append(now)
        d["chars"] += chars
        _save_free(d)
        return True


def _give_back_free(chars: int, quota_gone: bool) -> None:
    with _free_lock:
        d = free_state()
        d["chars"] = max(0, d["chars"] - chars)
        if quota_gone:
            d["blocked"] = True   # Azure says the free characters are used up: paid only until the 1st
        _save_free(d)


def _post(region_name: str, key_value: str, ssml: bytes, timeout: float):
    return requests.post(f"https://{region_name}.tts.speech.microsoft.com/cognitiveservices/v1", data=ssml, timeout=timeout,
                         headers={"Ocp-Apim-Subscription-Key": key_value, "Content-Type": "application/ssml+xml",
                                  "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm"})


def key() -> str:
    return os.getenv("AZURE_SPEECH_KEY", "").strip()


def region() -> str:
    return os.getenv("AZURE_SPEECH_REGION", "").strip()


def enabled() -> bool:
    return os.getenv("AZURE_TTS", "1") != "0" and bool(key()) and bool(region())


def edge_on() -> bool:
    """Is the free Edge route on? EDGE_TTS=0 turns it off (then only the paid / F0 Azure resources voice Moe Moe / Ko Ko)."""
    import edge_tts_engine
    return edge_tts_engine.enabled()


def edge_ready() -> bool:
    """Edge on AND not failing right now (edge_tts_engine.healthy): while it fails, Moe Moe / Ko Ko are hidden and refused."""
    import edge_tts_engine
    return edge_on() and edge_tts_engine.healthy()


def offered() -> bool:
    """Are Moe Moe / Ko Ko (Nilar / Thiha) on offer for NEW Standard videos? Off by default (owner, 2026-12-14: removed for now, may
    come back): set AZURE_STANDARD_VOICES=1 to show them again. Azure itself stays working for re-renders of old Azure videos and as the
    High-quality recap's last fallback voice (tts_pool)."""
    if edge_on():   # owner, 2026-12-23: Moe Moe / Ko Ko are the FREE Edge voices only (never paid Azure); hidden while Edge fails
        return edge_ready()
    return enabled() and os.getenv("AZURE_STANDARD_VOICES", "0") == "1"


def is_azure(model: str | None) -> bool:
    return bool(model) and model.startswith(PREFIX)


def azure_voice(gemini_voice: str | None) -> str:
    """Gemini voice name -> the Azure voice of the same gender (no voice / "su" = the default, a female voice)."""
    from voices import MALE
    return MALE_VOICE if gemini_voice in MALE else FEMALE_VOICE


def build_ssml(spoken: str, voice: str) -> str:
    return (f'<speak version="1.0" xml:lang="my-MM" xmlns="http://www.w3.org/2001/10/synthesis">'
            f'<voice name="{voice}">{escape(spoken)}</voice></speak>')


def synthesize(text: str, path: str, gemini_voice: str | None, timeout: float = 60.0) -> None:
    """Write a 24 kHz mono WAV. Errors raise RuntimeError starting with the HTTP status (429 / 5xx are retried by the caller)."""
    from cloud_tts import split_notes
    from spoken_burmese import spoken as said
    _, spoken = split_notes(text)   # style / emotion notes are not supported here: only the spoken text
    spoken = said(spoken)           # how Burmese is SAID (spoken_burmese.py); subtitles keep the spelling
    ssml = build_ssml(spoken, azure_voice(gemini_voice)).encode("utf-8")
    if edge_on():   # free route first: same voices, no key. Any failure falls through to the F0 / paid Azure resources
        import edge_tts_engine
        try:
            edge_tts_engine.synthesize(spoken, path, azure_voice(gemini_voice), timeout=timeout)
            try:
                import usage
                usage.record_azure(EDGE_MODEL, len(spoken))
            except Exception:
                pass
            return
        except Exception as exc:   # noqa: BLE001
            # owner, 2026-12-23: never fall back to paid Azure. 503 = the caller retries; repeated failures hide the voices (healthy())
            raise RuntimeError(f"503 edge tts: {str(exc)[:200]}")
    model = MODEL
    r = None
    if _take_free(len(spoken)):   # the free resource first; any failure there falls through to the paid one at once
        try:
            r = _post(free_region(), free_key(), ssml, timeout)
        except Exception:
            r = None
        if r is not None and r.status_code == 200:
            model = FREE_MODEL
        else:
            body = (r.text if r is not None else "").lower()
            _give_back_free(len(spoken), quota_gone=r is not None and (r.status_code == 403 or "quota" in body))
            r = None
    if r is None:
        r = _post(region(), key(), ssml, timeout)
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code} azure tts: {r.text[:200]}")
    with open(path, "wb") as f:
        f.write(r.content)
    try:
        import usage
        usage.record_azure(model, len(spoken))
    except Exception:
        pass
