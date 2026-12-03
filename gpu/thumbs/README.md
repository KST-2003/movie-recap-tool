# Thumbnail GPU worker (FLUX.2 [klein] 4B, Apache-2.0)
Separate RunPod endpoint so the voice endpoint (`voxcpm-tts`) is never rebuilt or squeezed.
RunPod -> Serverless -> New Endpoint -> GitHub repo -> this repo, branch `gpu-thumbs`, Dockerfile path `gpu/thumbs/Dockerfile`.
GPU 24 GB (RTX 4090), active workers 0, max workers 1, idle timeout 60 s, FlashBoot on, execution timeout 300 s, container disk 40 GB.
Server: `THUMB_GPU_ENDPOINT_ID=<endpoint id>` in `/opt/movie-recap/app/.env` (uses the same `RUNPOD_API_KEY`), restart.
Every GPU failure falls back to Gemini (backend/thumbnails.py).
