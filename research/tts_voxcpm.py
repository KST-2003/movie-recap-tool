"""Voice test: VoxCPM2 (OpenBMB, Apache-2.0) speaking our Burmese lines. Runs offline on this machine.
Usage (repo root): research/venv-tts/bin/python research/tts_voxcpm.py [--device mps|cpu]
Writes research/out/voxcpm__<voice>__<n>.wav and prints time per line + real-time factor.
Voices: 'default' = no reference; 'clone_f' / 'clone_m' = cloned from a reference clip (+ its text)."""
import argparse, os, sys, time
import numpy as np, soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from lines import LINES, REFS  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--device", default=None)
ap.add_argument("--voices", default="default,clone_f,clone_m")
ap.add_argument("--lines", default="")  # e.g. "0,1"
ap.add_argument("--steps", type=int, default=10)
a = ap.parse_args()

from voxcpm import VoxCPM  # noqa: E402

t = time.time()
model = VoxCPM.from_pretrained("openbmb/VoxCPM2", load_denoiser=False, optimize=False, device=a.device)
print(f"model loaded in {time.time() - t:.1f}s", flush=True)
sr = model.tts_model.sample_rate if hasattr(model, "tts_model") else 48000

os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
idx = [int(i) for i in a.lines.split(",")] if a.lines else range(len(LINES))
total_audio = total_time = 0.0
for voice in a.voices.split(","):
    ref = REFS.get(voice)
    for i in idx:
        kw = {}
        if ref:
            kw = dict(prompt_wav_path=os.path.join(ROOT, ref[0]), prompt_text=ref[1])
        t = time.time()
        wav = model.generate(text=LINES[i], cfg_value=2.0, inference_timesteps=a.steps, **kw)
        dt = time.time() - t
        sec = len(wav) / sr
        total_audio += sec; total_time += dt
        sf.write(os.path.join(HERE, "out", f"voxcpm__{voice}__{i}.wav"), np.asarray(wav, dtype=np.float32), sr)
        print(f"{voice:8} line {i}: {sec:5.1f}s audio in {dt:5.1f}s (x{dt / max(sec, 0.01):.2f})", flush=True)
print(f"TOTAL {total_audio:.1f}s audio in {total_time:.1f}s = {total_time / max(total_audio, 0.01):.2f}x real time (lower is faster)")
