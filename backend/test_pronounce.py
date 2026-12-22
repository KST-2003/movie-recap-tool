"""Offline: Nara pronunciation dictionary (pronounce.py + pronounce_admin.py). Gemini and the Nara voice are faked.
Run: venv/bin/python test_pronounce.py"""
import os, sys, tempfile, json
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db", TTS_PROVIDER="fake",
                  DUB_PROVIDER="fake", ALLOW_SIGNUP="true", REDIS_URL="", STORAGE_BACKEND="local", PRONOUNCE_SCAN_HOURS="0")
for d in ("data", "up", "out"): os.makedirs(f"{tmp}/{d}")
from fastapi.testclient import TestClient
import main, pronounce, pronounce_admin, nara_tts
from db import AuditLog, Job, Pronunciation, Session, User
from nara_frontend.g2p_my import g2p
from nara_frontend.nara_frontend import LEX, MINED
bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1

def said(text, word):
    """How Nara reads `word` inside `text` with the dictionary of that line."""
    lex = pronounce.lexicon_for(text) or LEX
    whole = g2p(text, lex, MINED)[0]
    return whole

# ---------- seed ----------
n = pronounce.seed()
ok(n >= 35, f"seed adds the owner's verdicts ({n})")
cnt = pronounce.counts()
ok(cnt["context"] == 2 and cnt["approved"] >= 8 and cnt["rejected"] == 5 and cnt["either"] >= 18 and cnt["voice_issue"] == 2, f"verdicts seeded ({cnt})")
ok(pronounce.seed() == 0, "seeding again adds nothing")
with Session() as s:
    s.query(Pronunciation).filter_by(word="ဂျပန်").one().verdict = "rejected"; s.commit()
pronounce.seed()
with Session() as s:
    ok(s.query(Pronunciation).filter_by(word="ဂျပန်").one().verdict == "rejected", "the table (admin decision) wins over the file")
    s.query(Pronunciation).filter_by(word="ဂျပန်").one().verdict = "approved"; s.commit()
pronounce.refresh()

# ---------- the voice's word list ----------
ok("p-ə l-aʔ s-ə t-ɪʔ p-oʊɴ-˥" in said("ပလတ်စတစ်ပုံး ဝယ်တယ်", "ပလတ်စတစ်"), "plastic bucket: no more 'one bucket' split")
ok(g2p("ပလတ်စတစ်ပုံး", LEX, MINED)[0].startswith("p-a-ˀ l-aʔ s-a-ˀ t-ə"), "(Nara alone still splits it: the fix comes from the list)")
ok("p-ə g-aɴ-˧ l-oʊɴ-˥" in said("ပန်းကန်လုံးထဲ ထည့်", "ပန်းကန်"), "ပန်းကန်လုံး said ပကန်")
ok("p-ɪɴ-˧ l-ɛ-˧" in said("ပင်လယ်ထဲ", "ပင်လယ်"), "rejected Gemini reading (ပင်လယ် pə-lɛ) is never used")
ok("ʔ-a-ˀ p-u-˧" in said("အပူကို", "အပူ"), "rejected အပူ keeps Nara's own reading")
ok("dʑ-ə p-aɴ-˧" in said("ဂျပန်နိုင်ငံ", "ဂျပန်"), "approved ဂျပန် used")
with Session() as s:
    s.add(Pronunciation(word="ကော်ဖီ", said="k-ɔ-˧ f-i-˧", verdict="pending", source="gemini", uses=1)); s.commit()
pronounce.refresh()
ok("f-i" not in said("ကော်ဖီသောက်", "ကော်ဖီ"), "a pending suggestion is never used by the voice")
os.environ["PRONOUNCE"] = "0"; pronounce.ENABLED = False
ok(pronounce.lexicon_for("ပန်းကန်") is None, "PRONOUNCE=0 switches it off (Nara's own list)")
pronounce.ENABLED = True

class AnyVocab(dict):
    def __contains__(self, k): return True
    def __getitem__(self, k): return ord(k[0])
v = AnyVocab()
ok(nara_tts._token_pieces("ပန်းကန်", v, pronounce.lexicon_for("ပန်းကန်")) != nara_tts._token_pieces("ပန်းကန်", v, None), "nara_tts passes the list to the converter")

# ---------- words said by meaning ----------
I_LINE, SLAVE_LINE = "ကျွန်မ နာမည်က မြမြပါ။", "ရှင်က ကျွန်မလေ ကျွန်တော်က လင်းကြည့်ဝေပါ။"
ok("tɕ-ə m-a-ˀ" in said(I_LINE, "ကျွန်မ"), "context word: default sense ('I' = ကျမ) before any choice")
asked = []
def fake_ask(prompt, label, ours=True):
    asked.append((label, ours, prompt))
    lines = [json.loads(l) for l in prompt.splitlines() if l.startswith("{")]
    return [{"id": l["id"], "word": "ကျွန်မ", "sense": 1 if "ရှင်က" in l["text"] else 0} for l in lines if "ကျွန်မ" in l["words"]]
pronounce._ask = fake_ask
pronounce.resolve_senses([I_LINE, SLAVE_LINE, "ဒီနေ့ ရာသီဥတု ကောင်းတယ်"])
ok(len(asked) == 1 and asked[0][1] is False, "one request per batch, on the video's own key (not ours)")
ok("tɕ-ʊɴ-˧ m-a-ˀ" in said(SLAVE_LINE, "ကျွန်မ") and "tɕ-ə m-a-ˀ" in said(I_LINE, "ကျွန်မ"), "'slave' line said ကျွန် မ, 'I' line ကျမ")
asked.clear(); pronounce.resolve_senses([I_LINE, "ဒီနေ့ ရာသီဥတု ကောင်းတယ်"])
ok(not asked, "lines already resolved or without such words cost no request")
def broken(*a, **k): raise RuntimeError("503 busy")
pronounce._ask = broken
pronounce.resolve_senses(["ဒီနည်းက လွယ်တယ် ကျွန်မ သိတယ်"])
ok("n-i-˥" in said("ဒီနည်းက လွယ်တယ် ကျွန်မ သိတယ်", "နည်း"), "Gemini failing = default reading, the voice goes on")

# ---------- what counts as audible ----------
ok(not pronounce.audible("ʔ-a-ˀ kʰ-u-ˀ", "ʔ-ə kʰ-u-˧"), "weakened အ + tone only: not audible (owner)")
ok(not pronounce.audible("pʰ-e-˧ pʰ-e-˧", "pʰ-e-˧ b-e-˧"), "voicing only: not audible")
ok(not pronounce.audible("m-a-ˀ h-oʊʔ", "m-ə h-oʊʔ"), "weakened မ: not audible")
ok(pronounce.audible("p-aɴ-˥ g-aɴ-˧", "p-ə g-aɴ-˧") and pronounce.audible("n-e-˥", "n-i-˥"), "ပန်းကန် and နည်း changes are audible")
ok(pronounce.valid("p-ə g-aɴ-˧") and not pronounce.valid("pa-gan") and not pronounce.valid(""), "sound-code check")

# ---------- daily scan ----------
with Session() as s:
    u = User(email="u@example.com", password_hash="x"); s.add(u); s.flush()
    tl = lambda *t: [{"text": x} for x in t]
    s.add(Job(id="n1", user_id=u.id, status="done", params={}, data={"result": {"project": {"tts_model": "nara/mini-v1"}, "timeline": tl(
        "ပုလင်းထဲ ရေထည့်ပါ။", "ကျောက်တုံး တစ်လုံး", "ပင်လယ်ထဲ သွားတယ်။", "ပုလင်း နှစ်လုံး ယူခဲ့။")}}))
    s.add(Job(id="g1", user_id=u.id, status="done", params={}, data={"result": {"project": {"tts_model": "gemini-3.8-flash-tts"}, "timeline": tl("ခွေးလေး ပြေးတယ်")}}))
    s.add(Job(id="e1", user_id=u.id, status="error", params={}, data={}))
    s.commit()
lines, newest = pronounce.new_lines(None, 300)
ok(set(lines) == {"ပုလင်းထဲ ရေထည့်ပါ။", "ကျောက်တုံး တစ်လုံး", "ပင်လယ်ထဲ သွားတယ်။", "ပုလင်း နှစ်လုံး ယူခဲ့။"}, "scan reads only finished Nara videos")
def scan_ask(prompt, label, ours=True):
    asked.append((label, ours, prompt))
    out = []
    for l in (json.loads(x) for x in prompt.splitlines() if x.startswith('{"id"')):
        w = []
        if "ပုလင်း" in l["text"]: w.append({"w": "ပုလင်း", "said": "p-ə l-ɪɴ-˥"})
        if "ပင်လယ်" in l["text"]: w.append({"w": "ပင်လယ်", "said": "p-ə l-ɛ-˧"})              # rejected by the owner before
        if "ကျောက်တုံး" in l["text"]:
            w += [{"w": "ကျောက်တုံး", "said": "tɕ-aʊʔ d-oʊɴ-˥"},                                   # voicing only: dropped
                  {"w": "မရှိ", "said": "m-ə ʃ-i-ˀ"},                                               # not in the line: dropped
                  {"w": "တစ်လုံး", "said": "one-lone"}]                                              # not sound codes: dropped
        out.append({"id": l["id"], "words": w})
    return out
asked.clear(); pronounce._ask = scan_ask
r = pronounce.scan_now()
ok(asked and all(a[1] is True for a in asked), "the scan uses OUR key")
ok("NOT p-ə l-ɛ-˧" in asked[0][2] and "ပန်းကန်: p-ə g-aɴ-˧" in asked[0][2], "Gemini is shown the owner's approved and rejected words")
with Session() as s:
    rows = {p.word: p for p in s.query(Pronunciation).filter_by(source="gemini").all()}
ok(set(rows) == {"ပုလင်း", "ကော်ဖီ"} and rows["ပုလင်း"].verdict == "pending" and rows["ပုလင်း"].uses == 2, f"only the new audible word is queued, with its use count ({r})")
ok(rows["ပုလင်း"].nara == "p-u-ˀ l-ɪɴ-˥" and rows["ပုလင်း"].phrase == "ပုလင်း", "stores Nara's reading and a short real phrase")
r2 = pronounce.scan_now()
ok(r2["lines"] == 0, "the next scan reads only videos made after the last one")
with Session() as s:
    s.add(Job(id="n2", user_id=u.id, status="done", params={}, data={"result": {"project": {"tts_model": "nara/mini-v1"}, "timeline": tl("ပုလင်းခွံ")}})); s.commit()
pronounce.scan_now()
with Session() as s:
    ok(s.query(Pronunciation).filter_by(word="ပုလင်း").one().uses == 3, "a word still waiting gets its uses counted up")

# ---------- admin API ----------
c = TestClient(main.app)
def login(name, admin=False):
    c.post("/api/auth/register", json={"email": name, "password": "password123"})
    if admin:
        with Session() as s:
            s.query(User).filter_by(email=name).one().is_admin = True; s.commit()
    return {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": name, "password": "password123"}).json()["token"]}
usr, adm = login("plain@example.com"), login("boss@example.com", True)
ok(c.get("/api/admin/pronunciations", headers=usr).status_code == 403 and c.get("/api/admin/pronunciations").status_code == 401, "admins only")
L = c.get("/api/admin/pronunciations", headers=adm).json()
ok([i["word"] for i in L["items"]] == ["ပုလင်း", "ကော်ဖီ"] and L["counts"]["pending"] == 2 and L["scan"]["last_scan"], "pending list, most used first, with counts and scan info")
pid = L["items"][0]["id"]
ok(c.post(f"/api/admin/pronunciations/{pid}/decide", headers=adm, json={"verdict": "nonsense"}).status_code == 400, "unknown verdict refused")
ok(c.post(f"/api/admin/pronunciations/{pid}/decide", headers=adm, json={"verdict": "approved", "said": "xx"}).status_code == 400, "bad sound codes refused")
r = c.post(f"/api/admin/pronunciations/{pid}/decide", headers=adm, json={"verdict": "approved"})
ok(r.status_code == 200 and r.json()["decided_by"] == "boss@example.com", "approve")
ok("p-ə l-ɪɴ-˥" in said("ပုလင်းထည့်ပါ။", "ပုလင်း"), "an approved word reaches the voice at once")
c.post(f"/api/admin/pronunciations/{pid}/decide", headers=adm, json={"verdict": "pending"})
ok("p-u-ˀ l-ɪɴ-˥" in said("ပုလင်းထည့်ပါ။", "ပုလင်း"), "moving it back to review takes it out again")
ctx_id = c.get("/api/admin/pronunciations?verdict=context", headers=adm).json()["items"][0]["id"]
ok(c.post(f"/api/admin/pronunciations/{ctx_id}/decide", headers=adm, json={"verdict": "approved"}).status_code == 400, "meaning-dependent words cannot be flattened by a button")
r = c.post("/api/admin/pronunciations", headers=adm, json={"word": "တံခါးပေါက်", "said": "d-ə g-a-˥ b-aʊʔ", "phrase": "တံခါးပေါက်ကို ပိတ်"})
ok(r.status_code == 200 and r.json()["verdict"] == "approved" and r.json()["source"] == "owner", "owner adds a word by hand")
ok(c.post("/api/admin/pronunciations", headers=adm, json={"word": "x", "said": "bad"}).status_code == 400, "hand-added reading must be sound codes")
with Session() as s:
    acts = [a.action for a in s.query(AuditLog).all()]
ok(acts.count("pronunciation.decide") == 2 and acts.count("pronunciation.add") == 1, "decisions are in the audit log")
ok(c.get("/api/admin/audit?action=pronunciation.add", headers=adm).status_code == 200, "audit filter knows the new actions")
pronounce._ask = lambda prompt, label, ours=True: ["p-ə g-aɴ-˧", "b-ə g-aɴ-˧", "nonsense", "p-ə g-aɴ-˧"]
r = c.post("/api/admin/pronunciations/versions", headers=adm, json={"word": "ပန်းကန်", "sounds_like": "ပကန်"}).json()
ok([v["said"] for v in r["versions"]] == ["p-a-ˀ k-aɴ-˧", "p-ə g-aɴ-˧", "b-ə g-aɴ-˧"] and r["nara"].startswith("p-aɴ"), "versions: Nara reading the respelling + Gemini's, invalid / repeated dropped")
pronounce._ask = broken
ok(len(c.post("/api/admin/pronunciations/versions", headers=adm, json={"word": "ပန်းကန်", "sounds_like": "ပကန်"}).json()["versions"]) == 1, "Gemini down: the respelling version still comes")

# teaching with a phrase + an instruction (owner, 2026-12-22)
seen = []
def teach_ask(prompt, label, ours=True):
    seen.append(prompt)
    return {"note": "", "versions": [
        {"for": "ပုလင်းခေါင်း", "reading": "p-ə l-ɪɴ-˥ g-aʊɴ-˥"},        # a piece of the phrase: kept
        {"for": "ရေခဲမုန့်", "reading": "j-e-˧ kʰ-ɛ-˥ m-oʊɴ-ˀ"},      # not in the phrase, not the word: dropped
        {"for": "ပုလင်း", "reading": "p-ə l-ɪɴ-˥ g-aʊɴ-˥"},             # 3 syllables for a 2-syllable word: dropped
        {"for": "ပုလင်း", "reading": "p-ə l-ɪɴ-˥"}]}                    # the word alone: kept
pronounce._ask = teach_ask
body = {"word": "ပုလင်း", "phrase": "ပုလင်းခေါင်းလေး", "sounds_like": "ပလင်းခေါင်းလေး, emphasize more on ခေါင်း, said like ဂေါင်း"}
r = c.post("/api/admin/pronunciations/versions", headers=adm, json=body)
ok(r.status_code == 200 and [(v["for"], v["said"]) for v in r.json()["versions"]] == [("ပုလင်းခေါင်း", "p-ə l-ɪɴ-˥ g-aʊɴ-˥"), ("ပုလင်း", "p-ə l-ɪɴ-˥")],
   f"instruction: a phrase piece and the word kept, outside / wrong-length readings dropped ({r.text[:200]})")
ok("emphasize more on ခေါင်း" in seen[-1] and "ပုလင်းခေါင်းလေး" in seen[-1], "the instruction and the phrase reach Gemini as written")
pronounce._ask = lambda prompt, label, ours=True: {"note": "", "versions": [{"for": "ခရင်မ်", "reading": "kʰ-ə j-ɪɴ-˧"}]}
r = c.post("/api/admin/pronunciations/versions", headers=adm, json={"word": "ခရင်မ်", "phrase": "ခရင်မ်နဲ့", "sounds_like": "kream"})
ok(r.status_code == 200 and r.json()["versions"][0]["said"] == "kʰ-ə j-ɪɴ-˧", f"English letters + a word Nara reads short (ခရင်မ် = kʰ-a-ˀ): the 2-syllable answer is kept ({r.text[:160]})")
now = pronounce.nara_reading("စိတ်ရှည်လက်ရှည်")
pronounce._ask = lambda prompt, label, ours=True: {"note": "", "versions": [{"for": "စိတ်ရှည်လက်ရှည်", "reading": now}]}
r = c.post("/api/admin/pronunciations/versions", headers=adm, json={"word": "စိတ်ရှည်လက်ရှည်", "sounds_like": "ရှည် -> shay"})
ok(r.status_code == 400 and r.json()["detail"] == pronounce_admin.SAME_AS_NOW, f"teaching what Nara already says: told to press 'Nara now is right' ({r.text[:120]})")
pronounce._ask = lambda prompt, label, ours=True: {"note": "The voice cannot stress one word louder.", "versions": []}
r = c.post("/api/admin/pronunciations/versions", headers=adm, json={**body, "sounds_like": "say ခေါင်း louder"})
ok(r.status_code == 400 and r.json()["detail"] == "The voice cannot stress one word louder.", "nothing to change: Gemini's note is shown")
ok(c.post("/api/admin/pronunciations", headers=adm, json={"word": "ပုလင်းခေါင်း", "said": "p-ə l-ɪɴ-˥ g-aʊɴ-˥", "phrase": "ပုလင်းခေါင်းလေး"}).status_code == 200,
   "a phrase piece is saved like a word")
ok("g-aʊɴ" not in pronounce.nara_reading("ပုလင်းတစ်လုံး", pronounce.lexicon_for("ပုလင်းတစ်လုံး")),
   "the phrase entry is used only where the phrase appears")
from nara_frontend.nara_frontend import LEX as _LEX
ok(pronounce.nara_reading("ပုလင်းခေါင်းလေး", {**_LEX, **pronounce.lexicon_for("ပုလင်းခေါင်းလေး")}).startswith("p-ə l-ɪɴ-˥ g-aʊɴ-˥"), "Nara says the taught phrase")

# clips
ok(c.get("/api/admin/pronunciations/clip", params={"phrase": "ပုလင်း"}, headers=adm).status_code == 503 or nara_tts.enabled(), "no Nara on this machine -> 503")
renders = []
import numpy as np
nara_tts.enabled = lambda: True
nara_tts.available = lambda: ["thazin"]
def fake_render(text, voice, speed=1.0, lexicon=None):
    renders.append((text, lexicon.get(pronounce.key("ပုလင်း")) if lexicon else None)); return np.zeros(2400, dtype=np.float32), 0.01
nara_tts.render = fake_render
q = {"phrase": "ပုလင်းထည့်ပါ", "word": "ပုလင်း"}
a1 = c.get("/api/admin/pronunciations/clip", params=q, headers=adm)
a2 = c.get("/api/admin/pronunciations/clip", params={**q, "said": "p-ə l-ɪɴ-˥"}, headers=adm)
c.get("/api/admin/pronunciations/clip", params={**q, "said": "p-ə l-ɪɴ-˥"}, headers=adm)
ok(a1.status_code == 200 and a1.headers["content-type"] == "audio/wav" and a2.status_code == 200, "clips come as WAV")
ok(renders == [("ပုလင်းထည့်ပါ", None), ("ပုလင်းထည့်ပါ", "p-ə l-ɪɴ-˥")], "'now' without the word's entry, 'new' with it; a repeated clip is cached")
ok(c.get("/api/admin/pronunciations/clip", params={**q, "said": "zz"}, headers=adm).status_code == 400, "clip with bad codes refused")
ok(c.get("/api/admin/pronunciations/clip", params={**q, "voice": "Kore"}, headers=adm).status_code == 503, "only Nara voices")
ok(c.post("/api/admin/pronunciations/scan", headers=usr).status_code == 403, "only admins start a scan")

# ---------- saved voice clips (editor re-render) ----------
import pipeline
pronounce._ask = broken
W = "ကော်ဖီသောက်မယ်"
plain = pipeline.clip_name("ဒီနေ့ ရာသီဥတု ကောင်းတယ်", "nara:thazin")
before = pipeline.clip_name(W, "nara:thazin")
ok(plain == pipeline.clip_name("ဒီနေ့ ရာသီဥတု ကောင်းတယ်", "nara:thazin") and before == pipeline.clip_name(W, "nara:thazin"), "clip names are stable")
with Session() as s:
    kid = s.query(Pronunciation).filter_by(word="ကော်ဖီ").one().id
c.post(f"/api/admin/pronunciations/{kid}/decide", headers=adm, json={"verdict": "approved"})
ok(pipeline.clip_name(W, "nara:thazin") != before, "approving a word gives its lines a new clip name (re-voiced on the next edit)")
ok(pipeline.clip_name("ဒီနေ့ ရာသီဥတု ကောင်းတယ်", "nara:thazin") == plain, "lines without the word keep their saved clip")
ok(pipeline.clip_name(W, "Kore") == pipeline.clip_name(W, "Kore") and "pr:" not in pronounce.clip_tag("") , "non-Nara voices unaffected")
c.post(f"/api/admin/pronunciations/{kid}/decide", headers=adm, json={"verdict": "pending"})
ok(pipeline.clip_name(W, "nara:thazin") == before, "back to review = the old saved clip again")
pronounce._senses.clear()
d_slave = pipeline.clip_name(SLAVE_LINE, "nara:thazin")
pronounce._senses[SLAVE_LINE] = {"ကျွန်မ": "tɕ-ʊɴ-˧ m-a-ˀ"}
ok(pipeline.clip_name(SLAVE_LINE, "nara:thazin") != d_slave, "the chosen meaning is part of the clip name")

print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(1 if bad else 0)
