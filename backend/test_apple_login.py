"""Offline test: Sign in with Apple (apple_login.py) + the "Contact admin" link (admin Settings contact_url). Apple is never called.
python test_apple_login.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="",
                  APPLE_SIGNIN="1", APPLE_SERVICES_ID="co.bronicon.recat.web", FREE_SIGNUP="true", CONTACT_URL="")
from fastapi.testclient import TestClient  # noqa: E402

import apple_login  # noqa: E402
import auth  # noqa: E402
import main  # noqa: E402
from db import Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# fake Apple: token "tok:<sub>:<email or ->[:unverified][:aud=...][:bad]"
def fake_verify(token):
    parts = token.split(":")
    if "bad" in parts:
        raise ValueError("Signature verification failed")
    aud = next((p[4:] for p in parts if p.startswith("aud=")), "co.bronicon.recat")
    claims = {"iss": "https://appleid.apple.com", "aud": aud, "sub": parts[1], "email_verified": "false" if "unverified" in parts else "true"}
    if parts[2] != "-":
        claims["email"] = parts[2]
    return claims


apple_login._verify = fake_verify
c = TestClient(main.app)
with Session() as s:
    s.add(User(email="kyaw@icloud.com", password_hash=auth.hash_password("password123"), plan="free"))
    s.add(User(email="boss", password_hash=auth.hash_password("password123"), is_admin=True, is_superadmin=True))
    s.add(User(email="admin2", password_hash=auth.hash_password("password123"), is_admin=True, apple_sub="999"))
    s.commit()
A = lambda tok, **kw: c.post("/api/auth/apple", json={"id_token": tok, "device_id": "dev-apple-test-1", **kw})  # noqa: E731

opts = c.get("/api/auth/options").json()
ok(opts["apple_signin"] is True and opts["contact_url"] is None, "options: Apple on, no contact link yet")
ok(opts["apple_web_client_id"] == "co.bronicon.recat.web", "the website gets the Services ID")

r = A("tok:001.abc.111:Aye@PrivateRelay.AppleID.com")
ok(r.status_code == 200 and r.json()["new_account"] is True and r.json()["email"] == "aye@privaterelay.appleid.com" and r.json()["plan"] == "free",
   "a new Apple user gets a Free account named by the (relay) email")
ok(r.json()["google"]["has_password"] is False, "...with no password of its own (deletes with a tick)")
H = {"Authorization": "Bearer " + r.json()["token"]}
ok(c.get("/api/auth/me", headers=H).status_code == 200, "the token works")
r = A("tok:001.abc.111:-")   # later logins often carry no email
ok(r.status_code == 200 and r.json()["new_account"] is False and r.json()["email"] == "aye@privaterelay.appleid.com", "same Apple id = same account, also without email")
with Session() as s:
    ok(s.query(User).filter_by(apple_sub="001.abc.111").count() == 1, "no second account")

r = A("tok:002.def.222:-")
ok(r.status_code == 200 and r.json()["email"].startswith("apple-002def222"), "no email at all: login name apple-<id>")
r = A("tok:003.x:sneaky@mail.com:unverified")
ok(r.status_code == 200 and r.json()["email"].startswith("apple-003x"), "an unverified email is never used as the login name")
r = A("tok:004:kyaw@icloud.com")
ok(r.status_code == 409 and "already has an account" in r.json()["detail"], "an existing login name is never taken over by email (409)")
ok(A("tok:005:x@y.com:bad").status_code == 422, "a bad signature = 422")
ok(A("tok:006:x@y.com:aud=com.someone.else").status_code == 422, "another app's token = 422")
r = A("tok:010.web:web@icloud.com:aud=co.bronicon.recat.web")
ok(r.status_code == 200 and r.json()["email"] == "web@icloud.com", "a website token (Services ID audience) works")
ok(A("tok:999:-").status_code == 403, "admin accounts cannot use Apple")

# delete an Apple-only account with the tick
r = A("tok:007:del@icloud.com"); h = {"Authorization": "Bearer " + r.json()["token"]}
ok(c.request("DELETE", "/api/account", headers=h, json={"password": ""}).status_code == 400, "deleting without the tick is refused")
ok(c.request("DELETE", "/api/account", headers=h, json={"confirm": True}).status_code == 200, "deleting with the tick works")

os.environ["APPLE_SIGNIN"] = "0"
ok(A("tok:008:a@b.com").status_code == 503 and c.get("/api/auth/options").json()["apple_signin"] is False, "switched off = 503 and no button")

# contact link
boss = c.post("/api/auth/login", json={"email": "boss", "password": "password123", "device_id": "dev-boss-1"}).json()["token"]
B = {"Authorization": "Bearer " + boss}
ok(c.put("/api/admin/settings", headers=B, json={"contact_url": "javascript:alert(1)"}).status_code == 400, "a non-https contact link is refused")
ok(c.put("/api/admin/settings", headers=B, json={"contact_url": "@recatstudio"}).status_code == 200, "a Telegram @name is accepted")
ok(c.get("/api/auth/options").json()["contact_url"] == "https://t.me/recatstudio", "...and served as https://t.me/<name>")
ok(c.get("/api/plans", headers=H).json()["contact_url"] == "https://t.me/recatstudio", "/api/plans carries it for the Profile page")
ok(c.put("/api/admin/settings", headers=B, json={"contact_url": ""}).status_code == 200 and c.get("/api/auth/options").json()["contact_url"] is None, "empty = no button")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
