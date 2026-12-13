# Boss AFK: Shadow of The World

Keeps your character moving and dodges the guardian's attacks so you can AFK the fight.

The boss announces every attack in a red banner under its health bar. The script reads only
that banner from the screen and presses W/A/S/D like a keyboard would:

| banner | what it does |
|---|---|
| BARRAGE – GET BEHIND IT! | steps to the side, runs forward past the boss, then steps back in behind it |
| DASH STRIKE – SIDESTEP! | runs sideways out of the dash line |
| TIME STOP – MOVE! | fast left/right zigzag the whole time the banner is up |
| SLAM – STEP BACK! | backs straight away from the slam |
| (no banner) | strafes left/right around your start spot, so you never stand still |
| always | left-clicks to attack, 8 times a second, except while it's running out of an attack's way |
| VICTORY / CLAIM | clicks CLAIM; the next guardian spawns 10 s later |

After each dodge it stays clear until the banner has been gone for a while (longer with your
ping), then walks back.

**Staying in the arena:** it looks for the arena's sun circle, the dark disc with yellow rays
where the boss spawns. While you stand on the circle, that counts as home. When you're off it,
the bot walks straight back towards it. If the circle can't be seen (it's behind the camera,
or the time-stop grey hides it), it backs up for up to 3 s to bring it into view. After that it
falls back to counting the keys it pressed.

## Use

1. Roblox in **windowed or borderless** mode. Stand **on the sun circle** next to the boss,
   with the camera behind you looking at it, the way you play in the clip. Keep the circle in
   view: tilt the camera down a little if it's off the bottom of the screen.
2. Double-click `Run Boss AFK.bat`. The first run installs numpy, opencv and mss into
   `packages` here.
3. Click into Roblox within 3 s. **Don't touch the mouse** after that: the dodges use the
   camera's directions, so turning the camera changes what "back" means.

* **F6** pauses and resumes. On resume, "home" becomes where you stand at that moment.
* **F7** quits. Alt-tabbing out of Roblox also releases every key, and nothing is sent to any
  other window.

The first time a banner appears, the script works out how big the banner text is on your screen
and saves that as `ui_scale` in `config.json`. After that, reads are fast from the first frame.

## Checking and tuning

* `Run Boss AFK.bat --watch` only prints what it sees and presses nothing. Use it to check
  that every banner is recognised.
* `Run Boss AFK.bat --try slam` (or `barrage`, `dash`, `timestop`) runs one dodge 3 s after
  you click into Roblox, so you can watch how far it goes.

`config.json` (created on the first run) controls everything:

* `latency_ms`: your ping. Each dodge holds the safe spot 1.2× this long after the banner goes
  away, because the server sees your movement late.
* `dodges.<attack>.legs`: list of `[keys, seconds]`. Keys are `w`, `a`, `s`, `d` joined
  with `+` (like `w+d`), or `side` / `other`. `side` is the direction back toward your start
  spot, or a random side when you're already there.
* `wiggle`: how it keeps moving while it waits for the banner to clear. `ad` is left/right,
  `ws` is forward/back, `fast` is a quick left/right zigzag.
* `hold_extra`: extra seconds of waiting after the banner, on top of the latency margin.
* `arena`: how it stays on the sun circle.
  * `enabled`: turns circle steering on or off.
  * `feet`: where your character's feet are on screen, as fractions of the window.
    `[0.48, 0.57]` matches the default Roblox camera.
  * `deadzone`: how far off the circle's middle can be before it steers.
  * `check_every`: seconds between looks.
* `attack`: the left-click attack.
  * `enabled`: turns clicking on or off.
  * `clicks_per_second`: how fast it clicks.
  * `hold_ms`: how long each click is held down.
  * `aim`: where the cursor is parked, as fractions of the window. `[0.5, 0.45]` is just above
    the centre, over the boss and away from the buttons. Use `null` to leave the cursor alone,
    for example if you play with shift lock on.
  * `while_dodging`: `false` stops clicking while it's running out of an attack's way, in case
    attacking slows your character. It still clicks while it waits at the safe spot.

If your hits miss because the character faces the way it's walking, turn on **shift lock** in
Roblox (when the game allows it) and set `aim` to `null`. Your character then always faces
where the camera looks, which is at the boss.

If the default **barrage** route (side 0.55 s, forward 1.0 s, back in 0.55 s) doesn't
get behind the boss from where you stand, change those numbers. Walk speed is about 16 studs
per second, unless the game changes it.

## Limits

* When the circle is out of view for a long time, position comes from counting key presses,
  which drifts. The circle check corrects that as soon as the circle is back on screen.
* `--watch` prints `arena: on the circle` / `off the circle` / `not in view`. If it says
  `not in view` while you can clearly see the circle, tell Claude: the colours may differ
  on your graphics settings.
* It only knows these four banners. A new attack gets no dodge, but your character still
  keeps moving.
* Some Roblox games forbid AFK macros in their own rules. Use it at your own risk.
