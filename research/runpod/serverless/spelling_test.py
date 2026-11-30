"""Which spelling does VoxCPM2 read correctly? Sends each variant to the endpoint (2 seeds x 2 voices) and writes
spelling_out/index.html to listen.  Run on the Mac (stdlib only):
  RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 spelling_test.py
Found 2026-11-30: every designed voice read အံ့သြ as "အံ့သာ"; one clip read စာတစ်စောင် as "စတစ်စောင်"; FAN-02 read ညီမ as "ညီမိ"."""
import base64, html, json, os, time, urllib.request
KEY, EP = os.environ['RUNPOD_API_KEY'], os.environ['RUNPOD_ENDPOINT_ID']
VARIANTS = [   # (id, what it tests, text)
 ('a1', 'original: အံ့သြ (သ + ြ)', 'နောက်ပိုင်းမှာတော့ အံ့သြစရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('a2', 'standard letter ဩ: အံ့ဩ', 'နောက်ပိုင်းမှာတော့ အံ့ဩစရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('a3', 'other word: အံ့အားသင့်စရာ', 'နောက်ပိုင်းမှာတော့ အံ့အားသင့်စရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('a4', 'word alone: အံ့ဩစရာ', 'အံ့ဩစရာ။'),
 ('b1', 'original: စာတစ်စောင်', 'စားပွဲပေါ်မှာ စာတစ်စောင် ချန်ထားခဲ့တယ်။'),
 ('b2', 'space: စာ တစ်စောင်', 'စားပွဲပေါ်မှာ စာ တစ်စောင် ချန်ထားခဲ့တယ်။'),
 ('b3', 'other word: စာတစ်ရွက်', 'စားပွဲပေါ်မှာ စာတစ်ရွက် ချန်ထားခဲ့တယ်။'),
 ('d1', 'by sound: အံ့အော', 'နောက်ပိုင်းမှာတော့ အံ့အောစရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('d2', 'by sound, spaced: အံ့ အော', 'နောက်ပိုင်းမှာတော့ အံ့ အော စရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('d3', 'by sound: အန့်အော', 'နောက်ပိုင်းမှာတော့ အန့်အောစရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('d4', 'spaced ဩ: အံ့ ဩ', 'နောက်ပိုင်းမှာတော့ အံ့ ဩ စရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('d5', 'by sound: အံ့အော်', 'နောက်ပိုင်းမှာတော့ အံ့အော်စရာတွေ အများကြီး ဖြစ်လာပါတယ်။'),
 ('c1', 'original: ညီမဖြစ်သူက (FAN-02 said ညီမိ)', 'ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေတယ်။'),
 ('c2', 'space: ညီမ ဖြစ်သူက', 'ညီမ ဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေတယ်။'),
 ('c3', 'other word: ညီမလေးက', 'ညီမလေးက ဝက်ပေါင်ကို အငမ်းမရ စားနေတယ်။'),
]
VOICES = ['test_female', 'test_male']
SEEDS = [1, 2]
OUT = 'spelling_out'

def call(path, data=None):
    req = urllib.request.Request(f'https://api.runpod.ai/v2/{EP}/{path}', data=json.dumps(data).encode() if data else None,
                                 headers={'Authorization': f'Bearer {KEY}', 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=120))

ONLY = os.getenv('ONLY', '')   # e.g. ONLY=d -> only the d* variants
if ONLY: VARIANTS = [v for v in VARIANTS if v[0].startswith(tuple(ONLY.split(',')))]
os.makedirs(OUT, exist_ok=True)
for voice in VOICES:
    lines = [{'id': f'{vid}_s{s}', 'text': text, 'seed': s} for vid, _, text in VARIANTS for s in SEEDS]
    t = time.time(); job = call('run', {'input': {'voice': voice, 'mode': 'A', 'format': 'ogg', 'lines': lines}})
    while True:
        st = call(f'status/{job["id"]}')
        if st['status'] in ('COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT'): break
        time.sleep(1)
    if st['status'] != 'COMPLETED' or 'error' in st.get('output', {}):
        raise SystemExit(f'{voice}: {st["status"]} {st.get("error") or st.get("output")}')
    for c in st['output']['clips']:
        open(f"{OUT}/{voice}_{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
    print(f'{voice}: {len(lines)} clips in {time.time() - t:.1f}s')

h = ['<!doctype html><meta charset="utf-8"><title>Spelling test</title><style>body{font:15px system-ui;margin:20px}'
     '.v{border:1px solid #ddd;border-radius:8px;padding:8px;margin:8px 0}audio{height:32px;vertical-align:middle}</style><h1>Spelling test</h1>']
for vid, what, text in VARIANTS:
    h.append(f'<div class="v"><b>{vid}</b> {html.escape(what)}<br>{html.escape(text)}')
    for voice in VOICES:
        h.append(f'<div>{voice}: ' + ''.join(f'<audio controls preload="none" src="{voice}_{vid}_s{s}.ogg"></audio>' for s in SEEDS) + '</div>')
    h.append('</div>')
open(f'{OUT}/index.html', 'w', encoding='utf-8').write('\n'.join(h))
print(f'open {OUT}/index.html in Chrome')
