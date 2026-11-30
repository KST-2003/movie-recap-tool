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

## VoxCPM2 on nano-vllm-voxcpm, RunPod RTX 4090 (2026-11-30, measured)
Scripts: `research/runpod/setup.sh` + `nanovllm_test.py` (pod: RunPod PyTorch, torch 2.8.0+cu129, Python 3.12, flash-attn 2.8.3 prebuilt wheel
installed BEFORE `nano-vllm-voxcpm`; the script needs the `if __name__ == '__main__'` guard because the engine spawns a worker).
Model load + ready 38 s (weights already downloaded; first download ~5 GB). Burmese narrator lines, cfg 2.0, 48 kHz:
| at once | lines | audio | wall | x real time |
|---|---|---|---|---|
| 1 | 7 | 33.3 s | 4.2 s | 7.9x |
| 4 | 8 | 36.8 s | 1.7 s | 21.1x |
| 8 | 16 | 79.2 s | 2.3 s | 34.1x |
| 16 | 21 | 100.5 s | 2.0 s | 51.2x |
| 16 | 96 (video-sized) | 480.5 s | 9.6 s | 50.2x |
=> 8 min of voice in ~10 s of GPU = $0.0024 (~0.08 THB) at $0.89/h with the GPU fully busy (serverless idle/cold start NOT counted).
Compare: Azure ~16 s and ~3.6 THB per 10-min video; Gemini TTS ~246 s. Higher concurrency (32/64) not tried. Sound of the clips
(voices, emotions, same-voice across lines) still to be judged by ear; cloning through nanovllm not tried yet.

## Cloning on nano-vllm-voxcpm (2026-11-30, same pod)
`research/runpod/clone_test.py`: one designed reference clip per voice (female / male), then 7 story lines in 3 modes: A `ref_audio_latents`,
B `prompt_id` (add_prompt: reference wav + its text), C both; D angry line on the cloned voice. All 48 clips normal length (3-7 s).
Speed with cloning (C), 96 lines 16 at once: 11.6 s (female) / 10.6 s (male) wall vs 9.6 s without cloning = about 40x real time
(the printed "34 s audio / 2.9x" was a counting bug in the script: `x += await ...` lost updates; fixed). Voice-sameness by ear: pending.
Design-only (no cloning, fixed seed) sounded "a little different" line to line (owner).
**Owner listened (2026-11-30): all female clips (A, B, C) = the same person; all male = the same person. Angry lines (D) not angry enough.**
=> Cloning from ONE reference clip per voice solves the line-to-line drift of design-only. Open: stronger emotion (ideas: stronger
wording, higher cfg_value 2.5-3, emotion only with mode A so the calm reference does not anchor it, or an angry reference clip of the same voice).

## Clarity of VoxCPM2 clips (heard-back, 2026-11-30, `research/score_clips.py`)
Gemini transcribes each clip (told it is Burmese), score = similarity to the script (same method as `backend/compare_tts.py`).
68 clips average **0.979** (Gemini TTS 0.98-0.99, Azure 0.98 on the same method). Cloned mode A 0.99 (f) / 0.99 (m), B 0.99 / 0.98,
C 0.96 / 0.96 (one line misheard in each: listener or model, not checked), design-only `same_*` 0.99, voices 0.97-1.00, emotions 0.87-1.00.
=> mode A (ref_audio_latents only) = default in the serverless worker.
Note: `compare_tts.py` runs its whole comparison on import (no main guard): importing it once by mistake made ~40 real Gemini/Cloud TTS requests.
