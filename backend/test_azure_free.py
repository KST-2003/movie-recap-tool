"""Offline test: the free (F0) Azure Speech resource is used FIRST, the paid one takes the rest at once (azure_tts.py, 2026-12-03).
Scenarios: a line goes to the free resource and costs 0; past ~18 lines a minute the paid one takes over (no waiting); a free-tier
failure falls back to paid in the same call; Azure's quota refusal blocks the free resource until the next month; the monthly
character budget is respected; without a free key everything goes to the paid resource as before. Run: python test_azure_free.py"""
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=tmp, AZURE_SPEECH_KEY="PAID-KEY", AZURE_SPEECH_REGION="southeastasia", AZURE_FREE_SPEECH_KEY="FREE-KEY",
                  AZURE_FREE_SPEECH_REGION="eastasia", AZURE_FREE_RPM="3", AZURE_FREE_MONTHLY_CHARS="100", DATABASE_URL=f"sqlite:///{tmp}/t.db")
import azure_tts  # noqa: E402
import usage  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


class R:
    def __init__(self, code, text=""):
        self.status_code, self.text, self.content = code, text, b"RIFFfake"


calls, answers = [], {}


def fake_post(region, key, ssml, timeout):
    calls.append(key)
    return answers.get(key, R(200))


azure_tts._post = fake_post
usage.start("job1")
out = f"{tmp}/a.wav"
line = "မင်္ဂလာပါ"   # 9 characters
azure_tts.synthesize(line, out, "Kore")
check(calls == ["FREE-KEY"], "the first line goes to the free resource")
check(usage.snapshot("job1").get("azure/neural-free", {}).get("chars") == len(line), "...counted as free characters")
check(usage.cost_thb(usage.snapshot("job1"), usd_thb=34)["thb"] == 0, "...which cost nothing")
calls.clear()
for _ in range(3):
    azure_tts.synthesize(line, out, "Kore")
check(calls == ["FREE-KEY", "FREE-KEY", "PAID-KEY"], f"past the free per-minute limit the paid resource takes the line at once ({calls})")
check(usage.snapshot("job1")["azure/neural"]["chars"] == len(line), "...and that line is billed as paid")
azure_tts._free_recent.clear()   # a minute later
answers["FREE-KEY"] = R(500, "server error")
calls.clear()
azure_tts.synthesize(line, out, "Kore")
check(calls == ["FREE-KEY", "PAID-KEY"], "a free-tier failure falls back to the paid resource in the same call")
used_before = azure_tts.free_state()["chars"]
check(not azure_tts.free_state()["blocked"], "...an ordinary error does not block the free resource")
answers["FREE-KEY"] = R(403, "Quota exceeded for the free tier")
azure_tts._free_recent.clear()
calls.clear()
azure_tts.synthesize(line, out, "Kore")
check(calls == ["FREE-KEY", "PAID-KEY"] and azure_tts.free_state()["blocked"], "Azure's quota refusal blocks the free resource for the month")
calls.clear()
azure_tts.synthesize(line, out, "Kore")
check(calls == ["PAID-KEY"], "...after that lines go straight to the paid resource")
check(azure_tts.free_state()["chars"] == used_before, "characters of failed free requests are given back to the monthly count")
# a new month: fresh budget, monthly character cap
d = azure_tts.free_state()
d["month"] = "2000-01"
azure_tts._save_free(d)
answers.pop("FREE-KEY")
azure_tts._free_recent.clear()
calls.clear()
azure_tts.synthesize("x" * 90, out, "Kore")
azure_tts._free_recent.clear()
azure_tts.synthesize("x" * 20, out, "Kore")
check(calls == ["FREE-KEY", "PAID-KEY"] and not azure_tts.free_state()["blocked"], "a new month starts fresh; a line past the monthly character budget goes to paid")
os.environ["AZURE_FREE_SPEECH_KEY"] = ""
calls.clear()
azure_tts.synthesize(line, out, "Kore")
check(calls == ["PAID-KEY"], "without a free key everything goes to the paid resource as before")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
