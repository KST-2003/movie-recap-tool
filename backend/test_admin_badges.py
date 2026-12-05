"""Offline: admin sidebar badges: jobs in progress (queued + running) and new users since the admin last opened Users.
Run: python test_admin_badges.py"""
import os, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(AZURE_SPEECH_KEY="", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake",
                  DATABASE_URL=f"sqlite:///{tmp}/t.db", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="")
from fastapi.testclient import TestClient  # noqa: E402
import auth  # noqa: E402
from db import Job, Session, User, update_job  # noqa: E402
from main import app  # noqa: E402

c = TestClient(app)
def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond: raise SystemExit(1)

with Session() as s:
    s.add_all([User(email=f"a{i}@x.com", password_hash=auth.hash_password("password1"), is_admin=True) for i in (1, 2)]); s.commit()
tok = lambda e: {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": e, "password": "password1"}).json()["token"]}  # noqa: E731
A1, A2 = tok("a1@x.com"), tok("a2@x.com")
ov = lambda h: c.get("/api/admin/overview", headers=h).json()  # noqa: E731
ok(ov(A1)["new_users"] == 0 and ov(A2)["new_users"] == 0, "first look: old accounts are not counted")
time.sleep(0.05)
with Session() as s:
    users = [User(email=f"u{i}@x.com", password_hash="x") for i in range(3)]
    s.add_all(users); s.add(User(email="a3@x.com", password_hash="x", is_admin=True)); s.commit()
    for i, st in enumerate(["queued", "running", "running", "done"]):
        s.add(Job(id=f"j{i}", user_id=users[0].id, status=st, params={}, data={}))
    s.commit()
ok(ov(A1)["new_users"] == 3 and ov(A2)["new_users"] == 3, "3 new users for both admins (a new admin account is not counted)")
q = ov(A1)["queue"]
ok(q["queued"] + q["running"] == 3, "3 videos in progress")
ok(c.post("/api/admin/users/seen", headers=A1).status_code == 200, "admin 1 opens Users")
ok(ov(A1)["new_users"] == 0 and ov(A2)["new_users"] == 3, "badge gone for admin 1 only")
for j in ("j0", "j1"):
    update_job(j, status="done")
q = ov(A1)["queue"]
ok(q["queued"] + q["running"] == 1, "jobs badge drops when videos finish")
print("ALL OK")
