"""Transcription test: Qwen3-ASR (Alibaba, Apache-2.0) on a source video. Runs offline on this machine.
Usage (repo root): research/venv-asr/bin/python research/asr_qwen.py docs/30sec.mov [--model Qwen/Qwen3-ASR-0.6B] [--device mps]
Prints the detected language, the transcript and the time it took. (Timestamps need Qwen3-ForcedAligner: not tested yet.)"""
import argparse, os, subprocess, sys, time
import numpy as np, torch

ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("--model", default="Qwen/Qwen3-ASR-0.6B")
ap.add_argument("--device", default="mps" if torch.backends.mps.is_available() else "cpu")
a = ap.parse_args()

pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", a.video, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(pcm, dtype=np.float32)
print(f"audio {len(audio) / 16000:.1f}s", flush=True)

from qwen_asr import Qwen3ASRModel  # noqa: E402

t = time.time()
model = Qwen3ASRModel.from_pretrained(a.model, dtype=torch.float16 if a.device != "cpu" else torch.float32,
                                      device_map=a.device, max_new_tokens=1024)
print(f"model loaded in {time.time() - t:.1f}s", flush=True)
t = time.time()
res = model.transcribe(audio=(audio, 16000))
dt = time.time() - t
for r in res:
    print("language:", getattr(r, "language", "?"))
    print("text:", getattr(r, "text", r))
print(f"transcribed {len(audio) / 16000:.1f}s in {dt:.1f}s = {dt / (len(audio) / 16000):.2f}x real time")
