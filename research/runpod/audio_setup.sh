#!/bin/bash
# Pod setup for audio_tests.py (Demucs + Qwen3-ASR). Separate from setup.sh: no nano-vllm needed here.
set -e
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
python -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda)"
command -v ffmpeg >/dev/null || (apt-get update -qq && apt-get install -y -qq ffmpeg >/dev/null)
ffmpeg -version | head -1
pip install -q -U pip
pip install -q --ignore-installed blinker   # Debian-installed blinker cannot be uninstalled (qwen-asr pulls flask)
pip install -q demucs soundfile qwen-asr     # demucs 4.1 needs no torchaudio; neither pins torch
python -c "import torch, demucs, qwen_asr; print('OK torch', torch.__version__, '| demucs', demucs.__version__, '| GPU', torch.cuda.get_device_name(0))"
echo "Setup done. Next:  python audio_tests.py <your audio or video file>"
