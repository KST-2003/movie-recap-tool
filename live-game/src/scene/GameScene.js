// Phaser rendering only. It reads the game state and shows the effects the rules return; it never changes scores itself.
import Phaser from 'phaser';
import { CONFIG, LAYOUT as L, TEAMS } from '../config.js';
import { t } from '../strings.js';

const FONT = '"Noto Sans Myanmar", system-ui, sans-serif';
const COLORS = { red: 0xff4d6d, blue: 0x38a3ff, redDark: 0xc92a4b, blueDark: 0x1d6fd1, ink: 0x2a0f4a, gold: 0xffcf33 };
const CSS = { red: '#ff4d6d', blue: '#38a3ff', ink: '#2a0f4a', gold: '#ffcf33', white: '#ffffff' };
const POSES = ['idle', 'charge', 'kick', 'fall', 'victory'];
const GIFT_ICON = { rose: 'fx_rose', doughnut: 'fx_doughnut', lion: 'fx_crown', heart_me: 'fx_heart' };
const other = (team) => (team === 'red' ? 'blue' : 'red');

// Burmese marks sit above and below the line: every text gets top / bottom padding so nothing is clipped.
function style(size, color = CSS.white, extra = {}) {
  return { fontFamily: FONT, fontSize: `${size}px`, color, stroke: CSS.ink, strokeThickness: Math.max(4, Math.round(size / 7)),
    padding: { top: Math.round(size * 0.35), bottom: Math.round(size * 0.35), left: 6, right: 6 }, align: 'center', ...extra };
}

export class GameScene extends Phaser.Scene {
  constructor({ game, sound, lang = 'my' }) {
    super('game');
    this.logic = game;
    this.snd = sound;
    this.lang = lang;
  }

  preload() {
    this.load.image('bg', 'art/bg_pit.png');
    for (const team of TEAMS) for (const pose of POSES) this.load.image(`cat_${team}_${pose}`, `art/cat_${team}_${pose}.png`);
    for (const fx of ['fx_shield', 'fx_spark', 'fx_heart', 'fx_impact', 'fx_rose', 'fx_doughnut', 'fx_crown']) this.load.image(fx, `art/${fx}.png`);
  }

  create() {
    this.add.image(L.width / 2, L.height / 2, 'bg');
    this.shown = { red: 0, blue: 0 };          // bar values on screen (move smoothly toward the real ones)
    this.busy = false;                         // a kick animation owns the cats
    this.lines = [];
    this.giftRuns = {};                         // userId|giftId -> energy shown in the current message line

    this.title = this.add.text(L.width / 2, L.titleY, '', style(76, CSS.gold, { fontStyle: 'bold', strokeThickness: 12 })).setOrigin(0.5);
    this.hint = this.add.text(L.width / 2, L.hintY, '', style(34)).setOrigin(0.5);
    this.tweens.add({ targets: this.title, scale: 1.04, duration: 1200, yoyo: true, repeat: -1, ease: 'Sine.inOut' });

    this.bars = {};
    for (const team of TEAMS) {
      const b = L.bars[team];
      const g = this.add.graphics();
      const label = this.add.text(team === 'red' ? b.x + 22 : b.x + b.w - 22, L.barY + L.barH / 2, '', style(30, CSS.white, { fontStyle: 'bold' }))
        .setOrigin(team === 'red' ? 0 : 1, 0.5);
      const queue = this.add.text(team === 'red' ? b.x + 8 : b.x + b.w - 8, L.infoY, '', style(24, CSS.gold)).setOrigin(team === 'red' ? 0 : 1, 0.5);
      this.bars[team] = { g, label, queue };
    }
    this.score = this.add.text(L.width / 2, L.barY + L.barH / 2, '', style(34, CSS.gold, { fontStyle: 'bold' })).setOrigin(0.5);
    this.roseHint = this.add.text(L.width / 2, L.infoY, '', style(24, '#e9defa')).setOrigin(0.5);

    this.cats = {};
    for (const team of TEAMS) {
      const s = this.add.image(L.cats[team], L.groundY, `cat_${team}_idle`).setOrigin(0.5, L.catOriginY);
      s.setDisplaySize(L.catSize, L.catSize);
      const base = s.scaleX;
      const shield = this.add.image(L.cats[team], L.groundY - L.catSize * 0.4, 'fx_shield').setDisplaySize(L.catSize * 1.02, L.catSize * 1.02).setAlpha(0);
      const aura = this.add.particles(0, 0, 'fx_spark', {
        x: { min: -150, max: 150 }, y: { min: -40, max: 0 }, speedY: { min: -380, max: -160 }, speedX: { min: -60, max: 60 },
        lifespan: 700, scale: { start: 0.55, end: 0 }, alpha: { start: 1, end: 0 }, frequency: 45, quantity: 1,
        tint: team === 'red' ? [0xff4d6d, 0xffe45c] : [0x38a3ff, 0xffe45c], blendMode: 'ADD', emitting: false,
      });
      aura.setPosition(L.cats[team], L.groundY);
      this.cats[team] = { s, base, pose: 'idle', shield, aura, home: L.cats[team], breath: null, shieldOn: false };
      this.breathe(team);
    }

    this.burst = this.add.particles(0, 0, 'fx_spark', {
      speed: { min: 180, max: 620 }, angle: { min: 0, max: 360 }, lifespan: { min: 500, max: 1000 }, gravityY: 500,
      scale: { start: 0.8, end: 0 }, rotate: { start: 0, end: 360 }, tint: [0xffe45c, 0xffffff, 0xff8da3, 0x7cc8ff], emitting: false,
    });
    this.hearts = this.add.particles(0, 0, 'fx_heart', {
      speedY: { min: -420, max: -220 }, speedX: { min: -120, max: 120 }, lifespan: 1100, scale: { start: 0.45, end: 0.15 },
      alpha: { start: 1, end: 0 }, emitting: false,
    });

    this.impact = this.add.image(L.width / 2, L.groundY - 200, 'fx_impact').setAlpha(0).setDepth(5);
    this.overlay = this.makeOverlay();
    this.readyText = this.add.text(L.width / 2, L.titleY + 30, '', style(96, CSS.gold, { fontStyle: 'bold', strokeThickness: 14 }))
      .setOrigin(0.5).setAlpha(0).setDepth(6);

    this.setLang(this.lang);
    this.events.emit('ready-to-play');
  }

  makeOverlay() {
    const c = this.add.container(0, 0).setDepth(7).setAlpha(0);
    const panel = this.add.graphics();
    const head = this.add.text(L.width / 2, L.overlay.y + 62, '', style(70, CSS.gold, { fontStyle: 'bold', strokeThickness: 12 })).setOrigin(0.5);
    const top = this.add.text(L.width / 2, L.overlay.y + 134, '', style(30, '#e9defa')).setOrigin(0.5);
    const rows = [0, 1, 2].map((i) => this.add.text(L.width / 2, L.overlay.y + 184 + i * 40, '', style(32)).setOrigin(0.5));
    const crown = this.add.image(L.width / 2 - 330, L.overlay.y + 62, 'fx_crown').setScale(0.8);
    const crown2 = this.add.image(L.width / 2 + 330, L.overlay.y + 62, 'fx_crown').setScale(0.8);
    c.add([panel, crown, crown2, head, top, ...rows]);
    return { c, panel, head, top, rows };
  }

  setLang(lang) {
    this.lang = lang;
    this.title.setText(t(lang, 'title'));
    this.hint.setText(t(lang, 'joinHint'));
    this.roseHint.setText(t(lang, 'roseHint'));
    this.redraw(true);
  }

  // ---------- poses ----------

  setPose(team, pose) {
    const c = this.cats[team];
    if (c.pose === pose) return;
    c.pose = pose;
    c.s.setTexture(`cat_${team}_${pose}`);
  }

  breathe(team) {
    const c = this.cats[team];
    if (c.breath) c.breath.stop();
    c.s.setScale(c.base).setAngle(0).setAlpha(1);
    c.breath = this.tweens.add({ targets: c.s, scaleY: c.base * 1.03, scaleX: c.base * 0.99, duration: 1100, yoyo: true, repeat: -1, ease: 'Sine.inOut' });
  }

  stopBreath(team) {
    const c = this.cats[team];
    if (c.breath) { c.breath.stop(); c.breath = null; }
    c.s.setScale(c.base);
  }

  // ---------- messages ----------

  message(text, color = CSS.white, key = null) {
    const now = this.time.now;
    let line = key && this.lines.find((l) => l.key === key && l.obj.active);
    if (line) {
      line.obj.setText(text);
      line.until = now + 2600;
      line.obj.setAlpha(1);
      return;
    }
    const obj = this.add.text(L.width / 2, L.messageY, text, style(32, color)).setOrigin(0.5).setDepth(4);
    line = { key, obj, until: now + 2600 };
    this.lines.unshift(line);
    while (this.lines.length > 2) this.lines.pop().obj.destroy();
    this.lines.forEach((l, i) => this.tweens.add({ targets: l.obj, y: L.messageY + i * 40, duration: 150 }));
  }

  floatUp(team, text, big) {
    const b = L.bars[team];
    const x = team === 'red' ? b.x + b.w - 70 : b.x + 70;
    const txt = this.add.text(x, L.barY + 4, text, style(big ? 60 : 36, CSS.gold, { fontStyle: 'bold' })).setOrigin(0.5).setDepth(6);
    this.tweens.add({ targets: txt, y: L.barY - (big ? 90 : 50), alpha: { from: 1, to: 0 }, scale: { from: big ? 1.6 : 1, to: 1 },
      duration: big ? 1300 : 800, ease: 'Cubic.out', onComplete: () => txt.destroy() });
  }

  // ---------- effects from the rules ----------

  handle(effects) {
    for (const e of effects) {
      const f = this[`on_${e.type}`];
      if (f) f.call(this, e);
    }
  }

  on_join(e) {
    const team = t(this.lang, e.team);
    this.message(t(this.lang, e.auto ? 'autoJoined' : 'joined', { name: e.name, team }), CSS[e.team]);
  }

  on_switchLater(e) {
    this.message(t(this.lang, 'switchLater', { name: e.name, team: t(this.lang, e.team) }), CSS[e.team]);
  }

  on_welcome(e) {
    this.message(t(this.lang, 'welcome', { name: e.name }), '#ffd1dc');
    this.hearts.explode(6, L.width / 2, 820);
  }

  on_gift(e) {
    if (e.energy <= 0) return;
    this.floatUp(e.team, `+${e.energy}`, e.big);
    const key = `${e.userId}|${e.giftId}`;
    const run = this.giftRuns[key] && this.time.now < this.giftRuns[key].until ? this.giftRuns[key] : { n: 0 };
    run.n += e.energy; run.until = this.time.now + 2600;
    this.giftRuns[key] = run;
    this.message(t(this.lang, 'gift', { name: e.name, gift: e.giftName, n: run.n }), CSS[e.team], key);
    const c = this.cats[e.team];
    const icon = GIFT_ICON[e.giftId] || 'fx_spark';
    const y0 = L.groundY - L.catSize * 0.55;
    if (e.big) {
      this.snd.play.gift(true);
      this.burst.explode(e.giftId === 'lion' ? 70 : 34, c.home, y0);
      this.cameras.main.shake(220, e.giftId === 'lion' ? 0.012 : 0.005);
      const img = this.add.image(c.home, y0, icon).setScale(0).setDepth(6);
      this.tweens.add({ targets: img, scale: e.giftId === 'lion' ? 2.6 : 1.8, duration: 380, ease: 'Back.out',
        onComplete: () => this.tweens.add({ targets: img, y: L.barY + 30, x: team2barX(e.team), scale: 0.5, alpha: 0, duration: 600,
          ease: 'Cubic.in', onComplete: () => img.destroy() }) });
      if (e.giftId === 'lion') this.cameras.main.flash(180, 255, 220, 120);
    } else {
      this.snd.play.gift(false);
      const img = this.add.image(c.home + Phaser.Math.Between(-80, 80), y0 + 80, icon).setScale(0.55).setDepth(6);
      this.tweens.add({ targets: img, y: y0 - 160, alpha: 0, duration: 700, ease: 'Cubic.out', onComplete: () => img.destroy() });
    }
  }

  on_likes(e) {
    this.hearts.explode(Math.min(8, 2 + e.energy), this.cats[e.team].home, L.groundY - 300);
    this.floatUp(e.team, `+${e.energy}`, false);
  }

  on_shield(e) {
    this.snd.play.shield();
    this.message(`${t(this.lang, 'shield')} ${t(this.lang, e.team)}${e.name ? ` · ${e.name}` : ''}`, '#9fe6ff');
    const c = this.cats[e.team];
    const full = (L.catSize * 1.02) / 512;
    c.shieldOn = true;
    this.tweens.killTweensOf(c.shield);
    c.shield.setAlpha(0).setScale(full * 0.3);
    this.tweens.add({ targets: c.shield, alpha: 0.95, scale: full, duration: 420, ease: 'Back.out' });
    this.hearts.explode(10, c.home, L.groundY - 300);
  }

  on_shieldBlock(e) {
    const a = this.cats[e.attacker];
    const d = this.cats[e.defender];
    this.message(t(this.lang, 'shieldBlock', { team: t(this.lang, e.defender) }), '#9fe6ff');
    this.stopBreath(e.attacker);
    this.setPose(e.attacker, 'kick');
    const dir = e.attacker === 'red' ? 1 : -1;
    this.tweens.add({ targets: a.s, x: a.home + dir * 190, duration: 220, ease: 'Cubic.out', yoyo: true, hold: 120,
      onYoyo: () => {
        this.snd.play.shieldBreak();
        this.cameras.main.shake(250, 0.01);
        this.burst.explode(40, d.home, L.groundY - 200);
        d.shieldOn = false;
        this.tweens.add({ targets: d.shield, scale: d.shield.scaleX * 1.35, alpha: 0, duration: 300 });
      },
      onComplete: () => { if (!this.busy) { this.setPose(e.attacker, 'idle'); this.breathe(e.attacker); } } });
  }

  on_kick(e) {
    this.busy = true;
    const W = this.cats[e.winner];
    const Lc = this.cats[e.loser];
    const dir = e.winner === 'red' ? 1 : -1;
    for (const team of TEAMS) { this.stopBreath(team); this.cats[team].aura.stop(); this.cats[team].s.x = this.cats[team].home; }
    this.setPose(e.winner, 'kick');
    this.snd.play.charge();
    const leap = (from, to, dur, delay, after) => {
      const p = { v: 0 };
      this.tweens.add({ targets: p, v: 1, duration: dur, delay, ease: 'Sine.inOut',
        onUpdate: () => { W.s.x = from + (to - from) * p.v; W.s.y = L.groundY - Math.sin(Math.PI * p.v) * 260; },
        onComplete: after });
    };
    leap(W.home, Lc.home - dir * 210, 520, 0, () => {
      this.snd.play.hit();
      this.cameras.main.flash(140, 255, 255, 255);
      this.cameras.main.shake(320, 0.018);
      this.impact.setPosition(Lc.home - dir * 40, L.groundY - 230).setAlpha(1).setScale(0.2).setAngle(Phaser.Math.Between(0, 40));
      this.tweens.add({ targets: this.impact, scale: 1.1, alpha: 0, duration: 420, ease: 'Cubic.out' });
      this.burst.explode(45, Lc.home, L.groundY - 220);
      this.setPose(e.loser, 'fall');
      this.snd.play.whistle();
      this.tweens.add({ targets: Lc.s, x: L.pit.x, y: L.pit.bottomY, angle: dir * 720, scale: Lc.base * 0.22, duration: 1250, ease: 'Quad.in' });
      this.tweens.add({ targets: Lc.s, alpha: 0, duration: 400, delay: 950 });
      this.tweens.add({ targets: Lc.shield, alpha: 0, duration: 200 });
      leap(Lc.home - dir * 210, W.home, 560, 380, () => {
        this.setPose(e.winner, 'victory');
        this.snd.play.cheer();
        this.tweens.add({ targets: W.s, y: L.groundY - 40, duration: 200, yoyo: true, repeat: 2, ease: 'Quad.out' });
      });
    });
  }

  on_winner(e) {
    const o = this.overlay;
    const color = CSS[e.team];
    o.panel.clear();
    o.panel.fillStyle(0x12052a, 0.9).fillRoundedRect(40, L.overlay.y, L.width - 80, L.overlay.h, 36);
    o.panel.lineStyle(8, COLORS[e.team], 1).strokeRoundedRect(40, L.overlay.y, L.width - 80, L.overlay.h, 36);
    o.head.setText(t(this.lang, 'wins', { team: t(this.lang, e.team) })).setColor(color);
    o.top.setText(`${t(this.lang, 'top')} · ${t(this.lang, 'score', { red: e.score.red, blue: e.score.blue })}`);
    const medals = ['🥇', '🥈', '🥉'];
    o.rows.forEach((r, i) => r.setText(e.top[i] ? `${medals[i]} ${e.top[i].name}  +${e.top[i].energy}` : ''));
    this.title.setAlpha(0); this.hint.setAlpha(0);
    o.c.setAlpha(0).setScale(0.9);
    this.tweens.add({ targets: o.c, alpha: 1, duration: 300 });
    this.burst.explode(60, L.width / 2, L.overlay.y + 60);
    this.time.delayedCall(700, () => this.burst.explode(40, this.cats[e.team].home, L.groundY - 300));
  }

  on_ready() {
    this.tweens.add({ targets: this.overlay.c, alpha: 0, duration: 250 });
    this.title.setAlpha(0); this.hint.setAlpha(0);
    this.snd.play.ready();
    this.readyText.setText(t(this.lang, 'ready')).setAlpha(1).setScale(0.4);
    this.tweens.add({ targets: this.readyText, scale: 1, duration: 450, ease: 'Back.out' });
    for (const team of TEAMS) {
      const c = this.cats[team];
      this.tweens.killTweensOf(c.s);
      this.setPose(team, 'idle');
      if (c.s.alpha < 1 || c.s.y !== L.groundY) {   // the cat that fell comes back from above
        c.s.setPosition(c.home, L.groundY - 520).setAngle(0).setScale(c.base).setAlpha(0);
        this.tweens.add({ targets: c.s, y: L.groundY, alpha: 1, duration: 650, ease: 'Bounce.out' });
      } else {
        c.s.setPosition(c.home, L.groundY).setAngle(0).setScale(c.base);
      }
    }
  }

  on_round() {
    this.busy = false;
    this.tweens.add({ targets: this.readyText, alpha: 0, scale: 1.4, duration: 300 });
    this.title.setAlpha(1); this.hint.setAlpha(1);
    for (const team of TEAMS) {
      const c = this.cats[team];
      c.s.setPosition(c.home, L.groundY).setAngle(0).setAlpha(1);
      this.setPose(team, 'idle');
      this.breathe(team);
    }
  }

  on_reset() {
    this.tweens.killAll();
    this.tweens.add({ targets: this.title, scale: 1.04, duration: 1200, yoyo: true, repeat: -1, ease: 'Sine.inOut' });
    this.overlay.c.setAlpha(0);
    this.readyText.setAlpha(0);
    this.title.setAlpha(1); this.hint.setAlpha(1);
    for (const l of this.lines) l.obj.destroy();
    this.lines = [];
    this.shown = { red: 0, blue: 0 };
    this.on_round();
  }

  // ---------- every frame ----------

  update(time, delta) {
    this.handle(this.logic.tick(Math.min(delta, 250)));
    const s = this.logic.getState();
    this.state = s;
    for (const team of TEAMS) {
      const target = s.teams[team].energy;
      const cur = this.shown[team];
      this.shown[team] = Math.abs(target - cur) < 0.3 ? target : cur + (target - cur) * Math.min(1, delta / 140);
      const c = this.cats[team];
      if (!this.busy && s.phase === 'play') {
        const charging = s.teams[team].energy >= CONFIG.chargeAt;
        if (charging && c.pose !== 'charge') { this.setPose(team, 'charge'); c.aura.start(); this.snd.play.charge(); }
        if (!charging && c.pose === 'charge') { this.setPose(team, 'idle'); c.aura.stop(); c.s.x = c.home; }
        if (charging) c.s.x = c.home + Phaser.Math.FloatBetween(-4, 4) * (s.teams[team].energy / 100);
      }
      const want = s.teams[team].shield;
      if (want && !c.shieldOn && !this.busy) this.on_shield({ team, name: '' });
      if (!want && c.shieldOn && !this.busy) { c.shieldOn = false; this.tweens.add({ targets: c.shield, alpha: 0, duration: 250 }); }
      if (c.shieldOn) c.shield.y = c.s.y - L.catSize * 0.4 + Math.sin(time / 400) * 4;
    }
    for (const l of this.lines) if (l.obj.active && time > l.until) l.obj.setAlpha(Math.max(0, 1 - (time - l.until) / 400));
    this.redraw(false);
  }

  redraw() {
    if (!this.bars) return;
    const s = this.state || this.logic.getState();
    for (const team of TEAMS) {
      const b = L.bars[team];
      const { g, label, queue } = this.bars[team];
      const v = this.shown[team];
      const frac = Math.max(0, Math.min(1, v / CONFIG.maxEnergy));
      g.clear();
      g.fillStyle(0x12052a, 0.85).fillRoundedRect(b.x, L.barY, b.w, L.barH, L.barH / 2);
      if (frac > 0.01) {
        const w = Math.max(L.barH, b.w * frac);
        const x = team === 'red' ? b.x : b.x + b.w - w;
        g.fillStyle(COLORS[team], 1).fillRoundedRect(x, L.barY, w, L.barH, L.barH / 2);
        g.fillStyle(0xffffff, 0.28).fillRoundedRect(x + 10, L.barY + 7, w - 20, 12, 6);
      }
      g.lineStyle(6, frac >= CONFIG.chargeAt / 100 ? COLORS.gold : COLORS.ink, 1).strokeRoundedRect(b.x, L.barY, b.w, L.barH, L.barH / 2);
      label.setText(`${t(this.lang, team)}  ${Math.round(v)}`);
      const q = s.teams[team].queue;
      queue.setText(q > 0 ? `+${q} ➜` : '');
    }
    this.score.setText(`${s.teams.red.wins}-${s.teams.blue.wins}`);
  }
}

function team2barX(team) {
  const b = L.bars[team];
  return team === 'red' ? b.x + b.w - 60 : b.x + 60;
}
