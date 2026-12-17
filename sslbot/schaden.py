"""erwarteter Schaden je Gegner für einen geplanten Schuss.

Grundlage sind eigene Messungen aus dem Schießstand (daten/schaden_modell.json: {waffen-id: [Anzahl, mittlerer Schaden]}),
sonst die Waffen-Datenbank. Explosionen aus einem Stück geben im ganzen Radius ihren vollen Schaden, Waffen mit vielen
Teilen im Mittel nur einen Teil davon. Regen von oben kommt nicht an, wenn eine Bande über dem Gegner liegt.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import waffen_db

BASIS = Path(__file__).resolve().parent.parent
PFAD = BASIS / "daten" / "schaden_modell.json"
HIMMEL = {"air", "asteroid", "beacon", "bounstrike", "carpetbomb", "cat", "godrays", "pinpoint", "rain", "acidrain",
          "satellite", "star", "storm", "stickybomb", "kamikaze", "zweitausendzwoelf"}
PUNKT = {"satellite", "star", "storm", "godrays"}
ANTEIL = {("parabel", True): 0.28, ("leuchtkugel", True): 0.40, ("gerade", True): 0.5, ("durch_gelände", True): 0.32}
_tab = None


def tabelle() -> dict:
    global _tab
    if _tab is None:
        try:
            _tab = json.loads(PFAD.read_text(encoding="utf-8"))
        except Exception:
            _tab = {}
    return _tab


def grundschaden(w, basis=None) -> float:
    """mittlerer Schaden eines Treffers: Messung (ab 3 Treffern voll, darunter gemischt) und Datenbank"""
    f = waffen_db.info(w) or {}
    teilt = bool(f.get("teilung")) or (w.klasse == "teilt")
    g = float(f.get("schaden_max") or 40.0) * ANTEIL.get((f.get("flug"), teilt), 0.9 if teilt else 1.0)
    n, m = basis if basis is not None else tabelle().get(w.id, (0, 0.0))
    return (min(n, 3) * float(m) + (3 - min(n, 3)) * g) / 3.0


def himmel_frei(feld, x: float, y: float, oben: float = -1e9, halb: float = 24.0) -> float:
    """Anteil der Spalten über (x, y), in denen zwischen der Höhe `oben` und dem Panzer keine Bande liegt (0..1)"""
    xs = x + np.linspace(-halb, halb, 9)
    zu = np.zeros(9, bool)
    for x1, y1, x2, y2 in feld.striche:
        lo, hi = min(x1, x2) - 4.0, max(x1, x2) + 4.0
        u = np.clip((xs - x1) / (x2 - x1), 0.0, 1.0) if abs(x2 - x1) > 1e-6 else np.zeros(9)
        sy = y1 + u * (y2 - y1)
        zu |= (xs >= lo) & (xs <= hi) & (sy < y - 15.0) & (sy > oben)
    for kx, ky, kr in feld.kreise:
        zu |= (np.abs(xs - kx) < kr) & (ky < y - 15.0) & (ky + kr > oben)
    return float(1.0 - zu.mean())


def schaetzen(feld, w, plan, basis=None) -> dict | None:
    """{'gegner': [Schaden je Gegner, wenn der Schuss wie geplant fliegt], 'ich': eigener Schaden, 'chance': 0..1,
    'sperre': [Bande schirmt den Gegner von oben ab]}"""
    if w is None or plan is None or not plan.bahn:
        return None
    f = waffen_db.info(w) or {}
    teilt = bool(f.get("teilung")) or w.klasse == "teilt"
    r = max(float(f.get("radius_px") or 0.0), float(w.splash or 0.0), 30.0)
    r = min(r, 170.0)
    d0 = grundschaden(w, basis)
    himmel = w.familie in HIMMEL
    regen = (w.familie == "dropper" and w.stufe >= 1) or w.familie == "gull"
    ex, ey = plan.ende if plan.ende else plan.bahn[-1]
    bahn = np.asarray([q[:2] for q in plan.bahn], float)
    mal = 3.0 if "x3" in (plan.extras or "") else 2.0 if "x2" in (plan.extras or "") else 1.0

    def einer(gx, gy, ziel):
        if regen:
            h = np.abs(bahn[:, 0] - gx) < 35.0
            h &= bahn[:, 1] < gy - 25.0
            if not h.any():
                return 0.0, 1.0
            frei = himmel_frei(feld, gx, gy, float(bahn[h, 1].max()) - 5.0)
            return d0 * frei, frei
        dx, dy = abs(ex - gx), abs(ey - gy)
        if himmel:
            frei = himmel_frei(feld, gx, gy)
            if w.familie in PUNKT:
                frei = min(frei, himmel_frei(feld, ex, ey, halb=8.0))
            d, rr = (dx if dy < 60.0 else float(np.hypot(dx, dy))), max(r, 45.0)
        else:
            frei, d, rr = 1.0, float(np.hypot(dx, dy)), r + 12.0
        if ziel and plan.direkt:
            d = 0.0
        if teilt or himmel:
            g = max(0.0, min(1.0, 1.35 - d / rr))
        else:
            g = float(np.clip((rr + 10.0 - d) / 20.0, 0.0, 1.0))
        if ziel and plan.bewertung >= 10 and not himmel:
            g = max(g, 0.6)
        return d0 * g * frei, frei

    erg = [einer(gx, gy, i == plan.ziel) for i, (gx, gy) in enumerate(feld.ziele)]
    hart = max(0, plan.robust) // 100
    return {"gegner": [round(a * mal) for a, _ in erg], "sperre": [b < 0.5 for _, b in erg],
            "ich": round(einer(feld.ich[0], feld.ich[1], False)[0]) if not regen else 0,
            "chance": min(0.97, 0.45 + 0.13 * hart)}


def nutzen(feld, w, plan, hp=None) -> dict | None:
    """(„den besten Schuss auf den sinnvollsten Gegner errechnen“): erwarteter Schaden über alle Gegner,
    je Gegner höchstens sein restliches Leben; eigener Schaden wird abgezogen. kills = Gegner, die der Schuss erledigt."""
    s = schaetzen(feld, w, plan)
    if not s:
        return None
    hp = hp if hp and len(hp) == len(s["gegner"]) else [None] * len(s["gegner"])
    summe = sum(min(d, h) if h is not None else d for d, h in zip(s["gegner"], hp))
    kills = sum(1 for d, h in zip(s["gegner"], hp) if h is not None and d >= 1.1 * h and d > 0)
    return {"schaden": max(0.0, float(summe) - float(s["ich"])), "kills": kills, "gegner": s["gegner"],
            "ich": s["ich"], "sperre": s["sperre"]}
