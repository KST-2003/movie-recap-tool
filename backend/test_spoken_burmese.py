"""Offline: written -> spoken Burmese for the voices (spoken_burmese.py + pronunciation/*.jsonl). Run: venv/bin/python test_spoken_burmese.py"""
import json, os, shutil, sys, tempfile, time
import spoken_burmese as sb

bad = 0
def ok(c, what):
    global bad
    print(("ok   " if c else "FAIL ") + what); bad += 0 if c else 1

rows = sb.load()
words = [r for r in rows if r["type"] == "word"]
ex = sb.examples()
fails = [(w, sb.spoken(w, every_row=True), e) for w, e in ex]
fails = [f for f in fails if f[1] != f[2]]
for w, got, e in fails:
    print(f"     {w} -> {got} (wanted {e})")
ok(len(ex) >= 20 and not fails, f"all {len(ex)} example sentences come out as written there (whole table, as if every row were approved)")
wrong = [(r["written"], sb.spoken(r["written"], every_row=True), r["spoken"]) for r in words if (r.get("where") or "anywhere") != "sentence_end" and sb.spoken(r["written"], every_row=True) != r["spoken"]]
for w in wrong[:10]:
    print("    ", w)
ok(not wrong, f"each of the {len(words)} word rules, said on its own, gives its spoken form")
twice = [t for t in [r["written"] for r in words] + [w for w, _ in ex] if sb.spoken(sb.spoken(t)) != sb.spoken(t) or sb.spoken(sb.spoken(t, True), True) != sb.spoken(t, True)]
ok(not twice, "converting twice changes nothing more (a line may pass two engines' hooks)")

approved = {r["written"] for r in words if r.get("ok") is True}
ok(approved == {"ခင်ဗျား", "အစ်မ", "ဆက်တိုက် ပါတော့တယ်", "ဆက်တိုက်ပါတော့တယ်", "ဘီလူး", "စကိတ်"}, "only rows the owner approved are applied (ခင်ဗျား, အစ်မ, ဆက်တိုက် ပါတော့တယ်, ဘီလူး, စကိတ်)")
ok(sb.spoken("superman ဟာ ဆက်တိုက် ပါတော့တယ်။") == "superman ဟာ ဆက်၊ တိုက် ပါတော့တယ်။", "'continued fighting' is said ဆက်၊ တိုက် (owner, 2026-12-14, clip B)")
ok(sb.spoken("superman ဟာ ဆက်တိုက် ထိုးပါတော့တယ်။") == "superman ဟာ ဆက်တိုက် ထိုးပါတော့တယ်။", "'continuously' + a verb is left alone (clip E)")
ok(sb.spoken("ကျွန်တော် အစ်ကို နှစ်ယောက် တစ်ခါ") == "ကျွန်တော် အစ်ကို နှစ်ယောက် တစ်ခါ", "rows not listened to are NOT applied (Nara says the written forms right)")
ok(sb.spoken("ခင်ဗျား မန္တလေးကို တစ်ပတ် နှစ်ခါ သွားလား။") == "ခင်များ မန္တလေးကို တစ်ပတ် နှစ်ခါ သွားလား။", "ခင်ဗျား is said ခင်များ (clip D)")
ok(sb.spoken("ခင်ဗျားတို့ ညီအစ်မ") == "ခင်များတို့ ညီအမ", "inside a longer word too (ခင်ဗျားတို့), and အစ်မ -> အမ")
# the whole table, as it would work once rows are approved:
cases = {
    "သူသည် ဆရာ ဖြစ်သည်။": "သူသည် ဆရာ ဖြစ်တယ်။",          # topic marker သည် stays, sentence-end သည် becomes တယ်
    "ကျောင်းကို သွားမည်။": "ကျောင်းကို သွားမယ်။",
    "သူ့အမည်က မောင်မောင်": "သူ့အမည်က မောင်မောင်",        # အမည် (name) is not touched
    "အတွင်းမှာ": "အတွင်းမှာ", "သည်းခံပါ": "သည်းခံပါ", "အများကြီး": "အများကြီး",   # never part of a syllable
    "နှစ်ပတ်လည် ပွဲ": "နှစ်ပတ်လည် ပွဲ",                    # protected by its no_change row
    "ကလေးများ ကစားတယ်": "ကလေးတွေ ကစားတယ်", "မိုးရွာလျှင် မသွားဘူး": "မိုးရွာရင် မသွားဘူး",
    "ကျွန်တော် အစ်ကို နှစ်ယောက် ရှိတယ်": "ကျနော် အကို နယောက် ရှိတယ်",
    "### DIRECTOR'S NOTES\nStyle: calm\n#### TRANSCRIPT\nအစ်မ ပြောတယ်": "### DIRECTOR'S NOTES\nStyle: calm\n#### TRANSCRIPT\nအမ ပြောတယ်",
    "Hello YouTube": "Hello YouTube", "": "",
}
for w, e in cases.items():
    ok(sb.spoken(w, every_row=True) == e, f"{w[:30]!r} -> {e[:30]!r}")

# the file is re-read when it changes; a broken file never stops a voice; SPOKEN_BURMESE=0 switches it off
tmp = tempfile.mkdtemp()
p = os.path.join(tmp, "t.jsonl")
shutil.copy(sb.PATH, p)
old = sb.PATH
sb.PATH = p; sb._state.update(mtime=None, checked=0.0)
ok(sb.spoken("အစ်မ") == "အမ", "reads a copied table")
with open(p, "a", encoding="utf-8") as f:
    f.write(json.dumps({"type": "word", "category": "test", "written": "ဗီဒီယို", "spoken": "ဗွီဒီယို", "confidence": "high"}, ensure_ascii=False) + "\n")
os.utime(p, (time.time() + 10, time.time() + 10)); sb._state["checked"] = 0.0
ok(sb.spoken("ဗီဒီယို") == "ဗီဒီယို", "a new row without ok is not applied")
with open(p, "a", encoding="utf-8") as f:
    f.write(json.dumps({"type": "word", "category": "test", "written": "ကော်ဖီ", "spoken": "ကော်ဖီး", "confidence": "high", "ok": True}, ensure_ascii=False) + "\n")
os.utime(p, (time.time() + 15, time.time() + 15)); sb._state["checked"] = 0.0
ok(sb.spoken("ကော်ဖီ") == "ကော်ဖီး", "an approved new row works without a restart")
with open(p, "a", encoding="utf-8") as f:
    f.write("{not json\n")
os.utime(p, (time.time() + 20, time.time() + 20)); sb._state["checked"] = 0.0
ok(sb.spoken("အစ်မ") == "အမ", "a broken line is skipped, the rest still works")
sb.ENABLED = False
ok(sb.spoken("အစ်မ") == "အစ်မ", "SPOKEN_BURMESE=0 turns it off")
sb.ENABLED = True
sb.PATH = old; sb._state.update(mtime=None, checked=0.0)

# every engine hands the SPOKEN text to the voice, never the written one
seen = {}
class Stop(Exception): pass
import azure_tts
orig = azure_tts.build_ssml
azure_tts.build_ssml = lambda text, voice: (seen.__setitem__("azure", text), (_ for _ in ()).throw(Stop()))
try: azure_tts.synthesize("ကျွန်မ၏ အစ်မ ခင်ဗျား", "/dev/null", "Kore")
except Stop: pass
azure_tts.build_ssml = orig
ok(seen.get("azure") == "ကျွန်မ၏ အမ ခင်များ", "Moe Moe / Ko Ko (Azure) say the spoken form")
import cloud_tts, requests
orig = requests.post
requests.post = lambda url, json=None, **k: (seen.__setitem__("cloud", json["input"]["text"]), (_ for _ in ()).throw(Stop()))
cloud_tts._token = lambda: "x"
try: cloud_tts.synthesize("အစ်မ တစ်ယောက်", "/dev/null", "Kore", "cloud/gemini-2.5-flash-tts")
except Stop: pass
requests.post = orig
ok(seen.get("cloud") == "အမ တစ်ယောက်", "Cloud voices say the spoken form")
import gemini_tts, tts_pool
gemini_tts.blocked_for = lambda m: 0
tts_pool.acquire = lambda m: None
orig = requests.post
requests.post = lambda url, json=None, **k: (seen.__setitem__("gemini", json["input"]["text"]), (_ for _ in ()).throw(Stop()))
try: gemini_tts.synthesize_to_file("ခင်ဗျား အစ်မ", "/dev/null", "Kore", retries=1, model="cloud/gemini-2.5-flash-tts")
except Exception: pass
requests.post = orig
ok(seen.get("gemini") == "ခင်များ အမ", "a Gemini voice that goes to Cloud says the spoken form, converted once")
import nara_frontend.my_numbers as mn, nara_tts
orig, orig_get = mn.verbalize, nara_tts._get
nara_tts._get = lambda vid: None   # no voice files needed: stop at the text step
mn.verbalize = lambda text, *a, **k: (seen.__setitem__("nara", text), (_ for _ in ()).throw(Stop()))
try: nara_tts.render("ခင်ဗျား အစ်မ", "shoon")
except Stop: pass
mn.verbalize, nara_tts._get = orig, orig_get
ok(seen.get("nara") == "ခင်များ အမ", "Nara (videos, Text to Audio, story) says the spoken form")
import story_recap
ok(story_recap.spoken("အစ်မဖြစ်သူ") == "အမဖြစ်သူ", "story mode uses the same table")
# Nara: a question ending in လား says it 1.6x longer (owner chose clip D); not when လား is elsewhere (လားရှိုး)
import numpy as np
vocab = {"x": 1}
w = [7, 8, 9]
nara_tts.phonemes = lambda text, voc: w if text == "လား" else [1]
d = np.array([1, 2, 2, 2, 2, 2, 3, 3, 1, 1, 1])         # start pad + 4 sounds + လား (2,3,3) + 2 end tokens + end pad
out = nara_tts.stress_final(d, [5, 5, 5, 5, 7, 8, 9, 16, 4], vocab)
ok(out[5:8].tolist() == [3, 5, 5] and out[:5].tolist() == d[:5].tolist() and out[8:].tolist() == d[8:].tolist(), "Nara: a final လား is lengthened 1.6x, nothing else")
out = nara_tts.stress_final(d, [7, 8, 9, 5, 5, 5, 5, 5, 5], vocab)
ok(out.tolist() == d.tolist(), "Nara: a လား that does not end the line is left alone (လားရှိုး...)")
print("ALL OK" if not bad else f"{bad} FAILED"); sys.exit(1 if bad else 0)
