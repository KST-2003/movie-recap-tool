import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useBack } from './backStack.js';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import ThumbnailSamples from './ThumbnailSamples.jsx';
import ThumbnailMaker from './ThumbnailMaker.jsx';
import { SoundLibrary } from './BgMusicPicker.jsx';
import PresetEditor from './PresetEditor.jsx';
import VoiceClonePanel from './VoiceClonePanel.jsx';
import TextToAudio from './TextToAudio.jsx';

// "Presets": settings saved for new videos. The user keeps up to 5 of their own; presets made by the Recat team are listed too.
// "Use" opens the Create page with the preset applied (App.applyPreset).
function summary(s, tr) {
  const out = [];
  out.push(s.aspect && s.aspect !== 'original' ? s.aspect : tr('Original'));
  out.push(s.outputKind === 'subtitles' ? tr('Subtitles only') : s.outputKind === 'voice' ? tr('Voice-over only') : tr('Voice-over + subtitles'));
  out.push(s.voiceQuality === 'premium' ? tr('High quality voice') : tr('Standard voice'));
  if (s.filmMode === 'full') out.push(tr('Full movie / drama'));
  if (s.flip) out.push(tr('Flipped'));
  return out;
}

function PresetCard({ p, onUse, onEdit, onDelete, badge }) {
  const { tr } = useI18n();
  return (
    <div className="rounded-2xl border border-violet-100 bg-white p-4 shadow-card flex flex-col gap-3">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-ink break-words">{p.name}</p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {badge && <span className="rounded-full bg-violet-500 px-2 py-0.5 text-[11px] font-semibold text-white">{badge}</span>}
            {summary(p.settings || {}, tr).map((t) => <span key={t} className="rounded-full bg-violet-50 px-2 py-0.5 text-[11px] text-ink-soft">{t}</span>)}
          </div>
        </div>
      </div>
      <div className="flex gap-2">
        <button type="button" onClick={() => onUse(p)} className="flex-[2] rounded-2xl bg-violet-500 py-2 text-sm font-semibold text-white shadow-pop">{tr('Use this preset')}</button>
        {onEdit && <button type="button" onClick={() => onEdit(p)} className="flex-1 rounded-2xl border border-violet-200 bg-white py-2 text-sm font-semibold text-ink-soft">{tr('Edit')}</button>}
        {onDelete && <button type="button" onClick={() => onDelete(p)} className="rounded-2xl border border-rose-200 bg-white px-3 py-2 text-sm font-semibold text-rose-600">{tr('Delete')}</button>}
      </div>
    </div>
  );
}

export default function PresetsPage({ apiBase, onUse, active = true, onThumbs, initialTool = null }) {
  const { tr, trs } = useI18n();
  const [data, setData] = useState(null);       // { max, mine, shared }
  const [editing, setEditing] = useState(null);  // null | 'new' | preset
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [tool, setTool] = useState(initialTool);   // null = the Tools home (grid); else one tool's screen
  // back swipe / Android back: the preset editor closes, an open tool goes back to the Studio Tools grid (backStack.js)
  useBack(active && (!!editing || !!tool), () => { if (editing) setEditing(null); else setTool(null); });
  const load = useCallback(() => axios.get(`${apiBase}/api/presets`).then((r) => setData(r.data)).catch(() => setData((previous) => previous || { max: 5, mine: [], shared: [] })), [apiBase]);
  useEffect(() => { if (active) load(); }, [load, active]);

  const save = async (name, settings) => {
    setSaving(true); setError('');
    try {
      if (editing === 'new') await axios.post(`${apiBase}/api/presets`, { name, settings });
      else await axios.put(`${apiBase}/api/presets/${editing.id}`, { name, settings });
      setEditing(null);
      await load();
    } catch (e) {
      const d = e.response?.data?.detail;
      setError(typeof d === 'string' && e.response.status < 500 ? trs(d) : tr('Could not save the preset. Please try again.'));
    } finally { setSaving(false); }
  };
  const remove = async (p) => {
    if (!window.confirm(tr('Delete the preset "{name}"?', { name: p.name }))) return;
    try { await axios.delete(`${apiBase}/api/presets/${p.id}`); await load(); } catch (e) { /* the list reloads below */ await load(); }
  };

  if (editing) {
    return (
      <div className="max-w-3xl mx-auto animate-rise">
        <h1 className="mb-4 text-2xl font-bold text-ink">{editing === 'new' ? tr('New preset') : tr('Edit preset')}</h1>
        <PresetEditor apiBase={apiBase} initial={editing === 'new' ? null : editing} saving={saving} error={error} onSave={save} onCancel={() => { setEditing(null); setError(''); }} />
      </div>
    );
  }
  const mine = data?.mine || [];
  const max = data?.max || 5;
  const presets = (
    <div className="space-y-3" data-testid="tools-presets">
      <div className="flex items-end justify-between gap-3">
        <p className="text-sm text-ink-soft">{tr('Save your favourite settings once, then pick them with one tap when you make a new video.')}</p>
        <button type="button" disabled={mine.length >= max} onClick={() => { setError(''); setEditing('new'); }}
          className="shrink-0 rounded-2xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white shadow-pop disabled:opacity-40">+ {tr('New preset')}</button>
      </div>
      <h3 className="text-sm font-semibold text-ink">{tr('My presets')} <span className="font-normal text-ink-faint">{mine.length} / {max}</span></h3>
      {data && mine.length === 0 && <p className="rounded-2xl border border-dashed border-violet-200 bg-page p-6 text-center text-sm text-ink-soft">{tr('You have no presets yet. Press "New preset" to make one.')}</p>}
      {mine.length >= max && <p className="text-xs text-amber-700">{tr('You have 5 presets. Delete one to make a new one.')}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        {mine.map((p) => <PresetCard key={p.id} p={p} onUse={onUse} onEdit={(x) => { setError(''); setEditing(x); }} onDelete={remove} />)}
      </div>
      {(data?.shared || []).length > 0 && (<>
        <h3 className="text-sm font-semibold text-ink">{tr('Recat presets')}</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          {data.shared.map((p) => <PresetCard key={p.id} p={p} onUse={onUse} badge="Recat" />)}
        </div>
      </>)}
    </div>
  );
  const views = {
    presets: presets,
    thumbnails: (
      <div className="space-y-3" data-testid="thumbnails-soon">
        <ThumbnailMaker apiBase={apiBase} onOpenAll={onThumbs} />
        <div className="space-y-2 rounded-2xl border border-violet-100 bg-white/60 p-4">
          <p className="text-xs text-ink-soft">{tr('The style we aim for:')}</p>
          <ThumbnailSamples />
        </div>
      </div>
    ),
    voice: <VoiceClonePanel apiBase={apiBase} active={active} />,
    sounds: <SoundLibrary apiBase={apiBase} />,
    tta: <TextToAudio apiBase={apiBase} active={active} />,
    live: (
      <div className="rounded-2xl border border-dashed border-violet-200 bg-white/70 p-4 text-sm text-ink-soft" data-testid="tiktok-live-soon">
        {tr('Interactive gift games for your TikTok LIVE: viewers send gifts to power their team, and the game plays on your stream.')}
      </div>
    ),
  };
  const open = (id) => { setTool(id); window.scrollTo?.({ top: 0 }); };
  if (tool && views[tool]) {
    const t = TOOLS.find((x) => x.id === tool);
    return (
      <div className="max-w-3xl mx-auto space-y-4 animate-rise" data-testid={`tool-${tool}`}>
        <button type="button" onClick={() => { setTool(null); window.scrollTo?.({ top: 0 }); }}
          className="inline-flex items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-sm font-semibold text-violet-600 shadow-card ring-1 ring-violet-100 hover:bg-violet-50" data-testid="tools-back">
          <span aria-hidden="true">←</span> {tr('Studio Tools')}
        </button>
        <div className="flex items-center gap-3">
          <ToolArt t={t} className="h-14 w-14 rounded-2xl" />
          <div>
            <h1 className="text-2xl font-bold text-ink">{tr(t.title)}</h1>
            <p className="text-sm text-ink-soft">{tr(t.text)}</p>
          </div>
        </div>
        {views[tool]}
      </div>
    );
  }
  return (
    <div className="max-w-3xl mx-auto stagger space-y-5" data-testid="tools-home">
      <div>
        <h1 className="text-[1.75rem] font-extrabold leading-tight tracking-tight text-ink">{tr('Studio Tools')}</h1>
        <p className="mt-1 text-sm text-ink-soft">{tr('Create content for your movie recaps.')}</p>
      </div>
      <HeroStrip apiBase={apiBase} onOpen={open} tr={tr} />
      <div className="grid grid-cols-2 gap-3 sm:gap-4" data-testid="tools-grid">
        {TOOLS.map((t) => (
          <button key={t.id} type="button" onClick={() => open(t.id)} data-testid={`tool-card-${t.id}`}
            className={`group relative flex min-h-[11.5rem] flex-col overflow-hidden rounded-[1.6rem] border border-white/80 bg-gradient-to-br ${t.bg} p-3.5 text-left shadow-card transition hover:-translate-y-0.5 hover:shadow-pop active:scale-[0.98] sm:min-h-[13rem] sm:p-4`}>
            {t.badge && <span className={`absolute right-2.5 top-2.5 z-10 rounded-full px-2 py-0.5 text-[10px] font-bold ${t.badge === 'NEW' ? 'bg-pink-500 text-white' : 'bg-popcorn text-ink'}`}>{tr(t.badge === 'NEW' ? 'New' : 'Coming soon')}</span>}
            <ToolArt t={t} big className="mx-auto -mt-1 h-28 w-full transition group-hover:scale-105 sm:h-32" />
            <span className="mt-auto pt-2 text-[1.05rem] font-extrabold leading-tight text-ink sm:text-lg">{tr(t.title)}</span>
            <span className="mt-0.5 text-[12px] leading-snug text-ink-soft sm:text-[13px]">{tr(t.text)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------- the Tools home ----------

const TOOLS = [
  { id: 'tta', title: 'Text to Audio', text: 'Turn any text into a voice or a story video.', img: null, icon: 'tta', bg: 'from-fuchsia-100 via-violet-100 to-indigo-100', badge: 'NEW' },
  { id: 'thumbnails', title: 'Thumbnails', text: 'Create 3 movie thumbnails from a video.', img: '/tools/thumbs.webp', bg: 'from-pink-100 via-fuchsia-100 to-violet-100' },
  { id: 'presets', title: 'Presets', text: 'Save and reuse your favorite settings.', img: '/tools/presets.webp', bg: 'from-violet-200/80 via-violet-100 to-indigo-100' },
  { id: 'voice', title: 'Voice Clone', text: 'Create a natural voice from your own voice.', img: '/tools/voice.webp', bg: 'from-indigo-100 via-violet-100 to-sky-100' },
  { id: 'sounds', title: 'Sound Library', text: 'Free background music for your videos.', img: '/tools/sound.webp', bg: 'from-pink-100 via-violet-100 to-fuchsia-100' },
  { id: 'live', title: 'TikTok Live Studio', text: 'Gift games for your TikTok LIVE.', img: null, icon: 'live', bg: 'from-amber-50 via-pink-100 to-violet-100', badge: 'SOON' },
];

function ToolArt({ t, className = '', big = false }) {
  if (t?.img) {
    return (
      <div className={`flex items-center justify-center ${className}`}>
        <img src={t.img} alt="" aria-hidden="true" draggable="false"
          className={big ? 'h-full w-auto max-w-full scale-[1.4] object-contain' : 'h-full w-auto max-w-full object-contain'} />
      </div>
    );
  }
  return (
    <div className={`grid place-items-center ${className}`} aria-hidden="true">
      {t?.icon === 'tta' ? <TtaIcon /> : <LiveIcon />}
    </div>
  );
}

function TtaIcon() {   // an open book with sound waves, drawn in the same soft 3D purple as the other tool pictures
  return (
    <svg viewBox="0 0 120 90" className="h-full max-h-28 w-auto drop-shadow-[0_10px_14px_rgba(124,58,237,0.35)]">
      <defs>
        <linearGradient id="tta-a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#e9ddff" /></linearGradient>
        <linearGradient id="tta-b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#a78bfa" /><stop offset="1" stopColor="#7c3aed" /></linearGradient>
        <linearGradient id="tta-c" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#c4a6ff" /><stop offset="1" stopColor="#f9a8d4" /></linearGradient>
      </defs>
      <path d="M14 26c14-6 28-6 46 4v48c-18-10-32-10-46-4z" fill="url(#tta-b)" />
      <path d="M106 26c-14-6-28-6-46 4v48c18-10 32-10 46-4z" fill="url(#tta-b)" />
      <path d="M17 24c13-5 27-4 41 4v45c-14-8-28-8-41-3z" fill="url(#tta-a)" />
      <path d="M103 24c-13-5-27-4-41 4v45c14-8 28-8 41-3z" fill="url(#tta-a)" />
      {[0, 1, 2, 3].map((i) => <rect key={i} x="24" y={34 + i * 8} width={26 - (i % 2) * 7} height="3" rx="1.5" fill="#c4b5fd" />)}
      {[[70, 44, 14], [76, 38, 26], [82, 33, 36], [88, 39, 24], [94, 45, 12]].map(([x, y, h]) => <rect key={x} x={x} y={y} width="4" height={h} rx="2" fill="url(#tta-c)" />)}
      <circle cx="100" cy="14" r="3" fill="#ffd976" /><circle cx="18" cy="12" r="2" fill="#f9a8d4" />
    </svg>
  );
}

function LiveIcon() {
  return (
    <svg viewBox="0 0 120 90" className="h-full max-h-28 w-auto drop-shadow-[0_10px_14px_rgba(236,72,153,0.3)]">
      <defs>
        <linearGradient id="lv-a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#f472b6" /><stop offset="1" stopColor="#8b5cf6" /></linearGradient>
        <linearGradient id="lv-b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffe8a3" /><stop offset="1" stopColor="#ffd976" /></linearGradient>
      </defs>
      <rect x="30" y="36" width="60" height="42" rx="8" fill="url(#lv-a)" />
      <rect x="26" y="28" width="68" height="14" rx="6" fill="#c4a6ff" />
      <rect x="55" y="28" width="10" height="50" fill="url(#lv-b)" />
      <path d="M60 28c-8-14-24-12-18-2 3 5 18 2 18 2zM60 28c8-14 24-12 18-2-3 5-18 2-18 2z" fill="url(#lv-b)" />
      <rect x="10" y="10" width="30" height="14" rx="7" fill="#ef4444" /><text x="25" y="20.5" textAnchor="middle" fontSize="8" fontWeight="800" fill="#fff">LIVE</text>
    </svg>
  );
}

const SLIDES = [
  { tool: 'tta', title: 'Read any story aloud with our free voices', cta: 'Try it now', bg: 'from-fuchsia-400 via-violet-500 to-indigo-500' },
  { tool: 'thumbnails', title: 'Turn your video into 3 movie thumbnails', cta: 'Create Now', bg: 'from-violet-500 via-violet-400 to-fuchsia-400' },
  { tool: 'voice', title: 'Narrate recaps in your own voice', cta: 'Record it', bg: 'from-indigo-500 via-violet-500 to-pink-400' },
];

// The Tools banner: our own slides, then the pictures admins posted for "Studio Tools" (admin -> Posts, placement tools / both),
// e.g. ads and offers. A posted picture opens its link (if any) when tapped.
function HeroStrip({ apiBase, onOpen, tr }) {
  const box = useRef(null);
  const [i, setI] = useState(0);
  const [posts, setPosts] = useState([]);
  const touched = useRef(0);
  useEffect(() => {
    let alive = true;
    axios.get(`${apiBase}/api/posts`, { params: { place: 'tools' } }).then((r) => { if (alive) setPosts(r.data.posts || []); }).catch(() => {});
    return () => { alive = false; };
  }, [apiBase]);
  const count = SLIDES.length + posts.length;
  useEffect(() => {
    const t = setInterval(() => {
      if (document.hidden || Date.now() - touched.current < 8000 || !box.current) return;
      const next = (i + 1) % count;
      box.current.scrollTo({ left: next * box.current.clientWidth, behavior: 'smooth' });
    }, 6000);
    return () => clearInterval(t);
  }, [i, count]);
  return (
    <div>
      <div ref={box} onScroll={(e) => setI(Math.round(e.currentTarget.scrollLeft / Math.max(1, e.currentTarget.clientWidth)))}
        onTouchStart={() => { touched.current = Date.now(); }} data-testid="tools-hero"
        className="flex snap-x snap-mandatory overflow-x-auto rounded-[1.75rem] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {SLIDES.map((sl) => (
          <div key={sl.tool} className={`relative w-full shrink-0 snap-center overflow-hidden bg-gradient-to-br ${sl.bg} aspect-[16/7.2] min-h-[9.5rem]`}>
            <img src="/tools/hero.webp" alt="" aria-hidden="true" draggable="false"
              className="absolute bottom-0 right-0 h-[105%] w-auto max-w-[55%] object-contain object-right-bottom" />
            <div className="relative z-10 flex h-full w-[60%] flex-col justify-center gap-3 p-5 sm:p-7">
              <p className="text-[1.15rem] font-extrabold leading-snug text-white drop-shadow-sm sm:text-2xl">{tr(sl.title)}</p>
              <button type="button" onClick={() => onOpen(sl.tool)}
                className="w-max rounded-full bg-white px-5 py-2 text-sm font-bold text-violet-600 shadow-pop transition hover:-translate-y-0.5">{tr(sl.cta)}</button>
            </div>
          </div>
        ))}
        {posts.map((p) => {
          const cls = 'relative block w-full shrink-0 snap-center overflow-hidden bg-violet-100 aspect-[16/7.2] min-h-[9.5rem]';
          const img = <img src={`${apiBase}${p.image_url}`} alt="" loading="lazy" draggable="false" className="h-full w-full object-cover" />;
          return p.link_url
            ? <a key={`p${p.id}`} href={p.link_url} target="_blank" rel="noopener noreferrer" className={cls} data-testid="tools-post">{img}</a>
            : <div key={`p${p.id}`} className={cls} data-testid="tools-post">{img}</div>;
        })}
      </div>
      <div className="mt-2.5 flex justify-center gap-1.5" aria-hidden="true">
        {Array.from({ length: count }, (_, k) => <span key={k} className={`h-2 rounded-full transition-all ${k === i ? 'w-5 bg-violet-500' : 'w-2 bg-violet-200'}`} />)}
      </div>
    </div>
  );
}
