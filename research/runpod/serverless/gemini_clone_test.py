"""Can the GPU voice (VoxCPM2, mode A clone) sound like the 30 Gemini voices? (owner 2026-12-01: ADDITIONAL character voices
for set B, the 9 narrators stay.) Reference = the app's existing Gemini sample of each voice (backend/voice_samples/<name>.wav,
~4 s, text = voices.SAMPLE_TEXT). 3 test lines per voice. Also first checks that the endpoint voices mixed per-line voices.
Writes ~/Downloads/gemini_clone_test/index.html (Gemini sample next to its GPU clone; Good/Bad via research/add_review.py).
  RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 gemini_clone_test.py <path to backend/>"""
import base64, html, json, os, re, shutil, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY, EP = os.environ['RUNPOD_API_KEY'], os.environ['RUNPOD_ENDPOINT_ID']
BACKEND = sys.argv[1]
OUT = os.path.expanduser('~/Downloads/gemini_clone_test')
SAMPLE_TEXT = "မင်္ဂလာပါ၊ ဒီဗီဒီယိုကို မြန်မာလို ပြန်ပြောပြထားတာပါ။"     # = backend/voices.SAMPLE_TEXT (what every sample says)
LINES = [('narr', 'ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။'),
         ('talk', 'မင်း ဘာလို့ ဒီနေရာကို တစ်ယောက်တည်း လာခဲ့တာလဲ၊ ငါ အရမ်း စိတ်ပူနေတာ သိလား။'),
         ('calm', 'ကျေးဇူးပါ၊ မနက်ဖြန် ကျွန်တော် ပြန်လာခဲ့ပါ့မယ်။')]
SEED = 1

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

# 1. the rebuilt endpoint: one job, two baked-in voices
st = job({'mode': 'A', 'format': 'ogg', 'voice': 'NAR-01',
          'lines': [{'id': 'm', 'text': LINES[2][1], 'seed': 1, 'voice': 'NAR-01'},
                    {'id': 'f', 'text': LINES[2][1], 'seed': 1, 'voice': 'NAR-02'}]})
out = st.get('output') or {}
os.makedirs(OUT, exist_ok=True)
for c in out.get('clips') or []:
    open(f"{OUT}/_mixed_{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
print('mixed-voice job:', st['status'], 'voices_per_line =', out.get('voices_per_line'), 'gpu_s', out.get('gpu_seconds'), flush=True)
if not out.get('voices_per_line'):
    sys.exit('endpoint is still the old image: stop')

# 2. the 30 Gemini voices as reference clips
src = open(f'{BACKEND}/../frontend/src/voiceNames.js', encoding='utf-8').read()
names = {n: (my, la) for n, my, la in re.findall(r"^\s*(\w+):\s*\['([^']*)',\s*'([^']*)'\]", src, re.M)}
tags = json.load(open(f'{BACKEND}/voice_tags.json', encoding='utf-8'))
VOICES = sorted(tags, key=lambda v: (tags[v]['gender'], v))
gpu = []

def run(v):
    shutil.copy(f'{BACKEND}/voice_samples/{v}.wav', f'{OUT}/{v}_gemini.wav')
    ref = {'wav_b64': base64.b64encode(open(f'{BACKEND}/voice_samples/{v}.wav', 'rb').read()).decode(), 'text': SAMPLE_TEXT}
    st = job({'voice': ref, 'mode': 'A', 'format': 'ogg', 'lines': [{'id': i, 'text': t, 'seed': SEED} for i, t in LINES]})
    o = st.get('output') or {}
    if st['status'] != 'COMPLETED' or 'error' in o:
        return f'{v}: {st["status"]} {st.get("error") or o.get("error")}'
    gpu.append(o.get('gpu_seconds') or 0)
    for c in o['clips']:
        open(f"{OUT}/{v}_{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
    return f'{v}: ok'

t = time.time()
with ThreadPoolExecutor(2) as ex:      # 2 at a time: stays on 1-2 workers (each extra worker = billed start + idle)
    for r in ex.map(run, VOICES): print(r, flush=True)
print(f'30 voices in {time.time() - t:.0f}s, GPU work {sum(gpu):.1f}s')

h = ['<!doctype html><meta charset="utf-8"><title>Gemini voices cloned on the GPU</title><style>body{font:15px system-ui;margin:20px;max-width:1100px}'
     '.v{border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:8px 0}.t{color:#666;font-size:13px}audio{height:32px;vertical-align:middle}'
     'h2{margin-top:28px}</style>',
     '<h1>Gemini voices cloned on the GPU</h1>',
     '<p>Each row: the <b>Gemini sample</b> (original, set A), then the same voice <b>cloned on the GPU</b> reading 3 lines '
     '(story / talking / calm). Mark a GPU clip <b>Good</b> when it sounds like the same person AND the Burmese is clear. Then Submit.</p>',
     '<p>Endpoint check: one job with two voices: <audio controls preload="none" src="_mixed_m.ogg"></audio> NAR-01 (male) '
     '<audio controls preload="none" src="_mixed_f.ogg"></audio> NAR-02 (female)</p>']
for g in ('female', 'male'):
    h.append(f'<h2>{g.title()}</h2>')
    for v in (x for x in VOICES if tags[x]['gender'] == g):
        my, la = names.get(v, ('', ''))
        tg = tags[v]
        h.append(f'<div class="v"><b>{html.escape(la or v)}</b> {html.escape(my)} <span class="t">({v} · {tg.get("age","")} · '
                 f'{html.escape(tg.get("timbre",""))} · {tg.get("google_style","")})</span><br>'
                 f'Gemini: <audio controls preload="none" src="{v}_gemini.wav"></audio> &nbsp; GPU: '
                 + ''.join(f'<audio controls preload="none" src="{v}_{i}.ogg"></audio>' for i, _ in LINES) + '</div>')
open(f'{OUT}/index.html', 'w', encoding='utf-8').write('\n'.join(h))
print('page:', f'{OUT}/index.html')
