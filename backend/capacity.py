"""Admission control: a video is only STARTED when there is room to finish it, so a burst of uploads cannot start 20 videos
that then all fail half way when the money or the voice quota runs out.

Two checks, made in one place under a lock together with creating the job (main.create_job):
 1. MONEY (optional, set in the admin dashboard): the owner types what is left in the Google billing account. Every video charges
    its minutes at upload (charged_seconds; kept when a started video fails, see db.keeps_minutes), so `spent = charged minutes since the balance was typed x
    cost per minute` already includes videos still running. Refused unless the free budget covers this video AND at least
    `min_free_minutes` of video (default 30) - that buffer is never handed out.
 2. VOICE REQUESTS: the video's estimated TTS requests are RESERVED on ONE voice model (the first with enough requests left after the
    other running videos' reservations). The reservation is stored in the job's params (Job.params.reserved_*), counts while the job is
    queued/running, and disappears when it finishes - so it works across API and worker processes. The job then keeps that model
    from start to finish (same voice). Switching model mid-video stays only as a last resort.
Refused -> HTTP 503 with BUSY_MESSAGE, and the owner is alerted (alerts.py). All numbers are estimates: type the real balance again
whenever you top up or check Google billing."""
import math
import os
import threading
from datetime import datetime, timezone

from sqlalchemy import func, select

import alerts
import tts_pool
from admin import settings as S
from common import tts_provider
from db import Job

BUSY_MESSAGE = "The server is currently busy. We have notified the admin. Please try again later."
REQUESTS_PER_VIDEO_MINUTE = float(os.getenv("TTS_REQUESTS_PER_VIDEO_MINUTE", "4"))   # voice requests incl. fit rounds; measured 2026-11-23 on the live server: 30-42 for 10-min High-quality videos (was 6 = about double)
REQUESTS_BASE = 4
lock = threading.Lock()


def est_requests(seconds: float, output: str | None) -> int:
    if tts_provider() != "gemini" or output == "subtitles":
        return 0
    return math.ceil(seconds / 60 * REQUESTS_PER_VIDEO_MINUTE) + REQUESTS_BASE


def quality_of(params: dict | None) -> str:
    return "standard" if (params or {}).get("voice_quality") == "standard" else "premium"


def configured_cost(quality: str) -> float:
    return S.cost_per_minute_standard_thb() if quality == "standard" else S.cost_per_minute_thb()


def _video_s(charged, credit, params) -> float:
    """A job's real video length: params.video_seconds (charges are in credits since 2026-12-03, credits.py), else the old charge."""
    p = params or {}
    return float(p["video_seconds"]) if p.get("video_seconds") is not None else (charged or 0.0) + (credit or 0.0)


def measured_cost_per_minute(s, quality: str = "premium") -> float | None:
    """Real THB per charged video minute over the last 30 finished videos of this voice quality whose cost is fully priced (None before 3)."""
    import usage
    table, rate = usage.prices(), S.usd_thb()
    rows = [(_video_s(c, cr, p), d) for c, cr, d, p in s.execute(select(Job.charged_seconds, Job.credit_seconds, Job.data, Job.params).where(Job.status == "done", Job.charged_seconds + func.coalesce(Job.credit_seconds, 0.0) > 0)
                                           .order_by(Job.finished_at.desc()).limit(200)).all() if quality_of(p) == quality][:30]
    cost = minutes = 0.0
    n = 0
    for charged, data in rows:
        c = usage.cost_thb((data or {}).get("usage"), table, rate)
        if (data or {}).get("usage") and c["complete"]:
            cost, minutes, n = cost + c["thb"], minutes + charged / 60, n + 1
    return cost / minutes if n >= 3 and minutes > 0 else None


def spent_thb(s, since) -> tuple[float, int, int]:
    """THB used since `since`: the REAL token cost where a video's usage is fully priced (also for failed videos: tokens were paid),
    else the estimate (charged minutes x cost per minute, measured when available). Videos still running count at least their estimate.
    -> (thb, videos priced from tokens, videos estimated)"""
    import usage
    table, rate = usage.prices(), S.usd_thb()
    per_min = {q: measured_cost_per_minute(s, q) or configured_cost(q) for q in ("premium", "standard")}
    total, real, est_n = 0.0, 0, 0
    for status, charged, credit, data, params in s.execute(select(Job.status, Job.charged_seconds, Job.credit_seconds, Job.data, Job.params).where(Job.created_at >= since)).all():
        estimate = _video_s(charged, credit, params) / 60 * per_min[quality_of(params)]
        c = usage.cost_thb((data or {}).get("usage"), table, rate) if (data or {}).get("usage") else None
        actual = c["thb"] if c and c["complete"] else None
        if status in ("queued", "running"):
            total += max(estimate, c["thb"] if c else 0.0)   # unfinished: keep room for the whole video
            est_n += 1
        elif actual is not None:
            total, real = total + actual, real + 1
        elif status == "done":
            total, est_n = total + max(estimate, c["thb"] if c else 0.0), est_n + 1
        elif c:
            total += c["thb"]   # failed / cancelled: whatever was priced
    return total, real, est_n


def budget(s) -> dict:
    """Money view: {enabled, balance_thb, spent_thb, left_thb, cost_per_minute, available_minutes, min_free_minutes}."""
    configured, floor = S.cost_per_minute_thb(), S.min_free_minutes()
    measured = measured_cost_per_minute(s)
    cost = measured or configured   # the available minutes are shown at the premium (more expensive) rate
    out = {"enabled": S.budget_enabled(), "cost_per_minute": round(cost, 3), "cost_per_minute_measured": round(measured, 3) if measured else None,
           "min_free_minutes": floor}
    if not out["enabled"]:
        return out
    since = datetime.fromisoformat(S.budget_set_at()) if S.budget_set_at() else datetime(2000, 1, 1, tzinfo=timezone.utc)
    spent, real, est_n = spent_thb(s, since)
    balance = S.budget_thb()
    left = balance - spent
    return {**out, "balance_thb": balance, "spent_thb": round(spent, 1), "left_thb": round(left, 1),
            "available_minutes": round(max(left, 0) / cost, 1) if cost > 0 else 0.0, "set_at": S.budget_set_at(),
            "videos_priced_from_tokens": real, "videos_estimated": est_n}


def decide(s, seconds: float, output: str | None, quality: str | None = None, gpu_voice: bool = False, nara_voice: bool = False) -> dict:
    """-> {"ok": True, "model": str, "requests": int} or {"ok": False, "reason": str}. Call under `lock`, add the job before releasing it."""
    minutes = seconds / 60
    b = budget(s)
    q = "standard" if quality == "standard" else "premium"
    if b["enabled"]:   # this video's share of the money: its own quality's cost per minute
        per_min = measured_cost_per_minute(s, q) or configured_cost(q)
        b = {**b, "available_minutes": round(max(b["left_thb"], 0) / per_min, 1) if per_min > 0 else 0.0}
    if b["enabled"] and b["available_minutes"] < max(b["min_free_minutes"], minutes):
        return {"ok": False, "reason": (f"Budget: {b['available_minutes']:.0f} video minutes left in the voice/AI budget "
                                        f"(at least {max(b['min_free_minutes'], minutes):.0f} needed for this video).")}
    if gpu_voice:   # VoxCPM2 on the GPU endpoint: no daily request quota to reserve (if it fails, the fallback takes what is free then)
        import voxcpm_tts
        return {"ok": True, "model": voxcpm_tts.MODEL, "requests": 0}
    if nara_voice:   # Nara on our own CPU: no request quota. Too many at once wait in line (nara_tts.try_job_slot), never refused here
        import nara_tts
        return {"ok": True, "model": nara_tts.MODEL, "requests": 0}
    need = est_requests(seconds, output)
    model = tts_pool.admit(need, quality)
    if model is None:
        return {"ok": False, "quality": q, "reason": (f"Voice capacity ({q}): no {q} voice model has {need} free requests left for this video "
                                                      f"(counting videos already running).")}
    return {"ok": True, "model": model, "requests": need}


PREMIUM_BUSY_MESSAGE = ("The high-quality voice is fully booked right now. You can choose the Standard voice instead, or try again later.")


def refuse(reason: str, quality: str | None = None):
    """Tell the owner and raise the 503 the user sees. When only the high-quality voice is full, the user is pointed to the Standard voice."""
    from fastapi import HTTPException
    import standard_voices
    alerts.raise_alert("capacity", f"A video was refused because the server is out of capacity. {reason}")
    if quality != "standard" and reason.startswith("Voice capacity") and standard_voices.available():
        raise HTTPException(status_code=503, detail=PREMIUM_BUSY_MESSAGE)
    raise HTTPException(status_code=503, detail=BUSY_MESSAGE)


def status(s) -> dict:
    """For the admin Overview: money + voice capacity right now."""
    b = budget(s)
    models = [{"model": m, "left": tts_pool.remaining(m), "reserved": tts_pool.reserved(m), "free": tts_pool.free(m)} for m, _, _ in tts_pool.models()]
    low = bool(b["enabled"] and b["available_minutes"] < 3 * b["min_free_minutes"])
    return {"budget": b, "voice": models, "voice_free_requests": sum(m["free"] for m in models), "low": low}
