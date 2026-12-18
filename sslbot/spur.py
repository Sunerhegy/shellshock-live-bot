"""den echten Flug eines Schusses aus den Einzelbildern herauslesen (für die Anzeige im Spiel)."""
from __future__ import annotations

import cv2
import numpy as np


def _max(a, b):
    r, g, b_ = cv2.split(cv2.absdiff(a, b))
    return cv2.max(cv2.max(r, g), b_)


def spur(bilder, vorher, zeiten, hud: int = 600, bis: float = 9.0) -> list[tuple[float, float, float]]:
    """Helle, bewegte Flecken je Bild: (x, y, t) in Spielkoordinaten. Bilder in halber Größe."""
    v, aus, alt = vorher[:hud], [], None
    for a, t in zip(bilder, zeiten):
        if t > bis:
            break
        g = a[:hud]
        d = _max(g, v)
        n = d.copy() if alt is None else cv2.min(d, _max(g, alt))
        alt = g
        n[:70, :300] = 0
        n[20:70, 430:510] = 0
        if (n > 60).mean() > 0.06:
            continue
        m = cv2.dilate((n > 60).astype(np.uint8), np.ones((3, 3), np.uint8))
        k, _, s, c = cv2.connectedComponentsWithStats(m)
        fl = sorted(((s[i, 4], i) for i in range(1, k) if 6 <= s[i, 4] <= 700), reverse=True)[:8]
        aus += [(2 * float(c[i][0]), 2 * float(c[i][1]), float(t)) for _, i in fl]
    return aus


def filtern(punkte, lage, bahn=None) -> list[tuple[float, float, float]]:
    """Boden, eigenen Panzer und Bandenflackern weglassen. Einzelne Punkte zählen nur dicht an der geplanten Bahn."""
    boden = getattr(lage, "boden", None)
    ich = lage.ich
    aus = []
    for x, y, t in punkte:
        if boden is not None and len(boden):
            b = boden[int(max(0, min(len(boden) - 1, x)))]
            if b is not None and b == b and y > float(b) - 8:
                continue
        if ich is not None and abs(x - ich.x) < 70 and abs(y - ich.y) < 60:
            continue
        if any(abs(x - g.x) < 45 and abs(y - g.y) < 60 for g in (lage.gegner or [])):
            continue
        if any(np.hypot(x - c.x, y - c.y) < c.r + 16 for c in (lage.kreise or [])):
            continue
        weg = False
        for s in lage.striche or []:
            dx, dy = s.x2 - s.x1, s.y2 - s.y1
            q = np.clip(((x - s.x1) * dx + (y - s.y1) * dy) / max(1.0, dx * dx + dy * dy), 0, 1)
            if np.hypot(x - s.x1 - q * dx, y - s.y1 - q * dy) < 16:
                weg = True
                break
        if not weg:
            aus.append((x, y, t))
    kette = _ketten(aus)
    if bahn is None or len(bahn) < 2 or not aus:
        return kette
    b = np.asarray([p[:2] for p in bahn], float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(b, axis=0).T))]
    l = np.arange(0, s[-1], 12)
    b = np.c_[np.interp(l, s, b[:, 0]), np.interp(l, s, b[:, 1])]
    nah = [p for p in aus if np.hypot(b[:, 0] - p[0], b[:, 1] - p[1]).min() < 40]
    return sorted(set(kette) | set(nah), key=lambda z: z[2])


def _ketten(punkte, mindest: int = 4) -> list[tuple[float, float, float]]:
    """Nur Punkte behalten, die sich als Kette über mehrere Bilder bewegen; Funken und flackernde Stellen fallen weg."""
    if len(punkte) < mindest:
        return []
    q = np.array(punkte, float)
    zeiten = np.unique(q[:, 2])
    gruppe = list(range(len(q)))

    def wurzel(i):
        while gruppe[i] != i:
            gruppe[i] = gruppe[gruppe[i]]
            i = gruppe[i]
        return i

    for i, t in enumerate(zeiten):
        hier = np.nonzero(q[:, 2] == t)[0]
        for t2 in zeiten[i + 1:i + 4]:
            if t2 - t > 0.35:
                break
            dort = np.nonzero(q[:, 2] == t2)[0]
            d = np.hypot(q[hier, None, 0] - q[None, dort, 0], q[hier, None, 1] - q[None, dort, 1])
            for a, b in zip(*np.nonzero((d > 4) & (d < 30 + 1100 * (t2 - t)))):
                if d[a, b] <= d[:, b].min() + 1 and d[a, b] <= d[a].min() + 1:
                    gruppe[wurzel(hier[a])] = wurzel(dort[b])
    w = np.array([wurzel(i) for i in range(len(q))])
    aus = []
    for g in np.unique(w):
        k = np.nonzero(w == g)[0]
        if len(np.unique(q[k, 2])) >= mindest and np.hypot(np.ptp(q[k, 0]), np.ptp(q[k, 1])) > 110:
            aus += [tuple(float(v) for v in q[i]) for i in k]
    return sorted(aus, key=lambda z: z[2])


def deckung(punkte, bahn, r: float = 26.0):
    """(Anteil der geplanten Bahn, neben der wirklich etwas flog, mittlerer Abstand dort) oder None."""
    if not punkte or not bahn or len(bahn) < 2:
        return None
    q = np.array([p[:2] for p in punkte], float)
    b = np.asarray([p[:2] for p in bahn], float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(b, axis=0).T))]
    w = np.array([[np.interp(a, s, b[:, 0]), np.interp(a, s, b[:, 1])] for a in np.arange(40, s[-1], 30)])
    if len(w) < 3:
        return None
    w = w[(w[:, 1] > 0) & (w[:, 0] > 0) & (w[:, 0] < 1875)]
    if len(w) < 3:
        return None
    d = np.hypot(w[:, None, 0] - q[None, :, 0], w[:, None, 1] - q[None, :, 1]).min(axis=1)
    return float((d < r).mean()), float(np.median(d))
