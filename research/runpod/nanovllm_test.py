"""VoxCPM2 on nano-vllm-voxcpm: speed (1 at a time, 4/8/16 at once, a ~10-min video's worth of lines) + voices.
Run on a CUDA GPU pod:  python nanovllm_test.py   ->  results.zip (clips + report.txt)."""
import asyncio, os, shutil, time
import numpy as np, soundfile as sf
from nanovllm_voxcpm import VoxCPM

LINES = [
 "မင်္ဂလာပါ။ ဒီနေ့ ကျွန်တော်တို့ ရုပ်ရှင်ကားတစ်ကား အကြောင်း ပြောပြပါမယ်။",
 "သူမက တံခါးကို ဖွင့်လိုက်တဲ့အခါ အခန်းထဲမှာ ဘယ်သူမှ မရှိတော့ဘူး။ ဒါပေမယ့် စားပွဲပေါ်မှာ စာတစ်စောင် ချန်ထားခဲ့တယ်။",
 "မလုပ်ပါနဲ့! ကျွန်တော့်ကို လွှတ်ပေးပါ! ဒီအတွက် မင်းနောင်တရရလိမ့်မယ်!",
 "နှစ်ပေါင်းများစွာ ကြာပြီးနောက်မှာတော့ သူတို့နှစ်ယောက် ပြန်ဆုံကြပြီး အရင်ကလို ပြုံးပြုံးရွှင်ရွှင် စကားပြောခဲ့ကြတယ်။",
 "ညီအစ်မနှစ်ယောက်က ကြင်ဖက်ရွေးပွဲမှာ အခွင့်အရေးပျက်အောင် လုပ်ကြတယ်။",
 "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။",
 "စားသောက်ပုံယဉ်ကျေးမှု ဆိုးလေလေ ဘယ်သူမှ မရွေးလေလေ ဖြစ်မယ်လို့ သူတို့တွေ ထင်ထားကြတယ်။",
]
NARRATOR = "Adult man, deep warm storyteller voice, calm and engaging"
VOICES = {
 'narrator_female': 'Young woman, warm and clear storyteller voice, natural pace',
 'narrator_male': NARRATOR,
 'old_man': 'Elderly man around 70, low, slow and slightly hoarse',
 'child': 'Small child about 7 years old, high-pitched and playful',
 'villain': 'Cold menacing man, low raspy voice, slow and threatening',
}
EMOTIONS = {
 'angry': ('furious, shouting angrily', LINES[2]),
 'sad': ('sad, crying softly, slow', "ကျွန်တော် သူ့ကို နောက်ဆုံးအကြိမ် မတွေ့လိုက်ရတော့ဘူး။"),
 'happy': ('very happy and excited, laughing', "ဟုတ်လား! တကယ်ပဲ အောင်မြင်သွားပြီပေါ့!"),
}
VIDEO_LINES = 96          # ~ a 10-minute recap has about 100 voice lines
CONCURRENCY = 16
OUT = 'out'
report = []
def log(s): print(s, flush=True); report.append(s)

async def gen(server, text, style=NARRATOR, seed=42):
    buf = []
    async for chunk in server.generate(target_text=f'({style}){text}' if style else text, cfg_value=2.0, seed=seed):
        buf.append(chunk)
    return np.concatenate(buf, axis=0).astype(np.float32)

async def batch(server, items, limit, sr, tag, save=False):
    sem = asyncio.Semaphore(limit); audio = [0.0]
    async def one(i, text, style):
        async with sem:
            wav = await gen(server, text, style, seed=i)
            audio[0] += len(wav) / sr
            if save: sf.write(f'{OUT}/{tag}_{i:03d}.wav', wav, sr)
    t = time.time(); await asyncio.gather(*(one(i, tx, st) for i, (tx, st) in enumerate(items))); wall = time.time() - t
    log(f'{tag:22} {len(items):3d} lines, {limit:2d} at once: {audio[0]:6.1f}s audio in {wall:6.1f}s wall = {audio[0]/wall:6.1f}x real time')
    return wall, audio[0]

async def main():
    os.makedirs(OUT, exist_ok=True)
    t = time.time()
    server = VoxCPM.from_pretrained(model='openbmb/VoxCPM2', max_num_batched_tokens=8192, max_num_seqs=CONCURRENCY,
                                    max_model_len=4096, gpu_memory_utilization=0.9, enforce_eager=False, devices=[0])
    await server.wait_for_ready()
    sr = int((await server.get_model_info())['sample_rate'])
    log(f'model loaded + ready in {time.time()-t:.0f}s (first run includes download), sample rate {sr}')
    await gen(server, LINES[0])  # warm-up

    log('\n== 1. speed ==')
    items = [(l, NARRATOR) for l in LINES]
    for n in (1, 4, 8, 16):
        await batch(server, (items * 3)[:max(n * 2, 7)], n, sr, f'concurrency_{n}')
    video = [(LINES[i % len(LINES)], NARRATOR) for i in range(VIDEO_LINES)]
    wall, audio = await batch(server, video, CONCURRENCY, sr, 'video_10min', save=False)
    gpu_hr = float(os.environ.get('GPU_USD_PER_HOUR', '0.89'))
    per_video = wall / 3600 * gpu_hr
    log(f'-> one {audio/60:.1f}-min video of voice = {wall:.0f}s GPU = ${per_video:.4f} (~{per_video*35:.2f} THB) at ${gpu_hr}/h, '
        f'if the GPU is busy all the time (serverless idle / cold start not counted)')

    log('\n== 2. designed voices (2 lines each) ==')
    vitems = [(LINES[j], st) for st in VOICES.values() for j in (0, 5)]
    names = [f'{v}_{j}' for v in VOICES for j in (0, 5)]
    for (text, st), name in zip(vitems, names):
        sf.write(f'{OUT}/voice_{name}.wav', await gen(server, text, st), sr)
    log(f'{len(names)} clips: voice_*.wav')

    log('\n== 3. emotions (narrator voice) ==')
    for e, (mood, text) in EMOTIONS.items():
        sf.write(f'{OUT}/emotion_{e}.wav', await gen(server, text, f'{NARRATOR}, {mood}'), sr)
    log('emotion_*.wav')

    log('\n== 4. same voice across lines? (design prefix + fixed seed, no cloning) ==')
    for i, l in enumerate(LINES):
        sf.write(f'{OUT}/same_{i}.wav', await gen(server, l, VOICES['narrator_female'], seed=7), sr)
    log('same_*.wav: listen whether it stays one person')

    await server.stop()
    open(f'{OUT}/report.txt', 'w').write('\n'.join(report) + '\n')
    shutil.make_archive('results', 'zip', OUT)
    print('\nDONE -> results.zip (right-click > Download in Jupyter)')

if __name__ == '__main__':   # required: the engine spawns a worker that re-imports this file
    asyncio.run(main())
