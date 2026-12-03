"""Offline test: "Create account" on the login page makes a FREE-plan account (owner, 2026-12-03).
Scenarios: a new user signs up and is logged in at once on the Free plan (own Gemini key needed, no end date, no editor);
the same username twice, a bad username, a short password, a wrong referral code are refused; a good referral code is kept;
the account then logs in with the same password; FREE_SIGNUP=false closes it. Run: python test_signup.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db",
                  GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="", TRUST_PROXY="1")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)
from fastapi.testclient import TestClient  # noqa: E402
import auth  # noqa: E402
import main  # noqa: E402
import referrals  # noqa: E402
from db import ReferralCode, Session, User  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


c = TestClient(main.app, raise_server_exceptions=False)
check(c.get("/api/auth/options").json() == {"free_signup": True}, "the login page is told that sign-up is open")
r = c.post("/api/auth/signup", json={"username": "  Mg.Mg ", "password": "my-password-1", "device_id": "dev-a"}, headers={"X-Forwarded-For": "1.1.1.1"})
body = r.json()
check(r.status_code == 200 and body["token"] and body["email"] == "mg.mg", f"a new user signs up and is logged in at once ({r.status_code})")
check(body["plan"] == "free" and body["gemini_key"]["needed"] and not body["gemini_key"]["activated"] and not body["usage_by_key"] and not body["expires_at"],
      "...on the Free plan, not activated yet (no key in use), no end date")
with Session() as s:
    u = s.query(User).filter_by(email="mg.mg").one()
    check(u.plan == "free" and not u.is_admin and not u.is_trial and u.device_limit == 1 and u.status == "active", "stored as a normal Free account, one device")
me = c.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
check(me.status_code == 200 and me.json()["plan"] == "free", "the token works")
check(c.post("/api/auth/login", json={"email": "mg.mg", "password": "my-password-1"}).status_code == 200, "logs in again with the password they chose")
r = c.post("/api/auth/signup", json={"username": "MG.MG", "password": "another-pass"}, headers={"X-Forwarded-For": "1.1.1.2"})
check(r.status_code == 409 and "taken" in r.json()["detail"], "the same username again (any case) is refused")
check(c.post("/api/auth/signup", json={"username": "a b", "password": "my-password-1"}, headers={"X-Forwarded-For": "1.1.1.3"}).status_code == 400, "a username with a space is refused")
check(c.post("/api/auth/signup", json={"username": "shortpw", "password": "1234567"}, headers={"X-Forwarded-For": "1.1.1.4"}).status_code == 400, "a password under 8 characters is refused")
r = c.post("/api/auth/signup", json={"username": "withbad", "password": "my-password-1", "referral_code": "RC-NOPE1234"}, headers={"X-Forwarded-For": "1.1.1.5"})
check(r.status_code == 400 and r.json()["detail"] == referrals.INVALID, "a wrong referral code is refused (no account made)")
with Session() as s:
    check(s.query(User).filter_by(email="withbad").count() == 0, "...and no account was made")
    boss = User(email="boss", password_hash=auth.hash_password("x" * 10), is_admin=True)
    s.add(boss)
    s.flush()
    s.add(ReferralCode(code="RC-GOODCODE", admin_id=boss.id, active=True))
    s.commit()
r = c.post("/api/auth/signup", json={"username": "friend", "password": "my-password-1", "referral_code": "goodcode"}, headers={"X-Forwarded-For": "1.1.1.6"})
check(r.status_code == 200 and r.json()["referral_code"] == "RC-GOODCODE", "a good referral code is kept on the new account")
codes = [c.post("/api/auth/signup", json={"username": f"spam{i}", "password": "my-password-1"}, headers={"X-Forwarded-For": "9.9.9.9"}).status_code for i in range(12)]
check(codes.count(200) == 10 and codes[-1] == 429, f"one address can make 10 accounts an hour, then 429 ({codes})")
main.FREE_SIGNUP = False
check(c.get("/api/auth/options").json()["free_signup"] is False and
      c.post("/api/auth/signup", json={"username": "late", "password": "my-password-1"}, headers={"X-Forwarded-For": "1.1.1.7"}).status_code == 403,
      "FREE_SIGNUP=false: the button goes away and sign-up is refused")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
