"""Offline test: iPhone Live Activity pushes (live_activity.py). Apple is never called: the sender is replaced. python test_live_activity.py"""
import base64
import json
import os
import tempfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

tmp = tempfile.mkdtemp()
priv = ec.generate_private_key(ec.SECP256R1())
keyfile = os.path.join(tmp, "AuthKey_TEST.p8")
with open(keyfile, "wb") as f:
    f.write(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="",
                  APNS_KEY_FILE=keyfile, APNS_KEY_ID="KEY1234567", APNS_TEAM_ID="3TULJRMNLT")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import db  # noqa: E402
import live_activity as la  # noqa: E402
import main  # noqa: E402
from db import Job, LiveActivity, Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


SENT = []
ANSWER = {}   # token -> (status, reason) per environment


def fake_send(token, env, body, priority):
    SENT.append({"token": token, "env": env, "body": body, "prio": priority})
    return ANSWER.get((token, env), ANSWER.get(token, (200, "")))


la._send = fake_send
la.job_changed = lambda jid: la.follow(jid)   # same thread, so the test can read the result
la.STEP_GAP = 0
c = TestClient(main.app)
with Session() as s:
    for name in ("aye", "bo"):
        s.add(User(email=name, password_hash=auth.hash_password("password123"), plan="pro"))
    s.commit()
    ids = {u.email: u.id for u in s.query(User).all()}


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": f"dev-{name}-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


U1, U2 = login("aye"), login("bo")


def make_job(jid, user, **params):
    with Session() as s:
        s.add(Job(id=jid, user_id=ids[user], status="queued", params=params, data={}))
        s.commit()


def last(token=None):
    hits = [x for x in SENT if token is None or x["token"] == token]
    return hits[-1] if hits else None


# 1. the provider token is a valid ES256 JWT for our key and team
tok = la._provider_token(force=True)
head, claims, sig = tok.split(".")
pad = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))  # noqa: E731
ok(json.loads(pad(head)) == {"alg": "ES256", "kid": "KEY1234567"}, "JWT header names the key")
ok(json.loads(pad(claims))["iss"] == "3TULJRMNLT", "JWT issuer = team id")
raw = pad(sig)
try:
    priv.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                             f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    ok(True, "JWT signature verifies with the public key")
except Exception:
    ok(False, "JWT signature verifies with the public key")
ok(la._provider_token() == tok, "JWT is reused (Apple refuses renewing more than every 20 min)")

# 2. payloads
body, prio = la.payload({"phase": "working", "progress": 0.4, "step": "voice"})
ok(body["aps"]["event"] == "update" and "stale-date" in body["aps"] and "alert" not in body["aps"] and prio == 5, "progress = quiet update, priority 5")
body, prio = la.payload({"phase": "done", "progress": 1, "step": "done"}, "my")
ok(body["aps"]["event"] == "end" and body["aps"]["dismissal-date"] > body["aps"]["timestamp"] and prio == 10, "ready = ends the card, stays a while, priority 10")
ok("အသင့်" in body["aps"]["alert"]["title"], "alert in the app's language (Burmese)")
ok(set(body["aps"]["content-state"]) <= {"phase", "progress", "step", "etaEnd", "queuePos"}, "content-state keys match the app's ContentState")

# 3. registering
ok(c.post("/api/live-activity", headers=U1, json={"activity_id": "act-1", "token": "zz-not-hex"}).status_code == 400, "a bad token is refused")
make_job("jobbo1", "bo")
ok(c.post("/api/live-activity", headers=U1, json={"activity_id": "act-1", "token": "ab" * 32, "job_id": "jobbo1"}).status_code == 404,
   "following someone else's video is refused")
r = c.post("/api/live-activity", headers=U1, json={"activity_id": "act-1", "token": "ab" * 32, "env": "sandbox", "lang": "my", "upload_id": "up-xyz-123"})
ok(r.status_code == 200 and r.json()["pushing"] is True, "card registered before the upload arrived")
ok(not SENT, "nothing pushed while it follows no video")

# 4. the background upload arrives -> the card follows the job
make_job("job1", "aye", client_upload_id="up-xyz-123")
la.link_upload(ids["aye"], "up-xyz-123", "job1")
x = last()
ok(x and x["body"]["aps"]["content-state"]["phase"] == "queued" and x["body"]["aps"]["content-state"]["queuePos"] == 2, "queued state pushed when the job exists (#2: another video waits first)")
ok(x["env"] == "sandbox", "pushed to the environment the app reported")

# 5. progress through db.update_job
la.MIN_GAP = 3600
n = len(SENT)
db.update_job("job1", status="running", stage="Transcribing", progress=12)
ok(len(SENT) == n + 1 and last()["body"]["aps"]["content-state"]["step"] == "translate", "running: step translate pushed")
db.update_job("job1", progress=14)
ok(len(SENT) == n + 1, "small progress inside the gap is not pushed (Apple's budget)")
db.update_job("job1", progress=40, stage="Voiceover")
ok(len(SENT) == n + 2 and last()["body"]["aps"]["content-state"]["step"] == "voice", "a new step is pushed at once")
la.MIN_GAP = 0
db.update_job("job1", progress=50)
ok(abs(last()["body"]["aps"]["content-state"]["progress"] - 0.5) < 0.01, "progress pushed after the gap")
db.update_job("job1", status="done", stage="Done", progress=100, result={"video_url": "x"})
x = last()["body"]["aps"]
ok(x["event"] == "end" and x["content-state"]["phase"] == "done" and "alert" in x, "done: card ended with an alert")
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="act-1").one().ended_at is not None, "ended card is not followed any more")
n = len(SENT)
db.update_job("job1", stage="Done")
ok(len(SENT) == n, "no pushes after the end")

# 6. device render: the server part ends at 70 % and asks to open the app
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-2", "token": "cd" * 32})
make_job("job2", "aye", device_render=True)
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-2", "job_id": "job2"})
db.update_job("job2", status="running", progress=80)
x = last("cd" * 32)["body"]["aps"]["content-state"]
ok(x["step"] == "sound" and abs(x["progress"] - 0.56) < 0.01, "device job: server progress is 70 % of the bar, last server step = sound")
db.update_job("job2", status="done", progress=100, result={"device_plan": {"scenes": []}})
x = last("cd" * 32)["body"]["aps"]
ok(x["event"] == "update" and x["content-state"]["phase"] == "device" and "alert" in x, "device job done on the server: 'open Recat to finish'")
r = c.post("/api/live-activity/end", headers=U1, json={"activity_id": "act-2"})
n = len(SENT)
db.update_job("job2", stage="x")
ok(r.status_code == 200 and len(SENT) == n, "the app ending the card stops the pushes")

# 7. Apple's answers: wrong environment retried once, dead token ends the card
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-3", "token": "ef" * 32, "env": "production"})
make_job("job3", "aye")
ANSWER[("ef" * 32, "production")] = (400, "BadDeviceToken")
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-3", "job_id": "job3"})
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="act-3").one().env == "sandbox", "BadDeviceToken: tried on sandbox and remembered")
ANSWER["ef" * 32] = (410, "Unregistered")
ANSWER.pop(("ef" * 32, "production"))
db.update_job("job3", status="running", progress=20)
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="act-3").one().ended_at is not None, "410 Unregistered: card no longer followed")

# 8. one card per user; another account on the same phone takes the card over
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-4", "token": "aa" * 32})
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-5", "token": "bb" * 32})
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="act-4").one().ended_at is not None, "a new card ends the user's older open card")
c.post("/api/live-activity", headers=U2, json={"activity_id": "act-5", "token": "bb" * 32})
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="act-5").one().user_id == ids["bo"], "the card moves to whoever is logged in now")

# 9. Android: Firebase data message with the state, title and language
FCM = []
la._fcm_ready = lambda: True
la._send_fcm = lambda row, state: (FCM.append((row.token, row.title, row.lang, row.kind, state)) or (200, ""))
ftok = "fcmTok:APA91b_x-y"
r = c.post("/api/live-activity", headers=U1, json={"activity_id": "and-1", "token": ftok, "env": "fcm", "lang": "my", "title": "My film", "kind": "recap"})
ok(r.status_code == 200, "Android card registered with its Firebase token")
make_job("job4", "aye")
c.post("/api/live-activity", headers=U1, json={"activity_id": "and-1", "job_id": "job4"})
db.update_job("job4", status="running", progress=50)
ok(FCM and FCM[-1][0] == ftok and FCM[-1][1] == "My film" and FCM[-1][2] == "my" and FCM[-1][4]["step"] == "voice", "Android gets the state + title + language")
n = len(SENT)
db.update_job("job4", status="done", progress=100, result={})
ok(FCM[-1][4]["phase"] == "done" and len(SENT) == n, "Android ready goes through Firebase, not Apple")
la._send_fcm = lambda row, state: (404, "NOT_FOUND UNREGISTERED")
c.post("/api/live-activity", headers=U1, json={"activity_id": "and-2", "token": ftok, "env": "fcm"})
make_job("job5", "aye")
c.post("/api/live-activity", headers=U1, json={"activity_id": "and-2", "job_id": "job5"})
with Session() as s:
    ok(s.query(LiveActivity).filter_by(activity_id="and-2").one().ended_at is not None, "uninstalled Android app: card no longer followed")

# 10. Long video: one card for the whole film
from db import LongVideo  # noqa: E402
with Session() as s:
    s.add(LongVideo(id="long1", user_id=ids["aye"], title="Film", parts=3, part_seconds=600, seconds=1500, status="uploading"))
    s.commit()
ok(c.post("/api/live-activity", headers=U2, json={"activity_id": "act-x", "token": "12" * 32, "long_id": "long1"}).status_code == 404,
   "following someone else's Long video is refused")
c.post("/api/live-activity", headers=U1, json={"activity_id": "act-l", "token": "99" * 32, "long_id": "long1", "kind": "long"})
x = last("99" * 32)["body"]["aps"]["content-state"]
ok(x["phase"] == "uploading" and x["parts"] == 3, "Long video card starts while the parts upload")
make_job("lp0", "aye", long_id="long1", long_index=0)
make_job("lp1", "aye", long_id="long1", long_index=1)
db.update_job("lp0", status="running", progress=50)
x = last("99" * 32)["body"]["aps"]["content-state"]
ok(x["step"] == "parts" and x["part"] == 1 and 0.1 < x["progress"] < 0.25, "part 1 of 3 running: one bar over the whole film")
db.update_job("lp0", status="done", progress=100, result={})
x = last("99" * 32)["body"]["aps"]["content-state"]
ok(x["part"] == 2, "part 1 done: card says part 2 of 3")
with Session() as s:
    s.get(LongVideo, "long1").status = "done"
    s.commit()
la.follow_long("long1")
x = last("99" * 32)["body"]["aps"]
ok(x["event"] == "end" and x["content-state"]["phase"] == "done", "the whole film ready: card ended with an alert")

# 11. nothing configured = nothing pushed, nothing breaks
la.KEY_FILE = ""
la.job_changed = main.live_activity.job_changed if False else la.__dict__["follow"]
import importlib  # noqa: E402
real = importlib.reload(la)
real._send = fake_send
real.KEY_FILE = ""
real._fcm_ready = lambda: False
n = len(SENT)
real.job_changed("job3")
ok(len(SENT) == n, "no key on the server: job_changed does nothing")

print("\n" + ("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}"))
raise SystemExit(1 if FAILS else 0)
