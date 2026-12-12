import React, { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { useI18n } from './i18n.jsx';
import { claimGift, listNotifications, markAllRead } from './notifications.js';

// Notifications page (owner, 2026-12-12): Profile -> Notifications. Admin messages and credit gifts, newest first. Opening the page marks
// everything read (the badge goes away); items that were new on this visit keep a "New" dot. A gift has a Claim button until its deadline;
// claiming adds the credits to the user's bought credits and shows a celebration with a Close button. Burmese texts are AI-written.

function when(iso, my) {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleString(my ? 'en-GB' : [], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function timeLeft(iso, L) {
  const ms = new Date(iso) - Date.now();
  if (ms <= 0) return null;
  const h = Math.floor(ms / 3600000);
  if (h >= 48) return L(`${Math.floor(h / 24)} days left to claim`, `ရယူရန် ${Math.floor(h / 24)} ရက် ကျန်သည်`);
  if (h >= 1) return L(`${h} hours left to claim`, `ရယူရန် ${h} နာရီ ကျန်သည်`);
  return L(`${Math.max(1, Math.floor(ms / 60000))} minutes left to claim`, `ရယူရန် ${Math.max(1, Math.floor(ms / 60000))} မိနစ် ကျန်သည်`);
}

const CONFETTI_COLORS = ['#8B5CF6', '#F472B6', '#FBBF24', '#34D399', '#60A5FA', '#F87171'];

// Full-screen celebration after a claim. Rendered into <body> (the page's entrance animation uses transform, which would trap a fixed box).
export function Celebration({ credits, title, onClose, L }) {
  const pieces = useMemo(() => Array.from({ length: 70 }, (_, i) => ({
    left: Math.random() * 100, delay: Math.random() * 0.9, dur: 2.2 + Math.random() * 1.8, size: 6 + Math.random() * 8,
    color: CONFETTI_COLORS[i % CONFETTI_COLORS.length], round: Math.random() < 0.35, drift: (Math.random() - 0.5) * 160,
  })), []);
  useEffect(() => {
    window.__recatCloseOverlay = onClose;   // Android back / iPhone edge swipe closes it (App.jsx goBack)
    const key = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', key);
    return () => { if (window.__recatCloseOverlay === onClose) delete window.__recatCloseOverlay; window.removeEventListener('keydown', key); };
  }, [onClose]);
  return createPortal(
    <div className="fixed inset-0 z-[80] flex items-center justify-center bg-ink/60 p-6" role="dialog" aria-modal="true" aria-label={L('Gift claimed', 'လက်ဆောင် ရယူပြီး')} data-testid="celebration">
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
        {pieces.map((p, i) => (
          <span key={i} className="recat-confetti" style={{ left: `${p.left}%`, width: p.size, height: p.round ? p.size : p.size * 0.45, background: p.color,
            borderRadius: p.round ? '50%' : 2, animationDelay: `${p.delay}s`, animationDuration: `${p.dur}s`, '--drift': `${p.drift}px` }} />
        ))}
      </div>
      <div className="recat-pop relative w-full max-w-sm overflow-hidden rounded-[2rem] bg-white p-6 text-center shadow-2xl">
        <div aria-hidden="true" className="pointer-events-none absolute -left-10 -top-10 h-36 w-36 rounded-full bg-pink-200/60" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-12 -right-8 h-40 w-40 rounded-full bg-violet-200/60" />
        <div className="relative">
          <div className="recat-gift mx-auto flex h-24 w-24 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-pink-400 text-5xl shadow-pop">🎁</div>
          <p className="mt-4 text-sm font-semibold uppercase tracking-wide text-violet-500">{L('Congratulations!', 'ဂုဏ်ယူပါသည်!')}</p>
          <p className="mt-1 bg-gradient-to-r from-violet-600 to-pink-500 bg-clip-text text-5xl font-extrabold text-transparent" data-testid="celebration-credits">+{credits}</p>
          <p className="text-base font-semibold text-ink">{L('credits', 'ခရက်ဒစ်')}</p>
          {title && <p className="mt-2 text-sm text-ink-soft">{title}</p>}
          <p className="mt-3 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-violet-700">{L('Added to your credits. They never expire.', 'သင့်ခရက်ဒစ်ထဲသို့ ထည့်ပြီးပါပြီ။ သက်တမ်း မကုန်ပါ။')}</p>
          <button type="button" autoFocus onClick={onClose} className="mt-5 w-full rounded-2xl bg-violet-500 px-5 py-3 text-base font-bold text-white shadow-pop hover:bg-violet-600 active:scale-95" data-testid="celebration-close">
            {L('Close', 'ပိတ်ရန်')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

function GiftCard({ n, isNew, busy, onClaim, L, my }) {
  const left = n.state === 'open' ? timeLeft(n.expires_at, L) : null;
  const open = n.state === 'open' && left;
  return (
    <div className={`relative overflow-hidden rounded-3xl p-4 sm:p-5 ${open ? 'bg-gradient-to-br from-violet-500 via-violet-500 to-pink-400 text-white shadow-pop' : 'border border-violet-100 bg-white text-ink shadow-card'}`} data-testid="gift-item">
      {open && <div aria-hidden="true" className="pointer-events-none absolute -right-6 -top-6 h-24 w-24 rounded-full bg-white/15" />}
      <div className="relative flex items-start gap-3">
        <div className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl text-2xl ${open ? 'bg-white/20' : 'bg-violet-50'}`}>🎁</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate font-bold">{n.title}</p>
            {isNew && <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${open ? 'bg-white text-violet-600' : 'bg-pink-100 text-pink-600'}`}>{L('New', 'အသစ်')}</span>}
          </div>
          <p className={`mt-1 whitespace-pre-wrap text-sm ${open ? 'text-white/90' : 'text-ink-soft'}`}>{n.body}</p>
          <p className={`mt-2 text-2xl font-extrabold ${open ? '' : 'text-violet-600'}`}>+{n.credits} <span className="text-sm font-semibold">{L('credits', 'ခရက်ဒစ်')}</span></p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {open ? (
              <>
                <button type="button" disabled={busy} onClick={() => onClaim(n)} data-testid="claim"
                  className="rounded-2xl bg-white px-6 py-2.5 text-sm font-bold text-violet-700 shadow-lg transition-transform hover:scale-[1.03] active:scale-95 disabled:opacity-60">
                  {busy ? '…' : L('Claim', 'ရယူရန်')}
                </button>
                <span className="text-xs text-white/85">⏳ {left}</span>
              </>
            ) : n.state === 'claimed' ? (
              <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700">✓ {L('Claimed', 'ရယူပြီး')}{n.claimed_at ? ` · ${when(n.claimed_at, my)}` : ''}</span>
            ) : (
              <span className="rounded-full bg-page px-3 py-1 text-xs font-semibold text-ink-faint">{L('Expired', 'သက်တမ်းကုန်သွားပြီ')}</span>
            )}
          </div>
        </div>
      </div>
      <p className={`relative mt-2 text-right text-[11px] ${open ? 'text-white/70' : 'text-ink-faint'}`}>{when(n.created_at, my)}</p>
    </div>
  );
}

function MessageCard({ n, isNew, my, L }) {
  return (
    <div className="rounded-3xl border border-violet-100 bg-white p-4 shadow-card sm:p-5" data-testid="message-item">
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-violet-50 text-lg">🔔</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate font-semibold text-ink">{n.title}</p>
            {isNew && <span className="h-2 w-2 shrink-0 rounded-full bg-pink-500" aria-label={L('New', 'အသစ်')} />}
          </div>
          <p className="mt-1 whitespace-pre-wrap text-sm text-ink-soft">{n.body}</p>
          <p className="mt-2 text-[11px] text-ink-faint">{when(n.created_at, my)}</p>
        </div>
      </div>
    </div>
  );
}

export default function NotificationsPage({ apiBase, active = true, onBack, onUnread, onClaimed }) {
  const { lang } = useI18n();
  const my = lang === 'my';
  const L = (en, mm) => (my ? mm : en);
  const [items, setItems] = useState(null);
  const [fresh, setFresh] = useState(() => new Set());
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState('');
  const [party, setParty] = useState(null);

  useEffect(() => {
    if (!active) return undefined;
    let gone = false;
    listNotifications(apiBase).then((d) => {
      if (gone) return;
      setItems(d.items || []);
      setFresh(new Set((d.items || []).filter((x) => !x.read).map((x) => x.id)));
      if (d.unread > 0) markAllRead(apiBase).then((n) => onUnread?.(n)).catch(() => {});
      else onUnread?.(0);
    }).catch(() => { if (!gone) { setItems([]); setErr(L('Could not load your notifications. Pull down or open the page again.', 'အကြောင်းကြားချက်များ ဖွင့်၍ မရပါ။ စာမျက်နှာကို ပြန်ဖွင့်ပါ။')); } });
    return () => { gone = true; };
  }, [apiBase, active]); // eslint-disable-line react-hooks/exhaustive-deps

  const claim = async (n) => {
    setBusy(n.id); setErr('');
    try {
      const r = await claimGift(apiBase, n.id);
      setItems((xs) => xs.map((x) => (x.id === n.id ? { ...x, state: 'claimed', claimed_at: new Date().toISOString() } : x)));
      setParty({ credits: r.credits, title: n.title });
      onClaimed?.();
    } catch (e) {
      const code = e.response?.status;
      if (code === 409) setItems((xs) => xs.map((x) => (x.id === n.id ? { ...x, state: 'claimed' } : x)));
      if (code === 410) setItems((xs) => xs.map((x) => (x.id === n.id ? { ...x, state: 'expired' } : x)));
      setErr(code === 409 ? L('You already claimed this gift.', 'ဤလက်ဆောင်ကို ရယူပြီးပါပြီ။')
        : code === 410 ? L('Sorry, this gift has expired.', 'ဝမ်းနည်းပါသည်၊ ဤလက်ဆောင် သက်တမ်းကုန်သွားပါပြီ။')
          : L('Could not claim it right now. Please try again.', 'ယခု ရယူ၍ မရပါ။ ထပ်ကြိုးစားပါ။'));
    } finally { setBusy(null); }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      {onBack && <button type="button" onClick={onBack} className="text-sm font-medium text-violet-600 hover:underline">← {L('Profile', 'ပရိုဖိုင်')}</button>}
      <h2 className="text-xl font-bold text-ink">{L('Notifications', 'အကြောင်းကြားချက်များ')}</h2>
      {err && <p className="rounded-2xl bg-rose-50 px-3 py-2 text-sm text-rose-700" role="alert">{err}</p>}
      {items === null && <p className="py-10 text-center text-sm text-ink-faint">…</p>}
      {items && items.length === 0 && !err && (
        <div className="rounded-3xl border border-dashed border-violet-200 bg-white/60 px-6 py-12 text-center" data-testid="no-notifications">
          <p className="text-4xl">🔔</p>
          <p className="mt-2 font-semibold text-ink">{L('No notifications yet', 'အကြောင်းကြားချက် မရှိသေးပါ')}</p>
          <p className="mt-1 text-sm text-ink-soft">{L('News and gifts from Recat Studio will show up here.', 'Recat Studio ၏ သတင်းနှင့် လက်ဆောင်များ ဤနေရာတွင် ပေါ်လာပါမည်။')}</p>
        </div>
      )}
      <div className="space-y-3">
        {(items || []).map((n) => (n.kind === 'gift'
          ? <GiftCard key={n.id} n={n} isNew={fresh.has(n.id)} busy={busy === n.id} onClaim={claim} L={L} my={my} />
          : <MessageCard key={n.id} n={n} isNew={fresh.has(n.id)} my={my} L={L} />))}
      </div>
      {party && <Celebration credits={party.credits} title={party.title} onClose={() => setParty(null)} L={L} />}
    </div>
  );
}
