"""Gemini Flex test: the same transcribe+translate (gemini_dub.dub) on one clip, standard tier vs flex tier (~50% cheaper).
Usage (repo root): backend/venv/bin/python research/flex_test.py docs/30sec.mov [standard,flex]
Prints time, tokens, the tier Google reports, and the Burmese lines of each run."""
import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
video = os.path.abspath(sys.argv[1]); tiers = (sys.argv[2] if len(sys.argv) > 2 else "standard,flex").split(",")
sys.path.insert(0, os.path.join(ROOT, "backend")); os.chdir(os.path.join(ROOT, "backend"))
from dotenv import load_dotenv; load_dotenv(os.path.join(ROOT, "backend", ".env"))
from google.genai import models
import gemini_dub

TIER = {"t": None}; STATS = []
_orig = models.Models.generate_content
def patched(self, *a, **kw):
    cfg = kw.get("config")
    if TIER["t"] and cfg is not None:
        cfg.service_tier = TIER["t"]
    t = time.time(); r = _orig(self, *a, **kw)
    u = r.usage_metadata
    STATS.append((time.time() - t, u.prompt_token_count or 0, (u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
                  {k: v for k, v in ((r.sdk_http_response.headers or {}) if r.sdk_http_response else {}).items() if "tier" in k.lower()} or u.traffic_type))
    return r
models.Models.generate_content = patched

for tier in tiers:
    TIER["t"] = None if tier == "standard" else tier; STATS.clear()
    t = time.time()
    lang, segs = gemini_dub.dub(video, "my")
    dt = time.time() - t
    print(f"\n=== {tier}: {dt:.1f}s total, {len(STATS)} calls, source {lang}")
    for s in STATS: print(f"  call {s[0]:.1f}s  in {s[1]} tok  out {s[2]} tok  google says: {s[3]}")
    for g in segs: print(f"  {g['start']:6.2f}-{g['end']:6.2f}  {g['translated_text']}")
    open(os.path.join(ROOT, "research", f"flex_{tier}.txt"), "w").write("\n".join(g["translated_text"] for g in segs))
