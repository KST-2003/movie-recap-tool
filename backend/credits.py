"""Credits instead of minutes (owner, 2026-12-03; operating price in CLAUDE.md, "Credits: the operating price").

A video costs (its length in minutes) x (the credits per minute of its voice):
  Standard, Nara voices (our CPU)            2   (0 on the Free plan: the user's own key pays the text, the voice is ours)
  Standard, Azure voices (Moe Moe, Ko Ko)    3
  Natural voices (GPU narrators / looks)     4
  High quality (Gemini voices)               8
  Subtitles only                             1   (0 on the Free plan)
Charged by the second. Plus = 2,000 credits a month, Pro = 2,300 (plans.limits_for); Free has no allowance: its credits come from the
activation (admin Settings -> Free plan) and top-ups. An active Free plan has NO daily cap (owner, 2026-12-04): Nara voices and subtitles
only are free on its own key, everything that costs us money is paid with credits.

Storage: the existing "seconds" columns hold CREDIT-SECONDS (60 = 1 credit): users.daily_minutes / monthly_minutes are credits,
jobs.charged_seconds / credit_seconds and users.credit_seconds are credits x 60. So all the old allowance arithmetic stays the same; only
what a video is charged changes (seconds x rate). The video's real length is kept in params.video_seconds (ETA, cost per video minute,
reviews); older videos have none and were charged 1 credit per minute, so their charge IS their length."""

import os

RATES = {"nara": 2.0, "azure": 3.0, "gpu": 4.0, "high": 8.0, "subtitles": 1.0}
FREE_RATES = {**RATES, "nara": 0.0, "subtitles": 0.0}   # Free plan on its own key: Nara voices and subtitles only cost us nothing (owner, 2026-12-03 / 12-04)


def kind_of(params: dict | None) -> str:
    import nara_tts
    import voxcpm_tts
    p = params or {}
    if p.get("output") == "subtitles":
        return "subtitles"
    model = str((p.get("edit") or {}).get("tts_model") or "")
    if model:   # an editor re-render: the engine the edit is voiced with (a Standard video may switch Nara <-> Azure)
        if nara_tts.is_nara(model):
            return "nara"
        if model.startswith("azure/"):
            return "nara" if p.get("edge") else "azure"
        return "gpu" if voxcpm_tts.is_vox(model) else ("azure" if p.get("voice_quality") == "standard" else "high")
    if nara_tts.job_uses_nara(p) or p.get("nara_full") or (p.get("edge") and p.get("voice_quality") == "standard"):
        return "nara"   # Edge (free Moe Moe / Ko Ko) costs us nothing either: same price as Nara
    if p.get("voice_quality") == "standard":
        return "azure"
    if p.get("gpu_voice") or voxcpm_tts.is_vox(p.get("reserved_model")):
        return "gpu"
    return "high"


def rates_for(plan: str | None) -> dict:
    """Credits per video minute by voice group. The admin's edits (admin -> Credit prices) win over the defaults above."""
    free = plan == "free"
    return {k: price(("free_" if free else "") + k) for k in RATES}


LONG_EXTRA = float(__import__("os").getenv("LONG_VIDEO_EXTRA_CREDITS", "1"))


def rate(params: dict | None) -> float:
    """Credits per minute of video for a job with these params. The Free rates (Nara 0) apply only to videos on the user's OWN key
    (params.user_key) and to trial logins (params.trial_device); a Free account that is not active pays the normal rates (owner, 2026-12-04)."""
    p = params or {}
    free = p.get("plan") == "free" and (p.get("user_key") or p.get("trial_device"))
    extra = LONG_EXTRA if p.get("long_id") else 0.0   # Pro Long video part (long_video.py): the normal rate + 1 a minute (owner, 2026-12-06)
    return rates_for("free" if free else None)[kind_of(p)] + extra


def units(seconds: float, params: dict | None) -> float:
    """What a video of this length costs, in credit-seconds (60 = 1 credit)."""
    return max(0.0, float(seconds)) * rate(params)


def separation_kind(params: dict | None) -> str | None:
    """How this NEW video removes the original speech: "gpu" (Demucs on our paid GPU: paid plans), "cpu" (Spleeter on our own server:
    the Free plan, or any plan while the GPU is switched off) or None (no speech removal / an edit that reuses the cached result)."""
    import voxcpm_tts
    p = params or {}
    if p.get("edit") or p.get("output") == "subtitles":
        return None
    bg = p.get("background") or ("separate" if p.get("keep_background") in (True, "true", "1", 1) else "")
    if bg != "separate":
        return None
    return "gpu" if p.get("plan") != "free" and voxcpm_tts.separation_enabled() else "cpu"


def gpu_separation(params: dict | None) -> bool:
    return separation_kind(params) == "gpu"


def separation_units(params: dict | None) -> float:
    """Extra credit-seconds a new video pays for speech removal: paid plans pay `separation` for the GPU (owner, 2026-12-05: 2 credits),
    the Free plan pays `free_separation` for Spleeter (default 0); a paid plan whose GPU is off pays nothing (it gets Spleeter).
    A paid video whose GPU fails falls back to Spleeter and gets these credits back (pipeline -> db.refund_part)."""
    kind = separation_kind(params)
    if kind == "gpu":
        return price("separation") * 60.0
    if kind == "cpu" and (params or {}).get("plan") == "free":
        return price("free_separation") * 60.0
    return 0.0


# ---------- editable prices (admin -> Credit prices; owner, 2026-12-05) ----------
# Every value the admin can change, with its ORIGINAL value (= what these defaults were on 2026-12-05). A value the admin never
# changed is read from here, so changing a default in code changes the price for everybody who did not override it.
DEFAULTS = {
    "nara": 2.0, "azure": 3.0, "gpu": 4.0, "high": 8.0, "subtitles": 1.0,                                  # credits per video minute, paid plans
    "free_nara": 0.0, "free_azure": 3.0, "free_gpu": 4.0, "free_high": 8.0, "free_subtitles": 0.0,      # the same on the Free plan (own key)
    "separation": float(os.getenv("SEPARATION_CREDITS", "2")), "free_separation": 0.0,                   # remove original speech, per video
    "thumbnail": float(os.getenv("THUMBNAIL_CREDITS", "10")), "free_thumbnail": float(os.getenv("THUMBNAIL_CREDITS", "10")),   # per request
    "text_audio": float(os.getenv("TEXT_AUDIO_CREDITS", "1")), "free_text_audio": 0.0,                   # Text to audio, per minute of voice (Nara, our CPU)
    "rerender_percent": float(os.getenv("RERENDER_PERCENT", "40")),   # an editor re-render after the free ones: % of the video's credits
    "free_rerenders": float(os.getenv("FREE_RERENDERS", "3")),        # free editor re-renders per video
}
LIMITS = {"rerender_percent": 500.0, "free_rerenders": 100.0}   # everything else: 0 .. 10,000 credits


def _default(key: str) -> float:
    base = key[5:] if key.startswith("free_") and key[5:] in RATES else key
    if base in RATES:   # tests (and old code) may still change RATES / FREE_RATES directly
        return float((FREE_RATES if key.startswith("free_") else RATES)[base])
    if base in ("thumbnail", "free_thumbnail"):   # the older admin Settings field "Thumbnail Maker credits" still counts until this page is used
        from admin import settings as S
        return float(S.thumbnail_credits())
    return float(DEFAULTS[key])


def price(key: str) -> float:
    """The current value of one price (admin override, else the default)."""
    from admin import settings as S
    v = (S.credit_prices() or {}).get(key)
    try:
        return float(v) if v is not None else _default(key)
    except (TypeError, ValueError):
        return _default(key)


def all_prices() -> dict:
    return {k: price(k) for k in DEFAULTS}


def video_seconds(job) -> float:
    """The real length of a job's video (params.video_seconds; older jobs were charged 1 credit a minute = their length)."""
    p = job.params or {}
    if p.get("video_seconds") is not None:
        return float(p["video_seconds"])
    return float((job.charged_seconds or 0) + (job.credit_seconds or 0))
