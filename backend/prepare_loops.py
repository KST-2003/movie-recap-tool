"""Story video backgrounds (owner, 2026-12-08): converts every docs/*loop*.mp4 into story_loops/<id>.mp4 for the phones (720 p, no sound,
a key frame every second so looping / seeking is cheap, small file) + <id>.jpg poster. Id = the file name without "loop" / "_loop".
Add a name for the app in text_audio.LOOP_NAMES (English, Burmese), else the id is shown. Run: venv/bin/python prepare_loops.py
story_loops/ is not in git (video files): it goes to the server with the backend upload."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT.parent / "docs"
OUT = ROOT / "story_loops"
ALIAS = {"forest": "jungle", "log": "darkwoods"}   # nicer ids for the first files


def main(force=False):
    OUT.mkdir(exist_ok=True)
    for f in sorted(SRC.glob("*loop*.mp4")):
        stem = re.sub(r"[_-]?loop$", "", f.stem.lower())
        lid = ALIAS.get(stem, re.sub(r"[^a-z0-9_-]+", "-", stem).strip("-"))
        dst = OUT / f"{lid}.mp4"
        if dst.exists() and not force:
            print("have", dst.name)
            continue
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(f), "-an", "-vf", "scale='if(gt(iw,ih),-2,720)':'if(gt(iw,ih),720,-2)',fps=25",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "27", "-g", "25", "-keyint_min", "25", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(dst)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "2", "-i", str(dst), "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5",
                        str(OUT / f"{lid}.jpg")], check=True)
        print("made", dst.name, f"{dst.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main("--force" in sys.argv)
