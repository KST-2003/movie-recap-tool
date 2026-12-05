"""Offline: background music library (bg_music.py) + mixing (audio_tools.mix_music). Needs the files in backend/bg_music/.
Run: venv/bin/python test_bg_music.py"""
import os, subprocess, tempfile
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db", TTS_PROVIDER="fake",
                  DUB_PROVIDER="fake", ALLOW_SIGNUP="true", REDIS_URL="", STORAGE_BACKEND="local")
for d in ("data", "up", "out"): os.makedirs(f"{tmp}/{d}")
from fastapi.testclient import TestClient
import bg_music
import main
import presets
from audio_tools import mix_music
bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1

def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout)
def vol(p, start, length):   # mean volume in dB of a part of the sound
    r = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(start), "-t", str(length), "-i", p, "-vn", "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    line = [l for l in r.stderr.splitlines() if "mean_volume" in l]
    return float(line[0].split(":")[1].split()[0]) if line else -99.0

missing = [t["id"] for t in bg_music.TRACKS if not bg_music.path_of(t["id"])]
ok(not missing, f"all {len(bg_music.TRACKS)} track files present ({missing})")
c = TestClient(main.app)
r = c.get("/api/bg-music").json()
ok(len(r["tracks"]) == len(bg_music.TRACKS) and r["tracks"][0]["url"].endswith(".mp3"), "the list endpoint")
f = c.get(r["tracks"][0]["url"], headers={"Range": "bytes=0-99"})
ok(f.status_code == 206 and len(f.content) == 100, "a track is served with ranges (Safari)")
ok(c.get("/api/bg-music/../main.py").status_code == 404 and c.get("/api/bg-music/nope.mp3").status_code == 404, "unknown names are refused")
ok(bg_music.clean("boss-battle") == "boss-battle" and bg_music.clean("x") == "" and bg_music.clean(None) == "", "clean()")
ok(bg_music.clean_volume(5) == 1.0 and bg_music.clean_volume("a") == bg_music.DEFAULT_VOLUME, "clean_volume()")

# a 70 s silent video (longer than the 62 s track: the music must loop) and a sound-only m4a like a device render's
video = f"{tmp}/v.mp4"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=160x120:r=10:d=70", "-f", "lavfi", "-i",
                "anullsrc=r=44100:cl=stereo", "-t", "70", "-c:v", "libx264", "-c:a", "aac", "-shortest", video], check=True)
audio = f"{tmp}/a.m4a"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "70", "-c:a", "aac", audio], check=True)
music = bg_music.path_of("a-new-town")
mix_music(video, music, volume=0.35, loop=True, duration=70)
ok(abs(dur(video) - 70) < 0.3, f"video keeps its length ({dur(video):.2f})")
ok(vol(video, 65, 2) > -60, f"music is heard after the track's own end (looped): {vol(video, 65, 2):.1f} dB")
ok(vol(video, 0, 0.3) < vol(video, 10, 2), "fades in")
has_v = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_name", "-of", "csv=p=0", video], capture_output=True, text=True).stdout.strip()
ok(has_v == "h264", "the picture is kept")
mix_music(audio, music, volume=0.35, loop=True, duration=70)
ok(abs(dur(audio) - 70) < 0.3 and vol(audio, 20, 5) > -60, "sound-only file (device render) gets the music, same length")
codec = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", audio], capture_output=True, text=True).stdout.split()
ok(codec == ["aac"], f"still one AAC track ({codec})")

ok(presets.clean_settings({"bgMusic": "boss-battle", "bgMusicVolume": 0.4}) == {"bgMusic": "boss-battle", "bgMusicVolume": 0.4}, "presets keep the music")
ok(presets.settings_from_params({"bg_music": "snowfall", "bg_music_volume": 0.2}).get("bgMusic") == "snowfall", "previous settings keep the music")
print("ALL OK" if not bad else f"{bad} FAILED")
raise SystemExit(1 if bad else 0)
