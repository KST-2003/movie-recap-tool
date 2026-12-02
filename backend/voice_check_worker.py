"""Helper process for voice_check.py: loads freococo/myanmar_asr (Apache-2.0, 23.8M-parameter Conformer CTC, PyTorch) ONCE and transcribes
the files it is sent. Run by voice_check with VOICE_CHECK_PYTHON (a Python that has torch + torchaudio: the app's own environment does
not need them). Protocol: one JSON object per line on stdin {"id", "path"} -> one per line on stdout {"id", "text"} or {"id", "error"}.
The first stdout line is {"ready": true} once the model is loaded. Uses the model's own transcribe.py from VOICE_CHECK_MODEL_DIR."""
import json
import os
import sys


def main() -> int:
    model_dir = sys.argv[1] if len(sys.argv) > 1 else os.getenv("VOICE_CHECK_MODEL_DIR", "")
    sys.path.insert(0, model_dir)
    import torch
    torch.set_num_threads(max(int(os.getenv("VOICE_CHECK_THREADS", "1")), 1))
    from transcribe import BurmeseASR
    asr = BurmeseASR(model_dir=model_dir, device="cpu")
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        try:
            out = {"id": req.get("id"), "text": asr.transcribe(req["path"])}
        except Exception as exc:
            out = {"id": req.get("id"), "error": str(exc)[:200]}
        print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
