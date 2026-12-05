// All game numbers and the gift table. The rules (logic/) and the renderer (scene/) read them from here.
export const CONFIG = {
  maxEnergy: 100,
  chargeAt: 70,               // the cat switches to the charge pose at this energy
  newRoundFromQueue: 90,      // a new round starts with up to this much of the team's queued energy
  likesPerEnergy: 100,        // every 100 likes for a team = +1 energy
  phases: { kick: 2500, winner: 5000, ready: 2000 },   // ms
  dedupeKeep: 5000,           // event ids remembered to ignore duplicates
  topSupporters: 3,
  joinWords: {
    red: ['red', '1', 'အနီ'],
    blue: ['blue', '2', 'အပြာ'],
  },
  // gift table: id -> effect. 'energy' = value per gift, 'fill' = fills the bar, 'shield' = shield for the sender's team.
  // A gift not listed gives its TikTok coin value (or 1).
  gifts: {
    rose: { effect: 'energy', value: 1, name: 'Rose' },
    doughnut: { effect: 'energy', value: 30, name: 'Doughnut' },
    lion: { effect: 'fill', name: 'Lion' },
    heart_me: { effect: 'shield', name: 'Heart Me' },
  },
  bigGiftAt: 20,              // energy from one gift event at or above this = big effect
};

export const TEAMS = ['red', 'blue'];

// Screen layout (1080 x 1920 canvas). y 0-420 = decoration only (TikTok header / floating window may cover it);
// below y 1250 = nothing important (viewers' comments cover it).
export const LAYOUT = {
  width: 1080,
  height: 1920,
  titleY: 462,
  hintY: 534,
  barY: 612,
  barH: 56,
  bars: { red: { x: 40, w: 440 }, blue: { x: 600, w: 440 } },   // wins score sits in the gap
  infoY: 686,                  // Rose hint + queued energy under the bars
  messageY: 730,               // event messages (2 lines, the second at +40)
  groundY: 1150,               // cliff tops: the cats' feet
  cats: { red: 220, blue: 860 },
  catSize: 440,
  catOriginY: 0.912,
  pit: { x: 540, bottomY: 1720 },
  overlay: { y: 452, h: 318 },  // winner card, between the title and the cats' heads
};
