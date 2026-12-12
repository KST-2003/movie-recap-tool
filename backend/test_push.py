"""Offline test: push notifications (push.py). Google (FCM) is never called: the sender is replaced. python test_push.py"""
import json
import os
import tempfile

tmp = tempfile.mkdtemp()
key = os.path.join(tmp, "fcm.json")
with open(key, "w") as f:
    json.dump({"project_id": "recat-test"}, f)
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="",
                  FCM_SERVICE_ACCOUNT_FILE=key)
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import main  # noqa: E402
import push  # noqa: E402
from db import AuditLog, PushMessage, PushToken, Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


SENT = []


def fake_send(token, title, body, push_id, platform="", data=None):
    SENT.append((token, title, body))
    return "dead" if token.startswith("dead") else ("failed" if token.startswith("bad") else "ok")


push._send_one = fake_send
push.start_delivery = lambda *a: push._deliver(*a)   # same thread, so the test can read the result
c = TestClient(main.app)
with Session() as s:
    for name, extra in (("admin1", {"is_admin": True}), ("aye", {}), ("bo", {}), ("cho", {}), ("banned1", {"status": "banned", "is_active": False})):
        s.add(User(email=name, password_hash=auth.hash_password("password123"), plan="free", **extra))
    s.commit()
    ids = {u.email: u.id for u in s.query(User).all()}


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": f"dev-{name}-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


A, U1, U2, U3 = login("admin1"), login("aye"), login("bo"), login("cho")

# phones save tokens
ok(c.post("/api/push/token", headers=U1, json={"token": "tok-aye-1", "platform": "ios"}).status_code == 200, "a phone saves its token")
c.post("/api/push/token", headers=U1, json={"token": "tok-aye-2", "platform": "android"})
c.post("/api/push/token", headers=U2, json={"token": "dead-bo", "platform": "android"})
c.post("/api/push/token", headers=U3, json={"token": "bad-cho", "platform": "android"})
c.post("/api/push/token", headers=U3, json={"token": "tok-aye-2", "platform": "android"})   # aye's phone now used by cho
with Session() as s:
    ok(s.query(PushToken).filter_by(token="tok-aye-2").one().user_id == ids["cho"], "the same phone logging in as another user moves the token")
    s.add(PushToken(token="tok-banned", user_id=ids["banned1"], platform="ios"))
    s.commit()
ok(c.post("/api/push/token", json={"token": "x"}).status_code == 401, "saving a token needs a login")
ok(c.get("/api/admin/push", headers=U1).status_code == 403, "users cannot open the admin push page")

r = c.get("/api/admin/push", headers=A).json()
ok(r["configured"] is True and r["devices"] == 5 and r["users_with_devices"] == 4, f"admin sees phones and users with notifications ({r['devices']}, {r['users_with_devices']})")

# all active users (banned one skipped)
r = c.post("/api/admin/push", headers=A, json={"title": "Hello", "body": "New voices are here", "target": "all"})
ok(r.status_code == 200 and r.json()["devices"] == 4 and r.json()["users"] == 3, f"'all' goes to every active user's phones, not banned ones ({r.json()})")
m = c.get(f"/api/admin/push/{r.json()['id']}", headers=A).json()
ok(m["status"] == "done" and m["sent"] == 2 and m["failed"] == 1 and m["removed"] == 1, f"result counted: 2 sent, 1 failed, 1 dead ({m})")
with Session() as s:
    ok(s.query(PushToken).filter_by(token="dead-bo").count() == 0, "a dead token is deleted")
    ok(s.query(AuditLog).filter_by(action="push.send").count() == 1, "the send is in the audit log")

# single user + batch
SENT.clear()
r = c.post("/api/admin/push", headers=A, json={"title": "Hi Aye", "body": "Your video is ready", "target": "user", "user_ids": [ids["aye"]]})
ok(r.status_code == 200 and r.json()["target_label"] == "aye" and [t for t, *_ in SENT] == ["tok-aye-1"], "a single user gets it on their phone only")
SENT.clear()
r = c.post("/api/admin/push", headers=A, json={"title": "Batch", "body": "Two of you", "target": "batch", "user_ids": [ids["aye"], ids["cho"]]})
ok(r.status_code == 200 and sorted(t for t, *_ in SENT) == ["bad-cho", "tok-aye-1", "tok-aye-2"] and r.json()["target_label"] == "2 users", "a batch goes to the chosen users")
d = c.get(f"/api/admin/push/{r.json()['id']}", headers=A).json()
ok(sorted(d["recipients"]) == ["aye", "cho"], "the detail lists who it was for")
r = c.post("/api/admin/push", headers=A, json={"title": "x", "body": "y", "target": "user", "user_ids": [ids["bo"]]})
ok(r.status_code == 200 and r.json()["devices"] == 0, "a user without the app / notifications: saved (Notifications page), 0 phones")
ok(c.post("/api/admin/push", headers=A, json={"title": "", "body": "y"}).status_code == 400, "a title is needed")
ok(c.post("/api/admin/push", headers=A, json={"title": "t" * 101, "body": "y"}).status_code == 400, "title over 100 characters refused")
ok(c.post("/api/admin/push", headers=A, json={"title": "t", "body": "y" * 501}).status_code == 400, "message over 500 characters refused")
ok(c.post("/api/admin/push", headers=A, json={"title": "t", "body": "y", "target": "batch"}).status_code == 400, "a batch needs users")
lst = c.get("/api/admin/push?page=1&per_page=2", headers=A).json()
ok(lst["total"] == 4 and len(lst["items"]) == 2 and lst["items"][0]["title"] == "x", "history is newest first, paged")

# log out removes the token; message JSON
ok(c.request("DELETE", "/api/push/token", headers=U1, json={"token": "tok-aye-1"}).status_code == 200, "log out removes the phone's token")
with Session() as s:
    ok(s.query(PushToken).filter_by(token="tok-aye-1").count() == 0, "...gone")
j = push.message_json("T", "Title", "Body", 7)["message"]
ok(j["android"]["notification"]["channel_id"] == "recat" and j["android"]["notification"]["icon"] == "ic_stat_recat" and j["data"]["push_id"] == "7",
   "Android gets our channel and white icon")

# not set up
push.KEY_FILE = ""
ok(c.get("/api/admin/push", headers=A).json()["configured"] is False and
   c.post("/api/admin/push", headers=A, json={"title": "t", "body": "y"}).status_code == 503, "without the Firebase key: page says so, sending is 503")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
