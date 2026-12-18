<p align="center">
  <img src=".sunerhegy/banner.svg" alt="ShellShock Live Bot" width="100%" />
</p>

<p align="center"><samp>Windows 10/11 · Python 3.11+ · Steam · MIT · 100% vibe coded</samp></p>
<p align="center"><samp><b>English</b> · <a href="README.de.md">Deutsch</a></samp></p>

An XP-farming bot for ShellShock Live on Steam. It joins or hosts XP-farm lobbies, plays fast one on one duels, aims its own shots including bounce shots off the walls, picks up crates and chooses weapons by expected XP. It runs inside the [Bot Control Center](https://github.com/Sunerhegy/bot-control-center); if the dashboard is missing, the installer sets it up first.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/aim.svg" />
    <img src=".sunerhegy/aim-light.svg" alt="Illustration: the bot simulates many shots and picks a bounce shot off the wall that lands on the target" width="100%" />
  </picture>
</p>

> [!NOTE]
> This project is not affiliated with or endorsed by kChamp Games. Automating a game can break its terms of service and lead to account restrictions. Use it at your own risk.

## What it does

- **Lobbies.** Joins or creates the XP-farm lobby, kicks players who are not ready after a set time and presses 3x speed after the battle.
- **Two modes.** The 4,08x XP farm with up to eight players, or a fast 3,42x duel. Each has its own start button.
- **Aiming.** Simulates every angle and power pair at once (gravity, wind, bounce walls) and takes the shot with the most expected hits. After each shot it re-fits the model to the flight path it saw.
- **Weapon choice.** A database of 438 weapon levels (damage, flight type, splits, radius) ranks the weapons in hand by expected XP. The damage the planned shot should do to each enemy, capped at their remaining health, counts too.
- **Extras on the way.** Prefers shots through x2/x3 bubbles, then portals and bounce walls. When no enemy is in reach it shoots down a crate or drone.
- **Movement.** Drives towards the map edge at round start, and to a better spot when no safe bounce shot is possible from where it stands. It avoids ravines, where grenades roll in.
- **Crates.** Drives to crates in reach at the start of its turn.
- **Any screen.** Window or fullscreen, any size and format. The picture and every click are converted to one reference size, and known labels are checked before the first click.
- **See what it thinks.** A switch in the dashboard turns on an in-game view: planned path, bounces, blast radius, a short text per weapon, and after the shot the real flight next to the plan.
- **Account XP.** Reads the account total in the lobby and reports what each round credited.
- **Dashboard control.** Start and stop, live view, flow graph, history and every setting in the Bot Control Center, with a setup assistant for the first start.
- **Never spends.** No purchases, never bets gears, and limited items stay untouched. The farm mode never plays Ranked.

## How it works

The bot captures the game window with `PrintWindow`, so the game keeps running normally. It reads the image, decides, and sends mouse and keyboard input to the window.

### What it sees

Every turn starts with one frame. The bot finds the tanks by their name tags, fits the bounce walls as circles and lines, measures the ground column by column and reads the wind. Black holes, crates, damage bubbles and wrecks change the plan, so it looks for those too.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/sees.svg" />
    <img src=".sunerhegy/sees-light.svg" alt="Stylised battlefield with everything the bot detects: own tank, enemies, bounce walls, ground line, wind, crate, black hole, x2 bubble, wreck and the planned bounce shot" width="100%" />
  </picture>
</p>

### One turn, step by step

In the XP-farm lobby every shot has to touch a wall first, otherwise it earns nothing. That rule shapes every step below.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn.svg" />
    <img src=".sunerhegy/turn-light.svg" alt="One turn in six steps with what the bot checks in each: wait for a still field, read the field, choose a spot, pick a weapon, aim, fire and learn" width="100%" />
  </picture>
</p>

### One on one, 3,42x XP

The duel mode trades careful planning for more rounds per hour. Both modes share the vision and the physics, the rest differs:

| | 4,08x farm | 3,42x one on one |
|:--|:--|:--|
| Lobby | up to 8 players, bouncy walls, 300 HP | 2 players, Deathmatch, 600 HP |
| Ranked | never | yes, the 3,42x settings include it |
| Time per shot | plans up to 10 seconds | aims to fire within about 5 seconds |
| Movement | towards the map edge, or to a better spot | close to the enemy, moves every turn |
| Items | off | only Overcharge, which is unlimited, and only when no hit is possible |
| Learns from | the flight path it saw | the damage number the game shows |

The bot waits about 10 minutes in its own empty lobby, then looks for an open 3,42x lobby and joins it, or creates a new one.

### Under the hood

| Part | Technique |
|:--|:--|
| Capture | Win32 `PrintWindow` on the game window, picture and clicks are converted to and from a 1875×1360 reference, calibrated at start |
| Vision | colour masks for tanks, bounce walls and terrain; OpenCV template matching for digits |
| Text | built-in Windows OCR (German) through `winrt` for menus, names, wind and turn timer |
| Physics | vectorised trajectory simulation in NumPy: gravity, wind, wall reflections, ground impact. Constants live in `daten/kalibrierung.json` and are re-fitted after each shot |
| Decisions | weapon ranking from `daten/waffen_db.json`, robustness checks against small aiming errors, a time limit per turn |
| Input | Win32 `mouse_event` and `keybd_event` |

## Install

1. Download the latest [release](../../releases/latest) (or *Code → Download ZIP*) and unzip it.
2. Double-click `Install.bat` and enter your player name exactly as the game shows it.
3. Open the Bot Control Center and click the ShellShock Live tile. The setup assistant checks Steam, opens the game install, has you switch the game to German once and confirms your player name.

**Requirements:** Windows 10/11, [Python](https://www.python.org) 3.11+ and [Node.js](https://nodejs.org) 20+ (the installer offers both through `winget`), ShellShock Live on Steam with the game language set to German.

The installer needs dashboard 1.4.0 or newer. If it is missing or older, the installer sets it up or updates it in place first: from a `Dashboard` folder next to this one if you unzipped both repos side by side, otherwise as a download from GitHub. It then copies the bot to `<dashboard>\bots\shellshock-live`, creates a private Python environment and registers the bot, so the tile appears right away. Running it again updates the bot and keeps what it learned (calibration, weapon values). `Uninstall.bat` removes the bot; `-VaultLoeschen` also deletes its data in the vault.

## Use

1. In the dashboard, **4,08x farm** and **3,42x one on one** start the two modes. Clicking the other button while the bot runs switches the mode. **Custom** lets you change lobby, turn time, kicking, 3x speed, aiming and more.
2. For each of its own inputs the bot brings the game window to the front, then gives your window and mouse position back. It waits up to 0.8 seconds for a pause in your typing. You can keep using the PC, but expect short interruptions. Press **Stop** in the dashboard to end it.
3. In the farm mode the bot writes "gl hf Sunerhegy" in the game chat once at the start of each round. That is the project's watermark.

## Configuration

Every setting is under **Custom** in the dashboard.

| Setting | Default | Meaning |
|:--|:--|:--|
| `lobby.name` | `4,08x XP farm` | lobby name to look for or create |
| `lobby.zugdauer` | `30` | turn time in seconds |
| `lobby.kick_nach_s` | `20` | kick players who are not ready after this many seconds (full lobby) |
| `spiel.name` | asked by the installer | your player name, used to find your own tank |
| `spiel.rechenzeit_s` | `10` | longest calculation time per shot in seconds |
| `spiel.schnell` | `false` | one on one mode; the 3,42x preset turns it on |
| `spiel.schnell_abstand` | `180` | one on one: distance to the enemy in pixels |
| `spiel.tempo3` | `true` | press 3x speed after the battle |
| `spiel.lernen` | `true` | re-fit the trajectory after every shot |
| `bericht.ntfy_thema` | empty | your own [ntfy](https://ntfy.sh) topic for an hourly push report; empty means off |

## Project structure

```text
shellshock-live-bot/
├─ sslbot/          bot logic: runner, vision, physics, OCR, menus, weapons, dashboard description
├─ daten/           calibration, weapon database and profiles, digit templates
├─ installer/       install.ps1 and uninstall.ps1
├─ main.py          entry point, started by the dashboard
└─ Install.bat
```

The game texts the bot reads are German today, so the game has to run in German.

## Thanks

- [ShellShock Live Wiki](https://shellshocklive.fandom.com) contributors, source of the weapon stats and descriptions in `daten/` (CC BY-SA 3.0, see [DATA-LICENSE.md](DATA-LICENSE.md))
- [OpenCV](https://opencv.org) (Apache-2.0), [NumPy](https://numpy.org) (BSD), [Pillow](https://python-pillow.org) (MIT-CMU), [PyYAML](https://pyyaml.org) (MIT), [PyWinRT](https://github.com/pywinrt/pywinrt) (MIT)

## License

Code: MIT © 2026 Sunerhegy, see [LICENSE](LICENSE). The weapon data taken from the wiki stays under CC BY-SA 3.0, see [DATA-LICENSE.md](DATA-LICENSE.md).

<p align="center"><sub><a href="https://github.com/Sunerhegy">Sunerhegy</a> · Don't play. Manage your games.</sub></p>
