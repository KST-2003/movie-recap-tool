"""Which Gemini text model should transcribe + translate? Same video, same prompt (gemini_dub recap mode), one model at a time.
Usage: venv/bin/python compare_text_models.py [video] [model ...]
Default: samples/recap.mp4 (8.4 min) with gemini-3.8-flash, gemini-3.1-flash-lite, gemini-3.5-flash-lite.
Writes research/text_models/<stamp>/ : <model>.json (segments + usage), summary.json, compare.html (side by side, by time).
Each model runs ALONE (GEMINI_TEXT_MODELS=<model>): no fallback, so a busy model shows as a failure instead of hiding.
Cost: real token counts x the AI Studio Standard price; "Jan 2027" doubles gemini-3.8-flash (announced), Flash-Lite unchanged."""
import html, json, os, re, sys, time, uuid
from dotenv import load_dotenv
load_dotenv()
import usage
usage.install()
import gemini_dub, subprocess

VIDEO = sys.argv[1] if len(sys.argv) > 1 else "samples/recap.mp4"
MODELS = sys.argv[2:] or ["gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
JAN = {"gemini-3.8-flash": {"in": 1.50, "out": 7.50}}
try:
    from admin import settings as S
    RATE = S.usd_thb()
except Exception:
    RATE = float(os.getenv("USD_THB", "35"))
OUT = os.path.join("..", "research", "text_models", time.strftime("%Y%m%d-%H%M%S"))
os.makedirs(OUT, exist_ok=True)
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", VIDEO],
                           capture_output=True, text=True).stdout.strip())
mins = dur / 60

FOREIGN = re.compile(r"[฀-๿一-鿿぀-ヿ가-힯]")   # Thai, CJK, kana, Hangul inside Burmese text
LITERARY = re.compile(r"(သည်|၏|သဖြင့်|၍|သော)")


def checks(segs):
    text = [s["translated_text"] for s in segs]
    covered = sum(max(0.0, s["end"] - s["start"]) for s in segs)
    chars = sum(len(t) for t in text)
    return {"lines": len(segs), "chars": chars, "covered_s": round(covered, 1), "cps": round(chars / covered, 1) if covered else 0,
            "foreign_script_lines": sum(1 for t in text if FOREIGN.search(t)),
            "literary_words": sum(len(LITERARY.findall(t)) for t in text),
            "first_start": round(segs[0]["start"], 1) if segs else None, "last_end": round(segs[-1]["end"], 1) if segs else None}


summary, runs = [], {}
for model in MODELS:
    os.environ["GEMINI_TEXT_MODELS"] = model
    job = f"cmp-{model}-{uuid.uuid4().hex[:6]}"
    usage.start(job)
    print(f"\n=== {model} ===", flush=True)
    t0 = time.time()
    row = {"model": model}
    try:
        lang, segs = gemini_dub.dub(VIDEO, "my", retries=3, max_seconds=dur + 2.0)
        row.update(ok=True, source_language=lang, **checks(segs))
        runs[model] = segs
    except Exception as exc:
        row.update(ok=False, error=str(exc)[:300])
        segs = []
    row["seconds"] = round(time.time() - t0, 1)
    u = usage.snapshot(job)
    row["usage"] = u
    now = usage.cost_thb(u, usd_thb=RATE)
    table = usage.prices(); table.update({k: {**table.get(k, {}), **v} for k, v in JAN.items()})
    jan = usage.cost_thb(u, table=table, usd_thb=RATE)
    row["thb_now"], row["thb_jan2027"] = round(now["thb"], 3), round(jan["thb"], 3)
    row["thb_per_min_now"], row["thb_per_min_jan2027"] = round(now["thb"] / mins, 3), round(jan["thb"] / mins, 3)
    other = [m for m in u if m != model]
    if other:
        row["note"] = f"also called: {other}"
    summary.append(row)
    json.dump({"row": row, "segments": segs}, open(os.path.join(OUT, f"{model}.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in row.items() if k != "usage"}, ensure_ascii=False), flush=True)

json.dump({"video": VIDEO, "duration_s": dur, "usd_thb": RATE, "runs": summary}, open(os.path.join(OUT, "summary.json"), "w"),
          ensure_ascii=False, indent=1)

# side by side: rows on the first model's timeline, other models' lines that START inside that window
base = next((m for m in MODELS if m in runs), None)
rows = []
if base:
    bs = runs[base]
    for i, s in enumerate(bs):
        a, b = s["start"], (bs[i + 1]["start"] if i + 1 < len(bs) else dur + 1)
        cells = [" ".join(x["translated_text"] for x in runs[m] if (a <= x["start"] < b) or (i == 0 and x["start"] < a))
                 if m != base else s["translated_text"] for m in MODELS if m in runs]
        rows.append(f"<tr><td class=t>{a:.1f}</td><td class=src>{html.escape(s['source_text'])}</td>"
                    + "".join(f"<td>{html.escape(c)}</td>" for c in cells) + "</tr>")
head = "".join(f"<th>{m}</th>" for m in MODELS if m in runs)
stats = "".join(
    f"<tr><td>{r['model']}</td><td>{'ok' if r.get('ok') else 'FAILED: ' + html.escape(r.get('error', ''))}</td><td>{r['seconds']}</td>"
    f"<td>{r.get('lines', '')}</td><td>{r.get('foreign_script_lines', '')}</td><td>{r.get('literary_words', '')}</td>"
    f"<td>{r['thb_per_min_now']}</td><td>{r['thb_per_min_jan2027']}</td></tr>" for r in summary)
page = f"""<!DOCTYPE html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Translation models: {html.escape(os.path.basename(VIDEO))}</title><style>
body{{font-family:system-ui,'Noto Sans Myanmar',sans-serif;margin:16px;color:#222}} table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ddd;padding:6px;vertical-align:top;font-size:14px}} th{{background:#f3effc;position:sticky;top:0}}
td.t{{color:#888;white-space:nowrap}} td.src{{color:#666;font-size:12px;max-width:220px}}</style></head><body>
<h2>Same video, same prompt: {html.escape(os.path.basename(VIDEO))} ({dur:.0f} s)</h2>
<p>Text model cost only (transcribe + translate), in THB per video minute at {RATE} THB/USD. Voice cost is separate.</p>
<table><tr><th>Model</th><th>Result</th><th>Seconds</th><th>Lines</th><th>Lines with Thai/Chinese letters</th><th>Bookish words</th>
<th>THB/min now</th><th>THB/min from Jan 2027</th></tr>{stats}</table><h3>Side by side</h3>
<table><tr><th>Time</th><th>Source ({base})</th>{head}</tr>{''.join(rows)}</table></body></html>"""
open(os.path.join(OUT, "compare.html"), "w").write(page)
print(f"\nDONE -> {OUT}", flush=True)
