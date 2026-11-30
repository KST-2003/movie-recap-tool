"""Send one video's worth of lines to the VoxCPM2 serverless endpoint and time it (cold vs warm).
Run on the Mac:  RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 call_endpoint.py [runs]   (stdlib only)
Writes clips of the last run to ./endpoint_out/."""
import base64, json, os, sys, time, urllib.request
KEY, EP = os.environ['RUNPOD_API_KEY'], os.environ['RUNPOD_ENDPOINT_ID']
STORY = [
 "မင်္ဂလာပါ။ ဒီနေ့ ကျွန်တော်တို့ ရုပ်ရှင်ကားတစ်ကား အကြောင်း ပြောပြပါမယ်။",
 "သူမက တံခါးကို ဖွင့်လိုက်တဲ့အခါ အခန်းထဲမှာ ဘယ်သူမှ မရှိတော့ဘူး။ ဒါပေမယ့် စားပွဲပေါ်မှာ စာတစ်စောင် ချန်ထားခဲ့တယ်။",
 "ညီအစ်မနှစ်ယောက်က ကြင်ဖက်ရွေးပွဲမှာ အခွင့်အရေးပျက်အောင် လုပ်ကြတယ်။",
 "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။",
 "စားသောက်ပုံယဉ်ကျေးမှု ဆိုးလေလေ ဘယ်သူမှ မရွေးလေလေ ဖြစ်မယ်လို့ သူတို့တွေ ထင်ထားကြတယ်။",
 "ဒါပေမယ့် သူတို့ မထင်ထားတာက အဲဒီညမှာ အရာအားလုံး ပြောင်းလဲသွားမယ့်အကြောင်းပါပဲ။",
]
N = int(os.environ.get('LINES', '96'))
body = {'input': {'voice': os.environ.get('VOICE', 'test_female'), 'mode': 'A', 'format': 'ogg',
                  'lines': [{'id': str(i), 'text': STORY[i % len(STORY)], 'seed': i} for i in range(N)]}}

def call(path, data=None):
    req = urllib.request.Request(f'https://api.runpod.ai/v2/{EP}/{path}', data=json.dumps(data).encode() if data else None,
                                 headers={'Authorization': f'Bearer {KEY}', 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=120))

for run in range(int(sys.argv[1]) if len(sys.argv) > 1 else 2):
    t = time.time(); job = call('run', body)
    while True:
        st = call(f'status/{job["id"]}')
        if st['status'] in ('COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT'): break
        time.sleep(1)
    wall = time.time() - t
    if st['status'] != 'COMPLETED': print('run', run + 1, st['status'], st.get('error')); break
    out = st['output']
    if 'error' in out: print('error:', out['error']); break
    print(f"run {run+1}: {len(out['clips'])} lines, {out['audio_seconds']}s audio | total {wall:.1f}s "
          f"(queue+start {st.get('delayTime', 0)/1000:.1f}s, run {st.get('executionTime', 0)/1000:.1f}s, GPU work {out['gpu_seconds']}s) "
          f"| {'warm' if out['warm'] else 'first job on this worker'}")
os.makedirs('endpoint_out', exist_ok=True)
for c in out['clips'][:len(STORY)]:
    open(f"endpoint_out/{c['id']}.ogg", 'wb').write(base64.b64decode(c['audio_b64']))
print('first clips saved in endpoint_out/ (.ogg, play in a browser or VLC)')
