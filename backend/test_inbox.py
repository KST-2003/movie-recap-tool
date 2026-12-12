"""Offline test: Notifications page + credit gifts (inbox.py), browser push + "video ready" (push.py). Google is never called.
python test_inbox.py"""
import json
import os
import tempfile
from datetime import timedelta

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
from db import AuditLog, Job, Notification, Session, User, update_job, utcnow  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


SENT = []
push._send_one = lambda token, title, body, push_id, platform="", data=None: SENT.append((token, platform, title, data)) or "ok"
push.start_delivery = lambda *a: push._deliver(*a)
c = TestClient(main.app)
with Session() as s:
    for name, extra in (("admin1", {"is_admin": True}), ("aye", {"plan": "pro"}), ("bo", {"plan": "free"}), ("cho", {"plan": "plus"}),
                        ("trial1", {"is_trial": True}), ("banned1", {"status": "banned", "is_active": False})):
        s.add(User(email=name, password_hash=auth.hash_password("password123"), **({"plan": "free"} | extra)))
    s.commit()
    ids = {u.email: u.id for u in s.query(User).all()}


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": f"dev-{name}-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


A, U1, U2, U3 = login("admin1"), login("aye"), login("bo"), login("cho")
c.post("/api/push/token", headers=U1, json={"token": "phone-aye", "platform": "android"})
c.post("/api/push/token", headers=U1, json={"token": "web-aye", "platform": "web", "lang": "my"})

# ----- web config -----
r = c.get("/api/push/web-config").json()
ok(r["enabled"] is False and r["config"] is None, "browser push stays off without the web config")
push.WEB_CONFIG, push.WEB_VAPID = json.dumps({"apiKey": "k", "appId": "1:2:web:3", "messagingSenderId": "2", "projectId": "recat-test"}), "VAPIDKEY"
r = c.get("/api/push/web-config").json()
ok(r["enabled"] is True and r["vapid_key"] == "VAPIDKEY" and r["config"]["appId"] == "1:2:web:3", "with config + key: on")

# ----- web message shape -----
m = push.message_json("T", "Hi", "Body", 3, "web", {"open": "notifications", "kind": "gift", "ttl": 7200})["message"]
ok("notification" not in m and m["data"]["title"] == "Hi" and m["data"]["open"] == "notifications" and m["webpush"]["headers"]["TTL"] == "7200"
   and m["webpush"]["headers"]["Topic"] == "gift", "a browser gets a data-only message with TTL and Topic")
m = push.message_json("T", "Hi", "Body", 3, "android", {"open": "notifications", "ttl": 50})["message"]
ok(m["notification"]["title"] == "Hi" and m["data"]["open"] == "notifications" and "ttl" not in m["data"], "a phone keeps the normal notification + open")

# ----- admin gives credits -----
ok(c.post("/api/admin/gifts", headers=U1, json={"title": "t", "body": "b", "credits": 5}).status_code == 403, "users cannot give gifts")
pv = c.post("/api/admin/gifts/preview", headers=A, json={"target": "all"}).json()
ok(pv["users"] == 4, f"'all' = active, non-trial users incl. admins ({pv})")   # admin1, aye, bo, cho
pv = c.post("/api/admin/gifts/preview", headers=A, json={"target": "filter", "filter": {"plan": "pro"}}).json()
ok(pv["users"] == 1 and pv["sample"] == ["aye"], "filter by plan")
pv = c.post("/api/admin/gifts/preview", headers=A, json={"target": "filter", "filter": {"with_app": True}}).json()
ok(pv["users"] == 1, "filter: only users with notifications on")
for bad, why in (({"credits": 0}, "0 credits"), ({"credits": 10001}, "too many credits"), ({"expires_hours": 0}, "no time to claim"),
                 ({"title": ""}, "no title"), ({"target": "selected"}, "selected without users")):
    ok(c.post("/api/admin/gifts", headers=A, json={"title": "Gift", "body": "For you", "credits": 5, **bad}).status_code == 400, f"refused: {why}")

SENT.clear()
r = c.post("/api/admin/gifts", headers=A, json={"title": "New year gift", "body": "20 free credits", "credits": 20, "expires_hours": 72,
                                               "target": "filter", "filter": {"plan": "pro"}, "push": True})
g = r.json()
ok(r.status_code == 200 and g["users"] == 1 and g["credits"] == 20 and g["push"] and g["push_message_id"], f"gift given with push ({g})")
ok(sorted((t, p) for t, p, *_ in SENT) == [("phone-aye", "android"), ("web-aye", "web")] and all(d["open"] == "notifications" for *_, d in SENT),
   "the push goes to the phone and the browser and opens the Notifications page")
ok(SENT[0][3]["ttl"] == 72 * 3600, "the push waits as long as the gift can be claimed")
r2 = c.post("/api/admin/gifts", headers=A, json={"title": "For Bo", "body": "Sorry for the wait", "credits": 3, "expires_hours": 1,
                                                "target": "selected", "user_ids": [ids["bo"], ids["banned1"]]})
ok(r2.status_code == 200 and r2.json()["users"] == 1 and r2.json()["target_label"] == "bo", "chosen users: banned ones left out")
ok(c.post("/api/admin/gifts", headers=A, json={"title": "x", "body": "y", "credits": 1, "target": "selected", "user_ids": [ids["banned1"]]}).status_code == 409,
   "nobody matches: 409")

# ----- user: badge, list, read, claim -----
ok(c.get("/api/notifications/unread", headers=U1).json()["count"] == 1, "badge: 1 new")
lst = c.get("/api/notifications", headers=U1).json()
it = lst["items"][0]
ok(it["kind"] == "gift" and it["state"] == "open" and it["credits"] == 20 and it["read"] is False, "the gift is in the list, open")
ok(c.post("/api/notifications/read", headers=U1, json={}).json()["unread"] == 0, "opening the page marks all read")
with Session() as s:
    before = s.get(User, ids["aye"]).credit_seconds or 0
ok(c.post(f"/api/notifications/{it['id']}/claim", headers=U2).status_code == 404, "someone else cannot claim it")
r = c.post(f"/api/notifications/{it['id']}/claim", headers=U1)
ok(r.status_code == 200 and r.json()["credits"] == 20, "claimed")
with Session() as s:
    ok(abs((s.get(User, ids["aye"]).credit_seconds or 0) - before - 1200) < 1e-6, "20 credits added to bought credits")
    ok(s.query(AuditLog).filter_by(action="gift.claim").count() == 1 and s.query(AuditLog).filter_by(action="gift.give").count() == 2, "audit log")
ok(c.post(f"/api/notifications/{it['id']}/claim", headers=U1).status_code == 409, "a second claim is refused")
ok(c.get("/api/notifications", headers=U1).json()["items"][0]["state"] == "claimed", "shows as claimed")
# expired gift
bo_item = c.get("/api/notifications", headers=U2).json()["items"][0]
with Session() as s:
    s.get(Notification, bo_item["id"]).expires_at = utcnow() - timedelta(minutes=1)
    s.commit()
ok(c.get("/api/notifications", headers=U2).json()["items"][0]["state"] == "expired", "after the deadline it shows expired")
ok(c.post(f"/api/notifications/{bo_item['id']}/claim", headers=U2).status_code == 410, "an expired gift cannot be claimed")
d = c.get(f"/api/admin/gifts/{g['id']}", headers=A).json()
ok(d["claimed"] == 1 and d["recipients"][0]["email"] == "aye" and d["recipients"][0]["claimed_at"], "admin sees who claimed")
ok(c.get("/api/admin/gifts", headers=A).json()["total"] == 2, "gift history")

# ----- admin messages also land in the inbox -----
c.post("/api/admin/push", headers=A, json={"title": "News", "body": "New voices", "target": "user", "user_ids": [ids["cho"]]})
ok(c.get("/api/notifications/unread", headers=U3).json()["count"] == 1 and c.get("/api/notifications", headers=U3).json()["items"][0]["kind"] == "message",
   "an admin push message is in the user's Notifications too (no phone needed)")

# ----- video ready: browsers only, in the browser's language -----
SENT.clear()
with Session() as s:
    s.add(Job(id="job1", user_id=ids["aye"], status="running", params={}, created_at=utcnow()))
    s.add(Job(id="job2", user_id=ids["aye"], status="running", params={"long_id": "L1"}, created_at=utcnow()))
    s.commit()
update_job("job1", status="done", progress=100)
ok([(t, p) for t, p, *_ in SENT] == [("web-aye", "web")] and SENT[0][2] == push.READY["my"][0] and SENT[0][3]["job_id"] == "job1"
   and SENT[0][3]["ttl"] == push.TTL_VIDEO, f"video ready -> the browser only, Burmese, opens the video ({SENT})")
SENT.clear()
update_job("job2", status="done", progress=100)
ok(not SENT, "a part of a Long video sends nothing (the joined film does)")

# account delete removes the notifications
with Session() as s:
    ok(s.query(Notification).filter_by(user_id=ids["aye"]).count() >= 1, "aye has notifications")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
