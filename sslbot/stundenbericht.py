"""Stundenbericht per ntfy-Push – läuft im Bot selbst (optional).

Zu jeder vollen Stunde (Ortszeit) wird die abgelaufene Stunde aus dem Hub-Log ausgewertet und an das ntfy.sh-Thema
aus den Bot-Einstellungen (Allgemein → „Stundenbericht per ntfy“) geschickt. Leeres Thema = kein Bericht.
Zusätzliche Hinweise kommen aus daten/bericht_notizen.txt – sie werden einmal mitgeschickt und danach gelöscht.
Fehler dürfen den Bot nie aufhalten.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import konto

HIER = Path(__file__).resolve().parents[1]
DATEN = HIER / "daten"
STAND = DATEN / "bericht_stand.json"
NOTIZEN = DATEN / "bericht_notizen.txt"
_THEMA = ""


def _thema() -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", _THEMA or "")[:64]


def senden(titel: str, text: str) -> bool:
    t = _thema()
    if not t:
        return False
    try:
        req = urllib.request.Request("https://ntfy.sh/" + t, data=text.encode("utf-8"), method="POST",
                                     headers={"Title": titel.encode("ascii", "replace").decode(),
                                              "Priority": "default", "Tags": "bar_chart"})
        urllib.request.urlopen(req, timeout=15).read()
        return True
    except Exception:
        return False


def _logs(port: int, tag: str) -> list[dict]:
    url = f"http://127.0.0.1:{port}/api/games/shellshock-live/accounts/main/logs?date={tag}"
    try:
        return json.load(urllib.request.urlopen(url, timeout=20)).get("entries") or []
    except Exception:
        return []


def _lokal(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def _eintraege(port: int, von: datetime, bis: datetime) -> list[tuple[datetime, dict]]:
    tage = sorted({von.strftime("%Y-%m-%d"), (bis - timedelta(seconds=1)).strftime("%Y-%m-%d")})
    erg = []
    for tag in tage:
        for e in _logs(port, tag):
            try:
                t = _lokal(e["ts"])
            except Exception:
                continue
            if von <= t < bis:
                erg.append((t, e))
    erg.sort(key=lambda x: x[0])
    return erg


def _tsd(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def _zahl(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def auswerten(port: int, von: datetime, bis: datetime, eigener_name: str = "") -> dict:
    L = _eintraege(port, von, bis)
    schuesse: dict[str, list] = {}
    runden, tode, zahnrad, kisten, fahrten, fehler = 0, [], [], 0, 0, 0
    tot_runde = False
    for t, e in L:
        m, a = e.get("message", ""), e.get("action", "")
        if a == "schuss":
            mk = re.search(r"\[(\d+)\]", m)
            mk = mk.group(1) if mk else t.strftime("%H%M%S")
            if "Nachtrag" in m:
                r = re.search(r"real (-?\d+)", m)
                if r and mk in schuesse:
                    schuesse[mk][1] = int(r.group(1))
                continue
            r = re.search(r"mit (.+?): ([+-]\d+) XP", m)
            if r:
                schuesse[mk] = [re.sub(r"^[^A-Za-zÄÖÜäöü]+", "", r.group(1)).strip(), int(r.group(2))]
        elif a == "runde" and "vorbei" in m:
            runden += 1
            tot_runde = False
        elif a == "tab" and f"{eigener_name} tot" in m and not tot_runde:
            tot_runde = True
            tode.append(t.strftime("%H:%M"))
        elif a == "zahnrad":
            r = re.match(r"Zahnräder: (\d+)", m)
            if r:
                zahnrad.append(int(r.group(1)))
        elif a == "fahren":
            if "Kiste eingesammelt" in m:
                kisten += 1
            elif m.startswith("Gefahren von"):
                fahrten += 1
        if e.get("level") == "error" or "Traceback" in m:
            fehler += 1
    xp = [v[1] for v in schuesse.values()]
    return {
        "n": len(xp), "xp": sum(xp), "treffer": sum(1 for v in xp if v > 0),
        "selbst": [(w, v) for w, v in schuesse.values() if v < 0],
        "daneben": [w for w, v in schuesse.values() if v == 0],
        "bester": max(schuesse.values(), key=lambda v: v[1]) if schuesse else None,
        "runden": runden, "tode": tode, "zahnrad": zahnrad, "kisten": kisten, "fahrten": fahrten,
        "fehler": fehler, "eintraege": len(L),
        "konto": konto.zeitraum(von.timestamp(), bis.timestamp()),
        "heute": konto.zeitraum(von.replace(hour=0, minute=0, second=0, microsecond=0).timestamp(), bis.timestamp())["plus"],
    }


def text_bauen(s: dict, vor: dict | None, notizen: str = "") -> str:
    z = []
    k = s["konto"]
    if k["stand"] is None:
        z.append("⭐ Konto-XP: noch kein Stand gelesen")
    elif k["plus"]:
        z.append(f"⭐ Konto-XP: +{_tsd(k['plus'])}" + (f"  (Vorstunde +{_tsd(vor['konto']['plus'])})" if vor else ""))
        if len(k["gutschriften"]) > 1 or any(g.get("platz") for g in k["gutschriften"]):
            z.append("   je Runde: " + ", ".join(f"+{_tsd(g['plus'])}" + (f" ({g['platz']})" if g.get("platz") else "")
                                                   for g in k["gutschriften"]))
    else:
        z.append("⭐ Konto-XP: +0 (keine Runde in dieser Stunde beendet – Gutschrift kommt erst am Rundenende)")
    if k["stand"] is not None:
        z.append(f"💰 Kontostand: {_tsd(k['stand'])} XP · heute +{_tsd(s['heute'])}")
    if s["n"] == 0:
        z.append("Keine Schüsse in dieser Stunde" + (" (Bot lief nicht)" if s["eintraege"] == 0 else "") + ".")
    else:
        q = 100 * s["treffer"] // max(1, s["n"])
        z.append(f"🎯 Treffer: {s['treffer']}/{s['n']} ({q} %)")
        if s["bester"] and s["bester"][1] > 0:
            z.append(f"🏆 Bester Schuss: {s['bester'][0]}")
        if s["selbst"]:
            z.append("💥 Selbsttreffer: " + ", ".join(f"{w} {v:+d}" for w, v in s["selbst"]))
        if s["daneben"]:
            z.append("❌ Daneben: " + ", ".join(s["daneben"]))
    zr = ""
    if s["zahnrad"]:
        d = s["zahnrad"][-1] - s["zahnrad"][0]
        zr = f" · Zahnräder {s['zahnrad'][-1]}" + (f" ({d:+d})" if d else "")
    z.append(f"🔁 Runden: {s['runden']} · Tode: {len(s['tode'])}"
             + (f" ({', '.join(s['tode'])})" if s["tode"] else "") + zr)
    z.append(f"📦 Kisten: {s['kisten']} · 🚗 Fahrten: {s['fahrten']} · ⚠️ Fehler: {s['fehler']}")
    if notizen.strip():
        z.append("")
        z.append("🔧 Änderungen/Hinweise:")
        z += ["• " + n.strip().lstrip("-•* ").strip() for n in notizen.strip().splitlines() if n.strip()]
    return "\n".join(z)


def notiz(text: str) -> None:
    """Hinweis für den nächsten Stundenbericht vormerken (eine Zeile je Hinweis)."""
    try:
        DATEN.mkdir(parents=True, exist_ok=True)
        with open(NOTIZEN, "a", encoding="utf-8") as f:
            f.write(text.strip() + "\n")
    except OSError:
        pass


def _stand_lesen() -> str:
    try:
        return json.loads(STAND.read_text(encoding="utf-8")).get("letzte", "")
    except Exception:
        return ""


def _stand_schreiben(stunde: str) -> None:
    try:
        DATEN.mkdir(parents=True, exist_ok=True)
        STAND.write_text(json.dumps({"letzte": stunde}), encoding="utf-8")
    except OSError:
        pass


def bericht_fuer(von: datetime, port: int = 4790, eigener_name: str = "") -> tuple[str, str]:
    bis = von + timedelta(hours=1)
    s = auswerten(port, von, bis, eigener_name)
    vor = auswerten(port, von - timedelta(hours=1), von, eigener_name)
    try:
        notizen = NOTIZEN.read_text(encoding="utf-8")
    except OSError:
        notizen = ""
    titel = f"ShellShock {von:%H}-{bis:%H} Uhr"
    return titel, text_bauen(s, vor, notizen)


def pruefen(port: int = 4790, eigener_name: str = "", log=None) -> bool:
    """Ist eine volle Stunde vorbei, die noch nicht gemeldet wurde? Dann melden. True = gesendet."""
    jetzt = datetime.now()
    von = jetzt.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    schluessel = von.strftime("%Y-%m-%dT%H")
    if _stand_lesen() >= schluessel:
        return False
    if jetzt.minute == 0 and jetzt.second < 40:
        return False
    titel, text = bericht_fuer(von, port, eigener_name)
    if senden(titel, text):
        _stand_schreiben(schluessel)
        try:
            NOTIZEN.write_text("", encoding="utf-8")
        except OSError:
            pass
        if log:
            log("info", "bericht", f"Stundenbericht {von:%H}–{von + timedelta(hours=1):%H} Uhr per ntfy gesendet")
        return True
    if log:
        log("debug", "bericht", "Stundenbericht: Senden fehlgeschlagen – neuer Versuch in 1 min")
    return False


def starten(link) -> None:
    """Hintergrund-Thread im Bot: prüft jede Minute, ob ein Bericht fällig ist."""
    try:
        port = int((getattr(link, "config", {}) or {}).get("hub", {}).get("port", 4790))
    except Exception:
        port = 4790

    def _lauf():
        while True:
            try:
                global _THEMA
                _THEMA = str(link.get("bericht.ntfy_thema") or "")
                name = link.get("spiel.name") or ""
                pruefen(port, str(name), getattr(link, "log", None))
            except Exception:
                pass
            time.sleep(60)

    threading.Thread(target=_lauf, name="stundenbericht", daemon=True).start()
