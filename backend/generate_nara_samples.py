"""Make the Play samples of the Nara voices (Standard, our CPU) once: voice_samples/nara-<voice>.wav, the same demo sentence as every
other voice sample (voices.SAMPLE_TEXT). Needs the model files (python manage.py download-nara). --force makes them again.
The API makes a missing sample on first request too (main.standard_sample); this script just does it ahead of time."""
import os
import sys

import nara_tts
from voices import SAMPLE_TEXT

OUT = "voice_samples"


def main(force: bool) -> int:
    voices = nara_tts.available()
    if not voices:
        print(f"No Nara voices in {nara_tts.model_dir()}: run python manage.py download-nara first")
        return 1
    os.makedirs(OUT, exist_ok=True)
    for v in voices:
        path = os.path.join(OUT, f"nara-{v}.wav")
        if os.path.isfile(path) and not force:
            print(f"  have {path}")
            continue
        seconds = nara_tts.synthesize(SAMPLE_TEXT, path, nara_tts.PREFIX + v)
        print(f"  made {path} ({seconds:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main("--force" in sys.argv))
