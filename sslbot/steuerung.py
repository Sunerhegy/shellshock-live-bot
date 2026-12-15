"""Zielen per Tastatur: Pfeiltasten (Winkel links/rechts, Stärke hoch/runter), Leertaste = Feuern.

Die Anzeige von Winkel/Stärke steht beim eigenen Zug neben dem Panzer. Sie wird per OCR gelesen;
welche Taste den Winkel in welche Richtung dreht, wird beim ersten Zug gelernt und in
daten/steuerung.json gespeichert (Winkel-Konvention des Bots: 0° = rechts, 90° = oben).
"""
from __future__ import annotations

import json
import re
import math
import time
from pathlib import Path

import numpy as np

from . import ocr
from .fenster import Fenster

DATEI = Path(__file__).resolve().parent.parent / "daten" / "steuerung.json"
STANDARD = {"winkel_plus": "links", "staerke_plus": "hoch", "feuern": "leer", "winkel_spiel_offset": 0.0,
            "winkel_spiel_vorzeichen": 1.0, "gelernt": True, "anzeige_dx": None, "anzeige_dy": None}


def _laden() -> dict:
    try:
        return {**STANDARD, **json.loads(DATEI.read_text(encoding="utf-8"))}
    except Exception:
        return dict(STANDARD)


MAUS_K = 3.31
MAUS_DY = 5.0


def _nahe_variante(wert: float, soll: float, winkel: bool = True) -> float | None:
    """Zifferntausch 3<->8 (häufigster OCR-Fehler der kleinen Anzeige): Variante, die näher als 4 am Soll liegt."""
    seite = winkel and wert > 90
    a = 180 - wert if seite else wert
    txt = str(int(abs(a)))
    best = None
    for i, ch in enumerate(txt):
        if ch in "38":
            t = txt[:i] + ("8" if ch == "3" else "3") + txt[i + 1:]
            for u in ({t, t.replace("8", "3"), t.replace("3", "8")}):
                z = float(u) * (-1 if a < 0 else 1)
                for kand in ((z, 180 - z) if winkel else (z,)):
                    if abs(kand - soll) <= 4 and (best is None or abs(kand - soll) < abs(best - soll)):
                        best = kand
    return best


_AEHNLICH = {frozenset(p) for p in ("38", "59", "56", "68", "08", "17", "27", "69", "35", "79", "57")}


def _ocr_aehnlich(wert: float, soll: float) -> bool:
    """Typische Lesefehler der kleinen Stärke-Anzeige: Ziffer fehlt („7“ statt „77“, „8“ statt „80“)
    oder ähnlich aussehende Ziffer (5/9, 3/8 …)."""
    a, b = str(int(abs(wert))), str(int(abs(soll)))
    if len(a) < len(b) and a in b:
        return True
    if len(a) == len(b):
        diff = [(x, y) for x, y in zip(a, b) if x != y]
        return len(diff) == 1 and frozenset(diff[0]) in _AEHNLICH
    return False


class Steuerung:
    def __init__(self, f: Fenster, log=print) -> None:
        self.f = f
        self.log = log
        self.c = _laden()
        self.maus_zielen = True
        self.feld_b, self.feld_unten = 1875, 1195

    def speichern(self) -> None:
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        DATEI.write_text(json.dumps(self.c, ensure_ascii=False, indent=2), encoding="utf-8")

    def strahl_winkel(self, img: np.ndarray, ich, unten: bool = False) -> float | None:
        """Richtung des hellgrauen Zielstrahls (0° = rechts, 90° = oben) aus den Pixeln im Ring 65–150 px."""
        x, y = float(ich[0]), float(ich[1]) - 10
        h, w = img.shape[:2]
        x0, x1, y0, y1 = int(max(0, x - 150)), int(min(w, x + 150)), int(max(0, y - 150)), int(min(h, y + (110 if unten else 20)))
        a = img[y0:y1, x0:x1].astype(np.int16)
        grau = (a.min(axis=2) > 105) & (a.max(axis=2) - a.min(axis=2) < 30)
        ys, xs = np.nonzero(grau)
        if len(xs) < 60:
            return None
        dx, dy = xs + x0 - x, y - (ys + y0)
        r = np.hypot(dx, dy)
        m = (r > 80) & (r < 150) & (dy > (-100 if unten else -5))
        if unten:
            m &= dy < 8
        if m.sum() < 60:
            return None
        wi = np.degrees(np.arctan2(dy[m], dx[m]))
        med = float(np.median(wi))
        nah = np.abs(wi - med) < 12
        if nah.sum() < 40:
            return None
        return float(np.mean(wi[nah]))

    def seite(self, img: np.ndarray, ich) -> int:
        wi = self.strahl_winkel(img, ich)
        if wi is None:
            return 0
        return 1 if wi < 90 else -1

    def lesen(self, img: np.ndarray, ich, nahe: float | None = None) -> tuple[float | None, float | None]:
        """(winkel_bot 0..180, staerke). Anzeige „Stärke, Winkel“ steht ~58 px unter dem eigenen Panzer;
        der Winkel wird 0..90 je Seite angezeigt -> Seite aus dem Zielstrahl."""
        if not ich:
            return None, None
        h, w = img.shape[:2]
        x0, y0 = max(0, int(ich[0] - 110)), int(ich[1] + 25)
        ber = (x0, y0, min(w - x0, 220), 75)
        x2, y2 = max(0, int(ich[0] - 190)), int(max(0, ich[1] - 10))
        ber2 = (x2, y2, min(w - x2, 380), int(min(h - y2, 150)))
        for sk, bb, inv in ((2.0, ber, True), (3.0, ber, True), (1.0, ber, True), (2.0, ber2, True), (4.0, ber, True),
                            (2.0, ber, False), (1.0, ber2, True)):
            for l in ocr.lesen(img, bb, skala=sk, invert=inv):
                t = l.text.replace(" ", "").replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1")
                t = t.replace("–", "-").replace("—", "-").replace("_", "-")
                m = re.fullmatch(r"(\d{1,3})[,.;:/|!]{1,2}(-?\d{1,3})[!.,]?", t)
                if m and int(m.group(1)) <= 100 and abs(int(m.group(2))) <= 180:
                    wi, stk = float(m.group(2)), float(m.group(1))
                    if nahe is not None:
                        if abs((180 - wi) - nahe) < abs(wi - nahe):
                            wi = 180 - wi
                    elif wi >= 0:
                        sw = self.strahl_winkel(img, ich)
                        if sw is not None and wi <= 90 and abs((180 - wi) - sw) < abs(wi - sw):
                            wi = 180 - wi
                    else:
                        sw = self.strahl_winkel(img, ich, unten=True)
                        if sw is not None and abs(sw) > 90:
                            wi = 180 - wi
                    return wi, stk
        return None, None

    def bot_zu_spiel(self, winkel_bot: float) -> float:
        return self.c["winkel_spiel_vorzeichen"] * winkel_bot + self.c["winkel_spiel_offset"]

    def _tippen(self, art: str, n: int) -> None:
        """art: 'winkel' / 'staerke'; n > 0 = erhöhen."""
        if n == 0:
            return
        plus = self.c[f"{art}_plus"]
        gegen = {"links": "rechts", "rechts": "links", "hoch": "runter", "runter": "hoch"}[plus]
        self.f.taste(plus if n > 0 else gegen, abs(int(n)), halten=0.045, pause=0.04)

    def lernen(self, ich) -> bool:
        """Einmalig: welche Taste erhöht Winkel/Stärke? (je 5 Tipper, Anzeige vorher/nachher)."""
        img = self.f.bild()
        w0, s0 = self.lesen(img, ich)
        if w0 is None or s0 is None:
            self.log(f"Steuerung: Anzeige nicht lesbar (Winkel {w0}, Stärke {s0})")
            return False
        self.f.taste("links", 5)
        time.sleep(0.3)
        w1, _ = self.lesen(self.f.bild(), ich)
        self.f.taste("hoch", 5)
        time.sleep(0.3)
        _, s1 = self.lesen(self.f.bild(), ich)
        if w1 is not None and w1 != w0:
            self.c["winkel_plus"] = "links" if w1 > w0 else "rechts"
        if s1 is not None and s1 != s0:
            self.c["staerke_plus"] = "hoch" if s1 > s0 else "runter"
        self.c["gelernt"] = True
        self.speichern()
        self.log(f"Steuerung gelernt: Winkel+ = {self.c['winkel_plus']} ({w0}->{w1}), "
                 f"Stärke+ = {self.c['staerke_plus']} ({s0}->{s1})")
        return True

    def lesen_wach(self, ich, nahe: float | None = None) -> tuple[float | None, float | None]:
        """Die Anzeige ist in Ruhe winzig und wird nur kurz nach einer Änderung groß -> erst anstupsen."""
        w, st = self.lesen(self.f.bild(), ich, nahe)
        if w is not None:
            return w, st
        for taste, zurueck in (("hoch", "runter"), ("runter", "hoch")):
            self.f.taste(taste, 1, halten=0.045)
            time.sleep(0.12)
            w, st = self.lesen(self.f.bild(), ich, nahe)
            if w is not None:
                self.f.taste(zurueck, 1, halten=0.045)
                if st is not None:
                    st = st - 1 if taste == self.c["staerke_plus"] else st + 1
                return w, st
            self.f.taste(zurueck, 1, halten=0.045)
            time.sleep(0.12)
            w, st = self.lesen(self.f.bild(), ich, nahe)
            if w is not None:
                return w, st
        return None, None

    def _seite_klaeren(self, ich, w: float) -> float:
        """Anzeige nahe 90 (z. B. „86“) kann 86° oder 94° heißen. Probe: Winkel 4 Tipper erhöhen – steigt die
        Anzeige, steht das Rohr rechts von der Senkrechten, fällt sie, links davon."""
        a0 = w if w <= 90 else 180 - w
        self._tippen("winkel", 4)
        time.sleep(0.15)
        w1, _ = self.lesen_wach(ich, nahe=None)
        if w1 is None:
            return w
        a1 = w1 if w1 <= 90 else 180 - w1
        if a1 > a0:
            return a0 + 4 if a0 + 4 <= 90 else 180 - a1
        if a1 < a0:
            return 180 - a1
        return w1

    @staticmethod
    def _abgeschnitten(w, s, winkel, s_erw):
        """Anzeige „81, 84“ halb vom Lebensbalken eines Gegners direkt unter mir verdeckt ->
        OCR las „81, 8“ = 172° statt 96°, Bot klickte nochmal und verwarf die Lesungen (9 s verloren). Stimmt die
        Stärke mit dem Klick überein, kam der Klick an; ist der gelesene Winkel dann eine abgeschnittene Ziffer
        der Zielanzeige (8 aus 84, 4 aus 84), gilt der Zielwinkel."""
        if w is None or s is None or s_erw is None or abs(s - s_erw) > 2:
            return w
        a_r = w if w <= 90 else 180 - w
        a_e = int(round(winkel if winkel <= 90 else 180 - winkel))
        if 0 <= a_r < 10 and a_e >= 10 and abs(a_r - a_e) > 2 and \
                (str(a_e).startswith(str(int(a_r))) or str(a_e).endswith(str(int(a_r)))):
            return float(winkel)
        return w

    def einstellen(self, winkel: float, staerke: float, ich, versuche: int = 7, bis: float | None = None) -> bool:
        """winkel im Bot-Maß (0° rechts, 90° oben, 180° links)."""
        if not ich:
            return False
        winkel = float(np.clip(round(winkel), -75, 255))
        staerke = float(np.clip(round(staerke), 1, 100))
        spur = self.letzte_spur = []
        erwartet = getattr(self, "letzter_winkel", None)
        erste = True
        s_erw = None
        vor = (getattr(self, "letzter_winkel", None), getattr(self, "letzte_staerke", None))
        klick_pkt = None
        fehler_alt = None
        nach_klick = 0
        tip_w, tip_n, w_fakt = None, 0, 1.0
        if self.maus_zielen:
            k, st_ = MAUS_K, min(staerke, 95.0)
            b_, h_ = self.feld_b, self.feld_unten
            while st_ >= 8:
                mx = ich[0] + math.cos(math.radians(winkel)) * k * st_
                my = ich[1] + MAUS_DY - math.sin(math.radians(winkel)) * k * st_
                if 8 <= mx <= b_ - 8 and 130 <= my <= h_ - 12:
                    break
                st_ -= 4
            if st_ >= 8:
                klick_pkt = (int(round(mx)), int(round(my)), st_)
            for klick_nr in range(2 if st_ >= 8 else 0):
                self.f.klick(int(round(mx)), int(round(my)), warten=0.05)
                time.sleep(0.22)
                erwartet = winkel
                s_erw = st_
                erste = False
                spur.append("Klick")
                les = []
                for _ in range(3):
                    w_, s_ = self.lesen(self.f.bild(), ich, winkel)
                    w_ = self._abgeschnitten(w_, s_, winkel, st_)
                    if w_ is not None and s_ is not None:
                        les.append((w_, s_))
                        if abs(w_ - winkel) <= 2 and abs(s_ - st_) <= 2:
                            break
                    time.sleep(0.1)
                spur.append(tuple(les) if les else "nichts lesbar")
                passt = [l for l in les if abs(l[0] - winkel) <= 2 and abs(l[1] - st_) <= 2]
                if passt:
                    w_, s_ = passt[-1]
                    self._tippen("winkel", int(round(winkel - w_)))
                    self._tippen("staerke", int(round(staerke - s_)))
                    self.letzter_winkel, self.letzte_staerke = winkel, staerke
                    return True
                if not les:
                    self._tippen("staerke", int(round(staerke - st_)))
                    self.letzter_winkel, self.letzte_staerke = winkel, staerke
                    self.log(f"Einstellen {winkel:.0f}°/{staerke:.0f}: Anzeige nicht lesbar – Klick übernommen")
                    return True
                alt = vor[0] is not None and vor[1] is not None and all(
                    min(abs(l[0] - vor[0]), abs(180 - l[0] - vor[0])) <= 1 and abs(l[1] - vor[1]) <= 1 for l in les)
                if not alt and vor[0] is not None and len(les) >= 2 and \
                        min(abs(vor[0] - winkel), abs(180 - vor[0] - winkel)) > 6:
                    alt = all(min(abs(l[0] - vor[0]), abs(180 - l[0] - vor[0])) <= 1 for l in les)
                fremd = len(les) >= 2 and all(l == les[0] for l in les) and \
                    (min(abs(les[0][0] - winkel), abs(180 - les[0][0] - winkel)) > 6 or abs(les[0][1] - st_) > 12)
                if not (alt or fremd):
                    break
                spur.append("Klick kam nicht an – nochmal")
                st2 = st_ + 10 if st_ + 10 <= 95 else st_ - 10
                mx2 = ich[0] + math.cos(math.radians(winkel)) * k * st2
                my2 = ich[1] + MAUS_DY - math.sin(math.radians(winkel)) * k * st2
                if st2 >= 8 and 8 <= mx2 <= b_ - 8 and 130 <= my2 <= h_ - 12:
                    st_, mx, my = st2, mx2, my2
                    klick_pkt = (int(round(mx)), int(round(my)), st_)
                    spur.append("Klickpunkt versetzt (Stärke %d)" % st_)
        for _ in range(versuche):
            if bis is not None and time.time() > bis:
                spur.append("Zeit")
                break
            w, s = self.lesen_wach(ich, erwartet)
            w = self._abgeschnitten(w, s, winkel, s_erw)
            spur.append((w, s))
            if w is None or s is None:
                continue
            noch_alt = vor[0] is not None and min(abs(w - vor[0]), abs(180 - w - vor[0])) <= 1
            if erwartet is not None and abs(w - erwartet) > 4 and not noch_alt:
                v = _nahe_variante(w, erwartet)
                if v is not None:
                    w = v
                    spur.append(("3/8", w))
            if s_erw is not None and abs(s - s_erw) > 4:
                v = _nahe_variante(s, s_erw, winkel=False)
                if v is None and _ocr_aehnlich(s, s_erw):
                    v = s_erw
                if v is not None:
                    s = v
                    spur.append(("OCR", s))
            if erste and (erwartet is None or abs(erwartet - w) > 3) and 70 <= w <= 110:
                w = self._seite_klaeren(ich, w)
                spur.append(("Seite", w))
            erste = False
            fehler = abs(winkel - w)
            if fehler_alt is not None and fehler > fehler_alt + 3 and 0 <= 180 - w <= 180:
                w = 180 - w
                spur.append(("Seite falsch – gespiegelt", w))
                fehler = abs(winkel - w)
            fehler_alt = fehler
            if klick_pkt is not None and fehler > 25 and nach_klick >= 2 and vor[0] is not None and \
                    vor[1] is not None and abs(s - vor[1]) <= 1 and min(abs(w - vor[0]), abs(180 - w - vor[0])) <= 1:
                w = float(vor[0])
                spur.append(("alte Einstellung – Tipper", w))
                klick_pkt = None
                fehler_alt = None
            if klick_pkt is not None and fehler > 25 and nach_klick >= 2:
                spur.append("Lesung unplausibel – ignoriert")
                fehler_alt = None
                continue
            if klick_pkt is not None and fehler > 25 and nach_klick < 2:
                self.f.klick(klick_pkt[0], klick_pkt[1], warten=0.05)
                time.sleep(0.22)
                erwartet, s_erw = winkel, klick_pkt[2]
                fehler_alt = None
                nach_klick += 1
                spur.append("Klick nochmal (Fehler %.0f°)" % fehler)
                continue
            if tip_w is not None and tip_n:
                schritt = (w - tip_w) / tip_n
                if 1.5 <= schritt <= 3.5:
                    w_fakt = schritt
                    spur.append(("Schritt", round(schritt, 1)))
            dw = int(round(winkel - w))
            ds = int(round(staerke - s))
            if dw == 0 and ds == 0:
                self.letzter_winkel, self.letzte_staerke = winkel, staerke
                return True
            if w_fakt > 1.0 and abs(dw) <= 1:
                if ds == 0:
                    self.letzter_winkel, self.letzte_staerke = winkel, staerke
                    return True
                n_w = 0
            else:
                n_w = int(round(dw / w_fakt)) or (1 if dw > 0 else -1)
            self._tippen("winkel", n_w)
            self._tippen("staerke", ds)
            tip_w, tip_n = w, n_w
            dw = n_w * w_fakt
            erwartet = w + dw
            s_erw = s + ds
            time.sleep(0.15)
        self.letzter_winkel = None
        self.log(f"Einstellen auf {winkel:.0f}°/{staerke:.0f} (Panzer bei {ich[0]:.0f},{ich[1]:.0f}) nicht bestätigt – gelesen (Winkel, Stärke): {spur}")
        try:
            from PIL import Image
            Image.fromarray(self.f.bild()).save(DATEI.parent / "debug" / "einstellen_fehler.jpg", quality=90)
        except Exception:
            pass
        return False

    def pruefen(self, winkel: float, staerke: float, ich, bis: float | None = None, runden: int = 3) -> str:
        """(„lass dir mehr Zeit beim Schießen, arbeite auch mit den Pfeiltasten … nutze die Zeit,
        um den Schuss nochmal zu überprüfen und zu korrigieren“): nach dem Einstellen die Anzeige mehrmals lesen; zeigen
        mind. 2 Lesungen dieselbe Abweichung, per Pfeiltasten nachstellen und erneut lesen. Große Abweichungen
        (> 8° / > 12) gelten als Lesefehler und werden nicht „korrigiert“. winkel im Spiel-Maß wie einstellen()."""
        from collections import Counter
        if not ich:
            return "kein Panzer"
        winkel = float(np.clip(round(winkel), -75, 255))
        staerke = float(np.clip(round(staerke), 1, 100))
        korr = 0
        les = []
        for _r in range(runden):
            if bis is not None and time.time() > bis:
                return f"Zeit ({korr} Korrektur(en))"
            les = []
            for _ in range(4):
                w_, s_ = self.lesen(self.f.bild(), ich, winkel)
                w_ = self._abgeschnitten(w_, s_, winkel, staerke)
                if w_ is not None and s_ is not None:
                    les.append((int(round(w_)), int(round(s_))))
                time.sleep(0.08)
            if len(les) < 2:
                return f"Anzeige nicht lesbar ({les}, {korr} Korrektur(en))"
            (wm, sm), n = Counter(les).most_common(1)[0]
            if n < 2:
                return f"Lesungen uneinig {les} ({korr} Korrektur(en))"
            dw, ds = int(round(winkel - wm)), int(round(staerke - sm))
            if dw == 0 and ds == 0:
                return "bestätigt" + (f" nach {korr} Korrektur(en)" if korr else "")
            if abs(dw) > 8 or abs(ds) > 12:
                return f"Lesung {wm}/{sm} unplausibel – nicht angefasst ({korr} Korrektur(en))"
            self._tippen("winkel", dw)
            self._tippen("staerke", ds)
            korr += 1
            time.sleep(0.25)
        return f"nicht bestätigt nach {korr} Korrektur(en), zuletzt {les}"

    def nachstellen(self, d_winkel: int, d_staerke: int) -> None:
        """kleine Änderung nur per Pfeiltasten (wirkt ruhiger als ein neuer Klick)."""
        self._tippen("winkel", int(d_winkel))
        self._tippen("staerke", int(d_staerke))
        if getattr(self, "letzter_winkel", None) is not None:
            self.letzter_winkel = float(self.letzter_winkel) + int(d_winkel)
        if getattr(self, "letzte_staerke", None) is not None:
            self.letzte_staerke = float(self.letzte_staerke) + int(d_staerke)
        time.sleep(0.2)

    def feuern(self) -> bool:
        """Leertaste 70 ms (30-ms-Tipper verschluckt das Spiel: 3 von 29 Schüssen gingen nie los). Danach prüfen:
        ist FEUERN noch farbig, den Knopf zusätzlich anklicken. Rückgabe: Schuss ist raus."""
        from . import sicht
        self.f.taste(self.c["feuern"], halten=0.07)
        self.feuer_t = time.time()
        for versuch in range(2):
            time.sleep(0.45)
            b = self.f.bild()
            if b is None or not sicht.feuern_aktiv(b):
                return True
            self.log(f"Schuss ging nicht los – {'klicke FEUERN' if versuch == 0 else 'Taste nochmal'}")
            if versuch == 0:
                self.f.klick(1190, 1285)
            else:
                self.f.taste(self.c["feuern"], halten=0.1)
        time.sleep(0.4)
        b = self.f.bild()
        return b is None or not sicht.feuern_aktiv(b)
