"""Offline test: Text to audio (text_audio.py). Nara is replaced by a tone; ffmpeg is real.
python test_text_audio.py"""
import io
import os
import tempfile
import time
import zipfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="")
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import main  # noqa: E402
import nara_tts  # noqa: E402
import text_audio  # noqa: E402
from db import Session, TextAudio, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


nara_tts.enabled = lambda: True
nara_tts.available = lambda: ["shoon", "ko-banyar"]
nara_tts.render = lambda text, voice, speed=1.0: (0.2 * np.sin(np.linspace(0, 440 * 2 * np.pi * len(text) / 15, int(24000 * len(text) / 15))).astype(np.float32), 0.01)

c = TestClient(main.app)
with Session() as s:
    s.add(User(email="pro1", password_hash=auth.hash_password("password123"), plan="pro", daily_minutes=100, monthly_minutes=2000))
    s.add(User(email="poor", password_hash=auth.hash_password("password123"), plan="pro", daily_minutes=0, monthly_minutes=0, credit_seconds=0))
    s.commit()
H = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "pro1", "password": "password123", "device_id": "dev-tta-1"}).json()["token"]}
P = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "poor", "password": "password123", "device_id": "dev-tta-2"}).json()["token"]}

# splitting
long = "က" * 400
ok(all(len(p) <= text_audio.CHUNK_CHARS * 1.35 for p, _ in text_audio.chunks("ဒါဟာ စမ်းသပ်ချက်ပါ။ " + long)), "long unspaced text is cut into caption-sized chunks")
ok([n for _, n in text_audio.chunks("one. two.\n\nthree.")] == [True, True], "tiny sentences join; paragraphs are marked")
ok(text_audio.read_file("a.srt", b"1\n00:00:01,000 --> 00:00:02,000\nHello\n\n2\n00:00:03,000 --> 00:00:04,000\nWorld\n").split() == ["Hello", "World"], ".srt: only the lines")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>ပထမ စာပိုဒ်</w:t></w:r></w:p><w:p><w:r><w:t>Second &amp; last</w:t></w:r></w:p></w:body></w:document>")
ok(text_audio.read_file("story.docx", buf.getvalue()).split("\n")[:2] == ["ပထမ စာပိုဒ်", "Second & last"], ".docx: paragraphs read")
def mini_pdf(words: str) -> bytes:
    stream = f"BT /F1 24 Tf 72 720 Td ({words}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


r = c.post("/api/text-audio/read", headers=H, files={"file": ("story.pdf", mini_pdf("Hello from a PDF"), "application/pdf")})
ok(r.status_code == 200 and "Hello from a PDF" in r.json()["text"], f"a text PDF is read ({r.status_code})")
from PIL import Image  # noqa: E402
pic = io.BytesIO()
Image.new("RGB", (60, 60), "white").save(pic, "PDF")
r = c.post("/api/text-audio/read", headers=H, files={"file": ("scan.pdf", pic.getvalue(), "application/pdf")})
ok(r.status_code == 400 and "no text" in r.json()["detail"], "a scanned (picture) PDF says it has no text")

info = c.get("/api/text-audio", headers=H).json()
ok(info["available"] and info["credits_per_minute"] == 1.0 and info["voices"] == ["nara:shoon", "nara:ko-banyar"], "list: voices + price")
ok(c.post("/api/text-audio", headers=H, data={"text": "  "}).status_code == 400, "empty text refused")
ok(c.post("/api/text-audio", headers=H, data={"text": "x" * (text_audio.MAX_CHARS + 1)}).status_code == 400, "too long refused")
ok(c.post("/api/text-audio", headers=P, data={"text": "ဒါဟာ စမ်းသပ်ချက် ဖြစ်ပါတယ်။" * 20, "kind": "video"}).status_code == 402, "story video without credits = 402")
r = c.post("/api/text-audio", headers=P, data={"text": "ဒါဟာ စမ်းသပ်ချက် ဖြစ်ပါတယ်။" * 20, "kind": "audio"})
ok(r.status_code == 200 and r.json()["credits"] == 0, "the audio is free (no credits needed)")
ok(info["tones"] == list(text_audio.TONES) and isinstance(info["loops"], list), "list: tones + loop backgrounds")


def wait(tid):
    for _ in range(300):
        v = c.get(f"/api/text-audio/{tid}", headers=H).json()
        if v["status"] in ("done", "error"):
            return v
        time.sleep(0.2)
    return v


text = "ရှေးရှေးတုန်းက ကြောင်လေးတစ်ကောင် ရှိပါသတဲ့။ သူက ရုပ်ရှင်ကြိုက်တယ်။\n\nတစ်နေ့ ရုပ်ရှင်ရုံကို သွားခဲ့တယ်။"
r = c.post("/api/text-audio", headers=H, data={"text": text, "voice": "nara:shoon", "kind": "audio", "music": "nope"})
ok(r.status_code == 200 and r.json()["status"] in ("queued", "running", "done"), "audio request accepted")
v = wait(r.json()["id"])
ok(v["status"] == "done" and "audio" in v["files"] and "srt" in v["files"], f"audio done with mp3 + srt ({v.get('stage')})")
ok(c.get(v["files"]["audio"]["url"]).headers["content-type"].startswith("audio/mpeg"), "mp3 served as audio/mpeg")
ok(c.post("/api/text-audio", headers=H, data={"text": text}).status_code in (200,), "a second request after the first finished is fine")
wait(c.get("/api/text-audio", headers=H).json()["items"][0]["id"])
# the poor user's free audio first, so H can start
for it in c.get("/api/text-audio", headers=P).json()["items"]:
    for _ in range(300):
        if c.get(f"/api/text-audio/{it['id']}", headers=P).json()["status"] in ("done", "error"):
            break
        time.sleep(0.2)
# device story video (the default): the server sends sound + timings, the phone draws it
look = '{"bg": "stars", "color": "#FFD976", "size": 1.3, "pos": "bottom", "box": false, "bad": [1]}'
r = c.post("/api/text-audio", headers=H, data={"text": text, "voice": "ko-banyar", "kind": "video", "tone": "horror", "look": look})
v = wait(r.json()["id"])
ok(v["status"] == "done" and v["device"] and "sound" in v["files"] and "video" not in v["files"], "device story video: sound only, no server video")
ok(len(v["cues"]) >= 2 and all(a < b for a, b, _ in v["cues"]) and v["cues"][-1][1] <= v["seconds"], "cues are in order and inside the sound")
ok(v["look"] == {"bg": "stars", "color": "#FFD976", "size": 1.3, "pos": "bottom", "box": False} and v["tone"] == "horror", "look kept (unknown keys dropped), tone kept")
ok(v["credits"] > 0, "the story video costs credits")
with Session() as s:
    snd = os.path.join(tmp, s.get(TextAudio, v["id"]).data["files"]["sound"])
import subprocess  # noqa: E402
a = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name:format=duration", "-of", "csv=p=0", snd], capture_output=True, text=True).stdout.split()
ok(a[0] == "aac" and abs(float(a[-1]) - v["seconds"]) < 0.3, f"sound is AAC and as long as said ({a})")
ok(c.get("/api/story-loops/../main.py").status_code == 404 and c.get("/api/story-loops/x.exe").status_code == 404, "loop files: only safe names")
r = c.post("/api/text-audio", headers=H, data={"text": text, "voice": "ko-banyar", "kind": "video", "aspect": "16:9", "title": "ကြောင်လေး", "render": "server"})
v = wait(r.json()["id"])
ok(v["status"] == "done" and "video" in v["files"], "story video made")
with Session() as s:
    t = s.get(TextAudio, v["id"])
    key = t.data["files"]["video"]
size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", os.path.join(tmp, key)], capture_output=True, text=True).stdout.strip()
ok(size == "1280,720", f"16:9 video is 1280x720 ({size})")
ok(c.delete(f"/api/text-audio/{v['id']}", headers=H).status_code == 200 and not os.path.exists(os.path.join(tmp, key)), "delete removes the files")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
