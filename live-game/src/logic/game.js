// Kick or Fall: the game rules. Pure JavaScript (no Phaser, no DOM), so the same code can later run on a Node server.
//
//   const game = createGame(CONFIG);
//   game.dispatch({ type: 'gift', ... })  -> effects[]   (things the renderer should show)
//   game.tick(ms)                         -> effects[]   (phase changes: kick -> winner -> ready -> new round)
//   game.getState()                       -> a plain snapshot (the renderer reads it; it never changes scores)
//
// Phases: play -> kick (2.5 s) -> winner (5 s) -> ready (2 s) -> play (next round). Energy that cannot be used right now (gifts during
// kick / winner / ready, energy above 100) goes into the team's queue; a new round takes up to 90 of it. Nothing is ever dropped.
import { CONFIG as DEFAULT_CONFIG, TEAMS } from '../config.js';

const other = (team) => (team === 'red' ? 'blue' : 'red');

export function createGame(config = DEFAULT_CONFIG) {
  const cfg = { ...DEFAULT_CONFIG, ...config };
  const MAX = cfg.maxEnergy;
  const joinWord = {};
  for (const team of TEAMS) for (const w of cfg.joinWords[team]) joinWord[w.toLowerCase()] = team;

  let state;
  const seen = new Set();
  const seenOrder = [];
  const streaks = new Map();      // userId|giftId|groupId -> repeatCount already counted
  let tieTurn = 0;                // alternates the team picked on a tie

  function freshTeam() {
    return { energy: 0, shield: false, queue: 0, likes: 0, wins: 0 };
  }

  function reset() {
    state = {
      phase: 'play', phaseLeft: 0, round: 1, winner: null, lastKick: null,
      teams: { red: freshTeam(), blue: freshTeam() },
      viewers: {},                // userId -> { name, team, nextTeam }
      support: { red: {}, blue: {} },       // this round: userId -> energy given
      nextSupport: { red: {}, blue: {} },   // given between rounds (counts for the next round)
      // bookkeeping: energyIn = spent (used up by a kick / shield / round end) + energy + queue, always
      totals: { events: 0, duplicates: 0, energyIn: { red: 0, blue: 0 }, spent: { red: 0, blue: 0 } },
    };
    seen.clear(); seenOrder.length = 0; streaks.clear(); tieTurn = 0;
  }
  reset();

  function isDuplicate(id) {
    if (id === undefined || id === null) return false;
    if (seen.has(id)) return true;
    seen.add(id);
    seenOrder.push(id);
    while (seenOrder.length > cfg.dedupeKeep) seen.delete(seenOrder.shift());
    return false;
  }

  function weakerTeam() {
    const level = (t) => state.teams[t].energy + state.teams[t].queue;
    const r = level('red'), b = level('blue');
    if (r !== b) return r < b ? 'red' : 'blue';
    tieTurn += 1;
    return tieTurn % 2 ? 'red' : 'blue';
  }

  function viewer(ev) {
    let v = state.viewers[ev.userId];
    if (!v) { v = { name: ev.name || 'Viewer', team: null, nextTeam: null }; state.viewers[ev.userId] = v; }
    if (ev.name) v.name = ev.name;
    return v;
  }

  function credit(team, ev, amount) {
    const book = state.phase === 'play' ? state.support : state.nextSupport;
    const row = book[team][ev.userId] || { name: ev.name || 'Viewer', energy: 0 };
    row.energy += amount;
    if (ev.name) row.name = ev.name;
    book[team][ev.userId] = row;
  }

  // Adds energy to a team; returns effects. Overflow / between rounds -> the team's queue.
  function addEnergy(team, amount, fx) {
    if (amount <= 0) return;
    state.totals.energyIn[team] += amount;
    const tm = state.teams[team];
    if (state.phase !== 'play') { tm.queue += amount; return; }
    const room = MAX - tm.energy;
    const used = Math.min(room, amount);
    tm.energy += used;
    tm.queue += amount - used;
    if (tm.energy >= MAX) reachMax(team, fx);
  }

  function reachMax(team, fx) {
    const foe = state.teams[other(team)];
    if (foe.shield) {
      foe.shield = false;
      state.totals.spent[team] += state.teams[team].energy;
      state.teams[team].energy = 0;
      fx.push({ type: 'shieldBlock', attacker: team, defender: other(team) });
      return;
    }
    state.phase = 'kick';
    state.phaseLeft = cfg.phases.kick;
    state.winner = team;
    state.teams[team].wins += 1;
    state.lastKick = { winner: team, loser: other(team), round: state.round };
    fx.push({ type: 'kick', winner: team, loser: other(team), round: state.round });
  }

  function topSupporters(team) {
    return Object.entries(state.support[team])
      .map(([userId, r]) => ({ userId, name: r.name, energy: r.energy }))
      .sort((a, b) => b.energy - a.energy)
      .slice(0, cfg.topSupporters);
  }

  function startRound(fx) {
    state.round += 1;
    state.phase = 'play';
    state.phaseLeft = 0;
    state.winner = null;
    state.support = state.nextSupport;
    state.nextSupport = { red: {}, blue: {} };
    for (const v of Object.values(state.viewers)) {
      if (v.nextTeam) { v.team = v.nextTeam; v.nextTeam = null; }
    }
    for (const team of TEAMS) {
      const tm = state.teams[team];
      state.totals.spent[team] += tm.energy;   // the last round's bars are used up by it
      const take = Math.min(cfg.newRoundFromQueue, tm.queue);
      tm.energy = take;
      tm.queue -= take;
    }
    fx.push({ type: 'round', round: state.round });
  }

  // ---------- events ----------

  function onChat(ev, fx) {
    const team = joinWord[String(ev.text ?? '').trim().toLowerCase()];
    if (!team) return;
    const v = viewer(ev);
    if (v.team === team) { v.nextTeam = null; return; }
    if (v.team && state.phase === 'play') {     // change only between rounds
      v.nextTeam = team;
      fx.push({ type: 'switchLater', userId: ev.userId, name: v.name, team });
      return;
    }
    v.team = team;
    v.nextTeam = null;
    fx.push({ type: 'join', userId: ev.userId, name: v.name, team, auto: false });
  }

  function teamOf(ev, fx) {
    const v = viewer(ev);
    if (!v.team) {
      v.team = weakerTeam();
      fx.push({ type: 'join', userId: ev.userId, name: v.name, team: v.team, auto: true });
    }
    return v.team;
  }

  function giftCount(ev) {
    const n = Math.max(1, Math.floor(Number(ev.repeatCount) || 1));
    if (!ev.streakable) return n;
    const key = `${ev.userId}|${ev.giftId}|${ev.groupId ?? ''}`;
    const before = streaks.get(key) || 0;
    const add = Math.max(0, n - before);
    if (ev.repeatEnd) streaks.delete(key);
    else streaks.set(key, Math.max(before, n));
    return add;
  }

  function onGift(ev, fx) {
    const count = giftCount(ev);
    if (count <= 0) return;
    const team = teamOf(ev, fx);
    const g = cfg.gifts[ev.giftId] || { effect: 'energy', value: Math.max(1, Number(ev.coins) || 1), name: ev.giftName || 'Gift' };
    const before = state.teams[team].energy + state.teams[team].queue;
    for (let i = 0; i < count; i++) {
      let amount = 0;
      if (g.effect === 'shield') {
        if (!state.teams[team].shield) {
          state.teams[team].shield = true;
          fx.push({ type: 'shield', team, userId: ev.userId, name: viewer(ev).name });
          continue;
        }
        amount = Math.max(1, Number(ev.coins) || 1);     // already shielded (max 1): the gift still counts, as energy
      } else if (g.effect === 'fill') {
        amount = state.phase === 'play' ? Math.max(1, MAX - state.teams[team].energy) : MAX;
      } else {
        amount = g.value;
      }
      credit(team, ev, amount);
      addEnergy(team, amount, fx);
    }
    const added = state.teams[team].energy + state.teams[team].queue - before;
    if (added > 0 || g.effect !== 'shield') {
      fx.push({ type: 'gift', team, userId: ev.userId, name: viewer(ev).name, giftId: ev.giftId, giftName: g.name || ev.giftName,
        count, energy: added, big: g.effect === 'fill' || added >= cfg.bigGiftAt });
    }
  }

  function onLike(ev, fx) {
    const n = Math.max(0, Math.floor(Number(ev.count) || 0));
    if (!n) return;
    const v = state.viewers[ev.userId];
    const team = v?.team || weakerTeam();          // no team: counts for the weaker team, without joining it
    const tm = state.teams[team];
    tm.likes += n;
    const energy = Math.floor(tm.likes / cfg.likesPerEnergy);
    tm.likes -= energy * cfg.likesPerEnergy;
    if (energy) {
      addEnergy(team, energy, fx);
      fx.push({ type: 'likes', team, energy });
    }
  }

  function dispatch(ev) {
    const fx = [];
    if (!ev || typeof ev !== 'object') return fx;
    state.totals.events += 1;
    if (isDuplicate(ev.id)) { state.totals.duplicates += 1; return fx; }
    if (ev.type === 'chat') onChat(ev, fx);
    else if (ev.type === 'gift') onGift(ev, fx);
    else if (ev.type === 'like') onLike(ev, fx);
    else if (ev.type === 'follow') fx.push({ type: 'welcome', userId: ev.userId, name: ev.name || 'Viewer' });
    return fx;
  }

  function tick(ms) {
    const fx = [];
    let left = ms;
    while (left > 0 && state.phase !== 'play') {
      const step = Math.min(left, state.phaseLeft);
      state.phaseLeft -= step;
      left -= step;
      if (state.phaseLeft > 0) break;
      if (state.phase === 'kick') {
        state.phase = 'winner';
        state.phaseLeft = cfg.phases.winner;
        fx.push({ type: 'winner', team: state.winner, top: topSupporters(state.winner),
          score: { red: state.teams.red.wins, blue: state.teams.blue.wins } });
      } else if (state.phase === 'winner') {
        state.phase = 'ready';
        state.phaseLeft = cfg.phases.ready;
        fx.push({ type: 'ready' });
      } else if (state.phase === 'ready') {
        startRound(fx);
      }
    }
    return fx;
  }

  function getState() {
    return JSON.parse(JSON.stringify({ ...state, top: { red: topSupporters('red'), blue: topSupporters('blue') } }));
  }

  return { dispatch, tick, getState, reset: () => { reset(); return [{ type: 'reset' }]; }, config: cfg };
}
