"""Offline test: admin -> Credit prices (editable credits per function) + Original prices record + refund when GPU speech removal
falls back to Spleeter (owner, 2026-12-05). python test_credit_prices.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, UPLOAD_DIR=tmp, OUTPUT_DIR=tmp, DATABASE_URL=f"sqlite:///{tmp}/t.db", GLOBAL_DAILY_MINUTES="0", GCP_PROJECT_ID="")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import credits  # noqa: E402
import db  # noqa: E402
import main  # noqa: E402
import plans  # noqa: E402
import voxcpm_tts  # noqa: E402
from db import Job, Session, User  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


c = TestClient(main.app)
with Session() as s:
    s.add(User(email="boss", password_hash=auth.hash_password("password123"), is_admin=True, is_superadmin=True))
    s.add(User(email="helper", password_hash=auth.hash_password("password123"), is_admin=True))
    s.add(User(email="pro1", password_hash=auth.hash_password("password123"), plan="pro", credit_seconds=600.0))
    s.commit()


def login(name):
    r = c.post("/api/auth/login", json={"email": name, "password": "password123", "device_id": "d-" + name + "-xxxxxxxx"})
    return {"Authorization": "Bearer " + r.json()["token"]}


S, A = login("boss"), login("helper")

# --- the page's data ---
r = c.get("/api/admin/credit-prices", headers=S)
ok(r.status_code == 200, "superadmin opens Credit prices")
ok(c.get("/api/admin/credit-prices", headers=A).status_code == 403, "a normal admin cannot")
v = r.json()
keys = [x["key"] for x in v["rows"]]
ok(keys[:5] == ["nara", "azure", "gpu", "high", "subtitles"] and "separation" in keys and "thumbnail" in keys and "rerender_percent" in keys,
   "every function is a row")
row = {x["key"]: x for x in v["rows"]}
ok(row["nara"]["price"] == 2 and row["nara"]["free_price"] == 0 and row["separation"]["price"] == 2 and row["separation"]["free_price"] == 0,
   "today's prices: Nara 2 / Free 0, speech removal 2 / Free 0")
ok(row["high"]["est"] and row["high"]["note"], "each voice row carries our cost note")
ok(v["original"]["date"] == "2026-12-05" and v["original"]["prices"]["high"] == 8, "the original record is dated and complete")
ok(v["worth"]["thb"] == 1.25 and "Plus" in v["worth"]["from"], "1 credit is worth 1.25 THB at worst (Plus plan)")

# --- changing prices ---
r = c.put("/api/admin/credit-prices", headers=S, json={"values": {"high": 10, "free_nara": 0.5, "rerender_percent": 50, "free_rerenders": 2}})
ok(r.status_code == 200, "superadmin saves new prices")
ok(credits.rate({"voice_quality": "premium", "voice_type": "Kore"}) == 10, "High quality now 10 credits a minute")
ok(credits.rate({"voice_quality": "standard", "voice_type": "nara:shoon", "plan": "free", "user_key": True}) == 0.5, "Free Nara now 0.5")
ok(plans.public_rates("pro")["high"] == 10 and plans.public_rates("free")["standard"] == 0.5, "the user app's plan rates follow")
ok({x["key"]: x for x in r.json()["rows"]}["high"]["original"] == 8, "the original stays 8 after the change")
ok(c.put("/api/admin/credit-prices", headers=A, json={"values": {"high": 1}}).status_code == 403, "a normal admin cannot change prices")
ok(c.put("/api/admin/credit-prices", headers=S, json={"values": {"nope": 1}}).status_code == 400, "unknown key refused")
ok(c.put("/api/admin/credit-prices", headers=S, json={"values": {"high": -1}}).status_code == 400, "negative refused")
ok(c.put("/api/admin/credit-prices", headers=S, json={"values": {"high": None}}).status_code == 200
   and credits.rate({"voice_quality": "premium", "voice_type": "Kore"}) == 8, "None = back to the original default")
audit = c.get("/api/admin/audit?action=settings.update", headers=S).json()
ok("credit_prices" in str(audit), "changes are in the audit log")

# re-render price follows the page (50 %, 2 free)
with Session() as s:
    j = Job(id="src1", user_id=3, status="done", input_key="k1", params={"voice_quality": "premium", "voice_type": "Kore"}, data={})
    s.add(j)
    s.commit()
    q = main.rerender_quote(s, 3, s.get(Job, "src1"), {"source_duration": 120})
ok(q["free_total"] == 2 and q["percent"] == 50, "re-render quote uses the page's free count and percent")

# --- speech removal charge + refund on fallback ---
voxcpm_tts.separation_enabled = lambda: True
p = {"plan": "pro", "mode": "full", "background": "separate", "voice_quality": "standard", "nara_full": True}
ok(credits.separation_units(p) == 120 and credits.separation_kind(p) == "gpu", "Pro: 2 credits for GPU speech removal")
ok(credits.separation_units({**p, "plan": "free", "user_key": True}) == 0 and credits.separation_kind({**p, "plan": "free"}) == "cpu",
   "Free: Spleeter, 0 credits")
c.put("/api/admin/credit-prices", headers=S, json={"values": {"free_separation": 1, "separation": 3}})
ok(credits.separation_units({**p, "plan": "free"}) == 60 and credits.separation_units(p) == 180, "both speech-removal prices are editable")
c.put("/api/admin/credit-prices", headers=S, json={"values": {"free_separation": None, "separation": None}})

with Session() as s:
    s.add(Job(id="sep1", user_id=3, status="running", input_key="k2", charged_seconds=500.0, credit_seconds=100.0,
              params={**p, "separation_kind": "gpu", "separation_credits": 2}, data={}))
    s.commit()
given = db.refund_part("sep1", 120.0, "separation")
with Session() as s:
    j, u = s.get(Job, "sep1"), s.get(User, 3)
    ok(given == 120 and j.credit_seconds == 0 and j.charged_seconds == 480 and u.credit_seconds == 700,
       "fallback refund: bought credits back first, the rest off the allowance charge")
ok(db.refund_part("sep1", 120.0, "separation") == 0, "refunded only once")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
