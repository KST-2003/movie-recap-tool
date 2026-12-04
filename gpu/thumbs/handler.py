"""RunPod Serverless worker: draws one 9:16 movie-recap poster with FLUX.2 [klein] 4B.
Input  {"prompt", "frames": [base64 jpg, the real people], "style": [base64 jpg, the look], "width", "height", "steps", "seed"}
       or {"task": "warmup"}.
Output {"image": base64 PNG, "seconds"}.  Called by backend/thumbnails.py (_gpu_draw); the title is written later by our server."""
import base64, io, os, time

import runpod
import torch
from PIL import Image

PIPE = None


def pipe():
    global PIPE
    if PIPE is None:
        import diffusers
        cls = getattr(diffusers, "Flux2KleinPipeline", None) or getattr(diffusers, "Flux2Pipeline", None) or diffusers.DiffusionPipeline
        PIPE = cls.from_pretrained(os.environ.get("MODEL_DIR", "/models/flux2-klein-4b"), torch_dtype=torch.bfloat16).to("cuda")
    return PIPE


def image(b64: str, side: int = 1024) -> Image.Image:
    img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
    img.thumbnail((side, side))
    return img


def handler(job):
    inp = job.get("input") or {}
    t0 = time.time()
    p = pipe()
    if inp.get("task") == "warmup":
        return {"ok": True, "seconds": round(time.time() - t0, 1)}
    refs = [image(b) for b in (inp.get("frames") or [])[:3]] + [image(b, 768) for b in (inp.get("style") or [])[:2]]   # people first, look last
    prompt = inp.get("prompt") or ""
    if not inp.get("raw_prompt"):   # old servers wrote the prompt for Gemini's labelled images
        prompt = prompt.replace("FRAME images", "the first reference images").replace("STYLE images", "the last reference images")
    w, h = int(inp.get("width", 768)) // 16 * 16, int(inp.get("height", 1344)) // 16 * 16
    gen = torch.Generator("cuda").manual_seed(int(inp.get("seed", int(time.time()) % 100000)))
    kw = dict(prompt=prompt, width=w, height=h, num_inference_steps=int(inp.get("steps", 4)), guidance_scale=1.0, generator=gen)
    if refs:
        kw["image"] = refs
    out = p(**kw).images[0]
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return {"image": base64.b64encode(buf.getvalue()).decode(), "seconds": round(time.time() - t0, 1)}


runpod.serverless.start({"handler": handler})
