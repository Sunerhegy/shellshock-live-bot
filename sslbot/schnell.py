"""Schnelles 1 gegen 1 mit 3,42x XP: nah am Gegner bleiben, jeden Zug bewegen, Schuss in etwa 5 s, nach der Runde sofort
3-fache Geschwindigkeit. Banden, Portale und x2 nimmt der Plan mit, wenn sie sich sicher treffen lassen.

Ablauf je Zug: Waffe schon im Zug des Gegners wählen -> fahren -> Bild auswerten -> Plan -> Platz prüfen -> Klick -> Feuer.
Ist kein Treffer möglich, lädt Overcharge den nächsten Schuss auf.
"""
from __future__ import annotations

import math
import re
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

from . import ocr, physik, sicht, tempo, waffen

ZUG_S = 5.0
HINDERNIS_S = 0.7
TEMPO_PX = 125.0


class Schnell:
    def __init__(self, r) -> None:
        self.r = r
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="feld")
        self.runde_id = None
        self.dauer: list[float] = []
        self._neu()

    def _neu(self) -> None:
        self.ich = self.geg = None
        self.xp = None
        self.letzt = None
        self.waffe_offen = True
        self.schuss_t = 0.0
        self.sperre = set()
        self.fahr_ri = 0
        self.gelesen_t = self.live_t = self.zug_t = 0.0
        self.text_t = time.time()
        self.dauer = []
        self.geladen = False
        self.boden = None
        self.kisten: list = []
        self.boden_t = 0.0
        self.boden_job = None

    @staticmethod
    def hud_da(b: np.ndarray) -> bool:
        """Blauer WAFFEN-Knopf unten – nur im laufenden Spiel zu sehen."""
        h, w = b.shape[:2]
        c = b[int(1222 * h / 1360):int(1262 * h / 1360), int(620 * w / 1875):int(1000 * w / 1875)].astype(np.int16)
        return c.size > 0 and float(((c[..., 2] > 110) & (c[..., 2] - c[..., 0] > 50)).mean()) > 0.4

    def _name(self) -> str:
        return self.r.e("spiel.name", "")

    def _plaetze(self, b, zeilen=None):
        h = b.shape[0]
        zeilen = ocr.lesen(b) if zeilen is None else zeilen
        p = sicht.panzer(b, zeilen, int(1205 * h / 1360), self._name())
        ich = next((q for q in p if q.eigen), None)
        geg = [q for q in p if not q.eigen and q.name.strip() != "?"] or [q for q in p if not q.eigen]
        return p, ich, geg

    def _merken(self, ich, geg) -> None:
        if ich is not None:
            self.ich = (float(ich.x), float(ich.y))
        if geg:
            g = geg[0] if self.ich is None else min(geg, key=lambda q: abs(q.x - self.ich[0]))
            self.geg = (float(g.x), float(g.y))

    def _ein_gegner(self, geg):
        """im Duell gibt es genau EINEN Gegner. Name verdeckt (Schwarzes Loch, 123456) -> die Suche ohne
        Namen lieferte 8 Phantome: dann gilt der Fund nahe am letzten Platz, sonst der letzte Platz selbst."""
        mit = [q for q in geg if q.name.strip() not in ("", "?", "Gegner")]
        if len(mit) == 1:
            return mit[0]
        kand = mit or list(geg)
        if not kand:
            return None
        if self.geg is None:
            return kand[0]
        n = min(kand, key=lambda q: math.hypot(q.x - self.geg[0], q.y - self.geg[1]))
        if mit or math.hypot(n.x - self.geg[0], n.y - self.geg[1]) < 90:
            return n
        return sicht.Panzer(name="Gegner", x=self.geg[0], y=self.geg[1], eigen=False, lp_balken=None)

    def _xp_lesen(self, b) -> None:
        x = sicht.xp_hud(b)
        if x is None or (self.xp is not None and not 0 <= x - self.xp + 40 <= 340):
            return
        self.xp = x
        self.r.metr["xp_runde"] = x
        self.r._runden_xp = max(int(getattr(self.r, "_runden_xp", 0) or 0), int(x))

    def _schaden_lesen(self, b, z) -> None:
        """oben steht nach jedem Schuss „Name Waffe Schaden“ – der echte Schaden meines Schusses."""
        l = self.letzt
        if not l or time.time() - self.schuss_t < 0.3:
            return
        ks = b.shape[0] / 1360.0
        for q in z:
            if 185 * ks < q.y + q.h / 2 < 245 * ks:
                t = q.text.strip()
                m = re.search(r"(\d{1,3})$", t)
                if m and t[:5].lower() == self._name()[:5].lower():
                    l["dmg"] = max(int(m.group(1)), l.get("dmg") or 0)
        if not l.get("bild") and (l.get("dmg") is not None or time.time() - self.schuss_t > 4.0):
            l["bild"] = True
            self.pool.submit(self._nachbild, b, l["marke"])

    @staticmethod
    def _nachbild(b, marke) -> None:
        o = waffen.DATEN / "debug"
        Image.fromarray(b).resize((1125, 816)).save(o / f"{marke}_nach.jpg", quality=70)
        for alt in sorted(o.glob("*_nach.jpg"), key=lambda q: q.stat().st_mtime)[:-80]:
            alt.unlink()

    def _abrechnen(self) -> None:
        """XP des letzten Schusses: Stand jetzt minus Stand beim Feuern."""
        l, self.letzt = self.letzt, None
        if not l or self.xp is None or l["xp"] is None:
            return
        plus = self.xp - l["xp"]
        if plus > 0:
            self.r.metr["treffer"] += 1
        if l["wid"] and self.r.e("spiel.lernen", True):
            waffen.lernen(l["wid"], plus > 0, max(0, plus))
        self.r.log("info" if plus >= 0 else "warn", "schuss", f"{l['waffe']} {l['wi']:.0f}°/{l['st']:.0f}: {plus:+d} XP "
                                                              f"/ Schaden {l.get('dmg', 'nicht gesehen')} (Runde {self.xp}) [{l['marke']}]")
        try:
            with open(waffen.DATEN / "schaden_1g1.tsv", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{l['wid']}\t{l['waffe']}\t{l.get('d', 0):.0f}\t"
                         f"{l.get('dmg', '')}\t{plus}\t{l.get('art', '')}\n")
        except Exception:
            pass
        self.r.melden()

    def runde(self, img, zeilen) -> None:
        """Bleibt in der Runde, bis das Spiel-HUD verschwindet (Ergebnis) oder gestoppt wird."""
        r = self.r
        if self.runde_id != r.spiel_seit:
            self.runde_id = r.spiel_seit
            self._neu()
            r.kisten_runde = 0
            self.r.f.schub_warte_s = 0.15
        physik.BANDEN_BONUS = 45.0
        physik_weg = 0
        while not r.link.stop_requested and not r.link.paused:
            b = r.f.bild()
            if b is None:
                return
            if not self.hud_da(b):
                physik_weg += 1
                if self._tempo(b) or physik_weg >= 3:
                    return
                time.sleep(0.05)
                continue
            physik_weg = 0
            if sicht.feuern_aktiv(b):
                if time.time() - self.schuss_t < 1.2:
                    time.sleep(0.05)
                    continue
                self.zug_t = time.time()
                try:
                    self.zug(b)
                finally:
                    self.schuss_t = time.time()
                    self.waffe_offen = True
                continue
            self.warten(b)
            t = r.link.next_force_task()
            if t == "neue_lobby":
                r.log("info", "befehl", "Neue Lobby angefordert")
                r.lobby_verlassen()
                return
            time.sleep(0.04)

    def _tempo(self, b) -> bool:
        if not self.r.e("spiel.tempo3", True):
            return False
        t = tempo.dreifach(b)
        if t and not t[2]:
            self.r.f.klick(t[0], t[1], warten=0.04)
            self.r.log("info", "tempo", "3-fache Geschwindigkeit gedrückt")
            return True
        return False

    def warten(self, b) -> None:
        r, jetzt = self.r, time.time()
        if jetzt - self.live_t > 2.0:
            self.live_t = jetzt
            r.live(b)
            r.link.update(activity="1 gegen 1 – warte auf meinen Zug")
        if jetzt - getattr(self, "zahnrad_t", 0) > 0.4:
            r.zahnraeder_sammeln(b)
            self.zahnrad_t = time.time()
        self._gelaende(b)
        if jetzt - self.gelesen_t < 0.45:
            return
        z = ocr.lesen(b)
        _, ich, geg = self._plaetze(b, z)
        self._merken(ich, geg)
        self._xp_lesen(b)
        self._schaden_lesen(b, z)
        self.gelesen_t = time.time()
        txt = " ".join(q.text.upper() for q in z)
        if any(q.text.strip().lower().startswith("turn") and q.y < 60 for q in z):
            t = next(q.text.strip() for q in z if q.text.strip().lower().startswith("turn") and q.y < 60)
            if t != getattr(self, "turn", None):
                self.turn, self.text_t = t, jetzt
        if jetzt - max(self.text_t, self.schuss_t) > 150:
            r.log("warn", "runde", "Seit 150 s kein neuer Zug – verlasse die Runde und suche eine neue")
            self.text_t = jetzt
            r.lobby_verlassen()
            return
        if "SPIELSTART" in txt or "BEWEGUNG VOR" in txt:
            self._fahren(b, hoechstens=1.0)
            return
        if self.waffe_offen and jetzt - self.schuss_t > 1.0:
            self._waffe_waehlen(b)

    def _gelaende(self, b) -> None:
        """Gelände und Kisten nebenher lesen (0,4 s im Hintergrund), damit die Fahrt zu Zugbeginn sofort losgeht."""
        if self.boden_job is not None:
            if not self.boden_job.done():
                return
            try:
                self.boden, self.kisten = self.boden_job.result()
            except Exception as ex:
                self.r.log("debug", "fahren", f"Gelände lesen: {ex}")
            self.boden_job = None
        if time.time() - self.boden_t < 3.0 or time.time() - self.schuss_t < 1.5:
            return
        self.boden_t = time.time()
        hud = int(sicht.BASIS_H * 1205 / 1360)
        self.boden_job = self.pool.submit(lambda: (sicht.boden(b, hud), sicht.boden_kisten(b, hud, ())))

    def _fahrziel(self, reich: float, breite: int):
        """Ziel-x für diesen Zug. Kiste in Reichweite zuerst, sonst der Platz mit passendem Abstand
        zum Gegner, der nicht in einer Schlucht liegt. Immer mindestens 35 px bewegen. None = kein Gelände bekannt."""
        if self.boden is None:
            return None, ""
        ix, gx = self.ich[0], self.geg[0]
        bd = np.where(np.isnan(self.boden), 1205.0, self.boden)
        soll = float(self.r.e("spiel.schnell_abstand", 180))

        def wand(x):
            a, e = sorted((int(ix), int(x)))
            s = bd[a:e + 1] if x > ix else bd[a:e + 1][::-1]
            return len(s) > 13 and float(np.max(s[:-12] - s[12:])) > 85
        for q in sorted(self.kisten, key=lambda q: abs(q[0] - ix)):
            d = abs(q[0] - ix)
            hoch = float(bd[int(np.clip(q[0], 0, len(bd) - 1))]) - q[1]
            if 12 <= d <= reich + 130 and abs(q[0] - gx) > 60 and (q[3] or hoch < 60) and not wand(q[0]) \
                    and (1 if q[0] > ix else -1) not in self.sperre:
                return float(q[0]), f"Kiste ({'Heilung' if q[2] == 'heil' else 'Waffe'})"
        best = None
        for x in np.arange(max(70.0, ix - reich), min(breite - 70.0, ix + reich) + 1, 12.0):
            ri = 1 if x > ix else -1
            if abs(x - ix) < 35 or ri in self.sperre or wand(x):
                continue
            d = abs(x - gx)
            wert = -0.5 * abs(d - soll) - (150.0 if d < 110 else 0.0) - min(160.0, 1.6 * max(0.0, physik.mulde(bd, x) - 20.0)) \
                - 0.05 * abs(x - ix) - (10.0 if ri == self.fahr_ri else 0.0)
            if (ix - gx) * (x - gx) < 0:
                wert -= 200.0
            if best is None or wert > best[0]:
                best = (wert, float(x))
        if best is None:
            return None, ""
        m0, m1 = physik.mulde(bd, ix), physik.mulde(bd, best[1])
        return best[1], f"raus aus der Schlucht ({m0:.0f} -> {m1:.0f} px tief)" if m0 > 50 and m1 < m0 - 20 else ""

    def _waffe_wert(self, w) -> float:
        if w is None:
            return 5.0
        if w.familie in self.r.KEIN_FLUG and w.familie != "shank":
            return 1.0
        d = abs(self.ich[0] - self.geg[0]) if self.ich and self.geg else 250.0
        m = waffen.gemessen(w.id, d)
        return m if m is not None else float(waffen.wert(w, d, 1))

    def _karten(self, b) -> list:
        """(Wert, x, y, Waffe) der Karten in der offenen Waffenliste."""
        out = []
        for q in ocr.lesen(b, (150, 1130, 1100, 65)):
            w = waffen.finden(q.text) if len(q.text.strip()) >= 3 else None
            if w is not None:
                out.append((self._waffe_wert(w), q.x + q.b // 2, q.y + q.h // 2, w))
        return out

    def _waffe_waehlen(self, b) -> None:
        """Liste im Zug des Gegners öffnen und die Waffe mit dem größten erwarteten Schaden anklicken."""
        r = self.r
        self.waffe_offen = False
        k = self._karten(b)
        if not k:
            r.f.klick(805, 1245, warten=0.04)
            for _ in range(6):
                time.sleep(0.15)
                b = r.f.bild()
                if b is None or sicht.feuern_aktiv(b) or not self.hud_da(b):
                    return
                k = self._karten(b)
                if k:
                    time.sleep(0.12)
                    k = self._karten(r.f.bild()) or k
                    break
        if not k:
            return
        if len(k) > 1 and self.letzt and self.letzt.get("wid"):
            k = [q for q in k if q[3].id != self.letzt["wid"]] or k
        wert, x, y, w = max(k, key=lambda q: q[0])
        r.f.klick(x, y, warten=0.04)
        self.gewaehlt = (w.de, time.time())
        if len(k) > 1:
            r.log("info", "waffe", "Nächste Waffe: " + w.de + " – " + ", ".join(f"{q[3].de} {q[0]:.0f}" for q in k))

    def _fahren(self, b, hoechstens: float) -> float:
        """Richtung Gegner fahren, bis der Wunschabstand erreicht ist. Rückgabe: Sekunden Tastendruck."""
        r = self.r
        if not (self.ich and self.geg) or not r.e("spiel.bewegen", True):
            return 0.0
        dx = self.geg[0] - self.ich[0]
        zum = 1 if dx > 0 else -1
        soll, d = float(r.e("spiel.schnell_abstand", 180)), abs(dx)
        if d > soll + 80:
            ri, weg = zum, d - soll
        elif d < soll - 45:
            ri, weg = -zum, soll - d
        else:
            ri = -self.fahr_ri if self.fahr_ri else -zum
            weg = 60.0
        if ri in self.sperre:
            ri, weg = -ri, 60.0
            if ri in self.sperre or (ri == zum and d < soll - 45):
                self.sperre = set()
                return 0.0
        if not 70 < self.ich[0] + ri * weg < b.shape[1] - 70:
            return 0.0
        tk = r.tank_stand(b)
        if tk is not None and tk < 0.06:
            return 0.0
        tempo = max(60.0, getattr(self, "tempo_px", TEMPO_PX))
        zx, grund = self._fahrziel(hoechstens * tempo, b.shape[1])
        if zx is not None:
            ri, weg = (1 if zx > self.ich[0] else -1), abs(zx - self.ich[0])
            if grund.startswith("Kiste"):
                hoechstens = max(hoechstens, min(2.6, weg / tempo + 0.15))
                self.kisten = []
            if grund:
                r.log("info", "fahren", f"{grund}: x={self.ich[0]:.0f} -> {zx:.0f}")
        self.fahr_ri = ri
        s = min(hoechstens, weg / tempo)
        r.f.taste("d" if ri > 0 else "a", 1, halten=s, pause=0.0)
        return s

    def _gefahren(self, vor, ich, fahrt: float) -> None:
        """Nach der Fahrt: ging es voran? Sonst ist diese Richtung vorerst gesperrt."""
        if vor is None or ich is None or fahrt < 0.3:
            return
        gef = (ich.x - vor[0]) * self.fahr_ri
        if gef < 12:
            self.sperre.add(self.fahr_ri)
        else:
            self.sperre.discard(-self.fahr_ri)
            self.tempo_px = 0.6 * getattr(self, "tempo_px", TEMPO_PX) + 0.4 * max(60.0, min(220.0, gef / fahrt))

    def zug(self, b0) -> None:
        self.r.f._haelt = True
        try:
            self._zug(b0)
        finally:
            self.r.f._haelt = False

    def _zug(self, b0) -> None:
        r = self.r
        t0 = time.time()
        r.im_zug = True
        r.modus_pruefen(b0)
        if getattr(r, "_modus_bande", None) is None:
            physik.PFLICHT_BANDE = False
        if self.ich is None or self.geg is None:
            _, ich, geg = self._plaetze(b0)
            self._merken(ich, geg)
        vor = self.ich
        fahrt = self._fahren(b0, hoechstens=1.4)
        time.sleep(max(0.15 if fahrt > 0 else 0.0, HINDERNIS_S - (time.time() - t0)))
        b = r.f.bild()
        if b is None:
            return
        t_a = time.time()
        lage = sicht.auswerten(b, self._name(), True, True)
        t_ana = time.time() - t_a
        if fahrt > 0:
            self._gefahren(vor, lage.ich, fahrt)
        sicht.hindernisse_neu(b, lage)
        wind = sicht.wind_lesen(b)
        if wind is not None:
            lage.wind = wind
        if lage.ich is None or not lage.gegner:
            fehlt = []
            if lage.ich is None and self.ich:
                fehlt.append(sicht.Panzer(name=self._name(), x=self.ich[0], y=self.ich[1], eigen=True, lp_balken=None))
            if not lage.gegner and self.geg:
                fehlt.append(sicht.Panzer(name="Gegner", x=self.geg[0], y=self.geg[1], eigen=False, lp_balken=None))
            lage.panzer = list(lage.panzer) + fehlt
        g1 = self._ein_gegner(lage.gegner)
        if g1 is not None and lage.ich is not None:
            lage.panzer = [lage.ich, g1]
        self._merken(lage.ich, [g1] if g1 is not None else [])
        if lage.ich is None:
            r.log("warn", "zielen", "Finde meinen Panzer nicht – feuere mit der alten Einstellung")
            r.st.feuern()
            return
        w = waffen.finden(lage.waffe) if lage.waffe else None
        if w is None and getattr(self, "gewaehlt", None) and time.time() - self.gewaehlt[1] < 40:
            lage.waffe, w = self.gewaehlt[0], waffen.finden(self.gewaehlt[0])
        if w is not None and self._waffe_wert(w) <= 1.0:
            k = [q for q in self._karten(b) if q[0] >= 10]
            if k:
                _, x, y, w = max(k, key=lambda q: q[0])
                r.f.klick(x, y, warten=0.04)
                lage.waffe = w.de
        t1 = time.time()
        t_lage = t1 - t0
        wi, st, art, plan = self._plan(lage, w)
        t_plan = time.time() - t1
        if (plan is None or plan.bewertung < 60 or plan.robust < 300) and time.time() - t0 < 3.0:
            vor2 = (lage.ich.x, lage.ich.y)
            f2 = self._fahren(b, hoechstens=0.5)
            if f2 > 0:
                time.sleep(0.12)
                b2 = r.f.bild()
                _, ich2, geg2 = self._plaetze(b2) if b2 is not None else (None, None, None)
                if ich2 is not None:
                    b = b2
                    g2 = self._ein_gegner(geg2 or lage.gegner)
                    lage.panzer = [ich2] + ([g2] if g2 is not None else [])
                    self._merken(ich2, [g2] if g2 is not None else [])
                    self._gefahren(vor2, ich2, f2)
                    alt = art
                    wi, st, art, plan = self._plan(lage, w)
                    art += f" (nach Platzwechsel, vorher {alt})"
                fahrt += f2
        for _ in range(2):
            b3 = r.f.bild()
            _, ich3, geg3 = self._plaetze(b3) if b3 is not None else (None, None, None)
            if ich3 is None:
                break
            g3 = self._ein_gegner(geg3) if geg3 else None
            dm = math.hypot(ich3.x - lage.ich.x, ich3.y - lage.ich.y)
            dg = math.hypot(g3.x - lage.gegner[0].x, g3.y - lage.gegner[0].y) if g3 is not None and lage.gegner else 0.0
            if (dm <= 5 and dg <= 8) or dm > 250:
                break
            lage.panzer = [ich3] + ([g3] if g3 is not None else list(lage.gegner))
            self._merken(ich3, [g3] if g3 is not None else [])
            wi, st, art, plan = self._plan(lage, w)
            art += f" (Platz korrigiert: ich {dm:.0f}, Gegner {dg:.0f} px)"
        ich = (lage.ich.x, lage.ich.y)
        test = waffen.DATEN / "oc_test"
        if test.exists():
            test.unlink()
            art += " – Probelauf"
        if not self.geladen and ("Probelauf" in art or self._aussichtslos(w, plan, art)) and self._overcharge():
            self.geladen = True
            self.dauer.append(time.time() - t0)
            self._xp_lesen(b)
            self._abrechnen()
            r.log("info", "item", f"Overcharge statt {lage.waffe or '?'} ({art}) – nächster Schuss +25 % Schaden")
            return
        b4 = r.f.bild()
        if b4 is not None and self._karten(b4):
            r.f.klick(805, 1245, warten=0.04)
            time.sleep(0.15)
        t2 = time.time()
        r.st.einstellen(r.st.bot_zu_spiel(wi), st, ich, versuche=1, bis=time.time() + 0.8)
        t_ein = time.time() - t2
        if t_ein > 1.4:
            r.log("debug", "zielen", f"Einstellen dauerte {t_ein:.1f} s: {getattr(r.st, 'letzte_spur', None)}")
        raus = r.st.feuern()
        d = getattr(r.st, "feuer_t", time.time()) - t0
        self.dauer.append(d)
        self._xp_lesen(b)
        self._abrechnen()
        r.metr["schuesse"] += 1
        self.geladen = self.geladen and not raus
        marke = time.strftime("%H%M%S")
        self.letzt = {"wid": w.id if w else None, "waffe": lage.waffe or "?", "xp": self.xp, "wi": wi, "st": st, "marke": marke,
                      "d": math.hypot(ich[0] - self.geg[0], ich[1] - self.geg[1]) if self.geg else 0.0, "art": art}
        r.log("info" if raus else "warn", "zielen",
              f"{lage.waffe or '?'} {wi:.0f}°/{st:.0f} {art}, Abstand {abs(ich[0] - self.geg[0]) if self.geg else 0:.0f} px, "
              f"Wind {lage.wind} – {d:.1f} s (Feld {t_ana:.1f}, Fahrt {fahrt:.1f}, Lage fertig {t_lage:.1f}, Plan {t_plan:.1f}, "
              f"Einstellen {t_ein:.1f})" + ("" if raus else " – Schuss ging nicht los"))
        r.melden(waffe=lage.waffe, wind=lage.wind)
        self.pool.submit(self._bild_sichern, b, lage, plan, marke)

    def _aussichtslos(self, w, plan, art: str) -> bool:
        """(„wenn du einen Schuss 100 % nicht triffst, kannst du auch Overcharge machen“)."""
        if not self.r.e("spiel.overcharge", True):
            return False
        if w is not None and w.familie in self.r.KEIN_FLUG:
            weit = math.hypot(self.ich[0] - self.geg[0], self.ich[1] - self.geg[1]) if self.ich and self.geg else 999.0
            return weit > self.r.KEIN_FLUG[w.familie]
        if plan is not None and plan.bewertung >= 10:
            return False
        if art.startswith("auf Kiste"):
            return False
        m = re.search(r"knapp \((\d+) px", art.split(" (nach")[0])
        return not m or int(m.group(1)) > 45 + (w.splash if w is not None else 0)

    @staticmethod
    def _overcharge_suchen(b):
        """Die Karten im Item-Menü stehen schräg (~11°) -> Ausschnitt gerade drehen, 3-fach vergrößern, lesen."""
        x0, y0, bb, hh = 330, 640, 260, 300
        c = b[y0:y0 + hh, x0:x0 + bb]
        if c.shape[:2] != (hh, bb):
            return None
        m = cv2.getRotationMatrix2D((bb / 2, hh / 2), -11, 1.0)
        g = cv2.warpAffine(np.ascontiguousarray(c), m, (bb, hh), borderMode=cv2.BORDER_REPLICATE)
        g = cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        for q in ocr.lesen(g):
            t = q.text.lower().replace(" ", "")
            if "overc" in t or "vercharg" in t:
                px, py = cv2.invertAffineTransform(m) @ np.array([(q.x + q.b / 2) / 3, (q.y + q.h / 2) / 3, 1.0])
                return int(x0 + px), int(y0 + py)
        return None

    def _overcharge(self) -> bool:
        """ITEMS öffnen und Overcharge (∞) wählen. Andere Items sind begrenzt und werden nie angeklickt: ohne gelesenen
        Schriftzug „Overcharge“ wird das Menü wieder geschlossen und normal geschossen."""
        f = self.r.f
        marke = time.strftime("%H%M%S")
        for versuch in range(3):
            f.klick(504, 1285, warten=0.06)
            pos = alt = None
            for _ in range(8):
                time.sleep(0.15)
                b = f.bild()
                if b is None:
                    return False
                q = self._overcharge_suchen(b)
                if q is not None and alt is not None and math.hypot(q[0] - alt[0], q[1] - alt[1]) <= 4:
                    pos = q
                    break
                alt = q
            if pos is None:
                self.pool.submit(self._nachbild, b, f"{marke}_oc{versuch}a")
                self.r.log("debug", "item", f"Overcharge im Menü nicht gelesen (Versuch {versuch + 1})")
                continue
            x = pos[0] - (0, 60, -20)[versuch]
            f._maus(x - 6, pos[1])
            time.sleep(0.12)
            f._maus(x, pos[1])
            time.sleep(0.12)
            self.pool.submit(self._nachbild, f.bild(), f"{marke}_oc{versuch}a")
            f.klick(x, pos[1], warten=0.08)
            for n in range(8):
                time.sleep(0.2)
                b = f.bild()
                if n == 2 and b is not None:
                    self.pool.submit(self._nachbild, b, f"{marke}_oc{versuch}b")
                if b is None or not sicht.feuern_aktiv(b):
                    self.r.log("info", "item", f"Overcharge ausgelöst bei {x},{pos[1]} (Versuch {versuch + 1})")
                    return True
        self.r.log("debug", "item", "Overcharge klappte nicht – schieße normal")
        return False

    def _plan(self, lage, w):
        """(Winkel, Stärke, Beschreibung, Plan) – immer ein Schuss, auch ohne sicheren Treffer."""
        r = self.r
        feld = physik.Feld.aus_lage(lage)
        k = r.k.skaliert(lage.breite, lage.hoehe)
        plan = None
        if lage.gegner:
            r._eile = True
            try:
                plan = r.plan_fuer(feld, k, lage, w, True)
            except Exception as ex:
                r.log("debug", "zielen", f"Schnellplan: {type(ex).__name__}: {ex}")
        if plan is not None and plan.bewertung >= 10:
            return plan.winkel, plan.staerke, (f"Wert {plan.bewertung:.0f}, sicher {plan.robust // 100}/4"
                                               + (f", {plan.abpraller}x Bande" if plan.abpraller else "") + plan.extras), plan
        g = min(lage.gegner, key=lambda q: abs(q.x - lage.ich.x)) if lage.gegner else None
        if g is None:
            return 60.0, 60.0, "blind (kein Gegner gefunden)", None
        try:
            sk, wf = (w.schwerkraft if w else 1.0), (w.wind if w else 1.0)
            nv = physik.naher_versuch(feld, k, float(lage.wind or 0), schwerkraft=sk, wind_faktor=wf)
            if nv is None or nv[2] > 60:
                ks = physik.kisten_schuss(feld, k, float(lage.wind or 0), self.kisten, schwerkraft=sk, wind_faktor=wf)
                if ks is not None:
                    return ks[0], ks[1], f"auf Kiste/Drohne, knapp ({nv[2] if nv else 999:.0f} px daneben)", None
            if nv is not None:
                return nv[0], nv[1], f"knapp ({nv[2]:.0f} px daneben)", None
            sw = physik.sicherer_schuss(feld, k, float(lage.wind or 0), schwerkraft=sk, wind_faktor=wf)
            if sw is not None:
                return sw[0], sw[1], "Einschlag im Feld", None
        except Exception as ex:
            r.log("debug", "zielen", f"naher Versuch: {type(ex).__name__}: {ex}")
        wi = math.degrees(math.atan2(lage.ich.y - g.y, g.x - lage.ich.x))
        if wi < -90:
            wi += 360.0
        return float(np.clip(wi, -60, 240)), 95.0, "gerade drauf", None

    def _bild_sichern(self, b, lage, plan, marke) -> None:
        try:
            o = waffen.DATEN / "debug"
            o.mkdir(parents=True, exist_ok=True)
            Image.fromarray(sicht.zeichnen(b, lage, plan.bahn if plan is not None else None)).resize((1125, 816)).save(
                o / f"{marke}_schnell.jpg", quality=75)
            for alt in sorted(o.glob("*_schnell.jpg"), key=lambda q: q.stat().st_mtime)[:-150]:
                alt.unlink()
        except Exception as ex:
            self.r.log("debug", "debug", f"Bild speichern: {ex}")

    def ende(self) -> None:
        """Rundenende: Zeiten melden."""
        self._abrechnen()
        if self.dauer:
            self.r.log("info", "runde", f"1 gegen 1: {len(self.dauer)} Züge, Ø {sum(self.dauer) / len(self.dauer):.1f} s, "
                                        f"längster {max(self.dauer):.1f} s, unter {ZUG_S:.0f} s: "
                                        f"{sum(1 for d in self.dauer if d <= ZUG_S)}/{len(self.dauer)}")
        self._neu()
