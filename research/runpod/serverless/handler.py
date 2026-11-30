"""RunPod Serverless worker: voices ALL lines of one video in one job, 16 at a time, every line cloned from one reference voice.

input = {
  "lines": [{"id": "1", "text": "<Burmese>", "style": "", "seed": 1}, ...],   # style = optional "(...)" prefix, e.g. "shouting angrily"
  "voice": "f_warm_s2"                       # a voice baked into /voices (f_warm_s2.wav + f_warm_s2.txt = its exact text)
        | {"wav_b64": "...", "text": "..."}, # or a reference clip sent with the job
  "mode": "A",                               # A = copy the voice only (best clarity 0.99 in tests), B = continue the clip, C = both
  "cfg_value": 2.0, "format": "ogg"          # ogg (Opus, small) | wav
}
output = {"clips": [{"id", "audio_b64", "seconds"}], "sample_rate", "format", "gpu_seconds", "audio_seconds", "warm"}
"""
import asyncio, base64, hashlib, io, os, threading, time
import numpy as np, soundfile as sf

MODEL = os.environ.get('MODEL_DIR', 'openbmb/VoxCPM2')
VOICE_DIR = os.environ.get('VOICE_DIR', '/voices')
CONCURRENCY = int(os.environ.get('CONCURRENCY', '16'))
GPU_MEM = float(os.environ.get('GPU_MEMORY_UTILIZATION', '0.9'))
MAX_LINES = int(os.environ.get('MAX_LINES', '400'))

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
    key, wav, text = load_voice(inp['voice'])
    pid, lat = await _voice(key, wav, text)
    lines, cfg, fmt = inp['lines'], float(inp.get('cfg_value', 2.0)), inp.get('format', 'ogg')
    mode = inp.get('mode', 'A')
    clone = {'A': dict(ref_audio_latents=lat), 'B': dict(prompt_id=pid), 'C': dict(prompt_id=pid, ref_audio_latents=lat)}[mode]
    if not lines or len(lines) > MAX_LINES: raise ValueError(f'1..{MAX_LINES} lines per job')
    sem = asyncio.Semaphore(CONCURRENCY)
    async def one(i, ln):
        style = (ln.get('style') or '').strip()
        target = f'({style}){ln["text"]}' if style else ln['text']
        async with sem:
            buf = []
            async for c in server.generate(target_text=target, cfg_value=cfg, seed=int(ln.get('seed', i)), **clone):
                buf.append(c)
        w = np.concatenate(buf, axis=0).astype(np.float32)
        return {'id': str(ln.get('id', i)), 'audio_b64': encode(w, fmt), 'seconds': round(len(w) / sample_rate, 3)}
    t = time.time(); clips = await asyncio.gather(*(one(i, ln) for i, ln in enumerate(lines)))
    return clips, time.time() - t

def handler(job):
    global jobs_done
    try:
        clips, secs = run(_job(job['input']), timeout=900)
    except (ValueError, KeyError, TypeError) as e:
        return {'error': f'bad input: {e}'}
    jobs_done += 1
    return {'clips': clips, 'sample_rate': sample_rate, 'format': job['input'].get('format', 'ogg'),
            'gpu_seconds': round(secs, 2), 'audio_seconds': round(sum(c['seconds'] for c in clips), 1),
            'warm': jobs_done > 1}

if __name__ == '__main__':      # required: the engine spawns worker processes that re-import this file
    threading.Thread(target=loop.run_forever, daemon=True).start()
    t = time.time(); run(_start()); print(f'model ready in {time.time()-t:.1f}s, {sample_rate} Hz', flush=True)
    import runpod
    runpod.serverless.start({'handler': handler})
