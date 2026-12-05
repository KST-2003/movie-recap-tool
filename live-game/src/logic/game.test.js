import { describe, expect, it } from 'vitest';
import { createGame } from './game.js';
import { CONFIG } from '../config.js';

let n = 0;
const id = () => `e${++n}`;
const chat = (userId, text, name = userId) => ({ type: 'chat', id: id(), userId, name, text });
const gift = (userId, giftId, extra = {}) => ({ type: 'gift', id: id(), userId, name: userId, giftId, giftName: giftId, coins: 1,
  streakable: false, repeatCount: 1, repeatEnd: true, groupId: 'g', ...extra });
const like = (userId, count) => ({ type: 'like', id: id(), userId, name: userId, count });
const energy = (g, team) => g.getState().teams[team].energy;
const queue = (g, team) => g.getState().teams[team].queue;

function balanced(g) {   // nothing lost: everything given = used up + in the bars + queued
  const s = g.getState();
  return ['red', 'blue'].every((t) => s.totals.energyIn[t] === s.totals.spent[t] + s.teams[t].energy + s.teams[t].queue);
}

describe('joining', () => {
  it('red / 1 / အနီ join red, blue / 2 / အပြာ join blue (trimmed, any case); other text does nothing', () => {
    const g = createGame(CONFIG);
    for (const [u, text] of [['a', ' RED '], ['b', '1'], ['c', 'အနီ'], ['d', 'Blue'], ['e', '2 '], ['f', 'အပြာ'], ['x', 'red team'], ['y', 'hello']]) g.dispatch(chat(u, text));
    const v = g.getState().viewers;
    expect(['a', 'b', 'c'].map((u) => v[u].team)).toEqual(['red', 'red', 'red']);
    expect(['d', 'e', 'f'].map((u) => v[u].team)).toEqual(['blue', 'blue', 'blue']);
    expect(v.x).toBeUndefined();
    expect(v.y).toBeUndefined();
  });

  it('a viewer can change team at any time; energy already given stays with the old team', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('a', 'blue'));
    g.dispatch(gift('a', 'rose'));
    const fx = g.dispatch(chat('a', 'red'));
    expect(fx[0]).toMatchObject({ type: 'join', team: 'red', moved: true });
    expect(g.getState().viewers.a.team).toBe('red');
    g.dispatch(gift('a', 'rose'));
    expect(energy(g, 'blue')).toBe(1);
    expect(energy(g, 'red')).toBe(1);
  });
});

describe('gifts', () => {
  it('Rose +1, Doughnut +30, unknown gift = its coins, Lion fills the bar', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('r', 'red')); g.dispatch(chat('b', 'blue'));
    g.dispatch(gift('r', 'rose'));
    g.dispatch(gift('r', 'doughnut'));
    g.dispatch(gift('r', 'galaxy', { coins: 7 }));
    expect(energy(g, 'red')).toBe(38);
    const fx = g.dispatch(gift('b', 'lion'));
    expect(energy(g, 'blue')).toBe(100);
    expect(fx.some((e) => e.type === 'kick' && e.winner === 'blue')).toBe(true);
  });

  it('streaks count only the increase of the running total, and clear on repeatEnd', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('a', 'red'));
    const s = { streakable: true, groupId: 'g1' };
    g.dispatch(gift('a', 'rose', { ...s, repeatCount: 1, repeatEnd: false }));
    g.dispatch(gift('a', 'rose', { ...s, repeatCount: 5, repeatEnd: false }));
    g.dispatch(gift('a', 'rose', { ...s, repeatCount: 5, repeatEnd: false }));     // same total again: +0
    g.dispatch(gift('a', 'rose', { ...s, repeatCount: 10, repeatEnd: true }));
    expect(energy(g, 'red')).toBe(10);
    g.dispatch(gift('a', 'rose', { ...s, repeatCount: 3, repeatEnd: true }));       // a new streak with the same group id starts again
    expect(energy(g, 'red')).toBe(13);
    g.dispatch(gift('a', 'rose', { streakable: true, groupId: 'g2', repeatCount: 4, repeatEnd: false }));
    g.dispatch(gift('a', 'rose', { streakable: true, groupId: 'g3', repeatCount: 2, repeatEnd: false }));   // two streaks side by side
    expect(energy(g, 'red')).toBe(19);
  });

  it('ignores an event id already seen, and forgets ids beyond the last 5000', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('a', 'red'));
    const ev = gift('a', 'rose');
    g.dispatch(ev); g.dispatch(ev); g.dispatch({ ...ev });
    expect(energy(g, 'red')).toBe(1);
    expect(g.getState().totals.duplicates).toBe(2);
    const small = createGame({ ...CONFIG, dedupeKeep: 3 });
    small.dispatch(chat('a', 'red'));
    const first = gift('a', 'rose');
    small.dispatch(first);
    for (let i = 0; i < 3; i++) small.dispatch(gift('a', 'rose'));
    small.dispatch(first);                          // pushed out of the window: counted again
    expect(small.getState().teams.red.energy).toBe(5);
  });

  it('a gift from a viewer with no team puts them on the weaker team (alternating on a tie) and is never dropped', () => {
    const g = createGame(CONFIG);
    const fx1 = g.dispatch(gift('n1', 'rose'));
    const fx2 = g.dispatch(gift('n2', 'rose'));
    const t1 = fx1.find((e) => e.type === 'join');
    const t2 = fx2.find((e) => e.type === 'join');
    expect(t1.auto && t2.auto).toBe(true);
    expect(t1.team).not.toBe(t2.team);              // 0-0 tie, then 1-0: the other team
    g.dispatch(chat('r', 'red'));
    g.dispatch(gift('r', 'doughnut'));
    const fx3 = g.dispatch(gift('n3', 'doughnut'));
    expect(fx3.find((e) => e.type === 'join').team).toBe('blue');
    expect(energy(g, 'red') + energy(g, 'blue')).toBe(62);
  });

  it('Heart Me gives the sender’s team one shield; a second one counts as energy', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('b', 'blue'));
    g.dispatch(gift('b', 'heart_me', { coins: 1 }));
    expect(g.getState().teams.blue.shield).toBe(true);
    g.dispatch(gift('b', 'heart_me', { coins: 1 }));
    expect(energy(g, 'blue')).toBe(1);
  });
});

describe('likes', () => {
  it('every 100 likes for a team = +1; likes without a team help the weaker team without joining it', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('r', 'red'));
    g.dispatch(like('r', 60));
    expect(energy(g, 'red')).toBe(0);
    g.dispatch(like('r', 250));
    expect(energy(g, 'red')).toBe(3);
    expect(g.getState().teams.red.likes).toBe(10);
    g.dispatch(like('x', 100));
    expect(energy(g, 'blue')).toBe(1);
    expect(g.getState().viewers.x).toBeUndefined();
  });
});

describe('kick, shield and the queue', () => {
  it('a shield breaks instead of a kick: the attacker’s bar resets and play goes on', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('r', 'red')); g.dispatch(chat('b', 'blue'));
    g.dispatch(gift('b', 'heart_me'));
    const fx = g.dispatch(gift('r', 'lion'));
    expect(fx.some((e) => e.type === 'shieldBlock' && e.attacker === 'red')).toBe(true);
    const s = g.getState();
    expect(s.phase).toBe('play');
    expect(s.teams.red.energy).toBe(0);
    expect(s.teams.blue.shield).toBe(false);
    g.dispatch(gift('r', 'lion'));
    expect(g.getState().phase).toBe('kick');
    expect(balanced(g)).toBe(true);
  });

  it('kick 2.5 s -> winner 5 s (top 3 + wins) -> get ready 2 s -> new round', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('b', 'blue'));
    for (const [u, k] of [['b', 1], ['b2', 1], ['b3', 1]]) for (let i = 0; i < k; i++) g.dispatch(gift(u, 'doughnut'));   // blue 30, red 30 (auto-joined), blue 60
    expect(g.getState().phase).toBe('play');
    g.dispatch(chat('r', 'red'));
    g.dispatch(gift('r', 'lion'));                  // red reaches 100 first
    expect(g.getState().phase).toBe('kick');
    expect(g.tick(2400)).toEqual([]);
    const win = g.tick(100);
    expect(win[0].type).toBe('winner');
    expect(win[0].team).toBe('red');
    expect(win[0].score).toEqual({ red: 1, blue: 0 });
    expect(win[0].top.length).toBeLessThanOrEqual(3);
    expect(g.tick(5000)[0].type).toBe('ready');
    expect(g.tick(2000)[0]).toEqual({ type: 'round', round: 2 });
    expect(g.getState().phase).toBe('play');
  });

  it('top supporters = the 3 biggest givers of the winning team this round', () => {
    const g = createGame(CONFIG);
    for (const u of ['a', 'b', 'c', 'd']) g.dispatch(chat(u, 'red'));
    g.dispatch(gift('a', 'doughnut'));
    g.dispatch(gift('b', 'rose'));
    g.dispatch(gift('c', 'doughnut')); g.dispatch(gift('c', 'doughnut')); g.dispatch(gift('c', 'rose'));
    g.dispatch(gift('d', 'galaxy', { coins: 5 }));
    g.dispatch(gift('a', 'doughnut'));              // a: 60, c: 61, d: 5 -> red passes 100
    const win = g.tick(CONFIG.phases.kick).find((e) => e.type === 'winner');
    expect(win.top.map((x) => x.name)).toEqual(['c', 'a', 'd']);
  });

  it('gifts during kick / winner / ready are queued, and a new round takes up to 90 of the queue', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('r', 'red')); g.dispatch(chat('b', 'blue'));
    g.dispatch(gift('r', 'lion'));
    g.dispatch(gift('b', 'doughnut'));              // during the kick
    g.tick(CONFIG.phases.kick);
    for (let i = 0; i < 3; i++) g.dispatch(gift('b', 'doughnut'));   // during the winner screen
    g.tick(CONFIG.phases.winner);
    g.dispatch(gift('r', 'rose'));                  // during get ready
    expect(queue(g, 'blue')).toBe(120);
    expect(energy(g, 'blue')).toBe(0);
    g.tick(CONFIG.phases.ready);
    expect(energy(g, 'blue')).toBe(90);
    expect(queue(g, 'blue')).toBe(30);
    expect(energy(g, 'red')).toBe(1);
    expect(balanced(g)).toBe(true);
  });

  it('energy above 100 overflows into the queue', () => {
    const g = createGame(CONFIG);
    g.dispatch(chat('r', 'red'));
    for (let i = 0; i < 3; i++) g.dispatch(gift('r', 'doughnut'));   // 90
    g.dispatch(gift('r', 'doughnut'));              // 120: 100 in the bar, 20 queued
    expect(energy(g, 'red')).toBe(100);
    expect(queue(g, 'red')).toBe(20);
    g.tick(CONFIG.phases.kick + CONFIG.phases.winner + CONFIG.phases.ready);
    expect(energy(g, 'red')).toBe(20);
    expect(balanced(g)).toBe(true);
  });

  it('a stress of random events never loses energy and never gets stuck', () => {
    const g = createGame(CONFIG);
    const gifts = ['rose', 'doughnut', 'lion', 'heart_me', 'galaxy'];
    let rnd = 7;
    const r = (k) => { rnd = (rnd * 1103515245 + 12345) % 2147483648; return rnd % k; };
    for (let i = 0; i < 5000; i++) {
      const u = `u${r(60)}`;
      const k = r(10);
      if (k < 2) g.dispatch(chat(u, r(2) ? 'red' : '2'));
      else if (k < 8) g.dispatch(gift(u, gifts[r(gifts.length)], { coins: 1 + r(20), streakable: r(2) === 1, repeatCount: 1 + r(5), repeatEnd: r(3) === 0, groupId: `g${r(4)}` }));
      else if (k < 9) g.dispatch(like(u, r(300)));
      else g.dispatch({ type: 'follow', id: id(), userId: u, name: u });
      g.tick(25);
      expect(balanced(g)).toBe(true);
    }
    const s = g.getState();
    expect(s.round).toBeGreaterThan(5);
    expect(s.teams.red.energy).toBeLessThanOrEqual(100);
    expect(s.teams.blue.energy).toBeLessThanOrEqual(100);
  });
});

describe('follow', () => {
  it('only welcomes', () => {
    const g = createGame(CONFIG);
    const fx = g.dispatch({ type: 'follow', id: id(), userId: 'f', name: 'Fa' });
    expect(fx).toEqual([{ type: 'welcome', userId: 'f', name: 'Fa' }]);
    expect(energy(g, 'red') + energy(g, 'blue')).toBe(0);
  });
});
