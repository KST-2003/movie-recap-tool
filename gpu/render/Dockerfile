# Video render worker for RunPod Serverless (gpu_render.py on our server). Runs OUR render code (backend/recap_engine.py) with the card's
# H.264 encoder (NVENC). Ubuntu 24.04 = the same ffmpeg 6.1 and Pillow (raqm shaping for Burmese) as our Contabo server, so captions,
# blur and colours come out the same. RunPod builds with the REPO ROOT as context (Dockerfile path gpu/render/Dockerfile).
FROM nvidia/cuda:12.6.3-base-ubuntu24.04
ENV PYTHONUNBUFFERED=1 DEBIAN_FRONTEND=noninteractive NVIDIA_DRIVER_CAPABILITIES=compute,utility,video \
    VIDEO_ENCODER=nvenc RENDER_WORKERS=3 PYTHONPATH=/app
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ffmpeg python3 python3-pip python3-pil ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --break-system-packages --no-cache-dir runpod requests
# our render code + fonts; two tiny stand-ins for server modules the render imports but does not need here
COPY backend/recap_engine.py backend/common.py /app/
COPY backend/fonts /app/fonts
COPY gpu/render/stubs/ /app/
COPY gpu/render/handler.py /handler.py
RUN python3 -c "import sys; sys.path.insert(0, '/app'); import recap_engine; print('render code ok, Burmese font:', recap_engine.burmese_font_available())"
CMD ["python3", "-u", "/handler.py"]
