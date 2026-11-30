"""Design candidate voices for the app's voice library.  python design_voices.py  ->  voices.zip
Per candidate and take (seed): REF = the reference clip (this IS the voice if picked), then 2 story lines CLONED from it,
so you hear how the voice sounds in use. Pick the ones you like by file name (e.g. f_warm_s2) and send the list back."""
import asyncio, html, os, re, shutil
import numpy as np, soundfile as sf
from nanovllm_voxcpm import VoxCPM

REF_LINE = "ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့ဩစရာတွေ အများကြီး ဖြစ်လာပါတယ်။"   # ဩ, not သြ: VoxCPM2 reads သြ as "သာ" (owner, 2026-11-30)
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
# Character voices (same idea as the app's Gemini "looks" in backend/looks.py). VoxCPM2 was trained on human speech, so
# creatures / animals come out as a HUMAN acting the character: listen, keep what works, the rest can get audio effects later.
# Styles only, never a copy of a real actor or a named anime/cartoon character.
CHARACTERS = {
 'c_baby':       'Very young child about 4, high, cute and babyish',
 'c_boy':        'Little boy about 7, bright, excited and fast',
 'c_girl':       'Little girl about 7, sweet and high-pitched',
 'c_teen_boy':   'Teenage boy, voice cracking, restless and moody',
 'c_wise':       'Wise old master, very calm, slow and deep',
 'c_monster':    'Huge monster, extremely deep, growling and rough, menacing',
 'c_giant':      'Giant, enormous slow rumbling voice, very low',
 'c_demon':      'Demon, low, hissing and menacing, evil',
 'c_dragon':     'Ancient dragon, vast, proud, deep and smoky',
 'c_goblin':     'Goblin, squeaky, cackling, sneaky and nasal',
 'c_zombie':     'Zombie, slow, groaning, dragging and hoarse',
 'c_ghost':      'Ghost, eerie, hollow, breathy whisper',
 'c_witch':      'Old witch, raspy, cackling and wicked',
 'c_fairy':      'Tiny fairy, very high, light, tinkling and magical',
 'c_alien':      'Alien, strange, flat and otherworldly, unusual rhythm',
 'c_robot':      'Robot, flat, monotone, mechanical and precise',
 'c_ai':         'AI assistant, calm, smooth, emotionless and polite',
 'c_cat':        'Talking cat, haughty, smug and purring',
 'c_dog':        'Talking dog, eager, happy, panting and friendly',
 'c_critter':    'Small talking animal, squeaky, quick and playful',
 'c_bird':       'Little bird, chirpy, high and very fast-talking',
 'c_fox':        'Sly fox, smooth, sneaky and scheming',
 'c_bear':       'Big bear, gruff, slow and very low',
 'c_villain':    'Cold villain, quiet, calm and menacing',
 'c_hero':       'Brave hero, firm, strong and determined',
 'c_whisper':    'Close breathy whisper, secretive',
 'c_drunk':      'Drunk man, slurred, rambling and slow',
 'c_sleepy':     'Sleepy person, slow, yawning, half asleep',
 'c_trailer':    'Dramatic movie-trailer announcer, deep, loud and epic',
 'c_anime_girl': 'Anime-style heroine, very bright, high, cute and energetic',
 'c_anime_boy':  'Anime-style young hero, passionate, clear and energetic',
 'c_cartoon':    'Cartoon character, exaggerated, bouncy and funny',
}
CANDIDATES.update(CHARACTERS)

# --- Voice catalogue (optional): voice_catalog.tsv next to this script is ADDED to the built-in lists above. ---
# One voice per line, copied from the spreadsheet (tab separated, or 2+ spaces between columns):
#   Name  Group  Description  Kind  Gender(F/M/N)  Age  Priority  Status  ID
# Lines without 9 columns (header, blank) are skipped. Each voice is made TAKES times (env, default 2).
CATALOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voice_catalog.tsv')
INFO = {}   # id -> row (for the listening page)
def load_catalog(path):
    out = {}
    for raw in open(path, encoding='utf-8'):
        cols = [c.strip() for c in re.split(r'\t|\s{2,}', raw.strip()) if c.strip()]
        if len(cols) < 9 or cols[0].lower() in ('name', 'voice label') or cols[8].upper() == 'ID': continue
        name, group, desc, kind, gender, age, prio, status, vid = cols[:9]
        vid = re.sub(r'[^A-Za-z0-9_-]', '_', vid)
        if vid in out: print('duplicate id, skipped:', vid); continue
        out[vid] = f'{name}: {desc}'
        INFO[vid] = dict(name=name, group=group, desc=desc, kind=kind, gender=gender, age=age, prio=prio)
    return out
if os.path.exists(CATALOG):
    _cat = load_catalog(CATALOG)
    CANDIDATES.update(_cat)
    print(f'catalogue: {len(_cat)} voices from voice_catalog.tsv, {len(CANDIDATES)} voices in total')

# --- Tones (optional): voice_tones.tsv = "Tone<TAB>style words". Each tone is said by TONE_VOICES (cloned from their take 1)
# at two strengths (cfg 2.0 and 3.0), so we hear which tones work and whether a stronger cfg helps (angry was too weak).
TONES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voice_tones.tsv')
TONES = {}
if os.path.exists(TONES_FILE):
    for raw in open(TONES_FILE, encoding='utf-8'):
        cols = [c.strip() for c in raw.rstrip('\n').split('\t')]
        if cols and cols[0]: TONES[cols[0]] = cols[1] if len(cols) > 1 else ''
TONE_VOICES = [v for v in os.getenv('TONE_VOICES', 'NAR-01,NAR-02').split(',') if v]
TONE_LINE = "ငါ မင်းကို ဒီနေရာမှာ တွေ့လိမ့်မယ်လို့ တကယ် မထင်ထားခဲ့ဘူး။"   # "I really didn't expect to meet you here."
TONE_CFGS = [2.0, 3.0]
def tone_file(vid, tname, cfg): return f"tone_{vid}_{re.sub(r'[^A-Za-z0-9]+', '_', tname)}_cfg{cfg:g}.ogg"
TAKES = int(os.getenv('TAKES', '2'))   # takes per voice (built-in and catalogue)
SEEDS = list(range(1, TAKES + 1))
def seeds_for(vid): return SEEDS
OUT = 'voices_out'

def page():
    """index.html: every voice with its players, grouped, so the zip can be listened to in a browser."""
    groups = {}
    for vid, desc in CANDIDATES.items():
        groups.setdefault(INFO.get(vid, {}).get('group') or ('Characters' if vid.startswith('c_') else 'Voices'), []).append(vid)
    h = ['<!doctype html><meta charset="utf-8"><title>Voice candidates</title><style>body{font:14px system-ui;margin:20px;max-width:1100px}'
         'h2{margin-top:28px}.v{border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:6px 0}.d{color:#555}'
         'audio{height:32px;vertical-align:middle;margin:2px 6px 2px 0}b{font-family:monospace}</style>',
         f'<h1>Voice candidates ({sum(len(seeds_for(v)) for v in CANDIDATES)})</h1><p>REF = the voice itself (what the app would copy). try1 / try2 = story lines read in that voice.</p>']
    for g, ids in groups.items():
        h.append(f'<h2>{html.escape(g)} ({len(ids)})</h2>')
        for vid in ids:
            i = INFO.get(vid, {})
            meta = ' · '.join(x for x in (i.get('gender'), i.get('age'), i.get('kind'), i.get('prio')) if x)
            h.append(f'<div class="v"><b>{html.escape(vid)}</b> {html.escape(i.get("name", ""))} <span class="d">{html.escape(i.get("desc") or CANDIDATES[vid])} {html.escape(meta)}</span>')
            for sd in seeds_for(vid):
                n = f'{vid}_s{sd}'
                h.append(f'<div>take {sd}: ' + ''.join(f'<audio controls preload="none" src="{n}_{k}"></audio>' for k in ('REF.wav', 'try1.ogg', 'try2.ogg')) + '</div>')
            h.append('</div>')
    tv = [v for v in TONE_VOICES if v in CANDIDATES]
    if TONES and tv:
        h.append(f'<h2 id="tones">Tones ({len(TONES)})</h2><p>Line: {html.escape(TONE_LINE)} &mdash; cfg 2 = normal, cfg 3 = stronger</p>')
        for t, w in TONES.items():
            h.append(f'<div class="v"><b>{html.escape(t)}</b> <span class="d">{html.escape(w or "(no style words)")}</span>')
            for v in tv:
                h.append(f'<div>{html.escape(v)}: ' + ''.join(f'cfg {c:g} <audio controls preload="none" src="{tone_file(v, t, c)}"></audio>' for c in TONE_CFGS) + '</div>')
            h.append('</div>')
    open(f'{OUT}/index.html', 'w', encoding='utf-8').write('\n'.join(h))

async def gen(server, text, seed, cfg=2.0, **kw):
    buf = []
    async for c in server.generate(target_text=text, cfg_value=cfg, seed=seed, **kw): buf.append(c)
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
            sf.write(f'{OUT}/{name}_REF.wav', ref, sr, subtype='PCM_16')
        wav = open(f'{OUT}/{name}_REF.wav', 'rb').read()
        lat = await server.encode_latents(wav, 'wav')
        for i, line in enumerate(TRY):
            async with sem:
                sf.write(f'{OUT}/{name}_try{i+1}.ogg', await gen(server, line, i, ref_audio_latents=lat), sr, format='OGG', subtype='VORBIS')  # mode A = what the endpoint uses
        print('done', name, flush=True)
    await asyncio.gather(*(one(v, d, s) for v, d in CANDIDATES.items() for s in seeds_for(v)))
    async def tone(vid, tname, words, cfg):
        wav = open(f'{OUT}/{vid}_s1_REF.wav', 'rb').read()
        lat = await server.encode_latents(wav, 'wav')
        text = f'({words}){TONE_LINE}' if words else TONE_LINE
        async with sem:
            sf.write(f'{OUT}/' + tone_file(vid, tname, cfg), await gen(server, text, 1, cfg=cfg, ref_audio_latents=lat), sr,
                     format='OGG', subtype='VORBIS')
    tv = [v for v in TONE_VOICES if v in CANDIDATES]
    if TONES and tv:
        await asyncio.gather(*(tone(v, t, w, c) for v in tv for t, w in TONES.items() for c in TONE_CFGS))
        print(f'tones done: {len(TONES)} tones x {len(tv)} voices x {len(TONE_CFGS)} strengths', flush=True)
    open(f'{OUT}/descriptions.txt', 'w', encoding='utf-8').write('\n'.join(f'{k}: {v}' for k, v in CANDIDATES.items()) + f'\n\nreference text: {REF_LINE}\n')
    page()
    shutil.make_archive('voices', 'zip', OUT)
    print(f'\nDONE -> voices.zip ({sum(len(seeds_for(v)) for v in CANDIDATES)} candidate voices)')
    await server.stop()   # last: on 2026-11-30 the run seemed to stop here before the page was written

if __name__ == '__main__':
    asyncio.run(main())
