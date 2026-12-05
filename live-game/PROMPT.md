# Task: build the "Kick or Fall" prototype (Recat Live, step 1)

Read `CLAUDE.md` first. Then build a playable prototype of a TikTok LIVE gift game starring two Recat cats, driven only by **test buttons**. No TikTok connection yet.

## Boundaries
- Work on a new feature branch, inside the folder `live-game/` (it already holds this prompt and the art). The only edit allowed outside it is the short note in `CLAUDE.md`.
- Don't change `backend/`, `frontend/`, `admin/` or `website/`. Never touch `.env`, `data/`, `uploads/`, `outputs/`, `venv/`.
- Don't push or merge to `main`, and don't deploy anything.
- Don't download third-party art, music or sounds. Ask me before adding any paid service or API.

## Stack
Vite + plain JavaScript (ES modules) + Phaser 4 (use the latest stable 4.x on npm and pin it; check the Phaser 4 docs, as many online examples are for Phaser 3). Vitest for tests.

## Art (already made)
The folder `live-game/art/` holds:
- `png/cat_{red,blue}_{idle,charge,kick,fall,victory}.png`: 768x768, transparent. Red faces right, blue faces left. The feet are at origin (0.5, 0.912).
- `png/bg_pit.png`: 1080x1920. Cliff tops are at y=1150 and the pit is x=430 to 650.
- `svg/` and `make_art.py`: the sources.

Copy the PNGs into `live-game/public/art/`. Copy `NotoSansMyanmar-Regular.ttf` and `NotoSansMyanmar-Bold.ttf` from `backend/fonts/` into `live-game/public/fonts/`.

If you need new art (icons, shield, effects, another pose), draw it as SVG by extending `make_art.py`, render it, and **look at the PNG** before using it. Keep the same style: white cat, dark purple outline, gold play-button bell.

## Screen
- Canvas 1080x1920, Phaser `Scale.FIT`, centred.
- y 0 to 420: decoration only. TikTok's header and floating window can cover it.
- Title at about y=470, join hint below it, two energy bars at about y=610, event messages at about y=720.
- Cats: feet at y=1150, centres x=220 (red) and x=860 (blue), shown at 440x440.
- Below y=1250: nothing important. Viewers' comments cover it.

## Architecture
- `src/logic/`: pure game rules with **no Phaser and no DOM**, so it can later run on a Node server. API: `createGame(config)` with `dispatch(event)`, `tick(ms)`, `getState()`, and effects returned or emitted for the renderer.
- `src/scene/`: Phaser rendering only. It never changes scores itself.
- `src/adapters/testAdapter.js`: produces events from the test panel. A live adapter will replace it later.
- `src/config.js`: all numbers and the gift table. `src/strings.js`: all on-screen text.

Event shapes:
```js
{ type:'chat',   id, userId, name, text }
{ type:'gift',   id, userId, name, giftId, giftName, coins, streakable, repeatCount, repeatEnd, groupId }
{ type:'like',   id, userId, name, count }
{ type:'follow', id, userId, name }
```

## Rules
- Each team has energy 0 to 100.
- **Join:** a comment that is exactly `red`, `1` or `အနီ` joins red; `blue`, `2` or `အပြာ` joins blue (trimmed, any case). A viewer can change team only between rounds.
- **Gifts** (configurable): Rose = +1 each; Doughnut = +30; Lion = fills the bar; Heart Me = shield for the sender's team; any other gift = its `coins` value, or 1.
- **Gift from a viewer with no team:** put them on the team with less energy (alternate on a tie) and show it. Never drop a gift.
- **Likes:** every 100 likes for a team = +1. Likes from viewers with no team count for the weaker team without joining them.
- **Follow:** welcome message only.
- **Streaks:** for streakable gifts `repeatCount` is a running total. Key by userId + giftId + groupId, add only the increase, and clear the key on `repeatEnd`.
- **Duplicates:** ignore an event `id` already seen (keep the last 5000).
- **Kick:** the first team to reach 100 kicks. If the other team has a shield (max 1), the shield breaks, the attacker's bar resets, and play continues. Otherwise: kick (2.5 s), winner screen (5 s), get ready (2 s), new round.
- **Nothing is lost:** gifts during the kick, winner and get-ready phases, plus energy above 100, go into a per-team queue. A new round takes up to 90 from the queue; the rest waits for the next round.
- Winner screen: winning team, top 3 supporters of that round, and a running score of round wins.

## Look and feel
- Idle: gentle breathing tween. At 70+ energy: `charge` pose with shake and particles.
- Kick: the winner leaps across the pit in the `kick` pose, impact flash, camera shake; the loser switches to `fall`, spins and shrinks into the pit; the winner returns and shows `victory`.
- Bars animate smoothly. Big gifts get a bigger effect than a Rose.
- Sounds: generate placeholders with WebAudio (charge, hit, falling whistle, cheer). Unlock audio on first tap, and add a mute button.
- Burmese text: load the fonts before creating any text, and give text objects top and bottom padding so marks aren't clipped.
- Ask for a screen wake lock when the browser supports it.

Strings (Burmese, with an English switch):
| key | Burmese | English |
|---|---|---|
| title | ကန်မလား ကျမလား | Kick or Fall |
| joinHint | Comment မှာ အနီ သို့ အပြာ ရေးပြီး ဝင်ပါ | Comment red or blue to join |
| roseHint | Rose = အား +1 | Rose = +1 energy |
| red / blue | အနီအသင်း / အပြာအသင်း | Red team / Blue team |
| wins | {team} အနိုင်ရ! | {team} wins! |
| top | အားပေးအများဆုံး | Top supporters |
| welcome | {name} ကြိုဆိုပါတယ် | Welcome {name} |
| shield | ဒိုင်းကာ! | Shield! |
| ready | အသင့်ပြင်! | Get ready! |

## Test panel (HTML, outside the canvas)
- Viewer name field; Join red; Join blue; Rose x1, x10, x50 (as a real streak); Doughnut; Lion; Heart Me; Like x100; Follow.
- "Gift with no team", "Duplicate last event", "Auto demo" (random viewers), "Stress: 200 events in 5 s", Reset.
- Beside the canvas on desktop, collapsible on a phone. Key `H` or `?clean=1` hides it.

## Done when
1. `npm run dev -- --host` runs, and the game opens on a phone on the same Wi-Fi.
2. Unit tests pass for: joining, streak counting, duplicates, gift with no team, likes, shield, queue during a kick, overflow.
3. `npm run build` succeeds.
4. A full round plays from test buttons, and the stress test doesn't freeze or lose energy.
5. You checked screenshots of idle, charge, kick and winner states (use Playwright if available) and fixed overlaps.
6. `live-game/README.md` explains how to run it, and `CLAUDE.md` gets a short note.

## Not now
TikTok or Euler connection, accounts, payment, backend changes, app packaging.

When finished, tell me what works, what you couldn't check, and the exact command to run it.
