"""Settings the admin dashboard can change while the server runs (no restart, shared by API and worker processes through a
small JSON file next to the database). A value that was never set falls back to the environment default in config.py."""
import json
import os
import threading

from datetime import datetime, timezone

from config import DATA_DIR, GLOBAL_DAILY_MINUTES, KEEP_RESULT_DAYS, KEEP_SOURCE_DAYS, MAINTENANCE_MODE

_FILE = os.path.join(DATA_DIR, "admin_settings.json")
_lock = threading.Lock()


def _load() -> dict:
    try:
        with open(_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def maintenance() -> bool:
    value = _load().get("maintenance")
    return MAINTENANCE_MODE if value is None else bool(value)


# Upload pause (owner, 2026-12-06): a lighter switch than maintenance. The app stays fully usable (Library, editor, Profile...), only NEW
# uploads are refused (videos, links, thumbnails, voice clones) and the Create page shows an "Under maintenance" notice.
UPLOAD_PAUSED = "Under maintenance. Please try again later."


def upload_pause() -> bool:
    return bool(_load().get("upload_pause"))


def uploads_closed() -> bool:
    """True while either switch stops new uploads."""
    return maintenance() or upload_pause()


def global_daily_minutes() -> float:
    value = _load().get("global_daily_minutes")
    return GLOBAL_DAILY_MINUTES if value is None else float(value)


# Money budget (see capacity.py): the owner types what is left in the Google billing account (THB) and what one video minute costs.
def budget_enabled() -> bool:
    d = _load()
    return bool(d.get("budget_enabled")) and d.get("budget_thb") is not None


def budget_thb() -> float:
    return float(_load().get("budget_thb") or 0.0)


def budget_set_at() -> str | None:
    return _load().get("budget_set_at")


def cost_per_minute_thb() -> float:
    value = _load().get("cost_per_minute_thb")
    return float(os.getenv("COST_PER_MINUTE_THB", "1.0")) if value is None else float(value)


def cost_per_minute_standard_thb() -> float:
    """Standard (Azure) voice: used until 3 finished videos give a measured value."""
    value = _load().get("cost_per_minute_standard_thb")
    return float(os.getenv("COST_PER_MINUTE_STANDARD_THB", "1.0")) if value is None else float(value)


def min_free_minutes() -> float:
    value = _load().get("min_free_minutes")
    return float(os.getenv("MIN_FREE_MINUTES", "30")) if value is None else float(value)


def free_daily_minutes() -> float:
    """Free plan (own Gemini key): video minutes a day (owner, 2026-12-03: 10, set in admin Settings)."""
    value = _load().get("free_daily_minutes")
    return float(os.getenv("FREE_KEY_DAILY_MINUTES", "10")) if value is None else float(value)


def free_nokey_daily_minutes() -> float:
    """Free plan WITHOUT a working own key: credits a day on OUR key (owner, 2026-12-03: 1)."""
    value = _load().get("free_nokey_daily_minutes")
    return float(os.getenv("FREE_NOKEY_DAILY_MINUTES", "1")) if value is None else float(value)


def free_nokey_monthly_minutes() -> float:
    """Free plan WITHOUT a working own key: credits a month on OUR key (owner, 2026-12-03: 3)."""
    value = _load().get("free_nokey_monthly_minutes")
    return float(os.getenv("FREE_NOKEY_MONTHLY_MINUTES", "3")) if value is None else float(value)


def thumbnail_credits() -> float:
    """Credits one Thumbnail Maker request (3 posters) costs (owner, 2026-12-04; Nano Banana Pro ~15 THB of cost a request)."""
    value = _load().get("thumbnail_credits")
    return float(os.getenv("THUMBNAIL_CREDITS", "10")) if value is None else float(value)


def free_activation_credits() -> float:
    """Credits added when the admin activates a Free account for a month (500 THB a month); they expire with the month.
    Owner, 2026-12-04: default 10."""
    value = _load().get("free_activation_credits")
    return float(os.getenv("FREE_ACTIVATION_CREDITS", "10")) if value is None else float(value)


def user_key_daily_requests() -> int:
    """Free plan: the most requests a day we let one user's own key send (Google's free limit per model; lower when Google told us less)."""
    value = _load().get("user_key_daily_requests")
    return int(os.getenv("USER_KEY_DAILY_REQUESTS", "500")) if value is None else int(value)


def keep_result_days() -> float:
    value = _load().get("keep_result_days")
    return KEEP_RESULT_DAYS if value is None else float(value)


def keep_source_days() -> float:
    value = _load().get("keep_source_days")
    return KEEP_SOURCE_DAYS if value is None else float(value)


def video_crf() -> int:
    """x264 quality of rendered videos: lower = sharper and bigger/slower (18 near lossless ... 28 small). 23 = ffmpeg's default."""
    value = _load().get("video_crf")
    return int(os.getenv("VIDEO_CRF", "23")) if value is None else int(value)


# Pay as you go: the user buys video minutes (packs), pays by QR + slip, the admin approves.
DEFAULT_PACKS = [75, 400, 550, 1500]   # CREDITS (owner, 2026-12-03): Starter, Medium, Medium+, Large
DEFAULT_PACK_PRICES = {75: 150, 400: 750, 550: 1000, 1500: 2500}   # THB per pack (bigger packs get bonus credits); a pack without a price = credits x price per credit


def price_per_minute_thb() -> float:
    value = _load().get("price_per_minute_thb")
    return float(os.getenv("PRICE_PER_MINUTE_THB", "2.0")) if value is None else float(value)   # THB per CREDIT since 2026-12-03


def topup_packs() -> list[int]:
    value = _load().get("topup_packs")
    return [int(m) for m in value] if isinstance(value, list) and value else list(DEFAULT_PACKS)


def topup_pack_prices() -> dict[int, float]:
    value = _load().get("topup_pack_prices")
    if isinstance(value, dict):
        return {int(k): float(v) for k, v in value.items()}
    return dict(DEFAULT_PACK_PRICES)


def pack_price_thb(credits: int) -> float:
    """What a pack of this many credits costs (its own price, else credits x the price per credit)."""
    return round(topup_pack_prices().get(int(credits), int(credits) * price_per_minute_thb()), 2)


PLAN_PRICES_THB = {"plus": 2500, "pro": 3000}   # Thai baht per month (owner, 2026-12-03; was Kyat); editable in Settings -> Pricing
FREE_ENTRY_THB = 500   # the Free plan's MONTHLY payment (owner, 2026-12-04; was one-time): the admin then activates it for one month


def free_entry_thb() -> int:
    value = _load().get("free_entry_thb")
    return int(value) if value is not None else FREE_ENTRY_THB


def plan_price_thb(plan: str) -> int:
    value = _load().get(f"{plan}_price_thb")
    return int(value) if value is not None else PLAN_PRICES_THB.get(plan, 0)


# Price for buying several months at once (owner, 2026-12-03): Plus 2 months 400,000 (not 500,000), Pro 2 months 600,000 (not 700,000).
# 0 = that length is not offered (3 months: the owner types a price in Settings -> Pricing to offer it).
MULTI_MONTH_THB: dict = {}   # baht for 2 / 3 months at once; none until the owner types one in Settings -> Pricing


def plan_price_months_thb(plan: str, months: int) -> int:
    if months == 1:
        return plan_price_thb(plan)
    value = _load().get(f"{plan}_price_{months}m_ks")
    return int(value) if value is not None else MULTI_MONTH_THB.get((plan, months), 0)


def plan_options(plan: str) -> list[dict]:
    """The lengths a plan is sold for: [{months, price_thb, save_percent}] (save = against paying month by month)."""
    monthly = plan_price_thb(plan)
    out = []
    for n in (1, 2, 3):
        price = plan_price_months_thb(plan, n)
        if price <= 0:
            continue
        save = round(100 * (1 - price / (monthly * n))) if monthly and n > 1 else 0
        out.append({"months": n, "price_thb": price, "save_percent": max(0, save)})
    return out


def payment_note() -> str:
    return str(_load().get("payment_note") or "")


def contact_url() -> str:
    """Where "Contact the admin" in the user app goes (owner, 2026-12-07: our Telegram channel). Admin Settings, else CONTACT_URL."""
    value = _load().get("contact_url")
    return str(os.getenv("CONTACT_URL", "") if value is None else value).strip()


def payment_qr_file() -> str | None:
    return _load().get("payment_qr_file") or None


def usd_thb() -> float:
    value = _load().get("usd_thb")
    return float(os.getenv("USD_THB", "35")) if value is None else float(value)   # check the real rate: it only converts Google's USD prices


def prices() -> dict:
    """Owner-edited USD prices per 1M tokens: {model: {"in","audio_in","out","audio_out"}} (overrides usage.DEFAULT_PRICES)."""
    value = _load().get("prices")
    return value if isinstance(value, dict) else {}


def credit_prices() -> dict:
    """Owner-edited credit prices {key: number} (admin -> Credit prices); keys and defaults in credits.DEFAULTS."""
    value = _load().get("credit_prices")
    return value if isinstance(value, dict) else {}


def update(**changes) -> dict:
    """Persist the given settings (None removes an override so the environment default applies again)."""
    with _lock:
        data = _load()
        if changes.get("budget_thb") is not None:   # typing the balance starts a new count of what was spent since
            changes["budget_set_at"] = datetime.now(timezone.utc).isoformat()
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        tmp = _FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, _FILE)
    return view()


def view() -> dict:
    return {"maintenance": maintenance(), "upload_pause": upload_pause(), "global_daily_minutes": global_daily_minutes(), "budget_enabled": budget_enabled(),
            "budget_thb": _load().get("budget_thb"), "budget_set_at": budget_set_at(), "cost_per_minute_thb": cost_per_minute_thb(), "cost_per_minute_standard_thb": cost_per_minute_standard_thb(),
            "min_free_minutes": min_free_minutes(), "usd_thb": usd_thb(),
            "keep_result_days": keep_result_days(), "keep_source_days": keep_source_days(), "video_crf": video_crf(),
            "free_daily_minutes": free_daily_minutes(), "user_key_daily_requests": user_key_daily_requests(), "free_activation_credits": free_activation_credits(), "thumbnail_credits": thumbnail_credits(),
            "free_nokey_daily_minutes": free_nokey_daily_minutes(), "free_nokey_monthly_minutes": free_nokey_monthly_minutes(),
            "price_per_minute_thb": price_per_minute_thb(), "topup_packs": topup_packs(), "topup_pack_prices": {str(k): v for k, v in topup_pack_prices().items()}, "payment_note": payment_note(), "payment_qr_file": payment_qr_file(), "contact_url": contact_url(),
            "free_entry_thb": free_entry_thb(), "plus_price_thb": plan_price_thb("plus"), "pro_price_thb": plan_price_thb("pro"),
            **{f"{p}_price_{n}m_ks": plan_price_months_thb(p, n) for p in ("plus", "pro") for n in (2, 3)}}
