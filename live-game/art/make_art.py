#!/usr/bin/env python3
"""Draws the Kick or Fall art (Recat cats + pit background) as SVG, then renders PNGs.

Run:  python3 make_art.py            (needs `rsvg-convert`: brew install librsvg; falls back to headless Google Chrome)
      python3 make_art.py --fx       only the effect art (shield, sparkle, heart, impact, gift icons)
Edit the shapes or TEAMS below and run again to change the art.
"""
import random
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SVG_DIR, PNG_DIR = HERE / "svg", HERE / "png"

INK, FUR, SHADE = "#3d1466", "#fdf9ff", "#e9defa"
PINK, BLUSH, MOUTH = "#ff8da3", "#ff9db0", "#d93a5b"
TEAMS = {"red": ("#ff4d6d", "#c92a4b"), "blue": ("#38a3ff", "#1d6fd1")}
POSES = ("idle", "charge", "kick", "fall", "victory")


def path(d, fill=FUR, stroke=INK, w=18, extra=""):
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{w}" '
            f'stroke-linejoin="round" stroke-linecap="round" {extra}/>')


def ellipse(cx, cy, rx, ry, fill=FUR, stroke=INK, w=18, extra=""):
    return (f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{w}" {extra}/>')


def limb(d, w=62):
    """A round-ended arm or leg: ink stroke underneath, fur stroke on top."""
    return path(d, "none", INK, w + 18) + path(d, "none", FUR, w)


def toes(x, y):
    return "".join(path(f"M{x+o} {y+10} l0 20", "none", "#c9b4ea", 8) for o in (-14, 12))


def paw_pads(x, y):
    s = ellipse(x, y + 10, 24, 20, PINK, "none", 0)
    for dx, dy in ((-27, -17), (0, -28), (27, -17)):
        s += ellipse(x + dx, y + dy, 10, 11, PINK, "none", 0)
    return s


def tail():
    d = "M380 800 C250 850 160 760 190 660 C205 610 265 615 268 665"
    return path(d, "none", INK, 100) + path(d, "none", FUR, 80) + path(
        "M195 650 C210 615 262 620 266 662", "none", SHADE, 62)


def body():
    return (path("M395 540 C332 615 318 765 352 832 C392 885 608 885 648 832 C682 765 668 615 605 540 Z")
            + path("M620 640 C648 710 648 785 628 828", "none", SHADE, 22))


def collar(team):
    main, dark = TEAMS[team]
    return path("M385 556 Q500 632 615 556 L624 596 Q500 686 376 596 Z", main, INK, 14) + path(
        "M400 598 Q500 662 600 598", "none", dark, 10)


def bell(mirrored):
    s = -1 if mirrored else 1  # keep the play triangle pointing right after mirroring
    tri = f"M{500-15*s} 632 L{500+25*s} 656 L{500-15*s} 680 Z"
    return (ellipse(500, 656, 50, 50, "#ffcf33", INK, 14)
            + ellipse(500, 656, 37, 37, "#ffdd57", "none", 0)
            + path(tri, "#8a4b00", "#8a4b00", 8)
            + ellipse(480, 630, 11, 7, "#fff3b0", "none", 0))


def head():
    ears = (path("M258 318 Q250 170 278 105 Q290 82 312 98 Q380 140 430 215 Z")
            + path("M742 318 Q750 170 722 105 Q710 82 688 98 Q620 140 570 215 Z")
            + path("M290 270 Q285 185 302 143 Q345 172 385 220 Z", PINK, "none", 0)
            + path("M710 270 Q715 185 698 143 Q655 172 615 220 Z", PINK, "none", 0))
    face = path("M500 178 C645 178 735 250 762 340 L806 398 L758 412 L798 468 L734 474 "
                "C696 548 610 584 500 584 C390 584 304 548 266 474 L202 468 L242 412 L194 398 "
                "L238 340 C265 250 355 178 500 178 Z")
    shade = path("M300 505 C350 550 420 565 500 565 C580 565 650 550 700 505", "none", SHADE, 18)
    return ears + face + shade


def headband(team):
    main, dark = TEAMS[team]
    ribbons = (path("M262 315 L150 270 L178 325 L132 345 L255 350 Z", main, INK, 12)
               + path("M262 340 L170 390 L215 400 L198 440 L285 355 Z", dark, INK, 12))
    band = path("M258 308 Q500 205 742 308 L752 352 Q500 262 248 352 Z", main, INK, 12)
    star = path("M500 243 l9 18 20 3 -15 14 4 20 -18 -10 -18 10 4 -20 -15 -14 20 -3 Z", "#fff", "none", 0)
    return ribbons + band + star + ellipse(262, 330, 24, 24, main, INK, 12)


def eyes(kind):
    out = ""
    for cx, side in ((398, 1), (602, -1)):
        if kind == "open":
            out += ellipse(cx, 400, 31, 41, "#2a0f4a", "none", 0)
            out += ellipse(cx - 10, 384, 12, 14, "#fff", "none", 0) + ellipse(cx + 10, 418, 6, 6, "#fff", "none", 0)
        elif kind == "fierce":
            out += ellipse(cx, 412, 31, 34, "#2a0f4a", "none", 0) + ellipse(cx - 8, 402, 10, 11, "#fff", "none", 0)
            out += path(f"M{cx-48*side} 345 L{cx+42*side} 378", "none", INK, 22)
        elif kind == "happy":
            out += path(f"M{cx-42} 418 Q{cx} 362 {cx+42} 418", "none", INK, 20)
        elif kind == "shock":
            out += ellipse(cx, 398, 48, 52, "#fff", INK, 14) + ellipse(cx, 402, 13, 15, "#2a0f4a", "none", 0)
    return out


def mouth(kind):
    nose = path("M486 446 Q500 438 514 446 Q508 464 500 464 Q492 464 486 446 Z", MOUTH, MOUTH, 6)
    if kind == "smile":
        m = path("M462 478 Q480 504 500 478 Q520 504 538 478", "none", MOUTH, 12)
    elif kind == "shout":
        m = path("M458 480 Q500 468 542 480 Q536 548 500 548 Q464 548 458 480 Z", "#8c1d3c", INK, 10)
        m += ellipse(500, 527, 23, 14, PINK, "none", 0)
    elif kind == "grin":
        m = path("M446 478 Q500 492 554 478 Q542 552 500 552 Q458 552 446 478 Z", "#8c1d3c", INK, 10)
        m += ellipse(500, 530, 27, 15, PINK, "none", 0)
    else:  # "o"
        m = ellipse(500, 512, 27, 35, "#8c1d3c", INK, 10)
    blush = ellipse(325, 468, 46, 25, BLUSH, "none", 0, 'opacity="0.85"') + ellipse(
        675, 468, 46, 25, BLUSH, "none", 0, 'opacity="0.85"')
    return blush + nose + m


def sparkle(x, y, r, color="#ffd84d"):
    k = r * 0.28
    return path(f"M{x} {y-r} L{x+k} {y-k} L{x+r} {y} L{x+k} {y+k} L{x} {y+r} L{x-k} {y+k} "
                f"L{x-r} {y} L{x-k} {y-k} Z", color, "none", 0)


def cat(team, pose):
    mirrored = team == "blue"
    main = TEAMS[team][0]
    back, front, tilt, drop = "", "", "", 0
    face = {"idle": ("open", "smile"), "charge": ("fierce", "shout"), "kick": ("fierce", "shout"),
            "fall": ("shock", "o"), "victory": ("happy", "grin")}[pose]
    legs = ellipse(418, 868, 72, 44) + toes(418, 868) + ellipse(582, 868, 72, 44) + toes(582, 868)
    arms_back, arms_front = "", ""

    if pose == "idle":
        arms_front = (limb("M398 645 Q355 690 352 755") + toes(352, 742)
                      + limb("M602 645 Q645 690 648 755") + toes(648, 742))
    elif pose == "charge":
        drop = 22
        back = (f'<defs><radialGradient id="aura"><stop offset="0.35" stop-color="{main}" stop-opacity="0.95"/>'
                f'<stop offset="1" stop-color="{main}" stop-opacity="0"/></radialGradient></defs>'
                + ellipse(500, 520, 480, 480, "url(#aura)", "none", 0))
        arms_front = (limb("M400 655 Q300 720 292 612", 70) + toes(292, 585)
                      + limb("M600 655 Q700 720 708 612", 70) + toes(708, 585))
        front = "".join(path(d, "#ffe45c", INK, 8) for d in (
            "M150 520 L215 515 L180 585 L225 580 L130 700 L158 610 L118 615 Z",
            "M850 400 L915 395 L880 465 L925 460 L830 580 L858 490 L818 495 Z"))
    elif pose == "kick":
        tilt = "rotate(-17 480 800)"
        legs = ellipse(432, 868, 76, 44) + toes(432, 868)
        arms_back = limb("M405 650 Q300 650 250 575", 66)
        arms_front = limb("M595 660 Q665 700 690 640", 66) + toes(690, 615)
        front = (limb("M570 800 Q700 800 825 718", 104) + ellipse(838, 708, 70, 78, FUR, INK, 14)
                 + paw_pads(842, 712)
                 + "".join(path(d, "none", "#ffe45c", 18) for d in (
                     "M740 862 L860 826", "M690 912 L790 898", "M905 620 L968 585"))
                 + sparkle(928, 735, 62) + sparkle(930, 735, 28, "#fff"))
    elif pose == "fall":
        tilt = "rotate(24 500 560)"
        legs = (limb("M430 815 Q390 880 300 900", 92) + toes(300, 888)
                + limb("M575 815 Q640 875 722 862", 92) + toes(722, 850))
        arms_front = (limb("M398 645 Q250 640 190 530", 66) + toes(190, 505)
                      + limb("M602 645 Q745 640 805 545", 66) + toes(805, 520))
        front = "".join(path(f"M{x} {y} q-26 40 0 54 q26 -14 0 -54 Z", "#8fd8ff", INK, 8)
                        for x, y in ((178, 190), (830, 215), (868, 330)))
    elif pose == "victory":
        arms_back = (limb("M400 650 Q225 655 175 450", 70) + paw_pads(177, 455)
                     + limb("M600 650 Q775 655 825 450", 70) + paw_pads(823, 455))
        front = (sparkle(130, 220, 55) + sparkle(865, 190, 70) + sparkle(900, 620, 42)
                 + sparkle(105, 650, 36, "#fff") + sparkle(500, 70, 40, "#fff"))

    upper = body() + collar(team) + arms_front + head() + headband(team) + eyes(face[0]) + mouth(face[1]) + bell(mirrored)
    if pose == "fall":  # arms stay in front of the head while flailing
        upper = body() + collar(team) + head() + headband(team) + eyes(face[0]) + mouth(face[1]) + bell(mirrored) + arms_front
    figure = (f'<g transform="{tilt}"><g transform="translate(0 {drop})">{tail()}{arms_back}</g></g>'
              f'{legs}<g transform="{tilt}"><g transform="translate(0 {drop})">{upper}</g></g>')
    flip = "translate(1000 0) scale(-1 1)" if mirrored else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000" viewBox="0 0 1000 1000">'
            f'<g transform="{flip}">{back}{figure}{front}</g></svg>')


def background():
    rnd = random.Random(7)
    s = ('<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920"><defs>'
         '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#140830"/>'
         '<stop offset="0.45" stop-color="#3b1677"/><stop offset="0.68" stop-color="#8b45d6"/>'
         '<stop offset="1" stop-color="#1a0833"/></linearGradient>'
         '<linearGradient id="rock" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6b3fa8"/>'
         '<stop offset="1" stop-color="#1d0b38"/></linearGradient>'
         '<radialGradient id="glow"><stop offset="0" stop-color="#ff8a3d" stop-opacity="0.95"/>'
         '<stop offset="0.5" stop-color="#d9367a" stop-opacity="0.55"/>'
         '<stop offset="1" stop-color="#d9367a" stop-opacity="0"/></radialGradient></defs>'
         '<rect width="1080" height="1920" fill="url(#sky)"/>')
    for _ in range(110):
        s += (f'<circle cx="{rnd.randint(0,1080)}" cy="{rnd.randint(0,900)}" r="{rnd.choice((2,2,3,4))}" '
              f'fill="#fff" opacity="{rnd.uniform(.25,.9):.2f}"/>')
    s += ('<circle cx="870" cy="250" r="105" fill="#fff4cf" opacity="0.18"/>'
          '<circle cx="870" cy="250" r="72" fill="#fff4cf"/>'
          '<path d="M0 1080 Q180 930 340 1050 Q520 900 720 1040 Q900 920 1080 1030 L1080 1400 L0 1400 Z" '
          'fill="#4a2188" opacity="0.8"/>'
          '<rect y="1150" width="1080" height="770" fill="#16062c"/>'
          '<ellipse cx="540" cy="1650" rx="400" ry="480" fill="url(#glow)"/>')
    # the two cliffs; their tops are at y=1150, the pit is x=430..650
    s += path("M-20 1150 L430 1150 L405 1235 L438 1330 L385 1450 L410 1580 L340 1720 L355 1940 L-20 1940 Z",
              "url(#rock)", "#12052a", 12)
    s += path("M1100 1150 L650 1150 L675 1235 L642 1330 L695 1450 L670 1580 L740 1720 L725 1940 L1100 1940 Z",
              "url(#rock)", "#12052a", 12)
    for x0, x1 in ((-20, 440), (640, 1100)):
        s += f'<rect x="{x0}" y="1132" width="{x1-x0}" height="46" rx="22" fill="#b98cf5" stroke="#2a0f4a" stroke-width="10"/>'
    return s + "</svg>"



# ---------- effect art (shield, sparkle, heart, impact, gift icons): same ink outline + gold as the cats ----------
GOLD, GOLD_LIGHT, GOLD_DARK = "#ffcf33", "#ffdd57", "#8a4b00"


def svg(w, h, body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{body}</svg>'


def heart_path(cx, cy, r):
    return (f"M{cx} {cy + r*0.95} C{cx - r*1.35} {cy + r*0.05} {cx - r*1.05} {cy - r*1.05} {cx} {cy - r*0.45} "
            f"C{cx + r*1.05} {cy - r*1.05} {cx + r*1.35} {cy + r*0.05} {cx} {cy + r*0.95} Z")


def fx_shield():
    body = ('<defs><radialGradient id="bub" cx="0.5" cy="0.45" r="0.55">'
            '<stop offset="0.55" stop-color="#9fe6ff" stop-opacity="0.05"/>'
            '<stop offset="0.9" stop-color="#7cc8ff" stop-opacity="0.45"/>'
            '<stop offset="1" stop-color="#b28cff" stop-opacity="0.7"/></radialGradient></defs>'
            + ellipse(256, 256, 236, 236, "url(#bub)", INK, 12)
            + ellipse(256, 256, 214, 214, "none", "#e8f8ff", 6, 'opacity="0.7"')
            + path("M120 170 Q160 105 235 82", "none", "#fff", 22, 'opacity="0.85"')
            + path("M106 214 Q108 200 114 188", "none", "#fff", 18, 'opacity="0.85"')
            + ellipse(256, 40, 44, 44, GOLD, INK, 10) + ellipse(256, 40, 33, 33, GOLD_LIGHT, "none", 0)
            + path(heart_path(256, 44, 20), PINK, INK, 6))
    return svg(512, 512, body)


def fx_spark():
    return svg(96, 96, ellipse(48, 48, 30, 30, "#fff4b0", "none", 0, 'opacity="0.35"') + sparkle(48, 48, 44) + sparkle(48, 48, 20, "#fff"))


def fx_heart():
    return svg(128, 128, path(heart_path(64, 66, 46), PINK, INK, 10) + ellipse(44, 48, 10, 7, "#ffd1dc", "none", 0))


def fx_impact():
    pts = []
    import math
    for i in range(24):
        r = 230 if i % 2 == 0 else 120
        a = math.pi * 2 * i / 24
        pts.append(f"{256 + r*math.cos(a):.1f} {256 + r*math.sin(a):.1f}")
    star = "M" + " L".join(pts) + " Z"
    inner = []
    for i in range(16):
        r = 140 if i % 2 == 0 else 80
        a = math.pi * 2 * i / 16 + 0.2
        inner.append(f"{256 + r*math.cos(a):.1f} {256 + r*math.sin(a):.1f}")
    return svg(512, 512, path(star, "#ffe45c", INK, 12) + path("M" + " L".join(inner) + " Z", "#fff", "none", 0))


def fx_rose():
    petals = "".join(ellipse(64 + dx, 50 + dy, 22, 20, c, INK, 6) for dx, dy, c in
                     ((-14, 4, "#d93a5b"), (14, 4, "#d93a5b"), (0, -10, "#ff4d6d"), (0, 10, "#ff6b86")))
    stem = path("M64 70 Q60 96 66 120", "none", INK, 16) + path("M64 70 Q60 96 66 120", "none", "#4cc46a", 8)
    leaf = path("M64 98 Q88 84 98 96 Q86 112 64 104 Z", "#4cc46a", INK, 6)
    return svg(128, 128, stem + leaf + petals + path("M56 46 Q64 38 72 46", "none", "#ffd1dc", 6))


def fx_doughnut():
    body = (ellipse(64, 64, 52, 48, "#e8a25a", INK, 8) + path("M20 58 Q64 10 108 58 Q112 86 90 92 Q64 72 38 92 Q16 86 20 58 Z", PINK, "none", 0)
            + ellipse(64, 62, 16, 13, "#3d1466", INK, 6))
    for x, y, c in ((40, 44, "#fff"), (84, 40, GOLD), (96, 62, "#38a3ff"), (30, 66, GOLD), (66, 32, "#38a3ff")):
        body += path(f"M{x} {y} l8 -4", "none", c, 6)
    return svg(128, 128, body)


def fx_crown():
    crown = path("M18 92 L26 36 L48 64 L64 26 L80 64 L102 36 L110 92 Z", GOLD, INK, 8)
    return svg(128, 128, crown + path("M18 92 L110 92 L106 108 L22 108 Z", GOLD_LIGHT, INK, 8)
               + ellipse(64, 76, 9, 9, "#ff4d6d", INK, 4) + ellipse(40, 80, 6, 6, "#38a3ff", INK, 3) + ellipse(88, 80, 6, 6, "#38a3ff", INK, 3))


EFFECTS = {"fx_shield": (fx_shield, 512), "fx_spark": (fx_spark, 96), "fx_heart": (fx_heart, 128), "fx_impact": (fx_impact, 512),
           "fx_rose": (fx_rose, 128), "fx_doughnut": (fx_doughnut, 128), "fx_crown": (fx_crown, 128)}

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

def render(svg_path, png_path, width):
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-w", str(width), str(svg_path), "-o", str(png_path)], check=True)
        return
    # fallback: headless Chrome (transparent background); the SVG is drawn at its own size, so width must equal it
    import re
    m = re.search(r'width="(\d+)" height="(\d+)"', svg_path.read_text())
    w, h = int(m.group(1)), int(m.group(2))
    html = svg_path.with_suffix(".tmp.html")
    html.write_text(f'<html><body style="margin:0;background:transparent"><img src="{svg_path.name}" width="{width}" '
                    f'height="{round(h * width / w)}"></body></html>')
    subprocess.run([CHROME, "--headless", "--disable-gpu", "--hide-scrollbars", "--default-background-color=00000000",
                    f"--window-size={width},{round(h * width / w)}", f"--screenshot={png_path}", html.as_uri()],
                   check=True, capture_output=True)
    html.unlink()


def main():
    if not shutil.which("rsvg-convert") and not Path(CHROME).exists():
        raise SystemExit("rsvg-convert not found (brew install librsvg), and no Google Chrome to fall back on")
    only_fx = "--fx" in __import__("sys").argv     # python3 make_art.py --fx = only the effect art
    SVG_DIR.mkdir(exist_ok=True)
    PNG_DIR.mkdir(exist_ok=True)
    for name, (fn, width) in EFFECTS.items():
        (SVG_DIR / f"{name}.svg").write_text(fn())
        render(SVG_DIR / f"{name}.svg", PNG_DIR / f"{name}.png", width)
    if only_fx:
        print("done: effect art in", PNG_DIR.name)
        return
    for team in TEAMS:
        for pose in POSES:
            name = f"cat_{team}_{pose}"
            (SVG_DIR / f"{name}.svg").write_text(cat(team, pose))
            render(SVG_DIR / f"{name}.svg", PNG_DIR / f"{name}.png", 768)
    (SVG_DIR / "bg_pit.svg").write_text(background())
    render(SVG_DIR / "bg_pit.svg", PNG_DIR / "bg_pit.png", 1080)
    print("done:", len(list(PNG_DIR.glob('*.png'))), "PNG files in", PNG_DIR.name)


if __name__ == "__main__":
    main()
