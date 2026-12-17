"""Alle 352 Waffen von ShellShock Live (Namen DE/EN + interne Kennung aus dem Spiel selbst ausgelesen) mit
Flugverhalten, Wirkung und Eignung für den Abpraller-Modus. Der Bot lernt je Waffe mit (Treffer, XP).

Klassen (wie fliegt die Kugel bis zum ersten Aufschlag):
  ballistik    normale Parabel mit Schwerkraft + Wind, Wirkung beim Aufschlag
  mehrfach     mehrere Kugeln/Salve, leicht gefächert (Parabel) – trifft breiter
  teilt        Parabel, teilt sich im Flug oder beim Aufschlag in weitere Geschosse
  huepfer      Parabel, springt danach auf dem Boden weiter (Granate, Hüpfer)
  roller       Parabel, rollt nach dem Aufschlag am Boden entlang
  graber       Parabel, gräbt/bohrt sich danach durch den Boden
  gerade       fliegt (fast) gerade – kaum Schwerkraft/Wind (Sniper, Laser, Muskete)
  luft         Markierungsschuss (Parabel), danach Angriff von oben auf die Stelle
  wesen        setzt Tiere/Helfer frei, die selbst laufen/suchen – schwer vorherzusagen
  gelaende     baut/verändert Gelände, kaum Schaden
  spezial      Sonderwirkung (Portal, Magnet, Schwarzes Loch, ...)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

DATEN = Path(__file__).resolve().parent.parent / "daten"
BASIS = DATEN / "waffen_basis.tsv"
LERNEN = DATEN / "waffen_lernen.json"

FAMILIEN: dict[str, tuple[str, float, float, float, float, str]] = {
    "shot": ("ballistik", 0.85, 60, 1, 1, "Einzelner Schuss, Explosion beim Aufschlag – Stufen größer/stärker"),
    "acidrain": ("luft", 0.6, 45, 1, 1, "Wiki: Leuchtkugel, Säurewolke tropft senkrecht (brennt nach)"),
    "confuser": ("ballistik", 0.6, 70, 1, 1, "Wiki: Einschlag verwirrt alle Panzer im Radius (60/65/80 Schaden)"),
    "cropduster": ("ballistik", 0.55, 75, 1, 1, "Wiki: Gaswolke am Einschlag, Schaden mehrfach"),
    "earlybird": ("ballistik", 0.2, 60, 1, 1, "Wiki: explodiert nach sehr kurzer Zeit in der Luft (Airburst) – nur nahe Ziele"),
    "fury": ("ballistik", 0.55, 60, 1, 1, "Wiki: nach dem Aufschlag steigt es senkrecht auf und regnet kleine Feuerbälle auf die Stelle"),
    "glock": ("gerade", 0.4, 18, 0.0, 0.0, "Wiki: Straight Shot – 3/5/3 Kugeln OHNE Schwerkraft, Gelände stoppt"),
    "rifle": ("gerade", 0.4, 18, 0.0, 0.0, "Wiki: Straight Shot – M4/M16/AK-47, 6–8 Kugeln ohne Schwerkraft"),
    "uzi": ("gerade", 0.35, 18, 0.0, 0.0, "Wiki: Straight Shot – 10/12/18 Kugeln ohne Schwerkraft, streut, nah benutzen"),
    "healthaura": ("spezial", 0.0, 0, 1, 1, "Wiki: heilt um den eigenen Panzer – kein Angriff"),
    "potion": ("spezial", 0.0, 0, 1, 1, "Wiki: Heiltrank – heilt im Radius, kein Angriff"),
    "homing": ("spezial", 0.6, 45, 1, 1, "Wiki: Smart – am Scheitel auf den nächsten Gegner gelenkt (nicht modelliert)"),
    "imploder": ("spezial", 0.1, 0, 1, 1, "Wiki: lädt sich auf und explodiert am EIGENEN Panzer (85/110 PU), Selbstschaden"),
    "kiss": ("ballistik", 0.55, 30, 1, 1, "Wiki: Direkttreffer, saugt Leben (25/30/35)"),
    "pentagram": ("ballistik", 0.6, 65, 1, 1, "Wiki: Pentagramm am Einschlag, 10 Explosionen an den Ecken"),
    "permaroller": ("roller", 0.55, 60, 1, 1, "Wiki: Roller, Schaden NUR am Ende (rollt 2 s / schwer 3 s)"),
    "pongslam": ("ballistik", 0.55, 50, 1, 1, "Wiki: Direkttreffer 35/55 > 20"),
    "radar": ("spezial", 0.55, 33, 1, 1, "Wiki: Smart – sucht Gegner im Scanner-Radius (Sonar/Lidar größer)"),
    "recruiter": ("luft", 0.55, 30, 1, 1, "Wiki: Leuchtkugel, wo sie liegen bleibt, fliegen Schüsse von beiden Bildrändern hin"),
    "relocator": ("ballistik", 0.55, 45, 1, 1, "Wiki: teleportiert alles im Radius (45/90 PU), 60 Schaden nur an Gegnern"),
    "rocketfire": ("mehrfach", 0.6, 37, 1, 1, "Wiki: 4/8/16 Raketen folgen grob der Bahn, leicht links/rechts gestreut"),
    "sausage": ("spezial", 0.4, 30, 1, 1, "Wiki: Wurst-Kette fliegt DURCH Gelände (Schwerkraft wirkt, wie Regenbogen)"),
    "sunflower": ("teilt", 0.6, 45, 1, 1, "Wiki: Samen teilt sich exponentiell 1>3>9>27 und regnet herab"),
    "taser": ("spezial", 0.4, 40, 1, 1, "Wiki: zwei Kugeln ±5,7°, Blitz zwischen ihren Aufschlägen geht durch alles (nicht modelliert)"),
    "tweeter": ("ballistik", 0.6, 57, 1, 1, "Wiki: Lautsprecher, kleiner Radius ~26 PU, mehrfacher Schaden nach Entfernung"),
    "oddball": ("huepfer", 0.4, 45, 1, 1, "Wiki: hüpft erratisch, lässt Schädel fallen (je 10), explodiert erst in Ruhe (Oddbomb 40)"),
    "multiball": ("mehrfach", 0.9, 55, 1, 1, "3/5/11/25 Kugeln leicht gefächert – trifft auch bei kleinen Fehlern"),
    "nuke": ("ballistik", 1.0, 140, 1, 1, "Riesige Explosion beim Aufschlag"),
    "break": ("teilt", 0.85, 55, 1, 1, "Wiki: zerbricht beim AUFSCHLAG in 2/4/9 Stücke, die weiterhüpfen (Kette 2>4>8)"),
    "breakermadness": ("teilt", 0.6, 45, 1, 1, "Wiki: Aufschlag -> 2>4>8>16>32 hüpfende Stücke, je kleiner Radius, kleinere Fläche als BreakerChain"),
    "split": ("teilt", 0.85, 55, 1, 1, "Spaltet sich beim Aufschlag in weitere springende Schüsse"),
    "cluster": ("teilt", 0.8, 55, 1, 1, "Zerplatzt in zufällig verteilte Unterbomben"),
    "shrap": ("teilt", 0.8, 60, 1, 1, "Splittergranate – Splitter fliegen beim Aufschlag umher"),
    "chunk": ("teilt", 0.75, 55, 1, 1, "Zerbröckelt in Brocken"),
    "nade": ("huepfer", 0.7, 70, 1, 1, "Wiki: 4 harmlose Sprünge (bouncy 0,25), Explosion beim 5. Kontakt; Tri/Multi geben 3/5 Teile frei; Granatensturm = Leuchtkugel"),
    "bounce": ("huepfer", 0.65, 60, 1, 1, "Springt 1/3/5/7-mal am Boden ab, Explosion jedes Mal"),
    "bound": ("huepfer", 0.65, 60, 1, 1, "Hopst über den Boden weiter, explodiert bei jedem Hopser"),
    "bounsplode": ("huepfer", 0.7, 60, 1, 1, "Hüpft und explodiert dabei mehrfach"),
    "bounstrike": ("huepfer", 0.7, 60, 1, 1, "Beim Aufschlag springen weitere Hüpfgeschosse heraus"),
    "superball": ("huepfer", 0.2, 15, 1, 1, "Wiki: Flummi springt 5x (125 %) bzw. 7x (105 %) und wird dabei schneller, prallt auch vom Bildrand zurück, Explosion erst am Ende (0/3)"),
    "crazyball": ("huepfer", 0.55, 35, 1, 1, "Wiki: 9/12/mehr Bälle springen (~0,4), explodieren an einem Panzer oder in Ruhe (klein, 2–7 Schaden je Ball)"),
    "jump": ("huepfer", 0.6, 55, 1, 1, "Wiki: kurz vor dem Bodenkontakt springt ein neuer kleiner Schuss weiter nach vorn (Dreifach: 3 weitere)"),
    "ping": ("huepfer", 0.6, 50, 1, 1, "Pinger – springt hin und her"),
    "skeet": ("teilt", 0.7, 50, 1, 1, "Wirft Ziele, die zerschossen werden"),
    "roll": ("roller", 0.6, 60, 1, 1, "Rollt nach dem Aufschlag vorwärts am Boden"),
    "backroll": ("roller", 0.6, 60, 1, 1, "Rollt nach dem Aufschlag rückwärts"),
    "dualroller": ("roller", 0.6, 60, 1, 1, "Teilt sich in zwei Roller (links/rechts)"),
    "sawblade": ("roller", 0.6, 45, 1, 1, "Sägeblatt rollt über den Boden und schneidet"),
    "train": ("roller", 0.55, 60, 1, 1, "Zug fährt am Boden entlang"),
    "batterram": ("ballistik", 0.6, 45, 1, 1, "Wiki: KEIN Roller – ab dem Scheitelpunkt ~4,9-fache Schwerkraft (landet bei ~3/4 der Weite); Doppel = springt noch einmal"),
    "bumper": ("ballistik", 0.5, 50, 0.97, 1.2, "Bumper Bombs/Array/Assault – p403: Bogen an 054549/141044/013826 gemessen, ~10 % höher als ein normaler Schuss"),
    "dig": ("graber", 0.45, 40, 1, 1, "Gräbt ein Loch in den Boden"),
    "drill": ("graber", 0.55, 60, 1, 1, "Bohrt sich in den Boden, Explosion unten"),
    "tunnel": ("graber", 0.5, 55, 1, 1, "Tunnelt durch den Boden weiter"),
    "penetrate": ("graber", 0.3, 45, 1, 1, "Wiki: kein Schaden beim Aufschlag; springt, jeder Sprung schickt einen Tunneler gespiegelt in den Boden – nur auf flachem Boden brauchbar"),
    "bfg": ("ballistik", 0.5, 110, 1.02, 2.26, "BFG – p399: Form an 003545/071003/074304 neu gemessen (0,9/2,0 -> 1,02/2,26; flog unter dem Strich durch, 0 XP); große Kugel; Wiki: langsamer, landet etwas kürzer, DOPPELT vom Wind betroffen (vorher Wind 0 = falsch); Form 0,9 gemessen"),
    "snipe": ("gerade", 0.55, 25, 1.0, 1.0, "Sniper – fliegt laut Flugspur wie ein normaler Schuss (Bogen), nicht gerade"),
    "laserbeam": ("gerade", 0.35, 25, 0.0, 0.0, "Wiki: Strahl gerade in Rohrrichtung, geht DURCH Gelände, unendliche Reichweite (Gelände-Stopp im Modell falsch)"),
    "through": ("gerade", 0.5, 30, 0.0, 0.0, "Muskete/Donnerbüchse – p394: 8/12 Kugeln schnurgerade ohne Schwerkraft und Wind (Flugbilder 011011, 101028, 113607, 134247)"),
    "horizon": ("ballistik", 0.45, 90, 1, 1, "Wiki: fliegt NORMAL (vorher als gerader Strahl ohne Schwerkraft geführt); Aufschlag = 5 Explosionen je Seite waagerecht; Feger: 2 Geschosse waagerecht durch alles in Aufschlaghöhe"),
    "godrays": ("luft", 0.5, 40, 1, 1, "Strahlen von oben"),
    "tangent": ("gerade", 0.4, 30, 1.0, 1.0, "Tangentenschuss – Kugel fliegt laut Flugspur normal im Bogen, Strahlen quer dazu"),
    "air": ("luft", 0.75, 70, 1, 1, "Markierung schießen, dann Bomben von oben auf die Stelle"),
    "area": ("luft", 0.7, 80, 1, 1, "Flächenangriff auf die getroffene Stelle"),
    "carpetbomb": ("luft", 0.75, 80, 1, 1, "Bombenteppich über der Stelle"),
    "fighter": ("luft", 0.7, 70, 1, 1, "Kampfjet greift die Stelle an"),
    "drone": ("wesen", 0.55, 0, 1, 1, "Wiki: fliegt bis zum Scheitel, schießt dann auf einen ZUFÄLLIGEN Gegner (durch Gelände) – Zielen fast egal"),
    "chopper": ("luft", 0.65, 60, 1, 1, "Helikopter schießt auf die Gegend"),
    "fleet": ("mehrfach", 0.6, 55, 1, 1, "Wiki: 11/20/27/32 kleine Geschosse in Dreiecksformation, Direkttreffer je 1–5 Schaden, Radius 6 – KEIN Luftangriff; gleiche Höhe: 45° am besten"),
    "asteroid": ("mehrfach", 0.5, 55, 1, 2.0, "Wiki: 4/5 Brocken leicht gestreut, langsamer als normal, DOPPELT vom Wind betroffen; Asteroidenhagel = Leuchtkugel, Brocken von oben"),
    "rain": ("luft", 0.6, 70, 1, 1, "Regen/Hagel aus einer Wolke"),
    "money": ("spezial", 0.2, 40, 0.0, 0.0, "Wiki: Scheine fliegen GERADE in Zielrichtung (~3x Länge des Stärkebalkens), dann senkrecht herunter – Parabel-Modell passt nicht"),
    "cactus": ("luft", 0.55, 60, 1, 1, "Kakteen fallen/wachsen"),
    "spotter": ("ballistik", 0.5, 35, 1, 1, "Wiki: Aufschlag erzeugt Ring aus Stacheln, die verzögert auf den Aufschlagpunkt zulaufen (Wind wirkt) – Direkttreffer nötig"),
    "storm": ("luft", 0.6, 60, 1, 1, "Blitz schlägt ein"),
    "satellite": ("luft", 0.6, 60, 1, 1, "Satellit/UFO greift von oben an"),
    "dropper": ("ballistik", 0.65, 66, 1, 1, "Wiki: 60-Schaden-Ladung fällt am SCHEITEL senkrecht (nach Bande neuer Bogen = neue Ladung), Schuss selbst 10; Magic Shower tropft laufend"),
    "star": ("mehrfach", 0.5, 40, 1, 1, "Wiki: Sternenfeuer = 6 Sterne mit leicht verschiedener Stärke (Streuung); Sternschnuppe = Leuchtkugel, Stern landet zufällig in der Nähe"),
    "x": ("luft", 0.55, 60, 1, 1, "Angriff in X/O-Form"),
    "napalm": ("ballistik", 0.75, 80, 1, 1, "Feuer breitet sich am Boden aus"),
    "fire": ("ballistik", 0.7, 70, 1, 1, "Wiki: beim Aufschlag spritzen 12/15/15 Flammen weit umher (Direct Impact delayed) – nie näher als 260 px bei mir einschlagen"),
    "volcano": ("ballistik", 0.65, 70, 1, 1, "Vulkan bricht aus"),
    "fireworks": ("teilt", 0.65, 60, 1, 1, "Feuerwerk – mehrere Raketen"),
    "pinata": ("teilt", 0.6, 60, 1, 1, "Pinata platzt und verteilt Geschosse"),
    "jackpot": ("ballistik", 0.6, 50, 1, 1, "Wiki: Schaden wächst 25 je Sekunde Flugzeit, über 100/110/120 nur 1 Schaden – lange, aber nicht zu lange Bahnen"),
    "popcorn": ("teilt", 0.6, 55, 1, 1, "Körner poppen nacheinander auf"),
    "twink": ("teilt", 0.6, 50, 1, 1, "Funken verteilen sich"),
    "sunburst": ("teilt", 0.6, 55, 1, 1, "Strahlenförmige Salve"),
    "fountain": ("teilt", 0.55, 55, 1, 1, "Sprüht Geschosse wie ein Brunnen"),
    "waterballoons": ("teilt", 0.6, 55, 1, 1, "Wasserbomben"),
    "snow": ("ballistik", 0.6, 55, 1, 1, "Schneeball"),
    "rock": ("huepfer", 0.75, 60, 1, 1, "Wiki: springt 4/6/6x, JEDER Sprung macht Schaden (20>16>12>10 …), Gelände bleibt heil, Explosion nach dem letzten"),
    "banana": ("teilt", 0.65, 55, 1, 1, "Banane zerfällt in Stücke"),
    "stickybomb": ("ballistik", 0.55, 60, 1, 1, "Wiki: Haftbombe klebt, explodiert nach 2 s (Radius 50 PU); Minenleger hüpft 5x und legt Minen; Haftbomben-Regen = Leuchtkugel"),
    "rapid": ("mehrfach", 0.8, 45, 1, 1, "Schnellfeuer-Salve"),
    "needle": ("mehrfach", 0.7, 35, 1, 1, "Nadeln in schneller Folge"),
    "pinpoint": ("luft", 0.3, 25, 1, 1, "Wiki: Leuchtkugel – wo sie liegen bleibt, fallen 15/20/25 Nadeln fast senkrecht (Wind!), winziger Radius, nur Bodenkontakt zählt"),
    "salt": ("mehrfach", 0.6, 40, 1, 1, "Streut viele kleine Körner"),
    "throwstar": ("mehrfach", 0.65, 40, 1, 1, "Wurfsterne"),
    "arrow": ("ballistik", 0.55, 22, 1, 1, "Wiki: Pfeil trifft nur direkt (kein Radius, nur Nachbrennen mit kleinem Radius), wird verzögert abgeschossen; Schaden nach Entfernung"),
    "shank": ("ballistik", 0.55, 30, 1, 1, "Messer/Dolch/Schwert – Nahkampf-Wurf"),
    "hidblade": ("ballistik", 0.55, 35, 1, 1, "Versteckte Klinge"),
    "boomerang": ("spezial", 0.55, 45, 1, 1, "Wiki: konstante Querbeschleunigung gegen die Schussrichtung (proportional zur waagerechten Startgeschwindigkeit, bei 100/45 ~500 Wind) – jetzt im Modell"),
    "hover": ("spezial", 0.5, 55, 1, 1, "Wiki: normal bis zum Scheitel, dann fast ohne Schwerkraft 0,8 s (Schwerer 1,0 s), danach Fall; je Scheitel neu (auch nach Bande)"),
    "dead": ("spezial", 0.6, 50, 1, 1, "Wiki: Totes Gewicht stoppt senkrecht über dem ersten überflogenen Gegner und fällt auf ihn (jetzt im Modell); Toter Aufstieg = unter der Erde, nicht modelliert"),
    "ghost": ("spezial", 0.5, 55, 1, 1, "Geist fliegt durch Gelände"),
    "shadow": ("spezial", 0.5, 55, 1, 1, "Schatten-Geschoss"),
    "deceiver": ("spezial", 0.45, 50, 1, 1, "Täuschende Flugbahn"),
    "spaz": ("spezial", 0.4, 50, 1, 1, "Wiki: zuckt, folgt aber einer versteckten normalen Bahn (flache Banden wirken nicht), Schaden/Radius zufällig"),
    "wander": ("spezial", 0.3, 50, 1, 1, "Wanderer – kringelt nach dem Abprall ziellos herum (Double Wanderer kam zu mir zurück, 0 XP)"),
    "geo": ("spezial", 0.5, 55, 1, 1, "Wiki: Airburst – zerplatzt in 4/6/8 Teile (je 30 Schaden, 40/35/27,5 PU), Teile fliegen in alle Richtungen, Selbstschaden"),
    "ringer": ("spezial", 0.5, 55, 1, 1, "Ringförmige Wirkung"),
    "shockwave": ("spezial", 0.5, 70, 1, 1, "Schockwelle breitet sich aus"),
    "dreidbombe": ("spezial", 0.05, 50, 0.0, 0.0, "1/2/3 Kugeln stehen fest ~140/310/500 px in Rohrrichtung und platzen dort"),
    "quake": ("spezial", 0.45, 90, 1, 1, "Erdbeben in der Nähe"),
    "static": ("spezial", 0.55, 60, 1, 1, "Störung springt auf nahe Panzer über"),
    "strobe": ("spezial", 0.5, 55, 1, 1, "Blitzlicht-Explosionen"),
    "disco": ("spezial", 0.5, 60, 1, 1, "Diskokugel schießt Strahlen"),
    "jam": ("spezial", 0.5, 60, 1, 1, "Musik-Wellen"),
    "rainbow": ("spezial", 0.3, 20, 1, 1, "Wiki: 6 Kugeln übereinander, fliegen DURCH Gelände, Schaden nur bei Panzerkontakt (winziger Radius)"),
    "yinyang": ("spezial", 0.5, 55, 1, 1, "Zwei kreisende Geschosse"),
    "moons": ("spezial", 0.3, 55, 1, 1, "Wiki: 5/9 Monde fliegen erst normal, nach ein paar Sekunden zufällig – nur kurze, schnelle Bahnen treffen"),
    "sync": ("mehrfach", 0.65, 45, 1, 1, "Wiki: 12/16 Kugeln gestreut, halten kurz vor dem Boden an und fliegen dann gemeinsam ihre normale Bahn weiter"),
    "zip": ("spezial", 0.5, 50, 1, 1, "Zickzack-Geschoss"),
    "v": ("spezial", 0.5, 50, 1, 1, "V-Formation"),
    "count": ("mehrfach", 0.6, 40, 1, 1, "Wiki: Salven 1, 2, 3 (… 6) Kugeln nacheinander auf der normalen Bahn, 45° bündelt sie (vorher fälschlich ‚Countdown‘)"),
    "kamikaze": ("spezial", 0.3, 80, 1, 1, "Wiki: Leuchtkugel; danach schießt ein Flugzeug 8/12 Kugeln (je 15) auf den Boden, beginnend ~45 PU auf MEINER Seite der Kugel, und stürzt dann selbst ab (50, großer Krater) – NICHT der eigene Panzer"),
    "rampage": ("spezial", 0.4, 60, 1, 1, "Wut-Angriff"),
    "magnet": ("spezial", 0.4, 50, 1, 1, "Magnete ziehen an"),
    "blackhole": ("spezial", 0.4, 90, 1, 1, "Schwarzes Loch zieht Geschosse/Panzer an"),
    "portal": ("ballistik", 0.5, 60, 1, 1, "Wiki: Portal Gun/ASHPD – über dem Aufschlag entstehen 2 Portale, ein Würfel beschleunigt darin und schlägt DORT ein (Radius 40 PU, 50/60 Schaden, Selbstschaden ja); vorher fälschlich ‚teleportiert, kein Schaden‘"),
    "beacon": ("spezial", 0.3, 50, 1, 1, "Leuchtfeuer"),
    "chance": ("spezial", 0.3, 50, 1, 1, "Glücksklee – Zufall"),
    "pixel": ("ballistik", 0.75, 40, 1, 1, "Wiki: einfacher Aufschlag, 35/40/45 Schaden, Radius 40 PU"),
    "jack": ("spezial", 0.5, 55, 1, 1, "Kürbislaterne"),
    "skel": ("spezial", 0.5, 50, 1, 1, "Schädel/Skelett"),
    "turret": ("wesen", 0.4, 40, 1, 1, "Stellt Geschütze auf, die selbst schießen"),
    "summon": ("wesen", 0.35, 40, 1, 1, "Beschwört Helfer"),
    "minion": ("ballistik", 0.6, 30, 1, 1, "Wiki: 2+2 (3+3) Roller laufen zum Punkt, wo ein normaler Schuss landet – zielen wie Aufschlag"),
    "chicken": ("wesen", 0.4, 45, 1, 1, "Hähnchen fliegen/laufen"),
    "cat": ("ballistik", 0.7, 45, 1, 1, "Wiki: Katze/Super-Katze = einfacher Aufschlag 40/55 Schaden; Kätzchen = 10 kleine im Schnellfeuer"),
    "frog": ("huepfer", 0.5, 30, 1, 1, "Wiki: viele kleine springen ein wenig, explodieren (früher bei Panzerkontakt), Schaden nach Strecke"),
    "fish": ("wesen", 0.4, 45, 1, 1, "Fische springen"),
    "spider": ("wesen", 0.4, 45, 1, 1, "Spinnen krabbeln zu Gegnern"),
    "snake": ("wesen", 0.4, 45, 1, 1, "Schlange kriecht über den Boden"),
    "gull": ("wesen", 0.4, 45, 1.02, 2.0, "Möwe fliegt im Bogen mit DOPPELTEM Wind (p438, Schießstand, 8 Schüsse) und wirft unterwegs Eier ab"),
    "madbirds": ("wesen", 0.4, 45, 1, 1, "Wütende Vögel"),
    "hive": ("wesen", 0.45, 45, 1, 1, "Bienen suchen Gegner"),
    "travel": ("wesen", 0.4, 45, 1, 1, "Reisende wandern"),
    "witch": ("wesen", 0.4, 35, 1, 1, "Wiki: Direkttreffer (Radius 35 PU), Hexe(+2 Besen, +2 Geister) folgt versteckter normaler Bahn – flache Banden wirken nicht, Selbstschaden ja"),
    "mole": ("wesen", 0.25, 45, 1, 1, "Wiki: beim Aufschlag Tunneler in ZUFÄLLIGEM Winkel, Hügel-Explosion wo er herauskommt – kaum planbar"),
    "build": ("gelaende", 0.05, 0, 1, 1, "Baut Gelände auf – kein Schaden"),
    "terra": ("gelaende", 0.05, 0, 1, 1, "Ebnet/baut Wände – kein Schaden"),
    "bulge": ("gelaende", 0.05, 0, 1, 1, "Schüttet Erde auf"),
    "partition": ("gelaende", 0.05, 0, 1, 1, "Zwischenwand"),
    "sprout": ("gelaende", 0.2, 30, 1, 1, "Pflanze wächst"),
    "palm": ("gelaende", 0.25, 40, 1, 1, "Palme wächst und wirft Kokosnüsse"),
    "flower": ("gelaende", 0.2, 30, 1, 1, "Blume wächst"),
    "spike": ("gelaende", 0.4, 40, 1, 1, "Dornen aus dem Boden"),
    "quicksand": ("gelaende", 0.1, 45, 1, 1, "Treibsand – fliegt durch Panzer, wirkt nur am Boden, läuft Hänge hinab"),
    "stream": ("gelaende", 0.3, 50, 1, 1, "Wasserstrom"),
    "shell": ("mehrfach", 0.7, 55, 1, 1, "Schockpanzer-Trio"),
    "botherer": ("spezial", 0.6, 55, 1, 1, "Wiki: bleibt ~43 PU vor dem ersten Gegner auf der Bahn stehen, feuert 30 Kugeln auf ihn"),
    "tormentor": ("spezial", 0.6, 55, 1, 1, "Wiki: wie Botherer, 40 Kugeln"),
    "punisher": ("spezial", 0.6, 55, 1, 1, "Wiki: wie Botherer, 60 Kugeln (Gegner neben mir -> sofort gelockt, 0 XP)"),
}


@dataclass
class Waffe:
    id: str
    familie: str
    stufe: int
    en: str
    de: str
    klasse: str
    eignung: float
    splash: float
    schwerkraft: float
    wind: float
    beschreibung: str


def _norm(t: str) -> str:
    t = t.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]", "", t)


RADIUS = DATEN / "waffen_radius.tsv"


def _radien() -> dict[str, float]:
    """im Schießstand gemessene Kraterradien je Stufe (px)."""
    erg: dict[str, float] = {}
    try:
        for z in RADIUS.read_text(encoding="utf-8").splitlines():
            if z and not z.startswith("#"):
                a, b = z.split("\t")[:2]
                erg[a] = float(b)
    except Exception:
        pass
    return erg


STUFE_WIND = {"asteroid2": 1.0}

_alle: list[Waffe] | None = None


def alle() -> list[Waffe]:
    global _alle
    if _alle is None:
        _alle = []
        for zeile in BASIS.read_text(encoding="utf-8").splitlines():
            p = zeile.split("\t")
            if len(p) < 3:
                continue
            m = re.match(r"([a-z]+?)(\d*)$", p[0])
            fam, stufe = (m.group(1), int(m.group(2) or 0)) if m else (p[0], 0)
            k = FAMILIEN.get(fam, ("ballistik", 0.5, 50, 1, 1, "unbekannt – wird gelernt"))
            _rp = _radien().get(p[0])
            _sp = _rp + 8.0 if _rp else k[2] * (1 + 0.08 * stufe)
            _alle.append(Waffe(p[0], fam, stufe, p[1], p[2], k[0], k[1], _sp, k[3], STUFE_WIND.get(p[0], k[4]), k[5]))
    return _alle


def finden(name: str | None) -> Waffe | None:
    """Waffe aus dem OCR-Text der HUD-Anzeige (deutsch, evtl. mit Stufen-Ziffer/Fehlern)."""
    if not name:
        return None
    name = re.sub(r"(?i)ba11\b", "Ball", name)
    name = re.sub(r"(?i)\bxl-?(?=ball)", "XI-", name)
    if re.search(r"-\s*130$", name.strip()):
        name = "AC-130"
    voll = _norm(name.strip())
    for w in alle():
        if voll and voll in (_norm(w.de), _norm(w.en)):
            return w
    n = _norm(re.sub(r"\s+\d+$", "", name.strip()))
    if not n:
        return None
    beste, bw = None, 0.0
    for w in alle():
        for kand in (_norm(w.de), _norm(w.en)):
            if kand == n:
                return w
            if n in kand or kand in n:
                s = min(len(n), len(kand)) / max(len(n), len(kand))
            else:
                s = sum(1 for a, b in zip(n, kand) if a == b) / max(len(n), len(kand))
            if s > bw:
                beste, bw = w, s
    if bw < 0.7 and len(n) >= 6:
        import difflib
        for w in alle():
            for kand in (_norm(w.de), _norm(w.en)):
                _r = difflib.SequenceMatcher(None, n, kand).ratio()
                if _r >= 0.8 and _r > bw:
                    beste, bw = w, _r
    return beste if bw >= 0.7 else None


def lern_daten() -> dict:
    try:
        return json.loads(LERNEN.read_text(encoding="utf-8"))
    except Exception:
        return {}


def lernen(waffe_id: str, getroffen: bool, xp: int | None = None) -> None:
    d = lern_daten()
    e = d.setdefault(waffe_id, {"schuesse": 0, "treffer": 0, "xp": 0})
    e["schuesse"] += 1
    e["treffer"] += int(bool(getroffen))
    if xp:
        e["xp"] += min(80, int(xp))
    DATEN.mkdir(parents=True, exist_ok=True)
    tmp = LERNEN.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(LERNEN)


def nachlernen(waffe_id: str, war_treffer: bool, plus_xp: int) -> None:
    """XP kamen erst nach dem Lesen an (Anzeige zählt verspätet hoch): letzten Schuss nachträglich korrigieren."""
    d = lern_daten()
    e = d.get(waffe_id)
    if not e:
        return
    if not war_treffer:
        e["treffer"] = min(e["schuesse"], e["treffer"] + 1)
    e["xp"] += int(plus_xp)
    tmp = LERNEN.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(LERNEN)


def p_treffer(w: Waffe) -> float:
    """Trefferwahrscheinlichkeit: Eignung mit Lernerfahrung gemischt (Quote zählt mehr, je öfter geschossen)."""
    prior = 0.55 + 0.4 * (w.eignung - 0.55)
    wi = wiki_info(w)
    if wi:
        prior += {"roller": 0.05, "flare": -0.05, "durch": -0.10, "gerade": -0.15}.get(wi[2], 0.0)
    _ld = lern_daten()
    try:
        from . import waffen_db
        _ft, _fs = waffen_db.familien_quote(w, _ld)
        if _fs:
            prior = (prior * 6.0 + _ft) / (6.0 + _fs)
    except Exception:
        pass
    e = _ld.get(w.id)
    if not e or e["schuesse"] < 2:
        return max(0.05, prior)
    quote = e["treffer"] / e["schuesse"]
    g = min(1.0, e["schuesse"] / 10)
    return max(0.05, (1 - g) * prior + g * quote)


WIKI = DATEN / "wiki_waffen.tsv"
PX_JE_PU = 2.2
_wiki: dict | None = None


def _wn(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower().replace("&", "and"))


def wiki_info(w: Waffe):
    """(Potenzial, Radius PU oder None, Flugart) aus dem Wiki, None wenn unbekannt."""
    global _wiki
    if _wiki is None:
        _wiki = {}
        try:
            for z in WIKI.read_text(encoding="utf-8").splitlines():
                if z.startswith("#") or not z.strip():
                    continue
                p = z.split("|")
                if len(p) >= 4:
                    _wiki[_wn(p[0])] = (float(p[1] or 0), float(p[2]) if p[2].strip() else None, p[3].strip())
        except Exception:
            pass
    return _wiki.get(_wn(w.en))


def potenzial(w: Waffe, abstand_px: float | None = None, n_gegner: int = 1) -> float:
    """Schaden auf die Lage bezogen: Nahkampfwaffen außer Reichweite fast wertlos, Fernwaffen (Scharfschütze &
    Co., Schaden wächst mit der Strecke) bei kurzem Abstand schwächer, Erdbeben & Co. treffen alle Gegner,
    Heiltränke/Selbstzünder = kein Schaden am Gegner."""
    wi = wiki_info(w)
    if not wi:
        return 40.0
    pot, pu, flug = wi
    if flug in ("heilt", "selbst"):
        return 0.0
    if flug == "global":
        return pot * max(1, n_gegner)
    reich_f = 1.0
    if abstand_px is not None:
        if flug == "nah":
            reich = (pu or 60.0) * PX_JE_PU + 40.0
            if abstand_px > reich:
                reich_f = 0.15
        elif flug == "fern":
            pot *= 0.4 + 0.6 * min(1.0, abstand_px / 900.0)
    return 5.0 * xp_je_treffer(w, pot) * reich_f


def xp_je_treffer(w: Waffe, pot: float) -> float:
    """erwartete XP je Treffer – Modell aus dem Schaden, mit der eigenen Erfahrung der Waffe gemischt."""
    modell = 6.5 + 0.075 * max(0.0, pot)
    e = lern_daten().get(w.id) if w is not None else None
    tr = int((e or {}).get("treffer", 0))
    if tr <= 0:
        return modell
    gelernt = min(45.0, float(e.get("xp", 0)) / tr)
    return (5.0 * modell + tr * gelernt) / (5.0 + tr)


_gem: dict | None = None


def gemessen(wid: str, abstand_px: float) -> float | None:
    """im Schießstand mit Wind gemessener Schaden je Schuss (Treffer x Schaden) in der nächsten Entfernung
    (nah ~350, mittel ~620, weit ~970 px). None = nicht gemessen."""
    global _gem
    if _gem is None:
        _gem = {}
        try:
            for z in (DATEN / "waffen_schaden.tsv").read_text(encoding="utf-8").splitlines():
                t = z.split("\t")
                if z.startswith("#") or len(t) < 11:
                    continue
                _gem[t[0]] = [(float(t[i + 1] or 0) / float(t[i]) * float(t[i + 2] or 0)) if float(t[i] or 0) > 0 else None
                              for i in (2, 5, 8)]
        except Exception:
            pass
    v = _gem.get(wid)
    if not v:
        return None
    i = 0 if abstand_px < 480 else 1 if abstand_px < 800 else 2
    return next((v[j] for j in sorted(range(3), key=lambda j: abs(j - i)) if v[j] is not None), None)


_bande: dict | None = None


def bande_quote(wid: str):
    """(gezielte Schüsse, Treffer) dieser Waffe im Schießstand mit Banden, None = nicht gemessen."""
    global _bande
    if _bande is None:
        _bande = {}
        try:
            for z in (DATEN / "waffen_bande.tsv").read_text(encoding="utf-8").splitlines():
                t = z.split("\t")
                if not z.startswith("#") and len(t) >= 4:
                    _bande[t[0]] = (int(t[1]), int(t[2]))
        except Exception:
            pass
    return _bande.get(wid)


def wert(w: Waffe, abstand_px: float | None = None, n_gegner: int = 1) -> float:
    """Erwarteter Schaden = Trefferchance x lagebezogenes Potenzial."""
    return p_treffer(w) * potenzial(w, abstand_px, n_gegner)


WIKI_FLUG = DATEN / "wiki_flug.tsv"
_flug: dict | None = None


def wiki_typ(w: Waffe | None) -> str:
    """Wiki-Typ der Stufe (z. B. „Flares“, „Airburst / Direct Impact“, „Enemy Impact“), "" wenn unbekannt."""
    global _flug
    if w is None:
        return ""
    if _flug is None:
        _flug = {}
        try:
            for z in WIKI_FLUG.read_text(encoding="utf-8").splitlines():
                if z.startswith("#") or not z.strip():
                    continue
                p = z.split("|")
                _flug[_wn(p[0])] = p[1] if len(p) > 1 else ""
        except Exception:
            pass
    return _flug.get(_wn(w.en), "")


def ist_flare(w: Waffe | None) -> bool:
    """Leuchtkugel: Markierung springt nach dem Aufschlag weiter, Angriff kommt erst, wo sie liegen bleibt."""
    if w is not None and w.familie in ("satellite", "carpetbomb", "kamikaze"):
        return True
    if w is not None and (w.id == "snow1" or w.familie == "bounstrike"):
        return True
    if w is not None and (w.id in ("nade0", "nade1", "nade2") or w.familie in ("waterballoons", "popcorn", "shrap")):
        return False
    t = wiki_typ(w).lower()
    if not t or "bounce" in t or "roller" in t:
        return False
    return t.startswith("flare")
