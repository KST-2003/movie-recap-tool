"""Offline test: sign up / log in with Google (google_login.py). Google is never called: the token check is replaced.
python test_google_login.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="",
                  GOOGLE_CLIENT_ID="web-123.apps.googleusercontent.com", GOOGLE_IOS_CLIENT_ID="ios-456.apps.googleusercontent.com",
                  FREE_SIGNUP="true")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import google_login  # noqa: E402
import main  # noqa: E402
from db import AuditLog, Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# fake Google: token "tok:<sub>:<email>[:unverified][:aud=...][:bad]"
def fake_verify(token):
    parts = token.split(":")
    if "bad" in parts:
        raise ValueError("Wrong number of segments")
    aud = next((p[4:] for p in parts if p.startswith("aud=")), "web-123.apps.googleusercontent.com")
    return {"iss": "https://accounts.google.com", "aud": aud, "sub": parts[1], "email": parts[2].upper(),
            "email_verified": "unverified" not in parts, "name": "Test"}


google_login._verify = fake_verify
c = TestClient(main.app)
with Session() as s:
    s.add(User(email="kyaw@gmail.com", password_hash=auth.hash_password("password123"), plan="free"))
    s.add(User(email="admin1", password_hash=auth.hash_password("password123"), is_admin=True, google_sub="999"))
    s.add(User(email="banned1", password_hash=auth.hash_password("password123"), plan="free", google_sub="555", status="banned", is_active=False))
    s.commit()

G = lambda tok, **kw: c.post("/api/auth/google", json={"id_token": tok, "device_id": "dev-google-test-1", **kw})  # noqa: E731

ok(c.get("/api/auth/options").json()["google_client_id"] == "web-123.apps.googleusercontent.com", "the login page gets the Web client ID")
ok(c.get("/api/auth/options").json()["google_ios_client_id"] == "ios-456.apps.googleusercontent.com", "...and the iPhone app the iOS client ID")

# new user
r = G("tok:111:aye@gmail.com")
ok(r.status_code == 200 and r.json()["new_account"] is True and r.json()["email"] == "aye@gmail.com" and r.json()["plan"] == "free",
   "a new Google user gets a Free account named by the (lower-case) email")
ok(r.json()["google"] == {"connected": True, "email": "aye@gmail.com", "has_password": False}, "...connected, no password of its own")
H = {"Authorization": "Bearer " + r.json()["token"]}
ok(c.get("/api/auth/me", headers=H).status_code == 200, "the token works like a password login's")
# same user again
r = G("tok:111:aye@gmail.com")
ok(r.status_code == 200 and r.json()["new_account"] is False, "the same Google account logs into the same user")
with Session() as s:
    ok(s.query(User).filter_by(google_sub="111").count() == 1, "no second account")
# iOS client audience accepted, others refused
ok(G("tok:111:aye@gmail.com:aud=ios-456.apps.googleusercontent.com").status_code == 200, "a token for our iOS client is accepted")
ok(G("tok:111:aye@gmail.com:aud=someone-else").status_code == 422, "a token for another app is refused")
ok(G("tok:222:new@gmail.com:unverified").status_code == 422, "unverified email refused (422)")
ok(G("tok:bad").status_code == 422, "an invalid token refused (422)")
# never linked by email
r = G("tok:333:kyaw@gmail.com")
ok(r.status_code == 409 and r.json()["detail"] == google_login.EMAIL_EXISTS, "email already a login here: 409, not linked")
with Session() as s:
    ok(s.query(User).filter_by(email="kyaw@gmail.com").one().google_sub is None, "...and nothing was written to that account")
ok(G("tok:555:b@gmail.com").status_code == 403, "a banned account is refused (403)")
ok(G("tok:999:a@gmail.com").status_code == 403, "admin accounts cannot sign in with Google")

# connect from Profile, then disconnect
r = c.post("/api/auth/login", json={"email": "kyaw@gmail.com", "password": "password123", "device_id": "dev-kyaw-xxxxxxxx"})
K = {"Authorization": "Bearer " + r.json()["token"]}
ok(c.post("/api/auth/google/link", headers=K, json={"id_token": "tok:111:aye@gmail.com"}).status_code == 409,
   "connecting a Google account another user has: 409")
r = c.post("/api/auth/google/link", headers=K, json={"id_token": "tok:333:kyaw@gmail.com"})
ok(r.status_code == 200 and r.json()["connected"] and r.json()["has_password"], "connected from Profile")
r = G("tok:333:kyaw@gmail.com")
ok(r.status_code == 200 and r.json()["email"] == "kyaw@gmail.com", "...then Google logs into that account")
r = c.delete("/api/auth/google/link", headers=K)
ok(r.status_code == 200 and not r.json()["connected"], "an account with a password can disconnect Google")
r = c.delete("/api/auth/google/link", headers=H)
ok(r.status_code == 409 and r.json()["detail"] == google_login.LAST_METHOD, "Google as the only way to log in cannot be disconnected")
ok(c.post("/api/auth/google/link", json={"id_token": "tok:1:x@y"}).status_code == 401, "link needs a login")
with Session() as s:
    ok(s.query(AuditLog).filter_by(action="user.google").count() == 2, "connect / disconnect are in the audit log")

# a Google-only account deletes itself with a confirmation instead of a password
ok(c.request("DELETE", "/api/account", headers=H, json={}).status_code == 400, "Google-only account: delete needs the confirmation")
ok(c.request("DELETE", "/api/account", headers=H, json={"confirm": True}).status_code == 200, "...and works with it")

# off when no client ID
google_login.WEB_CLIENT_ID = ""
ok(G("tok:777:z@gmail.com").status_code == 503 and c.get("/api/auth/options").json()["google_client_id"] is None, "off without a client ID")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
