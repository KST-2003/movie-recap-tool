import React, { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';

// Background music under the finished video (backend bg_music.py: CC0 library, mixed quietly under the voice on the server, so it
// works for server and on-device renders). value = track id or '' (none); volume = 0..1 (null = the server's default).
const MOODS = [
  ['calm', 'Calm'], ['sad', 'Sad'], ['mystery', 'Mystery'], ['dark', 'Dark'], ['action', 'Action'], ['light', 'Light & playful'],
];

export default function BgMusicPicker({ apiBase, value, onChange, volume, onVolume }) {
  const { tr } = useI18n();
  const [data, setData] = useState(null);
  const [playing, setPlaying] = useState('');
  const audio = useRef(null);

  useEffect(() => {
    axios.get(`${apiBase}/api/bg-music`).then((r) => setData({ default_volume: Number(r?.data?.default_volume) || 0.35, tracks: Array.isArray(r?.data?.tracks) ? r.data.tracks : [] }))
      .catch(() => setData({ tracks: [] }));
    return () => { if (audio.current) { audio.current.pause(); audio.current = null; } };
  }, [apiBase]);
  useEffect(() => {   // a choice the server does not have (old preset): back to none
    if (data && value && !data.tracks.some((t) => t.id === value)) onChange('');
  }, [data, value, onChange]);

  if (!data || !data.tracks.length) return null;
  const vol = volume == null ? data.default_volume : volume;

  const play = (t) => {
    if (audio.current) audio.current.pause();
    if (playing === t.id) { setPlaying(''); audio.current = null; return; }
    const a = new Audio(`${apiBase}${t.url}`);
    a.volume = Math.min(1, Math.max(0.15, vol * 1.6));
    a.onended = () => setPlaying('');
    a.play().catch(() => setPlaying(''));
    audio.current = a;
    setPlaying(t.id);
  };

  return (
    <div className="space-y-2" data-testid="bg-music">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">{tr('Background music')}</span>
        <button type="button" onClick={() => onChange('')}
          className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ${!value ? 'bg-violet-500 text-white ring-violet-500' : 'bg-white text-ink-soft ring-violet-200 hover:bg-violet-50'}`}>
          {tr('No music')}
        </button>
      </div>
      <div className="space-y-2">
        {MOODS.map(([mood, label]) => {
          const list = data.tracks.filter((t) => t.mood === mood);
          if (!list.length) return null;
          return (
            <div key={mood}>
              <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-faint">{tr(label)}</p>
              <div className="flex flex-wrap gap-2">
                {list.map((t) => {
                  const on = value === t.id;
                  return (
                    <div key={t.id} className={`flex items-center overflow-hidden rounded-full ring-1 ${on ? 'bg-violet-500 text-white ring-violet-500' : 'bg-white text-ink ring-violet-200'}`}>
                      <button type="button" onClick={() => play(t)} aria-label={playing === t.id ? tr('Stop') : tr('Play')}
                        className={`px-2.5 py-1.5 text-xs ${on ? 'hover:bg-violet-600' : 'hover:bg-violet-50'}`}>{playing === t.id ? '⏸' : '▶'}</button>
                      <button type="button" onClick={() => onChange(on ? '' : t.id)} className={`py-1.5 pr-3 text-xs font-medium ${on ? '' : 'hover:text-violet-600'}`}>
                        {on ? '✓ ' : ''}{t.title}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
      {value && (
        <label className="flex flex-wrap items-center gap-3 text-xs text-ink-soft">
          <span>{tr('Music volume')}</span>
          <input type="range" min="0.05" max="1" step="0.05" value={vol} onChange={(e) => onVolume(Number(e.target.value))}
            className="w-40 accent-violet-500" />
          <span>{Math.round(vol * 100)}%</span>
        </label>
      )}
      <p className="text-[11px] text-ink-faint">{tr('The music plays quietly under the voice, from start to end of the video.')}</p>
    </div>
  );
}
