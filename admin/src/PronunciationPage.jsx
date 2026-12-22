import React, { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { btnGhost, btnPrimary, Card, ErrorBox, errText, field, fmtTime, Loading, Pager, useApi } from './ui.jsx';

// Pronunciation of the Nara voice (backend/pronounce.py). Gemini suggests how a word is SAID; nothing reaches a video until an admin
// approves it here by ear. Each word is played inside a short real phrase: "Nara now" vs "Suggested".

const TABS = [
  ['pending', 'To review'],
  ['approved', 'Approved'],
  ['rejected', 'Gemini wrong'],
  ['either', 'No difference'],
  ['voice_issue', 'Voice problem'],
  ['context', 'Depends on meaning'],
];

// One audio element for the whole page: a clip is fetched with the admin login (an <audio src> cannot send it), kept as a blob URL.
// The SAME element is started (with a silent sound) inside the click itself: a new clip takes seconds to make, and browsers (Safari
// above all) refuse play() that late for an element the user never started ("The request is not allowed by the user agent...").
const clipCache = new Map();
const SILENT = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';
let player = null;
async function playClip(params, setBusy) {
  const k = JSON.stringify(params);
  if (!player) player = new Audio();
  const p = player;
  p.pause();
  let url = clipCache.get(k);
  if (!url) { p.src = SILENT; p.play().catch(() => {}); }   // unlock now, while the click still counts
  try {
    setBusy(k);
    if (!url) {
      const r = await axios.get('/api/admin/pronunciations/clip', { params, responseType: 'blob' });
      url = URL.createObjectURL(r.data);
      clipCache.set(k, url);
    }
    p.pause();
    p.src = url;
    await p.play();
    return '';
  } catch (e) {
    let msg = errText(e);
    if (e?.response?.data instanceof Blob) {
      try { msg = JSON.parse(await e.response.data.text()).detail || msg; } catch { /* keep msg */ }
    }
    return msg;
  } finally {
    setBusy('');
  }
}

function PlayButton({ label, params, tone = 'ghost', onError }) {
  const [busy, setBusy] = useState('');
  return (
    <button type="button" className={`${tone === 'primary' ? btnPrimary : btnGhost} !py-1.5`} disabled={!!busy}
      onClick={async () => { const err = await playClip(params, setBusy); onError?.(err); }}>
      {busy ? '…' : '▶'} {label}
    </button>
  );
}

function Codes({ a, b }) {
  return (
    <p className="mt-1 font-mono text-[11px] text-ink-faint">
      {a}{b ? <> → <span className="text-violet-600">{b}</span></> : null}
    </p>
  );
}

// "Both wrong" / "Add a word": the admin types how it SOUNDS (Burmese spelling), gets 1-4 versions to hear, picks one.
// What the owner types can be a respelling (ပကန်) or an instruction in any language that may name a phrase ("in ပုလင်းခေါင်း the
// ခေါင်း is said ဂေါင်း"). A version is for the word, or for a piece of the phrase (saved as its own entry: only that phrase changes).
function Versions({ word, phrase, onPick, onCancel }) {
  const { tr, trs } = useI18n();
  const [like, setLike] = useState('');
  const [list, setList] = useState(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const make = async () => {
    setBusy(true); setErr(''); setNote(''); setList(null);
    try {
      const r = await axios.post('/api/admin/pronunciations/versions', { word, sounds_like: like, phrase: phrase || '' });
      setList(r.data.versions); setNote(r.data.note || '');
    } catch (e) { setErr(errText(e)); }
    setBusy(false);
  };
  return (
    <div className="mt-3 space-y-2 rounded-2xl bg-violet-50 p-3">
      <p className="text-xs text-ink-soft">{tr('Write how it should SOUND in Burmese letters (ပန်းကန် → ပကန်), or explain it in your own words, in Burmese or English. You can name a phrase, e.g. “in ပုလင်းခေါင်း, ခေါင်း is said ဂေါင်း”.')}</p>
      <div className="flex flex-wrap items-start gap-2">
        <textarea rows={2} className={`${field} !w-auto min-w-[14rem] flex-1`} value={like} onChange={(e) => setLike(e.target.value)} placeholder={tr('Sounds like… or how to say it')} />
        <button type="button" className={btnPrimary} disabled={busy || !like.trim()} onClick={make}>{busy ? '…' : tr('Make versions')}</button>
        {onCancel && <button type="button" className={btnGhost} onClick={onCancel}>{tr('Cancel')}</button>}
      </div>
      {err && <p className="text-xs text-rose-600">{trs(err)}</p>}
      {note && <p className="text-xs text-amber-700">{note}</p>}
      {list && list.map((v) => (
        <div key={v.for + v.said} className="flex flex-wrap items-center gap-2 rounded-xl bg-white p-2">
          <PlayButton label={tr('Listen')} params={{ phrase: phrase || v.for, word: v.for, said: v.said }} onError={(m) => setErr(m)} />
          <span className="flex-1 text-[11px] text-ink-soft">
            {v.for !== word && <span className="mr-1 font-semibold text-violet-700">{tr('Only in “{p}”', { p: v.for })} ·</span>}
            <span className="font-mono">{v.said}</span> <span className="text-ink-faint">· {tr(v.how)}</span>
          </span>
          <button type="button" className={btnPrimary} onClick={() => onPick(v)}>{tr('Use this')}</button>
        </div>
      ))}
    </div>
  );
}

function AddWord({ onDone }) {
  const { tr, trs } = useI18n();
  const [open, setOpen] = useState(false);
  const [word, setWord] = useState('');
  const [phrase, setPhrase] = useState('');
  const [err, setErr] = useState('');
  if (!open) return <button type="button" className={btnGhost} onClick={() => setOpen(true)}>＋ {tr('Add a word')}</button>;
  const pick = async (v) => {
    try {
      await axios.post('/api/admin/pronunciations', { word: v.for, said: v.said, phrase: phrase.trim() || v.for });
      setOpen(false); setWord(''); setPhrase(''); setErr(''); onDone();
    } catch (e) { setErr(errText(e)); }
  };
  return (
    <Card title={tr('Add a word')}>
      <div className="grid gap-2 sm:grid-cols-2">
        <input className={field} value={word} onChange={(e) => setWord(e.target.value)} placeholder={tr('Word as written, e.g. ပန်းကန်')} />
        <input className={field} value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder={tr('A short phrase with it (optional)')} />
      </div>
      {err && <p className="mt-2 text-xs text-rose-600">{trs(err)}</p>}
      {word.trim() && <Versions word={word.trim()} phrase={phrase.trim()} onPick={pick} onCancel={() => setOpen(false)} />}
    </Card>
  );
}

function WordCard({ w, verdict, onChanged }) {
  const { tr, trs } = useI18n();
  const [both, setBoth] = useState(false);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const decide = async (v, said) => {
    setBusy(true); setErr('');
    try { await axios.post(`/api/admin/pronunciations/${w.id}/decide`, { verdict: v, ...(said ? { said } : {}) }); onChanged(); }
    catch (e) { setErr(errText(e)); setBusy(false); }
  };
  const [saved, setSaved] = useState('');
  // A version for a piece of the phrase is saved as its own word; the card itself stays for the word alone.
  const pick = async (v) => {
    if (v.for === w.word) return decide('approved', v.said);
    setBusy(true); setErr('');
    try {
      await axios.post('/api/admin/pronunciations', { word: v.for, said: v.said, phrase: w.phrase || v.for });
      setSaved(v.for); setBoth(false);
    } catch (e) { setErr(errText(e)); }
    setBusy(false);
  };
  const base = { phrase: w.phrase || w.word, word: w.word };
  return (
    <li className="rounded-2xl border border-violet-100 bg-white p-4 shadow-card">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <span className="text-xl font-semibold text-ink">{w.word}</span>
          {w.phrase && w.phrase !== w.word && <span className="ml-2 text-sm text-ink-soft">“{w.phrase}”</span>}
        </div>
        <span className="text-xs text-ink-faint">
          {verdict === 'pending' ? tr('used {n}× in videos', { n: w.uses }) : `${w.decided_by || ''} ${w.decided_at ? '· ' + fmtTime(w.decided_at) : ''}`}
        </span>
      </div>
      {verdict === 'context' ? (
        <div className="mt-3 space-y-2">
          <p className="text-xs text-ink-soft">{tr('Gemini picks the meaning for each line of a video. The first one is used when it cannot.')}</p>
          {(w.senses || []).map((s) => (
            <div key={s.said} className="flex flex-wrap items-center gap-2">
              <PlayButton label={s.meaning} params={{ ...base, said: s.said }} onError={setErr} />
              <span className="font-mono text-[11px] text-ink-faint">{s.said}</span>
            </div>
          ))}
        </div>
      ) : (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <PlayButton label={tr('Nara now')} params={base} onError={setErr} />
            <PlayButton label={verdict === 'approved' ? tr('Approved') : tr('Suggested')} params={{ ...base, said: w.said }} tone="primary" onError={setErr} />
          </div>
          <Codes a={w.nara} b={w.said} />
          {w.note && verdict !== 'pending' && <p className="mt-1 text-xs text-ink-faint">{w.note}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            {verdict === 'pending' ? (
              <>
                <button type="button" className={btnPrimary} disabled={busy} onClick={() => decide('approved')}>{tr('Suggested is right')}</button>
                <button type="button" className={btnGhost} disabled={busy} onClick={() => decide('rejected')}>{tr('Nara now is right')}</button>
                <button type="button" className={btnGhost} disabled={busy} onClick={() => decide('either')}>{tr('No difference')}</button>
                <button type="button" className={btnGhost} disabled={busy} onClick={() => setBoth(!both)}>{tr('Both wrong…')}</button>
                <button type="button" className={btnGhost} disabled={busy} onClick={() => decide('voice_issue')}>{tr('Voice problem')}</button>
              </>
            ) : (
              <button type="button" className={btnGhost} disabled={busy} onClick={() => decide('pending')}>{tr('Back to review')}</button>
            )}
          </div>
          {saved && <p className="mt-2 text-xs text-emerald-700">{tr('Saved for “{p}”. Now choose for “{w}” on its own.', { p: saved, w: w.word })}</p>}
          {both && <Versions word={w.word} phrase={w.phrase} onPick={pick} onCancel={() => setBoth(false)} />}
        </>
      )}
      {err && <p className="mt-2 text-xs text-rose-600">{trs(err)}</p>}
    </li>
  );
}

export default function PronunciationPage() {
  const { tr } = useI18n();
  const [verdict, setVerdict] = useState('pending');
  const [page, setPage] = useState(1);
  const [q, setQ] = useState('');
  const [scanMsg, setScanMsg] = useState('');
  const { data, error, reload } = useApi(`/api/admin/pronunciations?verdict=${verdict}&page=${page}&q=${encodeURIComponent(q)}`, { every: 20000 });
  const top = useRef(null);
  useEffect(() => () => { if (player) player.pause(); }, []);
  if (error && !data) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const scan = data.scan || {};
  const sum = scan.last_summary;
  const startScan = async () => {
    try {
      const r = await axios.post('/api/admin/pronunciations/scan');
      setScanMsg(r.data.started ? tr('Scanning new videos… new words appear here in a few minutes.') : tr('A scan is already running.'));
      setTimeout(reload, 5000);
    } catch (e) { setScanMsg(errText(e)); }
  };
  return (
    <div className="space-y-4" ref={top}>
      <Card>
        <p className="text-sm text-ink">
          {tr('How the free Nara voice says Burmese words. Gemini suggests; nothing changes in videos until you approve it here. Listen to “Nara now” and “Suggested” — only the big word differs.')}
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-ink-soft">
          <span>{scan.last_scan ? tr('Last scan {t}: {l} lines, {a} new words', { t: fmtTime(scan.last_scan), l: sum?.lines ?? 0, a: sum?.added ?? 0 }) : tr('No scan yet')}</span>
          <button type="button" className={btnGhost} disabled={scan.running} onClick={startScan}>{scan.running ? tr('Scanning…') : tr('Scan new videos now')}</button>
          <AddWord onDone={reload} />
        </div>
        {scanMsg && <p className="mt-2 text-xs text-violet-600">{scanMsg}</p>}
      </Card>
      <div className="flex gap-2 overflow-x-auto pb-1">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" onClick={() => { setVerdict(id); setPage(1); }}
            className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-medium ${verdict === id ? 'bg-violet-500 text-white' : 'border border-violet-200 text-ink-soft hover:bg-violet-50'}`}>
            {tr(label)} · {data.counts?.[id] ?? 0}
          </button>
        ))}
      </div>
      <input className={field} value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder={tr('Search a word')} />
      {data.items.length === 0 ? (
        <Card><p className="text-sm text-ink-soft">{verdict === 'pending' ? tr('Nothing to review. New suggestions come after the daily scan.') : tr('No words here.')}</p></Card>
      ) : (
        <ul className="space-y-3">
          {data.items.map((w) => <WordCard key={`${w.id}-${w.verdict}`} w={w} verdict={verdict} onChanged={reload} />)}
        </ul>
      )}
      <Pager page={data.page} perPage={data.per_page} total={data.total} onPage={(p) => { setPage(p); top.current?.scrollIntoView(); }} />
    </div>
  );
}
