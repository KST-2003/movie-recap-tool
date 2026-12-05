"""Offline test: plan credits frozen at the plan's end, unfrozen by the Free activation or a renewal, bought credits never touched
(owner, 2026-12-05). python test_plan_credits.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="")
from datetime import timedelta  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import update  # noqa: E402

import auth  # noqa: E402
import main  # noqa: E402
import plan_credits  # noqa: E402
import plans  # noqa: E402
from db import AuditLog, Job, Session, User, utcnow  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


c = TestClient(main.app)
now = utcnow()
with Session() as s:
    s.add(User(email="boss", password_hash=auth.hash_password("password123"), is_admin=True, is_superadmin=True))
    s.add(User(email="pro1", password_hash=auth.hash_password("password123"), plan="pro", daily_minutes=2300, monthly_minutes=2300,
               credit_seconds=600.0, expires_at=now + timedelta(days=3)))
    s.add(User(email="plus2", password_hash=auth.hash_password("password123"), plan="plus", daily_minutes=2000, monthly_minutes=2000,
               expires_at=now + timedelta(days=20)))
    s.commit()
    pro_id = s.query(User).filter_by(email="pro1").one().id
    plus_id = s.query(User).filter_by(email="plus2").one().id
    # 5 credits of the plan used this month, before the end
    s.add(Job(id="j1", user_id=pro_id, status="done", input_key="k", params={}, data={}, charged_seconds=300.0, credit_seconds=0.0,
              created_at=now - timedelta(hours=1)))
    s.commit()


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": "d-" + name + "-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


S, P = login("boss"), login("pro1")
me = c.get("/api/auth/me", headers=P).json()
ok(me["held_credits"] == 0 and me["bought_credits"] == 10, "before the end: nothing frozen, 10 bought credits")

# --- the plan ends ---
with Session() as s:
    s.get(User, pro_id).expires_at = now - timedelta(minutes=1)
    s.commit()
me = c.get("/api/auth/me", headers=P).json()
ok(me["plan"] == "free", "after the end the account is Free")
ok(me["held_credits"] == 2295 and me["bought_credits"] == 10 and me["credit_seconds"] == 600,
   "the plan's leftover (2,300 - 5) is frozen; bought credits stay usable and separate")
c.get("/api/auth/me", headers=P)
with Session() as s:
    u = s.get(User, pro_id)
    ok(u.held_credit_seconds == 2295 * 60, "frozen only once")
    ok(s.query(AuditLog).filter_by(action="plan.end").count() == 1, "the freeze is in the audit log")
row = [x for x in c.get("/api/admin/users", headers=S).json()["items"] if x["email"] == "pro1"][0]
ok(row["held_credits"] == 2295, "the admin sees the frozen credits")

# --- Free activation unfreezes them ---
r = c.patch(f"/api/admin/users/{pro_id}", headers=S, json={"free_activate": True})
ok(r.status_code == 200 and r.json()["held_credits"] == 0 and r.json()["plan_credits"] == 2295, "activation: frozen credits usable again")
with Session() as s:
    u = s.get(User, pro_id)
    act = u.activation_credit_seconds
    ok(abs(u.credit_seconds - (600 + act + 2295 * 60)) < 1e-6, "balance = bought + activation + unfrozen plan credits")

# spending order: activation first, then plan credits, then bought
with Session() as s:
    s.execute(update(User).where(User.id == pro_id).values(**plan_credits.take_values(act + 120)))
    s.commit()
    u = s.get(User, pro_id)
    ok(u.activation_credit_seconds == 0 and u.plan_credit_seconds == 2295 * 60 - 120 and plan_credits.bought_seconds(u) == 600,
       "spend: activation credits, then plan credits; bought untouched")

# --- the Free month ends: plan credits freeze again, bought stay ---
with Session() as s:
    s.get(User, pro_id).free_active_until = utcnow() - timedelta(minutes=1)
    s.commit()
me = c.get("/api/auth/me", headers=P).json()
ok(me["held_credits"] == 2293 and me["plan_credits"] == 0 and me["credit_seconds"] == 600 and me["gemini_key"]["activated"] is False,
   "Free month over: plan credits frozen again (2,293), only the 10 bought credits usable")

# --- renewing the plan unfreezes them ---
r = c.patch(f"/api/admin/users/{pro_id}", headers=S, json={"extend_months": 1})
ok(r.status_code == 200 and r.json()["held_credits"] == 0 and r.json()["plan_credits"] == 2293, "renewal: frozen credits back")

# --- moved to Free before the end date: same as ending now ---
r = c.patch(f"/api/admin/users/{plus_id}", headers=S, json={"plan": "free"})
ok(r.status_code == 200 and r.json()["held_credits"] == 2000, "Plus moved to Free early: its 2,000 unused credits frozen")
ok(plans.plan_of(Session().get(User, plus_id)) == "free", "and it is a Free account")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
