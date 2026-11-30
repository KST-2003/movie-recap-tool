"""Spleeter (what the server uses today) on the same film, on this Mac, with the app's own code.
  cd backend && venv/bin/python ../research/spleeter_local.py ~/Downloads/film.mp4 [out dir, default ~/Downloads/audio_results]
Writes spleeter_music.ogg + spleeter_timing.json next to the GPU results. Runs on the Mac CPU (the server's CPU is slower)."""
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, os.getcwd())
os.environ['SEPARATION_PROVIDER'] = 'spleeter'
import audio_tools

src = os.path.abspath(os.path.expanduser(sys.argv[1]))
out = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else '~/Downloads/audio_results')
os.makedirs(out, exist_ok=True)
with tempfile.TemporaryDirectory() as work:
    t = time.time()
    wav = audio_tools.separate_background(src, work, 'sp')
    dt = time.time() - t
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', wav, '-c:a', 'libopus', '-b:a', '128k',
                    os.path.join(out, 'spleeter_music.ogg')], check=True)
secs = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', src],
                            capture_output=True, text=True).stdout)
json.dump({'spleeter_s': round(dt, 1), 'x_real_time': round(secs / dt, 1), 'machine': 'Mac CPU'},
          open(os.path.join(out, 'spleeter_timing.json'), 'w'), indent=1)
print(f'spleeter: {dt:.1f}s for {secs:.0f}s = {secs / dt:.0f}x real time -> {out}/spleeter_music.ogg')
