# Kick or Fall (Recat Live, step 1)

A TikTok LIVE gift game prototype: two Recat cats on cliffs. Viewers join red or blue, gifts fill their team's energy bar, and the first
team to 100 kicks the other cat into the pit. **Driven only by the test panel**: no TikTok connection yet.

## Run
```
cd live-game
npm install
npm run dev -- --host        # http://localhost:5180 ; on a phone on the same Wi-Fi: the "Network" address Vite prints
npm test                     # rules tests (Vitest)
npm run build                # dist/
```
`?clean=1` hides the test panel (for screen capture), `?lang=en` starts in English, key **H** toggles the panel.
Sound starts after the first tap (browser rule); the panel has Mute. The screen wake lock needs HTTPS on a phone (on plain
`http://<wifi ip>` it is silently skipped).

## Layout of the code
- `src/logic/game.js`: the rules, pure JS (no Phaser, no DOM), so it can run on a Node server later.
  `createGame(config)` -> `dispatch(event)` / `tick(ms)` return effects; `getState()` is a snapshot. Tests: `src/logic/game.test.js`.
- `src/scene/GameScene.js`: Phaser 4 (pinned 4.2.1) rendering only: it shows effects and reads the state, never changes scores.
  `src/scene/sound.js`: placeholder sounds made with WebAudio.
- `src/adapters/testAdapter.js`: turns the panel buttons into events. A live (TikTok) adapter replaces it later with the same shapes:
  `chat {id,userId,name,text}`, `gift {id,userId,name,giftId,giftName,coins,streakable,repeatCount,repeatEnd,groupId}`,
  `like {id,userId,name,count}`, `follow {id,userId,name}`.
- `src/config.js`: every number (energy, phase times, gift table, layout). `src/strings.js`: every on-screen text (Burmese + English).
- `art/make_art.py`: draws all art as SVG and renders the PNGs (`rsvg-convert`, or headless Google Chrome when that is missing;
  `--fx` = only the effect art). Copies used by the game are in `public/art/`.

## Rules (short)
Join: comment exactly `red` / `1` / `အနီ` or `blue` / `2` / `အပြာ`; a viewer can switch team at any time (energy already given stays with the old team). Rose +1, Doughnut +30,
Lion fills the bar, Heart Me = one shield for the sender's team (a second one counts as energy), other gifts = their coins.
Streaks count only the increase of `repeatCount`; duplicate event ids are ignored (last 5000). A gift from a viewer without a team puts
them on the weaker team. Every 100 likes for a team = +1 (likes without a team help the weaker team). At 100: if the other team has a
shield it breaks and the attacker's bar resets; otherwise kick (2.5 s) -> winner + top 3 + wins (5 s) -> get ready (2 s) -> new round.
Gifts during those phases and energy above 100 are queued; a new round starts with up to 90 of the queue.
