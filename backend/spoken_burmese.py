"""Written Burmese -> how it is SAID, for every voice engine (owner, 2026-12-12).

Subtitles keep the correct spelling; only the text handed to the voice changes (တစ်ယောက် -> တယောက်, ကျွန်တော် -> ကျနော်, အစ်မ -> အမ ...).
The table is pronunciation/burmese_written_to_spoken_pairs.jsonl, edited by the owner: one JSON object per line
  {"type": "word" | "sentence", "category": ..., "written": ..., "spoken": ..., "confidence": ..., "where": "anywhere" | "word_end" | "sentence_end"}
- type "word" rows are the rules, but a row is APPLIED only with "ok": true = the owner listened to it (2026-12-12: Nara already says most
  written forms right; the respelled "after" clips were all wrong). Rows without "ok" are kept as ideas. "sentence" rows are examples,
  checked by test_spoken_burmese.py against the whole table as if every row were approved (they are never applied).
- a "no_change" row (written == spoken) PROTECTS a longer word from a shorter rule: the longest match wins (နှစ်ပတ်လည် stays).
- "where" (optional): word_end = only before a space / punctuation / the end; sentence_end = only before ။ ! ? or the end.
  Use it for short particles that also occur inside other words (သည် in သူသည်, မည် in အမည်).
A rule never matches part of a syllable: it must start where a syllable starts and end where one ends (တွင် does not hit အတွင်း).
Done in code, not in the AI prompt: 0 tokens, ~1 ms a line, the same every time. The file is re-read when it changes (no restart).
"""
import json
import os
import re
import threading
import time

PATH = os.getenv("SPOKEN_BURMESE_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "pronunciation", "burmese_written_to_spoken_pairs.jsonl"))
ENABLED = os.getenv("SPOKEN_BURMESE", "1") != "0"

# Characters that continue a syllable (vowel signs, medials, asat, tone marks, virama / stacking): a rule may not end right before
# one, or start right after a virama.
_DEP = "ါ-ှၖ-ၙၞ-ၠၢ-ၤၧ-ၭၱ-ၴႂ-ႍႏႚ-ႝ"
_DEP_RE = re.compile(f"[{_DEP}]")
_WORD_END = re.compile(r"(?=$|[\s၊။.,!?;:\"'()\[\]-])")
_SENT_END = re.compile(r"(?=\s*($|[။!?.]))")

_lock = threading.Lock()
_state = {"mtime": None, "checked": 0.0, "rules": {}, "regex": None, "sentences": [], "all": None}


def load(path: str = PATH) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                rows.append(json.loads(line))
            except ValueError as e:
                print(f"[spoken_burmese] line {n} skipped: {e}")
    return rows


def _build(rows: list[dict], approved_only: bool = True):
    rules, sentences = {}, []
    for r in rows:
        w, s = (r.get("written") or "").strip(), (r.get("spoken") or "").strip()
        if not w or not s:
            continue
        if r.get("type") == "sentence":
            sentences.append((w, s))
            continue
        if approved_only and w != s and r.get("ok") is not True:
            continue   # not listened to yet: kept in the file, not applied (no_change rows always apply: they only protect)
        rules[w] = (s, r.get("where") or "anywhere")
    words = sorted(rules, key=len, reverse=True)   # longest first: a longer entry (incl. a no_change one) wins
    regex = re.compile("|".join(f"(?<!္){re.escape(w)}(?![{_DEP}])" for w in words)) if words else None
    return rules, regex, sentences


def _table():
    now = time.time()
    st = _state
    if st["regex"] is not None and now - st["checked"] < 5:
        return st
    with _lock:
        st["checked"] = now
        try:
            mtime = os.path.getmtime(PATH)
        except OSError:
            return st   # no file: nothing to change (keep the last table if there was one)
        if mtime != st["mtime"]:
            try:
                rows = load(PATH)
                st["rules"], st["regex"], st["sentences"] = _build(rows)
                st["all"] = _build(rows, approved_only=False)[:2]
                st["mtime"] = mtime
            except Exception as e:   # a broken file must never stop a voice
                print(f"[spoken_burmese] could not read {PATH}: {e}")
    return st


def spoken(text: str, every_row: bool = False) -> str:
    """The text a voice engine should read. Safe on any text (English director's notes pass through unchanged).
    every_row=True applies the unapproved rows too (only for checking the file's examples)."""
    if not ENABLED or not text:
        return text
    st = _table()
    rules, regex = st["all"] if every_row and st["all"] else (st["rules"], st["regex"])
    if regex is None:
        return text

    def sub(m):
        said, where = rules[m.group(0)]
        end = m.end()
        if where == "word_end" and not _WORD_END.match(text, end):
            return m.group(0)
        if where == "sentence_end" and not _SENT_END.match(text, end):
            return m.group(0)
        return said
    return regex.sub(sub, text)


def examples() -> list[tuple[str, str]]:
    """The file's sentence examples (written, expected spoken), for the test."""
    return list(_table()["sentences"])
