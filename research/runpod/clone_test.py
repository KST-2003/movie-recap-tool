"""VoxCPM2 + nano-vllm-voxcpm: does CLONING keep one voice across lines?  python clone_test.py  ->  clone_results.zip
Reference per voice: uses ref_female.wav / ref_male.wav if you uploaded them (+ their exact Burmese text in REF_TEXT_*),
otherwise designs one from the description first. Then 7 story lines in 3 cloning modes + emotion on a cloned voice + speed."""
import asyncio, os, shutil, time
import numpy as np, soundfile as sf
from nanovllm_voxcpm import VoxCPM

STORY = [
 "မင်္ဂလာပါ။ ဒီနေ့ ကျွန်တော်တို့ ရုပ်ရှင်ကားတစ်ကား အကြောင်း ပြောပြပါမယ်။",
 "သူမက တံခါးကို ဖွင့်လိုက်တဲ့အခါ အခန်းထဲမှာ ဘယ်သူမှ မရှိတော့ဘူး။ ဒါပေမယ့် စားပွဲပေါ်မှာ စာတစ်စောင် ချန်ထားခဲ့တယ်။",
 "နှစ်ပေါင်းများစွာ ကြာပြီးနောက်မှာတော့ သူတို့နှစ်ယောက် ပြန်ဆုံကြပြီး အရင်ကလို ပြုံးပြုံးရွှင်ရွှင် စကားပြောခဲ့ကြတယ်။",
 "ညီအစ်မနှစ်ယောက်က ကြင်ဖက်ရွေးပွဲမှာ အခွင့်အရေးပျက်အောင် လုပ်ကြတယ်။",
 "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။",
 "စားသောက်ပုံယဉ်ကျေးမှု ဆိုးလေလေ ဘယ်သူမှ မရွေးလေလေ ဖြစ်မယ်လို့ သူတို့တွေ ထင်ထားကြတယ်။",
 "ဒါပေမယ့် သူတို့ မထင်ထားတာက အဲဒီညမှာ အရာအားလုံး ပြောင်းလဲသွားမယ့်အကြောင်းပါပဲ။",
]
REF_LINE = "ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့သြစရာတွေ အများကြီး ဖြစ်လာပါတယ်။"
VOICES = {
 'female': ('Young woman, warm and clear storyteller voice, natural pace', os.environ.get('REF_TEXT_FEMALE', REF_LINE)),
 'male':   ('Adult man, deep warm storyteller voice, calm and engaging',   os.environ.get('REF_TEXT_MALE', REF_LINE)),
}
ANGRY = "မလုပ်ပါနဲ့! ကျွန်တော့်ကို လွှတ်ပေးပါ! ဒီအတွက် မင်းနောင်တရရလိမ့်မယ်!"
OUT = 'clone_out'
report = []
def log(s): print(s, flush=True); report.append(s)

async def gen(server, text, seed=1, **kw):
    buf = []
    async for c in server.generate(target_text=text, cfg_value=2.0, seed=seed, **kw):
        buf.append(c)
    return np.concatenate(buf, axis=0).astype(np.float32)

async def main():
    os.makedirs(OUT, exist_ok=True)
    server = VoxCPM.from_pretrained(model='openbmb/VoxCPM2', max_num_batched_tokens=8192, max_num_seqs=16,
                                    max_model_len=4096, gpu_memory_utilization=0.9, enforce_eager=False, devices=[0])
    await server.wait_for_ready()
    sr = int((await server.get_model_info())['sample_rate'])
    await gen(server, STORY[0])  # warm-up

    for name, (desc, ref_text) in VOICES.items():
        log(f'\n== {name} ==')
        ref_path = f'ref_{name}.wav'
        if os.path.exists(ref_path):
            log(f'using your {ref_path} (text: {ref_text})')
        else:
            sf.write(ref_path, await gen(server, f'({desc}){ref_text}', seed=7), sr)
            log(f'designed reference -> {ref_path}')
        shutil.copy(ref_path, f'{OUT}/{name}_0_REFERENCE.wav')
        wav = open(ref_path, 'rb').read()
        ref_lat = await server.encode_latents(wav, 'wav')
        pid = await server.add_prompt(wav, 'wav', ref_text)
        modes = {
            'A_ref':      dict(ref_audio_latents=ref_lat),                 # timbre only
            'B_prompt':   dict(prompt_id=pid),                             # continue the reference clip
            'C_ref+prompt': dict(prompt_id=pid, ref_audio_latents=ref_lat),  # both (README: most similar)
        }
        for mode, kw in modes.items():
            for i, line in enumerate(STORY):
                sf.write(f'{OUT}/{name}_{mode}_{i}.wav', await gen(server, line, seed=i, **kw), sr)
            log(f'{mode}: {len(STORY)} lines')
        sf.write(f'{OUT}/{name}_D_ref_angry.wav', await gen(server, f'(shouting angrily){ANGRY}', ref_audio_latents=ref_lat), sr)
        sf.write(f'{OUT}/{name}_D_prompt_angry.wav', await gen(server, f'(shouting angrily){ANGRY}', prompt_id=pid), sr)
        log('D: angry line on the cloned voice (ref / prompt)')

        lines = [STORY[i % len(STORY)] for i in range(96)]
        sem = asyncio.Semaphore(16); total = [0.0]
        async def one(i, l):
            async with sem:
                wav = await gen(server, l, seed=i, prompt_id=pid, ref_audio_latents=ref_lat)
                total[0] += len(wav) / sr   # add AFTER the await (x += await ... loses updates)
        t = time.time(); await asyncio.gather(*(one(i, l) for i, l in enumerate(lines))); wall = time.time() - t
        log(f'speed with cloning (C), 96 lines, 16 at once: {total[0]:.0f}s audio in {wall:.1f}s = {total[0]/wall:.1f}x real time')
        await server.remove_prompt(pid)

    await server.stop()
    open(f'{OUT}/report.txt', 'w').write('\n'.join(report) + '\n')
    shutil.make_archive('clone_results', 'zip', OUT)
    print('\nDONE -> clone_results.zip')

if __name__ == '__main__':
    asyncio.run(main())
