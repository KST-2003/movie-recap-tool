"""The 32 Gemini character looks (backend/looks.py: age, creature, machine, animal, mood = a Gemini voice + acting notes) cloned on
the GPU (VoxCPM2 mode A). Reference = backend/look_samples/<id>.wav (text = looks.LOOK_SAMPLE_TEXT). Same 3 lines as
gemini_clone_test.py. Page: ~/Downloads/gemini_clone_test/looks.html (next to the 30-voice page).
  RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 gemini_look_clone_test.py <path to backend/>"""
import base64, html, json, os, shutil, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY, EP = os.environ['RUNPOD_API_KEY'], os.environ['RUNPOD_ENDPOINT_ID']
BACKEND = sys.argv[1]
sys.path.insert(0, BACKEND)
from looks import LOOKS, LOOK_SAMPLE_TEXT                       # noqa: E402
OUT = os.path.expanduser('~/Downloads/gemini_clone_test')
LINES = [('narr', 'ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။'),
         ('talk', 'မင်း ဘာလို့ ဒီနေရာကို တစ်ယောက်တည်း လာခဲ့တာလဲ၊ ငါ အရမ်း စိတ်ပူနေတာ သိလား။'),
         ('calm', 'ကျေးဇူးပါ၊ မနက်ဖြန် ကျွန်တော် ပြန်လာခဲ့ပါ့မယ်။')]
GROUPS = ['age', 'creature', 'machine', 'animal', 'mood']

def call(path, data=None):
    req = urllib.request.Request(f'https://api.runpod.ai/v2/{EP}/{path}', data=json.dumps(data).encode() if data else None,
                                 headers={'Authorization': f'Bearer {KEY}', 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=120))

def job(inp):
    j = call('run', {'input': inp})
    while True:
        st = call(f'status/{j["id"]}')
        if st['status'] in ('COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT'): return st
        time.sleep(1.5)

gpu = []
def run(look):
    lid = look[0]
    src = f'{BACKEND}/look_samples/{lid}.wav'
    shutil.copy(src, f'{OUT}/look_{lid}_gemini.wav')
    ref = {'wav_b64': base64.b64encode(open(src, 'rb').read()).decode(), 'text': LOOK_SAMPLE_TEXT}
    st = job({'voice': ref, 'mode': 'A', 'format': 'ogg', 'lines': [{'id': i, 'text': t, 'seed': 1} for i, t in LINES]})
    o = st.get('output') or {}
    if st['status'] != 'COMPLETED' or 'error' in o:
        return f'{lid}: {st["status"]} {st.get("error") or o.get("error")}'
    gpu.append(o.get('gpu_seconds') or 0)
    for c in o['clips']:
        open(f"{OUT}/look_{lid}_{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
    return f'{lid}: ok'

os.makedirs(OUT, exist_ok=True)
t = time.time()
with ThreadPoolExecutor(2) as ex:
    for r in ex.map(run, LOOKS): print(r, flush=True)
print(f'{len(LOOKS)} looks in {time.time() - t:.0f}s, GPU work {sum(gpu):.1f}s')

h = ['<!doctype html><meta charset="utf-8"><title>Gemini looks cloned on the GPU</title><style>body{font:15px system-ui;margin:20px;max-width:1100px}'
     '.v{border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:8px 0}.t{color:#666;font-size:13px}audio{height:32px;vertical-align:middle}'
     'h2{margin-top:28px}</style>',
     '<h1>Gemini character looks cloned on the GPU</h1>',
     '<p>Each row: the <b>Gemini look sample</b> (a Gemini voice acting a character), then the GPU clone reading 3 lines (story / talking / calm). '
     'Mark a GPU clip <b>Good</b> when the character comes through AND the Burmese is clear. Then Submit. '
     '<a href="index.html">The 30 plain voices are on the other page.</a></p>']
for g in GROUPS:
    h.append(f'<h2>{g.title()}</h2>')
    for lid, grp, label, voice, notes in (l for l in LOOKS if l[1] == g):
        h.append(f'<div class="v"><b>{html.escape(label)}</b> <span class="t">({lid} · base voice {voice} · {html.escape(notes)})</span><br>'
                 f'Gemini: <audio controls preload="none" src="look_{lid}_gemini.wav"></audio> &nbsp; GPU: '
                 + ''.join(f'<audio controls preload="none" src="look_{lid}_{i}.ogg"></audio>' for i, _ in LINES) + '</div>')
open(f'{OUT}/looks.html', 'w', encoding='utf-8').write('\n'.join(h))
print('page:', f'{OUT}/looks.html')
