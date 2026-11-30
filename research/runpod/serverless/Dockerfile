# VoxCPM2 TTS worker for RunPod Serverless (nano-vllm-voxcpm). Model baked in -> no 5 GB download on a cold start.
# devel image: Triton (used by the engine) needs a C compiler at runtime.
FROM pytorch/pytorch:2.8.0-cuda12.8-cudnn9-devel
ENV PYTHONUNBUFFERED=1 HF_HUB_DISABLE_TELEMETRY=1 MODEL_DIR=/models/VoxCPM2 VOICE_DIR=/voices
RUN pip install -q -U pip packaging ninja wheel \
 && PY=$(python -c 'import sys;print(f"cp{sys.version_info[0]}{sys.version_info[1]}")') \
 && (pip install "https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/flash_attn-2.8.3+cu12torch2.8cxx11abiTRUE-${PY}-${PY}-linux_x86_64.whl" \
     || pip install flash-attn --no-build-isolation) \
 && pip install -q nano-vllm-voxcpm soundfile runpod huggingface_hub \
 && python -c "import torch, flash_attn, nanovllm_voxcpm; print('torch', torch.__version__, 'flash_attn', flash_attn.__version__)"
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('openbmb/VoxCPM2', local_dir='/models/VoxCPM2')"
# Demucs speech removal (task "separate"): ffmpeg reads/writes the sound, the htdemucs weights (84 MB) are baked in like the voice model
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* \
 && TV=$(python -c "import torch;print(torch.__version__.split('+')[0])") \
 && pip install -q demucs "torch==$TV" "torchaudio==$TV" \
 && python -c "import torch; from demucs.pretrained import get_model; get_model('htdemucs'); print('demucs ok, torch', torch.__version__)"
# RunPod builds with the REPO ROOT as context, so paths start at the repo root
COPY research/runpod/serverless/voices/ /voices/
COPY research/runpod/serverless/handler.py /handler.py
CMD ["python", "-u", "/handler.py"]
