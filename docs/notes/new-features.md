<!-- Moved from CLAUDE.md on 2026-12-11. -->
# Text to Audio, voice clone, story recap, thumbnails, live game

### Text to Audio + Tools page redesign (owner, 2026-12-07, BUILT)
- **Text to Audio** (Tools -> "Text to Audio", `frontend/src/TextToAudio.jsx`, backend `backend/text_audio.py`, table `text_audios` = `db.TextAudio`, made by
  `create_all`): text pasted or read from a .txt / .md / .srt / .docx file (`POST /api/text-audio/read`, 2 MB, nothing stored; NO PDF: no PDF library on the
  server), up to `TEXT_AUDIO_MAX_CHARS` 110,000 characters (~120 min of voice; was 12,000 until 2026-12-13; on the server ~25-30 min to voice 120 min when no other Nara work runs, 40-60 min while Nara videos run, and those videos run about half speed meanwhile; joined audio ~1.4 GB RAM), read aloud by one of the 4 Nara voices (speed 0.8-1.4x). Text is cut into sentences / caption-sized
  chunks (<= ~130 chars: at ၊, spaces, then Burmese syllable starts), each voiced by Nara (6 at once, the Nara semaphore still limits CPU), joined with
  0.35 s pauses (0.8 s between paragraphs). Result: **Audio** = MP3 (+ looped background music from the Sound library if chosen) + .srt; **Story video** =
  9:16 / 16:9 / 1:1, ffmpeg animated `gradients` background in Recat colours (drawn at 1/4 size), two drifting glows, the bobbing cat
  (`backend/story_assets/recat.png`), optional gold title, the sentences as big subtitles in the middle (Pillow `render_caption` PNGs played through ONE concat
  demuxer input), voice + music. Credits per minute of voice, estimated from the text at the start (characters / voice speed), taken like a thumbnail:
  admin Credit prices `text_audio` (default 1) / `free_text_audio` (0); nothing made = credits back; one request per user at a time; counts in the daily /
  monthly totals (`used_seconds_*`). Files are normal outputs (.mp3 added to `RESULT_EXTENSIONS`, served as audio/mpeg), deleted with the account.
  Measured on the M2: a 20 s story voiced in 3 s, its video in 6 s. NOT measured on the server; Burmese texts AI-written. Test: `test_text_audio.py`.
- **Tools page** (`PresetsPage.jsx`): a "Studio Tools" home (owner's mockup) = swipeable banner (3 slides, auto every 6 s) + a 2-column grid of tool cards
  (Text to Audio NEW, Thumbnails, Presets, Voice Clone, Sound Library, TikTok Live coming soon); a card opens that tool with a "← Studio Tools" back button.
  The art in `frontend/public/tools/*.webp` was cut from the owner's mockup (Text to Audio / TikTok Live icons are SVG). The old sticky header with jump
  chips is gone (it left a gap under the phone top bar).
- "Render on my device (faster)" lost its "beta"; Story recap lost its Beta tag.

### Text to Audio v2: PDF, tones, free audio, story video drawn on the phone; banners on Studio Tools (owner, 2026-12-08)
- **PDF**: `.pdf` files are read with `pypdf` (new requirement, pure Python, <= 15 MB, first 300 pages); a scanned picture PDF answers "no text we can
  read, paste the text". **Tones** (`text_audio.TONES`): standard, storytelling, drama, horror, comedy = ffmpeg effects on the Nara voice (pace, pitch,
  echo; Nara itself has no emotions), cue times scaled, real length read back. NOT listened to by ear yet.
- **Audio is free** (`credit_rate(plan, kind)` = 0 for audio); the **story video costs** admin Credit prices `text_audio` / `free_text_audio`.
- **Story video is drawn on the user's device** (`render=device`, default; `render=server` keeps the old ffmpeg path for tests): the server makes
  only `tta_<id>_sound.m4a` (voice + music, AAC) + `data.cues` + `data.look`; `frontend/src/storyRender.js` draws background + title + subtitles
  (Mediabunny, H.264 + the server's AAC packets copied) and the user saves it (Photos in the app). The same drawing code runs the live preview in
  `TextToAudio.jsx` (`StoryPreview`). Look = `{bg, color, size 0.6-1.8, y (middle of the subtitle, 0.05-0.95, dragged up / down on the preview), box, font}` (old `pos` still drawn). Backgrounds: code animations
  (`ANIMATIONS`: recat, stars, aurora, waves, bubbles, fog) or loop videos `backend/story_loops/<id>.mp4` (+ .jpg poster; NOT in git, copied with
  the backend) made from `docs/*loop*.mp4` by `python prepare_loops.py` (720p, no sound, key frame every second); names in `text_audio.LOOP_NAMES`;
  served open at `/api/story-loops/<name>` (safe names only). The video exists only on the phone (not kept on the server; re-draw from the result card).
  Checked in headless Chrome (M2): 6 s story = 0.6-2.2 s, recat / stars 16:9 / full-moon loop all correct. NOT tried on a real phone.
- **Banners**: `posts.placement` = create | tools | both (auto-migrated, old posts = create); admin Posts form "Where users see it"; `GET /api/posts?place=`;
  the Studio Tools banner shows our 3 slides then the admin's tools posts (ads / offers).
- Tool card pictures have their fade baked into the image (no CSS mask, no cut-off edges) and are drawn 1.4x in the grid (`ToolArt big`); Profile Telegram button reads "Telegram".
Test: `test_text_audio.py` (PDF, free audio, device story video, look, tones, loop file names), `test_posts.py`.

### Voice clone: the user's own voice narrates a recap (2026-12-06, DEPLOYED to the website + backend the same day; phone app needs the OTA bundle)
Tools -> Voice Clone (`frontend/src/VoiceClonePanel.jsx`, replaces the coming-soon card): the user records in the app (MediaRecorder) or uploads
6-15 s of their voice reading a shown Burmese sentence (`voice_clones.READ_TEXT`, AI-written), names it, picks female / male and MUST tick
"this is my own voice, or I have the speaker's permission; I will not use it to pretend to be someone else" (`consent_at` + IP stored).
Backend `backend/voice_clones.py`, table `voice_clones` (`db.VoiceClone`, made by `create_all`): clip kept as 24 kHz mono WAV in
`DATA_DIR/voice_clones/` (private, in the nightly backup), max 3 per user (`VOICE_CLONE_MAX`), voice string `clone:<random uid>`. After saving,
one sample line is voiced on the GPU in a thread (status pending -> ready | failed; only ready voices can be used). **No new endpoint image:** the
VoxCPM2 worker already takes `{"wav_b64", "text"}` as a voice and caches its encoding; `voxcpm_tts.endpoint_voice` sends the clip once per job
(lines without their own voice id). Use: Create page -> High quality -> Recap -> "My voices" (`App.jsx`); recap mode only (400 otherwise),
charged at the GPU (Natural) rate, plan rules of the GPU voices (trial logins refused). **Never another voice:** GPU off at upload = 503, GPU
failing during the video or an edit = the video fails (`pipeline._plan_gemini_fallback_or_fail`), whatever the plan. Edits / line previews keep the
own voice. Delete refused while a queued / running video uses it; account delete removes the recordings. Phone app: microphone permission added
(`NSMicrophoneUsageDescription`, Android `RECORD_AUDIO` / `MODIFY_AUDIO_SETTINGS`): **recording in the app needs a new native build**; on older
builds the user can upload a recording. Tests: `test_voice_clone.py` (36 checks, fake RunPod), `src/voiceClone.test.jsx`.
NOT verified: a real VoxCPM2 clone of a real voice by ear (the research clone tests used 4 s Gemini clips, mode A), the right clip length
(6-15 s guessed), recording in Safari / the iOS and Android web views, Burmese texts (AI-written). Open: Google / store policy on voice cloning
(consent tick only, no voice verification), whether the reference text must match the speech (mode A ignores it), admin view of clones.

### Story Recap mode, phase 1: command-line prototype (2026-12-06, branch `feature/story-recap`, NOT merged / deployed)
A raw drama / film clip (characters talking, no narrator) -> an edited Burmese NARRATED recap. Recap / Full modes, `main.py`, the apps
are unchanged. `cd backend && python story_cli.py clip.mp4 --minutes 3 --voice-quality standard --voice su --out ../story_out/`
(`--dry-run` = fake Gemini + fake voice, no network; `--redo <step>` redoes that step and every later one; `--names names.json` maps
character ids from analysis.json to names; `--soft-tone`; `--resolution 720|1080`). Everything a run writes (clips, a throw-away database
for the voice-model counters) stays in `<out>/_work` (the CLI points DATA_DIR / OUTPUT_DIR / UPLOAD_DIR there before importing the app).
`backend/story_recap.py`, one JSON per step in the output folder, finished steps are kept on a re-run:
prepare (probe, `MAX_VIDEO_MINUTES`, scene cuts, 480p / 12 fps proxy with mono audio) -> watch (`analysis.json`: the proxy uploaded with the
Files API and sent as VIDEO, 1 fps, `MEDIA_RESOLUTION_LOW`, JSON schema, `gemini_dub._safety_settings`, times asked as MM:SS, clamped +
snapped to cuts; clips over ~5 min (`STORY_PART_SECONDS`) are cut into parts that share one character list) -> plan (`plan.json`: beats
hook / setup / escalation / twist / ending, one 2-8 s source range each, `normalize_beats` forces time order, no overlap, inside the clip)
-> script (`script.json` + `script.md`: Burmese line + English gloss per beat; style note `DEFAULT_STYLE`, override `STORY_STYLE_NOTE`)
-> check (`check.json`: a second request lists unsupported claims, those lines are rewritten, max 2 rounds, what is still doubtful is kept)
-> voice (`pipeline.voice_many` + `tts_pool.Chooser`, clip cache) -> fit (voice / tempo vs the beat's range, > 20 % off = `fit_text.rewrite_many`
with the evidence as `source`, only those re-voiced) -> edit (`plan_story_timeline`: the voice sets the length; trim / extend the range
into unused footage (never into a neighbour), then picture speed 0.85-1.20, then freeze <= 1 s, then a faster voice for that line (up to
`MAX_SPEEDUP_CAP`); the narration is NEVER cut: if nothing else fits the frame is held longer with a warning) -> render
(`recap_engine.render`, server path, source subtitles detected + blurred, original sound off, `--soft-tone` optional, `recap.mp4`, `recap.srt`,
`summary.json` with run time, step times, requests, token usage, cost from `usage.py`, characters per second vs the ~22 of the reference recap).
Voice tempo `STORY_VOICE_TEMPO` 1.5 (capped by `MAX_SPEEDUP_CAP`), gap after each line `STORY_LINE_GAP` 0.25 s.
**Owner's rules (2026-12-06):** story mode is voiced ONLY with the 4 Nara voices (our CPU, no voice cost; no Azure, no Gemini voice; `--voice`
Hla Hla / Nwe Nwe / Zayar / Kaung, su = Hla Hla; the CLI finds the models in `backend/data/models` or `research/models` unless `NARA_MODEL_DIR`
is set), on our Gemini key, cheap settings: video watched at 0.5 frames a second (`STORY_WATCH_FPS`), one fix round after the fact check
(`STORY_CHECK_ROUNDS`). `voice_bakeoff.py` is Nara only (free).
**First real run (2026-12-06, `samples/fullmovie.mp4`, 2:49, target 1.5 min, Hla Hla):** 80 s on the M2, 4 Flash-Lite requests, **0.25 THB**.
Story understood correctly; spoken style good; 21.4 chars/s of speech (reference ~22); gaps 0.25 s. Problems: only 7 coarse scenes (one 59 s)
and the planner returned 5 beats instead of 15 (21.6 s video instead of ~90 s); the script SPOKE internal ids ("C5", "C1"), the fact check
missed it. Fixed after it (not yet re-run): the watch prompt asks for 3-12 s moments (~1 per 6 s), the plan prompt for an exact beat
count (asked again once when < 60 % come back), `id_leaks` turns a spoken C<n> into a fact-check issue, the style note forbids ids.
Nara bake-off (free): Hla Hla 14.7, Nwe Nwe 14.3, Zayar 17.3, Kaung 14.6 chars/s at 1.0x (x1.5 = 21-26).
**Second real run (same clip, Zayar, from the watch step):** 135 s, 7 Flash-Lite requests (25k tokens in, 6.9k out), **0.58 THB**; 28 scenes,
15 beats, 59 s video (target 90), 25.5 chars/s of speech, no slow-down / freeze needed, gaps 0.25 s. Script followed the story correctly;
Gemini again wrote C1-C5 in 9 lines, all caught by `id_leaks` and fixed. Weak spots: the fixes replaced ids by vague words ("the woman",
"another woman") in the second half (needs a Burmese label per character); one English word ("etiquette") in a line; lines are shorter
than the target (more beats, or longer lines, needed for 90 s); captions are still 2 lines on a 720x1280 picture (phrases should fit ONE
line); the source's own channel logo / watermark stays (watermark blur off); the LLM fact check itself flagged nothing.
**Fixed after the second run (offline, 87 checks):** (1) every character gets ONE Burmese label: the watch step asks `label_my`, the script
step returns a `cast` (id -> label; `--names` wins, then the script's cast, then label_my) and must use it every time; a spoken C<n> is
replaced by its label without a request (`replace_ids`), an unknown one is still a fact-check issue; (2) beats = target / `STORY_BEAT_SECONDS`
(4 s, was 6) and each line's `target_chars` uses the chosen Nara voice's measured speed x tempo (`NARA_CPS`; Zayar 17.3 x 1.5 = 26 / s; was
a flat 14), so lines fill their footage; (3) story captions are cut to fit ONE line, measured with the render's font and size
(`recap_engine.phrase_fit`, `split_phrases(fits=)`); `render.json` reports `captions_one_line`; (4) Burmese only: style rule + `latin_words`
flags English words for the fix round.
**Third real run (same clip, Zayar, from the watch step, 2026-12-06):** 152 s, 5 Flash-Lite requests, **0.63 THB**; 28 scenes, 22 beats,
**96.6 s video (target 90)**, 24.5 chars/s, gaps 0.25 s, no slow-down / freeze, 92 captions all on ONE line (longest 1.6 s), the 5 characters
kept one Burmese label each (ညီမလေး, အစ်မဖြစ်သူ, သူဌေးသား, လက်ထောက်, မွေးစားညီမ), no ids, no English, fact check clean. Still weak: Gemini
still writes ~70 characters where ~130 were asked, so the fit step lengthened 20 of 22 lines (some padding / repetition, e.g. two lines in a
row about the heir watching); the opening line has no hook (no reason-to-keep-watching); the offer differs between runs (run 2: 20 million
for six months of etiquette lessons, run 3: money and business help: which is right is NOT checked; Flash-Lite at 0.5 frames a second);
the source's channel logo / watermark stays.
**Hook + cheaper fit (2026-12-06, 91 offline checks):** the script request also returns `hook` (one teaser sentence written after reading the
whole story, facts from the notes only), said before the first line; a style rule says every line adds something new; beats = one per 3 s
(`STORY_BEAT_SECONDS`, Gemini writes ~3 s lines anyway) and the fit step only SHORTENS a line the edit cannot hold (`fit_room`: free footage
to the neighbours at 0.85x + 1 s freeze); short lines are fine (the edit trims their footage), so no padding and usually no fit request;
detected text watermarks are blurred (`watermark_rects` from the same detection, no cost).
**Fourth real run (from the plan step, scene notes kept):** 94 s, 5 Flash-Lite requests, **0.40 THB** (run 3: 0.63), 94.6 s video, 30 lines,
no fit request, all captions one line. Hook: "is their arrival at this mansion fate, or a trick?". The fact check caught two invented lines
(the son falling in love, winning his heart) and they were rewritten. Still weak: the last 4 lines all say the son watches her (the clip's
ending is thin for 30 beats), the source's logo / "SAIMYANMAR" tag were not detected as watermarks (0 blurred: an image logo and a tiny tag).
**Introductions + spoken အစ်မ (owner, 2026-12-06, 96 offline checks):** style rule: introduce people by label / group word (ညီအစ်မနှစ်ယောက်)
before any pronoun, then mix pronouns and labels; `intro_issues` (no request) flags a first line that says သူတို့ / သူမ before any label and
the 3rd line in a row starting with the same word (fixed in the check's rewrite round). The VOICE says အစ်မ as အမ (`SPOKEN`, story mode only,
captions keep the spelling; Nara read it letter by letter). Same fix would help recap / full Nara videos: not applied there (phase rule).
**Hook as its own line + beats capped by scenes (2026-12-06, 97 offline checks):** the hook is fact-checked and fixed as a separate line
(`HOOK_BEAT`) and joined to line 1 only after the check (a fix of line 1 no longer rewrites the hook); beats <= the clip's non-skip scenes and
the plan prompt forbids beats with the same point. Fifth real run (from the plan step): 0.42 THB, 5 requests, 101 s, 27 lines; hook
"what love story hides behind the secrets of this mansion?"; people introduced first (ညီမလေးနဲ့ အစ်မဖြစ်သူ, then ညီအစ်မနှစ်ယောက်, then
သူတို့). STILL WEAK: the last 5 lines are all the son watching her cook (the cap did nothing: 28 scenes vs 28-30 beats; the clip's last ~25 s
are that one moment) and 101 s > 90 s target; idea: cap beats per scene by its length, or let the last beat run long instead. Text model = `gemini_dub.MODEL`
(Flash-Lite first) or `STORY_MODEL`; the planning / script quality of Flash-Lite on video is UNKNOWN.
**recap_engine changes (default off / no effect on other modes):** `EffectOptions.caption_phrases` + `split_phrases` = short captions,
one phrase (~1-2.5 s) at a time, broken at ။ ၊, spaces, else only where a Burmese syllable starts (story mode only); the background track
now follows a picture played FASTER than 1x too (`atempo` for any speed != 1; before only < 1, and other modes never go above 1).
`backend/voice_bakeoff.py`: one original ~20 s Burmese paragraph in Azure Nilar / Thiha, 4 Gemini narrator voices (plain + a lively
director's-notes direction), free Nara voices, each at tempo 1.0 / 1.4 / 1.7 (ffmpeg), `bakeoff.md` table of characters per second, read-aloud
check by length (+ `--listen`: Gemini writes down what it hears); `--list-voices` = Google's extended library (`client.voices.list`, v1beta).
Docs (2026-12, aistudio.google.com/docs): Burmese is supported by `gemini-3.8-flash-tts` only (not the lite TTS); style directions belong in
`speech_metadata.style` of the newer Interactions API (we keep the director's-notes text layout, measured not to be read aloud).
Tests: `test_story_recap.py` (offline, 79 checks: time parsing / clamping / snapping, beats ordered + non-overlapping + 2-8 s, timeline lengths,
speed / freeze limits, whole voice always played, dead air < 0.4 s, phrase captions at syllable boundaries, a real render with a 1.2x scene
(picture + background sound in sync, dropped footage not shown), dry run + resume + redo). Existing editor / modes / fit / retime / caption /
many-scenes / layer / blur tests pass. NOT done: any real Gemini run (needs the owner's OK), listening, phase 2 (API mode, review screen,
editor, billing, > 10 min, several clips, device render, teaser, keeping original dialogue).

### Story Recap in the app (2026-12-06, branch `feature/story-recap-app`, NOT merged / deployed)
Step 3 has a third mode card **"Story recap"** (Beta) next to Recap / Full movie: `mode=story` + `story_minutes` (1 / 2 / 3 / 5, server clamps 1-5).
Server rules (`main.create_job`): voice-over + subtitles only, Standard quality, a Nara voice only (any other pick becomes the Nara voice of the same
gender), drawn by the server (no device render), never a Long video part, 503 when the server has no Nara voices. Charged like a Nara video
(source length x the Nara rate; Free plan on its own key = 0). `pipeline._run_story` runs `story_recap.StoryRun` (the prototype) in
`OUTPUT_DIR/story_<job>` with `job_id` + `on_step`: progress / stage per step (`STORY_STEPS`), Cancel and the time limit work, tokens are
counted on the job (StoryRun no longer replaces `pipeline.check_cancelled` or starts its own usage record when it runs in a job). Result =
video + .srt + `result.story.lines`, NO editor project (re-render refused), work folder removed. The UI hides the output choice, voice quality,
non-Nara voices, background music / soft tone, the timing options and "Render on my device" for this mode. Presets / previous settings accept
`filmMode: story`. Tests: `test_story_app.py` (fake Gemini + voice), `test_story_recap.py`. Real local run through the app's job path
(samples/fullmovie.mp4, Zayar, 1 min): 110 s, 70 s recap, 17 lines, 6 Gemini requests, one-line captions, source subtitle blurred.
NOT verified: a phone, Burmese texts (AI-written), the live server's speed, background music under a story recap (not offered yet).

### Recat Live: "Kick or Fall" TikTok LIVE gift game prototype (2026-12-06, merged into main; a local prototype, nothing to deploy)
Separate folder `live-game/` (Vite + plain JS + Phaser 4.2.1 pinned + Vitest; nothing in backend / frontend / admin / website). Driven only by an
HTML test panel; no TikTok connection, accounts or payments yet. A viewer may switch team at any time (owner; energy already given stays). Rules are pure JS in `live-game/src/logic/game.js` (to move to a Node server
later), Phaser only renders. Run: `cd live-game && npm install && npm run dev -- --host` (port 5180). Details: `live-game/README.md`; the original
brief: `live-game/PROMPT.md`; art from `live-game/art/make_art.py` (effect art added: shield, sparkle, heart, impact, rose / doughnut / crown icons).
Checked: 15 rule tests, a full round in headless Chrome (idle, charge, shield break, kick, fall, winner, get ready, round 2), stress 200 events
in 5 s (energy books balance, no errors), phone-width layout. NOT checked: a real phone on Wi-Fi, sound by ear, Burmese wording by a native reader.

### Thumbnail Maker (owner, 2026-12-04; deployed, NOT yet tried with real Gemini images)
Presets page -> "Thumbnail Maker" (`frontend/src/ThumbnailMaker.jsx`, replaces the coming-soon card; samples stay below as "the style we aim for"):
video up to 30 min (`THUMB_MAX_SECONDS`; files over 200 MB are shrunk on the device by `prepareUpload.js`), caption (empty = none), "write a Burmese
title for me" switch, "Make 3 thumbnails · uses N credits". Backend `backend/thumbnails.py` (router `/api/thumbnails`, table `thumbnails` = `db.Thumbnail`,
made by `create_all`), its own thread pool (`THUMB_WORKERS` 3), one request per user at a time (429):
1. our server picks `THUMB_CANDIDATES` (16) frames, the sharpest of 3 per window (OpenCV Laplacian), skipping the first / last 3%;
2. Gemini (`text_models.generate`: Flash-Lite first, backups) gets those small frames + the AUDIO only (mono 24 kbit/s, not the video) -> story,
   `title_my`, 3 poster ideas naming candidate frames;
3. drawing WITHOUT text: our RunPod GPU first when `THUMB_GPU_ENDPOINT_ID` + `RUNPOD_API_KEY` are set (endpoint **image-generator** `lqpq5caohb4aov`,
   FLUX.2 [klein] 4B, worker `gpu/thumbs/` built by RunPod from GitHub `main`, Dockerfile `gpu/thumbs/Dockerfile`; RTX 4090, 0 active / max 1 worker,
   idle 60 s; LIVE since 2026-12-04: warm poster 768x1344 in 28 s, first cold start ~5-6 min; `runsync` returns after ~90 s, so `_gpu_draw` polls
   `/status` up to `THUMB_GPU_TIMEOUT` 480 s and cancels after; `wake_gpu()` sends a warmup job when a request starts; a push to `main` may rebuild
   this endpoint), else / on GPU failure `THUMB_IMAGE_MODELS` = gemini-3-pro-image (2K) -> gemini-3.1-flash-image (1K) -> gemini-3.1-flash-lite-image (1K),
   `THUMB_IMAGE_TRIES` (3) each on busy answers; style references = `backend/thumb_style/*.jpg` (copies of 3 samples); full-size frames of the chosen moments
   as the people references;
4. our server writes the title (typed caption, else Gemini's when the switch is on) in gold + outline + glow with Noto Sans Myanmar Bold (`add_title`).
Credits: admin Settings -> "Thumbnail Maker" `thumbnail_credits` (default 25; env `THUMBNAIL_CREDITS`), taken like a video (allowance first, then bought
credits; counted in `used_seconds_today / _month`); a request that makes NO picture gives the credits back (`_refund`); a restart fails + refunds running ones
(`cleanup_orphans`). Tokens are kept per request in `data.usage` (image models priced in `usage.DEFAULT_PRICES`, "out" = image output) but NOT shown on the
admin Real cost card yet. Results are normal output files (signed links, kept like videos). Measured cost: none yet (the 2026-12-03 tests hit Google's
"high demand" for hours); estimate ~15 THB a request with Nano Banana Pro. Test: `test_thumbnails.py` (fakes for Gemini). Research script: `thumb_test.py`.
**Prompt + faces (2026-12-04, owner: "style is how I want, faces differ from my movie"):** optional "Describe your poster" box (`prompt` form field,
<= 300 chars, `data.prompt`) goes to the Gemini plan (every concept follows it; may be Burmese) and to the drawing prompt. The plan also returns
`faces` = Gemini boxes (0-1000) of 1-3 main faces per concept; `_face_crop` cuts them from full-size frames (x1.6 margin, >= 512 px). The GPU gets the
face crops FIRST + only `THUMB_GPU_STYLE_REFS` (1) style sample, with `GPU_PROMPT` ("exactly the people in the first N references... the last image is
only colour / layout"); `raw_prompt` tells the worker to use it as is. Gemini drawing also gets the face crops first. NOT yet judged by eye.
**Real-face posters (2026-12-04, owner: "the faces must be the same as in the movie"):** FLUX (and Nano Banana) redraw faces as other
people even with good face references (tested), and Gemini's face boxes were off (it measures pixels badly). Now (`THUMB_REAL_FACES`, on): Gemini
picks the moments and roughly who; OpenCV **YuNet** (`backend/face_model/face_detection_yunet_2023mar.onnx`, MIT, 230 KB, `thumbnails.detect_faces`)
finds the exact faces on full-size frames; `thumbnails.cast_for_poster` takes the biggest chosen face for the top and up to 2 other shots (faces of
one frame grouped, near-identical shots skipped); `poster.py` cuts the people out with **MODNet** (`face_model/modnet.onnx`, Apache-2.0, 25 MB, CPU,
~0.3 s), ends each cut above the frame's own subtitle and paints small text (channel watermarks) away except on faces (OCR = the subtitle detector),
grades, feathers the edges, and lays them over a background drawn WITHOUT people (`BG_PROMPT`, plan field `setting`; GPU first, else a Gemini image
model) in the samples' layout: big face on top, people in the middle with warm / blue rim glow, dark bottom for the title. No face found = the old
drawn poster. The Burmese title is checked (`is_burmese`): Gemini returned Khmer / Thai titles twice in tests, so a wrong one is asked again
(`burmese_title`). Measured on the server (30 s Thai clip): ~35-45 s per poster with a warm GPU. Known: a source logo badge can still come along;
the same actor can appear in the top face and the middle; a hard top edge when the face touches the frame top.
**2026-12-04 (later): no movie subtitle on a poster.** A cut-out still showing burned-in subtitle text (wide text line, found by text DETECTION
only: the reader skipped Burmese lines it could not read) is thrown away and the next frame is tried (`poster.prepare` returns None; `cast_for_poster`
reads up to 12 frames per poster); subtitles are never blurred or kept. Progress percent per request (`data.progress`: frames 15, story 20-40, each
poster +20; the app creeps between steps), finished requests listed in Profile -> My Thumbnails (`MyThumbnails.jsx`, last 40). **Price lowered 25 -> 10
credits** (measured 0.6-0.74 THB per 3 posters on the GPU, ~2 THB with cold starts; 10 credits = 12.5-20 THB = ~85-95% margin; a Gemini-only fallback
costs more, ~4 THB). **GPU only (owner, 2026-12-04): Gemini does NOT draw** (`THUMB_GEMINI_DRAW=1` turns it back on): GPU switched off = 503 at upload,
GPU failing = the request fails with "Thumbnails are not available at the moment. Please try again later." and the credits come back. Profile texts shortened, credits-per-minute line removed.
Open: tune the layout on more clips (action, many characters, landscape sources), GPU cost per poster, admin cost view, history beyond the latest request, Burmese texts AI-written.
