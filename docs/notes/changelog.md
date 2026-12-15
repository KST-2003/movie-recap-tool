<!-- Moved from CLAUDE.md on 2026-12-11. -->
# Dated changelog

## 8. Changelog

- 2026-12-15: DEPLOYED merge 793696e (feature/speed-quality): backend config, gemini_dub, main, pipeline, recap_engine, subtitle_detect, subtitle_text (new), text_models; user app main-BI0E-F_c.js; admin not rebuilt (unchanged); backups /opt/movie-recap/web-backup-20261215-1455 and /opt/movie-recap/backend-backup-20261215-1455. No OTA bundle published (phone apps get the new web code only after an OTA publish). NOT verified yet: the subtitle-text timing and the Burmese blur on a real live video.
- 2026-12-15: branch feature/speed-quality (deployed the same day, see above): on-screen Chinese / English subtitles are read per transcription part and given to Gemini as a reference (wait for the band capped at 20 s; clip A: 4.7% -> ~1.9% differences from the subtitles, transcription ~15 -> ~22 s on a Mac; server time not measured); recap voice speed-up cap 1.6x -> 1.4x; a voice is never slowed below 1x in recap (Nara lines voiced shorter than planned keep 1x, the picture is fitted instead, up to 1.25x faster; the editor's 0.8x / 0.9x line speeds are gone in recap). Tests `test_subtitle_text.py`, `test_no_voice_slowdown.py`.
- 2026-12-15: branch feature/speed-quality (deployed the same day, see above): Burmese burned-in subtitles now found for the blur (unreadable boxes shaped like a subtitle line are kept; 4 sample videos also get a real channel logo blurred that was missed), detection 10-30% faster on a Mac; transcription: a part gives up a busy model as soon as another part did (if another model is free), and Cancel / the time limit stop a running transcription within seconds. Tests `test_burmese_subtitle_detect.py`, `test_transcribe_guard.py`.
- 2026-12-15: speed / quality research round 1 (`docs/speed_quality_plan.md`, branch `research/speed-quality-plan`, scripts in `bench/`): live 30-day stage times (render median 190 s = biggest), OCR of burned-in Chinese subtitles 0.7% vs Gemini 5.5% character differences, YouTube auto-captions 2.4 s for 35 min, Burmese burned-in subtitles not detected for blur; thumbnails dropped from the plan (owner); render test on the live server (scratch process): 10-min render 793 / 556 / 352 s with 1 / 2 / 3 workers; the live server already has RENDER_WORKERS=3 since 2026-12-07, so nothing was changed there; a cap of 2 renders at once was asked for but already exists in effect (a 3rd render goes to the GPU worker, RENDER_GPU_BUSY=2) and the 8 live server renders since 12-07 ran alone, so no code change; x264 preset test on the live server (scratch process): superfast 410 s vs veryfast 493 s for the 10-min job but files 139.5 vs 74.1 MB (SSIM 0.991), so veryfast stays. Nothing changed in the app.
- 2026-12-14: Moe Moe / Ko Ko (Azure Nilar / Thiha) removed from Standard for now (`AZURE_STANDARD_VOICES=1` brings them back); old picks become Nara, full movies use Nara.
- 2026-12-12: owner's written -> spoken Burmese table (`spoken_burmese.py`): only rows the owner listened to apply (ခင်ဗျား -> ခင်များ, အစ်မ -> အမ), in code before every voice, not in the AI prompt; Nara says a final လား 1.6x longer.
- 2026-12-12: admin Video details split into two views (Video details | See result); fixed the upload / result players going black every 8 s (rebuilt on each refresh).
- 2026-12-12: admin Video details shows the user's upload and our result side by side, and the settings on the user's own (locked) screens with their real video in the preview (`test_admin_job_files.py`).
- 2026-12-12: Android progress notification = a simple card inside the system frame (no own background / cat: Samsung showed two cats); Android 1.1.4 (7).
- 2026-12-11: subtitle detection runs alongside transcription (was before it; ~30 s on a 99 s video), joined just before the render (`pipeline.py`, `test_detect_parallel.py`); a fit round with <= 3 lines is skipped in round 1 too (`FIT_LAST_ROUND_MIN`; a 99 s video spent 27 s rewriting one line).
- 2026-12-11: gemini-3.6-flash added as the 4th model for users' own Gemini keys (free tier, already in our paid backup chain).
- 2026-12-11: Gemini key test tries all own-key models (a busy first model no longer refuses a working key), retries 3.5 Flash-Lite without "thinking off", own message for "limit: 0".
- 2026-12-08: Text to Audio reads PDF, voice tones, audio free, story video drawn on the phone (colours / size / place in a live preview, code animations + loop video backgrounds); admin banners for the Studio Tools page; Telegram label; tool pictures no longer cut off.
- 2026-12-08: back swipe: Android back gesture and an iPhone left-edge swipe (app only, JS, OTA) go back inside a page first (an open Studio Tools tool -> the grid, preset editor closes; `backStack.js useBack`), then to Create / the previous step.

- 2026-12-08: live progress fixes (stuck / false failed card, Android card like iPhone with stage icons, short video names, one Library row per server-finished device video, shrink progress, device render off by default in the phone app); Android 1.1.3 (6), iOS build 6.

- 2026-12-08 (branch `feature/android-foreground-push`): Android now shows announcement pushes while the app is open (`live/RecatForegroundNotifier.java`, called by `RecatMessagingService`; iPhone already did via `presentationOptions`). Native code: needs a new APK / Play release (not OTA).
- 2026-12-07: the Free plan is SHOWN as "Standard" (Profile plan badge + plan cards, account box); the plan id stays `free` everywhere else.
- 2026-12-07: Myanmar / UK flags beside the words in every language switch (user app, admin, website; drawn SVG `Flag.jsx`, one copy per app).
- 2026-12-07: Sign in with Apple on the website (shown once APPLE_SERVICES_ID is set on the server).
- 2026-12-07: Text to Audio (Nara reads text -> MP3 or story video), Tools page redesign, Apple sign-in on from build 5, beta tags removed.
- 2026-12-07: Sign in with Apple (iPhone app, off until APPLE_SIGNIN=1), Telegram "Contact admin" button (link in admin Settings), Dynamic Island ring no longer clipped.
- 2026-12-07: live progress on Android (ongoing / Android 16 Live Update notification moved by Firebase), plus cards for Pro Long videos (one for the whole film) and editor re-renders on both phones; branch feature/live-progress-android.
- 2026-12-06: iPhone Live Activity (lock screen + Dynamic Island card in the Recat look, moved by the app and by server APNs pushes while closed); branch feature/live-activities, needs iOS build 4 + APNS_* on the server.
- 2026-12-06: **push notifications work on a real iPhone** (TestFlight build 3 + OTA `ota-202612061352`). Two causes found: (1) `push.js` returned the Capacitor plugin object from an async function, so `await` called a native `then` that never answers (hung at "load", no permission dialog on any phone); NEVER return / await a Capacitor plugin object itself (return the module, or destructure). (2) Firebase had the APNs key only in the Development slot: TestFlight / App Store builds use PRODUCTION APNs, so FCM answered 401 "Invalid APNs credential"; the same key (`G9N3B7VML2`, team `3TULJRMNLT`, Sandbox & Production) is now uploaded in both slots. Profile has a Notifications card (status, Turn on button, shows the failing step). Android push not yet tried.
- 2026-12-06: admin Jobs page has a username search box and kind chips (Recap, Full movie, Story recap, Subtitles only, Edits, Thumbnails; `GET /api/admin/jobs?q=&kind=`); a Thumbnails row opens the pictures, caption, error and log.
- 2026-12-06: admin user **Details** page (`GET /api/admin/users/{id}/detail`, `admin/src/UserDetail.jsx`: credits, videos by kind / voice / result, minutes made, thumbnails, Long videos, voice clones, top-ups paid, API cost for the superadmin, 30-day chart, hour-of-day + weekday charts in Myanmar time, latest videos, devices, admin changes). Second switch **Pause uploads only** (settings `upload_pause`, superadmin): the app stays open, the Create page shows an Under Maintenance notice and Generate is off; new videos (parts of a Long video already started may finish), links, thumbnails, voice clones and Long video starts answer 503 "Under maintenance. Please try again later."; editor re-renders keep working. The old switch (full maintenance page) is unchanged. Test: `test_user_detail.py`.
- 2026-12-06: "My videos" renamed **Library** (menu "My library", tab "Library", Burmese ဖန်တီးမှုများ); it has tabs Videos (incl. Long videos) | Thumbnails. My Thumbnails moved out of Profile; Tools' "saved" link opens Library > Thumbnails.
- 2026-12-06: Story Recap as a third mode in step 3 (branch feature/story-recap-app): Gemini watches the clip and narrates it with a Nara voice; server render, no editor.
- 2026-12-06: every visible checkbox is 20 px and never shrinks (`index.css` in both apps); Voice Clone row puts its buttons on their own line on phones.
- 2026-12-06: "Done" under a finished video = back to step 1 with every setting reset (`App.resetSettings`: keep it in step with the form's starting values); "Make another video" keeps the settings; Profile plan cards list Thumbnails (Plus, Pro) and Voice clone (Pro; the server still lets every non-trial plan use it).
- 2026-12-06: Free-plan notices shortened, no price shown anywhere in the apps or FAQ (prices are announced on the owner's channel); notice button "Add API key" (Api Key ထည့်ရန်) opens Profile; the Gemini key box is shown but disabled until the admin activates the Free plan.
- 2026-12-06: Android release build now uses R8 (`minifyEnabled` + `shrinkResources` in `frontend/android/app/build.gradle`, keep rules in `app/proguard-rules.pro` for the app, updater / uploader / social login, Firebase push, AdMob and Media), because Play Console warned "DEX code optimisation is below our threshold" (obfuscation 1%). `versionCode` 4, `versionName` 1.1.1. Built and signed (APK + AAB, upload key), classes confirmed renamed in `mapping.txt`; NOT yet run on a phone: release-only crashes from missing keep rules are the risk (check login, Google sign-in, push, downloads to Photos, background upload, ads). Upload `app/build/outputs/mapping/release/mapping.txt` with every release (Play Console, release -> Deobfuscation files) or crash reports are unreadable. Google sign-in Android clients (package `co.bronicon.recat`) exist for the Play App Signing key and the upload key.
- 2026-12-06: Pro Long video (up to 120 min cut into parts on the phone, parts made side by side, joined on the server, normal rate + 1 a minute) and video render on a RunPod GPU worker (Long video parts + overflow, Contabo fallback); GPU endpoint not created yet.
- 2026-12-06: Tools page shows a "TikTok Live Studio · Coming soon" card (the gift game in live-game/ is not in the app yet).
- 2026-12-06: phone app uploads in the background (native uploader plugin, X-Upload-Id + GET /api/uploads/<id>); My videos "Get my video" makes a never-drawn device video on the server, free. Needs a new native build.
- 2026-12-06: Story Recap phase 1 (raw clip -> Burmese narrated recap) as a command-line prototype + voice bake-off, branch feature/story-recap; offline only so far.
- 2026-12-06: Nara voices for Standard full movies (NARA_FULL_MOVIE=1 on the server), real voice engine in the stage label, "(est. N credits)" on the Generate button.
- 2026-12-06: voice clone: users record their own voice in Tools and narrate High-quality recaps with it on the GPU (no fallback voice); branch feature/voice-clone.
- 2026-12-06: Recat Live "Kick or Fall" gift game prototype in live-game/ (test panel only, branch feature/live-game).
- 2026-12-05: sign up / log in with Google on the website (off until GOOGLE_CLIENT_ID is set; phone app needs a native plugin); Profile connect / disconnect; step 3 shows Recap / Full movie before Voice quality.
- 2026-12-05: Tools header pinned while scrolling (overflow-x clip, phone top bar sticky again); poster description box removed; Gemini key card shortened.
- 2026-12-05: user app "Presets" becomes "Tools" (presets, thumbnails, voice clone, sound library); admin sidebar scrolls without a scroll bar, red Jobs (in progress) and Users (new since last view) badges.
- 2026-12-05: background music library (12 CC0 tracks by mood, preview, volume) mixed under server and device renders; licence record docs/bg-music-licenses.md.
- 2026-12-05: plan credits left at a Plus / Pro plan's end are frozen (kept, shown to admin and user) and unfrozen by the 500 THB Free activation or a renewal; bought credits stay separate and always usable; plan-end notice 5 days before; key box hidden until activation.
- 2026-12-05: admin (superadmin) pages **Credit prices** (edit the credits of every function, paid plans and Free plan separately: voices per minute, speech removal per video, thumbnails per request, re-render % and free count; shows our cost = measured last 30 days when >= 3, else our written estimate, and the margin at the worst THB per credit; `GET/PUT /api/admin/credit-prices`, stored in `admin_settings.json` `credit_prices`, read by `credits.price`) and **Original prices** (read-only record `credit_catalog.ORIGINAL` of the 2026-12-05 prices next to today's; never edit it). Speech-removal credits are given back once when the GPU falls back to Spleeter or removal fails (`db.refund_part`). Test: `test_credit_prices.py`.
- 2026-12-05: removing the original speech: Free plan (params.plan free) always uses Spleeter on our CPU (no GPU cost); paid plans use Demucs on our GPU and pay a flat `SEPARATION_CREDITS` (2) per NEW video (`credits.separation_units`, `params.separation_credits`; edits reuse the cache; nothing extra when the GPU is switched off). A paid video whose GPU fails falls back to Spleeter and still pays the 2.
- 2026-12-05: device render was off for EVERY device since 2026-12-04 (all 13 uploads: "Cannot set properties of null (setting 'onclick')"): Rollup had put `deviceRender.js` inside the /device-test.html page's chunk, so the app's capability test ran that page's code. `vite.config.js` now gives `deviceRender.js` its own chunk (`manualChunks`). Videos meanwhile rendered on the server (~7 min for 10 min).
- 2026-12-04: Standard full movies skip the whole-film speaker pass; server Nara 6 lines at a time.
- 2026-12-04: Nara videos get a 30-min hard limit (10-min Nara films failed at 12 min), transcription no longer waits for slow scene cuts, native speed skipped when time is short, neutral time-limit text.
- 2026-12-04: active Free plan: no daily minute cap; Nara voices + subtitles free on the own key, money features (other voices, thumbnails) only with credits (locked without).
- 2026-12-04: YouTube / TikTok links: at most 720p; videos up to 30 min downloaded whole and cut here (the time-range mode took 6-10 min on the server; `LINK_WHOLE_SECONDS`). Deno (YouTube's JS runtime for yt-dlp) NOT installed yet: needs the owner's go-ahead.

- 2026-12-04: uploads carry the device-render test result (`params.device_check`: on / unticked / unsupported / checking + reason, fps, cores, memory), shown in admin Video details, so a server render can be explained.

- 2026-12-04: the RedNote / YouTube / TikTok link field is shown in the phone app again (owner); Top up stays hidden in the app.

- 2026-12-04: step 2: zoom, slow auto zoom in/out and a coloured border (preview, server and phone render, presets).

- 2026-12-04: thumbnails drawn by our GPU only; GPU down = "not available, try again later" (credits back), Gemini drawing kept off.
- 2026-12-04: thumbnails: cut-outs with movie subtitles skipped (other frame used), progress %, Profile -> My Thumbnails, 10 credits; Profile texts shortened.
- 2026-12-04: Thumbnail posters use the REAL actors cut out of the video (YuNet faces, MODNet cut-out) over a GPU-drawn background; Burmese title checked.
- 2026-12-04: Thumbnail Maker on the Presets page (3 posters from a video up to 30 min, caption or Burmese auto title, 25 credits, Nano Banana Pro then backups; GPU hook ready).
- 2026-12-04: Free activation lasts one month (500 THB a month, 10 credits that expire with it, key removed at month end); a paid plan that ends becomes a non-activated Free account that can use bought credits; no grace days or suspension (trial logins still close).
- 2026-12-03: Gemini key lock no longer opened by a failed "Test key" (lock = key saved + admin has not allowed a change).
- 2026-12-03: plan prices in Thai baht (Free 500 once, Plus 2,500, Pro 3,000); credit packs 75 / 400 / 550 / 1,500 for 150 / 750 / 1,000 / 2,500 THB on Top up, Profile and the website.
- 2026-12-03: Free plan past its 10 daily free minutes continues on bought credits at the normal rates; bought credits are always used after plan credits.
- 2026-12-03: Free accounts need admin activation (500 THB) and their own locked Gemini key (no fallback to ours, 10 video minutes a day, Nara free, other voices with credits); rates 2 / 3 / 4 / 8, subtitles 1; Plus 2,000 / Pro 2,300 credits a month.
- 2026-12-03: credits pricing decided (2 / 3 / 4 / 8 credits per minute by voice mode; 2,500 THB = 2,000 credits; Plus 2,000 and Pro 2,400 credits a month; packs 2.00-1.67 THB/credit; Free = 500 THB one time + 30 Nara min/day + 400 gift credits), UI preview made; not built.

- 2026-12-03: Free accounts without their own key can make 1 credit a day, 3 a month on our key (admin Settings).

- 2026-12-03: minutes become credits: Nara 1 a minute, Azure / High 2, subtitles 0.5; 2.5 THB a credit, packs 60-400; user app, admin and FAQ reworded; costing PDF in docs.

- 2026-12-03: Standard defaults to the Nara voices (free for us); Azure lines go to a free (F0) Speech resource first when one is set up, paid only as overflow.

- 2026-12-03: Free plan: 10 video minutes a day (admin Settings -> Free plan, with the key request budget); a key's real daily limit is learned from Google's refusal.

- 2026-12-03: Create account on the login page (Free plan, own key, password chosen by the user, reset by the admin); Generate button says "Insert your own Gemini API Key" for Free users without a working key.

- 2026-12-03: Free plan has no minute limit any more: usage is limited only by the user's own key ("Usage: your key's limit").

- 2026-12-03: Free plan videos run on the user's own Gemini API key (Profile: test & save, requests left today; upload refused when the key cannot cover the video). GPU price override in admin Settings set to the 4090 rate.

- 2026-12-03: GPU voice priced at the RTX 4090 serverless rate; live GPU cost test (voicing ~0.04 THB/min, start-ups are the cost).

- 2026-12-03: Gemini 3.1 Flash-Lite is now the first text model (transcribe, translate, fit, casting); 3.8 Flash becomes its first backup.

- 2026-12-03: plan end: yellow warning 7 days before, then 7 days on the Free plan, then suspended (data may be deleted); days left always shown; policy, FAQ and website Terms updated.
- 2026-12-03: Profile and account box always show the days left on the account.
- 2026-12-03: Free plan = normal account (Nara voices only, 10/10 min), Trial = shared login with admin-set minutes per device and per-device privacy, Plus / Pro 100 min a day, 2- and 3-month prices with save badges.
- 2026-12-03: trim the chosen part on the device before upload (minutes left / 10-min limit), uploads limited to 200 MB (bigger files shrunk on the device), Cancel stops a running upload, new Standard voice names, invite card hidden on Free, prices shown in the phone app.
- 2026-12-03: trial accounts make videos within the minutes the admin sets; eye button to show / hide the password on both login pages; plan prices shown in MMK.
- 2026-12-03: plans Free / Plus / Pro (voices per plan on the server, Plus never falls back to the Pro voices, prices in Settings), a shared free login with 2 minutes per device + a per-IP day cap, Profile page replacing My usage (branch feature/plans, not deployed).
- 2026-12-03: Standard quality gets 6 voices: Azure Nilar / Thiha + 4 Nara Mini voices on our CPU (0 THB, native speed, English words spoken, all 6 in the editor, no engine switch mid-video, Nara queue slots, admin per-voice counts, optional heard-back score). Deployed to Contabo (NARA_THREADS=1, NARA_MAX_PARALLEL=4, NARA_MAX_JOBS=3).
- 2026-12-02: cost research (competitor Studio99, Flash-Lite vs 3.5 Flash-Lite, budget plan 0.71 THB/min, open-source Burmese voices); owner picked Nara Mini for a free-plan voice on the server CPU. See "Cost research 2026-12-02".

- 2026-12-02: admin Real cost card has a period picker (last 30 days / all time / each UTC month, `GET /api/admin/costs?period=`) to compare a month with the provider bill; Azure price confirmed by the November bill ($5.59 for ~368k characters) = $15 per 1M characters, no longer marked assumed.
- 2026-12-02: backup Gemini text models for transcribe + translate and every other text request (`text_models.py`); a busy 3.8 Flash no longer fails the video.
- 2026-12-01: GPU voice (VoxCPM2 on RunPod): recap narrators + Full movie set B (9 narrators + 28 cloned character voices, Beta), one GPU job per film, per-voice speed in the fit, wake after transcription, Demucs on the GPU, admin GPU card; Gemini/Azure = whole-video fallback.
- 2026-12-01: admin app no longer hangs on "…" when its saved login is refused (401 on start = back to the sign-in page with "Please log in again."); seen after the old droplet DNS record for recap-admin was removed. DNS for recap-admin now Contabo only.
- 2026-12-01: Voice Clone coming-soon card on Presets (recaps in your own voice; not built). Web deployed, OTA `ota-202612011432`.
- 2026-12-01: 5 sample thumbnails (owner's posters, `frontend/public/thumb-samples/`) in the Presets coming-soon card; tap = full-screen viewer (X, swipe down, Esc, Android back close; swipe sideways = next). Web deployed, OTA `ota-202612011405`.
- 2026-12-01: "Thumbnail Maker · Coming soon" card on the Presets page (not built; estimate 4-6 days; briefly in the menu); OTA `ota-202612011336`.
- 2026-12-01: My usage shows the account end date, days left and that an unrenewed account is suspended and can be deleted with its videos and bought minutes; re-render text corrected (3 free, then 40%). Web deployed, OTA `ota-202612011258`.
- 2026-12-01: OTA bundle `ota-202612011241` published (GPU voice UI, referral login field + invite code, Help & FAQ); previous manifest kept as `latest.json.before-202612011241`.
- 2026-12-01: admin can watch the reviewed video from the Reviews page.
- 2026-12-01: Help & FAQ page (25 questions, search, no model names / prices); superadmin makes referral codes for admins.
- 2026-12-01: referral codes (admins make codes, normal users get a personal invite code, accounts carry one via Add user / Manage / the user once in the app, superadmin sees users per admin); admin Add user form crash fixed.
- 2026-11-23: High quality card disabled with a red Busy tag when the Gemini voice is fully booked for the chosen video voice reservation per video minute 6 -> 4 (measured). Deployed (web, backend, OTA `ota-202611230745`).
- 2026-11-20: Added local, Git-ignored Android upload-key configuration for signed release bundles; see `frontend/android/RELEASE.md`.

- 2026-11-19: audit finding 6, limiter part, fixed and deployed (backend `auth.py`, `main.py`, new `ratelimit.py`, `.env.example`; no web rebuild; backup `/opt/movie-recap/backend-backup-20261119-2137`): `backend/ratelimit.py` (per IP / per account / per account + IP budgets counted before the password check, refunds on success, own budgets for sign-up and "delete my account"), dummy hash for unknown names, 256-character password cap; `test_ratelimit.py`; `.env.example` documents the settings. Admin sessions / allow-list / cookies of #6 are still open.

- 2026-11-19: the status-bar changes were REVERTED at the owner's request: code (`fe92352`, pushed), web apps redeployed (user app `main-CBg8EeGo.js`, admin rebuilt; backup `/opt/movie-recap/web-backup-20261119-1817`), OTA manifest restored to `ota-202611190802` (the rollback steps of "Publishing an OTA bundle from Windows" were used and verified: fresh install / the 1108 bundle are offered 0802, 0802 gets "no new version", download checksum = manifest, no strip inside). The APK built earlier that day (`app-debug.apk`, 17:53) still contains the fix in its built-in bundle, but any phone replaces it with the server's OTA bundle.
- 2026-11-19: OTA bundle `ota-202611191108` published from this Windows PC (built from `main` at `8022e2e`; contains the status-bar fixes). Reason: phones with a new APK were swapped back to the older `ota-202611190802` (no strip, no scroll margin). Previous manifest kept on the server as `latest.json.before-ota-202611191108`; older bundles kept (newest 5).
- 2026-11-19: Android status bar: no more content under it on the Create steps / app pages (opaque status-bar strip in `Shell.jsx`), the form scrolls below the top bar on every step change, "All voices" keeps its status-bar space in the opaque sticky header, dropdown menus respect the system bars (`safeArea.js`); `statusBarLayout.test.jsx`. Pushed (`243f9c0`, `8022e2e`) and web-deployed; reaches phones via OTA (see "Status bar on phones").
- 2026-11-19: audit findings 3 and 4 fixed and deployed (backend `db.py` + `main.py` only; no web rebuild needed; backup `/opt/movie-recap/backend-backup-20261119-1656` = the two old files + `app.db.before`, root-only 700/600: it holds a copy of the live database, delete it when no longer needed): the usage-accounting commit `c5a7fd8` of branch `feature/android-performance-hardening` brought onto `main` (see "Security audit" above).
- 2026-11-19: audit finding 2 fixed and deployed (backend: `common.py`, `gemini_dub.py`, `main.py`, `pipeline.py`; user app rebuilt for the new Burmese texts; backup `/opt/movie-recap/web-backup-20261119-1559` incl. `backend-py-before.tar.gz`): uploads are billed AND processed at their real length (`common.real_media_duration`, `main.enforce_real_length`, `gemini_dub.dub(max_seconds=)`, pipeline warning + Burmese rules, `test_forged_duration.py`). Owner chose: moderate mismatch = process only the billed part + warn; huge mismatch (> 2x + 5 s) = refuse.
- 2026-11-19: backend security audit (8 findings, see "Security audit" above) and fix of finding 1: request guard `backend/guard.py` (401 before the body on upload routes, per-route body limits) + `test_guard.py` + `deploy/nginx-api-body-limits.conf` (Nginx part not applied, needs review). Deployed the same day with the web apps (backend: only `guard.py` + `main.py` differed; service restarted with no video running; backup `/opt/movie-recap/web-backup-20261119-1531` incl. `backend-py-before.tar.gz`).
- 2026-11-19: owner's standing instruction: after every push to `main`, deploy to the Contabo server by the "Deploy to the live server" steps (Windows: tar over ssh, no rsync, no `--delete` on `assets/`, check no running job, back up the old web builds, verify). First deploy done the same day (frontend `e4b0297`, admin rebuilt; backend already identical to `main`).

- 2026-11-19: Hardened frontend session cleanup and media resources, retained visited page state, bounded on-device rendering, streamed shared downloads, indexed local-video expiry, deferred device renderer loading, handled Android back, and disabled Android backup. Added an Nginx configuration example; deployment requires separate server review. Physical Android and background-process testing remain pending.

- 2026-11-19: Android safe-area CSS now follows Capacitor system-bar inset updates and reserves initial status-bar space, keeping login and app header controls clear; verify on a physical Android device.
- 2026-11-18 (branch `feature/android-performance-hardening`, `c5a7fd8`): Serialize job and edit quota reservations through the shared SQLite/PostgreSQL database; restrict free device-render fallback to one unchanged result; count started failed edits and enforce the preview rate limit across processes. Offline regression coverage in `backend/test_presets.py`. Preview and render budget limits still need a broader abuse and deployment review.
- 2026-11-03: new branch `feature/google-gemini-dubbing`; Gemini replaces ElevenLabs for dubbing; `.env` loading.
- 2026-11-04: voice picker + samples, sentence subtitles, sync tuning, speed work, accounts/queue/storage architecture;
  discovered Gemini TTS Tier 1 limit (100 requests/day).
- 2026-11-05: branch `feature/bulk-voice-editor` created from the Gemini branch; this file added; `bulk_tts.py`
  (batched voice requests, fake-voice tested) and `test_bulk_tts.py` added. Real Gemini test pending quota reset.
- 2026-11-07: scene-cut detection + new Gemini prompt (punctuation, scene-aware boundaries, cps flagging); editor v1 with
  re-render endpoint and voice-clip cache; queue position/ETA; CORS defaults include 127.0.0.1; `test_editor.py`.
- 2026-11-07 (later): two-sided script fitting (lengthen short lines / shorten long ones, speed last), cancel for jobs and
  re-renders, loading overlay + disabled editor while re-rendering, Gemini prompt rewritten for meaning + recap tone.
- 2026-11-07 (evening): duration prediction model (backend + editor), prediction-guided bulk splitter (real-audio tested), edits voiced in
  one request, halving fallback for untrusted bulk groups.
- 2026-11-07 (night): bulk voice requests ON by default after listening test.
- 2026-11-07 (late): batched fit rewrites + bulk voice for rewrites (was minutes at 62%), 75 s transcription chunks, instant preview +
  step checklist + elapsed timer + upload progress.
- 2026-11-07 (night 2): pre-fit shortening before voice, TTS timeout 60 s + visible retries, orphaned jobs cleaned on startup, quiet polling logs.
- 2026-11-07 (night 3): time budget + skip of optional fitting, bench_10min.py (local floor 95 s for 10 min), LLM rewrite parallelism 8.
- 2026-11-07 (night 4): hard job limit (`JOB_HARD_LIMIT_SECONDS`=720, fails cleanly, refunded), no silent ElevenLabs/local fallback unless
  `DUB_FALLBACK=1`, second LLM ask skipped when budget is low.
- 2026-11-07 (night 5): TTS model pool with per-minute limiter and daily counters, 5 models, per-model blocks, WAV header fix; samples/ folder
  for test videos; test_tts_models.py.
- 2026-11-07 (night 6): Recap/Full modes, characters with fixed voices, emotions, subtitles-only, original sound ducked, soft tone, caption size from the
  original subtitle; empty/timed-out Gemini answers retried (text client timeout 180 s). Real 502 s video finished in 369 s (budget 452 s).
- 2026-11-07 (night 7): full-mode default original sound = speech removed (Demucs, cached, time-limited, fallback); minor-character merge + editor merge control;
  Gemini refusals split/skipped; vertical flip removed from the UI. Real full-mode run: 508 s video in 380 s.
- 2026-11-07 (night 8): voice content_blocked ladder + silent-line fallback, optional steps can't fail the job, `JobTooSlow` stays fatal.
- 2026-11-07 (night 9): whole-film speaker roster pass for stable character voices; app language setting Myanmar/English (`frontend/src/i18n.jsx`: `tr()` for UI text,
  `trs()` for server texts via regex table; choice kept in localStorage; Burmese wording AI-written, needs native review; new UI strings must be added to `MY` there).
- 2026-11-07 (night 9b): subtitle blur only while the source subtitle is on screen; stricter watermark detection (no more blurred empty corners).
- 2026-11-07 (night 10): mislabel merge (system-panel lines no longer a female character), emotion pitch-drift guard, age-aware voice casting.
- 2026-11-07 (night 10b): editor: colour per character on the timeline, voice sample button per character.
- 2026-11-07 (night 10c): editor: per-line character chips, live counts, move-all select value, apply hint.
- 2026-11-07 (night 11): per-line voice preview (endpoint + editor button), tighter read-aloud guard, `test_voice_styles.py` (character looks experiment).
- 2026-11-07 (night 11b): character looks catalogue (`backend/looks.py`, 32 looks: baby/child/teen/old/wise, monster/giant/demon/dragon/goblin/zombie/ghost/witch/fairy, alien/robot/AI, cat/dog/small animal/bird/fox/bear, villain/hero/whisper/drunk/sleepy/announcer = base Gemini voice + "Say in a ... voice:" instruction). `python generate_look_samples.py` makes `look_samples/<id>.wav` (skips existing, ~1 request each); `GET /api/looks`, `/api/look-samples/{id}.wav`; the upload form has a "Character looks" section with play buttons. User judged the first test samples acceptable. NOT built yet: choosing a look for a character (would be voice + instruction in the clip key, read-aloud check must allow the instruction, pitch-drift guard must be off for looks) and mobile check of the timeline.
- 2026-11-07 (night 11c): voice picker shows 4 voices per gender (+ the chosen one) and a "See more voices" button -> `VoiceLibrary.jsx` full-screen page: all 30 Gemini voices + character looks, category chips (all/female/male/age/creature/machine/animal/mood), search box, play/download, "Use" for real voices (looks are sample-only until character looks can be chosen).
- 2026-11-07 (night 12): **Gemini voice matching.** `generate_voice_tags.py` (one-time, 30 text requests, audio input) let Gemini listen to each real-voice sample -> `backend/voice_tags.json` (committed; edit by hand to fix). Listening was wrong on gender for 5/30 voices (Kore, Aoede, Laomedeia, Pulcherrima, Vindemiatrix tagged male) and its age words never say "elderly", so `voice_tags.fix` overrides gender with Google's list, adds measured F0 (`pitch.py`) and Google's one-word style (from memory, check); timbre/age/energy are as heard (unverified, sometimes contradicting, e.g. Kore "deep"). Per film `casting.llm_choice` = ONE text request (`voice_tags.cast`: characters' gender/age/voice description + 30 voice lines -> one voice each); `assign_voices(..., suggested)` uses it for every character except A (A keeps the user's voice if the gender fits), ignores picks of the wrong gender / already used voices; any failure -> the old `AGE_VOICES` rules. Editor re-renders do not ask again (they keep each character's voice). `LLM_CASTING=0` turns it off. Looks (voice + instruction) are NOT castable yet. Test: `test_voice_fixes.py`.
- 2026-11-07 (night 12b): **Character looks are castable.** A look = voice string `look:<id>` (e.g. `look:monster`) = base real voice + performance notes (`looks.py`: `is_look/valid/resolve/gender_of/compose`). `pipeline.synthesize` resolves it (base voice + `looks.compose`), emotion directions are dropped for look lines (`voice_many`, emotion candidates skip them), the clip cache key already differs (voice string), last ladder step falls back to the plain base voice if the look's wording is refused. Editor: voice select has "Voices" + "Character looks" groups, sample button works for looks; `/rerender` `speaker_voices` and `/preview-line` accept looks. Gemini casting may pick `look:` only for creature/machine/animal groups + baby (`looks.AUTO_IDS`), only when the description says so. **Measured: the old prefix "Say in a deep growling monster voice: <text>" was READ ALOUD in English (7 of 14 s)** (found by letting Gemini transcribe the clip) -> looks now use the director's-notes layout ("### DIRECTOR'S NOTES / Style: ... Do not read these notes aloud. / #### TRANSCRIPT / text"); 3 layouts (bracket, notes, profile) had no English heard. Look samples were regenerated in the new format. Unverified: bulk batches of look lines (slower delivery may make the splitter fall back to single requests), look clip lengths (slow voices are longer), other pool models than 3.8 flash tts.
- 2026-11-07 (night 12c): emotion directions use the same director's-notes layout (`looks.compose_emotion`): measured with Gemini transcribing the clip, "Say fearfully: <Burmese>" had English heard (4.9 s), the notes layout none (3.6 s). This was the user's "Say fearfully" in the audio bug. Read-aloud length guard stays as a second net.
- 2026-11-07 (night 12d): CLAUDE.md consolidated (section "Voices, looks and casting"); look sample generator hardened (pool model, redo by id).
- 2026-11-07 (night 13): preview studio before generating (live grading/speed/flip, draggable logo, blur boxes, 5 s loop); backend `logo_x/logo_y/manual_blurs`.
- 2026-11-08: video format picker before upload (9:16, 1:1, 4:5, 16:9; fit with blurred background or fill/crop with pan), preview shows the output frame; logo corner resize; app renamed Movie Recap Tool.
- 2026-11-08 (b): form checkboxes moved to the editor (Look & sound), watermark blur + flip default off, subtitles-only offered in recap mode too, louder/gentler-ducked original effects + volume slider.
- 2026-11-09: admin dashboard as a separate app `admin/` (own sub-domain, own login, Myanmar + English): overview, users, jobs, voice models, audit log, runtime settings; backend package `backend/admin/`. Voice models page shows our counters + Google's own limit words (learned from 429s) + `models.list` check + real limits/usage via Service Usage/Cloud Monitoring (needs GCP service account; unverified with real credentials).

- 2026-11-10: admin-made logins (generated password, shown once), device limit, pause/deactivate/ban, device + IP + browser in admin, "My videos" history, keeping time (30/7 days) in admin Settings.
- 2026-11-11: first deploy on the shared DigitalOcean droplet (own user, capped systemd service, Nginx + HTTPS for movie-recap.bronicon.co and recap-admin.bronicon.co, SQLite, inline worker).
- 2026-11-10: render quality (CRF) setting in admin, 5x faster Fit background blur, FULL_MODE_BACKGROUND env.
- 2026-11-10: pay as you go: bought minutes, price 5 THB/min, packs 30/60/100/200, payment QR + slip upload, admin Top-ups page + manual credit.
- 2026-11-10: voice quality chosen by the user per video: Standard (Azure, recap AND full movie) or High quality (Gemini AI Studio + Cloud); no silent mixing; separate cost per minute for the budget gate.
- 2026-11-10: Google billing export to BigQuery (`billing_export`, standard usage cost) enabled, service account has read access; waiting for the first tables; reader not built.
- 2026-11-09: real token usage + cost per video (`usage.py`), prices/rate editable in admin, budget gate uses measured real cost; voice-change warning when a model switch happens mid-video.
- 2026-11-09: admission control (`capacity.py`): money budget gate + per-video voice-request reservation + "server busy" 503 + admin alerts; settings in admin.
- 2026-11-09: Google Cloud TTS added to the voice pool as a fallback after the AI Studio models (`cloud_tts.py`).
- 2026-11-09: monthly allowance (2000/month, 100/day), `/api/usage`, sidebar + usage dashboard in the main app, monthly minutes in admin.
- 2026-11-11: big/phone clips: rotation-aware size, Original format capped at 1080p, keyframe frame reading + early stop in subtitle detection, keyframe scene cuts for 4K (4K 7 s clip: >5 min -> ~80 s on the droplet).
- 2026-11-11: user chooses output size (720p recommended / 1080p) in the upload form.
- 2026-11-11: voice library + "See more voices" button wrap on phones; render capacity options written down (Mac worker, rented server, on-device render).
- 2026-11-11: on-device render proof of concept (Mediabunny + WebCodecs), test page /device-test.html, 30 s clip rendered in 5.3 s on the M2 (Chrome).
- 2026-11-11: real on-device render (plan + sound from the server, picture drawn by the phone, automatic server fallback, busy-server hint, device log); iPhone full render 20 s for 169 s.
- 2026-11-11: roles superadmin / admin / user (Settings, prices, QR, roles = superadmin only; admins cannot touch admin accounts).
- 2026-11-11: 10-minute films no longer fail at render (one voice track instead of one ffmpeg input per clip, server thread cap 200 -> 3000, keyframe-only scene cuts for long videos).
- 2026-11-11: long films render in short segments (flat memory), reproduced and measured on the server; memory limits raised.
- 2026-11-12: Standard-video re-render cache bug, speech-removal option hidden when the server has no Demucs, softer original sound, Standard editor shows 2 voices.
- 2026-11-12: editor blur track (split / delete the subtitle blur on a timeline), `blur_windows` in /rerender.
- 2026-11-11: Burmese font shipped with the app (captions were boxes on the server), per-video log in admin, window scan skipped for always-on subtitles.
- 2026-11-12: speech removal options measured (Demucs vs ONNX MDX-Net vs RNNoise: no cheap server option); on-device speech-removal test page `/separate-test.html` (onnxruntime-web, WebGPU 3.4x real time on the M2), deployed for phone tests; heavy model crashed the iPhone tab, light Spleeter model added (60 s in ~3 s in the browser).
- 2026-11-12: Spleeter 2-stem ONNX added to the server separation pipeline, gated by runtime + weights and preferred over Demucs; streaming overlap-add keeps memory bounded. Deployed and advertised by the API; 600 s source measured at 37.7 s / 827 MB peak RSS on the droplet. Sound quality and converted model weights' commercial license still need review.
- 2026-11-12: uploads longer than 10 minutes are cut to their first 10 minutes instead of being refused (stream copy, notice in the result).
- 2026-11-12: Contabo server (8 vCPU / 24 GB, Japan) bought and set up with the app on temporary HTTPS addresses (not live); render picture graph rewritten as one linear chain after one segment used 23 GB there (`_retime_chain`, `test_retime.py`); real 169 s film 155 s vs 538 s on the droplet.
- 2026-11-12: switched the live site to the Contabo server (domains, certificates, data + stored videos copied, droplet service stopped and disabled), nightly local backup added.
- 2026-11-12: time-left estimate for running videos (`eta.py`, per-segment render progress), device-render sound built in segments (365 s -> ~54 s for 10 min), on-device caption wrapping hardened.
- 2026-11-12: subtitle style editor (font, size, text / box / outline colours, box opacity, position, presets) for server and on-device renders; 3 more Burmese fonts shipped.
- 2026-11-13: hand-drawn blur box over the subtitle follows the Blur track (server + device render); failed Gemini voice batch retried and halved instead of one request per line.
- 2026-11-13: subtitle window scan 88 s -> 35 s for a 10-min film (tiled detector input, two layouts, threads); server render workers 3, transcription workers 10; time breakdown + optimisation list written down.
- 2026-11-13: voice pool order changed to 3.8 Flash first (clearer Burmese in heard-back checks, cheaper); emotional lines allowed up to 2x pitch; emotion test clips in backend/emotion_test.
- 2026-11-13: subtitle style can be chosen in the upload form with a live sample in the preview (sent as caption_style with the upload); editor selected-line header wraps on phones.
- 2026-11-13: device limit: a new login signs out the least recently used device instead of being refused.
- 2026-11-13: preview stacks layers like the render; Layers button with a "Logo above subtitle" switch (server + device render).
- 2026-11-13: upload form defaults: Standard voice and Render on my device preselected when available.
- 2026-11-13: video from a RedNote share link (server fetches it, RedNote hosts only; link_id instead of an upload).
- 2026-11-13: subtitle position by dragging the sample line in the preview (custom position, y); output choice "Burmese voice-over only (no subtitles)".
- 2026-11-14: a video file can be dragged and dropped anywhere on the Create page.
- 2026-11-14: the link field also takes YouTube and TikTok links (yt-dlp); long videos fetched only up to the 10-minute limit.
- 2026-11-14: user app renamed Recat with a new light purple theme, cat mascot, bottom tab bar on phones, animations (branch feature/recat-ui, not deployed).
- 2026-11-14: Recat opening screen (owner's loading_screen.html, ~2 s) and the owner's mascot art in the app; Recat look deployed.
- 2026-11-14: phone Create form in 4 steps, entrance animation on all pages, filled + ticked voice quality choice, brand reads Recat Studio; deployed.
- 2026-11-14: no refund once a video has started (failed / cancelled keep the minutes; REFUND_UNFINISHED=1 = old rule); admin dashboard in the Recat look.
- 2026-11-14: admin Voice models page reads Google's quota list correctly (per tier, `GEMINI_TIER`, names without -preview); configured limits confirmed = Tier 1.
- 2026-11-14: posts (admin-made 16:9 banners with status + schedule) shown at the top of the user app's Create page.
- 2026-11-15: accounts made for 1 / 3 / 6 / 12 months (end date, login refused after it, renew in Manage); banner = one 16:9 swipe strip, users see only the posted picture.
- 2026-11-15: expired = suspended; delete account (suspended only); finishing switches + subtitle style before generating; red X to clear the chosen video / logo.
- 2026-11-15: device render shown as one continuous run (server step renamed Preparing the sound); time budget fixed so short / device-rendered videos are no longer left unfitted; device render time split logged.
- 2026-11-15: device-render subtitles centred by measured width (Safari drew them from the middle, cut off on the right); computers keep a device render going in a hidden tab.
- 2026-11-15: device-made videos saved in the browser and uploaded to the server so My videos can open and edit them; both keeping times 14 days.
- 2026-11-15: live server runs 6 videos at once (was 3); not load-tested.
- 2026-11-15: maintenance mode shows an Under Maintenance card with the cat on the Create page.
- 2026-11-15: maintenance card uses the owner's Under Maintenance picture.
- 2026-11-15: maintenance card uses the chibi cat under-construction sticker with translated text.
- 2026-11-15: optional 5-star review + text after a video (thank-you sticker), admin Reviews page.
- 2026-11-16: new `website/` marketing site (Home, Pricing, About, Contact, Privacy, Terms, 404; English + Burmese; animated phone demo); not deployed, contact details still to be filled in `site.config.js`.
- 2026-11-16: user app wrapped with Capacitor (branch feature/capacitor-app): iOS + Android projects, native build script, share-sheet download; runs in the iPhone simulator; no store release, Android untested, server CORS + payment rules still open.
- 2026-11-16: admin Real cost table: Live model prices added, "Voice in" price column, THB per voice minute (list price) and per video minute (real) per model; prices re-checked against Google's page (deployed).
- 2026-11-16: tested Live API models (gemini-3.8-live, 3.1-flash-live) as unlimited-request TTS: Burmese reading scores 0.98, 20 parallel sessions fine, price unverified and ~3x TTS per sentence; `test_live_tts.py`, not built into the app.
- 2026-11-17: Create form in 4 steps on desktop too (branch feature/desktop-steps, not deployed).
- 2026-11-17: editor re-renders cost minutes after 3 free per video (40% of the video's minutes); Presets (users keep 5, admins submit presets for everyone, live preview) in the user and admin apps.
- 2026-11-17: "Use previous settings" button on the Create form (branch feature/previous-settings, not deployed).
- 2026-11-17: store-app prep: Top up hidden in the Capacitor app (website unchanged), user-side Delete my account (branch feature/store-prep, not deployed).
- 2026-11-17: OTA web updates for the phone app (own server, Capgo updater plugin, `npm run ota:publish`).
- 2026-11-18: subtitles limited to 2 lines (font shrinks instead of a 3rd line), server + device render.
- 2026-11-18: paused users can ask an admin to review; approve unlocks at once (Unlock requests page in admin). Not deployed.
- 2026-11-18: Gemini calls forced to IPv4 (Google refused the server's IPv6: all videos failed at translation).
- 2026-11-18: fixed uploads failing with 500 (Nginx temp folder owner), iOS input zoom, purple scroll bar, status bar blend (needs new Xcode build).
- 2026-11-17: app icon from the owner's cat art, link field hidden in the phone app, reviewer demo account + review notes.
- 2026-12-12: subtitle blur box fits the subtitle on screen (up to 3 sizes per video, whole band only when needed); server + device render; branch feature/tight-subtitle-blur, not deployed.
- 2026-12-12: a long Burmese subtitle sentence is cut into several captions at the normal size (no more shrinking to small text); `recap_engine.caption_fit` / `split_to_fit`, also in the .srt; phone render not changed.
- 2026-12-12: Notifications page (Profile, number badge), admin Gift credits (all / filter / chosen users, claim deadline, optional push, claim -> bought credits + celebration), browser push (off until FIREBASE_WEB_CONFIG + FIREBASE_VAPID_KEY are in .env), "video ready" push to browsers.
- 2026-12-12: Android 1.1.4 (versionCode 8): microphone marked not required (RECORD_AUDIO hid the app from devices without one; Play warned about 19 devices with versionCode 7).
- 2026-12-12: Notifications cards made compact (one header row with a credits pill, text in 2 lines, one footer row); the push card no longer asks again once notifications are allowed (allowed = on; the token is saved at every login).
- 2026-12-13: Text to Audio limit 12,000 -> 110,000 characters (~120 min of Nara voice; ~25-30 min to make on a quiet server).
- 2026-12-13: device-render fallback no longer reports a false failure: a repeated server-copy request returns the copy already started (no 409), the app retries a lost request (job c0ad352cff54). See rendering-and-audio.md.
- 2026-12-13: phone app: pull down to refresh (credits, Library, notifications, usage; the page itself is not reloaded). Sent by OTA with the device-fallback fix.
- 2026-12-13: admin sees what the user was shown (client error reports, Phone side section, list marks, owner alert + push); Library 'Make it on my phone again' (free) for device videos the phone never drew. Sent by OTA.
- 2026-12-13: 'Render on my device' is ticked by default in the phone app too (when the device passes the test; was off since 2026-12-08). Sent by OTA.
- 2026-12-14: pronunciation: 'continued fighting' ဆက်တိုက် ပါတော့တယ် is voiced ဆက်၊ တိုက် (all voices; subtitles unchanged); 'continuously' + verb untouched. Owner listened (HQ + Nara). See voices-and-tts.md.
- 2026-12-15: OTA bundle `ota-202612150756` published (web code up to `2f09f2c`: render on my device ticked by default in the phone app, pull-to-refresh, notifications page; previous manifest `latest.json.before-ota-202612150756`).
- 2026-12-15: OTA bundle `ota-202612151358` published (web code up to `f0ef7bf`: recap voice speed label 'up to 1.4x', editor recap speeds no lower than 1x; previous manifest `latest.json.before-ota-202612151358`). Checked as a phone: builtin and `ota-202612150756` get the new bundle, sha256 matches.
- 2026-12-15: soft-edged auto blur (subtitle band, fitted boxes, watermark boxes): fades out past the box instead of a hard rectangle; server + phone render (OTA). Admin jobs list: phone / server-copy badges no longer wrap word by word (stacked under the status, one line each, wider column). See editor-preview-and-upload.md.
- 2026-12-15: DEPLOYED `c53f242` (soft blur + admin badges): backend `recap_engine.py` (restart, no job running), user app `main-DJpb-MnL.js`, admin `index-BM75_5QR.js`; backups `web-backup-20261215-2126`, `backend-backup-20261215-2126`. OTA `ota-202612151431` (previous manifest `latest.json.before-ota-202612151431`), checked as a phone. Soft blur NOT yet seen on a real video or a phone render.
- 2026-12-15: phone app: OTA bundles no longer install (and reload the page) when the app goes to the background; installed at the next start instead. A page reload follows the running video again instead of an empty form. Cause of the owner's "video disappeared after 10 s in another app". See phone-app-and-design.md.
- 2026-12-16: DEPLOYED `750341e` (user app `main-DdAmWKby.js`, backup `web-backup-20261215-1810`; backend and admin unchanged) and OTA `ota-202612151659` (previous manifest `latest.json.before-ota-202612151659`), checked as a phone. NOT yet tried on a phone.
