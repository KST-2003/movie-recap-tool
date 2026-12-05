"""Voice bake-off for Story Recap narration: the same ~20 s original Burmese paragraph in several voices, each at tempo 1.0 / 1.4 / 1.7
(tempo made with ffmpeg, so no extra requests), plus a table of characters per second, so the owner can pick by ear.

    cd backend
    python voice_bakeoff.py --out ../story_out/bakeoff            # Azure 2 + Gemini 4 voices x (plain, lively) + free Nara voices
    python voice_bakeoff.py --out ../story_out/bakeoff --listen   # + Gemini writes down each lively clip (direction read aloud?)
    python voice_bakeoff.py --list-voices                         # Google's extended voice library (client.voices.list)
    python voice_bakeoff.py --dry-run --out /tmp/bake             # fake voice, no network

Requests: Azure 2, Gemini 8 (4 voices x plain + lively), Nara 0 (our CPU); --listen +4 text requests; --list-voices 1-3 listing calls.
The lively direction uses the director's-notes layout (looks.compose_emotion), which earlier tests showed is not read aloud. Two checks
here: the lively clip may not be far longer than the plain one (pipeline's read-aloud rule), and with --listen Gemini transcribes it and
any Latin letters heard are reported."""
import argparse
import json
import os
import subprocess
import sys

PARAGRAPH = ("အဲ့ဒီညက မိုးတွေ သည်းသည်းမည်းမည်း ရွာနေတယ်။ မြို့စွန်က ဟိုတယ်လေးထဲကို ဧည့်သည်တစ်ယောက် ဝင်လာတယ်။ "
             "သူ့လက်ထဲမှာ သေတ္တာလေးတစ်လုံး ကိုင်ထားပြီး ဘယ်သူ့ကိုမှ မျက်နှာမပြဘူး။ ကောင်တာက ကောင်မလေးက သော့ပေးလိုက်ပေမဲ့ "
             "သူ့လက်ချောင်းတွေ တုန်နေတာကို သတိထားမိလိုက်တယ်။ အဲ့ဒီသေတ္တာထဲမှာ ဘာရှိနေလဲဆိုတာ မနက်မိုးလင်းတဲ့အထိ ဘယ်သူမှ မသိခဲ့ကြဘူး။")
LIVELY = "like a lively, fast-paced storyteller narrating a gripping drama recap: energetic, clear, building suspense"
GEMINI_NARRATORS = ["Charon", "Sadaltager", "Kore", "Sulafat"]   # Google's style words: informative, knowledgeable, firm, warm
TEMPOS = [1.0, 1.4, 1.7]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../story_out/bakeoff")
    ap.add_argument("--listen", action="store_true", help="Gemini transcribes each lively clip (4 text requests)")
    ap.add_argument("--list-voices", action="store_true", help="list Google's extended TTS voice library and stop")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    out = os.path.abspath(args.out)
    work = os.path.join(out, "_work")
    for key, sub in (("DATA_DIR", "data"), ("OUTPUT_DIR", "outputs"), ("UPLOAD_DIR", "uploads")):
        os.environ[key] = os.path.join(work, sub)
    os.environ.pop("DATABASE_URL", None)
    if args.dry_run:
        os.environ["TTS_PROVIDER"] = "fake"
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "AZURE_SPEECH_KEY", "AZURE_FREE_SPEECH_KEY"):
            os.environ[k] = ""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if args.list_voices:
        return list_voices()
    os.makedirs(out, exist_ok=True)

    import azure_tts
    import duration_model
    import nara_tts
    import pipeline
    import tts_pool
    from common import media_duration, tts_provider
    pipeline.check_cancelled = lambda *_a, **_k: None
    fake = tts_provider() == "fake"
    chars = sum(1 for c in PARAGRAPH if not c.isspace())

    takes = []   # (name, engine, voice, style)
    if fake or azure_tts.enabled():
        takes += [("azure_nilar", "azure", "Kore", None), ("azure_thiha", "azure", "Charon", None)]
    for v in GEMINI_NARRATORS:
        takes += [(f"gemini_{v.lower()}_plain", "gemini", v, None), (f"gemini_{v.lower()}_lively", "gemini", v, LIVELY)]
    if not fake:
        takes += [(f"nara_{v}", "nara", nara_tts.PREFIX + v, None) for v in nara_tts.available()]

    rows = []
    for name, engine, voice, style in takes:
        path = os.path.join(out, f"{name}_x1.0.wav")
        try:
            if fake or engine == "nara" or not os.path.exists(path):
                if fake:
                    pipeline.synthesize(PARAGRAPH, voice, path, None, style)
                elif engine == "nara":
                    nara_tts.synthesize(PARAGRAPH, path, voice)
                else:
                    chooser = tts_pool.Chooser(1, quality="standard" if engine == "azure" else "premium")
                    pipeline.synthesize(PARAGRAPH, voice, path, chooser, style, ladder=False)
        except Exception as exc:
            print(f"{name}: failed ({str(exc)[:200]})", flush=True)
            continue
        base = media_duration(path)
        for t in TEMPOS[1:]:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-af", f"atempo={t}", os.path.join(out, f"{name}_x{t}.wav")],
                           check=True)
        row = {"take": name, "engine": engine, "voice": voice, "style": "lively" if style else "plain", "seconds_x1.0": round(base, 2)}
        for t in TEMPOS:
            row[f"cps_x{t}"] = round(chars * t / base, 1)
        rows.append(row)
        print(f"{name}: {base:.1f}s, {row['cps_x1.0']} chars/s at 1.0x", flush=True)

    plain = {r["voice"]: r["seconds_x1.0"] for r in rows if r["engine"] == "gemini" and r["style"] == "plain"}
    for r in rows:
        if r["engine"] == "gemini" and r["style"] == "lively" and r["voice"] in plain:
            ref = plain[r["voice"]]
            r["read_aloud_by_length"] = r["seconds_x1.0"] > ref * pipeline.READ_ALOUD_RATIO + pipeline.READ_ALOUD_EXTRA
            r["lively_vs_plain"] = round(r["seconds_x1.0"] / ref, 2)
    if args.listen and not fake:
        for r in rows:
            if r["style"] == "lively":
                heard = transcribe(os.path.join(out, f"{r['take']}_x1.0.wav"))
                r["heard"] = heard
                r["latin_heard"] = sum(c.isascii() and c.isalpha() for c in heard)
    with open(os.path.join(out, "bakeoff.json"), "w", encoding="utf-8") as f:
        json.dump({"paragraph": PARAGRAPH, "chars": chars, "lively_direction": LIVELY, "rows": rows}, f, ensure_ascii=False, indent=1)
    lines = ["| Take | x1.0 s | chars/s x1.0 | x1.4 | x1.7 | lively/plain | direction read aloud? |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        flag = "" if r.get("read_aloud_by_length") is None else ("maybe (too long)" if r["read_aloud_by_length"] else "no (length)")
        if "latin_heard" in r:
            flag += f"; {r['latin_heard']} Latin letters heard"
        lines.append(f"| {r['take']} | {r['seconds_x1.0']} | {r['cps_x1.0']} | {r['cps_x1.4']} | {r['cps_x1.7']} | {r.get('lively_vs_plain', '')} | {flag} |")
    table = "\n".join(lines)
    with open(os.path.join(out, "bakeoff.md"), "w", encoding="utf-8") as f:
        f.write(f"# Voice bake-off\n\nParagraph ({chars} characters without spaces):\n\n{PARAGRAPH}\n\nReference recap: ~22 chars/s.\n\n{table}\n")
    print("\n" + table)
    print(f"\nFiles: {out}/<take>_x<tempo>.wav, bakeoff.md, bakeoff.json")


def transcribe(path: str) -> str:
    from google.genai import types
    import text_models
    from gemini_tts import get_text_client
    client = get_text_client()
    with open(path, "rb") as f:
        audio = types.Part.from_bytes(data=f.read(), mime_type="audio/wav")

    def call(model, thinking):
        r = client.models.generate_content(model=model, contents=[audio, "The audio is Burmese speech. Write down exactly what is spoken, "
                                                                   "word for word, in the script it is spoken in. If any English is "
                                                                   "spoken, write it in English letters. Reply with the words only."],
                                           config=types.GenerateContentConfig(temperature=0.0, **text_models.thinking_off(types, thinking)))
        return (r.text or "").strip()
    return text_models.generate(call, label="bake-off listen")[0]


def list_voices():
    """Google's extended voice library (docs 2026-12: client.voices.list, v1beta, filters language_code / gender / search ...).
    Burmese is listed as supported by gemini-3.8-flash-tts (not by the lite model); the library's language filter is tried with my-MM."""
    from google import genai
    from google.genai import types
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta"))
    found = {}
    for kwargs in ({"language_code": ["my-MM"]}, {"search": "Burmese"}, {}):
        try:
            resp = client.voices.list(page_size=100, **kwargs)
        except Exception as exc:
            print(f"voices.list({kwargs}): {str(exc)[:200]}")
            continue
        vs = getattr(resp, "voices", None) or []
        print(f"voices.list({kwargs}): {len(vs)} voices")
        for v in vs:
            found[v.id] = {k: str(getattr(v, k, "")) for k in ("display_name", "language_code", "accent", "gender", "pitch", "description")}
        if vs and kwargs:
            break
    for vid, v in list(found.items())[:60]:
        print(f"  {vid}: {v['display_name']} | {v['language_code']} | {v['gender']} | {v['description'][:80]}")
    return found


if __name__ == "__main__":
    main()
