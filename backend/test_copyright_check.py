"""Offline: copyright check of a finished video (ACRCloud + Gemini replaced by fakes). Run: venv/bin/python test_copyright_check.py"""
import os, subprocess, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db", TTS_PROVIDER="fake",
                  DUB_PROVIDER="fake", ALLOW_SIGNUP="true", REDIS_URL="", STORAGE_BACKEND="local",
                  ACRCLOUD_HOST="identify.example.com", ACRCLOUD_ACCESS_KEY="k", ACRCLOUD_ACCESS_SECRET="s",
                  ACRCLOUD_SEGMENT_SECONDS="10", ACRCLOUD_STEP_SECONDS="20", ACRCLOUD_MAX_SEGMENTS="60")
for d in ("data", "up", "out"): os.makedirs(f"{tmp}/{d}")
from fastapi.testclient import TestClient
import main
import copyright_check as cc
from db import Job, Session, User
bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1

# ---- pure parts ----
ok(cc.segments(5) == [0.0], "a 5 s video = one piece")
ok(cc.segments(65) == [0, 20, 40, 60], f"65 s = a piece every 20 s ({cc.segments(65)})")
s600 = cc.segments(2000)
ok(len(s600) == 60 and s600[0] == 0 and s600[-1] >= 1980, "a long video: 60 pieces spread over the whole length")
hits = [(0, {"acrid": "a", "title": "Song A", "artists": [{"name": "X"}], "score": 90}),
        (20, {"acrid": "a", "title": "Song A", "artists": [{"name": "X"}], "score": 95}),
        (100, {"acrid": "a", "title": "Song A", "artists": [{"name": "X"}], "score": 80}),
        (40, {"acrid": "b", "title": "Weak", "artists": [], "score": 30})]
m = cc.merge_hits(hits)
ok(len(m) == 1 and m[0]["ranges"] == [[0, 30], [100, 110]] and m[0]["score"] == 95, f"hits merged per song, weak ones dropped ({m})")
ok(cc.original_sound({"output": "subtitles"}) == "all", "subtitles only = whole original sound")
ok(cc.original_sound({"background": "original"}) == "under_voice", "original under the voice")
ok(cc.original_sound({"background": "separate"}) == "music_effects", "speech removed = music kept")
ok(cc.original_sound({"background": "off"}) == "none" and cc.original_sound({"mode": "recap"}) == "none", "no original sound")
ok(cc.assess({"checked": True, "songs": [{}]}, {"items": []}, [])["level"] == "high", "a song = high")
ok(cc.assess({"checked": True, "songs": []}, {"items": []}, [])["level"] == "low", "nothing = low")
ok(cc.assess({"checked": True, "songs": []}, {"items": [{"kind": "brand_logo"}]}, [])["level"] == "medium", "brand logo = medium")
ok(cc.assess({"checked": True, "songs": []}, {"items": [{"kind": "platform_watermark"}]}, [])["level"] == "high", "other app's watermark = high")
ok(cc.assess({"checked": False, "songs": []}, {"items": []}, [{"id": "sound_music", "level": "medium"}])["level"] == "medium", "kept music = medium")
cc.ACR_KEY, cc.ACR_SECRET = "abc", "secret"
import base64, hashlib, hmac
want = base64.b64encode(hmac.new(b"secret", b"POST\n/v1/identify\nabc\naudio\n1\n1700000000", hashlib.sha1).digest()).decode()
ok(cc._sign("1700000000") == want, "ACRCloud signature format")

# ---- API ----
def clip(path, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x568:rate=10:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=duration={seconds}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", path], check=True)
clip(f"{tmp}/out/recap_output_j1.mp4", 45)
calls = {"identify": 0, "fail": False}
def fake_identify(sample):
    calls["identify"] += 1
    if calls["fail"]:
        raise cc.AcrError("ACRCloud 3001: invalid key")
    return [{"acrid": "z", "title": "Famous Song", "artists": [{"name": "Star"}], "score": 99}] if calls["identify"] == 2 else []
cc.identify = fake_identify
cc.PARALLEL = 1
cc.check_picture = lambda video, work, log: {"checked": True, "frames": 8, "items": [{"kind": "tv_logo", "what": "CCTV", "where": "top-left", "at": 3.0}]}

c = TestClient(main.app)
H = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "bo@example.com", "password": "password123"}).json()["token"]}
H2 = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "cy@example.com", "password": "password123"}).json()["token"]}
with Session() as s:
    u = s.query(User).filter_by(email="bo@example.com").one()
    u.plan, u.daily_minutes, u.monthly_minutes, u.credit_seconds = "plus", 0, 0, 3 * 60.0   # no allowance, 3 bought credits
    uid = u.id
    s.add(Job(id="j1", user_id=uid, status="done", params={"background": "separate", "mode": "full", "blur_subtitles": True},
              data={"result": {"video_file": "recap_output_j1.mp4", "subtitle_file": "x.srt"}}))
    s.add(Job(id="j2", user_id=uid, status="running", params={}, data={}))
    s.commit()

def wait(jid):
    for _ in range(300):
        v = c.get(f"/api/jobs/{jid}/copyright-check", headers=H).json()
        if v["status"] in ("done", "error"):
            return v
        time.sleep(0.1)
    return v

v = c.get("/api/jobs/j1/copyright-check", headers=H).json()
ok(v["status"] == "none" and v["credits"] == 2 and v["music_available"], f"no check yet, 2 credits ({v})")
ok(c.get("/api/jobs/j1/copyright-check", headers=H2).status_code == 404, "another user cannot see it")
ok(c.post("/api/jobs/j2/copyright-check", headers=H).status_code == 409, "an unfinished video cannot be checked")
r = c.post("/api/jobs/j1/copyright-check", headers=H)
ok(r.status_code == 200, f"started ({r.status_code} {r.text[:100]})")
v = wait("j1")
ok(v["status"] == "done" and v["level"] == "high", f"done, high ({v.get('status')} {v.get('level')})")
ok(calls["identify"] == 3 and v["music"]["pieces"] == 3, f"45 s = 3 pieces sent ({calls['identify']})")
ok(v["music"]["songs"][0]["title"] == "Famous Song" and v["music"]["songs"][0]["ranges"] == [[20.0, 30.0]], "the song and where it is")
ok(v["picture"]["items"][0]["what"] == "CCTV", "the TV logo found in the picture")
ok(any(n["id"] == "sound_music" for n in v["settings"]), "kept music noted from the settings")
with Session() as s:
    ok(abs(s.get(User, uid).credit_seconds - 60.0) < 1e-6, "2 bought credits taken")

calls["fail"] = True
with Session() as s:
    s.get(User, uid).credit_seconds = 3 * 60.0; s.commit()
r = c.post("/api/jobs/j1/copyright-check", headers=H); v = wait("j1")
ok(v["status"] == "error" and "given back" in v.get("error", ""), f"ACRCloud failing = the check fails ({v})")
with Session() as s:
    ok(abs(s.get(User, uid).credit_seconds - 180.0) < 1e-6, "... and the credits come back")
    s.get(User, uid).credit_seconds = 60.0; s.commit()
r = c.post("/api/jobs/j1/copyright-check", headers=H)   # 1 credit left, 2 needed
ok(r.status_code == 402, f"not enough credits = 402 ({r.status_code})")

cc.ACR_HOST = ""
calls["fail"] = False
with Session() as s:
    s.get(User, uid).credit_seconds = 10 * 60.0; s.commit()
r = c.post("/api/jobs/j1/copyright-check", headers=H); v = wait("j1")
ok(v["status"] == "done" and v["music"]["checked"] is False and not v["music_available"], "without ACRCloud keys: music 'not checked', the rest runs")
print("ALL OK" if not bad else f"{bad} FAILED")
raise SystemExit(1 if bad else 0)
