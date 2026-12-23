// "Render on my device": the phone draws the picture from the server's RENDER PLAN (timeline, effects, caption cues) and takes the
// finished sound (voice-over + background, an AAC file made by the server with the same filter graph as a full render) as it is.
// WebCodecs through Mediabunny; WebGL does reframe / blurs / flip / grading, a 2D canvas draws captions + logo as one overlay texture.
// Any failure throws: the caller falls back to the server render (and reports it).
import { DEFAULT_CAPTION_STYLE, loadCaptionFont, rgba } from './captionFonts.js';
import {
  ALL_FORMATS, BlobSource, BufferTarget, CanvasSource, EncodedAudioPacketSource, EncodedPacketSink, Input, Mp4OutputFormat, Output,
  VideoSampleSink, canEncodeVideo,
} from 'mediabunny';

const even = (n) => Math.max(2, Math.round(n / 2) * 2);

const FRAG = `precision highp float;
varying vec2 uv; uniform sampler2D t; uniform sampler2D bt;   // bt: the strong blur of the source (built by modes 5 and 6)
uniform int mode;            // 0 picture, 1 blurred background, 2 blur of the finished frame (manual boxes), 3 overlay texture, 4 zoom of the finished frame,
                             // 5 source shrunk to a quarter (blur pass 1), 6 gaussian along blurDir on a quarter-size buffer (passes 2 and 3)
uniform vec2 downStep; uniform vec2 blurDir; uniform float blurSigma;   // blurSigma in quarter-size texels
uniform float zoom;
uniform int rot; uniform int flip;
uniform vec2 bgScale; uniform vec2 vis; uniform vec2 pan;
uniform vec2 bgStep; uniform vec2 rectStep; uniform vec2 frameStep;
uniform vec4 srcRects[8]; uniform int nSrc; uniform vec4 subRect; uniform int subOn;
uniform vec2 srcFeather[8]; uniform vec2 subFeather;   // soft edge reach outside each box (fractions of the source), 0 = hard edge
uniform vec3 grade;          // brightness, contrast, saturation
vec4 fetch(vec2 d) {
  vec2 s = d;
  if (rot == 90) s = vec2(d.y, 1. - d.x); else if (rot == 180) s = vec2(1. - d.x, 1. - d.y); else if (rot == 270) s = vec2(1. - d.y, d.x);
  return texture2D(t, s);
}
vec4 blurAt(vec2 d, vec2 st) {
  vec4 a = vec4(0.);
  for (int i = -2; i <= 2; i++) for (int j = -2; j <= 2; j++) a += fetch(clamp(d + vec2(float(i), float(j)) * st * 0.5, 0., 1.));
  return a / 25.;
}
bool inRect(vec2 d, vec4 r) { return d.x >= r.x && d.x <= r.x + r.z && d.y >= r.y && d.y <= r.y + r.w; }
// 1 inside the box, fading to 0 over f outside it, rounded at the corners (same shape as recap_engine._soft_mask)
float cover(vec2 d, vec4 r, vec2 f) {
  if (f.x <= 0. || f.y <= 0.) return inRect(d, r) ? 1. : 0.;
  vec2 o = max(max(r.xy - d, d - (r.xy + r.zw)), 0.) / f;
  return 1. - smoothstep(0., 1., length(o));
}
void main() {
  if (mode == 3) { gl_FragColor = texture2D(t, uv); return; }
  if (mode == 5) {   // each quarter-size texel = the average of its 4 x 4 source pixels (4 bilinear taps)
    vec4 a = fetch(uv + vec2(-0.25, -0.25) * downStep) + fetch(uv + vec2(0.25, -0.25) * downStep) + fetch(uv + vec2(-0.25, 0.25) * downStep) + fetch(uv + vec2(0.25, 0.25) * downStep);
    gl_FragColor = vec4((a / 4.).rgb, 1.); return;
  }
  if (mode == 6) {   // one direction of a separable gaussian: 33 taps over +-2.5 sigma, at most ~1.5 texels apart (no blocky look)
    vec2 q = vec2(uv.x, 1. - uv.y);
    float sp = max(0.75, blurSigma * 2.5 / 16.);
    vec4 a = vec4(0.); float n = 0.;
    for (int i = -16; i <= 16; i++) {
      float x = float(i) * sp; float w = exp(-x * x / (2. * blurSigma * blurSigma));
      a += w * texture2D(t, clamp(q + blurDir * x, 0., 1.)); n += w;
    }
    gl_FragColor = vec4((a / n).rgb, 1.); return;
  }
  if (mode == 4) { vec2 p = vec2(uv.x, 1. - uv.y); gl_FragColor = vec4(texture2D(t, 0.5 + (p - 0.5) / zoom).rgb, 1.); return; }
  if (mode == 2) {
    vec2 p = vec2(uv.x, 1. - uv.y); vec4 a = vec4(0.);
    for (int i = -2; i <= 2; i++) for (int j = -2; j <= 2; j++) a += texture2D(t, clamp(p + vec2(float(i), float(j)) * frameStep * 0.5, 0., 1.));
    gl_FragColor = vec4((a / 25.).rgb, 1.); return;
  }
  vec2 d = (mode == 1) ? 0.5 + (uv - 0.5) * bgScale : pan * (1. - vis) + uv * vis;
  if (flip == 1) d.x = 1. - d.x;
  vec4 c;
  if (mode == 1) c = blurAt(d, bgStep);
  else {
    c = fetch(d);
    float wb = 0.;
    for (int k = 0; k < 8; k++) { if (k < nSrc) wb = max(wb, cover(d, srcRects[k], srcFeather[k])); }
    if (subOn == 1) wb = max(wb, cover(d, subRect, subFeather));
    if (wb > 0.) c = mix(c, texture2D(bt, vec2(d.x, 1. - d.y)), wb);
  }
  vec3 rgb = c.rgb + grade.x;
  rgb = (rgb - 0.5) * grade.y + 0.5;
  float l = dot(rgb, vec3(0.299, 0.587, 0.114));
  gl_FragColor = vec4(clamp(mix(vec3(l), rgb, grade.z), 0., 1.), 1.);
}`;

// Zoom (owner, 2026-12-04): keep equal to recap_engine.zoom_at. tPre = output seconds before the global speed.
export const AUTO_ZOOM_AMOUNT = 0.04, AUTO_ZOOM_PERIOD = 16;
export function zoomAt(plan, tPre) {
  const z = Math.min(Math.max(plan.zoom || 1, 1), 2);
  return plan.auto_zoom ? z * (1 + AUTO_ZOOM_AMOUNT * (1 - Math.cos((2 * Math.PI * tPre) / AUTO_ZOOM_PERIOD))) : z;
}
function hexRgb(c) {
  const m = /^#?([0-9a-f]{6})$/i.exec(c || '');
  const n = m ? parseInt(m[1], 16) : 0xffffff;
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function makeCompositor(plan) {   // exported for the render harness test only
  const [W, H] = plan.out;
  const [SW, SH] = plan.source;
  const canvas = document.createElement('canvas');
  canvas.width = W; canvas.height = H;
  const gl = canvas.getContext('webgl', { preserveDrawingBuffer: true, alpha: false, antialias: false });
  if (!gl) throw new Error('WebGL is not available');
  const prog = gl.createProgram();
  const shader = (type, src) => {
    const o = gl.createShader(type); gl.shaderSource(o, src); gl.compileShader(o);
    if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error('Shader: ' + gl.getShaderInfoLog(o));
    gl.attachShader(prog, o);
  };
  shader(gl.VERTEX_SHADER, 'attribute vec2 p; varying vec2 uv; void main(){ uv = vec2((p.x+1.)/2., 1.-(p.y+1.)/2.); gl_Position = vec4(p,0.,1.); }');
  shader(gl.FRAGMENT_SHADER, FRAG);
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error('Shader link failed');
  gl.useProgram(prog);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const makeTex = () => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  const videoTex = makeTex(), overlayTex = makeTex(), frameTex = makeTex();
  const U = (n) => gl.getUniformLocation(prog, n);
  const u = { mode: U('mode'), rot: U('rot'), flip: U('flip'), bgScale: U('bgScale'), vis: U('vis'), pan: U('pan'), bgStep: U('bgStep'),
    rectStep: U('rectStep'), frameStep: U('frameStep'), bt: U('bt'), downStep: U('downStep'), blurDir: U('blurDir'), blurSigma: U('blurSigma'), srcRects: U('srcRects[0]'), srcFeather: U('srcFeather[0]'), subFeather: U('subFeather'), nSrc: U('nSrc'), subRect: U('subRect'), subOn: U('subOn'), grade: U('grade'), zoom: U('zoom') };

  // overlay (captions + logo) on a 2D canvas, uploaded as a premultiplied texture
  const overlay = document.createElement('canvas'); overlay.width = W; overlay.height = H;
  const octx = overlay.getContext('2d');

  // geometry: how the picture sits in the output frame
  const fit = plan.fit_mode === 'crop' ? 'crop' : 'blur';
  const sa = SW / SH, ca = W / H;
  const sameShape = Math.abs(W * SH - H * SW) <= 2 * Math.max(SW, SH);
  let fgVp = [0, 0, W, H], vis = [1, 1], bgScale = [1, 1], needBg = false;
  if (!sameShape) {
    if (fit === 'crop') vis = [Math.min(1, ca / sa), Math.min(1, sa / ca)];
    else {
      const k = Math.min(W / SW, H / SH), fw = Math.round(SW * k), fh = Math.round(SH * k);
      fgVp = [Math.round((W - fw) / 2), Math.round((H - fh) / 2), fw, fh];
      bgScale = [Math.min(1, ca / sa), Math.min(1, sa / ca)];
      needBg = true;
    }
  }
  const blurStep = (px, w, h) => [px / w, px / h];
  const bgStep = [0.025 * bgScale[0], 0.025 * bgScale[1]];   // about 2.5% of the visible picture, like the server's blurred copy
  const sub = plan.subtitle;
  const srcRects = (plan.blur_rects || []).slice(0, 8);
  const flat = new Float32Array(32);
  srcRects.forEach((r, i) => flat.set(r, i * 4));
  // soft edges (owner 2026-12-15): keep equal to recap_engine.feather_px; the server's bottom-right corner box stays hard
  const soft = plan.soft_blur !== false;
  const featherOf = (hPx) => (soft ? Math.floor(Math.max(8, Math.min(Math.floor(hPx * 0.4), 36)) / 2) * 2 : 0);
  // strong blur (owner 2026-12-16; keep equal to recap_engine.blur_sigma): sigma = 0.38 x the box's smaller side, 6..40 source px.
  // Built once per frame on a quarter-size copy (shrink, then horizontal + vertical gaussian), so a wide blur costs little and
  // leaves no ghost copies of the letters (a single pass with spread-out samples did).
  const sigmaOf = (r) => Math.max(6, Math.min(Math.min(r[2] * SW, r[3] * SH) * (plan.blur_strength || 0.38), 40));
  const blurRects = [...srcRects.filter((r) => !(r[0] === 0.75 && r[1] === 0.88 && r[2] === 0.25)), ...(sub ? [sub.rect] : [])];
  const sigmaQ = Math.max(1, (blurRects.length ? Math.max(...blurRects.map(sigmaOf)) : 12) / 4);
  const QW = Math.max(2, Math.ceil(SW / 4)), QH = Math.max(2, Math.ceil(SH / 4));
  const makeBuf = () => {
    const tex = makeTex();
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, QW, QH, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    const fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return { tex, fb };
  };
  const bufA = makeBuf(), bufB = makeBuf();
  gl.uniform1i(u.bt, 1);   // the blur buffer is read from texture unit 1 (the video and the pass inputs use unit 0)
  const feathers = new Float32Array(16);
  srcRects.forEach((r, i) => { const isCorner = r[0] === 0.75 && r[1] === 0.88 && r[2] === 0.25; const f = isCorner ? 0 : featherOf(r[3] * SH); feathers.set([f / SW, f / SH], i * 2); });
  const subF = sub ? featherOf(sub.rect[3] * SH) : 0;
  const radius = (r) => Math.max(1, Math.min(Math.min(r[2] * SW, r[3] * SH) / 4, 30));
  const rectPx = Math.max(6, ...[...srcRects, ...(sub ? [sub.rect] : [])].map(radius));
  const manualAll = (plan.manual_blurs || []).slice(0, 6), manualTimed = plan.manual_timed || [];
  const grade = plan.grade || {};
  const hasGrade = (grade.brightness || 0) !== 0 || (grade.contrast ?? 1) !== 1 || (grade.saturation ?? 1) !== 1;

  gl.enable(gl.SCISSOR_TEST); gl.scissor(0, 0, W, H);
  let overlayUploaded = false;

  const setMode = (m) => gl.uniform1i(u.mode, m);
  return {
    canvas, overlay, octx,
    uploadOverlay() {
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.bindTexture(gl.TEXTURE_2D, overlayTex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, overlay);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      overlayUploaded = true;
    },
    draw(sample, subOn, hasOverlay, tPre = 0, subRect = null) {
      const rot = ((Math.round((sample.rotation || 0) / 90) * 90) % 360 + 360) % 360;
      const frame = sample.toVideoFrame();
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, videoTex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, frame);
      frame.close();
      gl.disable(gl.BLEND);
      gl.scissor(0, 0, W, H);
      gl.uniform1i(u.rot, rot); gl.uniform1i(u.flip, plan.flip_h ? 1 : 0);
      gl.uniform3f(u.grade, hasGrade ? grade.brightness || 0 : 0, hasGrade ? grade.contrast ?? 1 : 1, hasGrade ? grade.saturation ?? 1 : 1);
      gl.uniform4fv(u.srcRects, flat); gl.uniform2fv(u.srcFeather, feathers); gl.uniform2f(u.subFeather, subF / SW, subF / SH); gl.uniform1i(u.nSrc, srcRects.length);
      if (sub) gl.uniform4f(u.subRect, ...(subRect || sub.rect));
      gl.uniform1i(u.subOn, sub && subOn ? 1 : 0);
      gl.uniform2f(u.pan, ...(plan.pan || [0.5, 0.5]).map((p) => Math.min(Math.max(p, 0), 1)));
      gl.uniform2f(u.rectStep, ...blurStep(rectPx, SW, SH));
      if (srcRects.length || (sub && subOn)) {   // the strong blur of the whole source, a quarter size: shrink -> horizontal -> vertical
        gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, null); gl.activeTexture(gl.TEXTURE0);   // no feedback loop: bufA is drawn into
        gl.scissor(0, 0, QW, QH); gl.viewport(0, 0, QW, QH);
        gl.bindFramebuffer(gl.FRAMEBUFFER, bufA.fb); setMode(5);
        gl.uniform2f(u.downStep, 4 / SW, 4 / SH);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        setMode(6); gl.uniform1f(u.blurSigma, sigmaQ);
        gl.bindFramebuffer(gl.FRAMEBUFFER, bufB.fb); gl.bindTexture(gl.TEXTURE_2D, bufA.tex);
        gl.uniform2f(u.blurDir, 1 / QW, 0); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        gl.bindFramebuffer(gl.FRAMEBUFFER, bufA.fb); gl.bindTexture(gl.TEXTURE_2D, bufB.tex);
        gl.uniform2f(u.blurDir, 0, 1 / QH); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, bufA.tex);
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, videoTex);
        gl.scissor(0, 0, W, H); gl.viewport(0, 0, W, H);
      }
      if (needBg) {
        gl.viewport(0, 0, W, H); setMode(1);
        gl.uniform2f(u.bgScale, ...bgScale); gl.uniform2f(u.bgStep, ...bgStep); gl.uniform2f(u.vis, 1, 1);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
      gl.viewport(fgVp[0], H - fgVp[1] - fgVp[3], fgVp[2], fgVp[3]); setMode(0);
      gl.uniform2f(u.vis, ...vis);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.viewport(0, 0, W, H);
      const z = zoomAt(plan, tPre);
      if (z > 1.0005) {   // zoom the composed frame about its centre (same as the server's scale + crop / perspective step)
        gl.bindTexture(gl.TEXTURE_2D, frameTex);
        gl.copyTexImage2D(gl.TEXTURE_2D, 0, gl.RGB, 0, 0, W, H, 0);
        setMode(4); gl.uniform1f(u.zoom, z); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
      const manual = manualAll.filter((_, k) => subOn || !manualTimed[k]);   // a box over the subtitle follows the blur windows
      if (manual.length) {   // user boxes on the finished frame: copy it, then draw a blurred copy of each box over itself
        gl.bindTexture(gl.TEXTURE_2D, frameTex);
        gl.copyTexImage2D(gl.TEXTURE_2D, 0, gl.RGB, 0, 0, W, H, 0);
        setMode(2); gl.uniform2f(u.frameStep, ...blurStep(Math.max(6, Math.min(30, Math.min(...manual.map((r) => Math.min(r[2], r[3]))) / 4)), W, H));
        for (const [x, y, w, h] of manual) {
          gl.scissor(Math.round(x), Math.round(H - y - h), Math.round(w), Math.round(h));
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }
        gl.scissor(0, 0, W, H);
      }
      const bw = Math.round(plan.border?.px || 0);
      if (bw > 0) {   // coloured frame over the picture's edges, under the logo and subtitle
        const [r, g, b] = hexRgb(plan.border.color);
        gl.clearColor(r / 255, g / 255, b / 255, 1);
        for (const [x, y, w, h] of [[0, 0, W, bw], [0, H - bw, W, bw], [0, 0, bw, H], [W - bw, 0, bw, H]]) {
          gl.scissor(x, H - y - h, w, h); gl.clear(gl.COLOR_BUFFER_BIT);
        }
        gl.scissor(0, 0, W, H);
      }
      if (hasOverlay && overlayUploaded) {
        setMode(3); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.bindTexture(gl.TEXTURE_2D, overlayTex); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
    },
  };
}

const FONT = '"Noto Sans Myanmar", "Myanmar Sangam MN", "Myanmar Text", Padauk, sans-serif';
const MAX_CAPTION_LINES = 2;   // keep equal to recap_engine.MAX_CAPTION_LINES
let captionFamily = FONT;   // set by renderFromPlan from the plan's subtitle style (the same font file the server draws with)

function wrapText(ctx, text, maxW) {
  let tokens;
  try { tokens = [...new Intl.Segmenter('my', { granularity: 'word' }).segment(text)].map((s) => s.segment); } catch (e) { tokens = text.split(/(\s+)/); }
  const lines = [];
  let cur = '';
  // A piece that is wider than the line on its own (some browsers return a whole Burmese phrase as one "word") is cut into
  // letters (grapheme clusters, so stacked consonants and vowel signs stay together): otherwise the line runs off the picture.
  const pieces = [];
  for (const tok of tokens) {
    if (tok.trim() && ctx.measureText(tok).width > maxW) {
      let letters;
      try { letters = [...new Intl.Segmenter('my', { granularity: 'grapheme' }).segment(tok)].map((g) => g.segment); } catch (e) { letters = Array.from(tok); }
      pieces.push(...letters);
    } else pieces.push(tok);
  }
  for (const tok of pieces) {
    const next = cur + tok;
    if (cur && ctx.measureText(next).width > maxW) { lines.push(cur.trim()); cur = tok.trimStart(); } else cur = next;
  }
  if (cur.trim()) lines.push(cur.trim());
  return lines;
}

function drawOverlay(comp, plan, text, logo) {
  const [W, H] = plan.out;
  const ctx = comp.octx;
  ctx.clearRect(0, 0, W, H);
  const drawLogo = () => {
    if (logo) {
      const lw = Math.round(W * plan.logo.width), lh = Math.round(lw * logo.height / logo.width);
      let x = W - lw - 30, y = 30;
      const pos = plan.logo.pos;
      if (plan.logo.xy) { x = plan.logo.xy[0] * W; y = plan.logo.xy[1] * H; }
      else if (pos === 'top-left') { x = 30; y = 30; } else if (pos === 'bottom-right') { y = H - lh - 30; }
      else if (pos === 'bottom-left') { x = 30; y = H - lh - 30; } else if (pos === 'center') { x = (W - lw) / 2; y = (H - lh) / 2; }
      ctx.drawImage(logo, x, y, lw, lh);
    }
  };
  const drawText = () => {
    if (text) {
      const cap = plan.caption, st = { ...DEFAULT_CAPTION_STYLE, ...(cap.style || {}) };
      let size = cap.size;
      let lines;
      for (;;) {
        ctx.font = `${st.font === 'sans-regular' ? 400 : 700} ${size}px ${captionFamily}`;
        lines = wrapText(ctx, text, plan.caption.max_w);
        // 2 lines at most, however big the chosen size: the font shrinks until it fits (same rule as the server's render_caption)
        if ((lines.length <= MAX_CAPTION_LINES && (!cap.height || lines.length * Math.round(size * 1.75) <= cap.height - 16)) || size <= 10) break;
        size -= 2;
      }
      // Left-aligned and centred by OUR measured width: Safari ignored textAlign 'center' here (2026-11-15, owner's Mac + iPhone:
      // the box was centred, the text started at the middle and ran off the right edge).
      ctx.textAlign = 'left'; ctx.direction = 'ltr'; ctx.textBaseline = 'middle';
      const lh = Math.round(size * 1.75), pad = Math.round(size * 0.3);
      let y = cap.bottom - lines.length * lh;   // plans from before subtitle styles: bottom-aligned
      if (cap.height) {
        const total = lines.length * lh;
        y = cap.valign === 'top' ? cap.top + 8 : cap.valign === 'middle' ? cap.top + (cap.height - total) / 2 : cap.top + cap.height - 8 - total;
      }
      y = Math.max(0, Math.round(y));
      const limit = W * 0.95 - pad * 2;
      for (const line of lines) {
        const full = ctx.measureText(line).width;
        const squeeze = full > limit ? limit / full : 1;   // still too wide: narrow it ourselves (fillText's maxWidth is not reliable for Burmese in every browser)
        const tw = full * squeeze;
        if (st.bg_opacity > 0) {
          ctx.fillStyle = rgba(st.bg, st.bg_opacity);
          ctx.beginPath(); ctx.roundRect((W - tw) / 2 - pad, y + 2, tw + pad * 2, lh - 4, 8); ctx.fill();
        }
        ctx.save(); ctx.translate(W / 2, y + lh / 2); ctx.scale(squeeze, 1);
        if (st.outline) { ctx.lineJoin = 'round'; ctx.lineWidth = Math.max(2, Math.round(size / 11)); ctx.strokeStyle = st.outline; ctx.strokeText(line, -full / 2, 0); }
        ctx.fillStyle = st.color; ctx.fillText(line, -full / 2, 0);
        ctx.restore();
        y += lh;
      }
    }
  };
  // subtitle on top of the logo unless the user swapped the two layers (plan.logo.above)
  if (plan.logo?.above) { drawText(); drawLogo(); } else { drawLogo(); drawText(); }
  comp.uploadOverlay();
}

/** Output time (seconds, before the global speed) -> source time, following the plan's scenes (slow-down, then freeze on the last frame). */
function makeMapper(plan) {
  const scenes = plan.scenes;
  let k = 0;
  return (internal) => {   // monotonic calls only
    while (k < scenes.length - 1 && internal >= scenes[k + 1][3] - 1e-6) k++;
    const [a, b, speed, outStart] = scenes[k];
    return Math.min(a + Math.max(0, internal - outStart) * speed, Math.max(a, b - 0.001));
  };
}

/**
 * Draw the video from the plan. file = the user's original video (still on the phone), audioBlob = the server's finished sound,
 * logoFile = optional logo image. opts: onProgress(0..1, text), signal {aborted}. Returns { blob, stats }.
 */
export async function renderFromPlan(file, plan, audioBlob, logoFile, { onProgress = () => {}, signal = { aborted: false } } = {}) {
  captionFamily = await loadCaptionFont(plan.caption?.style?.font || 'sans');
  const started = performance.now();
  const [W, H] = plan.out;
  // BufferTarget retains the encoded MP4 in memory. Avoid starting renders that
  // are likely to exceed a conservative budget; the caller falls back to the server.
  const memoryGiB = Number(navigator.deviceMemory) || 3;
  const maxOutputBytes = Math.min(384, Math.max(128, memoryGiB * 64)) * 1024 * 1024;
  const estimatedBytes = ((W * H * 3.2 / 8) * Math.max(0, Number(plan.duration) || 0) + audioBlob.size) * 1.25;
  if (estimatedBytes > maxOutputBytes) throw new Error('Video is too large for on-device rendering');
  if (!(await canEncodeVideo('avc', { width: W, height: H, bitrate: Math.round(W * H * 3.2) }))) throw new Error('This device cannot encode H.264 video');
  const input = new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
  let output, aInput, logo, comp, last, currentSample;
  try {
  const vTrack = await input.getPrimaryVideoTrack();
  if (!vTrack) throw new Error('No video track');
  comp = makeCompositor(plan);
  logo = logoFile && plan.logo ? await createImageBitmap(logoFile).catch(() => null) : null;

  output = new Output({ format: new Mp4OutputFormat(), target: new BufferTarget() });
  const fps = Math.max(1, Math.min(plan.fps || 30, 30));
  const vSource = new CanvasSource(comp.canvas, { codec: 'avc', bitrate: Math.round(W * H * 3.2), hardwareAcceleration: 'prefer-hardware' });
  output.addVideoTrack(vSource, { frameRate: fps });

  // the server's sound is copied as it is (AAC packets): no decoding, no encoding, works on phones without an AAC encoder
  aInput = new Input({ source: new BlobSource(audioBlob), formats: ALL_FORMATS });
  const aTrack = await aInput.getPrimaryAudioTrack();
  if (!aTrack) throw new Error('The voice track has no audio');
  const aSource = new EncodedAudioPacketSource(aTrack.codec);
  output.addAudioTrack(aSource);
  const aConfig = await aTrack.getDecoderConfig();
  await output.start();

  const total = plan.duration, speed = plan.speed || 1, frames = Math.max(1, Math.round(total * fps));
  const map = makeMapper(plan);
  const cues = plan.cues || [], windows = plan.subtitle?.windows;
  let cueIdx = 0, shownText = null, hasOverlay = false;
  const subAt = (t) => !!plan.subtitle && (windows == null || windows.some(([a, b]) => t >= a && t <= b));
  // the blur box that fits the subtitle on screen at source time t (plans from before 2026-12-12 have no parts: the whole band)
  const parts = plan.subtitle?.parts || [];
  const subRectAt = (t) => { const p = parts.find(([, w]) => w.some(([a, b]) => t >= a && t <= b)); return p ? p[0] : null; };
  if (logo) { drawOverlay(comp, plan, '', logo); hasOverlay = true; shownText = ''; }

  const srcTimes = [];   // the generator below fills this so each drawn frame knows its source time
  const times = (async function* () {
    for (let i = 0; i < frames; i++) { const s = map((i / fps) * speed); srcTimes.push(s); yield s; }
  }());

  let i = 0, lastReport = 0;
  const loopStart = performance.now();
  let tDecode = 0, tDraw = 0, tEncode = 0, mark = loopStart, distinct = 0;   // where the time goes: waiting for the decoder, drawing, encoding
  for await (const sample of new VideoSampleSink(vTrack).samplesAtTimestamps(times)) {
    currentSample = sample;
    if (signal.aborted) throw new Error('aborted');
    const t0 = performance.now(); tDecode += t0 - mark;
    const t = i / fps;
    while (cueIdx < cues.length && cues[cueIdx][1] <= t) cueIdx++;
    const cue = cueIdx < cues.length && cues[cueIdx][0] <= t ? cues[cueIdx][2] : '';
    if (cue !== shownText) {
      drawOverlay(comp, plan, cue, logo);
      shownText = cue; hasOverlay = !!(cue || logo);
    }
    const s = sample || last;
    if (s) comp.draw(s, subAt(srcTimes[i]), hasOverlay, t * speed, subRectAt(srcTimes[i]));
    const t1 = performance.now(); tDraw += t1 - t0;
    await vSource.add(t, 1 / fps);
    mark = performance.now(); tEncode += mark - t1;
    if (sample && sample !== last) { last?.close?.(); last = sample; distinct++; }
    currentSample = null;
    i++;
    if (performance.now() - lastReport > 250) { lastReport = performance.now(); onProgress(0.9 * Math.min(1, i / frames), `Frame ${i}/${frames}`); }
  }
  last?.close?.(); last = null;
  if (i < frames * 0.9) throw new Error(`The video could not be read completely (${i}/${frames} frames)`);
  const loopSeconds = (performance.now() - loopStart) / 1000;

  const sink = new EncodedPacketSink(aTrack);
  let first = true;
  for await (const packet of sink.packets()) {
    if (signal.aborted) throw new Error('aborted');
    await aSource.add(packet, first ? { decoderConfig: aConfig } : undefined);
    first = false;
  }
  await output.finalize();
  const seconds = (performance.now() - started) / 1000;
  const blob = new Blob([output.target.buffer], { type: 'video/mp4' });
  onProgress(1, 'Done');
  return { blob, stats: { canvas: 'webgl', output: `${W}x${H}`, videoSeconds: +total.toFixed(1), seconds: +seconds.toFixed(1), speed: +(total / seconds).toFixed(2),
    frames: i, videoLoopSeconds: +loopSeconds.toFixed(1), decodeSeconds: +(tDecode / 1000).toFixed(1), drawSeconds: +(tDraw / 1000).toFixed(1), encodeSeconds: +(tEncode / 1000).toFixed(1), samples: distinct,
    source: `${vTrack.displayWidth}x${vTrack.displayHeight} ${vTrack.codec || ''}`, outputMB: +(blob.size / 1048576).toFixed(1) } };
  } finally {
    if (currentSample && currentSample !== last) currentSample.close?.();
    last?.close?.();
    if (output && output.state !== 'finalized' && output.state !== 'canceled') await output.cancel().catch(() => {});
    input.dispose();
    aInput?.dispose();
    logo?.close?.();
    try { comp?.canvas.getContext('webgl')?.getExtension('WEBGL_lose_context')?.loseContext(); } catch { /* already lost */ }
  }
}

/** Quick check shown before offering the button: WebCodecs H.264 encoding + WebGL + a measured encode speed (no AAC encoder needed). */
let capCache = null;
export function deviceCapability() {
  if (capCache) return capCache;
  capCache = (async () => {
    const info = { cores: navigator.hardwareConcurrency || 0, memory: navigator.deviceMemory || 0, ua: navigator.userAgent.slice(0, 160) };
    try {
      if (typeof VideoEncoder === 'undefined' || typeof VideoDecoder === 'undefined') return { ...info, ok: false, reason: 'no WebCodecs' };
      const gl = document.createElement('canvas').getContext('webgl');
      if (!gl) return { ...info, ok: false, reason: 'no WebGL' };
      if (!(await canEncodeVideo('avc', { width: 720, height: 1280, bitrate: 3_000_000 }))) return { ...info, ok: false, reason: 'no H.264 encoder' };
      const { capabilityTest } = await import('./deviceRender.js');
      const r = await capabilityTest(720, { needAac: false });   // the sound comes ready-made from the server (2026-12-23: an iPhone without an AAC encoder was sent to the server render)
      return { ...info, ok: !!r.ok, fps: r.fps, reason: r.reason || '' };
    } catch (e) { return { ...info, ok: false, reason: String(e.message || e).slice(0, 100) }; }
  })();
  return capCache;
}
