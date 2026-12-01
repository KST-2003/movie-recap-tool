"""Does ညီမ come out as "ညီမိ"? (owner 2026-12-01: take 1 of PPL-06, ROM-01, HIS-06, FAN-01 said ညီမိ in the voice library.)
Voices: the 9 approved narrators (baked in the endpoint) + those 4 take-1 clips sent as reference clips (mode A).
Variants: original, split syllables (ညီ မ), space after. 2 seeds each. Writes ~/Downloads/nyima_test/index.html.
  RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 nyima_test.py"""
import base64, html, json, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY, EP = os.environ['RUNPOD_API_KEY'], os.environ['RUNPOD_ENDPOINT_ID']
LIB = os.path.expanduser('~/Downloads/voices')
OUT = os.path.expanduser('~/Downloads/nyima_test')
OLD_REF = "ဒီဇာတ်လမ်းလေးက ရိုးရိုးလေးနဲ့ စခဲ့ပေမယ့် နောက်ပိုင်းမှာတော့ အံ့သြစရာတွေ အများကြီး ဖြစ်လာပါတယ်။"   # what the library REF clips say
REST = ' ဝက်ပေါင်ကို အငမ်းမရ စားနေတယ်။'
VARIANTS = [('n1', 'original: ညီမဖြစ်သူက', 'ညီမဖြစ်သူက' + REST),
            ('n2', 'split: ညီ မ ဖြစ်သူက', 'ညီ မ ဖြစ်သူက' + REST),
            ('n3', 'space after: ညီမ ဖြစ်သူက', 'ညီမ ဖြစ်သူက' + REST)]
SEEDS = [1, 2]
VOICES = [f'NAR-0{i}' for i in range(1, 10)] + ['PPL-06_s1', 'ROM-01_s1', 'HIS-06_s1', 'FAN-01_s1']

def call(path, data=None):
    req = urllib.request.Request(f'https://api.runpod.ai/v2/{EP}/{path}', data=json.dumps(data).encode() if data else None,
                                 headers={'Authorization': f'Bearer {KEY}', 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=120))

def run(voice):
    v = voice if voice.startswith('NAR') else {'wav_b64': base64.b64encode(open(f'{LIB}/{voice}_REF.wav', 'rb').read()).decode(), 'text': OLD_REF}
    lines = [{'id': f'{vid}_s{s}', 'text': t, 'seed': s} for vid, _, t in VARIANTS for s in SEEDS]
    job = call('run', {'input': {'voice': v, 'mode': 'A', 'format': 'ogg', 'lines': lines}})
    while True:
        st = call(f'status/{job["id"]}')
        if st['status'] in ('COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT'): break
        time.sleep(1.5)
    if st['status'] != 'COMPLETED' or 'error' in (st.get('output') or {}):
        return f'{voice}: {st["status"]} {st.get("error") or st.get("output")}'
    for c in st['output']['clips']:
        open(f"{OUT}/{voice}_{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
    return f'{voice}: ok'

os.makedirs(OUT, exist_ok=True)
t = time.time()
with ThreadPoolExecutor(6) as ex:
    for r in ex.map(run, VOICES): print(r, flush=True)
print(f'all in {time.time() - t:.0f}s')
h = ['<!doctype html><meta charset="utf-8"><title>ညီမ test</title><style>body{font:15px system-ui;margin:20px;max-width:1000px}'
     '.v{border:1px solid #ddd;border-radius:8px;padding:8px;margin:8px 0}audio{height:32px;vertical-align:middle}</style>',
     '<h1>ညီမ test</h1><p>Listen to the FIRST word. Mark <b>Bad</b> on every clip that says ညီမိ, then Submit.</p>']
for voice in VOICES:
    h.append(f'<div class="v"><b>{voice}</b>' + (' (in the app)' if voice.startswith('NAR') else ' (library take 1, cloned)'))
    for vid, what, _ in VARIANTS:
        h.append(f'<div>{html.escape(what)}: ' + ''.join(f'<audio controls preload="none" src="{voice}_{vid}_s{s}.ogg"></audio>' for s in SEEDS) + '</div>')
    h.append('</div>')
open(f'{OUT}/index.html', 'w', encoding='utf-8').write('\n'.join(h))
