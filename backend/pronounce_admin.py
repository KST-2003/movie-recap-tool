"""Admin API for the Nara pronunciation dictionary (pronounce.py): review Gemini's suggestions by ear, add words by hand."""
import hashlib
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
    sounds_like: str = Field(..., min_length=1, max_length=120)   # Burmese spelling of how it is SAID, e.g. ပကန်


@router.post("/versions")
def versions(body: SoundsLike):
    """Up to 4 readings to listen to: the respelling read by Nara's rules, and Gemini's conversions of the respelling."""
    word, like = body.word.strip(), body.sounds_like.strip()
    out: list[dict] = []

    def add(said, how):
        if said and pronounce.valid(said) and all(o["said"] != said for o in out):
            out.append({"said": said, "how": how})
    add(pronounce.nara_reading(like), "Nara reading the spelling you typed")
    prompt = (f'The Burmese word "{word}" is SAID like "{like}" (written the way it sounds). Give up to 3 likely readings of it in this '
              "notation: syllables separated by spaces; inside a syllable parts joined by '-'; tones ˥ high, ˧ low, ˀ creaky; checked "
              "syllables end in ʔ without tone; a weak syllable is consonant-ə without tone. Examples: ကလေး: k-ə l-e-˥ ; ထမင်း: tʰ-ə m-ɪɴ-˥ ;"
              f' ပန်းကန်: p-ə g-aɴ-˧ ; {word} as written: {pronounce.nara_reading(word)}\nAnswer JSON only: ["reading", ...]')
    try:
        for said in pronounce._ask(prompt, label="pronunciation versions")[:3]:
            add(str(said).strip(), "Gemini")
    except Exception as exc:   # noqa: BLE001
        print(f"[pronounce] versions: {str(exc)[:120]}", flush=True)
    if not out:
        raise HTTPException(status_code=400, detail="Could not make a reading from that spelling. Try writing it differently.")
    return {"word": word, "nara": pronounce.nara_reading(word), "versions": out}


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
