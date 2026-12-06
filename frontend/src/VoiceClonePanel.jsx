import React, { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';

// Voice Clone (backend/voice_clones.py): the user records (or uploads) 6-15 s of their own voice reading the shown sentence, ticks the
// consent box, and the voice can then narrate High-quality Recap videos (Create page, step 3, "My voices"). The sample line is made on
// our GPU after saving (status pending -> ready | failed). Samples are fetched with the login (blob), never by a public link.
const MIC_TYPES = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm', 'audio/ogg;codecs=opus'];

export function useVoiceClones(apiBase, active = true) {
  const [data, setData] = useState(null);
  const load = useCallback(() => axios.get(`${apiBase}/api/voice-clones`).then((r) => setData(r.data)).catch(() => {}), [apiBase]);
  useEffect(() => { if (active) load(); }, [active, load]);
  const pending = (data?.items || []).some((v) => v.status === 'pending');
  useEffect(() => {
    if (!pending) return undefined;
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [pending, load]);
  return [data, load];
}

export function usePlayClone(apiBase) {
  const [playing, setPlaying] = useState(null);
  const ref = useRef(null);
  const stop = () => {
    if (ref.current) { ref.current.audio.pause(); URL.revokeObjectURL(ref.current.url); ref.current = null; }
    setPlaying(null);
  };
  useEffect(() => stop, []); // eslint-disable-line react-hooks/exhaustive-deps
  const play = async (id, kind = 'sample') => {
    const key = `${id}:${kind}`;
    if (playing === key) { stop(); return; }
    stop();
    setPlaying(key);
    try {
      const { data } = await axios.get(`${apiBase}/api/voice-clones/${id.replace('clone:', '')}/sample`, { params: { kind }, responseType: 'blob' });
      const url = URL.createObjectURL(data);
      const audio = new Audio(url);
      ref.current = { audio, url };
      audio.onended = stop;
      await audio.play();
    } catch { stop(); }
  };
  return [playing, play];
}

function Recorder({ maxSeconds, onDone }) {
  const { tr } = useI18n();
  const [state, setState] = useState('idle');   // idle | recording | error
  const [secs, setSecs] = useState(0);
  const rec = useRef(null);
  const stopAll = () => {
    const r = rec.current;
    if (!r) return;
    clearInterval(r.timer);
    if (r.media.state !== 'inactive') r.media.stop();
    r.stream.getTracks().forEach((t) => t.stop());
  };
  useEffect(() => () => { if (rec.current) { rec.current.cancelled = true; stopAll(); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const type = MIC_TYPES.find((t) => window.MediaRecorder?.isTypeSupported?.(t)) || '';
      const media = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const chunks = [];
      const t0 = Date.now();
      const r = { media, stream, chunks, cancelled: false };
      media.ondataavailable = (e) => { if (e.data?.size) chunks.push(e.data); };
      media.onstop = () => {
        if (r.cancelled) return;
        const blob = new Blob(chunks, { type: media.mimeType || 'audio/webm' });
        const ext = (media.mimeType || '').includes('mp4') ? 'm4a' : (media.mimeType || '').includes('ogg') ? 'ogg' : 'webm';
        onDone(new File([blob], `my-voice.${ext}`, { type: blob.type }), (Date.now() - t0) / 1000);
        setState('idle');
      };
      r.timer = setInterval(() => {
        const s = (Date.now() - t0) / 1000;
        setSecs(s);
        if (s >= maxSeconds + 2) stopAll();
      }, 200);
      rec.current = r;
      media.start(250);
      setSecs(0);
      setState('recording');
    } catch {
      setState('error');
    }
  };
  if (state === 'recording') {
    return (
      <button type="button" onClick={stopAll} data-testid="clone-stop"
        className="flex w-full items-center justify-center gap-2 rounded-2xl bg-rose-500 px-4 py-3 text-sm font-semibold text-white shadow-pop">
        <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-white" />{tr('Stop recording')} · {Math.floor(secs)} s
      </button>
    );
  }
  return (
    <div className="space-y-1">
      <button type="button" onClick={start} data-testid="clone-record"
        className="flex w-full items-center justify-center gap-2 rounded-2xl bg-violet-500 px-4 py-3 text-sm font-semibold text-white shadow-pop">
        <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
        {tr('Record my voice')}
      </button>
      {state === 'error' && <p className="text-xs text-rose-600">{tr('The microphone could not be used. Allow it in your settings, or upload a recording instead.')}</p>}
    </div>
  );
}

export default function VoiceClonePanel({ apiBase, active = true }) {
  const { tr, trs } = useI18n();
  const [data, load] = useVoiceClones(apiBase, active);
  const [playing, play] = usePlayClone(apiBase);
  const [adding, setAdding] = useState(false);
  const [file, setFile] = useState(null);
  const [name, setName] = useState('');
  const [gender, setGender] = useState('female');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const items = data?.items || [];
  const max = data?.max || 3;
  const reset = () => { setAdding(false); setFile(null); setName(''); setConsent(false); setError(''); };
  const save = async () => {
    setBusy(true); setError('');
    try {
      const fd = new FormData();
      fd.append('audio', file);
      fd.append('name', name.trim() || tr('My voice'));
      fd.append('gender', gender);
      fd.append('consent', consent ? 'true' : 'false');
      await axios.post(`${apiBase}/api/voice-clones`, fd, { timeout: 120000 });
      reset();
      load();
    } catch (e) {
      setError(trs(e?.response?.data?.detail || 'Something went wrong. Please try again.'));
    } finally { setBusy(false); }
  };
  const remove = async (v) => {
    if (!window.confirm(tr('Delete the voice "{name}"? Its recording is removed for good.', { name: v.name }))) return;
    try { await axios.delete(`${apiBase}/api/voice-clones/${v.id.replace('clone:', '')}`); load(); }
    catch (e) { setError(trs(e?.response?.data?.detail || 'Something went wrong. Please try again.')); }
  };

  if (data && !data.enabled && !items.length) {
    return <p className="rounded-2xl border border-dashed border-violet-200 bg-white/60 p-4 text-sm text-ink-soft">{tr('Your own voice is not available right now. Please try again a little later.')}</p>;
  }
  return (
    <div className="space-y-3" data-testid="voice-clone">
      <p className="text-sm text-ink-soft">{tr('Record a short sample of your voice, and your recaps will be narrated in your own voice.')}</p>
      {items.map((v) => (
        <div key={v.id} className="flex flex-wrap items-center gap-3 rounded-2xl border border-violet-100 bg-white p-3 shadow-card" data-testid="clone-item">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-violet-50 text-violet-500">
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7" /></svg>
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-ink">{v.name}</p>
            <p className="text-xs text-ink-soft">
              {tr(v.gender)} · {v.status === 'ready' ? <span className="text-emerald-700">{tr('Ready')}</span>
                : v.status === 'pending' ? <span className="text-sky-700">{tr('Making a sample… (up to a few minutes)')}</span>
                  : <span className="text-rose-600">{tr('Could not be made. Delete it and try again.')}</span>}
            </p>
          </div>
          <div className="flex w-full flex-wrap gap-1.5 sm:w-auto sm:shrink-0 sm:justify-end">
            {v.has_sample && <button type="button" onClick={() => play(v.id)} className="rounded-full border border-violet-200 px-2.5 py-1 text-xs text-violet-600 hover:bg-violet-50">{playing === `${v.id}:sample` ? tr('■ Stop') : tr('▶ Sample')}</button>}
            <button type="button" onClick={() => play(v.id, 'ref')} className="rounded-full border border-violet-200 px-2.5 py-1 text-xs text-violet-600 hover:bg-violet-50">{playing === `${v.id}:ref` ? tr('■ Stop') : tr('▶ My recording')}</button>
            <button type="button" onClick={() => remove(v)} className="rounded-full border border-rose-200 px-2.5 py-1 text-xs text-rose-600 hover:bg-rose-50">{tr('Delete')}</button>
          </div>
        </div>
      ))}
      {!adding && (
        <button type="button" disabled={items.length >= max || (data && !data.enabled)} onClick={() => setAdding(true)} data-testid="clone-add"
          className="rounded-2xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white shadow-pop disabled:opacity-40">+ {tr('Add my voice')} <span className="font-normal opacity-80">{items.length} / {max}</span></button>
      )}
      {adding && (
        <div className="space-y-3 rounded-2xl border border-violet-200 bg-white p-4 shadow-card">
          <div>
            <p className="text-sm font-semibold text-ink">{tr('1. Read this aloud, clearly and calmly ({min}-{max} seconds):', { min: data?.min_seconds || 6, max: data?.max_seconds || 15 })}</p>
            <p className="mt-2 rounded-xl bg-violet-50 p-3 text-base leading-loose text-ink" lang="my">{data?.read_text}</p>
            <p className="mt-1 text-xs text-ink-faint">{tr('A quiet room, the phone close to your mouth, no music.')}</p>
          </div>
          {!file ? (
            <div className="space-y-2">
              <Recorder maxSeconds={data?.max_seconds || 15} onDone={(f) => setFile(f)} />
              <label className="block cursor-pointer text-center text-xs text-violet-600 underline">
                {tr('or upload a recording')}
                <input type="file" accept="audio/*,video/*" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} data-testid="clone-file" />
              </label>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2 rounded-xl bg-emerald-50 p-2.5 text-sm text-emerald-800">
              <span className="truncate">✓ {file.name}</span>
              <button type="button" onClick={() => setFile(null)} className="text-xs text-violet-600 underline">{tr('Record again')}</button>
            </div>
          )}
          <div className="grid gap-2 sm:grid-cols-2">
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder={tr('Name of this voice')}
              className="rounded-xl border border-violet-200 px-3 py-2 text-sm" data-testid="clone-name" />
            <div className="flex gap-1.5">
              {['female', 'male'].map((g) => (
                <button key={g} type="button" onClick={() => setGender(g)}
                  className={`flex-1 rounded-xl border px-3 py-2 text-sm ${gender === g ? 'border-violet-500 bg-violet-500 text-white' : 'border-violet-200 bg-white text-ink'}`}>{tr(g)}</button>
              ))}
            </div>
          </div>
          <label className="flex items-start gap-2 text-xs text-ink-soft">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5 accent-violet-500" data-testid="clone-consent" />
            <span>{tr('This is my own voice, or I have the speaker’s permission to use it. I will not use it to pretend to be someone else.')}</span>
          </label>
          {error && <p className="rounded-xl bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
          <div className="flex gap-2">
            <button type="button" onClick={reset} className="rounded-2xl border border-violet-200 px-4 py-2 text-sm text-ink">{tr('Cancel')}</button>
            <button type="button" disabled={!file || !consent || busy} onClick={save} data-testid="clone-save"
              className="flex-1 rounded-2xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-pop disabled:opacity-40">{busy ? tr('Saving…') : tr('Save my voice')}</button>
          </div>
        </div>
      )}
      {error && !adding && <p className="rounded-xl bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
      <p className="text-xs text-ink-faint">{tr('Use it on the Create page: High quality, Recap video, "My voices". It uses the Natural voice credits.')}</p>
    </div>
  );
}
