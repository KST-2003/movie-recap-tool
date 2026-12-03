"""Credits instead of minutes (owner, 2026-12-03; costs in docs/Recat_Credits_and_Costs.pdf).

A video costs (its length in minutes) x (the credits per minute of its voice):
  Standard, Nara voices (our CPU)            1
  Standard, Azure voices (Moe Moe, Ko Ko)    2
  High quality (Gemini or GPU voices)        2
  Subtitles only                             0.5
Charged by the second. Allowances keep their numbers but count credits: Plus / Pro 100 a day and 2000 a month, Free 10 a day.

Storage: the existing "seconds" columns hold CREDIT-SECONDS (60 = 1 credit): users.daily_minutes / monthly_minutes are credits,
jobs.charged_seconds / credit_seconds and users.credit_seconds are credits x 60. So all the old allowance arithmetic stays the same; only
what a video is charged changes (seconds x rate). The video's real length is kept in params.video_seconds (ETA, cost per video minute,
reviews); older videos have none and were charged 1 credit per minute, so their charge IS their length."""

RATES = {"nara": 1.0, "azure": 2.0, "high": 2.0, "subtitles": 0.5}


def kind_of(params: dict | None) -> str:
    import nara_tts
    p = params or {}
    if p.get("output") == "subtitles":
        return "subtitles"
    if nara_tts.job_uses_nara(p) or p.get("nara_full"):
        return "nara"
    if p.get("voice_quality") == "standard":
        return "azure"
    edit = p.get("edit") or {}
    if edit and str(edit.get("tts_model") or "").startswith("azure/"):
        return "azure"
    return "high"


def rate(params: dict | None) -> float:
    """Credits per minute of video for a job with these params."""
    return RATES[kind_of(params)]


def units(seconds: float, params: dict | None) -> float:
    """What a video of this length costs, in credit-seconds (60 = 1 credit)."""
    return max(0.0, float(seconds)) * rate(params)


def video_seconds(job) -> float:
    """The real length of a job's video (params.video_seconds; older jobs were charged 1 credit a minute = their length)."""
    p = job.params or {}
    if p.get("video_seconds") is not None:
        return float(p["video_seconds"])
    return float((job.charged_seconds or 0) + (job.credit_seconds or 0))
