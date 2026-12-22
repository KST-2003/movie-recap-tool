"""Gemini TEXT requests (transcribe + translate, speaker pass, casting, fit rewrites) with backup models.

Google sometimes answers one model with 503 "This model is currently experiencing high demand" for minutes (2026-12-02: three
videos failed at "Transcribing and translating" because every retry hit the same busy gemini-3.8-flash). Each model has its own
servers and its own quota, so when one is busy / out of quota / refuses, the request goes to the next model in GEMINI_TEXT_MODELS.

Rules (per request):
- each model gets TRIES_PER_MODEL tries for a temporary error (busy, 429, 5xx, timeout, empty answer), then the next model;
- a model that is busy is skipped by OTHER requests for BUSY_COOLDOWN seconds (the parallel chunks of a film move on at once),
  also by a request already retrying it, as long as some other model is not cooling;
- a daily quota error or "model not found / not allowed" puts the model aside for longer (QUOTA_COOLDOWN / BAD_COOLDOWN);
- a model that refuses thinking_budget=0 (Pro models think always) is asked again without that setting;
- when every model failed, wait and go round again, ROUNDS times in all (waits 15 s, 30 s, ...);
- a request whose every answer was EMPTY raises EmptyAnswer (the caller may split the audio), anything else RuntimeError.
"""
import os
import threading
import time

# Real 30 s sample, 2026-12-02: 3.8 / 3.7 / 3.6 / 3.5 Flash were ALL busy (503) at the same time, 3.1 Flash-Lite and 3.1 Pro answered.
# gemini-2.5-flash is closed to our key (404 "no longer available to new users"). Pro is last: slow (149 s for 30 s) and dearer.
# Burmese on that sample: 3.1 Pro closest to the approved human text, 3.1 Flash-Lite very close and fast (11 s), 3.5 Flash-Lite weaker
# (a Thai letter leaked into one line, stiffer words): last.
# 2026-12-03 (owner): 3.1 Flash-Lite is now FIRST to cut cost (8.4-min recap: 0.09 THB per video minute of text vs about half of
# all cost with 3.8 Flash on the live server); 3.8 Flash and the other Flash models are its backups.
DEFAULT_MODELS = ("gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,"
                  "gemini-3.1-pro-preview,gemini-3.5-flash-lite")
TRIES_PER_MODEL = int(os.getenv("GEMINI_TEXT_TRIES_PER_MODEL", "2"))
ROUNDS = int(os.getenv("GEMINI_TEXT_ROUNDS", "3"))
BUSY_COOLDOWN = float(os.getenv("GEMINI_TEXT_BUSY_COOLDOWN", "60"))
QUOTA_COOLDOWN = float(os.getenv("GEMINI_TEXT_QUOTA_COOLDOWN", "3600"))
BAD_COOLDOWN = float(os.getenv("GEMINI_TEXT_BAD_COOLDOWN", "3600"))

_lock = threading.Lock()
_cool: dict[str, float] = {}   # model -> monotonic time until which other requests skip it
_sleep = time.sleep            # replaced in tests


class BadMedia(RuntimeError):
    """Google cannot read the uploaded audio ("file or media data is empty, corrupted, or malformed"): the same for every model,
    so it is raised at once instead of going through the models and rounds (each try costs a request; on a Free user's own key
    that used up the key's day, 2026-12-21)."""


class EmptyAnswer(RuntimeError):
    """Every model that answered gave an empty (blocked / cut off) answer."""


def models() -> list[str]:
    """The order to try. GEMINI_TEXT_MODELS wins; else GEMINI_DUB_MODEL (old setting) first, then the default backups."""
    raw = os.getenv("GEMINI_TEXT_MODELS")
    if not raw:
        first = os.getenv("GEMINI_DUB_MODEL") or DEFAULT_MODELS.split(",")[0]
        raw = ",".join([first] + [m for m in DEFAULT_MODELS.split(",") if m != first])
    out = []
    for m in (x.strip() for x in raw.split(",")):
        if m and m not in out:
            out.append(m)
    return out


def primary() -> str:
    return models()[0]


def kind(exc: Exception) -> str:
    """'media' (the input itself is unreadable: no retry) | 'empty' | 'busy' (try again / next model) | 'quota' (daily limit) | 'thinking' | 'bad' (model unusable) |
    'other' (API refusal: next model) | 'fatal'."""
    if isinstance(exc, ValueError):
        return "empty"
    err = str(exc).lower()
    if "unable to process input" in err or "corrupted, or malformed" in err:
        return "media"
    if "per day" in err or "perday" in err or "per_day" in err:
        return "quota"
    if "thinking" in err and ("budget" in err or "only works in thinking" in err or "not supported" in err):
        return "thinking"
    if any(k in err for k in ("404", "not_found", "not found", "is not supported for", "permission_denied", "403")):
        return "bad"
    if any(k in err for k in ("429", "500", "502", "503", "504", "resource_exhausted", "unavailable", "overloaded",
                              "high demand", "internal", "deadline", "timeout", "timed out", "too_many_requests",
                              "disconnected", "connection", "reset by peer", "eof")):
        return "busy"
    if type(exc).__module__.startswith("google"):   # another API refusal (e.g. 400 for this model): the next model may take it
        return "other"
    return "fatal"   # our own bug (KeyError, TypeError...): every model would fail the same way


def _set_cool(model: str, seconds: float):
    import user_keys
    name = user_keys.cool_prefix() + model   # a Free user's own key cools down on its own: never blocks our key
    with _lock:
        _cool[name] = max(_cool.get(name, 0.0), time.monotonic() + seconds)


def _cooling(model: str) -> bool:
    import user_keys
    with _lock:
        return _cool.get(user_keys.cool_prefix() + model, 0.0) > time.monotonic()


def generate(call, *, label: str = "Gemini", order: list[str] | None = None, rounds: int | None = None,
             tries: int | None = None, empty_models: int = 2):
    """call(model, thinking: bool) -> result (raise ValueError for an empty / unusable answer).
    Returns (result, model_used). Empty answers usually mean the CONTENT was refused, which other models mostly refuse too:
    after `empty_models` models answered only empty, EmptyAnswer is raised at once (the caller can split the audio)."""
    import user_keys
    own_key = user_keys.current() is not None
    order = list(user_keys.MODELS) if own_key else (order or models())   # a Free user's key: free-tier models only
    rounds = rounds or ROUNDS
    tries = tries or TRIES_PER_MODEL
    no_thinking_cfg: set[str] = set()
    last: Exception | None = None
    only_empty = True
    empty_count = 0
    for rnd in range(rounds):
        live = [m for m in order if not _cooling(m)]
        if not live:   # everything is cooling: try all anyway (a cooldown is a hint, not a ban)
            live = list(order)
        tried_any = False
        for model in live:
            for attempt in range(tries + 1):   # +1: room for the one re-ask without thinking_config
                if attempt and _cooling(model) and any(not _cooling(m) for m in order if m != model):
                    # another request (a parallel part of the same film) already gave up on this busy model: move on now
                    # instead of spending our own retries on it (2026-12-11: 12 parts each waited ~2 min on a busy model).
                    # When EVERY model is cooling we keep retrying as before, so an outage does not fail videos sooner.
                    print(f"  {label}: {model} given up by another request; next model", flush=True)
                    break
                tried_any = True
                try:
                    if own_key:
                        user_keys.before_request()   # pace to the key's per-minute limit and count it for today
                    result = call(model, model not in no_thinking_cfg)
                    if model != order[0] or rnd or attempt:
                        print(f"  {label}: answered by {model} (round {rnd + 1}, try {attempt + 1})", flush=True)
                    return result, model
                except Exception as exc:
                    last = exc
                    k = kind(exc)
                    if own_key:
                        user_keys.on_error(k, exc, model)   # every model's day used up / the key is invalid: stop now (raises KeyFailed)
                    if k != "empty":
                        only_empty = False
                    short = str(exc).replace("\n", " ")[:140]
                    # Pro models think always; 3.5 Flash-Lite answers thinking_budget=0 with a bare "400 invalid argument"
                    if k in ("thinking", "other") and model not in no_thinking_cfg:
                        no_thinking_cfg.add(model)
                        continue
                    if k == "fatal":
                        raise RuntimeError(f"{label} failed: {exc}") from exc
                    if k == "media":
                        raise BadMedia(f"{label}: {short}") from exc
                    if k in ("quota", "bad", "thinking", "other"):
                        _set_cool(model, {"quota": QUOTA_COOLDOWN, "other": 120}.get(k, BAD_COOLDOWN))
                        print(f"  {label}: {model} unusable now ({k}: {short}); next model", flush=True)
                        break
                    slow = any(w in str(exc).lower() for w in ("deadline", "timeout", "timed out", "504"))
                    if attempt >= tries - 1 or slow:   # a timeout already cost up to 3 min: never wait for a second one
                        if k == "empty":
                            empty_count += 1
                            if only_empty and empty_count >= empty_models:
                                raise EmptyAnswer(f"{label}: empty answer from {empty_count} models ({exc})") from exc
                        if k == "busy":
                            _set_cool(model, BUSY_COOLDOWN)
                        print(f"  {label}: {model} failed {tries}x ({k}: {short}); next model", flush=True)
                        break
                    wait = 2 if k == "empty" else 3 * (attempt + 1)
                    print(f"  {label}: {model} {k} ({short}); retry in {wait}s", flush=True)
                    _sleep(wait)
        if rnd < rounds - 1:
            wait = 15 * (rnd + 1)
            print(f"  {label}: every model failed (round {rnd + 1}/{rounds}); waiting {wait}s", flush=True)
            _sleep(wait)
        if not tried_any:
            break
    if only_empty and last is not None:
        raise EmptyAnswer(f"{label}: empty answer from every model ({last})")
    raise RuntimeError(f"{label} failed on every model ({', '.join(order)}): {last}")


def thinking_off(types, enabled: bool) -> dict:
    """Config kwargs for 'no hidden reasoning' (much faster), left out when the model refuses it."""
    budget = int(os.getenv("GEMINI_THINKING_BUDGET", "0"))
    return {"thinking_config": types.ThinkingConfig(thinking_budget=budget)} if enabled else {}
