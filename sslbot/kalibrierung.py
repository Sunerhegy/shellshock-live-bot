"""beim Start prüfen, wie groß ShellShock ist, damit Klicks überall sitzen – Lobby, Waffenliste,
Overcharge – auch auf anderen Bildschirmen.

1. `Fenster.normalgroesse()` bringt das Fenster auf die größte passende Größe im gemessenen Seitenverhältnis.
2. Hier: bekannte Beschriftungen suchen (Menü, Lobby oder Runde) und ihre Lage mit der gemessenen vergleichen.
   Bleibt ein Rest, gleicht `Fenster.kalib` ihn aus; passt es gar nicht, steht der Grund im Log.
"""
from __future__ import annotations

import numpy as np

from . import ocr
from .fenster import BASIS_B, BASIS_H, Fenster

PUNKTE: dict[str, dict[str, tuple[int, int]]] = {'im_spiel': {'ZUM CHATTEN ENTER DRÜCKEN': (1446, 1238),
                  'VERLASSEN': (1740, 1284),
                  'WAFFEN': (724, 1246),
                  'ITEMS': (446, 1286)},
     'lobby': {'VERLASSEN': (1546, 176),
               'Spieler': (1217, 676),
               'Wind': (1216, 738),
               'Schussart': (1217, 771),
               'Nur Freunde': (1218, 803),
               'Ranked': (1218, 836),
               'Zugdauer': (1217, 870),
               'Starting Weapons': (1217, 904),
               'Schussbahn': (1217, 934),
               'Items': (1218, 967),
               'Max. Levelunterschied': (1218, 999),
               'Waffenstufe wählen': (1216, 1032),
               'Zahnräder wetten': (1218, 1064)},
     'hauptmenue': {'MEHRSPIELER': (190, 842),
                    'EINZELSPIELER': (190, 910),
                    'SCHIEßSTAND': (190, 978),
                    'BESTENLISTEN': (190, 1046),
                    'COMMUNITY': (190, 1114),
                    'OPTIONEN': (190, 1182),
                    'BEENDEN': (190, 1250)}}
TOLERANZ = 7.0
GRENZE = 60.0


def _normal(t: str) -> str:
    return ocr.normal(t)


def messen(zeilen, zustand: str) -> list[tuple[str, float, float, float, float]]:
    """Gefundene Prüfpunkte: (Name, soll x, soll y, ist x, ist y) in Basis-Pixeln."""
    aus = []
    for name, (sx, sy) in PUNKTE.get(zustand, {}).items():
        n = _normal(name)
        k = [(abs(z.x - sx) + abs(z.y + z.h / 2 - sy), z) for z in zeilen if _normal(z.text) == n]
        if k:
            d, z = min(k, key=lambda q: q[0])
            if d <= 2 * GRENZE:
                aus.append((name, float(sx), float(sy), z.x, z.y + z.h / 2))
    return aus


def _weg(p) -> float:
    return max(max(abs(q[3] - q[1]), abs(q[4] - q[2])) for q in p)


def anpassen(p) -> tuple[tuple[float, float, float, float], float]:
    """ist = a*soll + b je Achse (kleinste Quadrate; ohne genug Abstand nur Verschiebung) und größter Rest danach."""
    q = np.array([z[1:] for z in p], float)
    aus, rest = [], 0.0
    for s, i in ((q[:, 0], q[:, 2]), (q[:, 1], q[:, 3])):
        if len(s) >= 3 and s.max() - s.min() > 250:
            a, b = np.polyfit(s, i, 1)
        else:
            a, b = 1.0, float(np.median(i - s))
        rest = max(rest, float(np.abs(a * s + b - i).max()))
        aus += [float(a), float(b)]
    return tuple(aus), rest


def kalibrieren(f: Fenster, zustand_fn, log) -> bool | None:
    """True = passt (oder ausgeglichen), False = passt nicht, None = gerade kein brauchbares Bild (später noch einmal)."""
    geaendert = f.normalgroesse()
    f.kalib = (1.0, 0.0, 1.0, 0.0)
    img = f.bild()
    if img is None:
        return None
    zeilen = ocr.lesen(img)
    zu = zustand_fn(zeilen)
    p = messen(zeilen, zu)
    if f.lage == "menue" and zu in PUNKTE:
        best = (_weg(p) if len(p) >= 3 else 1e9, f.anker, img, zeilen, p)
        for anker in ("lr", "mitte"):
            if anker == best[1]:
                continue
            f.anker = anker
            i2 = f.bild()
            if i2 is None:
                continue
            z2 = ocr.lesen(i2)
            p2 = messen(z2, zu)
            if len(p2) >= 3 and _weg(p2) < best[0]:
                best = (_weg(p2), anker, i2, z2, p2)
        _, f.anker, img, zeilen, p = best
        f.anker_je[zu] = f.anker
    if len(p) < 3:
        return None
    w, h = f.echte_groesse()
    (_, _, mb, mh), _ = f.bildschirm()
    wo = f"Spielfenster {w}x{h} auf Bildschirm {mb}x{mh}" + (" (Größe angepasst)" if geaendert else "")
    format_ok = abs((w / h) / (BASIS_B / BASIS_H) - 1) <= 0.01
    if not format_ok:
        wo += f" (Vollbild/anderes Format, umgerechnet: {f.lage}" + (f", Menü hängt {'in der Mitte' if f.anker == 'mitte' else 'links/rechts'}" if f.lage == "menue" else "") + ")"
    weg = max(max(abs(q[3] - q[1]), abs(q[4] - q[2])) for q in p)
    if weg <= TOLERANZ:
        log("info", f"{wo}: kalibriert, {len(p)} Prüfpunkte sitzen (größte Abweichung {weg:.0f} px)")
        return True
    if not format_ok:
        schlimm = max(p, key=lambda q: abs(q[3] - q[1]) + abs(q[4] - q[2]))
        log("warn" if weg > 3 * TOLERANZ else "info",
            f"{wo}: {len(p)} Prüfpunkte, größte Abweichung {weg:.0f} px ({schlimm[0]})")
        return weg <= 3 * TOLERANZ
    k, rest = anpassen(p)
    if rest <= TOLERANZ and 0.9 < k[0] < 1.1 and 0.9 < k[2] < 1.1:
        f.kalib = k
        log("info", f"{wo}: kalibriert, Abweichung von {weg:.0f} px ausgeglichen ({len(p)} Prüfpunkte, Rest {rest:.0f} px)")
        return True
    schlimm = max(p, key=lambda q: abs(q[3] - q[1]) + abs(q[4] - q[2]))
    log("warn", f"{wo}: Klickpunkte passen nicht ({schlimm[0]} liegt {weg:.0f} px daneben"
                + ("" if format_ok else ", falsches Seitenverhältnis") + "). Bitte melden (Bildschirmgröße und Modus) oder das Spiel im Fenstermodus starten.")
    return False
