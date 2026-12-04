"""Waffen-Datenbank je Spiel-Kennung (Familie + Stufe), wie die Waffe fliegt, wann/wo sie wie viel
Schaden macht, ob und wann sie sich teilt, ob sie rollt/springt und ob der Aufschlag selbst Schaden macht.

Gebaut von werkzeug/waffen_db_bauen.py aus Wiki-Rohtext (daten/wiki_roh.json), Spieldaten, Planer-Konstanten,
eigener Statistik und Beobachtungen (daten/waffen_beobachtet.json) -> daten/waffen_db.json.
Statistik wird hier immer LIVE aus daten/waffen_lernen.json gelesen (die Datei-Kopie ist nur ein Schnappschuss)."""
from __future__ import annotations

import json
from pathlib import Path

DATEI = Path(__file__).resolve().parent.parent / "daten" / "waffen_db.json"
_db: dict | None = None
_mtime = 0.0


def laden() -> dict:
    global _db, _mtime
    try:
        m = DATEI.stat().st_mtime
        if _db is None or m != _mtime:
            _db = json.loads(DATEI.read_text(encoding="utf-8"))
            _mtime = m
    except Exception:
        _db = _db or {}
    return _db


def info(w) -> dict:
    """Eintrag der Stufe ({} wenn unbekannt). w = waffen.Waffe oder Kennung."""
    if w is None:
        return {}
    return laden().get(w if isinstance(w, str) else w.id, {})


def kurz(w) -> str:
    """Eine Zeile fürs Log/Overlay: Flug, Schaden wann/wie viel, Teilung, Radius, Sprünge, eigene Quote."""
    e = info(w)
    if not e:
        return ""
    t = []
    flug = {"parabel": "Bogen", "gerade": "gerade ohne Schwerkraft", "leuchtkugel": "Leuchtkugel",
            "sucht_gegner": "sucht Gegner selbst", "durch_gelände": "durch Gelände", "unterirdisch": "unterirdisch"}
    t.append(flug.get(e.get("flug"), e.get("flug") or "?"))
    if e.get("schaden_wann"):
        t.append(e["schaden_wann"])
    st = e.get("schaden_terme") or []
    if st:
        t.append(" + ".join(f"{s['anzahl']}x{s['je']:g}" for s in st) + (f" (max {e['schaden_max']:g})" if e.get("schaden_max") else ""))
    tl = e.get("teilung")
    if tl:
        t.append(f"teilt {tl['wann']}" + (f" {'>'.join(str(a) for a in tl['anzahl'])}" if tl.get("anzahl") else ""))
    if e.get("radius_px"):
        t.append(f"Radius ~{e['radius_px']:.0f} px")
    tx = e.get("aus_text") or {}
    if tx.get("sprünge"):
        t.append(f"{tx['sprünge']} Sprünge")
    if tx.get("roll_richtung") is not None:
        t.append({1: "rollt vorwärts", -1: "rollt rückwärts", 0: "rollt beidseitig"}[tx["roll_richtung"]]
                 + (" (kürzer)" if tx.get("rollt_kürzer") else "") + (" und wächst" if tx.get("wächst_beim_rollen") else ""))
    if e.get("skalierung"):
        t.append(f"skaliert mit {e['skalierung']}")
    if e.get("beobachtet"):
        t.append("beobachtet: " + e["beobachtet"][-1][:90])
    return "; ".join(t)


def familien_quote(w, lern: dict) -> tuple[int, int]:
    """(Treffer, Schüsse) der ANDEREN Stufen derselben Familie – live aus den Lerndaten."""
    tr = sc = 0
    fam = getattr(w, "familie", None)
    if not fam:
        return 0, 0
    db = laden()
    for i, s in lern.items():
        if i == w.id:
            continue
        e = db.get(i)
        if (e and e.get("familie") == fam) or (not e and i.rstrip("0123456789") == fam):
            tr += int(s.get("treffer", 0))
            sc += int(s.get("schuesse", 0))
    return tr, sc
