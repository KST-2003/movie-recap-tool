"""Listening page: original vs Spleeter vs Demucs on the same film, with Good/Bad buttons + Submit.
  python3 research/sep_page.py ~/Downloads/film.mp4 [results dir, default ~/Downloads/audio_results]
Expects spleeter_music.ogg (spleeter_local.py) and the unzipped GPU results (demucs_*.ogg, timings.json, asr_*.txt)."""
import html, json, os, subprocess, sys
src = os.path.abspath(os.path.expanduser(sys.argv[1]))
d = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else '~/Downloads/audio_results')
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vn', '-c:a', 'libopus', '-b:a', '128k',
                os.path.join(d, 'original.ogg')], check=True)
def j(n):
    p = os.path.join(d, n)
    return json.load(open(p)) if os.path.exists(p) else {}
gpu, sp = j('timings.json'), j('spleeter_timing.json')
clips = [('original', 'Original sound (speech + music)', ''),
         ('spleeter_music', 'Spleeter: speech removed (server today, CPU)', f"{sp.get('spleeter_s', '?')} s on the Mac CPU"),
         ('demucs_music', 'Demucs: speech removed (GPU)', f"{gpu.get('demucs_s', '?')} s on {gpu.get('gpu', 'GPU')}"),
         ('demucs_speech', 'Demucs: the speech it removed (check nothing else is in it)', '')]
h = ['<!doctype html><meta charset="utf-8"><title>Speech removal test</title><style>body{font:15px system-ui;margin:20px;max-width:1000px}'
     '.v{border:1px solid #ddd;border-radius:8px;padding:10px;margin:8px 0}.d{color:#555}audio{width:100%;margin-top:6px}pre{white-space:pre-wrap;background:#f6f6f6;padding:10px;border-radius:8px;max-height:400px;overflow:auto}</style>',
     f'<h1>Speech removal test</h1><p>{html.escape(os.path.basename(src))}, {gpu.get("seconds_of_audio", "?")} s. '
     'Tip: jump to the same moment in each player (a loud scene, a quiet scene with speech).</p>']
for n, title, note in clips:
    if os.path.exists(os.path.join(d, n + '.ogg')):
        h.append(f'<div class="v"><b>{html.escape(title)}</b> <span class="d">{html.escape(note)}</span><br><audio controls preload="metadata" src="{n}.ogg"></audio></div>')
h.append('<h2>Timings</h2><pre>' + html.escape(json.dumps({'gpu': gpu, 'spleeter': sp}, indent=1, ensure_ascii=False)) + '</pre>')
for f in sorted(os.listdir(d)):
    if f.startswith('asr_') and f.endswith('.txt'):
        h.append(f'<h2>Transcript: {html.escape(f[4:-4])}</h2><pre>' + html.escape(open(os.path.join(d, f), encoding='utf-8').read()[:60000]) + '</pre>')
open(os.path.join(d, 'index.html'), 'w', encoding='utf-8').write('\n'.join(h))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import add_review; add_review.add(os.path.join(d, 'index.html'))
print('open', os.path.join(d, 'index.html'))
