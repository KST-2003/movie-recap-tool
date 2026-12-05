// Starts Kick or Fall: fonts first (Burmese text must not be drawn with a fallback font), then the rules, the Phaser scene and the
// test panel. ?clean=1 hides the panel (for capture), ?lang=en starts in English, key H toggles the panel.
import Phaser from 'phaser';
import { CONFIG, LAYOUT } from './config.js';
import { createGame } from './logic/game.js';
import { GameScene } from './scene/GameScene.js';
import { createSound } from './scene/sound.js';
import { createTestAdapter } from './adapters/testAdapter.js';

const params = new URLSearchParams(location.search);
let lang = params.get('lang') === 'en' ? 'en' : 'my';
if (params.get('clean') === '1') document.body.classList.add('clean');

async function loadFonts() {
  try {
    await Promise.all([document.fonts.load('400 40px "Noto Sans Myanmar"', 'မင်္ဂလာ'), document.fonts.load('700 40px "Noto Sans Myanmar"', 'မင်္ဂလာ')]);
  } catch { /* drawn with the fallback font: still playable */ }
}

let wakeLock = null;
async function keepAwake() {
  try {
    if ('wakeLock' in navigator && document.visibilityState === 'visible' && !wakeLock) {
      wakeLock = await navigator.wakeLock.request('screen');
      wakeLock.addEventListener('release', () => { wakeLock = null; });
    }
  } catch { /* not allowed here (e.g. no HTTPS on a phone): fine */ }
}

async function start() {
  await loadFonts();
  const game = createGame(CONFIG);
  const sound = createSound();
  const scene = new GameScene({ game, sound, lang });
  const phaser = new Phaser.Game({
    type: Phaser.AUTO,
    parent: 'game',
    backgroundColor: '#0e0520',
    scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH, width: LAYOUT.width, height: LAYOUT.height },
    scene: [scene],
  });

  const log = document.getElementById('log');
  const lines = [];
  const note = (text) => { lines.unshift(text); lines.length = Math.min(lines.length, 14); log.textContent = lines.join('\n'); };

  let counted = 0;
  const emit = (ev) => {
    counted += 1;
    const fx = game.dispatch(ev);
    if (scene.sys?.isActive()) scene.handle(fx);
    const d = ev.type === 'gift' ? `${ev.giftName} ×${ev.repeatCount}${ev.streakable ? (ev.repeatEnd ? ' end' : ' …') : ''}`
      : ev.type === 'chat' ? `"${ev.text}"` : ev.type === 'like' ? `${ev.count} likes` : 'follow';
    note(`${ev.name}: ${d}${fx.length ? '' : ' (no effect)'}`);
  };

  const autoBtn = document.getElementById('auto-btn');
  const adapter = createTestAdapter({
    emit,
    onAction: (name, value) => {
      if (name === 'auto') { autoBtn.textContent = `Auto demo: ${value ? 'on' : 'off'}`; autoBtn.classList.toggle('on', value); }
      if (name === 'stress-done') {
        const s = game.getState();
        note(`stress done in ${value} ms · events ${s.totals.events}, duplicates ${s.totals.duplicates}, ` +
          `energy in R${s.totals.energyIn.red}/B${s.totals.energyIn.blue}, kept R${s.totals.spent.red + s.teams.red.energy + s.teams.red.queue}` +
          `/B${s.totals.spent.blue + s.teams.blue.energy + s.teams.blue.queue}`);
      }
    },
  });

  const viewer = document.getElementById('viewer');
  const muteBtn = document.getElementById('mute-btn');
  const langBtn = document.getElementById('lang-btn');
  langBtn.textContent = lang === 'my' ? 'English' : 'မြန်မာ';
  document.getElementById('panel').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === 'reset') { adapter.stop(); scene.handle(game.reset()); note('reset'); return; }
    if (act === 'mute') { sound.setMuted(!sound.muted); muteBtn.textContent = sound.muted ? 'Sound on' : 'Mute'; return; }
    if (act === 'lang') { lang = lang === 'my' ? 'en' : 'my'; scene.setLang(lang); langBtn.textContent = lang === 'my' ? 'English' : 'မြန်မာ'; return; }
    adapter.run(act, viewer.value.trim() || 'Viewer');
  });
  document.getElementById('panel-toggle').addEventListener('click', () => document.getElementById('panel').classList.toggle('collapsed'));
  if (window.matchMedia('(max-width: 760px)').matches) document.getElementById('panel').classList.add('collapsed');

  // audio + wake lock need a user gesture
  const firstGesture = () => { sound.unlock(); keepAwake(); };
  for (const ev of ['pointerdown', 'keydown', 'touchstart']) window.addEventListener(ev, firstGesture, { passive: true });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') keepAwake(); });
  window.addEventListener('keydown', (e) => {
    if (e.target instanceof HTMLInputElement) return;
    if (e.key === 'h' || e.key === 'H') { document.body.classList.toggle('clean'); setTimeout(() => phaser.scale.refresh(), 50); }
  });
  keepAwake();

  window.__kof = { game, scene, adapter, phaser, emit, get count() { return counted; } };   // for tests / screenshots
}

start();
