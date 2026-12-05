"""Voice bake-off for Story Recap narration (owner, 2026-12-06: Nara voices only, no Azure, no Gemini voice): the same ~20 s original
Burmese paragraph in each Nara voice, at tempo 1.0 / 1.4 / 1.7 (ffmpeg), plus a table of characters per second, to pick a voice by ear.
Free: Nara runs on this computer's CPU, nothing is sent anywhere.

    cd backend
    python voice_bakeoff.py --out ../story_out/bakeoff
    python voice_bakeoff.py --dry-run --out /tmp/bake       # fake voice (tones)"""
import argparse
import json
import os
import subprocess
import sys

PARAGRAPH = ("အဲ့ဒီညက မိုးတွေ သည်းသည်းမည်းမည်း ရွာနေတယ်။ မြို့စွန်က ဟိုတယ်လေးထဲကို ဧည့်သည်တစ်ယောက် ဝင်လာတယ်။ "
             "သူ့လက်ထဲမှာ သေတ္တာလေးတစ်လုံး ကိုင်ထားပြီး ဘယ်သူ့ကိုမှ မျက်နှာမပြဘူး။ ကောင်တာက ကောင်မလေးက သော့ပေးလိုက်ပေမဲ့ "
             "သူ့လက်ချောင်းတွေ တုန်နေတာကို သတိထားမိလိုက်တယ်။ အဲ့ဒီသေတ္တာထဲမှာ ဘာရှိနေလဲဆိုတာ မနက်မိုးလင်းတဲ့အထိ ဘယ်သူမှ မသိခဲ့ကြဘူး။")
TEMPOS = [1.0, 1.4, 1.7]
REFERENCE_CPS = 22.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../story_out/bakeoff")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    out = os.path.abspath(args.out)
    work = os.path.join(out, "_work")
    for key, sub in (("DATA_DIR", "data"), ("OUTPUT_DIR", "outputs"), ("UPLOAD_DIR", "uploads")):
        os.environ[key] = os.path.join(work, sub)
    os.environ.pop("DATABASE_URL", None)
    here = os.path.dirname(os.path.abspath(__file__))
    if not os.environ.get("NARA_MODEL_DIR"):
        for cand in (os.path.join(here, "data", "models", "nara-mini-v1"), os.path.join(here, "..", "research", "models", "nara-mini-v1")):
            if os.path.isdir(os.path.join(cand, "onnx")):
                os.environ["NARA_MODEL_DIR"] = os.path.abspath(cand)
                break
    if args.dry_run:
        os.environ["TTS_PROVIDER"] = "fake"
    sys.path.insert(0, here)
    os.makedirs(out, exist_ok=True)

    import nara_tts
    import pipeline
    from common import media_duration
    chars = sum(1 for c in PARAGRAPH if not c.isspace())
    voices = list(nara_tts.VOICES) if args.dry_run else nara_tts.available()
    if not voices:
        raise SystemExit(f"No Nara voice models in {nara_tts.model_dir()} (set NARA_MODEL_DIR).")

    rows = []
    for v in voices:
        name = nara_tts.VOICES[v]["name"].lower().replace(" ", "")
        path = os.path.join(out, f"{name}_x1.0.wav")
        if args.dry_run:
            pipeline.synthesize(PARAGRAPH, "Kore", path, None)
        else:
            nara_tts.synthesize(PARAGRAPH, path, nara_tts.PREFIX + v)
        base = media_duration(path)
        for t in TEMPOS[1:]:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-af", f"atempo={t}", os.path.join(out, f"{name}_x{t}.wav")],
                           check=True)
        row = {"voice": nara_tts.VOICES[v]["name"], "id": nara_tts.PREFIX + v, "gender": nara_tts.VOICES[v]["gender"],
               "seconds_x1.0": round(base, 2)}
        for t in TEMPOS:
            row[f"cps_x{t}"] = round(chars * t / base, 1)
        rows.append(row)
        print(f"{row['voice']}: {base:.1f}s, {row['cps_x1.0']} chars/s at 1.0x", flush=True)

    with open(os.path.join(out, "bakeoff.json"), "w", encoding="utf-8") as f:
        json.dump({"paragraph": PARAGRAPH, "chars": chars, "rows": rows}, f, ensure_ascii=False, indent=1)
    lines = ["| Voice | Id | x1.0 seconds | chars/s x1.0 | x1.4 | x1.7 |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['voice']} ({r['gender']}) | {r['id']} | {r['seconds_x1.0']} | {r['cps_x1.0']} | {r['cps_x1.4']} | {r['cps_x1.7']} |" for r in rows]
    table = "\n".join(lines)
    with open(os.path.join(out, "bakeoff.md"), "w", encoding="utf-8") as f:
        f.write(f"# Voice bake-off (Nara)\n\nParagraph ({chars} characters without spaces):\n\n{PARAGRAPH}\n\n"
                f"Reference recap: ~{REFERENCE_CPS:.0f} chars/s. Story mode plays the voice at 1.5x (STORY_VOICE_TEMPO).\n\n{table}\n")
    print("\n" + table + f"\n\nFiles: {out}/<voice>_x<tempo>.wav, bakeoff.md")


if __name__ == "__main__":
    main()
