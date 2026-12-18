"""Bildauswertung für ShellShock Live: Panzer (über Namensschilder), Banden (magenta Kreise/Striche), Boden,
Wind, Zugzeit, Waffe, HUD-Zustand. Alle Koordinaten in Client-Pixeln.

Gemessen (Client 1875x1360): Banden R,B > 180 / G < 130 mit weißem Kern; eigener Panzer grün,
Gegner rot/rosa; HUD unten ab y ≈ 1210; Wind-Wolke oben Mitte (y ≈ 100), Zugzeit darüber.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from . import ocr
from .fenster import BASIS_B, BASIS_H


@dataclass
class Panzer:
    name: str
    x: float
    y: float
    eigen: bool = False
    lp_balken: float | None = None


@dataclass
class Kreis:
    x: float
    y: float
    r: float


@dataclass
class Strich:
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass
class Lage:
    breite: int
    hoehe: int
    hud_y: int
    wind: int | None = None
    zugzeit: int | None = None
    zug_nr: int | None = None
    waffe: str | None = None
    waffe_anzahl: int | None = None
    feuern_aktiv: bool = False
    abpraller: bool = False
    panzer: list[Panzer] = field(default_factory=list)
    kreise: list[Kreis] = field(default_factory=list)
    striche: list[Strich] = field(default_factory=list)
    boden: np.ndarray | None = None
    zeilen: list = field(default_factory=list)
    kisten: list = field(default_factory=list)
    xp_text: str | None = None
    drohnen: list = field(default_factory=list)
    portale: list = field(default_factory=list)
    mal: list = field(default_factory=list)
    loecher: list = field(default_factory=list)
    boden_kisten: list = field(default_factory=list)

    @property
    def ich(self) -> Panzer | None:
        return next((p for p in self.panzer if p.eigen), None)

    @property
    def gegner(self) -> list[Panzer]:
        return [p for p in self.panzer if not p.eigen]


def _s(lage_b: int, lage_h: int, x: float, y: float) -> tuple[int, int]:
    return int(x * lage_b / BASIS_B), int(y * lage_h / BASIS_H)


def duenne_maske(rgb, hud_y):
    R = rgb[..., 0].astype(np.int16)
    G = rgb[..., 1].astype(np.int16)
    B = rgb[..., 2].astype(np.int16)
    mag = ((R > 175) & (B > 175) & (G < 150) & (np.abs(R - B) < 80) & (R - G > 60)).astype(np.uint8)
    rosa = (R > 235) & (B > 235) & (G > 150) & (G < 236) & (R - G > 18)
    flanke = (R > 120) & (B > 132) & (G < 80) & (R - G > 60) & (np.abs(R - B) < 60)
    flanke &= cv2.dilate(rosa.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    mag |= (rosa | flanke).astype(np.uint8)
    weiss = ((R > 200) & (G > 200) & (B > 200)).astype(np.uint8)
    nah = cv2.dilate(mag, np.ones((7, 7), np.uint8))
    m = mag | (weiss & nah)
    m[hud_y:, :] = 0
    m[:60, :] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    dick = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((13, 13), np.uint8))
    dick = cv2.dilate(dick, np.ones((9, 9), np.uint8))
    m[dick > 0] = 0
    kern = ((R > 245) & (B > 245) & (G > 140) & (R - G >= 4) & (B - G >= 4)).astype(np.uint8)
    kern[hud_y:, :] = 0
    kern[:60, :] = 0
    kern &= (cv2.morphologyEx(kern, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)) == 0).astype(np.uint8)
    m[(kern > 0) & (dick > 0)] = 1
    return m


def _kreis_aus_3(p):
    (x1, y1), (x2, y2), (x3, y3) = p
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-6:
        return None
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    return ux, uy, math.hypot(x1 - ux, y1 - uy)


def _fit_kreis(xs, ys):
    A = np.c_[2 * xs, 2 * ys, np.ones_like(xs)]
    (cx, cy, c), *_ = np.linalg.lstsq(A, xs ** 2 + ys ** 2, rcond=None)
    return cx, cy, math.sqrt(max(c + cx * cx + cy * cy, 1))


def ransac_kreise(pts, rng, faktor=1.0, tol=4.0, versuche=400, rmin=18, rmax=420):
    kreise = []
    pts = pts.copy()
    while len(pts) > 60 and len(kreise) < 12:
        best = None
        n = len(pts)
        for _ in range(versuche):
            idx = rng.choice(n, 3, replace=False)
            k = _kreis_aus_3(pts[idx])
            if k is None or not (rmin < k[2] < rmax):
                continue
            d = np.abs(np.hypot(pts[:, 0] - k[0], pts[:, 1] - k[1]) - k[2])
            inl = d < tol
            cnt = int(inl.sum())
            if best is None or cnt > best[0]:
                best = (cnt, k, inl)
        if best is None:
            break
        cnt, k, inl = best
        cx, cy, r = _fit_kreis(pts[inl, 0], pts[inl, 1])
        d = np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - r)
        inl = d < tol + 1
        winkel = np.arctan2(pts[inl, 1] - cy, pts[inl, 0] - cx)
        abdeckung = len(np.unique(((winkel + math.pi) / (2 * math.pi) * 90).astype(int))) / 90
        dichte = inl.sum() * faktor / (2 * math.pi * r)
        if abdeckung < 0.6 or dichte < 3.0:
            break
        kreise.append((cx, cy, r, abdeckung))
        pts = pts[~inl]
    return kreise, pts


def ransac_strecken(pts, rng, faktor=1.0, tol=4.5, versuche=300, min_len=40):
    strecken = []
    pts = pts.copy()
    while len(pts) > 30 and len(strecken) < 20:
        n = len(pts)
        best = None
        for _ in range(versuche):
            i, j = rng.choice(n, 2, replace=False)
            dx, dy = pts[j] - pts[i]
            L = math.hypot(dx, dy)
            if L < 10:
                continue
            nx, ny = -dy / L, dx / L
            d = np.abs((pts[:, 0] - pts[i, 0]) * nx + (pts[:, 1] - pts[i, 1]) * ny)
            inl = d < tol
            cnt = int(inl.sum())
            if best is None or cnt > best[0]:
                best = (cnt, inl)
        if best is None or best[0] < 30:
            break
        inl = best[1]
        q = pts[inl]
        m = q.mean(axis=0)
        ev = np.linalg.eigh(np.cov((q - m).T))[1][:, 1]
        t = (q - m) @ ev
        order = np.argsort(t)
        ts = t[order]
        brueche = np.nonzero(np.diff(ts) > 14)[0]
        starts = np.r_[0, brueche + 1]
        enden = np.r_[brueche, len(ts) - 1]
        k = int(np.argmax(ts[enden] - ts[starts]))
        ka = kb = k
        while ka > 0 and ts[starts[ka]] - ts[enden[ka - 1]] <= 45 \
                and ts[enden[ka - 1]] - ts[starts[ka - 1]] >= 12 \
                and (enden[ka - 1] - starts[ka - 1] + 1) * faktor / max(1.0, ts[enden[ka - 1]] - ts[starts[ka - 1]]) >= 3.0:
            ka -= 1
        while kb < len(starts) - 1 and ts[starts[kb + 1]] - ts[enden[kb]] <= 45 \
                and ts[enden[kb + 1]] - ts[starts[kb + 1]] >= 12 \
                and (enden[kb + 1] - starts[kb + 1] + 1) * faktor / max(1.0, ts[enden[kb + 1]] - ts[starts[kb + 1]]) >= 3.0:
            kb += 1
        t0, t1 = ts[starts[ka]], ts[enden[kb]]
        sel = np.zeros(len(pts), bool)
        idx_inl = np.nonzero(inl)[0]
        teil = idx_inl[order[starts[ka]:enden[kb] + 1]]
        sel[teil] = True
        dichte = sel.sum() * faktor / max(1.0, t1 - t0)
        if t1 - t0 >= min_len and dichte >= 3.0:
            strecken.append((m[0] + ev[0] * t0, m[1] + ev[1] * t0, m[0] + ev[0] * t1, m[1] + ev[1] * t1))
            pts = pts[~sel]
        else:
            pts = pts[~sel]
    return strecken


def _striche_vereinen(striche: list[Strich]) -> list[Strich]:
    """Parallele, sich überlappende Stücke (zwei Kanten desselben Glüh-Strichs) zu einem zusammenfassen."""
    erg: list[Strich] = []
    for s in striche:
        for i, e in enumerate(erg):
            ex, ey = e.x2 - e.x1, e.y2 - e.y1
            L = math.hypot(ex, ey) or 1.0
            ux, uy = ex / L, ey / L
            sx, sy = s.x2 - s.x1, s.y2 - s.y1
            Ls = math.hypot(sx, sy) or 1.0
            if abs(ux * sy - uy * sx) / Ls > math.sin(math.radians(9)):
                continue
            q1 = abs((s.x1 - e.x1) * uy - (s.y1 - e.y1) * ux)
            q2 = abs((s.x2 - e.x1) * uy - (s.y2 - e.y1) * ux)
            if max(q1, q2) > 14:
                continue
            t = [0.0, L, (s.x1 - e.x1) * ux + (s.y1 - e.y1) * uy, (s.x2 - e.x1) * ux + (s.y2 - e.y1) * uy]
            if min(t[2], t[3]) > L + 15 or max(t[2], t[3]) < -15:
                continue
            a, b = min(t), max(t)
            erg[i] = Strich(e.x1 + ux * a, e.y1 + uy * a, e.x1 + ux * b, e.y1 + uy * b)
            break
        else:
            erg.append(s)
    return erg


def banden(rgb: np.ndarray, hud_y: int, bodenlinie: np.ndarray | None = None,
           seed: int = 1) -> tuple[list[Kreis], list[Strich]]:
    m = duenne_maske(rgb, hud_y)
    ys, xs = np.nonzero(m)
    pts = np.c_[xs, ys].astype(np.float64)
    rng = np.random.default_rng(seed)
    faktor = 1.0
    if len(pts) > 6000:
        faktor = len(pts) / 6000
        pts = pts[rng.choice(len(pts), 6000, replace=False)]
    kreise, rest = ransac_kreise(pts, rng, faktor)
    bl = None
    bl0, sp_ = None, None
    if bodenlinie is not None:
        bl = np.where(np.isnan(bodenlinie), hud_y, bodenlinie) - 5
        bl0 = bl.copy()
        n_ = len(bl)
        ix_ = np.arange(n_)
        nb_ = np.minimum(bl[np.clip(ix_ - 30, 0, n_ - 1)], bl[np.clip(ix_ + 30, 0, n_ - 1)])
        sp_ = bl < nb_ - 40
        bl = np.where(sp_, nb_, bl)
    if bl is not None and len(rest):
        xi = np.clip(rest[:, 0].astype(int), 0, len(bl) - 1)
        rest = rest[rest[:, 1] < bl[xi]]
    strecken = ransac_strecken(rest, rng, faktor)
    if bl is not None:
        def am_boden(l):
            t = np.linspace(0, 1, 12)
            x = l[0] + (l[2] - l[0]) * t
            y = l[1] + (l[3] - l[1]) * t
            b = bl[np.clip(x.astype(int), 0, len(bl) - 1)] + 5
            return bool(np.all((b - y) < 32))
        strecken = [l for l in strecken if not am_boden(l)]
    if bl0 is not None and sp_ is not None and sp_.any() and strecken:
        R_ = rgb[..., 0]; G_ = rgb[..., 1]; B_ = rgb[..., 2]
        kern_ = (R_ >= 235) & (B_ >= 235) & (G_ >= 150)
        def spitze_ohne_kern(l):
            t = np.linspace(0, 1, 12)
            x = l[0] + (l[2] - l[0]) * t
            y = l[1] + (l[3] - l[1]) * t
            xi = np.clip(x.astype(int), 0, len(bl0) - 1)
            if np.mean(sp_[xi]) < 0.5 or np.mean(y >= bl0[xi] - 12) < 0.5:
                return False
            hell = 0
            for xx, yy in zip(xi, np.clip(y.astype(int), 0, rgb.shape[0] - 1)):
                if kern_[max(0, yy - 3):yy + 4, max(0, xx - 3):xx + 4].any():
                    hell += 1
            return hell < 4
        strecken = [l for l in strecken if not spitze_ohne_kern(l)]
    if strecken:
        Rr_ = rgb[..., 0].astype(np.int16); Gg_ = rgb[..., 1].astype(np.int16); Bb_ = rgb[..., 2].astype(np.int16)
        Hh_, Ww_ = Rr_.shape
        def ist_schrift(l):
            dx, dy = l[2] - l[0], l[3] - l[1]
            L = float(np.hypot(dx, dy))
            if L < 1 or L > 200 or abs(dy) > 0.27 * abs(dx):
                return False
            nx, ny = -dy / L, dx / L
            kern_n, hell_n, n = 0, 0, 0
            for t in np.linspace(0.12, 0.88, 15):
                x, y = l[0] + dx * t, l[1] + dy * t
                pr = []
                for o in range(-9, 10):
                    xx, yy = int(round(x + nx * o)), int(round(y + ny * o))
                    if not (0 <= xx < Ww_ and 0 <= yy < Hh_):
                        break
                    pr.append((int(Rr_[yy, xx]), int(Gg_[yy, xx]), int(Bb_[yy, xx])))
                if len(pr) < 19:
                    continue
                n += 1
                k = max(range(6, 13), key=lambda j: sum(pr[j]))
                r, g, b = pr[k]
                if r >= 235 and b >= 235 and g >= 150:
                    kern_n += 1
                for j in (k - 5, k + 5):
                    r, g, b = pr[j]
                    if g > 130 and r > 170 and b > 170:
                        hell_n += 1
                        break
            if n < 8:
                return False
            return kern_n < 0.7 * n or hell_n >= 4
        strecken = [l for l in strecken if not ist_schrift(l)]
    return ([Kreis(float(c[0]), float(c[1]), float(c[2])) for c in kreise],
            _striche_vereinen([Strich(*map(float, l)) for l in strecken]))


def _luecke_ist_himmel(lum, x, st_, en_, i, j) -> bool:
    """Lücke zwischen Lauf i (oben) und j (unten) in Spalte x sieht wie Himmel aus (dunkel), nicht wie Boden mit
    Helligkeitsverlauf (165008) oder heller Schrift/Explosion."""
    oben = float(lum[st_[i]:en_[i], x].mean())
    luecke = float(lum[en_[i]:st_[j], x].mean())
    unten = float(lum[st_[j]:en_[j], x].mean())
    return luecke < unten - 30 and luecke < oben + 5


SCHWELLE_MIN = 70.0


def _berg_oben(lumv: np.ndarray, lum: np.ndarray, x: int, s: int, e: int) -> int:
    """Start der echten Oberfläche im festen Lauf s..e – ein dunkler oberer Teil (Hintergrundberg, durch Leuchten
    knapp über der Schwelle) über klar hellerem Boden wird abgeschnitten. Steine/dunkler Rand (< 30 px) bleiben."""
    if e - s < 75:
        return s
    seg = lumv[s:e, x]
    oben = float(seg[:10].mean())
    if oben >= 100:
        return s
    ziel = max(oben * 1.45, oben + 35)
    over = (seg > ziel).astype(np.float32)
    k = np.flatnonzero(np.convolve(over, np.ones(30, np.float32), "valid") >= 24)
    if not len(k) or k[0] < 30 or e - s - k[0] < 45:
        return s
    k0 = int(k[0])
    if over[:k0].mean() > 0.35:
        return s
    rr = np.abs(np.diff(lum[s:s + k0 + 1, x].astype(np.float32)))
    rr = np.convolve(rr, np.ones(9, np.float32) / 9, "same")
    r0 = k0
    while r0 > 0 and rr[r0 - 1] > 5:
        r0 -= 1
    if r0 < 30:
        return s
    return s + r0


def _lauf_dunkel_ueber_hell(lumv: np.ndarray, x: int, st_, en_, i: int) -> bool:
    """Lauf i ist ein dunkler Bergrest (Mittel < 75), unter dem ein langer, klar hellerer Bodenlauf folgt
    (Lücke egal – <Spieler> 49-px-Berglauf 10 px über dem Boden wurde Oberfläche)."""
    a = float(lumv[st_[i]:min(en_[i], st_[i] + 45), x].mean())
    if a >= 75:
        return False
    for j in range(i + 1, len(st_)):
        if en_[j] - st_[j] >= 45:
            c = lumv[st_[j]:min(en_[j], st_[j] + 250), x]
            b = float(np.convolve(c, np.ones(30, np.float32) / 30, "valid").max()) if len(c) >= 30 else float(c.mean())
            if b > max(a * 1.45, a + 35):
                return True
    return False


HELLKARTE, HELL_FAKTOR = 170.0, 0.48


def boden(rgb: np.ndarray, hud_y: int, frei=None, mind: float = 0.0) -> np.ndarray:
    """y der Bodenoberfläche je Spalte (nan = kein Boden).
    p418 (Eiskarte 065713): mind = Mindest-Schwelle für helle Karten. Dort galt der Himmel dicht über dem Boden und im
    Zielkreis als Boden (Linie 20-40 px zu hoch, Zielkegel als Wand neben mir) -> zweiter Durchgang mit 0,48 x Helligkeit.
    p418b: die Kartenart gilt 3 min weiter, dann reicht ein Durchgang (spart ~0,7 s je Bild)."""
    merk = getattr(boden, "merk", None)
    if mind <= 0 and merk and time.time() - merk[0] < 180.0:
        eins = boden(rgb, hud_y, frei, mind=merk[1])
        if boden.ober > HELLKARTE - 8.0:
            boden.merk = (time.time(), HELL_FAKTOR * boden.ober)
            boden.hellkarte = True
            return eins
        boden.merk = None
    h, w = rgb.shape[:2]
    lum = (0.3 * rgb[..., 0] + 0.59 * rgb[..., 1] + 0.11 * rgb[..., 2])[:hud_y]
    unten = lum[int(hud_y * 0.45):]
    schwelle = max(SCHWELLE_MIN, float(np.percentile(unten, 35)) * 0.65, mind)
    hell = lum > schwelle
    a = rgb[:hud_y].astype(np.float32)
    t = np.median(a[hud_y - 140:hud_y - 15:2, ::8].reshape(-1, 3), axis=0)
    if np.linalg.norm(t) > 60:
        cos = (a @ t) / (np.linalg.norm(a, axis=2) * np.linalg.norm(t) + 1e-6)
        hell &= cos > 0.95
        tc = t - t.mean()
        if np.linalg.norm(tc) > 12:
            c = a - a.mean(axis=2, keepdims=True)
            cn = np.linalg.norm(c, axis=2)
            cos_c = (c @ tc) / (cn * np.linalg.norm(tc) + 1e-6)
            mag = (a[..., 0] - a[..., 1] > 30) & (a[..., 2] - a[..., 1] > 30)
            hell &= ~((cn > 30) & (cos_c < 0.3) & mag)
    if mind > 0:
        hell |= (lum > 1.45 * mind) & (np.abs(a[..., 0] - a[..., 2]) < 60) & (a[..., 1] > 0.68 * a.max(axis=2))
    for (fx, fy, fr) in (frei or []):
        y0, y1 = int(max(0, fy - fr - 25)), int(min(hud_y, fy + fr + 25))
        x0, x1 = int(max(0, fx - fr - 25)), int(min(w, fx + fr + 25))
        if y1 <= y0 or x1 <= x0:
            continue
        yy, xx = np.ogrid[y0:y1, x0:x1]
        hell[y0:y1, x0:x1][(xx - fx) ** 2 + (yy - fy) ** 2 <= (fr + 25) ** 2] = False
    m = hell.astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 4)
    unten_ids = np.unique(lab[max(0, hud_y - 20):hud_y][m[max(0, hud_y - 20):hud_y] > 0])
    b0 = max(0, hud_y - 200)
    ids2, anz2 = np.unique(lab[b0:hud_y][m[b0:hud_y] > 0], return_counts=True)
    gross = ids2[(anz2 >= 1500) & (st[ids2, cv2.CC_STAT_AREA] >= 6000)]
    unten_ids = np.union1d(unten_ids, gross)
    fest = np.isin(lab, unten_ids[unten_ids > 0])
    fest[:80] = False
    fz = cv2.morphologyEx(fest.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8)) > 0
    fz &= fest
    fz = cv2.morphologyEx(fz.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8)) > 0
    boden.letzte_fz = fz
    lumv = cv2.blur(lum.astype(np.float32), (1, 7))
    erste = np.full(w, np.nan)
    for x in np.nonzero(fz.any(axis=0))[0]:
        d = np.diff(np.r_[0, fz[:, x].astype(np.int8), 0])
        st_, en_ = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        ln_ = en_ - st_
        wahl = None
        for i in range(len(st_)):
            if ln_[i] < 45:
                continue
            if any(ln_[j] > ln_[i] and st_[j] - en_[i] > 25 and _luecke_ist_himmel(lum, x, st_, en_, i, j)
                   for j in range(i + 1, len(st_))):
                continue
            if _lauf_dunkel_ueber_hell(lumv, int(x), st_, en_, i):
                continue
            wahl = i
            break
        if wahl is None:
            wahl = int(np.argmax(ln_))
        erste[x] = float(_berg_oben(lumv, lum, int(x), int(st_[wahl]), int(en_[wahl])))
    for (fx, fy, fr) in (frei or []):
        R = float(fr) + 25.0
        xa, xb = int(fx - R) - 2, int(fx + R) + 2
        xs = np.arange(max(0, xa + 3), min(w, xb - 2))
        if len(xs) < 5:
            continue
        rand = fy + np.sqrt(np.maximum(R * R - (xs - fx) ** 2, 0.0))
        auf = ~np.isnan(erste[xs]) & (np.abs(erste[xs] - rand) <= 4)
        if auf.sum() < 5:
            continue
        ya = erste[xa] if 0 <= xa < w else np.nan
        yb = erste[xb] if 0 <= xb < w else np.nan
        if np.isnan(ya) and np.isnan(yb):
            continue
        ya = yb if np.isnan(ya) else ya
        yb = ya if np.isnan(yb) else yb
        lin = np.interp(xs, [xa, xb], [ya, yb])
        sel = auf & (lin < erste[xs])
        erste[xs[sel]] = lin[sel]
    pad = np.pad(erste, 12, mode="edge")
    fenster = np.lib.stride_tricks.sliding_window_view(pad, 25)
    med = np.nanmedian(fenster, axis=1)
    aus = ~np.isnan(erste) & ~np.isnan(med) & (med - erste > 25)
    for x in np.nonzero(aus)[0]:
        y0 = int(erste[x])
        if fest[y0:y0 + 50, x].mean() > 0.85:
            aus[x] = False
    erste[aus] = med[aus]
    pad = np.pad(erste, 2, mode="edge")
    out = np.nanmedian(np.lib.stride_tricks.sliding_window_view(pad, 5), axis=1)
    v = np.where(np.isnan(out), -1e9, out)
    mx = np.lib.stride_tricks.sliding_window_view(np.pad(v, 4, mode="edge"), 9).max(axis=1)
    mn = np.lib.stride_tricks.sliding_window_view(np.pad(mx, 4, mode="edge"), 9).min(axis=1)
    sel = ~np.isnan(out) & (mn - out > 15)
    out[sel] = mn[sel]
    v_ = [float(lum[int(out[x]) + 15:int(out[x]) + 45, x].mean()) for x in range(0, w, 8)
          if not np.isnan(out[x]) and out[x] < hud_y - 55]
    ober = float(np.median(v_)) if len(v_) > 20 else 0.0
    boden.ober = ober
    if mind <= 0:
        boden.hellkarte = False
        if ober > HELLKARTE:
            zwei = boden(rgb, hud_y, frei, mind=HELL_FAKTOR * ober)
            boden.merk = (time.time(), HELL_FAKTOR * ober)
            boden.hellkarte = True
            return zwei
    return out


def _band_breite(lum: np.ndarray, x1: float, y1: float, x2: float, y2: float) -> float:
    """mittlere Breite (px) des hellen Bands quer zum Strich (Schwelle 70 % des hellsten Pixels)."""
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy)
    if L < 1:
        return 0.0
    nx, ny = -dy / L, dx / L
    o = np.arange(-30, 31)
    br = []
    for t in np.linspace(0.2, 0.8, 13):
        cx, cy = x1 + dx * t, y1 + dy * t
        xs = np.clip((cx + nx * o).astype(int), 0, lum.shape[1] - 1)
        ys = np.clip((cy + ny * o).astype(int), 0, lum.shape[0] - 1)
        p = lum[ys, xs].astype(np.float32)
        k = int(np.argmax(p[20:41])) + 20
        thr = p[k] * 0.7
        a = k
        while a > 0 and p[a - 1] > thr:
            a -= 1
        b = k
        while b < 60 and p[b + 1] > thr:
            b += 1
        br.append(b - a + 1)
    return float(np.median(br))


def striche_ohne_zielkegel(rgb: np.ndarray, striche, panzer_liste):
    """(24.11. V-Ball 162612): der helle Zielkegel am eigenen Rohr ist keine Bande. Kegel = Strich, dessen Gerade
    < 30 px an meinem Panzer vorbeiläuft, <= 420 px entfernt, und dessen helles Band >= 12 px breit ist (Kegel 28–39 px,
    echte Banden ~3 px – auch die, die zufällig auf mich zeigen)."""
    ich = next((p for p in panzer_liste if p.eigen), None)
    if ich is None or not striche:
        return striche
    lum = None
    out = []
    for s in striche:
        d = max(math.hypot(s.x1 - ich.x, s.y1 - ich.y), math.hypot(s.x2 - ich.x, s.y2 - ich.y))
        dx, dy = s.x2 - s.x1, s.y2 - s.y1
        L = math.hypot(dx, dy)
        if d <= 420 and L >= 1 and abs(dx * (ich.y - s.y1) - dy * (ich.x - s.x1)) / L < 30:
            if lum is None:
                lum = 0.3 * rgb[..., 0] + 0.59 * rgb[..., 1] + 0.11 * rgb[..., 2]
            if _band_breite(lum, s.x1, s.y1, s.x2, s.y2) >= 12:
                continue
        out.append(s)
    return out


def boden_schaerfen(bl: np.ndarray, rgb: np.ndarray, hud_y: int) -> np.ndarray:
    """(13.12. Waffentraining): Die Linie lag auf leuchtenden Karten 4–14 px ÜBER der Oberfläche (der Lichtsaum liegt
    schon über der Schwelle). Flache Schüsse endeten im Modell am eigenen Rohr bzw. ~30 px zu früh. Jetzt je Spalte auf den
    stärksten Helligkeitssprung bis 24 px darunter setzen; nie nach oben, nur bei deutlichem Sprung."""
    if bl is None:
        return bl
    ok = ~np.isnan(bl) & (bl > 30) & (bl < hud_y - 60)
    xs = np.nonzero(ok)[0]
    if not len(xs):
        return bl
    a = rgb[:hud_y].astype(np.float32)
    lum = 0.3 * a[..., 0] + 0.59 * a[..., 1] + 0.11 * a[..., 2]
    y = bl[xs].astype(int)
    o = np.arange(-6, 42)
    P = cv2.blur(lum[np.clip(y[:, None] + o[None, :], 0, hud_y - 1), xs[:, None]], (1, 5))
    innen, aussen = np.median(P[:, 34:], axis=1), P[:, :3].mean(axis=1)
    G = P[:, 3:31] - P[:, 0:28]
    k = G.argmax(axis=1)
    s = G[np.arange(len(xs)), k]
    neu = y + o[0] + k + 2
    gut = (s >= 14) & (s >= 0.22 * np.maximum(innen - aussen, 30)) & (neu > y) & (neu - y <= 24)
    out = bl.copy()
    out[xs[gut]] = neu[gut]
    m = np.nanmedian(np.lib.stride_tricks.sliding_window_view(np.pad(out, 3, mode="edge"), 7), axis=1)
    return np.where(ok & ~np.isnan(m), np.maximum(m, bl), bl)


def boden_ohne_zielkegel(bl: np.ndarray, rgb: np.ndarray, panzer_liste) -> np.ndarray:
    """(13.12. Feuerbomben 065713): Der eigene Zielkegel galt als 160 px hohe Wand neben mir („Kein Bandenschuss
    möglich“ trotz Ring und Strich) – im aufgehellten Zielkreis liegt auch der Himmel über der Schwelle, Kegel, Himmel und
    Boden waren EIN fester Lauf. Kegel = heller Lauf, der von meinem Panzer aus auf einer Geraden liegt, darunter ein
    dunkler Streifen Himmel und erst dann Boden -> Boden darunter nehmen."""
    ich = next((p for p in panzer_liste if p.eigen), None)
    if ich is None or bl is None:
        return bl
    H, W = rgb.shape[:2]
    px, py = float(ich.x), float(ich.y)
    xa, xb = max(0, int(px - 290)), min(W, int(px + 291))
    teil = rgb[:, xa:xb].astype(np.float32)
    lumv = cv2.blur(0.3 * teil[..., 0] + 0.59 * teil[..., 1] + 0.11 * teil[..., 2], (1, 5))
    fund = []
    for x in range(xa, xb):
        y0 = bl[x]
        if np.isnan(y0) or y0 > py - 25 or y0 < 30 or abs(x - px) <= 12:
            continue
        y0 = int(y0)
        seg = lumv[y0:min(H, int(py) + 160), x - xa]
        if len(seg) < 60:
            continue
        himmel = float(lumv[y0 - 22:y0 - 9, x - xa].mean())
        hell = float(np.median(seg[5:17]))
        if hell - himmel < 45:
            continue
        dunkel = (seg < himmel + 0.4 * (hell - himmel)).astype(np.int8)
        d = np.diff(np.r_[0, dunkel, 0])
        a_, e_ = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        g = [(a, e) for a, e in zip(a_, e_) if e - a >= 10 and a >= 8]
        if not g or g[0][0] > 190:
            continue
        a, e = g[0]
        if y0 + e > py + 25:
            continue
        if e >= len(seg) - 20 or seg[e:e + 25].mean() < himmel + 0.5 * (hell - himmel):
            continue
        fund.append((x, y0 + int(e), math.degrees(math.atan2(py - (y0 + a / 2.0), x - px))))
    if len(fund) < 10:
        return bl
    wi = np.array([f[2] for f in fund])
    th = float(np.median(wi))
    ok = np.abs(wi - th) < 6.0
    if ok.sum() < 10 or ok.mean() < 0.6:
        return bl
    neu = bl.copy()
    for (x, y, _), gut in zip(fund, ok):
        if gut:
            neu[x] = float(y)
    xs = np.arange(xa, xb)
    with np.errstate(invalid="ignore"):
        w_ = np.degrees(np.arctan2(py - neu[xs], xs - px))
        rest = (np.abs(w_ - th) < 7.0) & (neu[xs] < py - 20) & (np.abs(xs - px) < 70) & (np.abs(xs - px) > 12)
    gute = ~rest & ~np.isnan(neu[xs])
    if rest.any() and gute.sum() > 2:
        lin = np.interp(xs[rest], xs[gute], neu[xs[gute]])
        neu[xs[rest]] = np.maximum(neu[xs[rest]], lin)
    return neu


def boden_bei_panzern(bl: np.ndarray, panzer_liste, fz: np.ndarray | None) -> np.ndarray:
    """Zielkegel, Namensschild und Lebensbalken hängen direkt am Panzer und galten als Boden (Spitze/
    Buckel um den eigenen Panzer). Je Panzer Spalten ±110 px: liegt die Linie > 20 px über dem Panzer und endet der feste
    Lauf dort oberhalb der Panzer-Unterkante, schwebt er -> nächsten festen Lauf darunter nehmen. Eine echte Wand neben
    dem Panzer reicht tiefer als der Panzer und bleibt."""
    if fz is None or bl is None or not len(panzer_liste):
        return bl
    bl = bl.copy()
    H, W = fz.shape
    for p in panzer_liste:
        px, py = int(p.x), float(p.y)
        for x in range(max(0, px - 110), min(W, px + 111)):
            y0 = bl[x]
            if np.isnan(y0) or y0 > py - 20:
                continue
            if abs(x - px) <= 16:
                bl[x] = py + 6
                continue
            d = np.diff(np.r_[0, fz[:, x].astype(np.int8), 0])
            st_, en_ = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
            for i in range(len(st_)):
                if abs(st_[i] - y0) <= 6:
                    if en_[i] < py + 14 and i + 1 < len(st_):
                        bl[x] = float(st_[i + 1])
                    break
    return bl


def boden_ohne_striche(bl: np.ndarray, striche, fz: np.ndarray | None) -> np.ndarray:
    """steile Bande auf dem Boden (weißer Kern hat Bodenfarbe) hob die Linie als Spitze an (194117).
    Liegt die Linie auf einem erkannten Strich (±12 px), den nächsten festen Lauf darunter nehmen."""
    if fz is None or bl is None or not len(striche):
        return bl
    bl = bl.copy()
    H, W = fz.shape
    for st in striche:
        xa, xb = sorted((st.x1, st.x2))
        for x in range(max(0, int(xa) - 4), min(W, int(xb) + 5)):
            y0 = bl[x]
            if np.isnan(y0):
                continue
            if abs(st.x2 - st.x1) < 1:
                ya, yb = sorted((st.y1, st.y2))
            else:
                ys_ = [st.y1 + (st.y2 - st.y1) * min(1.0, max(0.0, (xx - st.x1) / (st.x2 - st.x1)))
                       for xx in (x - 6, x + 6)]
                ya, yb = min(ys_) - 12, max(ys_) + 12
            if not (ya - 12 <= y0 <= yb + 12):
                continue
            d = np.diff(np.r_[0, fz[:, x].astype(np.int8), 0])
            s_, e_ = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
            for i in range(len(s_)):
                if s_[i] - 6 <= y0 <= e_[i]:
                    for j in range(i + 1, len(s_)):
                        if e_[j] - s_[j] >= 20 or j == len(s_) - 1:
                            bl[x] = float(s_[j])
                            break
                    break
    return bl


def boden_ohne_ringe(bl: np.ndarray, kreise, fz: np.ndarray | None) -> np.ndarray:
    """Ring-Bande berührt den Boden, ihr heller Rand hob die Linie (182550) -> Lauf unter dem Ring nehmen."""
    if fz is None or bl is None or not len(kreise):
        return bl
    bl = bl.copy()
    H, W = fz.shape
    for k in kreise:
        for x in range(max(0, int(k.x - k.r - 8)), min(W, int(k.x + k.r + 9))):
            y0 = bl[x]
            if np.isnan(y0) or abs(np.hypot(x - k.x, y0 - k.y) - k.r) > 10:
                continue
            d = np.diff(np.r_[0, fz[:, x].astype(np.int8), 0])
            s_, e_ = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
            for i in range(len(s_)):
                if s_[i] - 6 <= y0 <= e_[i]:
                    for j in range(i + 1, len(s_)):
                        if e_[j] - s_[j] >= 20 or j == len(s_) - 1:
                            bl[x] = float(s_[j])
                            break
                    break
    return bl


def boden_spitzen_glatten(bl: np.ndarray, abstand: int = 7, hoehe: float = 35.0, panzer_x=(), ringe=()) -> np.ndarray:
    """schmale Spitzen (> hoehe px über beiden Nachbarn im Abstand ±abstand) auf die höhere Nachbarhöhe senken."""
    if bl is None:
        return bl
    b = bl.copy()
    n = len(b)
    ix = np.arange(n)
    li = b[np.clip(ix - abstand, 0, n - 1)]
    re = b[np.clip(ix + abstand, 0, n - 1)]
    nb = np.fmin(li, re)
    sp = ~np.isnan(b) & ~np.isnan(nb) & (b < np.fmax(li, re) - hoehe) & (b < nb - hoehe)
    li3 = b[np.clip(ix - 3, 0, n - 1)]
    re3 = b[np.clip(ix + 3, 0, n - 1)]
    duenn = (b < li3 - 15) & (b < re3 - 15)
    fern = np.ones(n, bool)
    for _px in panzer_x:
        fern &= np.abs(ix - float(_px)) > 60
    for _r in ringe:
        fern &= np.abs(ix - float(_r.x)) > float(_r.r) + 25
    sp &= duenn | ~fern
    b[sp] = nb[sp]
    return b


_KEINE_NAMEN = {"turn", "waffen", "items", "feuern", "verlassen", "panzerung", "lp", "abpraller", "zum chatten",
                "alle schüsse", "an einer bande", "guter schuss", "crit", "xp", "treibstoff", "schaden"}


def _panzer_unter(rgb: np.ndarray, z, eigen_farbe: bool, rotkarte: bool = False) -> tuple[float, float] | None:
    h, w = rgb.shape[:2]
    cx = z.x + z.b / 2
    x0, x1 = int(max(0, cx - 45)), int(min(w, cx + 45))
    y0, y1 = int(z.y + z.h + 4), int(min(h, z.y + z.h + 85))
    if y1 <= y0:
        return None
    a = rgb[y0:y1, x0:x1].astype(np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    if eigen_farbe:
        m = (G > 150) & (R < 140) & (B < 140)
    else:
        m = (R > 170) & (G < 140) & (R - G > 60) & (B < 0.65 * R)
        if rotkarte:
            m &= (G < 0.33 * R)
    m[:12] = False
    if eigen_farbe:
        try:
            mxa, mna = a.max(axis=2), a.min(axis=2)
            grau_ = ((mxa - mna) < 0.25 * mxa) & (mna > 110)
            n_, lab_, st_, _c = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
            for j_ in range(1, n_):
                xx, yy, ww, hh, ar_ = st_[j_]
                if not (6 <= ww <= 32 and 6 <= hh <= 32):
                    continue
                gx0, gx1 = max(0, xx - 7), min(m.shape[1], xx + ww + 7)
                gy0, gy1 = max(0, yy - 7), min(m.shape[0], yy + hh + 7)
                if grau_[gy0:gy1, gx0:gx1].mean() >= 0.18 and ar_ / float(ww * hh) >= 0.5:
                    m[lab_ == j_] = False
        except Exception:
            pass
    if not eigen_farbe:
        try:
            _m73 = cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8))
            _n73, _lab73, _st73, _c73 = cv2.connectedComponentsWithStats(_m73, 8)
            _best73 = None
            _pxs = {_j: int((m & (_lab73 == _j)).sum()) for _j in range(1, _n73)}
            _gr = max(_pxs.values()) if _pxs else 0
            for _j, _px in _pxs.items():
                if _px < max(12, 0.35 * _gr) or _st73[_j][3] < 8:
                    continue
                _d = abs(_c73[_j][0] + x0 - cx)
                if _best73 is None or _d < _best73[0]:
                    _best73 = (_d, _j)
            if _best73 is not None and _n73 > 2:
                m = m & (_lab73 == _best73[1])
        except Exception:
            pass
    ys, xs = np.nonzero(m)
    if len(xs) < 12:
        return None
    if eigen_farbe:
        zeilen_n = int((np.bincount(ys, minlength=m.shape[0]) >= 3).sum())
        if zeilen_n < 9:
            return None
    return float(np.median(xs) + x0), float(np.median(ys) + y0)


def _sprechblase(rgb: np.ndarray, z) -> bool:
    """Chat-Sprechblase: dunkle Schrift auf weißem Kasten (Namensschilder sind helle Schrift ohne Kasten)."""
    a = rgb[int(z.y):int(z.y + z.h), int(z.x):int(z.x + z.b)].astype(np.int16)
    if a.size == 0:
        return False
    return float((a.min(axis=2) > 215).mean()) > 0.45


def _teil_von(n: str, eig: str) -> bool:
    """(17:50:56 „Na e“ 1 px neben mir galt als Gegner -> Fahrt „weg von Na e“): Bruchstück meines Namens, auch mit
    Lücken (Buchstaben in derselben Reihenfolge, gleicher Anfang)."""
    if n in eig:
        return True
    if len(n) < 2 or n[0] != eig[:1]:
        return False
    it = iter(eig)
    return all(c in it for c in n)


def panzer(rgb: np.ndarray, zeilen, hud_y: int, eigener_name: str) -> list[Panzer]:
    erg = []
    vermutet = set()
    eig = ocr.normal(eigener_name)
    a_ = np.median(rgb[max(0, hud_y - 30):hud_y - 5:2, ::8].reshape(-1, 3), axis=0)
    try:
        _a70 = rgb[int(rgb.shape[0] * 0.3)::4, ::4].astype(np.int32)
        _R70, _G70, _B70 = _a70[..., 0], _a70[..., 1], _a70[..., 2]
        rotkarte = float(((_R70 > 170) & (_G70 < 140) & (_R70 - _G70 > 60) & (_B70 < 0.65 * _R70)
                          & (_G70 >= 0.33 * _R70)).mean()) >= 0.04
    except Exception:
        rotkarte = False
    geteilt = []
    _stueck = {}
    _stueck_p = {}
    for z in zeilen:
        n_ = ocr.normal(z.text.strip())
        if z.b > 150 and not (eig and eig[:5] in n_):
            k_ = max(2, int(round(z.b / 75)))
            t_ = z.text.strip()
            for i_ in range(k_):
                a0, a1 = i_ * len(t_) // k_, (i_ + 1) * len(t_) // k_
                teil = t_[a0:a1].strip() or t_
                if sum(c.isalpha() for c in teil) < 2:
                    teil = t_
                _zz = type(z)(teil, int(z.x + i_ * z.b / k_), z.y, int(z.b / k_), z.h)
                _stueck[id(_zz)] = id(z)
                geteilt.append(_zz)
        else:
            geteilt.append(z)
    zeilen = geteilt
    gruen_karte = bool(a_[1] > 70 and a_[1] > 1.4 * a_[0] and a_[1] > 1.4 * a_[2])
    for z in zeilen:
        if z.y + z.h >= hud_y - 5 or z.y < 120:
            continue
        t = z.text.strip()
        n = ocr.normal(t)
        _ziffern_name = bool(re.fullmatch(r"\d{5,}", t))
        if len(n) < 2 or any(k in t.lower() for k in _KEINE_NAMEN) or \
                (re.fullmatch(r"[\d\s/x+.-]+", t) and not _ziffern_name):
            continue
        if (sum(c.isalpha() for c in t) < 2 and not _ziffern_name) or _sprechblase(rgb, z):
            continue
        ist_ich = bool(eig) and (eig in n or n in eig) and len(n) >= max(3, len(eig) - 3)
        if not ist_ich and eig and abs(len(n) - len(eig)) <= 3 and len(n) >= 5:
            import difflib
            ist_ich = difflib.SequenceMatcher(None, n, eig).ratio() >= 0.72
        if not ist_ich and eig and len(n) > len(eig) + 3 and n[:5] == eig[:5]:
            anteil = min(1.0, len(eig) / max(1, len(n)))
            z = type(z)(t[:len(eigener_name)], z.x, z.y, int(z.b * anteil), z.h)
            t, ist_ich = z.text, True
        _i8 = n.find(eig[:5]) if (eig and len(eig) >= 5 and not ist_ich) else -1
        if _i8 <= 0 and eig and len(eig) >= 7 and not ist_ich:
            for _o8 in (2, len(eig) - 5):
                _j8 = n.find(eig[_o8:_o8 + 5])
                if _j8 > 0 and n[_j8:].startswith(eig[_o8:]):
                    _i8 = _j8
                    break
        if _i8 > 0 and len(n) - _i8 >= 5:
            _a8 = _i8 / max(1, len(n))
            _k8 = int(round(len(t) * _a8))
            _t8, _b8 = t[:_k8].strip(), max(1, int(z.b * _a8))
            _n8 = max(1, int(round(_b8 / 75))) if _b8 > 150 else 1
            for _j8 in range(_n8):
                _s8 = _t8[_j8 * len(_t8) // _n8:(_j8 + 1) * len(_t8) // _n8].strip() or _t8
                zeilen.append(type(z)(_s8, int(z.x + _j8 * _b8 / _n8), z.y, max(1, int(_b8 / _n8)), z.h))
            z = type(z)(t[_k8:].strip(), int(z.x + z.b * _a8), z.y, max(1, int(z.b * (1 - _a8))), z.h)
            t, ist_ich = z.text, True
        if not ist_ich:
            r_ = rgb[max(0, z.y):z.y + z.h, max(0, z.x):z.x + z.b].reshape(-1, 3)
            if len(r_) >= 20 and np.percentile(r_.min(axis=1), 95) < 165:
                continue
        pos = _panzer_unter(rgb, z, ist_ich, rotkarte)
        if ist_ich and gruen_karte:
            pos = (z.x + z.b / 2, z.y + z.h + 42.0)
        if pos is None and not ist_ich and not gruen_karte:
            pos = _panzer_unter(rgb, z, True)
            if pos is not None:
                ist_ich = True
                vermutet.add(len(erg))
        if pos is None and ist_ich:
            pos = (z.x + z.b / 2, z.y + z.h + 42.0)
        if pos is None:
            continue
        erg.append(Panzer(t, pos[0], pos[1], ist_ich))
        if not ist_ich and id(z) in _stueck:
            _stueck_p[id(erg[-1])] = (_stueck[id(z)], abs(pos[0] - (z.x + z.b / 2)))
    if _stueck_p and rotkarte:
        _weg = set()
        _ok: dict = {}
        for p in sorted([p for p in erg if id(p) in _stueck_p], key=lambda p: _stueck_p[id(p)][1]):
            _r = _stueck_p[id(p)][0]
            if any(abs(p.x - q.x) < 80 and abs(p.y - q.y) < 60 for q in _ok.get(_r, [])):
                _weg.add(id(p))
            else:
                _ok.setdefault(_r, []).append(p)
        if _weg:
            erg = [p for p in erg if id(p) not in _weg]
    sauber: list[Panzer] = []
    echt_ich = any(p.eigen and i not in vermutet for i, p in enumerate(erg))
    if any(p.eigen and i not in vermutet for i, p in enumerate(erg)):
        erg = [p if i not in vermutet else Panzer(p.name, p.x, p.y, False) for i, p in enumerate(erg)]
    elif sum(1 for p in erg if p.eigen) > 1:
        d0 = _zug_dreieck(rgb, hud_y)
        if d0 is not None:
            bi = min((i for i, p in enumerate(erg) if p.eigen),
                     key=lambda i: abs(erg[i].x - d0[0]) + abs(erg[i].y - (d0[1] + 82)))
            erg = [p if (not p.eigen or i == bi) else Panzer(p.name, p.x, p.y, False) for i, p in enumerate(erg)]
    erg.sort(key=lambda p: not p.eigen)
    for p in erg:
        if any(abs(p.x - q.x) < 45 and abs(p.y - q.y) < 30 for q in sauber):
            continue
        sauber.append(p)
    if not any(p.eigen for p in sauber):
        g = None if gruen_karte else _gruener_panzer(rgb, hud_y)
        if g:
            sauber = [p for p in sauber if abs(p.x - g[0]) > 30 or abs(p.y - g[1]) > 30]
            sauber.append(Panzer(eigener_name, g[0], g[1], True))
        elif (d := _zug_dreieck(rgb, hud_y)) is not None:
            sauber = [p for p in sauber if abs(p.x - d[0]) > 28 or abs(p.y - (d[1] + 82)) > 30]
            sauber.append(Panzer(eigener_name, d[0], d[1] + 82.0, True))
        else:
            for z in zeilen:
                if 150 < z.y < hud_y - 10 and re.fullmatch(r"\d{1,3}\s*[,.;]\s*-?\d{1,3}", z.text.strip()):
                    sauber.append(Panzer(eigener_name, z.x + z.b / 2, z.y + z.h / 2 - 58.0, True))
                    break
    if not echt_ich:
        d1 = _zug_dreieck(rgb, hud_y)
        ich1 = next((p for p in sauber if p.eigen), None)
        if d1 is not None and (ich1 is None or abs(ich1.x - d1[0]) > 70 or abs(ich1.y - (d1[1] + 82)) > 70):
            zx, zy = d1[0], d1[1] + 82.0
            sauber = [p for p in sauber if not p.eigen and (abs(p.x - zx) > 40 or abs(p.y - zy) > 45)]
            sauber.append(Panzer(eigener_name, zx, zy, True))
    ich_ = next((p for p in sauber if p.eigen), None)
    if ich_ is not None and eig:
        sauber = [p for p in sauber if p.eigen or not (abs(p.x - ich_.x) < 90 and abs(p.y - ich_.y) < 45
                                                       and ocr.normal(p.name) and _teil_von(ocr.normal(p.name), eig))]
    for nx, ny in _namenlose_panzer(rgb, hud_y):
        if any((abs(nx - q.x) < 45 and abs(ny - q.y) < 40) if not q.eigen else (abs(nx - q.x) < 12 and abs(ny - q.y) < 12)
               for q in sauber):
            continue
        sauber.append(Panzer("?", float(nx), float(ny), False))
    if ich_ is not None and not any(not p.eigen for p in sauber):
        for nx, ny in _namenlose_panzer(rgb, hud_y, balken_min=0):
            if abs(nx - ich_.x) < 50 and ich_.y - 140 < ny < ich_.y + 25:
                continue
            sauber.append(Panzer("?", float(nx), float(ny), False))
    if ich_ is not None:
        d_ = _zug_dreieck(rgb, hud_y)
        sauber = [p for p in sauber if p.eigen or not (
            (d_ is not None and abs(p.x - d_[0]) < 35 and abs(p.y - d_[1]) < 35)
            or p.name.strip().startswith("+")
            or p.y > hud_y - 5)]
    return sauber


def _steht_echt(p, lage) -> bool:
    """namenloser Gegner nur, wenn er nicht in einer x2-Blase liegt und auf dem Boden steht."""
    if any(np.hypot(p.x - q[0], p.y - q[1]) < q[2] + 25 for q in lage.mal):
        return False
    if lage.boden is None:
        return True
    b = lage.boden[max(0, int(p.x) - 15):int(p.x) + 16]
    b = b[~np.isnan(b)]
    if len(b) < 5:
        return True
    y0 = float(np.median(b))
    return y0 - 70 <= p.y <= y0 + 50


def _namenlose_panzer(rgb: np.ndarray, hud_y: int, balken_min: int = 8) -> list[tuple[float, float]]:
    """rote Panzerkörper (14–60 x 6–40 px) mit grüner Lebensbalken-Linie (>= 18 px) 6–45 px darüber.
    x2-Blasen (zu groß, kein Balken), das Zug-Dreieck (Balken darunter) und Wracks (grau) fallen heraus.
    Gemessen an 4 Bildern: 22 Treffer, alle echte Gegner."""
    a = rgb[120:hud_y - 5].astype(np.int16)
    if a.size == 0:
        return []
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    rot = ((R > 170) & (G < 140) & (R - G > 60)).astype(np.uint8)
    gr = (G > 150) & (R < 140) & (B < 160)
    n, _, st, _ = cv2.connectedComponentsWithStats(rot, 8)
    erg = []
    for i in range(1, n):
        x_, y_, ww, hh, cnt = (int(v) for v in st[i])
        if not (14 <= ww <= 60 and 6 <= hh <= 40 and cnt >= 60):
            continue
        cx = x_ + ww // 2
        box = gr[max(0, y_ - 45):max(0, y_ - 6), max(0, cx - 35):min(a.shape[1], cx + 35)]
        if box.size == 0:
            continue
        d = np.diff(np.pad(box.astype(np.int8), ((0, 0), (1, 1))), axis=1)
        lauf = 0
        for r_ in range(d.shape[0]):
            an, ab = np.nonzero(d[r_] == 1)[0], np.nonzero(d[r_] == -1)[0]
            if len(an):
                lauf = max(lauf, int((ab - an).max()))
        if lauf >= balken_min:
            erg.append((cx, y_ + 120 + hh / 2))
    out: list[tuple[float, float]] = []
    for p in erg:
        if not any(abs(p[0] - q[0]) < 30 and abs(p[1] - q[1]) < 30 for q in out):
            out.append(p)
    return out


def _zug_dreieck(rgb: np.ndarray, hud_y: int) -> tuple[float, float] | None:
    """Rotes, nach unten zeigendes Dreieck über dem Spieler am Zug: oben breit, unten spitz, ~35 px breit."""
    a = rgb[120:hud_y].astype(np.int16)
    m = ((a[..., 0] > 200) & (a[..., 1] > 40) & (a[..., 1] < 120) & (a[..., 2] > 40) & (a[..., 2] < 120)).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    best = None
    for i in range(1, n):
        x, y, w, h, fl = st[i]
        if not (18 <= w <= 50 and 12 <= h <= 30 and 0.38 <= fl / float(w * h) <= 0.68):
            continue
        t = m[y:y + h, x:x + w]
        if t[:max(2, h // 3)].sum() < 2.0 * t[-max(2, h // 3):].sum():
            continue
        if best is None or fl > st[best][4]:
            best = i
    if best is None:
        return None
    x, y, w, h, _ = st[best]
    return float(x + w / 2.0), float(y + h / 2.0 + 120)


def _im_grauen_kasten(a: np.ndarray, x: int, y: int, bw: int, bh: int) -> bool:
    h, w = a.shape[:2]
    r = a[max(0, y - 9):min(h, y + bh + 9), max(0, x - 9):min(w, x + bw + 9)]
    if r.size == 0:
        return False
    grau = (r.min(axis=2) > 140) & (r.max(axis=2) - r.min(axis=2) < 35)
    return float(grau.mean()) > 0.22


def _gruener_panzer(rgb: np.ndarray, hud_y: int) -> tuple[float, float] | None:
    """Eigener Panzer = kompakter grüner Fleck (Lebensbalken sind dünn und fallen durchs Öffnen weg)."""
    a = rgb[120:hud_y].astype(np.int16)
    m = ((a[..., 1] > 150) & (a[..., 0] < 140) & (a[..., 2] < 140)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    best = None
    for i in range(1, n):
        _x, _y, bw, bh, fl = st[i]
        if not (60 <= fl <= 2500 and bh >= 10 and bw <= 4 * bh and 15 <= bw <= 90):
            continue
        if fl / float(bw * bh) > 0.85 and bw > 2 * bh:
            continue
        if _im_grauen_kasten(a, _x, _y, bw, bh):
            continue
        if best is None or st[i][4] > st[best][4]:
            best = i
    if best is None:
        m2 = ((a[..., 1] > 150) & (a[..., 0] < 140) & (a[..., 2] < 140)).astype(np.uint8)
        m2 = cv2.morphologyEx(m2, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        n, lab, st, cen = cv2.connectedComponentsWithStats(m2, 8)
        for i in range(1, n):
            _x, _y, bw, bh, fl = st[i]
            if not (150 <= fl <= 2500 and bh >= 14 and 15 <= bw <= 90 and bw <= 4 * bh):
                continue
            if fl / float(bw * bh) > 0.85 and bw > 2 * bh:
                continue
            if _im_grauen_kasten(a, _x, _y, bw, bh):
                continue
            if best is None or st[i][4] > st[best][4]:
                best = i
    if best is None:
        return None
    return float(cen[best][0]), float(cen[best][1] + 120)


ZIFFERN_DIR = Path(__file__).resolve().parent.parent / "daten" / "ziffern"
_vorlagen: dict[str, list[np.ndarray]] | None = None


def _norm_glyphe(g: np.ndarray) -> np.ndarray:
    return (cv2.resize(g.astype(np.uint8) * 255, (12, 18), interpolation=cv2.INTER_AREA) > 127)


def _vorlagen_laden() -> dict[str, list[np.ndarray]]:
    global _vorlagen
    if _vorlagen is None:
        _vorlagen = {}
        if ZIFFERN_DIR.exists():
            for f in sorted(ZIFFERN_DIR.glob("*.png")):
                bild = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
                if bild is not None:
                    _vorlagen.setdefault(f.name[0], []).append(bild > 127)
    return _vorlagen


def _vorlage_merken(ziffer: str, g: np.ndarray) -> None:
    v = _vorlagen_laden()
    liste = v.setdefault(ziffer, [])
    n = _norm_glyphe(g)
    if len(liste) >= 6 or any((n == t).mean() > 0.97 for t in liste):
        return
    liste.append(n)
    try:
        ZIFFERN_DIR.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(ZIFFERN_DIR / f"{ziffer}_{len(liste)}_{int(time.time())}.png"), n.astype(np.uint8) * 255)
    except Exception:
        pass


def _glyphe_vergleichen(g: np.ndarray) -> tuple[str | None, float]:
    n = _norm_glyphe(g)
    seitenv = g.shape[1] / max(1, g.shape[0])
    best, best_w, zweit = None, 0.0, 0.0
    for z, liste in _vorlagen_laden().items():
        for t in liste:
            inter = (n & t).sum()
            iou = inter / max(1, (n | t).sum())
            if z == "1" and seitenv > 0.5 or z != "1" and seitenv < 0.35:
                iou *= 0.7
            if iou > best_w:
                if best != z:
                    zweit = best_w
                best, best_w = z, iou
            elif z != best and iou > zweit:
                zweit = iou
    if best is not None and best_w >= 0.72 and best_w - zweit >= 0.06:
        return best, best_w
    return None, best_w


def _glyphe_ocr(g: np.ndarray) -> str | None:
    """Einzelne Ziffer per Windows-OCR: allein liest sie die OCR oft nicht, 4x nebeneinander zuverlässig."""
    bild = np.pad(np.where(g, 0, 255).astype(np.uint8), 6, constant_values=255)
    for wdh, abst in ((4, 16), (5, 16), (3, 8)):
        teile = [bild]
        for _ in range(wdh - 1):
            teile += [np.full((bild.shape[0], abst), 255, np.uint8), bild]
        z = np.hstack(teile)
        for sk in (3, 2, 5):
            text = "".join(x.text for x in ocr.lesen(np.dstack([z] * 3), skala=sk)).replace(" ", "")
            text = text.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1")
            if len(text) >= 3 and len(set(text)) == 1 and text[0].isdigit():
                return text[0]
    return None


def wind_lesen(rgb: np.ndarray, lernen: bool = True) -> int | None:
    """Wind aus der Wolke oben Mitte (+ = nach rechts). Wolke = hellgraue Fläche, Ziffern dunkel darin,
    Pfeil (helles Dreieck) links oder rechts daneben. Ziffern per gelernter Vorlage, sonst OCR (lernt dabei)."""
    h, w = rgb.shape[:2]
    x0, y0 = _s(w, h, 820, 65)
    x1, y1 = _s(w, h, 1055, 145)
    a = rgb[y0:y1, x0:x1].astype(np.int16)
    if a.size == 0:
        return None
    hell = ((a.min(axis=2) > 150) & (a.max(axis=2) - a.min(axis=2) < 50)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(hell, 8)
    if n < 2:
        return None
    if not any(1.05 <= st[j][2] / max(1, st[j][3]) <= 2.8 and st[j][4] >= 0.45 * st[j][2] * st[j][3] for j in range(1, n)):
        hell = cv2.morphologyEx(hell, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        n, lab, st, _ = cv2.connectedComponentsWithStats(hell, 8)
        if n < 2:
            return None
    def _wolke(j):
        b_, h_, f_ = st[j][2], st[j][3], st[j][4]
        return 1.05 <= b_ / max(1, h_) <= 2.8 and f_ >= 0.45 * b_ * h_
    kand = [j for j in range(1, n) if _wolke(j)]
    i = max(kand, key=lambda j: st[j][4]) if kand else 1 + int(np.argmax(st[1:, 4]))
    cx, cy, cb, ch = st[i][:4]
    if st[i][4] < 300 * (w / BASIS_B) ** 2:
        return None
    komp = (lab == i).astype(np.uint8)
    kont, _ = cv2.findContours(komp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    voll = np.zeros_like(komp)
    cv2.drawContours(voll, kont, -1, 1, -1)
    ziff = ((voll == 1) & (komp == 0) & (a.mean(axis=2) < 120)).astype(np.uint8)
    nz, labz, stz, _ = cv2.connectedComponentsWithStats(ziff, 8)
    glyphen = sorted([s for s in stz[1:] if s[4] >= 25 and s[3] >= 0.25 * ch], key=lambda s: s[0])
    if not glyphen:
        return 0
    text = ""
    neu: list[tuple[str, np.ndarray]] = []
    for gx, gy, gb, gh, _f in glyphen:
        g = ziff[gy:gy + gh, gx:gx + gb] > 0
        z, _w = _glyphe_vergleichen(g)
        if z is None:
            z = _glyphe_ocr(g)
            if z is None:
                return None
            neu.append((z, g))
        text += z
    if lernen:
        for z, g in neu:
            _vorlage_merken(z, g)
    wert = 100 if text == "00" else int(text)
    links = rechts = 0
    for j in range(1, n):
        if j == i or st[j][4] < 40:
            continue
        mx = st[j][0] + st[j][2] / 2
        my = st[j][1] + st[j][3] / 2
        if not (cy <= my <= cy + ch):
            continue
        if mx < cx:
            links += st[j][4]
        elif mx > cx + cb:
            rechts += st[j][4]
    if wert and links + rechts > 0:
        wert = wert if rechts > links else -wert
    return wert


def kisten(rgb: np.ndarray, hud_y: int, bodenlinie: np.ndarray | None = None) -> list[tuple[float, float]]:
    """Schwebende Kisten mit goldenem Zahnrad (Ingame-Geld): helle orange-goldene, etwa quadratische Fläche ~30 px."""
    a = rgb[:hud_y].astype(np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    m = ((R > 165) & (G > 105) & (G < 215) & (B < 120) & (R - B > 80) & (R > G)).astype(np.uint8)
    gold_anteil = float(m.mean())
    if gold_anteil > 0.02:
        return []
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    f = rgb.shape[1] / BASIS_B
    out = []
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        if not (130 * f * f <= ar <= 1600 * f * f and 14 * f <= w <= 52 * f and 14 * f <= h <= 52 * f):
            continue
        if not 0.6 <= w / float(h) <= 1.6 or ar / float(w * h) < 0.45:
            continue
        cx, cy = float(cen[j][0]), float(cen[j][1])
        if cy < 150 * f:
            continue
        if bodenlinie is not None:
            b = bodenlinie[int(np.clip(cx, 0, len(bodenlinie) - 1))]
            if not np.isnan(b) and cy > b - 12:
                if cy > b + 22 or gold_anteil > 0.004:
                    continue
        out.append((cx, cy))
    return out[:4]


def zahnraeder(rgb: np.ndarray, hud_y: int | None = None) -> list[tuple[int, int]]:
    """(Nutzerwunsch): herumliegende Zahnräder (Ingame-Geld) – goldener Zahnkranz mit grüner Mitte,
    ~30 px, leuchtet. Werden eingesammelt, indem man mit der Maus darüberfährt. Liefert Bildpunkte (Mitte)."""
    h, w = rgb.shape[:2]
    if hud_y is None:
        hud_y = int(h * 1205 / 1360)
    f = w / BASIS_B
    a = rgb[:hud_y].astype(np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    gelb = (R > 200) & (G > 165) & (B < 150) & (R - B > 70) & (np.abs(R - G) < 70)
    if float(gelb.mean()) > 0.03:
        return []
    gruen = (G > 70) & (G - R > 25) & (G - B > 25)
    n, lab, st, cen = cv2.connectedComponentsWithStats(gelb.astype(np.uint8), 8)
    out = []
    for j in range(1, n):
        x, y, bw, bh, ar = st[j]
        if not (18 * f <= bw <= 56 * f and 18 * f <= bh <= 56 * f and ar >= 150 * f * f):
            continue
        if not 0.65 <= bw / float(bh) <= 1.5 or ar / float(bw * bh) < 0.22:
            continue
        cx, cy = cen[j]
        if cy < 140 * f:
            continue
        x0, x1 = int(max(0, cx - 0.35 * bw)), int(cx + 0.35 * bw) + 1
        y0, y1 = int(max(0, cy - 0.35 * bh)), int(cy + 0.35 * bh) + 1
        if y1 <= y0 or x1 <= x0 or float(gruen[y0:y1, x0:x1].mean()) < 0.08:
            continue
        out.append((int(cx), int(cy)))
    return out[:8]


def hindernisse_neu(rgb: np.ndarray, lage: Lage) -> None:
    """Banden, Portale, Löcher, Blasen und Drohnen aus einem späteren Bild desselben Zugs – in der ersten halben
    Sekunde eines Zugs stehen noch die alten Hindernisse da (15.12. 122052: Bande ganz woanders)."""
    hy = lage.hud_y
    fp, fl, fm = _POOL.submit(portale, rgb, hy), _POOL.submit(schwarze_loecher, rgb, hy), _POOL.submit(mal_blasen, rgb, hy)
    fb = _POOL.submit(banden, rgb, hy, lage.boden)
    try:
        lage.drohnen = [d for d in drohnen(rgb, hy, lage.boden, [])
                        if not any(abs(d[0] - p.x) < 110 and -40 < p.y - d[1] < 190 for p in lage.panzer)]
    except Exception:
        lage.drohnen = []
    lage.portale, lage.loecher, lage.mal = fp.result(), fl.result(), fm.result()
    lage.kreise, lage.striche = fb.result()
    try:
        lage.striche = striche_ohne_zielkegel(rgb, lage.striche, lage.panzer)
    except Exception:
        pass


from concurrent.futures import ThreadPoolExecutor as _TPE
_POOL = _TPE(max_workers=4, thread_name_prefix="sicht")


def feuern_aktiv(rgb: np.ndarray) -> bool:
    """FEUERN-Knopf farbig (eigener Zug) statt grau."""
    h, w = rgb.shape[:2]
    x0, y0 = _s(w, h, 1010, 1225)
    x1, y1 = _s(w, h, 1370, 1345)
    a = rgb[y0:y1, x0:x1].astype(np.int16)
    if a.size == 0:
        return False
    sat = a.max(axis=2) - a.min(axis=2)
    return float(np.mean(sat)) > 110


def auswerten(rgb: np.ndarray, eigener_name: str = "", mit_feld: bool = True, eilig: bool = False) -> Lage:
    h, w = rgb.shape[:2]
    hud_y = int(1205 * h / BASIS_H)
    _p = None
    if eilig:
        _p = {"portale": _POOL.submit(portale, rgb, hud_y), "loecher": _POOL.submit(schwarze_loecher, rgb, hud_y),
              "mal": _POOL.submit(mal_blasen, rgb, hud_y)}
    zeilen = ocr.lesen(rgb)
    lage = Lage(w, h, hud_y, zeilen=zeilen)
    lage.abpraller = ocr.finde(zeilen, "ABPRALLER", "AN EINER BANDE") is not None
    lage.feuern_aktiv = feuern_aktiv(rgb)
    for z in zeilen:
        if z.y > int(160 * h / BASIS_H) or abs(z.x + z.b / 2 - w / 2) > int(220 * w / BASIS_B):
            continue
        t = z.text.strip()
        if t.lower().startswith("turn") or t.lower().startswith("zug"):
            lage.zug_nr = ocr.zahl(t)
        elif re.fullmatch(r"\d{1,3}", t):
            if z.h > int(28 * h / BASIS_H):
                lage.zugzeit = int(t)
    lage.wind = wind_lesen(rgb)
    for z in zeilen:
        if z.y > hud_y + int(80 * h / BASIS_H) and int(620 * w / BASIS_B) < z.x < int(1000 * w / BASIS_B):
            if re.fullmatch(r"\d{1,3}", z.text.strip()):
                lage.waffe_anzahl = int(z.text.strip())
            elif len(z.text.strip()) > 2:
                lage.waffe = z.text.strip()
        if z.y > hud_y and z.x < int(260 * w / BASIS_B) and "xp" in z.text.lower():
            lage.xp_text = z.text.strip()
    if mit_feld:
        lage.portale = _p["portale"].result() if _p else portale(rgb, hud_y)
        lage.loecher = _p["loecher"].result() if _p else schwarze_loecher(rgb, hud_y)
        lage.boden = boden(rgb, hud_y, frei=[(q[0], q[1], q[2]) for q in lage.portale] +
                           [(q[0], q[1], 34.0) for q in lage.loecher])
        if any(_auf_lochscheibe(lage.boden, q) for q in lage.loecher):
            lage.boden = boden(rgb, hud_y, frei=[(q[0], q[1], q[2]) for q in lage.portale] +
                               [(q[0], q[1], max(34.0, q[2] - 18.0) if _auf_lochscheibe(lage.boden, q) else 34.0)
                                for q in lage.loecher])
        lage.kreise, lage.striche = banden(rgb, hud_y, lage.boden)
        try:
            lage.boden = boden_ohne_striche(lage.boden, lage.striche, getattr(boden, "letzte_fz", None))
            lage.boden = boden_ohne_ringe(lage.boden, lage.kreise, getattr(boden, "letzte_fz", None))
        except Exception:
            pass
        gross, karten = [], None
        for z in zeilen:
            if z.h > int(30 * h / BASIS_H) and int(700 * h / BASIS_H) < z.y < hud_y - 40 and \
                    z.x < int(700 * w / BASIS_B) and re.match(r"\s*\d?\s*(W\s*A\s*F|F\s*F\s*E\s*N)", z.text.upper()):
                gross.append(z)
                k_ = z.y + z.h + 20
                karten = k_ if karten is None else min(karten, k_)
        zeilen_p = zeilen if not gross else \
            [z for z in zeilen if z not in gross and not (z.y >= karten and z.x < int(960 * w / BASIS_B))]
        lage.panzer = panzer(rgb, zeilen_p, hud_y, eigener_name)
        try:
            lage.striche = striche_ohne_zielkegel(rgb, lage.striche, lage.panzer)
        except Exception:
            pass
        try:
            lage.boden = boden_bei_panzern(lage.boden, lage.panzer, getattr(boden, "letzte_fz", None))
            if getattr(boden, "hellkarte", False):
                lage.boden = boden_ohne_zielkegel(lage.boden, rgb, lage.panzer)
            lage.boden = boden_spitzen_glatten(lage.boden, panzer_x=[p.x for p in lage.panzer],
                                               ringe=lage.kreise)
        except Exception:
            pass
        if eilig:
            _p["mal"].cancel()
            return lage
        lage.kisten = kisten(rgb, hud_y, lage.boden)
        lage.mal = _p["mal"].result() if _p else mal_blasen(rgb, hud_y)
        lage.panzer = [p for p in lage.panzer if p.eigen or p.name.strip() != "?" or _steht_echt(p, lage)]
        lage.kisten = [k for k in lage.kisten if not any(abs(k[0] - q[0]) < q[2] + 30 and abs(k[1] - q[1]) < q[2] + 30
                                                       for q in list(lage.portale) + list(lage.mal))]
        lage.drohnen = [d for d in drohnen(rgb, hud_y, lage.boden, zeilen)
                        if not any(abs(d[0] - p.x) < 110 and -40 < p.y - d[1] < 190 for p in lage.panzer)]
        try:
            lage.boden_kisten = [] if eilig else boden_kisten(rgb, hud_y, lage.panzer)
        except Exception:
            lage.boden_kisten = []
        try:
            lage.boden = boden_schaerfen(lage.boden, rgb, hud_y)
        except Exception:
            pass
    return lage


def wrack_an(rgb: np.ndarray, x: float, y: float, bodenlinie, panzer_liste=()) -> tuple[int, int, int] | None:
    """graues Panzer-Wrack (fest, nicht modelliert) an der letzten Stelle eines verschwundenen Gegners suchen.
    Wrack-Pixel sind grau/entsättigt (91,90,96 / 115,97,75 / 65,65,65), Himmel bläulich. Nur ein Klotz 20–60 px breit,
    20–55 px hoch, der unten auf dem erkannten Boden steht. Rückgabe (x0, x1, oberkante) oder None."""
    if bodenlinie is None:
        return None
    h, w = rgb.shape[:2]
    x0, x1 = max(0, int(x) - 55), min(w, int(x) + 56)
    y0, y1 = max(0, int(y) - 80), min(h, int(y) + 30)
    if x1 - x0 < 30 or y1 - y0 < 30:
        return None
    c = rgb[y0:y1, x0:x1].astype(np.int16)
    r, g, bl = c[..., 0], c[..., 1], c[..., 2]
    mx = np.maximum(np.maximum(r, g), bl)
    m = (np.abs(r - g) < 22) & (bl - np.maximum(r, g) < 14) & (mx > 50) & (mx < 175)
    bd = np.nan_to_num(np.asarray(bodenlinie, float)[x0:x1], nan=h)
    yy = np.arange(y0, y1)[:, None]
    m &= (yy < bd[None, :] - 2) & (yy > bd[None, :] - 45)
    for p in panzer_liste:
        if abs(p.x - x) < 120:
            m[max(0, int(p.y) - 70 - y0):max(0, int(p.y) + 30 - y0), max(0, int(p.x) - 45 - x0):max(0, int(p.x) + 45 - x0)] = False
    n, _, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    best = None
    for i in range(1, n):
        cx, cy, ww, hh, a = (int(v) for v in st[i])
        if not (a >= 150 and 20 <= ww <= 60 and 20 <= hh <= 75 and a >= 0.35 * ww * hh):
            continue
        if cy + hh < np.nanmin(bd[cx:cx + ww]) - 8 - y0:
            continue
        mitte = x0 + cx + ww / 2
        if abs(mitte - x) > 40:
            continue
        if best is None or abs(mitte - x) < abs(best[0] - x):
            best = (mitte, x0 + cx, x0 + cx + ww - 1, max(y0 + cy, int(np.nanmin(bd[cx:cx + ww])) - 45))
    return None if best is None else (best[1], best[2], best[3])


def zeichnen(rgb: np.ndarray, lage: Lage, bahn: list[tuple[float, float]] | None = None) -> np.ndarray:
    """Debug-/Live-Bild: erkannte Objekte und geplante Flugbahn einzeichnen."""
    img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    for k in lage.kreise:
        cv2.circle(img, (int(k.x), int(k.y)), int(k.r), (0, 255, 255), 2)
    for s in lage.striche:
        cv2.line(img, (int(s.x1), int(s.y1)), (int(s.x2), int(s.y2)), (0, 255, 255), 3)
    for p in lage.panzer:
        cv2.rectangle(img, (int(p.x - 20), int(p.y - 12)), (int(p.x + 20), int(p.y + 12)),
                      (0, 255, 0) if p.eigen else (0, 0, 255), 2)
    if lage.boden is not None:
        pts = [(x, int(y)) for x, y in enumerate(lage.boden) if not np.isnan(y)]
        for a, b in zip(pts[::6], pts[6::6]):
            cv2.line(img, a, b, (255, 200, 0), 1)
    for (kx, ky) in list(lage.kisten) + list(lage.drohnen):
        cv2.circle(img, (int(kx), int(ky)), 22, (0, 165, 255), 2)
    for (kx, ky, kr) in lage.loecher:
        cv2.circle(img, (int(kx), int(ky)), int(kr), (255, 80, 80), 2)
    for (kx, ky, kr) in list(lage.portale) + list(lage.mal):
        cv2.circle(img, (int(kx), int(ky)), int(kr), (0, 255, 255), 2)
    if bahn:
        for a, b in zip(bahn, bahn[1:]):
            cv2.line(img, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), (255, 255, 255), 2)
    cv2.putText(img, f"Wind {lage.wind}  Zeit {lage.zugzeit}  Waffe {lage.waffe}", (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def xp_hud(rgb: np.ndarray) -> int | None:
    """Runden-XP unten links neben dem Panzer-Symbol („+37 XP“) – verlässlicher als die Einblendung im Feld."""
    if rgb is None:
        return None
    h, w = rgb.shape[:2]
    x0, y0 = _s(w, h, 105, 1285)
    x1, y1 = _s(w, h, 255, 1345)
    for sk in (2.0, 3.0, 1.0):
        for l in ocr.lesen(rgb, (x0, y0, x1 - x0, y1 - y0), skala=sk):
            t_ = l.text.replace("O", "0").replace("o", "0")
            m = re.search(r"(\+?)\s*([\d.]+)[\s_.,:;-]*[xX][pPeE]", t_)
            if m and m.group(2).replace(".", "").isdigit():
                z_ = m.group(2).replace(".", "")
                if not m.group(1) and len(z_) >= 4:
                    z_ = z_[1:]
                return int(z_)
    return None


def banden_bild(rgb: np.ndarray) -> np.ndarray:
    """Verkleinerte Banden-Maske zum Vergleichen zweier Bilder (stehen die Banden schon still?)."""
    h, w = rgb.shape[:2]
    m = duenne_maske(rgb, int(1205 * h / BASIS_H))
    return cv2.resize(m * 255, (w // 6, h // 6), interpolation=cv2.INTER_AREA) > 25


def boden_kisten(rgb: np.ndarray, hud_y: int, panzer=()) -> list[tuple[float, float, str, bool]]:
    """(„diese roten bzw. grünen Dinger einsammeln, du musst drüberfahren“): graue Kiste mit
    grünem Kreuz (Heilung) bzw. rotem Symbol (Waffe). Gelandet liegt sie schräg ohne Rotor auf dem Boden, in der Luft
    hängt ein weißer Rotor darüber. Gemessen an 7 Bildern: Kreuz 17–24 px, Fläche 200–430 px, Grauanteil
    im 36-px-Kasten 0,29–0,52. Rückgabe (x, y, art, gelandet)."""
    f = rgb.shape[1] / BASIS_B
    a = rgb[:hud_y].astype(np.int16)
    R, G, Bl = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = a.max(axis=2), a.min(axis=2)
    grau = ((mx - mn) < 28) & (mn > 95) & (mx < 235)
    grau |= ((mx - mn) < 0.42 * mx) & (mn > 85) & (mx < 240)
    out = []
    for art, m, fl_min in (("heil", (G > 140) & (G - R > 70) & (G - Bl > 50), 120),
                           ("waffe", ((R > 160) & (R - G > 90) & (R - Bl > 80)) |
                            ((R > 100) & (R - G > 60) & (R - Bl > 55) & (np.abs(G - Bl) < 30)), 60)):
        m8 = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, lab, st, cen = cv2.connectedComponentsWithStats(m8, 8)
        for j in range(1, n):
            x, y, w, h, ar = st[j]
            if not (7 * f <= w <= 30 * f and 7 * f <= h <= 30 * f and 0.6 <= w / float(h) <= 1.6 and ar >= fl_min * f * f):
                continue
            cx, cy = x + w / 2.0, y + h / 2.0
            r = int(18 * f)
            x0, x1, y0, y1 = int(cx - r), int(cx + r), int(cy - r), int(cy + r)
            if x0 < 0 or y0 < int(150 * f) or x1 >= a.shape[1] or y1 >= a.shape[0]:
                continue
            if grau[y0:y1, x0:x1].mean() < (0.15 if art == "waffe" else 0.25):
                continue
            if art == "waffe":
                _mm = lab[y:y + h, x:x + w] == j
                _sub = a[y:y + h, x:x + w]
                _gr = float(np.median(_sub[..., 1][_mm] / np.maximum(_sub[..., 0][_mm], 1)))
                _Y, _X = np.mgrid[-int(22 * f):int(22 * f) + 1, -int(22 * f):int(22 * f) + 1]
                _d = np.hypot(_Y, _X)
                _ry0, _rx0 = int(cy) - int(22 * f), int(cx) - int(22 * f)
                _blk = a[max(0, _ry0):_ry0 + _Y.shape[0], max(0, _rx0):_rx0 + _X.shape[1]]
                if _blk.shape[:2] != _Y.shape:
                    continue
                _ring = _blk[(_d > 11 * f) & (_d < 17 * f)]
                if _gr > 0.61 or float(_ring.std(axis=0).mean()) > 45:
                    continue
            if any(abs(cx - p.x) < 22 * f and abs(cy - p.y) < 16 * f for p in panzer):
                continue
            ro = a[max(0, int(cy - 42 * f)):int(cy - 12 * f), max(0, int(cx - 32 * f)):int(cx + 32 * f)]
            gelandet = not (ro.size and (ro.min(axis=2) > 205).mean() > 0.04)
            if any(abs(cx - q[0]) < 25 * f and abs(cy - q[1]) < 25 * f for q in out):
                continue
            out.append((float(cx), float(cy), art, bool(gelandet)))
    return out[:6]


def drohnen(rgb: np.ndarray, hud_y: int, bodenlinie: np.ndarray | None = None, zeilen=None) -> list[tuple[float, float]]:
    """Fliegende Drohnen (Heil-Kiste mit Rotor, weiß-blaue Drohne): heller weißer, breiter Fleck in der Luft –
    Rotor bzw. Flügel. Schrift (Namen, Sprechblasen) wird über die OCR-Zeilen ausgeschlossen."""
    f = rgb.shape[1] / BASIS_B
    a = rgb[:hud_y]
    m = (a.min(axis=2) > 205).astype(np.uint8)
    for z in zeilen or []:
        m[max(0, int(z.y) - 8):int(z.y + z.h) + 8, max(0, int(z.x) - 10):int(z.x + z.b) + 10] = 0
    m[:int(170 * f)] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 7), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    A = a.astype(np.int16)
    out = []
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        if not (28 * f <= w <= 95 * f and 5 * f <= h <= 16 * f and w >= 2.2 * h and ar >= 90 * f * f):
            continue
        cx, cy = float(cen[j][0]), float(cen[j][1])
        if bodenlinie is not None:
            b = bodenlinie[int(np.clip(cx, 0, len(bodenlinie) - 1))]
            if not np.isnan(b) and cy > b - 45 * f:
                continue
        u = A[max(0, y - 12):y + h + 12, max(0, x - 12):x + w + 12]
        if ((u[..., 0] > 175) & (u[..., 2] > 175) & (u[..., 1] < 150)).mean() > 0.03:
            continue
        k = A[y + h:min(hud_y, y + h + int(34 * f)), max(0, x):x + w]
        if k.size == 0 or (k.max(axis=2) > 120).mean() < 0.12:
            continue
        out.append((cx, cy + h / 2 + 12 * f))
    return out[:4]


def portale(rgb: np.ndarray, hud_y: int) -> list[tuple[float, float, float]]:
    """Portal-Paare: schwarze Scheibe mit orangem bzw. blauem Leuchtrand.
    Rückgabe [orange1, blau1, orange2, blau2, …] als (x, y, r) – nur vollständige Paare."""
    f = rgb.shape[1] / BASIS_B
    a = rgb[:hud_y]
    dunkel = (a.max(axis=2) < 62).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(dunkel, 4)
    A = a.astype(np.int16)
    h_, w_ = dunkel.shape
    gef = {}
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        if not (36 * f <= w <= 105 * f and 36 * f <= h <= 105 * f and 0.85 <= w / float(h) <= 1.18):
            continue
        if not 0.5 <= ar / float(w * h) <= 0.88 or y < 130 * f:
            continue
        cx, cy, r = x + w / 2.0, y + h / 2.0, (w + h) / 4.0
        wi = np.radians(np.arange(0, 360, 10))
        art = None
        for _d in (3, 6, 10):
            px = np.clip((cx + np.cos(wi) * (r + _d)).astype(int), 0, w_ - 1)
            py = np.clip((cy + np.sin(wi) * (r + _d)).astype(int), 0, h_ - 1)
            R, G, Bl = (float(np.median(A[py, px, c])) for c in range(3))
            if R > 110 and R > 1.2 * G and R - Bl > 60:
                art = "orange"
            elif Bl > 100 and Bl > 1.15 * G and R < 110:
                art = "blau"
            if art:
                break
        if art is None:
            continue
        gef.setdefault(art, []).append((float(cx), float(cy), float(r), int(ar)))
    o = sorted(gef.get("orange", []), key=lambda t: -t[3])
    b = sorted(gef.get("blau", []), key=lambda t: -t[3])
    kand = sorted(((abs(po[2] - pb[2]) / max(po[2], pb[2]), i, j) for i, po in enumerate(o) for j, pb in enumerate(b)))
    out, ni, nj = [], set(), set()
    for q, i, j in kand:
        if q > 0.25 or i in ni or j in nj:
            continue
        ni.add(i); nj.add(j)
        out += [o[i][:3], b[j][:3]]
    return out[:6]


def mal_blasen(rgb: np.ndarray, hud_y: int) -> list[tuple[float, float, float]]:
    """Rote x2/x3-Blase („SCHADEN“): kräftig rote, runde Scheibe in der Luft."""
    f = rgb.shape[1] / BASIS_B
    a = rgb[:hud_y].astype(np.int16)
    R, G, Bl = a[..., 0], a[..., 1], a[..., 2]
    m = ((R > 135) & (G < 95) & (Bl < 95) & (R - G > 70)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        if not (50 * f <= w <= 130 * f and 50 * f <= h <= 130 * f and 0.8 <= w / float(h) <= 1.25):
            continue
        if ar / float(w * h) < 0.55 or y < 130 * f:
            continue
        out.append((float(x + w / 2.0), float(y + h / 2.0), float((w + h) / 4.0)))
    return out[:3]


def _auf_lochscheibe(bl: np.ndarray, loch) -> bool:
    """(13.12. 014400): auf dunklen Karten galt die schwach leuchtende Scheibe um das Schwarze Loch als Berg –
    Bodenlinie auf dem oberen Kreisrand, der Strich daneben fehlte, Notschuss, 0 XP. True, wenn die Linie dem oberen
    Rand des Einflusskreises auf >= 40 % der Breite folgt (1 von 53 Lochbildern, die übrigen 0)."""
    if bl is None or len(loch) < 3:
        return False
    x, y, r = loch[:3]
    xs = np.arange(int(max(0, x - r + 12)), int(min(len(bl) - 1, x + r - 12)))
    if len(xs) < 40:
        return False
    rand = y - np.sqrt(np.maximum(r * r - (xs - x) ** 2, 0.0))
    return bool(np.mean(np.abs(bl[xs] - rand) < 14) >= 0.4)


def schwarze_loecher(rgb: np.ndarray, hud_y: int) -> list[tuple[float, float]]:
    """Schwarzes Loch: blau-violetter Wirbel (~65 px) mit schwarzem Kern. An 6 Bildern geprüft."""
    a = rgb[:hud_y].astype(np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    m = ((B > 165) & (R > 60) & (R < 150) & (G > 70) & (G < 160) & (B - R > 55) & (B - G > 40)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        gross = 34 <= w <= 130 and 34 <= h <= 130 and ar >= 350
        klein = 28 <= w <= 60 and 28 <= h <= 60 and ar >= 250 and ar >= 0.15 * w * h
        if not ((gross or klein) and 0.7 <= w / float(h) <= 1.4):
            continue
        cx, cy = x + w // 2, y + h // 2
        kern = a[cy - 6:cy + 7, cx - 6:cx + 7]
        if kern.size == 0 or float(kern.max(axis=2).mean()) > 70:
            continue
        out.append((float(cx), float(cy), _loch_radius(rgb, cx, cy, hud_y)))
    return out[:3]


def _loch_radius(rgb: np.ndarray, x: float, y: float, hud_y: int) -> float:
    """Radius des dünnen Einflusskreises um ein Schwarzes Loch (je Loch verschieden, gemessen 100–165 px):
    Helligkeits-Profil über den Radius, der Kreis ist ein schmaler heller Ring."""
    g = rgb.astype(np.float32).mean(axis=2)
    w = np.radians(np.arange(0, 360, 3))
    prof = []
    for r in range(60, 215):
        px = np.clip((x + np.cos(w) * r).astype(int), 0, g.shape[1] - 1)
        py = np.clip((y + np.sin(w) * r).astype(int), 0, hud_y - 1)
        prof.append(float(np.median(g[py, px])))
    prof = np.array(prof)
    kon = prof[4:-4] - 0.5 * (prof[:-8] + prof[8:])
    i = int(np.argmax(kon))
    return float(64 + i) if kon[i] >= 2.5 else 140.0
