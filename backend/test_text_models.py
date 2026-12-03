"""Offline checks for text_models (backup Gemini text models). Run: venv/bin/python test_text_models.py"""
import os
os.environ["GEMINI_TEXT_MODELS"] = "m1,m2,m3"
import text_models as tm

fails = 0
def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1

tm._sleep = lambda s: None
class GErr(Exception): pass
GErr.__module__ = "google.genai.errors"

def reset():
    tm._cool.clear()

ok(tm.models() == ["m1", "m2", "m3"] and tm.primary() == "m1", "order from GEMINI_TEXT_MODELS")
ok(tm.kind(GErr("503 UNAVAILABLE. This model is currently experiencing high demand")) == "busy", "503 high demand = busy")
ok(tm.kind(GErr("429 RESOURCE_EXHAUSTED limit: 10000 per day")) == "quota", "daily limit = quota")
ok(tm.kind(GErr("404 NOT_FOUND models/x is not found")) == "bad", "404 = bad")
ok(tm.kind(GErr("400 Budget 0 is invalid. This model only works in thinking mode.")) == "thinking", "thinking refusal")
ok(tm.kind(GErr("400 INVALID_ARGUMENT something")) == "other", "other API refusal = next model")
ok(tm.kind(KeyError("x")) == "fatal", "our own bug = fatal")
ok(tm.kind(ValueError("empty")) == "empty", "empty answer")

# 1. primary busy -> second model answers; primary then cools so the next request skips it
reset(); calls = []
def busy_m1(model, thinking):
    calls.append(model)
    if model == "m1": raise GErr("503 UNAVAILABLE high demand")
    return "ok-" + model
r, m = tm.generate(busy_m1)
ok((r, m) == ("ok-m2", "m2") and calls == ["m1", "m1", "m2"], f"busy primary -> backup ({calls})")
calls.clear(); r, m = tm.generate(busy_m1)
ok(m == "m2" and calls == ["m2"], f"busy model skipped by the next request ({calls})")

# 2. all busy for one round, then m1 recovers
reset(); n = {"c": 0}
def recover(model, thinking):
    n["c"] += 1
    if n["c"] <= 6: raise GErr("503 UNAVAILABLE")
    return model
r, m = tm.generate(recover)
ok(m in ("m1", "m2", "m3") and n["c"] == 7, f"round 2 succeeds after every model was busy ({n['c']} calls)")

# 3. all busy every round -> RuntimeError naming all models
reset()
try:
    tm.generate(lambda mo, t: (_ for _ in ()).throw(GErr("503 UNAVAILABLE")), rounds=2); ok(False, "should fail")
except tm.EmptyAnswer: ok(False, "wrong error type")
except RuntimeError as e: ok("m1, m2, m3" in str(e), "all busy -> RuntimeError naming every model")

# 4. only empty answers -> EmptyAnswer after 2 models (not all 3)
reset(); seen = []
def empty(model, thinking):
    seen.append(model); raise ValueError("empty answer")
try:
    tm.generate(empty); ok(False, "should fail")
except tm.EmptyAnswer: ok(seen == ["m1", "m1", "m2", "m2"], f"only empty answers -> EmptyAnswer after 2 models ({seen})")

# 5. thinking refusal -> same model again without thinking config
reset(); seen = []
def think(model, thinking):
    seen.append((model, thinking))
    if model == "m1" and thinking: raise GErr("400 Budget 0 is invalid. This model only works in thinking mode.")
    return model
r, m = tm.generate(think)
ok(m == "m1" and seen == [("m1", True), ("m1", False)], f"thinking refusal re-asked without config ({seen})")

# 5b. a bare 400 with thinking on -> same model once without thinking config, then next model
reset(); seen = []
def bare400(model, thinking):
    seen.append((model, thinking))
    if model == "m1": raise GErr("400 INVALID_ARGUMENT. Request contains an invalid argument.")
    return model
r, m = tm.generate(bare400)
ok(m == "m2" and seen == [("m1", True), ("m1", False), ("m2", True)], f"bare 400 re-asked without thinking, then next ({seen})")

# 5c. a timeout moves to the next model at once (no second 3-minute wait)
reset(); seen = []
def slow(model, thinking):
    seen.append(model)
    if model == "m1": raise GErr("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.")
    return model
r, m = tm.generate(slow)
ok(m == "m2" and seen == ["m1", "m2"], f"timeout -> next model at once ({seen})")

# 6. daily quota on m1 -> straight to m2, no second try on m1
reset(); seen = []
def quota(model, thinking):
    seen.append(model)
    if model == "m1": raise GErr("429 RESOURCE_EXHAUSTED quota per day")
    return model
r, m = tm.generate(quota)
ok(m == "m2" and seen == ["m1", "m2"], f"daily quota skips model at once ({seen})")

# 7. our bug -> raised at once, no backups burned
reset(); seen = []
def bug(model, thinking):
    seen.append(model); raise KeyError("start")
try:
    tm.generate(bug); ok(False, "should raise")
except RuntimeError: ok(seen == ["m1"], f"own bug fails fast ({seen})")

# 8. GEMINI_DUB_MODEL (old setting) is still the first choice when GEMINI_TEXT_MODELS is unset
del os.environ["GEMINI_TEXT_MODELS"]; os.environ["GEMINI_DUB_MODEL"] = "gemini-3.7-flash"
ms = tm.models()
ok(ms[0] == "gemini-3.7-flash" and "gemini-3.8-flash" in ms and len(ms) == len(set(ms)), f"old setting first, defaults after ({ms[:3]})")

# 9. with no setting at all, 3.1 Flash-Lite is first (cheapest), 3.8 Flash is the first backup
del os.environ["GEMINI_DUB_MODEL"]
ms = tm.models()
ok(ms[:2] == ["gemini-3.1-flash-lite", "gemini-3.8-flash"] and len(ms) == 7, f"default order ({ms[:3]})")

print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
