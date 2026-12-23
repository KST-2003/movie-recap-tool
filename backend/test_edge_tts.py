"""Offline checks for the free Edge route of Moe Moe / Ko Ko (edge_tts_engine.py, azure_tts.synthesize). A fake `edge_tts` module
stands in for Microsoft's service, so nothing goes over the network. Run: venv/bin/python test_edge_tts.py"""
import os
import sys
import tempfile
import types

os.environ["EDGE_TTS"] = "1"
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ.pop("AZURE_SPEECH_KEY", None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []


def ok(cond, name):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)


calls = []
mode = {"fail": False}


class Communicate:
    def __init__(self, text, voice):
        self.text, self.voice = text, voice

    async def save(self, path):
        calls.append((self.text, self.voice))
        if mode["fail"]:
            raise RuntimeError("403 blocked")
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=1.2", "-ar", "24000", "-ac", "1", path], check=True)


sys.modules["edge_tts"] = types.SimpleNamespace(Communicate=Communicate)

import azure_tts  # noqa: E402
import credits  # noqa: E402
import usage  # noqa: E402

ok(azure_tts.edge_on() and azure_tts.offered(), "Edge installed: Moe Moe / Ko Ko are offered without an Azure key")
out = os.path.join(os.environ["DATA_DIR"], "a.wav")
azure_tts.synthesize("ဒါ ဘာဆန်လဲ။", out, "Charon")
ok(calls and calls[-1][1] == "my-MM-ThihaNeural", "Ko Ko (Charon) is voiced by Thiha through Edge")
import subprocess  # noqa: E402
info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels", "-of", "csv=p=0", out],
                      capture_output=True, text=True).stdout.strip()
ok(info == "pcm_s16le,24000,1", f"clip is a 24 kHz mono WAV like Azure's ({info})")
ok(usage.DEFAULT_PRICES.get("azure/edge", {}).get("chars") == 0.0, "Edge characters cost 0")

mode["fail"] = True
try:
    azure_tts.synthesize("ဒါ ဘာဆန်လဲ။", out, "Kore")
    ok(False, "Edge refused and no Azure key: the line fails (the pipeline retries / reports it)")
except RuntimeError as exc:
    ok(str(exc).startswith("503"), "Edge refused and no Azure key: the line fails with a retryable 503")

os.environ["AZURE_SPEECH_KEY"], os.environ["AZURE_SPEECH_REGION"] = "k", "southeastasia"
sent = {}
azure_tts._post = lambda region, key, ssml, timeout: (sent.update(region=region), None)[1]
import edge_tts_engine  # noqa: E402
edge_tts_engine._state.update(fails=0, down_until=0.0)
for _ in range(2):
    try:
        azure_tts.synthesize("ဒါ ဘာဆန်လဲ။", out, "Kore")
    except RuntimeError:
        pass
ok(not sent, "Edge refused with an Azure key: never sent to paid Azure (owner 2026-12-23)")
ok(azure_tts.offered(), "two failures in a row: Moe Moe / Ko Ko still offered")
try:
    azure_tts.synthesize("ဒါ ဘာဆန်လဲ။", out, "Kore")
except RuntimeError:
    pass
ok(not azure_tts.offered(), "three failures in a row: Moe Moe / Ko Ko hidden")
import standard_voices  # noqa: E402
ok(not any(v["id"] == "Kore" for v in standard_voices.voices()) and not standard_voices.usable("Kore"),
   "hidden from the voice list and refused at upload")
edge_tts_engine._state["down_until"] = 1.0   # cool-down over
ok(azure_tts.offered(), "after the cool-down they are offered again")
mode["fail"] = False
azure_tts.synthesize("ဒါ ဘာဆန်လဲ။", out, "Kore")
ok(edge_tts_engine._state["fails"] == 0, "a success resets the failure count")

p = {"voice_quality": "standard", "voice_type": "Kore", "output": "dub", "edge": True}
ok(credits.kind_of(p) == "nara", "an Edge video is priced like Nara")
ok(credits.kind_of({**p, "plan": "free", "user_key": True}) == "nara" and credits.rate({**p, "plan": "free", "user_key": True}) == 0.0,
   "Free plan on its own key: Edge voices cost 0 credits")
ok(credits.kind_of({**p, "edge": False}) == "azure", "without Edge it is still the Azure price")
ok(credits.kind_of({**p, "edit": {"tts_model": "azure/neural"}}) == "nara", "an edit of an Edge video keeps the Nara price")

os.environ["EDGE_TTS"] = "0"
ok(not azure_tts.edge_on(), "EDGE_TTS=0 turns the route off")

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
