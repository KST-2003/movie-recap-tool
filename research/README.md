# Research: open-source replacements for paid AI (branch `research/open-source-models`)

Goal: same quality, far lower cost per video and no daily request caps. Nothing here is used by the app.

## What costs money today (from CLAUDE.md, 30 days before 2026-11-16)
Gemini text (transcribe + translate + pre-fit/fit + casting) ~ half of AI cost (108.7 of 210.9 THB); Azure voice 91.2 THB;
Gemini voice ~11 THB but capped at 100 requests/day/model; Contabo server $26.70/month. Measured ~0.84 THB per video minute.

## Candidates
| Step | Candidate | Licence | Status |
|---|---|---|---|
| Transcribe | Qwen3-ASR 0.6B / 1.7B (+ Qwen3-ForcedAligner for timestamps) | Apache-2.0 | **Tested on the Mac, see below** |
| Voice | VoxCPM2 (OpenBMB, 2B, 30 languages incl. Burmese, cloning) | Apache-2.0 | Needs a GPU: Colab notebook ready |
| Voice (other) | MyanmarTTS (CC0), SagaPyaw / nara-mini (check licence) | | not tried |
| Voice (avoid) | edge-tts (free Edge voices = our Azure voices) | Microsoft ToS: commercial use not allowed | rejected |
| Translate | open LLMs are weak in Burmese (papers) | | keep Gemini; try Gemini **Flex** (50% off, same API) |

## Results
**Qwen3-ASR-0.6B on `docs/30sec.mov` (Thai), M2 Air 8 GB, MPS fp16 (2026-11-26):** language detected as Thai, 30.5 s in 10.4 s
(0.34x real time; model load 51 s). Text matches the real Thai almost word for word (same sentences as `gemini_dub.DEFAULT_EXAMPLES`);
errors: "อย่างเอร็ดอร่อย" -> "ยางอร่อยอร่อย", one garbled phrase near the end ("คัมดูถูก"). Timestamps (aligner) not tested.
Chinese not tested yet.

**VoxCPM2 on the Mac: does not fit.** Loading on MPS needs > 9 GB (out of memory at 9.05 GiB); the 5 GB download plus swap nearly
filled the disk (928 MB left), so the model + its venv were deleted again. Test it on a GPU instead:
`research/voxcpm_colab.ipynb` (free Colab T4: Runtime -> T4 GPU -> Run all; downloads `voxcpm_test.zip`), or on a rented GPU with
`tts_voxcpm.py`. Score the clips with `score_heard.py` (same heard-back method as `backend/compare_tts.py`; Gemini/Cloud scored 0.86-0.99
on lines 0-3).

**Gemini Flex (2026-11-26, `flex_test.py`, same 30 s Thai clip, `gemini_dub.dub`):** Google confirmed the tier
(`x-gemini-service-tier: flex`). Burmese about the same as standard (same meaning/style, small word differences). But standard took
14 s, Flex 197 s (one call 105 s + two 503 "high demand" retries), and an earlier Flex run failed completely. Not usable for live
videos as is; idea only: try Flex with a ~20 s timeout, then standard.

**VoxCPM2 on the Mac CPU (2026-11-26): also fails.** On MPS the library forces float32 (bf16 glitches there, `pick_runtime_dtype`);
on CPU it keeps bf16 and loaded, but 8 GB RAM + swap filled the disk to 0 GB free before the first line was spoken. Stopped and deleted
(model + venv). Conclusion: this Mac cannot test VoxCPM2; needs a GPU (free Colab/Kaggle when available, or a short paid rental).

## Files
`lines.py` test lines (0-3 = compare_tts lines, 4-6 = approved translation), `asr_qwen.py`, `tts_voxcpm.py`, `score_heard.py`,
`voxcpm_colab.ipynb` (Colab or Kaggle), `flex_test.py`. Python environments `venv-asr/` (qwen-asr, torch) and `venv-tts/` are git-ignored.
