# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · Versioning: [SemVer](https://semver.org/).

## [Unreleased]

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
