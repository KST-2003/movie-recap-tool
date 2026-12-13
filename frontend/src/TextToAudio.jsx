import React, { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { isNative, saveToDevice, saveVideoToPhotos } from './native.js';
import BgMusicPicker from './BgMusicPicker.jsx';
import { ANIMATIONS, COLORS, DEFAULT_LOOK, SIZES, drawAnimation, drawSubtitle, drawTitle, fontFor, loadCat, subtitleTop, titleTop } from './storyRender.js';

// Text to audio (owner, 2026-12-07/08; backend/text_audio.py): pasted or uploaded text (.txt .docx .pdf) read aloud by our Nara voices in a
// chosen tone. AUDIO (MP3 + .srt) is free. A STORY VIDEO costs credits and is drawn on this phone (storyRender.js): background (code
// animation or loop video), title, subtitles in the user's colour / size / place, shown live in the preview before making it.
const VOICES = [
  ['nara:shoon', 'Hla Hla', 'လှလှ', 'female', 14.7], ['nara:thazin', 'Nwe Nwe', 'နွယ်နွယ်', 'female', 14.3],
  ['nara:ko-banyar', 'Zayar', 'ဇေယျာ', 'male', 17.3], ['nara:htet-myat', 'Kaung', 'ကောင်း', 'male', 14.6],
];
const TONES = [['standard', 'Standard', 'ပုံမှန်', '🙂'], ['story', 'Storytelling', 'ပုံပြော', '📖'], ['drama', 'Drama', 'ဒရာမာ', '🎭'],
  ['horror', 'Horror', 'သရဲ', '👻'], ['comedy', 'Comedy', 'ဟာသ', '😄']];
const TONE_SPEED = { standard: 1, story: 0.95, drama: 0.92, horror: 0.9, comedy: 1.08 };   // = backend TONES (length estimate)
const SHAPES = [['9:16', 'Tall 9:16'], ['16:9', 'Wide 16:9'], ['1:1', 'Square 1:1']];
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
const firstSentence = (text) => (text.trim().match(/[^။.!?\n]+[။.!?]?/) || [''])[0].trim().slice(0, 110);

export default function TextToAudio({ apiBase, active = true }) {
  const { tr, trs, lang } = useI18n();
  const my = lang === 'my';
  const [info, setInfo] = useState(null);
  const [text, setText] = useState('');
  const [title, setTitle] = useState('');
  const [voice, setVoice] = useState('nara:shoon');
  const [tone, setTone] = useState('standard');
  const [speed, setSpeed] = useState(1);
  const [kind, setKind] = useState('audio');
  const [shape, setShape] = useState('9:16');
  const [look, setLook] = useState(DEFAULT_LOOK);
  const [music, setMusic] = useState('');
  const [volume, setVolume] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [current, setCurrent] = useState(null);
  const [playing, setPlaying] = useState('');
  const sample = useRef(null);
  const fileRef = useRef(null);

  const load = useCallback(() => axios.get(`${apiBase}/api/text-audio`).then((r) => {
    setInfo(r.data);
    const run = (r.data.items || []).find((x) => x.status === 'queued' || x.status === 'running');
    setCurrent((c) => run || (c && (r.data.items || []).find((x) => x.id === c.id)) || null);
  }).catch(() => setInfo((v) => v || { available: false, items: [] })), [apiBase]);
  useEffect(() => { if (active) load(); }, [active, load]);
  const running = current && (current.status === 'queued' || current.status === 'running');
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => axios.get(`${apiBase}/api/text-audio/${current.id}`).then((r) => {
      setCurrent(r.data);
      if (r.data.status === 'done' || r.data.status === 'error') load();
    }).catch(() => {}), 2500);
    return () => clearInterval(t);
  }, [running, current?.id, apiBase, load]);
  useEffect(() => () => sample.current?.pause(), []);

  const max = info?.max_chars || 110000;
  const loops = info?.loops || [];
  const v = VOICES.find((x) => x[0] === voice) || VOICES[0];
  const seconds = text.trim() ? text.trim().length / (v[4] * speed * (TONE_SPEED[tone] || 1)) : 0;
  const rate = kind === 'video' ? (info?.credits_per_minute ?? 1) : 0;   // the audio is free
  const credits = Math.ceil((rate * seconds / 60) * 10) / 10;

  const play = (id) => {
    sample.current?.pause();
    if (playing === id) { setPlaying(''); return; }
    const a = new Audio(`${apiBase}/api/standard-samples/${id.replace('nara:', '')}.wav`);
    sample.current = a; setPlaying(id);
    a.onended = () => setPlaying('');
    a.play().catch(() => setPlaying(''));
  };
  const upload = async (e) => {
    const f = e.target.files?.[0]; e.target.value = '';
    if (!f) return;
    setMsg('');
    const form = new FormData(); form.append('file', f);
    try {
      const { data } = await axios.post(`${apiBase}/api/text-audio/read`, form);
      setText(data.text.slice(0, max));
      if (!title) setTitle(f.name.replace(/\.[a-z0-9]{2,5}$/i, '').slice(0, 80));
      if (data.too_long) setMsg(tr('This file is longer than {n} characters: only the beginning was kept.', { n: max.toLocaleString('en-US') }));
    } catch (err) {
      setMsg(trs(err.response?.data?.detail) || tr('This file could not be read. Please upload a .txt, .docx or .pdf file, or paste the text.'));
    }
  };
  const make = async () => {
    setBusy(true); setMsg('');
    const form = new FormData();
    form.append('text', text); form.append('voice', voice); form.append('speed', String(speed)); form.append('kind', kind);
    form.append('aspect', shape); form.append('title', title); form.append('tone', tone);
    if (kind === 'video') form.append('look', JSON.stringify(look));
    if (music) form.append('music', music);
    if (music && volume != null) form.append('music_volume', String(Math.min(volume, 0.6)));
    try {
      const { data } = await axios.post(`${apiBase}/api/text-audio`, form);
      setCurrent({ ...data, autoRender: kind === 'video' });
      load();
    } catch (err) {
      setMsg(trs(err.response?.data?.detail) || tr('Could not reach the server.'));
    } finally { setBusy(false); }
  };
  const save = (f, name) => {
    if (isNative) saveToDevice(`${apiBase}${f.download_url}`, name, tr('Save'));
    else window.open(`${apiBase}${f.download_url}`, '_blank');
  };
  const remove = async (id) => {
    try { await axios.delete(`${apiBase}/api/text-audio/${id}`); } catch { /* list reloads */ }
    if (current?.id === id) setCurrent(null);
    load();
  };

  if (info && !info.available) {
    return <p className="rounded-2xl border border-dashed border-violet-200 bg-white/70 p-4 text-sm text-ink-soft">{tr('Text to audio is not available right now. Please try again later.')}</p>;
  }
  const chip = (on) => `rounded-2xl border px-3 py-2 text-sm font-semibold transition ${on ? 'border-violet-500 bg-violet-500 text-white shadow-pop' : 'border-violet-200 bg-white text-ink-soft hover:border-violet-400'}`;
  const small = (on) => `rounded-full border px-3 py-1.5 text-xs font-semibold transition ${on ? 'border-violet-500 bg-violet-500 text-white' : 'border-violet-200 bg-white text-ink-soft'}`;
  const done = (info?.items || []).filter((x) => x.status === 'done' && x.id !== current?.id).slice(0, 6);
  const set = (k, val) => setLook((l) => ({ ...l, [k]: val }));
  const loop = loops.find((l) => l.id === look.bg);

  return (
    <div className="space-y-4" data-testid="text-to-audio">
      <div className="space-y-4 rounded-3xl border border-violet-100 bg-white p-4 shadow-card">
        {/* text */}
        <div>
          <div className="flex items-center justify-between gap-2">
            <label className="text-sm font-semibold text-ink" htmlFor="tta-text">{tr('Your text')}</label>
            <button type="button" onClick={() => fileRef.current?.click()} className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-600 ring-1 ring-violet-200 hover:bg-violet-100">
              📄 {tr('Upload a file')}
            </button>
            <input ref={fileRef} type="file" accept=".txt,.md,.srt,.docx,.pdf,text/plain,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="hidden" onChange={upload} data-testid="tta-file" />
          </div>
          <textarea id="tta-text" value={text} onChange={(e) => setText(e.target.value.slice(0, max))} rows={8}
            placeholder={tr('Paste or type a story, an article or any Burmese text here…')}
            className="mt-2 w-full resize-y rounded-2xl border border-violet-100 bg-page px-4 py-3 text-[16px] leading-relaxed text-ink outline-none focus:border-violet-400 sm:text-sm" />
          <div className="mt-1 flex justify-between text-[11px] text-ink-faint">
            <span>{tr('.txt, .docx (Word) or .pdf files')}</span>
            <span>{text.length.toLocaleString('en-US')} / {max.toLocaleString('en-US')}</span>
          </div>
        </div>

        {/* voice */}
        <div>
          <p className="text-sm font-semibold text-ink">{tr('Voice')}</p>
          <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {VOICES.map(([id, en, mm, g]) => (
              <div key={id} className={`flex items-center gap-1 rounded-2xl border p-1 pl-3 ${voice === id ? 'border-violet-500 bg-violet-50' : 'border-violet-100 bg-white'}`}>
                <button type="button" onClick={() => setVoice(id)} className="min-w-0 flex-1 py-1 text-left">
                  <span className="block truncate text-sm font-semibold text-ink">{my ? mm : en}</span>
                  <span className="block text-[11px] text-ink-faint">{tr(g === 'female' ? 'Female' : 'Male')}</span>
                </button>
                <button type="button" onClick={() => play(id)} aria-label={tr('Play sample')}
                  className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-violet-100 text-violet-600 hover:bg-violet-200">{playing === id ? '■' : '▶'}</button>
              </div>
            ))}
          </div>
          <p className="mt-3 text-xs font-semibold text-ink-soft">{tr('Tone')}</p>
          <div className="mt-1.5 flex flex-wrap gap-2" data-testid="tta-tones">
            {TONES.map(([id, en, mm, icon]) => <button key={id} type="button" onClick={() => setTone(id)} className={small(tone === id)}>{icon} {my ? mm : en}</button>)}
          </div>
          <label className="mt-3 flex items-center gap-3 text-xs text-ink-soft">
            <span className="w-24 shrink-0">{tr('Speed')} {speed.toFixed(2)}x</span>
            <input type="range" min="0.8" max="1.4" step="0.05" value={speed} onChange={(e) => setSpeed(Number(e.target.value))} className="flex-1 accent-violet-500" />
          </label>
        </div>

        {/* result kind */}
        <div>
          <p className="text-sm font-semibold text-ink">{tr('What do you want back?')}</p>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setKind('audio')} className={chip(kind === 'audio')}>🎧 {tr('Audio (MP3)')} · {tr('free')}</button>
            <button type="button" onClick={() => setKind('video')} className={chip(kind === 'video')}>🎬 {tr('Story video')}</button>
          </div>
          <p className="mt-1.5 text-[11px] text-ink-faint">{kind === 'video'
            ? tr('A moving background, your text as subtitles, the voice and music. Made on this phone: keep the app open while it is drawn.')
            : tr('The voice as one MP3 file, with a subtitle file (.srt).')}</p>
        </div>
        {kind === 'video' && (
          <div className="space-y-3 rounded-2xl bg-violet-50/60 p-3" data-testid="tta-look">
            <div className="flex flex-wrap gap-2">
              {SHAPES.map(([id, label]) => <button key={id} type="button" onClick={() => setShape(id)} className={small(shape === id)}>{tr(label)}</button>)}
            </div>
            <StoryPreview apiBase={apiBase} shape={shape} look={look} onMove={(y) => set('y', y)} loop={loop} title={title} text={firstSentence(text) || tr('Your sentence appears here, one at a time, while the voice reads it.')} />
            <div>
              <p className="text-xs font-semibold text-ink-soft">{tr('Background')}</p>
              <div className="mt-1.5 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
                {ANIMATIONS.map((a) => <button key={a.id} type="button" onClick={() => set('bg', a.id)} className={`shrink-0 ${small(look.bg === a.id)}`}>✨ {my ? a.name_my : a.name}</button>)}
                {loops.map((l) => (
                  <button key={l.id} type="button" onClick={() => set('bg', l.id)}
                    className={`relative h-9 w-16 shrink-0 overflow-hidden rounded-xl border-2 ${look.bg === l.id ? 'border-violet-500' : 'border-transparent'}`} title={my ? l.name_my : l.name}>
                    {l.poster && <img src={`${apiBase}${l.poster}`} alt="" className="absolute inset-0 h-full w-full object-cover" />}
                    <span className="absolute inset-x-0 bottom-0 truncate bg-black/50 px-1 text-[9px] font-semibold text-white">{my ? l.name_my : l.name}</span>
                  </button>
                ))}
              </div>
            </div>
            <div>
              <p className="text-xs font-semibold text-ink-soft">{tr('Subtitle colour')}</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                {COLORS.map((c) => <button key={c} type="button" onClick={() => set('color', c)} aria-label={c}
                  className={`h-8 w-8 rounded-full border-2 shadow-sm ${look.color === c ? 'border-violet-600 ring-2 ring-violet-300' : 'border-white'}`} style={{ background: c }} />)}
                <input type="color" value={look.color} onChange={(e) => set('color', e.target.value)} className="h-8 w-10 cursor-pointer rounded-lg border border-violet-200 bg-white" aria-label={tr('Other colour')} />
              </div>
            </div>
            <label className="flex items-center gap-3 text-xs text-ink-soft">
              <span className="w-24 shrink-0">{tr('Subtitle size')} {Math.round(look.size * 100)}%</span>
              <input type="range" min="0.6" max="1.8" step="0.05" value={look.size} onChange={(e) => set('size', Number(e.target.value))} className="flex-1 accent-violet-500" />
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2 text-xs text-ink-soft">
                <input type="checkbox" checked={look.box} onChange={(e) => set('box', e.target.checked)} className="accent-violet-500" /> {tr('Dark box behind the text')}
              </label>
            </div>
            <input value={title} onChange={(e) => setTitle(e.target.value.slice(0, 80))} placeholder={tr('Title on the video (optional)')}
              className="w-full rounded-2xl border border-violet-100 bg-white px-4 py-2.5 text-[16px] text-ink outline-none focus:border-violet-400 sm:text-sm" />
          </div>
        )}
        <BgMusicPicker apiBase={apiBase} value={music} onChange={setMusic} volume={volume} onVolume={setVolume} />

        {msg && <p className="rounded-2xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{msg}</p>}
        <button type="button" onClick={make} disabled={busy || running || !text.trim()}
          className="btn-candy animate-shimmer w-full rounded-2xl py-3.5 font-bold text-white shadow-pop disabled:opacity-50">
          {busy ? '…' : `${tr(kind === 'video' ? 'Make the story video' : 'Make the audio')}${text.trim() ? ` · ~${mmss(seconds)} · ${credits > 0 ? tr('{n} credits', { n: credits }) : tr('free')}` : ''}`}
        </button>
      </div>

      {current && <ResultCard key={current.id} r={current} apiBase={apiBase} running={running} onSave={save} onDelete={remove} tr={tr} />}

      {done.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">{tr('Made before')}</h3>
          {done.map((r) => <ResultCard key={r.id} r={r} apiBase={apiBase} small onSave={save} onDelete={remove} tr={tr} />)}
        </div>
      )}
    </div>
  );
}

/** The story video as it will look, moving: same drawing code as the render (storyRender.js), at a small size. */
function StoryPreview({ apiBase, shape, look, onMove, loop, title, text }) {
  const { tr } = useI18n();
  const canvas = useRef(null);
  const video = useRef(null);
  const state = useRef({});
  state.current = { look, title, text, loop };
  const [W, H] = SIZES[shape] || SIZES['9:16'];
  const scale = 360 / Math.max(W, H);
  const w = Math.round(W * scale), h = Math.round(H * scale);
  const dragging = useRef(false);
  const moveTo = (e) => {   // drag up / down: the subtitle's middle follows the finger
    const box = canvas.current?.getBoundingClientRect();
    if (!box?.height) return;
    onMove(Math.round(Math.min(0.95, Math.max(0.05, (e.clientY - box.top) / box.height)) * 1000) / 1000);
  };
  useEffect(() => {
    let raf, alive = true, cat = null, family = 'sans-serif', fontFor_ = '';
    loadCat().then((c) => { cat = c; });
    const tick = () => {
      if (!alive) return;
      const c = canvas.current, ctx = c?.getContext('2d');
      const { look: lk, title: tt, text: tx, loop: lp } = state.current;
      if (lk.font !== fontFor_) { fontFor_ = lk.font; fontFor(lk).then((f) => { family = f; }); }
      if (ctx) {
        const t = performance.now() / 1000;
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        const vid = video.current;
        if (lp && vid && vid.readyState >= 2) {
          const k = Math.max(W / vid.videoWidth, H / vid.videoHeight);
          const vw = vid.videoWidth * k, vh = vid.videoHeight * k;
          ctx.drawImage(vid, (W - vw) / 2, (H - vh) / 2, vw, vh);
          ctx.fillStyle = 'rgba(10,4,24,0.25)'; ctx.fillRect(0, 0, W, H);
        } else {
          drawAnimation(ctx, lp ? 'recat' : lk.bg, W, H, t, cat);
        }
        if (tt) drawTitle(ctx, tt, W, H, family, titleTop(lk.bg, W, H));
        drawSubtitle(ctx, tx, W, H, lk, family, subtitleTop(lk.bg, tt, W, H));
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => { alive = false; cancelAnimationFrame(raf); };
  }, [W, H, scale]);
  return (
    <div className="flex flex-col items-center" data-testid="tta-preview">
      <canvas ref={canvas} width={w} height={h} className="cursor-ns-resize touch-none rounded-2xl bg-black shadow-card" style={{ width: Math.min(w, H > W ? 220 : 320), height: 'auto' }}
        onPointerDown={(e) => { dragging.current = true; try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* unknown pointer */ } moveTo(e); }}
        onPointerMove={(e) => { if (dragging.current) moveTo(e); }}
        onPointerUp={() => { dragging.current = false; }} onPointerCancel={() => { dragging.current = false; }} />
      <p className="mt-1.5 text-[11px] text-ink-faint">↕ {tr('Drag up or down to place the subtitle')}</p>
      {loop && <video ref={video} src={`${apiBase}${loop.url}`} muted loop autoPlay playsInline crossOrigin="anonymous" className="hidden" />}
    </div>
  );
}

function ResultCard({ r, apiBase, running, small, onSave, onDelete, tr }) {
  const [open, setOpen] = useState(!small);
  const [draw, setDraw] = useState({ state: 'idle', pct: 0, url: '', error: '' });
  const signal = useRef({ aborted: false });
  const f = r.files || {};
  const base = (r.title || 'recat-story').replace(/[^\p{L}\p{N}\- ]+/gu, '').trim().slice(0, 40) || 'recat-story';
  const deviceVideo = r.kind === 'video' && r.device && r.status === 'done' && f.sound;

  const render = useCallback(async () => {
    signal.current = { aborted: false };
    setDraw({ state: 'drawing', pct: 0, url: '', error: '' });
    let lock = null;
    try { lock = await navigator.wakeLock?.request('screen'); } catch { /* optional */ }
    try {
      const look = { ...DEFAULT_LOOK, ...(r.look || {}) };
      const sound = await (await fetch(`${apiBase}${f.sound.url}`)).blob();
      let loopBlob = null;
      if (!ANIMATIONS.some((a) => a.id === look.bg)) {
        const res = await fetch(`${apiBase}/api/story-loops/${look.bg}.mp4`);
        if (res.ok) loopBlob = await res.blob(); else look.bg = 'recat';
      }
      const { renderStory } = await import('./storyRender.js');
      const out = await renderStory({ r, look, soundBlob: sound, loopBlob, signal: signal.current, onProgress: (p) => setDraw((d) => ({ ...d, pct: Math.round(p * 100) })) });
      setDraw({ state: 'done', pct: 100, url: URL.createObjectURL(out.blob), error: '' });
    } catch (e) {
      setDraw({ state: 'error', pct: 0, url: '', error: signal.current.aborted ? tr('Stopped.') : tr('This phone could not make the video. Try again, or choose a shorter text.') });
    } finally { try { await lock?.release(); } catch { /* ignore */ } }
  }, [apiBase, r, f.sound, tr]);
  useEffect(() => { if (r.autoRender && deviceVideo && draw.state === 'idle') render(); }, [r.autoRender, deviceVideo]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { signal.current.aborted = true; }, []);

  const saveVideo = async () => {
    if (isNative && await saveVideoToPhotos(draw.url, `${base}.mp4`)) { setDraw((d) => ({ ...d, saved: true })); return; }
    if (isNative) { saveToDevice(draw.url, `${base}.mp4`, tr('Save')); return; }
    const a = document.createElement('a'); a.href = draw.url; a.download = `${base}.mp4`; a.click();
  };

  return (
    <div className="space-y-3 rounded-3xl border border-violet-100 bg-white p-4 shadow-card">
      <div className="flex items-start gap-3">
        <div className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-violet-500 to-pink-400 text-lg text-white">{r.kind === 'video' ? '🎬' : '🎧'}</div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-ink">{r.title || r.preview || tr('Your text')}</p>
          <p className="text-[11px] text-ink-faint">{r.seconds ? mmss(r.seconds) : ''}{r.credits ? ` · ${tr('{n} credits', { n: r.credits })}` : ''}</p>
        </div>
        {small && r.status === 'done' && <button type="button" onClick={() => setOpen(!open)} className="text-xs font-semibold text-violet-600">{open ? tr('Hide') : tr('Open')}</button>}
      </div>
      {running && (
        <div>
          <div className="h-2 overflow-hidden rounded-full bg-violet-100"><div className="h-full rounded-full bg-gradient-to-r from-violet-500 to-pink-400 transition-all" style={{ width: `${Math.max(3, r.progress || 0)}%` }} /></div>
          <p className="mt-1.5 text-xs text-ink-soft">{tr(r.stage || 'Queued')} · {r.progress || 0}%</p>
        </div>
      )}
      {r.status === 'error' && <p className="rounded-2xl bg-amber-50 px-3 py-2 text-sm text-amber-700">{tr(r.error || "We couldn't make this audio right now. Your credits were given back. Please try again later.")}</p>}
      {r.status === 'done' && open && (
        <>
          {deviceVideo && draw.state === 'drawing' && (
            <div data-testid="tta-drawing">
              <div className="h-2 overflow-hidden rounded-full bg-violet-100"><div className="h-full rounded-full bg-gradient-to-r from-violet-500 to-pink-400 transition-all" style={{ width: `${Math.max(3, draw.pct)}%` }} /></div>
              <p className="mt-1.5 flex items-center justify-between text-xs text-ink-soft">
                <span>{tr('Making the video on this phone: {n}% · keep the app open', { n: draw.pct })}</span>
                <button type="button" onClick={() => { signal.current.aborted = true; }} className="font-semibold text-rose-600">{tr('Stop')}</button>
              </p>
            </div>
          )}
          {deviceVideo && draw.state === 'error' && <p className="rounded-2xl bg-amber-50 px-3 py-2 text-sm text-amber-700">{draw.error}</p>}
          {draw.url && <video src={draw.url} controls playsInline className="max-h-[60vh] w-full rounded-2xl bg-black" />}
          {f.video && <video src={f.video.url} controls playsInline className="max-h-[60vh] w-full rounded-2xl bg-black" />}
          {f.audio && <audio src={f.audio.url} controls className="w-full" />}
          <div className="flex flex-wrap gap-2">
            {deviceVideo && (draw.state === 'idle' || draw.state === 'error') && (
              <button type="button" onClick={render} className="rounded-2xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-pop" data-testid="tta-render">🎬 {tr('Make the video on this phone')}</button>
            )}
            {draw.url && <button type="button" onClick={saveVideo} className="rounded-2xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-pop">⬇ {draw.saved ? tr('Saved to your Photos.') : tr('Save video')}</button>}
            {f.video && <button type="button" onClick={() => onSave(f.video, `${base}.mp4`)} className="rounded-2xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-pop">⬇ {tr('Download video')}</button>}
            {f.audio && <button type="button" onClick={() => onSave(f.audio, `${base}.mp3`)} className="rounded-2xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-pop">⬇ {tr('Download MP3')}</button>}
            {f.srt && <button type="button" onClick={() => onSave(f.srt, `${base}.srt`)} className="rounded-2xl border border-violet-200 bg-white px-4 py-2 text-sm font-semibold text-ink-soft">{tr('Subtitles (.srt)')}</button>}
            <button type="button" onClick={() => onDelete(r.id)} className="ml-auto rounded-2xl px-3 py-2 text-xs font-semibold text-rose-600 hover:bg-rose-50">{tr('Delete')}</button>
          </div>
        </>
      )}
    </div>
  );
}
