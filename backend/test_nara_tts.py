"""Offline test: Nara voices (Standard, our CPU) next to Azure. A FAKE ONNX pair stands in for the model (real Burmese text frontend), so
nothing is downloaded. Checks: sessions built once per voice, speed changes the length, long text split, Nara hidden without its files,
usage at 0 THB, the upload / admission / queue rules, and that a Nara video never switches engine mid-video.
Run: venv/bin/python test_nara_tts.py   (real-model checks: NARA_REAL_DIR=../research/models/nara-mini-v1 venv/bin/python test_nara_tts.py)"""
import os
os.environ.setdefault("EDGE_TTS", "0")   # these checks are about the Azure / Nara rules: the free Edge route has its own test
import tempfile
import wave

tmp = tempfile.mkdtemp()
MD = f"{tmp}/nara"
os.environ.update(AZURE_SPEECH_KEY="k", AZURE_SPEECH_REGION="southeastasia", DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up",
                  OUTPUT_DIR=f"{tmp}/out", TTS_PROVIDER="gemini", GEMINI_API_KEY="x", DATABASE_URL=f"sqlite:///{tmp}/t.db",
                  MAX_VIDEO_MINUTES="600", MAX_ACTIVE_JOBS_PER_USER="50", GCP_PROJECT_ID="", GCP_SERVICE_ACCOUNT_FILE="",
                  TTS_MODELS="m1:10:100", ADMIN_WEBHOOK_URL="", NARA_MODEL_DIR=MD, NARA_MAX_JOBS="1", NARA_RETRIES="2")
for d in ("data", "up", "out"):
    os.makedirs(f"{tmp}/{d}", exist_ok=True)

import numpy as np  # noqa: E402

import nara_tts  # noqa: E402

FRAME = 600   # samples per duration frame (as the real decoder: 24 kHz, 25 ms)


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)


# ---------- 1. without model files: Nara is hidden ----------
import standard_voices  # noqa: E402

ok(nara_tts.available() == [] and not nara_tts.enabled(), "no model files -> no Nara voices")
os.environ["AZURE_STANDARD_VOICES"] = "1"
ok([v["id"] for v in standard_voices.voices()] == ["Kore", "Charon"], "Standard then offers only Nilar / Thiha (Azure)")
os.environ["AZURE_STANDARD_VOICES"] = "0"
ok(standard_voices.voices() == [] and not standard_voices.available(), "Nilar / Thiha removed for now (default): no Standard voice at all")
del os.environ["AZURE_STANDARD_VOICES"]

# ---------- a fake model: 3 frames per phoneme, decoder = FRAME samples per frame ----------
for v in nara_tts.VOICE_IDS:
    os.makedirs(f"{MD}/onnx/{v}", exist_ok=True)
    for f in nara_tts.FILES:
        open(f"{MD}/onnx/{v}/{f}", "w").write("{}")


class FakeSession:
    def __init__(self, kind, frames=3):
        self.kind, self.frames = kind, frames

    def run(self, names, feeds):
        if self.kind == "enc":
            n = feeds["tokens"].shape[1]
            return [np.full((1, n), self.frames, dtype=np.int64), np.zeros((1, 4, n), np.float32), np.zeros((1, 4, n), np.float32)]
        t = feeds["text"].shape[2]
        return [np.full((1, t * FRAME), 0.1, np.float32)]


class FakeVoice:
    def __init__(self, voice_id, threads):
        from nara_frontend.nara_frontend import phonemize  # noqa: F401  (the real frontend is used)
        letters = "abcdefghijklmnopqrstuvwxyzɐɑɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸθœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢǀǁǂǃˈˌːˑʼʴʰʱʲʷˠˤ˞↓↑→↗↘' ,.?!-0123456789"
        self.vocab = {c: i + 1 for i, c in enumerate(dict.fromkeys(letters))}
        self.centers = np.asarray([82, 102, 122])
        self.styles = [np.zeros((1, 128), np.float32)] * 3
        self.encoder, self.decoder = FakeSession("enc"), FakeSession("dec")


nara_tts._Voice = FakeVoice
ok(nara_tts.available() == list(nara_tts.VOICE_IDS) and nara_tts.enabled(), "model files present -> all 4 voices")
ids = [v["id"] for v in standard_voices.voices()]
ok(ids == ["nara:shoon", "nara:thazin", "nara:ko-banyar", "nara:htet-myat", "Kore", "Charon"], "Standard offers 6 voices: Nara first (free for us), then Azure")

# ---------- 2. synthesis: sessions reused, speed, split, wav ----------
TEXT = "မင်္ဂလာပါ၊ ဒီဗီဒီယိုကို မြန်မာလို ပြန်ပြောပြထားတာပါ။"
p = f"{tmp}/a.wav"
d1 = nara_tts.synthesize(TEXT, p, "nara:shoon")
d2 = nara_tts.synthesize(TEXT, p, "nara:shoon")
ok(nara_tts.loads == 1, "the voice's sessions are built once and reused")
with wave.open(p) as w:
    ok(w.getframerate() == 24000 and w.getnchannels() == 1 and w.getsampwidth() == 2 and abs(w.getnframes() / 24000 - d2) < 1e-6,
       "24 kHz mono 16-bit WAV, returned length = file length")
lens = {sp: nara_tts.synthesize(TEXT, p, "nara:shoon", speed=sp) for sp in (0.8, 1.0, 1.3)}
ok(abs(lens[0.8] / lens[1.0] - 1.25) < 0.04, f"speed 0.8 -> 1.25x longer ({lens[0.8]:.2f}s vs {lens[1.0]:.2f}s)")
ok(abs(lens[1.0] / lens[1.3] - 1.3) < 0.05, f"speed 1.3 -> 1.3x shorter ({lens[1.3]:.2f}s)")
dd = nara_tts.scale_durations(np.array([1, 1, 2, 1, 4, 1, 1, 3, 20]), 1.3)
ok(dd.min() >= 1 and abs(dd.sum() - round(34 / 1.3)) <= 1, "faster: total scaled, no phoneme ever below 1 frame (most are 1 frame)")
ok(nara_tts.scale_durations(np.ones(10, dtype=np.int64), 1.5).sum() == 10, "all 1-frame phonemes: cannot go faster (the timeline's speed-up does the rest)")
long = "။ ".join([TEXT] * 12)
pieces = nara_tts.split_speech(long)
ok(len(pieces) > 1 and all(len(x) <= nara_tts.PIECE_CHARS for x in pieces), f"long text split into {len(pieces)} pieces of <= 200 chars")
dl = nara_tts.synthesize(long, p, "nara:thazin")
ok(dl > lens[1.0] * 10, "long text voiced whole (pieces joined with short gaps)")
try:
    nara_tts.synthesize("... !!", p, "nara:shoon")
    ok(False, "punctuation only must raise NoSpeech")
except nara_tts.NoSpeech:
    ok(True, "punctuation only -> NoSpeech (nothing to retry)")
ok(nara_tts.synthesize("Hello YouTube ပါ", p, "nara:shoon") > nara_tts.synthesize("ပါ", p, "nara:shoon") + 0.3,
   "English words inside a Burmese line are SPOKEN (misaki / eSpeak), never left out")
nara_tts._english_ok = False
ok(nara_tts.available() == [] and [v["id"] for v in standard_voices.voices()] == ["Kore", "Charon"],
   "without the English module Nara is not offered at all (it would drop English words)")
nara_tts._english_ok = None

# ---------- 3. usage: chars + CPU seconds, 0 THB ----------
import usage  # noqa: E402

usage.start("jobU")
nara_tts.synthesize(TEXT, p, "nara:ko-banyar")
snap = usage.snapshot("jobU")
u = snap.get("nara/ko-banyar") or {}
ok(u.get("chars") == len(TEXT) and u.get("cpu_s", 0) >= 0 and "cpu_s" in u, "usage recorded as nara/<voice>: characters + CPU seconds")
c = usage.cost_thb(snap)
ok(c["thb"] == 0 and c["complete"], "priced at 0 THB (complete, not 'unpriced')")
usage.start(None)

# ---------- 4. duration model defaults ----------
import duration_model  # noqa: E402

ok(duration_model.default_for("standard", "nara:ko-banyar") == duration_model.NARA_VOICES["ko-banyar"]
   and duration_model.default_for("standard", "Kore") == duration_model.AZURE and duration_model.default_for("premium", "nara:shoon") == duration_model.DEFAULT,
   "duration model: Nara voice numbers for Nara, Azure for Nilar / Thiha, Gemini for High quality")

# ---------- 5. pipeline: one engine, never switching ----------
import pipeline  # noqa: E402
import recap_engine  # noqa: E402

pipeline.storage.put_clip = lambda path, name: None
eng = nara_tts.Engine()
paths = [f"{tmp}/out/l{i}.wav" for i in range(3)]
durs = pipeline.voice_many([TEXT, TEXT, TEXT], paths, "nara:htet-myat", {}, "", None, eng)
ok(all(x > 0 for x in durs) and all(os.path.isfile(x) for x in paths), "voice_many with the Nara engine voices every line")
ok(pipeline.clip_voice("nara:htet-myat") == "nara:htet-myat" and pipeline.clip_voice("Kore", model="azure/neural") != "nara:shoon",
   "clip cache key of a Nara clip is its own voice (never shared with Azure / Gemini clips)")
real_render = nara_tts.render
calls = {"n": 0}


def broken(text, voice, speed=1.0):
    calls["n"] += 1
    raise RuntimeError("onnx session crashed")


nara_tts.render = broken
blocked = []
try:
    pipeline.voice_many([TEXT], [paths[0]], "nara:htet-myat", {}, "", None, eng, None, blocked)
    ok(False, "a failing Nara line must fail the video")
except nara_tts.NaraError:
    ok(calls["n"] == 2 and not blocked, "a failing Nara line is retried (NARA_RETRIES) then FAILS the video: no silent line, no Azure for it")
nara_tts.render = real_render
try:
    eng.failed(eng.get())
    ok(False, "the Nara engine has nothing to switch to")
except nara_tts.NaraError:
    ok(eng.get() == nara_tts.MODEL and not eng.switches, "the Nara engine never switches model (the voice never changes mid-video)")
blocked = []
d = pipeline.voice_many(["... !!"], [paths[0]], "nara:shoon", {}, "", None, eng, None, blocked)
ok(blocked == [0] and abs(d[0] - pipeline.NARA_SILENT_SECONDS) < 0.01, "a line with nothing to pronounce becomes a short silent clip, reported")

# native speed: the timeline's speed-up is voiced into the clip, the rest stays for atempo
seg = {"translated_text": TEXT, "voice": "nara:shoon", "audio_path": paths[1], "audio_dur": lens[1.0]}
sc = recap_engine.Scene(0.0, 2.0, audio_index=0, tempo=1.3, audio_len=lens[1.0] / 1.3)
pipeline.native_speed([seg], [sc], "jobN", [])
ok(seg.get("render_audio_path") and sc.native_tempo == 1.3 and abs(sc.tempo - 1.0) < 0.05,
   f"native speed: line re-voiced at 1.3x, atempo left ~1.0 (rest {sc.tempo:.3f}); the project keeps the normal clip")
ok(seg["audio_path"] == paths[1], "the editor / cache keep the normal-speed clip")

# ---------- 6. API: upload, admission, presets, queue slot ----------
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import main  # noqa: E402
from db import Job, Session, User  # noqa: E402

main.SAMPLES_DIR = f"{tmp}/samples"   # the fake model's sample must never land in the real voice_samples/
main.jobs_queue.enqueue = lambda job_id: None
main.media_duration = lambda path: 120.0
main.real_media_duration = lambda path, **k: 120.0
main.alerts._send = lambda m: None
with Session() as s:
    s.add(User(email="u@x.com", password_hash="x", daily_minutes=10000, monthly_minutes=100000, device_limit=0)); s.commit()
    tok = auth.make_token(s.query(User).one())
c = TestClient(main.app)
H = {"Authorization": f"Bearer {tok}"}


def up(**data):
    return c.post("/api/jobs", headers=H, files={"video_file": ("a.mp4", b"x" * 50, "video/mp4")}, data=data)


def params(r):
    with Session() as s:
        return s.get(Job, r.json()["job_id"]).params


vq = c.get("/api/voice-quality").json()
ok(vq["standard"] and len(vq["standard_voices"]) == 6 and vq["standard_full_nara"] is False, "/api/voice-quality lists the 6 Standard voices")
r = up(voice_quality="standard", voice_type="nara:ko-banyar")
p = params(r)
ok(r.status_code == 200 and p["reserved_model"] == nara_tts.MODEL and p["reserved_requests"] == 0 and nara_tts.job_uses_nara(p),
   "Standard + Nara voice: admitted with no Gemini / Azure reservation")
p = params(up(voice_quality="standard", voice_type="Charon"))
ok(p["reserved_model"] == "azure/neural" and not nara_tts.job_uses_nara(p), "Standard + Thiha stays on Azure (unchanged)")
p = params(up(voice_quality="standard", voice_type="nara:shoon", mode="full"))
ok(p["voice_type"] == "Kore" and p["reserved_model"] == "azure/neural", "full movie on Standard: Nara voice mapped to Nilar (Nara full movie is off by default)")
p = params(up(voice_quality="premium", voice_type="nara:htet-myat"))
ok(p["voice_type"] == "Charon" and p["voice_quality"] == "premium", "High quality with a Nara id: the Gemini voice of its gender")
ok(up(voice_quality="standard", voice_type="nara:nobody").status_code == 400, "unknown Nara voice refused")
rp = c.post("/api/presets", headers=H, json={"name": "N", "settings": {"voiceQuality": "standard", "voiceType": "nara:thazin"}})
ok(rp.status_code == 200, "presets keep a Nara voice id")
ok(c.get("/api/standard-samples/shoon.wav").status_code == 200 and c.get("/api/standard-samples/nobody.wav").status_code == 404,
   "Play sample of a Nara voice (made once), unknown voice 404")

# queue: NARA_MAX_JOBS=1 -> the second Nara video waits (stays queued), oldest first
first = r.json()["job_id"]
second = up(voice_quality="standard", voice_type="nara:shoon").json()["job_id"]
ok(nara_tts.try_job_slot(first) and not nara_tts.try_job_slot(second), "one Nara slot: the second Nara video waits")
with Session() as s:
    view = main._queue_info(s.get(Job, second))
ok(view["queue_position"] >= 1, f"a waiting Nara video sees its place in line (#{view['queue_position']})")
nara_tts.release_job_slot(first)
with Session() as s:
    s.get(Job, first).status = "done"
    s.commit()
ok(nara_tts.try_job_slot(second), "slot freed -> the waiting video starts")
nara_tts.release_job_slot(second)

# editor: switching engine changes the WHOLE video (cache key follows)
ok(main._edit_engine(nara_tts.MODEL, "Kore", {"voice_quality": "standard"}) == "azure/neural"
   and main._edit_engine("azure/neural", "nara:shoon", {"voice_quality": "standard"}) == nara_tts.MODEL
   and main._edit_engine(nara_tts.MODEL, "nara:thazin", {"voice_quality": "standard"}) == nara_tts.MODEL,
   "edit of a Standard video: the engine follows the chosen voice for the whole video")
ok(nara_tts.job_uses_nara({"output": "dub", "edit": {"tts_model": nara_tts.MODEL}}) and not nara_tts.job_uses_nara({"output": "subtitles", "voice_quality": "standard", "voice_type": "nara:shoon"}),
   "edits of Nara videos use Nara; subtitles-only never does")

# editor: voices of a finished Standard full movie (all 6 offered; never Nara and Azure mixed)
src = f"{tmp}/up/src.mp4"
open(src, "wb").write(b"x" * 50)
seg = {"id": 1, "start": 0.0, "end": 2.0, "text": TEXT, "speaker": "A"}
proj = {"voice": "Kore", "tts_model": "azure/neural", "segments": [seg, {**seg, "id": 2, "start": 2.0, "speaker": "B"}],
        "speakers": {"A": {"voice": "Kore", "gender": "female"}, "B": {"voice": "Charon", "gender": "male"}},
        "fx": {}, "source_duration": 10.0, "cuts": []}
with Session() as s:
    uid = s.query(User).one().id
    s.add(Job(id="donefull", user_id=uid, status="done", input_key=src, params={"voice_quality": "standard", "mode": "full", "output": "dub", "voice_type": "Kore"},
              data={"result": {"project": proj}}))
    s.commit()
L = [{"id": 1, "start": 0.0, "text": TEXT, "speaker": "A"}, {"id": 2, "start": 2.0, "text": TEXT, "speaker": "B"}]


def edit_model(r):
    with Session() as s:
        return s.get(Job, r.json()["job_id"]).params["edit"]


r = c.post("/api/jobs/donefull/rerender", headers=H, json={"segments": L, "speaker_voices": {"A": "nara:shoon", "B": "Charon"}})
ok(r.status_code == 400, "editor: Nara for one character and Azure for another is refused (one engine per video)")
r = c.post("/api/jobs/donefull/rerender", headers=H, json={"segments": L, "speaker_voices": {"A": "nara:shoon", "B": "nara:htet-myat"}})
e = edit_model(r)
ok(r.status_code == 200 and e["tts_model"] == nara_tts.MODEL and e["speakers"]["A"]["voice"] == "nara:shoon",
   "editor: every character moved to Nara -> the whole video is voiced by Nara")
ok(c.post("/api/jobs/donefull/rerender", headers=H, json={"segments": L, "speaker_voices": {"A": "nara:nobody", "B": "Charon"}}).status_code == 400,
   "editor: unknown voice refused")
with Session() as s:
    s.add(Job(id="donerecap", user_id=uid, status="done", input_key=src, params={"voice_quality": "standard", "mode": "recap", "output": "dub", "voice_type": "Kore"},
              data={"result": {"project": {**proj, "speakers": None}}}))
    s.commit()
r = c.post("/api/jobs/donerecap/rerender", headers=H, json={"segments": [{**L[0], "speaker": None}], "voice_type": "nara:ko-banyar"})
ok(r.status_code == 200 and edit_model(r)["tts_model"] == nara_tts.MODEL, "editor: a Standard recap can switch its narrator to a Nara voice")

# ---------- 7. admin: per-voice table + saving ----------
from admin import routes as R  # noqa: E402

acc = {}
R._count_standard(acc, {"voice_type": "nara:ko-banyar"}, {"nara/ko-banyar": {"chars": 10000, "cpu_s": 12.0}}, 5.0)
R._count_standard(acc, {"voice_type": "Kore"}, {"azure/neural": {"chars": 6000}}, 3.0)
view = R._standard_view(acc, usage.prices(), 35.0)
rows = {r["voice"]: r for r in view["rows"]}
ok(rows["Zayar"]["engine"] == "nara" and rows["Zayar"]["thb"] == 0 and rows["Moe Moe"]["thb"] == round(6000 * 15 / 1e6 * 35, 2)
   and view["azure_thb_saved"] == round(10000 * 15 / 1e6 * 35, 2) and view["nara_minutes"] == 5.0,
   "admin: minutes per Standard voice, Nara at 0 THB and its saving at the Azure price")

# ---------- 8. optional: the real model ----------
real = os.getenv("NARA_REAL_DIR")
if real:
    import importlib
    os.environ["NARA_MODEL_DIR"] = real
    importlib.reload(nara_tts)
    a = nara_tts.synthesize(TEXT, f"{tmp}/real.wav", "nara:ko-banyar")
    b = nara_tts.synthesize(TEXT, f"{tmp}/real.wav", "nara:ko-banyar", speed=1.25)
    ok(nara_tts.loads == 1 and 1.15 < a / b < 1.3, f"REAL model: {a:.2f}s, at 1.25x {b:.2f}s, sessions loaded once")
print("ALL OK")
