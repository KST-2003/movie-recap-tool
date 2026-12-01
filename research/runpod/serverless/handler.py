"""RunPod Serverless worker: voices ALL lines of one video in one job, 16 at a time, every line cloned from one reference voice.

input = {
  "lines": [{"id": "1", "text": "<Burmese>", "style": "", "seed": 1, "voice": "NAR-01"}, ...],   # style = optional "(...)" prefix;
                                             # voice per line (optional, baked-in id): a whole film's characters in ONE job (2026-12-01)
  "voice": "f_warm_s2"                       # a voice baked into /voices (f_warm_s2.wav + f_warm_s2.txt = its exact text)
        | {"wav_b64": "...", "text": "..."}, # or a reference clip sent with the job
  "mode": "A",                               # A = copy the voice only (best clarity 0.99 in tests), B = continue the clip, C = both
  "cfg_value": 2.0, "format": "ogg"          # ogg (Opus, small) | wav
}
output = {"clips": [{"id", "audio_b64", "seconds"}], "sample_rate", "format", "gpu_seconds", "audio_seconds", "warm",
          "voices_per_line": true}   # the app checks this flag before trusting per-line voices (an older image would ignore them)

Other tasks (input "task"):
  "warmup"   -> {"ready": true}: the app sends it at upload so a worker is started while Gemini translates (cold start ~55 s).
  "separate" -> Demucs htdemucs speech removal: {"audio_url": signed GET link, "upload_url": signed PUT link} (both on our server; a
                10-min soundtrack does not fit in a job's JSON). Downloads, separates on the GPU, PUTs music + effects as Opus.
                Output {"seconds", "gpu_seconds"}. VoxCPM2 is started with GPU_MEMORY_UTILIZATION 0.7 so Demucs (~4.2 GB) fits beside it.
Words VoxCPM2 misreads are respelled for the voice only (RESPELL; the app's subtitles keep the normal spelling).
"""
import asyncio, base64, hashlib, io, os, threading, time
import numpy as np, soundfile as sf

MODEL = os.environ.get('MODEL_DIR', 'openbmb/VoxCPM2')
VOICE_DIR = os.environ.get('VOICE_DIR', '/voices')
CONCURRENCY = int(os.environ.get('CONCURRENCY', '16'))
GPU_MEM = float(os.environ.get('GPU_MEMORY_UTILIZATION', '0.7'))   # leaves ~30% for Demucs (task "separate")
MAX_LINES = int(os.environ.get('MAX_LINES', '400'))
# Owner's spelling test 2026-11-30: every voice read အံ့သြ as "အံ့သာ" (4/4 wrong), the letter ဩ was right 4/4.
RESPELL = [('သြ', 'ဩ')]

def respell(text):
    for a, b in RESPELL:
        text = text.replace(a, b)
    return text

loop = asyncio.new_event_loop()          # the engine's async pool lives on its own loop in a background thread
server = None; sample_rate = None; voices = {}; jobs_done = 0

def run(coro, timeout=None):
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)

async def _start():
    global server, sample_rate
    from nanovllm_voxcpm import VoxCPM
    server = VoxCPM.from_pretrained(model=MODEL, max_num_batched_tokens=8192, max_num_seqs=CONCURRENCY,
                                    max_model_len=4096, gpu_memory_utilization=GPU_MEM, enforce_eager=False, devices=[0])
    await server.wait_for_ready()
    sample_rate = int((await server.get_model_info())['sample_rate'])
    buf = []
    async for c in server.generate(target_text='မင်္ဂလာပါ။', seed=1): buf.append(c)   # warm-up / compile

async def _voice(key, wav, text):
    if key not in voices:                 # encode once per worker, reuse for every later job
        voices[key] = (await server.add_prompt(wav, 'wav', text), await server.encode_latents(wav, 'wav'))
    return voices[key]

def load_voice(v):
    if isinstance(v, str):
        if not v.replace('_', '').replace('-', '').isalnum(): raise ValueError('bad voice id')
        base = os.path.join(VOICE_DIR, v)
        if not os.path.exists(base + '.wav'): raise ValueError(f'unknown voice {v}')
        return v, open(base + '.wav', 'rb').read(), open(base + '.txt', encoding='utf-8').read().strip()
    wav = base64.b64decode(v['wav_b64']); text = (v.get('text') or '').strip()
    if not text: raise ValueError('voice.text (exact words of the reference clip) is required')
    return 'up_' + hashlib.sha1(wav + text.encode()).hexdigest(), wav, text

def encode(wav, fmt):
    b = io.BytesIO()
    if fmt == 'wav': sf.write(b, wav, sample_rate, format='WAV', subtype='PCM_16')
    else: sf.write(b, wav, sample_rate, format='OGG', subtype='OPUS')
    return base64.b64encode(b.getvalue()).decode()

async def _job(inp):
    lines, cfg, fmt = inp['lines'], float(inp.get('cfg_value', 2.0)), inp.get('format', 'ogg')
    mode = inp.get('mode', 'A')
    if mode not in ('A', 'B', 'C'): raise ValueError('mode must be A, B or C')
    if not lines or len(lines) > MAX_LINES: raise ValueError(f'1..{MAX_LINES} lines per job')
    clones = {}
    async def clone_of(v):                # every voice of the job encoded once (and cached by the worker)
        key, wav, text = load_voice(v)
        if key not in clones:
            pid, lat = await _voice(key, wav, text)
            clones[key] = {'A': dict(ref_audio_latents=lat), 'B': dict(prompt_id=pid), 'C': dict(prompt_id=pid, ref_audio_latents=lat)}[mode]
        return clones[key]
    per_line = [await clone_of(ln['voice'] if ln.get('voice') else inp['voice']) for ln in lines]
    sem = asyncio.Semaphore(CONCURRENCY)
    async def one(i, ln):
        style = (ln.get('style') or '').strip()
        text = respell(ln['text'])
        target = f'({style}){text}' if style else text
        async with sem:
            buf = []
            async for c in server.generate(target_text=target, cfg_value=cfg, seed=int(ln.get('seed', i)), **per_line[i]):
                buf.append(c)
        w = np.concatenate(buf, axis=0).astype(np.float32)
        return {'id': str(ln.get('id', i)), 'audio_b64': encode(w, fmt), 'seconds': round(len(w) / sample_rate, 3)}
    t = time.time(); clips = await asyncio.gather(*(one(i, ln) for i, ln in enumerate(lines)))
    return clips, time.time() - t

demucs_model = None

def separate(inp):
    """Demucs htdemucs on the GPU: speech removed, music + effects uploaded back (Opus 160k)."""
    global demucs_model
    import subprocess, tempfile, urllib.request, torch
    from demucs.apply import apply_model
    if demucs_model is None:
        from demucs.pretrained import get_model
        demucs_model = get_model('htdemucs').cuda().eval()
    with tempfile.TemporaryDirectory() as d:
        src, out_wav, out = os.path.join(d, 'in'), os.path.join(d, 'music.wav'), os.path.join(d, 'music.ogg')
        with urllib.request.urlopen(inp['audio_url'], timeout=120) as r, open(src, 'wb') as f:
            f.write(r.read())
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vn', '-ac', '2', '-ar', '44100', '-f', 'f32le', '-'],
                             capture_output=True)
        if raw.returncode: raise ValueError(f'ffmpeg could not read the audio: {raw.stderr.decode(errors="replace")[-300:]}')
        stereo = np.frombuffer(raw.stdout, dtype=np.float32).reshape(-1, 2)
        t = time.time()
        x = torch.from_numpy(stereo.T.copy()).cuda()
        ref = x.mean(0); x = (x - ref.mean()) / (ref.std() + 1e-8)          # same normalisation as demucs' own CLI
        with torch.no_grad():
            stems = apply_model(demucs_model, x[None], device='cuda', split=True, overlap=0.25, progress=False)[0]
        stems = stems * (ref.std() + 1e-8) + ref.mean()
        music = stems.sum(0) - stems[demucs_model.sources.index('vocals')]
        torch.cuda.synchronize(); gpu = time.time() - t
        sf.write(out_wav, np.clip(music.T.cpu().numpy(), -1, 1), 44100, subtype='PCM_16')   # (libsndfile's OGG writer crashes on long audio)
        del x, stems, music; torch.cuda.empty_cache()
        enc = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', out_wav, '-c:a', 'libopus', '-b:a', '160k', out], capture_output=True)
        if enc.returncode: raise ValueError(f'ffmpeg could not encode: {enc.stderr.decode(errors="replace")[-300:]}')
        req = urllib.request.Request(inp['upload_url'], data=open(out, 'rb').read(), method='PUT',
                                     headers={'Content-Type': 'audio/ogg'})
        urllib.request.urlopen(req, timeout=300).read()
    return {'seconds': round(len(stereo) / 44100, 1), 'gpu_seconds': round(gpu, 2)}

def handler(job):
    global jobs_done
    task = (job.get('input') or {}).get('task', 'voice')
    if task == 'warmup':
        return {'ready': server is not None}
    if task == 'separate':
        try:
            return separate(job['input'])
        except (ValueError, KeyError, TypeError) as e:
            return {'error': f'bad input: {e}'}
        except Exception as e:
            return {'error': f'separation failed: {str(e)[:300]}'}
    try:
        clips, secs = run(_job(job['input']), timeout=900)
    except (ValueError, KeyError, TypeError) as e:
        return {'error': f'bad input: {e}'}
    jobs_done += 1
    return {'clips': clips, 'sample_rate': sample_rate, 'format': job['input'].get('format', 'ogg'),
            'gpu_seconds': round(secs, 2), 'audio_seconds': round(sum(c['seconds'] for c in clips), 1),
            'warm': jobs_done > 1, 'voices_per_line': True}

if __name__ == '__main__':      # required: the engine spawns worker processes that re-import this file
    threading.Thread(target=loop.run_forever, daemon=True).start()
    t = time.time(); run(_start()); print(f'model ready in {time.time()-t:.1f}s, {sample_rate} Hz', flush=True)
    import runpod
    runpod.serverless.start({'handler': handler})
