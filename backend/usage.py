"""Real token usage and cost per video.

Every Gemini text/audio answer carries token counts (`usage_metadata`, `interaction.usage`), and so do Claude answers. We add them up
per video (a context variable holds the current job id; `install()` makes worker threads inherit it), save the totals in
`Job.data["usage"]` and price them with the per-model USD prices the owner can edit in the admin dashboard (+ the USD->THB rate).
Cost is computed when it is READ, so fixing a price re-prices the whole history. Stored shape, per model name:
    {"calls": n, "in": text/other input tokens, "audio_in": ..., "out": output tokens incl. thinking, "audio_out": ..., "chars": Azure / Nara characters, "est": estimated calls}
    (+ "gpu_s" for the RunPod GPU voice, "cpu_s" = seconds our own CPU voice Nara was busy)
Cloud Text-to-Speech answers carry no token counts: audio_out is estimated from the clip length (25 tokens/s, measured on
2026-11-09: 89 tokens for 3.69 s) and flagged `est`.
Limits: voice previews in the editor run outside a job and are not counted; prices change on 2027-01-01 (Google announced a doubling for
the 3.8 models) - edit them then."""
import contextvars
import threading
import time
from concurrent.futures import ThreadPoolExecutor

_job: contextvars.ContextVar[str | None] = contextvars.ContextVar("usage_job", default=None)
_lock = threading.Lock()
_acc: dict[str, dict[str, dict]] = {}
_flushed: dict[str, float] = {}
AUDIO_TOKENS_PER_SECOND = 25.0
CHARS_PER_TOKEN = 3.0

# USD per 1M tokens. Source: Google's AI Studio pricing page (https://aistudio.google.com/docs/pricing), read on 2026-11-09 and re-checked 2026-11-16 (Standard tier). "in" = text input, "audio_in" falls
# back to "in", "out" = text output incl. thinking, "audio_out" = voice. The cloud/ rows are ASSUMED equal to the AI Studio price of the
# same model (not listed on that page): check Cloud's own pricing page. Claude is not listed: enter its price in the dashboard.
DEFAULT_PRICES = {
    "gemini-3.8-flash": {"in": 0.75, "out": 3.75},
    # Backup text models (text_models.py). Read on the pricing page 2026-12-02; 3.7 / 3.5 Flash are NOT on the page: assumed = 3.8 Flash.
    "gemini-3.7-flash": {"in": 0.75, "out": 3.75},
    "gemini-3.6-flash": {"in": 0.75, "out": 3.75},
    "gemini-3.5-flash": {"in": 0.75, "out": 3.75},
    "gemini-3.1-flash-lite": {"in": 0.25, "audio_in": 0.50, "out": 1.50},
    # Image models (Thumbnail Maker), pricing page 2026-12-03: "out" = image output (text output is tiny next to it).
    "gemini-3-pro-image": {"in": 2.00, "out": 120.00},
    "gemini-3.1-flash-image": {"in": 0.50, "out": 60.00},
    "gemini-3.1-flash-lite-image": {"in": 0.25, "out": 30.00},
    "gemini-3.1-pro-preview": {"in": 2.00, "out": 12.00},
    "gemini-3.5-flash-lite": {"in": 0.30, "audio_in": 0.30, "out": 2.50},
    "gemini-3.1-flash-tts-preview": {"in": 1.00, "audio_out": 20.00},
    "gemini-2.5-flash-preview-tts": {"in": 0.50, "audio_out": 10.00},
    "gemini-3.8-flash-tts": {"in": 0.50, "audio_out": 9.00},
    "gemini-3.8-flash-lite-tts": {"in": 0.50, "audio_out": 6.00},
    "gemini-2.5-pro-preview-tts": {"in": 1.00, "audio_out": 20.00},
    # Live API models (tested 2026-11-16, not wired into the voice pool yet). Google's table: ONE shared row for the three Live models.
    "gemini-3.8-live": {"in": 0.75, "audio_in": 3.00, "out": 4.50, "audio_out": 12.00},
    "gemini-3.8-live-extended-thinking": {"in": 0.75, "audio_in": 3.00, "out": 4.50, "audio_out": 12.00},
    "gemini-3.1-flash-live-preview": {"in": 0.75, "audio_in": 3.00, "out": 4.50, "audio_out": 12.00},
    "gemini-2.5-flash-native-audio-latest": {"in": 0.50, "audio_in": 3.00, "out": 2.00, "audio_out": 12.00},   # page row: ...-native-audio-preview-12-2025
    "cloud/gemini-2.5-flash-tts": {"in": 0.50, "audio_out": 10.00},
    "cloud/gemini-2.5-pro-tts": {"in": 1.00, "audio_out": 20.00},
    "azure/neural": {"chars": 15.00},
    "azure/neural-free": {"chars": 0.0},
    "azure/edge": {"chars": 0.0},   # Moe Moe / Ko Ko through Edge read-aloud (edge_tts_engine.py): no charge   # the same voices from the FREE (F0) Speech resource (azure_tts.py): no charge   # USD per 1M CHARACTERS: confirmed by the November 2026 Azure bill ($5.59 for ~368k characters)
    # RunPod Serverless GPU: USD per 1M GPU-SECONDS. Owner, 2026-12-03: price at the RTX 4090 (24 GB PRO) flex rate, $1.34/h =
    # $0.000372/s (the workers seen are 4090s; the other 24 GB type is $0.75/h = 210). Check against RunPod billing.
    "voxcpm/voxcpm2": {"gpu_s": 372.0},
    "voxcpm/demucs": {"gpu_s": 372.0},
    "runpod/thumbs": {"gpu_s": 372.0},   # FLUX.2 klein on the RTX 4090 thumbnail endpoint (same serverless rate)
    "runpod/render": {"gpu_s": 372.0},   # video render on the GPU (gpu_render.py), same serverless rate
    # Nara Mini voices run on OUR server CPU (nara_tts.py): no bill per use. Rows exist so the admin table shows them as priced (0 THB).
    "nara/shoon": {"chars": 0.0},
    "nara/thazin": {"chars": 0.0},
    "nara/ko-banyar": {"chars": 0.0},
    "nara/htet-myat": {"chars": 0.0},
}
ASSUMED = {"gemini-3.7-flash", "gemini-3.5-flash", "cloud/gemini-2.5-flash-tts", "cloud/gemini-2.5-pro-tts", "voxcpm/voxcpm2", "voxcpm/demucs", "runpod/thumbs", "runpod/render"}


# ---------- recording ----------

def start(job_id: str | None):
    """Attribute everything this thread (and the threads it starts) sends to `job_id`."""
    _job.set(job_id)
    if job_id:
        with _lock:
            _acc.setdefault(job_id, {})


def current() -> str | None:
    return _job.get()


def add(model: str, *, inp=0, audio_in=0, out=0, audio_out=0, chars=0, gpu_s=0.0, cpu_s=0.0, est=False, job_id: str | None = None,
        wait_s: float | None = None, cold: bool = False):
    job_id = job_id or _job.get()
    if not job_id or not model:
        return
    with _lock:
        m = _acc.setdefault(job_id, {}).setdefault(model, {"calls": 0, "in": 0, "audio_in": 0, "out": 0, "audio_out": 0, "chars": 0, "est": 0})
        m["calls"] += 1
        m["in"] += int(inp or 0)
        m["audio_in"] += int(audio_in or 0)
        m["out"] += int(out or 0)
        m["audio_out"] += int(audio_out or 0)
        m["chars"] = m.get("chars", 0) + int(chars or 0)
        if gpu_s:
            m["gpu_s"] = round(m.get("gpu_s", 0.0) + float(gpu_s), 3)   # GPU seconds on our RunPod endpoint (voxcpm_tts)
        if cpu_s:
            m["cpu_s"] = round(m.get("cpu_s", 0.0) + float(cpu_s), 3)   # seconds our own CPU voice (nara_tts) was busy: costs no money
        if wait_s is not None:   # RunPod job: seconds it waited for a worker; cold = a worker had to start (start-up is billed)
            m["wait_s"] = round(m.get("wait_s", 0.0) + float(wait_s), 2)
            m["wait_max"] = round(max(m.get("wait_max", 0.0), float(wait_s)), 2)
            if cold:
                m["cold"] = m.get("cold", 0) + 1
                m["cold_wait_s"] = round(m.get("cold_wait_s", 0.0) + float(wait_s), 2)
        m["est"] += 1 if est else 0


def record_generate_content(resp, model: str | None):
    """Gemini text / audio-understanding answer (response.usage_metadata)."""
    u = getattr(resp, "usage_metadata", None)
    if u is None:
        return
    audio_in = 0
    for d in getattr(u, "prompt_tokens_details", None) or []:
        if str(getattr(d, "modality", "")).upper().endswith("AUDIO"):
            audio_in += int(getattr(d, "token_count", 0) or 0)
    prompt = int(getattr(u, "prompt_token_count", 0) or 0) + int(getattr(u, "tool_use_prompt_token_count", 0) or 0)
    out = int(getattr(u, "candidates_token_count", 0) or 0) + int(getattr(u, "thoughts_token_count", 0) or 0)   # thinking is billed as output
    name = model or getattr(resp, "model_version", "") or "unknown"
    import user_keys
    if user_keys.current() is not None:   # paid with a Free user's own key: shown, but costs us nothing
        name = user_keys.PREFIX + name
    add(name, inp=max(prompt - audio_in, 0), audio_in=audio_in, out=out)


def record_interaction(interaction, model: str):
    """Gemini TTS answer (interaction.usage): text in, audio out."""
    u = getattr(interaction, "usage", None)
    if u is None:
        return
    text_in = sum(int(getattr(x, "tokens", 0) or 0) for x in (getattr(u, "input_tokens_by_modality", None) or []) if getattr(x, "modality", "") != "audio")
    audio_out = sum(int(getattr(x, "tokens", 0) or 0) for x in (getattr(u, "output_tokens_by_modality", None) or []) if getattr(x, "modality", "") == "audio")
    other_out = max(int(getattr(u, "total_output_tokens", 0) or 0) - audio_out, 0)
    add(model, inp=text_in or int(getattr(u, "total_input_tokens", 0) or 0), audio_out=audio_out, out=other_out)


def record_cloud_tts(model: str, text: str, audio_seconds: float):
    """Cloud Text-to-Speech has no token counts in its answer: estimate from the clip length (flagged)."""
    add(model, inp=len(text) / CHARS_PER_TOKEN, audio_out=audio_seconds * AUDIO_TOKENS_PER_SECOND, est=True)


def record_azure(model: str, chars: int):
    """Azure Neural TTS is billed per character of the spoken text."""
    add(model, chars=chars)


def record_claude(msg):
    u = getattr(msg, "usage", None)
    if u is None:
        return
    inp = int(getattr(u, "input_tokens", 0) or 0) + int(getattr(u, "cache_creation_input_tokens", 0) or 0) + int(getattr(u, "cache_read_input_tokens", 0) or 0)
    add(getattr(msg, "model", None) or "claude", inp=inp, out=int(getattr(u, "output_tokens", 0) or 0))


def snapshot(job_id: str) -> dict:
    with _lock:
        return {m: dict(v) for m, v in _acc.get(job_id, {}).items()}


def flush(job_id: str | None, force: bool = False):
    """Save the running totals into the job (throttled to once per 5 s unless forced). Never raises."""
    if not job_id:
        return
    now = time.monotonic()
    if not force and now - _flushed.get(job_id, 0) < 5:
        return
    snap = snapshot(job_id)
    if not snap:
        return
    _flushed[job_id] = now
    try:
        from db import add_usage
        add_usage(job_id, snap)
    except Exception as exc:
        print(f"[usage] could not save usage of {job_id}: {exc}", flush=True)


def forget(job_id: str):
    with _lock:
        _acc.pop(job_id, None)
    _flushed.pop(job_id, None)


# ---------- pricing ----------

def prices() -> dict:
    """DEFAULT_PRICES overlaid with the owner's edits (admin Settings)."""
    from admin import settings as S
    out = {k: dict(v) for k, v in DEFAULT_PRICES.items()}
    for model, p in (S.prices() or {}).items():
        out[model] = {k: float(v) for k, v in p.items() if v is not None}
    return out


def _price_for(model: str, table: dict) -> dict | None:
    if model.startswith("userkey/"):   # a Free user's own Gemini key paid for it (user_keys.py)
        return {"in": 0.0}
    if model in table:
        return table[model]
    if model.startswith("cloud/") and model[6:] in table:
        return table[model[6:]]
    return None


def cost_thb(usage: dict | None, table: dict | None = None, usd_thb: float | None = None) -> dict:
    """-> {"thb": float, "complete": bool, "unpriced": [models], "estimated": bool}. Unpriced models add nothing and clear `complete`."""
    from admin import settings as S
    table = table if table is not None else prices()
    rate = usd_thb if usd_thb is not None else S.usd_thb()
    usd, unpriced, est = 0.0, [], False
    for model, u in (usage or {}).items():
        p = _price_for(model, table)
        if not p:
            unpriced.append(model)
            continue
        i = p.get("in", 0.0)
        usd += (u.get("in", 0) * i + u.get("audio_in", 0) * p.get("audio_in", i)
                + u.get("out", 0) * p.get("out", 0.0) + u.get("audio_out", 0) * p.get("audio_out", p.get("out", 0.0))
                + u.get("chars", 0) * p.get("chars", 0.0) + u.get("gpu_s", 0) * p.get("gpu_s", 0.0)) / 1e6
        est = est or bool(u.get("est"))
    return {"thb": usd * rate, "complete": not unpriced, "unpriced": unpriced, "estimated": est}


# ---------- installing the hooks ----------

_installed = False


def install():
    """Idempotent: worker threads inherit the job id, and every Gemini text / Claude call is counted. Recording never breaks a call."""
    global _installed
    if _installed:
        return
    _installed = True
    orig_submit = ThreadPoolExecutor.submit

    def submit(self, fn, /, *args, **kwargs):
        ctx = contextvars.copy_context()
        return orig_submit(self, ctx.run, fn, *args, **kwargs)
    ThreadPoolExecutor.submit = submit

    try:
        from google.genai import models as gm
        orig = gm.Models.generate_content

        def generate_content(self, *args, **kwargs):
            resp = orig(self, *args, **kwargs)
            try:
                record_generate_content(resp, kwargs.get("model") or (args[0] if args else None))
            except Exception:
                pass
            return resp
        gm.Models.generate_content = generate_content
    except Exception as exc:
        print(f"[usage] Gemini hook not installed: {exc}", flush=True)
    try:
        from anthropic.resources.messages import Messages
        orig_c = Messages.create

        def create(self, *args, **kwargs):
            msg = orig_c(self, *args, **kwargs)
            try:
                record_claude(msg)
            except Exception:
                pass
            return msg
        Messages.create = create
    except Exception:
        pass   # anthropic not installed / not used
