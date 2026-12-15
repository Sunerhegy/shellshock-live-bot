"""3-fach-Geschwindigkeit nach dem Kampf: rotes Feld mit ▶ / ▶▶ / ▶▶▶ (aktiver Knopf hell weiß)."""
from __future__ import annotations

import cv2
import numpy as np


def knoepfe(rgb: np.ndarray) -> list[dict]:
    """Pfeilgruppen in roten Flächen, links->rechts: {x, y, hell, n (Anzahl Dreiecke), b, h}."""
    a = rgb.astype(np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    rot = (R > 70) & (G < 40) & (B < 40) & (R - G > 50)
    if rot.mean() < 0.003:
        return []
    pfeil = (R > 105) & (G > 50) & (B > 50) & (np.abs(G - B) < 25) & (R - G < 75)
    k = 31
    rot_um = cv2.blur(rot.astype(np.float32), (k * 2 + 1, k * 2 + 1)) > 0.08
    m = (pfeil & rot_um).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, ar = st[i]
        if ar < 60 or h < 12 or h > 120:
            continue
        fill = ar / float(w * h)
        if not 0.3 < fill < 0.8:
            continue
        q = w / float(h)
        anz = 1 if q < 0.95 else (2 if q < 1.65 else (3 if q < 2.6 else 9))
        if anz > 3:
            continue
        out.append({"x": int(x + w / 2), "y": int(y + h / 2), "hell": float(a[lab == i].mean()),
                    "n": anz, "b": int(w), "h": int(h)})
    out.sort(key=lambda g: g["x"])
    zus: list[dict] = []
    for g in out:
        v = zus[-1] if zus else None
        if v and abs(v["y"] - g["y"]) < g["h"] * 0.4 and g["x"] - g["b"] / 2 - (v["x"] + v["b"] / 2) < g["h"] * 0.25:
            nb = g["x"] + g["b"] / 2 - (v["x"] - v["b"] / 2)
            v.update(x=int(v["x"] - v["b"] / 2 + nb / 2), b=int(nb), n=v["n"] + g["n"], hell=(v["hell"] + g["hell"]) / 2)
        else:
            zus.append(dict(g))
    return zus


def dreifach(rgb: np.ndarray) -> tuple[int, int, bool] | None:
    """(x, y, schon_aktiv) des ▶▶▶-Knopfs oder None. Verlangt ▶ und ▶▶ links daneben in derselben Reihe."""
    alle = knoepfe(rgb)
    if not any(g["n"] == 3 for g in alle):
        for tausch in ((1, 0, 2), (2, 1, 0)):
            alle = knoepfe(rgb[..., tausch])
            alle = [g for g in alle if g["y"] > rgb.shape[0] * 0.9]
            if any(g["n"] == 3 for g in alle):
                break
    for g in sorted((g for g in alle if g["n"] == 3), key=lambda g: -g["x"]):
        reihe = [o for o in alle if o is not g and abs(o["y"] - g["y"]) < g["h"] * 0.5
                 and 0 < g["x"] - o["x"] < g["h"] * 8]
        if {1, 2} <= {o["n"] for o in reihe}:
            aktiv = g["hell"] > 165 and g["hell"] > max(o["hell"] for o in reihe) + 40
            return g["x"], g["y"], aktiv
    return None
