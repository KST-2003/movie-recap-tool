# Thumbnail drawer for RunPod Serverless: FLUX.2 [klein] 4B (Apache-2.0), model baked in -> no 15 GB download on a cold start.
# RunPod builds with the REPO ROOT as context (Dockerfile path gpu/thumbs/Dockerfile).
FROM pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime
ENV PYTHONUNBUFFERED=1 HF_HUB_DISABLE_TELEMETRY=1 MODEL_DIR=/models/flux2-klein-4b
ARG MODEL_ID=black-forest-labs/FLUX.2-klein-4B
ARG HF_TOKEN=
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
 && pip install -U pip \
 && pip install "git+https://github.com/huggingface/diffusers" transformers accelerate sentencepiece safetensors pillow runpod huggingface_hub \
 && python -c "import diffusers; print('diffusers', diffusers.__version__, [n for n in dir(diffusers) if n.startswith('Flux2')])"
RUN python -c "import os; from huggingface_hub import snapshot_download; snapshot_download(os.environ.get('MODEL_ID', '$MODEL_ID'), local_dir='/models/flux2-klein-4b', token=('$HF_TOKEN' or None))"
COPY gpu/thumbs/handler.py /handler.py
CMD ["python", "-u", "/handler.py"]
