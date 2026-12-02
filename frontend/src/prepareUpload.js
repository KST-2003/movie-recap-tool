// Make the chosen video fit before it is uploaded (owner, 2026-12-03):
//  - only the part the user chose (start..end) is kept, so a 2-hour file with 2 minutes left uploads only those 2 minutes;
//  - a file still over the upload limit (200 MB) is re-encoded smaller on this device (720p H.264, bitrate sized to the limit).
// Cutting copies the encoded frames (fast, no quality loss); it ends on key frames INSIDE the range ('shrink'), so the result is
// never longer than the user may use (the server would refuse a video that needs more minutes than are left).
// Loaded lazily (mediabunny is big): import('./prepareUpload.js') only when a file needs it.
import { ALL_FORMATS, BlobSource, BufferTarget, Conversion, ConversionCanceledError, Input, Mp4OutputFormat, Output, canEncodeVideo } from 'mediabunny';

export class PrepareCancelled extends Error {
  constructor() { super('Cancelled'); this.cancelled = true; }
}

const mb = (n) => n * 1024 * 1024;

// How the file has to change: { trim, shrink }. `duration` = the file's length in seconds (read by the page), `maxBytes` = the
// upload limit. A trimmed part is estimated from the file's average bitrate.
export function plan(file, { start = 0, end = null, duration, maxBytes }) {
  const dur = duration || 0;
  const e = end == null ? dur : end;
  const trim = dur > 0 && (start > 0.5 || e < dur - 0.5);
  const partBytes = dur > 0 ? file.size * ((e - start) / dur) : file.size;
  return { trim, shrink: partBytes > maxBytes * 0.97, start, end: e, partBytes };
}

export async function canShrink() {
  try { return typeof VideoEncoder !== 'undefined' && !!(await canEncodeVideo('avc', { width: 1280, height: 720, bitrate: 2e6 })); }
  catch (e) { return false; }
}

async function convert(file, { start, end, shrink, maxBytes, onProgress, cancelRef }) {
  const input = new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
  const output = new Output({ format: new Mp4OutputFormat({ fastStart: 'in-memory' }), target: new BufferTarget() });
  const len = Math.max(1, end - start);
  let video;
  let audio;
  if (shrink) {
    // whole budget minus ~128 kbit/s of sound, kept between 0.6 and 6 Mbit/s; picture at most 720p on its short side
    const bits = (maxBytes * 0.92 * 8) / len - 128e3;
    const bitrate = Math.round(Math.max(6e5, Math.min(6e6, bits)));
    video = async (track) => {
      const w = track.displayWidth; const h = track.displayHeight;
      const k = Math.min(1, 720 / Math.min(w, h));
      const even = (n) => Math.max(2, Math.round((n * k) / 2) * 2);
      return { codec: 'avc', bitrate, width: even(w), height: even(h), fit: 'contain', forceTranscode: true };
    };
    audio = { codec: 'aac', bitrate: 128e3 };
  }
  const conv = await Conversion.init({
    input, output, tracks: 'primary', video, audio,
    trim: { start, end },
    copy: shrink ? false : { boundaryPolicy: 'shrink' },
    showWarnings: false,
  });
  if (!conv.isValid) throw new Error(`cannot convert: ${(conv.discardedTracks || []).map((d) => d.reason).join(', ')}`);
  conv.onProgress = (p) => onProgress?.(p);
  if (cancelRef) cancelRef.current = () => conv.cancel();
  try {
    await conv.execute();
  } catch (e) {
    if (e instanceof ConversionCanceledError) throw new PrepareCancelled();
    throw e;
  } finally {
    if (cancelRef) cancelRef.current = null;
  }
  const name = (file.name || 'video').replace(/\.[^.]+$/, '') + '.mp4';
  return new File([output.target.buffer], name, { type: 'video/mp4' });
}

// Returns the file to upload (the original when nothing needs to change). onProgress(stage, fraction):
// stage 'cut' = copying the chosen part, 'shrink' = re-encoding smaller. cancelRef.current() cancels the running step.
export async function prepareVideo(file, { start = 0, end = null, duration, maxBytes = mb(200), onProgress, cancelRef } = {}) {
  const p = plan(file, { start, end, duration, maxBytes });
  if (!p.trim && !p.shrink) return file;
  let out = file;
  if (p.trim) {
    out = await convert(file, { start: p.start, end: p.end, shrink: false, maxBytes, onProgress: (f) => onProgress?.('cut', f), cancelRef });
    if (out.size <= maxBytes) return out;
  }
  if (!(await canShrink())) throw Object.assign(new Error('too big'), { tooBig: true });
  const from = p.trim ? 0 : p.start;
  const to = p.trim ? Math.max(1, p.end - p.start) : p.end;
  out = await convert(out, { start: from, end: to, shrink: true, maxBytes, onProgress: (f) => onProgress?.('shrink', f), cancelRef });
  if (out.size > maxBytes) throw Object.assign(new Error('still too big'), { tooBig: true });
  return out;
}
