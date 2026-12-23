"""The Standard voice quality's voices, in ONE place: 2 Azure (paid per character) + 4 Nara Mini (our CPU, ~0 cost).

The id is what the app sends as voice_type and what projects / presets store:
- Azure voices keep their old ids "Kore" (= Moe Moe, female) and "Charon" (= Ko Ko, male): every Gemini voice name maps to the Azure voice
  of its gender (azure_tts.azure_voice), so old app bundles, presets and stored projects keep working;
- Nara voices are "nara:<voice>" (nara_tts.PREFIX).
A video uses ONE engine from start to end: the engine follows the chosen voice (engine_of), never mixed per line."""
import os

import azure_tts
import nara_tts

AZURE = [
    {"id": "Kore", "name": "Moe Moe", "name_my": "မိုးမိုး", "engine": "azure", "gender": "female", "sample_url": "/api/azure-samples/female.wav"},
    {"id": "Charon", "name": "Ko Ko", "name_my": "ကိုကို", "engine": "azure", "gender": "male", "sample_url": "/api/azure-samples/male.wav"},
]


def nara_list() -> list[dict]:
    return [{"id": nara_tts.PREFIX + v, "name": nara_tts.VOICES[v]["name"], "name_my": nara_tts.VOICES[v].get("name_my", nara_tts.VOICES[v]["name"]), "engine": "nara", "gender": nara_tts.VOICES[v]["gender"],
             "sample_url": f"/api/standard-samples/{v}.wav"} for v in nara_tts.available()]


def voices() -> list[dict]:
    """What the upload form offers under Standard (only engines that are set up): Nara first (free for us, the default since
    2026-12-03, owner), then Azure (paid per character)."""
    nara = nara_list()
    out = [v for v in nara if v["gender"] == "female"] + [v for v in nara if v["gender"] == "male"]
    free = azure_tts.edge_on()   # Moe Moe / Ko Ko through Edge cost us nothing: the app prices and unlocks them like Nara
    return out + ([{**v, "free": free} for v in AZURE] if azure_tts.offered() else [])


def available() -> bool:
    """Standard can be chosen when at least one of its engines is set up."""
    return azure_tts.offered() or nara_tts.enabled()


def engine_of(voice: str | None) -> str:
    """'nara' for a Nara voice id, otherwise 'azure' (the old Standard behaviour: any Gemini voice name maps to Moe Moe / Ko Ko)."""
    return "nara" if nara_tts.is_nara_voice(voice) else "azure"


def usable(voice: str | None) -> bool:
    """Can a NEW Standard video be voiced with this voice right now?"""
    if engine_of(voice) == "nara":
        return nara_tts.enabled() and nara_tts.voice_id(voice) in nara_tts.available()
    return azure_tts.offered()


def full_movie_nara() -> bool:
    """Later option (off by default): a Standard FULL movie voiced by Nara (characters by gender) instead of Moe Moe / Ko Ko."""
    return (os.getenv("NARA_FULL_MOVIE", "0") == "1" or not azure_tts.offered()) and nara_tts.enabled()


def nara_for(voice: str | None) -> str | None:
    """The Nara voice that stands in for an Azure / Gemini voice id while Moe Moe / Ko Ko are not offered (old app bundles, presets and
    stored settings still send "Kore" / "Charon"): the first Nara voice of the same gender; None when the server has no Nara voice."""
    from voices import MALE
    gender = "male" if voice in MALE else "female"
    nara = nara_list()
    pick = next((v for v in nara if v["gender"] == gender), nara[0] if nara else None)
    return pick["id"] if pick else None


def name_of(voice: str | None, model: str | None = None) -> str:
    """Display name of the voice a Standard video used (admin per-voice counts)."""
    if nara_tts.is_nara_voice(voice):
        return nara_tts.VOICES[nara_tts.voice_id(voice)]["name"]
    from voices import MALE
    return "Ko Ko" if voice in MALE else "Moe Moe"
