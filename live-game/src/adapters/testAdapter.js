// Test adapter: turns the HTML test panel into live events (same shapes a TikTok adapter will produce later).
//   { type:'chat',   id, userId, name, text }
//   { type:'gift',   id, userId, name, giftId, giftName, coins, streakable, repeatCount, repeatEnd, groupId }
//   { type:'like',   id, userId, name, count }
//   { type:'follow', id, userId, name }
// A live adapter will replace this file; the game only ever sees `emit(event)`.

const GIFTS = {
  rose: { giftName: 'Rose', coins: 1, streakable: true },
  doughnut: { giftName: 'Doughnut', coins: 30, streakable: false },
  lion: { giftName: 'Lion', coins: 29999, streakable: false },
  heart_me: { giftName: 'Heart Me', coins: 1, streakable: false },
  galaxy: { giftName: 'Galaxy', coins: 1000, streakable: false },
  finger_heart: { giftName: 'Finger Heart', coins: 5, streakable: true },
};
const NAMES = ['Aye', 'Bo Bo', 'Chit', 'Daw Mya', 'Ei Ei', 'Htet', 'Kaung', 'Khin', 'Lin', 'Mg Mg', 'Moe', 'Nanda', 'Nilar', 'Phyo',
  'Su Su', 'Thandar', 'Thura', 'Wai', 'Yamin', 'Zaw'];

let seq = 0;
const newId = (p = 'ev') => `${p}-${Date.now().toString(36)}-${(++seq).toString(36)}`;
const userIdOf = (name) => `u_${name.trim().toLowerCase().replace(/\s+/g, '_') || 'viewer'}`;
const pick = (a) => a[Math.floor(Math.random() * a.length)];

export function createTestAdapter({ emit, onAction = () => {} }) {
  let last = null;
  const timers = new Set();
  const send = (ev) => { last = ev; emit(ev); };
  const later = (ms, fn) => { const t = setTimeout(() => { timers.delete(t); fn(); }, ms); timers.add(t); };

  const chat = (name, text) => send({ type: 'chat', id: newId(), userId: userIdOf(name), name, text });
  const like = (name, count) => send({ type: 'like', id: newId(), userId: userIdOf(name), name, count });
  const follow = (name) => send({ type: 'follow', id: newId(), userId: userIdOf(name), name });

  // A real streak: repeatCount is a running total (1, 2, 3 ...), then a last event with repeatEnd = true.
  function gift(name, giftId, count = 1, stepMs = 60, userId = userIdOf(name)) {
    const g = GIFTS[giftId] || { giftName: giftId, coins: 1, streakable: false };
    const groupId = newId('grp');
    const base = { type: 'gift', userId, name, giftId, giftName: g.giftName, coins: g.coins, streakable: g.streakable, groupId };
    if (!g.streakable) {
      for (let i = 0; i < count; i++) later(i * stepMs, () => send({ ...base, id: newId(), repeatCount: 1, repeatEnd: true }));
      return;
    }
    for (let k = 1; k <= count; k++) later((k - 1) * stepMs, () => send({ ...base, id: newId(), repeatCount: k, repeatEnd: false }));
    later(count * stepMs, () => send({ ...base, id: newId(), repeatCount: count, repeatEnd: true }));
  }

  function randomEvent(stepMs) {
    const name = pick(NAMES);
    const r = Math.random();
    if (r < 0.18) chat(name, pick(['red', 'blue', '1', '2', 'အနီ', 'အပြာ', 'hello', 'ဟိုင်း']));
    else if (r < 0.62) gift(name, 'rose', 1 + Math.floor(Math.random() * 12), stepMs);
    else if (r < 0.72) gift(name, 'finger_heart', 1 + Math.floor(Math.random() * 4), stepMs);
    else if (r < 0.8) gift(name, 'doughnut');
    else if (r < 0.83) gift(name, Math.random() < 0.5 ? 'heart_me' : 'galaxy');
    else if (r < 0.845) gift(name, 'lion');
    else if (r < 0.97) like(name, 20 + Math.floor(Math.random() * 180));
    else follow(name);
  }

  let auto = null;
  function setAuto(on) {
    if (auto) { clearInterval(auto); auto = null; }
    if (on) auto = setInterval(() => randomEvent(80), 450);
    onAction('auto', !!auto);
  }

  function stress() {   // 200 events in 5 s, straight to emit (streak steps included in the 200)
    let sent = 0;
    const t0 = performance.now();
    const t = setInterval(() => {
      for (let i = 0; i < 2 && sent < 200; i++, sent++) {
        const name = pick(NAMES);
        const r = Math.random();
        if (r < 0.15) chat(name, pick(['red', 'blue']));
        else if (r < 0.75) send({ type: 'gift', id: newId(), userId: userIdOf(name), name, giftId: 'rose', giftName: 'Rose', coins: 1,
          streakable: false, repeatCount: 1, repeatEnd: true, groupId: newId('grp') });
        else if (r < 0.85) send({ type: 'gift', id: newId(), userId: userIdOf(name), name, giftId: 'doughnut', giftName: 'Doughnut',
          coins: 30, streakable: false, repeatCount: 1, repeatEnd: true, groupId: newId('grp') });
        else like(name, 100);
      }
      if (sent >= 200) { clearInterval(t); timers.delete(t); onAction('stress-done', Math.round(performance.now() - t0)); }
    }, 50);
    timers.add(t);
  }

  const actions = {
    'join-red': (n) => chat(n, 'red'),
    'join-blue': (n) => chat(n, 'blue'),
    'rose-1': (n) => gift(n, 'rose', 1),
    'rose-10': (n) => gift(n, 'rose', 10),
    'rose-50': (n) => gift(n, 'rose', 50, 40),
    doughnut: (n) => gift(n, 'doughnut'),
    lion: (n) => gift(n, 'lion'),
    heart_me: (n) => gift(n, 'heart_me'),
    'like-100': (n) => like(n, 100),
    follow: (n) => follow(n),
    'gift-noteam': () => { const name = `Guest ${Math.floor(Math.random() * 900 + 100)}`; gift(name, 'rose', 5, 60, newId('guest')); },
    duplicate: () => { if (last) emit({ ...last }); },
    auto: () => setAuto(!auto),
    stress,
  };

  function run(act, name = 'Aye') {
    const f = actions[act];
    if (f) f(name);
  }

  function stop() {
    setAuto(false);
    for (const t of timers) { clearTimeout(t); clearInterval(t); }
    timers.clear();
  }

  return { run, stop, setAuto, randomEvent, gift, chat, like, follow, get last() { return last; } };
}
