"""Menü- und Lobby-Steuerung für ShellShock Live (alles per OCR + feste Bereiche, Basis 1875x1360).

Gemessen
  Titel „DRÜCKE ENTER“ -> Enter
  Hauptmenü: MEHRSPIELER/EINZELSPIELER links unten
  Mehrspieler: SERVERLISTE / SCHNELLES SPIEL / SPIEL ERSTELLEN
  Lobby: Spielerzeilen links (y = 250 + 90*i), Einstellungen rechts ab y≈606 (Zeilenabstand ≈32,6),
         Klick auf Zeile klappt Werte darunter auf; Karte über Schraubenschlüssel (1720,510);
         Name über Schraubenschlüssel neben dem Namen (≈1062,170), Enter übernimmt;
         BEREIT (1480,1257). Jede Einstellungsänderung setzt „Bereit“ zurück.
"""
from __future__ import annotations

import time

import numpy as np

from . import ocr
from .fenster import Fenster

SPIELER_Y0 = 250
SPIELER_DY = 90
PANEL = (1205, 560, 560, 650)


def zustand(zeilen) -> str:
    t = " ".join(ocr.normal(z.text) for z in zeilen)

    def hat(*w):
        return all(ocr.normal(x) in t for x in w)
    if (hat("zum spiel") and hat("shift")) or (hat("spiel beenden") and hat("diese sitzung")):
        return "overlay"
    if hat("steamcommunity") or (hat("shop") and hat("support") and hat("chat")) or hat("steam installieren"):
        return "steamfenster"
    if (hat("feuern") or hat("panzerung") or hat("zum chatten")) and hat("waffen"):
        return "im_spiel"
    if hat("panzerung") and (hat("zum chatten") or hat("turn")):
        return "im_spiel"
    import re as _re
    if (_re.search(r"(^| )turn\d{1,3}( |$)", t) or hat("waeeen")) and not any(
            hat(w) for w in ("niederlage", "mvp", "bereit", "freund einladen", "spiel verlassen", "drücke enter")):
        return "im_spiel"
    if hat("drücke enter") or hat("drucke enter"):
        return "titel"
    if hat("wähle eine karte") or hat("wahle eine karte"):
        return "kartenwahl"
    if hat("freund einladen") or hat("spiel verlassen"):
        return "lobby"
    if (hat("feuern") or hat("panzerung") or hat("zum chatten")) and hat("waffen"):
        return "im_spiel"
    if hat("spiel erstellen") or (hat("serverliste") and hat("schnelles spiel")):
        return "mehrspieler"
    if sum(hat(w) for w in ("mehrspieler", "einzelspieler", "schiessstand", "bestenlisten", "community", "optionen", "beenden")) >= 2:
        return "hauptmenue"
    return "unbekannt"


class Menue:
    def __init__(self, f: Fenster, log=print) -> None:
        self.f = f
        self.log = log

    def lesen(self, bereich=None):
        img = self.f.bild()
        if img is None:
            return None, []
        return img, ocr.lesen(img, bereich)

    def klick_text(self, *woerter, bereich=None, warten: float = 1.0) -> bool:
        _, z = self.lesen(bereich)
        treffer = ocr.finde(z, *woerter)
        if treffer is None:
            return False
        self.f.klick(*treffer.mitte)
        time.sleep(warten)
        return True

    def jetzt(self) -> tuple[str, np.ndarray | None, list]:
        img, z = self.lesen()
        zu = zustand(z)
        if self.f.lage == "menue" and self.f.anker_je.get(zu, "lr") != self.f.anker:
            self.f.anker = self.f.anker_je.get(zu, "lr")
            img, z = self.lesen()
            zu = zustand(z)
        if zu in ("hauptmenue", "lobby") and getattr(self, "kalibrieren", None) and self.kalibrieren():
            img, z = self.lesen()
            zu = zustand(z)
        return zu, img, z

    def _ov_x(self, zeilen) -> tuple[int, int]:
        """X „Zurück zum Spiel“ – per OCR („x“ ganz oben rechts), sonst Basis 1830,48 skaliert.
        Vorher fest 1830,48 in Client-Pixeln: bei 1779 px Fensterbreite lag der Klick außerhalb des Spiels."""
        w, _ = self.f.groesse()
        xs = [l for l in zeilen if l.text.strip() in ("x", "X", "×") and l.y < 80 and l.x > 0.85 * w]
        if xs:
            return max(xs, key=lambda l: l.x).mitte
        return self.f.rel(1830, 48)

    def steam_weg(self, z: str) -> None:
        """Steam-Overlay schließen (X oben rechts, gemessen). Angeheftetes Steam-Browserfenster
        (Pinnadel aktiv, bleibt auch ohne Overlay im Spiel stehen): Overlay öffnen, Fenster schließen, Overlay zu."""
        from .fenster import user32
        if z == "overlay":
            self._ov_n = getattr(self, "_ov_n", 0) + 1
            _img, _z = self.lesen()
            _t = " ".join(ocr.normal(l.text) for l in _z)
            if not any(ocr.normal(w) in _t for w in ("steamcommunity", "steam installieren", "freund hinzufugen",
                                                       "freund hinzufügen")) and self._ov_n % 4:
                self.log("Steam-Overlay offen – schließe es")
                self.f.klick(*self._ov_x(_z))
                time.sleep(1.5)
                return
            self.log("Steam-Overlay mit Browserfenster – schließe erst das Fenster")
        else:
            self.log("Angeheftetes Steam-Fenster im Spiel – öffne Overlay und schließe es")
            self.f.nach_vorne()
            user32.keybd_event(0x10, 0, 0, 0); time.sleep(0.05)
            user32.keybd_event(0x09, 0, 0, 0); time.sleep(0.05)
            user32.keybd_event(0x09, 0, 2, 0); time.sleep(0.05)
            user32.keybd_event(0x10, 0, 2, 0)
            time.sleep(1.5)
        img, z_ = self.lesen()
        x_klick, y_klick = 1590, 123
        titel = [l for l in z_ if l.text.strip().lower().startswith("steam") and l.y < 400]
        ox, _oy = self._ov_x(z_)
        kx = [l for l in z_ if l.text.strip() in ("x", "X", "×") and 80 <= l.y < 400 and l.x < ox - 40]
        if titel:
            ty = min(titel, key=lambda l: l.y).y
            kx = [l for l in kx if abs(l.y - ty) < 25]
        if kx:
            x_klick, y_klick = max(kx, key=lambda l: l.x).mitte
        elif img is not None and titel:
            t = min(titel, key=lambda l: l.y)
            yy = int(t.y + t.h / 2)
            reihe = img[yy, :, :].astype(int).sum(axis=1)
            dunkel = np.where(reihe < 200)[0]
            dunkel = dunkel[dunkel > t.x]
            if len(dunkel):
                lu = np.where(np.diff(dunkel) > 40)[0]
                ende = int(dunkel[lu[0]] if len(lu) else dunkel[-1])
                x_klick, y_klick = ende - 15, yy
        self.log(f"Steam-Fenster: klicke X bei ({x_klick},{y_klick})")
        self.f.klick(x_klick, y_klick)
        time.sleep(1.0)
        self.f.klick(ox, _oy)
        time.sleep(1.5)

    def offene_spiele(self, zeilen) -> list:
        """Einträge unter „OPEN GAMES“ im Mehrspieler-Menü (rechte Liste, gemessen bei 1875 px:
        Kopf y≈228, Titel x≈1210 Schrift h≥18, darunter Hostname klein, „lv. 75 FFA 30T“ rechts)."""
        kopf = [l for l in zeilen if "opengames" in ocr.normal(l.text) and l.x > 900]
        if not kopf:
            return []
        hy = kopf[0].y
        ende = [l.y for l in zeilen if l.y > hy + 20 and l.x > 900 and
                any(w in ocr.normal(l.text) for w in ("tournament", "othergames", "turnier"))]
        ey = min(ende) if ende else hy + 400
        out = []
        for l in zeilen:
            n = ocr.normal(l.text)
            if (1190 <= l.x <= 1500 and hy + 20 < l.y < ey - 5 and l.h >= 18 and len(n) >= 3
                    and not n.startswith(("lv", "iv", "olv", "generated", "random"))):
                out.append(l)
        return out

    def zur_lobby(self, name: str, einstellungen, zeit_max: float = 90) -> bool:
        """Von egal wo bis in die eigene, fertig eingestellte Lobby."""
        t0 = time.time()
        while time.time() - t0 < zeit_max:
            z, img, zeilen = self.jetzt()
            if z == "titel":
                self.f.taste("enter")
                time.sleep(3)
            elif z == "hauptmenue":
                if not self.klick_text("MEHRSPIELER", warten=0.9):
                    self.f.klick(305, 842)
                    time.sleep(2)
            elif z == "mehrspieler":
                self.klick_text("SPIEL ERSTELLEN", warten=0.8)
                self._bis(lambda: self.jetzt()[0] not in ("mehrspieler", "unbekannt"), 7.0)
            elif z == "kartenwahl":
                self.klick_text("GENERIERT", warten=1.5)
            elif z == "lobby":
                return self.einrichten(name, einstellungen)
            elif z == "im_spiel":
                self.log("Spiel läuft noch – keine Lobby-Suche")
                return False
            else:
                self.log(f"Menü unbekannt: {[x.text for x in zeilen][:12]}")
                self.f.taste("esc")
                time.sleep(2)
        return False

    def panel(self):
        img = self.f.bild()
        return ocr.lesen(img, PANEL) if img is not None else []

    ZEILE_Y0 = 607
    ZEILE_DY = 32.6
    KNOEPFE = {"Spieler": ["2", "3", "4", "5", "6", "7", "8"], "LP": ["50", "100", "150", "200", "250", "300"],
               "Zugdauer": ["20", "30", "40", "50", "60"], "Starting Weapons": ["1", "10", "15", "30"],
               "Max. Levelunterschied": ["10", "20", "40", "Jeder"]}

    KNOEPFE_VAR = {"Spieler": {4: ["2", "4", "6", "8"], 3: ["2", "4", "6"]}}

    def _knopf_liste(self, label: str, wert: str, n: int):
        std = self.KNOEPFE.get(label)
        if std and len(std) == n and wert in std:
            return std
        var = self.KNOEPFE_VAR.get(label, {}).get(n)
        if var and wert in var:
            return var
        if label == "LP" and wert == "600" and n >= 5:
            return ["?"] * (n - 1) + ["600"]
        return None

    def _maus_weg(self) -> None:
        self.f._maus(60, 1330)
        time.sleep(0.25)

    def werte(self, anzahl: int = 16) -> list[str | None]:
        """Werte je Zeilenindex (None = nicht gelesen)."""
        self._maus_weg()
        img = self.f.bild()
        z = ocr.lesen(img, PANEL) if img is not None else []
        out: list[str | None] = [None] * anzahl
        for l in z:
            if l.x < 1450:
                continue
            i = round((l.y + l.h / 2 - self.ZEILE_Y0) / self.ZEILE_DY)
            if 0 <= i < anzahl and abs(l.y + l.h / 2 - (self.ZEILE_Y0 + i * self.ZEILE_DY)) < 11:
                out[i] = l.text.strip()
        if img is not None and anzahl > 7 and out[7] is None:
            ky = int(self.ZEILE_Y0 + 7 * self.ZEILE_DY)
            a_ = img[ky - 11:ky + 11, 1560:1750].astype(np.int32).sum(axis=2)
            xs = np.nonzero((a_ > 500).any(axis=0))[0]
            if len(xs):
                br = int(xs.max() - xs.min())
                out[7] = "Ja" if 8 <= br <= 30 else "Nein" if 40 <= br <= 60 else None
        return out

    def _knoepfe(self, y: int) -> list[tuple[int, int]]:
        img = self.f.bild()
        row = img[y - 6:y + 6, 1200:1770].astype(np.int16)
        m = (row[..., 2] > 100).mean(axis=0) > 0.6
        xs = np.nonzero(np.diff(np.r_[0, m.astype(np.int8), 0]))[0]
        return [(int(a_) + 1200, int(b_) + 1200) for a_, b_ in zip(xs[::2], xs[1::2]) if b_ - a_ >= 25]

    def _auswahl_offen(self, y: int) -> bool:
        """liegt auf Höhe y eine aufgeklappte Auswahlreihe? Ihre Knöpfe stoßen lückenlos aneinander (Abstand ~4 px)
        und enden am rechten Rand (~1751); Streifen in normalen Zeilen tun das nicht."""
        kn = self._knoepfe(y)
        return len(kn) >= 2 and kn[-1][1] >= 1744 and kn[-1][0] - kn[-2][1] <= 9

    def auswahl_zu(self) -> None:
        """(Neustart mitten im Einrichten, „Ranked Ja/Nein“ blieb offen – alle Zeilen darunter um eins
        verschoben gelesen, jeder Versuch klappte nur zu und wieder auf, Lobby hing fest): offene Auswahl erst schließen."""
        for i in range(16):
            if self._auswahl_offen(int(self.ZEILE_Y0 + (i + 1) * self.ZEILE_DY)):
                self.log(f"Lobby: Auswahl unter Zeile {i + 1} stand noch offen – schließe sie")
                self.f.klick(1480, int(self.ZEILE_Y0 + i * self.ZEILE_DY))
                time.sleep(1.0)
                self._maus_weg()
                return

    def setze(self, idx: int, label: str, wert: str) -> bool:
        y = int(self.ZEILE_Y0 + idx * self.ZEILE_DY)
        for _ in range(2):
            if self.im_spiel_hud():
                return False
            liste = self.KNOEPFE.get(label)
            offen = bool(liste) and (len(self._knoepfe(y + 33)) == len(liste) or self._auswahl_offen(y + 33))
            if not offen:
                self.f.klick(1480, y)
                time.sleep(1.0)
            if liste:
                kn = self._knoepfe(y + 33)
                lst = self._knopf_liste(label, wert, len(kn))
                if lst:
                    a_, b_ = kn[lst.index(wert)]
                    self.f.klick((a_ + b_) // 2, y + 33)
                    time.sleep(1.4)
                    return True
            self._maus_weg()
            z2 = [l for l in self.panel() if y + 14 < l.y + l.h // 2 < y + 175]
            ziel = ocr.normal(wert)
            opt = [l for l in z2 if ocr.normal(l.text) == ziel]
            if not opt and not ziel.isdigit():
                opt = [l for l in z2 if ziel in ocr.normal(l.text)]
            if opt:
                o = min(opt, key=lambda l: l.y)
                self.f.klick(o.x + o.b // 2, o.y + o.h // 2)
                time.sleep(1.4)
                return True
            self.f.klick(1480, y)
            time.sleep(1.4)
        return False

    def name_setzen(self, name: str) -> bool:
        """Schraubenschlüssel rechts neben dem Lobbynamen öffnet das Feld (Text markiert) -> tippen, Enter."""
        for _ in range(2):
            _, z = self.lesen((600, 100, 1000, 110))
            if not ocr.finde(z, "Enter drücken") and not ocr.finde(z, "Enter drucken"):
                titel = [l for l in z if l.y > 140]
                x = (max(l.x + l.b for l in titel) + 55) if titel else 1062
                self.f.klick(min(x, 1460), 170)
                time.sleep(1.2)
                _, z = self.lesen((600, 100, 1000, 110))
                if not ocr.finde(z, "Enter drücken") and not ocr.finde(z, "Enter drucken"):
                    self.f.klick(1062, 170)
                    time.sleep(1.2)
            import ctypes
            u = ctypes.windll.user32
            u.keybd_event(0x11, 0, 0, 0); u.keybd_event(0x41, 0, 0, 0)
            u.keybd_event(0x41, 0, 2, 0); u.keybd_event(0x11, 0, 2, 0)
            time.sleep(0.1)
            self.f.text(name)
            time.sleep(0.3)
            self.f.taste("enter")
            time.sleep(1.2)
            _, z = self.lesen((600, 100, 1000, 110))
            if any(ocr.normal(l.text) == ocr.normal(name) for l in z):
                return True
        return False

    def karte_generiert(self) -> None:
        self.f.klick(1720, 510)
        time.sleep(1.5)
        if not self.klick_text("GENERIERT", warten=1.5):
            self.f.taste("esc")
            time.sleep(1)

    def _multiplikator_messen(self, einstellungen) -> bool:
        """einmalige Messung – welcher XP-Faktor gilt bei 2/3/4/6 Spielern (sonst gleiche Einstellungen)?
        Nur in der eigenen, leeren Lobby. Ergebnis in daten/multiplikator.json; danach nie wieder."""
        import json
        from pathlib import Path
        ziel = Path(__file__).resolve().parents[1] / "daten" / "multiplikator.json"
        if ziel.exists():
            return False
        try:
            if sum(1 for s in self.spieler() if s.get("belegt")) != 1:
                return False
            labels = [l for l, _nr, _s in einstellungen]
            i = labels.index("Spieler")
            werte = {}
            for n in ("2", "3", "4", "6", "8"):
                if not self.setze(i, "Spieler", n):
                    werte[n] = None
                    continue
                img = self.f.bild()
                txt = " ".join(q.text for q in ocr.lesen(img, (1590, 546, 165, 40), skala=3.0)) if img is not None else ""
                werte[n] = txt
                self.log(f"XP-Faktor bei {n} Spielern: {txt}")
            ziel.write_text(json.dumps(werte, ensure_ascii=False), encoding="utf-8")
            return True
        except Exception as ex:
            self.log(f"{type(ex).__name__}: {ex}")
            try:
                ziel.write_text("{}", encoding="utf-8")
            except OSError:
                pass
            return True

    def im_spiel_hud(self) -> bool:
        """blauer WAFFEN-Knopf unten = Runde läuft (schnell, ohne OCR)."""
        from .schnell import Schnell
        img = self.f.bild()
        return img is not None and Schnell.hud_da(img)

    REIHEN = {"LP": {6: ["100", "200", "300", "400", "500", "600"]}, "Wind": {3: ["Keine", "Niedrig", "Mittel"]},
              "Obstacles": {3: ["Keine", "Niedrig", "Mittel"]}, "Schussart": {3: ["Einzel", "Team", "Alle"]},
              "Zugdauer": {5: ["20", "30", "40", "50", "60"]}, "Starting Weapons": {4: ["1", "10", "15", "30"]}}

    def _bis(self, pruefe, hoechstens: float = 0.8):
        t = time.time()
        while True:
            w = pruefe()
            if w or time.time() - t > hoechstens:
                return w
            time.sleep(0.04)

    def setze_schnell(self, idx: int, label: str, wert: str) -> bool:
        """(„du warst so langsam, dass dich das Spiel automatisch gekickt hat“): ~0,7 s je Zeile statt 5 s.
        Die Auswahl ist nach 0,15 s offen (gemessen) -> auf die Knöpfe warten statt feste Pausen, Positionen statt OCR."""
        reihen = self.REIHEN.get(label)
        if not reihen:
            return False
        y = int(self.ZEILE_Y0 + idx * self.ZEILE_DY)
        self.f.klick(1480, y, warten=0.04)
        kn = self._bis(lambda: self._knoepfe(y + 33) if len(self._knoepfe(y + 33)) in reihen else None)
        if not kn:
            return False
        lst = reihen[len(kn)]
        if wert in lst:
            a_, b_ = kn[lst.index(wert)]
            self.f.klick((a_ + b_) // 2, y + 33, warten=0.04)
        elif wert == "Hoch":
            self.f.klick((kn[-1][0] + kn[-1][1]) // 2, y + 66 if y + 66 < 1170 else 1193, warten=0.06)
        else:
            return False
        self._bis(lambda: len(self._knoepfe(y + 33)) < 2)
        return True

    @staticmethod
    def _passt(label: str, ist, soll: str, streng: bool = True) -> bool:
        if ist is None:
            return False
        if label == "Obstacles" and not streng and ocr.normal(ist) == "mittel":
            return True
        return ocr.normal(ist) == ocr.normal(soll)

    def einrichten_schnell(self, einstellungen) -> bool:
        """Alle abweichenden Zeilen in einem Durchgang setzen, dann einmal alles nachlesen."""
        t0 = time.time()
        for durchgang in range(3):
            self.auswahl_zu()
            ist = self.werte(len(einstellungen))
            falsch = [(i, l, soll, ist[i]) for i, (l, _nr, soll) in enumerate(einstellungen)
                      if not self._passt(l, ist[i], soll, streng=durchgang == 0)]
            if not falsch:
                self.log(f"Lobby eingestellt in {time.time() - t0:.1f} s (schnell)")
                return True
            for i, label, soll, wert in falsch:
                if self.im_spiel_hud():
                    return False
                if wert is not None and not self.setze_schnell(i, label, soll):
                    self.log(f"Lobby schnell: {label} {wert} -> {soll} ging nicht")
            time.sleep(0.2)
        return False

    def einrichten(self, name: str, einstellungen) -> bool:
        _, z = self.lesen((600, 120, 900, 110))
        import re as _re
        _ok = "3,42" in name and any(_re.search(r"3\s*[.,]?\s*42", l.text) for l in z)
        if not _ok and not ocr.finde(z, name):
            self.name_setzen(name)
        _, zk = self.lesen((1210, 320, 550, 100))
        if not ocr.finde(zk, "GENERIERTE"):
            self.karte_generiert()
        if "3,42" in name and self.einrichten_schnell(einstellungen):
            return True
        for durchgang in range(4):
            if self.im_spiel_hud():
                self.log("Runde läuft schon – Lobby-Einstellungen abgebrochen")
                return False
            self._maus_weg()
            self.auswahl_zu()
            ist = self.werte(len(einstellungen))
            falsch = [(i, l, soll, ist[i]) for i, (l, _nr, soll) in enumerate(einstellungen)
                      if not self._passt(l, ist[i], soll, streng=False)]
            if not falsch:
                if "3,42" not in name and self._multiplikator_messen(einstellungen):
                    continue
                return True
            for i, label, soll, wert in falsch:
                if wert is None and durchgang < 2:
                    continue
                ok = self.setze(i, label, soll)
                self.log(f"Lobby: {label} {wert} -> {soll}: {'ok' if ok else 'FEHLER'}")
                break
            else:
                for i, label, soll, wert in falsch:
                    if not self.im_spiel_hud():
                        self.setze(i, label, soll)
        ist = self.werte(len(einstellungen))
        rest = [(l, ist[i], soll) for i, (l, _nr, soll) in enumerate(einstellungen)
                if (ist[i] is not None and not self._passt(l, ist[i], soll, streng=False))
                or (ist[i] is None and l in ("Ranked", "Zahnräder wetten"))]
        if rest:
            self.log("Lobby noch nicht richtig eingestellt: " + ", ".join(f"{l} {w} statt {so}" for l, w, so in rest))
        return not rest

    def spieler(self, img=None) -> list[dict]:
        """Spielerzeilen: belegt (Zeile hell, leer ≈ 28–32), bereit (grüner Haken), y."""
        img = self.f.bild() if img is None else img
        out = []
        for i in range(8):
            y = SPIELER_Y0 + SPIELER_DY * i
            box = img[y - 28:y + 28, 1090:1195].astype(np.int16)
            if box.size == 0:
                continue
            R, G, B = box[..., 0], box[..., 1], box[..., 2]
            gruen = float(((G > 130) & (G - R > 40) & (G - B > 20)).mean())
            hell = float(img[y - 35:y + 35, 140:1200].mean())
            out.append({"slot": i, "y": y, "bereit": gruen > 0.25, "belegt": hell > 45})
        return out

    def spielername(self, slot: int, img=None) -> str:
        img = self.f.bild() if img is None else img
        y = SPIELER_Y0 + SPIELER_DY * slot
        z = ocr.lesen(img, (140, y - 40, 1060, 80), skala=1.5)
        for l in sorted(z, key=lambda l: l.y):
            n = ocr.normal(l.text)
            if (200 <= l.x <= 850 and sum(c.isalpha() for c in n) >= 2 and n not in ("host", "rauswerfen")
                    and n.replace(" ", "") not in "rauswerfen"):
                return l.text
        return f"Slot {slot + 1}"

    def bereit_druecken(self) -> None:
        y = 1257
        try:
            img = self.f.bild()
            z = ocr.lesen(img, (1275, 1195, 480, 165)) if img is not None else []
            q = next((l for l in z if "BEREIT" in l.text.upper()), None)
            if q is not None:
                y = int(q.y + q.h / 2)
            elif any("TEAM" in l.text.upper() for l in z):
                y = 1218
        except Exception:
            pass
        self.f.klick(1480, y)
        time.sleep(1.2)

    def mein_slot(self, name: str, img=None) -> int | None:
        """eigene Zeile in der Spielerliste (in fremden Lobbys steht der Host in Slot 1, ich weiter unten)."""
        img = self.f.bild() if img is None else img
        z = ocr.lesen(img, (140, SPIELER_Y0 - 45, 1060, SPIELER_DY * 8), skala=1.2)
        n = ocr.normal(name)[:7]
        for l in z:
            if n and n in ocr.normal(l.text):
                return max(0, min(7, round((l.y + l.h / 2 + 15 - SPIELER_Y0) / SPIELER_DY)))
        return None

    def fremd_werte(self, einstellungen) -> dict:
        """Ranked / Zahnräder wetten in einer fremden Lobby lesen (Index wie beim Host, sonst über das Label)."""
        out = {}
        labels = [l for l, _nr, _s in einstellungen]
        ist = self.werte(len(einstellungen))
        img = self.f.bild()
        z = ocr.lesen(img, PANEL) if img is not None else []
        for lab, schl in (("Ranked", "ranked"), ("Zahnräder wetten", "wetten")):
            v = ist[labels.index(lab)] if lab in labels else None
            kopf = [l for l in z if schl in ocr.normal(l.text) and l.x < 1450]
            if v is None and kopf:
                ky = kopf[0].y + kopf[0].h / 2
                wl = [l for l in z if l.x >= 1450 and abs(l.y + l.h / 2 - ky) < 12]
                if wl:
                    v = max(wl, key=lambda l: l.x).text.strip()
                elif img is not None:
                    zz = ocr.lesen(img, (1560, int(ky) - 16, 200, 32), skala=3.0)
                    t = " ".join(q.text.strip() for q in zz).strip()
                    if t:
                        v = t
                    else:
                        r = img[int(ky) - 11:int(ky) + 11, 1560:1750].astype(np.int32).sum(axis=2)
                        xs = np.nonzero((r > 500).any(axis=0))[0]
                        if len(xs):
                            br = int(xs.max() - xs.min())
                            v = "Ja" if 8 <= br <= 30 else "Nein" if 40 <= br <= 60 else None
                            self.log(f"{lab}: Wert per Textbreite {br} px -> {v}")
            out[lab] = v
        return out

    def ich_bereit(self, img=None) -> bool:
        s = self.spieler(img)
        i = getattr(self, "slot", 0) or 0
        return len(s) > i and s[i]["bereit"]

    def bereit_sicher(self) -> bool:
        """BEREIT ist ein Umschalter -> nur drücken, wenn der eigene Haken fehlt."""
        for _ in range(3):
            if self.ich_bereit():
                return True
            self.bereit_druecken()
            self._maus_weg()
        return self.ich_bereit()

    def rauswerfen(self, slot: int) -> bool:
        """„RAUSWERFEN“ steht klein unter dem Spielernamen (Host-Ansicht)."""
        if slot <= 0:
            return False
        y = SPIELER_Y0 + SPIELER_DY * slot
        name_vor = ocr.normal(self.spielername(slot))
        zahl_vor = sum(1 for x in self.spieler() if x["belegt"])
        self.f._maus(500, y)
        time.sleep(0.4)
        img = self.f.bild()
        try:
            if self.spieler(img)[slot]["bereit"]:
                self._maus_weg()
                self.log(f"Rauswerfen Slot {slot + 1} abgebrochen – inzwischen bereit")
                return False
        except Exception:
            pass
        z = ocr.lesen(img, (140, y - 45, 1700, 95), skala=1.5)
        t = ocr.finde(z, "RAUSWERFEN") or ocr.finde(z, "KICK")
        x, yy = (t.mitte if t else (self.f.rel(306, 0)[0], y + 22))
        self._kick_bild(img, "a")
        self.f.klick(x, yy)
        time.sleep(1.0)
        nach = self.f.bild()
        self._kick_bild(nach, "b")
        zz = ocr.lesen(nach, (300, 300, 1300, 800))
        ja = next((l for l in zz if ocr.normal(l.text) in ("ja", "bestatigen", "bestaetigen", "bestätigen", "ok")), None)
        if ja:
            self.f.klick(*ja.mitte)
            time.sleep(1.0)
            self._kick_bild(self.f.bild(), "c")
        self._maus_weg()
        time.sleep(0.5)
        s = self.spieler()
        zahl_nach = sum(1 for x in s if x["belegt"])
        name_nach = ocr.normal(self.spielername(slot)) if s[slot]["belegt"] else ""
        self.log(f"Rauswerfen Slot {slot + 1}: Knopf {'gelesen' if t else 'nicht gelesen'} bei ({x:.0f},{yy:.0f}), "
                 f"Bestätigung {'ja' if ja else 'nein'}, Spieler {zahl_vor} -> {zahl_nach}, Name '{name_vor}' -> '{name_nach}'")
        return (not s[slot]["belegt"]) or zahl_nach < zahl_vor or (name_nach and name_nach != name_vor)

    def _kick_bild(self, img, teil: str) -> None:
        try:
            from pathlib import Path
            from PIL import Image
            o = Path(__file__).resolve().parent.parent / "daten" / "debug"
            o.mkdir(parents=True, exist_ok=True)
            Image.fromarray(img).save(o / f"{time.strftime('%H%M%S')}_kick_{teil}.jpg", quality=80)
        except Exception:
            pass
