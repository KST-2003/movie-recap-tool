"""Design candidate voices for the app's voice library.  python design_voices.py  ->  voices.zip
Per candidate and take (seed): REF = the reference clip (this IS the voice if picked), then 2 story lines CLONED from it,
so you hear how the voice sounds in use. Pick the ones you like by file name (e.g. f_warm_s2) and send the list back."""
import asyncio, os, shutil
import numpy as np, soundfile as sf
from nanovllm_voxcpm import VoxCPM

REF_LINE = "ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့သြစရာတွေ အများကြီး ဖြစ်လာပါတယ်။"
TRY = [
 "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။",
 "ဒါပေမယ့် သူတို့ မထင်ထားတာက အဲဒီညမှာ အရာအားလုံး ပြောင်းလဲသွားမယ့်အကြောင်းပါပဲ။",
]
CANDIDATES = {   # id: description (English works best)
 'f_warm':     'Young woman, warm and clear storyteller voice, natural pace',
 'f_bright':   'Young woman in her twenties, bright, friendly and lively',
 'f_soft':     'Woman, soft, calm and gentle, slightly breathy',
 'f_mature':   'Mature woman around 40, confident, smooth and expressive',
 'f_news':     'Professional female news presenter, crisp and clear, steady pace',
 'f_teen':     'Teenage girl, cheerful and playful, slightly fast',
 'f_old':      'Elderly woman around 70, kind, slow and a little shaky',
 'm_warm':     'Adult man, deep warm storyteller voice, calm and engaging',
 'm_young':    'Young man in his twenties, energetic, friendly and clear',
 'm_deep':     'Man with a very deep, rich bass voice, slow and dramatic',
 'm_news':     'Professional male news presenter, crisp, clear and confident',
 'm_gentle':   'Gentle soft-spoken man, kind and calm',
 'm_rough':    'Tough man, slightly raspy, strong and serious',
 'm_old':      'Elderly man around 70, low, slow and slightly hoarse',
 'child':      'Small child about 8 years old, high-pitched and curious',
}
SEEDS = [1, 2, 3]   # 3 takes per description: same words, different voice
OUT = 'voices_out'

async def gen(server, text, seed, **kw):
    buf = []
    async for c in server.generate(target_text=text, cfg_value=2.0, seed=seed, **kw): buf.append(c)
    return np.concatenate(buf, axis=0).astype(np.float32)

async def main():
    os.makedirs(OUT, exist_ok=True)
    server = VoxCPM.from_pretrained(model='openbmb/VoxCPM2', max_num_batched_tokens=8192, max_num_seqs=16,
                                    max_model_len=4096, gpu_memory_utilization=0.9, enforce_eager=False, devices=[0])
    await server.wait_for_ready()
    sr = int((await server.get_model_info())['sample_rate'])
    sem = asyncio.Semaphore(16)
    async def one(vid, desc, seed):
        async with sem:
            name = f'{vid}_s{seed}'
            ref = await gen(server, f'({desc}){REF_LINE}', seed)
            sf.write(f'{OUT}/{name}_REF.wav', ref, sr)
        wav = open(f'{OUT}/{name}_REF.wav', 'rb').read()
        pid = await server.add_prompt(wav, 'wav', REF_LINE)
        lat = await server.encode_latents(wav, 'wav')
        for i, line in enumerate(TRY):
            async with sem:
                sf.write(f'{OUT}/{name}_try{i+1}.wav', await gen(server, line, i, prompt_id=pid, ref_audio_latents=lat), sr)
        await server.remove_prompt(pid)
        print('done', name, flush=True)
    await asyncio.gather(*(one(v, d, s) for v, d in CANDIDATES.items() for s in SEEDS))
    await server.stop()
    open(f'{OUT}/descriptions.txt', 'w').write('\n'.join(f'{k}: {v}' for k, v in CANDIDATES.items()) + f'\n\nreference text: {REF_LINE}\n')
    shutil.make_archive('voices', 'zip', OUT)
    print(f'\nDONE -> voices.zip ({len(CANDIDATES) * len(SEEDS)} candidate voices)')

if __name__ == '__main__':
    asyncio.run(main())
