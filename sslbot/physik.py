"""Flugbahn-Rechner für ShellShock Live (Abpraller-Modus): Schwerkraft, Wind, Abprallen an Banden (Kreise und
Strecken), Boden-Aufschlag. Alle Kandidaten (Winkel x Stärke) werden gleichzeitig mit numpy simuliert.

Modell (Bildschirm-Pixel, y nach unten):
    v0 = stärke * k_v                     Start an der Rohrmündung
    a  = (wind * k_w, +g)                 Wind = gleichmäßige Beschleunigung waagerecht
    an Banden: Spiegelung, Geschwindigkeit * e (Abprall-Faktor)
Konstanten stehen in daten/kalibrierung.json und werden nach jedem Schuss aus der beobachteten Flugbahn
nachgeschärft (kalibrieren()).

Winkel: 0 = rechts, 90 = senkrecht hoch, 180 = links (wie die Anzeige im Spiel; wird live geprüft).
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

DATEN = Path(__file__).resolve().parent.parent / "daten"
KALIB_DATEI = DATEN / "kalibrierung.json"
HOP_FREI = 60.0
HOP_PANZER = False
HOP_KIPP = 0.0
_HOP_RNG = np.random.default_rng(480)
HOP_GLATT = 41
HOP_DX = 12
HOP_NAH_ICH = 300.0
HOP_MEID_PANZER = 40.0
HOP_MEID_REST = 99
HOP_BANDE = False


@dataclass
class Konstanten:
    k_v: float = 9.6
    g: float = 92.0
    k_w: float = 0.42
    e: float = 1.0
    rohr: float = 22.0
    rohr_hoehe: float = -2.55
    breite_ref: int = 1875
    hoehe_ref: int = 1360
    schuesse: int = 0

    def skaliert(self, breite: int, hoehe: int) -> "Konstanten":
        f = breite / self.breite_ref
        k = Konstanten(**asdict(self))
        k.k_v *= f
        k.g *= f
        k.k_w *= f
        k.rohr *= f
        k.rohr_hoehe *= f
        return k


def laden() -> Konstanten:
    try:
        d = json.loads(KALIB_DATEI.read_text(encoding="utf-8"))
        return Konstanten(**{k: v for k, v in d.items() if k in Konstanten.__dataclass_fields__})
    except Exception:
        return Konstanten()


def speichern(k: Konstanten) -> None:
    DATEN.mkdir(parents=True, exist_ok=True)
    tmp = KALIB_DATEI.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(k), indent=2), encoding="utf-8")
    tmp.replace(KALIB_DATEI)


BANDEN_BONUS = 0.0
JET_PLATZ = 300.0
TEIL_VOR_BANDE = True
PFLICHT_BANDE = True
LOCH_R = 150.0
HOP_E = 0.7
LOCH_KERN = 22.0
LOCH_A, LOCH_N = 860.0, 1.3
LOCH_G = 75000.0


@dataclass
class Feld:
    breite: int
    hoehe: int
    boden: np.ndarray
    kreise: list[tuple[float, float, float]] = field(default_factory=list)
    striche: list[tuple[float, float, float, float]] = field(default_factory=list)
    ziele: list[tuple[float, float]] = field(default_factory=list)
    ich: tuple[float, float] = (0.0, 0.0)
    bonus: list[tuple[float, float]] = field(default_factory=list)
    portale: list[tuple[float, float, float]] = field(default_factory=list)
    mal: list[tuple[float, float, float]] = field(default_factory=list)
    loecher: list[tuple[float, float, float]] = field(default_factory=list)
    kiste_wert: float = 30.0
    ziel_bonus: list = field(default_factory=list)

    @staticmethod
    def aus_lage(lage) -> "Feld":
        b = lage.boden if lage.boden is not None else np.full(lage.breite, np.nan)
        b = np.where(np.isnan(b), lage.hud_y, b)
        ich = lage.ich
        if ich:
            b = b.copy()
            x0, x1 = int(max(0, ich.x - 20)), int(min(len(b), ich.x + 21))
            b[x0:x1] = np.maximum(b[x0:x1], ich.y + 6)
            W_ = len(b)
            for sg in (-1, 1):
                xa, xb = sorted((int(ich.x + sg * 55), int(ich.x + sg * 70)))
                xa, xb = max(0, xa), min(W_, xb + 1)
                if xb - xa < 5:
                    continue
                y_o = float(np.median(b[xa:xb]))
                y_i = float(ich.y - 6)
                if y_o >= y_i:
                    continue
                for x in range(20, 61):
                    xx = int(ich.x + sg * x)
                    if 0 <= xx < W_:
                        y_l = y_i + (y_o - y_i) * (x - 20) / 40.0
                        b[xx] = min(b[xx], y_l)
        b = b.copy()
        for p in lage.gegner:
            x0, x1 = int(max(0, p.x - 22)), int(min(len(b), p.x + 23))
            b[x0:x1] = np.maximum(b[x0:x1], p.y + 4)
        return Feld(lage.breite, lage.hud_y, b.astype(np.float64),
                    [(k.x, k.y, k.r) for k in lage.kreise],
                    [(s.x1, s.y1, s.x2, s.y2) for s in lage.striche],
                    [(p.x, p.y) for p in lage.gegner],
                    (ich.x, ich.y) if ich else (lage.breite / 2, lage.hud_y / 2),
                    list(getattr(lage, "kisten", []) or []) + list(getattr(lage, "drohnen", []) or []),
                    list(getattr(lage, "portale", []) or []), list(getattr(lage, "mal", []) or []),
                    list(getattr(lage, "loecher", []) or []))


@dataclass
class Ergebnis:
    winkel: np.ndarray
    staerke: np.ndarray
    abpraller: np.ndarray
    ende_x: np.ndarray
    ende_y: np.ndarray
    ende_art: np.ndarray
    panzer: np.ndarray
    erster_abpraller_vor_panzer: np.ndarray
    bahnen: np.ndarray | None = None
    bonus: np.ndarray | None = None
    ende_vx: np.ndarray | None = None
    portal: np.ndarray | None = None
    mal: np.ndarray | None = None
    loch: np.ndarray | None = None
    kante: np.ndarray | None = None
    ab1_x: np.ndarray | None = None
    ich_x: np.ndarray | None = None
    ich_y: np.ndarray | None = None
    bonus_n: np.ndarray | None = None
    t_ende: np.ndarray | None = None
    apex_vor: np.ndarray | None = None
    apex_nach: np.ndarray | None = None
    regen_z: np.ndarray | None = None
    regen_n: np.ndarray | None = None
    regen_ich: np.ndarray | None = None
    ende_vy: np.ndarray | None = None
    t_ab: np.ndarray | None = None
    t_ab1: np.ndarray | None = None
    ab1_y: np.ndarray | None = None


def simulieren(feld: Feld, k: Konstanten, winkel: np.ndarray, staerke: np.ndarray, wind: float,
               dt: float = 1 / 90, max_zeit: float = 14.0, panzer_r: float = 24.0,
               bahn_merken: bool = False, schwerkraft: float = 1.0, wind_faktor: float = 1.0,
               loch_f: float = 1.0, schweben_s: float = 0.0, start_xy=None, wind_arr=None,
               kreis_d=None, strich_d=None, boden_d=None, loch_f_arr=None,
               lock_r: float = 0.0, strich_n=None, apex_g: float = 1.0, bumerang: bool = False, lock_x: float = 0.0,
               durch_boden: bool = False, geld_px: float = 0.0,
               boden_hops: int = 0, hop_splash: float = 40.0, hop_e: float = HOP_E, hop_et: float = 0.0,
               hop_knall: bool = True, hop_rand: bool = False, apex_merken: bool = False,
               panzer_aus: bool = False, tunnel: bool = False, treff_r: float = 0.0, regen: bool = False,
               lenk=None, sperr=(), hop_alle: bool = False) -> Ergebnis:
    """Alle Kandidaten gleichzeitig fliegen lassen. schwerkraft/wind_faktor für Waffen, die anders fliegen
    (z. B. Sniper: 0/0)."""
    n = len(winkel)
    rad = np.radians(winkel)
    if start_xy is not None:
        ich_x = np.asarray(start_xy[0], np.float64)
        ich_y = np.asarray(start_xy[1], np.float64)
    else:
        ich_x = ich_y = None
    sx_ = ich_x if ich_x is not None else feld.ich[0]
    sy_ = ich_y if ich_y is not None else feld.ich[1]
    cx, cy = sx_, sy_ - k.rohr_hoehe
    x = cx + np.cos(rad) * k.rohr
    y = cy - np.sin(rad) * k.rohr
    vx = np.cos(rad) * staerke * k.k_v
    vy = -np.sin(rad) * staerke * k.k_v
    ax = (np.asarray(wind_arr, np.float64) if wind_arr is not None else wind) * k.k_w * wind_faktor
    ax_feld = isinstance(ax, np.ndarray)
    ay = k.g * schwerkraft
    ab = (-515.0 * k.k_w * vx / (100.0 * k.k_v * 0.70711)) if bumerang else None
    if geld_px > 0:
        geld_rest = geld_px * np.asarray(staerke, np.float64).copy()
        geld_fall = np.zeros(n, bool)
        geld_w = (np.asarray(wind_arr, np.float64) if wind_arr is not None else np.full(n, float(wind)))
        geld_wind = (np.asarray(wind_arr, np.float64) if wind_arr is not None else np.full(n, float(wind))) * k.k_w
        geld_vx = (np.asarray(wind_arr, np.float64) if wind_arr is not None else np.full(n, float(wind)))             * GELD_WX * (k.g / 92.0)
        geld_vt = GELD_VT * (k.g / 92.0)
        geld_ix, geld_iy = vx * (geld_px * GELD_C / k.k_v), vy * (geld_px * GELD_C / k.k_v)
        geld_dx, geld_dy = np.zeros(n), np.zeros(n)
        geld_ab = np.zeros(n, np.int64)

    aktiv = np.ones(n, bool)
    abpr = np.zeros(n, np.int16)
    ende_x = np.full(n, np.nan)
    ende_y = np.full(n, np.nan)
    art = np.zeros(n, np.int8)
    ende_vx = np.zeros(n)
    t_ab = np.zeros(n)
    t_ab1 = np.full(n, np.nan)
    ab1_y = np.full(n, np.nan)
    ende_vy = np.zeros(n)
    getroffen = np.full(n, -1, np.int16)
    abpr_vor = np.zeros(n, bool)
    sperre = np.zeros((n, len(feld.kreise) + len(feld.striche)), np.int8)

    ziele = np.array(feld.ziele, np.float64).reshape(-1, 2)
    bonus_p = np.array(feld.bonus, np.float64).reshape(-1, 2)
    bonus = np.zeros(n, bool)
    bonus_bits = np.zeros(n, np.int64)
    port = [(feld.portale[j], feld.portale[j + 1]) for j in range(0, len(feld.portale) - 1, 2)]
    p_zahl = np.zeros(n, np.int16)
    p_sperre = np.zeros(n, bool)
    mal_p = np.array(feld.mal, np.float64).reshape(-1, 3)
    mal = np.zeros(n, bool)
    loch_p = np.array([tuple(l)[:3] if len(l) >= 3 else (l[0], l[1], LOCH_R) for l in feld.loecher], np.float64).reshape(-1, 3)
    loch = np.zeros(n, bool)
    kante = np.zeros(n, bool)
    ab1_x = np.full(n, np.nan)
    sch_rest = np.full(n, float(schweben_s))
    sch_an = np.zeros(n, bool)
    sch_fertig = np.zeros(n, bool)
    sch_abpr = np.zeros(n, np.int16)
    nach_apex = np.zeros(n, bool)
    lenk_z = np.full(n, -1, np.int16)
    KANTE_PX = 24.0
    KANTE_NAH = 18.0
    if durch_boden:
        KANTE_NAH = 32.0
    kreise = np.array(feld.kreise, np.float64).reshape(-1, 3)
    striche = np.array(feld.striche, np.float64).reshape(-1, 4)
    boden = feld.boden
    W = feld.breite
    schritte = int(max_zeit / dt)
    bahnen = np.full((n, schritte, 2), np.nan, np.float32) if bahn_merken else None
    eigen_frei = 0.25
    hops = np.full(n, int(boden_hops), np.int16)
    hop_px = np.full(n, np.nan); hop_py = np.full(n, np.nan)
    _bglatt = None
    regen_z = np.full(n, -1, np.int16)
    regen_bits = np.zeros(n, np.int64)
    regen_ich = np.zeros(n, bool)
    _dach = np.full(len(feld.ziele), -1e9)
    if regen:
        for _j, (_gx, _gy) in enumerate(feld.ziele):
            for (_x1, _y1, _x2, _y2) in feld.striche:
                if min(_x1, _x2) - 15.0 <= _gx <= max(_x1, _x2) + 15.0:
                    _u = min(1.0, max(0.0, (_gx - _x1) / (_x2 - _x1))) if abs(_x2 - _x1) > 1e-6 else 0.0
                    _sy = _y1 + _u * (_y2 - _y1)
                    if _sy < _gy - 25.0:
                        _dach[_j] = max(_dach[_j], _sy)
            for (_kx, _ky, _kr) in feld.kreise:
                if abs(_gx - _kx) < _kr and _ky < _gy - 25.0:
                    _dach[_j] = max(_dach[_j], _ky + float(np.sqrt(max(0.0, _kr * _kr - (_gx - _kx) ** 2))))
    t_ende = np.full(n, np.nan)
    if apex_merken:
        apex_vor = np.full((n, 2), np.nan)
        apex_nach = np.full((n, 2), np.nan)

    def _hop_bande(gi, h):
        """(18 Aufnahmen 5x-/7x-Hüpfer): Banden zählen als Sprung; sind alle Sprünge verbraucht, explodiert er dort"""
        leer = hops[gi] <= 0
        if leer.any():
            g_ = gi[leer]
            art[g_] = 1
            ende_x[g_], ende_y[g_] = x1[h][leer], y1[h][leer]
            ende_vx[g_], ende_vy[g_] = vx[g_], vy[g_]
            aktiv[g_] = False
        hops[gi] = np.maximum(hops[gi] - 1, 0)

    for s in range(schritte):
        if not aktiv.any():
            break
        i = np.nonzero(aktiv)[0]
        x0, y0 = x[i], y[i]
        if apex_merken:
            vy_vor = vy[i].copy()
        vx[i] += (ax[i] if ax_feld else ax) * dt
        if ab is not None:
            vx[i] += ab[i] * dt
        if schweben_s > 0:
            _bz = abpr[i] != sch_abpr[i]
            if _bz.any():
                _gb = i[_bz]
                sch_abpr[_gb] = abpr[_gb]
                _flach = sch_an[_gb] & (np.abs(vy[_gb]) < 0.25 * np.maximum(np.hypot(vx[_gb], vy[_gb]), 1e-6))
                _gb = _gb[~_flach]
                sch_an[_gb] = False
                sch_fertig[_gb] = False
                sch_rest[_gb] = float(schweben_s)
            vy_alt = vy[i].copy()
            vy[i] += ay * dt
            neu_an = ~sch_fertig[i] & ~sch_an[i] & (vy_alt < 0) & (vy[i] >= 0)
            sch_an[i[neu_an]] = True
            gi_ = i[sch_an[i]]
            if len(gi_):
                vy[gi_] = 0.0
                sch_rest[gi_] -= dt
                fertig_ = gi_[sch_rest[gi_] <= 0]
                sch_an[fertig_] = False
                sch_fertig[fertig_] = True
        elif apex_g != 1.0:
            vy_alt = vy[i].copy()
            vy[i] += np.where(nach_apex[i], ay * apex_g, ay) * dt
            nach_apex[i] |= (vy[i] >= 0)
        else:
            _vyl = vy[i].copy() if lenk else None
            vy[i] += ay * dt
            if lenk and len(ziele):
                _neu = (lenk_z[i] < 0) & (_vyl < 0) & (vy[i] >= 0)
                if _neu.any():
                    _gl = i[_neu]
                    lenk_z[_gl] = np.argmin(np.hypot(x[_gl][:, None] - ziele[None, :, 0], y[_gl][:, None] - ziele[None, :, 1]), axis=1)
                _gl = i[lenk_z[i] >= 0]
                if len(_gl):
                    _v = np.maximum(np.hypot(vx[_gl], vy[_gl]), lenk[1]) + lenk[2] * dt
                    _wi = np.arctan2(vy[_gl], vx[_gl])
                    _so = np.arctan2(ziele[lenk_z[_gl], 1] - y[_gl], ziele[lenk_z[_gl], 0] - x[_gl])
                    _dw = (_so - _wi + np.pi) % (2 * np.pi) - np.pi
                    _mx = _v / lenk[0] * dt
                    _wi = _wi + np.clip(_dw, -_mx, _mx)
                    vx[_gl], vy[_gl] = np.cos(_wi) * _v, np.sin(_wi) * _v
        if apex_merken:
            ap = (vy_vor < 0) & (vy[i] >= 0)
            if ap.any():
                a1 = ap & (abpr[i] == 0) & np.isnan(apex_vor[i, 0])
                apex_vor[i[a1], 0], apex_vor[i[a1], 1] = x0[a1], y0[a1]
                a2 = ap & (abpr[i] > 0) & np.isnan(apex_nach[i, 0])
                apex_nach[i[a2], 0], apex_nach[i[a2], 1] = x0[a2], y0[a2]
        for lx, ly, lr in loch_p:
            ddx, ddy = lx - x[i], ly - y[i]
            r = np.hypot(ddx, ddy)
            drin = r < lr
            if drin.any():
                gi = i[drin]
                rr = np.maximum(r[drin], 25.0)
                a_ = LOCH_A * (loch_f_arr[gi] if loch_f_arr is not None else loch_f) * (75.0 / rr) ** LOCH_N
                vx[gi] += a_ * ddx[drin] / rr * dt
                vy[gi] += a_ * ddy[drin] / rr * dt
                loch[gi] = True
        if geld_px > 0:
            _gb = i[abpr[i] != geld_ab[i]]
            if len(_gb):
                geld_ab[_gb] = abpr[_gb]
                geld_ix[_gb], geld_iy[_gb] = vx[_gb], vy[_gb]
                geld_dx[_gb] = geld_dy[_gb] = 0.0
            geld_ix[i] *= np.exp(-GELD_C * dt)
            geld_iy[i] *= np.exp(-GELD_C * dt)
            geld_dx[i] += GELD_KW * (k.k_w / 0.1132) * geld_w[i] * dt
            if s * dt >= GELD_TD:
                geld_dy[i] += GELD_G * (k.g / 92.0) * dt
            vx[i] = geld_ix[i] + geld_dx[i]
            vy[i] = geld_iy[i] + geld_dy[i]
        x1 = x0 + vx[i] * dt
        y1 = y0 + vy[i] * dt

        for j, (kx, ky, kr) in enumerate(kreise):
            if kreis_d is not None:
                kr = np.maximum(5.0, kr + kreis_d[i])
            d0 = np.hypot(x0 - kx, y0 - ky) - kr
            d1 = np.hypot(x1 - kx, y1 - ky) - kr
            hit = (np.sign(d0) != np.sign(d1)) & (sperre[i, j] == 0)
            if hit.any():
                h = np.nonzero(hit)[0]
                t = d0[h] / (d0[h] - d1[h])
                px = x0[h] + (x1[h] - x0[h]) * t
                py = y0[h] + (y1[h] - y0[h]) * t
                kr_h = kr[h] if kreis_d is not None else kr
                nx = (px - kx) / kr_h
                ny = (py - ky) / kr_h
                gi = i[h]
                dot = vx[gi] * nx + vy[gi] * ny
                kante[gi[np.abs(dot) < 0.3 * np.hypot(vx[gi], vy[gi])]] = True
                vx[gi] = (vx[gi] - 2 * dot * nx) * k.e
                vy[gi] = (vy[gi] - 2 * dot * ny) * k.e
                x1[h] = px + vx[gi] * dt * (1 - t)
                y1[h] = py + vy[gi] * dt * (1 - t)
                t_ab1[gi[abpr[gi] == 0]] = s * dt
                ab1_y[gi[abpr[gi] == 0]] = py[abpr[gi] == 0]
                ab1_x[gi[abpr[gi] == 0]] = px[abpr[gi] == 0]
                abpr[gi] += 1
                if hop_alle and HOP_BANDE:
                    _hop_bande(gi, h)
                t_ab[gi] = s * dt
                nach_apex[gi] = vy[gi] >= 0
                sperre[gi, j] = 3
        for j, (sx1, sy1, sx2, sy2) in enumerate(striche):
            jj = len(kreise) + j
            _ddx, _ddy = x1 - x0, y1 - y0
            _dd = _ddx * _ddx + _ddy * _ddy + 1e-9
            for _ex, _ey in ((sx1, sy1), (sx2, sy2)):
                _tt = np.clip(((_ex - x0) * _ddx + (_ey - y0) * _ddy) / _dd, 0.0, 1.0)
                _nah = np.hypot(x0 + _tt * _ddx - _ex, y0 + _tt * _ddy - _ey) < KANTE_NAH
                if _nah.any():
                    kante[i[_nah]] = True
            dxs, dys = sx2 - sx1, sy2 - sy1
            L = math.hypot(dxs, dys) or 1.0
            nx, ny = -dys / L, dxs / L
            s0 = (x0 - sx1) * nx + (y0 - sy1) * ny
            s1 = (x1 - sx1) * nx + (y1 - sy1) * ny
            if strich_n is not None:
                s0 = s0 - strich_n[i]
                s1 = s1 - strich_n[i]
            seite = (np.sign(s0) != np.sign(s1)) & (sperre[i, jj] == 0)
            if seite.any():
                h = np.nonzero(seite)[0]
                t = s0[h] / (s0[h] - s1[h])
                px = x0[h] + (x1[h] - x0[h]) * t
                py = y0[h] + (y1[h] - y0[h]) * t
                u = ((px - sx1) * dxs + (py - sy1) * dys) / (L * L)
                if strich_d is not None:
                    d_h = np.maximum(strich_d[i[h]], -0.4 * L)
                    L_h = L + 2 * d_h
                    u = (u * L + d_h) / L_h
                else:
                    L_h = None
                auf = (u >= -0.02) & (u <= 1.02)
                if auf.any():
                    h, t, px, py = h[auf], t[auf], px[auf], py[auf]
                    gi = i[h]
                    um = KANTE_PX / (L_h[auf] if L_h is not None else L)
                    kante[gi[(u[auf] < um) | (u[auf] > 1 - um)]] = True
                    dot = vx[gi] * nx + vy[gi] * ny
                    streif = np.abs(dot) < 0.3 * np.hypot(vx[gi], vy[gi])
                    kante[gi[streif]] = True
                    vx[gi] = (vx[gi] - 2 * dot * nx) * k.e
                    vy[gi] = (vy[gi] - 2 * dot * ny) * k.e
                    x1[h] = px + vx[gi] * dt * (1 - t)
                    y1[h] = py + vy[gi] * dt * (1 - t)
                    t_ab1[gi[abpr[gi] == 0]] = s * dt
                    ab1_y[gi[abpr[gi] == 0]] = py[abpr[gi] == 0]
                    ab1_x[gi[abpr[gi] == 0]] = px[abpr[gi] == 0]
                    abpr[gi] += 1
                    if hop_alle and HOP_BANDE:
                        _hop_bande(gi, h)
                    t_ab[gi] = s * dt
                    nach_apex[gi] = vy[gi] >= 0
                    sperre[gi, jj] = 3
        sperre[i] = np.maximum(sperre[i] - 1, 0)
        for (_ax, _ay, _bx, _by) in sperr:
            _d1 = (_bx - _ax) * (y0 - _ay) - (_by - _ay) * (x0 - _ax)
            _d2 = (_bx - _ax) * (y1 - _ay) - (_by - _ay) * (x1 - _ax)
            _d3 = (x1 - x0) * (_ay - y0) - (y1 - y0) * (_ax - x0)
            _d4 = (x1 - x0) * (_by - y0) - (y1 - y0) * (_bx - x0)
            _qu = (_d1 * _d2 < 0) & (_d3 * _d4 < 0)
            if _qu.any():
                kante[i[_qu]] = True

        if port:
            for P, Q in port:
                for A, Z in ((P, Q), (Q, P)):
                    _pd = np.hypot(x1 - A[0], y1 - A[1])
                    _pn = (_pd >= A[2]) & (_pd < A[2] + 50.0) & ~p_sperre[i] \
                        & ((vx[i] * (A[0] - x1) + vy[i] * (A[1] - y1)) > 0)
                    if _pn.any():
                        kante[i[_pn]] = True
                    rein = (np.hypot(x1 - A[0], y1 - A[1]) < A[2]) & ~p_sperre[i]
                    if rein.any():
                        gi = i[rein]
                        x1[rein] += Z[0] - A[0]
                        y1[rein] += Z[1] - A[1]
                        p_sperre[gi] = True
                        p_zahl[gi] += 1
            frei = np.ones(len(i), bool)
            for P, Q in port:
                for A in (P, Q):
                    frei &= np.hypot(x1 - A[0], y1 - A[1]) > A[2] + 4
            p_sperre[i[frei]] = False
        if len(mal_p):
            dm = np.hypot(x1[:, None] - mal_p[None, :, 0], y1[:, None] - mal_p[None, :, 1]) - mal_p[None, :, 2]
            mal[i[dm.min(axis=1) < 0]] = True

        if len(loch_p):
            dl = np.hypot(x1[:, None] - loch_p[None, :, 0], y1[:, None] - loch_p[None, :, 1]).min(axis=1)
            weg = (dl < LOCH_KERN) & aktiv[i]
            if weg.any():
                gi = i[weg]
                art[gi] = 4
                ende_x[gi], ende_y[gi] = x1[weg], y1[weg]
                aktiv[gi] = False

        x[i], y[i] = x1, y1
        if bahn_merken:
            bahnen[i, s, 0] = x1
            bahnen[i, s, 1] = y1

        if len(bonus_p):
            dbm = np.hypot(x1[:, None] - bonus_p[None, :, 0], y1[:, None] - bonus_p[None, :, 1])
            db = dbm.min(axis=1)
            bonus[i[db < 22.0]] = True
            _nb = min(dbm.shape[1], 62)
            if _nb:
                bonus_bits[i] |= ((dbm[:, :_nb] < 22.0).astype(np.int64) << np.arange(_nb, dtype=np.int64)[None, :]).sum(axis=1)
            if not durch_boden:
                kb = (db < 22.0) & aktiv[i]
                if kb.any():
                    gk = i[kb]
                    art[gk] = 0
                    ende_x[gk], ende_y[gk] = x1[kb], y1[kb]
                    ende_vx[gk] = vx[gk]
                    aktiv[gk] = False
        if len(ziele) and not panzer_aus:
            d = np.hypot(x1[:, None] - ziele[None, :, 0], y1[:, None] - ziele[None, :, 1])
            r_l = lock_r if lock_r > 0 else panzer_r
            nah = d.min(axis=1) < np.where(abpr[i] > 0, treff_r if treff_r > 0 and lock_r <= 0 else r_l, r_l + (45.0 if lock_r > 0 else 14.0))
            if hop_alle:
                nah &= (hops[i] <= 0) & aktiv[i]
                if HOP_PANZER:
                    _pk = (d.min(axis=1) < panzer_r) & (hops[i] > 0) & aktiv[i] & ~(np.hypot(x1 - hop_px[i], y1 - hop_py[i]) < 20.0)
                    if _pk.any():
                        h5 = np.nonzero(_pk)[0]; g5 = i[h5]; zi = np.argmin(d[h5], axis=1)
                        nx5 = x1[h5] - ziele[zi, 0]; ny5 = y1[h5] - ziele[zi, 1]; nn5 = np.hypot(nx5, ny5) + 1e-6
                        nx5 /= nn5; ny5 /= nn5
                        dot5 = vx[g5] * nx5 + vy[g5] * ny5
                        rein = dot5 < 0
                        vx[g5] = np.where(rein, (vx[g5] - 2 * dot5 * nx5) * hop_e, vx[g5])
                        vy[g5] = np.where(rein, (vy[g5] - 2 * dot5 * ny5) * hop_e, vy[g5])
                        x[g5] = ziele[zi, 0] + nx5 * (panzer_r + 1.0); y[g5] = ziele[zi, 1] + ny5 * (panzer_r + 1.0)
                        hops[g5] = np.where(rein, hops[g5] - 1, hops[g5])
                        hop_px[g5] = x[g5]; hop_py[g5] = y[g5]
                nah &= ~(np.hypot(x1 - hop_px[i], y1 - hop_py[i]) < HOP_FREI)
            if nah.any():
                h = np.nonzero(nah)[0]
                gi = i[h]
                getroffen[gi] = np.argmin(d[h], axis=1)
                art[gi] = 2
                ende_x[gi], ende_y[gi] = x1[h], y1[h]
                ende_vy[gi] = vy[gi]
                ende_vx[gi] = vx[gi]
                abpr_vor[gi] = abpr[gi] > 0
                aktiv[gi] = False
        if regen and len(ziele):
            _gilt = aktiv[i] & ((abpr[i] > 0) if PFLICHT_BANDE else (s * dt > 1.2))
            if _gilt.any():
                jj = np.nonzero(_gilt)[0]
                _ub = (np.abs(x1[jj, None] - ziele[None, :, 0]) < 9.0) & (y1[jj, None] < ziele[None, :, 1] - 25) & (y1[jj, None] > _dach[None, :])
                _hz = _ub.any(axis=1)
                if _hz.any():
                    gi = i[jj[_hz]]
                    _neu = regen_z[gi] < 0
                    regen_z[gi[_neu]] = np.argmax(_ub[_hz], axis=1)[_neu]
                    _nz = min(len(ziele), 62)
                    regen_bits[gi] |= (_ub[_hz][:, :_nz].astype(np.int64) << np.arange(_nz, dtype=np.int64)[None, :]).sum(axis=1)
                _ix = sx_[i[jj]] if ich_x is not None else sx_
                _iy = sy_[i[jj]] if ich_y is not None else sy_
                regen_ich[i[jj]] |= (np.abs(x1[jj] - _ix) < 45.0) & (y1[jj] < _iy)
        if lock_x > 0 and len(ziele):
            ii = np.nonzero(aktiv[i])[0]
            if len(ii):
                dxz = np.abs(x1[ii, None] - ziele[None, :, 0])
                ueber = (dxz < lock_x) & (y1[ii, None] < ziele[None, :, 1] - 15)
                hz = ueber.any(axis=1)
                if hz.any():
                    h = ii[hz]
                    gi = i[h]
                    getroffen[gi] = np.argmax(ueber[hz], axis=1)
                    art[gi] = 2
                    ende_x[gi] = ziele[getroffen[gi], 0]
                    ende_y[gi] = ziele[getroffen[gi], 1]
                    abpr_vor[gi] = abpr[gi] > 0
                    aktiv[gi] = False
        if s * dt > eigen_frei:
            de = np.hypot(x1 - (sx_[i] if ich_x is not None else sx_), y1 - (sy_[i] if ich_y is not None else sy_))
            selbst = (de < panzer_r + 16.0) & aktiv[i]
            if hop_alle:
                selbst &= hops[i] <= 0
            if selbst.any():
                gi = i[selbst]
                getroffen[gi] = 99
                art[gi] = 2
                ende_x[gi], ende_y[gi] = x1[selbst], y1[selbst]
                aktiv[gi] = False

        if hop_rand:
            rm = ((x1 < 0) | (x1 > W - 1)) & aktiv[i]
            if rm.any():
                gr = i[rm]
                vx[gr] = -vx[gr]
                x1[rm] = np.clip(x1[rm], 0, W - 1)
                x[gr] = x1[rm]
        xi = np.clip(x1.astype(np.int32), 0, W - 1)
        aus = (x1 < -5) | (x1 > W + 5) | (y1 > feld.hoehe)
        bod_i = boden[xi] + boden_d[i] if boden_d is not None else boden[xi]
        unten = (y1 >= bod_i) & ~aus if not durch_boden else np.zeros_like(aus)
        if not durch_boden:
            for _tq in (0.34, 0.67):
                _xm = x0 + (x1 - x0) * _tq
                _ym = y0 + (y1 - y0) * _tq
                _xmi = np.clip(_xm.astype(np.int32), 0, W - 1)
                _bm = boden[_xmi] + boden_d[i] if boden_d is not None else boden[_xmi]
                _neu = (_ym >= _bm) & ~unten & ~aus
                if _neu.any():
                    unten = unten | _neu
                    x1 = np.where(_neu, _xm, x1)
                    y1 = np.where(_neu, _ym, y1)
                    xi = np.where(_neu, _xmi, xi)
                    bod_i = np.where(_neu, _bm, bod_i)
        if boden_hops > 0:
            hm = unten & aktiv[i] & (hops[i] > 0)
            if hm.any():
                h = np.nonzero(hm)[0]
                gi = i[h]
                px, py = x1[h], np.minimum(y1[h], bod_i[h])
                if len(ziele) and hop_knall:
                    dz = np.hypot(px[:, None] - ziele[None, :, 0], py[:, None] - ziele[None, :, 1])
                    zt = dz.min(axis=1) < hop_splash + 12.0
                    if zt.any():
                        g2 = gi[zt]
                        getroffen[g2] = np.argmin(dz[zt], axis=1)
                        art[g2] = 2
                        ende_x[g2], ende_y[g2] = px[zt], py[zt]
                        abpr_vor[g2] = abpr[g2] > 0
                        aktiv[g2] = False
                dself = np.hypot(px - (sx_[gi] if ich_x is not None else sx_),
                                 py - (sy_[gi] if ich_y is not None else sy_))
                st = (dself < hop_splash + 30.0) & aktiv[gi] & hop_knall
                if st.any():
                    g3 = gi[st]
                    getroffen[g3] = 99
                    art[g3] = 2
                    ende_x[g3], ende_y[g3] = px[st], py[st]
                    aktiv[g3] = False
                if hop_alle and HOP_NAH_ICH > 0:
                    _sx6 = sx_[gi] if ich_x is not None else sx_
                    _n6 = aktiv[gi] & (hops[gi] == int(boden_hops)) & (np.abs(px - _sx6) < HOP_NAH_ICH) & (s * dt < 0.6)
                    if HOP_MEID_PANZER > 0 and len(ziele):
                        _n6 |= aktiv[gi] & (hops[gi] > 0) & (hops[gi] <= HOP_MEID_REST) & (np.hypot(px[:, None] - ziele[None, :, 0], py[:, None] - ziele[None, :, 1]).min(axis=1) < HOP_MEID_PANZER)
                    if _n6.any():
                        g6 = gi[_n6]
                        art[g6] = 3
                        ende_x[g6], ende_y[g6] = px[_n6], py[_n6]
                        aktiv[g6] = False
                weiter = aktiv[gi]
                if weiter.any():
                    g4 = gi[weiter]
                    if _bglatt is None:
                        _bv = np.nan_to_num(np.asarray(boden, np.float64), nan=float(feld.hoehe))
                        _bp = np.lib.stride_tricks.sliding_window_view(np.pad(_bv, HOP_GLATT // 2, mode="edge"), HOP_GLATT // 2 * 2 + 1)
                        _bglatt = np.median(_bp, axis=1)
                    xs = np.clip(px[weiter].astype(np.int32), 12, W - 13)
                    sl = (_bglatt[xs + HOP_DX] - _bglatt[xs - HOP_DX]) / (2.0 * HOP_DX)
                    sl = np.nan_to_num(sl, nan=0.0)
                    nn = np.sqrt(1.0 + sl * sl)
                    nx_, ny_ = sl / nn, -1.0 / nn
                    if HOP_KIPP > 0:
                        _kp = np.radians(HOP_KIPP) * _HOP_RNG.standard_normal(len(nx_))
                        _c, _s = np.cos(_kp), np.sin(_kp)
                        nx_, ny_ = nx_ * _c - ny_ * _s, nx_ * _s + ny_ * _c
                    dot = vx[g4] * nx_ + vy[g4] * ny_
                    if hop_et > 0:
                        _vtx = vx[g4] - dot * nx_; _vty = vy[g4] - dot * ny_
                        vx[g4] = _vtx * hop_et - dot * nx_ * hop_e
                        vy[g4] = _vty * hop_et - dot * ny_ * hop_e
                    else:
                        vx[g4] = (vx[g4] - 2 * dot * nx_) * hop_e
                        vy[g4] = (vy[g4] - 2 * dot * ny_) * hop_e
                    x[g4] = px[weiter]
                    y[g4] = py[weiter] - 2.0
                    hops[g4] -= 1
                    hop_px[g4] = px[weiter]; hop_py[g4] = py[weiter]
                    if bahn_merken:
                        bahnen[g4, s, 0] = px[weiter]
                        bahnen[g4, s, 1] = py[weiter]
                unten = unten & ~np.isin(i, gi)
        for maske, a_ in ((unten, 1), (aus, 3)):
            m = maske & aktiv[i]
            if m.any():
                gi = i[m]
                art[gi] = a_
                ende_vx[gi] = vx[gi]
                ende_vy[gi] = vy[gi]
                ende_x[gi], ende_y[gi] = x1[m], np.minimum(y1[m], bod_i[m])
                aktiv[gi] = False
        t_ende[i[~aktiv[i]]] = (s + 1) * dt

    rest = aktiv
    ende_x[rest], ende_y[rest] = x[rest], y[rest]
    t_ende[np.isnan(t_ende)] = schritte * dt
    if tunnel:
        tm = np.nonzero(art == 1)[0]
        if len(tm):
            px_, py_ = ende_x[tm].astype(np.float64), ende_y[tm].astype(np.float64) + 1.0
            tvx, tvy = ende_vx[tm].copy(), np.abs(ende_vy[tm])
            offen = np.ones(len(tm), bool)
            for s2 in range(int(8.0 / dt)):
                tvy = tvy - ay * dt
                px_ = px_ + tvx * dt
                py_ = py_ + tvy * dt
                xi2 = np.clip(px_.astype(np.int32), 0, W - 1)
                b2 = boden[xi2] + boden_d[tm] if boden_d is not None else boden[xi2]
                raus = offen & (py_ <= b2) & (s2 > 1)
                if raus.any():
                    ende_x[tm[raus]], ende_y[tm[raus]] = px_[raus], b2[raus]
                    ende_vx[tm[raus]] = tvx[raus]
                    offen &= ~raus
                rand = offen & ((px_ < -5) | (px_ > W + 5))
                if rand.any():
                    art[tm[rand]] = 3
                    ende_x[tm[rand]], ende_y[tm[rand]] = px_[rand], py_[rand]
                    offen &= ~rand
                if not offen.any():
                    break
            if offen.any():
                art[tm[offen]] = 3
    _bn = np.zeros(n, np.int16)
    _bb = bonus_bits.copy()
    while _bb.any():
        _bn += (_bb & 1).astype(np.int16)
        _bb >>= 1
    return Ergebnis(winkel, staerke, abpr, ende_x, ende_y, art, getroffen, abpr_vor, bahnen, bonus, ende_vx, p_zahl, mal, loch, kante, ab1_x,
                    ich_x, ich_y, bonus_n=_bn, t_ende=t_ende, ende_vy=ende_vy, t_ab=t_ab, t_ab1=t_ab1, ab1_y=ab1_y,
                    apex_vor=apex_vor if apex_merken else None, apex_nach=apex_nach if apex_merken else None,
                    regen_z=regen_z if regen else None, regen_ich=regen_ich if regen else None,
                    regen_n=(np.array([bin(int(b_)).count("1") for b_ in regen_bits], np.int16) if regen else None))


@dataclass
class Plan:
    winkel: float
    staerke: float
    ziel: int
    bewertung: float
    direkt: bool
    abpraller: int
    robust: int
    bahn: list[tuple[float, float]] = field(default_factory=list)
    dauer: float = 0.0
    extras: str = ""
    ende: tuple | None = None


PERMA_WEG = 390.0
ROLL_WEG = 450
ROLL_STUFE = 28
FLARE_WEG = 110
FLARE_STUFE = 12
GELD_C = 0.555
GELD_KW = 0.104
GELD_G = 22.4
GELD_TD = 4.05
GELD_WX = 3.5
GELD_VT = 80.0
FLARE_UNTER = 50


def _rollen(erg: Ergebnis, feld: Feld, modus: int) -> None:
    """Roller-Waffen: nach dem Aufschlag am Boden weiterrollen lassen (modus 1 = in Flugrichtung, -1 = zurück,
    0 = beide Richtungen, 2 = Leuchtkugel: in Flugrichtung, kurzer Weg). Der Endpunkt wandert in die nächste
    Mulde bzw. bis zum ersten Panzer auf dem Weg."""
    if modus == 6:
        _bo = np.nan_to_num(np.asarray(feld.boden, np.float64), nan=1e5)
        _gl = np.convolve(np.pad(_bo, 6, mode="edge"), np.ones(13) / 13.0, "valid")
        for a in np.nonzero(erg.ende_art == 1)[0]:
            x = int(np.clip(erg.ende_x[a], 12, len(_gl) - 13))
            for _ in range(60):
                li, re_ = _gl[x - 10], _gl[x + 10]
                if max(li, re_) - _gl[x] < 3.5:
                    break
                x = int(np.clip(x + (10 if re_ > li else -10), 12, len(_gl) - 13))
            erg.ende_x[a], erg.ende_y[a] = float(x), float(_bo[x])
        return
    if modus in (4, 5):
        _bo = np.asarray(feld.boden, np.float64)
        _ok = ~np.isnan(_bo)
        if not _ok.any():
            return
        _bo = np.interp(np.arange(len(_bo)), np.nonzero(_ok)[0], _bo[_ok])
        _gl = np.convolve(np.pad(_bo, 5, mode="edge"), np.ones(11) / 11.0, "valid")
        _bogen = np.concatenate(([0.0], np.cumsum(np.hypot(1.0, np.diff(_gl)))))
        _weg = PERMA_WEG * (1.5 if modus == 5 else 1.0)
        for a in np.nonzero(erg.ende_art == 1)[0]:
            x0 = int(np.clip(erg.ende_x[a], 0, len(_gl) - 1))
            if erg.ende_vx[a] >= 0:
                xe = int(np.searchsorted(_bogen, _bogen[x0] + _weg))
            else:
                xe = int(np.searchsorted(_bogen, _bogen[x0] - _weg))
            xe = int(np.clip(xe, 2, len(_gl) - 3))
            erg.ende_x[a], erg.ende_y[a] = float(xe), float(_bo[xe])
        return
    modus_ein = modus
    flare = modus in (2, 3)
    weg_max = FLARE_WEG if flare else ROLL_WEG
    stufe = FLARE_STUFE if flare else ROLL_STUFE
    if flare:
        modus = 1
    boden = feld.boden
    W = len(boden)
    ziele = [(j, zx, zy) for j, (zx, zy) in enumerate(feld.ziele)
             if abs(zy - boden[int(np.clip(zx, 0, W - 1))]) < 45]
    if flare:
        ziele = []
    ziele.append((99, feld.ich[0], feld.ich[1]))
    merk: dict = {}

    def weg(x0: int, d: int):
        r = merk.get((x0, d))
        if r is not None:
            return r
        xs = x0 + d * np.arange(1, weg_max + 1)
        xs = xs[(xs >= 0) & (xs < W)]
        if len(xs) == 0:
            r = (float(x0), float(boden[x0]), -1)
        else:
            h = boden[xs]
            tief = np.maximum.accumulate(np.concatenate(([boden[x0]], h)))[1:]
            zu_hoch = (tief - h) > stufe
            stop = int(np.argmax(zu_hoch)) if zu_hoch.any() else len(xs)
            treffer, t_i = -1, 10 ** 9
            for j, zx, zy in ziele:
                i = (zx - x0) * d - 26
                if (zx - x0) * d > 0 and i <= stop and i < t_i:
                    treffer, t_i = j, max(0, int(i))
            if treffer >= 0:
                xi = int(xs[min(t_i, len(xs) - 1)])
                r = (float(xi), float(boden[xi]), treffer)
            elif stop == 0:
                r = (float(x0), float(boden[x0]), -1)
            else:
                e = int(np.argmax(h[:stop])) if stop < len(xs) else stop - 1
                r = (float(xs[e]), float(h[e]), -1)
        merk[(x0, d)] = r
        return r

    for a in np.nonzero(erg.ende_art == 1)[0]:
        x0 = int(np.clip(erg.ende_x[a], 0, W - 1))
        r = 1 if erg.ende_vx[a] >= 0 else -1
        if flare and modus_ein == 3:
            if abs(boden[min(W - 1, x0 + 6)] - boden[max(0, x0 - 6)]) <= 5.0:
                continue
        if flare:
            _l, _r = boden[max(0, x0 - 6)], boden[min(W - 1, x0 + 6)]
            if abs(_r - _l) > 18.0:
                r = 1 if _r > _l else -1
        wege = [weg(x0, d) for d in ((r,) if modus == 1 else (-r,) if modus == -1 else (r, -r))]
        if flare and abs(wege[0][0] - x0) < 4 and wege[0][2] < 0:
            zur = weg(x0, -r)
            if zur[1] > boden[x0] + 3:
                wege = [zur]
        selbst = [w for w in wege if w[2] == 99]
        gegner = [w for w in wege if 0 <= w[2] < 99]
        w = selbst[0] if selbst else gegner[0] if gegner else wege[0]
        erg.ende_x[a], erg.ende_y[a] = w[0], w[1]
        if w[2] >= 0:
            erg.ende_art[a] = 2
            erg.panzer[a] = w[2]
            erg.erster_abpraller_vor_panzer[a] = erg.abpraller[a] > 0
    if not flare:
        for a in np.nonzero((erg.ende_art == 2) & (erg.panzer >= 0) & (erg.panzer < 99))[0]:
            x0 = int(np.clip(erg.ende_x[a], 0, W - 1))
            r = 1 if erg.ende_vx[a] >= 0 else -1
            for d in ((r,) if modus == 1 else (-r,) if modus == -1 else (r, -r)):
                if weg(x0, d)[2] == 99:
                    erg.panzer[a] = 99
                    break


def _fliegen(feld: Feld, x, y, vx, vy, ax: float, ay: float, ziele, t_max: float = 4.5, dt: float = 0.05,
             frei_bis: float = 0.1):
    """freier Flug vieler Teilkugeln bis Panzer/Boden. -> (t, x, y, art) art 1 Boden, 2 Panzer, 0 Bande/weg"""
    t = np.arange(dt, t_max, dt)[None, :]
    X = x[:, None] + vx[:, None] * t + 0.5 * ax * t * t
    Y = y[:, None] + vy[:, None] * t + 0.5 * ay * t * t
    bod = np.nan_to_num(np.asarray(feld.boden, np.float64), nan=1e5)
    W = len(bod)
    aus = (X < 0) | (X >= W)
    unten = ~aus & (Y >= bod[np.clip(X, 0, W - 1).astype(np.int32)])
    pz = np.zeros(X.shape, bool)
    for zx, zy in ziele:
        pz |= (np.abs(X - zx) < 22.0) & (np.abs(Y - zy) < 22.0)
    bande = np.zeros(X.shape, bool)
    for (kx, ky, kr) in feld.kreise:
        inn = (X - kx) ** 2 + (Y - ky) ** 2 < kr * kr
        bande |= inn != inn[:, :1]
    for (x1, y1, x2, y2) in feld.striche:
        L = max(np.hypot(x2 - x1, y2 - y1), 1e-6)
        nx, ny = -(y2 - y1) / L, (x2 - x1) / L
        s = (X - x1) * nx + (Y - y1) * ny
        u = ((X - x1) * (x2 - x1) + (Y - y1) * (y2 - y1)) / (L * L)
        quer = np.zeros(X.shape, bool)
        quer[:, 1:] = (np.sign(s[:, 1:]) != np.sign(s[:, :-1])) & (u[:, 1:] > -0.03) & (u[:, 1:] < 1.03)
        bande |= quer
    bande &= t > frei_bis
    ende = aus | unten | pz | bande
    i = np.where(ende.any(axis=1), ende.argmax(axis=1), ende.shape[1] - 1)
    r = np.arange(len(x))
    art = np.where(pz[r, i], 2, np.where(bande[r, i] | aus[r, i], 0, np.where(unten[r, i], 1, 0)))
    return t[0, i], X[r, i], Y[r, i], art


def _teilung(erg: Ergebnis, feld: Feld, splash: float, stufen, ax: float, ay: float, ok, punkte, ziel, direkt) -> None:
    """(Schießstand, 6 Einstellungen je Waffe): Spalter/Napalm teilen sich eine FESTE Zeit vor dem Aufschlag
    (Spalter 0,7 s, Kette 1,5/1,0/0,5 s, Napalm ~0,6 s) in gleich schnelle Kugeln, um feste Winkel gedreht. Vom Aufschlag
    der Mutterkugel zurückrechnen, Kinder fliegen lassen und nach dem Anteil treffender Kinder werten."""
    ziele = np.array(feld.ziele, np.float64).reshape(-1, 2)
    if not len(ziele) or erg.ende_vy is None or erg.t_ab is None:
        return
    n = len(erg.winkel)
    sel = ok & ((erg.ende_art == 1) | (erg.ende_art == 2))
    if sel.any():
        dd = np.abs(erg.ende_x[sel, None] - ziele[None, :, 0]).min(axis=1)
        ix = np.nonzero(sel)[0]
        weit = ix[dd > 520.0]
        punkte[weit] = np.minimum(punkte[weit], 5.0)
        ix = ix[dd <= 520.0]
    else:
        return
    if not len(ix):
        return
    tb = np.maximum(0.0, erg.t_ende[ix] - erg.t_ab[ix])
    r = np.minimum(float(stufen[0][0]), tb)
    ex, ey, vxe, vye = erg.ende_x[ix], erg.ende_y[ix], erg.ende_vx[ix], erg.ende_vy[ix]
    x = ex - vxe * r + 0.5 * ax * r * r
    y = ey - vye * r + 0.5 * ay * r * r
    vx, vy = vxe - ax * r, vye - ay * r
    mutter = ix
    for nr, (rest, winkel) in enumerate(stufen):
        if nr:
            tl, _, _, _ = _fliegen(feld, x, y, vx, vy, ax, ay, ziele)
            ts = np.maximum(0.0, tl - float(rest))
            x, y = x + vx * ts + 0.5 * ax * ts * ts, y + vy * ts + 0.5 * ay * ts * ts
            vx, vy = vx + ax * ts, vy + ay * ts
        c, s = np.cos(np.radians(winkel)), np.sin(np.radians(winkel))
        vx, vy = (vx[:, None] * c - vy[:, None] * s).ravel(), (vx[:, None] * s + vy[:, None] * c).ravel()
        m = len(winkel)
        x, y, mutter = np.repeat(x, m), np.repeat(y, m), np.repeat(mutter, m)
    _, lx, ly, art = _fliegen(feld, x, y, vx, vy, ax, ay, ziele)
    d = np.hypot(lx[:, None] - ziele[None, :, 0], ly[:, None] - ziele[None, :, 1])
    dm, dz = d.min(axis=1), d.argmin(axis=1)
    pk = np.where(art == 2, 100.0, np.where((art == 1) & (dm < splash), 60.0 * (1 - dm / max(splash, 1.0)) + 10, 0.0))
    sx = np.broadcast_to(np.asarray(erg.ich_x if erg.ich_x is not None else feld.ich[0], np.float64), (n,))[mutter]
    sy = np.broadcast_to(np.asarray(erg.ich_y if erg.ich_y is not None else feld.ich[1], np.float64), (n,))[mutter]
    ich = (art > 0) & (np.hypot(lx - sx, ly - sy) < max(40.0, splash * 0.8))
    F = len(mutter) // len(ix)
    pk, dz, ich = pk.reshape(-1, F), dz.reshape(-1, F), ich.reshape(-1, F)
    tr = pk >= 10
    b = pk.argmax(axis=1)
    q = np.arange(len(ix))
    best = pk[q, b]
    wert = best * (0.5 + 0.5 * tr.mean(axis=1)) + 12.0 * np.clip(tr.sum(axis=1) - 1, 0, 4)
    neu = np.where(ich.any(axis=1), -50.0, np.where(best >= 10, np.maximum(wert, 10.0), np.minimum(punkte[ix], 5.0)))
    punkte[ix] = neu
    ziel[ix] = dz[q, b]
    direkt[ix] = best >= 100.0


SPRUNG_H = 380.0


def _hopser(erg: Ergebnis, feld: Feld, ay: float, ok, punkte, ziel, direkt) -> None:
    """(Schießstand): Hopser springen nach dem Bodenaufschlag in hohem Bogen genau auf den NÄCHSTEN Gegner
    (35 Schaden aus 95–230 px Entfernung). Jede Landung zählt, wenn der Sprungbogen frei ist."""
    ziele = np.array(feld.ziele, np.float64).reshape(-1, 2)
    ix = np.nonzero(ok & (erg.ende_art == 1))[0]
    if not len(ix) or not len(ziele):
        return
    ex, ey = erg.ende_x[ix].astype(np.float64), erg.ende_y[ix].astype(np.float64)
    d = np.hypot(ex[:, None] - ziele[None, :, 0], ey[:, None] - ziele[None, :, 1])
    z = d.argmin(axis=1)
    zx, zy = ziele[z, 0], ziele[z, 1]
    v0 = np.sqrt(2 * ay * SPRUNG_H)
    fall = np.maximum(0.0, SPRUNG_H + (zy - ey))
    T = v0 / ay + np.sqrt(2 * fall / ay)
    hoch = (ey - zy) < SPRUNG_H - 15.0
    u = np.linspace(0.04, 0.93, 60)[None, :]
    t = T[:, None] * u
    X = ex[:, None] + (zx - ex)[:, None] * u
    Y = ey[:, None] - v0 * t + 0.5 * ay * t * t
    bod = np.nan_to_num(np.asarray(feld.boden, np.float64), nan=1e5)
    frei = hoch & ~(Y > bod[np.clip(X, 0, len(bod) - 1).astype(np.int32)] + 3.0).any(axis=1)
    for (kx, ky, kr) in feld.kreise:
        rr = np.hypot(X - kx, Y - ky)
        frei &= ~((np.abs(rr - kr) < 8.0).any(axis=1) | ((rr < kr).any(axis=1) & (rr >= kr).any(axis=1)))
    for (x1, y1, x2, y2) in feld.striche:
        vx_, vy_ = x2 - x1, y2 - y1
        ll = max(vx_ * vx_ + vy_ * vy_, 1e-6)
        w = np.clip(((X - x1) * vx_ + (Y - y1) * vy_) / ll, 0.0, 1.0)
        frei &= ~(np.hypot(X - (x1 + w * vx_), Y - (y1 + w * vy_)) < 12.0).any(axis=1)
    punkte[ix] = np.where(frei, 85.0 + 10.0 * np.clip(1 - d[np.arange(len(ix)), z] / 600.0, 0, 1), np.minimum(punkte[ix], 8.0))
    ziel[ix] = z
    direkt[ix] = False


def _salve_versetzen(erg, feld, drift: float) -> None:
    """(Recruiter, Schießstand, 17 von 17 Aufnahmen): die Leuchtkugel bleibt richtig liegen, aber die Salve
    vom Bildrand wird vom Wind verweht (~3,0 px je Windpunkt). drift = Versatz in px; Wirkort = Boden dort."""
    if not drift:
        return
    bo = np.nan_to_num(np.asarray(feld.boden, np.float64), nan=1205.0)
    i = np.nonzero((erg.ende_art == 1) & ~np.isnan(erg.ende_x))[0]
    if not len(i):
        return
    nx = np.clip(erg.ende_x[i] + drift, 4.0, len(bo) - 5.0)
    erg.ende_x[i] = nx
    erg.ende_y[i] = bo[nx.astype(np.int64)]


def sterne_treffer(ex, ey, ziele, boden, je_seite: int, ax: float = 0.0):
    """(Wurfstern/Multistern/Ninja, Schießstand): der Stern springt ~50 px hoch und wirft seine Teile waagerecht
    nach links und rechts weg (125 px je Sim-Sekunde, Steiggeschwindigkeit gleichmäßig von +108 bis -77 gestaffelt).
    Liefert die Zahl der Sterne, die jeden Panzer treffen: Feld (Einschläge, Panzer). Am Einschlag selbst passiert nichts."""
    ex = np.asarray(ex, np.float32); ey = np.asarray(ey, np.float32)
    bd = np.nan_to_num(np.asarray(boden, np.float32), nan=1e5)
    zz = np.asarray(ziele, np.float32).reshape(-1, 2)
    erg_ = np.zeros((len(ex), len(zz)), np.int16)
    dt = 0.1
    for ri in (-1.0, 1.0):
        for vy in np.linspace(108.0, -77.0, je_seite):
            lebt = np.ones(len(ex), bool)
            for i in range(1, 46):
                t = i * dt
                x = ex + ri * 125.0 * t + 0.5 * ax * t * t
                y = ey - 50.0 - vy * t + 46.0 * t * t
                d = np.hypot(x[:, None] - zz[None, :, 0], y[:, None] - zz[None, :, 1] + 4.0)
                auf = y >= bd[np.clip(x.astype(np.int32), 0, len(bd) - 1)]
                raus = (x < 0) | (x >= len(bd))
                tr = lebt[:, None] & ~raus[:, None] & ((d < 17.0) | (auf[:, None] & (d < 33.0)))
                erg_ += tr
                lebt &= ~(auf | raus | tr.any(axis=1))
                if not lebt.any():
                    break
    return erg_


def _bewerten(erg: Ergebnis, feld: Feld, splash: float, rollen: int | None = None,
              streu: bool = False, huepfer: int = 0, ring_r: float = 0.0,
              sicher_r: float = 0.0, t_max: float = 0.0,
              nutzlast: bool = False, ab_nah_r: float = 0.0,
              feuerwerk: float = 0.0, pin_drift: float = 0.0, jet: bool = False,
              scheitel_pflicht: bool = False, t_tanz: float = 0.0,
              oben_frei: bool = False, regen: bool = False, teil: tuple = (), hopser: bool = False,
              ax_teil: float = 0.0, ay_teil: float = 92.0, salve_drift: float = 0.0, feger: bool = False, sterne: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Punkte je Kandidat: direkter Treffer nach Abprall > Splash nach Abprall; ohne Abprall = 0 (0 XP)."""
    if rollen is not None and erg.ende_vx is not None:
        _rollen(erg, feld, rollen)
        if rollen == 3:
            rollen = 2
            _salve_versetzen(erg, feld, salve_drift)
    n = len(erg.winkel)
    punkte = np.zeros(n)
    ziel = np.full(n, -1)
    direkt = np.zeros(n, bool)
    ok = (erg.abpraller > 0) if PFLICHT_BANDE else np.ones(n, bool)
    treffer = ok & (erg.ende_art == 2) & (erg.panzer >= 0) & (erg.panzer < 99) & \
        (erg.erster_abpraller_vor_panzer if PFLICHT_BANDE else True)
    punkte[treffer] = 100.0
    ziel[treffer] = erg.panzer[treffer]
    direkt[treffer] = True
    ziele = np.array(feld.ziele, np.float64).reshape(-1, 2)
    if len(ziele):
        boden = ok & (erg.ende_art == 1)
        if boden.any():
            d = np.hypot(erg.ende_x[boden, None] - ziele[None, :, 0], erg.ende_y[boden, None] - ziele[None, :, 1])
            if rollen == 2:
                unter = (erg.ende_y[boden, None] - ziele[None, :, 1]) > FLARE_UNTER
                _ueber350 = (ziele[None, :, 1] - erg.ende_y[boden, None]) > 45.0
                _dx350 = erg.ende_x[boden, None] - ziele[None, :, 0]
                _dy350 = erg.ende_y[boden, None] - ziele[None, :, 1]
                d = np.where(unter, 1e4, np.where(_ueber350, np.hypot(_dx350, _dy350), np.abs(_dx350)))
                if oben_frei and (feld.striche or feld.kreise):
                    _ex = erg.ende_x[boden]
                    _ey = erg.ende_y[boden]
                    _ged = np.zeros(len(_ex), bool)
                    for (_x1, _y1, _x2, _y2) in feld.striche:
                        _lo, _hi = min(_x1, _x2) - 8.0, max(_x1, _x2) + 8.0
                        _u = np.clip((_ex - _x1) / (_x2 - _x1), 0.0, 1.0) if abs(_x2 - _x1) > 1e-6 else np.zeros(len(_ex))
                        _sy = _y1 + _u * (_y2 - _y1)
                        _ged |= (_ex >= _lo) & (_ex <= _hi) & (_sy < _ey - 15.0)
                    for (_kx, _ky, _kr) in feld.kreise:
                        _ged |= (np.abs(_ex - _kx) < _kr + 5.0) & (_ky + _kr < _ey - 15.0)
                    d = np.where(_ged[:, None], 1e4, d)
                    from . import schaden as _sch
                    _zu = np.array([_sch.himmel_frei(feld, _g[0], _g[1]) < 0.6 for _g in ziele])
                    d = np.where(_zu[None, :], 1e4, d)
            dm = d.min(axis=1)
            nah = dm < splash
            idx = np.nonzero(boden)[0][nah]
            punkte[idx] = 60.0 * (1 - dm[nah] / splash) + 10
            ziel[idx] = np.argmin(d[nah], axis=1)
            fern = ~nah
            idf = np.nonzero(boden)[0][fern]
            punkte[idf] = np.maximum(0.5, 8.0 * (1 - dm[fern] / 900.0))
            ziel[idf] = np.argmin(d[fern], axis=1)
    if ring_r > 0 and len(ziele):
        lan = ok & ((erg.ende_art == 1) | (erg.ende_art == 2))
        punkte[lan] = 0.0
        ziel[lan] = -1
        direkt[:] = False
        if lan.any():
            d = np.hypot(erg.ende_x[lan, None] - ziele[None, :, 0], erg.ende_y[lan, None] - ziele[None, :, 1])
            dr = np.abs(d - ring_r)
            dm = dr.min(axis=1)
            band = 45.0
            idx = np.nonzero(lan)[0]
            nah = dm < band
            punkte[idx[nah]] = 60.0 * (1 - dm[nah] / band) + 30
            ziel[idx] = np.argmin(dr, axis=1)
            punkte[idx[~nah]] = np.maximum(0.5, 8.0 * (1 - dm[~nah] / 900.0))
    if feger and len(ziele):
        lan = np.nonzero(ok & ((erg.ende_art == 1) | (erg.ende_art == 2)))[0]
        direkt[:] = False
        if len(lan):
            _ixf = np.broadcast_to(np.asarray(erg.ich_x if erg.ich_x is not None else feld.ich[0], np.float64), (n,))[lan]
            _iyf = np.broadcast_to(np.asarray(erg.ich_y if erg.ich_y is not None else feld.ich[1], np.float64), (n,))[lan]
            px = np.concatenate([np.broadcast_to(ziele[None, :, 0], (len(lan), len(ziele))), _ixf[:, None]], axis=1)
            py = np.concatenate([np.broadcast_to(ziele[None, :, 1], (len(lan), len(ziele))), _iyf[:, None]], axis=1)
            ddx = px - erg.ende_x[lan, None]
            hoehe = np.abs(py - erg.ende_y[lan, None]) <= 22.0
            zb = np.asarray(feld.ziel_bonus, np.float64) if len(feld.ziel_bonus or []) == len(ziele) else np.zeros(len(ziele))
            pk = np.zeros(len(lan))
            zi = np.full(len(lan), -1)
            zw = np.full(len(lan), -1.0)
            ich_ = np.zeros(len(lan), bool)
            for ri_ in (-1.0, 1.0):
                weit_ = np.where(hoehe & (ddx * ri_ > 16.0), np.abs(ddx), np.inf)
                k1 = np.argmin(weit_, axis=1)
                hat_ = np.isfinite(weit_[np.arange(len(lan)), k1])
                feind = hat_ & (k1 < len(ziele))
                ich_ |= hat_ & (k1 == len(ziele))
                pk[feind] += 50.0
                wz = np.where(feind, zb[np.minimum(k1, len(ziele) - 1)], -1.0)
                bes = wz > zw
                zi[bes] = k1[bes]
                zw[bes] = wz[bes]
            dmf = np.hypot(ddx[:, :-1], py[:, :-1] - erg.ende_y[lan, None]).min(axis=1)
            pk = np.where(pk > 0, pk, np.maximum(0.5, 8.0 * (1 - dmf / 900.0)))
            punkte[lan] = np.where(ich_, -50.0, pk)
            ziel[lan] = np.where(zi >= 0, zi, np.argmin(np.abs(ddx[:, :-1]), axis=1))
    if sterne and len(ziele):
        lan = np.nonzero(ok & ((erg.ende_art == 1) | (erg.ende_art == 2)))[0]
        direkt[:] = False
        if len(lan):
            _ixs = np.broadcast_to(np.asarray(erg.ich_x if erg.ich_x is not None else feld.ich[0], np.float64), (n,))[lan]
            _iys = np.broadcast_to(np.asarray(erg.ich_y if erg.ich_y is not None else feld.ich[1], np.float64), (n,))[lan]
            _exs, _eys = erg.ende_x[lan].astype(np.float64), erg.ende_y[lan].astype(np.float64)
            _das = np.hypot(_exs[:, None] - ziele[None, :, 0], _eys[:, None] - ziele[None, :, 1])
            pks = np.maximum(0.5, 8.0 * (1 - _das.min(axis=1) / 900.0))
            zis = np.argmin(_das, axis=1)
            zbs = np.asarray(feld.ziel_bonus, np.float64) if len(feld.ziel_bonus or []) == len(ziele) else np.zeros(len(ziele))
            nahs = np.nonzero(_das.min(axis=1) < 480.0)[0]
            if len(nahs):
                _q = np.round(np.stack([_exs[nahs], _eys[nahs]], 1) / 6.0).astype(np.int64)
                _u, _inv = np.unique(_q, axis=0, return_inverse=True)
                _inv = np.asarray(_inv).reshape(-1)
                _mx, _my = float(np.median(_ixs)), float(np.median(_iys))
                _tz = sterne_treffer(_u[:, 0] * 6.0, _u[:, 1] * 6.0, np.vstack([ziele, [[_mx, _my]]]), feld.boden, int(sterne), ax_teil)[_inv]
                _tg = _tz[:, :-1]
                _wert = np.where(_tg > 0, 25.0 + 20.0 * np.minimum(_tg, 4), 0.0)
                _ges = _wert.max(axis=1) + 0.25 * (_wert.sum(axis=1) - _wert.max(axis=1))
                _trf = _ges > 0
                pks[nahs[_trf]] = _ges[_trf]
                zis[nahs[_trf]] = np.argmax(_wert[_trf] + np.where(_tg[_trf] > 0, zbs[None, :], 0.0), axis=1)
                pks[nahs[_tz[:, -1] > 0]] = -50.0
            punkte[lan] = pks
            ziel[lan] = zis
    if nutzlast and erg.apex_nach is not None and len(ziele):
        _ix = erg.ich_x if erg.ich_x is not None else feld.ich[0]
        _iy = erg.ich_y if erg.ich_y is not None else feld.ich[1]
        _bd = np.asarray(feld.boden, np.float64)
        _W = len(_bd)
        best = np.zeros(n)
        bz = np.full(n, -1)
        selbst = np.zeros(n, bool)
        for _ap in ([erg.apex_nach] if PFLICHT_BANDE else [erg.apex_nach, erg.apex_vor]):
            _ax, _ay = _ap[:, 0], _ap[:, 1]
            g = ~np.isnan(_ax) & (_ax >= 0) & (_ax < _W)
            if not g.any():
                continue
            gx = np.clip(np.nan_to_num(_ax, nan=0.0).astype(int), 0, _W - 1)
            gy = np.nan_to_num(_bd[gx], nan=1e4)
            unter = ziele[None, :, 1] > _ay[:, None]
            dx = np.abs(_ax[:, None] - ziele[None, :, 0])
            dd = np.where(unter, np.hypot(dx, gy[:, None] - ziele[None, :, 1]), 1e4)
            pts = np.where(unter & (dx < 22.0), 100.0, np.where(dd < splash, 60.0 * (1 - dd / max(splash, 1.0)) + 10, 0.0))
            pm = np.where(g, pts.max(axis=1), 0.0)
            arg = pts.argmax(axis=1)
            bes = pm > best
            best[bes], bz[bes] = pm[bes], arg[bes]
            selbst |= g & (np.hypot(_ax - _ix, gy - _iy) < max(splash, 60.0))
        p_schuss = np.where(punkte >= 10, punkte * 0.35, punkte)
        nimm = best >= np.maximum(p_schuss, 10.0)
        punkte = np.where(nimm, best, p_schuss)
        ziel = np.where(nimm, bz, ziel)
        direkt = np.where(nimm, best >= 100.0, False)
        punkte[selbst] = np.minimum(punkte[selbst], -50.0)
    if teil:
        _teilung(erg, feld, splash, teil, ax_teil, ay_teil, ok, punkte, ziel, direkt)
    if hopser:
        _hopser(erg, feld, ay_teil, ok, punkte, ziel, direkt)
    if regen and erg.regen_z is not None and len(ziele):
        _pr = np.where(erg.regen_z >= 0, 72.0 + 9.0 * np.clip(erg.regen_n - 1, 0, 3), 0.0)
        _nimm = _pr > punkte
        punkte = np.where(_nimm, _pr, punkte)
        ziel = np.where(_nimm, erg.regen_z, ziel)
        direkt = np.where(_nimm, False, direkt)
        punkte = np.where(erg.regen_ich, np.minimum(punkte, -50.0), punkte)
    if pin_drift != 0.0 and len(ziele):
        fl = ok & ((erg.ende_art == 1) | (erg.ende_art == 2))
        if fl.any():
            idx = np.nonzero(fl)[0]
            _ixa = np.broadcast_to(np.asarray(erg.ich_x if erg.ich_x is not None else feld.ich[0], np.float64), (n,))[idx]
            _iy = np.broadcast_to(np.asarray(erg.ich_y if erg.ich_y is not None else feld.ich[1], np.float64), (n,))[idx]
            ex = erg.ende_x[idx].astype(np.float64)
            ey = erg.ende_y[idx].astype(np.float64)
            bod = np.asarray(feld.boden, np.float64)
            W_ = len(bod)
            ys = np.arange(0.0, float(np.nanmax(ey)) + 9.0, 8.0)[None, :]
            xs = ex[:, None] + pin_drift * ys
            xi_ = np.clip(xs.astype(np.int64), 0, W_ - 1)
            auf = (bod[xi_] <= ys) & (ys <= ey[:, None] + 8.0)
            hat = auf.any(axis=1)
            k_ = np.argmax(auf, axis=1)
            px = np.where(hat, xs[np.arange(len(idx)), k_], ex + pin_drift * ey)
            py = np.where(hat, ys[0, k_], ey)
            dz = np.where(np.abs(py[:, None] - ziele[None, :, 1]) <= 50.0,
                          np.abs(px[:, None] - ziele[None, :, 0]), 1e4)
            if oben_frei and (feld.striche or feld.kreise):
                _vor = ys < (py[:, None] - 12.0)
                _ged = np.zeros(len(idx), bool)
                for (_x1, _y1, _x2, _y2) in feld.striche:
                    _vx, _vy = _x2 - _x1, _y2 - _y1
                    _ll = max(_vx * _vx + _vy * _vy, 1e-6)
                    _u = np.clip(((xs - _x1) * _vx + (ys - _y1) * _vy) / _ll, 0.0, 1.0)
                    _ged |= ((np.hypot(xs - (_x1 + _u * _vx), ys - (_y1 + _u * _vy)) < 7.0) & _vor).any(axis=1)
                for (_kx, _ky, _kr) in feld.kreise:
                    _ged |= ((np.abs(np.hypot(xs - _kx, ys - _ky) - _kr) < 6.0) & _vor).any(axis=1)
                dz = np.where(_ged[:, None], 1e4, dz)
            dm = dz.min(axis=1)
            nah = dm < splash
            punkte[idx] = np.where(nah, 60.0 * (1 - dm / splash) + 30.0, np.maximum(0.5, 8.0 * (1 - dm / 900.0)))
            ziel[idx] = np.argmin(dz, axis=1)
            direkt[idx] = False
            sel = (np.abs(px - _ixa) < 60.0) & (np.abs(py - _iy) < 60.0)
            punkte[idx[sel]] = -50.0
    if feuerwerk > 0 and erg.apex_vor is not None and erg.apex_nach is not None and len(ziele):
        _ix = erg.ich_x if erg.ich_x is not None else feld.ich[0]
        _vor = ~np.isnan(erg.apex_vor[:, 0])
        bx = np.where(_vor, erg.apex_vor[:, 0], erg.apex_nach[:, 0])
        by = np.where(_vor, erg.apex_vor[:, 1], erg.apex_nach[:, 1])
        g = ~np.isnan(bx)
        _bx = np.nan_to_num(bx, nan=-1e5)
        _by = np.nan_to_num(by, nan=-1e5)
        dx = np.abs(_bx[:, None] - ziele[None, :, 0])
        dd = np.where(ziele[None, :, 1] > _by[:, None], dx, 1e4)
        dm = dd.min(axis=1)
        pts = np.where(g & (dm < feuerwerk), 60.0 * (1 - dm / feuerwerk) + 20.0, 0.0)
        if PFLICHT_BANDE:
            pts = np.where(_vor, 0.0, pts)
        punkte = pts
        ziel = np.where(pts > 0, dd.argmin(axis=1), -1)
        direkt = np.zeros(n, bool)
        punkte[g & (np.abs(_bx - _ix) < 200.0)] = -50.0
        punkte[~g] = 0.0
    if scheitel_pflicht and PFLICHT_BANDE and erg.apex_vor is not None:
        punkte = np.where(~np.isnan(erg.apex_vor[:, 0]) & (punkte > 0), 0.0, punkte)
    if jet and erg.apex_vor is not None and erg.apex_nach is not None and len(ziele):
        _vor = ~np.isnan(erg.apex_vor[:, 0])
        _nach = ~np.isnan(erg.apex_nach[:, 0])
        _nb = _nach if PFLICHT_BANDE else np.zeros(n, bool)
        bx = np.where(_nb, erg.apex_nach[:, 0], np.where(_vor, erg.apex_vor[:, 0], erg.apex_nach[:, 0]))
        by = np.where(_nb, erg.apex_nach[:, 1], np.where(_vor, erg.apex_vor[:, 1], erg.apex_nach[:, 1]))
        _kipp = np.zeros(n, bool)
        if PFLICHT_BANDE and erg.ab1_x is not None and erg.ab1_y is not None:
            _kipp = ~_vor & ~_nach & ~np.isnan(erg.ab1_x) & ~np.isnan(erg.ab1_y)
            bx = np.where(_kipp, erg.ab1_x, bx)
            by = np.where(_kipp, erg.ab1_y, by)
        g = ~np.isnan(bx)
        _bx = np.nan_to_num(bx, nan=-1e5)
        _by = np.nan_to_num(by, nan=-1e5)
        dd = np.hypot(_bx[:, None] - ziele[None, :, 0], _by[:, None] - ziele[None, :, 1])
        zi = dd.argmin(axis=1)
        zx, zy = ziele[zi, 0], ziele[zi, 1] - 10.0
        tt = np.linspace(0.04, 0.95, 64)[None, :]
        sx = _bx[:, None] + (zx - _bx)[:, None] * tt
        sy = _by[:, None] + (zy - _by)[:, None] * tt
        _bd = np.nan_to_num(np.asarray(feld.boden, np.float64), nan=1e5)
        _fern = ((1.0 - tt) * np.hypot(zx - _bx, zy - _by)[:, None]) > 80.0
        frei = ~(sy > _bd[np.clip(sx.astype(np.int64), 0, len(_bd) - 1)] + np.where(_fern, -12.0, 3.0)).any(axis=1)
        for (kx, ky, kr) in feld.kreise:
            rr = np.hypot(sx - kx, sy - ky)
            frei &= ~(((rr < kr + 5.0) & (rr > kr - 5.0)).any(axis=1) | ((rr < kr).any(axis=1) & (rr >= kr).any(axis=1)))
        for (x1, y1, x2, y2) in feld.striche:
            vx_, vy_ = x2 - x1, y2 - y1
            ll = max(vx_ * vx_ + vy_ * vy_, 1e-6)
            u = np.clip(((sx - x1) * vx_ + (sy - y1) * vy_) / ll, 0.0, 1.0)
            frei &= ~(np.hypot(sx - (x1 + u * vx_), sy - (y1 + u * vy_)) < 6.0).any(axis=1)
        pts = np.where(g & frei, 90.0, 0.0)
        if PFLICHT_BANDE:
            pts = np.where((_nb | _kipp) & ok, pts, 0.0)
            if erg.ab1_x is not None:
                _W = float(len(feld.boden))
                _ri = np.sign(np.nan_to_num(erg.apex_nach[:, 0] - erg.ab1_x))
                _platz = np.where(_ri >= 0, _W - _bx, _bx)
                pts = np.where(_nb & (_platz < JET_PLATZ), 0.0, pts)
            pts = np.where(_vor, 0.0, pts)
            punkte = np.where(_vor & (punkte > 0), 0.0, punkte)
        if PFLICHT_BANDE:
            punkte = np.where(_nb & (punkte > 0), 0.0, punkte)
        else:
            punkte = np.where(punkte > 0, punkte * 0.5, punkte)
        nimm = pts > punkte
        punkte = np.where(nimm, pts, punkte)
        ziel = np.where(nimm, zi, ziel)
        direkt = np.where(nimm, False, direkt)
    _gross = splash >= 110.0 and ring_r <= 0 and not nutzlast and rollen != 2 and feuerwerk <= 0 and not jet
    if _gross and len(ziele):
        lan = ok & ((erg.ende_art == 1) | (erg.ende_art == 2))
        if lan.any():
            _kr = 0.8 * splash
            _d = np.nan_to_num(np.hypot(erg.ende_x[lan, None] - ziele[None, :, 0],
                                        erg.ende_y[lan, None] - ziele[None, :, 1]), nan=1e9)
            _dir = (erg.ende_art[lan] == 2) & (erg.panzer[lan] >= 0) & (erg.panzer[lan] < len(ziele))
            _pi = np.where(_dir, erg.panzer[lan], 0)
            _d[np.nonzero(_dir)[0], _pi[_dir]] = 0.0
            _in = _d < _kr
            _sum = np.where(_in, 100.0 - 40.0 * _d / _kr, 0.0).sum(axis=1)
            _idx = np.nonzero(lan)[0]
            _neu = _sum > punkte[_idx]
            punkte[_idx[_neu]] = _sum[_neu]
            ziel[_idx[_neu]] = np.argmin(_d[_neu], axis=1)
    if t_max > 0 and erg.t_ende is not None:
        _t = erg.t_ende
        _f = np.where(_t <= t_max, np.clip(_t / t_max, 0.15, 1.0), 0.01)
        h = punkte >= 10
        punkte[h] = np.maximum(punkte[h] * _f[h], 1.0)
    if t_tanz > 0 and erg.t_ende is not None:
        punkte = np.where((erg.t_ende > t_tanz) & (punkte > 0), punkte * 0.2, punkte)
    bon = erg.bonus.copy() if erg.bonus is not None else np.zeros(n, bool)
    if len(feld.bonus):
        bp = np.array(feld.bonus, np.float64).reshape(-1, 2)
        db = np.hypot(erg.ende_x[:, None] - bp[None, :, 0], erg.ende_y[:, None] - bp[None, :, 1]).min(axis=1)
        bon |= np.nan_to_num(db, nan=1e9) < max(35.0, 0.7 * splash)
    bon &= ok
    treffer0 = punkte >= 10
    if bon.any():
        _anz = np.maximum(erg.bonus_n if erg.bonus_n is not None else 0, 1)[bon]
        punkte[bon] = np.where(treffer0[bon], punkte[bon] + 40.0 * _anz, np.maximum(punkte[bon], min(feld.kiste_wert, 9.0)))
    if erg.mal is not None:
        t = erg.mal & ok & treffer0
        punkte[t] += 60
    if erg.portal is not None:
        t = (erg.portal > 0) & ok
        punkte[t] = np.where(treffer0[t], punkte[t] + 40.0 * np.minimum(erg.portal[t], 2), np.maximum(punkte[t], 9.0))
    if erg.loch is not None and erg.loch.any():
        t = erg.loch & ok & treffer0
        punkte[t] += 0
    if feld.ziel_bonus and len(feld.ziel_bonus) == len(feld.ziele):
        _zb = np.asarray(feld.ziel_bonus, np.float64)
        t = treffer0 & (ziel >= 0) & (ziel < len(_zb))
        punkte[t] += _zb[ziel[t]]
    if len(ziele) > 1 and not _gross:
        _dz = np.nan_to_num(np.hypot(erg.ende_x[:, None] - ziele[None, :, 0],
                                     erg.ende_y[:, None] - ziele[None, :, 1]), nan=1e9)
        _nw = _dz < 0.75 * splash
        _zi = (ziel >= 0) & (ziel < len(ziele))
        _nw[np.nonzero(_zi)[0], ziel[_zi]] = False
        _anz = np.minimum(_nw.sum(axis=1), 3)
        t = treffer0 & (_anz > 0)
        punkte[t] += 35.0 * _anz[t]
    if erg.kante is not None and erg.kante.any():
        punkte[erg.kante] = np.where(punkte[erg.kante] > 0, punkte[erg.kante] * 0.4, punkte[erg.kante])
    ix = erg.ich_x if erg.ich_x is not None else feld.ich[0]
    iy = erg.ich_y if erg.ich_y is not None else feld.ich[1]
    de = np.hypot(erg.ende_x - ix, erg.ende_y - iy)
    punkte[(de < max(splash * 1.15 + 25.0, 110.0)) | (erg.panzer == 99)] = -50
    if streu:
        punkte[de < 260.0] = -50
    if ring_r > 0:
        punkte[np.abs(de - ring_r) < 80.0] = -50
    if sicher_r > 0:
        punkte[de < sicher_r] = -50
    if huepfer > 1 and erg.ende_vx is not None:
        ri = np.sign(erg.ende_vx)
        weg = (ix - erg.ende_x) * ri
        gef = (erg.ende_art != 3) & (weg > -60) & (weg < 400.0 * (huepfer - 1))
        punkte[gef] = np.minimum(punkte[gef], -50)
    if streu and erg.ab1_x is not None:
        nah1 = np.abs(erg.ab1_x - ix) < 180.0
        punkte[nah1] = np.minimum(punkte[nah1], -50)
    if ab_nah_r > 0 and erg.ab1_x is not None:
        nah2 = np.abs(erg.ab1_x - ix) < ab_nah_r
        punkte[nah2] = np.minimum(punkte[nah2], -50)
    if erg.ab1_x is not None:
        nah3 = (np.abs(erg.ab1_x - ix) < 120.0) & (punkte > 60)
        punkte[nah3] = 60.0
    if erg.ende_vx is not None:
        zur = (erg.abpraller >= 2) & (punkte > 70) & (np.sign(erg.ende_vx) == np.sign(ix - erg.ende_x)) & \
            (np.abs(ix - erg.ende_x) < 700.0)
        punkte[zur] = 70.0
    nur_b = (punkte > 0) & (punkte < 10)
    punkte[nur_b & (de < 300)] = 1
    punkte[nur_b & ((erg.ende_art == 3) | (erg.ende_art == 0)) & ~bon] = 0.0
    return punkte, ziel, direkt


def zielen(feld: Feld, k: Konstanten, wind: float, splash: float = 70.0, zeit_max: float = 6.0, tunnel: bool = False,
           schwerkraft: float = 1.0, wind_faktor: float = 1.0, nur_ziel: int | None = None,
           rollen: int | None = None, gruendlich: bool = False, streu: bool = False,
           schweben_s: float = 0.0, huepfer: int = 0, ring_r: float = 0.0,
           lock_r: float = 0.0, apex_g: float = 1.0, bumerang: bool = False, lock_x: float = 0.0,
           sicher_r: float = 0.0, durch_boden: bool = False, geld_px: float = 0.0,
           faecher: tuple = (), boden_hops: int = 0, hop_splash: float = 40.0,
           hop_e: float = HOP_E, hop_knall: bool = True, hop_rand: bool = False, hop_et: float = 0.0,
           t_max: float = 0.0, nutzlast: bool = False, ab_nah_r: float = 0.0,
           feuerwerk: float = 0.0, pin_drift: float = 0.0, jet: bool = False,
           buendel45: float = 0.0, scheitel_pflicht: bool = False, lenk=None, sperr: tuple = (), hop_alle: bool = False, t_tanz: float = 0.0,
           oben_frei: bool = False, treff_r: float = 0.0, mitte: bool = True,
           regen: bool = False, teil: tuple = (), hopser: bool = False, salve_drift: float = 0.0, feger: bool = False, zufall: bool = False, sterne: int = 0) -> Plan | None:
    """Grob-Raster (2° x 2) -> beste Bereiche fein nachrechnen. Wählt den robustesten Treffer.
    faecher: Kugeln einer Mehrfach-Waffe als (Winkel-Versatz °, Stärke-Faktor); erste = Mitte."""
    t0 = time.time()
    import functools
    simulieren = functools.partial(_simulieren, lenk=lenk, sperr=sperr, hop_alle=hop_alle, max_zeit=(34.0 if hop_alle else 14.0), lock_r=lock_r, apex_g=apex_g, bumerang=bumerang, lock_x=lock_x,
                                   durch_boden=durch_boden, geld_px=geld_px,
                                   boden_hops=boden_hops, hop_splash=hop_splash, hop_e=hop_e, hop_et=hop_et,
                                   hop_knall=hop_knall, hop_rand=hop_rand,
                                   panzer_aus=(rollen in (2, 3, 4, 5, 6)), tunnel=bool(tunnel), treff_r=float(treff_r), regen=bool(regen),
                                   apex_merken=bool(nutzlast or feuerwerk > 0 or jet or scheitel_pflicht))
    _bewerten = functools.partial(globals()["_bewerten"], t_max=float(t_max), nutzlast=bool(nutzlast),
                                  ab_nah_r=float(ab_nah_r), feuerwerk=float(feuerwerk),
                                  pin_drift=float(pin_drift), jet=bool(jet),
                                  scheitel_pflicht=bool(scheitel_pflicht), t_tanz=float(t_tanz),
                                  oben_frei=bool(oben_frei), regen=bool(regen), teil=tuple(teil or ()), hopser=bool(hopser),
                                  salve_drift=float(salve_drift), feger=bool(feger), sterne=int(sterne),
                                  ax_teil=float(wind) * k.k_w * wind_faktor, ay_teil=float(k.g * schwerkraft))
    faecher = tuple(faecher or ())
    faecher = tuple((float(fc[0]), float(fc[1]), float(fc[2]) if len(fc) > 2 else 0.0) for fc in faecher)
    if faecher and faecher[0] != (0.0, 1.0, 0.0):
        faecher = ((0.0, 1.0, 0.0),) + tuple(fc for fc in faecher if fc != (0.0, 1.0, 0.0))
    if teil and PFLICHT_BANDE and TEIL_VOR_BANDE:
        import dataclasses as _dct
        _sim_roh = simulieren
        _t_teil = float(teil[0][0])

        def simulieren(feld_, k_, w_, s_, wind_, **kw_):
            e_ = _sim_roh(feld_, k_, w_, s_, wind_, **kw_)
            if (feld_.striche or feld_.kreise) and e_.t_ab1 is not None:
                ef_ = _sim_roh(_dct.replace(feld_, striche=[], kreise=[]), k_, w_, s_, wind_, **{**kw_, "boden_hops": 0})
                vor = (e_.abpraller > 0) & np.isfinite(e_.t_ab1) & (ef_.t_ende - np.nan_to_num(e_.t_ab1) < _t_teil)
                if vor.any():
                    e_.abpraller = np.where(vor, 0, e_.abpraller)
            return e_
    _sim1 = simulieren

    def _kombi(P, Z, D):
        """Fächer-Wertung je Kandidat aus (F, n)-Werten der einzelnen Kugeln."""
        if not mitte and P.shape[0] > 1:
            P, Z, D = P[1:], Z[1:], D[1:]
        tr = P >= 10
        b_ = np.argmax(P, axis=0)
        cols = np.arange(P.shape[1])
        _ant = tr.sum(axis=0) / max(1, P.shape[0])
        if zufall and P.shape[0] >= 4:
            _fs = np.array([fc[1] for fc in (faecher if mitte else faecher[1:])])
            _gw = np.where((_fs >= _fs.max() - 1e-9) | (_fs <= _fs.min() + 1e-9), 0.4, 1.0)
            b_ = np.argmax(P * _gw[:, None], axis=0)
            P = np.where(P > 0, P * _gw[:, None], P)
        p_ = P[b_, cols] * (0.5 + 0.5 * _ant) + 15.0 * np.clip(tr.sum(axis=0) - 1, 0, 4)
        p_ = np.where((P < 0).any(axis=0), -50.0, p_)
        return p_, Z[b_, cols], D[b_, cols]

    def _sim_bew(w_, s_, **kw):
        """simulieren + _bewerten; mit Fächer alle Kugeln in EINEM Aufruf, Ergebnis der Mitte für Extras/Bahn."""
        if not faecher:
            e_ = _sim1(feld, k, w_, s_, wind, **kw)
            return (e_,) + tuple(_bewerten(e_, feld, splash, rollen, streu, huepfer, ring_r, sicher_r))
        n_ = len(w_)
        F_ = len(faecher)
        w2 = np.concatenate([w_ + dw for dw, _, _ in faecher])
        s2 = np.clip(np.concatenate([s_ * fs for _, fs, _ in faecher]), 1.0, 100.0)
        kw2 = {}
        for key, val in kw.items():
            if isinstance(val, np.ndarray) and len(val) == n_:
                kw2[key] = np.tile(val, F_)
            elif isinstance(val, tuple) and len(val) == 2 and isinstance(val[0], np.ndarray):
                kw2[key] = (np.tile(val[0], F_), np.tile(val[1], F_))
            else:
                kw2[key] = val
        if any(dy_ for _, _, dy_ in faecher):
            _dy = np.repeat([dy_ for _, _, dy_ in faecher], n_)
            _sxy = kw2.get("start_xy")
            kw2["start_xy"] = ((_sxy[0], _sxy[1] + _dy) if _sxy is not None else
                               (np.full(F_ * n_, float(feld.ich[0])), float(feld.ich[1]) + _dy))
        e_ = _sim1(feld, k, w2, s2, wind, **kw2)
        P, Z, D = _bewerten(e_, feld, splash, rollen, streu, huepfer, ring_r, sicher_r)
        p_, z_, d_ = _kombi(P.reshape(F_, n_), Z.reshape(F_, n_), D.reshape(F_, n_))
        import dataclasses as _dc
        mitte = {}
        for fl in _dc.fields(e_):
            v = getattr(e_, fl.name)
            mitte[fl.name] = v[:n_] if isinstance(v, np.ndarray) and len(v) == F_ * n_ else v
        return Ergebnis(**mitte), p_, z_, d_
    schritt = 1.0 if gruendlich else 2.0
    _w0, _w1 = (-60, 241) if schwerkraft == 0 and not geld_px else (9, 172)
    W, S = np.meshgrid(np.arange(_w0, _w1, schritt), np.arange(10, 101, schritt), indexing="ij")
    erg = simulieren(feld, k, W.ravel(), S.ravel(), wind, schwerkraft=schwerkraft, wind_faktor=wind_faktor,
                     schweben_s=schweben_s)
    p, z, d = _bewerten(erg, feld, splash, rollen, streu, huepfer, ring_r, sicher_r)
    if any(dy_ for _, _, dy_ in faecher):
        _, p, z, d = _sim_bew(W.ravel(), S.ravel(), schwerkraft=schwerkraft, wind_faktor=wind_faktor,
                              schweben_s=schweben_s)
    elif faecher:
        P0, Z0, D0 = p.reshape(W.shape), z.reshape(W.shape), d.reshape(W.shape)
        iw, is_ = np.meshgrid(np.arange(W.shape[0]), np.arange(W.shape[1]), indexing="ij")
        Pl, Zl, Dl = [], [], []
        for dw, fs, _ in faecher:
            jw = iw + int(round(dw / schritt))
            js = np.rint((S * fs - 10.0) / schritt).astype(int)
            gueltig = (jw >= 0) & (jw < W.shape[0]) & (js >= 0) & (js < W.shape[1])
            jw_, js_ = np.clip(jw, 0, W.shape[0] - 1), np.clip(js, 0, W.shape[1] - 1)
            Pl.append(np.where(gueltig, P0[jw_, js_], 0.0).ravel())
            Zl.append(np.where(gueltig, Z0[jw_, js_], -1).ravel())
            Dl.append(np.where(gueltig, D0[jw_, js_], False).ravel())
        p, z, d = _kombi(np.array(Pl), np.array(Zl), np.array(Dl))
    if nur_ziel is not None:
        p[z != nur_ziel] = np.minimum(p[z != nur_ziel], 0)
    raster = p.reshape(W.shape)
    if raster.max() <= 0:
        return None
    pos = (raster >= 10).astype(np.float64)
    pad = np.pad(pos, 1)
    nachbarn = sum(pad[1 + a:1 + a + raster.shape[0], 1 + b:1 + b + raster.shape[1]]
                   for a in (-1, 0, 1) for b in (-1, 0, 1))
    wert = raster + 8 * nachbarn
    if buendel45 > 0:
        _dv = np.minimum(np.abs(W - 45.0), np.abs(W - 135.0))
        wert = np.where(raster > 0, np.maximum(1.0, wert - buendel45 * np.minimum(1.0, _dv / 45.0)), wert)
    anz_k = 44 if gruendlich else 10
    reihe = np.argsort(-wert.ravel())
    reihe = reihe[wert.ravel()[reihe] > 0][:3000]
    kandidaten = list(reihe[:(24 if gruendlich else 6)])
    _rw, _rf = wert.ravel(), raster.ravel()
    _extra = []
    for _m, _n in ((erg.mal, (10, 5)), ((erg.portal > 0) if erg.portal is not None else None, (6, 3)),
                   ((erg.abpraller > 0) if BANDEN_BONUS > 0 and not PFLICHT_BANDE else None, (0, 3)),
                   (erg.bonus, (5, 2))):
        if _m is None or not _m.any():
            continue
        _m = np.asarray(_m, bool) & (_rf >= 10)
        _ix = np.nonzero(_m)[0]
        _gew = []
        for c in _ix[np.argsort(-_rw[_ix])]:
            if len(_gew) >= (_n[0] if gruendlich else _n[1]):
                break
            if all(abs(W.ravel()[c] - W.ravel()[q]) >= 3 or abs(S.ravel()[c] - S.ravel()[q]) >= 3 for q in _gew):
                _gew.append(c)
        _extra += _gew
    kandidaten += [c for c in _extra if c not in kandidaten]
    anz_k += len(_extra)
    for c in reihe:
        w_c, s_c = W.ravel()[c], S.ravel()[c]
        if len(kandidaten) >= anz_k:
            break
        if all(abs(w_c - W.ravel()[q]) >= 3 or abs(s_c - S.ravel()[q]) >= 3 for q in kandidaten):
            kandidaten.append(c)
    fw, fs = [], []
    for c in kandidaten:
        if time.time() - t0 > zeit_max:
            break
        w0, s0 = W.ravel()[c], S.ravel()[c]
        ww, ss = np.meshgrid(np.arange(w0 - 2, w0 + 2.01, 0.5), np.arange(max(1, s0 - 2), min(100, s0 + 2) + 0.01, 1.0),
                             indexing="ij")
        fw.append(ww.ravel())
        fs.append(ss.ravel())
    fw = np.concatenate(fw)
    fs = np.concatenate(fs)
    _u = np.unique(np.round(np.stack([fw, fs], 1) * 2).astype(np.int64), axis=0)
    fw, fs = _u[:, 0] / 2.0, _u[:, 1] / 2.0
    erg2, p2, z2, d2 = _sim_bew(fw, fs, schwerkraft=schwerkraft, wind_faktor=wind_faktor,
                                schweben_s=schweben_s)
    if nur_ziel is not None:
        p2[z2 != nur_ziel] = np.minimum(p2[z2 != nur_ziel], 0)
    rob = np.zeros(len(fw), np.int32)
    gut = p2 >= 10
    for a in range(len(fw)):
        if not gut[a]:
            continue
        nb = gut & (np.abs(fw - fw[a]) <= 1.0) & (np.abs(fs - fs[a]) <= 1.0) & (z2 == z2[a])
        rob[a] = min(99, int(nb.sum()))
    wert2 = p2 + 6 * rob
    if BANDEN_BONUS > 0 and not PFLICHT_BANDE:
        wert2 = wert2 + BANDEN_BONUS * ((erg2.abpraller > 0) & (p2 >= 10))
    wert2 = wert2 + 40.0 * (rob >= 15)
    _ganz = np.abs(fw - np.round(fw)) < 1e-6
    if (_ganz & (p2 >= 10)).any():
        wert2 = np.where(_ganz, wert2, wert2 - 1000.0)
    if PFLICHT_BANDE and abs(float(wind)) >= 50:
        wert2 = wert2 - 60.0 * ((np.minimum(fw, 180.0 - fw) < 15.0) & (p2 > 0))
    if buendel45 > 0:
        _dev = np.minimum(np.abs(fw - 45.0), np.abs(fw - 135.0))
        wert2 = wert2 - buendel45 * np.minimum(1.0, _dev / 45.0) * (p2 > 0)
    _rang = np.argsort(-wert2)
    top = _rang[:(140 if gruendlich else 20)]
    for _m, _n in ((erg2.mal, (40, 14)), ((erg2.portal > 0) if erg2.portal is not None else None, (24, 8)),
                   ((erg2.abpraller > 0) if BANDEN_BONUS > 0 and not PFLICHT_BANDE else None, (0, 8)),
                   (erg2.bonus, (16, 5))):
        if _m is not None and _m.any():
            _r = _rang[np.asarray(_m, bool)[_rang] & (p2[_rang] >= 10)]
            top = np.concatenate([top, _r[:(_n[0] if gruendlich else _n[1])]])
    top = top[np.sort(np.unique(top, return_index=True)[1])]
    top = top[p2[top] >= 10]
    if len(top) and time.time() - t0 < zeit_max + 2:
        halt = np.zeros(len(top), np.int32)
        selbst_v = np.zeros(len(top), np.int32)
        _wv = max(4.0, 0.08 * abs(float(wind)))
        tests = [(0.985, 0.0, 0, 0, 0.0), (1.015, 0.0, 0, 0, 0.0), (1.0, -_wv, 0, 0, 0.0), (1.0, _wv, 0, 0, 0.0)]
        if gruendlich:
            tests += [(1.0, 0.0, -6, 0, 0.0), (1.0, 0.0, 6, 0, 0.0), (1.0, 0.0, 0, -6, 0.0), (1.0, 0.0, 0, 6, 0.0),
                      (1.0, 0.0, 0, 0, -1.0), (1.0, 0.0, 0, 0, 1.0)]
            tests += [(1.0, 0.0, -12, 0, 0.0), (1.0, 0.0, 12, 0, 0.0), (1.0, 0.0, 0, -12, 0.0), (1.0, 0.0, 0, 12, 0.0),
                      (1.0, 0.0, 0, 0, -2.0), (1.0, 0.0, 0, 0, 2.0), (0.97, 0.0, 0, 0, 0.0), (1.03, 0.0, 0, 0, 0.0)]
        else:
            tests += [(1.0, 0.0, 0, 0, -1.0), (1.0, 0.0, 0, 0, 1.0)]
        import dataclasses
        tests = [t + (1.0, 0.0, 0.0) for t in tests]
        if gruendlich:
            tests += [(1.0, 0.0, 0, 0, 0.0, 1.0, 0.0, -8.0), (1.0, 0.0, 0, 0, 0.0, 1.0, 0.0, -14.0)]
        else:
            tests += [(1.0, 0.0, 0, 0, 0.0, 1.0, 0.0, -12.0)]
        if feld.loecher:
            tests += [(1.0, 0.0, 0, 0, 0.0, 0.8, 0.0, 0.0), (1.0, 0.0, 0, 0, 0.0, 1.25, 0.0, 0.0)]
        if feld.kreise or feld.striche:
            tests += [(1.0, 0.0, 0, 0, 0.0, 1.0, -6.0, 0.0), (1.0, 0.0, 0, 0, 0.0, 1.0, 6.0, 0.0)]
        tests = [t + (0.0,) for t in tests]
        if feld.striche:
            tests += [(1.0, 0.0, 0, 0, 0.0, 1.0, 0.0, 0.0, -8.0), (1.0, 0.0, 0, 0, 0.0, 1.0, 0.0, 0.0, 8.0)]
        nt = len(top)
        T = len(tests)
        rep = lambda werte: np.concatenate([np.full(nt, float(v)) for v in werte])
        bw = np.concatenate([fw[top] + t[4] for t in tests])
        bs = np.concatenate([fs[top] * t[0] for t in tests])
        ev, pv, zv, _ = _sim_bew(bw, bs, schwerkraft=schwerkraft, wind_faktor=wind_faktor,
                        schweben_s=schweben_s,
                        start_xy=(rep([feld.ich[0] + t[2] for t in tests]), rep([feld.ich[1] + t[3] for t in tests])),
                        wind_arr=rep([wind + t[1] for t in tests]),
                        loch_f_arr=(rep([t[5] for t in tests]) if any(t[5] != 1.0 for t in tests) else None),
                        kreis_d=(rep([t[6] for t in tests]) if any(t[6] for t in tests) else None),
                        strich_d=(rep([1.0 * t[6] for t in tests]) if any(t[6] for t in tests) else None),
                        boden_d=(rep([t[7] for t in tests]) if any(t[7] for t in tests) else None),
                        strich_n=(rep([t[8] for t in tests]) if any(t[8] for t in tests) else None))
        pv = pv.reshape(T, nt)
        zv = zv.reshape(T, nt)
        _ok = (pv >= 10) & (zv == z2[top][None, :])
        halt += _ok.sum(axis=0).astype(np.int32)
        _bi = [ti for ti, t in enumerate(tests) if t[7]]
        _boden_fail = ~_ok[_bi].all(axis=0) if _bi else np.zeros(nt, bool)
        _si = [ti for ti, t in enumerate(tests) if t[8]]
        _strich_fail = ~_ok[_si].all(axis=0) if _si else np.zeros(nt, bool)
        selbst_v += (pv < 0).sum(axis=0).astype(np.int32)
        n_tests = T
        halt = (halt * 4) // n_tests
        wert2[top] += 30 * halt + (60 * (halt >= 4) if gruendlich else 0)
        if not gruendlich:
            wert2[top] += 40 * (halt >= 4)
        wert2[top] -= 300 * (selbst_v > 0)
        wert2[top] -= 80 * _boden_fail
        wert2[top] -= 60 * _strich_fail
        if PFLICHT_BANDE:
            wert2[top] -= 60 * (halt <= 1)
            wert2[top] -= 40 * (halt == 2)
            wert2[top] -= 70 * ((erg2.abpraller[top] >= 3) & (halt < 3))
        ex_ = np.zeros(len(top), bool)
        if erg2.portal is not None:
            ex_ |= erg2.portal[top] > 0
        if erg2.loch is not None:
            ex_ |= erg2.loch[top]
        wert2[top] -= 50 * (ex_ & (halt < 2))
        wert2[top] -= 40 * (ex_ & (halt == 1))
        if erg2.loch is not None:
            wert2[top] -= 25 * (erg2.loch[top] & (halt == 2))
        wert2[top] -= 50 * (ex_ & (halt == 0))
        if erg2.mal is not None:
            mt = erg2.mal[top] & (p2[top] >= 10)
            _guete = np.clip((p2[top] - 20.0) / 120.0, 0.0, 1.0)
            wert2[top] += mt * _guete * np.where(halt >= 3, 260, np.where(halt == 2, 180, np.where(halt == 1, 70, 0)))
        _ext = np.zeros(len(top), np.int32)
        if BANDEN_BONUS > 0 and not PFLICHT_BANDE:
            wert2[top] -= BANDEN_BONUS * ((erg2.abpraller[top] > 0) & (p2[top] >= 10) & (halt < 3))
        if erg2.bonus_n is not None:
            _ext += erg2.bonus_n[top].astype(np.int32)
        if erg2.portal is not None:
            _ext += np.minimum(erg2.portal[top], 2).astype(np.int32)
        wert2[top] += 30 * _ext * ((halt >= 2) & (p2[top] >= 10))
        if erg2.portal is not None:
            wert2[top] += 45 * ((erg2.portal[top] > 0) & (halt >= 2) & (p2[top] >= 10))
        if erg2.loch is not None:
            wert2[top] -= 60 * (erg2.loch[top] & (halt == 4))
        if erg2.loch is not None:
            wert2[top] -= 80 * (erg2.loch[top] & (halt < 4))
        rob[top] += 100 * halt
    _vy337 = fs * np.abs(np.sin(np.radians(fw)))
    wert2 = wert2 - (35.0 * (_vy337 >= 85.0) + 12.0 * ((_vy337 >= 65.0) & (_vy337 < 85.0))) * (p2 > 0)
    b = int(np.argmax(wert2))
    if p2[b] <= 0:
        return None
    bahn_erg = simulieren(feld, k, fw[b:b + 1], fs[b:b + 1], wind, bahn_merken=True, schweben_s=schweben_s,
                          schwerkraft=schwerkraft, wind_faktor=wind_faktor)
    bahn = [(float(px), float(py)) for px, py in bahn_erg.bahnen[0] if not np.isnan(px)]
    extras = "".join(t for t, an in ((" +Portal", erg2.portal is not None and erg2.portal[b] > 0),
                                     (" +Mal-Blase", erg2.mal is not None and bool(erg2.mal[b])),
                                     (" +Schwarzes Loch", erg2.loch is not None and bool(erg2.loch[b])),
                                     (" +Kiste/Drohne", erg2.bonus is not None and bool(erg2.bonus[b])),
                                     (" +Kante", getattr(erg2, "kante", None) is not None and bool(erg2.kante[b]))) if an)
    try:
        _zz = np.array(feld.ziele, np.float64).reshape(-1, 2)
        if len(_zz) > 1 and p2[b] >= 10:
            _d = np.hypot(_zz[:, 0] - erg2.ende_x[b], _zz[:, 1] - erg2.ende_y[b])
            _rr = (0.8 if splash >= 110.0 else 0.75) * splash
            _k = int((_d < _rr).sum()) - (1 if 0 <= int(z2[b]) < len(_zz) and _d[int(z2[b])] < _rr else 0)
            if _k > 0:
                extras += f" +{_k} weitere Gegner im Radius"
    except Exception:
        pass
    return Plan(float(fw[b]), float(fs[b]), int(z2[b]), float(p2[b]), bool(d2[b]), int(erg2.abpraller[b]),
                int(rob[b]), bahn[::3], time.time() - t0, extras,
                (float(erg2.ende_x[b]), float(erg2.ende_y[b])))


_simulieren = simulieren


def kisten_schuss(feld: Feld, k: Konstanten, wind: float, kisten=(), schwerkraft: float = 1.0,
                  wind_faktor: float = 1.0) -> tuple[float, float] | None:
    """Schuss, der eine Versorgungskiste oder Drohne abschießt (Mitte des breitesten Fensters), nie bei mir."""
    import dataclasses
    f2 = dataclasses.replace(feld, bonus=list(feld.bonus) + [(float(q[0]), float(q[1])) for q in kisten])
    f2.bonus = [q for q in f2.bonus if math.hypot(q[0] - feld.ich[0], q[1] - feld.ich[1]) > 180]
    if not f2.bonus:
        return None
    W, S = np.meshgrid(np.arange(11, 170, 1.0), np.arange(16, 101, 2.0), indexing="ij")
    e = simulieren(f2, k, W.ravel(), S.ravel(), wind, schwerkraft=schwerkraft, wind_faktor=wind_faktor)
    if e.bonus is None:
        return None
    g = (e.bonus & (e.panzer != 99)).reshape(W.shape).astype(float)
    pd = np.pad(g, 1)
    nb = sum(pd[1 + i:1 + i + g.shape[0], 1 + j:1 + j + g.shape[1]] for i in (-1, 0, 1) for j in (-1, 0, 1)) * (g > 0)
    b = int(np.argmax(nb.ravel()))
    if nb.ravel()[b] < 3:
        return None
    return float(W.ravel()[b]), float(S.ravel()[b])


def sicherer_schuss(feld: Feld, k: Konstanten, wind: float, schwerkraft: float = 1.0,
                    wind_faktor: float = 1.0) -> tuple[float, float] | None:
    """Kein Treffer möglich: der Einschlag IM FELD, der einem Gegner am nächsten kommt, nie bei mir selbst
    (p458: vorher galt „aus dem Bild geflogen“ als besonders sicher). fester Notschuss 60°/70 bei Gegenwind 57 kann zu mir zurückkommen."""
    W, S = np.meshgrid(np.arange(15, 166, 3.0), np.arange(30, 101, 5.0), indexing="ij")
    erg = simulieren(feld, k, W.ravel(), S.ravel(), wind, schwerkraft=schwerkraft, wind_faktor=wind_faktor)
    de = np.hypot(erg.ende_x - feld.ich[0], erg.ende_y - feld.ich[1])
    selbst = erg.panzer == 99
    drin = ((erg.ende_art == 1) | (erg.ende_art == 2)) & ~selbst & ~np.isnan(de)
    gut = drin & (de >= 200)
    if gut.any():
        if feld.ziele:
            zl = np.array(feld.ziele, np.float64).reshape(-1, 2)
            dz = np.hypot(erg.ende_x[:, None] - zl[None, :, 0], erg.ende_y[:, None] - zl[None, :, 1]).min(axis=1)
            b = int(np.argmin(np.where(gut, dz, 1e9)))
        else:
            b = int(np.argmax(np.where(gut, de, -1)))
        return float(W.ravel()[b]), float(S.ravel()[b])
    b = int(np.argmax(np.where(drin, de, -1)))
    if drin[b] and de[b] >= 130:
        return float(W.ravel()[b]), float(S.ravel()[b])
    raus = (erg.ende_art == 3) & ~selbst
    if raus.any():
        b = int(np.argmax(raus))
        return float(W.ravel()[b]), float(S.ravel()[b])
    weg = ~selbst & ~np.isnan(de)
    if weg.any():
        b = int(np.argmax(np.where(weg, de, -1)))
        return float(W.ravel()[b]), float(S.ravel()[b])
    return None


def bleibt_im_feld(feld: Feld, k: Konstanten, winkel: float, staerke: float, wind: float, schwerkraft: float = 1.0,
                   wind_faktor: float = 1.0) -> bool:
    """landet der Schuss im Feld (Boden/Panzer) oder nimmt er wenigstens eine Kiste/Drohne mit?"""
    w_ = winkel + np.array([0.0, -1.0, 1.0])
    e = simulieren(feld, k, w_, np.full(3, float(staerke)), wind, schwerkraft=schwerkraft, wind_faktor=wind_faktor)
    ok = (e.ende_art == 1) | (e.ende_art == 2)
    if e.bonus is not None:
        ok |= e.bonus
    return bool(ok.sum() >= 2)


def mulde(boden, x: float, weit: int = 170) -> float:
    """(„nicht in einer Schlucht stehen, so dass z. B. Granaten nicht so leicht reinfallen“): so viele
    Pixel liegt der Platz x unter dem niedrigeren der beiden Ränder links und rechts (0 = frei oder Kuppe)."""
    b = np.asarray(boden, np.float64)
    n = len(b)
    xi = int(np.clip(x, 0, n - 1))
    hier = np.nanmedian(b[max(0, xi - 8):xi + 9]) if np.isfinite(b[max(0, xi - 8):xi + 9]).any() else np.nan
    li, re = b[max(0, xi - weit):max(0, xi - 22)], b[min(n, xi + 22):min(n, xi + weit)]
    if np.isnan(hier) or len(li) < 20 or len(re) < 20 or not np.isfinite(li).any() or not np.isfinite(re).any():
        return 0.0
    return float(max(0.0, min(hier - np.nanpercentile(li, 5), hier - np.nanpercentile(re, 5))))


def naher_versuch(feld: Feld, k: Konstanten, wind: float, schwerkraft: float = 1.0,
                  wind_faktor: float = 1.0, rollen=None, salve_drift: float = 0.0) -> tuple[float, float, float, int] | None:
    """(36 Pflichtschüsse nach p383 mit sicherem Notschuss „weit weg von mir“ brachten Ø 0,9 XP): kein
    Treffer-Plan -> Bahn (mit Bande, wenn Pflicht), deren Ende einem Gegner am nächsten kommt; die Nachbarbahnen zählen
    mit (Streuung). Nie < 150 px bei mir. Liefert (Winkel, Stärke, Abstand px, Ziel-Index) oder None."""
    if not feld.ziele:
        return None
    zl = np.array(feld.ziele, np.float64).reshape(-1, 2)

    def _abst(Wf, Sf, **kw):
        if rollen == 2:
            kw.update(boden_hops=4, hop_e=0.29, hop_knall=False)
        e = simulieren(feld, k, Wf, Sf, wind, schwerkraft=schwerkraft, wind_faktor=wind_faktor, panzer_aus=(rollen in (2, 4, 5, 6)), **kw)
        if rollen is not None:
            _rollen(e, feld, 3 if rollen == 2 else rollen)
            if rollen == 2:
                _salve_versetzen(e, feld, salve_drift)
        ok = (e.panzer != 99) & ~np.isnan(e.ende_x) & (e.ende_art != 3)
        if PFLICHT_BANDE:
            ok &= e.abpraller > 0
        ok &= np.hypot(e.ende_x - feld.ich[0], e.ende_y - feld.ich[1]) > 150
        d = np.hypot(e.ende_x[:, None] - zl[None, :, 0], e.ende_y[:, None] - zl[None, :, 1])
        d = np.where(np.isnan(d), 1e4, d)
        treff = (e.ende_art == 2) & (e.panzer >= 0) & (e.panzer < 99)
        dm = np.where(treff, 0.0, d.min(axis=1))
        zi = np.where(treff, e.panzer, d.argmin(axis=1))
        dm = np.where(ok, dm, 1e4)
        return dm, zi

    W, S = np.meshgrid(np.arange(-60, 241, 2.0) if schwerkraft == 0 else np.arange(9, 172, 2.0), np.arange(10, 101, 2.0),
                       indexing="ij")
    dm, zi = _abst(W.ravel(), S.ravel())
    g = np.minimum(dm.reshape(W.shape), 2000.0)
    nb = (np.roll(g, 1, 0) + np.roll(g, -1, 0) + np.roll(g, 1, 1) + np.roll(g, -1, 1)) / 4.0
    score = g + 0.5 * nb
    b = int(np.argmin(score))
    if g.ravel()[b] >= 1e3:
        return None
    try:
        kd = np.argsort(score.ravel())[:60]
        kd = kd[g.ravel()[kd] < 1e3]
        wv = max(4.0, 0.08 * abs(float(wind)))
        T = [(1.0, 0, 0, 0, 0, 0), (0.988, 0, 0, 0, 0, 0), (1.012, 0, 0, 0, 0, 0), (1.0, -wv, 0, 0, 0, 0), (1.0, wv, 0, 0, 0, 0),
             (1.0, 0, -1, 0, 0, 0), (1.0, 0, 1, 0, 0, 0), (1.0, 0, 0, -5, 0, 0), (1.0, 0, 0, 5, 0, 0),
             (1.0, 0, 0, 0, -6, 0), (1.0, 0, 0, 0, 6, 0), (1.0, 0, 0, 0, 0, -10)]
        n_ = len(kd)
        rep = lambda i: np.concatenate([np.full(n_, float(t[i])) for t in T])
        dv, _z = _abst(np.concatenate([W.ravel()[kd] + t[2] for t in T]), np.concatenate([S.ravel()[kd] * t[0] for t in T]),
                       wind_arr=float(wind) + rep(1), kreis_d=rep(3), strich_d=2.0 * rep(3), strich_n=rep(4), boden_d=rep(5))
        dv = np.where(dv >= 1e4, 800.0, np.minimum(dv, 400.0)).reshape(len(T), n_)
        j = int(np.argmin(dv.mean(axis=0) + 0.2 * dv[0]))
        return float(W.ravel()[kd[j]]), float(S.ravel()[kd[j]]), float(dv[0][j]), int(zi[kd[j]])
    except Exception:
        pass
    w0, s0 = float(W.ravel()[b]), float(S.ravel()[b])
    W2, S2 = np.meshgrid(np.arange(w0 - 2, w0 + 2.01, 0.5), np.clip(np.arange(s0 - 2, s0 + 2.01, 0.5), 1, 100), indexing="ij")
    dm2, zi2 = _abst(W2.ravel(), S2.ravel())
    b2 = int(np.argmin(dm2))
    if dm2[b2] < dm[b]:
        return float(W2.ravel()[b2]), float(S2.ravel()[b2]), float(dm2[b2]), int(zi2[b2])
    return w0, s0, float(dm[b]), int(zi[b])


def kalibrieren(k: Konstanten, start: tuple[float, float], winkel: float, staerke: float, wind: float,
                punkte: list[tuple[float, float, float]], lernrate: float = 0.5) -> tuple[Konstanten, float]:
    """Beobachtete Flugbahn (t in s seit Abschuss, x, y) bis zum ersten Abprall -> k_v, g, k_w nachschärfen.

    Für feste Zeitskala s ist x(t), y(t) linear in den Unbekannten:
        x - x0 = vx*t + 0.5*ax*t²       mit vx = cos(w)*S*k_v, ax = wind*k_w
        y - y0 = -vy*t + 0.5*g*t²       mit vy = sin(w)*S*k_v
    Die Zeitskala des Spiels ist unbekannt -> per Gitter suchen (kleinster Restfehler)."""
    if len(punkte) < 6:
        return k, float("nan")
    P = np.array(punkte, np.float64)
    t_real = P[:, 0]
    dx = P[:, 1] - start[0]
    dy = P[:, 2] - start[1]
    c, s_ = math.cos(math.radians(winkel)), math.sin(math.radians(winkel))
    best = None
    for skala in np.linspace(0.3, 4.0, 75):
        t = t_real * skala
        Ax = np.c_[c * staerke * t, 0.5 * wind * t * t] if abs(wind) > 0.5 else np.c_[c * staerke * t]
        Ay = np.c_[-s_ * staerke * t, 0.5 * t * t]
        A = np.zeros((2 * len(t), 3))
        A[:len(t), 0] = Ax[:, 0]
        if Ax.shape[1] > 1:
            A[:len(t), 2] = Ax[:, 1]
        A[len(t):, 0] = Ay[:, 0]
        A[len(t):, 1] = Ay[:, 1]
        bvec = np.r_[dx, dy]
        if Ax.shape[1] == 1:
            A = A[:, :2]
        sol, *_ = np.linalg.lstsq(A, bvec, rcond=None)
        rest = float(np.sqrt(np.mean((A @ sol - bvec) ** 2)))
        if sol[0] <= 0 or sol[1] <= 0:
            continue
        if best is None or rest < best[0]:
            best = (rest, sol)
    if best is None:
        return k, float("nan")
    rest, sol = best
    kv_neu, g_neu = float(sol[0]), float(sol[1])
    f = math.sqrt(k.g / g_neu)
    kv_neu *= f
    kw_neu = float(sol[2]) * f * f if len(sol) > 2 else k.k_w
    n = Konstanten(**asdict(k))
    a = lernrate if k.schuesse > 0 else 1.0
    n.k_v = (1 - a) * k.k_v + a * kv_neu
    if len(sol) > 2 and abs(wind) > 5:
        n.k_w = (1 - a) * k.k_w + a * kw_neu
    n.schuesse = k.schuesse + 1
    return n, rest


HOP_KIPP_ROBUST = 6.0


def robust_huepfer(feld: Feld, k: Konstanten, wind: float, sk: dict, plan=None, ziel_vor: int | None = None,
                   kipp: float = HOP_KIPP_ROBUST, n: int = 12, top: int = 40, bande: bool = True) -> dict | None:
    global HOP_KIPP
    if not len(feld.ziele):
        return None
    t0 = time.time()
    G = np.asarray(feld.ziele, float)
    W, S = np.meshgrid(np.arange(1.0, 180.0, 2.0), np.arange(20.0, 101.0, 3.0), indexing="ij")
    W = W.ravel(); S = S.ravel()
    alt = HOP_KIPP
    try:
        HOP_KIPP = 0.0
        e = simulieren(feld, k, W, S, wind, **sk)
        de = np.hypot(e.ende_x[:, None] - G[None, :, 0], e.ende_y[:, None] - G[None, :, 1]).min(axis=1)
        ok = (de < 60.0) & (e.ende_art != 3) & (e.panzer != 99)
        if bande:
            ok &= e.abpraller > 0
        kand = np.nonzero(ok)[0]
        kand = kand[np.argsort(de[kand])][:top]
        WW = list(W[kand]); SS = list(S[kand])
        if plan is not None:
            WW.append(float(plan[0])); SS.append(float(plan[1]))
        if not WW:
            return None
        HOP_KIPP = float(kipp)
        wa = np.repeat(np.asarray(WW, float), n); sa = np.repeat(np.asarray(SS, float), n)
        e2 = simulieren(feld, k, wa, sa, wind, **sk)
    finally:
        HOP_KIPP = alt
    d2 = np.hypot(e2.ende_x[:, None] - G[None, :, 0], e2.ende_y[:, None] - G[None, :, 1])
    gut = (e2.ende_art != 3) & (e2.panzer != 99)
    if bande:
        gut &= e2.abpraller > 0
    treff = (d2 < 45.0) & gut[:, None]
    p = treff.reshape(len(WW), n, len(G)).mean(axis=1)
    p_plan = None
    if plan is not None:
        p_plan = float(p[-1].max()) if ziel_vor is None else float(p[-1, ziel_vor])
        p = p[:-1]; WW = WW[:-1]; SS = SS[:-1]
    if not len(WW):
        return {"p": 0.0, "p_plan": p_plan, "dauer": time.time() - t0}
    i, gi = np.unravel_index(int(np.argmax(p)), p.shape)
    r = {"p": float(p[i, gi]), "winkel": float(WW[i]), "staerke": float(SS[i]), "ziel": int(gi), "p_plan": p_plan}
    if ziel_vor is not None and ziel_vor < p.shape[1]:
        j = int(np.argmax(p[:, ziel_vor]))
        r["p_vor"] = float(p[j, ziel_vor]); r["winkel_vor"] = float(WW[j]); r["staerke_vor"] = float(SS[j])
    r["dauer"] = time.time() - t0
    return r
