"""Signed, short-lived links the GPU endpoint uses to fetch a video's sound and to upload the Demucs result (voxcpm_tts.separate).

RunPod jobs carry at most ~10 MB of JSON, a 10-minute soundtrack does not fit, so the worker downloads `GET /api/gpu/<token>.in?exp&sig`
and uploads `PUT /api/gpu/<token>.out?exp&sig` (raw body, <= GPU_UPLOAD_MAX_MB). The token is random, the signature is our HMAC
(auth.sign_file, expires after GPU_LINK_SECONDS), the in-link only reads, the out-link only writes its own file once.
Files live in OUTPUT_DIR/gpu/ and are removed by voxcpm_tts.separate when it ends. PUBLIC_API_BASE = how the internet reaches our API
(e.g. https://movie-recap.bronicon.co): without it GPU separation is off (local Spleeter is used)."""
import os
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

import auth
from config import OUTPUT_DIR

router = APIRouter()
DIR = os.path.join(OUTPUT_DIR, "gpu")
LINK_SECONDS = int(os.getenv("GPU_LINK_SECONDS", "1800"))
UPLOAD_MAX = int(os.getenv("GPU_UPLOAD_MAX_MB", "1500")) * 1024 * 1024   # Demucs results and rendered videos (gpu_render.py)


def new_token() -> str:
    os.makedirs(DIR, exist_ok=True)
    return secrets.token_hex(16)


def _ok_token(token: str) -> bool:
    return len(token) == 32 and all(c in "0123456789abcdef" for c in token)


def path_for(token: str, kind: str) -> str:
    assert _ok_token(token) and kind in ("in", "out")
    return os.path.join(DIR, f"{token}.{kind}")


def url(token: str, kind: str, seconds: int | None = None) -> str:
    name = f"{token}.{kind}"
    exp, sig = auth.sign_file("gpu:" + name, seconds or LINK_SECONDS)
    return f"{os.getenv('PUBLIC_API_BASE', '').rstrip('/')}/api/gpu/{name}?exp={exp}&sig={sig}"


def _check(name: str, kind: str, exp: int, sig: str) -> str:
    token, _, k = name.partition(".")
    if k != kind or not _ok_token(token) or not auth.check_signature("gpu:" + name, exp, sig):
        raise HTTPException(status_code=403, detail="Bad or expired link.")
    return path_for(token, kind)


@router.get("/api/gpu/{name}")
def download(name: str, exp: int, sig: str):
    path = _check(name, "in", exp, sig)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(path, media_type="application/octet-stream")   # a sound for Demucs, a render bundle (tar) for gpu_render


@router.put("/api/gpu/{name}")
async def upload(name: str, exp: int, sig: str, request: Request):
    path = _check(name, "out", exp, sig)
    if not os.path.isfile(_check_in(name)):
        raise HTTPException(status_code=404, detail="Unknown job.")   # only while the job's own input still exists
    if os.path.exists(path):
        raise HTTPException(status_code=409, detail="Already uploaded.")
    size, tmp = 0, path + ".part"
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > UPLOAD_MAX:
                    raise HTTPException(status_code=413, detail="Too large.")
                f.write(chunk)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"ok": True, "bytes": size}


def _check_in(name: str) -> str:
    return path_for(name.partition(".")[0], "in")
