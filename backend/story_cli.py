"""Story Recap, phase 1: command-line prototype (see story_recap.py).

    cd backend
    python story_cli.py path/to/clip.mp4 --minutes 3 --voice zayar --out ../story_out/
    python story_cli.py clip.mp4 --out ../story_out/ --redo script          # redo one step (and every step after it)
    python story_cli.py clip.mp4 --out ../story_out/ --dry-run              # fake Gemini + fake voice, no network

All work files (voice clips, a small database for the voice-model counters) live in <out>/_work, never in the app's data/ or outputs/.
--names names.json: {"C1": "Aung Aung", "C2": "Thiri"} (character ids from analysis.json), then --redo script."""
import argparse
import json
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(description="Raw drama / film clip -> Burmese narrated story recap (prototype).")
    ap.add_argument("clip")
    ap.add_argument("--minutes", type=float, default=3.0, help="target recap length")
    ap.add_argument("--voice", default="su", help="a Nara voice: 'Hla Hla' (shoon), 'Nwe Nwe' (thazin), Zayar (ko-banyar), Kaung (htet-myat); su = Hla Hla")
    ap.add_argument("--out", default="../story_out/")
    ap.add_argument("--names", help="JSON file: character id -> name")
    ap.add_argument("--redo", choices=["prepare", "watch", "plan", "script", "check", "voice", "fit", "edit", "render"])
    ap.add_argument("--soft-tone", action="store_true", help="quiet generated pad under the voice")
    ap.add_argument("--resolution", type=int, choices=[720, 1080], default=720)
    ap.add_argument("--dry-run", action="store_true", help="fake Gemini answers and fake voice: no network")
    args = ap.parse_args(argv)

    out = os.path.abspath(args.out)
    work = os.path.join(out, "_work")
    # Before ANY app module is imported: keep everything this run writes inside <out>/_work (config.py reads these on import).
    for key, sub in (("DATA_DIR", "data"), ("OUTPUT_DIR", "outputs"), ("UPLOAD_DIR", "uploads")):
        os.environ[key] = os.path.join(work, sub)
    os.environ.pop("DATABASE_URL", None)
    if not os.environ.get("NARA_MODEL_DIR"):   # the Nara voice models: the app's own copy, else the research download
        here = os.path.dirname(os.path.abspath(__file__))
        for cand in (os.path.join(here, "data", "models", "nara-mini-v1"), os.path.join(here, "..", "research", "models", "nara-mini-v1")):
            if os.path.isdir(os.path.join(cand, "onnx")):
                os.environ["NARA_MODEL_DIR"] = os.path.abspath(cand)
                break
    if args.dry_run:
        os.environ["TTS_PROVIDER"] = "fake"
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "AZURE_SPEECH_KEY", "AZURE_FREE_SPEECH_KEY",
                  "RUNPOD_API_KEY", "GCP_PROJECT_ID"):
            os.environ[k] = ""          # a dry run must not reach any service, even by accident
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import story_recap

    names = {}
    if args.names:
        with open(args.names, encoding="utf-8") as f:
            names = json.load(f)
    run = story_recap.StoryRun(args.clip, out, minutes=args.minutes, voice=args.voice, names=names,
                               soft_tone=args.soft_tone, dry_run=args.dry_run, redo=args.redo, resolution=args.resolution)
    summary = run.run()
    r = summary["result"]
    print(f"\nDone in {summary['run_seconds']}s: {r['video']} ({r['seconds']}s, {r['lines']} lines, {r['captions']} captions)")
    print(f"  {r['chars_per_second_speech']} characters per second of speech (reference recap ~{r['reference_chars_per_second']:.0f}), "
          f"longest gap {r['max_gap']}s, picture sped up {r['sped_up_picture']} / slowed {r['slowed_picture']} / frozen {r['frozen']}")
    print(f"  Gemini text requests: {summary['requests']}, cost: {summary['cost']}  (voice: Nara on this computer, no cost)")
    if summary["doubtful_lines"]:
        print(f"  still doubtful after the fact check: {len(summary['doubtful_lines'])} (see check.json)")
    for w in summary["timeline_warnings"]:
        print(f"  timeline: {w}")


if __name__ == "__main__":
    main()
