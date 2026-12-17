<p align="center">
  <img src=".sunerhegy/banner.svg" alt="ShellShock Live Bot" width="100%" />
</p>

<p align="center"><samp>Windows 10/11 · Python 3.11+ · Steam · MIT · 100% vibe coded</samp></p>
<p align="center"><samp><a href="README.md">English</a> · <b>Deutsch</b></samp></p>

Ein XP-Farm-Bot für ShellShock Live auf Steam. Er tritt XP-Farm-Lobbys bei oder eröffnet sie, spielt schnelle Duelle 1 gegen 1, zielt selbst, auch mit Bandenschüssen, sammelt Kisten ein und wählt die Waffen nach erwarteten XP. Er läuft im [Bot Control Center](https://github.com/Sunerhegy/bot-control-center). Fehlt das Dashboard, richtet der Installer es zuerst ein.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/aim.svg" />
    <img src=".sunerhegy/aim-light.svg" alt="Illustration: Der Bot simuliert viele Schüsse und wählt einen Bandenschuss, der über die Wand im Ziel landet" width="100%" />
  </picture>
</p>

> [!NOTE]
> Dieses Projekt steht in keiner Verbindung zu kChamp Games und wird von dort nicht unterstützt. Ein Spiel zu automatisieren kann gegen dessen Nutzungsbedingungen verstoßen und zu Kontosperren führen. Benutzung auf eigene Gefahr.

## Was es kann

- **Lobbys.** Tritt der XP-Farm-Lobby bei oder erstellt sie, wirft nicht bereite Spieler nach einer einstellbaren Zeit raus und drückt nach dem Kampf 3-fach-Tempo.
- **Zielen.** Simuliert alle Paare aus Winkel und Stärke auf einmal (Schwerkraft, Wind, Banden) und nimmt den Schuss mit den meisten erwarteten Treffern. Nach jedem Schuss gleicht er das Modell an der gesehenen Flugbahn neu ab.
- **Zwei Modi.** Die 4,08x-XP-Farm mit bis zu acht Spielern oder ein schnelles 3,42x-Duell. Jeder Modus hat einen eigenen Startknopf.
- **Waffenwahl.** Eine Datenbank mit 438 Waffenstufen (Schaden, Flugart, Aufteilung, Radius) ordnet die Waffen auf der Hand nach erwarteten XP. Dazu zählt, wie viel Schaden der geplante Schuss je Gegner anrichten dürfte, höchstens dessen restliches Leben.
- **Extras unterwegs.** Bevorzugt Schüsse durch x2/x3-Blasen, danach Portale und Banden. Ist kein Gegner erreichbar, schießt er eine Kiste oder Drohne ab.
- **Fahren.** Fährt zu Rundenbeginn Richtung Kartenrand und zu einem besseren Platz, wenn von seinem Standort kein sicherer Bandenschuss geht. Schluchten meidet er, weil dort Granaten hineinrollen.
- **Kisten.** Fährt gleich zu Beginn seines Zugs zu erreichbaren Kisten.
- **Jeder Bildschirm.** Passt das Spielfenster beim Start an deinen Bildschirm an und prüft bekannte Beschriftungen, bevor er zum ersten Mal klickt.
- **Konto-XP.** Liest den Kontostand in der Lobby und meldet, was jede Runde gutgeschrieben hat.
- **Steuerung im Dashboard.** Start und Stopp, Live-Bild, Ablaufgrafik, Verlauf und alle Einstellungen im Bot Control Center, dazu ein Einrichtungs-Assistent für den ersten Start.
- **Gibt nie etwas aus.** Keine Käufe, nie Zahnräder wetten, begrenzte Items bleiben unberührt. Der Farm-Modus spielt nie Ranked.

## So funktioniert es

Der Bot holt das Bild des Spielfensters per `PrintWindow`, das Spiel läuft dabei normal weiter. Er wertet das Bild aus, entscheidet und schickt Maus- und Tastatureingaben an das Fenster.

### Was er sieht

Jeder Zug beginnt mit einem Bild. Der Bot findet die Panzer über ihre Namensschilder, erkennt die Banden als Kreise und Strecken, misst den Boden Spalte für Spalte und liest den Wind. Schwarze Löcher, Kisten, Schadensblasen und Wracks ändern den Plan, deshalb sucht er auch danach.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/sees-de.svg" />
    <img src=".sunerhegy/sees-de-light.svg" alt="Stilisiertes Spielfeld mit allem, was der Bot erkennt: eigener Panzer, Gegner, Banden, Bodenlinie, Wind, Kiste, Schwarzes Loch, x2-Blase, Wrack und der geplante Bandenschuss" width="100%" />
  </picture>
</p>

### Ein Zug Schritt für Schritt

In der XP-Farm-Lobby muss jeder Schuss zuerst eine Bande berühren, sonst bringt er nichts. Diese Regel bestimmt jeden Schritt unten.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn-de.svg" />
    <img src=".sunerhegy/turn-de-light.svg" alt="Ein Zug in sechs Schritten und worauf der Bot jeweils achtet: auf ruhiges Feld warten, Feld lesen, Platz wählen, Waffe wählen, zielen, feuern und lernen" width="100%" />
  </picture>
</p>

### 1 gegen 1, 3,42x XP

Der Duell-Modus plant weniger gründlich und schafft dafür mehr Runden pro Stunde. Erkennung und Physik sind in beiden Modi gleich, der Rest unterscheidet sich:

| | 4,08x-Farm | 3,42x 1 gegen 1 |
|:--|:--|:--|
| Lobby | bis zu 8 Spieler, Banden, 300 LP | 2 Spieler, Deathmatch, 600 LP |
| Ranked | nie | ja, gehört zu den 3,42x-Einstellungen |
| Zeit je Schuss | rechnet bis zu 10 Sekunden | will in etwa 5 Sekunden schießen |
| Fahren | Richtung Kartenrand oder zu einem besseren Platz | nah an den Gegner, bewegt sich jeden Zug |
| Items | aus | nur Overcharge, das unbegrenzt ist, und nur wenn kein Treffer möglich ist |
| Lernt aus | der beobachteten Flugbahn | der Schadenszahl, die das Spiel anzeigt |

In der eigenen leeren Lobby wartet der Bot etwa 10 Minuten. Danach sucht er eine offene 3,42x-Lobby und tritt ihr bei oder erstellt eine neue.

### Technik

| Teil | Technik |
|:--|:--|
| Bild | Win32 `PrintWindow` auf das Spielfenster, Koordinaten umgerechnet von einer Referenz mit 1875×1360 |
| Erkennung | Farbmasken für Panzer, Banden und Gelände; OpenCV-Vorlagenvergleich für Ziffern |
| Text | eingebaute Windows-OCR (Deutsch) über `winrt` für Menüs, Namen, Wind und Zugzeit |
| Physik | vektorisierte Flugbahn-Simulation in NumPy: Schwerkraft, Wind, Abprall an Banden, Bodenaufschlag. Die Konstanten stehen in `daten/kalibrierung.json` und werden nach jedem Schuss neu angepasst |
| Entscheidung | Waffenrangliste aus `daten/waffen_db.json`, Prüfung gegen kleine Zielfehler, Zeitgrenze je Zug |
| Eingabe | Win32 `mouse_event` und `keybd_event` |

## Installation

1. Das neueste [Release](../../releases/latest) herunterladen (oder *Code → Download ZIP*) und entpacken.
2. `Install.bat` doppelklicken und den eigenen Spielernamen genau so eingeben, wie das Spiel ihn zeigt.
3. Das Bot Control Center öffnen und auf die Kachel ShellShock Live klicken. Der Einrichtungs-Assistent prüft Steam, öffnet die Installation des Spiels, lässt dich das Spiel einmal auf Deutsch stellen und bestätigt deinen Spielernamen.

**Voraussetzungen:** Windows 10/11, [Python](https://www.python.org) 3.11+ und [Node.js](https://nodejs.org) 20+ (der Installer bietet beides über `winget` an), ShellShock Live über Steam mit Spielsprache Deutsch.

Der Installer braucht das Dashboard ab 1.4.0. Fehlt es oder ist es älter, richtet er es zuerst ein oder aktualisiert es im vorhandenen Ordner: aus einem Ordner `Dashboard` neben diesem, wenn beide Repos nebeneinander entpackt sind, sonst als Download von GitHub. Danach kopiert er den Bot nach `<Dashboard>\bots\shellshock-live`, legt eine eigene Python-Umgebung an und meldet den Bot an, die Kachel erscheint sofort. Ein erneuter Aufruf aktualisiert den Bot und behält, was er gelernt hat (Kalibrierung, Waffenwerte). `Uninstall.bat` entfernt den Bot, mit `-VaultLoeschen` auch seine Daten im Vault.

## Benutzung

1. Im Dashboard starten **4,08x Farm** und **3,42x 1 gegen 1** die beiden Modi. Ein Klick auf den anderen Knopf wechselt den Modus im laufenden Betrieb. Unter **Custom** stellst du Lobby, Zugdauer, Rauswurf, 3-fach-Tempo, Zielen und mehr ein.
2. Für jede eigene Eingabe holt der Bot das Spielfenster nach vorne und gibt danach dein Fenster und deine Mausposition zurück. Er wartet bis zu 0,8 Sekunden auf eine Tipp-Pause. Du kannst am PC weiterarbeiten, wirst aber kurz unterbrochen. Zum Beenden im Dashboard **Stopp** drücken.
3. Im Farm-Modus schreibt der Bot zu Beginn jeder Runde einmal „gl hf Sunerhegy“ in den Spielchat. Das ist das Wasserzeichen des Projekts.

## Einstellungen

Alle Einstellungen findest du im Dashboard unter **Custom**.

| Einstellung | Standard | Bedeutung |
|:--|:--|:--|
| `lobby.name` | `4,08x XP farm` | Name der Lobby, die gesucht oder erstellt wird |
| `lobby.zugdauer` | `30` | Zugdauer in Sekunden |
| `lobby.kick_nach_s` | `20` | nicht bereite Spieler nach so vielen Sekunden rauswerfen (volle Lobby) |
| `spiel.name` | fragt der Installer ab | dein Spielername, daran erkennt der Bot den eigenen Panzer |
| `spiel.rechenzeit_s` | `10` | längste Rechenzeit je Schuss in Sekunden |
| `spiel.schnell` | `false` | 1 gegen 1; das 3,42x-Preset schaltet es ein |
| `spiel.schnell_abstand` | `180` | 1 gegen 1: Abstand zum Gegner in Pixeln |
| `spiel.tempo3` | `true` | nach dem Kampf 3-fach-Tempo drücken |
| `spiel.lernen` | `true` | Flugbahn nach jedem Schuss neu abgleichen |
| `bericht.ntfy_thema` | leer | eigenes [ntfy](https://ntfy.sh)-Thema für einen stündlichen Push-Bericht; leer heißt aus |

## Aufbau

```text
shellshock-live-bot/
├─ sslbot/          Bot-Logik: Ablauf, Erkennung, Physik, OCR, Menüs, Waffen, Dashboard-Beschreibung
├─ daten/           Kalibrierung, Waffendatenbank und -profile, Ziffern-Vorlagen
├─ installer/       install.ps1 und uninstall.ps1
├─ main.py          Einstieg, wird vom Dashboard gestartet
└─ Install.bat
```

Die Spieltexte, die der Bot liest, sind bisher deutsch. Das Spiel muss deshalb auf Deutsch laufen.

## Danke

- Den Mitwirkenden am [ShellShock Live Wiki](https://shellshocklive.fandom.com), Quelle der Waffenwerte und -beschreibungen in `daten/` (CC BY-SA 3.0, siehe [DATA-LICENSE.md](DATA-LICENSE.md))
- [OpenCV](https://opencv.org) (Apache-2.0), [NumPy](https://numpy.org) (BSD), [Pillow](https://python-pillow.org) (MIT-CMU), [PyYAML](https://pyyaml.org) (MIT), [PyWinRT](https://github.com/pywinrt/pywinrt) (MIT)

## Lizenz

Code: MIT © 2026 Sunerhegy, siehe [LICENSE](LICENSE). Die Waffendaten aus dem Wiki bleiben unter CC BY-SA 3.0, siehe [DATA-LICENSE.md](DATA-LICENSE.md).

<p align="center"><sub><a href="https://github.com/Sunerhegy">Sunerhegy</a> · Don't play. Manage your games.</sub></p>
