"""Heard-back clarity score of VoxCPM2 clips (same method as backend/compare_tts.py): Gemini transcribes each clip in Burmese,
score = similarity to the script (1.0 = every letter right). Run from backend/:  venv/bin/python ../research/score_clips.py DIR [DIR...]"""
import ast, concurrent.futures as cf, difflib, glob, os, re, sys
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv(os.path.join(os.getcwd(), '.env'))
import gemini_tts                      # backend module (run from backend/); do NOT import compare_tts: it runs its test on import
from google.genai import types

CLIENT = gemini_tts.get_text_client()   # create once, before the threads (a second client closed the first)

def heard(path):   # same as backend/compare_tts.heard
    resp = CLIENT.models.generate_content(
        model=os.getenv('GEMINI_DUB_MODEL', 'gemini-3.8-flash'),
        contents=[types.Part.from_bytes(data=open(path, 'rb').read(), mime_type='audio/wav'),
                  'Transcribe this Burmese audio exactly as spoken, in Burmese script. Output only the transcript.'])
    return (resp.text or '').strip()

def norm(s): return ''.join(ch for ch in s if ch.isalnum() or 'က' <= ch <= '႟')

HERE = os.path.dirname(os.path.abspath(__file__))
def consts(path):
    out = {}
    for node in ast.parse(open(path).read()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try: out[node.targets[0].id] = ast.literal_eval(node.value)
            except Exception: pass
    return out
A = consts(os.path.join(HERE, 'runpod', 'nanovllm_test.py'))
B = consts(os.path.join(HERE, 'runpod', 'clone_test.py'))
LINES, STORY = A['LINES'], B['STORY']
EMO = {'angry': LINES[2], 'sad': 'ကျွန်တော် သူ့ကို နောက်ဆုံးအကြိမ် မတွေ့လိုက်ရတော့ဘူး။',
       'happy': 'ဟုတ်လား! တကယ်ပဲ အောင်မြင်သွားပြီပေါ့!'}

def script_for(name):
    if m := re.match(r'(female|male)_[ABC]_[a-z+]+_(\d)$', name): return STORY[int(m[2])]
    if re.match(r'(female|male)_0_REFERENCE$', name): return B['REF_LINE']
    if re.match(r'(female|male)_D_', name): return LINES[2]
    if m := re.match(r'voice_.+_(\d)$', name): return LINES[int(m[1])]
    if m := re.match(r'emotion_(\w+)$', name): return EMO[m[1]]
    if m := re.match(r'same_(\d)$', name): return LINES[int(m[1])]
    return None

def job(path):
    name = os.path.basename(path)[:-4]; text = script_for(name)
    if text is None: return name, None, ''
    got = heard(path)
    return name, difflib.SequenceMatcher(None, norm(text), norm(got)).ratio(), got

files = [f for d in sys.argv[1:] for f in sorted(glob.glob(os.path.join(d, '*.wav')))]
with cf.ThreadPoolExecutor(8) as ex: rows = list(ex.map(job, files))
groups = {}
for name, score, got in rows:
    if score is None: continue
    print(f'{name:28} {score:.2f}' + ('   heard: ' + got if score < 0.85 else ''))
    g = re.sub(r'_\d$', '', name); groups.setdefault(g, []).append(score)
print('\naverage per group:')
for g, s in groups.items(): print(f'  {g:24} {sum(s)/len(s):.2f}  ({len(s)} clips)')
allv = [r[1] for r in rows if r[1] is not None]
print(f'\nALL {len(allv)} clips: {sum(allv)/len(allv):.3f}')
