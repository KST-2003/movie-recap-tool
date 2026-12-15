# Speed and quality plan, round 1 (2026-12-15)

Branch `research/speed-quality-plan`. Scripts in `bench/`, raw results in `bench/results/`. Measured on the owner's **M2 Air, 8 GB**
(nothing was run on the live server). Numbers marked *estimate* were not measured.

Reference clips:
- **A** RedNote link `6ac21ec5…` (fetched by our `link_fetch.py` in 12 s): 3:46, 720×1280 (9:16), Chinese narration, **Chinese
  subtitles burned in**, RedNote logo + "AI generated" notice on screen.
- **B** owner's file `2569-12-14 8.55.46 PM.mp4`: 24:39, 1920×960, 307 MB, **Korean** drama with **Burmese subtitles burned in**.
  Above our 200 MB / 10 min upload limits, so the app would use its first 10 min; a 10-min cut (124 MB) was used for B10.

Paid calls made (owner approved 2026-12-14): Gemini transcribe + translate of A twice (5 requests each), one full recap job on A
(~5 + ~3 fit / rewrite requests), and two attempts at B10 in full mode (speaker pass 1 request + 12 chunks each; both hung, see 1.3).
No GPU endpoint call, no TTS call (fake voice).

## 0. What the code already does (corrects the task's assumptions)

| Assumption | Current code |
|---|---|
| Separation blocks the job | It runs **in a parallel thread** from the start (`pipeline.py` ~l.956), joined before render. Free plan: Spleeter ONNX on our CPU; paid: Demucs on the RunPod GPU, Spleeter as fallback. |
| Story mode is limited by the Gemini TTS quota | **Story mode voices with Nara on our CPU** (Apache-2.0): no requests, no quota. Since 2026-12-14 Standard is Nara-only too. The Gemini TTS quota only matters for **High quality** voices. |
| Fewer TTS requests needs building | `bulk_tts.py` + `TTS_BULK=1` (default) already speak up to 12 lines / 1,800 chars per request and cut by silence + duration model, falling back to one request per line. |
| Links need adding | `link_fetch.py` already fetches RedNote / YouTube / TikTok. |

## 1. Where the time goes

### 1.0 Live server, last 30 days (read-only journal, 2026-12-15)
Server: 8 cores, 23 GB RAM (17 GB free), deno present for yt-dlp. **208 finished jobs: median 282 s for a median 194 s video
(1.44× the video length; 90th percentile 2.8×).**

| Stage | Runs | Median s | 90th pct s | Max s |
|---|---|---|---|---|
| **FFmpeg render** (server render) | 116 | **190** | **508** | 737 |
| Subtitle detection | 192 | 54 | 135 | 280 |
| Transcribe + translate | 217 | 44 | 139 | 938 |
| Voice-over (all engines) | 191 | 31 | 139 | 385 |
| Nara native speed | 81 | 29 | 77 | 175 |
| Voice track (device render) | 92 | 23 | 71 | 162 |
| Fit translation to timing | 178 | 17 | 53 | 384 |
| Pre-fit translation | 182 | 8 | 19 | 257 |

**Top 3 bottlenecks (live):** 1) **render, ~1× the video length** (libx264 `veryfast`, `RENDER_WORKERS=1` by default, so one
segment at a time on 8 cores); 2) **subtitle detection, 54 s median**, before transcription can use the band; 3) **transcription's slow
tail** (six runs took 300-938 s). Separation never shows up (it runs in parallel and has room on 23 GB).
Transcription failures (15): Google-side 503 / 504 (7), "location not supported" (4, 2026-11-18), billing problem (4, 2026-12-09).
No endless hang on the server, unlike the Mac run in 1.3, but the slow tail is real.

### 1.1 Recap job on clip A (real Gemini, fake voice, `bench/time_stages.py`)
Total **65 s for a 226 s video** (budget 324 s). Upload 0.7 s.

| Stage | Seconds | Note |
|---|---|---|
| Subtitle detection (blur band + timing scan) | **17.8** | RapidOCR text detector; runs before transcription starts |
| Transcribe + translate (Gemini, 5 chunks in parallel) | 14.7 | scene cuts ran alongside |
| Pre-fit translation (shorten long lines) | 4.7 | 1-2 text requests |
| Voice-over | 1.6 | fake tone. Nara real: ~51 s per 8.4 min of recap measured earlier → *estimate* ~20 s here |
| Fit translation to timing | 12.3 | rewrite + re-voice rounds |
| Separation (Spleeter, parallel thread) | 8.5 | hidden behind the stages above, costs no wall time |
| FFmpeg render | **26.7** | biggest single stage |

**Top 3 bottlenecks (clip A, Mac):** render 27 s (41%), subtitle detection 18 s (27%), transcribe + translate 15 s (23%), with fit
next at 12 s. With a real Nara voice, voicing would be about as big (*estimate* 20 s). On the live server (fewer, slower cores,
shared), render and detection, which use the CPU, will weigh more; transcription, which is network-bound, will not. To confirm with
the server's journal (`pipeline_stage` already prints `[stage] DONE in Xs` for every real job).

### 1.2 Separation (Spleeter ONNX, CPU, 1 thread)
| Audio | Time | × real time | Peak memory |
|---|---|---|---|
| A, 226 s | 8.5 s (twice) | 27× | 0.64 GB |
| B, 60 s pieces | 2.5 s each | 24× | |
| B, 180 s / 300 s | 6.4 s / 11.2 s | 27-28× | |
| B10, 600 s | 20.9 s (one run); **922 s** (another run) | 29× / 0.65× | |
| B, 1,479 s | **953 s** (and > 600 s on a second try, stopped) | 1.55× | 0.84 GB |

Healthy speed is ~25-29× real time, so a 10-min video takes ~20 s: **not a bottleneck at normal lengths**. But two long runs were
40× slower. The work is linear, so this is most likely memory: decoded audio is a float32 memory-mapped file (~210 MB for 10 min,
~520 MB for 25 min, **~2.5 GB for a 120-min Long video**), read with scattered lookups; on a Mac with 8 GB that was swapping hard
(4 GB swap in use), its pages go in and out of compression. **Risk for Long video on a small server.** Fix (S): read the audio in
sequential blocks instead of gathering frames from the whole memmap. Must be checked on the server (its RAM is an open question).
Demucs on the GPU: 18 s for 15 min on a 4090 (earlier note); not re-run (billed).

### 1.3 A hang found in full mode (clip B10)
Both full-mode runs on B10 hung in **Transcribe + translate**: the whole-film speaker pass finished (3 speakers, 95 turns), then 6
chunk workers sat **blocked in an SSL read for 28 min** with 0 CPU, though the client has a 180 s timeout. `gemini_dub.dub()` accepts
`timeout_seconds=600` but **never uses it**, and `pool.map` waits with no deadline; the job's time limit is only checked between
stages. If this happens on the server, a video sits at "Transcribing" until a restart. Not reproduced on clip A (5 chunks). Could be
this Mac's network; still worth a guard (S): a deadline on the chunk pool + a retry of only the timed-out chunk. Before that, check the
live journal for `Transcribe + Translate` taking > 10 min.

### 1.5 Render test on the live server (owner approved, 2026-12-15)
A real 10-min render job (clip B10, 150 voice lines, 151 scenes, manual blur box, watermark blur, captions, separated background,
1440×720 output) was captured locally without paid calls (`bench/render_capture.py`, fake transcript and voice) and rendered on the
server by `bench/render_run.py` in a scratch folder, in a separate process (no restart, no setting changed, folder deleted after).

| `RENDER_WORKERS` | Wall time | vs 1 | CPU time used | Peak memory per ffmpeg |
|---|---|---|---|---|
| 1 (code default) | 793 s | — | 1,937 s (~2.4 of 8 cores busy) | 370 MB |
| 2 | 556 s | −30% | 1,962 s | 332 MB |
| **3** | **352 s** | **−56%** | 1,429 s | 310 MB |

**Correction (2026-12-15):** the live server ALREADY runs `RENDER_WORKERS=3`: the line has been in its `.env` since 2026-12-07 and
`config.py` loads it (checked: the app sees 3). "1" is only the code default. Live server renders since then (only 8; most videos now
use device render) are not faster: render / video length 0.95 median vs 0.8 before. A video rendering ALONE gains 56% (table), so the
live renders look slower, but **not because videos compete for the CPU** (second correction, same day): of those 8 server renders,
7 ran with no other stage of any video running at the same time, and the 8th overlapped only a phone render's sound track. A cap at 2
also exists in effect already: with `RENDER_GPU=auto` (default) and `RENDER_GPU_ENDPOINT_ID` set on the live server, a 3rd render at
once goes to the GPU render worker (`RENDER_GPU_BUSY=2`); the journal has no "GPU render:" line in 30 days, so it never happened.
The 0.95 vs 0.8 gap is more likely the videos themselves (8 renders, unknown size / blur / captions); not measured.
Caveat: a user's video started near the end of the workers=1 run, so the baseline is a little high; 2 and 3 ran with the server idle.

**Encoder preset test (2026-12-15, owner approved, same job, 3 workers, server idle, no user job in the window):**

| Preset | Wall | CPU (ffmpeg) | File size | Look vs veryfast |
|---|---|---|---|---|
| veryfast (today) | 492.8 s | 1,922 s | 74.1 MB | - |
| superfast | 410.4 s | 1,489 s | 139.5 MB | SSIM 0.991, PSNR 45.2 dB (same to the eye) |

superfast is 17% faster but its files are **1.9× bigger** (same CRF; superfast skips more compression work per frame,
so it compresses less), which costs users download time and mobile data and costs us disk. Not worth it: **keep veryfast.**
The same veryfast job took 352 s yesterday and 493 s today on an idle server (CPU time 1,429 s vs 1,922 s for the same work):
the VPS's CPU speed varies run to run by ~40%, larger than the preset gain, so single-run render numbers here are rough.

### 1.4 Not measured yet
Full-mode stage times for a 10-min video (blocked by 1.3), a real Nara voice-over time on the same clips, and the live server.
This Mac was unreliable for timing at times (every ffmpeg start took ~8 s during the thumbnail run).

## 2. Subtitles before speech-to-text

### 2.1 Burned-in subtitles (OCR) — measured on clip A
`bench/ocr_transcript.py`: find the band (existing `detect_text_regions`), crop just the band with ffmpeg at 2 fps, read it with
RapidOCR, merge repeated reads, start/end from first/last frame.

| Method | Time for 226 s | × real time | Lines |
|---|---|---|---|
| Full OCR (detect + recognise) per frame, 2 fps | 147 s | 1.5× | 143 |
| Same, skip unchanged frames | 136 s | 1.7× | 143 |
| **Recognition only on the known band, 2 fps** | **12.9 s** (5.3 band + 7.6 read) | **17.6×** | 142 |
| Recognition only, 4 fps | 21 s | 10.8× | 143 |

Recognition-only differs from full OCR on 0.66% of characters, almost all stray symbols (—, ■) plus one 竟→竞 confusion.
2 fps is enough.

**Accuracy against Gemini.** The burned-in text is the creator's own script; I spot-checked it against frames, but it is **not a
hand-checked 2-minute reference** (I can't certify every character). Gemini's Chinese `source_text` differs from the OCR text on
**5.5%** of characters, and the differences are Gemini mishearing: 渔船 (fishing boat) → 愚蠢 (stupid), 阿耀 (a name) → 啊,
债 → 代, 渔夫 → 父, 她 ↔ 他 (she / he), 补网 → 捕网, and a phrase invented (买药 → 给自己治病). These errors carry into the Burmese.
**OCR's errors here are ~10× fewer.**
Timing: median start difference between OCR lines and Gemini segments 0.5 s, 90th percentile 6.5 s (Gemini merges several subtitle
lines into one segment).

**Speed:** about the same as Gemini on this clip (13 s vs 15 s). Subtitles-first is a **quality** win, not a speed win, and it needs
a text-only Gemini call for the translation anyway (*estimate*: 3-6 s for 10 min of lines).

**Where it doesn't work:**
- **Clip B has Burmese subtitles. RapidOCR (PP-OCR) can't read Burmese**, and our band detector returned `subtitles: None` for B, so
  **those Burmese subtitles would not be blurred**. A real quality gap for re-uploaded fan-subbed dramas. Fix options: detect the
  band by layout/stability instead of reading text, and let the user drag the box (the manual blur box already exists).
- Already Burmese-subtitled source = the translation is done. A tool that OCRs Burmese would need a different model. Tesseract has
  `mya` (Apache-2.0); not tested.
- Scene text inside the band, two-line subtitles, mixed zh/en: not hit on clip A.

**Speaker labels** still need sound: keep the existing whole-film `diarize_full` pass (1 request, runs in parallel); map each OCR line
to the speaker turn that overlaps it.

**Effort:** M (wire OCR text as the transcript when the band read is confident; fall back to Gemini audio per chunk when it's not).
Licence: RapidOCR / PP-OCR models Apache-2.0. Cost: CPU only.

### 2.2 Platform subtitles from links
Tested with the owner's YouTube link `z5leap4DS6Q` (35:22, an **English narrated movie recap**, not a Chinese drama), from the Mac:
- No uploaded subtitles; **YouTube auto-captions** in the original language (`en-orig`) plus machine-translated tracks (incl. `my`,
  `zh-Hans`).
- `en-orig` for all 35 min downloaded in **2.4 s**, clean and punctuated (names right: "a geologist named Ish…"). For English speech this
  can replace speech-to-text entirely; only translation remains (text-only Gemini call).
- Asking for a second, translated track gave **HTTP 429 at once**: request only the original-language track, one request per video.
- RedNote (clip A) has no subtitle track; its text is burned in, so OCR is the path there.
- Not tested from the server: YouTube blocks data-centre addresses for downloads already (note in `link_fetch.py`); a caption request
  may hit the same block. deno is installed on the server.
Effort S (add `writeautomaticsub` for the source language to the existing yt-dlp call, parse VTT, de-duplicate the rolling lines).
Auto-captions in Chinese are weaker than English ones; use them only when OCR finds no band.

### 2.3 Token and money savings
Gemini bills audio at ~32 tokens/s: 10 min = ~19,200 audio tokens = **~$0.01** at 3.1 Flash-Lite ($0.50/M audio in, `usage.py`).
The same lines as text: ~2-3k tokens (*estimate*), ~$0.0007. **Saving ~1 US cent per 10 min**: not a reason by itself.

## 3. Fewer TTS requests in story mode
Story mode uses Nara (CPU), so **there are no TTS requests to save** there. For High quality (Gemini) voices in recap / full,
`TTS_BULK` already groups up to 12 lines. Not measured this round (needs ~40 paid TTS requests; and is it still worth it? see
questions). *Estimate*: 35 lines = 35 requests unbatched, 3 at 12 lines each; at 100 requests/day/model, ~3 vs ~33 videos a day.
Known risks as batches grow: one bad split re-does the whole batch; styled lines must stay alone (`plan_batches` already does this);
pace drift on long requests; an edit invalidates the batch's cache.

## 4. Thumbnail — DROPPED (owner, 2026-12-15: the samples looked awful)
Kept for the record only; not in the top 5.
`bench/thumb_samples.py` made 3 samples from clip A in 9:16 and 16:9 (images kept out of the repo, in the session scratch folder,
because they are another creator's frames).
- **Burmese title rendering works**: Noto Sans Myanmar Bold via Pillow + libraqm (raqm present in the local venv; **check on the
  server**), thick black stroke, yellow / white lines, readable at phone size. Fonts: Noto Sans/Serif Myanmar and Padauk, all
  **OFL-1.1**: commercial use and use in images allowed.
- Frame pick (sharpness × brightness) found good, well-lit frames. Our OpenCV build has no face detector; a small one (YuNet,
  Apache-2.0) would help choose faces.
- Problems seen: the **source's RedNote logo, creator avatar and "AI generated" notice stay in the picture** (crop / blur the
  watermark boxes we already detect); in 16:9 the **Chinese subtitle band shows below the title** (place the title block exactly over
  the detected band); a 9:16 source made into 16:9 is weak (blurred sides): use 16:9 only for 16:9 sources.
- Image-model backgrounds: not tested (no need while frames work; pricing and terms to check only if wanted).
- **First 3 s of the video:** easy (S), a still scene at the start in `recap_engine.render`.
- Effort for the feature: S-M. Cost: 0.

## Ranked top 5 (updated 2026-12-15 with live numbers and the owner's answers)

| # | Change | Gain (measured where possible) | Effort | Cost |
|---|---|---|---|---|
| 1 | **Render: nothing to change now.** `RENDER_WORKERS=3` is on and a 3rd render at once already goes to the GPU worker. `superfast` tested: 17% faster but files 1.9× bigger, so kept `veryfast` | Alone: 352 s vs 793 s for 10 min (measured, already live) | - | 0 |
| 2 | **Detect and blur Burmese burned-in subtitles** (band found by layout / stability, not by reading Chinese text) | Owner: users do bring Burmese-subtitled dramas. Clip B's Burmese subtitles were **not detected at all**, so they'd stay visible under our Burmese captions | M | 0 |
| 3 | **Source text from subtitles, not from listening**: YouTube original-language captions when present (2.4 s for 35 min, English clean), else OCR of burned-in Chinese subtitles (recognition-only, 2 fps), else Gemini audio | Chinese: ~10× fewer source-text errors (0.7% vs 5.5% on clip A); English YouTube: no speech-to-text at all | S (captions) + M (OCR) | 0 |
| 4 | **Transcription tail guard**: a deadline per chunk, retry only the slow chunk on the backup model; use the unused `timeout_seconds` | Six live runs took 300-938 s; one Mac run hung 28 min | S | 0 |
| 5 | **Faster subtitle detection**: recognition-only on the known band (17× faster in the OCR bench) / fewer samples | Detection is the 2nd-biggest live stage (median 54 s, p90 135 s) | S-M | 0 |

Dropped: thumbnails (owner, 2026-12-15). Not urgent: Spleeter memory (the server has 23 GB).

## Open questions for the owner
1. (Answered 2026-12-15) Cap renders at 2: already in effect through the GPU overflow; renders ran alone anyway. No code change.
2. Burmese-subtitled sources: when the source already has **Burmese** subtitles, should the app (a) blur them and dub as today, or
   (b) **read them and use them as the script** (no translation; needs a Burmese OCR such as Tesseract `mya`, Apache-2.0, untested)?
3. YouTube from the server: OK to try one caption-only request from the server to see whether YouTube blocks it?
4. Is **High quality** (Gemini voice) used enough for the TTS quota to matter now that Standard and Story are Nara? If yes, I'll run
   the batch-size test (~40 paid TTS requests).
5. Deferred (budgets): local speech-to-text / speaker detection on a GPU; our own Burmese voice from a contracted voice actor;
   a "copy prompt / paste answer" ChatGPT mode.
