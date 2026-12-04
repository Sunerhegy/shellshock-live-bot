# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · Versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-04

### Added
- First public release.
- Joins and hosts XP-farm lobbies, kicks players who are not ready, presses 3x speed after the battle.
- Aiming with a numpy trajectory solver (wind, gravity, bounce walls) that recalibrates after every shot.
- Weapon database with 438 weapon levels, weapon choice by expected damage and XP.
- Setup assistant in the Bot Control Center: Steam, game install, game language, player name.
- Optional hourly report via your own ntfy topic (off by default).
