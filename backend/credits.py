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
            return "azure"
        return "gpu" if voxcpm_tts.is_vox(model) else ("azure" if p.get("voice_quality") == "standard" else "high")
    if nara_tts.job_uses_nara(p) or p.get("nara_full"):
        return "nara"
    if p.get("voice_quality") == "standard":
        return "azure"
    if p.get("gpu_voice") or voxcpm_tts.is_vox(p.get("reserved_model")):
        return "gpu"
    return "high"


def rates_for(plan: str | None) -> dict:
    return dict(FREE_RATES if plan == "free" else RATES)


def rate(params: dict | None) -> float:
    """Credits per minute of video for a job with these params. The Free rates (Nara 0) apply only to videos on the user's OWN key
    (params.user_key) and to trial logins (params.trial_device); a Free account that is not active pays the normal rates (owner, 2026-12-04)."""
    p = params or {}
    free = p.get("plan") == "free" and (p.get("user_key") or p.get("trial_device"))
    return rates_for("free" if free else None)[kind_of(p)]


def units(seconds: float, params: dict | None) -> float:
    """What a video of this length costs, in credit-seconds (60 = 1 credit)."""
    return max(0.0, float(seconds)) * rate(params)


SEPARATION_CREDITS = float(os.getenv("SEPARATION_CREDITS", "2"))   # flat, per new video: speech removal on our GPU (owner, 2026-12-05)


def gpu_separation(params: dict | None) -> bool:
    """Will this NEW video remove the original speech on our paid GPU (Demucs)? Only paid plans get it; the Free plan
    (and anything with params.plan == "free") uses Spleeter on our own CPU instead (owner, 2026-12-05). Editor re-renders
    reuse the cached result, so they never pay for it."""
    import voxcpm_tts
    p = params or {}
    if p.get("edit") or p.get("output") == "subtitles" or p.get("plan") == "free":
        return False
    bg = p.get("background") or ("separate" if p.get("keep_background") in (True, "true", "1", 1) else "")
    return bg == "separate" and voxcpm_tts.separation_enabled()


def separation_units(params: dict | None) -> float:
    """The extra credit-seconds a new video pays for GPU speech removal (0 when it does not use the GPU)."""
    return SEPARATION_CREDITS * 60.0 if gpu_separation(params) else 0.0


def video_seconds(job) -> float:
    """The real length of a job's video (params.video_seconds; older jobs were charged 1 credit a minute = their length)."""
    p = job.params or {}
    if p.get("video_seconds") is not None:
        return float(p["video_seconds"])
    return float((job.charged_seconds or 0) + (job.credit_seconds or 0))
