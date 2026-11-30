"""GPU tests on ONE real 10-minute film: speech removal with Demucs, transcription with Qwen3-ASR (0.6B and 1.7B).
On a RunPod pod (after `bash audio_setup.sh`):  python audio_tests.py film.flac     (any audio/video file ffmpeg reads)
Writes audio_results/ + audio_results.zip:
  demucs_music.ogg (music + effects, speech removed), demucs_speech.ogg (what was removed),
  asr_<model>.txt (transcript + word timestamps), timings.json (seconds per step, x real time, GPU memory).
Spleeter runs on the Mac (research/spleeter_local.py) for the comparison page (research/sep_page.py)."""
import json, os, shutil, subprocess, sys, time
import numpy as np, soundfile as sf, torch

SRC = sys.argv[1]
OUT = 'audio_results'
ASR_MODELS = os.getenv('ASR_MODELS', 'Qwen/Qwen3-ASR-0.6B,Qwen/Qwen3-ASR-1.7B').split(',')
ALIGNER = os.getenv('ALIGNER', 'Qwen/Qwen3-ForcedAligner-0.6B')   # word timestamps (the app needs timed lines)
os.makedirs(OUT, exist_ok=True)
T = {'source': os.path.basename(SRC), 'gpu': torch.cuda.get_device_name(0)}

def pcm(sr, ch):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', SRC, '-vn', '-ac', str(ch), '-ar', str(sr), '-f', 'f32le', '-'],
                       capture_output=True)
    if r.returncode: raise SystemExit(f'ffmpeg could not read {SRC}: {r.stderr.decode(errors="replace")[-600:]}')
    raw = r.stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, ch)

def save_ogg(path, wav, sr):
    # libsndfile's OGG writer segfaulted on a 15-min file (2026-12-01): write WAV, let ffmpeg make Opus
    tmp = path[:-4] + '.tmp.wav'
    sf.write(tmp, np.clip(wav, -1, 1), sr, subtype='PCM_16')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', tmp, '-c:a', 'libopus', '-b:a', '160k', path], check=True)
    os.remove(tmp)

def mem():
    return round(torch.cuda.max_memory_allocated() / 2**30, 2)

# ---- Demucs (htdemucs): speech removal ----
from demucs.pretrained import get_model
from demucs.apply import apply_model
stereo = pcm(44100, 2)
secs = len(stereo) / 44100
T['seconds_of_audio'] = round(secs, 1)
print(f'audio: {secs:.0f}s', flush=True)
t = time.time(); model = get_model('htdemucs').cuda().eval(); T['demucs_load_s'] = round(time.time() - t, 1)
torch.cuda.reset_peak_memory_stats(); torch.cuda.synchronize()
t = time.time()
x = torch.from_numpy(stereo.T.copy()).cuda()
ref = x.mean(0); x = (x - ref.mean()) / (ref.std() + 1e-8)          # same normalisation as demucs' own CLI
with torch.no_grad():
    stems = apply_model(model, x[None], device='cuda', split=True, overlap=0.25, progress=False)[0]
stems = stems * (ref.std() + 1e-8) + ref.mean()
torch.cuda.synchronize(); dt = time.time() - t
names = model.sources                                               # ['drums', 'bass', 'other', 'vocals']
vocals = stems[names.index('vocals')]
music = stems.sum(0) - vocals
save_ogg(f'{OUT}/demucs_music.ogg', music.T.cpu().numpy(), 44100)
save_ogg(f'{OUT}/demucs_speech.ogg', vocals.T.cpu().numpy(), 44100)
T['demucs_s'] = round(dt, 1); T['demucs_x_real_time'] = round(secs / dt, 1); T['demucs_gpu_mem_gb'] = mem()
print(f'demucs: {dt:.1f}s = {secs / dt:.0f}x real time, GPU memory {mem()} GB', flush=True)
del model, stems, x, vocals, music; torch.cuda.empty_cache()

# ---- Qwen3-ASR: transcription with word timestamps ----
from qwen_asr import Qwen3ASRModel
mono = pcm(16000, 1)[:, 0]
for name in ASR_MODELS:
    tag = name.split('/')[-1]
    torch.cuda.reset_peak_memory_stats()
    t = time.time()
    asr = Qwen3ASRModel.from_pretrained(name, dtype=torch.bfloat16, device_map='cuda:0', max_new_tokens=1024,
                                        forced_aligner=ALIGNER or None,
                                        forced_aligner_kwargs=dict(dtype=torch.bfloat16, device_map='cuda:0'))
    load = time.time() - t
    torch.cuda.synchronize(); t = time.time()
    try:
        res = asr.transcribe(audio=(mono, 16000), return_time_stamps=bool(ALIGNER))
        err = ''
    except Exception as e:                        # timestamps may not support every language: retry without
        print(f'{tag}: with timestamps failed ({e}); retrying without', flush=True)
        res = asr.transcribe(audio=(mono, 16000)); err = str(e)[:300]
    torch.cuda.synchronize(); dt = time.time() - t
    with open(f'{OUT}/asr_{tag}.txt', 'w', encoding='utf-8') as f:
        for r in res:
            f.write(f'language: {getattr(r, "language", "?")}\n\n{getattr(r, "text", r)}\n\n')
            items = getattr(r, 'time_stamps', None) or []
            items = getattr(items, 'items', items)
            if items:
                f.write('--- word timestamps (start - end  text) ---\n')
                for it in items:
                    g = it.get if isinstance(it, dict) else (lambda k, it=it: getattr(it, k, ''))
                    f.write(f'{float(g("start_time") or 0):8.2f} - {float(g("end_time") or 0):8.2f}  {g("text")}\n')
    T[f'asr_{tag}'] = {'load_s': round(load, 1), 'transcribe_s': round(dt, 1), 'x_real_time': round(secs / dt, 1),
                       'gpu_mem_gb': mem(), 'timestamps_error': err}
    print(f'{tag}: {dt:.1f}s = {secs / dt:.0f}x real time, GPU memory {mem()} GB', flush=True)
    del asr; torch.cuda.empty_cache()

json.dump(T, open(f'{OUT}/timings.json', 'w'), indent=1)
shutil.make_archive('audio_results', 'zip', OUT)
print('\nDONE -> audio_results.zip\n' + json.dumps(T, indent=1))
