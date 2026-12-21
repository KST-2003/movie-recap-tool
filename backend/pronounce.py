"""Pronunciation dictionary for the Nara voice: Gemini suggests, the owner decides by ear (owner, 2026-12-22).

Why: Nara (our CPU voice) turns Burmese SPELLING into sounds with fixed rules and an 85-word exception list, so words that are not
said as written come out wrong (ပန်းကန် "pan-gan" instead of ပကန်, ပလတ်စတစ်ပုံး as "ပလတ်စ + one bucket"). Gemini knows how
Burmese is said, but its guesses were right only ~6 of 10 audible times in the owner's tests, so NOTHING Gemini says reaches a
video until the owner approves it in the admin "Pronunciation" page.

Table `pronunciations` (db.Pronunciation), one row per word, verdict:
- pending      Gemini's suggestion, waiting for the owner (never used by the voice);
- approved     the reading in `said` is used by every Nara line (videos, Text to Audio, Story recap) from the next line on;
- rejected     Gemini's reading was wrong: Nara keeps its own; the word is not suggested again;
- either       the owner hears no difference: nothing changes, not suggested again;
- voice_issue  the sound codes are right but the Nara VOICE says it wrong (e.g. a low tone heard high): needs other work;
- context      said differently by MEANING (ကျွန်မ "I" = ကျမ vs "slave" = ကျွန် မ): `senses` lists the readings, the first is the
               default; a video asks Gemini once which sense each such line means (resolve_senses), on the video's own key.
The owner's verdicts from the listening tests are in pronunciation/nara_reviewed.jsonl: rows missing from the table are added at
start-up (`seed`); the table (admin decisions) wins after that.

Daily scan (scan_loop, PRONOUNCE_SCAN_HOURS): new Nara videos' scripts -> Gemini (OUR key, never a user's), max
PRONOUNCE_SCAN_LINES lines -> new suspects as `pending`, ranked by how often videos use them. Changes the owner cannot hear are
dropped (tone only, voicing only, အ / မ weakened to ə).
"""
import hashlib
import json
import os
import random
import re
import threading
import time
from collections import OrderedDict

from sqlalchemy import func, select

ENABLED = os.getenv("PRONOUNCE", "1") != "0"
SEED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pronunciation", "nara_reviewed.jsonl")
SCAN_HOURS = float(os.getenv("PRONOUNCE_SCAN_HOURS", "24"))
SCAN_LINES = int(os.getenv("PRONOUNCE_SCAN_LINES", "300"))
SCAN_BATCH = 25
REFRESH_SECONDS = 10
VERDICTS = ("pending", "approved", "rejected", "either", "context", "voice_issue")
STATE_FILE = lambda: os.path.join(os.getenv("DATA_DIR", "data"), "pronounce_state.json")   # noqa: E731

_lock = threading.Lock()
_cache = {"at": 0.0, "approved": {}, "context": {}, "version": 0}
_senses: "OrderedDict[str, dict]" = OrderedDict()   # line text -> {word: reading} chosen for that line (context words)
_SENSES_MAX = 5000
_scan = {"running": False}


# ---------- sound-code helpers ----------

def key(word: str) -> str:
    """A word as Nara's converter compares it (same as nara_frontend.g2p_my.load_lexicon)."""
    from nara_frontend.g2p_my import normalize
    return normalize(word).replace("ော်", "\ue001").replace("ေါ်", "\ue001")


def valid(reading: str) -> bool:
    """Every syllable must be in Nara's notation (else the voice would drop it)."""
    from nara_frontend.char_map import syl_to_chars
    parts = (reading or "").split()
    if not parts or len(reading) > 400:
        return False
    try:
        for p in parts:
            syl_to_chars(p)
        return True
    except Exception:
        return False


def nara_reading(word: str, lexicon: dict | None = None) -> str:
    """What Nara says for a word with its own rules + list (or the given lexicon)."""
    from nara_frontend.g2p_my import g2p
    from nara_frontend.nara_frontend import LEX, MINED
    return g2p(word, LEX if lexicon is None else lexicon, MINED)[0]


_VOICE = str.maketrans({"b": "p", "d": "t", "g": "k", "z": "s", "ð": "θ"})


def _core(reading: str) -> list[str]:
    out = []
    for syl in reading.split():
        # voicing also turns an aspirated sound voiced (ဖ -> ဗ in ဖေဖေ), so aspiration is dropped too: a change of ONLY aspiration
        # is then not shown for review either (rare; the owner can still add such a word by hand)
        syl = re.sub(r"-[˥˧ˀ]$", "", syl).replace("dʑ", "tɕ").replace("ʰ", "").translate(_VOICE)
        out.append(syl)
    return out


def audible(nara: str, said: str) -> bool:
    """False for changes the owner hears no difference in (2026-12-22 word test): tone only, voicing only (p->b, pʰ->b, s->z ...),
    and a weakened အ / မ (ʔ-a -> ʔ-ə, m-a -> m-ə)."""
    a, b = _core(nara), _core(said)
    if len(a) != len(b):
        return True
    for x, y in zip(a, b):
        if x == y:
            continue
        if {x, y} in ({"ʔ-a", "ʔ-ə"}, {"m-a", "m-ə"}):
            continue
        return True
    return False


# ---------- the word list the voice uses ----------

def _load():
    """approved {key: reading} + context {word: senses} from the table, re-read every REFRESH_SECONDS (or after a decision)."""
    now = time.time()
    if now - _cache["at"] < REFRESH_SECONDS:
        return _cache
    with _lock:
        if now - _cache["at"] < REFRESH_SECONDS:
            return _cache
        try:
            from db import Pronunciation, Session
            with Session() as s:
                rows = s.execute(select(Pronunciation.word, Pronunciation.said, Pronunciation.verdict, Pronunciation.senses)
                                 .where(Pronunciation.verdict.in_(("approved", "context")))).all()
            approved = {key(w): said for w, said, v, _ in rows if v == "approved" and said and valid(said)}
            context = {w: [x for x in (sn or []) if valid(x.get("said", ""))] for w, _, v, sn in rows if v == "context"}
            _cache.update(approved=approved, context={w: sn for w, sn in context.items() if sn}, at=now, version=_cache["version"] + 1)
        except Exception as exc:   # a broken table must never stop a voice
            print(f"[pronounce] could not read the word list: {exc}", flush=True)
            _cache["at"] = now
    return _cache


def refresh():
    _cache["at"] = 0.0


def lexicon_for(text: str) -> dict | None:
    """The full lexicon Nara reads THIS line with: its own list + approved words + the sense chosen for this line of every
    context word in it (default = the first sense). None when nothing is added (Nara's own list)."""
    if not ENABLED:
        return None
    from nara_frontend.nara_frontend import LEX
    c = _load()
    extra = dict(c["approved"])
    chosen = _senses.get(text) or {}
    for word, senses in c["context"].items():
        if word in (text or ""):
            extra[key(word)] = chosen.get(word) or senses[0]["said"]
    if not extra:
        return None
    return {**LEX, **extra}


def clip_tag(text: str) -> str:
    """Part of a Nara clip's cache name: the dictionary readings that touch THIS line (approved words + the context word's sense).
    A newly approved word changes it, so an editor re-render voices that line again instead of reusing the old saved clip; lines
    without such words keep their old name (cache still hit)."""
    lex = lexicon_for(text)
    if not lex:
        return ""
    from nara_frontend.nara_frontend import LEX
    k = key(text or "")
    used = sorted((w, v) for w, v in lex.items() if w in k and LEX.get(w) != v)
    if not used:
        return ""
    return "|pr:" + hashlib.sha1(repr(used).encode()).hexdigest()[:12]


# ---------- context words: which sense does each line mean ----------

def resolve_senses(texts: list[str]):
    """One Gemini request (the video's own key / ours, like any text step) for the lines that contain a context word and were not
    resolved yet. Any failure = the default sense (nothing breaks). Rewritten lines (fit step) are resolved when they are voiced."""
    if not ENABLED:
        return
    ctx = _load()["context"]
    todo = []
    for t in dict.fromkeys(texts or []):
        if not t or t in _senses:
            continue
        words = [w for w in ctx if w in t]
        if words:
            todo.append((t, words))
    if not todo:
        return
    lines = [{"id": i, "text": t, "words": {w: [s["meaning"] for s in ctx[w]] for w in ws}} for i, (t, ws) in enumerate(todo)]
    prompt = ("Each Burmese line below contains words whose pronunciation depends on their MEANING. For every listed word, pick the "
              "meaning it has in THIS line (0-based index into its list of meanings).\n"
              'Answer JSON only: [{"id": line id, "word": word, "sense": index}, ...]\n' +
              "\n".join(json.dumps(x, ensure_ascii=False) for x in lines))
    picks: dict[int, dict] = {}
    try:
        answer = _ask(prompt, label="pronunciation senses", ours=False)
        for a in answer if isinstance(answer, list) else []:
            i, w, k = a.get("id"), a.get("word"), a.get("sense")
            if isinstance(i, int) and 0 <= i < len(todo) and w in ctx and isinstance(k, int) and 0 <= k < len(ctx[w]):
                picks.setdefault(i, {})[w] = ctx[w][k]["said"]
    except Exception as exc:   # noqa: BLE001
        print(f"  pronunciation senses skipped ({str(exc)[:100]}); default readings", flush=True)
    with _lock:
        for i, (t, ws) in enumerate(todo):
            _senses[t] = {w: picks.get(i, {}).get(w) or ctx[w][0]["said"] for w in ws}
            _senses.move_to_end(t)
        while len(_senses) > _SENSES_MAX:
            _senses.popitem(last=False)
    if picks:
        print(f"  pronunciation senses chosen for {len(picks)} line(s)", flush=True)


# ---------- Gemini ----------

def scan_models() -> list[str]:
    import text_models
    first = os.getenv("PRONOUNCE_MODEL", "gemini-3.8-flash")   # tested 2026-12-22 (best of what we tried)
    return [first] + [m for m in text_models.models() if m != first]


def _ask(prompt: str, label: str, ours: bool = True):
    """JSON answer from Gemini through text_models (backup models, busy handling). ours=True: the scan / admin use OUR key even if
    the calling thread carries a user's key."""
    import text_models
    from gemini_tts import get_text_client
    from google.genai import types

    def call(model, thinking):
        resp = get_text_client().models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0))
        if not (resp.text or "").strip():
            raise ValueError("empty answer")
        return json.loads(resp.text)

    if ours:   # a fresh context has no user key (user_keys._ctx default None): our key, our model order
        import contextvars
        return contextvars.Context().run(lambda: text_models.generate(call, label=label, order=scan_models(), rounds=2)[0])
    return text_models.generate(call, label=label, rounds=1)[0]


def _shots() -> str:
    """Worked examples for Gemini: Nara's own exception list (made by its authors) + the owner's approved / rejected words."""
    from db import Pronunciation, Session
    from nara_frontend.g2p_my import LEX_PATH
    good, bad = [], []
    for line in LEX_PATH.read_text(encoding="utf-8").splitlines()[0::2]:
        if line and not line.startswith("#"):
            good.append(line.replace("\t", ": "))
    with Session() as s:
        for w, said, nara, v in s.execute(select(Pronunciation.word, Pronunciation.said, Pronunciation.nara, Pronunciation.verdict)
                                          .where(Pronunciation.verdict.in_(("approved", "rejected")))).all():
            if v == "approved":
                good.append(f"{w}: {said}")
            elif nara:
                bad.append(f"{w}: {nara}   (NOT {said})")
    out = "Examples of how words are said:\n" + "\n".join(good[:150])
    if bad:
        out += "\nThe engine already says these RIGHT; do not change them like this:\n" + "\n".join(bad[:80])
    return out


SCAN_PROMPT = """You are an expert in spoken Burmese (Myanmar). A text-to-speech engine reads Burmese from the SPELLING with simple
rules, so it misses how some words are really SAID: weakened syllables (ကလေး k-ə l-e-˥), voicing, irregular vowels (နည်း 'method' n-i-˥),
loanwords said the foreign way and never split into Burmese words (letters inside a loanword that look like 'တစ်' are not 'one').
For each line you get the text and the engine's reading per syllable. Return ONLY the words whose everyday spoken reading is clearly
different from the engine's; leave out every word the engine already says right, and leave out changes of tone only. A word must be
copied EXACTLY as it appears in the line (a whole word, never part of a syllable). Give its full reading in the engine's notation:
syllables separated by spaces; inside a syllable parts joined by '-'; tones ˥ high, ˧ low, ˀ creaky; checked syllables end in ʔ
without tone; a weak syllable is consonant-ə without tone. If a word is said differently depending on its meaning, leave it out.
{shots}
Answer JSON only: [{{"id": line id, "words": [{{"w": exact word, "said": reading}}, ...]}}, ...]
Lines:
{items}"""


def _syllable_reading(text: str, lexicon: dict) -> str:
    from nara_frontend.g2p_my import normalize, split_syllables
    out = []
    for syl in split_syllables(normalize(text)):
        if re.match(r"[\u1000-\u109f]", syl):
            out.append(f"{syl}={nara_reading(syl, lexicon)}")
    return " | ".join(out)


def _phrase(word: str, texts: list[str]) -> str:
    chunks = [c for t in texts for c in re.split(r"[\s၊။,!?]+", t) if word in c]
    return (min(chunks, key=len) if chunks else word)[:300]


def suggest(lines: list[str]) -> dict:
    """Ask Gemini about these lines; store new audible suggestions as pending; count uses. -> summary."""
    from db import Pronunciation, Session, utcnow
    from nara_frontend.nara_frontend import LEX
    lexicon = {**LEX, **_load()["approved"]}
    shots = _shots()
    found: dict[str, dict] = {}
    for i in range(0, len(lines), SCAN_BATCH):
        batch = lines[i:i + SCAN_BATCH]
        items = "\n".join(json.dumps({"id": k, "text": t, "engine": _syllable_reading(t, lexicon)}, ensure_ascii=False)
                          for k, t in enumerate(batch))
        try:
            answer = _ask(SCAN_PROMPT.format(shots=shots, items=items), label="pronunciation scan")
        except Exception as exc:   # noqa: BLE001
            print(f"[pronounce] scan batch failed: {str(exc)[:160]}", flush=True)
            continue
        for a in answer if isinstance(answer, list) else []:
            k = a.get("id")
            if not isinstance(k, int) or not 0 <= k < len(batch):
                continue
            for wd in a.get("words") or []:
                w, said = (wd.get("w") or "").strip(), (wd.get("said") or "").strip()
                if not w or len(w) > 120 or w not in batch[k] or not re.search(r"[\u1000-\u109f]", w) or not valid(said):
                    continue
                now = nara_reading(w, lexicon)
                if said == now or not audible(now, said):
                    continue
                found.setdefault(w, {"said": said, "nara": now})
    added = updated = 0
    with Session() as s:
        for w, f in found.items():
            uses = sum(t.count(w) for t in lines)
            row = s.execute(select(Pronunciation).where(Pronunciation.word == w)).scalar_one_or_none()
            if row is None:
                s.add(Pronunciation(word=w, said=f["said"], nara=f["nara"], verdict="pending", phrase=_phrase(w, lines), uses=uses,
                                    source="gemini", created_at=utcnow()))
                added += 1
            elif row.verdict == "pending":
                row.uses = (row.uses or 0) + uses
                updated += 1
        s.commit()
    return {"lines": len(lines), "suggested": len(found), "added": added, "updated": updated}


# ---------- daily scan ----------

def _state() -> dict:
    try:
        with open(STATE_FILE()) as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(st: dict):
    os.makedirs(os.path.dirname(STATE_FILE()) or ".", exist_ok=True)
    tmp = STATE_FILE() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE_FILE())


def new_lines(since: str | None, limit: int) -> tuple[list[str], str | None]:
    """Distinct script lines of finished Nara videos created after `since` (ISO); a random sample of at most `limit`."""
    from db import Job, Session
    q = select(Job.created_at, Job.data).where(Job.status == "done")
    if since:
        from datetime import datetime
        q = q.where(Job.created_at > datetime.fromisoformat(since))
    seen, newest = {}, since
    with Session() as s:
        for created, data in s.execute(q.order_by(Job.created_at)).all():
            res = (data or {}).get("result") or {}
            if not str((res.get("project") or {}).get("tts_model", "")).startswith("nara"):
                continue
            for item in res.get("timeline") or []:
                t = (item.get("text") or "").strip()
                if t and re.search(r"[\u1000-\u109f]", t):
                    seen[t] = 1
            newest = created.isoformat() if created else newest
    lines = list(seen)
    if len(lines) > limit:
        lines = random.Random(len(lines)).sample(lines, limit)
    return lines, newest


def scan_now(limit: int | None = None) -> dict:
    """One scan of the videos made since the last scan. Only one at a time."""
    with _lock:
        if _scan["running"]:
            return {"started": False, "reason": "A scan is already running."}
        _scan["running"] = True
    try:
        st = _state()
        lines, newest = new_lines(st.get("last_video"), limit or SCAN_LINES)
        summary = suggest(lines) if lines else {"lines": 0, "suggested": 0, "added": 0, "updated": 0}
        from db import utcnow
        st.update(last_scan=utcnow().isoformat(), last_video=newest, last_summary=summary)
        _save_state(st)
        print(f"[pronounce] scan: {summary}", flush=True)
        return {"started": True, **summary}
    finally:
        _scan["running"] = False


def scan_loop():
    """Daemon: a scan whenever the last one is older than SCAN_HOURS (checked hourly). PRONOUNCE_SCAN_HOURS=0 = off."""
    if SCAN_HOURS <= 0 or not ENABLED:
        return
    time.sleep(120)   # let the server start
    while True:
        try:
            last = _state().get("last_scan")
            from datetime import datetime
            from db import utcnow
            if not last or (utcnow() - datetime.fromisoformat(last)).total_seconds() >= SCAN_HOURS * 3600:
                scan_now()
        except Exception as exc:   # noqa: BLE001
            print(f"[pronounce] scan failed: {exc}", flush=True)
        time.sleep(3600)


def status() -> dict:
    st = _state()
    return {"last_scan": st.get("last_scan"), "last_summary": st.get("last_summary"), "running": _scan["running"],
            "scan_hours": SCAN_HOURS, "scan_lines": SCAN_LINES}


# ---------- seed from the owner's file ----------

def seed(path: str = SEED_FILE) -> int:
    """Add the file's words that the table does not have yet (the table, i.e. admin decisions, wins afterwards)."""
    from db import Pronunciation, Session, utcnow
    if not os.path.exists(path):
        return 0
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                try:
                    rows.append(json.loads(line))
                except ValueError as exc:
                    print(f"[pronounce] seed line skipped: {exc}", flush=True)
    added = 0
    with Session() as s:
        have = set(s.execute(select(Pronunciation.word)).scalars())
        for r in rows:
            w = (r.get("w") or "").strip()
            if not w or w in have or r.get("verdict") not in VERDICTS:
                continue
            s.add(Pronunciation(word=w, said=r.get("said"), nara=nara_reading(w), verdict=r["verdict"], senses=r.get("senses"),
                                phrase=r.get("phrase") or w, uses=0, source="seed", note=(r.get("note") or "")[:500],
                                created_at=utcnow(), decided_at=utcnow(), decided_by=r.get("by") or "owner"))
            have.add(w)
            added += 1
        s.commit()
    refresh()
    return added


def counts() -> dict:
    from db import Pronunciation, Session
    with Session() as s:
        got = dict(s.execute(select(Pronunciation.verdict, func.count()).group_by(Pronunciation.verdict)).all())
    return {v: got.get(v, 0) for v in VERDICTS}
