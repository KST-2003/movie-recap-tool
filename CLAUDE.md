# Movie Recap Tool (Recat Studio) — current rules and map

> **Rule: keep the notes up to date.** When a feature, decision, limit or to-do changes, update the matching file in
> `docs/notes/` and add a dated line to `docs/notes/changelog.md`, in the same commit. Change this file only when a
> current rule below changes; keep it short (under 30k characters). Read a note file when the task needs it.

## Notes (read on demand)
| File | What is in it |
|---|---|
| `docs/notes/architecture-and-pipeline.md` | Pipeline steps, voice-length fitting, time budget, progress / queue / cancel, early limits, roadmap |
| `docs/notes/voices-and-tts.md` | Voices and looks, TTS pool, Azure, Nara, GPU voices, text models, own-key rules |
| `docs/notes/editor-preview-and-upload.md` | Editor, upload form, preview studio, subtitles, blur, seek bar, links, trimming |
| `docs/notes/billing-plans-and-accounts.md` | Plans, credits, quotas, top-ups, usage cost, accounts, roles (history in order) |
| `docs/notes/admin-and-engagement.md` | Admin app, referrals, reviews, posts, maintenance, push, FAQ |
| `docs/notes/hosting-security-and-performance.md` | Servers, measurements, security audit and open findings, deploy detail |
| `docs/notes/rendering-and-audio.md` | Server / device / GPU render, speech removal, Long video, background music |
| `docs/notes/phone-app-and-design.md` | Capacitor app, OTA, push / ads, Google / Apple sign-in, Live Activity, look, website |
| `docs/notes/new-features.md` | Text to Audio, voice clone, Story recap, Thumbnail Maker, live game |
| `docs/notes/changelog.md` | Dated history |

The notes are a dated record: where they disagree, the newer entry wins, and this file wins over the notes.
Much of it says "NOT verified" (phone, browser, Burmese wording): do not treat those as tested.

## What it is
A paid web + phone app: a short video (Chinese / Thai / English speech) becomes a copy with a Burmese voice-over,
Burmese subtitles and the original subtitles blurred. Also: Full movie / drama and Story recap modes, an editor,
and Tools (presets, Text to Audio, thumbnails, voice clone, sound library). Max video 10 min (longer is cut to the
first 10; Pro "Long video" up to 120 min in parts), upload 200 MB, results kept 14 days.

## Layout
- `backend/` FastAPI + `pipeline.py`, SQLite, in-process workers (no Redis on the live server). Admin API in `backend/admin/`.
- `frontend/` React / Vite user app (port 3000), also wrapped by Capacitor (`ios/`, `android/`).
- `admin/` separate owner dashboard (port 3001). `website/` marketing site (port 3002). `live-game/` local prototype.
- `gpu/` RunPod workers (built from GitHub `main`, so a push to `main` can rebuild them). The voice endpoint builds
  from the branch `research/open-source-models`.

## Run and test
```
cd backend && source venv/bin/activate && uvicorn main:app --port 8000   # restart after backend changes (no --reload)
cd frontend && npm run dev      # also: cd admin / cd website
```
Backend tests are offline scripts `backend/test_*.py` (backend venv). Frontend: `cd frontend && npm test`.
`TTS_PROVIDER=fake` writes a tone instead of calling a voice API. Keys live in `backend/.env` (git-ignored).

## Current product rules (detail in the notes)
- **Free plan:** sign-up is open; the admin activates it for one month (500 THB, 10 credits that expire with it). It
  runs only on the user's own Gemini key (locked after it passes), never on ours. No daily minute cap; Nara voices and
  subtitles are free, other voices and thumbnails need credits. Without activation or key, bought credits work on our
  key at normal rates. A paid plan that ends becomes a non-activated Free account; leftover plan credits are frozen.
- **Trial** accounts are the shared login with admin-set limits; only trial logins close at their end date.
- **Plus / Pro:** 2,000 / 2,300 credits a month for new assignments (older accounts may keep stored 100 / 2,000).
  Plus has no Gemini voices and never falls back to them.
- **Credits per video minute:** Nara 2 (0 on Free), Moe Moe / Ko Ko 3, GPU natural voices 4, High quality 8,
  subtitles 1; speech removal +2 on paid plans. Admin Credit prices can override these.
- **No refund once a video has started** (failed / cancelled keeps the credits). Editor: 3 free re-renders per
  video, then 40% of its credits.
- **Voices never mix** inside a video. Display names Moe Moe, Ko Ko, Hla Hla, Nwe Nwe, Zayar, Kaung; ids unchanged.
- **Text model order** starts with 3.1 Flash-Lite, with backups (`backend/text_models.py`).
- **FAQ / policy / error texts never name AI providers or quote prices** (the Gemini key screens are the exception);
  users never see raw errors.

## Conventions
- Work on feature branches. Commit or push only when asked; end commit messages with the Co-Authored-By line.
- Never commit `.env`, `data/`, uploads / outputs, model weights or voice sample audio.
- UI: use the theme tokens (no `slate-*` / `purple-*`); no backdrop-blur / transform / filter around `position: fixed`
  children; pad for the phone status bar with `var(--safe-top)` / `var(--safe-bottom)`; new text needs a Burmese entry.
- `admin/src/preset/` is a generated copy of user-app files: never edit it; add new imports to
  `admin/scripts/sync-preset.mjs` and run `npm run build` in `admin/`.
- Phone app: never return or await a Capacitor plugin object from an async function; check
  `Capacitor.isPluginAvailable` (old store builds get new web code by OTA); native changes need a new store build.
- The server has ffmpeg 6.1 and needs `google-genai` 2.x.

## Deploy
Live server: Contabo `root@13.140.249.146` (the old DigitalOcean droplet `157.230.34.59` no longer runs the app).
After every push to `main`, deploy by the steps below.
**Publish an OTA bundle only on the owner's explicit go-ahead** (steps in `docs/notes/phone-app-and-design.md`).

### Deploy to the live server (from Windows, owner's instruction 2026-11-19)
Live server = Contabo `root@13.140.249.146` (hostname `vmi3749589`), SSH key login already works from the owner's Windows PC (`ssh -o BatchMode=yes root@13.140.249.146`). The older "Hosting: DigitalOcean droplet" commands assume a Mac with `rsync`; this PC has NO `rsync`, so use tar over ssh as below. Do these steps in order, in the Bash tool (Git Bash), from the repo root:
0. **Docs-only pushes: skip the whole deploy.** List what the push changed (`git diff --name-only <last deployed commit>..HEAD`, or `git show --stat HEAD` for one commit). If EVERY changed file is documentation or a non-running example (`CLAUDE.md`, `README*`, other `*.md` / `*.txt`, `deploy/*.conf` examples, `samples/README.md`), nothing runs from them on the server: do not build, upload, back up or restart. Just say "docs only, nothing to deploy". Anything else in `backend/`, `frontend/` or `admin/` (code, requirements, package files, fonts, public assets, `.env.example`, `Dockerfile`) is NOT docs-only: deploy it. Tests (`test_*.py`, `*.test.js*`) alone also run nowhere on the server, so a push of only tests is a skip too. When a push mixes docs and code, deploy for the code.
1. **Sync:** `git fetch --prune`; make sure local `main` equals `origin/main` and the working tree is clean (pull if behind). Deploy the pushed commit, not unpushed work.
2. **Find what changed.** Backend: compare the COMMITTED content with the server, not the working tree (Windows files have CRLF, so every file looks different): `git show HEAD:backend/<f> | md5sum` vs `ssh ... "cd /opt/movie-recap/app && md5sum <f>"` for `git ls-files backend` (skip the `.wav/.mp3` files; test files, logs, `package*.json`, `elevenlabs-server.mjs`, `compare_tts*`, `emotion_test/`, `samples/` are intentionally not on the server). Frontend / admin: rebuild whenever their folders changed since the server build date (`ls -la --time-style=long-iso /var/www/movie-recap /var/www/recap-admin`); when unsure, rebuild both (cheap).
3. **Check nothing is running** (a restart kills running videos and costs users their minutes): `ssh root@13.140.249.146 "/opt/movie-recap/venv/bin/python -c \"import sqlite3;print(sqlite3.connect('/opt/movie-recap/data/app.db').execute(\\\"select status,count(*) from jobs where status in ('queued','running') group by status\\\").fetchall())\""` must print `[]`. If a video is running, do the static-site deploy only and tell the owner the backend restart is waiting (or ask).
4. **Tests:** `cd frontend && npm test` (58 tests, ~1 min). Backend offline tests (`backend/test_*.py`, run with the backend venv) when the backend changed. Stop and report on any failure; do not deploy over failing tests.
5. **Build with the real domains** (the user app falls back to `http://localhost:8000` when `VITE_API_BASE` is empty, so always set it): `cd frontend && VITE_API_BASE=https://movie-recap.bronicon.co npm run build`; `cd admin && VITE_API_BASE=https://recap-admin.bronicon.co npm run build`. If the admin build says it cannot resolve a package (e.g. `@fontsource/poppins`), run `npm ci` in `admin/` and build again.
6. **Back up the current web builds on the server:** `ssh root@13.140.249.146 "mkdir -p /opt/movie-recap/web-backup-<yyyymmdd-hhmm> && cp -a /var/www/movie-recap /var/www/recap-admin /opt/movie-recap/web-backup-<yyyymmdd-hhmm>/"` (about 230 MB; delete old backups now and then).
7. **Upload WITHOUT `--delete`** (old content-hashed `assets/` must stay so open browser pages still load; see `deploy/nginx-frontend-locations.conf`), `index.html` LAST, then fix permissions: `tar -C <app>/dist --exclude=./index.html -cf - . | ssh root@13.140.249.146 "tar -C /var/www/<site> --no-same-owner -xf -"`, then `tar -C <app>/dist -cf - ./index.html | ssh root@13.140.249.146 "tar -C /var/www/<site> --no-same-owner -xf - && chmod -R a+rX /var/www/<site>"`. Sites: `frontend` -> `/var/www/movie-recap`, `admin` -> `/var/www/recap-admin`.
8. **Backend (only if step 2 found changes, and only with no running job):** tar the changed files into `/opt/movie-recap/app/` (never touch `.env`, `data/`, `uploads/`, `outputs/`, `venv/`), `chown -R recap:recap /opt/movie-recap/app`, new Python packages: `sudo -u recap /opt/movie-recap/venv/bin/pip install -r /opt/movie-recap/app/requirements-prod.txt` then check `pip list | grep google-genai` is 2.x, then `systemctl restart movie-recap`. Look at `journalctl -u movie-recap --since '-2min'` for a clean start. A new DB column needs only the restart; a one-time role / data step is written in the section of the feature that needs it.
9. **Verify:** the `assets/*.js` named in the local `dist/index.html` is what `https://<domain>/` serves (`curl`) and answers 200 `application/javascript`; `/api/auth/me` without a token is 401 on both domains; `systemctl is-active movie-recap nginx` = active. Tell the owner what was deployed (commit, which parts), what was NOT (see below) and the backup folder name.

### Docs-only pushes
A push whose changed files are all documentation (e.g. only `CLAUDE.md`) changes nothing the server runs, so it needs no deploy; see step 0 above. This also means a deploy never has to wait for, or be repeated because of, a note added to `CLAUDE.md`.
**Never do without asking the owner first:** change Nginx (`deploy/nginx-frontend-locations.conf` still needs the owner's review: edit only with `nginx -t` first, then `systemctl reload nginx`), touch `.env` / `data/` / the database, touch the old droplet `157.230.34.59`, restart the service while a video runs, create deploy keys or CI secrets, rotate or print secrets. The native Android / iOS apps are NOT updated by this deploy (new store/native build or OTA publish needed). Report any step that failed or was skipped; never say "deployed" for something that was not verified.
