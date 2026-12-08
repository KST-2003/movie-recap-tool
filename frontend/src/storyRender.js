// Story video drawn on the user's phone (owner, 2026-12-08: the feature is cheap for us only if the device renders it).
// The server (backend/text_audio.py) makes the voice + music as AAC and the sentence timings; this file draws the picture:
// a background (code animations, or a loop video from the server), the optional title, and the sentences as subtitles in the user's
// colour / size / place. The SAME drawing code runs in the live preview (TextToAudio.jsx) and in the render, so what you see is what you get.
import { loadCaptionFont, rgba } from './captionFonts.js';

export const SIZES = { '9:16': [720, 1280], '16:9': [1280, 720], '1:1': [1080, 1080] };
// code animations (no download, drawn every frame)
export const ANIMATIONS = [
  { id: 'recat', name: 'Recat night', name_my: 'Recat ည' },
  { id: 'stars', name: 'Starry sky', name_my: 'ကြယ်စုံည' },
  { id: 'aurora', name: 'Aurora', name_my: 'အရောင်လှိုင်း' },
  { id: 'waves', name: 'Soft waves', name_my: 'လှိုင်းနု' },
  { id: 'bubbles', name: 'Bubbles', name_my: 'ပူဖောင်း' },
  { id: 'fog', name: 'Dark fog', name_my: 'မြူမှောင်' },
];
export const COLORS = ['#FFFFFF', '#FFD976', '#FFB6D9', '#C4A6FF', '#7DE3FF', '#A7F3A0', '#FF8A8A'];
export const DEFAULT_LOOK = { bg: 'recat', color: '#FFFFFF', size: 1, y: 0.55, box: true, font: 'sans' };   // y = middle of the subtitle, 0 top .. 1 bottom (dragged in the preview)

// ---------- backgrounds ----------
const rand = (seed) => { let x = seed; return () => { x = (x * 16807) % 2147483647; return x / 2147483647; }; };
const STARS = (() => { const r = rand(7); return Array.from({ length: 140 }, () => [r(), r(), r() * 1.6 + 0.4, r() * 6.28]); })();
const BUBBLES = (() => { const r = rand(11); return Array.from({ length: 26 }, () => [r(), r(), r() * 0.08 + 0.03, r() * 0.5 + 0.3, r()]); })();

function glow(ctx, x, y, r, color, a) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, rgba(color, a)); g.addColorStop(1, rgba(color, 0));
  ctx.fillStyle = g; ctx.fillRect(x - r, y - r, r * 2, r * 2);
}
function sky(ctx, W, H, top, bottom) {
  const g = ctx.createLinearGradient(0, 0, W * 0.4, H);
  g.addColorStop(0, top); g.addColorStop(1, bottom);
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
}

export function drawAnimation(ctx, id, W, H, t, cat) {
  const m = Math.min(W, H);
  if (id === 'stars') {
    sky(ctx, W, H, '#070B24', '#1C0B38');
    for (const [x, y, s, p] of STARS) {
      ctx.globalAlpha = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 1.3 + p));
      ctx.fillStyle = '#FFFFFF'; ctx.beginPath(); ctx.arc(x * W, y * H, s * m / 600, 0, 6.28); ctx.fill();
    }
    ctx.globalAlpha = 1;
    const k = (t % 7) / 7;   // a shooting star every 7 s
    if (k < 0.18) {
      const x = W * (0.2 + k * 3), y = H * (0.12 + k * 1.2);
      const g = ctx.createLinearGradient(x, y, x - m * 0.2, y - m * 0.08);
      g.addColorStop(0, 'rgba(255,255,255,0.9)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.strokeStyle = g; ctx.lineWidth = m / 260; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - m * 0.2, y - m * 0.08); ctx.stroke();
    }
    glow(ctx, W * 0.5, H * 1.05, m * 0.8, '#8B5CF6', 0.35);
  } else if (id === 'aurora') {
    sky(ctx, W, H, '#03121F', '#0B1C3A');
    const bands = [['#34D399', 0.0], ['#8B5CF6', 2.1], ['#22D3EE', 4.2]];
    for (const [c, ph] of bands) {
      ctx.beginPath();
      ctx.moveTo(0, H);
      for (let x = 0; x <= W; x += W / 24) ctx.lineTo(x, H * (0.35 + 0.12 * Math.sin(x / W * 5 + t * 0.4 + ph) + 0.05 * Math.sin(x / W * 13 - t * 0.7)));
      ctx.lineTo(W, H); ctx.closePath();
      const g = ctx.createLinearGradient(0, H * 0.2, 0, H);
      g.addColorStop(0, rgba(c, 0.45)); g.addColorStop(0.5, rgba(c, 0.12)); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.fill();
    }
  } else if (id === 'waves') {
    sky(ctx, W, H, '#F3E8FF', '#FBCFE8');
    const cols = ['#C4A6FF', '#A78BFA', '#F9A8D4', '#8B5CF6'];
    cols.forEach((c, i) => {
      ctx.beginPath(); ctx.moveTo(0, H);
      const base = H * (0.55 + i * 0.1);
      for (let x = 0; x <= W; x += W / 30) ctx.lineTo(x, base + m * 0.04 * Math.sin(x / W * 6.28 * (1 + i * 0.3) + t * (0.6 + i * 0.25)));
      ctx.lineTo(W, H); ctx.closePath(); ctx.fillStyle = rgba(c, 0.55); ctx.fill();
    });
  } else if (id === 'bubbles') {
    sky(ctx, W, H, '#2B1252', '#5B21B6');
    for (const [x, y0, r, sp, ph] of BUBBLES) {
      const y = ((y0 - t * sp * 0.08) % 1 + 1) % 1;
      const cx = x * W + Math.sin(t + ph * 6) * m * 0.02, cy = y * H * 1.2 - H * 0.1;
      const g = ctx.createRadialGradient(cx - r * m * 0.3, cy - r * m * 0.3, 0, cx, cy, r * m);
      g.addColorStop(0, 'rgba(255,255,255,0.35)'); g.addColorStop(0.7, 'rgba(255,182,217,0.12)'); g.addColorStop(1, 'rgba(255,182,217,0)');
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, r * m, 0, 6.28); ctx.fill();
    }
  } else if (id === 'fog') {
    sky(ctx, W, H, '#05050A', '#16111F');
    for (let i = 0; i < 5; i++) {
      const x = ((i * 0.27 + t * 0.012 * (i % 2 ? 1 : -1)) % 1.4 + 1.4) % 1.4 - 0.2;
      glow(ctx, x * W, H * (0.3 + i * 0.13), m * 0.55, '#9CA3AF', 0.13);
    }
    glow(ctx, W * 0.5, H * 0.18, m * 0.25, '#E5E7EB', 0.18 + 0.05 * Math.sin(t * 0.8));
  } else {   // recat: the Recat night (same colours as the app's live card) with drifting glows and the bobbing cat
    sky(ctx, W, H, '#1C0B38', '#3A1A6E');
    glow(ctx, W * (0.5 + 0.35 * Math.sin(t / 9)), H * (0.25 + 0.2 * Math.cos(t / 11)), m * 0.6, '#FFB6D9', 0.35);
    glow(ctx, W * (0.5 - 0.3 * Math.cos(t / 13)), H * (0.6 + 0.18 * Math.sin(t / 8)), m * 0.65, '#8B5CF6', 0.45);
    if (cat) {
      const cw = m * 0.24, ch = cw * (cat.height / cat.width || 1);
      ctx.drawImage(cat, (W - cw) / 2, H * (H > W ? 0.06 : 0.04) + Math.sin(t * 1.6) * m * 0.012, cw, ch);
    }
  }
}

// ---------- text ----------
const seg = typeof Intl !== 'undefined' && Intl.Segmenter ? new Intl.Segmenter('my', { granularity: 'word' }) : null;
function words(text) {
  if (seg) return [...seg.segment(text)].map((s) => s.segment);
  return text.split(/(\s+)/);
}
function wrap(ctx, text, maxW) {
  const lines = []; let cur = '';
  for (const w of words(text)) {
    const next = cur + w;
    if (cur && ctx.measureText(next).width > maxW) { lines.push(cur.trim()); cur = w.trimStart(); } else cur = next;
  }
  if (cur.trim()) lines.push(cur.trim());
  return lines;
}

/** One sentence as a subtitle. look = { color, size (0.6-1.8), pos (top|middle|bottom), box, font }; family = loaded CSS font list. */
export function drawSubtitle(ctx, text, W, H, look, family, topY = null) {
  if (!text) return;
  const m = Math.min(W, H);
  let px = Math.round(m * 0.062 * Math.max(0.6, Math.min(1.8, look.size || 1)));
  const maxW = W * 0.86;
  let lines;
  for (;;) {   // at most 4 lines: the font shrinks before a 5th
    ctx.font = `700 ${px}px ${family}`;
    lines = wrap(ctx, text, maxW);
    if (lines.length <= 4 || px <= 14) break;
    px -= 2;
  }
  const lh = px * 1.55, blockH = lines.length * lh;
  let top;
  if (typeof look.y === 'number') top = Math.min(Math.max(look.y * H - blockH / 2, H * 0.03), H * 0.97 - blockH);
  else top = look.pos === 'top' ? (topY ?? H * 0.08) : look.pos === 'bottom' ? H * 0.9 - blockH : (H - blockH) / 2 + (H > W ? H * 0.04 : 0);
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  lines.forEach((line, i) => {
    const w = ctx.measureText(line).width, x = (W - w) / 2, y = top + lh * i + lh / 2;
    if (look.box) {
      ctx.fillStyle = 'rgba(15,6,32,0.5)';
      const pad = px * 0.35;
      roundRect(ctx, x - pad, y - lh / 2 + px * 0.08, w + pad * 2, lh - px * 0.16, px * 0.3); ctx.fill();
    }
    ctx.lineJoin = 'round'; ctx.lineWidth = Math.max(2, px * 0.12); ctx.strokeStyle = 'rgba(20,8,40,0.85)';
    ctx.strokeText(line, x, y);
    ctx.fillStyle = look.color || '#FFFFFF';
    ctx.fillText(line, x, y);
  });
}
function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
export function drawTitle(ctx, title, W, H, family, below) {
  if (!title) return;
  const m = Math.min(W, H), px = Math.round(m * 0.05);
  ctx.font = `800 ${px}px ${family}`; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  wrap(ctx, title, W * 0.86).slice(0, 2).forEach((line, i) => {
    const w = ctx.measureText(line).width, x = (W - w) / 2, y = below + px * 0.9 + i * px * 1.4;
    ctx.lineJoin = 'round'; ctx.lineWidth = Math.max(3, px * 0.16); ctx.strokeStyle = '#1C0B38'; ctx.strokeText(line, x, y);
    ctx.fillStyle = '#FFD976'; ctx.fillText(line, x, y);
  });
}
/** Where the title goes (under the cat on the Recat background). */
export function titleTop(bg, W, H) {
  const m = Math.min(W, H);
  return bg === 'recat' ? H * (H > W ? 0.06 : 0.04) + m * 0.26 : H * 0.05;
}
/** Where a subtitle placed at the top starts: under the cat and the title. */
export function subtitleTop(bg, title, W, H) {
  const m = Math.min(W, H);
  return (title ? titleTop(bg, W, H) + m * 0.16 : bg === 'recat' ? titleTop(bg, W, H) : H * 0.08);
}

export async function loadCat() {
  const img = new Image(); img.src = `${import.meta.env.BASE_URL}recat.webp`;
  try { await img.decode(); return img; } catch { return null; }
}
export const fontFor = (look) => loadCaptionFont(look?.font || 'sans');

// ---------- the render ----------
/**
 * Draws the whole story video on this device. r = the finished request from the server (cues, aspect, look, title, seconds),
 * soundBlob = the server's AAC sound, loopBlob = the loop video when the background is one. -> { blob, seconds }.
 */
export async function renderStory({ r, look, soundBlob, loopBlob, onProgress = () => {}, signal = { aborted: false } }) {
  const mb = await import('mediabunny');
  const { ALL_FORMATS, BlobSource, BufferTarget, CanvasSource, EncodedAudioPacketSource, EncodedPacketSink, Input, Mp4OutputFormat, Output, VideoSampleSink, canEncodeVideo } = mb;
  const [W, H] = SIZES[r.aspect] || SIZES['9:16'];
  const fps = 24;
  const total = Math.max(1, Number(r.seconds) || 1);
  const bitrate = Math.round(W * H * 2.4);
  if (!(await canEncodeVideo('avc', { width: W, height: H, bitrate }))) throw new Error('This device cannot encode H.264 video');
  const memoryGiB = Number(navigator.deviceMemory) || 3;
  if ((bitrate / 8) * total * 1.25 > Math.min(512, Math.max(160, memoryGiB * 80)) * 1048576) throw new Error('This story is too long to draw on this device');
  const family = await fontFor(look);
  const cat = look.bg === 'recat' ? await loadCat() : null;
  const canvas = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(W, H) : Object.assign(document.createElement('canvas'), { width: W, height: H });
  const ctx = canvas.getContext('2d');
  const output = new Output({ format: new Mp4OutputFormat(), target: new BufferTarget() });
  const vSource = new CanvasSource(canvas, { codec: 'avc', bitrate, hardwareAcceleration: 'prefer-hardware' });
  output.addVideoTrack(vSource, { frameRate: fps });
  const aInput = new Input({ source: new BlobSource(soundBlob), formats: ALL_FORMATS });
  const aTrack = await aInput.getPrimaryAudioTrack();
  if (!aTrack) throw new Error('The sound has no audio');
  const aSource = new EncodedAudioPacketSource(aTrack.codec);
  output.addAudioTrack(aSource);
  const aConfig = await aTrack.getDecoderConfig();
  let loopInput = null, frames = null, lastSample = null;
  try {
    await output.start();
    const n = Math.round(total * fps);
    if (loopBlob) {   // the loop video's frames, again and again (t modulo its length)
      loopInput = new Input({ source: new BlobSource(loopBlob), formats: ALL_FORMATS });
      const vt = await loopInput.getPrimaryVideoTrack();
      const dur = Math.max(0.5, await loopInput.computeDuration());
      const times = (function* () { for (let i = 0; i < n; i++) yield ((i / fps) % dur); }());
      frames = new VideoSampleSink(vt).samplesAtTimestamps(times)[Symbol.asyncIterator]();
    }
    const cues = r.cues || [];
    const tTop = titleTop(look.bg, W, H), subTop = subtitleTop(look.bg, r.title, W, H);
    let ci = 0;
    for (let i = 0; i < n; i++) {
      if (signal.aborted) throw new Error('aborted');
      const t = i / fps;
      if (frames) {
        const { value } = await frames.next();
        if (value && value !== lastSample) { lastSample?.close?.(); lastSample = value; }
        ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
        lastSample?.drawWithFit(ctx, { fit: 'cover' });
        ctx.fillStyle = 'rgba(10,4,24,0.25)'; ctx.fillRect(0, 0, W, H);   // a little darker: the subtitle stays readable on any picture
      } else {
        drawAnimation(ctx, look.bg, W, H, t, cat);
      }
      if (r.title) drawTitle(ctx, r.title, W, H, family, tTop);
      while (ci < cues.length && cues[ci][1] + 0.25 < t) ci++;
      const cue = ci < cues.length && cues[ci][0] <= t ? cues[ci][2] : '';
      drawSubtitle(ctx, cue, W, H, look, family, subTop);
      await vSource.add(t, 1 / fps);
      if (i % 12 === 0) onProgress(0.95 * (i / n));
    }
    let first = true;
    for await (const packet of new EncodedPacketSink(aTrack).packets()) {
      if (signal.aborted) throw new Error('aborted');
      await aSource.add(packet, first ? { decoderConfig: aConfig } : undefined);
      first = false;
    }
    await output.finalize();
    onProgress(1);
    return { blob: new Blob([output.target.buffer], { type: 'video/mp4' }), seconds: total };
  } finally {
    lastSample?.close?.();
    if (output.state !== 'finalized' && output.state !== 'canceled') await output.cancel().catch(() => {});
    aInput.dispose();
    loopInput?.dispose();
  }
}
