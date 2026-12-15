import Select from './Select.jsx';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useI18n } from './i18n.jsx';
import { voiceLabel } from './voiceNames.js';
import { DEFAULT_CAPTION_STYLE } from './captionFonts.js';
import CaptionStyleControls from './CaptionStyleControls.jsx';

const TEMPOS = [null, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5];
const RECAP_TEMPOS = TEMPOS.filter((t) => t == null || t >= 1);   // recap: a voice is never slowed below 1x (owner 2026-12-15)
const DEFAULT_MODEL = { a: 0.16, b: 0.7 };

// Same formula as backend/duration_model.py: seconds a voice needs for a line, predicted without calling the TTS.
export function syllables(text) {
  let n = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text.charCodeAt(i);
    if (c >= 0x1000 && c <= 0x1021 && (i === 0 || text[i - 1] !== '\u1039') && !(i + 1 < text.length && text[i + 1] === '\u103a')) n += 1;
    else if (c >= 0x1023 && c <= 0x1027) n += 1;
  }
  if (n === 0) n = Math.max(1, Math.round([...text].filter((ch) => /[a-z0-9]/i.test(ch)).length / 3));
  return n;
}
// one colour per character (timeline blocks, badges): [normal, selected/active edge]
const PALETTE = ['#7c3aed', '#0891b2', '#d97706', '#db2777', '#059669', '#2563eb', '#dc2626', '#65a30d'];
const MIN_LEN = 0.2; // shortest a line may be, seconds
const fmt = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

/**
 * CapCut-mobile style timeline for a finished job. The timeline is in SOURCE-video time:
 *  - subtitle track: one block per line; drag a block's edge to move the scene boundary (snaps to scene cuts)
 *  - voice track: how long the voice runs; red = longer than its slot (will be sped up / slow the video)
 *  - tap a block to edit its text, voice speed or delete it; "Split" adds a line at the playhead
 * Edits are applied with one re-render; only changed lines are re-voiced.
 */
export default function Editor({ project, videoRef, busy, onApply, finish = null, onFinish = () => {}, hasBackground = false, editPrice = null, voices = [], looks = [], narrators = [], gpuLooks = [], standardVoices = [], playingVoice = null, onPlaySample = () => {}, onPreviewLine = null, previewing = null }) {
  const { tr, lang } = useI18n();
  const duration = project.source_duration;
  const model = project.voice_model || DEFAULT_MODEL;
  const predict = (text) => model.a * syllables(text) + model.b;
  const cuts = project.cuts || [];
  const initial = useMemo(
    () => project.segments.map((s) => ({ key: String(s.id), id: s.id, speaker: s.speaker || null, start: s.start, text: s.text, source_text: s.source_text || '', tempo: s.tempo ?? null })),
    [project]
  );
  const meta = useMemo(() => Object.fromEntries(project.segments.map((s) => [String(s.id), s])), [project]);
  const [lines, setLines] = useState(initial);
  const [selected, setSelected] = useState(initial[0]?.key ?? null);
  const [pps, setPps] = useState(48); // pixels per second (zoom)
  const [srcT, setSrcT] = useState(0); // playhead, source time
  const [playing, setPlaying] = useState(false);
  const scroller = useRef(null);
  const nextKey = useRef(1);
  const speakerIds = Object.keys(project.speakers || {});
  const subsOnly = project.output === 'subtitles';
  const colorOf = (sid) => (sid && speakerIds.includes(sid) ? PALETTE[speakerIds.indexOf(sid) % PALETTE.length] : PALETTE[0]);
  const [speakerVoices, setSpeakerVoices] = useState(() => Object.fromEntries(speakerIds.map((s) => [s, project.speakers[s].voice])));
  const [movedTo, setMovedTo] = useState({}); // character -> character its lines were moved to (shown in the 'move all lines' select)
  const liveCount = (sid) => lines.filter((l) => l.speaker === sid).length;
  const isStandard = /^(azure|nara)/.test(String(project.tts_model || ''));
  // Standard: Azure (Moe Moe = 'Kore', Ko Ko = 'Charon') + Nara voices ('nara:<voice>'). ONE engine per video: never Nara and Azure mixed.
  const stdList = standardVoices.length ? standardVoices : [
    { id: 'Kore', name: 'Moe Moe', name_my: 'မိုးမိုး', engine: 'azure', gender: 'female', sample_url: '/api/azure-samples/female.wav' },
    { id: 'Charon', name: 'Ko Ko', name_my: 'ကိုကို', engine: 'azure', gender: 'male', sample_url: '/api/azure-samples/male.wav' }];
  const maleNames = new Set(voices.filter((v) => v.gender === 'male').map((v) => v.name));
  const stdOf = (name, gender) => {   // any stored voice -> the Standard voice it plays as (a Gemini name stands for its gender on Azure)
    if (stdList.some((v) => v.id === name)) return name;
    return maleNames.has(name) || (!voices.some((v) => v.name === name) && gender === 'male') ? 'Charon' : 'Kore';
  };
  const stdEntry = (id) => stdList.find((v) => v.id === id) || stdList.find((v) => v.gender === (id === 'Charon' ? 'male' : 'female')) || stdList[0];
  const engineOf = (id) => (String(id).startsWith('nara:') ? 'nara' : 'azure');
  const [engineMoved, setEngineMoved] = useState(false);
  const pickStd = (sid, v) => {
    const next = { ...speakerVoices, [sid]: v };
    let moved = false;
    for (const o of speakerIds) {
      if (o === sid) continue;
      const cur = stdOf(next[o], project.speakers[o].gender);
      if (engineOf(cur) !== engineOf(v)) {
        const g = stdEntry(cur).gender;
        const alt = stdList.find((x) => engineOf(x.id) === engineOf(v) && x.gender === g) || stdList.find((x) => engineOf(x.id) === engineOf(v));
        if (alt) { next[o] = alt.id; moved = true; }
      }
    }
    setSpeakerVoices(next);
    setEngineMoved(moved);
  };
  const [narrVoice, setNarrVoice] = useState(() => stdOf(project.voice));   // Standard recap (no characters): the one narrator voice
  const narrChanged = isStandard && speakerIds.length === 0 && narrVoice !== stdOf(project.voice);
  const voicesChanged = speakerIds.some((s) => speakerVoices[s] !== project.speakers[s].voice);
  const isGpu = String(project.tts_model || '').startsWith('voxcpm') && narrators.length > 0;   // Voice set B: only the GPU narrators exist
  const narratorOf = (id) => narrators.find((n) => n.id === id) || gpuLooks.find((n) => n.id === id);   // set B: narrators + GPU character voices   // Standard (Azure): only two voices exist, Moe Moe (female) and Ko Ko (male)
  // ----- blur track: WHEN the original subtitle band is blurred (source seconds). Default = the whole film; split + delete where there is no subtitle -----
  const bandKnown = !!project.fx?.subtitle_rect;
  const normBlur = (list) => {
    const out = [];
    [...list].sort((a, b) => a.start - b.start).forEach((b) => {
      const s = Math.round(b.start * 100) / 100, e = Math.round(b.end * 100) / 100;
      if (out.length && s <= out[out.length - 1][1] + 0.05) out[out.length - 1][1] = Math.max(out[out.length - 1][1], e); else out.push([s, e]);
    });
    return out;
  };
  const initialBlur = useMemo(() => {
    if (!bandKnown) return [];
    const w = project.fx.subtitle_windows;   // null = the band is blurred the whole film
    return (w == null ? [[0, project.source_duration]] : w).map(([a, b], i) => ({ key: `b${i}`, start: a, end: b }));
  }, [project, bandKnown]);
  const [blurs, setBlurs] = useState(initialBlur);
  const [blurSel, setBlurSel] = useState(null);
  const nextBlur = useRef(1000);
  const blurDirty = bandKnown && JSON.stringify(normBlur(blurs)) !== JSON.stringify(normBlur(initialBlur));
  const showBlur = bandKnown && finish?.blur_subtitles !== false;
  const initialFinish = useRef(finish);   // settings the video was made with (the editor is re-created for each new result)
  const finishChanged = !!finish && JSON.stringify(finish) !== JSON.stringify(initialFinish.current);
  // ----- subtitle style (font, size, colours, box, position): kept in the project, sent with Apply -----
  const initialCap = useMemo(() => ({ ...DEFAULT_CAPTION_STYLE, ...(project.fx?.caption_style || {}) }), [project]);
  const [cap, setCap] = useState(initialCap);
  const capDirty = JSON.stringify(cap) !== JSON.stringify(initialCap);
  const dirty = JSON.stringify(lines) !== JSON.stringify(initial) || voicesChanged || narrChanged || finishChanged || blurDirty || capDirty;

  // ----- output time (what the video element plays) <-> source time (what the timeline shows) -----
  const timed = useMemo(() => project.segments.filter((s) => s.out_start != null).sort((a, b) => a.out_start - b.out_start), [project]);
  const outToSrc = useCallback((t) => {
    if (!timed.length) return t;
    if (t < timed[0].out_start) return timed[0].out_start ? (t / timed[0].out_start) * timed[0].start : 0;
    for (const s of timed) {
      if (t < s.out_start + s.out_len) return s.start + ((t - s.out_start) / s.out_len) * s.slot;
    }
    return duration;
  }, [timed, duration]);
  const srcToOut = useCallback((t) => {
    if (!timed.length) return t;
    if (t < timed[0].start) return timed[0].start ? (t / timed[0].start) * timed[0].out_start : 0;
    for (const s of timed) {
      if (t < s.start + s.slot) return s.out_start + ((t - s.start) / s.slot) * s.out_len;
    }
    const last = timed[timed.length - 1];
    return last.out_start + last.out_len;
  }, [timed]);

  // ----- playhead follows the video -----
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return undefined;
    let raf;
    const tick = () => {
      setSrcT(outToSrc(v.currentTime));
      raf = requestAnimationFrame(tick);
    };
    const onPlay = () => { setPlaying(true); raf = requestAnimationFrame(tick); };
    const onPause = () => { setPlaying(false); cancelAnimationFrame(raf); setSrcT(outToSrc(v.currentTime)); };
    const onSeek = () => setSrcT(outToSrc(v.currentTime));
    v.addEventListener('play', onPlay);
    v.addEventListener('pause', onPause);
    v.addEventListener('seeked', onSeek);
    if (!v.paused) onPlay();
    return () => { cancelAnimationFrame(raf); v.removeEventListener('play', onPlay); v.removeEventListener('pause', onPause); v.removeEventListener('seeked', onSeek); };
  }, [videoRef, outToSrc]);

  // keep the playhead in view while playing
  useEffect(() => {
    const el = scroller.current;
    if (!el || !playing) return;
    const x = srcT * pps;
    if (x < el.scrollLeft + 20 || x > el.scrollLeft + el.clientWidth - 40) el.scrollLeft = x - el.clientWidth / 3;
  }, [srcT, playing, pps]);

  const seekSrc = (t) => {
    const v = videoRef.current;
    const c = clamp(t, 0, duration);
    setSrcT(c);
    if (v) v.currentTime = srcToOut(c);
  };
  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play(); else v.pause();
  };
  const timeFromEvent = (e) => {
    const rect = scroller.current.getBoundingClientRect();
    return (e.clientX - rect.left + scroller.current.scrollLeft) / pps;
  };

  // ----- lines -----
  const patch = (key, change) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...change } : l)));
  const index = lines.findIndex((l) => l.key === selected);
  const sel = lines[index];
  const hearVoice = sel && (speakerIds.length ? speakerVoices[sel.speaker] : (isStandard ? narrVoice : null));
  const slotOf = (i) => Math.max((i + 1 < lines.length ? lines[i + 1].start : duration) - lines[i].start, MIN_LEN);

  const split = () => {
    const t = Math.round(srcT * 10) / 10;
    if (lines.some((l) => Math.abs(l.start - t) < MIN_LEN) || t <= 0 || t >= duration - MIN_LEN) return;
    const key = `new${nextKey.current++}`;
    setLines((ls) => [...ls, { key, start: t, text: '', source_text: '', tempo: null }].sort((a, b) => a.start - b.start));
    setSelected(key);
  };
  const remove = () => {
    if (!sel) return;
    setLines((ls) => ls.filter((l) => l.key !== sel.key));
    setSelected(lines[index + 1]?.key ?? lines[index - 1]?.key ?? null);
  };

  // drag a boundary: moves the START of line `i` (its left edge = previous line's right edge); snaps to scene cuts
  const drag = useRef(null);
  const beginDrag = (e, i) => {
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { i, x: e.clientX, v: lines[i].start };
  };
  const moveDrag = (e) => {
    const d = drag.current;
    if (!d) return;
    const lo = d.i > 0 ? lines[d.i - 1].start + MIN_LEN : 0;
    const hi = (d.i + 1 < lines.length ? lines[d.i + 1].start : duration) - MIN_LEN;
    let v = d.v + (e.clientX - d.x) / pps;
    const near = cuts.find((c) => Math.abs(c - v) * pps < 8); // magnet to a scene cut
    if (near !== undefined) v = near;
    patch(lines[d.i].key, { start: Math.round(clamp(v, lo, Math.max(lo, hi)) * 100) / 100 });
  };
  const endDrag = () => { drag.current = null; };

  const sortedBlurs = [...blurs].sort((a, b) => a.start - b.start);
  const blurAt = (t) => sortedBlurs.find((b) => b.start < t && t < b.end);
  const splitBlur = () => {   // cut the block under the playhead in two (CapCut style); the right half is selected so Delete removes it
    const b = blurAt(srcT);
    if (!b || srcT - b.start < 0.3 || b.end - srcT < 0.3) return;
    const t = Math.round(srcT * 100) / 100;
    const key = `b${nextBlur.current++}`;
    setBlurs((bs) => bs.map((x) => (x.key === b.key ? { ...x, end: t } : x)).concat([{ key, start: t, end: b.end }]));
    setBlurSel(key);
  };
  const deleteBlur = () => { if (blurSel) { setBlurs((bs) => bs.filter((b) => b.key !== blurSel)); setBlurSel(null); } };
  const addBlur = () => {   // blur from the playhead for 3 s (or until the next block)
    if (blurAt(srcT)) return;
    const next = sortedBlurs.find((b) => b.start >= srcT);
    const end = Math.min(srcT + 3, next ? next.start : duration, duration);
    if (end - srcT < 0.3) return;
    const key = `b${nextBlur.current++}`;
    setBlurs((bs) => [...bs, { key, start: Math.round(srcT * 100) / 100, end: Math.round(end * 100) / 100 }]);
    setBlurSel(key);
  };
  const bdrag = useRef(null);
  const beginBlurDrag = (e, key, side) => {
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    const b = blurs.find((x) => x.key === key);
    bdrag.current = { key, side, x: e.clientX, v: side === 'l' ? b.start : b.end };
    setBlurSel(key);
  };
  const moveBlurDrag = (e) => {
    const d = bdrag.current;
    if (!d) return;
    const me = blurs.find((x) => x.key === d.key);
    const others = sortedBlurs.filter((x) => x.key !== d.key);
    let v = d.v + (e.clientX - d.x) / pps;
    const near = cuts.find((c) => Math.abs(c - v) * pps < 8);
    if (near !== undefined) v = near;
    if (d.side === 'l') {
      const lo = Math.max(0, ...others.filter((x) => x.end <= me.start + 0.001).map((x) => x.end));
      v = clamp(v, lo, me.end - 0.3);
      setBlurs((bs) => bs.map((x) => (x.key === d.key ? { ...x, start: Math.round(v * 100) / 100 } : x)));
    } else {
      const hi = Math.min(duration, ...others.filter((x) => x.start >= me.end - 0.001).map((x) => x.start));
      v = clamp(v, me.start + 0.3, hi);
      setBlurs((bs) => bs.map((x) => (x.key === d.key ? { ...x, end: Math.round(v * 100) / 100 } : x)));
    }
  };
  const endBlurDrag = () => { bdrag.current = null; };

  const voiceLen = (l, i) => {
    const m = meta[l.key];
    const same = m && m.text === l.text;
    const dur = same ? m.audio_dur : predict(l.text); // unchanged line: real length; edited line: predicted, no TTS call
    return dur / (l.tempo ?? (same ? m.applied_tempo : null) ?? 1);   // `same && x` is `false` for an edited line, and `false ?? 1` stays false = dur / 0 = Infinity
  };

  const width = duration * pps;
  const step = pps >= 90 ? 1 : pps >= 40 ? 2 : pps >= 20 ? 5 : 10;
  const ticks = Array.from({ length: Math.floor(duration / step) + 1 }, (_, n) => n * step);
  const activeKey = lines.filter((l) => l.start <= srcT).pop()?.key;
  const selSlot = sel ? slotOf(index) : 0;
  const selVoice = sel ? voiceLen(sel, index) : 0;
  const fitRatio = selVoice / Math.max(selSlot - 0.1, 0.2);
  const tone = fitRatio > 1.35 ? 'text-rose-500' : fitRatio > 1.02 ? 'text-amber-600' : fitRatio < 0.8 ? 'text-sky-600' : 'text-emerald-600';
  const fitNote = fitRatio > 1.35 ? tr('too long: voice rushes or the video slows')
    : fitRatio > 1.02 ? tr('slightly long: small speed-up')
    : fitRatio < 0.8 ? tr('{s}s of silence: add words or shorten the scene', { s: (selSlot - 0.1 - selVoice).toFixed(1) })
    : tr('fits the scene');
  const total = lines.reduce((sum, l, i) => sum + Math.max(slotOf(i), voiceLen(l, i) + 0.1), 0);

  return (
    <fieldset
      disabled={busy}
      className={`w-full mt-6 border-0 border-t border-violet-100 pt-4 select-none min-w-0 transition-opacity ${busy ? 'opacity-40 pointer-events-none' : ''}`}
    >
      {/* toolbar */}
      <div className="flex items-center gap-2 mb-2 text-sm">
        <button type="button" onClick={togglePlay} className="w-9 h-9 rounded-full bg-white text-ink font-bold">{playing ? '❚❚' : '▶'}</button>
        <span className="font-mono text-xs text-ink-soft">{fmt(srcT)} / {fmt(duration)}</span>
        <span className="ml-auto flex items-center gap-1 text-xs text-ink-soft">
          −<input type="range" min="12" max="160" value={pps} onChange={(e) => setPps(Number(e.target.value))} className="w-24 accent-violet-500" />+
        </span>
      </div>

      {/* timeline */}
      <div className="rounded-2xl bg-white border border-violet-100 overflow-hidden">
        <div ref={scroller} className="overflow-x-auto relative" style={{ touchAction: 'pan-x' }}>
          <div className="relative" style={{ width, minWidth: '100%' }} onClick={(e) => seekSrc(timeFromEvent(e))}>
            {/* ruler + scene cuts */}
            <div className="h-6 relative border-b border-violet-100 cursor-pointer">
              {ticks.map((t) => (
                <div key={t} className="absolute top-0 text-[10px] text-ink-faint pl-1 border-l border-violet-200 h-full" style={{ left: t * pps }}>{t}s</div>
              ))}
              {cuts.map((c) => (
                <div key={c} className="absolute bottom-0 w-px h-2 bg-cyan-400/70" style={{ left: c * pps }} />
              ))}
            </div>
            {/* subtitle track */}
            <div className="relative h-12 mt-1">
              {lines.map((l, i) => {
                const slot = slotOf(i);
                const on = l.key === selected;
                return (
                  <div
                    key={l.key}
                    onClick={(e) => { e.stopPropagation(); setSelected(l.key); seekSrc(timeFromEvent(e)); }}
                    className={`absolute top-0 h-12 rounded-lg overflow-hidden px-2 text-xs leading-tight pt-1 cursor-pointer border-2 text-white ${
                      on ? 'border-ink shadow-pop' : l.key === activeKey ? 'border-ink/40' : 'border-transparent'
                    }`}
                    style={{ left: l.start * pps + 1, width: Math.max(slot * pps - 2, 6), backgroundColor: colorOf(l.speaker), opacity: on || l.key === activeKey ? 1 : 0.8 }}
                    title={l.text}
                  >
                    <span className="line-clamp-2 break-words">{l.text || tr('(empty line: type text below)')}</span>
                    {/* left handle = this line's start */}
                    <div
                      onPointerDown={(e) => beginDrag(e, i)} onPointerMove={moveDrag} onPointerUp={endDrag} onClick={(e) => e.stopPropagation()}
                      className={`absolute left-0 top-0 h-full w-3 cursor-ew-resize ${on ? 'bg-white/90' : 'bg-white/20'}`} style={{ touchAction: 'none' }}
                    />
                  </div>
                );
              })}
            </div>
            {/* voice track */}
            {!subsOnly && <div className="relative h-6 mt-1 mb-2">
              {lines.map((l, i) => {
                const len = voiceLen(l, i);
                const over = len > slotOf(i) * 1.02;
                return (
                  <div
                    key={l.key}
                    className={`absolute top-0 h-6 rounded-md text-[10px] px-1 flex items-center ${over ? 'bg-red-500/70 text-ink' : 'bg-emerald-600/70 text-ink'}`}
                    style={{ left: l.start * pps + 1, width: Math.max(len * pps - 2, 4), opacity: l.key === selected ? 1 : 0.7 }}
                    title={over ? tr('Voice is longer than its scene: it will speed up or the video will slow down') : tr('Voice fits its scene')}
                  >
                    ♪ {len.toFixed(1)}s
                  </div>
                );
              })}
            </div>}
            {/* blur track: WHERE in time the original subtitle is blurred */}
            {showBlur && <div className="relative h-7 mb-2 rounded-md bg-violet-50/60" title={tr('Blur track')}>
              {blurs.map((b) => {
                const on = b.key === blurSel;
                return (
                  <div key={b.key} onClick={(e) => { e.stopPropagation(); setBlurSel(b.key); seekSrc(timeFromEvent(e)); }}
                    className={`absolute top-0 h-7 rounded-md text-[10px] px-3 flex items-center text-ink font-medium cursor-pointer border-2 ${on ? 'border-ink bg-amber-300' : 'border-transparent bg-amber-400/80'}`}
                    style={{ left: b.start * pps + 1, width: Math.max((b.end - b.start) * pps - 2, 8) }}
                    title={`${tr('Subtitle blur')} ${fmt(b.start)}–${fmt(b.end)}`}>
                    <span className="truncate">▒ {tr('Blur')}</span>
                    <div onPointerDown={(e) => beginBlurDrag(e, b.key, 'l')} onPointerMove={moveBlurDrag} onPointerUp={endBlurDrag} onClick={(e) => e.stopPropagation()}
                      className="absolute left-0 top-0 h-full w-2.5 cursor-ew-resize bg-white/50 rounded-l-md" style={{ touchAction: 'none' }} />
                    <div onPointerDown={(e) => beginBlurDrag(e, b.key, 'r')} onPointerMove={moveBlurDrag} onPointerUp={endBlurDrag} onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 h-full w-2.5 cursor-ew-resize bg-white/50 rounded-r-md" style={{ touchAction: 'none' }} />
                  </div>
                );
              })}
            </div>}
            {/* playhead */}
            <div className="absolute top-0 bottom-0 w-0.5 bg-white pointer-events-none" style={{ left: srcT * pps }}>
              <div className="w-2.5 h-2.5 rounded-full bg-white -ml-1" />
            </div>
          </div>
        </div>
        <div className="flex gap-4 px-3 py-1.5 text-[10px] text-ink-faint border-t border-violet-100">
          <span><i className="inline-block w-2 h-2 bg-violet-500 rounded-sm mr-1 text-white" />{tr('subtitle (drag the left edge to move a scene boundary)')}</span>
          <span><i className="inline-block w-2 h-2 bg-red-500 rounded-sm mr-1 text-white" />{tr('voice too long')}</span>
          <span><i className="inline-block w-2 h-0.5 bg-cyan-400 mr-1" />{tr('scene cut')}</span>
          {showBlur && <span><i className="inline-block w-2 h-2 bg-amber-400 rounded-sm mr-1" />{tr('subtitle blur is on (drag the edges, split, delete)')}</span>}
        </div>
      </div>

      {/* Standard recap (one narrator): pick any of the Standard voices; the whole video is voiced again with it */}
      {speakerIds.length === 0 && isStandard && !subsOnly && (
        <div className="mt-3 rounded-2xl bg-violet-50/60 border border-violet-200 p-3 flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="font-semibold text-ink">{tr('Voice')}</span>
          <Select size="sm" className="w-48" value={narrVoice} onChange={setNarrVoice}
            options={stdList.map((x) => ({ value: x.id, label: `${lang === 'my' && x.name_my ? x.name_my : x.name} (${tr(x.gender)})` }))} />
          <button type="button" onClick={() => onPlaySample({ name: `std-${stdEntry(narrVoice).id}`, sample_url: stdEntry(narrVoice).sample_url })} title={tr('Play a sample of this voice')}
            className="w-7 h-7 rounded-full bg-violet-100 hover:bg-violet-200 text-ink text-xs flex items-center justify-center">
            {playingVoice === `std-${stdEntry(narrVoice).id}` ? '■' : '🔊'}
          </button>
          {narrChanged && <span className="text-amber-700">{tr('Every line will be voiced again in the new voice.')}</span>}
        </div>
      )}

      {/* characters (full movie mode): one fixed voice each */}
      {speakerIds.length > 0 && !subsOnly && (
        <div className="mt-3 rounded-2xl bg-violet-50/60 border border-violet-200 p-3">
          <p className="text-xs text-ink-soft mb-2">{tr("Characters: each keeps one voice for the whole film. Change a voice, then re-render (only that character's lines are re-voiced).")}</p>
          {isStandard && stdList.some((x) => engineOf(x.id) === 'nara') && stdList.some((x) => engineOf(x.id) === 'azure') && (
            <p className={`text-xs mb-2 ${engineMoved ? 'text-amber-700' : 'text-ink-faint'}`}>{tr(engineMoved
              ? 'The other characters were moved to the same kind of voice: Hla Hla, Nwe Nwe, Zayar and Kaung are never mixed with Moe Moe and Ko Ko in one video.'
              : 'Hla Hla, Nwe Nwe, Zayar and Kaung are never mixed with Moe Moe and Ko Ko in one video: choosing one kind moves every character to it.')}</p>
          )}
          <div className="flex flex-wrap gap-3">
            {speakerIds.map((sid) => (
              <label key={sid} className={`flex flex-wrap items-center gap-2 text-xs text-ink-soft ${liveCount(sid) === 0 ? 'opacity-50' : ''}`}>
                <span className="px-1.5 py-0.5 rounded text-white font-semibold" style={{ backgroundColor: colorOf(sid) }}>{sid}</span>
                <span className="text-ink-faint">{project.speakers[sid].gender !== 'unknown' ? tr(project.speakers[sid].gender) : ''} · {tr('{n} lines', { n: liveCount(sid) })}</span>
                {(() => {
                  if (isGpu) {
                    const n = narratorOf(speakerVoices[sid]);
                    return (<>
                      <Select size="sm" className="w-44" value={speakerVoices[sid]} onChange={(v) => setSpeakerVoices({ ...speakerVoices, [sid]: v })}
                        options={[...narrators.map((x) => ({ value: x.id, label: `${tr(x.label)} (${tr(x.gender)})`, group: tr('Narrators') })),
                          ...gpuLooks.map((x) => ({ value: x.id, label: tr(x.label), group: tr('Character voices') }))]} />
                      {n && <button type="button" onClick={() => onPlaySample({ name: n.id, sample_url: n.sample_url })} title={tr('Play a sample of this voice')}
                        className="w-7 h-7 rounded-full bg-violet-100 hover:bg-violet-200 text-ink text-xs flex items-center justify-center">
                        {playingVoice === n.id ? '■' : '🔊'}
                      </button>}
                    </>);
                  }
                  if (isStandard) {
                    const cur = stdOf(speakerVoices[sid], project.speakers[sid].gender);
                    const e = stdEntry(cur);
                    return (<>
                      <Select size="sm" className="w-44" value={cur} onChange={(v) => pickStd(sid, v)}
                        options={stdList.map((x) => ({ value: x.id, label: `${lang === 'my' && x.name_my ? x.name_my : x.name} (${tr(x.gender)})` }))} />
                      <button type="button" onClick={() => onPlaySample({ name: `std-${e.id}`, sample_url: e.sample_url })} title={tr('Play a sample of this voice')}
                        className="w-7 h-7 rounded-full bg-violet-100 hover:bg-violet-200 text-ink text-xs flex items-center justify-center">
                        {playingVoice === `std-${e.id}` ? '■' : '🔊'}
                      </button>
                    </>);
                  }
                  return (<>
                <Select
                  size="sm" className="w-44" value={speakerVoices[sid]} onChange={(v) => setSpeakerVoices({ ...speakerVoices, [sid]: v })}
                  options={[
                    ...(voices.length === 0 ? [{ value: speakerVoices[sid], label: voiceLabel(speakerVoices[sid], lang) }] : []),
                    ...voices.map((v) => ({ value: v.name, label: `${voiceLabel(v.name, lang)} (${tr(v.gender)})`, group: tr('Voices') })),
                    ...looks.map((l) => ({ value: `look:${l.id}`, label: `${tr(l.label)} · ${l.voice}`, group: tr('Character looks') })),
                  ]}
                />
                {(() => {
                  const lk = looks.find((x) => `look:${x.id}` === speakerVoices[sid]);
                  const vv = lk ? { name: `look:${lk.id}`, sample_url: lk.sample_url } : voices.find((x) => x.name === speakerVoices[sid]);
                  return vv ? (
                    <button type="button" onClick={() => onPlaySample(vv)} title={tr('Play a sample of this voice')}
                      className="w-7 h-7 rounded-full bg-violet-100 hover:bg-violet-200 text-ink text-xs flex items-center justify-center">
                      {playingVoice === vv.name ? '■' : '🔊'}
                    </button>
                  ) : null;
                })()}
                  </>);
                })()}
                {speakerIds.length > 1 && (
                  <Select
                    size="sm" className="w-44" title={tr('Same person as another character? Give all these lines to that character.')}
                    value={liveCount(sid) === 0 ? (movedTo[sid] || '') : ''} placeholder={tr('move all lines to…')}
                    onChange={(to) => {
                      if (!to) return;
                      setLines(lines.map((l) => (l.speaker === sid ? { ...l, speaker: to } : l)));
                      setMovedTo({ ...movedTo, [sid]: to });
                    }}
                    options={speakerIds.filter((o) => o !== sid && (lines.some((l) => l.speaker === o) || movedTo[sid] === o)).map((o) => ({ value: o, label: o }))}
                  />
                )}
              </label>
            ))}
          </div>
        </div>
      )}

      {/* selected line */}
      <div className="mt-3 rounded-2xl bg-violet-50/60 border border-violet-200 p-3">
        {sel ? (
          <>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs mb-2">
              <span className="text-ink-soft w-full sm:w-auto">{tr('Line {n} · {time} · slot {s}s', { n: index + 1, time: fmt(sel.start), s: selSlot.toFixed(1) })}</span>
              {speakerIds.length > 0 && (
                <span className="flex flex-wrap items-center gap-1" title={tr('Which character says this line')}>
                  {speakerIds.map((sid) => (
                    <button key={sid} type="button" onClick={() => patch(sel.key, { speaker: sid })}
                      title={`${sid}: ${voiceLabel(speakerVoices[sid], lang)}`}
                      className={`w-6 h-6 rounded-md text-[11px] font-semibold text-white ${sel.speaker === sid ? 'ring-2 ring-violet-500 ring-offset-1' : 'opacity-50 hover:opacity-100'}`}
                      style={{ backgroundColor: colorOf(sid) }}>{sid}</button>
                  ))}
                </span>
              )}
              {!subsOnly && onPreviewLine && hearVoice && (
                <button type="button" disabled={previewing != null} title={tr('Hear this line in the chosen character\'s voice (1 voice request, kept for Apply)')}
                  onClick={() => onPreviewLine(sel, hearVoice)}
                  className="px-2 py-0.5 rounded-full bg-violet-500 text-white disabled:opacity-50 whitespace-nowrap">
                  {previewing === sel.key ? '…' : `▶ ${tr('Hear')} ${isGpu ? tr(narratorOf(speakerVoices[sel.speaker])?.label || '') : isStandard ? stdEntry(stdOf(hearVoice, project.speakers?.[sel.speaker]?.gender)).name : (looks.find((x) => `look:${x.id}` === speakerVoices[sel.speaker])?.label ?? voiceLabel(speakerVoices[sel.speaker], lang))}`}
                </button>
              )}
              {meta[sel.key]?.emotion && meta[sel.key].emotion !== 'neutral' && <span className="text-amber-700">{tr(meta[sel.key].emotion)}</span>}
              {!subsOnly && <span className={`sm:ml-auto ${tone}`} title={tr('Predicted from the text, no voice request needed')}>{tr('≈ {s}s voice · {note}', { s: selVoice.toFixed(1), note: fitNote })}</span>}
              <button type="button" onClick={() => patch(sel.key, { start: Math.round(clamp(sel.start - 0.1, index > 0 ? lines[index - 1].start + MIN_LEN : 0, duration) * 100) / 100 })} className="px-2 py-0.5 rounded bg-violet-100">−0.1s</button>
              <button type="button" onClick={() => patch(sel.key, { start: Math.round(clamp(sel.start + 0.1, 0, (index + 1 < lines.length ? lines[index + 1].start : duration) - MIN_LEN) * 100) / 100 })} className="px-2 py-0.5 rounded bg-violet-100">+0.1s</button>
            </div>
            <textarea
              rows={3} value={sel.text} onChange={(e) => patch(sel.key, { text: e.target.value })} placeholder={tr('Burmese text for this line')}
              className="w-full rounded-lg bg-white border border-violet-200 px-2 py-1.5 text-sm text-ink outline-none focus:border-violet-400"
            />
            {sel.source_text && <p className="text-[11px] text-ink-faint mt-1">{tr('Original: {text}', { text: sel.source_text })}</p>}
            <div className="flex flex-wrap items-center gap-1.5 mt-2 text-xs">
              {!subsOnly && <span className="text-ink-soft mr-1">{tr('Voice speed')}</span>}
              {!subsOnly && (speakerIds.length ? TEMPOS : RECAP_TEMPOS).map((t) => (
                <button
                  key={t ?? 'auto'} type="button" onClick={() => patch(sel.key, { tempo: t })}
                  className={`px-2 py-1 rounded-full ${sel.tempo === t ? 'bg-violet-500 text-white' : 'bg-violet-100 text-ink-soft'}`}
                >{t == null ? tr('Auto') : `${t.toFixed(1)}x`}</button>
              ))}
              <button type="button" onClick={remove} className="ml-auto px-3 py-1 rounded-full bg-rose-100/60 text-rose-600 hover:bg-rose-200">{tr('Delete line')}</button>
            </div>
          </>
        ) : (
          <p className="text-xs text-ink-soft">{tr('Tap a subtitle block on the timeline to edit it, or press Split to add a line at the playhead.')}</p>
        )}
      </div>

      {finish && (
        <div className="rounded-2xl border border-violet-100 bg-white/50 p-3 mt-3 space-y-2 text-sm text-ink-soft">
          <p className="text-xs font-semibold text-ink">{tr('Look & sound (applied when you re-render)')}</p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {[
              ['blur_subtitles', tr('Blur original subtitles')],
              ['enable_subtitles', tr('Burmese subtitles')],
              ['remove_watermark', tr('Blur lower-right watermark')],
              ['enable_flip', tr('Horizontal flip')],
            ].map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={!!finish[key]} onChange={(e) => onFinish({ [key]: e.target.checked })} className="w-4 h-4 accent-violet-500" />
                {label}
              </label>
            ))}
          </div>
          {finish.enable_subtitles && (
            <CaptionStyleControls cap={cap} onChange={setCap} sampleText={sel?.text?.trim()} />
          )}
          {hasBackground && !subsOnly && (
            <label className="block text-xs text-ink-soft">
              {tr('Original music & effects volume')}: <span className="text-ink">{Math.round((finish.bg_volume ?? project.fx?.bg_volume ?? 0.8) * 100)}%</span>
              <input type="range" min={0} max={1.5} step={0.05} value={finish.bg_volume ?? project.fx?.bg_volume ?? 0.8}
                onChange={(e) => onFinish({ bg_volume: Number(e.target.value) })} className="w-full accent-violet-500" />
            </label>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2 mt-3">
        <button type="button" onClick={split} className="px-3 py-2 rounded-2xl bg-violet-100 hover:bg-violet-200 text-sm">{tr('✂ Split / add line at playhead')}</button>
        {showBlur && (<>
          <button type="button" onClick={splitBlur} disabled={!blurAt(srcT)} className="px-3 py-2 rounded-2xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 text-sm disabled:opacity-40">{tr('✂ Split blur')}</button>
          <button type="button" onClick={deleteBlur} disabled={!blurSel} className="px-3 py-2 rounded-2xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 text-sm disabled:opacity-40">{tr('Delete blur')}</button>
          <button type="button" onClick={addBlur} disabled={!!blurAt(srcT)} className="px-3 py-2 rounded-2xl bg-amber-500/20 hover:bg-amber-500/30 text-amber-700 text-sm disabled:opacity-40">{tr('+ Blur here')}</button>
          <button type="button" onClick={() => { setBlurs([{ key: `b${nextBlur.current++}`, start: 0, end: duration }]); setBlurSel(null); }} className="px-3 py-2 rounded-2xl bg-violet-100 hover:bg-violet-200 text-sm">{tr('Blur everywhere')}</button>
        </>)}
        <button type="button" disabled={!dirty || busy || lines.every((l) => !l.text.trim())}
          onClick={() => onApply([...lines].sort((a, b) => a.start - b.start).map((l) => ({ id: l.id ?? null, speaker: l.speaker, start: Number(l.start), text: l.text, source_text: l.source_text, tempo: l.tempo })), voicesChanged ? speakerVoices : undefined, blurDirty ? normBlur(blurs) : undefined, capDirty ? cap : undefined, narrChanged ? narrVoice : undefined)}
          className="px-4 py-2 rounded-2xl bg-violet-500 hover:bg-violet-600 font-semibold text-sm disabled:opacity-40 text-white">
          {busy ? tr('Re-rendering…') : tr('Apply changes & re-render')}
          {!busy && editPrice && <span className="ml-1.5 text-xs font-normal opacity-90">· {editPrice.cost_minutes > 0 ? tr('uses {n} credits', { n: editPrice.cost_minutes }) : tr('free')}</span>}
        </button>
        {dirty && !busy && (
          <button type="button" onClick={() => { setCap(initialCap); setLines(initial); setSelected(initial[0]?.key ?? null); setSpeakerVoices(Object.fromEntries(speakerIds.map((s) => [s, project.speakers[s].voice]))); setMovedTo({}); setBlurs(initialBlur); setBlurSel(null); if (finish) onFinish(initialFinish.current); }} className="px-3 py-2 rounded-2xl bg-violet-100 hover:bg-violet-200 text-sm">{tr('Reset')}</button>
        )}
        {dirty && !busy && <span className="self-center text-xs text-amber-700">{tr('Not applied yet: press "Apply changes & re-render" to hear it.')}</span>}
        {editPrice && (
          <span className={`self-center text-xs ${editPrice.cost_minutes > 0 ? 'text-amber-700' : 'text-emerald-700'}`}>
            {editPrice.cost_minutes > 0
              ? tr('Free re-renders used up: each one now uses {n} credits ({p}% of this video).', { n: editPrice.cost_minutes, p: Math.round(editPrice.percent) })
              : tr('{n} of {t} free re-renders left for this video.', { n: editPrice.free_left, t: editPrice.free_total })}
          </span>
        )}
        <span className="self-center text-xs text-ink-faint">{tr('Only changed lines are re-voiced. Estimated length ≈ {t}.', { t: fmt(total) })}</span>
      </div>
    </fieldset>
  );
}
