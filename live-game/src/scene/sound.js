// Placeholder sounds made with WebAudio (no sound files): charge, hit, falling whistle, cheer, plus small gift / shield blips.
// Browsers start audio only after a user gesture: unlock() is called on the first tap / click / key.
export function createSound() {
  let ctx = null;
  let master = null;
  let muted = false;
  let lastCharge = 0;

  function unlock() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      ctx = new AC();
      master = ctx.createGain();
      master.gain.value = muted ? 0 : 0.55;
      master.connect(ctx.destination);
    }
    if (ctx.state === 'suspended') ctx.resume();
  }

  const ready = () => ctx && ctx.state === 'running' && !muted;

  function tone({ type = 'sine', from, to = from, dur = 0.2, vol = 0.3, at = 0, attack = 0.01 }) {
    const t = ctx.currentTime + at;
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = type;
    o.frequency.setValueAtTime(from, t);
    if (to !== from) o.frequency.exponentialRampToValueAtTime(Math.max(20, to), t + dur);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(vol, t + attack);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g).connect(master);
    o.start(t);
    o.stop(t + dur + 0.05);
  }

  function noise({ dur = 0.3, vol = 0.4, at = 0, freq = 1200, q = 0.8 }) {
    const t = ctx.currentTime + at;
    const buf = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * dur), ctx.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
    const src = ctx.createBufferSource();
    src.buffer = buf;
    const f = ctx.createBiquadFilter();
    f.type = 'bandpass';
    f.frequency.value = freq;
    f.Q.value = q;
    const g = ctx.createGain();
    g.gain.setValueAtTime(vol, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    src.connect(f).connect(g).connect(master);
    src.start(t);
  }

  const play = {
    gift(big) {
      if (!ready()) return;
      if (big) { tone({ type: 'triangle', from: 523, to: 1046, dur: 0.25, vol: 0.25 }); tone({ type: 'triangle', from: 784, dur: 0.3, vol: 0.18, at: 0.08 }); }
      else tone({ type: 'sine', from: 880 + Math.random() * 200, dur: 0.08, vol: 0.08 });
    },
    charge() {   // rising buzz, at most every 1.5 s
      if (!ready() || ctx.currentTime - lastCharge < 1.5) return;
      lastCharge = ctx.currentTime;
      tone({ type: 'sawtooth', from: 110, to: 440, dur: 0.6, vol: 0.12, attack: 0.05 });
    },
    hit() {
      if (!ready()) return;
      noise({ dur: 0.35, vol: 0.7, freq: 400, q: 0.6 });
      tone({ type: 'square', from: 180, to: 50, dur: 0.3, vol: 0.3 });
    },
    whistle() {   // falling whistle
      if (!ready()) return;
      tone({ type: 'sine', from: 1800, to: 300, dur: 1.2, vol: 0.18, attack: 0.03 });
    },
    cheer() {
      if (!ready()) return;
      noise({ dur: 1.4, vol: 0.35, freq: 1800, q: 0.4 });
      [523, 659, 784, 1046].forEach((f, i) => tone({ type: 'triangle', from: f, dur: 0.35, vol: 0.2, at: 0.1 + i * 0.12 }));
    },
    shield() {
      if (!ready()) return;
      tone({ type: 'sine', from: 660, to: 990, dur: 0.35, vol: 0.2 });
    },
    shieldBreak() {
      if (!ready()) return;
      noise({ dur: 0.4, vol: 0.5, freq: 3000, q: 1.5 });
      tone({ type: 'triangle', from: 990, to: 220, dur: 0.4, vol: 0.2 });
    },
    ready() {
      if (!ready()) return;
      tone({ type: 'square', from: 440, dur: 0.12, vol: 0.12 });
      tone({ type: 'square', from: 880, dur: 0.2, vol: 0.12, at: 0.25 });
    },
  };

  function setMuted(m) {
    muted = m;
    if (master) master.gain.value = m ? 0 : 0.55;
  }

  return { unlock, play, setMuted, get muted() { return muted; } };
}
