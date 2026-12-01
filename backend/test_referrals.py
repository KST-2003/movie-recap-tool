"""Offline test: admins make referral codes, accounts get them (Add user, Manage, or the user typing it once), the superadmin sees which admin
brought which users, admins see only their own. Run: python test_referrals.py"""
import os, tempfile
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="fake", DATABASE_URL=f"sqlite:///{tmp}/t.db",
                  GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)
from fastapi.testclient import TestClient
import auth, main, ratelimit, referrals
from db import AuditLog, Session, User


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: raise SystemExit(1)


with Session() as s:
    s.add(User(email="boss", password_hash="x", is_admin=True, is_superadmin=True))
    s.add(User(email="ann", password_hash="x", is_admin=True)); s.add(User(email="ben", password_hash="x", is_admin=True))
    s.add(User(email="uma", password_hash="x")); s.add(User(email="vic", password_hash="x")); s.commit()
    tok = lambda e: {"Authorization": f"Bearer {auth.make_token(s.query(User).filter_by(email=e).one())}"}
    BOSS, ANN, BEN, UMA, VIC = tok("boss"), tok("ann"), tok("ben"), tok("uma"), tok("vic")
    ids = {u.email: u.id for u in s.query(User).all()}
c = TestClient(main.app)

# codes
ok(referrals.normalize(" rc k7m2-pq9x ") == "RC-K7M2PQ9X" and referrals.normalize("k7m2pq9x") == "RC-K7M2PQ9X", "codes are typed in any form")
ok(c.post("/api/admin/referral-codes", json={}, headers=UMA).status_code in (401, 403), "a user cannot make codes")
a1 = c.post("/api/admin/referral-codes", json={"note": "Facebook group"}, headers=ANN).json()
a2 = c.post("/api/admin/referral-codes", json={}, headers=ANN).json()
b1 = c.post("/api/admin/referral-codes", json={"note": "Mandalay"}, headers=BEN).json()
ok(a1["code"].startswith("RC-") and len(a1["code"]) == 11 and a1["note"] == "Facebook group" and a1["users"] == 0, "admin makes a code")
ok(len({a1["code"], a2["code"], b1["code"]}) == 3, "codes are unique")
ann_list = c.get("/api/admin/referral-codes", headers=ANN).json()
ok([i["id"] for i in ann_list["items"]] == [a2["id"], a1["id"]] and not ann_list["can_see_all"] and "by_admin" not in ann_list, "an admin lists only their own codes")
ok(c.patch(f"/api/admin/referral-codes/{b1['id']}", json={"active": False}, headers=ANN).status_code == 404, "an admin cannot change another admin's code")
ok(c.get(f"/api/admin/referral-codes/{b1['id']}/users", headers=ANN).status_code == 404, "... nor see who used it")

# Add user with a code
r = c.post("/api/admin/users", json={"username": "newbie", "referral_code": a1["code"].lower()}, headers=BEN)
ok(r.status_code == 200 and r.json()["referral"] is None, "Ben adds a user with Ann's code (Ben does not see whose code it is)")
r = c.post("/api/admin/users", json={"username": "newbie2", "referral_code": "RC-NOPE1234"}, headers=ANN)
ok(r.status_code == 400 and r.json()["detail"] == referrals.INVALID, "a wrong code in Add user is refused")
r = c.post("/api/admin/users", json={"username": "newbie3", "referral_code": b1["code"]}, headers=BEN)
ok(r.status_code == 200 and r.json()["referral"]["code"] == b1["code"], "Ben adds a user with his own code and sees it")

# the user types it
ok(c.get("/api/auth/me", headers=UMA).json()["referral_code"] is None, "/me: no code yet")
r = c.post("/api/referral", json={"code": "RC-WRONG999"}, headers=UMA)
ok(r.status_code == 400 and r.json()["detail"] == referrals.INVALID, "a wrong code is refused")
r = c.post("/api/referral", json={"code": a2["code"][3:]}, headers=UMA)
ok(r.status_code == 200 and r.json()["referral_code"] == a2["code"], "the user enters a code (without the RC- prefix)")
ok(c.get("/api/auth/me", headers=UMA).json()["referral_code"] == a2["code"], "/me shows the code")
r = c.post("/api/referral", json={"code": b1["code"]}, headers=UMA)
ok(r.status_code == 409 and r.json()["detail"] == referrals.ALREADY, "a second code is refused")
ok(c.post("/api/referral", json={"code": a1["code"]}, headers=ANN).status_code == 400, "admins do not use codes")

# switched-off code
c.patch(f"/api/admin/referral-codes/{b1['id']}", json={"active": False}, headers=BEN)
ok(c.post("/api/referral", json={"code": b1["code"]}, headers=VIC).status_code == 400, "a switched-off code cannot be used")
c.patch(f"/api/admin/referral-codes/{b1['id']}", json={"active": True}, headers=BEN)

# guessing limit
ratelimit.reset_all()
codes = [c.post("/api/referral", json={"code": f"RC-GUESS{i:03d}"}, headers=VIC).status_code for i in range(11)]
ok(codes[:10] == [400] * 10 and codes[10] == 429, "10 tries an hour, then 429")
ratelimit.reset_all()

# Manage: admin may add when empty, only the owner changes / removes
vic = ids["vic"]
ok(c.patch(f"/api/admin/users/{vic}", json={"referral_code": b1["code"]}, headers=BEN).status_code == 200, "an admin adds a code to an account without one")
ok(c.patch(f"/api/admin/users/{vic}", json={"referral_code": a1["code"]}, headers=ANN).status_code == 403, "an admin cannot change a code that is set")
ok(c.patch(f"/api/admin/users/{vic}", json={"referral_code": ""}, headers=BEN).status_code == 403, "an admin cannot remove it")
r = c.patch(f"/api/admin/users/{vic}", json={"referral_code": a1["code"]}, headers=BOSS)
ok(r.status_code == 200 and r.json()["referral"]["admin_label"] == "ann", "the owner changes it")
ok(c.patch(f"/api/admin/users/{ids['ann']}", json={"referral_code": b1["code"]}, headers=BOSS).status_code == 400, "admin accounts get no code")

# what the owner sees
own = c.get("/api/admin/referral-codes", headers=BOSS).json()
by = {a["admin_label"]: a for a in own["by_admin"]}
ok(own["can_see_all"] and len(own["items"]) == 3, "the owner sees every code")
ok(by["ann"]["users"] == 3 and by["ann"]["codes"] == 2 and by["ben"]["users"] == 1, "totals per admin: Ann 3 users, Ben 1")
ok(own["referred_total"] == 4, "4 accounts came with a code")
users = c.get(f"/api/admin/users?referred_by={ids['ann']}", headers=BOSS).json()
ok(sorted(u["email"] for u in users["items"]) == ["newbie", "uma", "vic"] and all(u["referral"]["admin_label"] == "ann" for u in users["items"]),
   "the owner filters users by the admin who brought them")
ok(c.get(f"/api/admin/users?referred_by={ids['ann']}", headers=BEN).status_code == 403, "Ben cannot list Ann's users")
mine = c.get(f"/api/admin/users?referred_by={ids['ben']}", headers=BEN).json()
ok([u["email"] for u in mine["items"]] == ["newbie3"], "Ben lists his own")
everyone = {u["email"]: u for u in c.get("/api/admin/users?per_page=100", headers=BEN).json()["items"]}
ok(everyone["uma"]["referral"] is None and everyone["newbie3"]["referral"]["code"] == b1["code"], "in the user list Ben sees only his own referrals")
who = c.get(f"/api/admin/referral-codes/{a1['id']}/users", headers=ANN).json()
ok(sorted(u["email"] for u in who["users"]) == ["newbie", "vic"], "Ann sees who used her code")

# delete rules
ok(c.delete(f"/api/admin/referral-codes/{a1['id']}", headers=ANN).status_code == 400, "a used code cannot be deleted")
extra = c.post("/api/admin/referral-codes", json={}, headers=ANN).json()
ok(c.delete(f"/api/admin/referral-codes/{extra['id']}", headers=ANN).status_code == 200, "an unused code can be deleted")

with Session() as s:
    acts = {a.action for a in s.query(AuditLog).all()}
ok({"referral.create", "referral.update", "referral.delete", "referral.use", "user.update"} <= acts, "audit log has the referral actions")
ok(c.get("/api/admin/audit?action=referral.use", headers=BOSS).status_code == 200, "audit filter knows the new actions")
# ---------- normal users have personal invite codes too ----------
ratelimit.reset_all()
with Session() as s:
    s.add(User(email="wes", password_hash="x")); s.add(User(email="xia", password_hash="x")); s.commit()
    WES = {"Authorization": f"Bearer {auth.make_token(s.query(User).filter_by(email='wes').one())}"}
    XIA = {"Authorization": f"Bearer {auth.make_token(s.query(User).filter_by(email='xia').one())}"}
ok(c.get("/api/auth/me", headers=WES).json()["my_invite"] is None, "/me: no invite code until the user asks")
w1 = c.post("/api/referral/mine", headers=WES).json()
w2 = c.post("/api/referral/mine", headers=WES).json()
ok(w1["code"].startswith("RC-") and w1 == w2 and w1["joined"] == 0, "a user gets ONE personal invite code (same code when asked again)")
ok(c.post("/api/referral/mine", headers=ANN).status_code == 400, "admins make codes on the admin page, not here")
r = c.post("/api/referral", json={"code": w1["code"]}, headers=WES)
ok(r.status_code == 400 and r.json()["detail"] == referrals.OWN, "a user cannot use their own code")
ok(c.post("/api/referral", json={"code": w1["code"]}, headers=XIA).status_code == 200, "a friend enters the user's code")
r = c.post("/api/admin/users", json={"username": "friend2", "referral_code": w1["code"]}, headers=BEN)
ok(r.status_code == 200, "an admin can type a user's invite code in Add user")
ok(c.get("/api/auth/me", headers=WES).json()["my_invite"]["joined"] == 2, "the user sees how many accounts joined with their code")
own = c.get("/api/admin/referral-codes", headers=BOSS).json()
wes_row = next(a for a in own["by_admin"] if a["admin_label"] == "wes")
ok(wes_row["owner_is_user"] and wes_row["users"] == 2 and not next(a for a in own["by_admin"] if a["admin_label"] == "ann")["owner_is_user"],
   "the owner sees users as referrers too, marked as users")
ok(all(i["admin_label"] != "wes" for i in c.get("/api/admin/referral-codes", headers=BEN).json()["items"]), "other admins do not see users' codes")

# ---------- the code is typed on the LOGIN page (owner, 2026-12-01) ----------
ratelimit.reset_all()
with Session() as s:
    s.add(User(email="yan", password_hash=auth.hash_password("pw-yan-123"))); s.commit()
login = lambda **kw: c.post("/api/auth/login", json={"email": "yan", "password": "pw-yan-123", **kw})
r = login(referral_code="RC-WRONG777")
ok(r.status_code == 400 and r.json()["detail"] == referrals.INVALID, "a wrong code on the login page: told, not logged in")
ok(login(referral_code="").status_code == 200 and login().status_code == 200, "the field is optional")
r = login(referral_code=w1["code"].lower())
ok(r.status_code == 200, "login with a friend's code works")
with Session() as s:
    ok(s.query(User).filter_by(email="yan").one().referral_code_id is not None, "... and the account now carries the code")
ok(login(referral_code="RC-WRONG777").status_code == 200, "an account that already has a code ignores the field (e.g. another device)")
r = c.post("/api/auth/login", json={"email": "wes", "password": "x", "referral_code": w1["code"]})
ok(r.status_code == 401, "a wrong password is still just a wrong password")

# ---------- admins choose their own code (or a random one) ----------
k = c.post("/api/admin/referral-codes", json={"code": "kyaw 2026", "note": "my name"}, headers=ANN)
ok(k.status_code == 200 and k.json()["code"] == "RC-KYAW2026", "an admin sets their own code (any case, spaces ignored)")
ok(c.post("/api/admin/referral-codes", json={"code": "RC-KYAW2026"}, headers=BEN).status_code == 409, "a taken code is refused")
for bad in ("AB", "THISISWAYTOOLONG", "KYAW!"):
    r = c.post("/api/admin/referral-codes", json={"code": bad}, headers=ANN)
    ok(r.status_code == 400 and r.json()["detail"] == referrals.CUSTOM_BAD, f"a bad own code is refused ({bad})")
ok(c.post("/api/admin/referral-codes", json={"code": ""}, headers=ANN).json()["code"].startswith("RC-"), "empty = random code")
rc = c.post("/api/admin/referral-codes", json={"code": "RCMOVIE"}, headers=ANN).json()
ratelimit.reset_all()
with Session() as s:
    s.add(User(email="zed", password_hash="x")); s.add(User(email="zoe", password_hash="x")); s.add(User(email="zia", password_hash="x")); s.commit()
    Z = {e: {"Authorization": f"Bearer {auth.make_token(s.query(User).filter_by(email=e).one())}"} for e in ("zed", "zoe", "zia")}
ok(c.post("/api/referral", json={"code": "kyaw2026"}, headers=Z["zed"]).json().get("referral_code") == "RC-KYAW2026", "a user types it without RC-")
ok(c.post("/api/referral", json={"code": "RC-KYAW2026"}, headers=Z["zoe"]).json().get("referral_code") == "RC-KYAW2026", "... or with RC-")
ok(c.post("/api/referral", json={"code": "RC-RCMOVIE"}, headers=Z["zia"]).json().get("referral_code") == rc["code"], "a custom code starting with RC is found too")

# ---------- the owner makes a code FOR an admin ----------
g = c.post("/api/admin/referral-codes", json={"admin_id": ids["ben"], "code": "BEN2026"}, headers=BOSS)
ok(g.status_code == 200 and g.json()["admin_id"] == ids["ben"] and g.json()["admin_label"] == "ben", "the owner gives Ben a code")
ok(any(i["code"] == "RC-BEN2026" for i in c.get("/api/admin/referral-codes", headers=BEN).json()["items"]), "Ben sees it as his own code")
ok(c.post("/api/admin/referral-codes", json={"admin_id": ids["ben"]}, headers=ANN).status_code == 403, "an admin cannot make codes for another admin")
ok(c.post("/api/admin/referral-codes", json={"admin_id": ids["uma"]}, headers=BOSS).status_code == 400, "codes are only given to admins")
ok(any(a["label"] == "ben" for a in c.get("/api/admin/referral-codes", headers=BOSS).json()["admins"]), "the owner gets the list of admins to choose from")

print("all referral checks passed")
