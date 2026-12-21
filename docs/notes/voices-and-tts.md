<!-- Moved from CLAUDE.md on 2026-12-11. -->
# Voices, TTS pools, GPU / Nara / Azure voices, text models

### Batched voice requests (`bulk_tts.py`, `TTS_BULK=1`) - splitter fixed 2026-11-07
Real Gemini test (`test_bulk_tts.py`): Gemini does pause 0.3-0.8 s between sentences, but the old "N-1 longest pauses" splitter
failed 2 of 3 runs (3 and 16 sentences). New splitter: candidates = clearly quiet stretches (>=0.12 s, 12 dB below speech); all
boundaries chosen together by dynamic programming so clip lengths match the duration model, rewarding long pauses. Checked offline
on the saved real audio (`bulk_test/*.wav`): 3, 8 and 16 sentences all split; 8-sentence result within 0.03 s of the old good
split; 16-sentence second half lands on the real pauses. If a group is still untrusted it is split in two smaller groups before
falling back to one request per sentence. Edits: unchanged lines come from the clip cache, all changed lines go in one request.
Listened to the 8-sentence cut clips on 2026-11-07: they sound right, so **batching is now ON by default** (`TTS_BULK=0` turns it off).
Still to verify: batches longer than 8 sentences (16 split fine by the numbers, not listened to), voice consistency on a full 10-min job.

### TTS model pool (`tts_pool.py`)
AI Studio rate limits (Tier 1, per model, seen 2026-11-07): TTS models allow **10 requests/minute and 100/day** (2.5 Pro TTS: 10/min,
50/day); text models ~1,000/day. Every model has its own counters, so the pool multiplies capacity (~450 voice requests/day, ~50/min if
all are used). Models (user's listening test: all acceptable; best 2.5 Flash and 3.1 Flash, then 3.8 Flash; 2.5 Pro sounds a bit off):
`gemini-3.1-flash-tts-preview`, `gemini-2.5-flash-preview-tts`, `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`,
`gemini-2.5-pro-preview-tts` (order = preference; override `TTS_MODELS="name:rpm:rpd,..."`). The 2.5/3.1 models return bare 24 kHz PCM
without a WAV header (`gemini_tts` adds it). One video uses ONE model (same voice); `Chooser` picks the first model with enough requests
left (by our daily count in `data/tts_usage.json`, Pacific-day reset, and 429 blocks in `data/tts_blocked.json`), keeps a job's model
for edits (`project.tts_model`), and switches mid-video only when a model is exhausted. `acquire()` is a per-model sliding-window limiter
(9/min) used before every request. Uploads are refused only when ALL models are blocked. Counters are per process (RQ workers: split the
share). Bulk groups are now up to 12 sentences / 1800 chars (fewer requests; 16 split fine on real audio; 12 not yet listened to).
**Google Cloud fallback (2026-11-09):** `cloud_tts.py` = the same Gemini voices through Cloud Text-to-Speech (`texttospeech.googleapis.com`, `languageCode my-MM`, `modelName gemini-2.5-flash-tts` / `-pro-tts`), own quota. Pool names `cloud/<model>` are appended AFTER the AI Studio models automatically when `GCP_PROJECT_ID` + `GCP_SERVICE_ACCOUNT_FILE` are set (`CLOUD_TTS=0` turns it off; soft limits `CLOUD_TTS_RPM`=30, `CLOUD_TTS_RPD`=5000 are OUR numbers, check Google's real quota). Style/emotion notes go to Cloud's `prompt` field (not read aloud: real check, score 0.98, no English heard). Service account needs role "Agent Platform User" (`roles/aiplatform.user`, renamed from Vertex AI User) + the aiplatform and Text-to-Speech APIs; a new role takes a few minutes to apply. Real comparison (4 Burmese lines x 2 voices, `compare_tts.py`): Cloud 2.5 flash 0.98 heard-back, 4.5 s; AI Studio 2.5 preview 0.99, 3.8 flash 0.98, 3.1 preview 0.86. By ear Cloud is slightly below AI Studio but acceptable (owner). Mid-video switch changes the voice a little. Tests: `test_cloud_fallback.py` (offline), `test_cloud_tts.py` / `compare_tts.py` (real). Unverified: Cloud's real per-minute limit under sustained load, price per minute, `learn_limit` on Cloud 429 texts.
Not done: spreading ONE video over several models for speed (voice would change mid-video), fallback text models, Google Cloud TTS.

### Two modes (2026-11-07 night 6)
Upload form: **Recap video** (one narrator voice, as before) or **Full movie / drama** (`mode=full`). Full mode, all untested on real Gemini
(offline-tested with `python test_modes.py`):
- **Translation**: separate prompt (`gemini_dub._prompt_full`, `FULL_TONE`): natural, neutral spoken Burmese, meaning not words, politeness per
  character pair, no literal idioms (user's bad examples ဆင်းရဲတယ် / ဒီလူတွေ / ခွေးလိုရုန်းရ are in the prompt as "don't"). Needs a listening/reading check.
- **Characters**: transcript adds speaker/gender/age/voice-description/emotion per line. Chunks are transcribed in parallel, so labels are per chunk
  ("2:S1"); `unify_speakers` merges them into whole-film characters A, B, ... with ONE text request (fallback: gender+age groups).
  `casting.assign_voices`: A (most lines) gets the user's voice if the gender fits, others a voice chosen by Gemini from the voice tags (one text request), falling back to the age-matched free voice of their gender (14 female, 16 male real voices);
  editor "Characters" panel changes a voice (`speaker_voices` in `/rerender`), only that character is re-voiced (clip cache key = voice+text+style).
- **Voice requests**: `plan_batches` groups lines per voice (bulk), emotional lines go one per request (`EMOTION_MAX_LINES`=12; direction "Say <adverb>: text";
  if the clip is far longer than predicted the direction was read aloud -> line re-voiced plainly). Roughly 15-40 requests per film at 9/min/model.
- **Output**: "Burmese voice-over + subtitles" or "subtitles only" (`output=subtitles`: no TTS, original audio + timing untouched, `plan_source_timing`).
- **Original sound**: `background=original` (default in full mode: source audio under the voice, sidechain-ducked, fast; original speech stays faintly audible),
  `separate` (Demucs, slow, music only), `off`. Recap keeps the old `keep_background` checkbox.
- **Soft tone** (any mode, optional): generated A-minor pad mixed after render (`audio_tools.make_soft_tone/mix_music`); no music licence needed.
- **Caption size**: detection now returns the original subtitle's text-line height; captions = `CAPTION_SIZE_FACTOR` (0.8) x that as font px, because drawn Burmese
  is ~1.45x taller than its font size -> about 15% taller than the original. Measured: 30sec.mov 1080x1920 line 66px -> 53px font; recap.mp4 landscape 55px -> 44px
  (the old fixed 5% of width, 64px, was far too big on landscape). Tune by eye with the env var.
- **Original sound (corrected 2026-11-07 night 7)**: `original` keeps the WHOLE original track lowered, so the original speech stays faintly audible
  (user heard it as "a second voice"). Full-mode default is now `separate` (Demucs `no_vocals` = music + effects, speech removed): 0.43x real time on an M2 Air
  (13 s for 30 s audio, ~3.5-4 min for 8.5 min), runs in a thread beside transcription/voice, waited for at most ~`budget - elapsed - 0.5 x render reserve`; result cached
  as `bgcache_<first job id>.wav` so editor re-renders do not separate again (`bg_source_job` param); on failure/timeout full mode falls back to `original` + a warning.
- **Characters**: a real 508 s run produced 14 characters (mostly 1-3-line ones) = over-splitting. `merge_minor_speakers` folds characters with < 3 lines (and any
  beyond 8) into the same-gender major character speaking closest in time; the merge prompt now prefers merging; editor "merge into..." moves all lines of a
  character to another. Voices are fixed per character ID by `casting`; what can still sound inconsistent: wrong gender/identity labels from Gemini, and
  emotion directions changing the timbre of a styled line.
- **Re-render cost (how it works today)**: a re-render skips detection/transcription/pre-fit/fit, voices only changed lines (clip cache), but ffmpeg re-renders the
  WHOLE video (~50 s parallel for 8.5 min). Idea not built: cache rendered ~40 s windows keyed by their content and re-render only the changed windows.
- **One failure must not fail the film** (action/romance/violence will trigger refusals): (1) transcription: refused chunk -> halves -> skipped part + warning;
  (2) voice: `ContentBlocked` (400 content_blocked, "unspecified policy reason") -> a refused GROUP falls back to single lines; a refused LINE goes down a ladder:
  without emotion direction -> other pool model for that line only -> milder wording (`fit_text.soften`) -> silent clip of the predicted length + warning (`silent`
  lines are not cached/fitted); any other single-line failure after retries is treated the same; if > max(5, 25%) of lines end silent the job fails (service down);
  (3) pre-fit / fit rounds are optional: errors are logged and skipped. Still fatal: cancel, daily quota of ALL models, hard time limit (`JobTooSlow`).
- **Character identity across chunks (2026-11-07 night 9)**: voice drift ("Tom is Kore early, Charon later") came from the same person getting different
  labels in different 75 s chunks, not from the TTS. `SPEAKER_MODE=roster` (default): one whole-film pass (`diarize_full`) lists the characters and turns first; every
  chunk then labels lines with those ids (`apply_diarization(trust_labels=True)`). `SPEAKER_MODE=unify` = old per-chunk labels merged by one text request. Measured on
  samples/recap.mp4 (2 runs each): run-to-run agreement of who-is-who 0.919 roster vs 0.887 unify, +~20 s. `merge_minor_speakers` never merges across genders.
  Not verified by ear on a long film; remaining causes: wrong gender/identity from Gemini, mid-job TTS model switch. Fix by hand in the editor (merge into / voice per character).
- **Blur only where there is something to blur (2026-11-07 night 9)**: the source-subtitle blur is now time-gated. After the band is found, `subtitle_detect.subtitle_windows`
  scans ONLY the band (ffmpeg crop, 1 sample per max(0.5 s, length/700), 8 band images stacked per detector call, detection only): 502 s video = 8.7 s. The windows
  (source seconds, stored in `project.fx.subtitle_windows`, reused by editor re-renders) become an `enable=between(t,..)` on the blur overlay, applied to the SOURCE
  stream before it is cut into scenes (`recap_engine._render_single`, `pre_blur`). Watermark rule tightened (small box <= 45% x 12%, stable text in >= 60% of frames,
  confidence >= 0.8): wide strips of texture were being blurred as "watermarks". `test_blur_windows.py` checks it offline. Not handled: watermarks that jump around.
- **Voice fixes after the real 502 s run (2026-11-07 night 10)**: (1) at 1:59 three lines became a female "character" E: they were the hero reading a system panel, mislabelled
  inside his run. `merge_minor_speakers` now folds a <=3-line character whose every line sits between two lines of the SAME other major character into that character, even across
  genders (`SANDWICH_MERGE=1`; a cameo between two different speakers stays). (2) at 2:42 an emotion direction ("cheerfully") pulled the male voice to another pitch:
  `pitch.py` (numpy F0) compares every emotional clip with the voice's normal pitch (measured once from `voice_samples/<voice>.wav`); outside +-4 semitones the line is re-voiced plainly.
  (3) old man got a young man's voice: casting ignored age. `voices.AGE_VOICES` (male/female x elderly/young/adult, from Google's style words + measured pitch, VERIFY BY EAR) and
  `casting.assign_voices` picks the age-matching free voice (the main character still gets the user's pick); age comes from the roster. Tried and dropped: gender from the SOURCE
  audio's pitch (film music/effects make it unreliable: hero measured 184 Hz). Only 12 of ~70 emotional lines get a direction (cap) - grouping same-emotion lines per request is the open idea.
  Tests: `test_voice_fixes.py`.
Editor (night 10): each character has its own colour (timeline subtitle blocks, badges, line speaker select) and a 🔊 sample button next to its voice.
Editor (night 10c): selected line has one-click character chips (change ONE line's character; the character itself stays), character rows show live line counts, "move all lines to…" shows the chosen target, a hint says changes need Apply. Changing a character/voice always needs a TTS request for the changed lines (other voice = new audio); 
Editor (night 11): "▶ Hear <voice>" on the selected line = `POST /api/jobs/{id}/preview-line` (one TTS request in the character's voice, same emotion style, clip goes into the render cache so Apply does not pay again; 12 previews/min/user). Read-aloud guard tightened (`READ_ALOUD_RATIO` 1.25, `READ_ALOUD_EXTRA` 0.45 s; was 1.5x + 1.0 s, "Say fearfully:" leaked into short lines). Gemini has ONLY the 30 prebuilt voices (14 F / 16 M) on every TTS model; no baby/monster/animal voices exist. `test_voice_styles.py` tries style instructions (baby, old, monster, alien, animal, ghost, robot) -> `character_samples/`; first run: clips 8-13 s for a ~3 s line, so the instruction is probably read aloud or delivery is very slow - LISTEN before building "character looks".
Not done: emotion quality unverified by ear; Demucs path unchanged/untested here (see "Voices, looks and casting" for what is open).

### Voices, looks and casting - state at the end of 2026-11-07 (read this first)
**Voices.** Gemini TTS has only 30 prebuilt voices (14 F / 16 M), identical on every pool model; no baby/monster/animal voices exist. Samples of all 30 are pre-generated in
`backend/voice_samples/` (never regenerated per request; `Cache-Control` 1 week). `voice_tags.json` (committed, hand-editable) = per-voice tags from Gemini LISTENING once
(`generate_voice_tags.py`): gender forced from Google's list (listening got 5/30 wrong), measured F0, Google's style word, age/timbre/energy as heard (unverified, often vague).
**Looks.** 32 looks in `looks.py` (age, creature, machine, animal, mood) = base real voice + performance notes; voice string `look:<id>`; samples in `backend/look_samples/` made by
`generate_look_samples.py` (`--force`, or ids to redo; uses the pool's first model because `gemini-3.8-flash-tts` hung on 2026-11-07). Listen to all 32 and fix weak ones in `looks.py`.
**Prompt format (important).** Old prefix "Say <style>: <text>" was READ ALOUD in English (measured by having Gemini transcribe the clips: looks 7 of 14 s, emotion "fearfully" audible).
Both looks and emotions now use the director's-notes layout (`looks.compose`, `looks.compose_emotion`): English heard = none in the tests (3.8 flash tts only; other models unchecked).
The length guard (`READ_ALOUD_RATIO` 1.25, `READ_ALOUD_EXTRA` 0.45) and the pitch-drift guard (+-4 semitones) remain as safety nets for emotional lines; looks skip both and carry no emotion.
**Casting (full mode).** Roster pass labels characters (gender, age, voice description) -> `merge_minor_speakers` (+ sandwich rule) -> `casting.llm_choice` (ONE text request: characters + 30 voice
lines + the creature/machine/animal/baby looks, which only non-human characters may get) -> `assign_voices` (A keeps the user's pick if gender fits; Gemini's pick for the others if free and gender fits,
else the old `AGE_VOICES` rules). Editor re-renders keep voices. `LLM_CASTING=0` disables the request.
**Editor.** Per-character colours, voice select (Voices + Character looks groups) + sample button, "move all lines to...", per-line character chips, live counts, "Not applied yet" hint, "Apply changes & re-render"
(only changed lines re-voiced), and **"Hear <voice>"** on the selected line (`POST /api/jobs/{id}/preview-line`, 1 TTS request, clip cached for Apply, 12/min/user).
**App UI.** Myanmar/English language switch (`i18n.jsx`, Burmese AI-written, needs native review); upload form shows 4 voices per gender + "See more voices" (`VoiceLibrary.jsx`: search, categories, 30 voices + 32 looks);
mobile fixes (stacked labels, wrapping rows, no horizontal overflow; timeline not checked on a phone). Phone testing: backend `--host 0.0.0.0` with `CORS_ORIGINS`, frontend `VITE_API_BASE=http://<mac-ip>:8000 npm run dev -- --host`.
**Open / unverified.** Nothing above has been run on a real film yet (roster, blur windows, merge rules, casting request, looks); bulk batches of look lines may fall back to single requests; look clips are longer
(slow delivery); looks cannot be the recap-mode voice (upload form picks real voices only); only 12 emotional lines get a direction (cap); no per-voice tags for age beyond what Gemini heard; speaker-embedding clustering
and a character-review step before voicing are still ideas; native review of Burmese UI text.
**Tests** (all offline, run in `backend/` with `venv/bin/python`): `test_admin.py`, `test_google_quota.py`, `test_editor.py`, `test_modes.py`, `test_voice_fixes.py`, `test_blur_windows.py`; real-API scripts: `test_voice_styles.py`, `generate_*`.

### Voice quality: the USER picks Azure (Standard) or Gemini (High quality) per video (2026-11-10)
Upload form field `voice_quality` = `premium` (default: Gemini on AI Studio + Google Cloud, 30 voices, emotion, looks) or `standard` (Azure Neural, cheaper-looking, two Burmese voices). Works in BOTH modes: recap, and also full movie (budget option: all female characters share Nilar, all male Thiha, no emotion/looks, no LLM casting request). **The two never mix**: `tts_pool.usable(model, quality)` = Azure only for standard, Gemini only for premium; a premium video is never silently moved to Azure (it would break the quality promise), so when the premium voice is full the user gets `capacity.PREMIUM_BUSY_MESSAGE` ("The high-quality voice is fully booked right now. You can choose the Standard voice instead...", Burmese in `i18n.jsx`) while a standard video is still admitted; the owner alert is still raised. `main.create_job` rejects `standard` (400) when Azure is not configured (subtitles-only needs no voice), forces `emotion=False`; `GET /api/voice-quality` tells the UI whether Standard is offered; `GET /api/azure-samples/{female|male}.wav` makes the two sample clips once (kept in `voice_samples/`). The upload form shows a "Voice quality" card only when Standard is available; Standard swaps the 30-voice picker for two Azure voice cards and hides the emotion checkbox. Editor re-renders / previews keep the job's quality (`params.voice_quality`, `project.tts_model`).
**Azure (`backend/azure_tts.py`, pool name `azure/neural`)** is added to the pool when `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` are set (`AZURE_TTS=0` off; soft limits `AZURE_TTS_RPM`=120, `AZURE_TTS_RPD`=100000; key only in `backend/.env` / server env). Voices `my-MM-NilarNeural` (female) / `my-MM-ThihaNeural` (male); a Gemini voice maps by gender (Kore -> Nilar, Charon -> Thiha); emotion/look notes are dropped. Real API (`test_azure_tts.py`): heard-back clarity 0.98-1.00, ~1 s per line, 12 parallel requests in 1.4 s; owner listened: acceptable for recap (constant voice). Azure clips get their own clip-cache key (`pipeline.clip_voice` -> `"<voice>|azure"`).
**Cost - read this:** Azure bills per CHARACTER, monthly after use (pay-as-you-go, card on file, no prepaid balance): **$15 per 1M characters, confirmed by the November 2026 bill** ($5.59 vs our count of 367,535 characters; was assumed $16 before). On a 30 s recap sample Azure voice cost 0.45 THB vs ~0.31 THB for `gemini-3.8-flash-tts` and 0.68 THB for the pool's first model `gemini-3.1-flash-tts-preview`: so Standard is NOT clearly cheaper than Gemini 3.8 Flash for Burmese, it is mainly more capacity (200 requests/s) and steadier. Check the real price in Azure Cost Management and edit it in admin Settings. The budget gate prices each quality separately: `cost_per_minute_standard_thb` (admin Settings, env `COST_PER_MINUTE_STANDARD_THB`, default 1.0) until 3 finished standard videos give a measured value (`capacity.measured_cost_per_minute(s, quality)`).
**Not done / open:** standard videos are charged the SAME allowance minutes as premium (a "standard counts less" rule would be the plans idea that was reverted); the editor still offers all 30 voices / looks on a standard video (they map to the 2 Azure voices by gender, looks are ignored); full-movie Standard quality not yet heard by ear. Tests: `test_quality.py`, `test_azure_fallback.py` (offline).

### "High quality: Busy" in the upload form (2026-11-23, deployed: backend `main.py` + `capacity.py`, user app `main-CsgTR3pa.js`, OTA bundle `ota-202611230745`; backup `/opt/movie-recap/web-backup-20261123-0738`)
When the High-quality (Gemini) voice could not take the chosen video right now, the "High quality" card is disabled with a red **Busy** tag
("Fully booked right now. Please use Standard, or try High quality again later.") and the form moves to Standard. Rule = the upload's own
admission check: `main.premium_busy(seconds)` asks `tts_pool.admit(capacity.est_requests(seconds), "premium")` (free requests today minus
what queued / running videos reserved), so Busy shows exactly when that upload would be refused, and goes away when reservations end or the
Pacific day resets. `GET /api/queue?seconds=N` returns `premium_busy` (the app already polls it every 20 s; N = the chosen video's length read
from its metadata in the browser, capped at `MAX_VIDEO_MINUTES`; no file = 1 minute). Only when Standard (Azure) exists; a failing check never
shows Busy. NOT covered: the money budget gate (refuses BOTH qualities: still the 503 at upload). Standard practically never runs out of voice
(Azure ~200 requests/s; our soft limits 120/min, 100000/day) but the budget gate and the server queue still apply to it.
Real capacity (live server records, 2026-11-23): a 10-min High-quality video uses 30-42 voice requests, so the 5 AI Studio models (100/day each, 2.5 Pro 50) fit ~10-12 ten-minute videos a day, then Cloud TTS. The reservation estimate was lowered from 6 to 4 requests per video minute (44 for 10 min) so Busy does not show while real capacity is left; tests that rely on the old arithmetic pin `TTS_REQUESTS_PER_VIDEO_MINUTE=6`.
Test: `test_premium_busy.py`. NOT verified in a browser.

### Live API models as a TTS source (tested 2026-11-16, NOT built into the app)
Why: AI Studio shows **Unlimited requests/min and /day** for the Live (bidirectional audio) models, while TTS models are 10/min + 100/day. `test_live_tts.py` (real requests, clips in `backend/live_tts_test/`, git-ignored): one WebSocket session per sentence (`client.aio.live.connect`, `response_modalities=["AUDIO"]`, a system instruction "read the script word for word, never answer", prebuilt voice Kore / Charon, text via `send_realtime_input`), 5 Burmese lines incl. a question x 2 voices, heard-back scored as in `compare_tts.py` (Gemini told the audio is Burmese). Models listed for our key with `bidiGenerateContent`: `gemini-3.8-live`, `gemini-3.8-live-extended-thinking`, `gemini-3.1-flash-live-preview`, `gemini-2.5-flash-native-audio-latest` (+ dated previews), `gemini-3.5-live-translate-preview`, `gemini-3.5-transcribe-live`.
Results (10 clips each): **`gemini-3.8-live` heard-back 0.98, `gemini-3.1-flash-live-preview` 0.98**, both read every line as written (the QUESTION line was read, not answered); `gemini-2.5-flash-native-audio-latest` 0.93 with some lines rushed (2.6 s clip for a line the others read in 5 s, score 0.71): not usable. Output audio is 24 kHz PCM, ~25 audio tokens per second (same as TTS). **Parallel sessions: 8 and 20 at once all succeeded** (20 sentences = 122 s of speech in 11.6 s wall); a single session streams at about real-time speed (latency ~1.2x the clip length), so speed comes only from parallel sessions. 60+ parallel and a daily total NOT tried; session limits are not shown in the table.
**Price (VERIFIED 2026-11-16 from Google's pricing table pasted by the owner, same for `gemini-3.8-live`, `-extended-thinking` and `gemini-3.1-flash-live-preview`): audio output $12.00 per 1M tokens (= $0.018 per minute of speech, thinking tokens included in output), audio input $3.00 ($0.005/min), text input $0.75, text output $4.50, image/video input $1.00; free tier exists but data is used by Google.** Source: https://ai.google.dev/gemini-api/docs/pricing. Measured cost of one one-sentence session (4.7 s clip): ~$0.0027-0.0032 (thinking billed at text or audio output rate: unknown). A one-sentence session also carries our system instruction (~390 text tokens), an unexplained ~220 audio prompt tokens and ~70 thinking tokens (usage arrives in a message AFTER `turn_complete`; the test script's token column is empty for that reason). Rough cost with that overhead: ~$0.04 per speech minute (~1.5 THB) against ~0.3-0.5 THB on `gemini-3.8-flash-tts` ($9/1M): about 3x dearer per sentence unless several sentences share one session. **Not checked: Burmese by ear, voice sameness against the TTS voices and across lines, timing/pauses (no bulk splitter), several sentences per session, extended-thinking variant, the real bill.** If pursued: add a `live/<model>` entry to `tts_pool` (no per-minute/day limit, our own session cap), and measure the real cost per video before making it default. Today's value: an escape from the 100/day cap on High quality.

### GPU voice (VoxCPM2) + GPU speech removal (Demucs) (2026-12-01, branch `feature/voxcpm-voice`)
Owner's decisions (2026-12-01): High quality = VoxCPM2 voices on our RunPod Serverless endpoint (research branch `research/open-source-models`,
endpoint `voxcpm-tts`, id `st9ota8k6kx0ds`, L4 24 GB; a push to that branch REBUILDS the endpoint image), Gemini / Azure = the FALLBACK for the
WHOLE video (never mixed), Standard (Azure) unchanged, Demucs speech removal on the SAME endpoint (owner: sounds better than Spleeter).
Qwen3-ASR not built.
- **Two voice sets in Full movie (High quality):** set A = the 30 Gemini voices + looks, badge "Recommended" (unchanged path); set B = GPU, badge
  "Beta". Recap mode with a narrator = GPU.
- **GPU voices:** 9 narrators NAR-01..09 (`voxcpm_tts.NARRATORS`, standby Gemini voice per narrator) + 28 character voices cloned from the Gemini
  looks (`voxcpm_tts.GPU_LOOKS`; app voice string `look:<id>`, endpoint id `LK-<id>`, references baked in the image from the owner's Good GPU
  clips; Gemini fallback plays the same look). The 30 plain Gemini voices cloned on the GPU were REJECTED (too alike). Samples
  `backend/narrator_samples/{NAR-xx,LK-xx}.m4a` all say the same standard line. **Open: Google's terms on reusing Gemini voices this way.**
- **Set B casting** (`casting._assign_narrators`): main character = the chosen narrator; others = Gemini's `llm_choice` pick when it is a GPU look,
  else `casting.AGE_LOOKS` by gender + age, else a narrator of the same gender. Casting runs BEFORE pre-fit so the fit knows each line's voice.
- **Per-voice speed:** `voxcpm_tts.GPU_MODEL` (0.180 s/syllable + 0.37) x `voxcpm_tts.SPEED[voice]` (measured, NAR-01 0.77 ... goblin ~1.18);
  `pipeline._m(model, voice)` uses it in pre-fit, fit and the rewrite targets. `FIT_LAST_ROUND_MIN`=3: a later fit round with <= 3 lines is skipped.
- **One GPU job per film:** every line carries its own `voice`; `voxcpm_tts.CHUNK` 200 lines. The endpoint answers `voices_per_line: true`; an answer
  without it on a mixed-voice job (old image) = whole-film fallback.
- **Wake-up:** ONE warmup after transcription (`voxcpm_tts.wake(min_gap=30)`) and at pre-fit start, so the ~55-110 s cold start overlaps with
  translation / fitting. No wake at file choice or upload any more (`/api/voice/warm` is a no-op kept for old app bundles).
- **Fallback:** any GPU failure / `VOXCPM_TIMEOUT` (240 s) -> jobs cancelled, lines mapped to the standby Gemini voice, WHOLE video voiced the old way.
- **Speech removal:** `audio_tools.separate_background`: GPU first (signed `/api/gpu/<token>.in|.out` links, `gpu_files.py`) when `PUBLIC_API_BASE`
  is set, then Spleeter on the server, then local Demucs.
- **Cost (measured 2026-12-01, the owner's $5 of tests):** RunPod bills start-up + run + idle per worker, so a film costs about the same as Gemini at
  low volume (set B ~3.2 THB vs set A ~3.3 THB per 215 s film incl. Gemini text), ~1.8 THB when the GPU stays busy. Earlier "15-25x cheaper" was
  WRONG (it counted only run time). Logged per GPU job: `GPU job: waited Xs ... ran Ys, worker W`. **Admin Overview -> "GPU voice" card**
  (`GET /api/admin/gpu`, `admin/src/GpuCard.jsx`): GPU videos per set, cold starts (wait > 10 s), waits, estimated bill = run + cold start-ups +
  one idle period (`GPU_IDLE_SECONDS`, default 60 = keep equal to the endpoint's idle timeout) per start-up, fallbacks. Compare with RunPod Billing.
- **GPU price + real test (2026-12-03):** GPU seconds are priced at the RTX 4090 serverless rate ($1.34/h = 372 USD per 1M GPU-seconds, `usage.DEFAULT_PRICES`;
  the other 24 GB type is $0.75/h = 210). The live server had an admin Settings override of 210 for both voxcpm rows. Test on the live endpoint (warm 4090 worker,
  NAR-01, real lines): voicing costs 2-3 GPU seconds per minute of voice (~0.04 THB); each start-up (55-110 s + ~15 s first job + 60 s idle) ~1.5-2.2 THB = most of
  the bill. 3 films sent at once ran one after another on one worker (waits 2-4 s); the GPU is ~95% busy during a film (16 lines at once), so more parallel
  films per worker would not be cheaper. Keep the 60 s idle timeout (a video arriving within it skips a start-up; the wake after transcription must survive until the
  voice job). One run of 64 lines produced 445 s instead of 126 s of voice (lines probably did not stop): listen to a real GPU video before relying on it.
- **Server settings (in the Contabo `.env` since 2026-12-01):** `RUNPOD_API_KEY`, `VOXCPM_ENDPOINT_ID`, `PUBLIC_API_BASE`. RunPod endpoint:
  active workers 0, max 2, idle timeout 60 s, FlashBoot on.
- Tests: `test_voxcpm.py` (61 checks, fake RunPod API). Real runs: 3 set B films against the real endpoint on the Mac (215 s film 221-358 s total).
  NOT verified: a real film on the live server, phones, Burmese UI texts (AI-written).

### Standard voices: Azure + Nara Mini on our CPU (2026-12-03, deployed the same day)
Owner's spec: Standard quality offers **6 voices**: Azure Nilar (f) / Thiha (m) + Nara Mini v1 **Shoon, Thazin (f), Ko Banyar, Htet Myat (m)**
(YeeNyunn/nara-mini-v1, Apache-2.0, Kokoro-style ONNX, runs on the server CPU, ~0 cost). Same Standard minutes and price whichever voice. Text stays Gemini;
High quality unchanged.
- **One registry** `backend/standard_voices.py`: Azure ids stay `Kore` (= Nilar) / `Charon` (= Thiha) so old bundles, presets and projects keep working;
  Nara ids are `nara:<voice>`. `/api/voice-quality` returns `standard_voices` (+ `standard_full_nara`); a Nara voice appears only when its model
  files are present (`nara_tts.enabled()`). Play samples: `GET /api/standard-samples/<voice>.wav` (made once into `voice_samples/nara-<voice>.wav`,
  same demo sentence as all samples; `generate_nara_samples.py` makes them ahead of time).
- **Engine** `backend/nara_tts.py`: model dir `NARA_MODEL_DIR` (default `data/models/nara-mini-v1`), `python manage.py download-nara` fetches ONLY
  `onnx/<4 voices>/*` + LICENSE + NOTICE (725 MB; `--from DIR` hard-links a local copy, e.g. `../research/models/nara-mini-v1`; `NARA_REVISION` pins a
  commit). Sessions built lazily once per voice per process (thread-safe), `NARA_THREADS` (2), lines at once `NARA_MAX_PARALLEL` (1). Output 24 kHz mono
  16-bit WAV. Pieces <= 200 chars (re-split above 508 tokens), 0.2 s gap. **Nara's Burmese text frontend is VENDORED** in `backend/nara_frontend/`
  (their own rules + lexicon, Apache-2.0, LICENSE/NOTICE kept) so the server never runs downloaded Python (the spec said "download frontend/*").
  **English words inside a line are SPOKEN (owner, 2026-12-03)**: `misaki` + `phonemizer-fork` + `espeakng-loader` (bundled eSpeak-ng, GPL-3:
  fine on our server, never shipped in the phone app) are in both requirements files; Nara voices are NOT offered at all when that module does not
  load (`nara_tts.english_ok`), and an English failure fails the line like any other error (never dropped). `NARA_ENGLISH=0` = testing only (words left
  out). Checked: "ဒီ video ကို YouTube မှာ upload ..." 2.3 s without English -> 4.7 s with it; clips `research/voice_ab/nara_english_*.wav` NOT
  listened to yet. NOTE on this Mac: `backend/venv/bin/pip` points at an old copy in ~/Downloads: install with `venv/bin/python -m pip`.
- **Never mixed, never switched**: a Nara video uses `nara_tts.Engine` from start to end; a line failing `NARA_RETRIES` (3) times FAILS the video (no
  silent Azure); a line with nothing pronounceable (`NoSpeech`) becomes a 0.4 s silent clip, reported like a refused line. Editor re-render of a
  Standard video may switch Azure <-> Nara but always for the WHOLE video (`main._edit_engine`; the edit's `tts_model` follows, so clip-cache keys stay right).
  Full movie on Standard keeps Nilar / Thiha (a Nara pick is mapped by gender) unless `NARA_FULL_MOVIE=1` (characters cast by gender, `pipeline._cast_nara`).
  A Nara id sent with High quality becomes the Gemini voice of its gender.
- **Native speed** (`NARA_NATIVE_SPEED`, on): after the timeline, lines it speeds up are voiced AGAIN at that speed by scaling Nara's per-phoneme durations
  (`scale_durations`: total scaled, error spread, never under 1 frame) into `render_audio_path`; `Scene.native_tempo` holds that part, atempo only the
  rest. Most phonemes are 1-2 frames, so native speed-up saturates around 1.35-1.5x (measured: 1.3x -> 0.77 of the length, 1.5x = 1.6x = 0.72).
  The project / editor keep the normal-speed clip. Costs CPU time (31 s for 62 lines in the run below).
- **Duration model** (`duration_model.NARA` 0.178 s/syllable + 0.54 s; per voice `NARA_VOICES`): fitted on 60 Flash-Lite recap lines per voice, mean
  error 0.32 s (Azure numbers on Nara: 0.83 s).
- **Genders by measured pitch** (`pitch.f0_median`): Shoon 242 Hz, Thazin 254 Hz = female; Ko Banyar 95 Hz, Htet Myat 106 Hz = male (owner's ear: "perfect"
  on 2026-12-02 for the voices; gender labels not separately confirmed by ear).
- **Queue / capacity**: no Gemini / Azure reservation (`capacity.decide(nara_voice=True)`, model `nara/mini-v1`, 0 requests). `NARA_MAX_JOBS` (2) Nara
  videos run at once per process; more stay `queued` and are re-tried every `NARA_RETRY_SECONDS` (5 s, `threading.Timer`, oldest first) without holding a
  worker; queue position + wait from Nara run history (`nara_tts.queue_info`). The slot covers the WHOLE video (also detection / translation). Slots
  are per process (fine for our single API process; RQ workers would each count alone).
- **Cost / admin**: usage `nara/<voice>` = characters + CPU seconds, price 0 (complete, not "unpriced"). Admin Video details shows "Voice on our CPU (Nara)";
  Real cost card: CPU s column + "Standard voices in this period" (videos, minutes, characters, THB per voice) and the Azure money saved (Nara
  characters x the Azure price).
- **Optional heard-back score** (`VOICE_CHECK=1`, off): `voice_check.py` sends each Nara clip to freococo/myanmar_asr (Apache-2.0, 23.8M Conformer, 95 MB,
  safetensors) in a helper process (`voice_check_worker.py`, `VOICE_CHECK_PYTHON` = a Python with torch + torchaudio, `VOICE_CHECK_MODEL_DIR`), compares
  syllables, score = 1 - syllable error rate per line and per video (`project.voice_check`, admin Video details; lines below `VOICE_CHECK_LOW` 0.6 listed).
  Score only, nothing re-voiced. Measured on the A/B clips: Nara 0.83-1.0, Azure 0.97-1.0, a wrong clip 0.03; ~0.15 s per clip. Not installed anywhere.
- **End-to-end** (`backend/nara_standard_test.py`, same as `budget_plan_test.py` but Nara; `samples/recap.mp4` 502 s, Ko Banyar, M2 Air; result in
  `research/nara_standard/20261203-015457/`): done in **469 s**, **0.894 THB = 0.107 THB per video minute** (all Gemini Flash-Lite text; Nara 0 THB, 11,212
  characters, 100.7 CPU s) vs the Azure run `research/budget_plan/20261202-201023`: 349 s, 0.711 THB/min (Azure 4.68 THB of 5.95). Stage times Nara vs
  Azure: detection 39 / 23 s, transcribe + translate **246 / 134 s (Gemini Flash-Lite AND 3.8 Flash were busy / timing out during this run, not Nara)**,
  pre-fit 32 / 99 s, voice 71 / 7 s (113 lines on 2 threads), native speed 31 / -, fit rounds skipped by the time budget / 41 s, render 47 / 44 s.
  Of 113 lines 62 were sped up by the timeline. NOT listened to by anyone yet.
- **LIVE on Contabo (deployed 2026-12-03)**: models in `/opt/movie-recap/models/nara-mini-v1` (OUTSIDE `data/`, so not in the nightly backup;
  `NARA_MODEL_DIR` in `.env`), fetched on the server with `download-nara` in 48 s. **Measured on the server (8 shared vCPU, ~5x slower per line than the
  M2):** one line on 1 thread = 1.0x real time, 2 threads 1.54x, 4 threads 1.78x; several lines side by side scale much better: 4 lines x 1 thread
  = 3.1x, 6 x 1 = 4.6x, 2 x 2 = 2.3x. So the server runs `NARA_THREADS=1`, `NARA_MAX_PARALLEL=4` (6 since 2026-12-04) (Nara never takes more than 4 of the 8 cores, for ALL
  Nara videos together), `NARA_MAX_JOBS=3`. The native-speed step now voices its lines in parallel too (it was one by one: ~real time here).
  Estimate (NOT yet measured with a real video on the server): an 8.4-min recap = ~500 s of speech + ~250 s re-voiced at speed -> ~4 min of voice
  work at 3.1x when alone; three Nara videos at once share the 4 cores (slower each). Watch the first real Standard + Nara videos' times.
  Deploy record: commits `bd978a3`, `a076c07`, `0825045`; backups `/opt/movie-recap/backend-backup-20261203-0236` (root-only, holds `.env`),
  `/opt/movie-recap/web-backup-20261203-0236`, `/opt/movie-recap/env.bak-2026-12-03-nara`; new packages misaki / phonemizer-fork / espeakng-loader /
  huggingface_hub (google-genai still 2.34.0); OTA bundle `ota-202612021946` (previous manifest `latest.json.before-nara-20261203`).
- **Backups**: `data/models/` (0.73 GB) sits inside `data/`, which the nightly backup tars: exclude it there (re-downloadable) or set `NARA_MODEL_DIR`
  outside `data/` before deploying.
- **Editor** (owner, 2026-12-03): on a Standard video the Characters panel offers all 6 voices (with samples); picking a voice of the other engine
  moves EVERY character to that engine (same gender), with a note; a Standard recap has a "Voice" row (narrator) sending `voice_type`. Backend
  `/rerender` refuses a mix of Nara and Azure characters (400) and an unknown / unavailable `nara:` voice (400); other voices that do not fit the video
  are still ignored as before. Editor Nara for a full movie is allowed even with `NARA_FULL_MOVIE=0` (that flag is only the upload default).
  The line preview ("Hear") follows the voice's engine (`_edit_engine`).
- **NOT done / not verified**: the user app picker / presets / admin cards not clicked in a browser (both apps build, 65 frontend tests pass); real server speed (8 shared vCPU,
  several videos at once); Nara under the 10-min / `JOB_HARD_LIMIT_SECONDS` budget on the server; full-movie Nara by ear; Burmese UI texts AI-written.
Tests: `test_nara_tts.py` (fake ONNX + real frontend: sessions reused, speed 0.8 / 1.0 / 1.3, long text split, hidden without files, usage 0 THB, never
switching, English spoken, Nara hidden without the English module, editor engine rules, upload / admission / presets / queue / edit engine / admin view; `NARA_REAL_DIR=../research/models/nara-mini-v1` adds a real-model check).
`test_azure_fallback.py` updated to the billed $15 per 1M (it still expected $16).

### Cost research 2026-12-02: competitor, budget plan, open-source Burmese voices (research only, nothing deployed)
**Competitor Studio99** (studio99-ks2yxcsq.manus.space, Play `com.recapboxx.studio99`): Lifetime VIP 50,000 Ks, Android/Windows/Mac, reseller
10,000 Ks/sale, VIP buyers advertise in 11 Burmese FB groups. Its Play listing says AI features use the USER'S OWN Gemini key (+ optional FAL key),
rendering on the phone. How it voices (Gemini / Azure / anything else) is NOT known: do not assume. Free Gemini keys are tiny (Flash 20 req/day,
Flash-Lite 500/day, TTS ~10-15/day; per project, reset at midnight Pacific).
**Text model test** (`backend/compare_text_models.py`, `samples/recap.mp4` 8.4 min Chinese, same recap prompt, each model alone): 3.1 Flash-Lite
101 lines, 0 foreign-letter lines, 0.09 THB/video-min (stays after 2027-01-01); 3.5 Flash-Lite 83 lines, 6 lines with Chinese/Thai letters, an
invented name: keep it last or drop it. 3.8 Flash could not be measured (503 for 20+ min). Both Flash-Lites mis-heard 贫道 as 频道. Results:
`research/text_models/20261202-195251/`.
**Budget plan, end to end** (`backend/budget_plan_test.py`, real pipeline in a throw-away DB: text 3.1 Flash-Lite incl. fit rewrites, voice
Standard/Azure): 8.4-min video done in 349 s on the M2 Air, **5.95 THB = 0.71 THB/video-min** (Azure 4.68 = 0.56/min for 8,364 chars at the assumed
$16/1M; Flash-Lite 1.27 = 0.15/min, 22 calls). 77 of 102 lines were sped up (Burmese ~21 chars/s vs Azure ~10-14): a more compact translation
would cut Azure cost AND speed-up. Result + summary: `research/budget_plan/20261202-201023/`. Usage-tracker rate is 35 THB/USD (a bit high).
**Accounts** (no secrets here): Gemini = Google Cloud project `recaptool-514214`, PREPAID billing. Azure = Microsoft account
(kst2022icloud.onmicrosoft.com), Speech resource **MovieRecap**, rg `azure-signup-rg`, Southeast Asia, pricing tier **Standard (S0, paid; no free
characters)**, pay-as-you-go billed monthly to the card on file; November 2026 Azure bill $5.59 (all Speech). F0 (free 0.5M chars/month) would be a
separate resource.
**Open-source Burmese voices** (same 3 lines, `research/voice_ab/`; owner listened):
| Model | License (weights) | Owner's ear | Controls | Run cost |
|---|---|---|---|---|
| **Nara Mini v1** (YeeNyunn/nara-mini-v1, Kokoro-based) | Apache-2.0 | voices "perfect" | 4 fixed voices (shoon, thazin, ko-banyar, htet-myat), each its own ~165 MB ONNX model; style auto-picked by text length; no emotion/pitch/age; speed 0.6-1.6x possible by scaling predicted durations (done in amkyawdev/mm-tts-app) | CPU / phone |
| VoxCPM2 (openbmb) | Apache-2.0, Burmese listed | good (owner's earlier test) | voice design by description (gender, age, emotion), cloning | GPU |
| OmniVoice (k2-fsa) | **CC-BY-NC** (code Apache) | natural, ~15-25% faster than Azure, said ဘဝ as ဘုံ once | design (gender/age/pitch), cloning, speed, target duration | GPU |
| MyanmarTTS (freococo) | CC0 (training data not named) | **bad**: female default, slow (~35-40% longer than Azure), echo | cloning only | CPU: 0.53-0.75x real time on the M2 Air at 32 steps |
| F5-Myanmar-TTS (freococo) | **CC BY-NC 4.0**, trained on broadcasters' voices | not tested (HF ZeroGPU limit) | cloning, speed | GPU |
| Meta MMS mya | CC-BY-NC | - | - | - |
Only VoxCPM2 gives emotion/age from an instruction. New Nara characters are possible the way Nara made its own: VoxCPM2 synthetic speech ->
fine-tune a new voice (GPU work). Nara: Burmese uses its OWN rules + exceptions lexicon (no eSpeak/Misaki); only English words go through Misaki/eSpeak (eSpeak usually GPL): fine on our server, check before shipping English support inside the app.
edge-tts stays rejected (Microsoft terms). Rented RTX 4090 ~$0.30-0.70/h: 24/7 ~ $290/month vs Azure $5.59 (Nov) -> GPU only pays at roughly
18,000 Standard minutes/month; RunPod serverless (already in `usage.py`) is the way until then.
**Nara CPU test (`research/nara_test.py`, M2 Air, ONNX sessions kept loaded):** all 101 lines of the 8.4-min recap = 410 s of speech in **51 s with 4 threads (8x real time), 71 s with 2 threads**, 0 failed lines. ko-banyar reads l1 in 10.1 s (Azure 11.5 s): a bit faster than Azure, so fewer lines need speed-up. Nara's synthesize() predicts per-phoneme durations -> speed control = scale them. Results: `research/nara_cpu_test.json`, clips `research/voice_ab/nara_local_*`.
**Decision 2026-12-02 (owner): try Nara Mini on the SERVER CPU as the free-plan voice.** Next: local CPU speed test, `nara_tts.py` provider,
then a full-pipeline test like the budget plan.

### Standard voices: Nara first, free Azure tier first (2026-12-03, owner)
- **Nara is the Standard default**: `standard_voices.voices()` lists Nara first (Hla Hla, Nwe Nwe, Zayar, Kaung), then Moe Moe / Ko Ko; the app's
  `standardFor` prefers a Nara voice of the chosen gender and swaps the untouched default `Kore` for Hla Hla when the server has Nara. Full movie on
  Standard still uses Moe Moe / Ko Ko (Nara for full movies is `NARA_FULL_MOVIE`, not on).
- **Free Azure tier (F0)**: a SECOND Speech resource (`AZURE_FREE_SPEECH_KEY`, `AZURE_FREE_SPEECH_REGION`, default = the paid region) is tried FIRST
  for every Azure line while it has characters this month (`AZURE_FREE_MONTHLY_CHARS` 480,000 of Azure's 500,000, UTC month, counted in
  `data/azure_free_usage.json`) and room this minute (`AZURE_FREE_RPM` 18: F0 allows ~20 requests / 60 s); otherwise, or on any free-tier error,
  the line goes to the paid resource in the same call (no waiting). A 403 / "quota" answer blocks the free resource until the 1st. Usage model
  `azure/neural-free` priced 0; admin Real cost shows free characters used this month. Same voices, so lines from both resources sound the same.
  NOT verified against a real F0 resource (the owner must create it: Azure portal -> Create Speech service -> pricing tier Free F0; only ONE
  free Speech resource per subscription) and the exact F0 refusal texts. Test: `test_azure_free.py`.

### Nara videos: 30-minute limit, transcription no longer waits for scene cuts (2026-12-04, BUILT)
Seen live: a 10-min Free-plan full movie (Nara Kaung, own key) failed 3 times at the 12-minute hard limit: detection / scene cuts ~2 min, transcription
2-7 min (Flash-Lite 503 / 504, backup 3.5 Flash-Lite), Nara voice ~4.5-5 min for ~120 lines, then native-speed re-voicing; no time left for the render.
Fixes (`pipeline.py`): (1) a Nara video's hard limit is `NARA_HARD_LIMIT_SECONDS` (1800) instead of `JOB_HARD_LIMIT_SECONDS` (720), and its time budget
grows (pre-fit was being skipped, so ~120 long lines were all voiced); (2) the error text no longer blames Gemini ("took longer than N minutes to make");
users still see the calm "busy" notice; (3) transcription waits at most `CUTS_WAIT_SECONDS` (15) for the scene cuts (a full decode of a 10-min film took
~2 min), the chunk prompts take the cuts that are ready, the final snapping waits up to `CUTS_FINAL_WAIT_SECONDS` (120) (`gemini_dub.dub(scene_cuts=getter)`);
(4) native speed is skipped (atempo instead) when its estimated time (~clip length / 3) + the render reserve would pass the limit.
Same day (owner's go): (5) Standard-voice full movies (Moe Moe / Ko Ko / Nara: voices by gender only) skip the whole-film speaker pass
(~1-2 min of audio request BEFORE the parts) and use per-part labels merged by one text request (`gemini_dub.dub(speaker_mode="unify")`);
High quality keeps the roster; (6) server `.env` `NARA_MAX_PARALLEL` 4 -> 6 (backup `/opt/movie-recap/env.bak-2026-12-04-nara6`; 6 lines measured
4.6x vs 3.1x real time; up to 6 of the 8 cores for all Nara videos together). Test: `test_nara_time.py`.

### Written -> spoken Burmese for every voice; stressed final လား (owner, 2026-12-12)
The owner's table `backend/pronunciation/burmese_written_to_spoken_pairs.jsonl` (moved from docs/) lists how written Burmese is SAID: numeral + classifier
(တစ်ယောက် -> တယောက်), pronouns / kinship (ကျွန်တော် -> ကျနော်, အစ်မ -> အမ), reductions (လက်ဖက်ရည် -> လက်ဖေ့ရေ), formal particles (၏ -> ရဲ့).
**Listening test on Nara (Kaung), 2026-12-12: every respelled "after" clip was WRONG, the written "before" clips right** (Nara's own frontend already says
written Burmese correctly). So a row is APPLIED only with `"ok": true` (the owner listened to it); the rest stay in the file as ideas. Approved today:
ခင်ဗျား -> **ခင်များ** (was ခများ in the table; clip D) and အစ်မ -> အမ (story mode since 2026-12-06; kept so story mode does not change, owner may remove).
`backend/spoken_burmese.py` `spoken(text)` applies the approved rows in code right before EVERY voice engine, exactly once (Nara `render` = videos / Text to
Audio / story, Azure, Cloud, Gemini's own request, GPU voices); subtitles keep the spelling. NOT in the AI prompt (decided 2026-12-12): 0 tokens, ~1 ms a
line, the same every time; in the prompt it would add thousands of tokens per transcription part, slow the answers, be followed unreliably and put spoken
spellings on screen. Matching: longest first; never part of a syllable (တွင် does not hit အတွင်း); optional `"where": "word_end" | "sentence_end"` for short
particles that live inside other words (set on သည်, မည်: sentence_end; များ, တွင်, လျှင်, နှင့်: word_end); `no_change` rows protect a longer word and always
apply (added: နှစ်ပတ်လည်, ခင်များ). `type: sentence` rows are examples checked by `test_spoken_burmese.py` against the WHOLE table (`spoken(t, every_row=True)`).
The file is re-read when it changes (no restart; a broken line is skipped); `SPOKEN_BURMESE=0` turns it off.
**To approve / change a word: make a before / after clip, listen, set `"ok": true`, run `venv/bin/python test_spoken_burmese.py`, deploy the backend.**
**Same spelling, two meanings (owner, 2026-12-14):** ဆက်တိုက် = "continuously", but ဆက်တိုက် ပါတော့တယ် = "continued fighting" (stress on ဆက်).
High quality and Nara both said the fight sense as "continuously". Rows (written WITH the next words, so the meaning is clear) `ဆက်တိုက် ပါတော့တယ်` /
`ဆက်တိုက်ပါတော့တယ်` -> `ဆက်၊ တိုက်...` (Burmese comma = a short pause; clips B / C / D all acceptable, B chosen). ဆက်တိုက် + another verb
(ဆက်တိုက် ထိုးပါတော့တယ်) is "continuously" and is left alone (clip E, correct). Other fight endings (ဆက်တိုက်ကြ / မယ် / ရအောင်) not added yet: listen first.
Clips: `research/spoken_ab/hset_taik/` (not in git). Use the same way for any other word whose meaning depends on the words after it.
**Owner's words (2026-12-16, by instruction, no clip listened to):** ဘီလူး -> ဘလူး, စကိတ် ("skate") -> စက်ကိတ် (said fast). Check rows added.
**Stressed question word (Nara only):** `nara_tts.stress_final` lengthens the sounds of a `NARA_STRESS_WORDS` word (default လား) that ENDS a piece, x
`NARA_STRESS_FACTOR` (1.6, clip D; 1 = off). Nara has no per-word loudness / pitch and "?" makes no sound in its frontend, so length is the only knob. A လား
elsewhere (လားရှိုး) is untouched. Other particles (သလဲ, နည်း) not tried. Clips: `research/spoken_ab/` (not in git).
Clip cache keys stay on the written text: lines voiced BEFORE a change keep their old audio on editor re-renders. Azure / Gemini / GPU voices with the table: not
listened to.

### Moe Moe / Ko Ko removed for now (owner, 2026-12-14, branch `feature/hide-azure-voices`)
- Why: a Free user picked Ko Ko and paid 3 credits a minute without noticing; the owner wants Nara only for now, maybe Azure back later.
- `azure_tts.offered()` = Azure set up AND `AZURE_STANDARD_VOICES=1` (default 0). Off: `standard_voices.voices()` lists only Nara,
  `available()` / `usable()` need Nara, `full_movie_nara()` is true (full movies cast on Nara, `nara_tts.job_uses_nara`), and
  `main.create_job` turns an old "Kore" / "Charon" (old app bundles, presets, stored settings) into the first Nara voice of that gender
  (`standard_voices.nara_for`), so it is charged as Nara (0 on an active Free plan, 2 otherwise).
- Azure itself still works: re-renders of older Azure videos stay on Azure, and Azure is still the High-quality recap's last fallback
  voice (`tts_pool`). Static texts (Top up, FAQ, credit lines) still name Moe Moe / Ko Ko.
- Tests: `test_plans.py` (picker has no Moe Moe / Ko Ko; old Ko Ko -> male Nara, 0 credits), `test_nara_tts.py`; the Azure-rule tests
  (`test_plans`, `test_quality`, `test_user_keys`, `test_long_video`, `test_presets`) set `AZURE_STANDARD_VOICES=1`.
- NOT verified in a browser or on the server yet.

### Nara pronunciation dictionary: Gemini suggests, the owner decides by ear (2026-12-22, branch `feature/pronunciation-dictionary`, NOT deployed)
Why: owner heard many misread words in Nara videos (ပလက်စတစ်ပုံး read "ပလတ်စ တစ်ပုံး" = Nara's rule treats ပုံး as a counter after တစ်; ပန်းကန် should sound ပကန်). Cause = Nara's rule-based Burmese text step (`nara_frontend/g2p_my.py`, 85-word list + mined rules), not the voice model, except 2 "voice problem" words (low tone heard high).
Owner's listening tests (68 real Nara videos): per LINE Gemini 4 / now 3 / same 3 / both wrong 2; per WORD Gemini 6 / now 4 / both fine 18 / both wrong 2. So Gemini is NOT trusted blindly: every suggestion waits for a verdict.
- `backend/pronunciation/nara_reviewed.jsonl` = the owner's verdicts (committed). Seeded into table `pronunciations` (`db.Pronunciation`, made by `create_all`) at start-up; a row already in the table wins (admin decisions stay).
- Verdicts: `pending` (Gemini, never used), `approved` (used by Nara), `rejected` (Gemini wrong: shown to Gemini as "NOT ..."), `either` (no difference), `voice_issue`, `context` (said by meaning: ကျွန်မ "I" = ကျမ vs "slave" = ကျွန် မ; နည်း method vs few). Context words: ONE Gemini request per video picks the sense per line (`pronounce.resolve_senses`, called in `pipeline._voice_nara`, on the VIDEO's key: Free plan = user's key); failure = first sense.
- `nara_tts.render(..., lexicon=None)` uses `pronounce.lexicon_for(text)` = Nara's list + approved words + chosen senses. `PRONOUNCE=0` = Nara's own list only.
- Daily scan (`pronounce.scan_loop`, `PRONOUNCE_SCAN_HOURS` 24, up to 300 new lines of finished Nara videos, OUR key, `PRONOUNCE_MODEL` gemini-3.8-flash first): Gemini proposes readings for words it thinks Nara misreads; only words really in the line, valid sound codes, AUDIBLY different (tone-only, voicing/aspiration-only, weakened အ/မ changes are dropped: the owner hears no difference) become `pending` with a use count. ~5 THB per 10-min video if it ran per video; the scan runs on a sample instead.
- Admin page "Pronunciation" (`admin/src/PronunciationPage.jsx`, API `pronounce_admin.py`, admins only, audit `pronunciation.decide` / `pronunciation.add`): tabs per verdict, ▶ "Nara now" / ▶ "Suggested" (the word inside a short real phrase, Nara voice `PRONOUNCE_VOICE` nara:thazin, rendered on the server CPU one at a time, cached in `data/pronounce_clips`), buttons Suggested right / Nara now right / No difference / Both wrong… / Voice problem, "Back to review", "Scan new videos now", "Add a word" (type the word + how it SOUNDS in Burmese letters, e.g. ပကန် -> up to 4 versions: Nara reading the respelling + Gemini's -> listen -> Use this).
Saved voice clips: a Nara clip's cache name also carries the dictionary readings of the words in that line (`pronounce.clip_tag`), so after approving a word an editor re-render voices the lines containing it again; other lines still come from the cache. Videos already made keep their sound until re-rendered or made again.
Tests: `test_pronounce.py` (56 checks, fake Gemini + fake voice). Clicked locally in Chrome (list, approve). NOT verified: real clips (Nara is not installed on the Mac), the scan against real Gemini on the server, Burmese texts (AI-written), GPU voice (VoxCPM) does NOT use the dictionary.
