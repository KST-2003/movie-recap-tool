"""Offline: zoom, auto zoom and border (owner, 2026-12-04) in the server render, the device plan, upload params and presets.
A test picture with a red frame line 10 px from each edge is rendered and read back. Run: python test_zoom_border.py"""
import os, subprocess, tempfile
import numpy as np
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=f"{tmp}/data", UPLOAD_DIR=f"{tmp}/up", OUTPUT_DIR=f"{tmp}/out", DATABASE_URL=f"sqlite:///{tmp}/t.db")
import recap_engine as r  # noqa: E402
import presets  # noqa: E402
bad = 0
def ok(c, m):
    global bad
    print(("ok   " if c else "FAIL ") + m, flush=True); bad += 0 if c else 1

W, H = 320, 480
src = f"{tmp}/src.mp4"   # gray picture with a 4 px red line 10 px inside every edge
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=gray:s={W}x{H}:r=25:d=20", "-f", "lavfi", "-i", "sine=duration=20",
                "-vf", "drawbox=x=10:y=10:w=iw-20:h=ih-20:color=red:t=4", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", src], check=True)

def frame(path, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(int)

def red_col(img, y=H // 2):   # first column from the left where the red line is
    row = img[y]
    hits = [x for x in range(W // 2) if row[x][0] > 150 and row[x][1] < 90]
    return hits[0] if hits else None

def render(name, length=20.0, **kw):
    out = f"{tmp}/{name}.mp4"
    fx = r.EffectOptions(captions=False, source_audio=True, **kw)
    r._render_single(src, [{"start": 0.0}], [r.Scene(0.0, length, out_len=length)], fx, out, tmp, name)
    return out

plain = render("plain")
ok(abs(red_col(frame(plain, 1)) - 10) <= 1, f"plain: red line at x=10 ({red_col(frame(plain, 1))})")
z = render("zoom", zoom=1.25)
x = red_col(frame(z, 1))
ok(x is None, f"zoom 1.25: the line (would be at x=-27) is pushed out of the picture ({x})")
z2 = render("zoom2", zoom=1.05)
exp = W / 2 + (10 - W / 2) * 1.05
ok(abs(red_col(frame(z2, 1)) - exp) <= 2, f"zoom 1.05: line at ~{exp:.0f} ({red_col(frame(z2, 1))})")
a = render("auto", auto_zoom=True)
x0, x8 = red_col(frame(a, 0.0)), red_col(frame(a, 8.0))
ok(abs(x0 - 10) <= 1 and x8 is not None and x8 < 4, f"auto zoom: no zoom at 0 s, 1.08x at 8 s ({x0} -> {x8}; the line at x={W/2 + (10 - W/2) * 1.08:.0f} is off the left)") if x8 is None or x8 < 4 else ok(False, f"auto zoom at 8 s: {x8}")
ok(abs(r.zoom_at(r.EffectOptions(auto_zoom=True), 8) - 1.08) < 1e-9 and r.zoom_at(r.EffectOptions(zoom=1.5), 3) == 1.5, "zoom_at: 1.08 at the top of the wave, fixed zoom without auto")
b = render("border", border_frac=0.05, border_color="#00ff00")
img = frame(b, 1)
bw = round(0.05 * min(W, H))
ok(img[H // 2][bw // 2][1] > 200 and img[H // 2][bw // 2][0] < 80 and img[bw // 2][W // 2][1] > 200, f"border: green {bw} px frame on the edges")
ok(img[H // 2][bw + 4][1] < 200, "...and the picture just inside it is not green")
# the device plan carries the same values
info = {"width": W, "height": H, "fps": 25}
plan = r.device_plan(info, [r.Scene(0, 5, out_len=5)], r.EffectOptions(zoom=1.3, auto_zoom=True, border_frac=0.05, border_color="#123456", captions=False), [], 5)
ok(plan["zoom"] == 1.3 and plan["auto_zoom"] and plan["border"] == {"px": bw, "color": "#123456"}, f"device plan: zoom / auto / border ({plan['zoom']}, {plan['border']})")
ok(r.device_plan(info, [r.Scene(0, 5, out_len=5)], r.EffectOptions(captions=False), [], 5)["border"] is None, "device plan: no border by default")
# presets keep them, bad values dropped
st = presets.clean_settings({"zoom": 1.4, "autoZoom": True, "border": 0.03, "borderColor": "#ff0000"})
ok(st == {"zoom": 1.4, "autoZoom": True, "border": 0.03, "borderColor": "#ff0000"}, "presets store zoom, auto zoom, border, colour")
ok(presets.settings_from_params({"zoom": 1.2, "auto_zoom": True, "border": 0.02, "border_color": "#000000"}).get("borderColor") == "#000000", "previous settings carry them")
print("ALL OK" if not bad else f"{bad} FAILED"); raise SystemExit(1 if bad else 0)
