"""Heard-back clarity score, same method as backend/compare_tts.py: Gemini (told the audio is Burmese) writes down what it
hears, we compare with the script (1.0 = every letter right). Uses the backend's Gemini key (1 text request per clip).
Usage (repo root): backend/venv/bin/python research/score_heard.py research/out/*.wav
File names must end in __<line number>.wav."""
import difflib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "backend"))
os.chdir(os.path.join(os.path.dirname(HERE), "backend"))
from dotenv import load_dotenv  # noqa: E402
load_dotenv()
import gemini_tts  # noqa: E402
from google.genai import types  # noqa: E402
from lines import LINES  # noqa: E402


def norm(s): return "".join(ch for ch in s if ch.isalnum() or "က" <= ch <= "႟")


def heard(path):
    resp = gemini_tts.get_text_client().models.generate_content(
        model=os.getenv("GEMINI_DUB_MODEL", "gemini-3.8-flash"),
        contents=[types.Part.from_bytes(data=open(path, "rb").read(), mime_type="audio/wav"),
                  "Transcribe this Burmese audio exactly as spoken, in Burmese script. Output only the transcript."])
    return (resp.text or "").strip()


groups = {}
for p in sys.argv[1:]:
    p = os.path.abspath(os.path.join(os.path.dirname(HERE), p)) if not os.path.isabs(p) else p
    m = re.search(r"(.*)__(\d+)\.wav$", os.path.basename(p))
    i = int(m.group(2))
    got = heard(p)
    s = difflib.SequenceMatcher(None, norm(LINES[i]), norm(got)).ratio()
    groups.setdefault(m.group(1), []).append(s)
    print(f"{s:.2f}  {os.path.basename(p)}  heard: {got[:80]}", flush=True)
print()
for k, v in groups.items():
    print(f"{k:40} {sum(v) / len(v):.2f}  ({len(v)} clips)")
