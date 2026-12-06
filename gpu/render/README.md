# Video render worker (GPU), RunPod Serverless
Draws a video with OUR render code (`backend/recap_engine.py`, copied into the image) and the card's H.264 encoder (NVENC); falls back to
libx264 on the worker's CPU if NVENC is missing. Called by `backend/gpu_render.py`: for every part of a Long video, and for normal server
renders when Contabo already has `RENDER_GPU_BUSY` renders running. Any failure = the server renders it itself.

## Create the endpoint (RunPod console; the API key on our server can only run jobs)
1. The endpoint builds from `main` (owner's choice, 2026-12-06): every push to `main` rebuilds it, so the GPU always runs the same
   `recap_engine.py` as Contabo (no branch to keep in sync). A failed build only affects GPU renders: the server then renders on Contabo.
2. RunPod -> Serverless -> New Endpoint -> Deploy from a GitHub repository -> this repo, branch `main`, Dockerfile path `gpu/render/Dockerfile`.
3. GPU: RTX 4090, L4, A4000 / A5000 or any card with NVENC (NOT A100 / H100: no NVENC); active workers 0, max workers 3, idle timeout 60 s, FlashBoot on, execution timeout 3600 s,
   container disk 20 GB.
4. Server: `RENDER_GPU_ENDPOINT_ID=<endpoint id>` in `/opt/movie-recap/app/.env` (same `RUNPOD_API_KEY`, needs `PUBLIC_API_BASE`), restart.

## Settings (server `.env`)
`RENDER_GPU=auto` (default: Long video parts + overflow when Contabo is busy) | `always` | `long` (Long video parts only) | `off`;
`RENDER_GPU_BUSY=2` (server renders running before a normal video goes to the GPU); `RENDER_GPU_TIMEOUT=2400` seconds.
