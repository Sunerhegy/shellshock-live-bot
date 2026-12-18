"""„mache das Overlay auch besser, dass man bei jeder Waffe sieht, wie er sich das genau vorgestellt hat“.

Baut aus dem fertigen Plan die ganze gedachte Wirkung einer Waffe als Zeichnung: alle Kugeln des Fächers, Banden- und
Bodenkontakte, Teilungen, Rollweg, Regen/Bomben von oben, Strahlen und den Wirkradius. Gerechnet wird mit genau den
Einstellungen, mit denen der Schuss geplant wurde (physik.zielen). Was der Bot nur aus der Waffenbeschreibung kennt und
nicht rechnet, steht getrennt unter „geschaetzt“ und wird blass gezeichnet.
"""
from __future__ import annotations

import numpy as np

from . import physik, schaden, waffen_db

ROLLT = {1: "rollt nach dem Aufschlag weiter bis zum Gegner oder in die Mulde", -1: "rollt nach dem Aufschlag zurück",
         0: "rollt in beide Richtungen", 4: "rollt durch Panzer durch, knallt nach festem Weg",
         5: "rollt durch Panzer durch, knallt nach festem Weg", 6: "Sand rieselt bergab in die Mulde"}


def _sim_args(a: dict) -> dict:
    """die Einstellungen aus physik.zielen so umsetzen, wie zielen() sie an die Simulation gibt"""
    n = {s: a[s] for s in ("lenk", "sperr", "hop_alle", "lock_r", "apex_g", "bumerang", "lock_x", "durch_boden", "geld_px",
                           "boden_hops", "hop_splash", "hop_e", "hop_et", "hop_knall", "hop_rand", "tunnel", "treff_r", "schwerkraft",
                           "wind_faktor", "schweben_s") if s in a}
    n["panzer_aus"] = a.get("rollen") in (2, 3, 4, 5, 6)
    n["max_zeit"] = 34.0 if a.get("hop_alle") else 14.0
    n["apex_merken"] = True
    return n


def _kurz(p, weit: float = 14.0) -> list:
    """Linie ausdünnen: ein Punkt je ~14 px, Ecken und Portal-Sprünge bleiben stehen"""
    p = np.asarray(p, float)
    if len(p) < 3:
        return [[round(float(x), 1), round(float(y), 1)] for x, y in p]
    aus, letzt = [p[0]], p[0]
    for i in range(1, len(p) - 1):
        a, b = p[i] - p[i - 1], p[i + 1] - p[i]
        ecke = np.hypot(*(b - a)) > 0.5
        if ecke or np.hypot(*(p[i] - letzt)) >= weit:
            aus.append(p[i])
            letzt = p[i]
    aus.append(p[-1])
    return [[round(float(x), 1), round(float(y), 1)] for x, y in aus]


def _kontakte(p, feld) -> list:
    """Knicke der Bahn: [x, y, 'bande' | 'boden' | 'portal']"""
    p = np.asarray(p, float)
    if len(p) < 4:
        return []
    v = np.diff(p, axis=0)
    dv = np.hypot(*np.diff(v, axis=0).T)
    aus, zuletzt = [], -9
    for i in np.nonzero(dv > 0.45)[0]:
        if i - zuletzt <= 4:
            zuletzt = i
            continue
        zuletzt = i
        x, y = p[i + 1]
        if np.hypot(*v[min(i + 1, len(v) - 1)]) > 60 or np.hypot(*v[i]) > 60:
            aus.append([x, y, "portal"])
            continue
        bande = any(abs(np.hypot(x - a, y - b) - r) < 16 for a, b, r in feld.kreise)
        for x1, y1, x2, y2 in feld.striche:
            q = np.clip(((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / max(1.0, (x2 - x1) ** 2 + (y2 - y1) ** 2), 0, 1)
            bande |= np.hypot(x - x1 - q * (x2 - x1), y - y1 - q * (y2 - y1)) < 16
        if bande:
            aus.append([x, y, "bande"])
        elif abs(y - _boden(feld, x)) < 22:
            aus.append([x, y, "boden"])
    return [[round(float(x), 1), round(float(y), 1), art] for x, y, art in aus]


def _boden(feld, x: float) -> float:
    b = feld.boden[int(np.clip(x, 0, len(feld.boden) - 1))]
    return float(b) if b == b else float(feld.hoehe)


def _fall(feld, x: float, y0: float, schraeg: float = 0.0):
    """senkrecht (oder schräg mit dem Wind) nach unten: (x, y, trifft eine Bande)"""
    y = y0
    while y < feld.hoehe:
        xx = x + schraeg * (y - y0)
        if any(abs(np.hypot(xx - a, y - b) - r) < 4 for a, b, r in feld.kreise):
            return xx, y, True
        for x1, y1, x2, y2 in feld.striche:
            q = ((xx - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / max(1.0, (x2 - x1) ** 2 + (y2 - y1) ** 2)
            if 0 <= q <= 1 and np.hypot(xx - x1 - q * (x2 - x1), y - y1 - q * (y2 - y1)) < 4:
                return xx, y, True
        if y >= _boden(feld, xx):
            return xx, y, False
        y += 4.0
    return x + schraeg * (y - y0), y, False


def _bogen(feld, x, y, vx, vy, ax, ay, t_max: float = 4.5) -> list:
    """freier Flug eines Teils bis Panzer/Boden/Bande als Linie"""
    e = lambda a: np.array([float(a)])
    te = float(physik._fliegen(feld, e(x), e(y), e(vx), e(vy), ax, ay, feld.ziele, t_max=t_max)[0][0])
    t = np.linspace(0.0, te, max(3, int(te / 0.06)))
    return [[round(float(x + vx * q + 0.5 * ax * q * q), 1), round(float(y + vy * q + 0.5 * ay * q * q), 1)] for q in t]


def bauen(feld, k, w, plan, winkel: float, staerke: float, wind: float, a: dict | None) -> dict | None:
    if w is None or plan is None or winkel is None:
        return None
    if not a:
        return {"schritte": [["boden", "läuft am Boden entlang zum Gegner"]], "bahnen": [], "kontakte": []}
    sk = _sim_args(a)
    f = waffen_db.info(w) or {}
    S, d = [], {"bahnen": [], "kontakte": [], "teile": [], "faelle": [], "strahlen": [], "rollweg": [], "wirkung": [],
                "geschaetzt": [], "punkte": []}
    fa = [(float(q[0]), float(q[1]), float(q[2]) if len(q) > 2 else 0.0) for q in (a.get("faecher") or ())]
    mitte = bool(a.get("mitte", True)) or not fa
    alle = [(0.0, 1.0, 0.0)] + [q for q in fa if q != (0.0, 1.0, 0.0)]
    if any(q[2] for q in alle):
        sk["start_xy"] = (np.full(len(alle), float(feld.ich[0])), float(feld.ich[1]) + np.array([q[2] for q in alle]))
    erg = physik.simulieren(feld, k, np.array([winkel + q[0] for q in alle]),
                            np.clip(np.array([staerke * q[1] for q in alle]), 1.0, 100.0), float(wind), bahn_merken=True, **sk)
    ax, ay = float(wind) * k.k_w * float(a.get("wind_faktor", 1.0)), float(k.g * a.get("schwerkraft", 1.0))
    zeig = [i for i in range(len(alle)) if i or mitte]
    r = float(a.get("splash") or 0.0)
    rollen = a.get("rollen")
    W = len(feld.boden)

    pfade = {}
    for i in zeig:
        p = erg.bahnen[i]
        p = p[~np.isnan(p[:, 0])].astype(float)
        if len(p) < 2:
            continue
        pfade[i] = p
        d["bahnen"].append(_kurz(p))
    if not pfade:
        return None
    haupt = 0 if 0 in pfade else min(pfade)
    d["kontakte"] = _kontakte(pfade[haupt], feld)[:24]
    if len(zeig) > 1:
        S.append(["schuss", f"{len(zeig)} Kugeln auf einmal, jede einzeln gerechnet"])
    nb = sum(1 for q in d["kontakte"] if q[2] == "bande")
    nh = sum(1 for q in d["kontakte"] if q[2] == "boden")
    if nb:
        S.append(["bande", f"prallt {nb}-mal an Banden ab"])
    if any(q[2] == "portal" for q in d["kontakte"]):
        S.append(["portal", "fliegt durch ein Portal"])
    if nh:
        S.append(["boden", f"springt {nh}-mal am Boden" + (", jeder Sprung explodiert" if a.get("hop_knall") and not rollen else
                                                           ", explodiert erst am Ende oder am Panzer" if not rollen else "")])
    if a.get("hop_knall") and nh and not rollen:
        d["wirkung"] += [[q[0], q[1], round(max(r, 40.0)), "sprung"] for q in d["kontakte"] if q[2] == "boden"]

    vor = [(float(erg.ende_x[i]), float(erg.ende_y[i])) for i in range(len(alle))]
    if rollen is not None:
        physik._rollen(erg, feld, rollen)
        if rollen == 3:
            physik._salve_versetzen(erg, feld, float(a.get("salve_drift") or 0.0))
        rollt = False
        for i in pfade:
            x0, x1 = int(np.clip(vor[i][0], 0, W - 1)), int(np.clip(erg.ende_x[i], 0, W - 1))
            if abs(x1 - x0) > 6:
                rollt = True
                d["rollweg"].append([[x, round(_boden(feld, x) - 6, 1)] for x in
                                     list(range(x0, x1, 10 if x1 > x0 else -10)) + [x1]])
        if rollen in (2, 3):
            S.append(["ende", "Leuchtkugel bleibt hier liegen, erst dann kommt der Angriff"])
        elif rollt:
            S.append(["rollt", ROLLT.get(rollen, "rollt weiter")])
    ende = [(float(erg.ende_x[i]), float(erg.ende_y[i])) for i in range(len(alle))]
    gel = [i for i in pfade if int(erg.ende_art[i]) in (1, 2)]
    if gel and int(erg.ende_art[haupt]) not in (1, 2):
        pe = plan.ende or (ende[haupt])
        haupt = min(gel, key=lambda i: np.hypot(ende[i][0] - pe[0], ende[i][1] - pe[1]))
    ex, ey = ende[haupt]
    landet = bool(gel)
    gerechnet = True
    himmel = w.familie in schaden.HIMMEL
    ziele = list(feld.ziele)

    if a.get("teil"):
        for i in pfade:
            if int(erg.ende_art[i]) not in (1, 2) or erg.ende_vy is None:
                continue
            rest = min(float(a["teil"][0][0]), max(0.0, float(erg.t_ende[i] - erg.t_ab[i])))
            vxe, vye = float(erg.ende_vx[i]), float(erg.ende_vy[i])
            K = [(vor[i][0] - vxe * rest + 0.5 * ax * rest * rest, vor[i][1] - vye * rest + 0.5 * ay * rest * rest,
                  vxe - ax * rest, vye - ay * rest)]
            for nr, (rs, wi) in enumerate(a["teil"]):
                neu = []
                for x, y, vx, vy in K:
                    if nr:
                        e = lambda q: np.array([float(q)])
                        tl = float(physik._fliegen(feld, e(x), e(y), e(vx), e(vy), ax, ay, ziele)[0][0])
                        ts = max(0.0, tl - float(rs))
                        tt = np.linspace(0.0, ts, max(2, int(ts / 0.06)))
                        d["teile"].append([[round(float(x + vx * q + 0.5 * ax * q * q), 1),
                                            round(float(y + vy * q + 0.5 * ay * q * q), 1)] for q in tt])
                        x, y, vx, vy = x + vx * ts + 0.5 * ax * ts * ts, y + vy * ts + 0.5 * ay * ts * ts, vx + ax * ts, vy + ay * ts
                    d["punkte"].append([round(x, 1), round(y, 1), "teilung"])
                    for g in wi:
                        c, s = np.cos(np.radians(g)), np.sin(np.radians(g))
                        neu.append((x, y, vx * c - vy * s, vx * s + vy * c))
                K = neu
            for x, y, vx, vy in K:
                q = _bogen(feld, x, y, vx, vy, ax, ay)
                d["teile"].append(q)
                d["wirkung"].append([q[-1][0], q[-1][1], round(r), "teil"])
        S.append(["teilung", f"teilt sich kurz vor dem Aufschlag in {int(np.prod([len(q[1]) for q in a['teil']]))} Kugeln"])
    elif a.get("hopser") and ziele:
        for i in pfade:
            if int(erg.ende_art[i]) != 1:
                continue
            x0, y0 = ende[i]
            zx, zy = min(ziele, key=lambda q: np.hypot(q[0] - x0, q[1] - y0))
            v0 = np.sqrt(2 * ay * physik.SPRUNG_H)
            T = v0 / ay + np.sqrt(2 * max(0.0, physik.SPRUNG_H + zy - y0) / ay)
            d["teile"].append([[round(x0 + (zx - x0) * u, 1), round(float(y0 - v0 * T * u + 0.5 * ay * (T * u) ** 2), 1)]
                               for u in np.linspace(0, 1, 40)])
            d["wirkung"].append([round(zx, 1), round(zy, 1), round(r), "teil"])
        S.append(["teilung", "springt vom Aufschlag in hohem Bogen auf den nächsten Gegner"])
    elif a.get("regen"):
        for i in pfade:
            p, letzt, ab = pfade[i], -999.0, not physik.PFLICHT_BANDE
            kb = [q for q in _kontakte(p, feld) if q[2] == "bande"]
            start = 0 if ab or not kb else int(np.argmin(np.hypot(p[:, 0] - kb[0][0], p[:, 1] - kb[0][1])))
            for x, y in p[start:]:
                ueber = any(abs(x - gx) < 5 and y < gy - 25 for gx, gy in ziele)
                if (abs(x - letzt) < 34 and not (ueber and abs(x - letzt) > 8)) or not 0 <= x < W or y < 0:
                    continue
                letzt = x
                fx, fy, zu = _fall(feld, x, y + 8)
                tr = not zu and any(abs(x - gx) < 35 and y < gy for gx, gy in ziele)
                d["faelle"].append([round(x, 1), round(y, 1), round(fx, 1), round(fy, 1), "zu" if zu else "trifft" if tr else "leer"])
        S.append(["regen", "wirft entlang der ganzen Bahn nach unten ab"])
    elif a.get("nutzlast"):
        for ap in ((erg.apex_nach,) if physik.PFLICHT_BANDE else (erg.apex_vor, erg.apex_nach)):
            if ap is None or np.isnan(ap[haupt, 0]):
                continue
            x, y = float(ap[haupt, 0]), float(ap[haupt, 1])
            fx, fy, zu = _fall(feld, x, y + 8)
            d["punkte"].append([round(x, 1), round(y, 1), "teilung"])
            d["faelle"].append([round(x, 1), round(y, 1), round(fx, 1), round(fy, 1), "zu" if zu else "trifft"])
            d["wirkung"].append([round(fx, 1), round(fy, 1), round(r), "teil"])
        S.append(["teilung", "Ladung fällt vom höchsten Punkt senkrecht nach unten"])
    elif a.get("jet") and ziele:
        ap = erg.apex_nach if physik.PFLICHT_BANDE or np.isnan(erg.apex_vor[haupt, 0]) else erg.apex_vor
        _kipp = (physik.PFLICHT_BANDE and np.isnan(ap[haupt, 0]) and np.isnan(erg.apex_vor[haupt, 0])
                 and getattr(erg, "ab1_y", None) is not None and not np.isnan(erg.ab1_y[haupt]))
        if _kipp:
            x, y = float(erg.ab1_x[haupt]), float(erg.ab1_y[haupt])
            zx, zy = min(ziele, key=lambda q: np.hypot(q[0] - x, q[1] - y))
            d["punkte"].append([round(x, 1), round(y, 1), "teilung"])
            d["strahlen"].append([round(x, 1), round(y, 1), round(zx, 1), round(zy, 1)])
            S.append(["teilung", "trifft die Bande im Steigflug von unten und kippt auf den nächsten Gegner"])
        elif not np.isnan(ap[haupt, 0]):
            x, y = float(ap[haupt, 0]), float(ap[haupt, 1])
            zx, zy = min(ziele, key=lambda q: np.hypot(q[0] - x, q[1] - y))
            d["punkte"].append([round(x, 1), round(y, 1), "teilung"])
            d["strahlen"].append([round(x, 1), round(y, 1), round(zx, 1), round(zy, 1)])
            S.append(["teilung", "fliegt ab dem höchsten Punkt geradeaus und schießt auf den nächsten Gegner (braucht Platz bis zum Rand)"])
    elif a.get("feger") and landet:
        px = [q for q in ziele] + [tuple(feld.ich)]
        for ri in (-1, 1):
            t = [abs(q[0] - ex) for q in px if abs(q[1] - ey) <= 22 and (q[0] - ex) * ri > 16]
            d["strahlen"].append([round(ex, 1), round(ey, 1), round(ex + ri * (min(t) if t else (ex if ri < 0 else W - ex)), 1), round(ey, 1)])
        S.append(["strahl", "am Aufschlag läuft je ein Strahl waagerecht nach links und rechts"])
    elif a.get("sterne") and landet:
        bd = feld.boden
        for ri in (-1.0, 1.0):
            for vy in np.linspace(108.0, -77.0, int(a["sterne"])):
                q = [[ex, ey - 50.0]]
                for j in range(1, 46):
                    t = 0.1 * j
                    x, y = ex + ri * 125.0 * t + 0.5 * ax * t * t, ey - 50.0 - vy * t + 46.0 * t * t
                    q.append([round(x, 1), round(y, 1)])
                    if not 0 <= x < W or y >= _boden(feld, x) or any(np.hypot(x - gx, y - gy + 4) < 17 for gx, gy in ziele):
                        break
                d["teile"].append(q)
        d["punkte"].append([round(ex, 1), round(ey - 50.0, 1), "teilung"])
        S.append(["teilung", f"wirft am Aufschlag {2 * int(a['sterne'])} Sterne zur Seite, nur die treffen"])
    elif himmel and landet:
        dr = float(a.get("pin_drift") or 0.0)
        halb = 0.0 if w.familie in schaden.PUNKT else min(90.0, max(24.0, 0.7 * r))
        for i in pfade:
            x0, y0 = ende[i]
            for dx in ((0.0,) if not halb else np.linspace(-halb, halb, 5)):
                fx, fy, zu = _fall(feld, x0 + dx, 0.0, dr)
                tr = not zu and any(np.hypot(fx - gx, fy - gy) < max(r, 40.0) for gx, gy in ziele)
                d["faelle"].append([round(x0 + dx, 1), 0.0, round(fx, 1), round(fy, 1), "zu" if zu else "trifft" if tr else "leer"])
        S.append(["regen", "Angriff kommt von oben" + (" und bleibt an einer Bande hängen" if any(q[4] == "zu" for q in d["faelle"]) else "")])

    if landet:
        if a.get("ring_r"):
            d["wirkung"].append([round(ex, 1), round(ey, 1), round(float(a["ring_r"])), "ring"])
            S.append(["ende", "Schaden nur auf dem Ring, die Mitte bleibt leer"])
        elif not (a.get("teil") or a.get("hopser") or a.get("sterne") or a.get("feger") or a.get("regen")):
            for i in pfade:
                if int(erg.ende_art[i]) in (1, 2):
                    d["wirkung"].append([round(ende[i][0], 1), round(ende[i][1], 1), round(max(r, 14.0)), "ende"])
        t = f.get("teilung")
        wann = str(t.get("wann") if isinstance(t, dict) else (t or ""))
        if not (a.get("teil") or a.get("hopser") or a.get("sterne") or a.get("feger") or a.get("regen") or himmel or
                a.get("nutzlast") or a.get("jet") or a.get("ring_r")) and ("Aufschlag" in wann) and w.klasse != "roller":
            gerechnet = False
            n = t.get("anzahl") if isinstance(t, dict) else None
            n = int(np.clip(max(n) if isinstance(n, (list, tuple)) and n else (n or 6), 3, 10))
            luft = "Luft" in wann
            weit = float(np.clip(max(r, float(f.get("radius_px") or 0.0)), 60.0, 200.0))
            y0 = ey - (110.0 if luft else 14.0)
            vh = weit / 2.0
            for u in np.linspace(-1.0, 1.0, n):
                d["geschaetzt"].append(_bogen(feld, ex, y0, vh * u, -(20.0 if luft else 85.0) * (1.15 - 0.4 * abs(u)), ax, ay, 4.0))
            S.append(["geschaetzt", "zerplatzt " + ("kurz vor" if luft else "beim") + f" Aufschlag in etwa {n} Teile; nur geschätzt, nicht gerechnet"])
    elif all(int(erg.ende_art[i]) == 3 for i in pfade):
        S.append(["ende", "fliegt aus dem Bild"])
    if a.get("lock_r") or a.get("lock_x") or a.get("lenk"):
        S.append(["strahl", "lenkt auf einen Gegner ein, sobald er nah genug ist"])
    if a.get("durch_boden"):
        S.append(["boden", "fliegt durch Gelände, trifft nur Panzer"])
    if a.get("apex_g", 1.0) != 1.0:
        S.append(["schuss", "stürzt ab dem höchsten Punkt fast senkrecht"])
    if a.get("schweben_s"):
        S.append(["schuss", "schwebt ab dem höchsten Punkt waagerecht weiter"])
    if a.get("bumerang"):
        S.append(["schuss", "kehrt in der Luft um"])
    if r and landet and not a.get("ring_r"):
        S.append(["ende", f"Wirkradius {r:.0f} px"])
    d["schritte"] = S
    d["gerechnet"] = gerechnet
    d["wirkung"] = d["wirkung"][:40]
    return d
