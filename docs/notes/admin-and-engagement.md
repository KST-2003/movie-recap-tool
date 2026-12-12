<!-- Moved from CLAUDE.md on 2026-12-11. -->
# Admin app, referrals, reviews, posts, maintenance, push, FAQ

### Referral codes: which admin brought which user (2026-12-01, deployed)
Owner: admins bring in users; the owner wants to know who brought whom. **No reward / benefit is attached yet** (only for knowing).
- **Codes** (`backend/referrals.py`, table `referral_codes` = `db.ReferralCode`, made by `create_all`): every admin (and the superadmin) makes codes on the admin
  page **"Referrals"** (`admin/src/ReferralsPage.jsx`): `RC-` + 8 characters without 0/O/1/I/L, optional note ("Facebook group"), on/off switch (off = no NEW
  accounts can use it; counted accounts stay), delete only while unused, max 50 per admin. Typed codes are normalised (`rc k7m2 pq9x`, `K7M2PQ9X` -> `RC-K7M2PQ9X`).
- **An account gets a code** (`users.referral_code_id` + `referred_at`, auto-migrated): (1) the admin types it in **Add user** ("Referral code (optional)"),
  (2) later in **Manage -> Referral** (an admin may only ADD one to an account that has none; only the superadmin changes / removes it), or (3) the **user enters it once**
  in the user app's account box ("Have a referral code?", `POST /api/referral`, 10 tries an hour per user = `REFERRAL_PER_USER`, so codes cannot be guessed;
  `/api/auth/me` returns `referral_code`). Admin accounts never get a code.
- **Who sees what:** the superadmin sees every code, a "Users brought in, per admin" table (codes, users, this month; deleted admins stay listed by name), the
  admin's name as a pink tag in the Users list and in Manage, and can filter `GET /api/admin/users?referred_by=<admin id>` / `referral_code_id=`. An admin sees only
  their own codes, who used them, and the tag on their own referred users; on someone else's referred user Manage only says "another admin's code" (`has_referral`).
- API: `GET/POST /api/admin/referral-codes`, `PATCH/DELETE /api/admin/referral-codes/{id}`, `GET /api/admin/referral-codes/{id}/users`. Audit: `referral.create|update|delete`,
  `referral.use` (by the user), `user.create` / `user.update` carry `referral_code`.
- **Normal users have invite codes too (2026-12-01, owner):** every user may get ONE personal code (account box "Get my invite code" -> `POST /api/referral/mine`,
  made on first tap, same table with `admin_id` = the user's id, note "personal invite code"); shown with Copy + "Friends who joined with it: N" (`/api/auth/me` ->
  `my_invite {code, joined, active}`). A friend uses it like an admin's code (once in the app, or an admin types it in Add user); own code refused (`referrals.OWN`).
  Only the superadmin sees user-owned codes (sky "user" tag on the Referrals page, `owner_is_user`); other admins see only their own codes. No reward yet.
- **Admins choose their own code or a random one (owner, 2026-12-01):** the "New code" form has an optional `RC-` field: 4-12 letters / numbers (e.g. their name,
  `KYAW2026`; `referrals.custom_code`, taken = 409), empty = random 8 characters. Typed codes are found with or without `RC-` (`find_active` tries both).
- **The superadmin can make a code FOR an admin (owner, 2026-12-01):** "New code" has a "For me / For <admin>" select (superadmin only, `NewCode.admin_id`; the code
  belongs to that admin, who sees it as their own; audit `for_admin`). Admins can still make their own.
- **Where a user types a code = the LOGIN page (owner, 2026-12-01):** users only ever log in with the username + password the admin gave them, so the login form has
  an optional "Referral code (optional)" field (`Credentials.referral_code` -> `referrals.use_on_login`): used only when the account has no code yet (an account that
  has one ignores the field, e.g. on another device); a wrong or own code answers 400 and the login does not finish (the user fixes or clears the field); 10 tries an
  hour per account. The account box no longer asks for a code (it shows the code used, and the user's own invite code). `POST /api/referral` stays for old app bundles.
- Deployed 2026-12-01 (admin codes first, user codes the same evening); DB backup before the new columns: `/opt/movie-recap/backups/app-before-referrals-20261201-1153.db`.
- Also fixed on this branch: the admin "Add user" form referenced `user` / `locked` (Manage-only variables) in its body, which would throw when the form opens with
  trial off; the Full / Trial picker had slipped out of Manage. Moved back where it belongs.
Tests: `test_referrals.py` (40 checks, offline); test_admin / accounts / unlock / roles / ratelimit / expiry / trial / delete_account still pass; both apps build, frontend
tests pass. NOT verified in a browser (Referrals page, Add user / Manage referral box, user-app account box), Burmese AI-written. Not built: rewards, a referral link
(`?ref=`), sign-up with a code (sign-up is closed), CSV export.

### Admin dashboard (2026-11-09, branch `feature/admin-dashboard`) - a SEPARATE app: `admin/`
Three top-level folders: `backend/` (API), `frontend/` (the user app, port 3000), **`admin/` (owner dashboard, own Vite app, dev port 3001, deployed on its own sub-domain, e.g. admin.example.com)**.
Details for running/deploying: `admin/README.md`. Both browser apps call the same API; the backend must allow both origins (`CORS_ORIGINS=https://app...,https://admin...`; dev defaults include :3000 and :3001, checked with a real preflight).
**Backend** `backend/admin/` (package: `routes.py` = router `/api/admin/*`, `settings.py` = runtime settings, `google_quota.py`; `main.py` includes the router). Every route needs `is_admin` (`python manage.py create-user EMAIL PASSWORD --admin`).
Routes: `overview` (counts, queue, minutes today, 14-day series), `users` (search, paging, create, PATCH daily minutes / enable / admin / password reset; you cannot disable or demote yourself), `jobs` (filter by status or user,
cancel any job), `tts` (see below), `google-quota` (raw Google rows), `settings` (GET/PUT), `audit` (list, filter by action). `settings.py`: maintenance mode and the global daily ceiling are changeable at runtime
(file `data/admin_settings.json`, falls back to `.env`); `main.py` reads them per request. `/api/auth/login|register|me` return `is_admin` (`me` also `id`).
**Audit log:** table `audit_log` (`db.AuditLog`, created by `create_all`, no migration): one row per SUCCESSFUL admin change, same transaction as the change: `user.create`, `user.update` (per-field `{from, to}`; a password
change is only `password_reset: true`), `job.cancel`, `settings.update` (only fields that really changed). Refused actions write nothing. Not logged: logins, reads, user-side actions.
**Admin app** (`admin/`): own sign-in (`src/App.jsx`, token under its own localStorage key, refuses non-admin accounts), shell `Admin.jsx` (sidebar / phone drawer, log out, optional "Open app" link `VITE_APP_URL`), one `*Page.jsx` per page,
`ui.jsx` shared pieces + `useApi`, `i18n.jsx` + `strings.js` Myanmar/English (AI-written Burmese, needs native review; new texts need an entry in `strings.js`). Env: `VITE_API_BASE`, `VITE_APP_URL` (`admin/.env.example`). URL hash = page (`#users`).
Mobile: tables become cards, forms bottom sheets, filter chips scroll sideways. Charts are plain divs. Built in our own Tailwind style (Flatlogic react-dashboard was only a layout idea; no LICENSE file there, no code copied).
**Voice models page = three layers per model:** (1) what we configured (`TTS_MODELS`) and counted (`tts_usage.json`); (2) **Google's own words**: `gemini_tts.learn_limit` stores the limit named in every 429 error ("limit: 100 ... per day") in
`data/tts_limits_seen.json`; plus `models.list` with the API key proves the model exists for the key and gives token limits (no quota fields exist there, checked); (3) **real limits + usage from Google Cloud** (`google_quota.py`):
Service Usage API `consumerQuotaMetrics` (effectiveLimit per bucket) + Cloud Monitoring `serviceruntime.googleapis.com/quota/rate/net_usage` since Pacific midnight. Needs `GCP_PROJECT_ID` + `GCP_SERVICE_ACCOUNT_FILE` (service account with
"Service Usage Viewer" + "Monitoring Viewer", both APIs enabled; steps in `backend/.env.example`; key file stays outside git). Cached (models/limits 10 min, usage 60 s), a failing half shows its error next to the half that worked.
The page warns when Google's limit differs from the configured one. UNVERIFIED against real Google Cloud (needs the user's credentials): Google does not document the metric labels of the Gemini API, so models are matched by name appearing in quota
dimensions/labels and request quotas are recognised by "request" in the metric name; the page's "Show what Google returns" panel lists the raw rows to tune this. Several matching limits (free + paid tier) = biggest shown, flagged.
Tested offline with canned Google answers: `python test_admin.py` (38 checks), `python test_google_quota.py` (23 checks), `npm run build` in `admin/` and `frontend/`, scope check for undefined names, Burmese key coverage.
NOT verified: the admin UI in a browser (Chrome extension was not connected), phone layout by eye. Not built: logging of logins / failed admin attempts, per-user job history beyond the Jobs filter, deleting users, payments/plans.

### Reviews: optional star rating after a video, read by admins only (2026-11-15, deployed)
- **User app**: under a finished NEW video (not under an edit / re-render of it) the result shows `ReviewBox.jsx`: "How was this video?", 5 stars, an optional text (<= 1000 chars), **Submit** and **Not now**. Not now hides it for that video on that browser (`localStorage review_skip_<job id>`); nothing forces a review. After Submit: the owner's bowing-cat sticker (`docs/Thankful Bowing Cat Sticker.png` -> `frontend/public/recat-thanks.webp`, cropped, ~110 KB) + "Thank You for Feedback!" + Close. Also offered when the video is opened from My videos while it has no review. `GET /api/jobs/{id}` carries `review_wanted` (done, not an edit, no review yet).
- **API** (`backend/reviews.py`, table `reviews` = `db.Review`: job_id unique, user_id, user_label, stars, text, created_at; made by `create_all`): `POST /api/jobs/{id}/review {stars 1-5, text}` (own finished video only; a second submit replaces the first). `GET /api/admin/reviews?page=&stars=` (`require_admin`: admins and the superadmin; users can never read reviews, not even their own): count, average, per-star counts, and per review the stars, text, user (login name kept in `user_label`, flagged when the account was deleted) and the video (title, id, recap / full / subtitles, voice quality, device or server render, minutes, format, size, from a link, run time, date, deleted by the user).
- **Admin app**: menu "Reviews" (`admin/src/ReviewsPage.jsx`): average + count + bar per star, filter chips (All, 5..1 stars), one card per review. Reviews are kept when the video's files expire, when the user deletes the video and when the account is deleted. Not in the audit log (user action).
- Bug met while building: the box had the same React `key` as the Editor next to it (both the job id) -> two boxes were drawn and clicks went nowhere; key is now `review-<id>`. Tests: `test_reviews.py`; whole flow run in headless Chrome on a local test server (generate -> 4 stars + text -> Thank You -> shown on the admin page). NOT tried on a phone; Burmese texts AI-written. Not built: replying to a review, exporting, a review prompt for edits, showing ratings to users.

### Maintenance mode shows a notice on the Create page (2026-11-15, deployed)
When the admin turns maintenance mode on (admin Settings), the user app's Create page shows a card with the floating cat, "Under Maintenance" and "Please try again later." instead of the banner + form (`App.jsx`, `maintenance`; Burmese AI-written). `GET /api/queue` now returns `maintenance`, and the app polls it every 20 s for every signed-in user (before: only on devices that can render), so the card appears / disappears within ~20 s without a reload. A video being made or a result just shown stays on screen; My videos, Top up and Usage keep working; the form's values are kept (hidden, not unmounted). Uploads were already refused by the API (503). **Picture (same day, second version):** the owner's sticker `docs/Chibi Cat Under Construction Sticker.png` (crying cat on a clapperboard with cone, helmet, gears; transparent, no words) -> `frontend/public/recat-maintenance.webp` (cropped to the artwork, 900x824, ~110 KB), floating, with OUR translated heading "Under Maintenance" + "Please try again later." under it. (A first picture, `docs/Recat Under Maintenance.png`, had English words baked in: replaced, kept in docs.)

### Posts: banners made in the admin dashboard, shown in the user app (2026-11-14, deployed the same day)
Owner's request: admins AND the superadmin create posts with a picture, a schedule and a status; users see them as a banner. **Picture shape: 16:9** (wide; 9:16 is the tall phone shape), e.g. 1600 x 900; JPG / PNG / WEBP up to 4 MB (checked by content). Another shape is accepted but cropped (`object-cover`), the form warns.
- **Data** (`db.Post`, table `posts`, made by `create_all`): title (needed, <= 120), body (optional, <= 600), link_url (optional, http/https only), image_file (in `DATA_DIR/posts`, random name), `status` = `draft` | `published` | `off`, `starts_at` / `ends_at` (UTC, both optional), created_by.
- **What users see = `posts.state`**: `live` only when status is published AND the start time is reached AND the end time has not passed; else `scheduled` / `ended` / `draft` / `off`. A post cannot be published without a picture. The schedule is checked on every request (no timer job).
- **API** (`backend/posts.py`, both routers added in `main.py`): admin `GET/POST /api/admin/posts`, `POST /api/admin/posts/{id}` (multipart form; picture only when it changes), `DELETE /api/admin/posts/{id}`: any admin (`require_admin`), audit `post.create` / `post.update` (changed fields only) / `post.delete`; users `GET /api/posts` (login needed, live posts only, newest start first, max 8); `GET /api/posts/image/<name>` is open WITHOUT login (an `<img>` cannot send the login; names are random and only `post_<16 hex>.<ext>` is served), cached a week.
- **Admin app**: menu "Posts" (`admin/src/PostsPage.jsx`): cards with the picture + state badge, New / Edit sheet (picture preview in 16:9, title, text, link, status buttons, "show from / until" in the admin's own time zone, sent as UTC), delete. Audit page knows the three actions.
- **User app**: `frontend/src/PostBanner.jsx` at the top of the Create page (above the hero card; on phones only on step 1): swipeable strip (CSS scroll-snap), moves on every 6 s (not while the user touches it or the tab is hidden), dots, tap opens the link in a new tab. Title + text are written over the picture ONLY when the post has text (banners usually carry their words in the picture; the title is then just its name / alt text). No posts = nothing drawn.
**Changed the same evening (owner; deployed): users see ONLY the picture, and the banner is ONE strip.** A post's title and text are now the admin team's own notes (`GET /api/posts` returns only `id`, `link_url`, `image_url`; nothing is written over the picture). The "What are we recapping today?" card is slide 1 of the same strip (`<PostBanner>` takes it as `children`), the posted pictures are slides 2, 3, ...; every slide is **16:9** (phone 358 x 201, desktop 768 x 432: the card used to be about 358 x 218 on a phone and a flat 768 x 145 strip on desktop, i.e. it had no fixed shape; its text / mascot were resized to fit). Swipe = CSS scroll-snap with smooth scrolling, one slide per swipe, auto-advance every 6 s, dots. So admins always upload the same shape: 16:9, e.g. 1600 x 900. Text the admin wants users to read must be IN the picture (remember both languages).
Tests: `test_posts.py`. Seen by screenshot (local test server, English): admin list + form, user banner desktop + phone, auto-advance. NOT verified: Burmese texts (AI-written), a real phone swipe, the date fields in Safari. Not built: order by hand, per-language posts, click / view counts, showing banners on other pages, targeting some users only. Remember `data/posts/` in backups (it is inside `data/`, so the nightly backup takes it).

### Voice models page: Google's limits checked against real data (2026-11-14, deployed the same day)
First look at the page with the real service account (project `recaptool-514214`). **The configured numbers are right for Tier 1**: Google's rows say 10/min + 100/day for `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, `gemini-2.5-flash-tts`, `gemini-3.1-flash-tts`, and 10/min + 50/day for `gemini-2.5-pro-tts`; all 5 models exist for the API key (`models.list`). What was WRONG was the page's "Google Cloud limit":
- **Google lists the limits of EVERY tier for every project** and does not say which tier the project is on: `generate_content_free_tier_requests` (3/min, 10/day), `generate_requests_per_model` + `generate_requests_per_model_per_day` (= paid tier 1), `generate_content_paid_tier_2_requests` (1000/min, 10000/day; 2.5 Pro TTS 250 / 2500), `..._paid_tier_3_requests` (1000/min, no daily limit), plus `_prio` and token rows. The old "biggest wins" rule showed 10000/day for the two 3.8 models and told the owner to raise `TTS_MODELS` (wrong: Google would refuse after 100).
- **Google drops "-preview" from the names**: `gemini-2.5-flash-preview-tts` is listed as `gemini-2.5-flash-tts`, `gemini-3.1-flash-tts-preview` as `gemini-3.1-flash-tts`, `gemini-2.5-pro-preview-tts` as `gemini-2.5-pro-tts`: those three showed "not found".
Fix (`admin/google_quota.py`): exact model name (with and without "-preview"), rows grouped by tier (`_tier`), `_prio` rows ignored, the limit shown = the tier in **`GEMINI_TIER`** (free | 1 | 2 | 3, default 1: the 429 text said "on Tier 1"); `tiers` = every tier's limits, listed on the page so the owner sees what an upgrade gives. **After a tier upgrade: set `GEMINI_TIER` AND raise `TTS_MODELS`** (the pool counts with `TTS_MODELS`, not with this page).
**Usage half is empty:** Cloud Monitoring (`quota/rate/net_usage`, also `api/request_count`) has NO Gemini API rows for this project although 30 voice requests were counted that day. Not explained: either Google does not publish these for the Gemini API, or the API key belongs to ANOTHER Google project than `recaptool-514214` (AI Studio keys often get their own project; then the limit rows are the generic list, still right per tier). So "today" on the page is our own count (the page now says so). Check in AI Studio -> API keys which project the key is in. `cloud/...` and `azure/...` rows have no Google limit there (other services; their numbers are our soft limits). Tests: `test_google_quota.py` (real row shapes added).

### Push + AdMob: status and what is still open (2026-12-05, read this first)
**Done (Apple / Firebase / server):** App ID `co.bronicon.recat` (team TRUSTED BROTHERS, Team ID `3TULJRMNLT`) has Push Notifications ticked (no SSL
certificates: the APNs key is used); APNs key `AuthKey_G9N3B7VML2.p8` (Key ID `G9N3B7VML2`, the SAME team key Moi Order uses: do not revoke it without
remembering both apps) uploaded to Firebase project `recat-studio-2026` -> Cloud Messaging; FCM key live on the server (below). The owner generated TWO
service-account keys: the one ending `48190f6b6d` is unused and should be deleted in Firebase / Google Cloud; both key files must leave `docs/` (git
ignores `*adminsdk*.json`).
**Push works once:** (1) the OTA bundle with `push.js` is published (NOT yet: waiting for the owner's "publish OTA"; the bundle on the server,
`ota-202612051523`, has the Google button but no push code, and new builds take the server's bundle); (2) the new store builds (iOS build 2, Android
versionCode 2) are installed; (3) the user taps Allow. Then admin -> Push notifications -> Single user -> yourself = the first real test. NOT yet seen on
a real phone.
**AdMob: in the build, NOT showing ads.** SDK + App IDs + ATT text + SKAdNetwork list are native (no new store build needed to start ads), but before any
ad shows: (1) write the ad code (load / show, Apple ATT prompt, Google UMP consent where required) and publish it by OTA + server: needs the owner's
choice of placements and who sees ads (e.g. Free users only, banner, rewarded for credits); (2) owner creates ad units (banner / interstitial /
rewarded) and adds AdMob payment + tax info; (3) after the apps are public, "Link to app store" in AdMob and wait for Google's review (ads limited
until approved); (4) App Store privacy label (ads, device ID / tracking), Play "contains ads" + data safety, `app-ads.txt` on recat-web.bronicon.co
(needs the AdMob publisher ID, `pub-7340100606724702`). Google raises the minimum ad SDK version about yearly: that needs a normal store update, not OTA.
**Build steps:** iOS on this Mac: `cd frontend && npm run cap:sync`, Xcode -> target App -> Signing & Capabilities (team Trusted Brothers, Push
Notifications listed) -> Any iOS Device -> Product -> Archive -> Distribute -> App Store Connect, then TestFlight. Android on the Windows PC:
`git pull`, `cd frontend && npm ci && npm run cap:sync`, `cd android && gradlew.bat :app:bundleRelease`, upload
`app/build/outputs/bundle/release/app-release.aab` to the Play testing track. After installing: open, wait ~1 min, reopen (OTA), log in, Allow.

### Push notifications: admin page + phone side (2026-12-05, owner; needs the Firebase key on the server)
Admin menu **Push notifications** (`admin/src/PushPage.jsx`, any admin): compose (title <= 100, message <= 500), send to **all active users** /
**one user** / **several users** (username search), preview with the app icon, send history (paged 10, delivered / phones, detail with failed and
uninstalled counts). Backend `backend/push.py`: tables `push_tokens` (one row per installed app, token unique: moves to whoever logs in on that phone)
and `push_messages`; `POST/DELETE /api/push/token` (app), `/api/admin/push` (list + counts, send, detail); sending = FCM HTTP v1, one request per phone,
8 at a time, in a background thread; dead tokens (UNREGISTERED) deleted; "all" = users with status active (banned / suspended skipped); audit
`push.send`; account delete removes the tokens. Android payload: channel `recat`, icon `ic_stat_recat`, colour #8B5CF6. Key: `FCM_SERVICE_ACCOUNT_FILE`
(service-account JSON of Firebase project `recat-studio-2026`; project id read from it); without it the page shows "not set up" and sending is 503.
Phone (`frontend/src/push.js`): after login the app asks ONCE for notification permission (system dialog), makes the Android channel, saves the
token; log out removes it. Only where the plugin exists (new store builds); older builds and the website skip it. Notification look: iPhone = app
icon; Android = white clapperboard in the status bar, purple circle in the notification (no cat picture unless an image is attached later).
LIVE 2026-12-05: key on the server at `/opt/movie-recap/fcm-sa.json` (recap, 600; `.env` backup `/opt/movie-recap/env.bak-2026-12-05-push`), checked with Google (token OK, a made-up phone answered "invalid token" = sending service on). Tests: `test_push.py` (22 checks, FCM faked); page checked in headless Chrome (desktop + phone, batch send). NOT verified: a real push on a phone
(needs the key + APNs .p8 for iPhone), Burmese texts (AI-written), tapping a notification (opens the app; no deep link).

### Push notifications + AdMob: native parts in the store build (2026-12-05, owner; JS + server NOT built yet)
Owner: put everything native into the next store build (iOS build 2, Android versionCode 2) so push and ads can be switched on later by
OTA + a server deploy. Installed: `@capacitor-firebase/messaging` 8.7.0 + `firebase` 12 (push on BOTH phones through FCM = one sender on our
server later) and `@capacitor-community/admob` 8.5.1 (banner / interstitial / rewarded / app-open). Firebase project `recat-studio-2026` (made with
ANOTHER Google account than Recaptool; Android app registered WITHOUT a SHA-1 so it cannot clash with the Google sign-in clients):
`android/app/google-services.json`, `ios/App/App/GoogleService-Info.plist` (in the Xcode target; committed: Firebase config is not secret).
AdMob App IDs (in the build; the app crashes at launch without them): Android `ca-app-pub-7340100606724702~3852212451` (AndroidManifest
`com.google.android.gms.ads.APPLICATION_ID`), iOS `ca-app-pub-7340100606724702~8035000042` (Info.plist `GADApplicationIdentifier`). Apps not in the
stores yet, so AdMob serves limited ads until "Link to app store" + its review after the store release. iOS: `App.entitlements` (aps-environment),
`UIBackgroundModes remote-notification`, AppDelegate forwards APNs registration / background pushes, `FirebaseMessagingAutoInitEnabled` NO,
`NSUserTrackingUsageDescription` (ATT text), Google's 50 `SKAdNetworkItems` (list of 2026-01-30). Android: white clapperboard notification icon
`drawable/ic_stat_recat` + colour #8B5CF6, FCM auto-init and Firebase analytics OFF. Plugin starts Firebase itself (the early "not configured" log is
harmless). Launched in the iPhone 17 simulator: opens, login page + native Google button shown (~15 s first start). NOT done: asking for push
permission / sending the token to our server / an admin sender (needs a Firebase service-account key of `recat-studio-2026`), the APNs .p8 key upload in
Firebase (iOS push will not arrive until then; no rebuild needed), ad units + the JS that shows ads + UMP consent / ATT prompt, App Store privacy label,
Play data-safety "contains ads", `app-ads.txt` on the website. Old app builds lack these plugins: any later JS must check `Capacitor.isPluginAvailable`.

### "Tools" page; admin sidebar badges (2026-12-05, owner)
- **User app "Presets" menu entry is now "Tools"** (`Shell.jsx` NAV; the page key stays `presets`, so links / hashes / tests are unchanged; new grid icon).
  `PresetsPage.jsx` = Tools: title + jump chips, then sections **Presets** (my presets + Recat presets, "+ New preset"), **Thumbnails** (Thumbnail
  Maker + samples), **Voice Clone** (coming soon card), **Sound library** (`SoundLibrary` in `BgMusicPicker.jsx`: the 12 background tracks by mood
  to listen to; choosing one is done on the Create page, step 3).
- **Admin sidebar** scrolls with the scroll bar hidden (`.no-scrollbar` in `admin/src/index.css`; logo and footer stay fixed, the page list scrolls),
  desktop and phone drawer.
- **Badges** (red): **Jobs** = videos queued + running right now (goes away only when they finish); **Users** = accounts (not admins) made after THIS
  admin last opened the Users page: `users.users_seen_at` (new column, auto-migrated; first overview call sets it to now so old accounts are not
  counted), `POST /api/admin/users/seen` (called when Users is opened and on every refresh while it is open), `overview.new_users`. Per admin, so it
  clears on every device. Overview refresh 30 s -> 15 s. Top-ups / Unlock badges unchanged (amber). Test: `test_admin_badges.py`.
  NOT verified in a browser / on a phone.
- 2026-12-05 later (owner): the Tools title + jump chips stay pinned while the page scrolls (`tools-header`, sticky under the phone top bar,
  at the top on desktop); `index.css` now uses `overflow-x: clip` (with `hidden` as the fallback) because `hidden` broke `position: sticky`, so the
  phone top bar is sticky again too. Thumbnail Maker: the "Describe your poster" box is removed (the backend still accepts `prompt`, the app
  no longer sends it). Profile Gemini key card shortened to 3 short points + status, key, requests left, "Get a free key".

### Admin Video details: the user's upload, our result, and the settings on the user's own screens (2026-12-12)
Admin -> Jobs (or a user's Details -> latest videos) -> a video. The popup has two views: **Video details** (summary, error, options in words, steps, log) and, by the **See result** button, **Result** (the files + the settings screens below; "<- Video details" goes back). **Files**: the user's upload and our result side by side (players, "Open the upload", the logo, "Download video",
"Subtitles (.srt)", a device render's sound track when the picture was never uploaded); each says why when its file is gone (14-day keeping time, deleted, never made).
Links: `admin/routes._job_files` -> `main.source_file_url(job, "source"|"logo")` = signed, expiring `GET /api/source-files/<job>/<kind>?exp&sig` (signature covers job + kind,
range answers for seeking; s3 = presigned) and `main._file_url` for results. Only the admin job detail hands the source links out. **Settings as the user saw them**: the user
app's `PresetEditor` in a new `readOnly` mode (admin copy via `sync-preset.mjs`): the preview plays the user's REAL upload with their logo (place + size), hand-drawn blur boxes,
pan, format, grading, zoom, border and subtitle style (`preview_extra` + `settings` = `presets.settings_from_params`), can be tried out locally ("Reset to what the user chose",
nothing saved); every other control is locked (`<fieldset disabled>`). Story recap shows as a third video type; a Nara voice the server does not list still shows by name.
Not in those screens (still in the word list below them): background music, timing options, device render, story minutes. The page re-reads the job every 8 s only while it is queued / running; links are kept until the status changes. **Fixed 2026-12-12:** the players went black and stopped within 8 s on the live site because `Section` / `Player` were declared INSIDE other components (a new component type on every refresh = React rebuilt the players); they are module-level now. A link that fails (expired after 1 h) says so instead of staying black. Test: `test_admin_job_files.py`; checked by screenshot in headless Chrome (local test server). NOT checked on a phone; Burmese AI-written.

### Reviews: admin can watch the reviewed video (2026-12-01)
`reviews._video` adds `video_url` = a signed, expiring link (`main._file_url`) while the result file is still on the server (14 days; a device render only after
its upload), else None. Admin Reviews card: "▶ Watch the video" opens an inline player, or "no longer on the server". Test: `test_reviews.py`.

### Help & FAQ page in the user app (2026-12-01)
`frontend/src/FaqPage.jsx`: 25 questions in 5 groups (getting started, making a video, editing, minutes, my videos & account), English + Burmese in the file
itself (Burmese AI-written, needs a native read), search box (all words must appear in the question or answer, either language), tap to open. Menu: "Help & FAQ"
in the desktop sidebar; on phones in the account sheet (the bottom bar stays at 5 tabs). **Rule: the texts never name the AI models / providers (Gemini, Azure,
VoxCPM, RunPod, Google...) and never quote prices (owner: confidential).** Phone app texts differ where the app does (no links, top up on the website).
When a rule in this file changes (keeping days, free re-renders, limits), update the FAQ too.

### Notifications page, credit gifts, browser push, "video ready" (2026-12-12, owner)
**User app:** Profile has a **Notifications** row (bell, pink number badge = unread); the Profile tab in the phone bottom bar / desktop sidebar shows the same badge (`Shell.jsx NavBadge`, `badges.profile`). The page (`NotificationsPage.jsx`, view `notifications`, back -> Profile) lists the newest 100: admin messages (bell card) and credit gifts (gradient card, "+N credits", time left, **Claim**; later "Claimed" / "Expired"). Opening the page marks all read (items new on this visit keep a "New" mark). Claim -> full-screen **celebration** (portal into `<body>`, confetti + popping card + wiggling gift, Close button; Escape / Android back / iPhone edge swipe close it; reduced-motion = no confetti) and the account is refreshed. The badge is checked at login, on every page change, every 2 minutes and when the app comes back to the front. Burmese texts are AI-written.
**Server (`backend/inbox.py`, tables `notifications` + `gift_batches`, made by `create_all`):** `GET /api/notifications`, `GET /api/notifications/unread`, `POST /api/notifications/read`, `POST /api/notifications/{id}/claim` (own gift only, before `expires_at`, once even with two taps at once: the row is marked first with a conditional UPDATE). Claim adds `credits x 60` to `users.credit_seconds` = **bought credits** (never expire). Audit: `gift.give`, `gift.claim`. Admin push messages (Push page) now ALSO land in each recipient's Notifications page; a message to users without a phone is no longer refused (409 -> saved, 0 phones). Account delete removes the notifications.
**Admin -> Gift credits** (`admin/src/GiftsPage.jsx`, any admin, like the hand top-up): title (100), description (500), credits 1-10,000, "expires if not claimed in" N hours / days (max 90 days), give to **All active users** / **Filter users** (plan, joined in the last N days, username contains, only users with notifications on) / **Choose users** (search, up to 500). All / filter leave out trial logins, the owner account and paused / banned accounts; a live count + sample names shows who it reaches. **Send a push notification** (default on): goes to their phones and browsers, tapping opens the Notifications page; the push waits for a closed browser as long as the gift can be claimed. History with claimed / total and a detail sheet (who claimed when). API `/api/admin/gifts` (list, preview, give, detail).
**Tapping a push** opens its page: phones via `FirebaseMessaging notificationActionPerformed` (`push.js`), browsers via the service worker (`notificationclick` -> focus an open Recat tab + postMessage, or open `/?open=notifications` / `/?open=job&job=ID`); App.jsx handles the window event `recat-open`. Push data: `open` (notifications | job), `kind` (news | gift | video), `job_id`.
**Browser push (website):** `frontend/public/recat-push-sw.js` (no fetch handler) + `src/notifications.js` (Firebase JS SDK `getToken` with our service worker). Token saved as platform `web` with the browser's language (`push_tokens.lang`, new column, auto-migrated); log out removes it (same localStorage key as phones). Browsers get a DATA-ONLY FCM message (`push.message_json(..., platform="web")`) that the service worker shows; headers `TTL` (news 3 days, gift = its claim time, video ready 1 day) and `Topic` = kind (a newer undelivered one of the same kind replaces the older). The Profile card "Push notifications" shows a "Turn on notifications" button on the website (a tap is required by browsers). **OFF until the owner adds two values to the server `.env`:** `FIREBASE_WEB_CONFIG` = the Firebase console's web-app config as one-line JSON (apiKey, authDomain, projectId, messagingSenderId, appId) and `FIREBASE_VAPID_KEY` = Cloud Messaging -> Web Push certificates -> public key; then restart. `GET /api/push/web-config` says enabled; no rebuild needed. iPhone: only the Home Screen web app (iOS 16.4+).
**"Your video is ready" push** (`push.video_ready`, from `db.update_job` on done, and `long_video` when the joined film is ready): to the user's BROWSERS only (phones already get the Live Activity / progress card), in the browser's language, opens the video. Not for Long-video parts or a device render that is not drawn yet.
Tests: `test_inbox.py` (34 checks: web config, message shapes, gifts all / filter / chosen, preview, limits, push to phone + browser, badge, read, claim once, someone else's gift, expired, admin detail, admin messages in the inbox, video ready browser-only + language, Long parts), `test_push.py` updated, `src/notifications.test.jsx` (5: list, read, claim + celebration + close, expired refusal, empty, Profile badge row, ?open link). Checked by eye in headless Chrome (English + Burmese, 500 px wide): page and celebration. NOT verified: a real browser push (needs the two .env values), a phone tap opening the page, the admin page in a browser, Burmese wording.
