"""Offline: Thumbnail Maker (Gemini + GPU replaced by fakes). Run: venv/bin/python test_thumbnails.py"""
import io, os, subprocess, sys, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db", TTS_PROVIDER="fake",
                  DUB_PROVIDER="fake", ALLOW_SIGNUP="true", REDIS_URL="", STORAGE_BACKEND="local", THUMB_GPU_ENDPOINT_ID="")
for d in ("data", "up", "out"): os.makedirs(f"{tmp}/{d}")
from fastapi.testclient import TestClient
from PIL import Image
import main
import thumbnails
from db import Session, Thumbnail, User
bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1

def clip(path, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x568:rate=10:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=duration={seconds}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", path], check=True)
short = f"{tmp}/short.mp4"; clip(short, 20)

calls = {"read": 0, "draw": 0, "fail_draw": False, "fail_read": False}
seen = {}
def fake_plan(cands, audio, wish=""):
    seen["wish"] = wish
    calls["read"] += 1
    if calls["fail_read"]:
        raise RuntimeError("Google busy")
    return {"story": "A hero.", "title_my": "သူရဲကောင်း", "wish_en": ("EN: " + wish) if wish else "", "concepts": [{"idea": f"idea {i}", "frames": [0, 1], "faces": [{"frame": 1, "box": [100, 200, 600, 700]}]} for i in range(3)]}, "fake-read"
def fake_draw(frames, idea, story, log, wish="", faces=None):
    seen["draw_wish"], seen["faces"] = wish, list(faces or [])
    calls["draw"] += 1
    if calls["fail_draw"]:
        raise thumbnails.DrawFailed("busy")
    b = io.BytesIO(); Image.new("RGB", (576, 1024), (30, 40, 90)).save(b, "PNG")
    return b.getvalue(), "fake-image"
orig_draw, orig_can = thumbnails.draw, thumbnails.can_draw
thumbnails.can_draw = lambda: True
thumbnails.wake_gpu = lambda: None
thumbnails.read_plan, thumbnails.draw = fake_plan, fake_draw

c = TestClient(main.app)
r = c.post("/api/auth/register", json={"email": "amy@example.com", "password": "password123"})
H = {"Authorization": "Bearer " + r.json()["token"]}
with Session() as s:
    u = s.query(User).filter_by(email="amy@example.com").one()
    u.plan, u.daily_minutes, u.monthly_minutes, u.credit_seconds = "plus", 2000, 2000, 0.0
    s.commit(); uid = u.id

def wait(tid):
    for _ in range(300):
        v = c.get(f"/api/thumbnails/{tid}", headers=H).json()
        if v["status"] in ("done", "error"):
            return v
        time.sleep(0.1)
    return v
def send(path=short, **form):
    with open(path, "rb") as f:
        return c.post("/api/thumbnails", headers=H, files={"video": ("v.mp4", f, "video/mp4")}, data=form)

ok(c.post("/api/thumbnails", files={"video": ("v.mp4", b"x", "video/mp4")}).status_code == 401, "login needed")
ok(c.get("/api/thumbnails", headers=H).json()["credits"] == 10, "default price 10 credits a request")
r = send(caption="", auto_caption="true")
ok(r.status_code == 200, f"accepted ({r.status_code} {r.text[:80]})")
v = wait(r.json()["id"])
ok(v["status"] == "done" and len(v["files"]) == 3, f"3 posters made ({v['status']}, {len(v.get('files', []))})")
ok(v["title"] == "သူရဲကောင်း" and v["credits"] == 10, "auto caption used; 10 credits charged")
img = Image.open(f"{tmp}/out/thumb_{v['id']}_1.jpg")
ok(img.size == (576, 1024) and sum(abs(a - b) for a, b in zip(img.getpixel((288, int(1024 * 0.86))), (30, 40, 90))) > 60, "the title is drawn at the bottom")
ok(c.get(v["files"][0]["url"]).status_code == 200, "the poster is served by its signed link")
with Session() as s:
    ok(abs(main.used_seconds_today(s, uid) - 10 * 60) < 1, "it counts in today's credits like a video")

r = send(caption="", auto_caption="true", prompt="  hero  holding a sword,\n red sky  "); v = wait(r.json()["id"])
ok(seen["wish"] == "hero holding a sword, red sky" and seen["draw_wish"] == "EN: " + seen["wish"] and v["prompt"] == seen["wish"], "the user's prompt reaches the plan; the drawing gets Gemini's English")
ok(len(seen["faces"]) == 1 and Image.open(seen["faces"][0]).size[0] >= 512 if os.path.exists(seen["faces"][0]) else len(seen["faces"]) == 1, "a face crop (>= 512 px) is sent for the poster")
r = send(caption="ကိုယ်ပိုင်", auto_caption="false"); v = wait(r.json()["id"])
ok(v["title"] == "ကိုယ်ပိုင်", "a typed caption wins")
r = send(caption="", auto_caption="false"); v = wait(r.json()["id"])
ok(v["status"] == "done" and not v["title"], "empty caption + auto off = no title")
img = Image.open(f"{tmp}/out/thumb_{v['id']}_1.jpg")
ok(sum(abs(a - b) for a, b in zip(img.getpixel((288, int(1024 * 0.86))), (30, 40, 90))) < 12, "...and nothing drawn on the picture")

calls["fail_draw"] = True
r = send(); v = wait(r.json()["id"])
ok(v["status"] == "error" and v["credits"] == 0 and "given back" in v["error"], "every picture failed: credits given back, calm text")
calls["fail_draw"] = False
calls["fail_read"] = True
r = send(); v = wait(r.json()["id"])
ok(v["status"] == "error" and v["credits"] == 0, "reading failed: credits given back")
calls["fail_read"] = False

with Session() as s:
    u = s.get(User, uid); u.daily_minutes = u.monthly_minutes = 0; u.credit_seconds = 15 * 60.0; s.commit()
r = send(); v = wait(r.json()["id"])
with Session() as s:
    ok(v["status"] == "done" and abs(s.get(User, uid).credit_seconds - 5 * 60) < 1, "no allowance: paid with bought credits (15 -> 5)")
ok(send().status_code == 402, "not enough credits: refused")
with Session() as s:
    s.get(User, uid).credit_seconds = 100 * 60.0; s.commit()
    s.add(Thumbnail(id="busy1", user_id=uid, status="running", data={}, charged_seconds=0, credit_seconds=60)); s.commit()
ok(send().status_code == 429, "one request at a time")
thumbnails.cleanup_orphans()
with Session() as s:
    ok(s.get(Thumbnail, "busy1").status == "error" and abs(s.get(User, uid).credit_seconds - 101 * 60) < 1, "startup: a stuck request fails and is refunded")

thumbnails.MAX_SECONDS = 10
ok(send().status_code == 400, "a video over the limit is refused (limit set to 10 s here; 30 min live)")
thumbnails.MAX_SECONDS = 1800
cands = thumbnails.candidates(short, 20, tmp)
ok(4 <= len(cands) <= 16 and all(os.path.exists(p) for _, p in cands) and cands == sorted(cands), f"candidate frames picked in time order ({len(cands)})")
ok(thumbnails._audio(short, tmp) is not None, "audio extracted for the reader")
ok(thumbnails._face_crop(cands[0][1], [100, 200, 500, 600], f"{tmp}/face.jpg") and max(Image.open(f"{tmp}/face.jpg").size) >= 512, "face crop is enlarged to >= 512 px")
ok(not thumbnails._face_crop(cands[0][1], [10, 10, 12, 12], f"{tmp}/tiny.jpg"), "a tiny box is not used")
gp = thumbnails.GPU_PROMPT.format(nf=2, style_note="", idea="x", story="y", wish=thumbnails._wish_line("red sky"))
ok("first 2 reference" in gp and "red sky" in gp, "GPU prompt names the face references and the wish")
# GPU only (Gemini drawing off by default): GPU down = "not available", credits back, Gemini never asked
thumbnails.draw, thumbnails.can_draw = orig_draw, orig_can
thumbnails.REAL_FACES = False
asked = []
thumbnails._gemini_draw = lambda *a, **k: asked.append(1) or (_ for _ in ()).throw(RuntimeError("must not be called"))
ok(not thumbnails.GEMINI_DRAW and not thumbnails.can_draw() and send().status_code == 503, "GPU not configured: refused as not available")
os.environ["THUMB_GPU_ENDPOINT_ID"], os.environ["RUNPOD_API_KEY"] = "x", "y"
def gpu_down(*a, **k): raise RuntimeError("worker failed")
thumbnails._gpu_draw = gpu_down
with Session() as s:
    s.get(User, uid).credit_seconds = 100 * 60.0; s.query(Thumbnail).filter_by(status="running").delete(); s.commit()
r = send(); v = wait(r.json()["id"])
with Session() as s:
    left = s.get(User, uid).credit_seconds
ok(v["status"] == "error" and v["error"] == thumbnails.UNAVAILABLE and v["credits"] == 0 and abs(left - 100 * 60) < 1 and not asked,
   f"GPU down: 'not available', credits back, Gemini not used ({v['status']}, {v['error']}, {left})")
print("ALL OK" if not bad else f"{bad} FAILED"); sys.exit(1 if bad else 0)
