# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · Versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [1.7.1] - 2026-12-18

### Fixed
- Fighter Jet: it only does damage when it touches a bounce wall from below while still climbing. If it tips down at the wall, it dives onto the nearest enemy. If it keeps climbing, it flies straight from the top of its arc and needs room before the screen edge to fire. Plans that reach the top of the arc before any wall, or too close to the edge, no longer count. In the practice range the real hits now get full value; the live miss on 18.12. would have been rejected.

## [1.7.0] - 2026-12-18

### Added
- In-game view of what the bot thinks, with an on/off switch in the account header of the dashboard („Anzeige im Spiel“). It shows the planned path, every bounce and ground contact, split parts, rain, rolling paths and blast radius, a short text per weapon that explains how the bot expects the shot to play out, and how safe the plan is against small measuring errors.
- After each shot the real flight is drawn in green next to the plan, with the average distance between the two. This makes it easy to see where a shot went wrong.
- Fullscreen and other screen formats: the game no longer has to run in a window. The bot reads the screen and clicks in any size, also in borderless fullscreen and on ultrawide or 4:3 screens.

### Changed
- Weapon data from the finished practice-range training with bounce walls and wind for all weapons and levels.

### Fixed
- Wind reading when a ring wall sits right behind the wind cloud.
- Clicks no longer get lost when an invisible Windows panel (quick settings) held the focus.
- Hopping weapons (One-Bounce to Seven-Bounce, grenades of level 1–2, Super Ball, shrapnel grenades): hops no longer explode on a tank they pass, a hop right next to the own tank no longer counts, and the shot explodes only after the last hop. Compared with real flights in the practice range, the predicted hit now matches far more often (Super Ball 0 % → 100 %, Grenade 44 % → 89 %, Shrapnel Grenade 44 % → 69 %).
- Weapons with random or scattering flight (Bouncy Ball, the Pinger family, Water Balloon, Crazy Balls, Asteroids, Shooting Star, Pins and Needles, Three- and Five-Bounce) are chosen more by their real hit rate than by the plan, because the plan says little about where they land.
- Training no longer keeps a wrong power correction forever: the check now compares against the correction in use. Sniper went from 0/10 to 3/9.
- Bounce weapons (One-, Three- and Five-Bounce) now pick the shot that still hits when the ground slope at each bounce is a few degrees off. Before, a plan that looked certain hit 1 in 30 times with Three-Bounce; now 5 of 9 (Five-Bounce 3/7, One-Bounce 4/7).
- Napalm and Splitter weapons split before a bounce wall when the ground behind it is closer than their split time. The parts then never bounced and did no damage in the bounce mode. Such plans no longer count, and Heavy Napalm is planned with its 11 flames.
- The bot no longer drives into a ring wall. From inside a ring every shot bounced back onto the own tank. If no safe shot exists, the fallback shot now goes off screen or as far away as possible instead of a fixed angle.
- Starting the bot while the game is still in the practice range: the bot leaves the range by itself. Before, it took the range for a running match.

## [1.6.1] - 2026-12-17

### Fixed
- Updates now bring new weapon data, damage tables and flight values to existing installations. Before, the installer kept every file that was already in `daten/`, so only the program code was new. The bot's own learning data (`waffen_lernen.json`, `waffen_profil.tsv`) and the player name stay untouched.

## [1.6.0] - 2026-12-17

### Added
- Weapon choice now uses the expected damage of the planned shot: damage per enemy, capped at the health that enemy has left, minus damage to the own tank, with a bonus for kills. The measured damage per hit also feeds into which enemy is preferred.
- `daten/waffen_bande.tsv` with aimed shots and hits per weapon, measured on the practice range with bounce walls. In the farm mode the hit chance of a weapon is blended with this rate.
- Homing Missile and Homing Rockets are simulated with their steering: from the top of the arc they turn towards the nearest enemy.
- ShockShell Trio, Rampage and Riot are planned as weapons that run along the ground. They do not count as a hit when the shot has to touch a bounce wall first.

### Changed
- For weapons that strike from above, enemies without a bounce wall over them are preferred.
- Updated weapon data and damage values.

### Fixed
- One-Bounce to Seven-Bounce: contacts with walls count as bounces too, and the shot only explodes after the last one. Five-Bounce and Seven-Bounce are rated lower in the farm mode, Bouncy Ball and Super Ball no longer count as a hit there.
- The witch, Spaz and Rocket Fire weapons: a planned path that crosses a straight bounce wall is marked as risky. Before, these walls were ignored.

## [1.5.1] - 2026-12-16

### Added
- `daten/schaden_modell.json` with the average damage per hit for 159 weapon levels, measured on the practice range. The bot uses it to estimate the damage per enemy for each planned shot and writes the estimate to `daten/overlay.json`. It does not affect weapon choice yet.

### Fixed
- Weapons that strike from above no longer count as a hit when a bounce wall covers the enemy. Magic Shower and the seagulls only count where they drop below the wall. Bounstrike, Kamikaze and 2012 are now treated as strikes from above too.
- Glock, M4, UZI and Laser Beam weapons are planned as straight shots through bounce walls. Before, the plan bounced them off the walls.
- Flintlock and Blunderbuss are planned as shots that pass through the ground.

## [1.5.0] - 2026-12-15

### Added
- Window calibration at start. The bot fits the game window to the screen, compares known labels with their expected position and corrects the rest. Lobby, weapon list and Overcharge clicks now land on smaller screens such as 1920x1080 too.
- The bot drives to a crate in reach at the start of its turn. Before, weapon choice and planning often used up the time.
- Without a hit in reach the bot shoots down a crate or drone.

### Changed
- Shots through x2/x3 bubbles come first, then portals and bounce walls, in both modes. The best candidates of each kind are always calculated in detail.
- Both modes avoid standing in a ravine. A tank that sits in a crater leaves it at the start of its turn.

### Fixed
- Fallback shots no longer leave the field. They land as close to an enemy as possible.

## [1.4.1] - 2026-12-15

### Changed
- The installer now requires Bot Control Center 1.4.0. An older dashboard is updated automatically, so the start buttons for both modes are always there.

### Fixed
- A dashboard in a custom folder is updated in that folder. Before, the installer would have set up a second one in the default location.
- A `Dashboard` folder next to the bot is skipped when it holds an older version than required. The installer then downloads the current one.
- If the dashboard needs an update but is still running, the installer says so before it downloads anything.

## [1.4.0] - 2026-12-15

### Added
- Second mode "3,42x one on one" (profile `1g1`) with its own start button (needs Bot Control Center 1.4.0). The 3,42x settings include Ranked; the farm mode still never plays Ranked. Two-player Deathmatch lobby with 600 HP; the bot drives close, moves every turn and shoots within about 5 seconds.
- Duel mode reads the damage the game shows after each shot and stores it per weapon in `daten/schaden_1g1.tsv`.
- Duel mode uses the unlimited Overcharge item when no hit is possible. Limited items are never used.
- `daten/waffen_schaden.tsv`: damage per weapon and distance measured on the practice range with wind.

### Changed
- Duel mode evaluates the picture after driving, because terrain, wind, bounce objects and portals still change during the first half second of a turn.
- Duel lobby is set up in about 5 to 13 seconds instead of more than a minute. The bot clicks known button positions and waits for the menu instead of using fixed pauses.
- Duel mode waits 10 minutes in its own empty lobby before it looks for another matching lobby.

### Fixed
- The 3x speed button was only found on the red (defeat) result screen. It is now also pressed after a win.
- If a round starts while the lobby is still being set up, the bot stops changing settings and plays.
- An open weapon list no longer swallows the aiming click in duel mode.
- A wind of exactly 100 was read as 0 in all modes.

## [1.3.0] - 2026-12-15

Most of these changes come from shots recorded one weapon at a time on the practice range.

### Added
- Splitters and napalm are planned as what they are: one shell that splits at a fixed time before impact. The plan counts how many of the parts land.
- Own flight models for hoppers, throwing stars, permarollers, quicksand and weapons that drop along their whole path.
- `daten/waffen_radius.tsv` with measured crater radii for 132 weapon levels. The planner uses them instead of estimated blast sizes.
- The three 3D-Bomb weapon levels are recognised.
- Weapons without gravity can also be aimed below the horizontal.

### Changed
- Spread patterns of many multi-shot weapons, and how far grenades, rocks and bouncing shells hop on, were measured again.
- Money shots follow the recorded curve instead of a straight line with a vertical drop.
- Recruiter: the planner includes how far the wind carries the salvo away from the flare.
- Weapons that do not fire a flying shell (for example Shank and Shockwave) no longer get a bounce plan.

### Fixed
- On bright maps the sky close to the ground was read as ground, and the own aiming cone as a wall next to the tank. Both could hide every possible shot.
- The ground line sat 4 to 14 px too high on glowing maps. It is now placed on the actual edge.
- Weapon names with misread characters, such as "Ba11" for "Ball", and AC-130 are recognised.

### Updating
- The installer keeps existing files in `daten/`. To get the 3D-Bomb entries on an existing install, delete `daten/waffen_basis.tsv` in the bot folder before running `Install.bat`.

## [1.2.1] - 2026-12-13

### Added
- Bonus tiles of the result board (round bonus, victory bonus) are read and logged locally, so the account credit can be broken down.

### Changed
- Weapons with a small blast radius now need a path close to the centre of the enemy tank. The tank is about 36 px wide, the planner assumed 48 px; grazing plans of these weapons missed in 61 % of recorded shots, central ones in 23 %.
- The near-miss fallback uses the resting point of flares and rollers instead of the first impact.

### Fixed
- Pull of black holes measured again on three recorded trails, shots through them now follow the planned path more closely.
- Botherer, Tormentor and Punisher no longer get plans that trigger on a neighbour before the required bounce.
- Homing weapons: plans whose apex lies before the required bounce are dropped.
- Bumper weapons: gravity, wind and spread corrected.
- On dark maps the glowing disc of a black hole is no longer read as ground.
- The coloured result board is no longer mistaken for the own turn.
- Lobby setup closes a dropdown that was left open before reading the settings. Before, the bot could get stuck there.
- The dashboard shows the real bot version. It stayed at 1.0.0 in the earlier releases.

## [1.2.0] - 2026-12-13

### Added
- Account XP: the bot reads the account total in the lobby and reports what a round really credited, including multiplier and victory bonus. The hourly report uses this number.
- Gentle input mode (setting `spiel.sanft`): the bot brings the game to the front only for its own clicks, then gives your window and mouse position back. It waits for short typing pauses and never sends input while another window is in front.
- Result screens are saved and logged after every round.
- Free daily victory bonus in the main menu is collected.

### Changed
- If no safe plan exists, the near-miss shot is chosen from several candidates by how well it survives small aiming errors.
- Planned shots that could bounce back onto the own tank are penalised more strongly.
- If the tank slides after planning, the bot uses the plan for its new position.

### Fixed
- Launch point of the shot was 12.5 px too high. Flight constants were measured again on 121 recorded shots: the median sideways error went from 7.4 to 2.8 px.
- Flight paths of several weapons (BFG, minions, musket family, synchros and hovering shots) now match the recorded trails.
- Crates are no longer mistaken for enemy tanks.

## [1.1.0] - 2026-12-12

### Added
- README: illustrated "How it works" with what the bot reads from a frame and every check in one turn (English and German).
- Hang detection: if the game window stops responding, the bot stops grabbing frames; after 120 s it ends the game process and restarts it through Steam.

### Changed
- Code notes no longer contain other players' names.
- When no safe hit is planned, the bot now always fires (setting `spiel.immer_schiessen`, on by default): it first drives to a new position if there is time, plans again and fires the new plan or a safe fallback shot.
- Crates: with 10–16 s left in the turn the bot still drives to crates within 260 px; farther crates are left and the reason is logged.
- Updated weapon learning data and digit templates.

### Fixed
- Weapon list: waits up to 1.8 s for the list to open before clicking WEAPONS again, which avoids closing it by a double click.
- Gear pickup: wider mouse sweep with a second pass if gears are still visible, and gear detection also finds darker green gears.

## [1.0.0] - 2026-12-04

### Added
- First public release.
- Joins and hosts XP-farm lobbies, kicks players who are not ready, presses 3x speed after the battle.
- Aiming with a numpy trajectory solver (wind, gravity, bounce walls) that recalibrates after every shot.
- Weapon database with 438 weapon levels, weapon choice by expected damage and XP.
- Setup assistant in the Bot Control Center: Steam, game install, game language, player name.
- Optional hourly report via your own ntfy topic (off by default).
