"""Bot-Schleife ShellShock Live: Lobby „4,08x XP farm“ erstellen → einstellen → bereit → Trödler raus →
spielen (Abpraller-Schüsse mit Wind) → nach dem Kampf 3x-Tempo → von vorn.

Fest im Code: nichts kaufen, keine Zahnräder/Gems ausgeben, nie „Zahnräder wetten“. Ranked nur im 1g1-Modus
(Profil „1g1“, 3,42x XP – Nutzerauftrag, p442), sonst nie.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import time

import numpy as np
from PIL import Image

from . import ocr, overlay_daten, physik, sicht, tempo, waffen
from . import kalibrierung, konto, schaden
from . import waffen_db
from .beschreibung import LOBBY_1G1, LOBBY_STANDARD
from .fenster import Fenster
from .menue import Menue, zustand
from .steuerung import Steuerung

DATEN = waffen.DATEN

STEAM_URL = "steam://rungameid/326460"
WASSERZEICHEN_CHAT = "gl hf Sunerhegy"


def pathlib_name(p: str) -> str:
    return os.path.basename(p)


def _gezielt(modell, feld, k, wind, **kw):
    """Plan rechnen und sich merken, WIE gerechnet wurde (für die Anzeige im Spiel)."""
    pl = physik.zielen(feld, k, wind, **kw)
    if pl is not None:
        pl.rechnung, pl.modell = kw, modell
    return pl


class Runner:
    _SPERR_DATEI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "daten", "beitritt_sperre.json")

    @property
    def beitritt_sperre(self) -> dict:
        d = self.__dict__.get("_beitritt_sperre")
        if d is None:
            d = {}
            try:
                import json
                with open(self._SPERR_DATEI, encoding="utf-8") as fh:
                    roh = json.load(fh)
                jetzt = time.time()
                d = {k: float(v) for k, v in roh.items() if jetzt - float(v) < 3600}
            except Exception:
                d = {}
            self.__dict__["_beitritt_sperre"] = d
        return d

    @beitritt_sperre.setter
    def beitritt_sperre(self, d: dict) -> None:
        self.__dict__["_beitritt_sperre"] = d
        try:
            import json
            jetzt = time.time()
            with open(self._SPERR_DATEI, "w", encoding="utf-8") as fh:
                json.dump({k: v for k, v in d.items() if jetzt - float(v) < 3600}, fh, ensure_ascii=False)
        except Exception:
            pass

    def __init__(self, link) -> None:
        self.link = link
        self.f = Fenster()
        self._kalib_ab = 0.0
        self.f.sanft = bool(self.e("spiel.sanft", True))
        self.f.log_fn = lambda t: self.log("warn", "fenster", t)
        self.m = Menue(self.f, lambda t: self.log("info", "lobby", t))
        self.m.kalibrieren = self._kalibrieren
        self.st = Steuerung(self.f, lambda t: self.log("info", "zielen", t))
        self.k = physik.laden()
        self.metr = {"runden": 0, "schuesse": 0, "treffer": 0}
        self.lobby_ok = False
        self.unbereit_seit: dict[int, float] = {}
        self.sofort_kicken = False
        self.zustand_alt = None
        self.unbekannt_seit: float | None = None
        self.letzter_schuss = 0.0
        self.im_zug = False
        self.spiel_seit: float | None = None
        self.start_t = time.time()

    def log(self, level: str, aktion: str, text: str) -> None:
        self.link.log(level, aktion, text)

    def e(self, key: str, default=None):
        v = self.link.get(key, default)
        return default if v is None else v

    def einstellungen(self) -> list:
        ers = {"Spieler": str(self.e("lobby.spieler", "8")), "Zugdauer": str(self.e("lobby.zugdauer", "30")),
               "Nur Freunde": "Ja" if self.e("lobby.nur_freunde", False) else "Nein"}
        return [(l, nr, ers.get(l, w)) for l, nr, w in (LOBBY_1G1 if self.schnell_an() else LOBBY_STANDARD)]

    def overlay_schalten(self) -> None:
        """Anzeige im Spiel an/aus. Der Schalter im Dashboard steht in settings/<account>.yaml und gilt in jedem Profil."""
        try:
            import yaml
            d = yaml.safe_load((self.link.dir / "settings" / f"{self.link.account}.yaml").read_text(encoding="utf-8")) or {}
            an = ((d.get("values") or {}).get("spiel") or {}).get("overlay")
        except Exception:
            an = None
        an = bool(self.e("spiel.overlay", True)) if an is None else bool(an)
        if an and not overlay_daten.laeuft():
            overlay_daten.starten()
            time.sleep(1.2)
            if overlay_daten.laeuft():
                self.log("info", "anzeige", "Anzeige im Spiel an")
            else:
                self.log("warn", "anzeige", "Anzeige im Spiel startet nicht (fehlt tkinter in dieser Python-Installation?)")
        elif not an and overlay_daten.laeuft():
            overlay_daten.stoppen()
            self.log("info", "anzeige", "Anzeige im Spiel aus")

    def schnell_an(self) -> bool:
        """1g1-Modus (3,42x XP, Züge unter 3 s)."""
        return bool(self.e("spiel.schnell", False))

    def live(self, img) -> None:
        if img is None or not self.e("live_bild", True):
            return
        try:
            im = Image.fromarray(img)
            im.thumbnail((540, 540))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=60)
            self.link.screenshot(b.getvalue())
        except Exception:
            pass

    def melden(self, **kw) -> None:
        self.link.update(metrics={**self.metr, **kw})

    def run(self) -> str:
        self.link.update(status="running", activity="Start", loop_node_id="fenster")
        self.link.on_settings_reloaded = lambda _v: self.overlay_schalten()
        self.overlay_schalten()
        liste = [x for x in (self.e("ablauf") or []) if isinstance(x, dict) and x.get("enabled")]
        if not liste:
            liste = [{"id": "farmen", "minuten": 0, "anzahl": 0}]
        while True:
            for a in liste:
                grund = self.farmen(a) if a["id"] == "farmen" else self.warten(a)
                if grund:
                    return grund
            if not self.e("wiederholen", True):
                return "Liste fertig"

    def warten(self, a: dict) -> str | None:
        self.link.update(loop_node_id="warten", activity="Warten")
        bis = time.time() + 60 * float(a.get("minuten") or 1)
        while time.time() < bis:
            if not self.link.sleep(1) or not self.link.wait_if_paused():
                return "Gestoppt"
        return None

    def farmen(self, a: dict) -> str | None:
        self.link.update(loop_node_id="farmen", activity="XP farmen")
        t_ende = time.time() + 60 * float(a["minuten"]) if a.get("minuten") else None
        runden_ziel = self.metr["runden"] + int(a["anzahl"]) if a.get("anzahl") else None
        while True:
            if self.link.stop_requested or not self.link.wait_if_paused():
                return "Gestoppt"
            if t_ende and time.time() > t_ende and not self.im_zug:
                return None
            if runden_ziel and self.metr["runden"] >= runden_ziel:
                return None
            self.befehle()
            try:
                self.schritt()
            except Exception as ex:
                import traceback as _tb
                _st = [f"{pathlib_name(fr.filename)}:{fr.lineno}" for fr in _tb.extract_tb(ex.__traceback__)][-3:]
                self.log("warn", "fehler", f"{type(ex).__name__}: {ex} [{' <- '.join(reversed(_st))}]")
                self.link.sleep(2)

    def befehle(self) -> None:
        t = self.link.next_force_task()
        if t == "neue_lobby":
            self.log("info", "befehl", "Neue Lobby angefordert")
            self.lobby_verlassen()
        elif t == "jetzt_starten":
            self.log("info", "befehl", "Nicht mehr warten: Trödler werden sofort rausgeworfen")
            self.sofort_kicken = True

    def _konto_xp(self, z: str, img) -> None:
        """Kontostand lesen; gilt erst, wenn zwei Lesungen im Abstand >= 2 s gleich sind (Zähler läuft evtl. hoch)."""
        try:
            if getattr(self, "_konto_ok", False) and time.time() - getattr(self, "_konto_t", 0) < 45:
                return
            xp = konto.lesen(img, z)
            if xp is None:
                return
            vor = getattr(self, "_konto_kand", None)
            if vor is None or vor[0] != xp:
                self._konto_kand = (xp, time.time())
                return
            if time.time() - vor[1] < 2:
                return
            self._konto_ok, self._konto_t = True, time.time()
            alt = konto.letzter()
            if alt and xp == alt["xp"]:
                return
            if alt and not 0 < xp - alt["xp"] < 60000:
                self._konto_zweifel = getattr(self, "_konto_zweifel", 0) + 1
                self._konto_ok = False
                if self._konto_zweifel < 3:
                    return
            self._konto_zweifel = 0
            roh = int(getattr(self, "_runden_xp", 0) or 0) if getattr(self, "_runde_gespielt", False) else None
            platz = getattr(self, "_erg_platz", None) if roh is not None else None
            konto.merken(xp, roh=roh, platz=platz, schuesse=self.metr.get("schuesse"))
            plus = xp - alt["xp"] if alt else 0
            self.melden(konto_xp=xp, konto_plus=plus)
            self.log("info", "konto", f"Konto-XP: {xp} ({plus:+d} gutgeschrieben"
                                      + (f"; im Spiel angezeigt {roh}, Faktor {plus / roh:.1f}" if roh else "")
                                      + (f"; {platz}" if platz else "") + ")")
            self._runde_gespielt, self._erg_platz = False, None
        except Exception as ex:
            self.log("debug", "konto", f"{ex}")

    def _tagesbonus(self, img) -> bool:
        """„TÄGLICHER SIEG – ABHOLEN“ rechts unten im Hauptmenü (gratis) – lag bisher immer ungenutzt da."""
        try:
            if time.time() - getattr(self, "_tb_t", 0) < 900 or img is None:
                return False
            h, w = img.shape[:2]
            f, g = w / 1875.0, h / 1360.0
            ber = (int(1400 * f), int(880 * g), int(345 * f), int(370 * g))
            tr = next((q for q in ocr.lesen(img, ber, skala=2.0) if "ABHOL" in q.text.upper()), None)
            if tr is None:
                return False
            self._tb_t = time.time()
            Image.fromarray(img).save(DATEN / "debug" / f"{time.strftime('%H%M%S')}_bonus_vor.jpg", quality=80)
            x, y = tr.mitte
            self.log("info", "konto", f"Tagesbonus „ABHOLEN“ bei ({x:.0f},{y:.0f}) – klicke ihn an")
            self.f.klick(x, y)
            time.sleep(2.5)
            img2 = self.f.bild()
            if img2 is not None:
                Image.fromarray(img2).save(DATEN / "debug" / f"{time.strftime('%H%M%S')}_bonus_nach.jpg", quality=80)
                self.log("info", "konto", "Nach dem Abholen: " + " | ".join(q.text for q in ocr.lesen(img2))[:400] + "")
            self._konto_ok = False
            return True
        except Exception as ex:
            self.log("debug", "konto", f"{ex}")
            return False

    def _bonus_mitlesen(self, dauer: float = 8.0) -> None:
        """die Bonus-Kacheln der Ergebnistafel („Rundenbonus 294“, „Siegesbonus 294“ …) wechseln alle ~1,5 s – kurz
        mitlesen und in daten/boni.jsonl ablegen (wovon hängt die Gutschrift ab?). Nur Bilder, keine Eingaben."""
        t0, boni, stand = time.time(), {}, []
        while time.time() - t0 < dauer:
            t = time.time()
            img = self.f.bild()
            if img is None:
                break
            h, w = img.shape[:2]
            zl = ocr.lesen(img, (int(.14 * w), int(.20 * h), int(.62 * w), int(.51 * h)))
            name = next((q.text.strip() for q in zl if re.search(r"bonus|bester spieler|spiel-ep|erfahrung|multipl|mvp|schaden|treffer|überleb", q.text, re.I)
                         and not re.search(r"\d", q.text)), None)
            zahl = [q for q in zl if re.fullmatch(r"\+?[\d.,]{1,7}x?", q.text.strip()) and q.h > .045 * h]
            if name and zahl:
                boni[name] = max(zahl, key=lambda q: q.h).text.strip()
            elif zahl:
                boni.setdefault("ohne Namen " + max(zahl, key=lambda q: q.h).text.strip(),
                                " / ".join(q.text.strip() for q in zl)[:90])
            xp = next((re.sub(r"\D", "", q.text) for q in zl if re.search(r"\d{3}\D\d{3}\s*xp", q.text, re.I)), None)
            if xp and (not stand or stand[-1][1] != xp):
                stand.append((round(time.time() - t0, 1), xp))
            time.sleep(max(0.0, 0.45 - (time.time() - t)))
        dm = round((time.time() - (getattr(self, "spiel_seit", None) or time.time())) / 60.0, 1)
        self.log("info", "ergebnis", f"Boni: {boni} | XP-Zähler {stand} | Runde {dm} min, {self.metr.get('schuesse')} Schüsse")
        with open(DATEN / "boni.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": round(time.time()), "boni": boni, "zaehler": stand, "minuten": dm,
                                 "schuesse": self.metr.get("schuesse"), "roh": getattr(self, "_runden_xp", None),
                                 "platz": getattr(self, "_erg_platz", None)}, ensure_ascii=False) + "\n")

    def _ergebnis_sichern(self, z: str, img, zeilen) -> None:
        """Ergebnisbild einer Runde speichern + Text loggen (woraus sich die Gutschrift zusammensetzt)."""
        try:
            if not getattr(self, "_runde_gespielt", False) or z not in ("unbekannt", "im_spiel"):
                return
            txt = [q.text.strip() for q in zeilen or []]
            gr = " | ".join(txt).upper()
            if not any(m in gr for m in ("NIEDERLAGE", "SIEG", "MVP", "GEWONNEN", "VERLOREN", "BONUS")):
                return
            if "SPIEL VERLASSEN" in gr or "MEHRSPIELER" in gr or time.time() - getattr(self, "_erg_t", 0) < 1.5 or getattr(self, "_erg_n", 0) >= 12:
                return
            self._erg_t, self._erg_n = time.time(), getattr(self, "_erg_n", 0) + 1
            if "NIEDERLAGE" in gr or "VERLOREN" in gr:
                self._erg_platz = "Niederlage"
            elif "SIEG" in gr or "GEWONNEN" in gr:
                self._erg_platz = "Sieg"
            Image.fromarray(img).save(DATEN / "debug" / f"{time.strftime('%H%M%S')}_ergebnis{self._erg_n}.jpg", quality=80)
            self.log("info", "ergebnis", f"Ergebnisbild {self._erg_n}: {' | '.join(txt)[:600]}")
            if self._erg_n == 1:
                self._bonus_mitlesen()
        except Exception as ex:
            self.log("debug", "ergebnis", f"{ex}")

    def _kalibrieren(self) -> bool:
        """zuerst prüfen, wie groß ShellShock ist (je Spielfenster einmal), damit alle Klickpunkte sitzen."""
        if getattr(self, "_kalib_h", None) == self.f.h or time.time() < getattr(self, "_kalib_ab", 0):
            return False
        self._kalib_ab = time.time() + 4
        try:
            ok = kalibrierung.kalibrieren(self.f, zustand, lambda st, t: self.log(st, "kalibrierung", t))
        except Exception as ex:
            self.log("warn", "kalibrierung", f"fehlgeschlagen: {ex}")
            ok = False
        if ok is None:
            return False
        self._kalib_n = 0 if ok else getattr(self, "_kalib_n", 0) + 1
        if ok or self._kalib_n >= 3:
            self._kalib_h, self._kalib_n = self.f.h, 0
        else:
            self._kalib_ab = time.time() + 60
        return True

    def schritt(self) -> None:
        if not self.f.finden() or not self.f.offen():
            self.melden(zustand="Spiel zu")
            if self.e("spiel_starten", True):
                self.log("info", "start", "ShellShock Live ist zu – starte über Steam")
                os.startfile(STEAM_URL)
                for _ in range(60):
                    if not self.link.sleep(2):
                        return
                    if self.f.finden() and self.f.offen():
                        break
                self.link.sleep(12)
            else:
                self.link.sleep(10)
            return
        self._kalibrieren()
        z, img, zeilen = self.m.jetzt()
        if img is None:
            self.link.sleep(1)
            return
        if z == "im_spiel" and any(ocr.normal(l.text).startswith("edit") and l.y < 120 and l.x < 400 for l in zeilen):
            self.log("info", "menue", "Schießstand erkannt (EDIT oben links) – verlasse ihn")
            if any("spiel verlassen" in ocr.normal(l.text) for l in zeilen):
                self.f.klick(936, 761)
            else:
                self.f.klick(1799, 1284)
            self.link.sleep(3)
            return
        self.live(img)
        if z == "im_spiel":
            self._nachtrag_pruefen(img)
        self._ergebnis_sichern(z, img, zeilen)
        if z in ("lobby", "hauptmenue"):
            self._konto_xp(z, img)
        if z == "unbekannt" and self.zustand_alt == "im_spiel":
            self.weg_seit = getattr(self, "weg_seit", None) or time.time()
            if time.time() - self.weg_seit < 30:
                z = "im_spiel"
        else:
            self.weg_seit = None
        if z != self.zustand_alt and not (z in ("overlay", "steamfenster") and self.zustand_alt == "im_spiel"):
            self.log("debug", "zustand", f"{self.zustand_alt} -> {z}")
            if self.zustand_alt == "im_spiel" and z != "im_spiel":
                self.runde_vorbei()
            if z == "lobby":
                self._lobby_t = time.time()
            if z == "im_spiel" and self.zustand_alt != "im_spiel":
                self.spiel_seit = time.time()
                self.log("info", "spiel", "Runde gestartet")
                self._glhf_offen = 2
                self._runde_gespielt = True
                self._runden_xp = 0
                self._erg_n = 0
                self._konto_ok = False
                self._panzer_merk = {}
                self._modus_bande = None
                self.st.letzter_winkel = None
                self.zug_seit = None
                self.namen = {}
                if not getattr(self, "lobby_namen", None):
                    try:
                        import json as _js
                        _d = _js.loads(waffen.DATEN.joinpath("lobby_namen.json").read_text(encoding="utf-8"))
                        if time.time() - _d["t"] < 1800:
                            self.lobby_namen = _d["namen"]
                    except Exception:
                        pass
                _ln = getattr(self, "lobby_namen", None) or {}
                self.log("info", "gg", f"gg-Wächter: {len(_ln)} Lobby-Namen {list(_ln.values())[:8]}")
            self.zustand_alt = z
            self.melden(zustand=z)
        if z in ("overlay", "steamfenster"):
            self.log("warn", "steam", f"Steam-{'Overlay' if z == 'overlay' else 'Fenster'} verdeckt das Spiel – schließe es")
            try:
                self.link.save_screenshot(self._png(img), "steam")
            except Exception:
                pass
            self._steam_n = getattr(self, "_steam_n", 0) + 1
            _n = self._steam_n
            if _n == 1 or _n % 10 == 0:
                self.log("info", "steam", f"Steam-Erkennung #{_n}, OCR: " + " | ".join(l.text for l in zeilen)[:500])
                try:
                    if img is not None:
                        Image.fromarray(img).save(DATEN / "debug" / f"{time.strftime('%H%M%S')}_steam{_n}.png")
                except Exception:
                    pass
            if _n >= 24:
                self.log("warn", "steam", f"Steam-Fenster geht nach {_n} Versuchen nicht weg – beende das Spiel, "
                                          "es wird über Steam neu gestartet")
                self._steam_n = 0
                try:
                    import ctypes as _ct
                    from .fenster import user32 as _u32
                    _pid = _ct.c_ulong(0)
                    _u32.GetWindowThreadProcessId(self.f.h, _ct.byref(_pid))
                    if _pid.value:
                        os.kill(int(_pid.value), 9)
                except Exception as _e:
                    self.log("warn", "steam", f"Spiel beenden fehlgeschlagen: {_e}")
                self.link.sleep(10)
                return
            if _n >= 6 and _n % 3 == 0:
                self.log("info", "steam", f"Versuch {_n} – drücke Esc")
                self.f.taste("esc")
                time.sleep(1.0)
                return
            self.m.steam_weg(z)
            return
        self._steam_n = 0
        if self.e("spiel.tempo3", True) and z in ("unbekannt", "im_spiel"):
            t = tempo.dreifach(img)
            if t and not t[2]:
                self.f.klick(t[0], t[1])
                self.log("info", "tempo", "3-fache Geschwindigkeit gedrückt")
                time.sleep(0.6)
                return
        if z in ("lobby", "titel", "hauptmenue", "mehrspieler", "kartenwahl") and \
                time.time() - getattr(self, "_gr_t", 0) > 20:
            self._gr_t = time.time()
            try:
                _alt = self.f.echte_groesse()
                if self.f.normalgroesse():
                    _neu = self.f.echte_groesse()
                    self.log("info", "fenster", f"Spielfenster war {_alt[0]}x{_alt[1]} – jetzt {_neu[0]}x{_neu[1]} "
                                                f"(passendes Seitenverhältnis für den Bildschirm)")
                    self._kalib_h = None
                    return
            except Exception as ex:
                self.log("debug", "fenster", f"Größe setzen: {ex}")
        if z == "lobby":
            self.unbekannt_seit = None
            self.zahnraeder_merken(zeilen)
            self.lobby(img)
        elif z == "im_spiel":
            self.unbekannt_seit = None
            self.lobby_ok = False
            self.spiel(img, zeilen)
        elif z in ("titel", "hauptmenue", "mehrspieler", "kartenwahl"):
            self.unbekannt_seit = None
            self.lobby_ok = False
            if z == "hauptmenue" and self._tagesbonus(img):
                return
            if getattr(self, "fremd_titel", None):
                _kick = any("rausgeworfen" in q.text.lower() or "kicked" in q.text.lower() for q in zeilen or [])
                _sp = getattr(self, "beitritt_sperre", {})
                _sp[ocr.normal(self.fremd_titel)] = time.time() + 1200
                self.beitritt_sperre = _sp
                self.log("info", "lobby", f"Aus fremder Lobby „{self.fremd_titel}“ im Menü gelandet"
                                          f"{' (vom Host rausgeworfen)' if _kick else ''} – 30 min gesperrt")
                self.fremd_titel = None
                self.fremd = False
                self._beitr_t = 0
            if self.e("lobby.beitreten", True) and self.offener_lobby_beitreten(z):
                return
            self.link.update(activity="Lobby erstellen")
            self.fremd = False
            self.fremd_titel = None
            self.m.slot = 0
            if self.m.zur_lobby(self.e("lobby.name", "4,08x XP farm"), self.einstellungen()):
                self.lobby_ok = True
                self._eigen_ok_t = time.time()
                self.unbereit_seit.clear()
                self.m.bereit_sicher()
                self.log("info", "lobby", "Lobby „%s“ erstellt und bereit" % self.e("lobby.name", "4,08x XP farm"))
            else:
                try:
                    _z_jetzt = self.m.jetzt()[0]
                except Exception:
                    _z_jetzt = None
                if _z_jetzt == "lobby":
                    self.log("info", "lobby", "Lobby erstellt – restliche Einstellungen werden in der Lobby nachgezogen")
                else:
                    self.log("warn", "lobby", f"Lobby nach 90 s nicht erreicht (Zustand {_z_jetzt or z}): {[x.text for x in zeilen][:8]}")
                    try:
                        self.link.save_screenshot(self._png(img), "lobby_fehlt")
                    except Exception:
                        pass
        else:
            self.unbekannt_seit = self.unbekannt_seit or time.time()
            dauer = time.time() - self.unbekannt_seit
            if dauer > 90:
                self.log("warn", "zustand", f"Seit {int(dauer)} s unbekannter Bildschirm: {[x.text for x in zeilen][:10]}")
                try:
                    self.link.save_screenshot(self._png(img), "unbekannt")
                except Exception:
                    pass
                self.f.taste("esc")
                self.unbekannt_seit = time.time() - 45
            self.link.sleep(1)

    @staticmethod
    def _png(img) -> bytes:
        b = io.BytesIO()
        Image.fromarray(img).save(b, "PNG")
        return b.getvalue()

    def lobby(self, img) -> None:
        name = self.e("lobby.name", "4,08x XP farm")
        if not self.lobby_ok:
            time.sleep(0.4 if self.schnell_an() else 1.5)
            if self.m.jetzt()[0] != "lobby":
                return
            ich = self.e("spiel.name", "")
            slot = None
            for _ in range(3):
                slot = self.m.mein_slot(ich)
                if slot is not None:
                    break
                time.sleep(0.5)
            self.m.slot = slot if slot is not None else 0
            self.fremd = bool(slot)
            if slot == 0 and getattr(self, "fremd_titel", None):
                self.log("info", "lobby", f"Bin jetzt Host von „{self.fremd_titel}“ – stelle sie wie eine eigene Lobby ein")
                self.fremd_titel = None
            if self.fremd:
                self.link.update(activity="Fremde Lobby prüfen")
                if not getattr(self, "fremd_titel", None):
                    try:
                        self.fremd_titel = " ".join(q.text.strip() for q in ocr.lesen(img, (680, 135, 800, 70))).strip() or None
                    except Exception:
                        pass
                    if self._kein_fahren():
                        self.log("info", "lobby", f"Lobby „{self.fremd_titel}“: Fahren verboten – nur Heilkisten holen")
                    if self._zur_mitte():
                        self.log("info", "lobby", f"Lobby „{self.fremd_titel}“: alle in die Mitte – fahre jeden Zug dorthin")
                fw = self.m.fremd_werte(self.einstellungen())
                if self.schnell_an():
                    fw = {**fw, "Ranked": "im 1g1 erlaubt"}
                    _sp2 = self.m.werte(17)[2]
                    if _sp2 and _sp2.isdigit() and _sp2 != "2":
                        self.log("info", "lobby", f"Lobby mit {_sp2} Spielern passt nicht zum 1 gegen 1 – verlasse sie")
                        if self.m.ich_bereit():
                            self.m.bereit_druecken()
                        self.lobby_verlassen()
                        self.fremd, self.fremd_titel, self.m.slot = False, None, 0
                        return
                ja = [k for k, v in fw.items() if v is not None and ocr.normal(v).startswith("ja")]
                if ja:
                    self.log("warn", "lobby", f"Fremde Lobby mit {', '.join(ja)} = Ja – darf ich nicht spielen, verlasse sie")
                    if getattr(self, "fremd_titel", None):
                        _sp = getattr(self, "beitritt_sperre", {})
                        _sp[ocr.normal(self.fremd_titel)] = time.time() + 1200
                        self.beitritt_sperre = _sp
                        self.log("info", "lobby", f"„{self.fremd_titel}“ für 30 min gesperrt")
                        self.fremd_titel = None
                    if self.m.ich_bereit():
                        self.m.bereit_druecken()
                    self.lobby_verlassen()
                    self.fremd = False
                    self.m.slot = 0
                    return
                if None in fw.values():
                    self._fremd_unklar = getattr(self, "_fremd_unklar", 0) + 1
                    if self._fremd_unklar >= 12:
                        self.log("warn", "lobby", f"Fremde Lobby: Ranked/Zahnräder wetten nach {self._fremd_unklar} "
                                                  f"Versuchen nicht lesbar ({fw}) – verlasse sie")
                        if self.m.ich_bereit():
                            self.m.bereit_druecken()
                        self.lobby_verlassen()
                        self.fremd = False
                        self.m.slot = 0
                        self._fremd_unklar = 0
                        return
                    if self._fremd_unklar in (1, 10) or self._fremd_unklar % 30 == 0:
                        self.log("warn", "lobby", f"Fremde Lobby: Ranked/Zahnräder wetten nicht lesbar ({fw}) – "
                                                  f"warte mit Bereit, bis es sicher Nein ist")
                        try:
                            self.link.save_screenshot(self._png(self.f.bild()), "fremde_lobby")
                        except Exception:
                            pass
                    if self.m.ich_bereit():
                        self.m.bereit_druecken()
                    self.link.sleep(2)
                    return
                self._fremd_unklar = 0
                host = self.m.spielername(0)
                self.log("info", "lobby", f"Fremde Lobby von {host} (ich in Slot {slot + 1}, Ranked {fw['Ranked']}, "
                                          f"Zahnräder wetten {fw['Zahnräder wetten']}) – nichts einstellen, nur Bereit und spielen")
                self.lobby_ok = True
                self.unbereit_seit.clear()
                img = self.f.bild()
        if not self.lobby_ok and self.schnell_an() and not self.fremd and \
                time.time() - getattr(self, "_eigen_ok_t", 0) < 1800:
            self.lobby_ok = True
            self.unbereit_seit.clear()
        if not self.lobby_ok:
            self.link.update(activity="Lobby einstellen")
            if not self.m.einrichten(name, self.einstellungen()):
                if self.m.im_spiel_hud():
                    return
                if self.m.ich_bereit():
                    self.m.bereit_druecken()
                    self.log("warn", "lobby", "Einstellungen stimmen noch nicht – Bereit zurückgenommen")
                self.link.sleep(2)
                return
            self.lobby_ok = True
            self._eigen_ok_t = time.time()
            self.unbereit_seit.clear()
            img = self.f.bild()
        if getattr(self, "fremd", False):
            _sl = self.m.mein_slot(self.e("spiel.name", ""), img)
            if _sl:
                self.m.slot = _sl
        _ib = self.m.ich_bereit(img)
        if getattr(self, "fremd", False):
            if _ib:
                self._fb_sicher = True
            elif not getattr(self, "_fb_gedrueckt", False) or \
                    (getattr(self, "_fb_sicher", False) and time.time() - getattr(self, "_fbereit_t", 0) >= 20):
                self.m.bereit_druecken()
                self.m._maus_weg()
                self._fb_gedrueckt = True
                self._fbereit_t = time.time()
                self.log("info", "lobby", "Bereit gedrückt (fremde Lobby, einmal)")
        elif not _ib:
            self.m.bereit_sicher()
            self.log("info", "lobby", "Bereit gedrückt")
            img = self.f.bild()
        s = self.m.spieler(img)
        soll = int(self.e("lobby.spieler", 8))
        belegt = [x for x in s if x["belegt"]]
        bereit = sum(1 for x in belegt if x["bereit"])
        voll = len(belegt) >= soll
        self.link.update(activity=f"Lobby {len(belegt)}/{soll} ({bereit} bereit)")
        if self.e("spiel.gg", True) and len(belegt) >= 2 and time.time() - getattr(self, "_ln_t", 0) > 15:
            self._ln_t = time.time()
            try:
                ln = {}
                for x in [b_ for b_ in belegt if b_["slot"] != (getattr(self.m, "slot", 0) or 0)]:
                    nm = self.m.spielername(x["slot"], img)
                    n_ = ocr.normal(nm)
                    if not nm.startswith("Slot ") and len(n_) >= 3:
                        ln[n_] = nm
                self.lobby_namen = ln
                try:
                    import json as _js
                    waffen.DATEN.joinpath("lobby_namen.json").write_text(
                        _js.dumps({"t": time.time(), "namen": ln}, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
            except Exception as ex:
                self.log("debug", "gg", f"Lobby-Namen: {ex}")
        self.melden(spieler=f"{len(belegt)}/{soll}")
        jetzt = time.time()
        if not getattr(self, "fremd", False) and self.e("lobby.beitreten", True):
            if len(belegt) <= 1:
                self._leer_seit = getattr(self, "_leer_seit", None) or jetzt
                if not getattr(self, "_leer_zufall", None):
                    self._leer_zufall = 600.0 + 60.0 * float(np.random.rand())
                if jetzt - self._leer_seit > (self._leer_zufall if self.schnell_an() else float(self.e("lobby.leer_s", 60))) \
                        and jetzt - getattr(self, "_beitr_t", 0) > (45 if self.schnell_an() else 180):
                    self._leer_zufall = None
                    self.log("info", "lobby", f"Eigene Lobby seit {int(jetzt - self._leer_seit)} s leer – "
                                              f"schaue nach offenen Spielen")
                    self._leer_seit = None
                    if self.m.ich_bereit():
                        self.m.bereit_druecken()
                    self.lobby_verlassen()
                    return
            else:
                self._leer_seit = None
        if getattr(self, "fremd", False) and self.e("lobby.beitreten", True):
            if len(belegt) <= (1 if self.schnell_an() else 2):
                self._fleer_seit = getattr(self, "_fleer_seit", None) or jetzt
                if jetzt - self._fleer_seit > float(self.e("lobby.leer_fremd_s", 180)):
                    titel = ""
                    try:
                        tz = ocr.lesen(img, (680, 135, 800, 70))
                        titel = " ".join(q.text.strip() for q in tz).strip()
                    except Exception:
                        pass
                    self.log("info", "lobby", f"Fremde Lobby „{titel or '?'}“ seit {int(jetzt - self._fleer_seit)} s "
                                              f"mit nur {len(belegt)} Spielern – verlasse sie, schaue nach offenen Spielen")
                    if titel:
                        sp = getattr(self, "beitritt_sperre", {})
                        sp[ocr.normal(titel)] = jetzt
                        self.beitritt_sperre = sp
                    self._fleer_seit = None
                    if self.m.ich_bereit():
                        self.m.bereit_druecken()
                    self.lobby_verlassen()
                    self.fremd = False
                    self.m.slot = 0
                    self._beitr_t = 0
                    return
            else:
                self._fleer_seit = None
        if getattr(self, "fremd", False):
            if jetzt - getattr(self, "_slot_t", 0) > 15:
                self._slot_t = jetzt
                sl = self.m.mein_slot(self.e("spiel.name", ""), img)
                if sl == 0:
                    self.log("info", "lobby", "Host hat die Lobby verlassen – ich bin jetzt Host, stelle sie ein")
                    self.fremd = False
                    self.m.slot = 0
                    self.lobby_ok = False
                    return
                if sl is not None and sl != self.m.slot:
                    self.m.slot = sl
            self.unbereit_seit.clear()
            self.link.sleep(1)
            return
        for x in s:
            if not x["belegt"] or x["bereit"]:
                self.unbereit_seit.pop(x["slot"], None)
        lang = float(self.e("lobby.kick_lang_s", 180))
        if (voll or self.sofort_kicken or (lang > 0 and len(belegt) >= 2)) and self.e("lobby.kick_aktiv", True):
            frist = float(self.e("lobby.kick_nach_s", 20)) if voll else lang
            for x in belegt[1:]:
                if x["bereit"]:
                    continue
                t0 = self.unbereit_seit.setdefault(x["slot"], jetzt)
                if self.sofort_kicken or jetzt - t0 >= frist:
                    wer = self.m.spielername(x["slot"], img)
                    ok = self.m.rauswerfen(x["slot"])
                    self.log("info", "kick", f"{wer} rausgeworfen (nach {int(jetzt - t0)} s nicht bereit)"
                             if ok else f"Rauswerfen von {wer} hat nicht geklappt")
                    self.unbereit_seit.pop(x["slot"], None)
                    return
            self.sofort_kicken = False
        else:
            self.unbereit_seit.clear()
        self.link.sleep(1)

    def zahnraeder_merken(self, zeilen) -> None:
        """Zahnrad-Stand oben links in der Lobby (Zeile unter dem Namen) mitschreiben – zeigt, ob Kisten ankommen."""
        import re
        for z in zeilen:
            if z.y < 150 and 280 < z.x < 420:
                m = re.match(r"\D{0,2}(\d{1,3}(?:\.\d{3})*)", z.text.strip())
                if not m:
                    continue
                n = int(m.group(1).replace(".", ""))
                alt = getattr(self, "zahnraeder", None)
                _roh = m.group(1).replace(".", "")
                if alt is not None and len(_roh) >= 5 and _roh.startswith("4") and abs(int(_roh[1:]) - alt) < 500:
                    n = int(_roh[1:])
                if alt is not None and alt > 9999 and abs(alt - 40000 - n) < 10000 and str(alt).startswith("4"):
                    alt = None
                if alt is None:
                    roh = m.group(1).replace(".", "")
                    if n > 9999 and roh.startswith("4"):
                        n = int(roh[1:])
                    self.log("info", "zahnrad", f"Zahnräder: {n}")
                elif n != alt and abs(n - alt) < 500:
                    self.log("info", "zahnrad", f"Zahnräder: {n} ({n - alt:+d} seit der letzten Runde)")
                elif n != alt:
                    if getattr(self, "_zr_kand", None) == n:
                        self.log("info", "zahnrad", f"Zahnräder: {n} (Stand korrigiert, vorher {alt} gelesen)")
                        self._zr_kand = None
                    else:
                        self._zr_kand = n
                        return
                else:
                    self._zr_kand = None
                    return
                self.zahnraeder = n
                return

    def modus_pruefen(self, img) -> None:
        """Abpraller-Modus aus dem HUD unten rechts (ABPRALLER / ALLE SCHÜSSE MÜSSEN ERST AN EINER BANDE …).
        Eigene Lobby = immer Abpraller. Fremde Lobby: 2 Lesungen ohne den Schriftzug -> normaler Modus."""
        if getattr(self, "_modus_bande", None) is not None:
            physik.PFLICHT_BANDE = self._modus_bande
            return
        try:
            t = ocr.normal(" ".join(q.text for q in ocr.lesen(img, (1380, 1265, 350, 95))))
        except Exception:
            t = ""
        if "abprall" in t or "bande" in t or "bounce" in t:
            self._modus_bande = True
        elif len(t) >= 6:
            self._modus_ohne = getattr(self, "_modus_ohne", 0) + 1
            if self._modus_ohne >= 2:
                self._modus_bande = False
        if self._modus_bande is not None:
            self._modus_ohne = 0
            self.log("info", "zielen", "Spielmodus: " + ("Abpraller (nur Bandenschüsse)" if self._modus_bande else
                                                          f"OHNE Abpraller – ziele direkt (HUD: „{t[:40]}“)"))
        physik.PFLICHT_BANDE = self._modus_bande if self._modus_bande is not None else \
            (len(t) < 6 and not getattr(self, "fremd", False))

    def _zur_mitte(self) -> bool:
        """fremde Lobby mit „all to middle“/„mitte“ im Titel -> alle fahren in die Mitte."""
        t = ocr.normal(getattr(self, "fremd_titel", None) or "") if getattr(self, "fremd", False) else ""
        return any(w in t for w in ("middle", "mitte", "center", "centre"))

    @staticmethod
    def tank_stand(img) -> float | None:
        """Tankanzeige unten links (rote Nadel, Drehpunkt unten links): senkrecht = voll (1.0), waagerecht = leer."""
        try:
            h, w = img.shape[:2]
            c = img[int(h * 1222 / 1360):int(h * 1350 / 1360), int(w * 262 / 1875):int(w * 392 / 1875)].astype(np.int16)
            m = (c[..., 0] > 170) & (c[..., 1] < 80) & (c[..., 2] < 80)
            ys, xs = np.nonzero(m)
            if len(xs) < 15:
                return None
            dx, dy = xs.max() - xs.min(), ys.max() - ys.min()
            return float(np.degrees(np.arctan2(dy, max(dx, 1))) / 90.0)
        except Exception:
            return None

    @staticmethod
    def eigene_lp(img) -> float | None:
        """eigene LP als Anteil 0..1 aus dem grünen Balken unten links (geprüft an 9 Bildern
        300/294/249/185/102/64/44/20 LP -> 0,98/0,96/0,82/0,61/0,34/0,22/0,15/0,07)."""
        try:
            h, w = img.shape[:2]
            c = img[int(h * 1252 / 1360):int(h * 1276 / 1360), int(w * 12 / 1875):int(w * 252 / 1875)].astype(np.int16)
            m = (c[..., 1] > 140) & (c[..., 1] - c[..., 0] > 50) & (c[..., 1] - c[..., 2] > 50)
            col = m.sum(axis=0) >= 4
            if col.sum() < 2:
                return None
            return float((np.nonzero(col)[0].max() + 1) / c.shape[1])
        except Exception:
            return None

    def _tank_leer(self) -> bool:
        """Tank für diesen Zug leer (Wert wird zu Beginn der Fahrt-Entscheidung gelesen)."""
        return bool(getattr(self, "_tank_leer_zug", False))

    def _kein_fahren(self) -> bool:
        """fremde Lobby mit „NO MOVE“ im Titel -> nur für Heilkisten fahren (Gastgeber-Regel, sonst Kick)."""
        t = ocr.normal(getattr(self, "fremd_titel", None) or "") if getattr(self, "fremd", False) else ""
        return any(w in t for w in ("nomove", "nomoving", "nodriv", "keinfahren", "nichtfahren"))

    def offener_lobby_beitreten(self, z) -> bool:
        """„bevor du eine Lobby erstellst oder wenn deine Lobby mehr als 1 min leer bleibt, schau,
        ob es andere gibt, denen du beitreten kannst“. Das Mehrspieler-Menü zeigt rechts „OPEN GAMES“; ein Klick auf den
        Titel tritt direkt bei. Ranked/Zahnräder wetten prüft danach lobby() (Ja -> verlassen)."""
        if time.time() - getattr(self, "_beitr_t", 0) < 45:
            return False
        self._beitr_t = time.time()
        if z in ("titel", "hauptmenue"):
            if z == "titel":
                self.f.taste("enter")
                time.sleep(3)
            if not self.m.klick_text("MEHRSPIELER", warten=3):
                self.f.klick(305, 842)
                time.sleep(3)
        z2, img, zeilen = self.m.jetzt()
        for _v in range(4):
            if z2 == "mehrspieler":
                break
            if _v == 2 and z2 in ("hauptmenue", "titel"):
                if not self.m.klick_text("MEHRSPIELER", warten=2):
                    self.f.klick(305, 842)
            time.sleep(1.5)
            z2, img, zeilen = self.m.jetzt()
        if z2 != "mehrspieler":
            self.log("info", "lobby", f"Mehrspieler-Menü nicht aufgegangen (Zustand {z2}) – keine offenen Spiele "
                                      f"geprüft, erstelle eigene Lobby")
            return False
        sperre = getattr(self, "beitritt_sperre", {})
        eigen = ocr.normal(self.e("lobby.name", "4,08x XP farm"))
        for _versuch in range(3):
            eintr = self.m.offene_spiele(zeilen)
            ok = []
            for l in eintr:
                n = ocr.normal(l.text)
                if (n == eigen and not self.schnell_an()) or time.time() - sperre.get(n, 0) < (60 if self.schnell_an() else 600):
                    continue
                if self.schnell_an():
                    if re.search(r"3\s*[.,]?\s*42", str(l.text)):
                        ok.append((1, l))
                    continue
                if any(w in n for w in ("ranked", "1v1", "2v2", "3v3", "4v4", "team", "tourn", "turnier")):
                    continue
                if not re.search(r"4\s*[.,]?\s*[0o]\s*8", str(l.text).lower()):
                    continue
                pri = (2 if ("xp" in n or "farm" in n or "408" in n or "x4" in n) else 0) + \
                    (1 if any(w in n for w in ("rebound", "bounce", "abprall")) else 0)
                ok.append((pri, l))
            self.log("info", "lobby", f"Offene Spiele: {[l.text for l in eintr][:6]}" + ("" if ok else " – keins passt"))
            if not ok:
                return False
            pri, l = max(ok, key=lambda t: (t[0], -t[1].y))
            self.f.klick(l.x + l.b // 2, l.y + l.h // 2)
            for _ in range(8):
                time.sleep(1.0)
                if self.m.jetzt()[0] == "lobby":
                    self.log("info", "lobby", f"Offener Lobby „{l.text}“ beigetreten")
                    self.fremd_titel = l.text
                    self._fb_gedrueckt = self._fb_sicher = False
                    self.lobby_ok = False
                    self.fremd = False
                    self.m.slot = 0
                    return True
            sperre[ocr.normal(l.text)] = time.time()
            self.beitritt_sperre = sperre
            z3, img, zeilen = self.m.jetzt()
            if z3 == "mehrspieler" and _versuch < 2:
                self.log("info", "lobby", f"Beitritt zu „{l.text}“ hat nicht geklappt – probiere die nächste offene Lobby")
                continue
            self.log("info", "lobby", f"Beitritt zu „{l.text}“ hat nicht geklappt – erstelle eigene Lobby")
            if z3 not in ("mehrspieler", "hauptmenue", "titel", "kartenwahl", "lobby"):
                self.f.taste("esc")
                time.sleep(1.5)
            return False
        return False

    def lobby_verlassen(self) -> None:
        self._eigen_ok_t = 0
        z, _, _ = self.m.jetzt()
        if z == "lobby":
            self.m.klick_text("SPIEL VERLASSEN", warten=3)
        elif z == "im_spiel":
            self.m.klick_text("VERLASSEN", bereich=(1720, 1210, 155, 150), warten=2)
            self._verlassen_t = time.time()
            if not self.m.klick_text("JA", warten=3):
                self._dialog_knopf(None, ja=True)
        self.lobby_ok = False

    def _dialog_knopf(self, zeilen, ja: bool) -> bool:
        """(02:58–03:05: „Spiel verlassen?“ blieb 7 min offen – OCR liest den grünen „Ja“-Knopf nicht, nur den
        Titel): Ja/Nein relativ zum Titel klicken (gemessen 1875x1360: Titel-Mitte y 627, Ja y 763, Nein y 816)."""
        try:
            if zeilen is None:
                _, zeilen = self.m.lesen()
            t = next((q for q in zeilen or [] if "spielverlassen" in ocr.normal(q.text).replace(" ", "")
                      and "?" in q.text), None)
            if t is None:
                return False
            _, h_ = self.f.groesse()
            fx = h_ / 1360.0 if h_ else 1.0
            x_, y_ = t.mitte
            self.f.klick(x_, y_ + (136 if ja else 189) * fx)
            self.log("info", "runde", f"Dialog „Spiel verlassen?“: klicke {'Ja' if ja else 'Nein'}")
            time.sleep(2.5)
            return True
        except Exception as ex:
            self.log("debug", "runde", f"{ex}")
            return False

    def runde_vorbei(self) -> None:
        if getattr(self, "_schnell", None) is not None and self.schnell_an():
            self._schnell.ende()
        self.metr["runden"] += 1
        self.kisten_runde = 0
        dauer = int(time.time() - (self.spiel_seit or time.time()))
        self.log("info", "runde", f"Runde {self.metr['runden']} vorbei ({dauer // 60}:{dauer % 60:02d} min)")
        self.namen = {}
        self.melden()
        self.im_zug = False
        self._fb_gedrueckt = False

    def spiel(self, img, zeilen) -> None:
        if self.schnell_an():
            if getattr(self, "_schnell", None) is None:
                from .schnell import Schnell
                self._schnell = Schnell(self)
            self._schnell.runde(img, zeilen)
            return
        if any("?" in q.text and "spielverlassen" in ocr.normal(q.text).replace(" ", "") for q in zeilen or []):
            if self._dialog_knopf(zeilen, ja=time.time() - getattr(self, "_verlassen_t", 0.0) < 60):
                return
        aktiv = sicht.feuern_aktiv(img)
        zug = next((z.text.strip() for z in zeilen if z.text.strip().lower().startswith("turn") and z.y < 60), None)
        jetzt = time.time()
        if aktiv or zug != getattr(self, "zug_text", None) or not getattr(self, "zug_seit", None):
            self.zug_text, self.zug_seit = zug, jetzt
        elif jetzt - self.zug_seit > float(self.e("spiel.haenger_s", 240)):
            self.log("warn", "runde", f"Runde hängt seit {int(jetzt - self.zug_seit)} s bei „{zug}“ – verlasse sie und starte neu")
            self.zug_seit = None
            self.lobby_verlassen()
            return
        self.tod_waechter(img, zeilen)
        if not aktiv:
            self.im_zug = False
            self.link.update(activity="Im Spiel – warte auf meinen Zug")
            if any("SCHLIE" in q.text.upper() and "CHAT" in q.text.upper() for q in zeilen or []):
                self.chat_zu()
            _ruhig = not self.f.sanft or self.f.nutzer_pause() > 1.5
            if _ruhig:
                self.zahnraeder_sammeln(img)
                self.glhf_senden()
                self.gg_senden()
                self.f.zurueckgeben()
            if self.e("spiel.tab", True) and _ruhig and \
                    time.time() - getattr(self, "tab_t", 0) > (150 if self.f.nutzer_aktiv() else 20) and \
                    not any("SCHLIE" in q.text.upper() and "CHAT" in q.text.upper() for q in zeilen or []):
                try:
                    self.tab_lesen()
                except Exception as ex:
                    self.log("debug", "tab", f"Tab lesen: {ex}")
            self.link.sleep(0.4)
            return
        if self.im_zug:
            self.link.sleep(0.3)
            return
        if not self.e("spiel.zielen", True):
            self.link.sleep(0.5)
            return
        self.im_zug = True
        self.link.update(activity="Mein Zug – ziele")
        self.f._maus(25, 170)
        zug_t0 = time.time()
        self._zug_timer0 = self._timer_jetzt()
        self._zug_frist0 = None
        if self._zug_timer0 is not None and 0 < self._zug_timer0 <= 60:
            self._zug_frist0 = time.time() + self._zug_timer0 - 3.0
            if self._zug_timer0 <= 22:
                self.log("info", "zielen", f"Zug spät erkannt – Timer zeigt nur noch {self._zug_timer0} s, schnelle "
                                           f"Waffenwahl")
        self._eile = False
        self._endspiel = False
        try:
            _tb75 = getattr(self, "tab", None) or {}
            _lb75 = (sum(1 for d in _tb75.values() if not d.get("tot"))
                     if getattr(self, "_tab_runde", None) == self.spiel_seit and len(_tb75) >= 4 else 0)
            if (1 <= _lb75 <= 2 and self._zug_timer0 is not None and self._zug_timer0 >= 24
                    and getattr(self, "_eil_runde", None) != self.spiel_seit):
                self._endspiel = True
                self.log("info", "zielen", f"Endspiel: {_lb75} Gegner lebend, Timer {self._zug_timer0} – genug Zeit, "
                                           f"rechne gründlich")
            elif 1 <= _lb75 <= 2 or (self._zug_timer0 is not None and 0 < self._zug_timer0 <= 22):
                self._eile = True
                self.log("info", "zielen", f"Eilmodus: {_lb75 if _lb75 else '?'} Gegner lebend laut Tab, Timer "
                                           f"{self._zug_timer0} – schnelle Wahl, Schnellplan, sofort feuern")
        except Exception:
            self._eile = False
        self.kiste_hier = None
        if getattr(self, "_zug_spiel", None) != self.spiel_seit:
            self._zug_spiel, self._zug_n = self.spiel_seit, 0
        self._zug_n = getattr(self, "_zug_n", 0) + 1
        if any("SCHLIE" in q.text.upper() and "CHAT" in q.text.upper() for q in zeilen or []):
            self.chat_zu()
        self._ergebnisbild = False
        self.modus_pruefen(img)
        try:
            if not self._kiste_zuerst(img):
                self._schlucht_zuerst(img)
        except Exception as ex:
            self.log("debug", "fahren", f"Kiste/Schlucht: {ex}")
        self.waffe_waehlen()
        img = self.ruhiges_bild()
        bild_t = time.time()
        lage, feld, k, w, plan = self.planen(img, schnell=getattr(self, "_eile", False))
        for _ in range(6):
            einbl = [z for z in lage.zeilen if z.y < lage.hud_y - 20 and z.h >= 25 and
                     any(m in z.text.upper() for m in ("WAFFE", "ITEM"))]
            if not einbl or time.time() - zug_t0 > 9:
                break
            self.log("info", "zielen", f"Einblendung „{einbl[0].text}“ über dem Feld – warte und fotografiere neu")
            time.sleep(0.6)
            img = self.f.bild()
            bild_t = time.time()
            lage, feld, k, w, plan = self.planen(img)
        for _v in range(3):
            if lage.ich is not None or time.time() - zug_t0 > 12:
                break
            self.log("info", "zielen", f"Eigenen Panzer nicht gefunden – fotografiere neu ({_v + 1}/3)")
            time.sleep(0.4)
            img = self.f.bild()
            bild_t = time.time()
            lage, feld, k, w, plan = self.planen(img)
        t_plan = time.time() - bild_t
        ich = lage.ich
        try:
            if lage.ich is not None:
                overlay_daten.plan(lage, feld, w, plan, plan.winkel if plan else None, plan.staerke if plan else None,
                                   getattr(self, "_modell", ""), waffen.wiki_typ(w))
                overlay_daten.ergebnis("Zug läuft – erster Plan (vor Fahrt/Kiste)")
        except Exception:
            pass
        frist = (bild_t + lage.zugzeit - 3) if lage.zugzeit else (zug_t0 + 20)
        if getattr(self, "_zug_frist0", None):
            frist = min(frist, self._zug_frist0)
        if getattr(self, "_eile", False):
            frist = min(frist, zug_t0 + 15.0)
        elif getattr(self, "_endspiel", False):
            frist = min(frist, zug_t0 + 21.0)
        if lage.waffe is None and lage.zugzeit is None and not lage.kreise and not lage.striche:
            self.im_zug = False
            self.link.sleep(1.5)
            return
        if getattr(self, "_ergebnisbild", False) and lage.waffe is None:
            self.log("info", "zielen", "Ergebnisbild (Waffe/Wind unlesbar) – kein Schuss")
            self.im_zug = False
            self.link.sleep(1.5)
            return
        if lage.waffe is None and lage.wind is None:
            self.log("info", "zielen", "Weder Waffe noch Wind im HUD – kein Zug (Rundenende/Lobby), nichts anklicken")
            self.im_zug = False
            self.link.sleep(1.5)
            return
        if ich is None:
            self.log("warn", "zielen", "Eigenen Panzer nicht gefunden – schieße Standardschuss")
        rest = frist - time.time() + 3
        _tk = self.tank_stand(self.f.bild())
        self._tank_leer_zug = _tk is not None and _tk < 0.10
        if self._tank_leer_zug:
            self.log("info", "fahren", f"Tank leer ({_tk * 100:.0f} %) – fahre in diesem Zug nicht")
        if ich is not None and self._zur_mitte() and abs(ich.x - 937) > 120 and rest > 16 and not self._tank_leer():
            self.log("info", "fahren", f"Lobby „{self.fremd_titel}“: alle in die Mitte – fahre von x={ich.x:.0f} Richtung 937")
            self.fahren(937.0, lage, max_s=6.0)
            self.st.letzter_winkel = None
            for _ in range(5):
                time.sleep(0.4)
                img = self.f.bild()
                lage, feld, k, w, plan = self.planen(img, schnell=True)
                ich = lage.ich
                if (ich is not None and plan is not None) or time.time() > frist - 9:
                    break
            rest = frist - time.time() + 3
        _nah82 = [q for q in (getattr(lage, "boden_kisten", []) or [])
                  if ich is not None and 10 <= abs(float(q[0]) - float(ich.x)) <= 320]
        if ich is not None and not (rest > 16 or (rest > 10 and _nah82)) and getattr(lage, "boden_kisten", None):
            self.log("info", "fahren", f"Kiste bleibt liegen: keine Zeit (Rest {rest:.0f} s), Kisten bei x="
                                       f"{', '.join(f'{q[0]:.0f}' for q in lage.boden_kisten[:3])}")
        if ich is not None and self.e("spiel.bewegen", True) and self.e("spiel.kisten_holen", True) \
                and (rest > 16 or (rest > 10 and _nah82)) \
                and not self._zur_mitte() and not self._tank_leer():
            hol = self.kiste_waehlen(lage, feld)
            if hol is not None and rest <= 16 and abs(float(hol[0]) - float(ich.x)) > 260:
                self.log("info", "fahren", f"Kiste x={hol[0]:.0f} ist {abs(float(hol[0]) - float(ich.x)):.0f} px weit – nur "
                                           f"{rest:.0f} s Rest, bleibt diesen Zug liegen")
                hol = None
            if hol is None and getattr(self, "kiste_grund", None):
                self.log("info", "fahren", "Kiste bleibt liegen: " + "; ".join(self.kiste_grund[:3]))
            if hol is not None and self._kein_fahren() and hol[2] != "heil":
                self.log("info", "fahren", f"Lobby „{self.fremd_titel}“ verbietet Fahren – Kiste ({hol[2]}) bleibt liegen")
                hol = None
            if hol is not None:
                hx, hy, hart, hlu = hol
                _ms = float(np.clip(rest - 13.0, 3.0, 8.0))
                _ziel_x = hx
                try:
                    _d_ = abs(hx - ich.x)
                    if _d_ > 300:
                        _sg_ = 1.0 if hx > ich.x else -1.0
                        _halt_ = ich.x + _sg_ * 300.0
                        _gx_ = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None
                                and (_sg_ * (float(g.x) - ich.x)) > 40]
                        _nah_ = [g_ for g_ in _gx_ if abs(g_ - _halt_) < 200 or (_sg_ * (g_ - ich.x)) < 300]
                        if _nah_:
                            _g0_ = min(_nah_, key=lambda g_: _sg_ * (g_ - ich.x))
                            _cap_ = _g0_ - _sg_ * 220.0
                            if _sg_ * (_cap_ - ich.x) >= 60:
                                self.log("info", "fahren", f"Kiste x={hx:.0f} ist {_d_:.0f} px weit – Fahrt endet sonst neben "
                                                           f"Gegner x={_g0_:.0f}, fahre nur bis x={_cap_:.0f}")
                                _ziel_x = _cap_
                            else:
                                self.log("info", "fahren", f"Kiste x={hx:.0f} ({_d_:.0f} px) bleibt liegen – Gegner x={_g0_:.0f} "
                                                           f"steht im Weg, Haltepunkt wäre direkt neben ihm")
                                hol = None
                except Exception:
                    _ziel_x = hx
            if hol is not None and hart != "heil" and abs(hx - ich.x) > 300:
                try:
                    _lp45 = self.eigene_lp(self.f.bild())
                    if _lp45 is not None and _lp45 < 0.30:
                        self.log("info", "fahren", f"Kiste ({hart}) x={hx:.0f} ist {abs(hx - ich.x):.0f} px weit – mit nur "
                                                   f"{_lp45 * 100:.0f} % LP bleibe ich in Deckung")
                        hol = None
                except Exception:
                    pass
            if hol is not None:
                self.log("info", "fahren", f"Kiste ({'Heilung' if hart == 'heil' else 'Waffe' if hart == 'waffe' else 'Drohne'}"
                                           f"{'' if hlu else ', hängt noch tief'}) bei x={hx:.0f} – fahre drüber "
                                           f"(von x={ich.x:.0f}, {abs(hx - ich.x):.0f} px"
                                           f"{', ich bin am nächsten dran' if getattr(self, 'kiste_naechster', False) else ''}"
                                           f", max {_ms:.0f} s)")
                _x_vor_k = float(ich.x)
                self._kiste_ri57 = (time.time(), 1 if float(_ziel_x) > float(ich.x) else -1,
                                    abs(float(_ziel_x) - float(ich.x)))
                self.fahren(_ziel_x, lage, max_s=_ms)
                self.st.letzter_winkel = None
                for _ in range(5):
                    time.sleep(0.4)
                    img = self.f.bild()
                    lage, feld, k, w, plan = self.planen(img, schnell=True)
                    ich = lage.ich
                    if ich is not None and plan is not None:
                        break
                    if time.time() > frist - 9:
                        break
                noch = [q for q in getattr(lage, "boden_kisten", []) if abs(q[0] - hx) < 35 and abs(q[1] - hy) < 60]
                _kweg = bool(not noch and ich is not None and abs(ich.x - hx) > 80)
                if not noch:
                    if not _kweg:
                        self.kisten_runde = getattr(self, "kisten_runde", 0) + 1
                    self.kiste_hier = None
                self.log("info", "fahren", ("Kiste weg – nicht von mir geholt" if _kweg else "Kiste eingesammelt" if not noch else "Kiste noch da (nicht erreicht)")
                         + (f", stehe bei x={ich.x:.0f}" if ich is not None else "")
                         + f" ({getattr(self, 'kisten_runde', 0)} in dieser Runde)")
                if noch and (ich is None or abs(ich.x - hx) < 45):
                    self.kiste_sperre = (hx, time.time())
                elif noch and abs(ich.x - _x_vor_k) < 15:
                    self.kiste_sperre = (hx, time.time() + 120.0)
                    self.kiste_hier = None
                    self.log("info", "fahren", f"Kiste x={hx:.0f} nicht erreichbar (nur {abs(ich.x - _x_vor_k):.0f} px "
                                               f"bewegt) – lasse sie liegen, Platz-/Randfahrt wieder frei")
                elif noch:
                    self.log("info", "fahren", f"Kiste noch {abs(ich.x - hx):.0f} px entfernt – nächster Zug fährt weiter")
                rest = frist - time.time() + 3
        if getattr(self, "kiste_hier", None) and ich is not None:
            _kh = self.kiste_hier
            self.log("info", "fahren", f"Kiste ({_kh[1]}) {'liegt' if _kh[2] else 'fällt'} direkt bei mir (x={_kh[0]:.0f}, "
                                       f"ich x={ich.x:.0f}) – bleibe stehen, keine Rand-/Platzfahrt")
        if getattr(self, "_zug_n", 9) <= 3:
            _warum = [t_ for t_, b_ in (("eigener Panzer nicht erkannt", ich is None),
                                         ("Schalter rand_start aus", not self.e("spiel.rand_start", True)),
                                         (f"nur {rest:.0f} s Zugzeit (Zeit gelesen: {lage.zugzeit})", rest <= 8),
                                         ("Kiste bei mir", bool(getattr(self, "kiste_hier", None))),
                                         ("Lobby-Regel kein Fahren/Mitte", self._kein_fahren() or self._zur_mitte()),
                                         ("Tank leer", self._tank_leer())) if b_]
            if _warum and getattr(self, "_zug_n", 9) <= 3:
                self.log("info", "fahren", f"Startstellung (Zug {getattr(self, '_zug_n', '?')}): keine Fahrt – "
                                           + ", ".join(_warum) + "")
        if ich is not None and self.e("spiel.rand_start", True) and rest > 8 and not getattr(self, "kiste_hier", None) \
                and not self._kein_fahren() and not self._zur_mitte() and not self._tank_leer():
            if getattr(self, "_rand_runde", None) != self.spiel_seit:
                self._rand_runde, self._rand_zuege = self.spiel_seit, 0
                try:
                    self._rand_zuege = min(3, max(0, int(getattr(lage, "zug_nr", None) or 1) - 1))
                    if getattr(self, "_zug_n", 9) <= 1 and time.time() - float(getattr(self, "_lobby_t", 0) or 0) < 300:
                        self._rand_zuege = 0
                    if self._rand_zuege:
                        self.log("info", "fahren", f"Startstellung: Turn {lage.zug_nr} gelesen – {self._rand_zuege} "
                                                   f"Startzüge schon vorbei")
                except Exception:
                    pass
            breite = float(getattr(lage, "breite", 0) or 1875)
            try:
                rand_x, _st_grund = self._start_ziel(lage, feld, ich, breite)
            except Exception as ex:
                self.log("debug", "fahren", f"{ex}")
                rand_x, _st_grund = (70.0 if ich.x < breite / 2 else breite - 70.0), "nächster Rand"
            _r_ich = min(float(ich.x), breite - float(ich.x))
            _drift = (self._rand_zuege >= 3 and _r_ich > 300 and float(getattr(self, "_st_gewinn", 0) or 0) >= 80
                      and getattr(self, "_drift_sperre", None) != self.spiel_seit
                      and min(float(rand_x), breite - float(rand_x)) < _r_ich - 100.0
                      and not self._drift_kostet_treffer(lage, plan, rand_x))
            if _drift:
                _sg51 = 1 if float(rand_x) > float(ich.x) else -1
                _k57 = getattr(self, "_kiste_ri57", None)
                if (_k57 is not None and time.time() - _k57[0] < 25.0 and _k57[1] != _sg51
                        and (len(_k57) < 3 or _k57[2] >= 60.0)):
                    _drift = False
                    self.log("info", "fahren", f"Randdrift nach x={float(rand_x):.0f} ausgelassen – bin in diesem Zug gerade "
                                               f"zur Kiste in die Gegenrichtung gefahren")
            if _drift:
                _sg51 = 1 if float(rand_x) > float(ich.x) else -1
                _alt51 = getattr(self, "_drift_ri51", None)
                if _alt51 is not None and _alt51[0] == self.spiel_seit and _alt51[1] != _sg51:
                    _drift = False
                    self.log("info", "fahren", f"Randdrift nach x={float(rand_x):.0f} ausgelassen – letzte Drift ging in die "
                                               f"Gegenrichtung, kein Pendeln durch die Mitte")
            if _drift:
                try:
                    _gx_d = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
                    _dj_d = min(abs(g_ - float(ich.x)) for g_ in _gx_d) if _gx_d else 9999.0
                    if _dj_d >= 400.0:
                        _drift = False
                        if getattr(self, "_drift_p335", None) != (self.spiel_seit, int(ich.x) // 50):
                            self._drift_p335 = (self.spiel_seit, int(ich.x) // 50)
                            self.log("info", "fahren", f"Randdrift ausgelassen – stehe schon {_dj_d:.0f} px vom nächsten "
                                                       f"Gegner, Tank bleibt für Schüsse/Ausweichen")
                except Exception:
                    pass
            _kurz = False
            try:
                _gx_k = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
                if _gx_k and 40 < abs(ich.x - rand_x) <= 100:
                    _dj_k = min(abs(g_ - float(ich.x)) for g_ in _gx_k)
                    _dn_k = min(abs(g_ - float(rand_x)) for g_ in _gx_k)
                    _kurz = _dj_k < 220.0 and _dn_k >= _dj_k + 50.0 \
                        and not any(min(ich.x, rand_x) < g_ < max(ich.x, rand_x) for g_ in _gx_k)
                    if _kurz and self._rand_zuege < 3:
                        self.log("info", "fahren", f"Startstellung nur {abs(ich.x - rand_x):.0f} px weg, bringt aber "
                                                   f"{_dj_k:.0f} -> {_dn_k:.0f} px Abstand – fahre hin")
            except Exception:
                _kurz = False
            _zeit71 = True
            if (self._rand_zuege < 3 or _drift) and (abs(ich.x - rand_x) > 100 or (_kurz and self._rand_zuege < 3)):
                _t71 = self._timer_jetzt()
                if _t71 is not None and 0 <= _t71 <= 60:
                    frist = min(frist, time.time() + _t71 - 3.0)
                    rest = frist - time.time() + 3
                if (_t71 is not None and _t71 < 0) or frist - time.time() < 12.0:
                    _zeit71 = False
                    self.log("info", "fahren", f"Start-/Randfahrt nach x={float(rand_x):.0f} ausgelassen – nur noch "
                                               f"{max(0.0, frist - time.time() + 3):.0f} s Zugzeit (Timer {_t71}), "
                                               f"Schuss geht vor")
            if _zeit71 and (self._rand_zuege < 3 or _drift) and (abs(ich.x - rand_x) > 100 or (_kurz and self._rand_zuege < 3)):
                if _drift:
                    _kopf = f"Randdrift (Zug {getattr(self, '_zug_n', '?')}, {_r_ich:.0f} px vom Rand)"
                    self._drift_ri51 = (self.spiel_seit, 1 if float(rand_x) > float(ich.x) else -1)
                else:
                    self._rand_zuege += 1
                    _kopf = f"Rundenbeginn (Zug {self._rand_zuege}/3)"
                self.log("info", "fahren", f"{_kopf}: Startstellung x={rand_x:.0f} "
                                           f"({_st_grund}) – fahre von x={ich.x:.0f} hin; "
                                           f"Gegner x={sorted(int(g.x) for g in (lage.gegner or []))}")
                _rx0 = float(ich.x)
                _rziel = self._halt_sicher(ich.x, rand_x, lage, "Startstellung")
                if _rziel is not None:
                    self.fahren(_rziel, lage, max_s=max(2.0, min(6.0, rest - 7.0)))
                self.st.letzter_winkel = None
                for _ in range(5):
                    time.sleep(0.4)
                    img = self.f.bild()
                    lage, feld, k, w, plan = self.planen(img, schnell=True)
                    ich = lage.ich
                    if (ich is not None and plan is not None) or time.time() > frist - 9:
                        break
                if _rziel is not None and ich is not None and abs(float(ich.x) - _rx0) < 15 \
                        and not self._tank_leer():
                    self._rand_zuege = 3
                    self._drift_sperre = self.spiel_seit
                    self.log("info", "fahren", f"Randfahrt kam nicht voran (x={_rx0:.0f} -> {ich.x:.0f}) – "
                                               f"für diese Runde keine weitere Randfahrt")
                elif _rziel is not None and ich is not None and not self._tank_leer():
                    try:
                        _gx41 = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
                        _dj41 = min(abs(g_ - float(ich.x)) for g_ in _gx41) if _gx41 else 9999.0
                        if abs(float(ich.x) - float(_rziel)) > 120.0 and _dj41 < 120.0:
                            self._rand_zuege = 3
                            self._drift_sperre = self.spiel_seit
                            self.log("info", "fahren", f"Randfahrt blieb bei x={ich.x:.0f} hängen ({abs(float(ich.x) - float(_rziel)):.0f} px "
                                                       f"vor dem Ziel, {_dj41:.0f} px neben einem Gegner) – keine weitere "
                                                       f"Randfahrt diese Runde")
                    except Exception:
                        pass
                rest = frist - time.time() + 3
            elif _zeit71 and self._rand_zuege < 3:
                self._rand_zuege = 3
                self.log("info", "fahren", f"Startstellung: {_st_grund} (x={ich.x:.0f}) – keine Fahrt nötig; "
                                           f"Gegner x={sorted(int(g.x) for g in (lage.gegner or []))}")
        eng = ich is not None and any(abs(p.x - ich.x) < 90 and abs(p.y - ich.y) < 90 for p in lage.gegner)
        _schl = physik.mulde(feld.boden, ich.x) if ich is not None else 0.0
        if ich is not None and _schl > 55:
            self.log("info", "fahren", f"Stehe {_schl:.0f} px tief in einer Schlucht – suche einen freieren Platz")
        if ich is not None and self.e("spiel.bewegen", True) and (self.guete(plan) < 250 or eng or _schl > 55) \
                and not getattr(self, "kiste_hier", None) \
                and (rest > 18 or (plan is None and rest > 12)) \
                and not self._kein_fahren() and not self._zur_mitte() and not self._tank_leer():
            ziel_x = self._ring_flucht(lage, feld) if plan is None else None
            if ziel_x is not None:
                self.log("info", "fahren", f"Stehe in einem Ring – jeder Schuss prallt zurück, fahre raus: "
                                           f"x={ich.x:.0f} -> x={ziel_x:.0f}")
            elif rest > 18:
                ziel_x = self.bester_platz(lage, feld, k, w, plan, eng, bis=min(frist - 17, zug_t0 + 11))
            if ziel_x is not None and time.time() > frist - 12:
                self.log("info", "fahren", f"Besserer Platz bei x={ziel_x:.0f}, aber Zugzeit zu knapp "
                                           f"({frist - time.time():.0f} s Rest) – schieße von hier")
                ziel_x = None
            if ziel_x is not None:
                self.fahren(ziel_x, lage, max_s=max(2.0, min(4.0, frist - time.time() - 8.0)))
                self.st.letzter_winkel = None
                for _ in range(5):
                    time.sleep(0.4)
                    img = self.f.bild()
                    lage, feld, k, w, plan = self.planen(img, schnell=True)
                    ich = lage.ich
                    if ich is not None and plan is not None:
                        break
                    if time.time() > frist - 9:
                        break
                    self.log("debug", "zielen", "nach dem Fahren noch kein Plan (%s) – neues Bild"
                             % ("Panzer nicht gefunden" if ich is None else "keine Bahn"))
        if ich is not None and (plan is None or self.guete(plan) < 100) and time.time() < frist - 11 \
                and self.e("spiel.bewegen", True) and self.e("spiel.kisten_holen", True) and not self._zur_mitte() \
                and not self._tank_leer():
            try:
                hol = self.kiste_waehlen(lage, feld)
            except Exception:
                hol = None
            if hol is not None and self._kein_fahren() and hol[2] != "heil":
                hol = None
            if hol is not None and abs(hol[0] - ich.x) <= 300:
                hx, hy, hart, hlu = hol
                self.log("info", "fahren", f"Kiste ({'Heilung' if hart == 'heil' else 'Waffe' if hart == 'waffe' else 'Drohne'})"
                                           f" bei x={hx:.0f} erst jetzt erreichbar – fahre drüber statt "
                                           f"{'Notschuss' if plan is None else 'schwachem Schuss'} von hier")
                self.fahren(hx, lage, max_s=min(4.5, frist - time.time() - 7))
                self.st.letzter_winkel = None
                for _ in range(4):
                    time.sleep(0.4)
                    img = self.f.bild()
                    lage, feld, k, w, plan = self.planen(img, schnell=True)
                    ich = lage.ich
                    if (ich is not None and plan is not None) or time.time() > frist - 6:
                        break
                noch = [q for q in getattr(lage, "boden_kisten", []) if abs(q[0] - hx) < 35 and abs(q[1] - hy) < 60]
                _kweg = bool(not noch and ich is not None and abs(ich.x - hx) > 80)
                if not noch:
                    if not _kweg:
                        self.kisten_runde = getattr(self, "kisten_runde", 0) + 1
                    self.kiste_hier = None
                else:
                    self.kiste_sperre = (hx, time.time())
                self.log("info", "fahren", ("Kiste weg – nicht von mir geholt" if _kweg else "Kiste eingesammelt" if not noch else "Kiste noch da (nicht erreicht)")
                         + (f", stehe bei x={ich.x:.0f}" if ich is not None else "")
                         + f" ({getattr(self, 'kisten_runde', 0)} in dieser Runde)")
        self.melden(waffe=lage.waffe or "?", wind=lage.wind if lage.wind is not None else "?")
        if plan is None and ich is not None and (lage.kreise or lage.striche):
            try:
                from pathlib import Path as _P
                _o = _P(__file__).resolve().parent.parent / "daten" / "debug"
                Image.fromarray(img).save(_o / (time.strftime("%H%M%S") + "_keinplan.png"))
                for _alt in sorted(_o.glob("*_keinplan.png"), key=lambda q: q.stat().st_mtime)[:-10]:
                    _alt.unlink()
            except Exception as ex:
                self.log("debug", "debug", f"keinplan-Bild: {ex}")
            for _ in range(2):
                if time.time() > frist - 10:
                    break
                time.sleep(0.3)
                img2 = self.f.bild()
                l2, f2, k2, w2, p2 = self.planen(img2, schnell=True)
                if p2 is not None and l2.ich is not None:
                    self.log("info", "zielen", "Erstes Bild ohne Bandenschuss – neues Bild ergab einen Plan")
                    img, lage, feld, k, w, plan, ich = img2, l2, f2, k2, w2, p2, l2.ich
                    break
        _ohne = plan is None or (plan.bewertung < 10 and plan.ziel >= 0 and "Kiste" not in (plan.extras or ""))
        if _ohne and w is not None and ich is not None:
            _wp = getattr(self, "_wahl_plaene", {}).get(w.id)
            if _wp and _wp[0] is not None and _wp[0].bewertung >= 10 and time.time() - _wp[1] < 30 \
                    and _wp[0].robust // 100 >= 3 \
                    and _wp[2] is not None and abs(ich.x - _wp[2]) < 15:
                plan = _wp[0]
                self.log("info", "zielen", f"Kein Treffer-Plan im neuen Bild – nehme den Plan aus der Waffenwahl "
                                           f"({plan.winkel:.1f}°/{plan.staerke:.0f}, Wert {plan.bewertung:.0f}, "
                                           f"Härte {plan.robust // 100}/4)")
        _ohne = plan is None or (plan.bewertung < 10 and plan.ziel >= 0 and "Kiste" not in (plan.extras or ""))
        if plan is not None and plan.bewertung < 10 and plan.robust // 100 < 2 and \
                (plan.ziel < 0 or "Kiste" in (plan.extras or "")):
            _ohne = True
        if _ohne and w is not None and ich is not None and time.time() < frist - 10 \
                and self.e("spiel.waffe_wechseln", True) and not getattr(self, "_ergebnisbild", False):
            try:
                _alt = []
                for _wid, (_pl, _t, _x) in list(getattr(self, "_wahl_plaene", {}).items()):
                    if _wid == w.id or _pl is None or _pl.bewertung < 10 or _pl.robust // 100 < 3:
                        continue
                    if time.time() - _t > 40 or _x is None or abs(ich.x - _x) > 15:
                        continue
                    if _wid in getattr(self, "_wahl_waffen", {}):
                        _alt.append((self.guete(_pl), _wid, _pl))
                if _alt:
                    _alt.sort(key=lambda q: -q[0])
                    _w2 = self._wahl_waffen[_alt[0][1]]
                    _p2w = _alt[0][2]
                    self.log("info", "waffe", f"Kein Treffer mit {w.de} – wechsle auf {_w2.de} (Waffenwahl-Plan "
                                              f"{_p2w.winkel:.1f}°/{_p2w.staerke:.0f}, Härte {_p2w.robust // 100}/4)")
                    if self._waffe_wechseln(_w2):
                        time.sleep(0.3)
                        img2 = self.f.bild()
                        l2, f2, k2, w2_, p2_ = self.planen(img2, schnell=time.time() > frist - 14)
                        if w2_ is not None and w2_.id == _w2.id and l2.ich is not None:
                            if p2_ is None or (p2_.bewertung < 10 and "Kiste" not in (p2_.extras or "")):
                                p2_ = _p2w
                                self.log("info", "zielen", f"{_w2.de}: neues Bild ohne Treffer – nehme den Waffenwahl-Plan")
                            img, lage, feld, k, w, plan, ich = img2, l2, f2, k2, w2_, p2_, l2.ich
                            self.log("info", "waffe", f"Gewechselt auf {_w2.de}: Plan {plan.winkel:.1f}°/{plan.staerke:.0f}, "
                                                      f"Wert {plan.bewertung:.0f}, Härte {plan.robust // 100}/4")
                        else:
                            self.log("info", "waffe", f"Wechsel auf {_w2.de} nicht bestätigt (Anzeige: {l2.waffe!r})")
                    else:
                        self.log("info", "waffe", f"Wechsel auf {_w2.de} fehlgeschlagen – {w.de} bleibt")
            except Exception as ex:
                self.log("warn", "waffe", f"Waffenwechsel: {ex}")
        if (plan is not None and w is not None and ich is not None and bool(self.e("spiel.gruendlich", True))
                and time.time() < frist - 12):
            try:
                _tg = time.time()
                _img_g = self.f.bild()
                _lg, _fg, _kg, _wg, _pg = self.planen(_img_g, schnell=False)
                _dtg = time.time() - _tg
                _kiste_nur = _pg is not None and (_pg.ziel < 0 or (_pg.bewertung < 10 and "Kiste" in (_pg.extras or "")))
                _gegner_gut = plan.ziel >= 0 and plan.bewertung >= 10 and plan.robust // 100 >= 3
                if _kiste_nur and _gegner_gut and _pg.robust // 100 <= 1:
                    self.log("info", "zielen", f"Gründlich nachgerechnet ({_dtg:.1f} s): nur Kiste/Drohne "
                                               f"{_pg.winkel:.0f}°/{_pg.staerke:.0f} Härte {_pg.robust // 100}/4 – Gegner-Plan "
                                               f"{plan.winkel:.0f}°/{plan.staerke:.0f} (Wert {plan.bewertung:.0f}, Härte "
                                               f"{plan.robust // 100}/4) bleibt")
                    _pg = None
                if (_pg is not None and _wg is not None and _wg.id == w.id and _lg.ich is not None
                        and (_pg.bewertung >= 10 or "Kiste" in (_pg.extras or ""))):
                    self.log("info", "zielen", f"Gründlich nachgerechnet ({_dtg:.1f} s): {_pg.winkel:.0f}°/{_pg.staerke:.0f} "
                                               f"Wert {_pg.bewertung:.0f}, Härte {_pg.robust // 100}/4 (Schnellplan "
                                               f"{plan.winkel:.0f}°/{plan.staerke:.0f} Wert {plan.bewertung:.0f}, "
                                               f"Härte {plan.robust // 100}/4)")
                    img, lage, feld, k, plan, ich = _img_g, _lg, _fg, _kg, _pg, _lg.ich
                    t_plan = _dtg
                else:
                    self.log("info", "zielen", f"Gründlich nachgerechnet ({_dtg:.1f} s): kein besserer Treffer-Plan – "
                                               f"Schnellplan bleibt")
            except Exception as ex:
                self.log("debug", "zielen", f"gründlich: {ex}")
        if plan is None:
            winkel, staerke = 60.0, 70.0
            try:
                if ich is not None:
                    sw = physik.sicherer_schuss(feld, k, float(lage.wind or 0), schwerkraft=(w.schwerkraft if w else 1.0),
                                                wind_faktor=(w.wind if w else 1.0))
                    if sw is not None:
                        winkel, staerke = sw
            except Exception as ex:
                self.log("debug", "zielen", f"sicherer Notschuss: {ex}")
            self.log("warn", "zielen", f"Kein Bandenschuss möglich ({len(lage.kreise)}○ {len(lage.striche)}/) – "
                                       f"Notschuss {winkel:.0f}°/{staerke:.0f} (weit weg von mir)")
        else:
            winkel, staerke = plan.winkel, plan.staerke
            was = ("Gegner %d" % plan.ziel if plan.ziel >= 0 and plan.bewertung >= 10 else
                   "Kiste/Drohne" if plan.ziel < 0 else "nur Bande (kein Gegner erreichbar)")
            if plan.ziel < 0 or "Kiste" in (plan.extras or ""):
                self.kisten_runde = getattr(self, "kisten_runde", 0) + 1
                self.log("info", "kiste", f"Kistenschuss geplant – {self.kisten_runde} Kiste(n)/Drohne(n) in dieser "
                                          f"Runde (Ziel 2–3, Wert jetzt {self.kiste_wert():.0f})")
            self.log("info", "zielen",
                     f"Waffe {lage.waffe} | Wind {lage.wind} | Banden {len(lage.kreise)}○ {len(lage.striche)}/ | Kisten {len(lage.kisten)} Drohnen {len(lage.drohnen)} Portale {len(lage.portale) // 2} Mal {len(lage.mal)} Löcher {len(lage.loecher)} | "
                     f"Plan {winkel:.1f}° Stärke {staerke:.0f} -> {was}{plan.extras}, Wert {plan.bewertung:.0f} "
                     f"(Abpraller {plan.abpraller}, Härtetest {plan.robust // 100}/4, Nachbarn {plan.robust % 100}) "
                     f"| Zeit: Plan {t_plan:.1f} s, seit Zugbeginn {time.time() - zug_t0:.1f} s")
        _dbk = ""
        try:
            _dbk = waffen_db.kurz(w)
            if _dbk:
                self.log("info", "waffe_db", f"{w.de}: {_dbk}")
        except Exception:
            pass
        try:
            overlay_daten.plan(lage, feld, w, plan, winkel, staerke,
                               getattr(self, "_modell", "") + (f" | DB: {_dbk}" if _dbk else ""), waffen.wiki_typ(w))
        except Exception:
            pass
        if time.time() < frist - 6:
            self.zahnraeder_sammeln(img)
        _leer = plan is None or (plan.ziel >= 0 and plan.bewertung < 10 and "Kiste" not in (plan.extras or ""))
        if not _leer and plan is not None and plan.robust // 100 <= 1 \
                and (plan.ziel < 0 or (plan.bewertung < 10 and "Kiste" in (plan.extras or ""))):
            _leer = True
            self.log("info", "zielen", f"Nur Kiste/Drohne mit Härte {plan.robust // 100}/4 – zu unsicher")
        _immer83 = bool(self.e("spiel.immer_schiessen", True))
        _gef83 = False
        if _leer and (_immer83 or self.e("spiel.nicht_ins_leere", True)):
            _n = getattr(self, "_leer_zuege", 0)
            if _n < 2 or _immer83:
                if _immer83:
                    self.log("info", "zielen", f"Kein sicherer Treffer-Plan – {'suche erst neue Stellung, ' if time.time() < frist - 11 else ''}"
                                               f"schieße auf jeden Fall")
                    _ft86 = self._fast_treffer(feld, k, lage, w, frist)
                    if _ft86 is not None:
                        winkel, staerke = _ft86
                else:
                    self._leer_zuege = _n + 1
                    self.log("info", "zielen", f"Kein Gegner/keine Kiste treffbar – schieße NICHT, "
                                               f"{w.de if w else 'Waffe'} bleibt (ausgelassen {_n + 1}/2 in Folge)")
                try:
                    _gg = [g for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
                    if ich is not None and _gg and time.time() < frist - (11 if _immer83 else 5) \
                            and not getattr(self, "kiste_hier", None) \
                            and not getattr(self, "_ergebnisbild", False) and not self._tank_leer():
                        _g = min(_gg, key=lambda g: abs(g.x - ich.x))
                        _d = _g.x - ich.x
                        _weg = max(0.0, min(250.0, abs(_d) - 300.0))
                        _rich = float(np.sign(_d))
                        if abs(_d) < 200:
                            _weg, _rich = min(250.0, 300.0 - abs(_d)), -_rich if _d else 1.0
                        _neu_st, _bk, _st_txt = False, [], ""
                        if _weg < 60 and physik.PFLICHT_BANDE:
                            _weg, _rich, _neu_st = 180.0, float(np.sign(lage.breite / 2 - ich.x) or 1.0), True
                            _bk = [q for q in (getattr(lage, "boden_kisten", []) or []) if abs(q[0] - ich.x) > 60]
                            if _bk:
                                _kx = float(min(_bk, key=lambda q: abs(q[0] - ich.x))[0])
                                _weg, _rich = min(250.0, abs(_kx - ich.x)), float(np.sign(_kx - ich.x))
                            _st_txt = "Kiste" if _bk else "Feldmitte"
                            if not _bk:
                                _gx2 = [float(g.x) for g in _gg]
                                _best2 = None
                                for _r2 in (-1.0, 1.0):
                                    for _w2 in (180.0, 140.0, 100.0, 60.0):
                                        _x2 = float(np.clip(ich.x + _r2 * _w2, 40, lage.breite - 40))
                                        if abs(_x2 - ich.x) < 60 or any(min(ich.x, _x2) < g < max(ich.x, _x2) for g in _gx2):
                                            continue
                                        _f2 = min([abs(g - _x2) for g in _gx2] or [999.0])
                                        if _f2 < 220.0:
                                            continue
                                        _sc2 = min(_f2, 500.0) - 0.3 * min(_x2, lage.breite - _x2)
                                        if _best2 is None or _sc2 > _best2[0]:
                                            _best2 = (_sc2, _r2, abs(_x2 - ich.x), _f2)
                                        break
                                if _best2 is None:
                                    _weg, _st_txt = 0.0, "keine sichere Stellung"
                                    self.log("info", "fahren", "Keine Bande möglich – keine Stellung mit ≥ 220 px Abstand zu "
                                                               "allen Gegnern erreichbar, bleibe stehen")
                                else:
                                    _rich, _weg = _best2[1], _best2[2]
                                    _st_txt = f"{'links' if _rich < 0 else 'rechts'}, dort {_best2[3]:.0f} px Abstand"
                            elif _rich == float(np.sign(_d)) and abs(_d) - 180.0 < 250.0:
                                _platz = (lage.breite - 40 - ich.x) if _rich < 0 else (ich.x - 40)
                                if _platz >= 120 and not _bk:
                                    _rich, _weg, _st_txt = -_rich, min(_weg, _platz), "weg vom Gegner"
                                else:
                                    _weg = min(_weg, max(0.0, abs(_d) - 220.0))
                                    _st_txt += ", Abstand zum Gegner halten"
                        if not _neu_st and _weg >= 60:
                            _gx3 = [float(g.x) for g in _gg]
                            _vor3 = [g_ for g_ in _gx3 if _rich * (g_ - ich.x) > 10]
                            _weg_alt3 = _weg
                            _fo3 = min(abs(g_ - float(np.clip(ich.x + _rich * _weg, 40, lage.breite - 40))) for g_ in _gx3)
                            if _vor3:
                                _gn3 = min(_vor3, key=lambda g_: abs(g_ - ich.x))
                                _weg = min(_weg, max(0.0, abs(_gn3 - ich.x) - (400.0 if abs(_gn3 - ich.x) > 500 else 150.0)))
                            _zx3 = float(np.clip(ich.x + _rich * _weg, 40, lage.breite - 40))
                            _fj3 = min(abs(g_ - ich.x) for g_ in _gx3)
                            _fn3 = min(abs(g_ - _zx3) for g_ in _gx3)
                            if _weg >= 60 and _fn3 < _fj3 + 30.0 and _fn3 < 400.0:
                                _weg = 0.0
                            if _weg < _weg_alt3:
                                self.log("info", "fahren", f"Nichts treffbar – Fahrt {'gekürzt auf ' + format(_weg, '.0f') + ' px' if _weg >= 60 else 'gestrichen'}: "
                                                           f"Ziel läge {_fo3:.0f} px neben einem Gegner (jetzt {_fj3:.0f} px)")
                        if _weg >= 60:
                            _zx = float(np.clip(ich.x + _rich * _weg, 40, lage.breite - 40))
                            _x0 = float(ich.x)
                            self.fahren(_zx, lage, max_s=min(4.0, frist - time.time() - (7 if _immer83 else 2)))
                            _gef83 = True
                            self.log("info", "fahren", (f"Keine Bande möglich – neue Stellung Richtung {_st_txt}" if _neu_st else
                                                        f"Nichts treffbar – fahre {'weg von' if abs(_d) < 200 else 'Richtung'} {getattr(_g, 'name', 'Gegner')}") + " "
                                                       f"(von x={_x0:.0f} Ziel {_zx:.0f}, Abstand war {abs(_d):.0f} px)")
                except Exception as ex:
                    self.log("debug", "fahren", f"Annäherung: {ex}")
                if not _immer83:
                    return
                if _gef83 and time.time() < frist - 5:
                    try:
                        self.st.letzter_winkel = None
                        img = self.ruhiges_bild()
                        _l83, _f83, _k83, _w83, _p83 = self.planen(img, schnell=True)
                        if _l83.ich is not None:
                            lage, feld, k, plan, ich = _l83, _f83, _k83, _p83, _l83.ich
                            w = _w83 or w
                            if plan is not None:
                                winkel, staerke = plan.winkel, plan.staerke
                                _ok83 = plan.ziel >= 0 and plan.bewertung >= 10
                                self.log("info", "zielen", f"Nach der Fahrt neu geplant: {winkel:.0f}°/{staerke:.0f} -> "
                                                           f"{'Gegner %d' % plan.ziel if _ok83 else 'kein sicherer Treffer'}, "
                                                           f"Wert {plan.bewertung:.0f}, Härte {plan.robust // 100}/4")
                                if not _ok83:
                                    _ft86 = self._fast_treffer(feld, k, lage, w, frist)
                                    if _ft86 is not None:
                                        winkel, staerke = _ft86
                            elif (_ft86b := self._fast_treffer(feld, k, lage, w, frist)) is not None:
                                winkel, staerke = _ft86b
                            else:
                                _sw83 = physik.sicherer_schuss(feld, k, float(lage.wind or 0),
                                                               schwerkraft=(w.schwerkraft if w else 1.0),
                                                               wind_faktor=(w.wind if w else 1.0))
                                if _sw83 is not None:
                                    winkel, staerke = _sw83
                                self.log("info", "zielen", f"Nach der Fahrt kein Plan – Notschuss {winkel:.0f}°/{staerke:.0f}")
                    except Exception as ex:
                        self.log("debug", "zielen", f"neu planen: {ex}")
            else:
                self.log("info", "zielen", "Schon 2 Züge in Folge ausgelassen – schieße diesmal trotzdem (Kick-Schutz)")
        self._leer_zuege = 0
        if ich is not None:
            winkel, staerke = self.im_feld_halten(feld, k, lage, w, plan, winkel, staerke)
        ok = self.st.einstellen(self.st.bot_zu_spiel(winkel), staerke, (ich.x, ich.y) if ich else None,
                                bis=max(frist, time.time() + 2.5) if getattr(self, "_eile", False) else frist)
        if not ok:
            self.log("warn", "zielen", "Winkel/Stärke ließ sich nicht sicher einstellen – schieße trotzdem")
        try:
            img, lage, plan, winkel, staerke = self._kontrolle_vor_feuern(img, lage, plan, w, winkel, staerke, frist)
        except Exception as ex:
            self.log("debug", "zielen", f"Kontrolle: {ex}")
        vor = self.f.bild()
        if not sicht.feuern_aktiv(vor):
            try:
                Image.fromarray(vor).save(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "daten", "debug", time.strftime("%H%M%S") + "_aus.jpg"), quality=85)
            except Exception:
                pass
            for _ in range(2):
                time.sleep(0.25)
                vor = self.f.bild()
                if sicht.feuern_aktiv(vor):
                    self.log("info", "zielen", "FEUERN wirkte kurz aus, ist aber an – schieße")
                    break
        if not sicht.feuern_aktiv(vor):
            _ein79 = self._eingerastet(vor)
            _leer79 = (not _ein79) and self._munition_leer(vor)
            if _ein79 or _leer79:
                self.log("info", "zielen", f"Zugzeit vorbei – Spiel hat den eingestellten Schuss {winkel:.0f}°/{staerke:.0f} "
                                           f"selbst ausgelöst ({'EINGERASTET' if _ein79 else 'Munition jetzt 0'}, p379)")
                self.xp_vor = sicht.xp_hud(vor)
                self._runden_xp = max(int(getattr(self, "_runden_xp", 0) or 0), int(self.xp_vor or 0))
                self.metr["schuesse"] += 1
                self.letzter_schuss = time.time()
                self.melden()
                self.nach_schuss(img, lage, plan, winkel, staerke)
                return
            if getattr(self, "_endspiel", False):
                self._eil_runde = self.spiel_seit
                self.log("info", "zielen", "Endspiel-Zug verpasst – ab jetzt wieder Eilmodus in dieser Runde")
            self.log("warn", "zielen", f"FEUERN schon aus – Zugzeit abgelaufen, Schuss verpasst "
                                       f"({time.time() - bild_t:.0f} s nach dem Zugbild, Zugzeit gelesen: {lage.zugzeit})")
            return
        self.xp_vor = sicht.xp_hud(vor)
        self._runden_xp = max(int(getattr(self, "_runden_xp", 0) or 0), int(self.xp_vor or 0))
        self.xp_nachtrag(self.xp_vor)
        self.st.feuern()
        self.metr["schuesse"] += 1
        self.letzter_schuss = time.time()
        self.melden()
        self.nach_schuss(img, lage, plan, winkel, staerke)

    def _munition_leer(self, b_) -> bool:
        """(002404_aus: FEUERN grau, Lakaienhorde-Munition „0“, Schussspur vom Panzer, Timer schon nächster Zug):
        Munitionszahl neben dem Waffennamen zeigt 0 -> der Schuss ist abgegangen."""
        try:
            hh, ww = b_.shape[:2]
            x0, y0 = sicht._s(ww, hh, 620, 1300)
            x1, y1 = sicht._s(ww, hh, 1000, 1360)
            xm, _ = sicht._s(ww, hh, 900, 1300)
            t = [z.text.strip() for z in ocr.lesen(b_, (x0, y0, x1 - x0, y1 - y0)) if z.x >= xm]
            return any(x in ("0", "o", "O", "D") for x in t)
        except Exception:
            return False

    def _eingerastet(self, b_) -> bool:
        """FEUERN-Knopf zeigt grau „EINGERASTET“ (Schuss eingeloggt). Schwache graue Schrift liest die OCR nur
        verkleinert (0,6x) mit Kontrastdehnung – „GERAS“."""
        try:
            import cv2
            hh, ww = b_.shape[:2]
            x0, y0 = sicht._s(ww, hh, 1010, 1225)
            x1, y1 = sicht._s(ww, hh, 1370, 1345)
            c = b_[y0:y1, x0:x1].astype(np.float32).mean(2)
            lo, hi = np.percentile(c, 5), np.percentile(c, 99.5)
            c = np.clip((c - lo) * 255 / (hi - lo + 1), 0, 255).astype(np.uint8)
            c = cv2.resize(c, None, fx=0.6, fy=0.6)
            c = cv2.copyMakeBorder(c, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=int(np.median(c)))
            t = " ".join(z.text.upper() for z in ocr.lesen(np.dstack([c] * 3)))
            return any(m in t for m in ("GERAS", "RASTET", "EINGER"))
        except Exception:
            return False

    def _timer_jetzt(self):
        """Zugtimer oben Mitte frisch lesen – Sekunden, -1 = FEUERN-Knopf aus, None = nicht lesbar."""
        try:
            b_ = self.f.bild()
            hh, ww = b_.shape[:2]
            zz = [z for z in ocr.lesen(b_, (int(ww / 2 - 220 * ww / 1875), 0, int(440 * ww / 1875),
                                            int(160 * hh / 1360)))
                  if re.fullmatch(r"\d{1,3}", z.text.strip()) and z.h > int(28 * hh / 1360)]
            if not sicht.feuern_aktiv(b_):
                return -1
            return int(zz[0].text.strip()) if zz else None
        except Exception:
            return None

    def _nachtrag_pruefen(self, img) -> None:
        """(jeden Schuss < 10 XP prüfen): die Anzeige zeigt nach dem Treffer zuerst +5 und zählt
        den Schaden erst später hoch. Der Nachtrag wurde nur beim NÄCHSTEN eigenen Schuss gelesen – nach ausgelassenem
        Zug, eigenem Tod oder Rundenende blieb „+5“ stehen (289x gemeldet 5, 187 mit Nachtrag, 102 ohne).
        Jetzt alle 6 s im Spiel nachsehen (frühestens 12 s nach dem Schuss)."""
        l = getattr(self, "letzt_schuss", None)
        if not l or l.get("nach") is None or time.time() - l["t"] < 12 or time.time() - getattr(self, "_nt_t", 0) < 6:
            return
        self._nt_t = time.time()
        try:
            hx = sicht.xp_hud(img)
        except Exception:
            return
        if hx is not None and 0 < hx - l["nach"] <= 120:
            self.xp_nachtrag(hx)

    def xp_nachtrag(self, vor_jetzt) -> None:
        """–04:51: Anzeige unten links zählte erst NACH dem Lesen hoch (Sonnensalve gemeldet +5, real +11;
        Botherer gemeldet 0, real +10). Beim nächsten Schuss steht der echte Stand da -> letzten Schuss korrigieren."""
        l = getattr(self, "letzt_schuss", None)
        self.letzt_schuss = None
        if not l or vor_jetzt is None or l["nach"] is None or time.time() - l["t"] > 330:
            return
        plus = vor_jetzt - l["nach"]
        if plus <= 0 or plus > 300:
            return
        alt = l["xp"] or 0
        _gr = 5 if physik.PFLICHT_BANDE else 0
        war_treffer = alt > _gr and not l["selbst"]
        neu_treffer = (alt + plus) > _gr
        if not war_treffer and neu_treffer:
            self.metr["treffer"] += 1
        if l["wid"] and self.e("spiel.lernen", True):
            if l["xp"] is None:
                waffen.lernen(l["wid"], plus > _gr, plus)
            else:
                waffen.nachlernen(l["wid"], war_treffer or not neu_treffer, plus)
        self.metr["xp_runde"] = vor_jetzt
        self._runden_xp = max(int(getattr(self, "_runden_xp", 0) or 0), int(vor_jetzt or 0))
        self.log("info", "schuss", f"Nachtrag {l['waffe']}: +{plus} XP kamen verspätet an "
                                     f"(gemeldet {alt}, real {alt + plus}) [{l['marke']}]")

    def _fast_treffer(self, feld, k, lage, w, frist):
        """(Winkel, Stärke) einer Bahn, die knapp neben/auf einem Gegner endet, oder None."""
        if feld is None or k is None or time.time() > frist - 4:
            return None
        try:
            _t86 = time.time()
            nv = physik.naher_versuch(feld, k, float(lage.wind or 0), schwerkraft=(w.schwerkraft if w else 1.0),
                                      wind_faktor=(w.wind if w else 1.0),
                                      salve_drift=self.SALVE_DRIFT.get(w.familie if w else "", 0.0) * float(lage.wind or 0),
                                      rollen=(self.ROLLER.get(w.familie, 2 if waffen.ist_flare(w) else None) if w else None))
            if nv is None or nv[2] > 60:
                ks = self._kisten_notschuss(feld, k, lage, w)
                if ks is not None:
                    self.log("info", "zielen", f"Kein Gegner zu treffen – schieße Kiste/Drohne ab: {ks[0]:.0f}°/{ks[1]:.0f}")
                    return ks
            if nv is None or nv[2] > 260:
                self.log("info", "zielen", f"Fast-Treffer: keine Bahn ≤ 260 px an einem Gegner "
                                           f"({'keine' if nv is None else format(nv[2], '.0f') + ' px'}, {time.time() - _t86:.1f} s)")
                return None
            self.log("info", "zielen", f"Fast-Treffer statt Notschuss: {nv[0]:.1f}°/{nv[1]:.0f} – Bahn endet {nv[2]:.0f} px "
                                       f"neben Gegner {nv[3]} ({time.time() - _t86:.1f} s)")
            return nv[0], nv[1]
        except Exception as ex:
            self.log("debug", "zielen", f"Fast-Treffer: {ex}")
            return None

    def _kisten_notschuss(self, feld, k, lage, w):
        if w is not None and w.familie in self.KEIN_FLUG:
            return None
        return physik.kisten_schuss(feld, k, float(lage.wind or 0), getattr(lage, "boden_kisten", []) or [],
                                    schwerkraft=(w.schwerkraft if w else 1.0), wind_faktor=(w.wind if w else 1.0))

    def im_feld_halten(self, feld, k, lage, w, plan, winkel, staerke):
        """(„schießt er manchmal einfach direkt ins Nichts aus dem Feld raus, das bringt absolut nichts“):
        Schüsse ohne sicheren Treffer, die das Feld verlassen, durch Kistenschuss oder Einschlag nahe am Gegner ersetzen."""
        try:
            if feld is None or k is None or (plan is not None and plan.bewertung >= 10 and abs(plan.winkel - winkel) < 2):
                return winkel, staerke
            if w is not None and w.familie in self.KEIN_FLUG:
                return winkel, staerke
            sk, wf, wi = (w.schwerkraft if w else 1.0), (w.wind if w else 1.0), float(lage.wind or 0)
            if physik.bleibt_im_feld(feld, k, winkel, staerke, wi, schwerkraft=sk, wind_faktor=wf):
                return winkel, staerke
            nv = physik.naher_versuch(feld, k, wi, schwerkraft=sk, wind_faktor=wf)
            neu, was = None, "Kiste/Drohne"
            if nv is None or nv[2] > 60:
                neu = self._kisten_notschuss(feld, k, lage, w)
            if neu is None:
                neu, was = ((nv[0], nv[1]), f"{nv[2]:.0f} px neben Gegner") if nv is not None else (None, "")
            if neu is None:
                neu, was = physik.sicherer_schuss(feld, k, wi, schwerkraft=sk, wind_faktor=wf), "Einschlag im Feld"
            if neu is None:
                self.log("info", "zielen", f"{winkel:.0f}°/{staerke:.0f} verlässt das Feld, nichts Besseres gefunden")
                return winkel, staerke
            self.log("info", "zielen", f"{winkel:.0f}°/{staerke:.0f} flöge aus dem Feld – stattdessen {neu[0]:.0f}°/{neu[1]:.0f} "
                                       f"({was})")
            return neu
        except Exception as ex:
            self.log("debug", "zielen", f"{ex}")
            return winkel, staerke

    def _kiste_zuerst(self, img) -> bool:
        """(„mehr versuchen zu Versorgungskisten zu fahren“): blieben 132 Kisten liegen,
        weil nach Waffenwahl und Planung die Zeit fehlte. Jetzt gleich zu Zugbeginn hinfahren, wenn eine in Reichweite liegt."""
        if self._eile or not (self.e("spiel.bewegen", True) and self.e("spiel.kisten_holen", True)) \
                or self._zur_mitte() or self._kein_fahren():
            return False
        t = self._zug_timer0
        if t is not None and t < 24:
            return False
        hud = int(sicht.BASIS_H * 1205 / 1360)
        if not sicht.boden_kisten(img, hud, ()):
            return False
        tk = self.tank_stand(img)
        if tk is not None and tk < 0.15:
            return False
        lage = sicht.auswerten(img, self.e("spiel.name", ""))
        if lage.ich is None:
            return False
        feld = physik.Feld.aus_lage(lage)
        hol = self.kiste_waehlen(lage, feld)
        x0 = float(lage.ich.x)
        if hol is None or hol[2] == "drohne" or not 12 <= abs(float(hol[0]) - x0) <= (380 if t is not None else 200):
            return False
        hx, _, art, _ = hol
        sg = 1.0 if hx > x0 else -1.0
        if abs(hx - x0) > 250 and any(40 < sg * (float(g.x) - x0) < abs(hx - x0) + 150 for g in lage.gegner):
            return False
        ms = float(np.clip(abs(hx - x0) / 80.0 + 0.8, 1.5, 5.0))
        self.log("info", "fahren", f"Kiste ({'Heilung' if art == 'heil' else 'Waffe'}) bei x={hx:.0f}, {abs(hx - x0):.0f} px weit – "
                                   f"hole sie gleich zu Zugbeginn")
        self.fahren(float(hx), lage, max_s=ms)
        self.st.letzter_winkel = None
        self._kiste_ri57 = (time.time(), int(sg), abs(float(hx) - x0))
        time.sleep(0.3)
        b2 = self.f.bild()
        if b2 is None:
            return True
        noch = [q for q in sicht.boden_kisten(b2, hud, ()) if abs(q[0] - hx) < 35]
        l2 = sicht.auswerten(b2, self.e("spiel.name", "")) if noch else None
        if not noch:
            self.kisten_runde = getattr(self, "kisten_runde", 0) + 1
            self.log("info", "fahren", f"Kiste eingesammelt ({self.kisten_runde} in dieser Runde)")
        elif l2 is not None and l2.ich is not None and (abs(l2.ich.x - hx) < 45 or abs(l2.ich.x - x0) < 15):
            self.kiste_sperre = (hx, time.time())
            self.log("info", "fahren", f"Kiste noch da, stehe bei x={l2.ich.x:.0f} – lasse sie liegen")
        return True

    def freier_platz(self, boden, x0: float, gegner=(), breite: float = 1875.0):
        """nächster Platz (höchstens 260 px), der deutlich freier liegt als x0 und erreichbar ist. (x, Tiefe) oder None."""
        hier = physik.mulde(boden, x0)
        gx = [float(g.x) for g in gegner]
        nah0 = min([abs(g - x0) for g in gx] or [999.0])
        best = None
        for d in range(40, 261, 10):
            for x in (x0 - d, x0 + d):
                if not 45 <= x <= breite - 45:
                    continue
                a, e = sorted((int(x0), int(x)))
                w = boden[a:e + 1] if x > x0 else boden[a:e + 1][::-1]
                if len(w) > 13 and float(np.nanmax(w[:-12] - w[12:])) > 60:
                    continue
                t = physik.mulde(boden, x)
                nah = min([abs(g - x) for g in gx] or [999.0])
                if t > hier - 25 or t > 35 or (nah < 160 and nah < nah0):
                    continue
                wert = -t - 0.15 * d + 0.05 * min(nah, 400.0)
                if best is None or wert > best[0]:
                    best = (wert, float(x), t)
        return (best[1], best[2]) if best else None

    def _schlucht_zuerst(self, img) -> bool:
        """(„nicht in einer Schlucht stehen“; 18:34: am Kraterrand festgesessen, 184 LP, im nächsten
        Umlauf tot): die Platzsuche kommt erst nach der Planung, dann fehlt die Zeit. Deshalb gleich zu Zugbeginn heraus."""
        x0 = getattr(self, "_ich_zuletzt", None)
        if x0 is None or x0[0] != self.spiel_seit or self._eile or not self.e("spiel.bewegen", True) \
                or self._zur_mitte() or self._kein_fahren():
            return False
        t = self._zug_timer0
        if t is None or t < 24:
            return False
        hud = int(sicht.BASIS_H * 1205 / 1360)
        bd = sicht.boden(img, hud)
        if physik.mulde(np.where(np.isnan(bd), float(hud), bd), x0[1]) < 40:
            return False
        tk = self.tank_stand(img)
        if tk is not None and tk < 0.3:
            return False
        lage = sicht.auswerten(img, self.e("spiel.name", ""))
        if lage.ich is None:
            return False
        b = np.asarray(physik.Feld.aus_lage(lage).boden, np.float64)
        tief = physik.mulde(b, lage.ich.x)
        if tief < 40:
            return False
        z = self.freier_platz(b, float(lage.ich.x), lage.gegner, float(lage.breite or 1875))
        if z is None:
            self.log("info", "fahren", f"Stehe {tief:.0f} px tief in einer Schlucht, aber kein freierer Platz erreichbar")
            return False
        self.log("info", "fahren", f"Raus aus der Schlucht: x={lage.ich.x:.0f} ({tief:.0f} px tief) -> x={z[0]:.0f} ({z[1]:.0f} px)")
        self.fahren(z[0], lage, max_s=float(np.clip(abs(z[0] - lage.ich.x) / 80.0 + 0.8, 1.5, 4.0)))
        self.st.letzter_winkel = None
        return True

    def zahnraeder_sammeln(self, img) -> None:
        """herumliegende Zahnräder (goldener Kranz, grüne Mitte) mit der Maus überfahren = einsammeln.
        Nur Mausbewegung, kein Klick. Danach Maus zurück in die Ecke (Info-Kästen über Panzern stören sonst)."""
        if img is None or not self.e("spiel.zahnraeder", True):
            return
        try:
            pos = sicht.zahnraeder(img)
        except Exception as ex:
            self.log("debug", "zahnrad", f"Erkennung: {ex}")
            return
        if not pos:
            return
        h, w = img.shape[:2]
        for _r84 in range(2):
            for (zx, zy) in pos:
                for dx, dy in ((0, 0), (-9, -7), (9, -7), (9, 8), (-9, 8), (-18, 0), (0, -16), (18, 0), (0, 14), (0, 0)):
                    self.f._maus(int(np.clip(zx + dx, 0, w - 1)), int(np.clip(zy + dy, 0, h - 1)))
                    time.sleep(0.02)
            if _r84 == 0:
                try:
                    _img84 = self.f.bild()
                    _rest84 = sicht.zahnraeder(_img84) if _img84 is not None else []
                except Exception:
                    _rest84 = []
                if not _rest84:
                    break
                pos = _rest84
        self.f._maus(25, 170)
        self.metr["zahnrad_griffe"] = self.metr.get("zahnrad_griffe", 0) + len(pos)
        jetzt = time.time()
        if jetzt - getattr(self, "_zr_log_t", 0) > 20:
            self._zr_log_t = jetzt
            self.log("info", "zahnrad", f"{len(pos)} Zahnrad/Zahnräder mit der Maus überfahren: {pos[:4]}")

    def tod_waechter(self, img, zeilen) -> None:
        """jedes Mal „gg“ schreiben, wenn jemand stirbt. Lebende Panzer tragen ihren Namen über sich,
        Wracks nicht. Ein Name, der lange sicher zu sehen war und dann ≥ 10 s fehlt (während andere Namen weiter
        lesbar sind), gilt als gestorben -> ein „gg“ in die Warteschlange (gesendet nur außerhalb des eigenen Zugs)."""
        if not self.e("spiel.gg", True) or img is None:
            return
        import difflib
        h, w = img.shape[:2]
        hud = int(h * 1205 / 1360)
        jetzt = time.time()
        namen = getattr(self, "namen", None)
        if namen is None:
            namen = self.namen = {}
        ln = getattr(self, "lobby_namen", None) or {}
        if len(ln) < 2:
            return
        if not namen:
            for n_ in ln:
                namen[n_] = {"n": 0, "zuletzt": 0.0, "fehlt": 0, "gezaehlt": False}
        texte = []
        for z in zeilen or []:
            t = z.text.strip()
            if not (140 * h / 1360 < z.y < hud - 15) or len(t) < 3:
                continue
            texte.append((ocr.normal(t) or t.lower(), z))

        def passt(t_, n_):
            sm = difflib.SequenceMatcher(None, t_, n_)
            lang = sm.find_longest_match(0, len(t_), 0, len(n_)).size
            return lang >= min(5, len(n_)) or (len(t_) >= 4 and sm.ratio() >= 0.7)
        gesehen = set()
        for t, zz in texte:
            for n_ in namen:
                if n_ not in gesehen and passt(t, n_):
                    d = namen[n_]
                    d["pos"] = (zz.x + zz.b / 2, zz.y + zz.h / 2)
                    d["n"] += 1
                    d["zuletzt"] = jetzt
                    d["fehlt"] = 0
                    d["tot_n"] = 0
                    gesehen.add(n_)
        for t, zz in texte:
            if "verlass" in t or " left" in f" {t}" or "disconnect" in t:
                for n_, d in namen.items():
                    if not d["gezaehlt"] and passt(t, n_):
                        d["gezaehlt"] = True
                        self.log("info", "gg", f"„{ln.get(n_, n_)}“ hat das Spiel verlassen – kein gg")
        andere_frisch = sum(1 for d in namen.values() if jetzt - d["zuletzt"] < 5)
        if not gesehen or andere_frisch < 3:
            return
        for n_, d in namen.items():
            if n_ in gesehen or d["gezaehlt"] or d["n"] < 5:
                continue
            d["fehlt"] += 1
            if d["fehlt"] >= 8 and jetzt - d["zuletzt"] > 25 and jetzt - (self.spiel_seit or jetzt) > 60:
                if d.get("pos") is not None:
                    px, py = d["pos"]
                    x0, x1 = int(max(0, px - 55)), int(min(w, px + 55))
                    y0, y1 = int(max(0, py + 5)), int(min(hud, py + 55))
                    r_ = img[y0:y1, x0:x1].astype(int)
                    if r_.size and int(((r_[..., 1] > 170) & (r_[..., 0] < 140) & (r_[..., 2] < 150)).sum()) >= 40:
                        if not d.get("balken_log"):
                            self.log("info", "gg", f"„{ln.get(n_, n_)}“: Schild weg, aber Lebensbalken noch da – kein gg")
                            d["balken_log"] = True
                        d["fehlt"] = 0
                        d["tot_n"] = 0
                        continue
                    try:
                        _lg = sicht.auswerten(img, self.e("spiel.name", ""), mit_feld=True)
                        _pz = [(int(g.x), int(g.y)) for g in _lg.gegner]
                        _lebend = sum(1 for d2 in namen.values() if not d2["gezaehlt"])
                        if len(_pz) >= _lebend:
                            if not d.get("zahl_log"):
                                self.log("info", "gg", f"„{ln.get(n_, n_)}“: Schild weg, aber {len(_pz)} Gegnerpanzer für "
                                                       f"{_lebend} lebende Namen sichtbar – kein gg")
                                d["zahl_log"] = True
                            d["fehlt"] = 0
                            d["tot_n"] = 0
                            continue
                        d["gg_info"] = f"Schild zuletzt bei {int(px)},{int(py)}, Panzer {_pz}"
                        if any(abs(g.x - px) < 160 and -40 < g.y - py < 160 for g in _lg.gegner):
                            if not d.get("panzer_log"):
                                self.log("info", "gg", f"„{ln.get(n_, n_)}“: Schild weg, aber Panzer steht noch da – kein gg")
                                d["panzer_log"] = True
                            d["fehlt"] = 0
                            d["tot_n"] = 0
                            continue
                    except Exception:
                        pass
                if time.time() - getattr(self, "tab_t", 0) < 30 and getattr(self, "tab", None):
                    d["tot_n"] = 0
                    continue
                d["tot_n"] = d.get("tot_n", 0) + 1
                if d["tot_n"] < 3:
                    continue
                d["gezaehlt"] = True
                self.gg_offen = min(2, getattr(self, "gg_offen", 0) + 1)
                self.log("info", "gg", f"„{ln.get(n_, n_)}“ seit {jetzt - d['zuletzt']:.0f} s nicht mehr zu sehen – gestorben, "
                                       f"schreibe gg ({d.get('gg_info', 'ohne Panzerprüfung')})")

    @staticmethod
    def _name_passt(t_, n_) -> bool:
        import difflib
        if not t_ or not n_:
            return False
        sm = difflib.SequenceMatcher(None, t_, n_)
        lang = sm.find_longest_match(0, len(t_), 0, len(n_)).size
        return lang >= min(5, len(n_)) or (len(t_) >= 4 and sm.ratio() >= 0.7) or \
            (len(t_) >= 3 and t_ in n_)

    def tab_lesen(self) -> None:
        """Tab halten -> Spielertabelle (Name, LP, Panzerung, tot). Ergebnis in self.tab {norm: {...}}."""
        from sslbot.fenster import user32, VK
        if not self.f._sicher_vorne():
            self.tab_t = time.time()
            return
        vk = VK["tab"]
        sc = user32.MapVirtualKeyW(vk, 0)
        user32.keybd_event(vk, sc, 0, 0)
        try:
            time.sleep(0.45)
            img = self.f.bild()
        finally:
            user32.keybd_event(vk, sc, 2, 0)
            self.f._eigene_eingabe()
            self.f.zurueckgeben()
        self.tab_t = time.time()
        if img is None:
            return
        h, w = img.shape[:2]
        fx, fy = w / 1875, h / 1360
        kopf = ocr.lesen(img, (int(190 * fx), int(320 * fy), int(500 * fx), int(60 * fy)))
        if not any("TANK" in q.text.upper() for q in kopf):
            return
        namen = [q for q in ocr.lesen(img, (int(470 * fx), int(370 * fy), int(740 * fx), int(500 * fy)))
                 if len(q.text.strip()) >= 2]
        tab = {}
        import re as _re
        for r in range(8):
            yc = 398 + 60 * r
            y0, y1 = int((yc - 22) * fy), int((yc + 22) * fy)
            ic = img[y0:y1, int(300 * fx):int(385 * fx)].astype(int)
            R, G, Bl = ic[..., 0], ic[..., 1], ic[..., 2]
            rot = int(((R > 150) & (R - G > 80) & (R - Bl > 80)).sum())
            gruen = int(((G > 150) & (G - R > 60)).sum())
            grau = int(((abs(R - G) < 15) & (abs(G - Bl) < 15) & (R > 90) & (R < 200)).sum())
            if max(rot, gruen, grau) < 150:
                break
            if gruen > rot and gruen > grau:
                continue
            nm = " ".join(q.text.strip() for q in namen if y0 - 8 < q.y + q.h / 2 < y1 + 8).strip()
            if not nm:
                continue

            def zelle(xa, xb):
                for sk in (2.0, 3.0):
                    t = " ".join(q.text for q in ocr.lesen(img, (int(xa * fx), y0, int((xb - xa) * fx), y1 - y0), skala=sk))
                    m = _re.search(r"\d+", t.replace("O", "0").replace("o", "0"))
                    if m:
                        return int(m.group())
                return None
            tot = grau > rot
            lp = 0 if tot else zelle(1220, 1335)
            pz = 0 if tot else zelle(1335, 1450)
            if lp is not None and lp > 400:
                lp = None
            tab[ocr.normal(nm) or nm.lower()] = {"name": nm, "lp": lp, "pz": pz, "tot": tot or lp == 0}
        if not tab:
            return
        _alt_tab = getattr(self, "tab", None) or {}
        _alt_t = getattr(self, "_tab_vorher_t", 0.0)
        self._tab_vorher_t = time.time()
        self.tab = tab
        if getattr(self, "_tab_runde", None) != self.spiel_seit:
            self._tab_runde = self.spiel_seit
            self.tab_lebend, self.tab_gg = set(), set()
        neu_tot = []
        for n_, d in tab.items():
            if not d["tot"]:
                self.tab_lebend.add(n_)
            elif n_ in self.tab_lebend and n_ not in self.tab_gg:
                import difflib as _dl
                _k = "".join(c for c in str(n_).lower() if c.isalnum())
                def _gk(g):
                    return "".join(c for c in str(g).lower() if c.isalnum())
                _dup = next((g for g in self.tab_gg if _dl.SequenceMatcher(None, _k, _gk(g)).ratio() >= 0.75
                             or (len(_k) <= 5 and len(_gk(g)) <= 5 and _k[:2] == _gk(g)[:2]
                                 and abs(len(_k) - len(_gk(g))) <= 1)), None)
                self.tab_gg.add(n_)
                if _dup is not None:
                    self.log("info", "gg", f"„{d['name']}“ laut Tab tot – gleicher Spieler wie „{_dup}“ (schon gg), kein zweites gg")
                    continue
                _a = _alt_tab.get(n_)
                _hp = ((_a.get("lp") or 0) + (_a.get("pz") or 0)) if _a and not _a.get("tot") else 0
                if _hp > 250 and time.time() - _alt_t < 60:
                    self.log("info", "gg", f"„{d['name']}“ laut Tab grau, hatte aber eben noch {_hp} Leben – "
                                           "vermutlich verlassen, kein gg")
                    continue
                neu_tot.append(d["name"])
        _txt = ", ".join(f"{d['name']} {'tot' if d['tot'] else (d['lp'] if d['lp'] is not None else '?')}"
                         + (f"+{d['pz']}" if d['pz'] else "") for d in tab.values())
        if _txt != getattr(self, "_tab_txt", None):
            self._tab_txt = _txt
            self.log("info", "tab", f"Leben (Tab): {_txt}")
        for nm in neu_tot:
            self.gg_offen = min(2, getattr(self, "gg_offen", 0) + 1)
            n2 = ocr.normal(nm) or nm.lower()
            for k_, d2 in (getattr(self, "namen", None) or {}).items():
                if self._name_passt(n2, k_):
                    d2["gezaehlt"] = True
            self.log("info", "gg", f"„{nm}“ laut Tab tot (0 LP, grauer Panzer) – schreibe gg")

    def _hp_liste(self, lage):
        """Leben (LP + Panzerung) je Feldgegner aus der Tab-Tabelle, None wenn unbekannt/zu alt."""
        tab = getattr(self, "tab", None)
        if not tab or time.time() - getattr(self, "tab_t", 0) > 90:
            return None
        import difflib
        lebend = {n_: d for n_, d in tab.items() if not d["tot"] and d["lp"] is not None}
        gns = [ocr.normal(getattr(g, "name", "") or "") or "" for g in lage.gegner]
        zu = [None] * len(gns)
        frei = set(lebend)
        for i, gn in enumerate(gns):
            for n_ in lebend:
                if n_ in frei and self._name_passt(gn, n_):
                    zu[i] = n_
                    frei.discard(n_)
                    break
        for i, gn in enumerate(gns):
            if zu[i] is not None or not gn or not frei:
                continue
            bew = sorted(((difflib.SequenceMatcher(None, gn, n_).ratio() + (0.5 if len(gn) >= 2 and n_.startswith(gn) else 0), n_)
                          for n_ in frei), reverse=True)
            if bew[0][0] >= 0.4 and (len(bew) == 1 or bew[0][0] - bew[1][0] >= 0.1):
                zu[i] = bew[0][1]
                frei.discard(bew[0][1])
        hp = [(lebend[z]["lp"] + (lebend[z]["pz"] or 0)) if z else None for z in zu]
        return hp

    def ziel_bonus_setzen(self, feld, lage, w=None) -> None:
        """p170/p171: Zuschlag je Zielpanzer – mehr Leben (Tab) und je Waffe die Wiki-Schadensart
        (Entfernungsschaden: ferne Gegner mehr; Nahkampf: nahe Gegner mehr)."""
        feld.ziel_bonus = []
        if len(lage.gegner) < 2:
            return
        bon = [0.0] * len(lage.gegner)
        teile = []
        try:
            hp = self._hp_liste(lage)
        except Exception:
            hp = None
        bek = [x for x in (hp or []) if x is not None]
        if len(bek) >= 2 and max(bek) > 0:
            mx = max(bek)
            _wi0 = waffen.wiki_info(w) if w is not None else None
            _pot0 = float(_wi0[0] or 0) if _wi0 and _wi0[2] not in ("heilt", "selbst", "global") else 0.0
            try:
                _t8 = schaden.tabelle().get(w.id) if w is not None and _pot0 > 0 else None
                if _t8 and _t8[0] >= 3 and _t8[1] > 0:
                    _pot0 = float(_t8[1])
            except Exception:
                pass
            if _pot0 > 0:
                _ws = [6.5 + 0.075 * min(_pot0, x if x is not None else _pot0)
                       + (5.0 if x is not None and _pot0 >= 1.1 * x else 0.0) for x in hp]
                _m0 = min(_ws)
                for i, v in enumerate(_ws):
                    bon[i] += 8.0 * (v - _m0) + 10.0
                _kill = [getattr(g, "name", "?") or "?" for g, x in zip(lage.gegner, hp) if x is not None and _pot0 >= 1.1 * x]
                if _kill:
                    teile.append(f"Kill möglich (+5 XP, {w.de} ~{_pot0:.0f} Schaden): " + ", ".join(_kill))
            else:
                for i, x in enumerate(hp):
                    bon[i] += 60.0 * (x / mx) if x is not None else 30.0
            teile.append("Leben " + ", ".join(f"{getattr(g, 'name', '?') or '?'} {x if x is not None else '?'}"
                                              for g, x in zip(lage.gegner, hp)))
        wi = waffen.wiki_info(w) if w is not None else None
        ich = getattr(lage, "ich", None)
        if wi and w is not None and w.familie in ("chicken", "needle", "sync", "multiball"):
            wi = (wi[0], wi[1], "fern")
        if wi and ich is not None and wi[2] in ("fern", "nah"):
            for i, g in enumerate(lage.gegner):
                d = abs(g.x - ich.x)
                bon[i] += 40.0 * min(1.0, d / 1200.0) if wi[2] == "fern" else 30.0 * max(0.0, 1.0 - d / 600.0)
            teile.append(("Entfernungsschaden – ferne Gegner bevorzugt" if wi[2] == "fern"
                          else "Nahkampf – nahe Gegner bevorzugt") + f" ({w.de})")
        if w is not None and w.familie in schaden.HIMMEL and len(getattr(feld, "ziele", []) or []) == len(bon):
            _fr8 = [schaden.himmel_frei(feld, gx, gy) for gx, gy in feld.ziele]
            if any(v < 0.5 for v in _fr8) and any(v >= 0.5 for v in _fr8):
                for i, v in enumerate(_fr8):
                    bon[i] += 80.0 * v
                teile.append("von oben frei " + ", ".join(f"{v:.0%}" for v in _fr8))
        if any(b > 0 for b in bon):
            feld.ziel_bonus = bon
            if time.time() - getattr(self, "_zb_log_t", 0) > 20:
                self._zb_log_t = time.time()
                self.log("info", "ziel", "Zielwahl: " + "; ".join(teile)
                         + " -> Zuschlag " + ", ".join(f"{b:.0f}" for b in bon))

    def chat_offen(self, img=None) -> bool:
        """Chat-Eingabe offen = Hinweis „Drücke Enter, um den Chat zu schließen“ irgendwo im Bild."""
        img = self.f.bild() if img is None else img
        if img is None:
            return False
        for q in ocr.lesen(img):
            t = q.text.upper()
            if "SCHLIE" in t and "CHAT" in t:
                return True
        return False

    def chat_zu(self) -> None:
        for _ in range(2):
            if not self.chat_offen():
                return
            self.log("info", "gg", "Chat-Eingabe noch offen – schließe sie mit Enter")
            self.f.taste("enter")
            time.sleep(0.4)

    def glhf_senden(self) -> None:
        """Wasserzeichen: einmal je Runde nach dem Start „gl hf Sunerhegy“ in den Chat schreiben (nie im eigenen Zug)."""
        if getattr(self, "_glhf_offen", 0) <= 0 or self.im_zug:
            return
        if time.time() - (getattr(self, "spiel_seit", None) or 0) < 3.0 or time.time() - getattr(self, "_gg_t", 0) < 2.0:
            return
        self._glhf_offen -= 1
        self._gg_t = time.time()
        try:
            self.f.taste("enter")
            time.sleep(0.3)
            self.f.text(WASSERZEICHEN_CHAT)
            time.sleep(0.15)
            self.f.taste("enter")
            time.sleep(0.3)
            self.chat_zu()
            self._glhf_offen = 0
            self.log("info", "chat", f"„{WASSERZEICHEN_CHAT}“ in den Chat geschrieben")
        except Exception as ex:
            self.log("warn", "chat", f"Gruß in den Chat fehlgeschlagen: {ex}")

    def gg_senden(self) -> None:
        """Chat: Enter öffnet („ZUM CHATTEN ENTER DRÜCKEN“), „gg“ tippen, Enter schickt ab."""
        if getattr(self, "gg_offen", 0) <= 0 or self.im_zug:
            return
        if time.time() - getattr(self, "_gg_t", 0) < 2.0:
            return
        self.gg_offen -= 1
        self._gg_t = time.time()
        try:
            self.f.taste("enter")
            time.sleep(0.3)
            self.f.text("gg")
            time.sleep(0.15)
            self.f.taste("enter")
            time.sleep(0.3)
            self.chat_zu()
            self.metr["gg"] = self.metr.get("gg", 0) + 1
            self.log("info", "gg", "„gg“ in den Chat geschrieben")
        except Exception as ex:
            self.log("warn", "gg", f"gg senden fehlgeschlagen: {ex}")

    def waffe_waehlen(self) -> None:
        """WAFFEN-Knopf öffnet die Liste aller verfügbaren Waffen; Klick auf einen Eintrag wählt ihn und schließt
        die Liste (15.11. im Schießstand geprüft). Bei mehreren Waffen die mit dem besten Erfahrungswert nehmen."""
        if not self.e("spiel.waffe_waehlen", True):
            return
        _t79 = getattr(self, "_zug_timer0", None)
        if _t79 is not None and 0 < _t79 <= 12 and self.im_zug:
            self.log("info", "waffe", f"Nur noch {_t79} s – keine Waffenwahl, schieße die eingestellte Waffe")
            return
        abst, n_g = None, 1
        _lg = None
        try:
            _lg = sicht.auswerten(self.f.bild(), self.e("spiel.name", ""), mit_feld=True)
            self._wrack_ziele_weg(_lg)
            self._phantom_weg(_lg)
            if _lg.ich is not None and _lg.gegner:
                abst = min(abs(g.x - _lg.ich.x) for g in _lg.gegner)
                n_g = len(_lg.gegner)
        except Exception:
            pass
        try:
            def _wl_offen81(img_, z_):
                return bool([l for l in z_ if ("WAFFE" in l.text.upper() or "FFEN" in l.text.upper()) and l.y < 1150]) or \
                    any(any(m in q.text.upper() for m in ("LEVEL", "EVEL ", "SCHADEN", "NIEDERLAGE", "SIEG", "MVP",
                                                          "BEREIT")) for q in z_) or \
                    bool([q for q in ocr.lesen(img_, (150, 1130, 850, 65))
                          if len(q.text.strip()) >= 3 and waffen.finden(q.text) is not None])
            _t81 = time.time()
            self.f.klick(805, 1245)
            _offen81 = False
            for _w81 in range(4):
                time.sleep(0.6 if _w81 == 0 else 0.35)
                img = self.f.bild()
                z = ocr.lesen(img, (0, 250, 1875, 950))
                if _wl_offen81(img, z):
                    _offen81 = True
                    break
                if time.time() - _t81 > 1.8:
                    break
            if _offen81 and _w81 > 0:
                self.log("info", "waffe", f"Waffenliste erst nach {time.time() - _t81:.1f} s offen – nicht nachgeklickt")
            if not _offen81:
                self.log("info", "waffe", f"Waffenliste nach {time.time() - _t81:.1f} s nicht aufgegangen – klicke WAFFEN erneut")
                self.f.klick(805, 1245)
                for _w81 in range(3):
                    time.sleep(0.7 if _w81 == 0 else 0.4)
                    img = self.f.bild()
                    z = ocr.lesen(img, (0, 250, 1875, 950))
                    if _wl_offen81(img, z):
                        break
            kopf = [l for l in z if ("WAFFE" in l.text.upper() or "FFEN" in l.text.upper()) and l.y < 1150]
            streifen = ocr.lesen(img, (150, 1130, 850, 65))
            z = z + [q for q in streifen if not any(abs(q.y - p.y) < 12 and abs(q.x - p.x) < 40 for p in z)]
            _merk = ("LEVEL", "EVEL ", "SCHADEN", "NIEDERLAGE", "SIEG", "MVP", "BEREIT")
            if any(any(m in q.text.upper() for m in _merk) for q in z):
                self.log("debug", "waffe", "Waffenwahl übersprungen (Ergebnis-/Lobbybild)")
                self._ergebnisbild = True
                return
            karten_ok = [q for q in streifen if len(q.text.strip()) >= 3 and waffen.finden(q.text) is not None]
            if not kopf and karten_ok:
                kopf = karten_ok
                ky_fest = 1080
            else:
                ky_fest = None
            if not kopf:
                self.log("debug", "waffe", "Waffenliste nicht offen (kein Kopf erkannt)")
                try:
                    self.link.save_screenshot(self._png(img), "waffenliste_zu")
                except Exception:
                    pass
                return
            ky = ky_fest if ky_fest is not None else min(l.y for l in kopf)
            eintr = []
            for l in z:
                if l.y > ky + 40 and l.y < 1195 and len(l.text.strip()) >= 3:
                    w = waffen.finden(l.text)
                    if w is not None:
                        eintr.append((waffen.wert(w, abst, n_g) + 0.01 * w.stufe, l, w))
            _ids = set()
            eintr = [e for e in eintr if not (e[2].id in _ids or _ids.add(e[2].id))]
            if not eintr:
                self.f.klick(805, 1245)
                time.sleep(0.4)
                return
            if len(eintr) == 1:
                roh_ = [q.text.strip() for q in z if q.y > ky + 40 and q.y < 1195 and len(q.text.strip()) >= 3]
                self.log("info", "waffe", f"Nur 1 Waffe erkannt ({eintr[0][2].de}); gelesen: {roh_[:8]}")
                try:
                    self.link.save_screenshot(self._png(img), "waffenliste_1")
                except Exception:
                    pass
            feld_info = ""
            _t74 = getattr(self, "_zug_timer0", None)
            if len(eintr) > 1 and _lg is not None and _lg.ich is not None and self.e("spiel.waffe_nach_feld", True)                     and not (_t74 is not None and 0 < _t74 <= 22) and not getattr(self, "_eile", False):
                try:
                    feld_info = self._waffen_nach_feld(eintr, _lg, abst, n_g)
                except Exception as ex:
                    self.log("debug", "waffe", f"Feld-Schätzung fehlgeschlagen: {ex}")
            wt, l, w = max(eintr, key=lambda t: t[0])
            self.f.klick(l.x + l.b // 2, l.y + l.h // 2)
            self._zug_waffe = (w.de, time.time())
            time.sleep(0.9)
            for _ in range(2):
                z2 = ocr.lesen(self.f.bild(), (0, 250, 1875, 950))
                if not [q for q in z2 if ("WAFFE" in q.text.upper() or "FFEN" in q.text.upper()) and q.y < 1150]:
                    break
                self.log("info", "waffe", "Waffenliste noch offen – schließe sie")
                self.f.klick(805, 1245)
                time.sleep(0.7)
            if len(eintr) > 1:
                _d = ', '.join(f"{e[2].de} {waffen.p_treffer(e[2]):.2f}x{waffen.potenzial(e[2], abst, n_g):.0f}={e[0]:.0f}"
                               for e in sorted(eintr, key=lambda t: -t[0])[:8])
                self.log("info", "waffe", f"{len(eintr)} Waffen zur Wahl, erwarteter Schaden (Treffer x Schaden, "
                         f"Abstand {('%.0f px' % abst) if abst is not None else '?'}, {n_g} Gegner): {_d} -> {w.de}")
                if feld_info:
                    self.log("info", "waffe", f"Waffe gewählt nach Spielfeld: {feld_info} -> {w.de}")
            self.f._maus(25, 170)
        except Exception as ex:
            self.log("warn", "waffe", f"Waffenwahl fehlgeschlagen: {ex}")

    def _waffe_wechseln(self, ziel) -> bool:
        """Waffenliste öffnen, gezielt die Waffe `ziel` anklicken, Liste sicher schließen."""
        try:
            self.f.klick(805, 1245)
            time.sleep(0.6)
            treffer = []
            for versuch in range(2):
                img = self.f.bild()
                z = ocr.lesen(img, (0, 250, 1875, 950))
                streifen = ocr.lesen(img, (150, 1130, 850, 65))
                z = z + [q for q in streifen if not any(abs(q.y - p.y) < 12 and abs(q.x - p.x) < 40 for p in z)]
                for l in z:
                    if l.y < 1195 and len(l.text.strip()) >= 3:
                        w_ = waffen.finden(l.text)
                        if w_ is not None and w_.id == ziel.id:
                            treffer.append(l)
                if treffer:
                    break
                if versuch == 0:
                    if not [l for l in z if ("WAFFE" in l.text.upper() or "FFEN" in l.text.upper()) and l.y < 1150] \
                            and not [q for q in streifen if len(q.text.strip()) >= 3 and waffen.finden(q.text) is not None]:
                        self.f.klick(805, 1245)
                    time.sleep(0.7)
            if not treffer:
                self.f.klick(805, 1245)
                time.sleep(0.6)
                return False
            l = max(treffer, key=lambda q: q.y)
            self.f.klick(l.x + l.b // 2, l.y + l.h // 2)
            self._zug_waffe = (ziel.de, time.time())
            time.sleep(0.9)
            for _ in range(2):
                z2 = ocr.lesen(self.f.bild(), (0, 250, 1875, 950))
                if not [q for q in z2 if ("WAFFE" in q.text.upper() or "FFEN" in q.text.upper()) and q.y < 1150]:
                    break
                self.f.klick(805, 1245)
                time.sleep(0.7)
            self.f._maus(25, 170)
            return True
        except Exception as ex:
            self.log("warn", "waffe", f"Waffenliste: {ex}")
            return False

    def _waffen_nach_feld(self, eintr, lg, abst, n_g) -> str:
        """eintr (Wert, Zeile, Waffe) in place mit spielfeldbezogenem Schaden überschreiben (Top 3)."""
        feld = physik.Feld.aus_lage(lg)
        feld.kiste_wert = self.kiste_wert()
        k = self.k.skaliert(lg.breite, lg.hoehe)
        _reihe47 = sorted(range(len(eintr)), key=lambda i: -eintr[i][0])
        top = _reihe47[:3]
        t0 = time.time()
        teile = []
        _treffer47 = False
        for i in _reihe47[:6]:
            if i not in top:
                if _treffer47 or time.time() - t0 > 4.5:
                    break
                top.append(i)
                teile.append(f"(+{eintr[i][2].de} nachgerechnet, p347)")
            wt, l, w = eintr[i]
            if time.time() - t0 > 7.0:
                break
            pot = waffen.potenzial(w, abst, n_g)
            if pot <= 0:
                eintr[i] = (0.0, l, w)
                teile.append(f"{w.de} 0 (kein Angriff)")
                continue
            pl = self.plan_fuer(feld, k, lg, w, schnell=True)
            if pl is not None and pl.bewertung >= 10 and pl.robust // 100 >= 1:
                _treffer47 = True
            try:
                if not hasattr(self, "_wahl_plaene"):
                    self._wahl_plaene = {}
                self._wahl_plaene[w.id] = (pl, time.time(), lg.ich.x if lg.ich is not None else None)
                if not hasattr(self, "_wahl_waffen"):
                    self._wahl_waffen = {}
                self._wahl_waffen[w.id] = w
            except Exception:
                pass
            if pl is None or pl.bewertung < 10:
                p_plan = 0.05
                fak = 0.3
            else:
                halt = pl.robust // 100
                p_plan = ((0.15, 0.15, 0.45, 0.70, 0.75) if physik.PFLICHT_BANDE else
                          (0.45, 0.50, 0.62, 0.65, 0.72))[max(0, min(4, halt))]
                if halt >= 3:
                    p_plan = (0.73 if halt == 3 else 0.82) if pl.robust % 100 >= 15 else (0.64 if halt == 3 else 0.58)
                fak = max(0.5, min(2.0, pl.bewertung / 100.0))
                try:
                    _nz = schaden.nutzen(feld, w, pl, self._hp_liste(lg))
                    if _nz is not None:
                        _pn = 5.0 * (6.5 + 0.075 * _nz["schaden"] + 5.0 * _nz["kills"])
                        if _nz["schaden"] < 4:
                            _pn = 5.0
                        teile.append(f"{w.de}: Schaden {'/'.join(str(x) for x in _nz['gegner'])}"
                                     + (f", ich {_nz['ich']}" if _nz["ich"] else "")
                                     + (f", {_nz['kills']} Kill" if _nz["kills"] else "") + "")
                        pot = 0.3 * pot + 0.7 * _pn
                except Exception as ex:
                    self.log("debug", "waffe", f"Schaden: {ex}")
            _a = 0.4
            _e = waffen.lern_daten().get(w.id) or {}
            if w.klasse in ("wesen", "graber", "gelaende", "spezial") or w.familie in ("superball", "ping", "waterballoons", "crazyball", "asteroid") or w.id in ("star1", "pinpoint1", "pinpoint2") or (w.familie == "bounce" and w.stufe >= 1):
                _a = 0.4 + 0.4 * min(1.0, _e.get("schuesse", 0) / 10)
            else:
                _a = 0.4 + 0.3 * min(1.0, _e.get("schuesse", 0) / 12)
            p = (1 - _a) * p_plan + _a * waffen.p_treffer(w)
            if physik.PFLICHT_BANDE and (pl is None or pl.bewertung < 10 or pl.robust // 100 <= 2):
                p = min(p, p_plan + 0.15)
            _bq = waffen.bande_quote(w.id) if physik.PFLICHT_BANDE else None
            if _bq:
                _bn = min(10, _bq[0])
                p = (8.0 * p + _bn * _bq[1] / max(1, _bq[0])) / (8.0 + _bn)
            neu = pot * p * fak + 0.01 * w.stufe
            _top = w.familie == "nuke" or (pot >= 82 and w.klasse not in ("spezial", "wesen"))
            _mehr = bool(pl is not None and "weitere Gegner" in (pl.extras or ""))
            if _top and len(top) > 1 and not _mehr and (pl is None or pl.bewertung < 10 or pl.robust // 100 < 3):
                neu *= 0.12 if (pl is None or pl.robust // 100 <= 1) else 0.35
                teile.append(f"{w.de} aufgehoben (Top-Waffe, Plan unsicher)")
            elif _top and _mehr:
                teile.append(f"{w.de}: {pl.extras.strip()}")
            if w.familie == "relocator":
                neu = 0.0005
                teile.append(f"{w.de} gesperrt (teleportiert, kein Schaden – 003729)")
                eintr[i] = (neu, l, w)
                continue
            if w.klasse == "wesen" and w.familie != "drone" and (pl is None or pl.bewertung < 10):
                neu = 0.001 * (1 + w.stufe)
                teile.append(f"{w.de} gesperrt (Wesen ohne Ziel – Selbsttreffer-Gefahr)")
                eintr[i] = (neu, l, w)
                continue
            eintr[i] = (neu, l, w)
            teile.append(f"{w.de} {pot:.0f}x{p:.2f}x{fak:.1f}={neu:.0f}"
                         + (f" (Plan {pl.winkel:.0f}°/{pl.staerke:.0f}, Härte {pl.robust // 100}/4)" if pl else " (kein Plan)"))
        best_r = max((eintr[i][0] for i in top), default=0.0)
        for j in range(len(eintr)):
            if j not in top:
                eintr[j] = (min(eintr[j][0] * 0.8, 0.9 * best_r), eintr[j][1], eintr[j][2])
        return "; ".join(teile) + f" ({time.time() - t0:.1f} s)"

    @staticmethod
    def guete(plan) -> float:
        """Wert + 30 je bestandenem Härtetest; ab 190 = Treffer, der auch bei kleinen Fehlern sitzt."""
        if plan is None:
            return -1.0
        return plan.bewertung + 30 * (plan.robust // 100) + 30 * (plan.robust % 100 >= 15)

    def ruhiges_bild(self, max_s: float = 4.5):
        """Zu Zugbeginn wandern die Banden noch an ihren neuen Platz. Erst planen, wenn zwei Bilder im Abstand
        von 0,4 s dieselben Banden zeigen (sonst zielt der Bot auf Banden, die es so nicht mehr gibt)."""
        t0 = time.time()
        time.sleep(0.7)
        img = self.f.bild()
        alt = sicht.banden_bild(img)
        while time.time() - t0 < max_s:
            time.sleep(0.4)
            neu_b = self.f.bild()
            if neu_b is None:
                break
            m = sicht.banden_bild(neu_b)
            anders = int((alt ^ m).sum())
            alle = int((alt | m).sum())
            img, alt = neu_b, m
            if alle == 0 or anders / alle < 0.2:
                break
        return img

    def _lebt_laut_tab(self, name: str) -> bool:
        """steht der Spieler laut letzter Tab-Tabelle (< 60 s alt) noch mit Leben drin?"""
        try:
            tab = getattr(self, "tab", None) or {}
            if not tab or time.time() - getattr(self, "_tab_vorher_t", 0.0) > 60:
                return False
            import difflib
            nn = ocr.normal(name or "")
            if len(nn) < 3:
                return False
            for k_, d_ in tab.items():
                if d_.get("tot"):
                    continue
                kk = ocr.normal(str(d_.get("name") or k_))
                if len(kk) >= 3 and (nn in kk or kk in nn or difflib.SequenceMatcher(None, nn, kk).ratio() >= 0.75):
                    return True
                if len(nn) >= 4 and len(kk) >= 4 and nn[:4] == kk[:4]:
                    return True
        except Exception:
            pass
        return False

    def wracks_eintragen(self, img, lage) -> None:
        """verschwundene Gegner hinterlassen ein festes Wrack -> Boden dort anheben (Rückroller 042648)."""
        if lage.boden is None or not lage.panzer:
            return
        merk = getattr(self, "_panzer_merk", None)
        if merk is None:
            merk = self._panzer_merk = {}
        jetzt = time.time()
        da = [p for p in lage.panzer if not p.eigen]
        for p in da:
            n = p.name.strip()
            if n and n != "?":
                for n2 in [k for k, v in merk.items() if k != n and abs(v[0] - p.x) < 40 and abs(v[1] - p.y) < 60]:
                    merk.pop(n2, None)
                merk[n] = [p.x, p.y, jetzt, False, 0]
        vorher = getattr(self, "_merk_zeit", 0.0)
        self._merk_zeit = jetzt
        geloggt = getattr(self, "_wrack_log", set())
        self._wrack_log = geloggt
        kisten = list(lage.kisten) + list(lage.drohnen) + list(getattr(lage, "boden_kisten", []) or [])
        for n, v in list(merk.items()):
            if jetzt - v[2] > 900:
                merk.pop(n, None)
                continue
            if v[2] == jetzt or any(p.name.strip()[:5] == n[:5] for p in da) or any(abs(p.x - v[0]) < 60 for p in lage.panzer):
                continue
            if not v[3] and v[4] == 0 and v[2] != vorher:
                merk.pop(n, None)
                continue
            if not v[3] and self._lebt_laut_tab(n):
                v[4] = max(v[4], 1)
                continue
            wr = sicht.wrack_an(img, v[0], v[1], lage.boden, lage.panzer)
            if wr is not None and any(abs(k[0] - (wr[0] + wr[1]) / 2) < 45 and abs(k[1] - wr[2]) < 60 for k in kisten):
                wr = None
            if wr is None:
                if not v[3]:
                    v[4] += 1
                    if v[4] >= 3:
                        merk.pop(n, None)
                continue
            x0, x1, top = wr
            alt = float(np.nanmin(lage.boden[x0:x1 + 1]))
            if not (5 < alt - top <= 50):
                continue
            v[3] = True
            lage.boden[x0:x1 + 1] = np.fmin(lage.boden[x0:x1 + 1], float(top + 3))
            if not hasattr(self, "_wrack_pos"):
                self._wrack_pos = {}
            self._wrack_pos[(int(x0) // 20, int(top) // 20)] = (int(x0), int(x1), float(top), jetzt, n)
            key = (n, int(v[0]) // 40)
            if key not in geloggt:
                geloggt.add(key)
                self.log("info", "zielen", f"Wrack von {n} bei x={x0}–{x1} als Hindernis ({alt - top:.0f} px hoch)")

    def _loch_merken(self, lage) -> None:
        """(03:19 Hüpfsturm 041936: Schwarzes Loch 75 px neben mir, im Planbild vom weißen Zielkegel verdeckt ->
        „Löcher 0“, Schuss sofort verschluckt, 0 XP): Löcher stehen innerhalb eines Zuges still – jedes in den letzten
        20 s gesehene Loch bleibt in der Lage, auch wenn ein Bild es gerade nicht zeigt."""
        try:
            jetzt = time.time()
            mem = [m for m in getattr(self, "_loch_mem", []) if jetzt - m[3] < 20.0]
            neu = [tuple(l) for l in (lage.loecher or [])]
            for l in neu:
                mem = [m for m in mem if float(np.hypot(m[0] - l[0], m[1] - l[1])) >= 40.0]
                mem.append((float(l[0]), float(l[1]), float(l[2]) if len(l) > 2 else 140.0, jetzt))
            self._loch_mem = mem
            dazu = [m for m in mem if all(float(np.hypot(m[0] - l[0], m[1] - l[1])) >= 40.0 for l in neu)]
            if dazu:
                lage.loecher = neu + [(m[0], m[1], m[2]) for m in dazu]
                _k = tuple(int(m[0]) // 40 for m in dazu)
                if getattr(self, "_loch_mem_log", None) != _k:
                    self._loch_mem_log = _k
                    self.log("info", "zielen", "Schwarzes Loch aus dem Gedächtnis ergänzt (im Bild verdeckt): "
                                               + ", ".join(f"x={m[0]:.0f} y={m[1]:.0f}" for m in dazu) + "")
        except Exception as ex:
            self.log("debug", "zielen", f"{ex}")

    def _phantom_weg(self, lage) -> None:
        """(01:17–01:27: 8 „Gegner“ bei 7 lebenden laut Tab, einer stand immer 3–11 px neben MIR – x=1582 bei mir
        1571, dann 1788/1650 – und „Besserer Platz … Abstand 3 px“ ließ mich hin und her fahren; Zielwahl las „? ?“):
        ein „Gegner“ < 30 px neben meinem Panzer ist mein eigenes Namensschild/Panzer, wenn sein Name unlesbar ist oder
        meinem ähnelt oder es sonst mehr Gegner gäbe, als laut Tab (< 60 s) leben."""
        try:
            if lage is None or lage.ich is None or not lage.panzer:
                return
            ix, iy = float(lage.ich.x), float(lage.ich.y)
            nah = [p for p in lage.panzer if not p.eigen and abs(float(p.x) - ix) < 30 and abs(float(p.y) - iy) < 45]
            if not nah:
                return
            _ich = ocr.normal(self.e("spiel.name", ""))
            n_g = sum(1 for p in lage.panzer if not p.eigen)
            n_leb = None
            tab = getattr(self, "tab", None) or {}
            if tab and time.time() - getattr(self, "_tab_vorher_t", 0.0) <= 60:
                n_leb = sum(1 for k_, d_ in tab.items() if not d_.get("tot")
                            and ocr.normal(str(d_.get("name") or k_))[:5] != _ich[:5])
            weg = []
            for p in sorted(nah, key=lambda p: abs(float(p.x) - ix)):
                nn = ocr.normal(getattr(p, "name", "") or "")
                eigen_name = len(nn) < 3 or (len(nn) >= 4 and nn[:4] == _ich[:4])
                zu_viele = n_leb is not None and n_g - len(weg) > n_leb
                if eigen_name or zu_viele:
                    weg.append(p)
            if not weg:
                return
            lage.panzer = [p for p in lage.panzer if p not in weg]
            _k = tuple(int(p.x) // 40 for p in weg)
            if getattr(self, "_phantom_log", None) != _k:
                self._phantom_log = _k
                self.log("info", "zielen", f"Scheingegner neben mir gestrichen: "
                                           f"{', '.join(f'{(p.name or chr(63)).strip()} x={p.x:.0f}' for p in weg)} (ich x={ix:.0f}; "
                                           f"{n_g} erkannt, Tab {n_leb if n_leb is not None else chr(63)} lebend)")
        except Exception as ex:
            self.log("debug", "zielen", f"{ex}")

    def _kisten_ziele_weg(self, img, lage) -> None:
        """(13.12. Horizont 004408: rote Waffenkiste in der Grube galt als Gegner, der Schuss ging dorthin, 0 XP; eine
        zweite lag neben mir): ein „Gegner“ genau auf einer Kiste (≤ 16 px) ist die Kiste – ein echter
        Panzer hätte sie eingesammelt. Auf 60 Bildern kein echter Gegner betroffen."""
        try:
            if img is None or lage is None or not lage.panzer or not any(not p.eigen for p in lage.panzer):
                return
            f = img.shape[1] / 1875.0
            ki = sicht.boden_kisten(img, lage.hud_y, ())
            weg = [p for p in lage.panzer if not p.eigen
                   and any(math.hypot(float(p.x) - q[0], float(p.y) - q[1]) <= 16.0 * f for q in ki)]
            if not weg:
                return
            lage.panzer = [p for p in lage.panzer if p not in weg]
            _k = tuple(int(p.x) // 40 for p in weg)
            if getattr(self, "_kisten_ziel_log", None) != _k:
                self._kisten_ziel_log = _k
                self.log("info", "zielen", "Kiste statt Gegner, kein Ziel: "
                                           + ", ".join(f"{(p.name or '?').strip()} x={p.x:.0f}" for p in weg) + "")
        except Exception as ex:
            self.log("debug", "zielen", f"{ex}")

    def _wrack_ziele_weg(self, lage) -> None:
        """(25.11. Flotte 124602): Namensschild des toten <Spieler> überlappte das des lebenden <Spieler> -> ein
        „Gegner“ stand genau auf dem Wrack (x 785–811), Schuss schlug wie geplant dort ein, 0 XP. Gegner auf einem
        bestätigten Wrack (letzte 15 min) sind keine Ziele."""
        try:
            wp = getattr(self, "_wrack_pos", None)
            if not wp or lage is None or not lage.panzer:
                return
            jetzt = time.time()
            for k_ in [k_ for k_, v_ in wp.items() if jetzt - v_[3] > 900]:
                wp.pop(k_, None)
            import difflib

            def _aehnl(a_, b_):
                a_, b_ = ocr.normal(a_ or ""), ocr.normal(b_ or "")
                return len(a_) >= 3 and len(b_) >= 3 and (a_ in b_ or b_ in a_ or
                                                         difflib.SequenceMatcher(None, a_, b_).ratio() >= 0.7)

            def _auf_wrack(p):
                for v_ in wp.values():
                    x0, x1, top = v_[0], v_[1], v_[2]
                    if not (x0 - 12 <= p.x <= x1 + 12 and abs(p.y - top) < 55):
                        continue
                    _wn = v_[4] if len(v_) > 4 else ""
                    if (self._lebt_laut_tab(p.name) and not _aehnl(p.name, _wn)
                            and not any(q is not p and not q.eigen and abs(q.x - p.x) > 60 and _aehnl(q.name, p.name)
                                        for q in lage.panzer)):
                        _k2 = ("lebt", p.name.strip()[:6], int(p.x) // 40)
                        _gl = getattr(self, "_wrack_ziel_log", set())
                        self._wrack_ziel_log = _gl
                        if _k2 not in _gl:
                            _gl.add(_k2)
                            self.log("info", "zielen", f"„{p.name.strip()}“ steht bei x={p.x:.0f} auf dem Wrack von "
                                                       f"„{_wn}“, lebt aber laut Tab – bleibt Ziel")
                        return False
                    return True
                return False
            weg = [p for p in lage.panzer if not p.eigen and _auf_wrack(p)]
            if not weg:
                return
            try:
                tab = getattr(self, "tab", None) or {}
                if tab and time.time() - getattr(self, "_tab_vorher_t", 0.0) <= 60:
                    _ich = ocr.normal(self.e("spiel.name", ""))
                    n_leb = sum(1 for k_, d_ in tab.items() if not d_.get("tot")
                                and ocr.normal(str(d_.get("name") or k_))[:5] != _ich[:5])
                    n_rest = sum(1 for p in lage.panzer if not p.eigen and p not in weg)
                    if n_leb > 0 and n_rest < n_leb:
                        _k3 = ("tabzahl", tuple(int(p.x) // 40 for p in weg))
                        _gl = getattr(self, "_wrack_ziel_log", set())
                        self._wrack_ziel_log = _gl
                        if _k3 not in _gl:
                            _gl.add(_k3)
                            self.log("info", "zielen", f"Wrack-Streichung verworfen: Tab zählt {n_leb} lebende Gegner, ohne "
                                                       f"{', '.join(p.name.strip() for p in weg)} blieben nur {n_rest}")
                        return
            except Exception:
                pass
            lage.panzer = [p for p in lage.panzer if p not in weg]
            for p in weg:
                _k = (p.name.strip()[:6], int(p.x) // 40)
                gel = getattr(self, "_wrack_ziel_log", set())
                self._wrack_ziel_log = gel
                if _k not in gel:
                    gel.add(_k)
                    self.log("info", "zielen", f"„{p.name.strip()}“ bei x={p.x:.0f} steht auf einem Wrack – kein Ziel")
        except Exception as ex:
            self.log("debug", "zielen", f"Wrack-Ziel-Prüfung Fehler: {ex}")

    def planen(self, img, schnell: bool = False):
        if getattr(self, "_wrack_runde", None) != self.spiel_seit:
            self._wrack_runde = self.spiel_seit
            self._wrack_pos, self._panzer_merk = {}, {}
            self._wrack_log, self._wrack_ziel_log = set(), set()
        lage = sicht.auswerten(img, self.e("spiel.name", ""))
        try:
            self.wracks_eintragen(img, lage)
        except Exception as ex:
            self.log("debug", "zielen", f"Wrack-Prüfung Fehler: {ex}")
        self._wrack_ziele_weg(lage)
        self._phantom_weg(lage)
        self._kisten_ziele_weg(img, lage)
        self._loch_merken(lage)
        try:
            self._banden_bewegung(lage)
        except Exception as ex:
            self.log("debug", "zielen", f"{ex}")
        if lage.ich is not None:
            self._ich_zuletzt = (self.spiel_seit, float(lage.ich.x))
        w = waffen.finden(lage.waffe) if lage.waffe else None
        _zw = getattr(self, "_zug_waffe", None)
        if w is None and _zw and time.time() - _zw[1] < 45:
            w2 = waffen.finden(_zw[0])
            if w2 is not None:
                if lage.waffe != _zw[0] and getattr(self, "_zw_log", None) != _zw[1]:
                    self._zw_log = _zw[1]
                    self.log("info", "waffe", f"Waffenname nicht gelesen ({lage.waffe!r}) – nehme die gewählte {_zw[0]}")
                lage.waffe = _zw[0]
                w = w2
        feld = physik.Feld.aus_lage(lage)
        feld.kiste_wert = self.kiste_wert()
        k = self.k.skaliert(lage.breite, lage.hoehe)
        plan = self.plan_fuer(feld, k, lage, w, schnell)
        return lage, feld, k, w, plan

    def _kontrolle_vor_feuern(self, img, lage, plan, w, winkel, staerke, frist):
        """(„lass dir mehr Zeit beim Schießen, arbeite auch mit den Pfeiltasten, so wie du aktuell
        schießt sieht es extrem unprofessionell aus, du hast immer mindestens 15 s – nutze sie, um den Schuss nochmal
        zu überprüfen und zu korrigieren“). Vorher: Klick, eine passende Lesung, sofort Feuer (~1 s nach dem Plan).
        Jetzt: 1) Anzeige mehrfach lesen, per Pfeiltasten nachstellen; 2) bis ~9 s vor der Frist warten (andere
        Schüsse sind dann meist gelandet, Gegner stehen); 3) frisches Bild, neu rechnen – hat sich etwas geändert
        (Gegner/ich bewegt, neues Schwarzes Loch, Banden anders) und gibt es einen Treffer-Plan, den übernehmen
        (kleine Änderung per Pfeiltasten); 4) Anzeige erneut prüfen. Rückgabe (img, lage, plan, winkel, staerke)."""
        ich = lage.ich
        if plan is None or ich is None or not bool(self.e("spiel.kontrolle", True)):
            return img, lage, plan, winkel, staerke
        ixy = (ich.x, ich.y)
        def _timer56():
            try:
                b_ = self.f.bild()
                hh, ww = b_.shape[:2]
                zz = [z for z in ocr.lesen(b_, (int(ww / 2 - 220 * ww / 1875), 0, int(440 * ww / 1875),
                                                int(160 * hh / 1360)))
                      if re.fullmatch(r"\d{1,3}", z.text.strip()) and z.h > int(28 * hh / 1360)]
                if not sicht.feuern_aktiv(b_):
                    return -1
                return int(zz[0].text.strip()) if zz else None
            except Exception:
                return None
        t56 = _timer56()
        if t56 is None:
            time.sleep(0.3)
            t56 = _timer56()
        if t56 is not None and t56 < 0:
            self.log("info", "zielen", "Kontrolle vor dem Feuern: FEUERN-Knopf schon aus – keine Kontrolle")
            return img, lage, plan, winkel, staerke
        if t56 is not None and 0 <= t56 <= 60:
            frist = min(frist, time.time() + t56 - 2.5)
        if t56 is None or time.time() > frist - 4.0:
            r1 = self.st.pruefen(self.st.bot_zu_spiel(winkel), staerke, ixy, bis=min(frist - 1.0, time.time() + 1.5), runden=1)
            self.log("info", "zielen", f"Kontrolle vor dem Feuern: Timer {t56 if t56 is not None else 'nicht lesbar'}"
                                       f" – nur kurz geprüft ({r1}), kein Warten/Neu-Rechnen")
            return img, lage, plan, winkel, staerke
        r1 = self.st.pruefen(self.st.bot_zu_spiel(winkel), staerke, ixy, bis=frist - 2.0)
        t_check = frist - 9.0
        gewartet = 0.0
        if time.time() < t_check:
            gewartet = t_check - time.time()
            t_w0 = time.time()
            stopp = None
            while time.time() < t_check:
                time.sleep(0.6)
                try:
                    b_ = self.f.bild()
                    hh, ww = b_.shape[:2]
                    zz = [z for z in ocr.lesen(b_, (int(ww / 2 - 220 * ww / 1875), 0, int(440 * ww / 1875),
                                                    int(160 * hh / 1360)))
                          if re.fullmatch(r"\d{1,3}", z.text.strip()) and z.h > int(28 * hh / 1360)]
                    if zz and int(zz[0].text.strip()) <= 12:
                        stopp = int(zz[0].text.strip())
                        break
                    if not sicht.feuern_aktiv(b_):
                        stopp = -1
                        break
                except Exception:
                    pass
            gewartet = time.time() - t_w0
        else:
            stopp = None
        teile = [f"Anzeige: {r1}"]
        if stopp is not None:
            teile.append("Timer zeigt %d s – Warten beendet" % stopp if stopp >= 0 else "FEUERN-Knopf aus – Warten beendet")
        if gewartet >= 0.5:
            teile.append(f"{gewartet:.0f} s gewartet")
        if time.time() > frist - 6.0 or (stopp is not None and stopp < 9):
            self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile) + "; keine Zeit zum Neu-Rechnen")
            return img, lage, plan, winkel, staerke
        t56b = _timer56()
        if t56b is None:
            time.sleep(0.3)
            t56b = _timer56()
        if t56b is None or t56b < 10:
            teile.append(f"Timer {t56b if t56b is not None else 'nicht lesbar'} – kein Neu-Rechnen")
            self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
            return img, lage, plan, winkel, staerke
        frist = min(frist, time.time() + t56b - 2.5)
        t0 = time.time()
        img2 = self.f.bild()
        l2, f2, k2, w2, p2 = self.planen(img2, schnell=True)
        dt = time.time() - t0
        geaendert = []
        if l2.ich is None:
            geaendert.append("mich nicht gefunden")
        else:
            if math.hypot(l2.ich.x - ich.x, l2.ich.y - ich.y) > 8:
                geaendert.append(f"ich bewegt ({l2.ich.x - ich.x:+.0f}/{l2.ich.y - ich.y:+.0f} px)")
        alt_g = [(float(g.x), float(g.y)) for g in (lage.gegner or [])]
        neu_g = [(float(g.x), float(g.y)) for g in (l2.gegner or [])]
        if len(alt_g) != len(neu_g):
            geaendert.append(f"Gegnerzahl {len(alt_g)} -> {len(neu_g)}")
        else:
            for gx, gy in alt_g:
                d_ = min([math.hypot(gx - nx, gy - ny) for nx, ny in neu_g] or [999.0])
                if d_ > 12:
                    geaendert.append(f"Gegner bei x={gx:.0f} {d_:.0f} px bewegt")
        alt_l = [tuple(q)[:2] for q in (lage.loecher or [])]
        for q in (l2.loecher or []):
            if all(math.hypot(q[0] - a_[0], q[1] - a_[1]) > 40 for a_ in alt_l):
                geaendert.append(f"neues Schwarzes Loch x={q[0]:.0f}")
        kb_a = sorted((round(c.x), round(c.y)) for c in (lage.kreise or []))
        kb_n = sorted((round(c.x), round(c.y)) for c in (l2.kreise or []))
        if len(kb_a) != len(kb_n) or any(math.hypot(a_[0] - b_[0], a_[1] - b_[1]) > 10 for a_, b_ in zip(kb_a, kb_n)):
            geaendert.append("Ringe anders")
        if len(lage.striche or []) != len(l2.striche or []):
            geaendert.append("Striche anders")
        if len(neu_g) > len(alt_g):
            try:
                _tab69 = getattr(self, "tab", None) or {}
                if _tab69 and time.time() - getattr(self, "_tab_vorher_t", 0.0) <= 60:
                    _ich69 = ocr.normal(self.e("spiel.name", ""))
                    _leb69 = sum(1 for k_, d_ in _tab69.items() if not d_.get("tot")
                                 and ocr.normal(str(d_.get("name") or k_))[:5] != _ich69[:5])
                    if 0 < _leb69 < len(neu_g):
                        teile.append(f"neu gerechnet ({dt:.1f} s): Gegnerzahl {len(alt_g)} -> {len(neu_g)}, laut Tab "
                                     f"leben nur {_leb69} – Scheingegner, {winkel:.0f}°/{staerke:.0f} bleibt")
                        self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
                        return img, lage, plan, winkel, staerke
            except Exception as ex:
                self.log("debug", "zielen", f"{ex}")
        if not geaendert:
            teile.append(f"neu gerechnet ({dt:.1f} s): Lage unverändert – {winkel:.0f}°/{staerke:.0f} bleibt")
            self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
            return img, lage, plan, winkel, staerke
        treffer = (p2 is not None and w2 is not None and w is not None and w2.id == w.id and l2.ich is not None
                   and p2.ziel >= 0 and p2.bewertung >= 10)
        if not treffer:
            teile.append(f"neu gerechnet ({dt:.1f} s): {', '.join(geaendert[:3])} – aber kein neuer Treffer-Plan, "
                         f"{winkel:.0f}°/{staerke:.0f} bleibt")
            self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
            return img, lage, plan, winkel, staerke
        dw = int(round(self.st.bot_zu_spiel(p2.winkel) - self.st.bot_zu_spiel(winkel)))
        ds = int(round(p2.staerke - staerke))
        if dw == 0 and ds == 0:
            teile.append(f"neu gerechnet ({dt:.1f} s): {', '.join(geaendert[:3])} – Plan gleich, bleibt")
            self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
            return img2, l2, p2, winkel, staerke
        if abs(dw) <= 10 and abs(ds) <= 15:
            self.st.nachstellen(dw, ds)
            wie = "per Pfeiltasten"
        else:
            _rest63 = frist - time.time()
            _ich63 = (math.hypot(l2.ich.x - ich.x, l2.ich.y - ich.y) if l2.ich is not None else 0.0)
            _nur_ich63 = all(g_.startswith("ich bewegt") for g_ in geaendert) and _ich63 <= 15.0
            _gerutscht98 = _ich63 > 25.0 and _rest63 >= 2.0
            if (_rest63 < 7.0 and not _gerutscht98) or _nur_ich63:
                teile.append(f"neu gerechnet ({dt:.1f} s): {', '.join(geaendert[:3])} – neuer Plan "
                             f"{p2.winkel:.0f}°/{p2.staerke:.0f} wäre ein großer Wechsel "
                             f"({'nur Messrauschen am eigenen Panzer' if _nur_ich63 else f'nur noch {_rest63:.0f} s'}), "
                             f"bestätigter Plan {winkel:.0f}°/{staerke:.0f} bleibt")
                self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
                return img, lage, plan, winkel, staerke
            self.st.einstellen(self.st.bot_zu_spiel(p2.winkel), p2.staerke, (l2.ich.x, l2.ich.y), bis=frist - 1.0)
            wie = "neu eingestellt"
        r2 = self.st.pruefen(self.st.bot_zu_spiel(p2.winkel), p2.staerke, (l2.ich.x, l2.ich.y), bis=frist - 1.0)
        if wie == "neu eingestellt" and "bestätigt" not in str(r2) and frist - time.time() > 2.5 and \
                math.hypot(l2.ich.x - ich.x, l2.ich.y - ich.y) <= 25.0:
            self.st.einstellen(self.st.bot_zu_spiel(winkel), staerke, (ich.x, ich.y), bis=frist - 0.5)
            r3 = self.st.pruefen(self.st.bot_zu_spiel(winkel), staerke, (ich.x, ich.y), bis=frist - 0.3)
            teile.append(f"neu gerechnet ({dt:.1f} s): {', '.join(geaendert[:3])} -> {p2.winkel:.0f}°/{p2.staerke:.0f} "
                         f"nicht bestätigt ({r2}) – zurück auf {winkel:.0f}°/{staerke:.0f}, Anzeige: {r3}")
            self.log("warn", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
            return img, lage, plan, winkel, staerke
        teile.append(f"neu gerechnet ({dt:.1f} s): {', '.join(geaendert[:3])} -> {winkel:.0f}°/{staerke:.0f} auf "
                     f"{p2.winkel:.0f}°/{p2.staerke:.0f} {wie} (Gegner {p2.ziel}, Wert {p2.bewertung:.0f}, Härte "
                     f"{p2.robust // 100}/4); Anzeige: {r2}")
        self.log("info", "zielen", "Kontrolle vor dem Feuern: " + "; ".join(teile))
        return img2, l2, p2, p2.winkel, p2.staerke

    def _banden_bewegung(self, lage):
        """(26.11. 10:38–10:43 Duell gegen <Spieler>: Orbitale/BFG-9000 mit Härte 3/4 trafen 0 XP, im Folgebild stehen die
        Ringe doppelt – der Ring war beim Aufschlag 40–60 px weiter als bei der Planung): Banden zwischen zwei Lesungen
        im selben Zug (<= 8 s) vergleichen und Bewegung messen. Erst Messung/Log; self._banden_v = (Zeit, max px/s)."""
        jetzt = time.time()
        kr = [(float(c.x), float(c.y), float(c.r)) for c in (lage.kreise or [])]
        st = [(float(c.x1), float(c.y1), float(c.x2), float(c.y2)) for c in (lage.striche or [])]
        alt = getattr(self, "_banden_alt", None)
        self._banden_alt = (jetzt, kr, st)
        if not alt or not (0.4 <= jetzt - alt[0] <= 8.0):
            return
        dt = jetzt - alt[0]
        teile, vmax = [], 0.0
        for (x, y, r) in kr:
            kand = [(math.hypot(x - x0, y - y0), x0, y0) for (x0, y0, r0) in alt[1] if abs(r - r0) <= 15.0]
            if not kand:
                continue
            d, x0, y0 = min(kand)
            if 12.0 <= d <= 150.0:
                teile.append(f"Kreis ({x0:.0f},{y0:.0f}) -> ({x:.0f},{y:.0f}) {d:.0f} px")
                vmax = max(vmax, d / dt)
        for (x1, y1, x2, y2) in st:
            mx, my, ln = (x1 + x2) / 2, (y1 + y2) / 2, math.hypot(x2 - x1, y2 - y1)
            kand = [(math.hypot(mx - (a + c) / 2, my - (b + e) / 2), (a + c) / 2, (b + e) / 2)
                    for (a, b, c, e) in alt[2] if abs(ln - math.hypot(c - a, e - b)) <= 25.0]
            if not kand:
                continue
            d, x0, y0 = min(kand)
            if 12.0 <= d <= 150.0:
                teile.append(f"Strich ({x0:.0f},{y0:.0f}) -> ({mx:.0f},{my:.0f}) {d:.0f} px")
                vmax = max(vmax, d / dt)
        if teile:
            self._banden_v = (jetzt, vmax)
            if jetzt - float(getattr(self, "_banden_log_t", 0) or 0) > 15.0:
                self._banden_log_t = jetzt
                self.log("info", "zielen", f"Banden bewegen sich: {'; '.join(teile[:3])} in {dt:.1f} s "
                                           f"(~{vmax:.0f} px/s)")

    def kiste_wert(self) -> float:
        """(„sammle immer mal 2–3 Versorgungskisten oder Drohnen ein“): vorher zählte ein reiner
        Kistenschuss 30 Punkte gegen 100 für einen Treffer -> fast nie gesammelt. Jetzt 80/70/55, ab 3 Kisten 30."""
        n = getattr(self, "kisten_runde", 0)
        return (80.0, 70.0, 55.0)[n] if n < 3 else 30.0

    SALVE_DRIFT = {"recruiter": 3.0}
    ZUFALL = {"chicken", "sync", "waterballoons", "popcorn", "fish", "asteroid0", "asteroid1", "cat1"}
    ROLLER = {"roll": 1, "sawblade": 1, "train": 1, "backroll": -1, "dualroller": 0, "permaroller": 4,
              "quicksand": 6}

    FAECHER = {
        ("multiball", 0): ((-5.8, 1.0), (5.8, 1.0)),
        ("multiball", 1): ((-11.5, 1.0), (-5.8, 1.0), (5.8, 1.0), (11.5, 1.0)),
        ("multiball", 2): ((-14.0, 1.0), (-8.4, 1.0), (-2.8, 1.0), (2.8, 1.0), (8.4, 1.0), (14.0, 1.0)),
        ("multiball", 3): ((-20.0, 1.0), (-13.3, 1.0), (-6.7, 1.0), (6.7, 1.0), (13.3, 1.0), (20.0, 1.0)),
        ("taser", None): ((-6.0, 1.0), (6.0, 1.0)),
        ("x", 0): ((-8.0, 1.0), (-5.0, 1.0), (5.0, 1.0), (8.0, 1.0), (0.0, 0.9), (0.0, 1.1)),
        ("x", 1): ((-7.0, 1.0), (7.0, 1.0), (0.0, 0.88), (0.0, 1.12), (-5.0, 0.92), (5.0, 1.08)),
        ("pinata", 1): ((-11.0, 1.0), (11.0, 1.0)),
        ("snipe", 2): ((-6.0, 1.0), (-3.0, 1.0), (3.0, 1.0), (6.0, 1.0)),
        ("stickybomb", 1): ((-5.8, 1.0), (5.8, 1.0)),
        ("ghost", 1): ((-9.0, 1.0), (-4.5, 1.0), (4.5, 1.0), (9.0, 1.0)),
        ("fire", 2): ((-14.0, 1.0), (-9.5, 1.0), (-4.7, 1.0), (4.7, 1.0), (9.5, 1.0), (14.0, 1.0)),
        ("dig", 2): ((-14.0, 1.0), (-9.5, 1.0), (-4.7, 1.0), (4.7, 1.0), (9.5, 1.0), (14.0, 1.0)),
        ("build", 2): ((-14.0, 1.0), (-9.5, 1.0), (-4.7, 1.0), (4.7, 1.0), (9.5, 1.0), (14.0, 1.0)),
        ("frog", None): ((-1.0, 0.94), (1.0, 0.97), (-1.0, 1.03), (-2.0, 1.06)),
        ("crazyball", 0): ((-3.0, 0.94), (0.0, 0.94), (3.0, 0.94), (-3.0, 1.0), (3.0, 1.0), (-3.0, 1.06), (0.0, 1.06), (3.0, 1.06)),
        ("crazyball", 1): ((-3.0, 0.9), (0.0, 0.9), (3.0, 0.9), (-3.0, 1.0), (3.0, 1.0), (-3.0, 1.08), (0.0, 1.08), (3.0, 1.08)),
        ("crazyball", None): ((-4.0, 0.9), (0.0, 0.9), (6.0, 0.9), (-4.0, 1.0), (6.0, 1.0), (-4.0, 1.1), (0.0, 1.1), (6.0, 1.1)),
        ("rapid", 3): ((1.0, 0.9), (1.0, 0.95), (0.0, 1.06), (0.0, 1.12)),
        ("rapid", 0): ((0.0, 0.95), (2.0, 1.04), (5.0, 0.99)),
        ("rapid", 1): ((0.0, 0.9), (0.0, 0.95), (-2.0, 1.05)),
        ("rapid", 2): ((4.0, 1.0), (-3.0, 1.0), (0.0, 0.93), (-4.0, 1.05)),
        ("stream", 1): ((-7.0, 1.0), (-3.5, 1.0), (4.0, 1.0), (9.0, 1.0)),
        ("stream", 2): ((-14.0, 1.0), (-7.0, 1.0), (7.0, 1.0), (14.0, 1.0)),
        ("fire", 0): ((-3.0, 1.0), (3.0, 1.0)),
        ("fire", 1): ((-7.5, 1.0), (-3.5, 1.0), (4.0, 1.0), (9.0, 1.0)),
        ("stream", 3): ((0.0, 0.85), (0.0, 0.93), (0.0, 1.07), (0.0, 1.15)),
        ("cluster", 2): ((2.4, 0.97), (-2.3, 1.02), (-2.3, 0.95)),
        ("cluster", None): ((1.3, 0.97), (1.0, 1.03), (-1.0, 0.97), (-3.3, 0.86)),
        ("turret", 1): ((1.0, 0.84), (3.0, 0.9), (7.0, 0.9)),
        ("homing", 1): ((0.0, 0.90),),
        ("bound", 2): ((-1.0, 1.06), (1.0, 1.04), (-2.0, 1.02)),
        ("sync", None): ((0.0, 0.85), (0.0, 0.9), (0.0, 0.95), (0.0, 1.05)),
        ("through", None): ((-3.0, 1.0), (3.0, 1.0)),
        ("minion", 0): ((0.0, 0.84), (0.0, 0.88), (0.0, 1.12), (0.0, 1.16)),
        ("minion", None): ((0.0, 0.84), (0.0, 0.88), (0.0, 0.92), (0.0, 1.08), (0.0, 1.12), (0.0, 1.16)),
        ("needle", None): ((0.0, 0.92), (0.0, 0.96), (0.0, 1.04), (0.0, 1.08)),
        ("fleet", None): ((-1.0, 1.0), (1.0, 1.0), (0.0, 0.97), (0.0, 1.03)),
        ("star", 0): ((0.0, 0.94), (-3.0, 1.0), (1.0, 1.04)),
        ("rainbow", 0): tuple((0.0, 1.0, d_) for d_ in (-65.0, -39.0, -13.0, 13.0, 39.0, 65.0)),
        ("rainbow", 1): tuple((0.0, 1.0, d_) for d_ in (-100.0, -60.0, -20.0, 20.0, 60.0, 100.0)),
        ("rocketfire", None): ((-3.0, 1.0), (3.0, 1.0)),
        ("count", 0): ((-6.0, 1.0), (-3.0, 1.0), (3.0, 1.0), (6.0, 1.0)),
        ("count", None): ((-9.0, 1.0), (-6.0, 1.0), (-3.0, 1.0), (3.0, 1.0), (6.0, 1.0), (9.0, 1.0)),
        ("chicken", None): ((0.0, 0.85), (5.0, 0.93), (-3.0, 1.06), (2.0, 1.14)),
        ("bounsplode", 1): ((-5.8, 1.0), (5.8, 1.0)),
        ("bounsplode", 2): ((-8.5, 1.0), (8.5, 1.0)),
        ("tunnel", 1): ((-11.0, 1.0), (-5.5, 1.0), (5.5, 1.0), (11.0, 1.0)),
        ("cat", 1): ((0.0, 0.86), (-4.0, 0.92), (5.0, 0.95), (-2.0, 1.07), (1.0, 1.14)),
        ("asteroid", 0): ((5.0, 0.88), (-5.0, 0.93), (3.0, 1.1), (-2.0, 1.14)),
        ("asteroid", 1): ((5.0, 0.88), (-5.0, 0.93), (3.0, 1.1), (-2.0, 1.14)),
        ("waterballoons", None): ((4.0, 0.89), (-5.0, 0.94), (3.0, 1.05), (-3.0, 1.1)),
        ("popcorn", None): ((4.0, 0.91), (-3.0, 0.98), (1.0, 1.06), (-4.0, 1.1)),
        ("fish", None): ((6.0, 0.92), (-2.0, 1.06), (0.0, 0.86), (0.0, 1.13)),
        ("bumper", None): ((0.0, 0.97), (0.0, 0.985), (0.0, 1.015), (0.0, 1.03)),
        ("jam", None): ((0.0, 0.93), (0.0, 0.97), (0.0, 1.03), (0.0, 1.07)),
        ("gravits", 0): ((0.0, 0.88), (0.0, 0.96), (0.0, 1.06)),
        ("gravits", None): ((0.0, 0.84), (0.0, 0.9), (0.0, 0.96), (0.0, 1.04), (0.0, 1.14)),
    }

    TEIL = {
        ("split", 0): ((1.4, (-11.0, 11.0)),),
        ("split", 1): ((1.4, (-17.0, -5.7, 5.7, 17.0)),),
        ("split", 2): ((1.4, (-27.0, -19.3, -11.6, -3.9, 3.9, 11.6, 19.3, 27.0)),),
        ("split", 3): ((3.0, (-11.0, 11.0)), (2.0, (-11.0, 11.0)), (1.0, (-11.0, 11.0))),
        ("napalm", 0): ((1.25, (-13.5, -8.1, -2.7, 2.7, 8.1, 13.5)),),
        ("napalm", 1): ((1.3, (-14.0, -8.4, -2.8, 2.8, 8.4, 14.0)),),
        ("napalm", 2): ((1.3, (-14.0, -11.2, -8.4, -5.6, -2.8, 0.0, 2.8, 5.6, 8.4, 11.2, 14.0)),),
    }

    OHNE_MITTE = {("taser", 0), ("bounsplode", 1), ("minion", 0), ("minion", 1), ("gravits", 0), ("gravits", 1),
                  ("x", 1), ("turret", 1), ("homing", 1), ("rainbow", 0), ("rainbow", 1)}
    KEIN_FLUG = {"shank": 90.0, "earlybird": 190.0, "shockwave": 280.0, "healthaura": 0.0, "dreidbombe": 500.0}

    def faecher_fuer(self, w) -> tuple:
        if not w:
            return ()
        return self.FAECHER.get((w.familie, w.stufe)) or self.FAECHER.get((w.familie, None)) or ()

    VON_OBEN = schaden.HIMMEL

    def plan_fuer(self, feld, k, lage, w, schnell: bool = False):
        if w is not None and w.familie in self.BODEN_LAUF:
            return self._boden_plan(feld, k, lage, w)
        pl = self._plan_fuer_roh(feld, k, lage, w, schnell)
        if pl is not None and w is not None and w.familie == "wander" and physik.PFLICHT_BANDE and pl.bewertung >= 10:
            self.log("debug", "zielen", f"{w.de}: kringelt nach der Pflicht-Bande ziellos - Plan zählt nicht "
                                        f"(Wert {pl.bewertung:.0f} -> 5)")
            pl.bewertung = 5.0
        if pl is not None and w is not None and (w.familie in self.KEIN_FLUG or w.id == "magnet1") and pl.bewertung >= 10:
            self.log("debug", "zielen", f"{w.de}: kein fliegendes Geschoss (Schießstand) – Plan zählt nicht "
                                        f"(Wert {pl.bewertung:.0f} -> 5)")
            pl.bewertung = 5.0
        if pl is not None and w is not None and w.familie == "superball" and physik.PFLICHT_BANDE and pl.bewertung >= 10:
            self.log("debug", "zielen", f"{w.de}: springt mit Banden unberechenbar weiter - Plan zählt nicht")
            pl.bewertung = 5.0
        if pl is not None and w is not None and w.familie == "bounce" and w.stufe >= 2 and physik.PFLICHT_BANDE and pl.bewertung > 45:
            pl.bewertung = 45.0
        if pl is not None and w is not None and w.familie == "rainbow" and physik.PFLICHT_BANDE and pl.bewertung >= 10 and pl.robust // 100 < 4:
            self.log("debug", "zielen", f"{w.de}: Abpraller-Plan nur {pl.robust // 100}/4 – Kugeln laufen nach der Bande "
                                        f"auseinander, Plan zählt nicht (Wert {pl.bewertung:.0f} -> 5)")
            pl.bewertung = 5.0
        if pl is not None and w is not None and w.familie == "chicken" and physik.PFLICHT_BANDE and pl.bewertung >= 10 \
                and pl.robust // 100 < 4:
            self.log("debug", "zielen", f"{w.de}: Abpraller-Plan nur {pl.robust // 100}/4 – Hähnchen streuen, "
                                        f"Plan zählt nicht (Wert {pl.bewertung:.0f} -> 5)")
            pl.bewertung = 5.0
        if pl is not None and w is not None and w.id == "through1" and pl.bewertung >= 10:
            self.log("debug", "zielen", f"{w.de}: fliegt durch Banden, Flugmodell fehlt (0/3) – Plan zählt nicht "
                                        f"(Wert {pl.bewertung:.0f} -> 5)")
            pl.bewertung = 5.0
        if pl is not None and w is not None and w.familie == "bounce" and pl.bewertung >= 10 \
                and getattr(pl, "rechnung", None) and not getattr(self, "_eile", False) \
                and bool(self.e("spiel.huepfer_robust", True)):
            _r = None
            try:
                from . import vorstellung as _vs
                _sk = _vs._sim_args(pl.rechnung)
                _sk.pop("apex_merken", None)
                _r = physik.robust_huepfer(feld, k, float(lage.wind or 0), _sk, plan=(pl.winkel, pl.staerke),
                                           ziel_vor=pl.ziel, bande=bool(physik.PFLICHT_BANDE))
            except Exception as ex:
                self.log("debug", "zielen", f"{w.de}: robuste Hüpfer-Wahl fehlgeschlagen ({ex})")
            if _r:
                _pp = float(_r.get("p_plan") or 0.0)
                _wahl = None
                if _r.get("p_vor", 0.0) >= 0.5 and _r["p_vor"] >= _pp + 0.15:
                    _wahl = (_r["winkel_vor"], _r["staerke_vor"], pl.ziel, _r["p_vor"])
                elif _r.get("p", 0.0) >= 0.5 and _r["p"] >= _pp + 0.25:
                    _wahl = (_r["winkel"], _r["staerke"], _r["ziel"], _r["p"])
                if _wahl:
                    _alt = (pl.winkel, pl.staerke)
                    pl.winkel, pl.staerke, pl.ziel = float(_wahl[0]), float(_wahl[1]), int(_wahl[2])
                    try:
                        _e = physik.simulieren(feld, k, np.array([pl.winkel]), np.array([pl.staerke]),
                                               float(lage.wind or 0), bahn_merken=True, **_sk)
                        _b = _e.bahnen[0]
                        _b = _b[~np.isnan(_b[:, 0])]
                        pl.bahn = [(float(x), float(y)) for x, y in _b]
                        pl.ende = (float(_e.ende_x[0]), float(_e.ende_y[0]))
                    except Exception:
                        pass
                    pl.bewertung = max(10.0, min(pl.bewertung, 30.0 + 60.0 * _wahl[3]))
                    self.log("debug", "zielen", f"{w.de}: robust nachgewählt {_alt[0]:.0f}°/{_alt[1]:.0f} "
                                                f"({_pp:.0%}) -> {pl.winkel:.0f}°/{pl.staerke:.0f} ({_wahl[3]:.0%}), "
                                                f"{_r.get('dauer', 0):.1f} s")
                else:
                    pl.bewertung = min(pl.bewertung, 10.0 + 60.0 * max(_pp, float(_r.get("p", 0.0))))
                    self.log("debug", "zielen", f"{w.de}: kein robuster Hüpfer-Schuss (Plan {_pp:.0%}, bester "
                                                f"{float(_r.get('p', 0.0)):.0%}) – Wert {pl.bewertung:.0f}")
        return pl

    BODEN_LAUF = {"shell": 1900.0, "rampage": 800.0}

    def _boden_plan(self, feld, k, lage, w):
        try:
            self.ziel_bonus_setzen(feld, lage, w)
        except Exception as ex:
            self.log("debug", "ziel", f"Zielzuschlag: {ex}")
        weit, alle = self.BODEN_LAUF[w.familie], w.familie == "rampage"
        bonus = list(getattr(feld, "ziel_bonus", None) or [])
        best = None
        for s in (-1, 1):
            Z = sorted((abs(gx - feld.ich[0]), i) for i, (gx, gy) in enumerate(feld.ziele)
                       if (gx - feld.ich[0]) * s > 20 and abs(gx - feld.ich[0]) <= weit)
            if not Z:
                continue
            wert = 100.0 + (bonus[Z[0][1]] if Z[0][1] < len(bonus) else 0.0) + (25.0 * (len(Z) - 1) if alle else 0.0)
            if best is None or wert > best[0]:
                best = (wert, s, Z[0][1], len(Z))
        self._modell = "läuft am Boden zum ersten Gegner" if not alle else "Wellen am Boden, treffen jeden auf dem Weg"
        if best is None:
            return None
        wert, s, z, n = best
        x0, x1 = int(feld.ich[0]), int(feld.ziele[z][0])
        bahn = [(float(x), float(feld.boden[min(max(x, 0), len(feld.boden) - 1)]) - 8.0) for x in range(x0, x1, 12 * s)]
        if physik.PFLICHT_BANDE:
            wert = 5.0
        return physik.Plan(30.0 if s > 0 else 150.0, 40.0, z, wert, True, 0, 400, bahn=bahn,
                           ende=(float(x1), float(feld.ziele[z][1])))

    def _plan_fuer_roh(self, feld, k, lage, w, schnell: bool = False):
        try:
            self.ziel_bonus_setzen(feld, lage, w)
        except Exception as ex:
            self.log("debug", "ziel", f"Zielzuschlag: {ex}")
        rollen = self.ROLLER.get(w.familie) if w else None
        if rollen == 4 and w.stufe >= 1:
            rollen = 5
        if rollen is None and waffen.ist_flare(w):
            rollen = 2
        hupf = (2, 4, 6, 8)[min(w.stufe, 3)] if w and w.familie == "bounce" else 0
        if w and w.familie == "bounsplode":
            hupf = (9, 7, 6)[min(w.stufe, 2)]
        _hop_e = 0.82 if w and w.familie == "bounsplode" else physik.HOP_E
        if w and w.familie == "bounce":
            _hop_e = (0.61, 0.665, 0.715, 0.77)[min(w.stufe, 3)]
        _hop_knall = bool(w and w.familie == "bounsplode")
        _ab_teilt = False
        try:
            _tl = (waffen_db.info(w) or {}).get("teilung") if w else None
            _tw = str(_tl.get("wann") if isinstance(_tl, dict) else (_tl or ""))
            _ab_teilt = ("Aufschlag" in _tw) or ("Luft" in _tw)
        except Exception:
            _ab_teilt = False
        if w and w.familie == "superball":
            hupf = (5, 7)[min(w.stufe, 1)]
            _hop_e = 1.10
        _splash_hupf = None
        if w and not waffen.ist_flare(w):
            if w.familie == "nade" and w.stufe <= 2:
                hupf, _hop_e, _hop_knall, _splash_hupf = 5, 0.51, False, w.splash
            elif w.familie == "rock":
                hupf, _hop_knall, _splash_hupf = (4, 6, 6)[min(w.stufe, 2)], True, w.splash
                _hop_e = (0.71, 0.77, 0.81)[min(w.stufe, 2)]
            elif w.familie == "stickybomb" and w.stufe == 2:
                hupf, _hop_e, _hop_knall, _splash_hupf = 6, 0.7, True, w.splash
            elif w.familie == "crazyball":
                hupf, _hop_e, _hop_knall, _splash_hupf = 4, 0.66, False, w.splash
            elif w.familie == "shrap":
                hupf, _hop_e, _hop_knall, _splash_hupf = 4, 0.51, False, w.splash
            elif w.familie == "jack":
                hupf, _hop_e, _hop_knall, _splash_hupf = 4, 0.48, False, w.splash
            elif w.familie == "oddball":
                hupf, _hop_e, _hop_knall, _splash_hupf = 4, 0.5, False, w.splash
            elif w.familie == "frog":
                hupf, _hop_e, _hop_knall, _splash_hupf = 3, 0.4, False, w.splash
            elif w.familie == "snow":
                hupf, _hop_e, _hop_knall, _splash_hupf = 4, 0.81, False, w.splash
        _t_max = 0.0
        if w and w.familie == "jackpot":
            _sim_je_s = (2.0 * 77.0 * k.k_v / k.g) / 4.0
            _t_max = ((100.0, 110.0, 120.0, 130.0)[min(w.stufe, 3)] / 25.0 - 0.2) * _sim_je_s
        _nutzlast = bool(w and w.familie == "dropper" and w.stufe == 0)
        _regen = bool(w and ((w.familie == "dropper" and w.stufe >= 1) or w.familie == "gull"))
        _fl_hops, _fl_e = (4, (0.53 if w.familie == "beacon" else 0.29)) if rollen == 2 else (0, 0.0)
        if rollen == 2:
            rollen = 3
        spring = (2, 3)[min(w.stufe, 1)] if w and w.familie == "jump" else 0
        _m = []
        if rollen is not None:
            _m.append({1: "Roller vorwärts", -1: "Roller rückwärts", 0: "Roller beide Richtungen",
                       2: "Leuchtkugel – springt weiter, Angriff wo sie liegen bleibt",
                       3: "Leuchtkugel – springt mit Faktor 0,29 weiter, Angriff wo sie liegen bleibt"}.get(rollen, f"rollen {rollen}"))
        if hupf > 1:
            _m.append(f"Hüpfer: {hupf} Aufschläge, Sprünge am Boden gerechnet, "
                      + ("jeder explodiert" if w and w.familie == "bounsplode" else
                         "Sprünge harmlos, auch am Panzer vorbei – Explosion erst nach dem letzten Abpraller"))
        elif hupf or spring:
            _m.append(f"Hüpfer {hupf or spring} Aufschläge")
        if w and w.klasse in ("teilt", "luft"):
            _m.append("Streuung/Teilung")
        if w and (w.schwerkraft != 1 or w.wind != 1):
            _m.append(f"Schwerkraft x{w.schwerkraft:g}, Wind x{w.wind:g}")
        if w and w.familie == "money":
            _m.append("Scheine gerade ~9,6 px je Stärke, dann senkrecht runter (Wind treibt)")
        if w and w.familie in self.DURCH_BODEN:
            _m.append("fliegt DURCH Gelände, trifft nur Panzer (Wiki: Enemy Impact)")
        if w and w.familie == "hover":
            _m.append("schwebt ab dem Scheitel")
        if w and w.familie == "batterram":
            _m.append("ab Scheitel 4,9-fache Schwerkraft")
        if _t_max:
            _m.append(f"Jackpot: Schaden wächst mit der Flugzeit, Grenze {_t_max:.1f} Sim-s (danach 1 Schaden)")
        if w and (w.familie, w.stufe) in self.TEIL:
            _tl_ = self.TEIL[(w.familie, w.stufe)]
            _m.append("teilt sich " + "/".join(f"{q[0] / 2:.1f}" for q in _tl_) + " s vor dem Aufschlag in Kugeln bis "
                      + f"±{max(abs(v) for v in _tl_[0][1]):.0f}°")
        if w and w.familie == "bound":
            _m.append("springt nach dem Aufschlag 380 px hoch genau auf den nächsten Gegner")
        if _nutzlast:
            _m.append("Bombenladung fällt am Scheitel senkrecht (nach Bande neuer Bogen)")
        if _regen:
            _m.append("wirft entlang der ganzen Bahn senkrecht ab – jeder überflogene Gegner zählt")
        if w and w.familie == "spike":
            _m.append("Dornen-Sicherheitsabstand 420 px")
        if w and w.familie in self.DURCH_BANDEN and (feld.striche or feld.kreise):
            import dataclasses
            feld = dataclasses.replace(feld, striche=[], kreise=[])
            _m.append("Kugeln gehen durch Banden")
        _sperr = ()
        if w and w.familie in self.VERSTECKTE_BAHN and feld.striche:
            import dataclasses
            _sperr = tuple(feld.striche)
            feld = dataclasses.replace(feld, striche=[])
            _m.append("versteckte Bahn: flache Banden wirken nicht, nur runde (Wiki)")
        _fc = self.faecher_fuer(w)
        if _fc:
            _wv = max(abs(f_[0]) for f_ in _fc)
            _sv = max(abs(f_[1] - 1.0) for f_ in _fc)
            _m.append(f"Fächer {len(_fc) + 1} Bahnen" + (f" Winkel ±{_wv:g}°" if _wv else "")
                      + (f" Stärke ±{_sv:.0%}" if _sv else "") + " – mind. 1 Kugel Bande->Gegner")
        self._modell = ", ".join(_m) or "normale Kugel (Einschlag beim Aufprall)"
        return _gezielt(self._modell, feld, k, float(lage.wind or 0), faecher=_fc,
                             splash=(_splash_hupf if _splash_hupf else 40.0 if hupf else w.splash if w else 70.0),
                             huepfer=(spring if hupf > 1 else (hupf or spring)),
                             t_max=_t_max, nutzlast=_nutzlast,
                             boden_hops=(_fl_hops or max(0, hupf - 1)), hop_splash=40.0, hop_e=(_fl_e or _hop_e),
                             mitte=not (w and (w.familie, w.stufe) in self.OHNE_MITTE), regen=_regen,
                             teil=(self.TEIL.get((w.familie, w.stufe)) or ()) if w else (),
                             hopser=bool(w and w.familie == "bound"),
                             hop_knall=_hop_knall,
                             ab_nah_r=(260.0 if _hop_knall else (200.0 if _ab_teilt else 0.0)),
                             feuerwerk=0.0,
                             salve_drift=self.SALVE_DRIFT.get(w.familie if w else "", 0.0) * float(lage.wind or 0),
                             feger=bool(w and w.id == "horizon1"),
                             sterne=((4, 5, 6)[min(w.stufe, 2)] if w and w.familie == "throwstar" else 0),
                             zufall=bool(w and (w.familie in self.ZUFALL or w.id in self.ZUFALL)),
                             pin_drift=(0.00096 * float(lage.wind or 0) if w and w.familie == "pinpoint" else 0.0),
                             jet=bool(w and w.familie == "fighter"),
                             scheitel_pflicht=bool(w and w.familie == "drone"),
                             hop_alle=bool(w and (w.familie in ("bounce", "superball", "shrap") or (w.familie == "nade" and w.stufe <= 2))),
                             sperr=_sperr,
                             lenk=((60.0, 450.0, 1500.0) if w and w.familie == "homing" else None),
                             t_tanz=(2.2 * (2.0 * 77.0 * k.k_v / k.g) / 4.0 if w and w.familie == "moons" else 0.0),
                             buendel45=(120.0 if w and (w.familie == "count" or (w.familie == "dig" and w.stufe >= 2))
                                        else 0.0),
                             hop_rand=bool(w and w.familie == "superball"),
                             oben_frei=bool(rollen in (2, 3) and w and w.familie in self.VON_OBEN),
                             zeit_max=(min(3.0, float(self.e("spiel.rechenzeit_s", 10))) if getattr(self, "_eile", False)
                                       else float(self.e("spiel.rechenzeit_s", 10))),
                             schwerkraft=(w.schwerkraft if w else 1.0), wind_faktor=(w.wind if w else 1.0),
                             treff_r=((14.0 if w.splash < 32 else 18.0 if w.splash < 62 else 0.0) if w and w.splash > 0 else 0.0),
                             rollen=rollen, gruendlich=not schnell and bool(self.e("spiel.gruendlich", True)),
                             streu=bool(w and (w.klasse in ("teilt", "luft") or w.familie in ("geo", "fury"))),
                             schweben_s=((2.0 if w.stufe >= 1 else 1.6) if w and w.familie == "hover" else 0.0),
                             apex_g=((5.5 if w.stufe >= 2 else 5.0) if w and w.familie == "batterram" else 1.0),
                             lock_r=(95.0 if w and w.familie in ("botherer", "tormentor", "punisher") else
                                     (95.0, 130.0)[min(w.stufe, 1)] if w and w.familie == "radar" else 0.0),
                             bumerang=bool(w and w.familie == "boomerang"),
                             durch_boden=bool(w and w.familie in self.DURCH_BODEN),
                             tunnel=bool(w and w.familie == "tunnel"),
                             geld_px=(9.47 * lage.breite / 1875.0 if w and w.familie == "money" else 0.0),
                             lock_x=(12.0 if w and w.familie == "dead" and w.stufe == 0 else 0.0),
                             ring_r=({0: 95.0, 1: 185.0, 2: 150.0}.get(w.stufe, 0.0) if w and w.familie == "ringer" else 0.0),
                             sicher_r=(420.0 if w and w.familie == "spike" else 220.0 if w and w.familie == "geo"
                                       else 320.0 if w and w.familie == "mole"
                                       else 260.0 if w and w.familie == "fire"
                                       else 230.0 if w and w.familie in ("asteroid", "fury", "air")
                                       else 220.0 if w and w.familie == "cropduster"
                                       else 220.0 if w and w.familie == "salt"
                                       else 250.0 if w and (w.familie in ("shrap", "area")
                                                            or (w.familie == "stickybomb" and w.stufe == 2))
                                       else 0.0))

    DURCH_BODEN = ("rainbow", "laserbeam", "sausage", "through")
    DURCH_BANDEN = ("glock", "rifle", "uzi", "laserbeam")
    VERSTECKTE_BAHN = ("witch", "spaz", "rocketfire")

    def kiste_waehlen(self, lage, feld):
        """nächste erreichbare Kiste/Drohne am Boden (x, y, art, gelandet) oder None.
        Erreichbar = höchstens 520 px weit (Fahrt ≤ 6 s), keine Wand > 85 px dazwischen, nicht gerade vergeblich versucht.
        Tief hängende Drohnen (Unterkante ≤ 45 px über dem Boden) streift der Panzer beim Drüberfahren."""
        ich = lage.ich
        b = feld.boden
        kand = [q for q in getattr(lage, "boden_kisten", [])]
        for (dx_, dy_) in getattr(lage, "drohnen", []):
            if not any(abs(dx_ - q[0]) < 35 for q in kand):
                kand.append((float(dx_), float(dy_), "drohne", False))
        sperre = getattr(self, "kiste_sperre", None)
        best = None
        best_n = False
        self.kiste_naechster = False
        self.kiste_grund = []
        self.kiste_hier = None
        for (x, y, art, gelandet) in kand:
            xi = int(np.clip(x, 0, len(b) - 1))
            dx = x - ich.x
            naechster = all(abs(p.x - x) > abs(dx) + 15 for p in lage.gegner)
            if abs(dx) < 45 and not (sperre and abs(sperre[0] - x) < 35 and time.time() - sperre[1] < 90):
                self.kiste_hier = (float(x), art, bool(gelandet))
            if abs(dx) < 10 or abs(dx) > 1100:
                if abs(dx) >= 10:
                    self.kiste_grund.append(f"{art} x={x:.0f} zu weit ({abs(dx):.0f} px)")
                continue
            if sperre and abs(sperre[0] - x) < 35 and time.time() - sperre[1] < 90:
                continue
            fs = getattr(self, "fahr_sperre", None)
            if fs and abs(ich.x - fs[0]) < 25 and np.sign(dx) == fs[1]:
                continue
            boden_y = b[xi] if not np.isnan(b[xi]) else None
            if not gelandet:
                if boden_y is None or (boden_y - y > 45 and not (naechster and art != "drohne")):
                    if True:
                        self.kiste_grund.append(f"{art} x={x:.0f} schwebt {0 if boden_y is None else boden_y - y:.0f} px hoch")
                    continue
            _gk = min([abs(float(p.x) - x) for p in lage.gegner] or [999.0])
            _gi = min([abs(float(p.x) - ich.x) for p in lage.gegner] or [999.0])
            if _gk < 110 and _gi >= 110:
                self.kiste_grund.append(f"{art} x={x:.0f} liegt {_gk:.0f} px neben einem Gegner")
                continue
            a_, e_ = sorted((int(ich.x), xi))
            weg = b[a_:e_ + 1]
            _wf = weg if dx > 0 else weg[::-1]
            if len(_wf) > 13 and np.nanmax(_wf[:-12] - _wf[12:]) > 85:
                if True:
                    self.kiste_grund.append(f"{art} x={x:.0f}: Wand "
                                            f"{float(np.nanmax(_wf[:-12] - _wf[12:])):.0f} px hoch im Weg")
                continue
            if abs(dx) > 380 and not naechster:
                self.kiste_grund.append(f"{art} x={x:.0f} {abs(dx):.0f} px weit (mehr als ein Tank), "
                                        f"ein Gegner steht näher dran")
                continue
            if best is None or (naechster, -abs(dx)) > (best_n, -abs(best[0] - ich.x)):
                best, best_n = (x, y, art, gelandet), naechster
        self.kiste_naechster = best_n
        return best

    def _ring_flucht(self, lage, feld):
        """stehe ich in einem Ring, prallt jeder Schuss innen zurück -> nächster Platz knapp außerhalb (x oder None)."""
        ich = lage.ich
        b = feld.boden
        if ich is None or b is None:
            return None
        breite = float(getattr(lage, "breite", 0) or len(b))
        for (cx, cy, r) in (feld.kreise or []):
            if np.hypot(ich.x - cx, ich.y - 15.0 - cy) >= r - 5.0:
                continue
            kand = []
            for sgn in (-1.0, 1.0):
                for extra in (50.0, 110.0, 170.0):
                    x = cx + sgn * (r + extra)
                    if not 40 <= x <= breite - 40:
                        continue
                    if any(abs(p.x - x) < 70 for p in lage.gegner):
                        continue
                    a_, e_ = sorted((int(ich.x), int(x)))
                    weg = b[a_:e_ + 1]
                    if len(weg) > 13 and np.nanmax(np.abs(weg[12:] - weg[:-12])) > 85:
                        continue
                    kand.append(x)
            if kand:
                gx54 = [float(p.x) for p in (lage.gegner or [])]

                def _sc54(x_):
                    d_ = min([abs(g_ - x_) for g_ in gx54] or [400.0])
                    zw = sum(1 for g_ in gx54 if min(ich.x, x_) < g_ < max(ich.x, x_))
                    return min(d_, 400.0) - 0.25 * abs(x_ - ich.x) - 200.0 * zw

                best54 = max(kand, key=_sc54)
                naechst54 = min(kand, key=lambda x_: abs(x_ - ich.x))
                if best54 != naechst54:
                    self.log("info", "fahren", f"Ring-Flucht: x={best54:.0f} statt x={naechst54:.0f} – mehr Abstand zu "
                                               f"Gegnern")
                return float(best54)
        return None

    def _drift_kostet_treffer(self, lage, plan, rand_x):
        """(01:01 Zug 13: Synchros/Roller hatten von x=548 einen 4/4-Treffer auf den letzten Gegner (317 px), die
        Randdrift fuhr zur Kiste x=210 (658 px weg) -> zwei Züge nichts treffbar): Drift auslassen, wenn ich jetzt einen
        sicheren Treffer habe (Härte >= 3/4, Wert >= 60) und entweder nur noch <= 2 Gegner leben oder das Driftziel
        > 550 px vom nächsten Gegner entfernt läge."""
        try:
            _min59 = 15 if getattr(self, "_modus_bande", None) else 60
            if plan is None or plan.ziel < 0 or plan.bewertung < _min59 or plan.robust // 100 < 3:
                return False
            if plan.bewertung < 60 and getattr(lage, "ich", None) is not None:
                _ix59 = float(lage.ich.x)
                if abs(float(rand_x) - _ix59) > 120.0:
                    self.log("info", "fahren", f"Randdrift nach x={float(rand_x):.0f} ausgelassen – sicherer Bandenschuss "
                                               f"(Härte {plan.robust // 100}/4, Wert {plan.bewertung:.0f}) geht vor")
                    return True
                return False
            gx_ = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
            if not gx_:
                return False
            f_ = min(abs(g_ - float(rand_x)) for g_ in gx_)
            try:
                _ix = float(lage.ich.x) if getattr(lage, "ich", None) is not None else None
            except Exception:
                _ix = None
            if _ix is not None and getattr(self, "_modus_bande", None) and abs(float(rand_x) - _ix) > 120.0:
                self.log("info", "fahren", f"Randdrift nach x={float(rand_x):.0f} ausgelassen – jetzt sicherer Bandenschuss "
                                           f"(Härte {plan.robust // 100}/4, Wert {plan.bewertung:.0f}), Fahrt wäre "
                                           f"{abs(float(rand_x) - _ix):.0f} px lang")
                return True
            if len(gx_) <= 2 or f_ > 550.0:
                self.log("info", "fahren", f"Randdrift nach x={float(rand_x):.0f} ausgelassen – jetzt sicherer Treffer "
                                           f"(Härte {plan.robust // 100}/4, Wert {plan.bewertung:.0f}), dort {f_:.0f} px "
                                           f"zum nächsten Gegner, {len(gx_)} Gegner")
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _halt_frei(x0, ziel_x, gx_):
        """(ok, kleinster Abstand an den üblichen Haltepunkten 240/280/320 px, Abstand jetzt)."""
        d_ = abs(ziel_x - x0)
        sg_ = 1.0 if ziel_x > x0 else -1.0
        dn_ = min([abs(g_ - x0) for g_ in gx_] or [999.0])
        hs_ = [x0 + sg_ * min(d_, h_) for h_ in (240.0, 280.0, 320.0, 360.0, 390.0, 410.0)]
        c_ = min(min([abs(g_ - h_) for g_ in gx_] or [999.0]) for h_ in hs_)
        ok_ = c_ >= 150.0 or (dn_ < 170.0 and c_ >= 100.0 and c_ >= dn_)
        return ok_, c_, dn_

    def _halt_sicher(self, x0, ziel_x, lage, was=""):
        """(19:41: Startfahrt 869 -> 1590 geplant, Tank nach 193 px leer): ein Tank reicht nur ~200–330 px. Liegt
        das Ziel weiter weg, darf der wahrscheinliche Haltepunkt nicht neben einem Gegner liegen (19:02 tot nach Halt 49 px
        neben einem Gegner). Rückgabe: Ziel (evtl. 150 px vor dem Gegner gekürzt) oder None (Fahrt lohnt nicht)."""
        try:
            x0, ziel_x = float(x0), float(ziel_x)
            d_ = abs(ziel_x - x0)
            if d_ <= 200:
                return ziel_x
            sg_ = 1.0 if ziel_x > x0 else -1.0
            lo_, hi_ = 200.0, min(d_, 420.0)
            gx_ = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
            stoer = [g_ for g_ in gx_ if max(40.0, lo_ - 120.0) < sg_ * (g_ - x0) < hi_ + 150.0]
            if not stoer:
                return ziel_x
            ok_, c_, dn_ = self._halt_frei(x0, ziel_x, gx_)
            if ok_:
                try:
                    _br2 = float(getattr(lage, "breite", 0) or 0) or 1700.0
                    _bx2, _bf2 = None, -1.0
                    for _r2 in (-1.0, 1.0):
                        for _w2 in range(60, 241, 20):
                            _x2 = float(np.clip(x0 + _r2 * _w2, 40.0, _br2 - 40.0))
                            if abs(_x2 - x0) < 60 or any(min(x0, _x2) < g_ < max(x0, _x2) for g_ in gx_):
                                continue
                            _f2 = min([abs(g_ - _x2) for g_ in gx_] or [999.0])
                            if _f2 > _bf2:
                                _bx2, _bf2 = _x2, _f2
                    if _bx2 is not None and _bf2 >= c_ + 60.0:
                        self.log("info", "fahren", f"{was}: Vorbeifahren an Gegner bringt am üblichen Halt nur {c_:.0f} px "
                                                   f"Abstand (jetzt {dn_:.0f}) – fahre stattdessen nach x={_bx2:.0f}, dort "
                                                   f"{_bf2:.0f} px zum nächsten Gegner")
                        return _bx2
                except Exception:
                    pass
                self.log("info", "fahren", f"{was}: fahre an Gegner vorbei – jetzt {dn_:.0f} px neben einem Gegner, "
                                           f"am üblichen Haltepunkt ≥ {c_:.0f} px")
                return ziel_x
            g0_ = min(stoer, key=lambda g_: sg_ * (g_ - x0))
            cap_ = g0_ - sg_ * 220.0
            _fc = min([abs(g_ - cap_) for g_ in gx_] or [999.0])
            if sg_ * (cap_ - x0) >= 60 and _fc < dn_ + 20.0:
                self.log("info", "fahren", f"{was}: Halt x={cap_:.0f} hätte nur {_fc:.0f} px Abstand (jetzt {dn_:.0f}) – "
                                           f"Kappung lohnt nicht")
                cap_ = x0
            if sg_ * (cap_ - x0) >= 60:
                self.log("info", "fahren", f"{was}: Ziel x={ziel_x:.0f} ist {d_:.0f} px weit, Tank reicht ~250 px – Halt läge "
                                           f"neben Gegner x={g0_:.0f}, fahre nur bis x={cap_:.0f}")
                return cap_
            if dn_ < 170.0:
                _br = float(getattr(lage, "breite", 0) or 0) or 1700.0
                _best = None
                for _r in (-1.0, 1.0):
                    for _w in range(60, 201, 20):
                        _x = float(np.clip(x0 + _r * _w, 40.0, _br - 40.0))
                        if abs(_x - x0) < 60:
                            continue
                        _f = min([abs(g_ - _x) for g_ in gx_] or [999.0])
                        _sc = min(_f, 500.0) - 0.1 * min(_x, _br - _x)
                        if _best is None or _sc > _best[0]:
                            _best = (_sc, _x, _f)
                if _best is not None and _best[2] >= dn_ + 40.0:
                    self.log("info", "fahren", f"{was}: Ziel x={ziel_x:.0f} blockiert (Gegner x={g0_:.0f} im Weg), stehe aber nur "
                                               f"{dn_:.0f} px neben einem Gegner – weiche nach x={_best[1]:.0f} aus, dort "
                                               f"{_best[2]:.0f} px Abstand")
                    return _best[1]
            self.log("info", "fahren", f"{was}: Ziel x={ziel_x:.0f} ({d_:.0f} px) – Gegner x={g0_:.0f} direkt im Weg, "
                                       f"Halt wäre neben ihm – bleibe stehen")
            return None
        except Exception:
            return ziel_x

    def _start_ziel(self, lage, feld, ich, breite):
        """beste Startstellung (x, Grund). Bewertet jeden Platz (20-px-Raster) nach Abstand zum nächsten Gegner
        (bis 500 px), Bonus, wenn alle Gegner auf EINER Seite liegen (Rand), Abzug für Gegner unter 220 px, für Gegner
        auf beiden Seiten, für Weg (0,12/px), für Gegner auf dem Weg und für steile Wände dazwischen."""
        gx = [float(g.x) for g in (lage.gegner or []) if getattr(g, "x", None) is not None]
        b = getattr(feld, "boden", None)
        sperre = getattr(self, "fahr_sperre", None)
        kx = []
        for q in list(getattr(lage, "boden_kisten", []) or []):
            try:
                kx.append(float(q[0]) if isinstance(q, (tuple, list)) else float(getattr(q, "x")))
            except Exception:
                pass

        def _wert(x, weg=True):
            d = min([abs(g - x) for g in gx] or [600.0])
            s_ = min(d, 500.0)
            li = sum(1 for g in gx if g < x)
            re = len(gx) - li
            if gx and (li == 0 or re == 0):
                s_ += 150.0
            elif gx:
                s_ -= 25.0 * min(li, re)
            s_ -= 120.0 * sum(1 for g in gx if abs(g - x) < 220)
            s_ -= 1.5 * max(0.0, 220.0 - d)
            if any(abs(k_ - x) < 30 for k_ in kx):
                s_ += 140.0
            if b is not None:
                s_ -= min(220.0, 2.0 * max(0.0, physik.mulde(b, x) - 30.0))
            r_ = min(x, breite - x)
            s_ += 220.0 * max(0.0, 1.0 - r_ / 450.0) - 0.2 * max(0.0, r_ - 450.0)
            if weg:
                s_ -= 0.08 * abs(x - ich.x)
                if abs(x - ich.x) > 200:
                    sg_ = 1.0 if x > ich.x else -1.0
                    hi_ = min(abs(x - ich.x), 340.0)
                    if any(80.0 < sg_ * (g - ich.x) < hi_ + 120.0 for g in gx) \
                            and not self._halt_frei(float(ich.x), float(x), gx)[0]:
                        s_ -= 250.0
                s_ -= 30.0 * sum(1 for g in gx if min(x, ich.x) < g < max(x, ich.x))
                if b is not None:
                    a_, e2 = sorted((int(ich.x), int(x)))
                    st = b[max(0, a_):min(len(b), e2 + 1)]
                    if len(st) > 13 and np.nanmax(np.abs(st[12:] - st[:-12])) > 85:
                        s_ -= 200.0
                if sperre and abs(ich.x - sperre[0]) < 25 and np.sign(x - ich.x) == sperre[1]:
                    s_ -= 200.0
            return s_, d, li, re

        hier = _wert(float(ich.x), weg=False)
        best = None
        for x in np.arange(70.0, breite - 69.0, 20.0):
            w_ = _wert(float(x))
            if best is None or w_[0] > best[0][0]:
                best = (w_, float(x))
        self._st_gewinn = (best[0][0] - hier[0]) if best is not None else 0.0
        if best is None or best[0][0] < hier[0] + 25.0:
            return float(ich.x), f"bleibe – hier schon gut, nächster Gegner {hier[1]:.0f} px"
        (_, d, li, re), x = best
        if any(abs(k_ - x) < 30 for k_ in kx):
            return x, f"Kiste dort, nächster Gegner {d:.0f} px"
        if li == 0 or re == 0:
            txt = f"Rand, alle Gegner {'rechts' if li == 0 else 'links'}, nächster {d:.0f} px"
        else:
            txt = f"Lücke, nächster Gegner {d:.0f} px, {li} links / {re} rechts"
        return x, txt

    def bester_platz(self, lage, feld, k, w, plan, eng: bool = False, bis: float | None = None):
        """Plätze links/rechts auf dem Boden durchrechnen; x des besten zurück (None = hier bleiben)."""
        import dataclasses
        ich = lage.ich
        b = feld.boden
        hoch = float(b[int(np.clip(ich.x, 0, len(b) - 1))]) - ich.y
        basis = self.guete(plan)
        def _abstand(x_):
            return min([abs(p.x - x_) for p in lage.gegner] or [400.0])
        def _bonus(x_):
            return 25.0 * min(_abstand(x_), 400.0) / 400.0
        def _schlucht(x_):
            return min(90.0, 0.9 * max(0.0, physik.mulde(b, x_) - 30.0))
        basis_b = basis + _bonus(ich.x) - _schlucht(ich.x)
        best, best_x = (basis_b - 30 if eng else basis_b + 5), None
        gesperrt = []
        _kand = []
        _schwelle = best
        for dx in (-70, 70, -140, 140, -220, 220, -300, 300, None, None, None, None, None, None, None, None):
            if dx is None:
                if best_x is not None or basis >= 10 or not gesperrt:
                    break
                dx = gesperrt.pop(0)
                wand_ok = True
            else:
                wand_ok = False
            if bis is not None and time.time() > bis:
                break
            x = ich.x + dx
            if not 40 <= x <= lage.breite - 40:
                continue
            xi = int(x)
            if any(abs(p.x - x) < 90 for p in lage.gegner):
                continue
            _a0_, _a1_ = _abstand(ich.x), _abstand(x)
            if _a1_ < _a0_ and (_a1_ < 220 or getattr(self, "_zug_n", 9) <= 3):
                continue
            _br_ = float(lage.breite or 1875)
            if min(x, _br_ - x) > min(ich.x, _br_ - ich.x) + 40 and min(x, _br_ - x) > 300:
                continue
            sperre = getattr(self, "fahr_sperre", None)
            if sperre and abs(ich.x - sperre[0]) < 25 and np.sign(dx) == sperre[1]:
                continue
            a_, e_ = sorted((int(ich.x), xi))
            weg = b[a_:e_ + 1]
            if not wand_ok and len(weg) > 13 and np.nanmax(np.abs(weg[12:] - weg[:-12])) > 85:
                gesperrt.append(dx)
                continue
            _ty = float(b[xi]) - hoch
            _drueber = False
            for (x1_, y1_, x2_, y2_) in (feld.striche or []):
                lo_, hi_ = min(x1_, x2_), max(x1_, x2_)
                if hi_ < x - 50 or lo_ > x + 50:
                    continue
                xx_ = min(max(x, lo_), hi_)
                yy_ = y1_ + (y2_ - y1_) * ((xx_ - x1_) / (x2_ - x1_) if x2_ != x1_ else 0.0)
                if _ty - 170 < yy_ < _ty + 10:
                    _drueber = True
                    break
            if not _drueber:
                for (cx_, cy_, r_) in (feld.kreise or []):
                    if abs(cx_ - x) < r_ + 40 and _ty - 170 - r_ < cy_ < _ty:
                        _drueber = True
                        break
            if _drueber:
                continue
            f2 = dataclasses.replace(feld, ich=(float(x), _ty))
            g_roh = self.guete(self.plan_fuer(f2, k, lage, w, schnell=True))
            g = g_roh + (_bonus(x) if g_roh >= 100 else 0.0) - _schlucht(x)
            if g > best:
                best, best_x, best_wand = g, float(x), wand_ok
            if g > _schwelle:
                _kand.append((g, float(x), wand_ok, g_roh))
        if best_x is not None and _kand:
            best_x = None
            for g_, x_, wand_, groh_ in sorted(_kand, key=lambda t: -t[0])[:3]:
                if groh_ < 100:
                    best, best_x, best_wand = g_, x_, wand_
                    break
                if bis is not None and time.time() > bis + 3:
                    break
                ok_ = True
                for d_ in (-12.0, 12.0):
                    xx = x_ + d_
                    if not 40 <= xx <= lage.breite - 40:
                        continue
                    f3 = dataclasses.replace(feld, ich=(float(xx), float(b[int(xx)]) - hoch))
                    if self.guete(self.plan_fuer(f3, k, lage, w, schnell=True)) < 100:
                        ok_ = False
                        break
                if ok_:
                    best, best_x, best_wand = g_, x_, wand_
                    break
                self.log("info", "fahren", f"Platz x={x_:.0f} verworfen: 12 px daneben trifft der Plan nicht mehr "
                                           f"(Fahrfehler) – prüfe nächsten")
        if best_x is not None and not eng and _abstand(best_x) < _abstand(ich.x) - 20.0 and best < basis_b + 40.0:
            self.log("info", "fahren", f"Platz x={best_x:.0f} bringt nur +{best - basis_b:.0f} Güte, aber "
                                       f"{_abstand(ich.x):.0f} -> {_abstand(best_x):.0f} px zum nächsten Gegner – bleibe")
            best_x = None
        if best_x is not None:
            self.log("info", "fahren", f"Besserer Platz bei x={best_x:.0f} (Güte {best:.0f} statt {basis_b:.0f}, inkl. Abstand "
                     f"{_abstand(best_x):.0f} statt {_abstand(ich.x):.0f} px zum nächsten Gegner) – fahre von x={ich.x:.0f} hin"
                     + (" (über eine steile Wand – Versuch)" if best_wand else ""))
        return best_x

    def fahren(self, ziel_x: float, lage, max_s: float = 4.0) -> None:
        """A/D halten, bis der Panzer am Ziel ist (Position nach jedem Stück neu messen, Tempo mitlernen)."""
        name = self.e("spiel.name", "")
        x = start = lage.ich.x
        t0 = time.time()
        steht = blind = 0
        if self._tank_leer():
            self.log("info", "fahren", f"Tank in diesem Zug schon leer – keine weitere Fahrt (Ziel x={ziel_x:.0f})")
            return
        try:
            _bd84 = getattr(lage, "boden", None)

            def _im_ring84(xq):
                yq = float(lage.ich.y)
                if _bd84 is not None and len(_bd84):
                    _v = float(_bd84[int(np.clip(xq, 0, len(_bd84) - 1))])
                    yq = _v if _v == _v else yq
                return any(math.hypot(xq - float(_k.x), yq - 12.0 - float(_k.y)) < float(_k.r) + 35.0 for _k in (lage.kreise or []))

            if _im_ring84(float(ziel_x)):
                _br84 = float(getattr(lage, "breite", 0) or 1875)
                _kand = [float(xx) for xx in range(30, int(_br84) - 30, 5) if not _im_ring84(float(xx))]
                _neu = min(_kand, key=lambda xx: abs(xx - float(ziel_x))) if _kand else None
                if _neu is None or abs(_neu - float(x)) < 15 or abs(_neu - float(ziel_x)) > 250:
                    self.log("info", "fahren", f"Ziel x={ziel_x:.0f} liegt in einem Bandenring – Schuss prallt dort auf mich "
                                               f"zurück, fahre nicht")
                    return
                self.log("info", "fahren", f"Ziel x={ziel_x:.0f} liegt in einem Bandenring – halte außerhalb bei x={_neu:.0f}")
                ziel_x = _neu
        except Exception as _ex84:
            self.log("debug", "fahren", f"{_ex84}")
        tempo = getattr(self, "fahr_tempo", 130.0)
        while time.time() - t0 < max_s and abs(ziel_x - x) > 10 and steht < 1 and blind < 3:
            dauer = min(1.2, max(0.08, abs(ziel_x - x) / tempo))
            richt = 1.0 if ziel_x > x else -1.0
            self.f.taste("d" if richt > 0 else "a", 1, halten=dauer)
            time.sleep(0.3)
            _b = self.f.bild()
            _tk = self.tank_stand(_b) if _b is not None else None
            if _tk is not None and _tk < 0.06:
                self.log("info", "fahren", f"Tank leer ({_tk * 100:.0f} %) – Fahrt abgebrochen")
                self._tank_leer_zug = True
                p = sicht.auswerten(_b, name, mit_feld=True).ich
                if p is not None and abs(p.x - x) < tempo * dauer * 1.8 + 60:
                    x = p.x
                break
            p = sicht.auswerten(_b, name, mit_feld=True).ich
            if p is None:
                blind += 1
                continue
            weg = abs(p.x - x)
            if weg > tempo * dauer * 1.8 + 60:
                blind += 1
                continue
            if (p.x - x) * richt < -25:
                blind += 1
                continue
            if weg >= 8 and dauer >= 0.25:
                tempo = float(np.clip(0.5 * tempo + 0.5 * weg / dauer, 40, 400))
            steht = steht + 1 if weg < 3 else 0
            x = p.x
        self.fahr_tempo = tempo
        if abs(x - start) < 8:
            self.fahr_sperre = (x, float(np.sign(ziel_x - start)))
        self.log("info", "fahren", f"Gefahren von x={start:.0f} nach x={x:.0f} (Ziel {ziel_x:.0f}, {time.time() - t0:.1f} s, Tempo {tempo:.0f} px/s)")

    def nach_schuss(self, img, lage, plan, winkel, staerke) -> None:
        """Flug aufzeichnen (Maximum über ~7 s), XP-Einblendung lesen, Bilder nach daten/debug."""
        import re
        import cv2
        from pathlib import Path
        from . import ocr
        ordner = Path(__file__).resolve().parent.parent / "daten" / "debug"
        ordner.mkdir(parents=True, exist_ok=True)
        marke = time.strftime("%H%M%S")
        mx = None
        xp = None
        hud_letzt = None
        bild_nr = 0
        t0 = time.time()
        t_xp = t0
        klein, zeiten = [], []
        vor_klein = cv2.resize(img[:1240], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) if overlay_daten.laeuft() else None
        folge = []
        while time.time() - t0 < 10.5 and not self.link.stop_requested:
            b = self.f.bild()
            if b is None:
                break
            if xp is None or time.time() - t_xp < 0.4:
                mx = b if (mx is None or mx.shape != b.shape) else np.maximum(mx, b)
                _tf = time.time() - t0
                if vor_klein is not None and len(klein) < 110 and b.shape == img.shape:
                    klein.append(cv2.resize(b[:1240], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
                    zeiten.append(_tf)
                if len(folge) < 12 and (not folge or _tf - folge[-1][0] >= 0.6):
                    try:
                        _hb = b.shape[0] * 1210 // 1360
                        folge.append((_tf, cv2.resize(b[:_hb], None, fx=0.3, fy=0.3, interpolation=cv2.INTER_AREA)))
                    except Exception:
                        pass
            bild_nr += 1
            if bild_nr % 4 == 0:
                self.zahnraeder_sammeln(b)
            if bild_nr % 5 == 0:
                hx = sicht.xp_hud(b)
                if hx is not None:
                    hud_letzt = hx
            if xp is None and time.time() - t0 > 1.2 and bild_nr % 2 == 0:
                h, w = b.shape[:2]
                for l in ocr.lesen(b, (int(w * 0.3), int(h * 0.12), int(w * 0.4), int(h * 0.3))):
                    m = re.search(r"\+\s*([\d.]+)[\s_.,:;-]*[x×][p]", l.text.lower().replace("o", "0"))
                    if m:
                        xp = int(m.group(1).replace(".", "") or 0)
                        t_xp = time.time()
            time.sleep(0.02 if time.time() - t0 < 4.0 else 0.12)
        if klein:
            try:
                from . import spur
                pu = spur.filtern(spur.spur(klein, vor_klein, zeiten), lage, plan.bahn if plan is not None else None)
                dk = spur.deckung(pu, plan.bahn) if plan is not None else None
                overlay_daten.flug(pu, f"Echter Flug: im Mittel {dk[1]:.0f} px neben der Planung, {100 * dk[0]:.0f} % der Bahn getroffen"
                                   if dk else None)
            except Exception as _ex469:
                self.log("debug", "anzeige", f"Flugspur: {_ex469}")
        try:
            bahn = plan.bahn if plan is not None else None
            Image.fromarray(sicht.zeichnen(img, lage, bahn)).save(ordner / f"{marke}_plan.jpg", quality=80)
            Image.fromarray(img).save(ordner / f"{marke}_roh.jpg", quality=88)
            if mx is not None:
                Image.fromarray(mx).save(ordner / f"{marke}_flug.jpg", quality=80)
            try:
                import json as _json
                _sd = {
                    "marke": marke, "zeit": time.time(), "waffe": lage.waffe, "winkel": float(winkel),
                    "staerke": float(staerke), "wind": lage.wind, "breite": lage.breite, "hoehe": lage.hoehe,
                    "ich": [float(lage.ich.x), float(lage.ich.y)] if lage.ich is not None else None,
                    "gegner": [[float(g.x), float(g.y)] for g in (lage.gegner or [])],
                    "kreise": [[float(c.x), float(c.y), float(c.r)] for c in (lage.kreise or [])],
                    "striche": [[float(c.x1), float(c.y1), float(c.x2), float(c.y2)] for c in (lage.striche or [])],
                    "bahn": [[round(float(px), 1), round(float(py), 1)] for px, py in (plan.bahn or [])][::2]
                    if plan is not None and getattr(plan, "bahn", None) else [],
                    "plan_winkel": float(getattr(plan, "winkel", 0) or 0) if plan is not None else None,
                    "plan_staerke": float(getattr(plan, "staerke", 0) or 0) if plan is not None else None,
                    "bewertung": float(getattr(plan, "bewertung", 0) or 0) if plan is not None else None,
                    "robust": int(getattr(plan, "robust", 0) or 0) if plan is not None else None,
                    "banden_v": list(getattr(self, "_banden_v", ()) or ()),
                    "loecher": [[float(v) for v in q] for q in (lage.loecher or [])],
                    "lp": self.eigene_lp(img), "zug": lage.zug_nr,
                }
                (ordner / f"{marke}_soll.json").write_text(_json.dumps(_sd), encoding="utf-8")
            except Exception as _ex53:
                self.log("debug", "debug", f"Soll-Daten: {_ex53}")
            if folge:
                _h, _w = folge[0][1].shape[:2]
                _sp = 3
                _zl = (len(folge) + _sp - 1) // _sp
                _blatt = np.zeros((_zl * _h, _sp * _w, 3), np.uint8)
                for _i, (_tf, _fb) in enumerate(folge):
                    _fb = np.ascontiguousarray(_fb[:_h, :_w])
                    cv2.putText(_fb, f"{_tf:.1f} s", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0), 2)
                    _blatt[(_i // _sp) * _h:(_i // _sp) * _h + _fb.shape[0], (_i % _sp) * _w:(_i % _sp) * _w + _fb.shape[1]] = _fb
                Image.fromarray(_blatt).save(ordner / f"{marke}_folge.jpg", quality=75)
            for alt_ in sorted(ordner.glob("*.jpg"), key=lambda q: q.stat().st_mtime)[:-1200]:
                alt_.unlink()
            for alt_ in sorted(ordner.glob("*_soll.json"), key=lambda q: q.stat().st_mtime)[:-1500]:
                alt_.unlink()
        except Exception as ex:
            self.log("debug", "debug", f"Bild speichern: {ex}")
        _popup61 = xp
        nach = sicht.xp_hud(self.f.bild())
        for _ in range(4):
            if nach is not None or self.link.stop_requested:
                break
            time.sleep(0.3)
            nach = sicht.xp_hud(self.f.bild())
        if nach is None:
            nach = hud_letzt
        vor = getattr(self, "xp_vor", None)
        selbst = False
        if nach is not None and vor is not None and nach >= vor:
            xp = max(xp or 0, nach - vor)
        elif nach is not None and vor is not None and 0 < vor - nach <= 40 and not xp:
            xp = nach - vor
            selbst = True
        try:
            _hell61 = float(mx[::24, ::24].mean()) if mx is not None else 0.0
        except Exception:
            _hell61 = 0.0
        if _popup61 is None and xp == 0 and not selbst and _hell61 > 130:
            self.log("info", "schuss", f"XP unklar – Blitz verdeckte die Anzeige (Helligkeit {_hell61:.0f}), "
                                       f"+0 nicht als Fehlschuss gewertet")
            xp = None
        if xp is not None and xp > 300:
            self.log("debug", "schuss", f"XP {xp} unplausibel (OCR) – verworfen")
            xp = None
            if vor is not None and nach is not None and nach - vor > 300:
                nach = None
        if nach is not None:
            self.metr["xp_runde"] = nach
        if xp is not None:
            _gr = 5 if physik.PFLICHT_BANDE else 0
            if xp > _gr:
                self.metr["treffer"] += 1
            if lage.waffe:
                w_ = waffen.finden(lage.waffe)
                if w_ and self.e("spiel.lernen", True):
                    waffen.lernen(w_.id, xp > _gr, max(0, xp))
        w_l = waffen.finden(lage.waffe) if lage.waffe else None
        nach_eff = max(nach, vor + xp) if (nach is not None and vor is not None and xp is not None and not selbst) else nach
        if nach_eff is None and vor is not None and not selbst:
            nach_eff = vor
        self.letzt_schuss = {"nach": nach_eff, "xp": xp, "selbst": selbst, "marke": marke, "t": time.time(),
                             "waffe": lage.waffe, "wid": w_l.id if w_l else None}
        txt = ('%d XP – SELBSTTREFFER' % xp) if selbst else ('+%d XP' % xp if xp is not None else 'XP nicht gelesen')
        self.log("warn" if selbst else "info", "schuss", f"{winkel:.0f}°/{staerke:.0f} mit {lage.waffe}: {txt} [{marke}]")
        overlay_daten.ergebnis(txt)
        self.melden()
