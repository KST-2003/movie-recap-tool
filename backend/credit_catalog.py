"""Admin -> Credit prices / Original prices (owner, 2026-12-05).

ROWS = every function that costs credits, with the cost to us as written down on 2026-12-05 (from CLAUDE.md measurements),
ORIGINAL = the prices as they were on that day: a fixed record the owner compares their later changes with. Never edit ORIGINAL
when prices change (that is the point of it); add a new dated record instead if a new baseline is ever wanted.
measured() = what each function really cost us in the last 30 days, from the token / GPU counts saved with every video."""
import os
from datetime import timedelta

ORIGINAL_DATE = "2026-12-05"

# key = credits.DEFAULTS key (Free plan column = "free_" + key). est = our cost in THB per unit, note = where it comes from.
# free_key None = one value for every plan.
ROWS = [
    {"key": "nara", "free_key": "free_nara", "group": "voice", "unit": "minute",
     "label": "Standard voices: Hla Hla, Nwe Nwe, Zayar, Kaung",
     "est": 0.10, "note": "Gemini Flash-Lite text on our key ~0.1 THB a minute; the voice runs on our server's CPU (no bill).",
     "free_est": 0.0, "free_note": "Text runs on the user's own Gemini key, the voice on our CPU: nothing billed to us."},
    {"key": "azure", "free_key": "free_azure", "group": "voice", "unit": "minute",
     "label": "Standard voices: Moe Moe, Ko Ko",
     "est": 0.70, "note": "Azure speech ~0.56 THB a minute ($15 per 1M characters) + text ~0.15.",
     "free_est": 0.56, "free_note": "Azure speech only (text on the user's key)."},
    {"key": "gpu", "free_key": "free_gpu", "group": "voice", "unit": "minute",
     "label": "Natural voices (narrators and character voices)",
     "est": 0.90, "note": "GPU voice ~0.04 THB a minute of work, but each GPU start-up costs 1.5-2.2 THB; ~0.9 THB a minute for a 3-4 min video.",
     "free_est": 0.80, "free_note": "Same GPU cost; text on the user's key."},
    {"key": "high", "free_key": "free_high", "group": "voice", "unit": "minute",
     "label": "High quality voices (emotion, character looks)",
     "est": 1.75, "note": "Gemini voice 0.85-1.75 THB a minute today; about 3.5 after Google's price rise on 2027-01-01.",
     "free_est": 1.60, "free_note": "Gemini voice on our key (text on the user's key)."},
    {"key": "subtitles", "free_key": "free_subtitles", "group": "voice", "unit": "minute",
     "label": "Subtitles only",
     "est": 0.10, "note": "Gemini Flash-Lite text only, ~0.1 THB a minute.",
     "free_est": 0.0, "free_note": "Text on the user's own key: nothing billed to us."},
    {"key": "separation", "free_key": "free_separation", "group": "extra", "unit": "video",
     "label": "Remove the original speech (keep music and effects)",
     "est": 1.50, "note": "Paid plans: Demucs on our GPU, 0.5-2.5 THB a video (mostly the GPU start-up). Credits are given back when it falls back to Spleeter.",
     "free_est": 0.0, "free_note": "Free plan: Spleeter on our server's CPU (lower quality, no bill)."},
    {"key": "thumbnail", "free_key": "free_thumbnail", "group": "extra", "unit": "request",
     "label": "Thumbnail Maker (3 posters)",
     "est": 2.0, "note": "GPU posters 0.6-0.74 THB with a warm GPU, ~2 THB with a cold start; plus a little Gemini text.",
     "free_est": 2.0, "free_note": "Same GPU cost on every plan."},
    {"key": "copyright_check", "free_key": "free_copyright_check", "group": "extra", "unit": "request",
     "label": "Copyright check of a finished video",
     "est": 0.5, "note": "ACRCloud music recognition (up to 60 pieces of 10 s a check, price per request from our contract: CHECK) + 8 frames to Gemini Flash-Lite (~0.05 THB).",
     "free_est": 0.5, "free_note": "Same cost on every plan (runs on our keys)."},
    {"key": "rerender_percent", "free_key": None, "group": "editor", "unit": "percent",
     "label": "Editor re-render after the free ones (% of the video's credits)",
     "est": None, "note": "Only changed lines are voiced again (cached clips are free) + the server render's CPU: usually well under the video's own cost.",
     "free_est": None, "free_note": ""},
    {"key": "free_rerenders", "free_key": None, "group": "editor", "unit": "count",
     "label": "Free editor re-renders per video",
     "est": None, "note": "Each one costs us the changed lines' voice + server CPU.",
     "free_est": None, "free_note": ""},
]

ORIGINAL = {
    "date": ORIGINAL_DATE,
    "prices": {"nara": 2, "azure": 3, "gpu": 4, "high": 8, "subtitles": 1,
               "free_nara": 0, "free_azure": 3, "free_gpu": 4, "free_high": 8, "free_subtitles": 0,
               "separation": 2, "free_separation": 0, "thumbnail": 10, "free_thumbnail": 10,
               "rerender_percent": 40, "free_rerenders": 3},
    # what one credit was worth to us that day (the cheapest way to get a credit = the worst case for us)
    "credit_worth_thb": 1.25, "credit_worth_from": "Plus plan: 2,500 THB for 2,000 credits a month",
    "plans": {"plus": {"thb": 2500, "credits": 2000}, "pro": {"thb": 3000, "credits": 2300}},
    "packs": [{"credits": 75, "thb": 150}, {"credits": 400, "thb": 750}, {"credits": 550, "thb": 1000}, {"credits": 1500, "thb": 2500}],
    "free_entry_thb": 500, "free_activation_credits": 10,
}


def credit_worth() -> dict:
    """What one credit brings in at worst right now: the cheapest THB per credit over the plans and the packs."""
    from admin import settings as S
    import plans
    options = []
    for plan in ("plus", "pro"):
        cr, thb = plans.PLAN_CREDITS.get(plan), S.plan_price_thb(plan)
        if cr and thb:
            options.append((thb / cr, f"{plan.capitalize()} plan: {thb:,} THB for {cr:,} credits a month"))
    for c in S.topup_packs():
        thb = S.pack_price_thb(c)
        if c and thb:
            options.append((thb / c, f"Credit pack: {thb:,.0f} THB for {c:,} credits"))
    if not options:
        return {"thb": None, "from": ""}
    v, src = min(options)
    return {"thb": round(v, 3), "from": src, "plans": {p: {"thb": S.plan_price_thb(p), "credits": plans.PLAN_CREDITS.get(p)} for p in ("plus", "pro")},
            "packs": [{"credits": c, "thb": S.pack_price_thb(c)} for c in S.topup_packs()]}


def _gpu_billed_thb(model: str, u: dict, table: dict, rate: float) -> float:
    """GPU cost incl. what RunPod also bills: the start-up wait and one idle period per cold start (same rule as the admin GPU card)."""
    idle = float(os.getenv("GPU_IDLE_SECONDS", "60"))
    p = table.get(model) or {}
    secs = float(u.get("gpu_s", 0)) + float(u.get("cold_wait_s", 0)) + float(u.get("cold", 0)) * idle
    return secs * float(p.get("gpu_s", 0.0)) / 1e6 * rate


def _job_cost(usage_rec: dict, table: dict, rate: float, only=None, skip=()) -> float:
    import usage as U
    total = 0.0
    for model, u in (usage_rec or {}).items():
        if (only and model not in only) or model in skip:
            continue
        if u.get("gpu_s") or u.get("cold"):
            total += _gpu_billed_thb(model, u, table, rate)
            rest = {k: v for k, v in u.items() if k not in ("gpu_s",)}
            total += U.cost_thb({model: rest}, table, rate)["thb"]
        else:
            total += U.cost_thb({model: u}, table, rate)["thb"]
    return total


def measured(days: int = 30) -> dict:
    """{key or free_key: {"thb": per unit, "n": how many videos / requests}} from the last `days` days (finished ones only)."""
    import credits
    import usage as U
    from admin import settings as S
    from db import Job, Session, Thumbnail, utcnow
    from sqlalchemy import select
    table, rate = U.prices(), S.usd_thb()
    since = utcnow() - timedelta(days=days)
    acc: dict[str, list[float]] = {}   # key -> [thb, units, n]

    def add(key, thb, units):
        a = acc.setdefault(key, [0.0, 0.0, 0])
        a[0] += thb
        a[1] += units
        a[2] += 1

    with Session() as s:
        rows = s.execute(select(Job.params, Job.data).where(Job.created_at >= since, Job.status == "done")).all()
        thumbs = s.execute(select(Thumbnail.data).where(Thumbnail.created_at >= since, Thumbnail.status == "done")).all()
    for params, data in rows:
        p, u = params or {}, (data or {}).get("usage") or {}
        if not u:
            continue
        free = p.get("plan") == "free" and bool(p.get("user_key") or p.get("trial_device"))
        pre = "free_" if free else ""
        if p.get("edit"):
            add("rerender", _job_cost(u, table, rate), 1)
            continue
        minutes = float(p.get("video_seconds") or 0) / 60.0
        if minutes > 0:
            add(pre + credits.kind_of(p), _job_cost(u, table, rate, skip=("voxcpm/demucs",)), minutes)
        # each column measures the method its plan uses NOW: paid plans = Demucs on the GPU (videos with GPU usage recorded),
        # Free plan = Spleeter on our CPU (videos without). Older videos that ran the other way (Free on the GPU before 2026-12-05,
        # anything before the GPU existed) are left out so they do not distort the number.
        if credits.separation_kind(p) or "voxcpm/demucs" in u:
            on_gpu = "voxcpm/demucs" in u
            if p.get("plan") == "free" and not on_gpu:
                add("free_separation", 0.0, 1)
            elif p.get("plan") != "free" and on_gpu:
                add("separation", _job_cost(u, table, rate, only=("voxcpm/demucs",)), 1)
    for (data,) in thumbs:
        u = (data or {}).get("usage") or {}
        if u:
            add("thumbnail", _job_cost(u, table, rate), 1)
    return {k: {"thb": round(v[0] / v[1], 3) if v[1] else None, "n": v[2]} for k, v in acc.items()}


def view() -> dict:
    """Everything the two admin pages show."""
    import credits
    m = measured()
    out = []
    for r in ROWS:
        row = {**r, "price": credits.price(r["key"]), "default": credits._default(r["key"]), "original": ORIGINAL["prices"].get(r["key"]),
               "measured": m.get(r["key"])}
        if r["free_key"]:
            row.update(free_price=credits.price(r["free_key"]), free_default=credits._default(r["free_key"]),
                       free_original=ORIGINAL["prices"].get(r["free_key"]), free_measured=m.get(r["free_key"]))
        if r["key"] == "rerender_percent":
            row["measured"] = m.get("rerender")   # THB per re-render (not per %)
        out.append(row)
    return {"rows": out, "worth": credit_worth(), "original": ORIGINAL, "days": 30}
