<!-- Moved from CLAUDE.md on 2026-12-11. -->
# Architecture, pipeline, voice-length fitting, early limits and roadmap

# Movie Recap Tool — project plan & working notes

> **Rule: keep this file up to date.** Whenever a feature is added, a decision is made, a limit is discovered or a
> to-do is finished, update the relevant section below in the same commit. Date entries in the Changelog.

## 1. What we are building
A web app that takes a short "recap" video (Chinese/Thai/English speech, e.g. from RedNote), and produces a copy with:
- the speech transcribed and **translated to Burmese**,
- a **Burmese voice-over** (Gemini TTS) synced to the scenes,
- **Burmese subtitles** (one sentence at a time), original subtitles/watermarks blurred, optional flip/colour/logo.

Target: paid product, ~1,000 users, ~30 min of video/user/day, price idea 1,500 THB/user/month.
Users upload videos up to ~10 min and want results in about 3 minutes (not yet reachable, see §6).

## 2. Architecture (current, branch `feature/google-gemini-dubbing`)
> **Superseded in part:** branch name is historical; the current branch is `main`.
```
Browser (React/Vite, frontend/)  --HTTPS-->  API (FastAPI, backend/main.py)  <--HTTPS--  Owner dashboard (React/Vite, admin/, own sub-domain)
   login, upload, voice picker                 auth, quotas, signed URLs, voice samples
                                                   |  enqueue(job_id)
                                                   v
                                      Redis queue (RQ)  <--  workers (run_worker.sh, 1 job each)
                                                   |
                       backend/pipeline.py  (run_job_by_id)  ->  DB (SQLite dev / Postgres prod)
                                                   |           ->  storage (local disk or S3/Spaces)
```
Without `REDIS_URL` the API runs jobs in an in-process thread pool (dev mode).

### Pipeline for one job (`backend/pipeline.py`)
1. **Subtitle/watermark detection** (`subtitle_detect.py`, RapidOCR on ≤16 sampled frames) -> blur regions.
2. **Scene cuts** (`scene_cuts.py`, ffmpeg, runs alongside step 1) -> cut times go into the Gemini prompt and segment starts/ends
   snap to a cut within 0.3 s. **Transcribe + translate** (`gemini_dub.py`): audio extracted, cut at silences into ~150 s chunks, chunks sent to
   Gemini **in parallel**, JSON with timed segments + Burmese text. Prompt (rewritten 2026-11-07, **untested on real Gemini**): meaning first (no dropped facts/names, complete sentences),
   colloquial recap-storyteller Burmese (`DUB_STYLE_NOTE` overrides the tone), aim ~`BURMESE_CPS` (10) chars/s but allow up to 1.3x,
   split long source sentences instead of cutting meaning, boundaries on pauses/scene cuts, proper punctuation (TTS pauses on it).
   Optional `TTS_STYLE` (delivery instruction before the TTS text, off by default: it may be read aloud) - compare with `test_tts_style.py`. Python computes `cps` per segment and flags `too_long` (> 1.35x CPS); the model is
   not asked for duration/cps fields (it does arithmetic badly).
   Fallback order: provider from `DUB_PROVIDER` -> elevenlabs -> gemini -> local (`local_dub.py`: faster-whisper + NLLB-200;
   slow and weakest Burmese, last resort only).
3. **Voice-over** (`gemini_tts.py`, model `gemini-3.8-flash-tts`, default voice Kore): **one request per sentence**, 8 in parallel.
4. **Fit** (`fit_text.py`, `fit_segments_to_slots`): the SCRIPT is rewritten (Gemini, or Claude if `ANTHROPIC_API_KEY`) until each voice
   line lasts about as long as the original speech (`end - start` from the transcript, capped by the slot): too long -> shortened,
   too short (< `FIT_FILL_RATIO` 0.85 of the speech and >= `FIT_MIN_GAP_SECONDS` 0.5 s of dead air) -> lengthened with faithful
   detail (no new facts); up to 3 rounds, voice regenerated each time. Gaps the source really has are kept. Voice speed-up
   (<= 1.35x) is only the last resort, in the timeline. **Batched for speed (2026-11-07):** a real 169 s video had 64 of 67 lines too long and the old per-line fit (1 LLM + 1 TTS request
   per line per round, 8 at a time) took 5+ minutes at 62%. Now `rewrite_many` sends ~20 lines per LLM request (batches in parallel),
   rewrites are verified with the duration model (bad ones re-asked, text only), accepted ones are voiced together via
   `voice_many` (bulk TTS), max `FIT_ROUNDS`=2 rounds, progress reported. On by default.
5. **Sync + render** (`recap_engine.py`): per scene, voice speed-up first (max 1.35x), then video slow-down (min 0.85x),
   then freeze last frame. Captions rendered per sentence. Long videos render in parallel chunks, then are joined.
6. Result files go to storage; the API hands out **signed, expiring URLs**; files are deleted after 24 h.

### Predicting voice length without the TTS (`duration_model.py`)
duration ~= a x syllables + b (syllables = unstacked, un-killed Myanmar consonants). Measured on real Gemini clips: corr 0.89,
worst error ~0.6 s on ~3 s clips. Fitted per job from its own (text, duration) pairs (defaults 0.13 s/syllable + 0.7 s), stored in
`project.voice_model`, and ported to JS in `Editor.jsx` (live "~X s voice, fits / too long / N s silence" for edited text, estimated
total length; no request). Also used in the fit step: a rewrite is checked by prediction first and re-asked (text-only) up to 2x
before any TTS request is spent; rewrites predicted not to improve are dropped.

### Pre-fit (before any voice)
Real run: 39 of 41 first-pass lines were too long for their scene (Gemini ignores the char budget in the prompt). `prefit_segments`
predicts every line's voice length with `duration_model` and shortens the ones predicted too long in bulk (LLM, ~20 lines per
request, answers verified by prediction) BEFORE the first voice pass, so most lines are voiced once. Lengthening waits for real
lengths (post-voice fit). The uvicorn access log hides the `GET /api/jobs/<id>` polling lines. On restart, jobs left
queued/running by the previous process (inline mode) are marked failed so they stop counting against the active-job limit.

### Time budget (product requirement: a 10-min video must finish in <= 10 min)
Measured floor on an M2 Air with fake Gemini (`python bench_10min.py`): 10-min 720x1280 video = **95 s** total (render 82 s,
subtitle detection 8 s, rest seconds). That leaves ~8 min for Gemini. `run_job` computes `budget = clamp(0.9 x video length, 150,
`JOB_BUDGET_MAX_SECONDS`=540)` and reserves `0.2 x length + 20 s` for the render; pre-fit and each fit round only start if enough
budget is left (otherwise skipped, the timeline speeds up / slows the video instead). The log ends with `finished in Xs ... (budget
Ys)`. Estimate for 10 min (UNVERIFIED with real Gemini): transcribe ~60 s (8 chunks of 75 s, 6 parallel), pre-fit ~30 s, voice ~80 s
(~30 bulk groups, 8 parallel), fit rounds ~100 s, render ~100 s = 6-7 min. Risks: Gemini TTS latency / rate limits under parallel
load, Tier 1 daily request limits (a 10-min video is ~65 Gemini requests), many users at once (needs more workers/cores).

### Subtitles lost meaning: the fit step cut every line to normal speed (2026-11-19, fix built, NOT deployed)
Owner's Thai recap (job d3d746e33eed, Standard voice, 169 s): subtitles / voice much shorter than the Thai, facts missing (Thai "the two sisters try to ruin their chance at the matchmaking banquet" -> "ပွဲဖျက်ဖို့ လုပ်နေတာပါ"). Log: translation 56 segments, 55 "too long for their slot"; pre-fit shortened 55 lines; fit round 1 rewrote 52 of 56 (47 kept). Causes: (1) **the length target was the scene at NORMAL speed** (`_plan`: shorten when voice > slot, to 0.95 x slot) while the timeline can play a voice up to 1.35x faster and slow the video to 0.85x: that room was never counted, so meaning that the speed-up could carry was thrown away; (2) pre-fit guessed Azure voice length with the Gemini defaults (0.16 s/syllable + 0.7) while Azure measured 0.195 + 0.98, so the first cut under-estimated and the second cut followed. **Why "it was fine before":** nothing in the translation prompt changed; short videos (< ~4 min) used to skip pre-fit/fit for lack of time budget (see "Device render shown as ONE run...", 2026-11-15) and kept their full translation; since the budget fix every short video is fitted and cut (the old logs show the same heavy cutting on longer Standard videos, e.g. 157 of 174 lines rewritten on 11-17). Fix (`pipeline.fit_stretch`, `_plan`, `duration_model.default_for`): with voice speed-up allowed, a line that reads in <= `max_voice_speedup` (1.35) x its scene is KEPT (the timeline plays it faster); a longer one is cut to 0.95 + 0.6 x (1.35 - 1) = 1.16 x its scene (`FIT_STRETCH_SHARE`, 0 = old behaviour; with speed-up switched off the old rule stays); Standard starts from `duration_model.AZURE`. Trade-off: voices play up to ~1.35x faster (the owner asked for this); NOT listened to yet. The first translation (before any cut) is not stored, so comparing it with the final text needs a re-run: idea, store `first_translation` in the project for diagnosis. Test: `test_fit_stretch.py`. Videos already made keep their short text (re-generate; editor re-render does not redo the fit).

**Second round, with the owner's reference (2026-11-19, built, NOT deployed):** the owner put 3 files in `docs/`: `30sec.mov` (the Thai 30 s clip), `og_mm.mp4` (the APPROVED Burmese version of the same recap, 179 s vs 169 s source = +6%) and `result.mp4` (what we made). Findings from reading the frames: (1) the approved subtitles keep every detail ("ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်", "သူဌေးသားတစ်ယောက်က ... ထမင်းစားလာတယ်") and a sentence runs over several 1.5 s subtitle chunks; our result had each line cut to a fragment ("အမူအရာဆိုးလေလေ", "သူဌေးလေးကတော့") and stiff words ("မြိန်ရည်ယှက်ရည်", "အမိန့်ချက်ချင်းရသွားကာ"). (2) **A real Gemini run on the 30 s clip with the OLD prompt showed the first translation is complete and faithful** ("ဘီလျံနာအမွေဆက်ခံသူက အစားသိပ်မစားတဲ့"): the loss and the stiff words come from OUR pre-fit / fit rewrites, not from Gemini. (3) Gemini ignores every length hint (prompt said 10 c/s, max 13; it writes 18-28 c/s): spoken by Azure at normal speed its lines average **1.8-1.9x their slot** (`duration_model.AZURE`); the approved voice-over is a human narrator at ~15-17 chars/s, Azure reads only ~9 at normal speed. (4) The first fix (target 1.16x the slot) still cut too hard. Changes: `pipeline.fit_stretch` now uses the whole room the timeline has: **keep = max voice speed-up / slowest video = 1.35 / 0.85 = 1.59x the scene** (no rewrite below that), a longer line is cut to 0.95 + 0.75 x (keep - 1) = **1.39x** (`FIT_STRETCH_SHARE` 0.75); on a 1.9x line that keeps ~73% of the text instead of ~50%. Prompt (`gemini_dub._prompt`, recap mode): the LENGTH block no longer pretends a 10 c/s budget: translate EVERYTHING, no shortening or summarising, segments = natural phrases of 1.5-3 s, a sentence may continue over several segments, compact natural wording ~15 c/s but meaning wins, everyday words (no bookish ကာ / သဖြင့် / ၍, no literal Thai phrases). Real run with the new prompt: same density (~1.9x), good natural wording. **Trade-off to know:** the voice stays Azure: to keep ALL the detail the output would have to be longer (the approved one is +6%) or the voice faster; the knobs are `FIT_STRETCH_SHARE` (higher = fewer cuts, longer output), the form's voice speed limit / slowest video speed. Full movie mode prompt (`_prompt_full`) NOT changed. Not verified by ear / on a full video. `test_fit_stretch.py` and `test_editor.py` updated.

**Third round (2026-11-19, owner: "the approved subtitles are correct, storytelling, natural; if long they just speed up the voice"; built, NOT deployed):** (1) **Speed test:** Azure clips of 6 real lines sped up with ffmpeg `atempo` and heard back by Gemini (named Burmese): x1.0 0.98, x1.35 0.97, **x1.5 0.98, x1.7 0.99** (machine listener, not a human ear) -> the voice stays understandable far above the old 1.35x limit. So `max_voice_speedup` form default 1.35 -> **1.6**, hard cap `MAX_SPEEDUP_CAP` (env, default 1.8; was 1.5 in two places in `pipeline.py`); the checkbox text says "up to 1.6x". `fit_stretch` therefore keeps lines up to 1.6 / 0.85 = **1.88x their scene** and cuts longer ones to 0.95 + 0.75 x 0.88 = **1.61x**: on the owner's 30 s clip (lines average 1.86x) almost nothing is rewritten any more. (2) **Prompt:** `gemini_dub.DEFAULT_EXAMPLES` = 3 lines of the APPROVED human translation (Thai -> Burmese: "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ ...") added to the recap prompt as style anchors ("match this voice, translate the real audio, never copy"); `DUB_STYLE_EXAMPLES` in `.env` replaces them, empty = off. Held-out check (examples = first half of the clip, compared on the second half against the approved text): Gemini's meaning equals the approved one; the differences left are small word choices (it prefers "ဒုတိယထပ်" / "စတင်စားသောက်" where the approved uses "အပေါ်ထပ်" / "ထမင်းစားလာတယ်"). (3) Ideas NOT built: splitting a long caption into 2 timed chunks (the approved video shows a sentence over several ~1.5 s subtitle pieces; ours shows each line whole for its slot), a per-language word list, storing the first translation in the project to compare. Full movie prompt unchanged. NOT verified by ear on a full video.

### Progress UI
The source video previews as soon as a file is chosen; on Generate the player shows a spinner overlay + Cancel and a step
checklist (upload %, subtitles/cuts, translate, voice, fit, render) with the live stage text and an elapsed timer. Backend progress:
3 detect, 10 translate, 35-60 voice, 62-67 fit, 68 timeline, 75-100 render. Transcription chunks are now 75 s (`GEMINI_DUB_CHUNK_SECONDS`)
so long videos are translated in parallel pieces (a 169 s video took 46 s as one chunk).

### Cancel
`POST /api/jobs/{id}/cancel` sets status `cancelled` (nothing charged). The worker stops at its next step (`check_cancelled` in
voice/fit loops, `set_job` raises `JobCancelled`); a cancelled queued job is skipped. A call already running at Gemini/ffmpeg finishes
first. UI: spinner overlay on the preview, editor dimmed + disabled, Cancel button; the old result stays.
Transcription (2026-12-15, branch feature/speed-quality, NOT deployed): `gemini_dub.dub(check=...)` calls `check_cancelled` every 3 s while
the parts run, so Cancel / the hard time limit stop it within seconds (before, it waited for every part: up to 15 min in a Google outage);
running parts make no new request after that (`Stopped`), queued parts never start. A cancel never falls through to another provider.

### Queue wait
Queued jobs report `queue_position` and `eta_seconds` = (jobs ahead - free workers + 1) x average recent run time / `QUEUE_WORKERS`
(set it to the number of worker processes; default = `RECAP_WORKERS` = 2). The UI shows "Waiting in line: you are #N, about M min".

### Other modules
- `auth.py`/`db.py`/`config.py`: accounts (scrypt + JWT), `users`/`jobs` tables, all limits from env (see `backend/.env.example`).
- `storage.py`: local or S3-compatible. `jobs_queue.py`: RQ or inline. `manage.py`: admin CLI (create users, set minutes).
- `voices.py` + `generate_voice_samples.py`: 30 Gemini voices, pre-generated samples (free preview in the UI).
- `TTS_PROVIDER=fake` writes a tone instead of calling Gemini: use for tests and load tests.

## 3. How to run locally
```
cd backend && source venv/bin/activate && uvicorn main:app --port 8000      # restart after every backend change
cd frontend && npm run dev      # http://localhost:3000
cd admin && cp .env.example .env && npm install && npm run dev      # http://localhost:3001 (owner dashboard, needs an --admin account)
# queue mode: redis-server &  REDIS_URL=redis://localhost:6379 uvicorn ... ; REDIS_URL=... ./run_worker.sh
```
Keys live in `backend/.env` (git-ignored). Admin: `python manage.py create-user EMAIL PASSWORD --minutes 30`.

## 4. Done so far
- Replaced ElevenLabs Dubbing with Gemini for transcribe/translate (ElevenLabs credits ran out: one 6 s video cost 1,289 credits).
- Gemini TTS voice (sounds right in Burmese), 30-voice picker with play/download samples.
- Sentence-by-sentence subtitles; sync tuned (voice speed-up 1.35x, video >= 0.85x); Gemini timing hint in the prompt.
- Speed work: parallel TTS/fit, parallel chunked transcription, Gemini "thinking" off, parallel chunked render.
- Production foundations: accounts, daily minute quotas, queue + workers, DB, S3-capable storage, signed URLs, file expiry,
  CORS list, upload/length limits, kill switch (`MAINTENANCE_MODE`), global daily ceiling.
- Tested: auth, quotas, inline + Redis queue with a separate worker, signed URLs (with fake TTS).

## 5. Known limits & lessons (read before changing things)
- **Gemini TTS Tier 1 = 100 requests/day** (error text: "limit: 100 requests per day on Tier 1"). One 10-min video needs ~140
  sentence requests, so Tier 1 cannot serve even one full video/day. Need a higher tier, fewer requests, or another TTS.
- The Gemini SDK silently retries 429s (even "retry in 16h"), which looks like a hang. We set `retry_options attempts=1`
  and retry ourselves; daily-quota errors fail fast.
- Free AI Studio tier is tiny (20 text requests/day, 10 TTS/day). Billing is enabled (paid tier 1 as of 2026-11).
- ElevenLabs Dubbing is accurate but expensive per video and its voice sounded odd; kept only as a fallback.
- Local NLLB translation is poor for Burmese (meaning errors) and slow on CPU (loads ~3 GB of models).
- `gemini-2.5-flash` is closed to new users; current text model is `gemini-3.8-flash`. `thinking_budget=0` is ~4x faster.
- Render on an M2 Air: ~50 s for 170 s of output; parallel chunk render gave almost no gain on this laptop
  (reason not found; may differ on a many-core server).
- Gemini TTS price (third-party figures, unverified): ~$9 / 1M audio tokens, ~1.4 cents per minute of speech, possibly
  doubling 2027-01-01. Voice cost ~ $12 per user per month at 30 min/day.
- Capacity (estimate): 30,000 video-min/day needs roughly 10–20 cores busy on average, 40–80 at peak. A 2 vCPU / 4 GB
  droplet is for a small beta only. Disable local models and Demucs on servers.

## 6. To do / roadmap
**In progress — branch `feature/bulk-voice-editor`**
1. **Large TTS requests.** Built (`backend/bulk_tts.py`, enabled with `TTS_BULK=1`, off by default): up to 8 sentences /
   1,200 chars per request, sentences separated by a blank line; the audio is cut back into one clip per sentence at the
   N-1 longest pauses; if the split looks wrong (too few pauses, clip lengths far from text length) that group falls back
   to one request per sentence. Tested offline with `TTS_PROVIDER=fake` only (splitter + full job).
   **Still to do:** run `python test_bulk_tts.py` against real Gemini once the daily TTS quota is free (it was exhausted on
   2026-11-04/05): check max input length, voice consistency, whether Gemini really pauses between sentences, and tune
   `TTS_BULK_*` settings. Then decide whether to turn it on by default.
2. **Browser editor (CapCut-like)**: **v1 built** (line list: text, start, voice speed, delete, re-render; see Editor above;
   tested offline with `python test_editor.py`, browser UI only build-checked, not clicked through yet). Next: video
   thumbnails + waveform, merge, undo, live preview without re-render (video + Web Audio + caption overlay).

**Next / backlog**
- Gemini tier upgrade (or Google Cloud TTS / other provider) so volume is possible; confirm real price per video-minute.
- Reach the 3-minute target for 10-min videos: find why parallel render gave no speedup, test on a many-core server,
  measure CPU-seconds per video-second.
- Payments / plans (1,500 THB idea), per-plan daily minutes, admin dashboard, abuse/rate limits behind a gateway.
- Deploy: Docker files exist but are **untested**; HTTPS, Postgres, S3 (Spaces), several workers, monitoring and budget alerts.
- Legal/content: user uploads are third-party footage; terms of service and takedown process.
- Tests: no automated test suite; scripts only (`test_editor.py` offline end-to-end for cuts + editor + queue ETA; `test_bulk_tts.py`).
- Scene-cut prompt/snapping and the 10-concurrent-jobs plan (10 workers, 10-20 cores, ~1 h worst-case wait for 100 simultaneous
  submissions) are untested against real Gemini / real load. Also pending: bigger TTS chunks (30-60 s) instead of 8 sentences.

### Backup models for transcribe + translate (2026-12-02)
Three videos failed on 2026-12-02 at "Transcribing and translating" with Google's `503 This model is currently experiencing high demand`:
every text request used ONE model (`gemini-3.8-flash`) and gave up after 3 tries / ~15 s (the ElevenLabs / local fallbacks are off on the server).
`backend/text_models.py` (`generate(call)`) now sends every Gemini TEXT request (transcription parts, whole-film speaker pass, speaker merge,
fit rewrites, voice casting) through a model list: `GEMINI_TEXT_MODELS` (empty = `GEMINI_DUB_MODEL` first, then) **3.8 Flash -> 3.7 Flash ->
3.6 Flash -> 3.5 Flash -> 3.1 Flash-Lite -> 3.1 Pro preview -> 3.5 Flash-Lite**. Per model 2 tries for busy / 429 / 5xx / empty, a timeout (504,
up to 3 min) moves on at once, a busy model is skipped by the other parallel requests for 60 s, a daily-quota / 404 model for 1 h, a model that
refuses `thinking_budget=0` (Pro; 3.5 Flash-Lite answers it with a bare 400) is asked again without it; all failed = wait 15 s / 30 s and go round
again (3 rounds). Empty answers (= content refused) stop after 2 models so the old "split the audio in halves" step takes over. Our own bugs
(KeyError...) fail at once. The log says `answered by <model>` when a backup was used; the job's cost shows that model.
**2026-12-15 (branch feature/speed-quality, NOT deployed):** a request that is retrying a model moves to the next model at once when ANOTHER
request already gave up on it (cooling), as long as some other model is not cooling. Why: the live journal's slow transcriptions (300-938 s,
2026-12-02 to 12-11) were all 503 / 504 spells, not hangs; on 12-11 each of 12 parts spent ~2 min on the busy Flash-Lite one after the other.
When EVERY model is cooling the old retries stay, so an outage does not fail videos sooner. Test: `test_transcribe_guard.py`.
**Measured 2026-12-02 (30 s Thai sample):** 3.8 / 3.7 / 3.6 / 3.5 Flash were ALL busy (503) at the same moment for 20+ minutes, so a busy spell
can hit the whole Flash family; the full chain gave the video in 73 s via 3.1 Flash-Lite. `gemini-2.5-flash` is closed to our key (404). Burmese
vs the approved human text: 3.1 Pro closest (but 149 s for 30 s of audio, $2 / $12 per 1M), 3.1 Flash-Lite very close and fast (11 s, cheaper
than 3.8), 3.5 Flash-Lite weaker (a Thai letter leaked into a line) = last. 3.7 / 3.6 / 3.5 Flash NOT compared (busy during the test).
Prices added to `usage.DEFAULT_PRICES` (3.7 and 3.5 Flash are not on Google's page: assumed = 3.8 Flash, marked assumed). Test: `test_text_models.py`.
Open: a whole film answered by different models in different parts may vary a little in wording; minutes are still kept when ALL models fail.
**Order changed 2026-12-03 (owner, to cut cost): 3.1 Flash-Lite FIRST**, then 3.8 Flash -> 3.7 -> 3.6 -> 3.5 Flash -> 3.1 Pro preview -> 3.5 Flash-Lite
(`text_models.DEFAULT_MODELS`; with no `GEMINI_DUB_MODEL` / `GEMINI_TEXT_MODELS` set the first default is used, the live server sets neither).
Why: 3.8 Flash text was about half of all cost on the live server; Flash-Lite measured 0.09 THB per video minute on the 8.4-min recap and its
Burmese was close to the approved human text (recap mode). NOT checked with Flash-Lite: Full movie mode (speaker roster, casting request,
`_prompt_full`) and fit rewrites on a full movie; watch the first full-movie results and the admin Real cost card.

### On-screen subtitles help the transcription (2026-12-15, branch feature/speed-quality, NOT deployed)
`subtitle_text.py`. When detection finds a subtitle band it can read (Chinese / English; `readable(found["texts"])`), each transcription
part reads its own span of the band (ffmpeg crop at 2 fps, reader only, no detection; lines merged, a line seen in one frame dropped) while
Google processes the uploaded audio, and the prompt gets the lines as a reference (`prompt_note`): exact words and names, but every time
still from the audio. Detection hands over its band as soon as `detect_text_regions` answers (`band_ready`); a part waits for it at most
until `SUBTITLE_HINT_WAIT` (20 s, owner) after transcription started, then goes without (0 = off). Burmese / Thai bands: no hint. With the
hint, a Burmese line that ends with no mark gets ၊ (Gemini left ~1 in 4 mid-sentence lines bare with the unpunctuated subtitles).
**Measured on clip A (3:46, Chinese subtitles, real Gemini, Mac):** source text vs the OCR transcript 4.7% characters different without,
1.8-2.0% with; the known mishearings fixed (渔船 "fishing boat" no longer 愚蠢 "stupid", the name 阿耀 right). 137 lines instead of 87
(1.5 s median instead of 2.1 s, same seconds covered and same characters per second). Transcription 21-23 s instead of ~15 s: reading the
band took ~6 s per part on the Mac with 5 parts at once. **NOT measured on the server**, where the first detection step alone takes a median
29.5 s (p90 55 s): the band may often miss the 20 s and the reading itself will be slower than on the Mac. Tests: `test_subtitle_text.py`.

### Voice speed in recap: at most 1.4x, never below 1x (owner 2026-12-15, branch feature/speed-quality, NOT deployed)
Recap voice speed-up cap 1.6x -> **1.4x** (`config.RECAP_MAX_SPEEDUP`, form default, `main.create_job` caps recap, `pipeline` caps the
timeline so re-renders of older recaps get 1.4 too); full movie stays 1.3x; upload form text "up to 1.4x" (Burmese ၁.၄). The pre-fit counts
on less speed-up (`fit_stretch`: 1.4 / 0.85 = 1.65x the scene instead of 1.88x), so more long lines get rewritten shorter.
**No automatic slow-down of a voice:** the timeline never slowed one, but the Nara re-voicing step (`native_speed`) did, when a line
voiced at its speed came out SHORTER than planned (atempo < 1 = a dragging voice). Now the voice stays at 1x and the picture is fitted to it
(`recap_engine.fit_picture`: less slow-motion / freeze first, then up to `MAX_PICTURE_SPEEDUP` 1.25x faster); later scenes move up.
The editor's fixed line speed also stops at 1x in recap (owner, same day): the 0.8x / 0.9x buttons are hidden in recap projects (`Editor.jsx`, shown when the project has speakers = full movie) and `SyncOptions.min_manual_tempo` = 1.0 for recap plays an older saved 0.8 / 0.9 at 1x; full movie keeps them. Tests: `test_no_voice_slowdown.py`, `test_editor.py`.
