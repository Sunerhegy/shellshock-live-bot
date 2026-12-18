"""Overlay-Daten – was der Bot erkannt und berechnet hat, als JSON für overlay_fenster.py.

„baue mir ein Overlay ein, das zeigt, was erkannt wird, was errechnet wird bzw. wie die Schussbahn
gedacht war, so kann ich besser nach Fehlern schauen“. Der Bot schreibt bei jedem Schuss daten/overlay.json
(atomar), das Overlay-Fenster liest die Datei und zeichnet sie über das Spiel.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent
PFAD = BASIS / "daten" / "overlay.json"
_stand: dict = {}
_proz = None


def _f(v):
    try:
        v = float(v)
        return None if math.isnan(v) else round(v, 1)
    except Exception:
        return None


def _schreiben() -> None:
    try:
        tmp = PFAD.with_suffix(".tmp")
        tmp.write_text(json.dumps(_stand, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, PFAD)
    except Exception:
        pass


def plan(lage, feld, w, plan, winkel, staerke, modell: str = "", wiki_typ: str = "") -> None:
    """Erkennung + Plan zum Zeitpunkt des Schusses festhalten."""
    global _stand
    try:
        boden = [_f(feld.boden[x]) for x in range(0, len(feld.boden), 3)]
        namen = [getattr(g, "name", "") or "" for g in lage.gegner]
        d = {
            "t": time.time(),
            "breite": lage.breite, "hoehe": lage.hoehe, "hud_y": lage.hud_y,
            "boden_schritt": 3, "boden": boden,
            "ich": [_f(feld.ich[0]), _f(feld.ich[1])] if lage.ich is not None else None,
            "gegner": [[_f(x), _f(y), namen[i] if i < len(namen) else ""] for i, (x, y) in enumerate(feld.ziele)],
            "kreise": [[_f(a) for a in k] for k in feld.kreise],
            "striche": [[_f(a) for a in s] for s in feld.striche],
            "loecher": [[_f(a) for a in l] for l in feld.loecher],
            "portale": [[_f(a) for a in p] for p in feld.portale],
            "mal": [[_f(a) for a in m] for m in feld.mal],
            "bonus": [[_f(a) for a in b] for b in feld.bonus],
            "boden_kisten": [[_f(q[0]), _f(q[1]), q[2], bool(q[3])] for q in getattr(lage, "boden_kisten", [])],
            "wind": lage.wind, "waffe": lage.waffe or "?", "waffe_de": (w.de if w else None),
            "wiki_typ": wiki_typ, "modell": modell,
            "winkel": _f(winkel), "staerke": _f(staerke),
            "plan": None, "ergebnis": None,
        }
        if plan is not None:
            ziel = plan.ziel
            d["plan"] = {
                "bahn": [[_f(x), _f(y)] for x, y in plan.bahn],
                "ziel": ziel,
                "ziel_name": (namen[ziel] if 0 <= ziel < len(namen) else ""),
                "wert": _f(plan.bewertung), "abpraller": plan.abpraller,
                "haertetest": plan.robust // 100, "nachbarn": plan.robust % 100,
                "extras": plan.extras, "direkt": plan.direkt,
                "ende": [_f(a) for a in plan.ende] if getattr(plan, "ende", None) else None,
            }
        try:
            from . import schaden
            d["schaden"] = schaden.schaetzen(feld, w, plan)
        except Exception:
            d["schaden"] = None
        try:
            from . import physik, vorstellung
            if plan is not None:
                d["modell"] = getattr(plan, "modell", None) or modell
                d["vorstellung"] = vorstellung.bauen(feld, physik.laden(), w, plan, plan.winkel, plan.staerke,
                                                     float(lage.wind or 0), getattr(plan, "rechnung", None))
        except Exception as ex:
            d["vorstellung_fehler"] = repr(ex)[:200]
        _stand = d
        _schreiben()
    except Exception:
        pass


def ergebnis(text: str) -> None:
    """Ergebnis des Schusses (XP) nachtragen."""
    if not _stand:
        return
    _stand["ergebnis"] = text
    _stand["t_ergebnis"] = time.time()
    _schreiben()


def flug(punkte, text: str | None = None) -> None:
    """echten Flug aus der Aufnahme dazulegen (grüne Punkte neben der geplanten weißen Bahn)."""
    if not _stand:
        return
    _stand["echt"] = [[round(a), round(b)] for a, b, *_ in punkte[::max(1, len(punkte) // 700)]]
    if text:
        _stand["genau"] = [text]
    _schreiben()


def laeuft() -> bool:
    return _proz is not None and _proz.poll() is None


def starten() -> None:
    """Overlay-Fenster als eigenen Prozess starten (ohne Konsole); endet von selbst, wenn der Bot endet."""
    global _proz
    if _proz is not None and _proz.poll() is None:
        return
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    try:
        _proz = subprocess.Popen([str(pyw if pyw.exists() else exe), str(Path(__file__).with_name("overlay_fenster.py")),
                                  str(os.getpid())], cwd=str(BASIS), creationflags=0x08000000)
    except Exception:
        _proz = None


def stoppen() -> None:
    global _proz
    try:
        if _proz is not None and _proz.poll() is None:
            _proz.terminate()
    except Exception:
        pass
    _proz = None
