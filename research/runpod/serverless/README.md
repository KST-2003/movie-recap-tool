# VoxCPM2 serverless worker (research, NOT used by the app)
One job = all lines of one video, voiced 16 at a time, each line cloned from one reference voice (mode A by default).
Files: `Dockerfile` (model baked in), `handler.py` (worker), `voices/` (reference clips: `<id>.wav` + `<id>.txt` = its exact words;
`test_female` / `test_male` = the designed voices from `clone_test.py`), `call_endpoint.py` (timing client, runs on the Mac).

## Deploy (RunPod builds the image from GitHub: the Mac cannot build a 15 GB x86 GPU image quickly)
1. Push this branch to GitHub (needs the owner's OK).
2. RunPod -> Serverless -> New Endpoint -> **GitHub repo** (connect GitHub once) -> this repo + branch `research/open-source-models`,
   Dockerfile path `research/runpod/serverless/Dockerfile` (RunPod builds from the repo root: COPY paths in the Dockerfile start there). First build ~20-40 min.
3. Endpoint settings: GPU **24 GB** (RTX 4090 / L4 / A5000 class; NOT 16 GB), **Active workers 0**, Max workers 1 (2 later),
   Idle timeout 120 s, **FlashBoot on**, Execution timeout 600 s, Container disk 30 GB.
4. Settings -> API Keys -> create a key. On the Mac:
   `RUNPOD_API_KEY=... RUNPOD_ENDPOINT_ID=... python3 call_endpoint.py 3`
   Run 1 = cold start (worker boots + loads model), runs 2-3 = warm. Then wait > idle timeout and run once more (FlashBoot start).
## What to record
cold-start seconds, warm seconds per 96 lines, the billed seconds in RunPod's usage page -> THB per 10-min video; clips sound right.
