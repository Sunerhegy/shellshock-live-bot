"""Schussprofil je Waffe und Stufe („baue für jede Waffe und jede Stufe ein Schuss-Profil, dass du
weißt, wie die Waffe genau schießt, wie sie funktioniert, wann sie wie viel DMG macht – so kannst du errechnen,
welche Waffe am meisten XP gibt“).

Fasst je Stufe zusammen: Wiki-Profil aus daten/waffen_db.json (Flug, Schaden wann/wie viel, Teilung, Radius) +
eigene Messung live aus daten/waffen_lernen.json (Schüsse, Treffer, XP) -> erwartete XP je Schuss, Kill-Grenze
(+5 XP) und Mehrziel-Eignung. Ergebnis: daten/waffen_profil.tsv und eine Übersicht im Vault.
Dieselben Rechenwege nutzt der Bot bei der Waffenwahl (waffen.wert) und Zielwahl."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from . import waffen, waffen_db

HIER = Path(__file__).resolve().parents[1]
TSV = HIER / "daten" / "waffen_profil.tsv"
def _vault_datei() -> Path:
    from .beschreibung import _vault_root
    return _vault_root() / "shellshock-live" / "wissen" / "Waffenprofile.md"
FLUG = {"parabel": "Bogen", "gerade": "gerade", "leuchtkugel": "Leuchtkugel", "sucht_gegner": "sucht Gegner",
        "durch_gelände": "durch Gelände", "unterirdisch": "unterirdisch"}


def _zeile(w: waffen.Waffe) -> dict:
    e = waffen_db.info(w)
    wi = waffen.wiki_info(w)
    pot = float(wi[0]) if wi and wi[0] else float(e.get("potenzial") or 0)
    art = wi[2] if wi else ""
    ld = waffen.lern_daten().get(w.id) or {}
    sc, tr, xp = int(ld.get("schuesse", 0)), int(ld.get("treffer", 0)), int(ld.get("xp", 0))
    p = waffen.p_treffer(w)
    xpt = waffen.xp_je_treffer(w, pot) if art not in ("heilt", "selbst") else 0.0
    rad = float(e.get("radius_px") or 0)
    tl = e.get("teilung") or {}
    st = e.get("schaden_terme") or []
    mehr = "alle" if art == "global" else ("ja" if rad >= 150 or sum(tl.get("anzahl") or [0]) >= 5 else
                                           ("teils" if rad >= 100 else "nein"))
    return {
        "id": w.id, "name": w.de, "familie": w.familie, "stufe": w.stufe,
        "flug": FLUG.get(e.get("flug"), e.get("flug") or art or "?"),
        "schaden_wann": e.get("schaden_wann") or "",
        "schaden": " + ".join(f"{s['anzahl']}x{s['je']:g}" for s in st) + (f" (max {e['schaden_max']:g})" if e.get("schaden_max") else ""),
        "potenzial": pot, "radius_px": rad,
        "teilung": (f"{tl.get('wann', '')} {'>'.join(str(a) for a in tl.get('anzahl') or [])}".strip() if tl else ""),
        "mehrziel": mehr, "kill_bis_lp": int(pot / 1.1) if pot > 0 and art not in ("heilt", "selbst") else 0,
        "schuesse": sc, "treffer": tr, "quote": (tr / sc) if sc else None,
        "xp_je_treffer_gemessen": (xp / tr) if tr else None,
        "p_treffer": p, "xp_je_treffer": xpt, "xp_je_schuss": p * xpt,
        "beobachtet": ((e.get("beobachtet") or [""])[-1])[:140],
    }


def bauen() -> list[dict]:
    z = [_zeile(w) for w in waffen.alle()]
    z.sort(key=lambda r: -r["xp_je_schuss"])
    kopf = ["id", "name", "familie", "stufe", "flug", "schaden_wann", "schaden", "potenzial", "radius_px", "teilung",
            "mehrziel", "kill_bis_lp", "schuesse", "treffer", "quote", "xp_je_treffer_gemessen", "p_treffer",
            "xp_je_treffer", "xp_je_schuss", "beobachtet"]

    def f(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return f"{v:.2f}"
        return str(v).replace("|", "/").replace("\n", " ")
    TSV.write_text("|".join(kopf) + "\n" + "\n".join("|".join(f(r[k]) for k in kopf) for r in z) + "\n", encoding="utf-8")
    try:
        md = [f"# Waffenprofile ShellShock Live", "",
              f"Automatisch erzeugt {datetime.now():%d.%m.%Y %H:%M} von sslbot/profil.py (bei jedem Botstart). "
              "Sortiert nach erwarteter XP je Schuss = Trefferchance (Wiki-Startwert + eigene Quote) x XP je Treffer "
              "(Modell 6,5 + 0,075 x Schaden, mit gemessener XP gemischt). Kill-Grenze = Gegner mit höchstens so viel "
              "Leben fällt wahrscheinlich (+5 XP). Mehrziel = Radius ≥ 150 px oder ≥ 5 Teilgeschosse.", "",
              "| Waffe | Flug | Schaden wann | Schaden | Radius | Mehrziel | Kill ≤ LP | Schüsse | Quote | XP/Treffer (gem.) | erw. XP/Schuss |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in z:
            md.append(f"| {r['name']} | {r['flug']} | {r['schaden_wann'][:45]} | {r['schaden']} | {r['radius_px']:.0f} | "
                      f"{r['mehrziel']} | {r['kill_bis_lp'] or ''} | {r['schuesse']} | "
                      f"{'' if r['quote'] is None else f'{100 * r['quote']:.0f} %'} | "
                      f"{'' if r['xp_je_treffer_gemessen'] is None else f'{r['xp_je_treffer_gemessen']:.1f}'} | "
                      f"{r['xp_je_schuss']:.1f} |")
        ziel = _vault_datei()
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(("\n".join(md) + "\n").replace("\n", "\r\n").encode("utf-8"))
    except Exception:
        pass
    return z


def starten(link=None) -> None:
    def _lauf():
        try:
            z = bauen()
            if link is not None:
                link.log("info", "profil", f"Schussprofile für {len(z)} Waffenstufen erstellt (daten/waffen_profil.tsv); "
                                           f"beste erwartete XP/Schuss: " + ", ".join(f"{r['name']} {r['xp_je_schuss']:.1f}"
                                                                                      for r in z[:3]))
        except Exception as e:
            if link is not None:
                link.log("debug", "profil", f"Schussprofile nicht erstellt: {e}")
    threading.Thread(target=_lauf, name="profil", daemon=True).start()
