#!/bin/bash
# Run once in the RunPod terminal:  bash setup.sh
set -e
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
python -V
python -c "import torch;print('torch',torch.__version__,'cuda',torch.version.cuda)"
pip install -q -U pip packaging ninja wheel
# 1) flash-attn FIRST, using the pod's own torch (pip's isolated build has no torch -> "No module named 'torch'")
if ! python -c "import flash_attn" 2>/dev/null; then
  WHL=https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/flash_attn-2.8.3+cu12torch2.8cxx11abiTRUE-cp312-cp312-linux_x86_64.whl
  pip install "$WHL" || pip install flash-attn --no-build-isolation
fi
# 2) then the engine (keep the pod's torch)
pip install -q nano-vllm-voxcpm soundfile
python -c "import torch, flash_attn, nanovllm_voxcpm; print('OK torch', torch.__version__, '| flash_attn', flash_attn.__version__, '| GPU', torch.cuda.get_device_name(0))"
echo "Setup done. Next:  python nanovllm_test.py"
