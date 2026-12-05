"""Background music the user can put under a video (owner, 2026-12-05). All tracks are CC0 from OpenGameArt, checked on their own
pages; licence record: docs/bg-music-licenses.md (no credit is shown, by the owner's choice).

Files: backend/bg_music/<id>.mp3 (128 kbit/s stereo, loudness-normalised to -20 LUFS so every track sits at the same level; NOT in git,
copied to the server with the backend). The chosen track is looped / cut to the video's length, faded in and out and mixed quietly
under the finished sound (`audio_tools.mix_music`), for server AND on-device renders (the device copies the server's sound)."""
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

import ranged

DIR = Path(__file__).with_name("bg_music")
DEFAULT_VOLUME = float(os.getenv("BG_MUSIC_VOLUME", "0.35"))   # gain on the -20 LUFS track: quiet under the voice
MAX_VOLUME = 1.0

# mood order = the order in the picker; the mood words are labels only
TRACKS = [
    {"id": "another-august", "title": "Another August", "mood": "calm"},
    {"id": "a-new-town", "title": "A New Town", "mood": "calm"},
    {"id": "warriors-lament", "title": "Lament", "mood": "calm"},
    {"id": "emotional-piano", "title": "Emotional Piano", "mood": "sad"},
    {"id": "snowfall", "title": "Snowfall", "mood": "sad"},
    {"id": "end-of-hope", "title": "At the End of Hope", "mood": "sad"},
    {"id": "sirens-in-darkness", "title": "Sirens in Darkness", "mood": "mystery"},
    {"id": "mysterious-ambience", "title": "Mysterious Ambience", "mood": "mystery"},
    {"id": "horror-atmosphere", "title": "Horror Atmosphere", "mood": "dark"},
    {"id": "boss-battle", "title": "Epic Battle", "mood": "action"},
    {"id": "battle-theme", "title": "Playful March", "mood": "light"},
    {"id": "field-of-dreams", "title": "Field of Dreams", "mood": "light"},
]
_BY_ID = {t["id"]: t for t in TRACKS}

router = APIRouter()


def path_of(track_id: str | None) -> str | None:
    """The file of a known track that is present on this server, else None."""
    if not track_id or track_id not in _BY_ID:
        return None
    p = DIR / f"{track_id}.mp3"
    return str(p) if p.is_file() else None


def clean(track_id: str | None) -> str:
    return track_id if path_of(track_id) else ""


def clean_volume(v) -> float:
    try:
        return round(min(max(float(v), 0.0), MAX_VOLUME), 3)
    except (TypeError, ValueError):
        return DEFAULT_VOLUME


@router.get("/api/bg-music")
def list_tracks():
    return {"default_volume": DEFAULT_VOLUME,
            "tracks": [{**t, "url": f"/api/bg-music/{t['id']}.mp3"} for t in TRACKS if path_of(t["id"])]}


@router.get("/api/bg-music/{track_id}.mp3")
def track_file(request: Request, track_id: str):
    p = path_of(track_id)
    if not p:
        raise HTTPException(status_code=404, detail="Not found.")
    r = ranged.file_response(request, p, "audio/mpeg")   # ranges: Safari will not play an <audio> without them
    r.headers["Cache-Control"] = "public, max-age=604800"
    return r
