"""Heard-back check of Nara voice lines (OPTIONAL, VOICE_CHECK=1; off by default): does the clip say the words of the script?

A Burmese speech recogniser (freococo/myanmar_asr, Apache-2.0, 23.8M params, CPU) writes down each Nara clip as syllables; we compare them
with the script's syllables (edit distance) -> score = 1 - syllable error rate (0..1). The recogniser itself gets ~9-12% of syllables
wrong (its model card), so a single low score is a hint, not proof: v1 only SCORES (stored per line and per video, shown to the admin),
it never re-voices anything.

The recogniser runs in a separate helper process (voice_check_worker.py) started with VOICE_CHECK_PYTHON (a Python with torch +
torchaudio; the app's environment stays without torch) and VOICE_CHECK_MODEL_DIR (model.safetensors, model.py, transcribe.py,
vocab.json, cmvn.json; ~95 MB). One helper per app process, started on first use, one clip at a time (lines queue up while the voice
goes on: it runs alongside voicing, see Checker)."""
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor

LOW = float(os.getenv("VOICE_CHECK_LOW", "0.6"))   # a line below this is listed as "check by ear" (tolerant: the recogniser errs ~10%)
_CONS = range(0x1000, 0x1022)
_IND = range(0x1023, 0x1028)
VIRAMA, ASAT = "္", "်"


def enabled() -> bool:
    d = os.getenv("VOICE_CHECK_MODEL_DIR", "")
    return os.getenv("VOICE_CHECK", "0") == "1" and bool(d) and os.path.isfile(os.path.join(d, "model.safetensors")) \
        and os.path.isfile(os.path.join(d, "transcribe.py"))


def syllables(text: str) -> list[str]:
    """Burmese text -> syllables (a new syllable starts at a consonant / independent vowel that is not stacked after a virama and not
    killed by a following asat or virama). Punctuation, spaces, digits and Latin letters are dropped."""
    out: list[str] = []
    for i, c in enumerate(text):
        o = ord(c)
        if not (0x1000 <= o <= 0x109F) or c in "၊။" or 0x1040 <= o <= 0x1049:
            continue
        j = i + 1
        while j < len(text) and text[j] == "\u1037":   # dot below can come before the asat (ကြောင့်)
            j += 1
        starts = (o in _CONS or o in _IND) and (i == 0 or text[i - 1] != VIRAMA) \
            and not (j < len(text) and text[j] in (ASAT, VIRAMA))
        if starts or not out:
            out.append(c)
        else:
            out[-1] += c
    return out


def _distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
        prev = cur
    return prev[-1]


def score(script: str, heard: str) -> float | None:
    """1 - syllable error rate of `heard` against `script`, 0..1 (None when the script has no Burmese syllables)."""
    ref = syllables(script)
    if not ref:
        return None
    hyp = [s for tok in (heard or "").split() for s in syllables(tok)]
    return round(max(0.0, 1.0 - _distance(ref, hyp) / len(ref)), 3)


class _Worker:
    def __init__(self):
        py = os.getenv("VOICE_CHECK_PYTHON") or sys.executable
        here = os.path.dirname(os.path.abspath(__file__))
        self.proc = subprocess.Popen([py, os.path.join(here, "voice_check_worker.py"), os.getenv("VOICE_CHECK_MODEL_DIR", "")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8", bufsize=1)
        first = self.proc.stdout.readline()
        if not first or not json.loads(first).get("ready"):
            raise RuntimeError("voice check helper did not start")
        self.lock = threading.Lock()
        self.n = 0

    def transcribe(self, path: str) -> str:
        with self.lock:
            self.n += 1
            self.proc.stdin.write(json.dumps({"id": self.n, "path": path}) + "\n")
            self.proc.stdin.flush()
            ans = json.loads(self.proc.stdout.readline() or "{}")
        if "text" not in ans:
            raise RuntimeError(ans.get("error") or "no answer from the voice check helper")
        return ans["text"]


_worker: _Worker | None = None
_wlock = threading.Lock()


def _get_worker() -> _Worker:
    global _worker
    with _wlock:
        if _worker is None or _worker.proc.poll() is not None:
            _worker = _Worker()
        return _worker


def heard(path: str) -> str:
    return _get_worker().transcribe(path)


class Checker:
    """Scores clips in the background while the voice goes on: add(path, script) right after a clip is written (a clip voiced again,
    e.g. by the fit step, is a new path), results() at the end -> {path: {"score", "heard"}}."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.futures: dict[str, tuple[str, Future]] = {}

    def add(self, path: str, script: str):
        self.futures[path] = (script, self.pool.submit(heard, path))

    def results(self, timeout: float = 120.0) -> dict[str, dict]:
        out = {}
        for i, (script, fut) in self.futures.items():
            try:
                text = fut.result(timeout=timeout)
                out[i] = {"score": score(script, text), "heard": text}
            except Exception as exc:
                out[i] = {"score": None, "error": str(exc)[:120]}
        self.pool.shutdown(wait=False)
        return out


def summary(per_line: dict[int, dict]) -> dict:
    """per_line = {segment index: {"score": ...}} -> the video's numbers (low = segment indexes below LOW)."""
    scores = [v["score"] for v in per_line.values() if v.get("score") is not None]
    return {"lines": len(per_line), "scored": len(scores), "mean": round(sum(scores) / len(scores), 3) if scores else None,
            "low": sorted(i for i, v in per_line.items() if v.get("score") is not None and v["score"] < LOW), "threshold": LOW}
