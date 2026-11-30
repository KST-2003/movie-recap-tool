"""Audio effects for creature / animal / machine voices (VoxCPM2 makes a HUMAN acting the creature).
Runs on the Mac with ffmpeg, no GPU:  python3 research/fx_test.py [voices folder, default ~/Downloads/voices]
Writes <voices>/fx/*.ogg + <voices>/fx/index.html: the original try line next to each effect, so the owner picks by ear.
Pitch is moved with asetrate + atempo (length kept, voice character changes too: no rubberband in this ffmpeg)."""
import concurrent.futures as cf, html, os, subprocess, sys

def pitch(f):   # f > 1 higher, < 1 lower; duration unchanged
    return f'asetrate=48000*{f},aresample=48000,atempo={1 / f:.4f}'

FX = {   # name: (what it is, ffmpeg -af chain)
 'small':   ('small animal: higher, light wobble',           f'{pitch(1.35)},vibrato=f=6:d=0.12'),
 'tiny':    ('tiny / bird: much higher, quick wobble',       f'{pitch(1.6)},vibrato=f=9:d=0.15,highpass=f=250'),
 'big':     ('big animal: lower, heavier',                    f'{pitch(0.78)},lowpass=f=4000,asubboost=dry=1:wet=0.6:boost=4:decay=0.5:cutoff=120'),
 'giant':   ('giant / dragon: much lower + hall',             f'{pitch(0.65)},lowpass=f=3500,aecho=0.8:0.7:60|120:0.35|0.2'),
 'growl':   ('growl: low, rough, shaking',                    f'{pitch(0.72)},tremolo=f=28:d=0.35,asoftclip=type=atan:param=2,lowpass=f=3800'),
 'hiss':    ('hiss / snake: airy, sharp',                     'highpass=f=350,aexciter=amount=3:drive=6:freq=6000,flanger=delay=2:depth=2:speed=0.3'),
 'robot':   ('robot: flat metallic',                          "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75,chorus=0.6:0.9:25:0.4:0.25:2"),
 'robot_d': ('combat robot: robot + lower',                   f"{pitch(0.85)},afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75"),
 'robot_s': ('small robot: robot + higher',                   f"{pitch(1.3)},afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75"),
 'robot2':  ('robot v2: metallic tube (short comb echo)',   'highpass=f=200,aecho=0.8:0.9:7|13:0.55|0.35,equalizer=f=2500:t=q:w=1:g=4'),
 'robot3':  ('robot v3: digital / bit-crushed',              'acrusher=bits=6:mode=log:aa=1:samples=2:mix=0.6,flanger=delay=1:depth=1:speed=2,highpass=f=150'),
 'robot4':  ('robot v4: ring shift + buzz',                  'afreqshift=shift=35,aecho=0.8:0.8:9:0.5,tremolo=f=60:d=0.25,highpass=f=150'),
 'alien':   ('alien: shifted, wavering',                      'afreqshift=shift=-120,flanger=delay=3:depth=4:speed=0.5,vibrato=f=4:d=0.25'),
 'ghost':   ('ghost: distant echo',                           f'{pitch(0.95)},lowpass=f=5000,aecho=0.8:0.85:250|500|900:0.45|0.3|0.2'),
 'synth':   ('AI: light synthetic shine',                     'chorus=0.7:0.9:20|35:0.35|0.3:0.3|0.5:2|2.5,highpass=f=120'),
 'fairy':   ('fairy: higher + sparkle echo',                  f'{pitch(1.4)},aecho=0.8:0.6:40|80:0.3|0.2,highpass=f=300'),
}
TARGETS = {   # voice id: effects to try
 **{i: ['small', 'tiny'] for i in ('ANM-01', 'ANM-03', 'ANM-04', 'ANM-10', 'c_cat', 'c_critter', 'c_bird')},
 **{i: ['small', 'big'] for i in ('ANM-02', 'ANM-05', 'c_dog', 'c_fox')},
 **{i: ['big', 'growl'] for i in ('ANM-06', 'ANM-07', 'ANM-08', 'c_bear', 'HOR-09')},
 'ANM-09': ['hiss', 'big'],
 **{i: ['growl', 'giant'] for i in ('HOR-04', 'HOR-07', 'c_monster', 'c_demon')},
 **{i: ['giant', 'big'] for i in ('FAN-10', 'FAN-11', 'FAN-15', 'c_giant', 'c_dragon')},
 **{i: ['tiny', 'small'] for i in ('FAN-12', 'c_goblin')},
 **{i: ['fairy', 'tiny'] for i in ('FAN-09', 'c_fairy')},
 **{i: ['ghost', 'growl'] for i in ('HOR-01', 'HOR-02', 'HOR-06', 'c_ghost', 'c_zombie')},
 **{i: ['synth', 'robot'] for i in ('SCI-01', 'SCI-05', 'c_ai')},
 **{i: ['robot2', 'robot3', 'robot4'] for i in ('SCI-02', 'SCI-03', 'c_robot')},   # robot / robot_d rejected by the owner
 'SCI-04': ['robot_s', 'tiny'],
 **{i: ['alien', 'robot'] for i in ('SCI-06', 'c_alien')},
}
TAKES = ['s1', 's2']

def run(src, dst, chain):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-af', chain, '-c:a', 'libopus', '-b:a', '64k', dst],
                       capture_output=True, text=True)
    return dst, r.stderr.strip()

def main():
    base = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else '~/Downloads/voices')
    out = os.path.join(base, 'fx'); os.makedirs(out, exist_ok=True)
    jobs, rows = [], []
    for vid, names in TARGETS.items():
        for t in TAKES:
            src = os.path.join(base, f'{vid}_{t}_try1.ogg')
            if not os.path.exists(src): continue
            rows.append((vid, t, names))
            jobs += [(src, os.path.join(out, f'{vid}_{t}_{n}.ogg'), FX[n][1]) for n in names]
    errors = []
    with cf.ThreadPoolExecutor(os.cpu_count() or 4) as ex:
        for dst, err in ex.map(lambda j: run(*j), jobs):
            if err: errors.append((os.path.basename(dst), err[:200]))
    desc = {}
    for line in open(os.path.join(base, 'descriptions.txt'), encoding='utf-8'):
        if ': ' in line: k, v = line.split(': ', 1); desc[k] = v.strip()
    h = ['<!doctype html><meta charset="utf-8"><title>Voice effects</title><style>body{font:14px system-ui;margin:20px;max-width:1100px}'
         '.v{border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:6px 0}.d{color:#555}audio{height:32px;vertical-align:middle;margin:2px 8px 2px 4px}</style>',
         '<h1>Voice effects</h1><p>Original = the try1 line as VoxCPM2 made it. Each effect is applied after the voice (cheap, same every time).</p><ul>']
    h += [f'<li><b>{n}</b>: {html.escape(d)}</li>' for n, (d, _) in FX.items()] + ['</ul>']
    for vid, t, names in rows:
        h.append(f'<div class="v"><b>{vid} {t}</b> <span class="d">{html.escape(desc.get(vid, ""))}</span><br>original'
                 f'<audio controls preload="none" src="../{vid}_{t}_try1.ogg"></audio>'
                 + ''.join(f'{n}<audio controls preload="none" src="{vid}_{t}_{n}.ogg"></audio>' for n in names) + '</div>')
    open(os.path.join(out, 'index.html'), 'w', encoding='utf-8').write('\n'.join(h))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import add_review; add_review.add(os.path.join(out, 'index.html'))
    print(f'{len(jobs) - len(errors)} effect clips for {len(rows)} voices -> {out}/index.html')
    for e in errors: print('ERROR', *e)

if __name__ == '__main__':
    main()
