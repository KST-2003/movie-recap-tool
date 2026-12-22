"""Admin API for the Nara pronunciation dictionary (pronounce.py): review Gemini's suggestions by ear, add words by hand."""
import hashlib
import re
import os
import threading

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

import pronounce
from admin.routes import _audit, _iso, require_admin
from db import Pronunciation, Session, User, utcnow

router = APIRouter(prefix="/api/admin/pronunciations", dependencies=[Depends(require_admin)])
CLIP_DIR = lambda: os.path.join(os.getenv("DATA_DIR", "data"), "pronounce_clips")   # noqa: E731
DEFAULT_VOICE = os.getenv("PRONOUNCE_VOICE", "nara:thazin")
_render_lock = threading.Lock()


def _view(r: Pronunciation) -> dict:
    return {"id": r.id, "word": r.word, "said": r.said, "nara": r.nara, "verdict": r.verdict, "senses": r.senses or [],
            "phrase": r.phrase or r.word, "uses": r.uses or 0, "source": r.source, "note": r.note,
            "created_at": _iso(r.created_at), "decided_at": _iso(r.decided_at), "decided_by": r.decided_by}


@router.get("")
def list_words(verdict: str = "pending", q: str = "", page: int = 1, per_page: int = 30):
    if verdict not in pronounce.VERDICTS:
        raise HTTPException(status_code=400, detail="Unknown verdict.")
    page, per_page = max(page, 1), min(max(per_page, 1), 100)
    with Session() as s:
        query = select(Pronunciation).where(Pronunciation.verdict == verdict)
        if q.strip():
            query = query.where(Pronunciation.word.contains(q.strip()))
        total = s.execute(select(func.count()).select_from(query.subquery())).scalar_one()
        order = (Pronunciation.uses.desc(), Pronunciation.id) if verdict == "pending" else (Pronunciation.decided_at.desc(), Pronunciation.id)
        rows = s.execute(query.order_by(*order).offset((page - 1) * per_page).limit(per_page)).scalars().all()
    return {"items": [_view(r) for r in rows], "total": total, "page": page, "per_page": per_page, "counts": pronounce.counts(),
            "scan": pronounce.status(), "voice": DEFAULT_VOICE}


class Decision(BaseModel):
    verdict: str
    said: str | None = Field(None, max_length=400)   # "both wrong" -> the version the owner picked (approved with it)


@router.post("/{pid}/decide")
def decide(pid: int, body: Decision, admin: User = Depends(require_admin)):
    if body.verdict not in ("pending", "approved", "rejected", "either", "voice_issue"):
        raise HTTPException(status_code=400, detail="Unknown verdict.")
    if body.said is not None and not pronounce.valid(body.said):
        raise HTTPException(status_code=400, detail="That reading is not in the voice's sound codes.")
    with Session() as s:
        row = s.get(Pronunciation, pid)
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown word.")
        if row.verdict == "context":
            raise HTTPException(status_code=400, detail="This word depends on meaning; it is set in the pronunciation file.")
        before = {"verdict": row.verdict, "said": row.said}
        if body.said:
            row.said = body.said
        row.verdict = body.verdict
        row.decided_at, row.decided_by = (None, None) if body.verdict == "pending" else (utcnow(), admin.email)
        _audit(s, admin, "pronunciation.decide", "pronunciation", row.id, row.word, {"from": before, "to": {"verdict": row.verdict, "said": row.said}})
        s.commit()
        out = _view(row)
    pronounce.refresh()
    return out


class NewWord(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    said: str = Field(..., max_length=400)
    phrase: str = Field("", max_length=300)


@router.post("")
def add_word(body: NewWord, admin: User = Depends(require_admin)):
    word = body.word.strip()
    if not pronounce.valid(body.said):
        raise HTTPException(status_code=400, detail="That reading is not in the voice's sound codes.")
    with Session() as s:
        row = s.execute(select(Pronunciation).where(Pronunciation.word == word)).scalar_one_or_none()
        if row is not None and row.verdict == "context":
            raise HTTPException(status_code=400, detail="This word depends on meaning; it is set in the pronunciation file.")
        if row is None:
            row = Pronunciation(word=word, nara=pronounce.nara_reading(word), source="owner", uses=0, created_at=utcnow())
            s.add(row)
        row.said, row.verdict, row.phrase = body.said, "approved", (body.phrase.strip() or row.phrase or word)
        row.decided_at, row.decided_by = utcnow(), admin.email
        s.flush()
        _audit(s, admin, "pronunciation.add", "pronunciation", row.id, word, {"said": body.said})
        s.commit()
        out = _view(row)
    pronounce.refresh()
    return out


class SoundsLike(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    # How it is SAID: a Burmese respelling (ပကန်), or a teacher's instruction in any language, which may name a phrase
    # ("in ပုလင်းခေါင်း the ခေါင်း is said ဂေါင်း"). Owner, 2026-12-22: some words can only be taught with an instruction.
    sounds_like: str = Field(..., min_length=1, max_length=500)
    phrase: str = Field("", max_length=300)   # the card's phrase: Gemini may teach a piece of it instead of the word alone


_MYANMAR = re.compile(r"^[\u1000-\u109F\uAA60-\uAA7F\uA9E0-\uA9FF]+$")
NOTATION = ("syllables separated by spaces; inside a syllable parts joined by '-'; tones ˥ high, ˧ low, ˀ creaky; checked syllables end "
            "in ʔ without tone; a weak syllable is consonant-ə without tone. Examples: ကလေး: k-ə l-e-˥ ; ထမင်း: tʰ-ə m-ɪɴ-˥ ; "
            "ပန်းကန်: p-ə g-aɴ-˧ ; ပုလင်းခေါင်း: p-ə l-ɪɴ-˥ g-aʊɴ-˥")


SAME_AS_NOW = "That is how the voice says it now. If that is right, press “Nara now is right”."


def _syllables(reading: str) -> int:
    return len((reading or "").split())


def _lengths(text: str) -> set[int]:
    """Syllable counts a reading of `text` may have: Nara's, and the count of the written word (Nara itself sometimes drops one:
    ခရင်မ် "cream" came out as one syllable kʰ-a-ˀ, so every right 2-syllable answer was thrown away, 2026-12-22)."""
    import duration_model
    a, b = _syllables(pronounce.nara_reading(text)), duration_model.syllables(text)
    return set(range(max(1, min(a, b)), max(a, b) + 1))


@router.post("/versions")
def versions(body: SoundsLike):
    """Up to 4 readings to listen to. Each covers `for`: the word itself, or a longer piece of the phrase when the teacher says the sound
    depends on the words around it (saved as its own entry: Nara's list matches the longest piece, so only that phrase changes)."""
    word, like, phrase = body.word.strip(), body.sounds_like.strip(), (body.phrase or "").strip()
    out: list[dict] = []
    same: list[str] = []
    wk, pk = pronounce.key(word), pronounce.key(phrase)

    def add(target, said, how):
        target = (target or word).strip()
        tk = pronounce.key(target)
        if not tk or not (tk == wk or (pk and tk in pk) or wk in tk):   # only the word, or a piece of the phrase / around the word
            return
        if not said or not pronounce.valid(said) or _syllables(said) not in _lengths(target):
            return   # broken codes, or a reading of something longer / shorter than `for`
        if said == pronounce.nara_reading(target):
            same.append(target)   # the teacher describes what Nara already says (ရှည် -> "shay", 2026-12-22)
            return
        if any(o["said"] == said and o["for"] == target for o in out):
            return   # a repeat
        out.append({"for": target, "said": said, "how": how})

    if _MYANMAR.match(like):   # a plain respelling: Nara's own rules read it too
        add(word, pronounce.nara_reading(like), "Nara reading the spelling you typed")
    note = ""
    prompt = (
        "You help a Burmese speaker teach a text-to-speech voice how to SAY Burmese. The voice reads Burmese with rules; a list of "
        "exceptions maps written text to a reading.\n"
        f'Word being taught: "{word}" (the voice now says: {pronounce.nara_reading(word)})\n'
        + (f'Phrase it was heard in: "{phrase}" (the voice now says: {pronounce.nara_reading(phrase)})\n' if phrase else "")
        + f'The teacher wrote (a Burmese respelling, the sound in English letters such as "kream" for cream, or an instruction in any '
        f'language):\n"""{like}"""\n\n'
        "Burmese has no consonant clusters: an English sound like \"kr\" is said as two Burmese syllables (a weak one first). The "
        "voice may currently drop or misread syllables; follow the teacher and the written word, not the voice.\n"
        "Give up to 3 readings that follow the teacher. Each reading covers \"for\": the word itself when its sound is the same "
        "everywhere, or, when the teacher says the sound depends on the words around it, the exact piece of the phrase (copied "
        "letter for letter, containing the word) that the reading covers. Readings have one syllable per spoken Burmese syllable of \"for\".\n"
        f"Reading notation: {NOTATION}\n"
        "The voice can only change WHICH sounds it says. It cannot change loudness, stress, speed or emotion: when the teacher asks for "
        "that, give the closest change of sounds if one exists (e.g. a tone) and explain in \"note\" (one short sentence in the "
        "teacher's language) what cannot be done. Otherwise note is empty.\n"
        'Answer JSON only: {"note": "", "versions": [{"for": "...", "reading": "..."}]}')
    try:
        ans = pronounce._ask(prompt, label="pronunciation versions")
        if isinstance(ans, list):   # an old-style answer: readings of the word
            ans = {"versions": [{"for": word, "reading": r} for r in ans]}
        note = str(ans.get("note") or "").strip()[:300]
        for v in (ans.get("versions") or [])[:8]:
            if isinstance(v, dict) and sum(o["how"] == "Gemini" for o in out) < 3:   # the first 3 usable ones
                add(str(v.get("for") or word), str(v.get("reading") or "").strip(), "Gemini")
    except Exception as exc:   # noqa: BLE001
        print(f"[pronounce] versions: {str(exc)[:120]}", flush=True)
    if not out and word in same:
        raise HTTPException(status_code=400, detail=SAME_AS_NOW)
    if not out:
        raise HTTPException(status_code=400, detail=(note or "Could not make a reading from that. Try writing it differently."))
    return {"word": word, "nara": pronounce.nara_reading(word), "versions": out, "note": note}


@router.post("/scan")
def scan(admin: User = Depends(require_admin)):
    if pronounce.status()["running"]:
        return {"started": False}
    threading.Thread(target=pronounce.scan_now, daemon=True).start()
    return {"started": True}


@router.get("/clip")
def clip(phrase: str, word: str = "", said: str = "", voice: str = ""):
    """A short WAV of `phrase` in a Nara voice. said given: `word` is read that way; said empty: Nara's own reading of `word`
    (the owner's other approved words still apply, so only this word differs between the two clips)."""
    import nara_tts
    from nara_frontend.nara_frontend import LEX
    phrase, word, voice = phrase.strip()[:300], word.strip()[:120], (voice or DEFAULT_VOICE)
    if not phrase:
        raise HTTPException(status_code=400, detail="Nothing to say.")
    if said and not pronounce.valid(said):
        raise HTTPException(status_code=400, detail="That reading is not in the voice's sound codes.")
    if not nara_tts.is_nara_voice(voice) or not nara_tts.enabled() or nara_tts.voice_id(voice) not in nara_tts.available():
        raise HTTPException(status_code=503, detail="The Nara voice is not installed on this server.")
    extra = dict(pronounce._load()["approved"])
    if word:
        extra.pop(pronounce.key(word), None)
        if said:
            extra[pronounce.key(word)] = said
    pk = pronounce.key(phrase)
    used = sorted((k, v) for k, v in extra.items() if k in pk)
    name = hashlib.sha1(repr((phrase, voice, used)).encode()).hexdigest()[:24] + ".wav"
    path = os.path.join(CLIP_DIR(), name)
    if not os.path.exists(path):
        os.makedirs(CLIP_DIR(), exist_ok=True)
        with _render_lock:   # admin clips one at a time: they share the CPU with videos
            samples, _ = nara_tts.render(phrase, voice, lexicon={**LEX, **extra})
            tmp = path + ".tmp"
            nara_tts.write_wav(tmp, samples)
            os.replace(tmp, path)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})
